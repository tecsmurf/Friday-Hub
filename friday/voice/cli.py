"""
Voice CLI: ``friday voice`` (talk to Friday), ``friday voice say``,
``friday voice status`` and ``friday voice setup``.
"""

import logging
import time
from typing import Iterator

import typer
from rich.markup import escape
from rich.text import Text

from friday.display import console, show_error, show_info

log = logging.getLogger(__name__)

voice_app = typer.Typer(
    help="Talk to Friday: speak a request and hear the answer (offline speech, optional wake word).",
    invoke_without_command=True,
)


def _fail(message: str, code: int = 1):
    show_error(message)
    raise typer.Exit(code)


def _ok(message: str) -> None:
    console.print(Text("  ✓ ", style="bold green") + Text(message))


def _settings():
    from friday.voice.listen import ListenSettings

    return ListenSettings.from_config()


def _wake_word() -> str:
    from friday.config import config

    return str((config.get("voice", {}) or {}).get("wake_word") or "friday")


def _clock() -> float:
    import time

    return time.monotonic()


def _follow_up_mode() -> str:
    """"questions": no "Friday" needed only right after she asked something; "always": after every answer."""
    from friday.config import config

    return str((config.get("voice", {}) or {}).get("follow_up_mode") or "questions").lower()


def _follow_up_seconds() -> float:
    from friday.config import config

    return float((config.get("voice", {}) or {}).get("follow_up_seconds", 5) or 0)


def _calibrated(mic, settings):
    from friday.voice.listen import calibrate

    if not settings.threshold:
        console.print(Text("  Measuring background noise, stay quiet for a moment...", style="dim"))
        settings.threshold = calibrate(mic.blocks())
    return settings


def _hear(mic, transcriber, settings, once=True) -> Iterator[str]:
    from friday.voice.listen import utterances

    for audio in utterances(mic.blocks(), settings, once=once):
        mic.last_audio = audio  # for the voice check (only the boss's voice counts)
        with console.status("[bright_blue]Understanding...[/]", spinner="dots"):
            text = transcriber.transcribe(audio)
        if text:
            yield text
        elif once:
            yield ""


def _song_request(transcriber, audio, request: str, wake: str) -> str:
    """"Play <song>": hear the song name again with real song titles as a hint (Darkhast, not "the cast")."""
    import re

    if audio is None or not re.search(r"(?i)\b(?:play|put on|start playing|song|gaana)\b", request or ""):
        return request
    try:
        with console.status("[bright_blue]Catching the song name...[/]", spinner="dots"):
            again = transcriber.transcribe_song(audio)
    except Exception as exc:
        log.debug("Song re-transcription failed: %s", exc)
        return request
    from friday.voice.session import split_wake

    woke, better = split_wake(again, wake)
    better = better if woke else again
    if better and re.search(r"(?i)\b(?:play|put on|start playing|song|gaana)\b", better):
        if better != request:
            log.info("Song request heard again: %r -> %r", request, better)
        return better
    return request


def _owner_voice(audio, heard: str) -> bool:
    """Is this the boss speaking? Other voices are ignored once the boss has enrolled."""
    from friday.voice import speaker_id

    ok, score = speaker_id.is_owner(audio)
    if not ok:
        from friday.voice import levels

        console.print(Text(f"  (ignored, not the boss's voice {score}: {heard})", style="dim"))
        log.info("Ignored a voice that isn't the boss's (score %.3f): %s", score, heard)
        from friday import flight

        flight.record("not_the_boss", text=heard, score=score)
        levels.set_mode("listening", "That didn't sound like the boss, so I ignored it.")
    return ok


def _push_to_talk(conversation, transcriber, typed_only: bool) -> Iterator[str]:
    """Enter = speak; any typed text is used as the request; q quits."""
    from friday.voice.listen import Microphone

    hint = "Type a request (q to quit)" if typed_only else "Press Enter and speak, or type a request (q to quit)"
    mic = None if typed_only else Microphone()
    settings = _settings()
    if mic:  # measure the room now, not after Enter when you're already talking
        with mic:
            _calibrated(mic, settings)
    while True:
        try:
            typed = console.input(f"\n[bright_cyan]{hint}:[/] ").strip()
        except EOFError:
            return
        if typed.lower() in ("q", "quit", "exit"):
            conversation.reply("Goodbye.")
            return
        if typed or typed_only:
            yield typed
            continue
        with mic:
            mic.flush()
            console.print(Text("  Listening...", style="bold bright_blue"))
            heard = next(_hear(mic, transcriber, settings, once=True), "")
        if not heard:
            console.print(Text("  I didn't catch anything.", style="yellow"))
            continue
        yield heard


def _is_echo(heard: str, speaking_now: str) -> bool:
    """True when what the mic caught is mostly Friday's own sentence coming out of the speakers."""
    import re

    said = set(re.findall(r"\w+", (speaking_now or "").lower()))
    words = [w for w in re.findall(r"\w+", (heard or "").lower()) if w != "friday"]
    return bool(words) and sum(w in said for w in words) / len(words) >= 0.7


def _hands_free(conversation, transcriber, speaker, ready=None) -> Iterator[str]:
    """Listen continuously; act on sentences that start with the wake word.

    While a request runs, the microphone is muted, except when Friday asks
    a yes/no safety question, which is asked and answered out loud.
    ``ready`` (optional) is called once the microphone is listening.
    """
    import queue
    import threading

    from friday.voice.listen import Microphone
    from friday.voice.session import is_exit, split_wake, voice_confirmer
    from friday.web.safety import set_confirmer

    wake = _wake_word()
    settings = _settings()
    mic = Microphone()
    follow_up = _follow_up_seconds()

    # Don't let Friday hear its own voice. The lock keeps speech from
    # several threads (e.g. reminders from the background scheduler) in turn.
    original_say = speaker.say
    speaking = threading.Lock()

    last_said = {"text": "", "at": 0.0}

    def say_muted(text: str) -> None:
        with speaking:
            was_muted = mic.muted
            mic.muted = True
            try:
                original_say(text)
            finally:
                mic.flush()
                mic.muted = was_muted
                last_said.update(text=text, at=time.monotonic())

    speaker.say = say_muted

    def hear_once() -> str:
        was_muted = mic.muted
        mic.flush()
        mic.muted = False
        try:
            return next(_hear(mic, transcriber, settings, once=True), "")
        finally:
            mic.muted = was_muted

    previous = set_confirmer(voice_confirmer(conversation.reply, hear_once))
    # Barge-in: while Friday talks or works, the mic still feeds a side queue; "Friday ..." heard there
    # stops her voice, drops the current request and makes the new one next.
    pending: list[str] = []
    hearing = threading.Lock()
    plain_transcribe = transcriber.transcribe

    def transcribe(audio):
        with hearing:
            return plain_transcribe(audio)

    transcriber.transcribe = transcribe
    plain_fast = getattr(transcriber, "transcribe_fast", plain_transcribe)

    def enrol_voice() -> None:
        """Five sentences read out loud: the boss's voiceprint."""
        from friday.voice import levels, speaker_id
        from friday.voice.listen import utterances

        samples = []
        conversation.reply("Okay boss, I'll learn your voice. Read each sentence after I say it.")
        for n, sentence in enumerate(speaker_id.ENROL_SENTENCES, 1):
            conversation.reply(f"Sentence {n}: {sentence}")
            mic.flush()
            mic.muted = False
            levels.set_mode("listening", f"Say: {sentence}")
            try:
                audio = next(utterances(mic.blocks(), settings, once=True), None)
            finally:
                mic.muted = True
            if audio is not None:
                samples.append(audio)
        try:
            result = speaker_id.enrol(samples)
        except Exception as exc:
            conversation.reply(f"I couldn't learn your voice: {exc}")
            return
        log.info("Voice enrolled: %s", result)
        conversation.reply("Got it. From now on I only follow your voice. "
                           "Say \"Friday, listen to everyone\" to turn that off.")

    def dictate(req) -> None:
        """Type what's said into Notepad until "stop dictation"."""
        import dataclasses
        import time

        from friday.voice import dictation, levels
        from friday.voice.listen import utterances

        session = dictation.Session(req)
        try:
            where = session.start()
        except Exception as exc:
            conversation.reply(f"I couldn't start dictation: {exc}")
            return
        conversation.reply(f"Writing in {where}. Go ahead, and say stop dictation when you're done.")
        fast = dataclasses.replace(settings, silence_seconds=min(settings.silence_seconds, 0.45), max_seconds=12.0)
        mic.flush()
        mic.muted = False
        levels.set_mode("listening", "Dictating... say \"stop dictation\" to finish")
        try:
            for audio in utterances(mic.blocks(), fast, once=False):
                heard_at = time.monotonic()
                with hearing:
                    text = plain_fast(audio)
                if not text:
                    continue
                woke, rest = split_wake(text, wake)
                if dictation.is_stop(text) or (woke and (not rest or dictation.is_stop(rest))):
                    break
                session.write(text, heard_at=heard_at)
                console.print(Text(f"  (typed: {text})", style="dim"))
                levels.set_mode("listening", f"Typed: {text[:70]}")
        finally:
            mic.muted = True
        from friday import flight

        flight.record("dictation", phrases=len(session.typed), words=len("".join(session.typed).split()),
                      avg_latency=(sum(session.latencies) / len(session.latencies)) if session.latencies else None)
        if session.latencies:
            log.info("Dictation: %d phrases, typed %.2fs (avg) after each pause", len(session.latencies),
                     sum(session.latencies) / len(session.latencies))
        conversation.reply(session.finish())
    mic.side = queue.Queue()

    def barge_in() -> None:
        from friday.voice import levels
        from friday.voice.listen import utterances
        from friday.voice.speech import stop_speaking

        def side_blocks():
            while True:
                yield mic.side.get()

        for audio in utterances(side_blocks(), settings, once=False):
            if not mic.muted or conversation.sleeping:
                continue
            try:
                heard = transcribe(audio)
            except Exception:
                continue
            woke, request = split_wake(heard or "", wake)
            if not woke and getattr(transcriber, "last_original", ""):
                woke, request = split_wake(transcriber.last_original, wake)[0], ""
            if not woke or _is_echo(heard, levels.snapshot().get("text", "")):
                continue
            if not _owner_voice(audio, heard):
                continue
            console.print(Text(f"  (interrupted: {heard})", style="yellow"))
            pending.append(request)
            stop_speaking()
            conversation.interrupt.set()

    try:
        with mic:
            _calibrated(mic, settings)
            threading.Thread(target=barge_in, name="friday-barge-in", daemon=True).start()
            console.print(Text(f'  Listening for "{wake.title()}"... (Ctrl+C to stop)', style="bold bright_blue"))
            if ready:
                ready()
            follow_until = 0.0
            unwoken = None
            from friday.voice.session import refers_back

            for text in _hear(mic, transcriber, settings, once=False):
                if time.monotonic() - last_said["at"] < 6 and _is_echo(text, last_said["text"]):
                    console.print(Text(f"  (my own voice, ignored: {text})", style="dim"))
                    continue  # the tail of her own sentence from the speakers
                woke, request = split_wake(text, wake)
                from friday import flight

                flight.record("heard", text=text, for_me=bool(woke), asleep=conversation.sleeping)
                if not woke and getattr(transcriber, "last_original", "") and text != transcriber.last_original:
                    # Hindi: the translation may move "Friday" ("how is the weather today, Friday?"),
                    # so look for the wake word in what was actually said.
                    from friday.voice.session import strip_wake_anywhere

                    if split_wake(transcriber.last_original, wake)[0]:
                        woke, request = True, strip_wake_anywhere(text, wake)
                if not woke and _clock() <= follow_until and not conversation.sleeping:
                    # A follow-up right after Friday answered doesn't need the wake word.
                    from friday.voice.session import clean_command

                    woke, request = True, clean_command(text)
                follow_until = 0.0
                if not woke:
                    console.print(Text(f"  (heard: {text})", style="dim"))
                    if conversation.sleeping:
                        continue  # asleep: don't even show what was heard
                    from friday.voice import levels

                    levels.set_mode("listening", f'Heard "{text[:60]}". Start with "Friday" so I know it\'s for me.')
                    unwoken = (text, _clock())
                    continue
                # "Can you share the tech news?" ... "Friday, do that": the request was the sentence before.
                if unwoken and _clock() - unwoken[1] <= 25 and refers_back(request):
                    from friday.voice.session import clean_command

                    request = clean_command(unwoken[0])
                unwoken = None
                if not request and conversation.sleeping:
                    continue  # "Friday" alone doesn't wake her; "Friday, wake up" does
                if not request:
                    from friday.voice import language

                    language.set_current("en", "")  # "Friday" alone tells nothing about the language
                    conversation.reply("Yes?")
                    request = next(_hear(mic, transcriber, settings, once=True), "")
                    if not request:
                        continue
                if not _owner_voice(getattr(mic, "last_audio", None), request):
                    continue
                request = _song_request(transcriber, getattr(mic, "last_audio", None), request, wake)
                mic.muted = True  # ignore the room while Friday works on it (except "Friday!")
                try:
                    yield request
                finally:
                    mic.flush()
                    mic.muted = False
                while pending:  # she was interrupted: the new request comes first
                    from friday.voice.speech import STOP

                    request = pending.pop()
                    pending.clear()
                    STOP.clear()
                    conversation.interrupt.clear()
                    if not request:
                        conversation.reply("Yes, boss?")
                        request = next(_hear(mic, transcriber, settings, once=True), "")
                        if not request:
                            break
                    mic.muted = True
                    try:
                        yield request
                    finally:
                        mic.flush()
                        mic.muted = False
                from friday.voice import dictation as _dictation

                from friday.voice import speaker_id as _speaker_id

                if _speaker_id.take_enrol_request():
                    enrol_voice()
                    mic.flush()
                    mic.muted = False
                dictation_request = _dictation.take_request()
                if dictation_request:
                    dictate(dictation_request)
                    mic.flush()
                    mic.muted = False
                asked_back = (conversation.last_answer or "").rstrip().endswith("?")
                if (follow_up > 0 and not conversation.sleeping and not is_exit(request)
                        and (asked_back or _follow_up_mode() == "always")):
                    # Allow for the follow-up being spoken and transcribed before we see it.
                    follow_until = _clock() + follow_up + settings.max_seconds / 2
                console.print(Text(f'  Listening for "{wake.title()}"...', style="dim"))
    finally:
        set_confirmer(previous)


@voice_app.callback()
def voice(
    ctx: typer.Context,
    wake: bool = typer.Option(False, "--wake", "-w", help='Hands-free: respond whenever you say "Friday, ..."'),
    typed: bool = typer.Option(False, "--type", "-t", help="Type requests instead of speaking (replies are spoken)"),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Don't speak replies, only print them"),
):
    """Talk to Friday. Press Enter and speak; Friday answers out loud."""
    if ctx.invoked_subcommand is not None:
        return
    from friday.voice.listen import Transcriber, VoiceUnavailable
    from friday.voice.session import Conversation
    from friday.voice.speech import SilentSpeaker, get_speaker

    if wake and typed:
        _fail("Choose either --wake or --type.", code=2)
    speaker = SilentSpeaker() if quiet else get_speaker()
    if not quiet and speaker.name == "none":
        show_info("No speech engine found, so replies are printed only. See `friday voice status`.")
    conversation = Conversation(speaker, say_out_loud=not quiet)
    transcriber = None if typed else Transcriber()

    try:
        if transcriber:
            with console.status(f"[bright_blue]Loading speech model ({transcriber.model_name})...[/]"):
                transcriber.load()
        requests = (_hands_free(conversation, transcriber, speaker) if wake
                    else _push_to_talk(conversation, transcriber, typed_only=typed))
        conversation.reply("Hi, I'm listening." if not typed else "Hi, what can I do for you?")
        conversation.run(requests)
    except VoiceUnavailable as exc:
        _fail(f"{exc}\n  You can still type to Friday with: friday voice --type")
    except KeyboardInterrupt:
        console.print()
        conversation.reply("Goodbye.")


@voice_app.command("say")
def say_cmd(text: list[str] = typer.Argument(..., help="What Friday should say")):
    """Say something out loud (checks that speech output works)."""
    from friday.voice.speech import get_speaker

    speaker = get_speaker()
    if speaker.name == "none":
        _fail("No speech engine found. Install one with: pip install -e \".[voice]\"")
    try:
        speaker.say(" ".join(text))
    except Exception as exc:
        _fail(f"Speech failed ({speaker.name}): {exc}")


@voice_app.command("status")
def status_cmd():
    """Show which speech engines, model and microphones Friday will use."""
    import importlib.util

    from friday.config import config
    from friday.voice.listen import Microphone
    from friday.voice.speech import get_speaker

    cfg = config.get("voice", {}) or {}

    def have(module: str) -> str:
        return "[green]installed[/]" if importlib.util.find_spec(module) else "[red]missing[/]"

    console.print("[bold bright_cyan]Voice[/]\n")
    console.print(f"  [cyan]Speech output:[/] {escape(get_speaker().name)} (setting: {escape(str(cfg.get('tts_engine', 'auto')))})")
    console.print(f"  [cyan]Speech recognition:[/] faster-whisper {have('faster_whisper')}, "
                  f"model {escape(str(cfg.get('stt_model', 'base.en')))}")
    console.print(f"  [cyan]Microphone support:[/] sounddevice {have('sounddevice')}")
    console.print(f"  [cyan]Wake word:[/] {escape(_wake_word())}")
    from friday.voice.winaudio import mic_muted

    muted = mic_muted()
    if muted is not None:
        console.print(f"  [cyan]Windows microphone:[/] {'[red]MUTED[/]' if muted else '[green]on[/]'}")
    mics = Microphone.devices()
    if mics:
        console.print("  [cyan]Microphones:[/]")
        for name in mics:
            console.print(f"    {escape(name)}")
    if not importlib.util.find_spec("faster_whisper") or not importlib.util.find_spec("sounddevice"):
        show_info('Install voice support with: pip install -e ".[voice]"  then run: friday voice setup')


@voice_app.command("setup")
def setup_cmd(
    seconds: float = typer.Option(3.0, "--seconds", help="How long to test the microphone"),
):
    """Download the speech model, test the microphone and the voice."""
    import numpy as np

    from friday.voice.listen import Microphone, Transcriber, VoiceUnavailable, calibrate, rms
    from friday.voice.speech import get_speaker

    try:
        transcriber = Transcriber()
        with console.status(f"[bright_blue]Downloading/loading speech model {transcriber.model_name}...[/]"):
            transcriber.load()
        _ok(f"Speech model {transcriber.model_name} is ready (works offline from now on).")

        from friday.voice.winaudio import MUTED_WARNING, mic_muted

        if mic_muted():
            show_info(MUTED_WARNING)
        mic = Microphone()
        with mic:
            noise = calibrate(mic.blocks())
            console.print(Text(f"  Say something for {seconds:.0f} seconds...", style="bold bright_blue"))
            mic.flush()
            blocks = []
            for block in mic.blocks():
                blocks.append(block)
                if len(blocks) * len(block) >= seconds * 16_000:
                    break
        audio = np.concatenate(blocks)
        peak = max(rms(b) for b in blocks)
        if peak < noise:
            show_info("That sounded like silence. Check the microphone, or pick one with voice.mic_device "
                      "(see `friday voice status`).")
        else:
            _ok("Microphone works.")
            heard = transcriber.transcribe(audio)
            show_info(f"I heard: {heard or '(nothing clear)'}")
    except VoiceUnavailable as exc:
        _fail(str(exc))

    try:  # natural English and Hindi voices (free, local, ~60 MB each)
        from friday.voice.speech import PiperSpeaker

        with console.status("[bright_blue]Downloading Friday's English and Hindi voices...[/]"):
            PiperSpeaker(download=True)
        _ok("Friday's voices are ready (English and Hindi).")
    except Exception as exc:
        show_info(f"Natural voices unavailable ({exc}); using the system voice.")
    speaker = get_speaker()
    if speaker.name == "none":
        show_info("No speech engine found, so Friday will reply in text only.")
        return
    speaker.say("Voice is set up. Say Friday, then what you need.")
    _ok(f"Speech output works ({speaker.name}). Try: friday voice")


def register(app: typer.Typer) -> None:
    app.add_typer(voice_app, name="voice")


@voice_app.command("monitor")
def monitor_cmd(
    lines: int = typer.Option(40, "--lines", "-n", help="How many recent events to show"),
    follow: bool = typer.Option(False, "--follow", "-f", help="Keep showing new events"),
):
    """What Friday heard and did: requests, how she understood them, answers, errors."""
    import time

    from friday import flight

    for e in flight.recent(lines):
        console.print(escape(flight.describe(e)))
    if not follow:
        return
    seen = flight.EVENTS_PATH.stat().st_size if flight.EVENTS_PATH.exists() else 0
    while True:
        time.sleep(1)
        size = flight.EVENTS_PATH.stat().st_size if flight.EVENTS_PATH.exists() else 0
        if size > seen:
            with open(flight.EVENTS_PATH, encoding="utf-8") as f:
                f.seek(seen)
                for line in f:
                    try:
                        import json

                        console.print(escape(flight.describe(json.loads(line))))
                    except ValueError:
                        pass
            seen = size
