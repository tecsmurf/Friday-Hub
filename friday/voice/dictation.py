"""
Dictation: what you say is typed straight into Notepad (or whatever window is in front).

No language model is involved: each phrase is transcribed in English with the
fastest decoder settings and typed with SendInput the moment you pause, so
words appear a fraction of a second after you stop speaking.

Say "new line", "full stop", "comma" or "question mark" for punctuation, and
"stop dictation" (or "Friday, stop") to finish; the file is saved then.
"""

from __future__ import annotations

import ctypes
import logging
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

# ── Requests (set by the "dictate" intent, run by the hands-free loop) ─


@dataclass
class Request:
    notepad: bool = True
    initial: str = ""
    path: Path | None = None
    hwnd: int = 0


_pending: list[Request] = []
_lock = threading.Lock()


def request(notepad: bool = True, initial: str = "") -> Request:
    req = Request(notepad=notepad, initial=initial)
    with _lock:
        _pending.clear()
        _pending.append(req)
    return req


def take_request() -> Request | None:
    with _lock:
        return _pending.pop() if _pending else None


# ── Spoken punctuation and stop words ──────────────────────────────────

_STOP_RE = re.compile(r"^(?:(?:ok(?:ay)?|friday)[, ]+)*(?:stop|end|finish|done|close|quit|exit)\s*"
                      r"(?:the\s+)?(?:dictation|dictating|writing|typing|it|now|here)?(?:[, ]+friday)?$|"
                      r"^(?:that'?s (?:it|all)|i'?m done|we'?re done)(?:[, ]+friday)?$", re.I)
_SPOKEN = [
    (re.compile(r"\s*\b(?:new|next) paragraph\b[.,]?\s*", re.I), "\n\n"),
    (re.compile(r"\s*\b(?:new|next) line\b[.,]?\s*", re.I), "\n"),
    (re.compile(r"\s*\b(?:full stop|period)\b[.,]?", re.I), "."),
    (re.compile(r"\s*\bcomma\b[.,]?", re.I), ","),
    (re.compile(r"\s*\bquestion mark\b[.,?]?", re.I), "?"),
    (re.compile(r"\s*\bexclamation (?:mark|point)\b[.,!]?", re.I), "!"),
    (re.compile(r"\s*\bcolon\b[.,]?", re.I), ":"),
]


def is_stop(text: str) -> bool:
    return bool(_STOP_RE.match(text.strip(" .!?")))


def spoken_to_text(text: str) -> str:
    out = text.strip()
    for pattern, mark in _SPOKEN:
        out = pattern.sub(mark, out)
    return re.sub(r"([.,?!:])(?=[^\s\n.,?!:])", r"\1 ", out)


def join_phrase(previous_tail: str, phrase: str) -> str:
    """Add the space between phrases (none after a new line)."""
    if not phrase:
        return ""
    if not previous_tail or previous_tail.endswith(("\n", " ")) or phrase.startswith(("\n", ".", ",", "?", "!", ":")):
        return phrase
    return " " + phrase


# ── Typing (Windows SendInput, unicode, no keyboard layout surprises) ──

if sys.platform == "win32":
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _UNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_RETURN, VK_CONTROL, VK_MENU = 0x0D, 0x11, 0x12


def _key(vk: int = 0, scan: int = 0, flags: int = 0):
    i = INPUT(type=1)
    i.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return i


def _send(events: list) -> None:
    if not events:
        return
    arr = (INPUT * len(events))(*events)
    _user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


def type_text(text: str) -> None:
    """Type ``text`` into the window in front, in one go."""
    if sys.platform != "win32" or not text:
        return
    events = []
    for ch in text.replace("\r\n", "\n"):
        if ch == "\n":
            events += [_key(VK_RETURN), _key(VK_RETURN, flags=KEYEVENTF_KEYUP)]
            continue
        data = ch.encode("utf-16-le")
        for k in range(0, len(data), 2):  # characters outside the BMP are two UTF-16 units
            unit = int.from_bytes(data[k:k + 2], "little")
            events += [_key(scan=unit, flags=KEYEVENTF_UNICODE),
                       _key(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    for k in range(0, len(events), 16):  # small batches: the new Notepad garbles one big burst
        _send(events[k:k + 16])
        time.sleep(0.004)


# Editors that take text straight from a message, without focus or keystrokes.
_EDITOR_CLASSES = ("RichEditD2DPT", "RICHEDIT50W", "RichEdit20W", "Edit", "Scintilla")
EM_REPLACESEL, WM_GETTEXT, WM_GETTEXTLENGTH = 0x00C2, 0x000D, 0x000E


def find_editor(hwnd: int) -> int:
    """The text box inside a window (Notepad's editor), or 0."""
    if sys.platform != "win32" or not hwnd:
        return 0
    found: list[tuple[int, str]] = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def each(child, _):
        buf = ctypes.create_unicode_buffer(100)
        _user32.GetClassNameW(child, buf, 100)
        found.append((child, buf.value))
        return True

    _user32.EnumChildWindows(hwnd, proc(each), 0)
    for wanted in _EDITOR_CLASSES:
        for child, cls in found:
            if cls == wanted:
                return child
    return 0


def _send_message(hwnd: int, msg: int, wparam, lparam) -> int:
    f = _user32.SendMessageW
    f.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p)
    f.restype = ctypes.c_ssize_t
    return f(hwnd, msg, wparam, lparam)


CR, LF = chr(13), chr(10)


def _crlf(text: str) -> str:
    return _lf(text).replace(LF, CR + LF)


def _lf(text: str) -> str:
    return text.replace(CR + LF, LF).replace(CR, LF)


def insert_text(editor: int, text: str) -> None:
    """Put ``text`` at the caret of an editor control: instant, and works while you use other windows."""
    buf = ctypes.create_unicode_buffer(_crlf(text))
    _send_message(editor, EM_REPLACESEL, 1, ctypes.cast(buf, ctypes.c_void_p))


def editor_text(editor: int) -> str:
    n = _send_message(editor, WM_GETTEXTLENGTH, 0, None)
    buf = ctypes.create_unicode_buffer(n + 1)
    _send_message(editor, WM_GETTEXT, n + 1, ctypes.cast(buf, ctypes.c_void_p))
    return buf.value


def press_ctrl(letter: str) -> None:
    if sys.platform != "win32":
        return
    vk = ord(letter.upper())
    sc_ctrl, sc_key = _user32.MapVirtualKeyW(VK_CONTROL, 0), _user32.MapVirtualKeyW(vk, 0)
    time.sleep(0.15)  # let the window take in what was just typed
    _send([_key(VK_CONTROL, sc_ctrl)])
    time.sleep(0.03)
    _send([_key(vk, sc_key)])
    time.sleep(0.03)
    _send([_key(vk, sc_key, KEYEVENTF_KEYUP)])
    _send([_key(VK_CONTROL, sc_ctrl, KEYEVENTF_KEYUP)])


# ── Windows ────────────────────────────────────────────────────────────


def _windows() -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    if sys.platform != "win32":
        return found
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def each(hwnd, _):
        if _user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(300)
            _user32.GetWindowTextW(hwnd, buf, 300)
            if buf.value:
                found.append((hwnd, buf.value))
        return True

    _user32.EnumWindows(proc(each), 0)
    return found


def find_window(title_part: str) -> int:
    part = title_part.lower()
    for hwnd, title in _windows():
        if part in title.lower():
            return hwnd
    return 0


def focus(hwnd: int) -> bool:
    """Bring a window to the front (tapping Alt lets a background process do that)."""
    if sys.platform != "win32" or not hwnd:
        return False
    if _user32.GetForegroundWindow() == hwnd:
        return True
    _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    _send([_key(VK_MENU), _key(VK_MENU, flags=KEYEVENTF_KEYUP)])
    _user32.SetForegroundWindow(hwnd)
    time.sleep(0.05)
    return _user32.GetForegroundWindow() == hwnd


def new_note_path(folder: Path | None = None) -> Path:
    if folder is None:
        from friday.agents.team import special_folder

        folder = special_folder("desktop")
    return folder / f"Dictation {datetime.now():%Y-%m-%d %H-%M}.txt"


def open_notepad(path: Path, wait: float = 8.0) -> int:
    """Create ``path`` (empty) and open it in Notepad. Returns the window handle (0 if not found)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("", encoding="utf-8")
    subprocess.Popen(["notepad.exe", str(path)], close_fds=True)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        hwnd = find_window(path.stem)
        if hwnd:
            time.sleep(0.3)  # let Notepad finish loading the file before typing
            focus(hwnd)
            return hwnd
        time.sleep(0.1)
    return 0


@dataclass
class Session:
    """One dictation: where it types and what has been typed."""

    req: Request
    typed: list[str] = field(default_factory=list)
    latencies: list[float] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    editor: int = 0

    def start(self) -> str:
        if self.req.notepad:
            self.req.path = self.req.path or new_note_path()
            self.req.hwnd = open_notepad(self.req.path)
            where = f"Notepad ({self.req.path.name} on your Desktop)"
        else:
            self.req.hwnd = _user32.GetForegroundWindow() if sys.platform == "win32" else 0
            where = "the window in front"
        if self.req.initial:
            self.write(self.req.initial)
        return where

    def write(self, phrase: str, heard_at: float | None = None) -> None:
        text = join_phrase("".join(self.typed)[-1:], spoken_to_text(phrase))
        if not text:
            return
        if self.req.hwnd and not self.editor:
            self.editor = find_editor(self.req.hwnd)
        if self.editor:
            insert_text(self.editor, text)
            self.typed.append(text)
            if heard_at is not None:
                self.latencies.append(time.monotonic() - heard_at)
            return
        if self.req.hwnd and not (focus(self.req.hwnd) or focus(self.req.hwnd)):
            log.info("Dictation window isn't in front; not typing into another window")
            self.missed.append(text)
            return
        if self.missed:  # what couldn't be typed earlier goes first
            text, self.missed = "".join(self.missed) + text, []
        type_text(text)
        self.typed.append(text)
        if heard_at is not None:
            self.latencies.append(time.monotonic() - heard_at)

    def finish(self) -> str:
        if self.req.notepad and self.req.hwnd and focus(self.req.hwnd):
            press_ctrl("s")  # the file already exists, so this saves without a dialog
        if self.req.notepad and self.req.path and self.editor:
            time.sleep(0.5)
            text = _lf(editor_text(self.editor))
            if text.strip() and self.req.path.read_text(encoding="utf-8", errors="replace").strip() != text.strip():
                self.req.path.write_text(text, encoding="utf-8")  # Ctrl+S didn't land: save it ourselves
        words = len("".join(self.typed).split())
        return f"Done. I wrote {words} words" + (f" in {self.req.path.name}." if self.req.path else ".")
