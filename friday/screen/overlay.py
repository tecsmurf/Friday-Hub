"""
A see-through layer over your screen where Friday shows what she's doing.

* While she works, a soft pink ring marks the spot she's about to click.
* In Guide mode she points, circles, boxes and numbers things for you, and
  shows her answer on a small card. Nothing there can be clicked: your
  mouse goes straight through to the app underneath.

The layer runs as its own small process (``python -m friday.screen.overlay``)
that reads one JSON message per line on stdin, so its window never blocks
Friday's voice or orb. It hides itself from screenshots (Windows 10 2004+),
so the screen model never sees Friday's own drawings. Plain tkinter.
"""

import json
import logging
import queue
import subprocess
import sys
import threading

log = logging.getLogger(__name__)

TRANSPARENT = "#010203"
PINK = "#ec7096"
PEACH = "#f59a6b"
SOFT = "#ffb3c8"
INK = "#b2456e"
WHITE = "#ffffff"


class Overlay:
    """Friday's side: start the layer once, then send shapes in screen pixels. Never raises."""

    def __init__(self, rect: tuple[int, int, int, int]):
        self.rect = rect
        self.proc: subprocess.Popen | None = None

    def start(self) -> "Overlay":
        if sys.platform != "win32":
            return self
        left, top, right, bottom = self.rect
        try:
            self.proc = subprocess.Popen(
                [sys.executable, "-m", "friday.screen.overlay", str(left), str(top), str(right - left),
                 str(bottom - top)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), text=True, encoding="utf-8")
        except OSError as exc:
            log.info("overlay unavailable: %s", exc)
            self.proc = None
        return self

    def send(self, message: dict) -> None:
        if not self.proc or self.proc.poll() is not None or not self.proc.stdin:
            return
        try:
            self.proc.stdin.write(json.dumps(message) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            self.proc = None

    def ring(self, x: int, y: int, label: str = "", seconds: float = 1.2) -> None:
        self.send({"op": "ring", "x": x, "y": y, "label": label, "seconds": seconds})

    def draw(self, shapes: list[dict], seconds: float = 20) -> None:
        self.send({"op": "draw", "shapes": shapes, "seconds": seconds})

    def card(self, text: str, seconds: float = 25) -> None:
        self.send({"op": "card", "text": text, "seconds": seconds})

    def clear(self) -> None:
        self.send({"op": "clear"})

    def close(self, linger: bool = False) -> None:
        """Stop the layer; with ``linger`` the drawings stay up until their time runs out."""
        if not self.proc:
            return
        if not linger:
            self.send({"op": "quit"})
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass
        self.proc = None


# ── The layer process ──────────────────────────────────────────────────


def _click_through(hwnd: int) -> None:
    import ctypes

    user32 = ctypes.windll.user32
    style = user32.GetWindowLongW(hwnd, -20)
    # WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
    user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x80 | 0x08000000 | 0x8)
    try:
        user32.SetWindowDisplayAffinity(hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE: not in screenshots
    except Exception:
        pass


def run_layer(left: int, top: int, width: int, height: int) -> None:  # pragma: no cover - needs a desktop
    import ctypes
    import time
    import tkinter as tk

    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=TRANSPARENT)
    root.attributes("-transparentcolor", TRANSPARENT)
    root.geometry(f"{width}x{height}+{left}+{top}")
    canvas = tk.Canvas(root, width=width, height=height, bg=TRANSPARENT, highlightthickness=0)
    canvas.pack()
    root.update_idletasks()
    _click_through(int(root.wm_frame(), 16))

    inbox: queue.Queue = queue.Queue()
    expiry: dict[str, float] = {}
    state = {"eof": False}

    def reader():
        for line in sys.stdin:
            try:
                inbox.put(json.loads(line))
            except ValueError:
                continue
        state["eof"] = True

    threading.Thread(target=reader, daemon=True).start()

    def local(x, y):
        return x - left, y - top

    def tagged(name: str, seconds: float) -> str:
        expiry[name] = time.monotonic() + seconds
        return name

    def label(x, y, text, tag):
        if not text:
            return
        item = canvas.create_text(x, y, text=text, fill=INK, font=("Segoe UI Semibold", 12), anchor="w", tags=tag)
        x1, y1, x2, y2 = canvas.bbox(item)
        pad = canvas.create_rectangle(x1 - 8, y1 - 4, x2 + 8, y2 + 4, fill=WHITE, outline=PINK, width=2, tags=tag)
        canvas.tag_lower(pad, item)

    def shape(s: dict, tag: str):
        kind = s.get("kind")
        text = str(s.get("text") or "")[:60]
        if kind == "point":
            x, y = local(s["x"], s["y"])
            canvas.create_line(x + 46, y + 46, x + 6, y + 6, fill=PINK, width=5, arrow="last", arrowshape=(16, 20, 7),
                               tags=tag)
            canvas.create_oval(x - 9, y - 9, x + 9, y + 9, outline=PINK, width=3, tags=tag)
            label(x + 52, y + 52, text, tag)
        elif kind == "box":
            x, y = local(s["x"], s["y"])
            canvas.create_rectangle(x, y, x + s["w"], y + s["h"], outline=PINK, width=4, tags=tag)
            label(x, y - 18, text, tag)
        elif kind == "circle":
            x, y = local(s["x"], s["y"])
            r = s["r"]
            canvas.create_oval(x - r, y - r, x + r, y + r, outline=PINK, width=4, tags=tag)
            label(x + r + 10, y, text, tag)
        elif kind == "arrow":
            x1, y1 = local(s["x"], s["y"])
            x2, y2 = local(s["x2"], s["y2"])
            canvas.create_line(x1, y1, x2, y2, fill=PINK, width=5, arrow="last", arrowshape=(18, 22, 8),
                               smooth=True, tags=tag)
            label(x1 + 10, y1, text, tag)
        elif kind == "step":
            x, y = local(s["x"], s["y"])
            canvas.create_oval(x - 16, y - 16, x + 16, y + 16, fill=PINK, outline=WHITE, width=2, tags=tag)
            canvas.create_text(x, y, text=str(s.get("n", "")), fill=WHITE, font=("Segoe UI", 13, "bold"), tags=tag)
            label(x + 24, y, text, tag)
        elif kind == "label":
            x, y = local(s["x"], s["y"])
            label(x, y, text, tag)

    def handle(msg: dict):
        op = msg.get("op")
        if op == "quit":
            root.destroy()
            return False
        if op == "clear":
            canvas.delete("all")
            expiry.clear()
        elif op == "ring":
            canvas.delete("ring")
            x, y = local(msg["x"], msg["y"])
            tag = tagged("ring", float(msg.get("seconds") or 1.2))
            for r, color, w in ((26, SOFT, 6), (16, PINK, 3)):
                canvas.create_oval(x - r, y - r, x + r, y + r, outline=color, width=w, tags=tag)
            label(x + 32, y, str(msg.get("label") or "")[:40], tag)
        elif op == "draw":
            tag = tagged(f"draw{time.monotonic()}", float(msg.get("seconds") or 20))
            for s in msg.get("shapes") or []:
                try:
                    shape(s, tag)
                except (KeyError, TypeError, ValueError):
                    continue
        elif op == "card":
            canvas.delete("card")
            tag = tagged("card", float(msg.get("seconds") or 25))
            text = str(msg.get("text") or "")[:900]
            item = canvas.create_text(width - 40, 40, text=text, fill=INK, font=("Segoe UI", 12), anchor="ne",
                                      width=min(460, width // 3), tags=tag)
            x1, y1, x2, y2 = canvas.bbox(item)
            bg = canvas.create_rectangle(x1 - 16, y1 - 12, x2 + 16, y2 + 12, fill=WHITE, outline=SOFT, width=3, tags=tag)
            canvas.tag_lower(bg, item)
        return True

    def tick():
        try:
            while True:
                if not handle(inbox.get_nowait()):
                    return
        except queue.Empty:
            pass
        now = time.monotonic()
        for name, until in list(expiry.items()):
            if now >= until:
                canvas.delete(name)
                del expiry[name]
        if state["eof"] and not expiry:
            root.destroy()
            return
        root.after(40, tick)

    root.after(40, tick)
    root.mainloop()


if __name__ == "__main__":  # pragma: no cover
    run_layer(*(int(v) for v in sys.argv[1:5]))
