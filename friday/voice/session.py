"""
Voice conversations: hear a request, carry it out through ``friday ask``,
say the result.

Two ways to talk:

* push-to-talk (default): press Enter, speak, and Friday stops listening when
  you pause. You can also just type a request at the prompt.
* hands-free (``--wake``): Friday listens in the background and responds when
  a sentence starts with the wake word, e.g. "Friday, what's on today?". Say
  only "Friday" and it answers "Yes?" and listens for the request.
"""

import asyncio
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterator

import click
import typer
from rich.text import Text

from friday.display import console

_FILLERS = r"(?:hey|hi|hello|ok|okay|yo|oh|um|uh|so|and|arre|are|acha|achha|haan|सुनो|अरे|हेलो)"
# Ways Whisper may write "Friday" when it is said as a name.
_WAKE_VARIANTS = ("friday", "fri day", "fry day", "fryday", "frieday", "fridays", "friday's",
                  "फ्राइडे", "फ़्राइडे", "फ्राईडे", "फ्रायडे", "फ्राइडेय", "فرائیڈے")
_EXIT_RE = re.compile(r"^(?:(?:ok(?:ay)?|thanks?|thank you)[, ]+)?(?:goodbye|good bye|bye(?: bye)?|exit|quit|"
                      r"stop listening|that'?s all|that is all|go to sleep|we'?re done|see you(?: later)?)"
                      r"(?:[, ]+(?:friday|thanks?|thank you))?$", re.I)
# "Don't listen" puts Friday to sleep (she ignores everything until "Friday, wake up");
# "quit Friday" / "shut down" ends the always-on Friday for real.
_SLEEP_RE = re.compile(r"^(?:(?:ok(?:ay)?|thanks?|thank you)[, ]+)?(?:(?:please )?(?:don'?t|do not|stop) listen(?:ing)?"
                       r"(?: to me| now)?|go to sleep|sleep(?: now)?|mute yourself|be quiet|shut up|"
                       r"(?:leave me|leave it) (?:alone|now)|go away)(?:[, ]+(?:friday|thanks?|thank you|now))?$", re.I)
_QUIT_RE = re.compile(r"^(?:(?:ok(?:ay)?|thanks?|thank you)[, ]+)?(?:quit|exit|shut ?down|turn (?:yourself )?off|"
                      r"switch (?:yourself )?off|close)(?: yourself| friday| now| the app)*(?:[, ]+friday)?$", re.I)
_WAKE_UP_RE = re.compile(r"^(?:wake up|start listening|listen(?: to me)?(?: again)?|you can listen(?: now)?|"
                         r"i'?m back|i am back|come back|are you (?:there|awake))\b", re.I)
_CANCEL_RE = re.compile(r"^(?:never ?mind|cancel|forget it|nothing)$", re.I)
_REPEAT_RE = re.compile(r"^(?:repeat(?: that| it)?|say (?:that|it) again|what did you (?:just )?say|come again|"
                        r"pardon(?: me)?|sorry\?? what)$", re.I)
# How a command that failed (and printed why) ends.
_STOPS = tuple({SystemExit, click.exceptions.Exit, click.exceptions.Abort, typer.Exit, typer.Abort})
_SLOW_KINDS = ("research", "web_task", "routine", "agent_task", "ticket", "learn", "screen_task")


def wake_pattern(wake_word: str = "friday") -> re.Pattern:
    words = {wake_word.lower().strip()}
    if wake_word.lower().strip() == "friday":
        words.update(_WAKE_VARIANTS)
    alts = "|".join(re.escape(w).replace(r"\ ", r"\s*") for w in sorted(words, key=len, reverse=True))
    return re.compile(rf"^\W*(?:{_FILLERS}\W+){{0,2}}(?:{alts})(?![\w\u0900-\u097f])\W*(.*)$", re.I | re.S)


def split_wake(text: str, wake_word: str = "friday") -> tuple[bool, str]:
    """Whether ``text`` starts with the wake word, and the request after it.

    Only the start counts, so "move my meeting to Friday" doesn't wake it.
    """
    match = wake_pattern(wake_word).match(text.strip())
    if match:
        return True, clean_command(match.group(1))
    # Called by name at the end, set off by a comma: "what's the tech news, Friday?"
    # ("move my meeting to Friday" has no comma, so it doesn't count.)
    words = {wake_word.lower().strip()} | (set(_WAKE_VARIANTS) if wake_word.lower().strip() == "friday" else set())
    alts = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    tail = re.match(rf"^(.+?),\s*(?:{alts})(?![\wऀ-ॿ])\W*$", text.strip(), re.I | re.S)
    if tail and len(tail.group(1).split()) >= 2:
        return True, clean_command(tail.group(1))
    return False, ""


_REFERS_BACK_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|yes|so|please|now)[, ]+)*(?:"
    r"do (?:that|it|this)|(?:search|find|get|answer|tell me|share|show me|check)\s+(?:that|it|this)(?: news| one| question)?|"
    r"did you (?:hear|get) (?:that|me)|(?:that|this) one|answer (?:me|that)|what i (?:said|asked)|"
    r"why (?:are|aren'?t) you (?:still )?(?:listening|answering|replying|doing it)|you heard me"
    r")(?:\W.*)?$", re.I)


def refers_back(request: str) -> bool:
    """True when a request only points at what was said just before ("Friday, search that")."""
    request = (request or "").strip()
    return not request or (len(request.split()) <= 9 and bool(_REFERS_BACK_RE.match(request)))


def strip_wake_anywhere(text: str, wake_word: str = "friday") -> str:
    """Drop the wake word wherever a translation put it ("how is the weather today, Friday?")."""
    words = {wake_word.lower()} | (set(_WAKE_VARIANTS) if wake_word.lower() == "friday" else set())
    alts = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    text = re.sub(rf"(?:,?\s*\b(?:on|hey|hi|o|oh)\s+)?\b(?:{alts})(?![\w\u0900-\u097f]),?", " ", text, flags=re.I)
    return clean_command(text)


def clean_command(text: str) -> str:
    """Tidy a transcript for ``ask``: trim, drop end punctuation, "please"."""
    text = re.sub(r"\s+", " ", text).strip()
    # Whisper writes "6 p.m." / "6 P.M."; the time parser wants "6pm".
    text = re.sub(r"(\d)\s*([ap])\.?\s?m\b\.?", lambda m: f"{m.group(1)}{m.group(2).lower()}m", text, flags=re.I)
    # Whisper hears "todo" as "toto" ("add a toto buy milk"). Toto the band has no article.
    text = re.sub(r"\b(a|my|the|new)\s+toto(s?)\b", r"\1 todo\2", text, flags=re.I)
    text = text.strip(" ,;:-")
    # Devanagari vowel signs aren't \w, so keep that block too (else "हाँ" loses its ending).
    text = re.sub(r"[^\wऀ-ॣ०-ॿ)'\"]+$", "", text).strip()  # end punctuation and stray symbols ("is it? //")
    text = re.sub(r"^(?:and|also|then|and then|oh and)[,\s]+", "", text, flags=re.I)
    text = re.sub(r"^(?:please|can you|could you|would you)\s+", "", text, flags=re.I)
    text = re.sub(r"[,\s]+please$", "", text, flags=re.I)
    return text.strip(" ,")


def is_exit(text: str) -> bool:
    command = clean_command(text)
    return bool(_EXIT_RE.match(command) or _SLEEP_RE.match(command) or _QUIT_RE.match(command))


def is_quit(text: str) -> bool:
    """"Quit Friday", "shut down": end the always-on Friday, not just the conversation."""
    return bool(_QUIT_RE.match(clean_command(text)))


def is_sleep(text: str) -> bool:
    return bool(_SLEEP_RE.match(clean_command(text)))


def is_wake_up(text: str) -> bool:
    return bool(_WAKE_UP_RE.match(clean_command(text)))


_YES_RE = re.compile(r"^(?:friday\W+)?(?:yes|yeah|yep|yup|sure|ok(?:ay)?|go ahead|do it|confirm(?:ed)?|please do|"
                     r"absolutely|of course|affirmative|correct|right)\b", re.I)
_NO_RE = re.compile(r"^(?:friday\W+)?(?:no|nope|nah|don'?t|do not|stop|cancel|never ?mind|negative|wait|hold on)\b",
                    re.I)


def parse_yes_no(text: str) -> bool | None:
    """True for a spoken yes, False for a no, None when unclear."""
    text = clean_command(text or "")
    if _NO_RE.match(text):
        return False
    if _YES_RE.match(text):
        return True
    from friday.voice.language import hindi_yes_no

    return hindi_yes_no(text)


def voice_confirmer(reply: Callable[[str], None], hear: Callable[[], str], attempts: int = 2):
    """A safety confirmer that asks out loud and listens for yes or no.

    Anything other than a clear yes counts as no.
    """
    def confirm(question: str) -> bool:
        reply(f"Should I {question}? Say yes or no.")
        for attempt in range(attempts):
            verdict = parse_yes_no(hear())
            if verdict is not None:
                reply("Okay." if verdict else "Okay, I won't.")
                return verdict
            if attempt + 1 < attempts:
                reply("Sorry, was that a yes or a no?")
        reply("I'll take that as a no.")
        return False

    return confirm


# ── Running a request and building the spoken answer ───────────────────


def _spoken_todos() -> str:
    from friday.assistant import cli as assistant_cli
    from friday.assistant.timeparse import format_when

    todos = assistant_cli._assistant().store.list_todos()
    if not todos:
        return "Your todo list is empty."
    items = [t.title + (f", due {format_when(t.due)}" if t.due else "") for t in todos[:5]]
    more = f" and {len(todos) - 5} more" if len(todos) > 5 else ""
    noun = "todo" if len(todos) == 1 else "todos"
    return f"You have {len(todos)} {noun}: " + "; ".join(items) + more + "."


def handle(text: str, understand=None, run_intent=None, say: Callable[[str], None] | None = None) -> str:
    """Carry out one request; return what Friday should say about it.

    Output is still printed as usual; it's also recorded so the spoken reply
    can be built from it.
    """
    from friday.assistant import cli as assistant_cli
    from friday.voice.speech import to_speech

    if understand is None:
        from friday.assistant.intent import understand
    run_intent = run_intent or assistant_cli.run_intent

    intent = asyncio.run(understand(text, use_llm=True))
    from friday import flight

    flight.record("understood", kind=intent.kind, title=intent.title, action=intent.action)
    if say and intent.kind in _SLOW_KINDS:
        say("On it. This may take a minute.")

    console.record = True
    console.export_text(clear=True)  # drop anything recorded earlier
    try:
        run_intent(intent, text)
    except _STOPS:
        pass  # a failed action already printed why, and that becomes the reply
    except KeyboardInterrupt:
        return "Stopped."
    finally:
        printed = drop_tracebacks(console.export_text(clear=True))
        console.record = False

    if intent.kind == "list_todos":
        return _spoken_todos()
    if intent.kind in ("agenda", "briefing"):
        return to_speech(printed, limit=600)
    if intent.kind in ("shortcut", "plan_day", "help", "updates", "learn", "build_app"):
        return to_speech(printed, limit=800) or "Done."
    if intent.kind in ("news", "note_find", "recap"):
        return to_speech(printed, limit=600) or "Done."
    if intent.kind == "ticket":
        return to_speech(printed, limit=500) or "Done."
    if intent.kind == "chat":
        return to_speech(printed, limit=500) or "Sorry, I don't have an answer for that."
    return to_speech(printed) or "Done."


_NOISE_LINE_RE = re.compile(
    r"^\s*(?:--- Logging error ---|Traceback \(most recent call last\)|File \"|Message: |Arguments: |\^+\s*$|"
    r"[A-Za-z_.]+(?:Error|Exception|Warning): |\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ (?:DEBUG|INFO|WARNING|ERROR) )"
)
_EXCEPTION_LINE_RE = re.compile(r"^[A-Za-z_.]*(?:Error|Exception|Interrupt|Exit)\b:?")
_SPINNER_RE = re.compile(r"[⠀-⣿] [^\n⠀-⣿]*?\.\.\.")


def drop_tracebacks(printed: str) -> str:
    """Remove Python tracebacks and log lines that slipped into captured output.

    Nothing from Python's internals should ever be spoken or shown in the orb.
    A traceback's code lines (indented under its ``File "..."`` lines) go too.
    """
    # Spinner frames ("⠋ Checking the weather...") share a line with what was printed under them.
    printed = _SPINNER_RE.sub("\n", printed)
    out, in_trace, in_args = [], False, False
    for line in printed.splitlines():
        stripped = line.strip()
        if in_args:  # a long "Arguments: (...)" wraps over several lines
            in_args = not stripped.endswith(")")
            continue
        if stripped.startswith("--- Logging error ---"):
            in_trace = "logging"  # ends at its "Arguments: ..." line
            continue
        if stripped.startswith("Traceback (most recent call last)") and in_trace != "logging":
            in_trace = "traceback"  # ends at the exception line
            continue
        if in_trace:
            if stripped.startswith("Arguments: "):
                in_trace, in_args = False, not stripped.endswith(")")
            elif in_trace == "traceback" and _EXCEPTION_LINE_RE.match(stripped):
                in_trace = False
            continue
        if _NOISE_LINE_RE.match(line):
            continue
        out.append(line)
    return "\n".join(out)


@dataclass
class Conversation:
    """One voice session. ``listen`` returns the next request (or None)."""

    speaker: object
    say_out_loud: bool = True
    handler: Callable[..., str] | None = None  # default: handle()
    always_on: bool = False  # "goodbye" goes back to waiting instead of ending
    last_answer: str = ""
    # Set by a barge-in: the request being worked on is dropped (its answer is never spoken).
    interrupt: threading.Event = field(default_factory=threading.Event)
    # "Don't listen": everything is ignored until "Friday, wake up".
    sleeping: bool = False
    _task: int = 0

    def reply(self, message: str) -> None:
        from friday.voice import language, levels
        from friday.voice.speech import STOP

        if STOP.is_set():
            return  # interrupted: don't talk over the boss

        if message and language.current() == "hi" and language.replies_in_hindi():
            message = language.to_hindi(message)
        console.print(Text(f"  Friday: {message}", style="bright_cyan"))
        levels.set_mode("speaking", message)
        if self.say_out_loud and message:
            try:
                self.speaker.say(message)
            except Exception as exc:  # speech is a nicety; never lose the session over it
                console.print(Text(f"  (couldn't speak: {exc})", style="dim"))
        levels.set_mode("idle", message)

    def go_to_sleep(self) -> None:
        from friday.voice import levels

        self.reply("Okay, I've stopped listening. Say \"Friday, wake up\" when you need me.")
        self.sleeping = True
        from friday.brain import lessons

        lessons.summarise_in_background()
        levels.set_mode("idle", 'Not listening. Say "Friday, wake up".')

    def take(self, text: str) -> bool:
        """Handle one heard/typed request. Returns False to end the session."""
        command = clean_command(text)
        if not command:
            return True
        if self.sleeping:
            if not is_wake_up(command):
                return True  # asleep: not listening to anything but "Friday, wake up"
            self.sleeping = False
            self.reply("I'm back, boss. What do you need?")
            return True
        if is_quit(command):
            if self.always_on:
                from friday.brain import lessons

                try:
                    lessons.summarise_session()
                except Exception:
                    pass
            self.reply("Goodbye, boss. Friday is shutting down." if self.always_on else "Goodbye.")
            return False
        if is_sleep(command) and self.always_on:
            self.go_to_sleep()
            return True
        if is_exit(command):
            if self.always_on:
                self.reply("Okay. Say Friday when you need me.")
                return True
            self.reply("Goodbye.")
            return False
        if is_wake_up(command) and self.always_on:
            self.reply("I'm here, boss.")
            return True
        if _CANCEL_RE.match(command):
            self.reply("Okay.")
            return True
        if _REPEAT_RE.match(command.rstrip("?")):
            self.reply(self.last_answer or "I haven't said anything yet.")
            return True
        from friday.voice.speech import STOP

        STOP.clear()  # a new request: she may talk again
        self.interrupt.clear()
        console.print(Text(f"  You: {command}", style="bold"))
        from friday import flight

        flight.record("request", text=command)
        started = time.monotonic()
        from friday.voice import levels

        levels.set_mode("thinking", command)
        self._task += 1
        task = self._task
        result: dict = {}

        def say(message: str) -> None:  # progress lines ("On it...") only while this request is current
            if task == self._task:
                self.reply(message)

        def work() -> None:
            try:
                result["answer"] = (self.handler or handle)(command, say=say)
            except Exception as exc:
                import traceback

                from friday import flight as _flight

                _flight.record("error", where="request", text=command, error=repr(exc),
                               trace=traceback.format_exc()[-1500:])
                result["answer"] = f"Sorry, something went wrong: {exc}"

        worker = threading.Thread(target=work, name=f"friday-request-{task}", daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(0.1)
            if self.interrupt.is_set():  # "Friday!" mid-task: leave it running in the background, unheard
                flight.record("interrupted", text=command, seconds=time.monotonic() - started)
                from friday.screen import agent as screen_agent

                screen_agent.stop("you called me")  # but never keep driving the mouse while you talk to her
                self._task += 1
                levels.set_mode("listening", "Yes, boss?")
                return True
        answer = result.get("answer", "")
        flight.record("answer", text=answer, seconds=time.monotonic() - started)
        self.last_answer = answer
        self.reply(answer)
        if self.always_on:  # learn from what just happened (failures, corrections, the session so far)
            from friday.brain import lessons

            threading.Thread(target=lessons.observe, args=(command, answer), name="friday-learn",
                             daemon=True).start()
        return True

    def run(self, requests: Iterator[str]) -> None:
        for text in requests:
            if not self.take(text):
                return
