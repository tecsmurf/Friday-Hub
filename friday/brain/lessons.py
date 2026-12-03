"""
Learning from experience: Friday's own mistakes and her past sessions.

* **Lessons.** When a request fails ("Sorry, I couldn't...") or the boss corrects
  her ("no, I meant...", "that's wrong"), a lesson is kept for good. Lessons about
  similar requests are put in front of the model next time (see
  :func:`friday.brain.context.build`), so the same mistake isn't repeated.
* **Sessions.** When the boss sends her to sleep, quits, or goes quiet for a while,
  the conversation so far is summarised into one memory, so a later session knows
  what was done and asked before.

All of it is local (SQLite + Ollama). ``friday brain memory`` lists it, and
``friday brain forget`` removes anything wrong.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

_CORRECTION_RE = re.compile(
    r"^(?:no+\b|nope\b|wrong\b|that'?s (?:wrong|not (?:it|right|what i (?:asked|said|meant|wanted)))|"
    r"that is (?:wrong|not)|not (?:that|this)\b|i (?:said|meant|asked|told you)\b|you (?:didn'?t|did not|got it wrong|"
    r"misunderstood|are wrong)|why did you|incorrect\b|you (?:should|were supposed to)\b|i didn'?t (?:ask|say|mean))",
    re.I)
_FAILED_RE = re.compile(
    r"^(?:sorry\b|i couldn'?t|i could not|i can'?t\b|i cannot|i stopped after|i wasn'?t able|i was not able|"
    r"something went wrong|i don'?t have (?:an answer|a way)|i don'?t know how|no app found|"
    r".{0,40}\b(?:isn'?t installed|not installed|no agents? available))", re.I)
IDLE_SUMMARY_SECONDS = 10 * 60


@dataclass
class _Turn:
    request: str
    answer: str
    at: float = field(default_factory=time.monotonic)


_history: list[_Turn] = []
_summarised = 0  # how many turns of _history are already in a session summary
_lock = threading.Lock()


def is_correction(text: str) -> bool:
    return bool(_CORRECTION_RE.match(text.strip()))


def is_failure(answer: str) -> bool:
    return bool(_FAILED_RE.match(answer.strip()))


def _short(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 3].rstrip() + "..."


def observe(request: str, answer: str) -> list[str]:
    """Look at one finished exchange; keep a lesson when it went wrong. Returns the lessons kept."""
    from friday.brain import context as ctx

    kept: list[str] = []
    with _lock:
        previous = _history[-1] if _history else None
        idle = previous is not None and time.monotonic() - previous.at > IDLE_SUMMARY_SECONDS
    if idle:
        summarise_in_background()
    try:
        if previous and is_correction(request):
            lesson = (f"When the boss asked \"{_short(previous.request, 120)}\", I answered "
                      f"\"{_short(previous.answer, 120)}\" and that was wrong. The boss corrected me: "
                      f"\"{_short(request, 160)}\". Do what the correction says for requests like that.")
            ctx.add("lesson", lesson, source="correction")
            kept.append(lesson)
        if answer and is_failure(answer):
            lesson = (f"The request \"{_short(request, 120)}\" failed with \"{_short(answer, 140)}\". "
                      "Next time try a different way (another tool, a direct action, or ask one short question).")
            ctx.add("lesson", lesson, source="failure")
            kept.append(lesson)
        ctx.add_turn(request, answer)
    except Exception as exc:  # memory is a nicety; never break a request over it
        log.debug("Couldn't record a lesson: %s", exc)
    with _lock:
        _history.append(_Turn(request, answer))
        del _history[:-60]
    return kept


def lessons_for(request: str, limit: int = 3) -> list[str]:
    from friday.brain import context as ctx

    try:
        return [m.text for m in ctx.search(request, limit=limit, kinds=("lesson",), min_score=0.45)]
    except Exception:
        return []


def _pending_turns() -> list[_Turn]:
    with _lock:
        return list(_history[_summarised:])


def summarise_session(llm=None) -> str:
    """Fold the turns since the last summary into one 'session' memory. Returns the summary."""
    global _summarised
    turns = _pending_turns()
    if len(turns) < 2:
        return ""
    transcript = "\n".join(f"Boss: {_short(t.request, 200)}\nFriday: {_short(t.answer, 200)}" for t in turns)
    summary = ""
    try:
        summary = (llm or _fast_llm)(
            "Summarise this conversation between the boss and his assistant Friday in at most 3 short sentences: "
            "what he wanted, what got done, what failed. Plain text, no lists.\n\n" + transcript)
    except Exception as exc:
        log.debug("Couldn't summarise the session: %s", exc)
    summary = " ".join((summary or "").split())
    if not summary:  # no model: keep the requests themselves
        summary = "Asked: " + "; ".join(_short(t.request, 60) for t in turns[-6:])
    from datetime import datetime

    from friday.brain import context as ctx

    ctx.add("session", f"Session {datetime.now():%d %b %Y %H:%M}: {summary}", source="session")
    with _lock:
        _summarised = len(_history)
    return summary


def summarise_in_background() -> None:
    threading.Thread(target=summarise_session, name="friday-session-summary", daemon=True).start()


def _fast_llm(prompt: str) -> str:
    import asyncio

    from friday.brain import smart

    return asyncio.run(smart._ask([{"role": "user", "content": prompt + "\n/no_think"}], role="fast", max_tokens=200))


def _reset_for_tests() -> None:
    global _summarised
    with _lock:
        _history.clear()
        _summarised = 0
