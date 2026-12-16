"""
Natural-language command understanding for ``friday ask``.

Turns "remind me to call mom tomorrow at 6pm" or "book dentist friday 3pm for
45 minutes" into a structured :class:`Intent`. Clear phrasings are handled by
deterministic rules (offline, predictable); anything else is classified by the
local LLM, and requests that are not assistant actions go to Hermes as agent
tasks. Times are always parsed by :mod:`friday.assistant.timeparse`, never
trusted from the LLM.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

from friday.assistant.timeparse import (
    _MONTHS,
    _WEEKDAY_ALIASES,
    TimeParseError,
    parse_datetime,
    parse_duration,
)

log = logging.getLogger(__name__)

KINDS = ("dictate", "chrome_profile", "open_search", "voice_lock", "todo", "remind", "schedule", "agenda", "automate", "list_todos", "research", "web_search", "web_open",
         "screenshot", "web_task", "routine", "agent_task", "briefing", "cancel", "done", "free", "clock", "chat", "ticket", "open_app", "system", "call",
         "weather", "news", "note_add", "note_find", "note_forget", "timer", "alarm", "media", "play", "message", "clipboard",
         "shortcut", "shortcut_add", "shortcut_delete", "plan_day", "find_file", "pc_status", "screen", "help",
         "remind_on_start", "list_reminders", "cancel_reminder", "next_event", "reschedule", "list_add", "list_show",
         "list_remove", "list_clear", "dial", "power", "close_app", "set_volume", "smalltalk", "quick", "occasion", "expense", "recap", "snooze", "stopwatch", "habit", "brain_feedback", "updates", "call_me",
         "learn", "build_app", "screen_do", "screen_task", "screen_guide", "screen_note")
AUTOMATE_ACTIONS = ("briefing", "notify", "agent_task", "research", "web_routine")


@dataclass
class Intent:
    kind: str
    title: str = ""
    when: datetime | None = None
    duration: int | None = None
    location: str | None = None
    repeat: str | None = None
    action: str | None = None
    source: str = "rules"
    extra: dict = field(default_factory=dict)


_WD = "|".join(sorted(_WEEKDAY_ALIASES, key=len, reverse=True))
_MO = "|".join(sorted(_MONTHS, key=len, reverse=True))
_CLOCK = r"\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)|\d{1,2}:\d{2}|noon|midnight|midday"
_TIME_PHRASES = [
    r"\bin\s+(?:\d+\s*(?:minutes?|mins?|hours?|hrs?|h|days?|weeks?)\s*(?:and\s+)?)+",
    r"\bin\s+(?:an?|one)\s+hour\b",
    r"\bin\s+half\s+an?\s+hour\b",
    r"\b\d{4}-\d{2}-\d{2}(?:[ t]\d{1,2}:\d{2})?\b",
    r"\b(?:day after tomorrow|tomorrow|tmrw|tmr|today|tonight|this (?:morning|afternoon|evening))\b",
    rf"\b(?:(?:next|this|on)\s+)?(?:{_WD})\b",
    rf"\b(?:on\s+)?\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MO})\b",
    rf"\b(?:on\s+)?(?:{_MO})\s+\d{{1,2}}(?:st|nd|rd|th)?\b",
    rf"\b(?:at|@)\s*(?:{_CLOCK}|\d{{1,2}})\b",
    rf"\b(?:{_CLOCK})",
    r"\b(?:morning|afternoon|evening)\b",
]
_TIME_RE = re.compile("|".join(f"(?:{p})" for p in _TIME_PHRASES), re.I)
_DURATION_RE = re.compile(r"\bfor\s+(\d+\s*(?:minutes?|mins?|m|hours?|hrs?|h)(?:\s*(?:and\s+)?\d+\s*(?:minutes?|mins?|m))?)\b", re.I)
_URL = r"(?:https?://\S+|(?:www\.)?[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:[/?#]\S*)?)"
_CODE_WORDS_RE = re.compile(r"\b(code|codebase|repo|repository|files?|folders?|director(?:y|ies)|project|tests?|bug|"
                            r"function|class|module|logs?|stack ?trace|error)\b", re.I)
_RESEARCH_RE = re.compile(
    r"^(?:please\s+)?(?:(?:do\s+(?:some\s+|a\s+)?)?research(?:\s+(?:on|about|into))?|find out(?:\s+about)?|"
    r"deep[\s-]?dive\s+(?:into|on)|compare)\s+(.+)$", re.I)
_LOOK_INTO_RE = re.compile(r"^(?:please\s+)?(?:look into|investigate|dig into)\s+(.+)$", re.I)
_SEARCH_RE = re.compile(
    r"^(?:please\s+)?(?:search(?:\s+(?:the\s+)?(?:web|online|internet|google))?(?:\s+for)?|google|look\s?up)\s+(.+)$",
    re.I)
_OPEN_RE = re.compile(rf"^(?:please\s+)?(?:open|go to|visit|browse(?:\s+to)?|navigate to)\s+({_URL})"
                      r"(?:\s*(?:,|and(?: then)?)\s+(.+))?$", re.I)
_SHOT_RE = re.compile(rf"^(?:take\s+(?:a\s+)?|grab\s+(?:a\s+)?)?screenshot(?:\s+of)?\s+({_URL})\s*$", re.I)
_ROUTINE_RE = re.compile(r"^(?:run|start|do)\s+(?:my\s+|the\s+)?(?:web\s+)?routine\s+([\w-]+)$|"
                         r"^(?:run|start|do)\s+(?:my\s+|the\s+)?([\w-]+)\s+routine$", re.I)
_LOCATION_RE = re.compile(r"\b(?:at|@)\s+(?!\d)([A-Z][\w'&.-]*(?:\s+[A-Z][\w'&.-]*)*)")


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip(" ,.;:-")
    return re.sub(r"^(?:to|that|about|for|a|an)\s+", "", text, flags=re.I).strip()


def extract_datetime(text: str, now: datetime | None = None) -> tuple[datetime | None, str]:
    """Find a date/time phrase inside free text. Returns (datetime, remaining text)."""
    spans = [m for m in _TIME_RE.finditer(text) if m.group(0).strip()]
    if not spans:
        return None, text
    phrase = " ".join(m.group(0) for m in spans)
    try:
        when = parse_datetime(phrase, now=now)
    except TimeParseError:
        return None, text
    remainder = text
    for m in reversed(spans):
        remainder = remainder[: m.start()] + " " + remainder[m.end():]
    return when, _tidy(remainder)


def _extract_duration(text: str) -> tuple[int | None, str]:
    match = _DURATION_RE.search(text)
    if not match:
        return None, text
    try:
        minutes = parse_duration(match.group(1))
    except TimeParseError:
        return None, text
    return minutes, text[: match.start()] + text[match.end():]


def _extract_location(text: str) -> tuple[str | None, str]:
    match = _LOCATION_RE.search(text)
    if not match:
        return None, text
    return match.group(1).strip(), text[: match.start()] + text[match.end():]


def parse_web(raw: str) -> Intent | None:
    """Browser and research requests ("research ...", "open site.com and ...")."""
    m = re.match(r"^(?:read|summari[sz]e|read out|tell me what(?:'s| is) on)(?: me)?(?: (?:the )?(?:article|page|story|post|"
                 r"news) (?:on|at|from))?\s+((?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?)(?: (?:aloud|out loud|for me))?$",
                 raw, re.I)
    if m:
        return Intent("web_task", title="Read the main article or content on this page and sum it up in four or five "
                      "short spoken sentences. Don't click links or change anything.", extra={"url": m.group(1)})
    m = _ROUTINE_RE.match(raw)
    if m:
        return Intent("routine", title=(m.group(1) or m.group(2)).lower())
    m = _SHOT_RE.match(raw)
    if m:
        return Intent("screenshot", title=m.group(1), extra={"url": m.group(1)})
    m = _OPEN_RE.match(raw)
    if m:
        url, task = m.group(1).rstrip(".,"), (m.group(2) or "").strip()
        if task:
            return Intent("web_task", title=task, extra={"url": url})
        return Intent("web_open", title=url, extra={"url": url})
    m = _RESEARCH_RE.match(raw)
    if m:
        topic = raw if raw.lower().startswith("compare") else m.group(1)
        return Intent("research", title=_tidy(topic))
    if _CODE_WORDS_RE.search(raw):
        return None  # "investigate the failing tests" / "search the repo" is work for a coding agent
    m = _LOOK_INTO_RE.match(raw)
    if m:
        return Intent("research", title=_tidy(m.group(1)))
    m = _SEARCH_RE.match(raw)
    if m:
        return Intent("web_search", title=_tidy(m.group(1)))
    return None


_CLOCK_RE = re.compile(r"^(?:what(?:'?s| is) the (?:time|date)|what time is it|what(?:'?s| is) today'?s date|"
                       r"what day is (?:it|today)|what(?:'?s| is) the day(?: today)?|what is the date today|"
                       r"(?:tell me )?the time)(?: (?:now|right now|today|please))?$", re.I)
_BRIEFING_RE = re.compile(r"^(?:(?:good )?morning(?: friday)?|brief me(?: on (?:my|the) day| for (?:today|tomorrow))?|"
                          r"(?:give me |read me )?(?:my |the )?(?:daily |morning )?briefing(?: for (?:today|tomorrow))?|"
                          r"how does my day look(?: like)?|how(?:'s| is) my day(?: looking)?)$", re.I)
_CANCEL_EVENT_RE = re.compile(
    r"^(?:cancel|delete|remove|call off|drop)\s+(?:my\s+|the\s+|that\s+)?(.*?)\s*"
    r"\b(?:appointment|meeting|call|event|booking)s?\b(.*)$", re.I)
_DONE_RE = re.compile(
    r"^(?:mark(?:ed)?|tick off|tick|check off|cross off|cross out)[\s,]+(.+?)"
    r"(?:\s+(?:(?:as|is|as being)\s+)?(?:done|complete|completed|finished))?$|"
    r"^(?:complete|finish)\s+(?:the\s+)?(?:todo|to-do|task)\s+(.+)$|"
    r"^(?:i(?:'ve| have)?\s+)?(?:finished|completed|done with)\s+(.+)$|"
    r"^(?:remove|delete|take)\s+(.+?)\s+(?:from|off)\s+(?:my\s+|the\s+)?(?:todo|to-do|task)s?\s*(?:list)?$",
    re.I)
_FREE_RE = re.compile(
    r"^(?:when\s+am\s+i\s+(?:free|available)|when(?:'s| is)\s+my\s+next\s+free\s+(?:slot|time|hour)|"
    r"(?:find|get)\s+(?:me\s+)?(?:a\s+|some\s+)?free\s+(?:slot|time)|do i have (?:any )?free time)\b(.*)$", re.I)
_QUESTION_RE = re.compile(
    r"^(?:who|what|when|where|why|how|which|is|are|was|were|can|could|does|do|did|should|will|would|"
    r"tell me|explain|define|describe|give me|suggest|recommend|translate|calculate|convert|say)\b", re.I)


_WEATHER_RE = re.compile(
    r"^(?:(?:what'?s|what is|how'?s|how is|tell me|give me|check|get)\s+)?(?:the\s+|today'?s\s+|tomorrow'?s\s+)?"
    r"(?:weather|forecast|temperature)\b(?:\s+(?:like|forecast|report))?(.*)$|"
    r"^(?:will|is)\s+it\s+(?:going\s+to\s+)?(?:rain|snow|be\s+(?:hot|cold|sunny|cloudy|windy))\b(.*)$|"
    r"^do\s+i\s+need\s+(?:an?\s+)?(?:umbrella|jacket|raincoat)\b(.*)$|^how\s+(?:hot|cold)\s+is\s+it\b(.*)$", re.I)
_NEWS_RE = re.compile(
    r"^(?:(?:can you|could you|please|will you)\s+)?"
    r"(?:(?:what'?s|what is|what are|tell me|give me|read me|read|show me|share|any|get|search)\s+)?(?:me\s+)?"
    r"(?:the\s+)?(?:latest\s+|top\s+|today'?s\s+)?(?:(?P<pre>(?!the\b|some\b|any\b)[a-z][\w ]{1,24}?)\s+)?(?:news|headlines)"
    r"(?:\s+(?:about|on|for|in|regarding)\s+(?P<post>.+?))?(?:\s+(?:of\s+)?(?:today|the day))?"
    r"(?:\s+(?:fast|quickly|please|now|right now))?$", re.I)
_NOTE_ADD_RE = re.compile(r"^(?:remember|note down|note|make a note|take a note|save a note|write down)\s*(?:that|of|:)?\s+(.+)$",
                          re.I)
_NOTE_FIND_RE = re.compile(
    r"^(?:what do you (?:remember|know) about|what did i (?:tell|say to) you about|do you remember|"
    r"(?:what are|read|show|list)(?: me)? my notes(?: about| on)?|where did i (?:put|park|leave|keep))\s*(.*)$", re.I)
_NOTE_FORGET_RE = re.compile(r"^(?:forget|delete the note|remove the note)\s+(?:about\s+|that\s+|the note about\s+)?(.+)$",
                             re.I)
_TIMER_RE = re.compile(r"^(?:set|start|put on)\s+(?:a\s+|an\s+)?(.+?)\s+timer$|"
                       r"^(?:set|start)\s+(?:a\s+)?timer\s+(?:for\s+)?(.+)$|^timer\s+(?:for\s+)?(.+)$", re.I)
_ALARM_RE = re.compile(r"^(?:set\s+(?:an?\s+|my\s+)?alarm|wake\s+me(?:\s+up)?)\s+(?:for\s+|at\s+)?(.+)$", re.I)
_MEDIA_RES = [
    (re.compile(r"^(?:pause|resume|play|unpause)(?:\s+(?:the\s+)?(?:music|song|video|it|playback))?$", re.I), "play_pause"),
    (re.compile(r"^(?:next|skip)(?:\s+(?:this\s+)?(?:song|track|video))?$|^play (?:the )?next (?:song|track)$", re.I), "next"),
    (re.compile(r"^(?:previous|last|go back)\s+(?:song|track|video)$|^play (?:the )?previous (?:song|track)$", re.I),
     "previous"),
    (re.compile(r"^stop (?:the )?(?:music|song|playback)$", re.I), "stop"),
]
_PLAY_RE = re.compile(r"^(?:(?:can you|could you|will you|would you|please|just|now|ok(?:ay)?)[, ]+)*"
                      r"(?:play|put on|start playing)\s+(?:me\s+)?(?:some\s+|the\s+)?(.+?)"
                      r"(?:\s+(?:song|track|music video|video))?(?:\s+(?:on|in|from|using)\s+(youtube|spotify))?"
                      r"(?:\s+(?:song|for me|please))?$", re.I)


def _everyday_command(raw: str, now: datetime | None) -> Intent | None:
    """Weather, news, notes, timers, alarms and media."""
    m = _WEATHER_RE.match(raw)
    if m:
        rest = next((g for g in m.groups() if g), "") or ""
        day, rest = extract_datetime(rest, now=now)
        if re.search(r"\btomorrow'?s\b", raw, re.I) and not day:
            day, _ = extract_datetime("tomorrow", now=now)
        place = re.search(r"\b(?:in|at|for)\s+([A-Za-z][\w' -]*?)\s*$", rest)
        return Intent("weather", title=place.group(1).strip() if place else "", when=day)
    m = _NEWS_RE.match(raw)
    if m and not re.search(r"\b(good|bad|great|sad|the)\s*$", m.group("pre") or "", re.I):
        topic = (m.group("post") or m.group("pre") or "").strip()
        topic = re.sub(r"^(?:latest|top|today'?s)\s+", "", topic, flags=re.I)
        return Intent("news", title=topic)
    for pattern, action in _MEDIA_RES:
        if pattern.match(raw):
            return Intent("media", action=action)
    m = _TIMER_RE.match(raw)
    if m:
        try:
            minutes = parse_duration(next(g for g in m.groups() if g).replace("minute", "minutes").replace("minutess", "minutes"))
        except (TimeParseError, StopIteration):
            minutes = None
        if minutes:
            return Intent("timer", duration=minutes)
    m = _ALARM_RE.match(raw)
    if m:
        when, rest = extract_datetime(m.group(1), now=now)
        if when:
            return Intent("alarm", when=when, title=_tidy(rest))
    m = _NOTE_FIND_RE.match(raw)
    if m:
        return Intent("note_find", title=m.group(1).strip(" ?"))
    m = _NOTE_FORGET_RE.match(raw)
    if m and not re.match(r"^forget it$", raw, re.I):
        return Intent("note_forget", title=m.group(1).strip())
    m = _NOTE_ADD_RE.match(raw)
    if m:
        fact = m.group(1).strip()
        if re.match(r"^to\s+", fact, re.I):  # "remember to buy milk" is a todo
            when, rest = extract_datetime(fact[3:], now=now)
            return Intent("remind" if when else "todo", title=_tidy(rest), when=when)
        return Intent("note_add", title=fact)
    m = _PLAY_RE.match(raw)
    if m and not re.search(r"\b(routine|game)\b", m.group(1), re.I):
        return Intent("play", title=m.group(1).strip(), action=(m.group(2) or "").lower() or None)
    return None


_LIST_NAME = r"(?P<list>[a-z][\w -]*?)\s+list"
_SMALLTALK = [
    (re.compile(r"^(?:thanks?|thank you|cheers|great|awesome|perfect|nice)(?: (?:so much|a lot|friday|buddy))*$", re.I),
     "You're welcome."),
    (re.compile(r"^(?:hi|hello|hey|yo|good (?:afternoon|evening))(?: friday)?$", re.I), "Hi. What can I do for you?"),
    (re.compile(r"^how are you(?: doing| today)?(?: friday)?$", re.I), "All systems running. How can I help?"),
    (re.compile(r"^(?:i'?m |i am )(?:leaving|heading out|going out)(?: now)?$", re.I), "Okay. See you later."),
    (re.compile(r"^(?:are you there|you there|can you hear me)$", re.I), "I'm here."),
]


_OCCASION_RE = re.compile(
    r"^(?:remember (?:that )?|note (?:that )?|save (?:that )?)?(?P<who>(?:my |our )?[\w .]+?)(?:'s?|s')?\s+"
    r"(?P<what>birthday|anniversary)\s+is\s+(?:on\s+)?(?P<date>(?:\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?[a-z]+|"
    r"[a-z]+\s+\d{1,2}(?:st|nd|rd|th)?))$", re.I)


# Kinds whose handlers need details that only the phrase rules extract; a model guess falls back.
_RULES_ONLY = {"habit", "list_add", "list_remove", "quick", "occasion", "expense", "shortcut", "shortcut_add", "stopwatch",
               "snooze", "smalltalk", "power", "dial", "set_volume", "close_app", "list_clear", "reschedule"}


_UPDATES_RE = re.compile(
    r"^(?:(?:hello|hi|hey)[, ]+)?(?:what are|what're|give me|tell me|any|read(?: me)?|show(?: me)?|what'?s)?\s*"
    r"(?:the |my |all )?(?:(?:today'?s|daily|latest|new)\s+)?(?:updates?|follow[- ]?ups?)"
    r"(?:\s+(?:of|for)\s+(?:today|the day))?(?:\s+today)?$|"
    r"^what(?:'s| is| did i) (?:new|miss)(?: today)?$|^(?:what are|any) (?:my )?(?:email|mail) follow[- ]?ups?$|"
    r"^(?:i want|i need|give me|tell me|show me|get me)\s+(?:the |my |all )?(?:today'?s\s+)?(?:updates?|follow[- ]?ups?)"
    r"(?:\s+(?:right now|now|please|for today))*$", re.I)
_CALL_ME_RE = re.compile(r"^(?:(?:and|also|from now on|you will|you'll|you should|please)[, ]+)*(?:call me|address me as)"
                         r"\s+(?!on\b|at\b|back\b|later\b|tomorrow\b|in\b|when\b|after\b)(.{2,30})$", re.I)
_FEEDBACK_BAD_RE = re.compile(r"^(?:no[, ]+)?(?:that'?s|that is|you'?re|you are|this is)\s+(?:wrong|not right|incorrect|"
                              r"not correct)(?:[,.;:\s]+(?:it'?s|it is|the (?:right|correct) answer is|actually)?\s*(.+))?$",
                              re.I)
_FEEDBACK_GOOD_RE = re.compile(r"^(?:good|great|perfect|nice|correct|right) (?:answer|job|one)$|^that'?s (?:right|correct)"
                               r"$|^well done$", re.I)


_LEARN_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|so|now|please|can you|could you|i want you to)[, ]+)*"
    r"(?:(?:go|get|search)\s+(?:on(?:to)?|onto|through|in)\s+(?:the\s+)?(?:internet|web|net|online)\s+(?:and\s+)?|"
    r"(?:update|teach|educate|train)\s+yourself\s+(?:\w+\s+){0,6}?(?:and\s+)?|use the internet (?:and|to)\s+)?"
    r"(?:learn|study|read up|research and remember|find out and remember|teach yourself)"
    r"(?:\s+(?:about|on|more about|everything about|from))?\s*(.*?)[.?!]*$", re.I)
_BUILD_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|so|now|please|can you|could you|i want you to)[, ]+)*"
    r"(?:make|build|create|develop|code|write)\s+(?:me\s+)?(?:a|an)\s+"
    r"((?:(?:full|complete|whole|fully working|production[- ]?(?:level|ready|grade)|real|proper|working)[\s,]+)+"
    r"(?:\w+\s+){0,3}?(?:software|app|application|website|web app|program|system|tool|platform|game)\b.*)$", re.I)
_VAGUE_TOPIC_RE = re.compile(r"^(?:that|it|this|from that|from it|that topic|about it|about that|more)?$", re.I)


def _direct_action(raw: str) -> Intent | None:
    """Dictation, Chrome profiles and songs: exact, quick, never guessed by the LLM."""
    from friday.assistant import actions

    for pattern, _action in _MEDIA_RES:
        if pattern.match(raw):
            return None
    # "create a shortcut called work mode: ..., play lofi" or "every morning play ..." belong elsewhere.
    if re.match(r"(?i)^(?:create|make|add|set ?up|save|new)\s+(?:a\s+|an\s+)?(?:new\s+)?(?:shortcut|routine|"
                r"automation|command)\b", raw) or re.search(r"(?i)\b(?:every|each|daily|weekdays?|remind)\b", raw):
        return None
    lock = actions.parse_voice_lock(raw)
    if lock:
        return Intent("voice_lock", action=lock)
    d = actions.parse_dictation(raw)
    if d:
        return Intent("dictate", title=d["initial"], action="notepad" if d["notepad"] else "window")
    profile = actions.parse_chrome_profile(raw)
    if profile:
        return Intent("chrome_profile", title=profile)
    played = actions.parse_play(raw)
    if played:
        return Intent("play", title=played[0], action=played[1])
    searched = actions.parse_web_search(raw)
    if searched:
        return Intent("open_search", title=searched[1], action=searched[0])
    return None


def _learn_or_build(raw: str) -> Intent | None:
    m = _BUILD_RE.match(raw)
    if m:
        return Intent("build_app", title=m.group(1).strip(" .!"))
    m = _LEARN_RE.match(raw)
    if m and re.search(r"(?i)\b(?:learn|study|read up|remember|teach yourself)\b", raw):
        topic = m.group(1).strip(" .,!?")
        return Intent("learn", title="" if _VAGUE_TOPIC_RE.match(topic) else topic)
    return None


def _more_commands(raw: str, now: datetime | None) -> Intent | None:
    """Lists, reminders management, next appointment, rescheduling, calls, power and small talk."""
    if _UPDATES_RE.match(raw):
        return Intent("updates")
    m = _CALL_ME_RE.match(raw)
    if m:
        return Intent("call_me", title=m.group(1).strip(" .!"))
    m = _FEEDBACK_BAD_RE.match(raw)
    if m:
        return Intent("brain_feedback", action="bad", title=(m.group(1) or "").strip(" ."))
    if _FEEDBACK_GOOD_RE.match(raw):
        return Intent("brain_feedback", action="good")
    m = _OCCASION_RE.match(raw)
    if m:
        who = re.sub(r"^my\s+", "", m.group("who").strip(), flags=re.I)
        return Intent("occasion", title=who, action=m.group("what").lower(), extra={"date": m.group("date").strip()})
    m = re.match(r"^when(?:'s| is)\s+(.+?(?:'s?|s')\s+(?:birthday|anniversary)|my (?:birthday|anniversary)|"
                 r"our anniversary)$", raw, re.I)
    if m:
        return Intent("note_find", title=m.group(1))
    for pattern, answer in _SMALLTALK:
        if pattern.match(raw):
            return Intent("smalltalk", title=answer)
    if re.match(r"^(?:what did i (?:do|get done|finish|accomplish)(?: today)?|how was my day|(?:give me (?:a |my )?)?"
                r"(?:recap|summary|review) (?:of )?(?:my |the )?day|recap(?: my day)?|end of (?:the )?day (?:summary|"
                r"recap|review)|(?:my )?day in review)$", raw, re.I):
        return Intent("recap")
    if re.match(r"^(?:how was my week|(?:give me (?:a |my )?)?(?:weekly|week) (?:review|recap|summary)|"
                r"(?:recap|review|summari[sz]e) (?:my |the |this )?week)$", raw, re.I):
        return Intent("recap", action="week")
    m = re.match(r"^(?:set|change|turn)\s+(?:the\s+)?(?:screen\s+)?brightness\s+(?:to\s+)?(\d{1,3})\s*(?:%|percent)?$",
                 raw, re.I)
    if m:
        return Intent("system", action=f"brightness_{min(100, int(m.group(1)))}")
    m = re.match(r"^(?:start|begin)\s+(?:a\s+|the\s+)?stopwatch$|^(?:stop|end|check)\s+(?:the\s+)?stopwatch$|"
                 r"^how long has (?:the )?stopwatch been running$|^(?:time me|start timing)$|^stop timing$", raw, re.I)
    if m:
        low = raw.lower()
        return Intent("stopwatch", action="start" if re.match(r"(start|begin|time me)", low) else
                      "stop" if re.match(r"(stop|end)", low) else "check")
    m = re.match(r"^snooze(?: (?:it|that|the reminder))?(?: for (\d+) ?(minutes?|mins?|hours?))?$|"
                 r"^remind me (?:again|later)(?: in (\d+) ?(minutes?|mins?|hours?))?$", raw, re.I)
    if m:
        amount, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        minutes = int(amount or 10) * (60 if unit and unit.lower().startswith("hour") else 1)
        return Intent("snooze", duration=minutes)
    if re.match(r"^(?:what(?:'s| is)(?: on)?|read(?: me)?|tell me)\s+(?:my\s+)?(?:todo|to-do|to do|task)s?(?:\s+list)?$|"
                r"^what (?:do i (?:need|have) to do|tasks do i have)(?: today)?$", raw, re.I):
        return Intent("list_todos")
    if re.match(r"^(?:take|grab|capture|save)\s+(?:a\s+)?(?:screen ?shot|screen capture|snapshot of (?:my|the) screen)"
                r"(?:\s+of (?:my|the) screen)?$|^screen ?shot$", raw, re.I):
        return Intent("system", action="screenshot")
    if re.match(r"^(?:empty|clear|clean)\s+(?:the\s+|my\s+)?(?:recycle bin|trash|bin)$", raw, re.I):
        return Intent("system", action="empty_bin")
    if re.match(r"^start my day$|^good morning friday$", raw, re.I):
        return Intent("briefing")
    if re.match(r"^(?:show|list|read|what are)(?: me)? (?:all )?(?:my )?(?:upcoming |pending )?reminders$|"
                r"^what reminders do i have$|^(?:my )?reminders$", raw, re.I):
        return Intent("list_reminders")
    m = re.match(r"^(?:cancel|delete|remove|stop)\s+(?:my\s+|the\s+)?reminders?\s+(?:to|about|for|called)\s+(.+)$",
                 raw, re.I)
    if m:
        return Intent("cancel_reminder", title=m.group(1).strip())
    m = re.match(r"^(?:what(?:'s| is)|when(?:'s| is))\s+(?:my\s+)?next\s+(?:meeting|appointment|event|call)$|"
                 r"^when(?:'s| is)\s+(?:my|the)\s+(.+?)(?:\s+(?:appointment|meeting|call|event))?$", raw, re.I)
    if m and not re.search(r"\bfree\b", raw, re.I):
        return Intent("next_event", title=(m.group(1) or "").strip())
    m = re.match(r"^(?:move|reschedule|shift|push|change)\s+(?:my\s+|the\s+)?(.+?)\s+(?:appointment|meeting|call|event)?"
                 r"\s*to\s+(.+)$", raw, re.I)
    if m:
        when, _ = extract_datetime(m.group(2), now=now)
        if when:
            return Intent("reschedule", title=_tidy(re.sub(r"\b(?:appointment|meeting)\b", "", m.group(1))), when=when)
    m = re.match(rf"^(?:add|put)\s+(?P<items>.+?)\s+(?:to|on)\s+(?:my|the)\s+{_LIST_NAME}$", raw, re.I)
    if m and m.group("list").lower() not in ("todo", "to-do", "to do", "task"):
        return Intent("list_add", title=m.group("list").lower(), extra={"items": _split_items(m.group("items"))})
    m = re.match(rf"^(?:what(?:'s| is) on|read|show|show me|read me)\s+(?:my|the)\s+{_LIST_NAME}$", raw, re.I)
    if m and m.group("list").lower() not in ("todo", "to-do", "to do", "task"):
        return Intent("list_show", title=m.group("list").lower())
    m = re.match(rf"^(?:remove|delete|take|cross off|tick off)\s+(?P<items>.+?)\s+(?:from|off)\s+(?:my|the)\s+{_LIST_NAME}$",
                 raw, re.I)
    if m and m.group("list").lower() not in ("todo", "to-do", "to do", "task"):
        return Intent("list_remove", title=m.group("list").lower(), extra={"items": _split_items(m.group("items"))})
    m = re.match(rf"^(?:clear|empty|delete)\s+(?:my|the)\s+{_LIST_NAME}$", raw, re.I)
    if m:
        return Intent("list_clear", title=m.group("list").lower())
    m = re.match(r"^(?:call|ring|dial|phone)\s+(?!me\b)(.+?)(?:\s+(?:on|from) (?:my )?(?:phone|mobile))?$", raw, re.I)
    if m and not re.search(r"\b(meeting|appointment|with|at|tomorrow|today|function|api|method)\b", m.group(1), re.I):
        return Intent("dial", title=re.sub(r"^my\s+", "", m.group(1).strip(), flags=re.I))
    if re.match(r"^(?:cancel|abort|stop)\s+(?:the\s+)?(?:shut ?down|restart)$|^don'?t shut ?down$", raw, re.I):
        return Intent("power", action="cancel")
    m = re.match(r"^(?:shut ?down|turn off|power off|switch off|restart|reboot|sleep|hibernate)"
                 r"(?:\s+(?:my|the|this))?(?:\s+(?:computer|pc|laptop|system))?$", raw, re.I)
    if m:
        verb = raw.lower()
        action = "restart" if re.search(r"restart|reboot", verb) else "sleep" if re.search(r"sleep|hibernate", verb) \
            else "shutdown"
        return Intent("power", action=action)
    m = re.match(r"^(?:close|quit|exit|kill)\s+(?:the\s+|my\s+)?(.+?)(?:\s+app)?$", raw, re.I)
    if m and not re.search(r"\b(tab|window|door|account|deal|ticket|issue|pr|pull request)\b", m.group(1), re.I):
        return Intent("close_app", title=m.group(1).strip())
    m = re.match(r"^(?:set|turn|change)\s+(?:the\s+)?volume\s+(?:to\s+)?(\d{1,3})(?:\s*(?:%|percent))?$", raw, re.I)
    if m:
        return Intent("set_volume", duration=min(100, int(m.group(1))))
    m = re.match(r"^(?:what(?:'s| is)|check)\s+(?:the\s+)?(?:current\s+)?(?:price|rate|score|value)\s+(?:of|for)\s+(.+)$|"
                 r"^how much is (?:one |a |1 )?(.+?)\s+(?:worth|right now|today|in (?:rupees|dollars|inr|usd))$", raw, re.I)
    if m:
        return Intent("web_search", title=(m.group(1) or m.group(2)).strip() + " today")
    return None


def _split_items(text: str) -> list[str]:
    parts = re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", text.strip())
    return [p.strip(" .") for p in parts if p.strip(" .")]


def _assistant_command(raw: str, now: datetime | None) -> Intent | None:
    """Time, briefing, cancel, done and free-time requests."""
    more = _more_commands(raw, now)
    if more:
        return more
    from friday.assistant.quick import parse_quick

    quick = parse_quick(raw)
    if quick:
        return Intent("quick", action=quick.kind, extra={"quick": quick})
    from friday.assistant.habits import parse_habit

    habit = parse_habit(raw)
    if habit:
        return Intent("habit", action=habit[0], title=habit[1])
    from friday.assistant.money import parse_money

    spend = parse_money(raw)
    if spend:
        return Intent("expense", action=spend[0], extra=spend[1])
    if re.match(r"^(?:help|what can you do|what are you able to do|what do you do|how can you help(?: me)?|"
                r"what can i (?:ask|say)(?: you)?|list (?:your )?(?:skills|commands|features))$", raw, re.I):
        return Intent("help")
    m = re.match(r"^remind me (?:when|next time|as soon as) (?:i (?:get back|come back|start|open|turn on|log in|"
                 r"sit down)(?: (?:to|at|on))?(?: (?:my|the) (?:computer|pc|laptop|desk))?|(?:my|the) (?:computer|pc|"
                 r"laptop) (?:starts|is on))[, ]+(?:to |that |about )?(.+)$", raw, re.I)
    if m:
        return Intent("remind_on_start", title=_tidy(m.group(1)))
    from friday.assistant import shortcuts

    created = shortcuts.parse_create(raw)
    if created:
        return Intent("shortcut_add", title=created[0], extra={"steps": created[1]})
    gone = shortcuts.parse_delete(raw)
    if gone:
        return Intent("shortcut_delete", title=gone)
    if re.match(r"^(?:help me\s+)?plan (?:my|the) day(?: for me)?$|^what should i (?:do|work on) today$|"
                r"^plan (?:my|the) (?:day|morning|afternoon) for me$", raw, re.I):
        return Intent("plan_day")
    from friday.assistant.messaging import parse_clipboard, parse_message

    clip = parse_clipboard(raw)
    if clip:
        return Intent("clipboard", action=clip[0], title=clip[1])
    message = parse_message(raw)
    if message:
        return Intent("message", title=message.to, extra={"message": message})
    everyday = _everyday_command(raw, now)
    if everyday:
        return everyday
    if _CLOCK_RE.match(raw):
        return Intent("clock")
    if _BRIEFING_RE.match(raw):
        day = None
        if re.search(r"\btomorrow\b", raw, re.I):
            day, _ = extract_datetime("tomorrow", now=now)
        return Intent("briefing", when=day)
    m = _CANCEL_EVENT_RE.match(raw)
    if m:
        when, rest = extract_datetime(f"{m.group(1)} {m.group(2)}", now=now)
        what = _tidy(re.sub(r"\b(?:my|the|with|on|at)\b", " ", rest, flags=re.I))
        return Intent("cancel", title=what, when=when)
    m = _FREE_RE.match(raw)
    if m:
        rest = m.group(1)
        duration, rest = _extract_duration(rest)
        when, _ = extract_datetime(rest, now=now)
        return Intent("free", when=when, duration=duration)
    m = _DONE_RE.match(raw)
    if m and not _CODE_WORDS_RE.search(raw):
        title = next(g for g in m.groups() if g)
        title = re.sub(r"^(?:the|my)\s+", "", _tidy(title), flags=re.I)
        title = re.sub(r"^(?:todo|to-do|task)\s+", "", title, flags=re.I)
        title = re.sub(r"\s+(?:todo|to-do|task)$", "", title, flags=re.I)
        if title and title.lower() not in ("it", "that", "this"):
            return Intent("done", title=title)
    return None


_SYSTEM_RES = [
    (re.compile(r"^lock\s+(?:my\s+|the\s+)?(?:computer|pc|laptop|screen|desktop)$|^lock it$", re.I), "lock"),
    (re.compile(r"^(?:turn\s+(?:the\s+)?volume\s+up|volume\s+up|(?:make it\s+)?louder|increase (?:the )?volume|"
                r"turn it up)$", re.I), "volume_up"),
    (re.compile(r"^(?:turn\s+(?:the\s+)?volume\s+down|volume\s+down|(?:make it\s+)?quieter|"
                r"(?:decrease|lower) (?:the )?volume|turn it down)$", re.I), "volume_down"),
    (re.compile(r"^(?:mute|mute (?:the )?(?:sound|volume|audio|computer))$", re.I), "volume_mute"),
    (re.compile(r"^(?:unmute|unmute (?:the )?(?:sound|volume|audio|computer))$", re.I), "volume_unmute"),
    (re.compile(r"^(?:turn (?:the )?brightness up|brightness up|increase (?:the )?brightness|(?:make (?:the screen|it) )?"
                r"brighter)$", re.I), "brightness_up"),
    (re.compile(r"^(?:turn (?:the )?brightness down|brightness down|(?:decrease|lower|reduce) (?:the )?brightness|"
                r"(?:make (?:the screen|it) )?dimmer|dim (?:the )?screen)$", re.I), "brightness_down"),
    (re.compile(r"^(?:turn on|switch (?:to|on)|enable|use) dark (?:mode|theme)$|^dark mode(?: on)?$|"
                r"^(?:turn off|disable) light (?:mode|theme)$", re.I), "dark_mode"),
    (re.compile(r"^(?:turn on|switch (?:to|on)|enable|use) light (?:mode|theme)$|^light mode(?: on)?$|"
                r"^(?:turn off|disable) dark (?:mode|theme)$", re.I), "light_mode"),
    (re.compile(r"^(?:show (?:me )?(?:the )?desktop|minimi[sz]e (?:all|everything|all (?:the )?windows)|"
                r"hide (?:all )?(?:the )?windows)$", re.I), "show_desktop"),
]
_CALL_RES = [
    (re.compile(r"^(?:answer|pick up|accept|take)\s+(?:the\s+|it|that\s+)?(?:call|phone)?$|^answer it$|^pick (?:it )?up$",
                re.I), "answer"),
    (re.compile(r"^(?:decline|reject|ignore|cut)\s+(?:the\s+|it|that\s+)?(?:call|phone)?$|^decline it$", re.I), "decline"),
    (re.compile(r"^(?:take|get)\s+(?:a\s+)?message$|^(?:let it go to|send (?:it|them) to)\s+(?:voicemail|the receptionist)$"
                r"|^(?:you )?(?:answer|take) it for me$", re.I), "message"),
]
_OPEN_APP_RE = re.compile(r"^(?:open|launch|start|run|bring up|show me)\s+(?:up\s+)?(?:the\s+|my\s+)?(.+?)"
                          r"(?:\s+(?:app|application|program|for me|please))?$", re.I)
_NOT_APPS_RE = re.compile(r"\b(routine|automation|timer|meeting|call|research|search|todos?|reminders?|agenda|"
                          r"calendar for|tests?|bug|server|build)\b|^(?:a|an)\s", re.I)
_PROJECT_PREFIX_RE = re.compile(r"^(?:in|on|for)\s+(?:my\s+|the\s+)?(.+?)\s+(?:project|repo|repository|codebase)"
                                r"[,:]?\s+(.+)$", re.I)
_PROJECT_SUFFIX_RE = re.compile(r"^(.+?)\s+(?:in|on|for)\s+(?:my\s+|the\s+)?(.+?)\s+(?:project|repo|repository|codebase)$",
                                re.I)


_FIND_FILE_RE = re.compile(r"^(?:find|locate|where(?:'s| is))\s+(?:my|the)\s+(?:latest\s+|last\s+|newest\s+)?"
                           r"(.+?)(?:\s+(?:file|files|document))?$", re.I)
_STATUS_RE = re.compile(r"^(?:how(?:'s| is| are) (?:my |the |this )?(?:battery|computer|pc|laptop|system)"
                        r"(?: (?:doing|running|holding up|performing|health|status))?(?: right now| now| today)?|"
                        r"(?:is|are) (?:my |the )?(?:computer|pc|laptop|system) (?:ok(?:ay)?|fine|healthy|alright)|"
                        r"(?:battery|computer|pc|laptop|system) (?:status|level|health)|how much (?:battery|disk space|"
                        r"space|storage)(?: (?:is left|do i have|left))?|(?:check )?(?:my )?(?:battery|disk space|storage)|"
                        r"what(?:'s| is) (?:my |the )?(?:battery|charge)(?: level| percentage| left| at)?|"
                        r"(?:is|am) (?:my |the |i )?(?:laptop |battery )?(?:charging|plugged in))$",
                        re.I)
_SCREEN_RE = re.compile(r"^(?:what(?:'s| is) on (?:my|the) screen|(?:read|describe|summari[sz]e|explain) (?:my|the|this) "
                        r"screen|look at (?:my|the) screen(?: and)?|what does (?:this|the) (?:error|message|window|popup) "
                        r"say|(?:read|explain) (?:this|the) (?:error|message|window|popup)|(?:summari[sz]e|read|explain)(?: me)? (?:this|the|my) "
                        r"(?:page|article|document|doc|email|mail|web ?page|pdf|chart|graph|code)(?: on (?:my |the )?screen)?)(.*)$",
                        re.I)


def _computer_command(raw: str, now: datetime | None) -> Intent | None:
    """Tickets, opening apps/folders/sites, system controls, coding in a named project."""
    m = _SCREEN_RE.match(raw)
    if m:
        return Intent("screen", title=raw)
    if _STATUS_RE.match(raw):
        return Intent("pc_status")
    m = _FIND_FILE_RE.match(raw)
    if m and not _CODE_WORDS_RE.search(m.group(1)) or m and re.search(r"\b(file|pdf|document|photo|video)s?\b", raw, re.I):
        return Intent("find_file", title=m.group(1).strip())
    for pattern, action in _CALL_RES:
        if pattern.match(raw):
            return Intent("call", action=action)
    for pattern, action in _SYSTEM_RES:
        if pattern.match(raw):
            return Intent("system", action=action)
    from friday.web.tickets import parse_ticket

    ticket = parse_ticket(raw, now=now)
    if ticket:
        return Intent("ticket", title=ticket.describe(), when=ticket.when, extra={"ticket": ticket})
    m = _PROJECT_PREFIX_RE.match(raw)
    if m:
        return Intent("agent_task", title=m.group(2).strip(), extra={"project": m.group(1).strip()})
    m = _PROJECT_SUFFIX_RE.match(raw)
    if m and _CODE_WORDS_RE.search(m.group(1)) or m and re.match(r"^(?:fix|add|write|refactor|update|build|"
                                                                 r"implement|create|review|test|debug|run)\b",
                                                                 m.group(1), re.I):
        return Intent("agent_task", title=m.group(1).strip(), extra={"project": m.group(2).strip()})
    m = _OPEN_APP_RE.match(raw)
    if m and not re.search(_URL, m.group(1)) and not _NOT_APPS_RE.search(m.group(1)) and len(m.group(1)) <= 40:
        return Intent("open_app", title=m.group(1).strip())
    return None


def looks_like_question(text: str) -> bool:
    """A general question or chat request (answered by the LLM, not a coding agent)."""
    return bool(_QUESTION_RE.match(text.strip())) and not _CODE_WORDS_RE.search(text)


def parse_rules(text: str, now: datetime | None = None) -> Intent | None:
    """Deterministic parsing for clear phrasings. None when unsure."""
    raw = " ".join(text.split())
    lowered = raw.lower()
    learned = _direct_action(raw) or _learn_or_build(raw)
    if learned:
        return learned

    from friday.assistant import shortcuts

    steps = shortcuts.lookup(raw)
    if steps:
        return Intent("shortcut", title=shortcuts.norm(raw), extra={"steps": steps})

    from friday.screen import phrases as screen_phrases

    on_screen = screen_phrases.parse(raw)  # "scroll down", "in Notepad, type hello", "where is the bold button"
    if on_screen:
        return Intent(on_screen.kind, title=on_screen.title, extra=on_screen.extra)

    command = _assistant_command(raw, now)
    if command:
        return command

    if re.match(r"^(what'?s|what is|show( me)?|list|read( me)?|tell me|give me)\b.*\b(agenda|schedule|calendar|day|plan)\b",
                lowered) or \
            re.match(r"^(agenda|my day|brief(ing)?|daily brief(ing)?)\b", lowered):
        day, _ = extract_datetime(raw, now=now)
        return Intent("agenda", when=day)
    # Spoken-style questions about a day: "what's on tomorrow", "what do I have friday",
    # "am I free this afternoon". Only with a day, so "what's on reddit" isn't caught.
    if re.match(r"^(what'?s|what is|anything)\s+(on|happening|planned|scheduled)\b|^what do i have\b|"
                r"^(am i|are we)\s+(free|busy)\b", lowered):
        day, _ = extract_datetime(raw, now=now)
        if day:
            return Intent("agenda", when=day)

    if re.match(r"^(show|list|what are)\b.*\b(todos?|to-dos?|tasks|to do list|todo list)\b", lowered):
        return Intent("list_todos")

    m = re.match(r"^(?:every|each|daily|hourly|weekdays|weekends)\b", lowered)
    if m:
        # "every weekday at 8am brief me" / "every day at 9 remind me to stretch"
        sched = re.match(
            r"^((?:every|each)\s+[\w\s,:-]*?(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)?|day|weekday|weekend|hour|minutes?|hours?|"
            rf"{_WD})s?|daily|hourly|weekdays|weekends)\b(.*)$",
            raw, re.I,
        )
        if sched:
            schedule, rest = sched.group(1), _tidy(sched.group(2))
            at = re.match(r"^(at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\b(.*)$", rest, re.I)
            if at:
                schedule, rest = f"{schedule} {at.group(1)}", _tidy(at.group(2))
            rest_l = rest.lower()
            if re.search(r"\b(brief|briefing|agenda|summary of my day)\b", rest_l):
                return Intent("automate", repeat=schedule, action="briefing", title="Daily briefing")
            web = parse_web(rest)
            if web and web.kind == "research":
                return Intent("automate", repeat=schedule, action="research", title=web.title)
            if web and web.kind == "routine":
                return Intent("automate", repeat=schedule, action="web_routine", title=web.title)
            remind = re.match(r"^remind me (?:to |about )?(.+)$", rest, re.I)
            if remind:
                return Intent("automate", repeat=schedule, action="notify", title=_tidy(remind.group(1)))
            if rest:
                return Intent("automate", repeat=schedule, action="agent_task", title=rest)

    computer = _computer_command(raw, now)
    if computer and computer.kind in ("system", "ticket"):
        return computer

    web = parse_web(raw)
    if web:
        return web
    if computer:
        return computer

    if _TODO_START_RE.match(raw):
        todo = _parse_todo(raw, now)
        if todo:
            return todo

    m = re.match(r"^(?:remind me|set (?:a )?reminder|reminder)\b(.*)$", raw, re.I)
    if m:
        body = m.group(1)
        repeat = None
        rep = re.search(r"\b(every\s+[\w\s:]+?|daily|hourly|weekdays|weekends)\s*$", body, re.I)
        lead = re.match(r"^\s*((?:every|each)\b.+?|daily|hourly|weekdays|weekends)\s+(?:to|that|about)\s+(.+)$", body, re.I)
        if lead:
            repeat, body = lead.group(1), lead.group(2)
        elif rep:
            repeat, body = rep.group(1), body[: rep.start()]
        when, rest = extract_datetime(body, now=now)
        if when is None and repeat is None:
            return None
        return Intent("remind", title=_tidy(rest) or "Reminder", when=when, repeat=repeat)

    m = re.match(
        r"^(?:schedule|book|set up|setup|arrange|add|create|make)\s+(?:an?\s+|my\s+)?"
        r"(?:(?:appointment|meeting|call|event)\s+(?:with\s+|for\s+)?)?(.*)$",
        raw, re.I,
    )
    is_booking = bool(m) and (
        re.match(r"^(schedule|book|set up|setup|arrange)\b", lowered)
        or re.search(r"\b(appointment|meeting|event|call)\b", lowered)
    )
    if not is_booking and re.search(r"^(?:an?\s+)?(appointment|meeting|call)\s+with\b", lowered):
        m, is_booking = re.match(r"^(.*)$", raw), True
    if m and is_booking:
        body = m.group(1)
        duration, body = _extract_duration(body)
        location, body = _extract_location(body)
        when, rest = extract_datetime(body, now=now)
        if when is None:
            return None
        title = _tidy(re.sub(r"\b(appointment|meeting)\b", "", rest, flags=re.I)) or "Appointment"
        if re.search(r"\bwith\b", lowered) and not title.lower().startswith(("with", "call", "meeting")):
            if re.search(r"\b(?:appointment|meeting|call)\s+with\b", lowered):
                title = f"Meeting with {title}" if "meeting" in lowered else (
                    f"Call with {title}" if "call" in lowered else f"Appointment with {title}")
        return Intent("schedule", title=title[0].upper() + title[1:], when=when, duration=duration, location=location)

    return _parse_todo(raw, now)


_TODO_START_RE = re.compile(r"^(?:add\s+)?(?:a\s+)?(?:todo|to-do|task)\b|^add\s+.+\s+to\s+(?:my\s+)?(?:todo|to-do|task)", re.I)


def _parse_todo(raw: str, now: datetime | None) -> Intent | None:
    m = re.match(r"^(?:add\s+)?(?:a\s+)?(?:todo|to-do|task)[\s,:;-]+(.+)$", raw, re.I) or \
        re.match(r"^add\s+(.+?)\s+to\s+(?:my\s+)?(?:todo|to-do|task)?\s*list$", raw, re.I)
    if not m:
        return None
    body = m.group(1)
    when, rest = extract_datetime(re.sub(r"\b(?:by|due|before)\b", " ", body, flags=re.I), now=now)
    return Intent("todo", title=_tidy(rest) or _tidy(body), when=when)


_LLM_PROMPT = """You classify a user's request to a personal assistant called Friday.
Respond with ONLY a JSON object:
{{"kind": "<todo|remind|schedule|agenda|automate|list_todos|research|web_search|web_open|web_task|ticket|open_app|screen_task|briefing|cancel|done|free|chat|agent_task>",
  "title": "<short title/what, no date words>",
  "when": "<the date/time words exactly as the user wrote them, or empty>",
  "duration": "<duration words like '45 minutes', or empty>",
  "location": "<place, or empty>",
  "repeat": "<recurrence words like 'every weekday at 8am', or empty>",
  "url": "<website the request names, or empty>",
  "action": "<for automate: briefing|notify|agent_task|research>"}}

Kinds: todo = add to-do item; remind = one-off or repeating reminder; schedule = book an
appointment/meeting/event; agenda = show plans for a day; automate = do something on a
recurring schedule; list_todos = show to-dos; research = research a topic on the web and
write a cited report; web_search = list search results; web_open = open/read a web page;
web_task = do something on a website (check a price, find information by clicking around,
fill in a form); briefing = summary of the user's day; cancel = cancel one of the user's
appointments (title = which one); done = mark a to-do as finished (title = which one);
free = find free time in the calendar; ticket = book travel or entertainment tickets (train,
flight, bus, movie, concert, event); open_app = open an app, folder, file or website on this
computer (title = its name); screen_task = do something inside an app on this computer by clicking
and typing, like a person at the keyboard (e.g. "make the title bold in Word", "turn on dark mode in
this app"; title = the whole task); weather (title = place); news (title = topic or empty); note_add =
remember a fact (title = the fact); note_find = recall a remembered fact (title = what about);
timer; alarm; play = play music/video (title = what); message = send or check WhatsApp or email
(title = recipient); chat = a question or conversation Friday can answer
from general knowledge (facts, explanations, advice, jokes, maths); agent_task = coding or
work on files and folders for an AI coding agent.

Request: "{text}"
"""


async def parse_with_llm(text: str, now: datetime | None = None) -> Intent:
    """Classify with the local LLM. Raises on any failure (caller falls back)."""
    from friday.models import router as model_router
    from friday.models.parsing import parse_json_object

    response = await model_router.chat(
        messages=[{"role": "user", "content": _LLM_PROMPT.format(text=text.replace('"', "'"))}],
        role="fast",
        json_mode=True,
    )
    data = parse_json_object(response["content"])
    kind = data.get("kind")
    if kind not in KINDS:
        raise ValueError(f"unknown intent {kind!r}")
    if kind in _RULES_ONLY:  # these need details only the phrase rules fill in
        kind = "chat" if looks_like_question(text) else "agent_task"

    def opt(key):
        value = data.get(key)
        return str(value).strip() if value not in (None, "") else None

    when = None
    if opt("when"):
        try:
            when = parse_datetime(opt("when"), now=now)
        except TimeParseError:
            when = None
    duration = None
    if opt("duration"):
        try:
            duration = parse_duration(opt("duration"))
        except TimeParseError:
            duration = None
    action = opt("action") if opt("action") in AUTOMATE_ACTIONS else None
    extra = {"url": opt("url")} if opt("url") else {}
    if kind in ("web_open", "screenshot") and not extra:
        raise ValueError(f"{kind} without a url")
    title = text if kind in ("web_task", "screen_task") else (opt("title") or text)
    return Intent(kind, title=title, when=when, duration=duration, location=opt("location"),
                  repeat=opt("repeat"), action=action, source="llm", extra=extra)


# Words a request must contain before the model's guess of these kinds is believed. The small local model
# sometimes files "make a notepad file and write about yourself" as a note, or "who is the champion?" as a
# list of search links; those then go to the agents instead.
_KIND_CLUES = {
    "note_add": r"\b(?:remember|note|write (?:it |that )?down|don'?t forget)\b",
    "note_find": r"\b(?:remember|note|notes|told you|where did i)\b",
    "note_forget": r"\b(?:forget|delete|remove)\b",
    "web_search": r"\b(?:search|google|look up|links|results|websites?)\b",
    # Mouse and keyboard control only when the request is clearly about an app or the screen.
    "screen_task": r"\b(?:click|press|type|button|screen|window|app|tab|menu|field|scroll|select|bold|font|word|excel|"
                   r"powerpoint|notepad|paint|settings|explorer|chrome|edge|toolbar|ribbon|cell|column|row)\b",
}
_FILE_RE = re.compile(r"\b(?:notepad|text file|word file|document|\.txt|file on (?:my |the )?desktop)\b", re.I)


def _plausible(intent: Intent, text: str) -> bool:
    """Whether to trust the model's classification of ``text``."""
    if _FILE_RE.search(text) and intent.kind.startswith("note"):
        return False
    clue = _KIND_CLUES.get(intent.kind)
    return not clue or bool(re.search(clue, text, re.I))


_PLAIN_Q_RE = re.compile(r"^(?:who|what|when|where|why|which|how (?:many|much|old|far|long|big|tall|does|do|did|is|are)"
                         r"|tell me (?:a|an|some) (?:joke|fact|story|riddle)|(?:write|compose|make up) (?:me )?(?:a|an) "
                         r"(?:short )?(?:poem|story|joke|song|haiku|limerick)|explain|define|translate|how do (?:you|i) say)\b", re.I)
_PERSONAL_RE = re.compile(r"\b(?:my|mine|i|i'm|i've|our|remind|schedule|book|open|play|email|mail|inbox|calendar|"
                          r"todo|to-do|note|notes|file|files|folder|search|weather|news|ticket|call|message|send|set|"
                          r"turn|timer|alarm|meeting|appointment|reminder|screen|battery|computer|laptop|pc|"
                          r"yesterday|earlier|before|last time|ago)\b", re.I)


def is_plain_question(text: str) -> bool:
    """A general knowledge or creative request: answered by the chat model, no intent guessing needed."""
    t = " ".join(text.split())
    return bool(_PLAIN_Q_RE.match(t)) and not _PERSONAL_RE.search(t) and not _CODE_WORDS_RE.search(t)


async def understand(text: str, now: datetime | None = None, use_llm: bool = True) -> Intent:
    """Rules first, then the LLM, then treat it as an agent task."""
    intent = parse_rules(text, now=now)
    if intent:
        return intent
    if is_plain_question(text):  # skip the 2-3 s intent model: it would only say "chat"
        return Intent("chat", title=text, source="fast")
    if use_llm:
        try:
            guess = await parse_with_llm(text, now=now)
            if _plausible(guess, text):
                return guess
            log.info("LLM guessed %s for %r; not trusting it", guess.kind, text)
        except Exception as exc:
            log.info("LLM intent parsing unavailable: %s", exc)
    if looks_like_question(text):
        return Intent("chat", title=text, source="fallback")
    return Intent("agent_task", title=text, source="fallback")
