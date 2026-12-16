"""
You stay in charge while Friday drives your screen.

* **Esc twice** within one second stops her at once, in every mode.
* **Your mouse or keyboard wins**: when you click, scroll, type or move the
  mouse more than a few pixels while she works, she stops and says so.

On Windows this is a listen-only low-level hook (WH_KEYBOARD_LL and
WH_MOUSE_LL): it never blocks or changes your input. Friday's own clicks and
keys carry a tag (``win.FRIDAY_TAG``) and are ignored. :class:`Watcher` is
plain logic, so it is tested on any OS with :meth:`Watcher.handle`.

Adapted from Freefall's kill switch and input monitor (MIT,
github.com/walidboulanouar/freefall).
"""

import ctypes
import logging
import math
import threading
import time
from collections.abc import Callable

from friday.screen import win

log = logging.getLogger(__name__)

ESC_VK = 0x1B
MOVE_TOLERANCE_PX = 40  # a nudge of the desk is not taking over


class Watcher:
    def __init__(self, on_stop: Callable[[str], None] | None = None, takeover: bool = True,
                 window_s: float = 1.0):
        self.on_stop = on_stop
        self.takeover = takeover
        self.window_s = window_s
        self.reason: str | None = None
        self.stopped = threading.Event()
        self.error: str | None = None
        self._last_esc: float | None = None
        self._anchor: tuple[int, int] | None = None
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._paused = 0

    # ── logic (testable anywhere) ──

    def stop(self, reason: str) -> None:
        if not self.stopped.is_set():
            self.reason = reason
            self.stopped.set()
            if self.on_stop:
                try:
                    self.on_stop(reason)
                except Exception:
                    log.debug("on_stop failed", exc_info=True)

    def pause(self):
        """While paused (Friday is asking you something), your keys and mouse don't count as taking over."""
        watcher = self

        class _Pause:
            def __enter__(self):
                watcher._paused += 1

            def __exit__(self, *exc):
                watcher._paused -= 1
                watcher._anchor = None

        return _Pause()

    def handle(self, kind: str, vk: int | None = None, tagged: bool = False, x: int | None = None,
               y: int | None = None, now: float | None = None) -> None:
        """Feed one input event: kind is key_down, mouse_down, scroll or mouse_move."""
        if tagged or self.stopped.is_set():
            return
        now = time.monotonic() if now is None else now
        if kind == "key_down" and vk == ESC_VK:
            if self._last_esc is not None and 0 <= now - self._last_esc <= self.window_s:
                self.stop("you pressed Esc twice")
            else:
                self._last_esc = now
            return
        if not self.takeover or self._paused:
            return
        if kind == "mouse_move":
            if x is None or y is None:
                return
            if self._anchor is None:
                self._anchor = (x, y)
                return
            if math.dist(self._anchor, (x, y)) > MOVE_TOLERANCE_PX:
                self.stop("you moved the mouse")
            return
        if kind == "key_down":
            self.stop("you pressed a key")
        elif kind == "mouse_down":
            self.stop("you clicked")
        elif kind == "scroll":
            self.stop("you scrolled")

    def reset_anchor(self, x: int | None = None, y: int | None = None) -> None:
        """Friday moved the pointer: measure your movement from there."""
        self._anchor = (x, y) if x is not None and y is not None else None

    # ── Windows hooks ──

    def start(self) -> "Watcher":
        if not win.IS_WINDOWS:
            self.error = "input watching needs Windows"
            return self
        self._thread = threading.Thread(target=self._run, name="friday-screen-watch", daemon=True)
        self._thread.start()
        if not self._ready.wait(2.0):
            self.error = "input watcher didn't start"
        return self

    def close(self) -> None:
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)
        self._thread_id = None

    def __enter__(self) -> "Watcher":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.close()

    def _run(self) -> None:  # pragma: no cover - needs a Windows desktop
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        lresult = ctypes.c_ssize_t
        hookproc = ctypes.WINFUNCTYPE(lresult, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hookproc, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HANDLE
        user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = lresult
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
        kernel32.GetModuleHandleW.restype = wintypes.HANDLE

        class KBD(ctypes.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        class MOUSE(ctypes.Structure):
            _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        kinds = {0x0200: "mouse_move", 0x0201: "mouse_down", 0x0204: "mouse_down", 0x0207: "mouse_down",
                 0x020B: "mouse_down", 0x020A: "scroll", 0x020E: "scroll"}

        def on_key(code, wparam, lparam):
            if code >= 0 and wparam in (0x0100, 0x0104):  # WM_KEYDOWN, WM_SYSKEYDOWN
                try:
                    info = KBD.from_address(lparam)
                    self.handle("key_down", int(info.vkCode), int(info.dwExtraInfo) == win.FRIDAY_TAG)
                except Exception:
                    pass
            return user32.CallNextHookEx(None, code, wparam, lparam)

        def on_mouse(code, wparam, lparam):
            if code >= 0 and wparam in kinds:
                try:
                    info = MOUSE.from_address(lparam)
                    self.handle(kinds[wparam], None, int(info.dwExtraInfo) == win.FRIDAY_TAG, info.pt.x, info.pt.y)
                except Exception:
                    pass
            return user32.CallNextHookEx(None, code, wparam, lparam)

        key_ref, mouse_ref = hookproc(on_key), hookproc(on_mouse)
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # make this thread's message queue
        module = kernel32.GetModuleHandleW(None)
        h_key = user32.SetWindowsHookExW(13, key_ref, module, 0)
        h_mouse = user32.SetWindowsHookExW(14, mouse_ref, module, 0)
        if not h_key or not h_mouse:
            self.error = f"couldn't watch the keyboard and mouse (Windows error {ctypes.get_last_error()})"
            for h in (h_key, h_mouse):
                if h:
                    user32.UnhookWindowsHookEx(h)
            self._ready.set()
            return
        self._thread_id = int(kernel32.GetCurrentThreadId())
        self._ready.set()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            user32.UnhookWindowsHookEx(h_key)
            user32.UnhookWindowsHookEx(h_mouse)
