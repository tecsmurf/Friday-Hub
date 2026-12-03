"""
Spoken self-test: synthesized voices say commands into Friday's real listening loop.

Windows' own voices (David, Zira) read each line to a 16 kHz wav; the clips are
played into the hands-free loop instead of the microphone, through the real
Whisper model, wake word, echo and sleep handling. Requests are recorded, not
carried out, so nothing happens on screen.

    .venv\\Scripts\\python scripts\\voicetest.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

REAL_ROOT = Path(__file__).resolve().parents[1]
os.environ["FRIDAY_HOME"] = tempfile.mkdtemp(prefix="friday_voicetest_")
sys.path.insert(0, str(REAL_ROOT))

import numpy as np  # noqa: E402

# (what is said, voice, the request Friday should act on; None = she should ignore it)
SCRIPT = [
    ("Friday, what's the time?", "Zira", "what's the time"),
    ("I think it will rain today.", "David", None),
    ("Friday, play Darkhast on Spotify.", "Zira", "play darkhast on spotify"),
    ("Friday, open my Valorant profile on Chrome.", "David", "open my valorant profile on chrome"),
    ("Friday, don't listen.", "Zira", None),  # handled by Friday herself: she goes to sleep
    ("Friday, what's the weather?", "Zira", None),
    ("Friday, wake up.", "Zira", None),
    ("Friday, set a timer for ten minutes.", "David", "set a timer for 10 minutes"),
]


def synth(lines: list[tuple[str, str]], folder: Path) -> list[Path]:
    """Speak each line with a Windows voice into a 16 kHz mono wav."""
    ps = ["Add-Type -AssemblyName System.Speech",
          "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
          "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
          "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)"]
    paths = []
    for n, (text, voice) in enumerate(lines):
        p = folder / f"line{n}.wav"
        paths.append(p)
        safe = text.replace("'", "''")
        ps += [f"$s.SelectVoice('Microsoft {voice} Desktop')", f"$s.SetOutputToWaveFile('{p}', $f)",
               f"$s.Speak('{safe}')"]
    ps.append("$s.SetOutputToNull()")
    subprocess.run(["powershell", "-NoProfile", "-Command", "; ".join(ps)], check=True, capture_output=True)
    return paths


def load(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768


class ClipMic:
    """Plays the clips with pauses, like someone talking to Friday."""

    def __init__(self, clips, block):
        quiet = [np.zeros(block, np.float32)] * 60
        self._blocks = list(quiet)
        for clip in clips:
            pad = (-len(clip)) % block
            clip = np.concatenate([clip, np.zeros(pad, np.float32)])
            self._blocks += [clip[i:i + block] for i in range(0, len(clip), block)] + quiet
        self.muted = False
        self.side = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def flush(self):
        pass

    def blocks(self):
        while self._blocks:
            block = self._blocks.pop(0)
            if self.side is not None:
                self.side.put(block)
            yield block


def main() -> int:
    from friday.voice import cli as voice_cli
    from friday.voice import listen
    from friday.voice.session import Conversation

    folder = Path(tempfile.mkdtemp(prefix="friday_voice_clips_"))
    clips = [load(p) for p in synth([(t, v) for t, v, _ in SCRIPT], folder)]
    acted: list[str] = []

    def handler(text, say=None):
        acted.append(text)
        return "ok"

    class Quiet:
        name = "test"

        def say(self, text):
            pass

    transcriber = listen.Transcriber()
    transcriber.load()
    mic = ClipMic(clips, listen.BLOCK)
    voice_cli.Microphone = lambda *a, **k: mic
    listen.Microphone = lambda *a, **k: mic
    voice_cli._calibrated = lambda m, s: setattr(s, "threshold", 0.01) or s
    conversation = Conversation(Quiet(), handler=handler, always_on=True)
    conversation.run(voice_cli._hands_free(conversation, transcriber, Quiet()))

    want = [w for _, _, w in SCRIPT if w]
    print("Friday acted on:")
    for a in acted:
        print("  -", a)
    norm = [" ".join(a.lower().replace(".", "").replace("?", "").replace(",", "").split()) for a in acted]
    missing = [w for w in want if not any(w in n or n in w for n in norm)]
    extra = [n for n in norm if not any(w in n or n in w for w in want)]
    print("missing:", missing)
    print("acted on but shouldn't have:", extra)
    return 0 if not missing and not extra else 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
