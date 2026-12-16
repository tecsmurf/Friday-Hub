"""
Windows plumbing for screen control: windows, the pointer and real input.

All ctypes, no extra packages. Every mouse and key event Friday sends is
tagged (``FRIDAY_TAG`` in ``dwExtraInfo``), so :mod:`friday.screen.watch`
can tell Friday's own input from yours: when you move the mouse or press a
key while she works, she stops; Esc twice stops her at once.

Coordinates are physical screen pixels. :func:`dpi_aware` puts the calling
thread in per-monitor DPI mode first, so window rectangles, the pointer,
screenshots and injected clicks all agree even at 125% or 150% scaling.

The SendInput code follows Freefall's Windows backend (MIT,
github.com/walidboulanouar/freefall).
"""

import ctypes
import logging
import os
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass

from friday.screen import keys as keymod

log = logging.getLogger(__name__)

FRIDAY_TAG = 0x0F81DA7  # "FRIDAY"-ish marker in dwExtraInfo

IS_WINDOWS = sys.platform == "win32"


class ScreenUnavailable(RuntimeError):
    """Screen control can't run here (not Windows, or the desktop is locked)."""


def _need_windows() -> None:
    if not IS_WINDOWS:
        raise ScreenUnavailable("Clicking and typing in other apps works on Windows only.")


# ── DPI ────────────────────────────────────────────────────────────────


def dpi_aware() -> None:
    """Per-monitor DPI awareness for the calling thread (Windows 10 1607+); harmless elsewhere."""
    if not IS_WINDOWS:
        return
    user32 = ctypes.windll.user32
    try:
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        if user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except AttributeError:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # already set, or a very old Windows
        pass


# ── Windows and the pointer ────────────────────────────────────────────


@dataclass
class Window:
    hwnd: int
    title: str
    app: str  # process name without .exe, lower case: "notepad", "chrome"
    pid: int
    rect: tuple[int, int, int, int]  # left, top, right, bottom (physical px)
    minimized: bool = False

    @property
    def width(self) -> int:
        return self.rect[2] - self.rect[0]

    @property
    def height(self) -> int:
        return self.rect[3] - self.rect[1]


def _user32():
    _need_windows()
    return ctypes.windll.user32


def _process_name(pid: int) -> str:
    if not IS_WINDOWS or not pid:
        return ""
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            name = os.path.basename(buf.value)
            return (name[:-4] if name.lower().endswith(".exe") else name).lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """The visible frame of a window (without the invisible resize border)."""
    user32 = _user32()
    rect = wintypes.RECT()
    try:
        # DWMWA_EXTENDED_FRAME_BOUNDS = 9: what you see, in physical pixels
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(rect),
                                                      ctypes.sizeof(rect)) == 0:
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        pass
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def window_info(hwnd: int) -> Window:
    user32 = _user32()
    length = user32.GetWindowTextLengthW(wintypes.HWND(hwnd))
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(wintypes.HWND(hwnd), buf, length + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return Window(hwnd=int(hwnd), title=buf.value, app=_process_name(pid.value), pid=pid.value,
                  rect=window_rect(hwnd), minimized=bool(user32.IsIconic(wintypes.HWND(hwnd))))


def foreground() -> Window | None:
    """The window you're working in, or None (locked screen, nothing focused)."""
    if not IS_WINDOWS:
        return None
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    hwnd = user32.GetForegroundWindow()
    return window_info(hwnd) if hwnd else None


def windows() -> list[Window]:
    """Visible top-level windows with a title, front to back."""
    user32 = _user32()
    found: list[Window] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def collect(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            # Skip tool windows (floating palettes, Friday's own orb and overlay)
            if not user32.GetWindowLongW(hwnd, -20) & 0x80:  # GWL_EXSTYLE, WS_EX_TOOLWINDOW
                try:
                    found.append(window_info(hwnd))
                except OSError:
                    pass
        return True

    user32.EnumWindows(proc(collect), 0)
    return found


def _class_name(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def popups_over(window: Window) -> list[Window]:
    """Open menus, dropdowns and popups shown over ``window`` (above it, front to back)."""
    user32 = _user32()
    user32.GetWindow.restype = wintypes.HWND
    found: list[Window] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def collect(hwnd, _lparam):
        if int(hwnd or 0) == window.hwnd:
            return False  # everything below the window is behind it
        if not user32.IsWindowVisible(hwnd):
            return True
        owner_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_pid))
        style = user32.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF  # GWL_STYLE
        is_menu = _class_name(hwnd) == "#32768"
        owned = int(user32.GetWindow(hwnd, 4) or 0) == window.hwnd  # GW_OWNER
        popup = bool(style & 0x80000000) and (style & 0x00C00000) != 0x00C00000  # WS_POPUP, no caption
        if is_menu or (owner_pid.value == window.pid and (owned or popup)):
            try:
                info = window_info(hwnd)
                if info.width > 2 and info.height > 2:
                    found.append(info)
            except OSError:
                pass
        return True

    user32.EnumWindows(proc(collect), 0)
    return found[:6]


def monitor_rect(hwnd: int | None = None) -> tuple[int, int, int, int]:
    """The monitor showing ``hwnd`` (or the primary monitor), as left, top, right, bottom."""
    user32 = _user32()

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    if hwnd:
        monitor = user32.MonitorFromWindow(wintypes.HWND(hwnd), 2)  # MONITOR_DEFAULTTONEAREST
    else:
        monitor = user32.MonitorFromPoint(wintypes.POINT(0, 0), 1)  # MONITOR_DEFAULTTOPRIMARY
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        width, height = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        return 0, 0, width, height
    r = info.rcMonitor
    return r.left, r.top, r.right, r.bottom


def cursor() -> tuple[int, int] | None:
    if not IS_WINDOWS:
        return None
    point = wintypes.POINT()
    if not ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
        return None
    return point.x, point.y


def bring_to_front(hwnd: int) -> bool:
    """Restore and focus a window.

    Windows only lets the app you're using move focus, so briefly join its
    input queue (AttachThreadInput), the usual way round that rule; if that
    isn't enough, hold Alt during the switch.
    """
    user32 = _user32()
    kernel32 = ctypes.windll.kernel32
    handle = wintypes.HWND(hwnd)
    if user32.IsIconic(handle):
        user32.ShowWindow(handle, 9)  # SW_RESTORE
    user32.GetForegroundWindow.restype = wintypes.HWND
    current = user32.GetForegroundWindow()
    ours = kernel32.GetCurrentThreadId()
    theirs = user32.GetWindowThreadProcessId(current, None) if current else 0
    attached = bool(theirs and theirs != ours and user32.AttachThreadInput(theirs, ours, True))
    try:
        user32.BringWindowToTop(handle)
        user32.SetForegroundWindow(handle)
    finally:
        if attached:
            user32.AttachThreadInput(theirs, ours, False)
    if _wait_foreground(hwnd, 0.5):
        return True
    alt = keymod.VK["alt"]
    _send([_vk(alt, up=False)])
    try:
        user32.SetForegroundWindow(handle)
    finally:
        _send([_vk(alt, up=True)])
    return _wait_foreground(hwnd, 1.0)


def _wait_foreground(hwnd: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while True:
        fg = foreground()
        if fg and fg.hwnd == int(hwnd):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


def _norm(text: str) -> str:
    return " ".join("".join(ch.lower() if ch.isalnum() else " " for ch in text).split())


# Spoken names whose process is called something else.
_PROCESS_NAMES = {
    "chrome": ("chrome",), "google chrome": ("chrome",), "edge": ("msedge",), "microsoft edge": ("msedge",),
    "word": ("winword",), "microsoft word": ("winword",), "excel": ("excel",), "powerpoint": ("powerpnt",),
    "vs code": ("code",), "vscode": ("code",), "visual studio code": ("code",), "file explorer": ("explorer",),
    "explorer": ("explorer",), "files": ("explorer",), "terminal": ("windowsterminal",), "whatsapp": ("whatsapp",),
    "settings": ("systemsettings", "applicationframehost"), "calculator": ("calculatorapp", "calculator"),
    "spotify": ("spotify",), "teams": ("ms-teams", "teams"), "outlook": ("olk", "outlook"),
    "notepad": ("notepad",), "paint": ("mspaint",), "discord": ("discord",), "telegram": ("telegram",),
}


def find_window(name: str) -> Window | None:
    """The best open window for a spoken app or window name ("notepad", "my budget sheet")."""
    wanted = _norm(name)
    if not wanted:
        return None
    procs = _PROCESS_NAMES.get(wanted, (wanted.replace(" ", ""),))
    found = windows()
    for w in found:
        if w.app in procs:
            return w
    for w in found:
        if wanted in _norm(w.title):
            return w
    return None


# ── Real input (SendInput) ─────────────────────────────────────────────

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x0001, 0x8000, 0x4000
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
BUTTON_DOWN = {"left": 0x0002, "right": 0x0008, "middle": 0x0020}
BUTTON_UP = {"left": 0x0004, "right": 0x0010, "middle": 0x0040}
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0001, 0x0002, 0x0004
WHEEL_DELTA = 120
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    item = INPUT()
    item.type = INPUT_MOUSE
    item.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, FRIDAY_TAG)
    return item


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    item = INPUT()
    item.type = INPUT_KEYBOARD
    item.ki = KEYBDINPUT(vk, scan, flags, 0, FRIDAY_TAG)
    return item


def normalize_absolute(x: float, y: float, left: int, top: int, width: int, height: int) -> tuple[int, int]:
    """A virtual-screen pixel -> SendInput's 0..65535 absolute coordinates."""

    def axis(value: float, origin: int, span: int) -> int:
        if span <= 1:
            return 0
        return max(0, min(65535, int(round((value - origin) * 65535 / (span - 1)))))

    return axis(x, left, width), axis(y, top, height)


def _send(items: list[INPUT]) -> None:
    if not items:
        return
    user32 = _user32()
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    array = (INPUT * len(items))(*items)
    sent = user32.SendInput(len(items), array, ctypes.sizeof(INPUT))
    if sent != len(items):
        raise ScreenUnavailable("Windows blocked the input. The app may be running as administrator "
                                "(Friday can't click into admin windows unless she runs as admin too), "
                                "or the screen is locked.")


def _move(x: int, y: int) -> INPUT:
    user32 = _user32()
    left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    width, height = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    nx, ny = normalize_absolute(x, y, left, top, width, height)
    return _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)


def _vk(vk: int, up: bool) -> INPUT:
    scan = int(_user32().MapVirtualKeyW(vk, 0)) & 0xFF
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in keymod.EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    return _key(vk=vk, scan=scan, flags=flags)


def move_to(x: int, y: int) -> None:
    _send([_move(x, y)])


def click(x: int, y: int, button: str = "left", count: int = 1) -> None:
    _send([_move(x, y)])
    time.sleep(0.03)
    for i in range(count):
        _send([_mouse(BUTTON_DOWN[button]), _mouse(BUTTON_UP[button])])
        if i + 1 < count:
            time.sleep(0.06)


def drag(x1: int, y1: int, x2: int, y2: int, steps: int = 12) -> None:
    _send([_move(x1, y1)])
    time.sleep(0.05)
    _send([_mouse(BUTTON_DOWN["left"])])
    try:
        for i in range(1, steps + 1):
            _send([_move(round(x1 + (x2 - x1) * i / steps), round(y1 + (y2 - y1) * i / steps))])
            time.sleep(0.015)
    finally:
        _send([_mouse(BUTTON_UP["left"])])


def scroll(x: int, y: int, notches_down: int = 0, notches_right: int = 0) -> None:
    items = [_move(x, y)]
    if notches_down:
        items.append(_mouse(MOUSEEVENTF_WHEEL, data=-notches_down * WHEEL_DELTA))  # wheel: negative = down
    if notches_right:
        items.append(_mouse(MOUSEEVENTF_HWHEEL, data=notches_right * WHEEL_DELTA))
    _send(items)


def send_keys(keys: list[str] | tuple[str, ...]) -> None:
    """Press a chord: modifiers down, the key down and up, modifiers up (in reverse)."""
    codes = []
    for name in keys:
        vk = keymod.VK.get(name)
        if vk is None:
            raise ValueError(f"unknown key {name!r}")
        codes.append(vk)
    items = [_vk(vk, up=False) for vk in codes] + [_vk(vk, up=True) for vk in reversed(codes)]
    _send(items)


def type_text(text: str) -> None:
    """Type any text (Unicode, so Hindi and emoji work too). Line breaks and tabs press Enter and Tab."""
    items: list[INPUT] = []
    for ch in text.replace("\r\n", "\n"):
        if ch in "\n\r\t":
            vk = keymod.VK["tab" if ch == "\t" else "enter"]
            items += [_vk(vk, up=False), _vk(vk, up=True)]
            continue
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):
            code = units[i] | (units[i + 1] << 8)
            items += [_key(scan=code, flags=KEYEVENTF_UNICODE), _key(scan=code, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    for start in range(0, len(items), 200):  # big pastes in chunks, so apps keep up
        _send(items[start:start + 200])
        time.sleep(0.01)


def release_all() -> None:
    """Let go of every modifier key (after a stop, nothing stays held down)."""
    if not IS_WINDOWS:
        return
    try:
        _send([_vk(keymod.VK[k], up=True) for k in keymod.MODIFIERS])
    except Exception as exc:  # best effort
        log.debug("release_all failed: %s", exc)
