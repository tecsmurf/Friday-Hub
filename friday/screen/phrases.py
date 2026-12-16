"""
Which spoken or typed requests are for the screen.

* instant commands ("scroll down", "next tab", "press ctrl+s", "click")    -> ``screen_do``
* tasks in an app ("in Notepad, type hello and save it", "click the Save
  button", "on my screen, turn on bold")                                     -> ``screen_task``
* "show me how to ...", "where is the ... button", "point to ..."           -> ``screen_guide``
* "in Excel, always put totals in bold" (a note for one app)                -> ``screen_note``

Only clear phrasings match. Anything else goes on to the rest of Friday.
"""

import re
from dataclasses import dataclass, field

from friday.screen import instant


@dataclass
class Match:
    kind: str
    title: str
    extra: dict = field(default_factory=dict)


_UI_NOUN = (r"(?:button|link|tab|menu|menu item|option|checkbox|check box|box|icon|item|toggle|switch|field|"
            r"text box|textbox|search bar|search box|dropdown|drop-down|setting)")
_ACTION_VERB = (r"(?:type|write|click|double[- ]click|right[- ]click|press|select|choose|open the|go to|find|search for|"
                r"turn (?:on|off)|switch (?:on|off)|change|set|scroll|make|add|delete|remove|close the|create|save|"
                r"rename|sort|format|insert|send|reply|fill|enter|check|uncheck|tick|untick|bold|"
                r"italic|underline|copy|paste|highlight|zoom|mute|unmute|sign in|log in|draw|move)")

_ON_SCREEN = re.compile(r"^(?:on|in)\s+(?:my|the|this)\s+(?:screen|window|app|page|tab|program)\s*[,:]?\s+(.+)$", re.I)
_USE_MOUSE = re.compile(r"^(?:use|using)\s+(?:the\s+|my\s+)?(?:mouse|keyboard|screen)"
                        r"(?:\s+and\s+(?:the\s+)?(?:mouse|keyboard))?\s*(?:to|and|,)\s+(.+)$", re.I)
_TAKE_CONTROL = re.compile(r"^(?:take\s+control(?:\s+of\s+(?:my|the)\s+(?:screen|computer|pc|laptop|mouse))?|"
                           r"control\s+(?:my|the)\s+(?:screen|computer|pc|laptop|mouse))\s*(?:and|to|,)\s+(.+)$", re.I)
_CLICK_ON = re.compile(r"^(?:click|tap|double[- ]click|right[- ]click)\s+(?:on\s+)?(?:the\s+)?(.+)$", re.I)
_PRESS_THING = re.compile(rf"^(?:press|hit|select|choose|check|uncheck|tick|untick|toggle|open|close|enable|disable|"
                          rf"(?:turn|switch)\s+(?:on|off))\s+(?:on\s+)?"
                          rf"(?:the\s+)?(.+?)\s+{_UI_NOUN}$", re.I)
_TYPE_INTO = re.compile(rf"^(?:fill\s+(?:in|out)|type|enter|write|put)\s+(.+?)\s+(?:in|into|on)\s+(?:the\s+)?"
                        rf"(.+?\s+)?{_UI_NOUN}$", re.I)
_IN_APP = re.compile(rf"^in\s+(?:the\s+|my\s+)?([\w .+-]{{2,30}}?)(?:\s+app)?\s*[,:]?\s+({_ACTION_VERB}\b.+)$", re.I)
_OPEN_AND = re.compile(rf"^(?:open|go to|switch to|launch)\s+(?:the\s+|my\s+)?([\w .+-]{{2,30}}?)(?:\s+app)?\s+"
                       rf"(?:and|then|and then)\s+({_ACTION_VERB}\b.+)$", re.I)

_GUIDE_SHOW = re.compile(r"^(?:can you\s+|could you\s+|please\s+)?(?:show|guide|walk|teach)\s+me\s+(?:through\s+)?"
                         r"(how|where)\b(.+)$", re.I)
_SCREENISH = re.compile(r"\b(?:here|this|screen|app|window|page|tab|button|menu|settings?|options?|toolbar|ribbon|"
                        r"icon|field|panel|sidebar|font|cell|column|row|sheet|slide|margin|header|footer|layout|"
                        r"taskbar|desktop|folder|file|tool)s?\b", re.I)
_GUIDE_WHERE = re.compile(rf"^where(?:'s|\s+is|\s+are|\s+do\s+i\s+find|\s+can\s+i\s+find)\s+(?:the\s+)?(.+?)\s+"
                          rf"{_UI_NOUN}s?(?:\s+(?:here|on\s+(?:my|the|this)\s+screen|in\s+this\s+(?:app|window|page)))?\??$",
                          re.I)
_GUIDE_POINT = re.compile(r"^(?:point\s+(?:to|at|out)|highlight|circle)\s+(?!back\b)(?:the\s+)?(.+)$", re.I)
_GUIDE_HOW_HERE = re.compile(r"^how\s+(?:do|can|should)\s+i\s+(.+?)\s+(?:here|on\s+(?:my|the|this)\s+screen|"
                             r"in\s+this\s+(?:app|window|page|program|tab))\??$", re.I)

_NOTE = re.compile(r"^(?:remember(?:\s+that)?\s+)?(?:when(?:ever)?\s+you(?:'re|\s+are)?\s+(?:use|using|in|working\s+in|"
                   r"work\s+in)|in)\s+(?:the\s+|my\s+)?([\w .+-]{2,30}?)(?:\s+app)?\s*,\s*"
                   r"((?:always|never|please|don'?t|do\s+not)\b.+)$", re.I)
_NOTE_FOR = re.compile(r"^(?:add\s+(?:an?\s+)?)?(?:app|screen)\s+note\s+for\s+(?:the\s+)?([\w .+-]{2,30}?)\s*[:,]\s*(.+)$",
                       re.I)


def known_app(name: str) -> bool:
    """A Windows app Friday knows by name (built-in list, process names, or desktop.apps in friday.yaml)."""
    from friday import desktop
    from friday.screen import win

    key = " ".join(re.sub(r"[^\w\s.+-]", " ", (name or "").lower()).split())
    key = re.sub(r"^(?:the|my)\s+", "", key)
    if not key or len(key) > 30:
        return False
    if key in desktop._WINDOWS_APPS or key in win._PROCESS_NAMES:
        return True
    try:
        configured = {desktop._norm(str(k)) for k in (desktop._config().get("apps") or {})}
    except Exception:
        configured = set()
    return key in configured


def _mentions_app(text: str) -> bool:
    m = re.search(r"\b(?:in|on|with)\s+(?:the\s+|my\s+)?([\w .+-]{2,30}?)(?:\s+app)?\s*\??$", text, re.I)
    return bool(m) and known_app(m.group(1))


def parse(text: str) -> Match | None:
    raw = " ".join((text or "").split())
    if not raw:
        return None
    commands = instant.match(raw)
    if commands:
        return Match("screen_do", raw, {"commands": commands})
    s = instant.clean(raw)

    m = _NOTE_FOR.match(s) or _NOTE.match(s)
    if m and known_app(m.group(1)):
        return Match("screen_note", m.group(2).strip(), {"app": m.group(1).strip()})

    m = _GUIDE_SHOW.match(s)
    if m and (m.group(1).lower() == "where" or _SCREENISH.search(m.group(2)) or _mentions_app(m.group(2))):
        return Match("screen_guide", s)
    if _GUIDE_WHERE.match(s) or _GUIDE_HOW_HERE.match(s):
        return Match("screen_guide", s)
    m = _GUIDE_POINT.match(s)
    if m and not re.match(r"^(?:out\s+)?(?:that|this|it)$", m.group(1), re.I):
        return Match("screen_guide", s)

    for pattern in (_ON_SCREEN, _USE_MOUSE, _TAKE_CONTROL):
        m = pattern.match(s)
        if m:
            return Match("screen_task", m.group(1).strip())
    for pattern in (_IN_APP, _OPEN_AND):
        m = pattern.match(s)
        if m and known_app(m.group(1)):
            return Match("screen_task", m.group(2).strip(), {"app": m.group(1).strip()})
    if _CLICK_ON.match(s) or _PRESS_THING.match(s) or _TYPE_INTO.match(s):
        return Match("screen_task", s)
    return None
