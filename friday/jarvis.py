"""
Always-on Friday: one process that does everything in the background.

``friday start`` runs the scheduler (reminders, automations, calendar sync)
and the hands-free voice assistant together, so "Friday, ..." works at any
time and reminders are spoken as well as shown. Without a microphone or the
voice extras it keeps running as the scheduler alone.

``friday autostart install`` starts it when you log in (Windows Task
Scheduler); ``friday setup`` checks and prepares everything in one go.
"""

import asyncio
import importlib.util
import logging
import queue
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import typer
from rich.markup import escape
from rich.text import Text

from friday.config import ROOT_DIR
from friday.display import console, show_error, show_info

log = logging.getLogger(__name__)

TASK_NAME = "FridayHub"
OLD_DAEMON_TASK = "FridayHubDaemon"
LOG_PATH = ROOT_DIR / "data" / "logs" / "friday.log"

autostart_app = typer.Typer(help="Start Friday automatically when you log in.", no_args_is_help=True)


def _ok(message: str) -> None:
    console.print(Text("  ✓ ", style="bold green") + Text(message))


def _warn(message: str) -> None:
    console.print(Text("  ! ", style="bold yellow") + Text(message))


# ── Speech from several threads ─────────────────────────────────────────


class SpeechWorker:
    """Owns the speech engine on one thread; ``say`` can be called from any.

    pyttsx3/SAPI objects belong to the thread that made them, and the
    scheduler speaks reminders from its own thread, so every sentence is
    handed to this worker and ``say`` waits until it has been spoken.
    """

    def __init__(self, factory=None):
        self._queue: queue.Queue = queue.Queue()
        self._ready = threading.Event()
        self._factory = factory
        self.name = "starting"
        self._thread = threading.Thread(target=self._run, name="friday-speech", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=30)

    def _run(self) -> None:
        if sys.platform == "win32":
            try:  # COM must be initialised on each thread that uses SAPI
                import comtypes

                comtypes.CoInitialize()
            except Exception:
                pass
        try:
            if self._factory:
                speaker = self._factory()
            else:
                from friday.voice.speech import get_speaker

                speaker = get_speaker()
        except Exception as exc:
            log.info("No speech engine: %s", exc)
            from friday.voice.speech import SilentSpeaker

            speaker = SilentSpeaker()
        self.name = speaker.name
        self._ready.set()
        while True:
            text, done, errors = self._queue.get()
            try:
                speaker.say(text)
            except Exception as exc:
                errors.append(exc)
            finally:
                done.set()

    def say(self, text: str) -> None:
        done, errors = threading.Event(), []
        self._queue.put((text, done, errors))
        done.wait(timeout=120)
        if errors:
            raise errors[0]


# ── The always-on process ──────────────────────────────────────────────


def _log_to_file() -> None:
    """Started without a console (pythonw at log-on): keep a log instead."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    if sys.stdout is None or sys.stderr is None:
        stream = open(LOG_PATH, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - lives as long as the process
        sys.stdout = sys.stdout or stream
        sys.stderr = sys.stderr or stream
        console.file = stream
        # basicConfig ran while stderr was None: that handler can't write, and its
        # "--- Logging error ---" tracebacks ended up in what Friday said.
        for h in list(root.handlers):
            if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler):
                root.removeHandler(h)
        logging.raiseExceptions = False
        hide_console_windows()


def hide_console_windows() -> None:
    """No console window flashes for the commands Friday runs in the background.

    Without a console of its own (pythonw at log-on), every console program
    Friday starts (powershell, tasklist, nvidia-smi...) would pop up a black
    window for a moment. GUI apps (Notepad, Chrome) are not affected.
    """
    if sys.platform != "win32" or getattr(subprocess.Popen, "_friday_hidden", False):
        return
    original = subprocess.Popen.__init__
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    detached = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
    new_console = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)

    def __init__(self, *args, **kwargs):
        flags = kwargs.get("creationflags", 0) or 0
        if not flags & (detached | new_console):
            kwargs["creationflags"] = flags | no_window
        original(self, *args, **kwargs)

    subprocess.Popen.__init__ = __init__
    subprocess.Popen._friday_hidden = True


def start_scheduler(tick_seconds: int = 30, desktop: bool = True) -> threading.Thread:
    """Run the reminder/automation daemon on a background thread."""
    from friday.assistant.daemon import run_forever

    def _run():
        try:
            asyncio.run(run_forever(tick_seconds=tick_seconds, desktop=desktop))
        except Exception:
            log.exception("Scheduler stopped")

    thread = threading.Thread(target=_run, name="friday-scheduler", daemon=True)
    thread.start()
    return thread


BRIEFED_PATH = ROOT_DIR / "data" / "last_start_briefing.txt"


def welcome_lines(now: datetime | None = None) -> list[str]:
    """What to say when Friday comes online: reminders saved for your return, and the
    morning briefing once a day (before noon, when assistant.briefing_on_start is on)."""
    from friday.assistant import extras
    from friday.config import config

    now = now or datetime.now()
    lines = [f"You asked me to remind you to {item}." for item in extras.take_start_reminders()]
    if (config.get("assistant", {}) or {}).get("briefing_on_start", True) and now.hour < 12:
        today = now.date().isoformat()
        try:
            already = BRIEFED_PATH.read_text(encoding="utf-8").strip() == today
        except OSError:
            already = False
        if not already:
            try:
                from friday.assistant.service import Assistant
                from friday.voice.speech import to_speech

                lines.append(to_speech(Assistant().briefing(now=now), limit=500))
                BRIEFED_PATH.parent.mkdir(parents=True, exist_ok=True)
                BRIEFED_PATH.write_text(today, encoding="utf-8")
            except Exception as exc:
                log.info("Start-up briefing failed: %s", exc)
    return [line for line in lines if line]


def _watch_pc(announce) -> None:
    """Low-battery warnings and similar, spoken while Friday runs."""
    try:
        from friday import watchers

        watchers.start(announce)
    except Exception:
        log.exception("Couldn't start the battery watcher")


def _watch_calls(announce) -> None:
    """Announce or answer Phone Link calls when calls.mode is set (Windows)."""
    try:
        from friday.calls import handler

        if handler.start_watching(announce):
            console.print(Text(f"  Watching for phone calls ({handler.mode()} mode).", style="green"))
    except Exception:
        log.exception("Couldn't start watching for calls")


def voice_ready() -> str | None:
    """Why hands-free voice can't run here, or None when it can."""
    missing = [m for m in ("faster_whisper", "sounddevice", "numpy") if not importlib.util.find_spec(m)]
    if missing:
        return f"voice extras missing ({', '.join(missing)}); install with: pip install -e \".[voice]\""
    return None


def ensure_ollama(wait_seconds: float = 20) -> bool:
    """Start the local Ollama server if it isn't running (Windows install path or PATH). True when it's up."""
    import os
    import time
    import urllib.request

    from friday.models import ollama_client

    def up() -> bool:
        try:
            with urllib.request.urlopen(f"{ollama_client.get_host()}/api/version", timeout=2):
                return True
        except OSError:
            return False

    if up():
        return True
    if ollama_client.get_host() != ollama_client.DEFAULT_HOST:
        return False  # a custom OLLAMA_HOST is someone else's server to run
    exe = shutil.which("ollama") or str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe")
    if not Path(exe).exists():
        log.info("Ollama isn't installed; free-form answers won't work")
        return False
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if up():
            return True
        time.sleep(0.5)
    return up()


def run_jarvis(voice: bool = True, speak: bool = True, tick_seconds: int = 30, popups: bool = True) -> None:
    """Scheduler + hands-free voice. Blocks until Ctrl+C."""
    from friday.assistant import notify

    ensure_ollama()  # started at log-on, Friday shouldn't depend on anything else being open
    speaker = SpeechWorker() if speak else None
    start_scheduler(tick_seconds=tick_seconds, desktop=popups)
    console.print(Text("  Scheduler running: reminders, automations and calendar sync.", style="green"))

    reason = None if voice else "voice turned off (--no-voice)"
    reason = reason or voice_ready()
    if reason is None:
        from friday.voice.cli import _hands_free
        from friday.voice.listen import Transcriber, VoiceUnavailable
        from friday.voice.session import Conversation
        from friday.voice.speech import SilentSpeaker

        speaker = speaker or SilentSpeaker()
        conversation = Conversation(speaker, say_out_loud=speak, always_on=True)
        transcriber = Transcriber()

        def ready():
            if speak:  # reminders and briefings are read aloud too, through the same muted speaker
                notify.set_announcer(lambda title, body: conversation.reply(notify.spoken_text(title, body)))
            _watch_calls(conversation.reply)
            _watch_pc(conversation.reply)
            hour = datetime.now().hour
            part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
            try:
                from friday.brain.context import call_me

                name = call_me()
            except Exception:
                name = ""
            conversation.reply(f"Good {part}{', ' + name if name else ''}. I'm online and listening.")
            from friday.voice.winaudio import MUTED_WARNING, mic_muted

            if mic_muted():
                conversation.reply(MUTED_WARNING)
            for line in welcome_lines():
                conversation.reply(line)

        try:
            with console.status(f"[bright_blue]Loading speech model ({transcriber.model_name})...[/]"):
                transcriber.load()
            conversation.run(_hands_free(conversation, transcriber, speaker, ready=ready))
            return
        except VoiceUnavailable as exc:
            reason = str(exc)
        finally:
            notify.set_announcer(None)

    log.warning("Hands-free voice is off: %s", reason)
    announce = speaker.say if speak and speaker is not None else (lambda text: log.info("%s", text))
    _watch_calls(announce)
    _watch_pc(announce)
    show_info(f"Hands-free voice is off: {reason}. Reminders and automations still run.")
    if speak and speaker is not None and speaker.name != "none":
        notify.set_announcer(lambda title, body: speaker.say(notify.spoken_text(title, body)))
    threading.Event().wait()  # keep the scheduler alive until Ctrl+C


def start(
    no_voice: bool = typer.Option(False, "--no-voice", help="Scheduler only, don't listen for \"Friday\""),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Don't speak; print and pop up only"),
    no_popups: bool = typer.Option(False, "--no-popups", help="No desktop popups for reminders"),
    tick: int = typer.Option(10, "--tick", min=5, help="Seconds between scheduler checks (timers are this precise)"),
    orb: bool | None = typer.Option(None, "--orb/--no-orb", help="Show the glowing orb window (default: ui.orb)"),
):
    """Run Friday always-on: say "Friday, ..." any time; reminders and automations run too."""
    if sys.stdout is None or not sys.stdout.isatty():
        _log_to_file()
    from friday.config import config

    if orb is None:
        orb = bool((config.get("ui", {}) or {}).get("orb", False))
    kwargs = dict(voice=not no_voice, speak=not quiet, tick_seconds=tick, popups=not no_popups)
    try:
        if orb and _run_with_orb(kwargs):
            return
        run_jarvis(**kwargs)
    except KeyboardInterrupt:
        console.print()
        show_info("Friday stopped.")


def _run_with_orb(kwargs: dict) -> bool:
    """Friday in the background, the orb window in front. False if no window can open."""
    try:
        from friday.ui.orb import Orb

        window = Orb()
    except Exception as exc:  # no display, or tkinter missing
        log.warning("Can't show the orb: %s", exc)
        show_info(f"Can't show the orb ({exc}); running without it.")
        return False

    def body():
        try:
            run_jarvis(**kwargs)
            log.info("Friday's listening loop ended")
            from friday import flight

            flight.record("stopped", reason="listening loop ended")
        except BaseException:
            log.exception("Friday stopped with an error")
            import traceback

            from friday import flight

            flight.record("crash", trace=traceback.format_exc()[-2000:])
        finally:
            window.root.after(0, window.close)

    threading.Thread(target=body, name="friday-jarvis", daemon=True).start()
    window.run()  # "Quit Friday" in the orb's menu stops Friday
    # Leave at once: tearing down audio streams while another thread still plays can crash Windows' heap.
    import os

    logging.shutdown()
    os._exit(0)


def orb_cmd(
    demo: bool = typer.Option(False, "--demo", help="Just show the orb with pretend levels (nothing listens)"),
    say: str = typer.Option("", "--say", help="Show the orb while Friday says this (English or Hindi)"),
):
    """Show Friday's orb. With --demo it cycles idle/listening/thinking/speaking."""
    from friday.ui.orb import Orb, demo_source

    if demo:
        Orb(source=demo_source()).run()
        return
    window = Orb()
    if say:
        from friday.voice import levels
        from friday.voice.speech import get_speaker

        def speak():
            time.sleep(0.6)
            levels.set_mode("speaking", say)
            try:
                get_speaker().say(say)
            finally:
                levels.set_mode("idle", say)
                time.sleep(1.5)
                window.root.after(0, window.close)

        threading.Thread(target=speak, daemon=True).start()
    window.run()


# ── Start at log-on ────────────────────────────────────────────────────


def launch_command(console_window: bool = False) -> list[str]:
    """Command that runs ``friday start`` with this interpreter (no window on Windows by default)."""
    python = Path(sys.executable)
    if sys.platform == "win32" and not console_window:
        pythonw = python.with_name("pythonw.exe")
        if pythonw.exists():
            python = pythonw
    return [str(python), "-m", "friday", "start"]


def windows_task_command(console_window: bool = False) -> list[str]:
    launch = launch_command(console_window)
    task_run = " ".join(f'"{part}"' if " " in part else part for part in launch)
    return ["schtasks", "/Create", "/SC", "ONLOGON", "/TN", TASK_NAME, "/TR", task_run, "/RL", "LIMITED", "/F"]


def startup_script_path() -> Path:
    import os

    return (Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"
            / "Friday.vbs")


def install_startup_script(console_window: bool = False) -> Path:
    """A tiny script in the user's Startup folder that runs ``friday start`` hidden at log-on (no admin needed)."""
    cmd = " ".join(f'""{part}""' for part in launch_command(console_window))
    path = startup_script_path()
    lines = ['Set sh = CreateObject("WScript.Shell")',
             f'sh.CurrentDirectory = "{ROOT_DIR}"',
             f'sh.Run "{cmd}", {1 if console_window else 0}, False']
    path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return path


def friday_running() -> bool:
    """Whether a ``friday start`` is already running (Windows)."""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "
                              "'-m friday start' } | Measure-Object | Select-Object -ExpandProperty Count"],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        return int(out or 0) > 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def install_autostart(console_window: bool = False, run_now: bool = True) -> tuple[bool, str]:
    """Register ``friday start`` at log-on. Returns (ok, message)."""
    if sys.platform != "win32":
        from friday.assistant.daemon import autostart_instructions

        text = autostart_instructions().replace("daemon run", "start")
        return False, "Automatic install is Windows-only here. To do it yourself:\n" + text
    result = subprocess.run(windows_task_command(console_window), capture_output=True, text=True)
    if result.returncode != 0:
        # Log-on tasks need admin rights on many PCs; the user's own Startup folder doesn't.
        try:
            path = install_startup_script(console_window)
        except OSError as exc:
            return False, f"Task Scheduler refused ({(result.stderr or result.stdout).strip()}) and the Startup "                           f"folder didn't work either: {exc}"
        if run_now and not friday_running():
            subprocess.Popen(launch_command(console_window), cwd=str(ROOT_DIR),
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        return True, (f"Friday starts each time you log in (from {path.parent.name})"
                      + (" and is starting now." if run_now else "."))
    # `friday start` includes the scheduler, so the old daemon-only task would duplicate popups.
    subprocess.run(["schtasks", "/Delete", "/TN", OLD_DAEMON_TASK, "/F"], capture_output=True, text=True)
    if run_now:
        subprocess.run(["schtasks", "/Run", "/TN", TASK_NAME], capture_output=True, text=True)
    return True, "Friday starts in the background each time you log in" + (" (and is starting now)." if run_now else ".")


@autostart_app.command("install")
def autostart_install(
    window: bool = typer.Option(False, "--window", help="Show a console window with what Friday hears and says"),
    no_start: bool = typer.Option(False, "--no-start", help="Don't start it right now"),
):
    """Run `friday start` (voice + reminders) every time you log in."""
    ok, message = install_autostart(console_window=window, run_now=not no_start)
    if not ok:
        (show_error if sys.platform == "win32" else show_info)(message)
        raise typer.Exit(1 if sys.platform == "win32" else 0)
    _ok(message)
    show_info(f"Log: {LOG_PATH}")


@autostart_app.command("uninstall")
def autostart_uninstall():
    """Stop starting Friday at log-on (and stop the running one)."""
    if sys.platform != "win32":
        show_info("Remove the systemd/launchd entry you created for Friday.")
        return
    script = startup_script_path()
    if script.exists():
        script.unlink()
        _ok("Friday no longer starts at log-on.")
        return
    subprocess.run(["schtasks", "/End", "/TN", TASK_NAME], capture_output=True, text=True)
    result = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, text=True)
    if result.returncode != 0:
        show_error((result.stderr or result.stdout).strip())
        raise typer.Exit(1)
    _ok("Friday no longer starts at log-on.")


@autostart_app.command("status")
def autostart_status():
    """Show whether Friday starts at log-on and is running."""
    if sys.platform != "win32":
        show_info("Log-on start is managed by your systemd/launchd entry on this system.")
        return
    result = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME, "/FO", "LIST"], capture_output=True, text=True)
    if result.returncode != 0:
        show_info("Not installed. Run: friday autostart install")
        return
    status = next((line.split(":", 1)[1].strip() for line in result.stdout.splitlines()
                   if line.lower().startswith("status")), "unknown")
    _ok(f"Installed; task status: {status}. Log: {LOG_PATH}")


# ── One-command setup ──────────────────────────────────────────────────


def _step(title: str) -> None:
    console.print(f"\n[bold bright_cyan]{escape(title)}[/]")


def _run_quiet(args: list[str], timeout: int = 900) -> tuple[int, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def setup(
    skip_install: bool = typer.Option(False, "--skip-install", help="Don't pip-install the optional extras"),
    no_autostart: bool = typer.Option(False, "--no-autostart", help="Don't start Friday at log-on"),
    no_mic_test: bool = typer.Option(False, "--no-mic-test", help="Skip the microphone and speaker test"),
):
    """Set up everything: voice, browser, calendar check, AI models, and start at log-on."""
    from friday.config import config

    problems: list[str] = []
    repo = Path(__file__).resolve().parent.parent

    _step("1. Optional features (voice, browser, Google Calendar)")
    extras = {"voice": ("faster_whisper", "sounddevice", "pyttsx3"), "browser": ("playwright",),
              "google": ("google_auth_oauthlib",)}
    missing = [name for name, mods in extras.items() if any(not importlib.util.find_spec(m) for m in mods)]
    if not missing:
        _ok("All installed.")
    elif skip_install:
        _warn(f"Not installed: {', '.join(missing)}")
        problems.append(f'pip install -e ".[{",".join(missing)}]"')
    else:
        target = f"{repo}[{','.join(missing)}]" if (repo / "pyproject.toml").exists() else f"friday-hub[{','.join(missing)}]"
        args = [sys.executable, "-m", "pip", "install"] + (["-e"] if (repo / "pyproject.toml").exists() else []) + [target]
        with console.status(f"[bright_blue]Installing {', '.join(missing)}...[/]"):
            code, out = _run_quiet(args)
        if code == 0:
            _ok(f"Installed {', '.join(missing)}.")
            importlib.invalidate_caches()
        else:
            _warn(f"pip failed: {out.splitlines()[-1] if out else code}")
            problems.append(f'pip install -e ".[{",".join(missing)}]"')

    _step("2. Browser for web research and tasks")
    if importlib.util.find_spec("playwright"):
        with console.status("[bright_blue]Downloading Chromium (one time)...[/]"):
            code, out = _run_quiet([sys.executable, "-m", "playwright", "install", "chromium"])
        if code == 0:
            _ok("Browser ready.")
        elif sys.platform == "win32":
            _ok("Chromium download failed; Friday will use Microsoft Edge instead.")
        else:
            _warn("Chromium download failed.")
            problems.append("friday web setup")
    else:
        _warn("Playwright not installed, so web research and browser tasks are off.")

    _step("3. Voice")
    reason = voice_ready()
    if reason:
        _warn(reason)
        problems.append('pip install -e ".[voice]"')
    else:
        from friday.voice.listen import Transcriber, VoiceUnavailable

        transcriber = Transcriber()
        try:
            with console.status(f"[bright_blue]Downloading speech model {transcriber.model_name}...[/]"):
                transcriber.load()
            _ok(f"Speech model {transcriber.model_name} ready (offline from now on).")
        except VoiceUnavailable as exc:
            _warn(str(exc))
            problems.append("friday voice setup")
        if not no_mic_test:
            code = subprocess.call([sys.executable, "-m", "friday", "voice", "setup"])
            if code != 0:
                problems.append("friday voice setup")

    _step("4. AI model for understanding and answering")
    from friday.models import router as model_router

    try:
        status = asyncio.run(model_router.get_provider_status())
    except Exception as exc:
        status = {}
        log.info("Provider check failed: %s", exc)
    if status.get("ollama", {}).get("available"):
        model = (config.get("models", {}).get("fast", {}) or {}).get("ollama", "qwen3:4b")
        _ok(f"Ollama is running (fast model: {model}; pull it with `ollama pull {model}` if needed).")
    elif status.get("openrouter", {}).get("available"):
        _ok("Using OpenRouter (cloud).")
    else:
        _warn("No AI model reachable. Friday still understands common requests, but free-form questions need "
              "Ollama (https://ollama.com, then `ollama pull qwen3:4b`) or OPENROUTER_API_KEY in .env.")
        problems.append("install Ollama and run: ollama pull qwen3:4b")
    agents = [name for name in ("claude", "codex", "openclaw") if shutil.which(name)]
    if agents:
        _ok(f"Coding agents found: {', '.join(agents)}.")
    else:
        _warn("No coding agent CLI found (claude, codex or openclaw); coding requests won't run.")

    _step("5. Google Calendar")
    from friday.assistant import google_calendar

    try:
        connected = google_calendar.get_provider() is not None
    except Exception:
        connected = False
    if connected:
        _ok("Connected.")
    else:
        show_info("Not connected (optional). See README 'Google Calendar', then: "
                  "friday calendar connect --credentials <file>")

    _step("6. Start at log-on")
    if no_autostart:
        show_info("Skipped. Run `friday start` yourself, or later: friday autostart install")
    else:
        ok, message = install_autostart()
        (_ok if ok else show_info)(message)
        if not ok and sys.platform == "win32":
            problems.append("friday autostart install")

    console.print()
    if problems:
        _warn("Almost there. Still to do: " + "; ".join(dict.fromkeys(problems)))
    else:
        _ok('All set. Say "Friday, what\'s on today?"')


def register(app: typer.Typer) -> None:
    app.command("start")(start)
    app.command("orb")(orb_cmd)
    app.command("setup")(setup)
    app.add_typer(autostart_app, name="autostart")
