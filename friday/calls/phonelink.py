"""
Phone calls on Windows through Phone Link, and the audio path to the caller.

Phone Link rings on the PC when your phone is connected over Bluetooth.
Friday watches for that ringing window with Windows UI Automation (the same
accessibility interface screen readers use), reads the caller's name, and
can press Accept or Decline for you.

So the caller hears Friday (not your speakers) and Friday hears the caller
(not your mic), Phone Link's sound goes through two virtual audio cables:

* Phone Link speaker  -> virtual cable A  -> Friday listens (``calls.audio.from_caller``)
* Friday's voice      -> virtual cable B  -> Phone Link microphone (``calls.audio.to_caller``)

Set Phone Link's input/output in Windows Settings > System > Sound > Volume
mixer (per-app devices). `friday calls setup` lists the devices and steps.
"""

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_ACCEPT = ["Accept", "Answer", "Accept call", "Answer call"]
DEFAULT_DECLINE = ["Decline", "Reject", "Decline call", "Ignore"]

# Finds Phone Link's ringing UI and optionally presses a button. Output: one JSON line.
_PS_PROBE = r"""
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$A = [System.Windows.Automation.AutomationElement]
$scope = [System.Windows.Automation.TreeScope]
$root = $A::RootElement
$plIds = @(Get-Process -Name PhoneExperienceHost, YourPhone | ForEach-Object { $_.Id })
$accept = $env:FRIDAY_ACCEPT -split '\|'
$decline = $env:FRIDAY_DECLINE -split '\|'
$action = $env:FRIDAY_CALL_ACTION
$btnCond = New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
$txtCond = New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)
foreach ($w in $root.FindAll($scope::Children, [System.Windows.Automation.Condition]::TrueCondition)) {
  $name = $w.Current.Name
  if (-not (($plIds -contains $w.Current.ProcessId) -or ($name -match 'Incoming call|Phone Link|New notification'))) { continue }
  $buttons = $w.FindAll($scope::Descendants, $btnCond)
  $acc = $null; $dec = $null
  foreach ($b in $buttons) {
    $bn = $b.Current.Name
    if (-not $acc -and ($accept | Where-Object { $bn -eq $_ -or $bn -like "$_ *" })) { $acc = $b }
    if (-not $dec -and ($decline | Where-Object { $bn -eq $_ -or $bn -like "$_ *" })) { $dec = $b }
  }
  if (-not $acc) { continue }
  $texts = @($w.FindAll($scope::Descendants, $txtCond) | ForEach-Object { $_.Current.Name } | Where-Object { $_ -and $_ -notmatch '^(Incoming call|Phone Link|Accept|Decline)$' })
  $target = $null
  if ($action -eq 'accept') { $target = $acc }
  if ($action -eq 'decline') { $target = $dec }
  $pressed = $false
  if ($target) { $target.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); $pressed = $true }
  @{ incoming = $true; caller = ($texts | Select-Object -First 1); window = $name; texts = $texts; pressed = $pressed } | ConvertTo-Json -Compress
  exit 0
}
@{ incoming = $false } | ConvertTo-Json -Compress
"""


class CallsUnavailable(RuntimeError):
    """Call attending can't work on this computer (yet)."""


@dataclass
class IncomingCall:
    caller: str
    window: str = ""


def _settings() -> dict:
    from friday.config import config

    return config.get("calls", {}) or {}


def _labels(key: str, default: list[str]) -> str:
    return "|".join(str(x) for x in (_settings().get(key) or default))


def probe(action: str = "probe", runner=subprocess.run) -> dict:
    """Ask Windows whether Phone Link is ringing; with ``action`` accept/decline, press that button."""
    if sys.platform != "win32":
        raise CallsUnavailable("Call attending works with Phone Link on Windows.")
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        raise CallsUnavailable("PowerShell not found.")
    env = {**os.environ, "FRIDAY_CALL_ACTION": action, "FRIDAY_ACCEPT": _labels("accept_labels", DEFAULT_ACCEPT),
           "FRIDAY_DECLINE": _labels("decline_labels", DEFAULT_DECLINE)}
    out = runner([exe, "-NoProfile", "-NonInteractive", "-Command", _PS_PROBE], env=env, capture_output=True,
                 text=True, timeout=20)
    line = (out.stdout or "").strip().splitlines()[-1:] or ["{}"]
    try:
        return json.loads(line[0])
    except ValueError:
        log.info("Phone Link probe gave %r (%s)", out.stdout, out.stderr)
        return {"incoming": False}


def answer() -> bool:
    return bool(probe("accept").get("pressed"))


def decline() -> bool:
    return bool(probe("decline").get("pressed"))


class CallWatcher:
    """Polls for a ringing call and calls ``on_ring(IncomingCall)`` once per call."""

    def __init__(self, on_ring: Callable[[IncomingCall], None], interval: float = 1.0, probe_fn=None):
        self.on_ring = on_ring
        self.interval = interval
        self.probe_fn = probe_fn or probe
        self.current: IncomingCall | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def check(self) -> IncomingCall | None:
        """One poll. Returns the call if it just started ringing."""
        try:
            state = self.probe_fn()
        except CallsUnavailable:
            raise
        except Exception as exc:
            log.info("Call probe failed: %s", exc)
            return None
        if not state.get("incoming"):
            self.current = None
            return None
        if self.current is not None:
            return None  # still the same ringing call
        self.current = IncomingCall(caller=str(state.get("caller") or "Unknown caller"), window=state.get("window", ""))
        return self.current

    def start(self) -> None:
        def loop():
            while not self._stop.is_set():
                try:
                    call = self.check()
                except CallsUnavailable as exc:
                    log.warning("Call attending stopped: %s", exc)
                    return
                if call:
                    try:
                        self.on_ring(call)
                    except Exception:
                        log.exception("Handling the call failed")
                self._stop.wait(self.interval)

        self._thread = threading.Thread(target=loop, name="friday-calls", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()


# ── Audio to and from the caller ───────────────────────────────────────


def _device(name_or_index):
    if name_or_index in (None, ""):
        return None
    text = str(name_or_index)
    return int(text) if text.isdigit() else text


def synthesize(text: str) -> tuple["object", int]:
    """Friday's voice as audio samples (float32 mono, sample rate), for playing into a device."""
    import wave

    import numpy as np

    path = Path(tempfile.mkstemp(suffix=".wav")[1])
    try:
        if sys.platform == "win32":
            exe = shutil.which("powershell") or "powershell"
            script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                      "if ($env:FRIDAY_TTS_VOICE) { try { $s.SelectVoice(($s.GetInstalledVoices() | "
                      "Where-Object { $_.VoiceInfo.Name -like \"*$env:FRIDAY_TTS_VOICE*\" } | "
                      "Select-Object -First 1).VoiceInfo.Name) } catch {} }; "
                      "$s.SetOutputToWaveFile($env:WAV); $s.Speak($env:TXT); $s.Dispose()")
            from friday.config import config

            voice = str((config.get("voice", {}) or {}).get("tts_voice") or "")
            subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script], check=True, timeout=60,
                           env={**os.environ, "WAV": str(path), "TXT": text, "FRIDAY_TTS_VOICE": voice})
        else:
            exe = shutil.which("espeak-ng") or shutil.which("espeak")
            if not exe:
                raise CallsUnavailable("No speech synthesizer for calls (install espeak-ng).")
            subprocess.run([exe, "-w", str(path), "--", text], check=True, timeout=60)
        with wave.open(str(path), "rb") as wav:
            rate, width, channels = wav.getframerate(), wav.getsampwidth(), wav.getnchannels()
            frames = wav.readframes(wav.getnframes())
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if width != 2:
            raise CallsUnavailable("unexpected audio format")
        return audio.reshape(-1, channels).mean(axis=1), rate
    finally:
        try:
            path.unlink()
        except OSError:
            pass


class CallAudio:
    """Speak into the caller's line and hear the caller, through the configured devices."""

    def __init__(self, transcriber=None):
        from friday.voice.listen import ListenSettings, Microphone, Transcriber

        cfg = _settings().get("audio", {}) or {}
        self.to_caller = _device(cfg.get("to_caller"))
        self.mic = Microphone(device=_device(cfg.get("from_caller")) or "")
        self.transcriber = transcriber or Transcriber()
        self.settings = ListenSettings.from_config()
        self.settings.start_timeout = float(cfg.get("wait_for_caller_seconds") or 10)
        self.settings.silence_seconds = max(self.settings.silence_seconds, 1.0)

    def __enter__(self):
        self.mic.__enter__()
        if not self.settings.threshold:
            from friday.voice.listen import calibrate

            self.settings.threshold = calibrate(self.mic.blocks(), seconds=0.4)
        return self

    def __exit__(self, *exc):
        self.mic.__exit__(*exc)

    def speak(self, text: str) -> None:
        import sounddevice as sd

        audio, rate = synthesize(text)
        self.mic.muted = True
        try:
            sd.play(audio, rate, device=self.to_caller)
            sd.wait()
        finally:
            time.sleep(0.2)
            self.mic.flush()
            self.mic.muted = False

    def listen(self) -> str:
        from friday.voice.listen import utterances

        audio = next(utterances(self.mic.blocks(), self.settings, once=True), None)
        return self.transcriber.transcribe(audio) if audio is not None else ""
