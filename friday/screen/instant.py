"""
Instant screen commands: matched by rules, run in a few milliseconds, no model.

    scroll down | scroll up 5 | scroll down a bit | page down | scroll to the top
    next tab | previous tab | close this tab | new tab | reopen the closed tab
    zoom in | zoom out | reset zoom | full screen
    go back | go forward | reload | find on the page
    undo | redo | copy | paste | cut | select all | save this
    switch window | maximize the window | minimize this window | snap left
    press ctrl+s | press enter | hit escape
    click | double click | right click             (where the mouse pointer is)
    type "see you at 5"                            (into the focused field)
    again | a little more                          (repeat the last scroll, within 15 s)

Everything else, including phrases that only look like these ("type a reply
to Riya", "click the blue button"), goes to the screen agent or the rest of
Friday. The commands still pass the safety gate (closing a tab asks first).

Based on Freefall's instant grammar (MIT, github.com/walidboulanouar/freefall),
with Windows shortcuts.
"""

import re
import time

from friday.screen import keys as keymod
from friday.screen.commands import MAX_TYPE_CHARS, NOTCH_PX, Command

REPEAT_WINDOW_S = 15.0
_last_scroll: tuple[float, int, int] | None = None  # (time, dx, dy) of the last scroll Friday ran

_POLITE = re.compile(r"^(?:(?:please|ok(?:ay)?|hey|friday|now|just|can you|could you|will you|would you)[,\s]+)+",
                     re.I)
_TASKY = re.compile(r"\b(and|then|into|onto|with|for|from|about|after|before|until|so|that|which|if|reply|message|"
                    r"email|to)\b|[,;:!?]", re.I)
_ARTICLE = re.compile(r"^(a|an|the|my|some|this|that|new)\b", re.I)

_SCROLL = re.compile(r"^scroll\s+(up|down|left|right)(?:\s+(?:by\s+)?(\d{1,2})(?:\s+(?:times|notches|steps|lines))?|"
                     r"\s+(a\s+(?:little\s+)?bit|a\s+little|a\s+lot|more|some))?$", re.I)
_PAGE = re.compile(r"^(?:scroll\s+|go\s+)?(up|down)\s+(?:a|one)\s+(?:full\s+)?(?:page|screen)$|^page\s+(up|down)$", re.I)
_ENDS = re.compile(r"^(?:scroll|go|jump|move)\s+(?:to\s+)?(?:the\s+)?(top|bottom|start|end)(?:\s+of\s+(?:the\s+)?"
                   r"(?:page|document|file|list))?$", re.I)
_CLICK = re.compile(r"^(?:(double|right|left)[\s-]*)?click(?:\s+(?:here|there|it|that|this))?$", re.I)
_PRESS = re.compile(r"^(?:press|hit|tap|push)\s+(?:the\s+)?(.+?)(?:\s+(?:key|keys|button))?$", re.I)
_REPEAT = re.compile(r"^(?:(again|once\s+more|one\s+more\s+time|keep\s+(?:going|scrolling)|scroll\s+more|more)|"
                     r"((?:a\s+)?(?:little|tiny|bit|wee)(?:\s+bit)?\s+more))$", re.I)

# Exact phrases -> one key chord. Everything here is a standard Windows shortcut.
_SHORTCUTS: list[tuple[str, tuple[str, ...]]] = [
    (r"(?:go\s+to\s+(?:the\s+)?)?next\s+tab|switch\s+to\s+the\s+next\s+tab", ("ctrl", "tab")),
    (r"(?:go\s+to\s+(?:the\s+)?)?(?:previous|prev|last)\s+tab|switch\s+to\s+the\s+previous\s+tab",
     ("ctrl", "shift", "tab")),
    (r"(?:open\s+)?(?:a\s+)?new\s+tab", ("ctrl", "t")),
    (r"close\s+(?:this|the)\s+tab", ("ctrl", "w")),
    (r"(?:reopen|restore|bring\s+back)\s+(?:the\s+)?(?:last\s+)?closed\s+tab", ("ctrl", "shift", "t")),
    (r"(?:open\s+)?(?:a\s+)?new\s+window", ("ctrl", "n")),
    (r"zoom\s+in", ("ctrl", "=")),
    (r"zoom\s+out", ("ctrl", "-")),
    (r"reset\s+(?:the\s+)?zoom|(?:actual|normal)\s+size", ("ctrl", "0")),
    (r"(?:go\s+)?full\s*screen|(?:exit|leave)\s+full\s*screen", ("f11",)),
    (r"go\s+back(?:\s+a\s+page)?|back\s+a\s+page", ("alt", "left")),
    (r"go\s+forward(?:\s+a\s+page)?", ("alt", "right")),
    (r"reload(?:\s+(?:the|this)\s+page)?|refresh(?:\s+(?:the|this)\s+(?:page|window))?", ("f5",)),
    (r"find\s+(?:on|in)\s+(?:this|the)\s+page|(?:open\s+)?(?:the\s+)?find\s+bar|search\s+(?:on\s+)?(?:this|the)\s+page",
     ("ctrl", "f")),
    (r"undo(?:\s+(?:that|it|this))?", ("ctrl", "z")),
    (r"redo(?:\s+(?:that|it|this))?", ("ctrl", "y")),
    (r"copy(?:\s+(?:that|it|this|the\s+selection))?", ("ctrl", "c")),
    (r"paste(?:\s+(?:that|it|this|here))?", ("ctrl", "v")),
    (r"cut(?:\s+(?:that|it|this|the\s+selection))?", ("ctrl", "x")),
    (r"select\s+(?:all|everything)", ("ctrl", "a")),
    (r"save(?:\s+(?:this|it|the\s+file|the\s+document|my\s+work))?", ("ctrl", "s")),
    (r"switch\s+(?:the\s+)?(?:window|windows|apps?)|alt\s*tab", ("alt", "tab")),
    (r"maximi[sz]e(?:\s+(?:this|the))?(?:\s+window)?", ("win", "up")),
    (r"minimi[sz]e(?:\s+(?:this|the))?(?:\s+window)?", ("win", "down")),
    (r"snap\s+(?:(?:this|the)\s+window\s+)?(?:to\s+the\s+)?left", ("win", "left")),
    (r"snap\s+(?:(?:this|the)\s+window\s+)?(?:to\s+the\s+)?right", ("win", "right")),
]
_SHORTCUT_RES = [(re.compile(f"^(?:{rx})$", re.I), chord) for rx, chord in _SHORTCUTS]


def _quoted(s: str) -> str | None:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    if len(s) >= 2 and s[0] == "“" and s[-1] == "”":
        return s[1:-1]
    return None


def clean(text: str) -> str:
    s = " ".join((text or "").split())
    s = _POLITE.sub("", s).replace("’", "'")
    s = re.sub(r"[\s,]+please$", "", s, flags=re.I)
    return s.rstrip(" .!").strip()


def match(text: str, now: float | None = None) -> list[Command] | None:
    """The commands an instant phrase stands for, or None (not an instant command).

    Scrolls and clicks without coordinates (``scroll`` with two numbers, ``click``
    with none) mean "where the pointer is"; the runner fills that in.
    """
    s = clean(text)
    if not s or len(s) > MAX_TYPE_CHARS + 10 or "\n" in s:
        return None
    low = s.lower()
    now = time.monotonic() if now is None else now

    m = re.match(r"^type\s+(.+)$", s, re.I)
    if m:
        body = _quoted(m.group(1))
        if body is None:
            body = m.group(1)
            if _ARTICLE.match(body) or _TASKY.search(body) or len(body.split()) > 6:
                return None
        if not body or not body.isprintable():
            return None
        return [Command("type", text=body)]

    for pattern, chord in _SHORTCUT_RES:
        if pattern.match(low):
            return [Command("press", keys=chord)]

    m = _SCROLL.match(low)
    if m:
        notches = int(m.group(2)) if m.group(2) else 3
        if m.group(3):
            notches = 8 if "lot" in m.group(3) else 3 if m.group(3) in ("more", "some") else 1
        if not 1 <= notches <= 30:
            return None
        amount = notches * NOTCH_PX
        direction = m.group(1)
        dx = amount if direction == "right" else -amount if direction == "left" else 0
        dy = amount if direction == "down" else -amount if direction == "up" else 0
        return [Command("scroll", nums=(dx, dy))]
    m = _PAGE.match(low)
    if m:
        return [Command("press", keys=("pagedown",) if (m.group(1) or m.group(2)) == "down" else ("pageup",))]
    m = _ENDS.match(low)
    if m:
        return [Command("press", keys=("ctrl", "home") if m.group(1) in ("top", "start") else ("ctrl", "end"))]

    m = _CLICK.match(low)
    if m:
        kind = (m.group(1) or "left").lower()
        if kind == "double":
            return [Command("click", count=2)]
        return [Command("click", button="right" if kind == "right" else "left")]

    m = _PRESS.match(low)
    if m:
        words = m.group(1).replace("+", " + ").split()
        words = [w for w in words if w not in ("+", "and", "then")]
        if not words or len(words) > 4:
            return None
        parsed = keymod.parse_combo("+".join(words)) or keymod.parse_combo("".join(words))
        if parsed is None:
            return None
        return [Command("press", keys=tuple(parsed))]

    m = _REPEAT.match(low)
    if m and _last_scroll is not None:
        at, dx, dy = _last_scroll
        if 0 <= now - at <= REPEAT_WINDOW_S and (dx or dy):
            scale = 0.5 if m.group(2) else 1.0
            return [Command("scroll", nums=(_scaled(dx, scale), _scaled(dy, scale)))]
    return None


def remember_scroll(dx: int, dy: int, now: float | None = None) -> None:
    global _last_scroll
    _last_scroll = (time.monotonic() if now is None else now, dx, dy)


def forget_scroll() -> None:
    global _last_scroll
    _last_scroll = None


def _scaled(value: int, scale: float) -> int:
    if not value:
        return 0
    size = max(NOTCH_PX, int(abs(value) * scale / NOTCH_PX) * NOTCH_PX)
    return size if value > 0 else -size
