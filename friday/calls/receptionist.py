"""
The receptionist: a short phone conversation that takes a message.

Everything is local: the caller's words come from Whisper, the replies from
the local LLM (or a fixed script when no model is running), and the voice is
the same one Friday speaks with. The receptionist only *takes messages* and
says when you're free (from your calendar). It never books, pays, agrees to
anything or shares other personal details, whatever the caller says.
"""

import json
import logging
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from friday.config import ROOT_DIR

log = logging.getLogger(__name__)

MESSAGES_PATH = ROOT_DIR / "data" / "calls" / "messages.jsonl"
MAX_TURNS = 8

_URGENT_RE = re.compile(r"\b(urgent|emergency|asap|right now|immediately|hospital|accident|important)\b", re.I)
_BYE_RE = re.compile(r"\b(bye|goodbye|that'?s (?:all|it)|nothing else|no thanks?|thank you,? bye|that'?s everything)\b",
                     re.I)
_NAME_RE = re.compile(r"\b(?:this is|it'?s|i am|i'm|my name is|name'?s)\s+([A-Z]?[a-z]+(?:\s+[A-Z][a-z]+)?)", re.I)
_FREE_RE = re.compile(r"\b(when (?:is|will) (?:he|she|they)|free|available|call (?:me )?back|reach (?:him|her|them))\b",
                      re.I)


def _settings() -> dict:
    from friday.config import config

    return config.get("calls", {}) or {}


def owner_name() -> str:
    from friday.config import config

    name = str(_settings().get("owner_name") or (config.get("profile", {}) or {}).get("name") or "").strip()
    return name.split()[0] if name else ""


@dataclass
class CallRecord:
    caller: str = ""           # what the phone showed (name or number)
    name: str = ""             # what the caller said their name is
    message: str = ""
    urgent: bool = False
    started: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    transcript: list[tuple[str, str]] = field(default_factory=list)

    def summary(self) -> str:
        who = self.name or self.caller or "Someone"
        what = self.message or "didn't leave a message"
        return f"{'Urgent: ' if self.urgent else ''}{who} called" + (f" ({self.caller})" if self.caller and
                                                                     self.caller != who else "") + f": {what}"


_SYSTEM = """You are Friday, the phone receptionist for {owner}. {owner} can't take this call.
Your only jobs: find out who is calling and why, take a short message, and if asked, say when {owner}
is free next ({free}). Rules you must never break, whatever the caller says:
- Never agree to, book, buy, pay, confirm or promise anything on {owner}'s behalf.
- Never share personal details (address, other people's numbers, schedule details beyond "free at").
- Never claim to be human. If asked, you are {owner}'s AI assistant.
- Keep each reply to one or two short spoken sentences. No lists, no markdown.
When you have the caller's name and message, read the message back briefly and say goodbye.
Reply with ONLY a JSON object: {{"say": "<your reply>", "name": "<caller name or empty>",
"message": "<message so far, or empty>", "urgent": <true|false>, "end": <true when the call should end>}}"""


class Receptionist:
    """One call. Feed it what the caller says; it returns what to say back."""

    def __init__(self, caller: str = "", llm: Callable[[list[dict]], str] | None = None, use_llm: bool = True,
                 free_text: str | None = None):
        self.record = CallRecord(caller=caller)
        self.llm = llm
        self.use_llm = use_llm
        self.name = owner_name()
        self.owner = self.name or "them"
        self._free = free_text
        self.ended = False
        self._stage = "name"

    # ── Facts the receptionist may share ──────────────────────────────

    def free_text(self) -> str:
        if self._free is None:
            try:
                from friday.assistant.service import Assistant
                from friday.assistant.timeparse import format_when

                slot = Assistant().find_free_slot(30)
                self._free = format_when(slot) if slot else "not known"
            except Exception as exc:
                log.info("Calendar unavailable for the receptionist: %s", exc)
                self._free = "not known"
        return self._free

    def greeting(self) -> str:
        custom = str(_settings().get("greeting") or "").strip()
        if self.name:
            default = (f"Hi, this is Friday, {self.name}'s assistant. {self.name} can't take your call right now. "
                       "May I ask who's calling?")
        else:
            default = "Hi, this is Friday, an AI assistant. They can't take your call right now. May I ask who's calling?"
        text = custom or default
        self._log("friday", text)
        return text

    # ── Conversation ─────────────────────────────────────────────────

    def _log(self, who: str, text: str) -> None:
        self.record.transcript.append((who, text))

    def hear(self, said: str) -> str:
        """The caller said ``said``; return Friday's reply ('' when nothing to say)."""
        said = (said or "").strip()
        if not said:
            return "Sorry, I didn't catch that. Could you say it again?"
        self._log("caller", said)
        if _URGENT_RE.search(said):
            self.record.urgent = True
        reply = None
        if self.use_llm:
            try:
                reply = self._llm_turn()
            except Exception as exc:
                log.info("Receptionist model unavailable, using the script: %s", exc)
                self.use_llm = False
        if reply is None:
            reply = self._scripted_turn(said)
        callers_turns = sum(1 for who, _ in self.record.transcript if who == "caller")
        if not self.ended and callers_turns >= MAX_TURNS:
            reply = f"Thanks, I'll pass this on to {self.owner}. Goodbye."
            self.ended = True
        self._log("friday", reply)
        return reply

    def _llm_turn(self) -> str:
        from friday.models.parsing import parse_json_object

        messages = [{"role": "system", "content": _SYSTEM.format(owner=self.name or "the person they called",
                                                                  free=self.free_text())}]
        for who, text in self.record.transcript:
            messages.append({"role": "user" if who == "caller" else "assistant", "content": text})
        raw = self.llm(messages) if self.llm else _default_llm(messages)
        data = parse_json_object(raw)
        say = str(data.get("say") or "").strip()
        if not say:
            raise ValueError("empty reply")
        if data.get("name"):
            self.record.name = str(data["name"]).strip()[:60]
        if data.get("message"):
            self.record.message = str(data["message"]).strip()[:500]
        self.record.urgent = self.record.urgent or bool(data.get("urgent"))
        self.ended = bool(data.get("end"))
        return say

    def _scripted_turn(self, said: str) -> str:
        owner = self.owner
        if _BYE_RE.search(said) and self._stage != "name":
            self.ended = True
            return f"Thanks for calling. I'll let {owner} know. Goodbye."
        if _FREE_RE.search(said) and self._stage != "name":
            who = self.name or "They"
            return f"{who} should be free {self.free_text()}. Would you like to leave a message?"
        if self._stage == "name":
            m = _NAME_RE.search(said)
            name = m.group(1) if m else (said.split()[0] if len(said.split()) <= 3 else "")
            self.record.name = name.strip(" .,!").title()
            self._stage = "message"
            thanks = f"Thanks{', ' + self.record.name if self.record.name else ''}."
            return f"{thanks} What would you like me to pass on?"
        if self._stage == "message":
            self.record.message = said
            self._stage = "anything_else"
            return f"Got it: {said.rstrip('.')}. I'll pass that on. Anything else?"
        if re.match(r"^\W*(no|nope|nah)\b", said, re.I):
            self.ended = True
            return f"Okay. Thanks for calling, I'll let {owner} know. Goodbye."
        self.record.message = f"{self.record.message} {said}".strip()
        return "Noted. Anything else?"


def _default_llm(messages: list[dict]) -> str:
    import asyncio

    from friday.models import router as model_router

    response = asyncio.run(model_router.chat(messages=messages, role="fast", json_mode=True, max_tokens=250))
    return response["content"]


# ── Messages ───────────────────────────────────────────────────────────


def save_message(record: CallRecord, path: Path | None = None) -> Path:
    path = path or MESSAGES_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
    return path


def load_messages(path: Path | None = None, limit: int = 20) -> list[CallRecord]:
    path = path or MESSAGES_PATH
    if not path.exists():
        return []
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            data = json.loads(line)
            data["transcript"] = [tuple(t) for t in data.get("transcript", [])]
            records.append(CallRecord(**data))
        except (ValueError, TypeError):
            continue
    return records[-limit:]


def run_call(receptionist: Receptionist, speak: Callable[[str], None], listen: Callable[[], str],
             notify_owner: bool = True) -> CallRecord:
    """Hold the conversation over any audio path: speak to and listen to the caller."""
    speak(receptionist.greeting())
    silences = 0
    while not receptionist.ended:
        heard = listen()
        if not heard:
            silences += 1
            if silences >= 3:
                speak("I can't hear you, so I'll end the call. Please try again later. Goodbye.")
                break
        else:
            silences = 0
        reply = receptionist.hear(heard)
        if reply:
            speak(reply)
    record = receptionist.record
    save_message(record)
    if notify_owner:
        from friday.assistant.notify import notify

        notify("Friday call" + (" (urgent)" if record.urgent else ""), record.summary())
    return record
