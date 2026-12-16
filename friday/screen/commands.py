"""
The screen command language: one short command per line.

The screen agent's model answers with lines like ``click 412 230`` or
``type "hello"``; Friday parses each line here, checks it with the safety
gate and then runs it. The same lines can be typed by hand
(``friday screen run "press ctrl+s"``) or sent by another agent over MCP.

Acting (changes the computer)::

    move X Y                  click X Y [left|right|middle] [xN]     double X Y
    drag X1 Y1 X2 Y2          scroll X Y DX DY  (DY > 0 scrolls down)  scroll down [N]
    type "text"               press KEY[+KEY]                         open "App, folder or site"
    press #N                  type #N "text"                          focus #N        (element N of the list)

Talking and pacing::

    say "short reply"         note "remember this"                    wait MS
    inspect X Y W H           done "summary"

Guide mode (drawn on a see-through overlay, never clicked)::

    answer "full answer"      point X Y ["label"] | point #N ["label"]
    box X Y W H ["label"] | box #N ["label"]     circle X Y R ["label"]
    arrow X1 Y1 X2 Y2 ["label"]                  step K X Y ["label"]     label X Y "text"     clear

Coordinates are pixels of the screenshot the model was shown. Small local
models often answer in other shapes (``click(412, 230)``, a JSON tool call,
a numbered list), so :func:`parse_reply` normalises those first.

The grammar follows Freefall's (MIT, github.com/walidboulanouar/freefall).
"""

import json
import re
from dataclasses import dataclass

from friday.screen import keys as keymod

MAX_TYPE_CHARS = 2000
MAX_TEXT_CHARS = 1500
MAX_WAIT_MS = 10_000
MAX_CLICKS = 3
NOTCH_PX = 120  # one mouse-wheel notch is about 120 screenshot pixels

ACTING = frozenset({"move", "click", "double", "drag", "scroll", "type", "press", "focus", "open"})
DRAWING = frozenset({"point", "box", "circle", "arrow", "step", "label", "clear"})
TALKING = frozenset({"say", "note", "answer", "done", "wait", "inspect"})
VERBS = ACTING | DRAWING | TALKING

_ALIASES = {
    "left_click": "click", "leftclick": "click", "tap": "click", "mouse_click": "click",
    "double_click": "double", "doubleclick": "double", "dblclick": "double",
    "mouse_move": "move", "moveto": "move", "move_to": "move", "hover": "move",
    "left_click_drag": "drag", "drag_to": "drag",
    "type_text": "type", "write": "type", "input": "type", "enter_text": "type",
    "key": "press", "keys": "press", "hotkey": "press", "keypress": "press", "press_key": "press", "shortcut": "press",
    "sleep": "wait", "pause": "wait",
    "finish": "done", "finished": "done", "terminate": "done", "complete": "done", "stop": "done",
    "speak": "say", "reply": "say", "tell": "say",
    "highlight": "box", "rect": "box", "rectangle": "box", "outline": "box",
    "zoom": "inspect", "launch": "open", "switch_to": "open",
}
_RIGHT_ALIASES = {"right_click", "rightclick", "context_click"}
_MIDDLE_ALIASES = {"middle_click", "middleclick"}


class CommandError(ValueError):
    """A line that isn't a valid command; the message says why."""


@dataclass(frozen=True)
class Command:
    verb: str
    nums: tuple[int, ...] = ()
    text: str = ""
    element: int | None = None
    button: str = "left"
    count: int = 1
    keys: tuple[str, ...] = ()

    @property
    def acts(self) -> bool:
        return self.verb in ACTING

    @property
    def draws(self) -> bool:
        return self.verb in DRAWING

    def line(self) -> str:
        """The command written back as one canonical line (for logs and the model's history)."""
        el = f"#{self.element}" if self.element is not None else ""
        if self.verb == "click":
            nums = " ".join(str(n) for n in self.nums)
            extra = (f" {self.button}" if self.button != "left" else "") + (f" x{self.count}" if self.count > 1 else "")
            return f"click {nums}{extra}"
        if self.verb == "press":
            return f"press {el}" if el else "press " + keymod.chord(self.keys)
        if self.verb == "scroll" and len(self.nums) == 2:
            dx, dy = self.nums
            direction = "down" if dy > 0 else "up" if dy < 0 else "right" if dx > 0 else "left"
            return f"scroll {direction} {max(1, round(abs(dy or dx) / NOTCH_PX))}"
        parts = [self.verb] + ([el] if el else []) + [str(n) for n in self.nums]
        if self.text or self.verb in ("type", "say", "note", "answer", "open", "label"):
            parts.append(quote(self.text))
        return " ".join(parts)


def quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'


_SMART = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "«": '"', "»": '"'})
_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "'": "'", "\\": "\\"}


def tokenize(line: str) -> list[tuple[str, bool]]:
    """Split a line into (token, was_quoted) pairs. Quotes may use \\" \\n \\t escapes."""
    out: list[tuple[str, bool]] = []
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if ch.isspace() or ch == ",":
            i += 1
            continue
        if ch in "\"'":
            quote_ch, i, buf = ch, i + 1, []
            while i < n and line[i] != quote_ch:
                if line[i] == "\\" and i + 1 < n:
                    buf.append(_ESCAPES.get(line[i + 1], "\\" + line[i + 1]))
                    i += 2
                    continue
                buf.append(line[i])
                i += 1
            if i >= n:
                raise CommandError("a quote is never closed")
            out.append(("".join(buf), True))
            i += 1
            continue
        j = i
        while j < n and not line[j].isspace() and line[j] not in ",\"":
            j += 1
        out.append((line[i:j], False))
        i = j
    return out


def _int(token: str) -> int:
    try:
        value = float(token)
    except ValueError:
        raise CommandError(f"{token!r} is not a number") from None
    if value != value or abs(value) > 100_000:
        raise CommandError(f"{token!r} is out of range")
    return int(round(value))


def _element(token: str) -> int | None:
    m = re.fullmatch(r"#(\d{1,4})", token)
    return int(m.group(1)) if m else None


def _rest_text(tokens: list[tuple[str, bool]], start: int) -> str:
    """Quoted text, or the rest of the line when the model forgot the quotes."""
    rest = tokens[start:]
    if not rest:
        return ""
    if len(rest) == 1 or rest[0][1]:
        return rest[0][0]
    return " ".join(t for t, _q in rest)


def _wait_ms(token: str) -> int:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(ms|s|sec|secs|seconds?)?", token.lower())
    if not m:
        raise CommandError(f"wait needs milliseconds, not {token!r}")
    value = float(m.group(1))
    unit = m.group(2) or ("s" if value <= 10 and "." in m.group(1) else "ms")
    ms = int(value * 1000) if unit != "ms" else int(value)
    return max(0, min(MAX_WAIT_MS, ms))


def parse_line(line: str) -> Command:
    """One command line -> :class:`Command`; raises :class:`CommandError`."""
    text = (line or "").translate(_SMART).strip()
    if not text:
        raise CommandError("empty line")
    tokens = tokenize(text)
    if not tokens or tokens[0][1]:
        raise CommandError("a command starts with a word")
    raw_verb = tokens[0][0].lower().rstrip(":")
    args = tokens[1:]
    # Two-word spellings: "double click 10 20", "right click 10 20", "scroll down 3"
    if raw_verb in ("double", "right", "middle", "left") and args and args[0][0].lower() == "click":
        raw_verb, args = f"{raw_verb}_click" if raw_verb != "double" else "double", args[1:]
    button = "right" if raw_verb in _RIGHT_ALIASES else "middle" if raw_verb in _MIDDLE_ALIASES else "left"
    verb = "click" if raw_verb in _RIGHT_ALIASES | _MIDDLE_ALIASES else _ALIASES.get(raw_verb, raw_verb)
    if verb not in VERBS:
        raise CommandError(f"unknown command {raw_verb!r}")
    words = [t for t, _q in args]
    element = _element(words[0]) if words else None

    def nums(count: int, at: int = 0) -> tuple[int, ...]:
        got = words[at:at + count]
        if len(got) < count:
            raise CommandError(f"{verb} needs {count} numbers")
        return tuple(_int(w) for w in got)

    def label(at: int) -> str:
        return _rest_text(args, at)[:120]

    if verb in ("click", "double"):
        if element is not None:
            return Command("press", element=element)
        x, y = nums(2)
        count = 2 if verb == "double" else 1
        for word in words[2:]:
            w = word.lower()
            if w in ("left", "right", "middle"):
                button = w
            elif re.fullmatch(r"x?\d", w):
                count = int(w.lstrip("x"))
            else:
                raise CommandError(f"unexpected {word!r} after click")
        if not 1 <= count <= MAX_CLICKS:
            raise CommandError("click count must be 1-3")
        return Command("click", nums=(x, y), button=button, count=count)
    if verb == "move":
        return Command("move", nums=nums(2))
    if verb == "drag":
        return Command("drag", nums=nums(4))
    if verb == "scroll":
        if words and words[0].lower() in ("up", "down", "left", "right"):
            direction = words[0].lower()
            notches = _int(words[1]) if len(words) > 1 else 3
            if not 1 <= notches <= 30:
                raise CommandError("scroll by 1-30 notches")
            amount = notches * NOTCH_PX
            dx = amount if direction == "right" else -amount if direction == "left" else 0
            dy = amount if direction == "down" else -amount if direction == "up" else 0
            return Command("scroll", nums=(dx, dy))
        x, y, dx, dy = nums(4)
        if not (dx or dy):
            raise CommandError("scroll needs a direction")
        return Command("scroll", nums=(x, y, dx, dy))
    if verb == "type":
        if element is not None:
            body = _rest_text(args, 1)
            if len(body) > MAX_TYPE_CHARS:
                raise CommandError(f"type is limited to {MAX_TYPE_CHARS} characters")
            return Command("type", element=element, text=body)
        body = _rest_text(args, 0)
        if not body:
            raise CommandError("type needs the text in quotes")
        if len(body) > MAX_TYPE_CHARS:
            raise CommandError(f"type is limited to {MAX_TYPE_CHARS} characters")
        return Command("type", text=body)
    if verb == "press":
        if element is not None:
            return Command("press", element=element)
        if not words:
            raise CommandError("press needs a key, e.g. press ctrl+s")
        joined = "".join(words)
        combo = joined if "+" in joined or keymod.normalize(joined) else "+".join(words)
        parsed = keymod.parse_combo(combo)
        if parsed is None:
            raise CommandError(f"unknown key {combo!r}")
        return Command("press", keys=tuple(parsed))
    if verb == "focus":
        if element is None:
            raise CommandError("focus needs an element, e.g. focus #3")
        return Command("focus", element=element)
    if verb == "open":
        name = _rest_text(args, 0).strip()
        if not name or len(name) > 300:
            raise CommandError("open needs an app, folder or web address")
        return Command("open", text=name)
    if verb == "wait":
        return Command("wait", nums=(_wait_ms(words[0]) if words else 1000,))
    if verb == "inspect":
        return Command("inspect", nums=nums(4))
    if verb in ("say", "note", "answer", "done"):
        body = _rest_text(args, 0)[:MAX_TEXT_CHARS]
        if not body and verb != "done":
            raise CommandError(f"{verb} needs text in quotes")
        return Command(verb, text=body)
    if verb == "clear":
        return Command("clear")
    if verb in ("point", "box"):
        if element is not None:
            return Command(verb, element=element, text=label(1))
        count = 2 if verb == "point" else 4
        return Command(verb, nums=nums(count), text=label(count))
    if verb == "circle":
        return Command("circle", nums=nums(3), text=label(3))
    if verb == "arrow":
        return Command("arrow", nums=nums(4), text=label(4))
    if verb == "step":
        return Command("step", nums=nums(3), text=label(3))
    if verb == "label":
        x, y = nums(2)
        body = label(2)
        if not body:
            raise CommandError("label needs text")
        return Command("label", nums=(x, y), text=body)
    raise CommandError(f"unknown command {raw_verb!r}")  # pragma: no cover


# ── Normalising what small models actually write ──────────────────────

_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_BULLET_RE = re.compile(r"^\s*(?:[-*•>]+|\d{1,2}[.)]|step\s+\d+\s*[:.)-])\s+", re.I)
_COMMENT_RE = re.compile(r"\s(?:#|//|--)\s")


def _strip_comment(line: str) -> str:
    """Drop a trailing ``# comment`` / ``// comment`` that sits outside any quotes."""
    in_quote = False
    for i, ch in enumerate(line):
        if ch == '"' and (i == 0 or line[i - 1] != "\\"):
            in_quote = not in_quote
        elif not in_quote and ch.isspace() and _COMMENT_RE.match(line, i):
            return line[:i].rstrip()
    return line


_PAREN_TAIL_RE = re.compile(r"\s+\([^()\"]*\)\s*$")
_CALL_RE = re.compile(r"^\s*([A-Za-z_]+)\s*\((.*)\)\s*;?\s*$")


def _from_call(line: str) -> str:
    """``click(412, 230)`` -> ``click 412 230``; ``hotkey("ctrl", "s")`` -> ``hotkey ctrl s``."""
    m = _CALL_RE.match(line)
    if not m:
        return line
    verb, inner = m.group(1), m.group(2)
    inner = re.sub(r"\b[a-z_]+\s*=\s*", "", inner)  # keyword arguments: x=10, text="hi"
    inner = inner.replace("[", " ").replace("]", " ")
    try:
        tokens = tokenize(inner)
    except CommandError:
        return line
    if verb.lower() in ("hotkey", "key", "keys", "press", "press_key") and all(t[1] for t in tokens) and len(tokens) > 1:
        return f"{verb} " + "+".join(t for t, _q in tokens)
    return verb + " " + " ".join(quote(t) if q else t for t, q in tokens)


def _from_json(obj) -> list[str]:
    """Qwen's computer-use tool call (and similar JSON) -> command lines."""
    if isinstance(obj, list):
        return [line for item in obj for line in _from_json(item)]
    if not isinstance(obj, dict):
        return []
    if isinstance(obj.get("arguments"), dict):
        obj = obj["arguments"]
    elif isinstance(obj.get("args"), dict):
        obj = {**obj["args"], "action": obj.get("action") or obj["args"].get("action")}
    action = str(obj.get("action") or obj.get("type") or obj.get("command") or "").lower()
    if not action:
        return []
    coord = obj.get("coordinate") or obj.get("coordinates") or obj.get("position") or obj.get("point")
    if coord is None and "x" in obj and "y" in obj:
        coord = [obj["x"], obj["y"]]
    xy = " ".join(str(v) for v in coord[:2]) if isinstance(coord, (list, tuple)) and len(coord) >= 2 else ""
    text = obj.get("text") or obj.get("value") or obj.get("content") or ""
    if action in ("left_click", "click", "tap"):
        return [f"click {xy}"] if xy else []
    if action in ("right_click", "middle_click", "double_click", "triple_click"):
        if not xy:
            return []
        return {"right_click": [f"click {xy} right"], "middle_click": [f"click {xy} middle"],
                "double_click": [f"double {xy}"], "triple_click": [f"click {xy} x3"]}[action]
    if action in ("mouse_move", "move", "hover"):
        return [f"move {xy}"] if xy else []
    if action in ("left_click_drag", "drag"):
        start = obj.get("start_coordinate") or obj.get("from")
        end = coord if start else obj.get("to")
        if isinstance(start, (list, tuple)) and isinstance(end, (list, tuple)):
            return [f"drag {start[0]} {start[1]} {end[0]} {end[1]}"]
        return []
    if action in ("type", "type_text", "input"):
        return [f"type {quote(str(text))}"] if text else []
    if action in ("key", "keys", "hotkey", "press"):
        k = obj.get("keys") or obj.get("key") or text
        k = "+".join(k) if isinstance(k, list) else str(k)
        return [f"press {k}"] if k else []
    if action == "scroll":
        pixels = obj.get("pixels") or obj.get("amount") or obj.get("scroll_amount") or 0
        direction = str(obj.get("direction") or obj.get("scroll_direction") or "").lower()
        try:
            amount = int(float(pixels))
        except (TypeError, ValueError):
            amount = 0
        if direction in ("up", "down", "left", "right"):
            notches = max(1, min(30, abs(amount) // NOTCH_PX or 3))
            return [f"scroll {direction} {notches}"]
        if amount:
            dy = -amount  # Qwen: positive pixels scroll up
            return [f"scroll {xy} 0 {dy}"] if xy else [f"scroll {'up' if dy < 0 else 'down'} 3"]
        return []
    if action in ("wait", "sleep"):
        seconds = obj.get("time") or obj.get("seconds") or obj.get("duration") or 1
        try:
            return [f"wait {int(float(seconds) * 1000)}"]
        except (TypeError, ValueError):
            return ["wait 1000"]
    if action in ("terminate", "done", "finish", "stop"):
        return [f"done {quote(str(obj.get('status') or text or ''))}"]
    if action in ("answer", "say", "response"):
        return [f"answer {quote(str(text))}"] if text else []
    if action == "open":
        return [f"open {quote(str(text or obj.get('app') or obj.get('name') or ''))}"]
    return []


def normalize_reply(reply: str) -> list[str]:
    """A model's reply -> candidate command lines (fences, bullets, calls and JSON unwrapped)."""
    text = (reply or "").translate(_SMART)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    text = re.sub(r"</?tool_call>", "\n", text, flags=re.I)
    lines: list[str] = []
    stripped = text.strip()
    if stripped.startswith(("{", "[")):
        try:
            return _from_json(json.loads(stripped))
        except ValueError:
            pass
    for raw in text.splitlines():
        if _FENCE_RE.match(raw):
            continue
        line = _BULLET_RE.sub("", raw).strip().strip("`").strip()
        line = _strip_comment(line)
        if not _CALL_RE.match(line):
            line = _PAREN_TAIL_RE.sub("", line)
        if not line:
            continue
        if line.startswith("{"):
            try:
                lines.extend(_from_json(json.loads(line)))
                continue
            except ValueError:
                pass
        lines.append(_from_call(line))
    return lines


def parse_reply(reply: str, limit: int = 12) -> tuple[list[Command], list[str]]:
    """All valid commands in a reply (at most ``limit``) and the lines that weren't commands."""
    commands: list[Command] = []
    rejected: list[str] = []
    for line in normalize_reply(reply):
        try:
            commands.append(parse_line(line))
        except CommandError:
            rejected.append(line[:200])
        if len(commands) >= limit:
            break
    return commands, rejected
