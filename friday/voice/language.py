"""
English and Hindi.

With ``voice.language: auto`` Friday listens with a multilingual Whisper
model. When you speak Hindi (or Hinglish), Whisper also translates what you
said into English so every command understood in English works the same way,
and Friday answers in Hindi: its reply is translated by the local AI model and
read by the Hindi voice. Without an AI model it answers in English.
"""

import asyncio
import logging
import re
import threading

log = logging.getLogger(__name__)

_lock = threading.Lock()
_current = {"lang": "en", "original": ""}

# Short replies Friday says a lot; no model needed for these.
_HINDI = {
    "okay.": "ठीक है।",
    "okay": "ठीक है।",
    "yes?": "जी?",
    "done.": "हो गया।",
    "goodbye.": "अलविदा।",
    "stopped.": "रोक दिया।",
    "okay, i won't.": "ठीक है, नहीं करूँगी।",
    "i'll take that as a no.": "मैं इसे ना मान रही हूँ।",
    "sorry, was that a yes or a no?": "माफ़ कीजिए, हाँ या ना?",
    "okay. say friday when you need me.": "ठीक है। ज़रूरत हो तो फ्राइडे बोलिए।",
    "on it. this may take a minute.": "कर रही हूँ। इसमें एक मिनट लग सकता है।",
    "i haven't said anything yet.": "मैंने अभी तक कुछ नहीं कहा।",
}

_YES_HI = re.compile(r"^(?:हाँ|हां|हा|जी|जी हाँ|जी हां|ठीक है|करो|कर दो|haan|han|ha|ji|theek hai|thik hai|kar do)(?![\w\u0900-\u097f])", re.I)
_NO_HI = re.compile(r"^(?:नहीं|नही|ना|मत|रुको|nahi|nahin|na|mat|ruko)(?![\w\u0900-\u097f])", re.I)


def mode() -> str:
    """en | hi | auto, from voice.language."""
    from friday.config import config

    lang = str((config.get("voice", {}) or {}).get("language") or "en").lower()
    return "auto" if lang in ("auto", "multi", "en+hi", "hi+en", "hinglish") else lang


def replies_in_hindi() -> bool:
    """Whether Friday answers Hindi in Hindi (voice.reply_language: auto). Default: always English."""
    from friday.config import config

    return mode() == "auto" and str((config.get("voice", {}) or {}).get("reply_language") or "en").lower() == "auto"


def set_current(lang: str, original: str = "") -> None:
    with _lock:
        _current["lang"] = "hi" if lang == "hi" else "en"
        _current["original"] = original


def original() -> str:
    """What was actually said last (Hindi before translation)."""
    with _lock:
        return _current["original"]


def current() -> str:
    with _lock:
        return _current["lang"]


def hindi_yes_no(text: str) -> bool | None:
    text = (text or "").strip().strip("।.!?")
    if _NO_HI.match(text):
        return False
    if _YES_HI.match(text):
        return True
    return None


def to_hindi(message: str, timeout: float = 20.0) -> str:
    """Hindi version of a reply, or the original when no model is reachable."""
    if not message.strip():
        return message
    from friday.voice.speech import is_hindi

    if is_hindi(message):
        return message
    fixed = _HINDI.get(message.strip().lower())
    if fixed:
        return fixed
    from friday.models.router import quick_prompt

    prompt = ("Translate this reply from a personal assistant named Friday (a woman) into natural, simple spoken "
              "Hindi in Devanagari script. Keep names, numbers, times and app names as they are. "
              "Reply with only the translation, nothing else.\n\n" + message)
    try:
        text = asyncio.run(asyncio.wait_for(quick_prompt(prompt, role="hindi"), timeout))
    except Exception as exc:
        log.info("Couldn't translate the reply to Hindi: %s", exc)
        return message
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip().strip('"')
    return text or message
