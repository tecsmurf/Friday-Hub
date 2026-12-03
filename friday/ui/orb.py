"""
The orb: a glowing circle that shows what Friday is doing.

* speaking - a bright cyan ring that ripples with Friday's voice
* listening - a calm ring that moves with your voice on the microphone
* thinking - a violet arc that spins while a request runs
* idle - a slow breathing glow

It is a small borderless, always-on-top window (drag it anywhere; double-click
hides the caption, right-click or Esc closes). It only reads
:mod:`friday.voice.levels`, so it works with any part of Friday that speaks or
listens. Plain tkinter, so nothing extra to install.
"""

import math
import time

SIZE = 340
TRANSPARENT = "#010203"  # this exact colour is see-through on Windows

# Soft pastel palette on white: baby pink, peach and rose. (bright, deep) per state.
COLORS = {
    "speaking": ((255, 175, 200), (236, 112, 150)),   # baby pink
    "listening": ((255, 200, 160), (240, 140, 100)),  # peach
    "thinking": ((248, 186, 214), (205, 120, 170)),   # rose
    "idle": ((255, 222, 214), (232, 170, 170)),       # blush
}
WHITE = (255, 255, 255)
INK = "#b2456e"  # deep rose for text on white


def _hex(rgb) -> str:
    r, g, b = (max(0, min(255, int(c))) for c in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def _mix(a, b, t: float):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def ring_points(cx: float, cy: float, radius: float, level: float, t: float, waves: int = 6, n: int = 120):
    """Points of a closed ring whose edge ripples more the louder ``level`` is."""
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        wobble = (math.sin(a * waves + t * 6.0) * 0.55 + math.sin(a * (waves + 3) - t * 4.3) * 0.3
                  + math.sin(a * 2 + t * 1.7) * 0.15)
        r = radius + level * 15 * wobble + level * 8
        pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return pts


class Orb:
    def __init__(self, size: int = SIZE, caption: bool = True, source=None):
        import tkinter as tk

        from friday.voice import levels

        self.tk = tk
        self.source = source or levels.snapshot
        self.size = size
        self.show_caption = caption
        self.root = tk.Tk()
        self.root.title("Friday")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        height = size + (60 if caption else 0)
        sw = self.root.winfo_screenwidth()
        self.root.geometry(f"{size}x{height}+{max(0, sw - size - 120)}+80")
        try:
            self.root.attributes("-transparentcolor", TRANSPARENT)
            bg = TRANSPARENT
        except tk.TclError:  # not Windows: a dark square instead
            bg = "#fff7f5"
        self.root.configure(bg=bg)
        self.canvas = tk.Canvas(self.root, width=size, height=height, bg=bg, highlightthickness=0)
        self.canvas.pack()
        self._smooth = 0.0
        self._color = COLORS["idle"][0]
        self._drag = (0, 0)
        self.canvas.bind("<ButtonPress-1>", self._start_drag)
        self.canvas.bind("<B1-Motion>", self._dragging)
        self.canvas.bind("<Double-Button-1>", lambda e: self._toggle_caption())
        # Right-click: a menu, so a stray click doesn't switch Friday off. Esc only hides the orb.
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Hide orb (Friday keeps listening)", command=self.hide)
        self.menu.add_command(label="Show/hide caption", command=self._toggle_caption)
        self.menu.add_separator()
        self.menu.add_command(label="Quit Friday", command=self._quit_from_menu)
        self.canvas.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        self.root.bind("<Escape>", lambda e: self.hide())
        self.closed = False
        self.hidden = False

    def hide(self):
        """Hide the orb; it comes back by itself when Friday talks or works on something."""
        self.hidden = True
        self.root.withdraw()

    def show(self):
        self.hidden = False
        self.root.deiconify()
        self.root.attributes("-topmost", True)

    def _start_drag(self, event):
        self._drag = (event.x, event.y)

    def _dragging(self, event):
        x = self.root.winfo_x() + event.x - self._drag[0]
        y = self.root.winfo_y() + event.y - self._drag[1]
        self.root.geometry(f"+{x}+{y}")

    def _toggle_caption(self):
        self.show_caption = not self.show_caption

    def _quit_from_menu(self):
        import logging

        logging.getLogger(__name__).info("Quit Friday chosen from the orb's menu")
        self.close()

    def close(self):
        self.closed = True
        try:
            self.root.destroy()
        except Exception:
            pass

    def draw(self) -> None:
        c = self.canvas
        s = self.source()
        mode = s.get("mode", "idle")
        t = time.monotonic()
        if mode == "speaking" or s.get("speak", 0) > 0.02:
            mode, target = "speaking", s.get("speak", 0.0)
        elif mode == "thinking":
            target = 0.12
        elif s.get("listen", 0) > 0.02:
            mode, target = "listening", s.get("listen", 0.0) * 0.8
        else:
            mode, target = ("listening" if mode == "listening" else "idle"), 0.0
        # Rise fast, fall slowly, so the ring follows syllables without flicker.
        k = 0.55 if target > self._smooth else 0.15
        self._smooth += (target - self._smooth) * k
        level = self._smooth
        bright, deep = COLORS[mode]
        self._color = _mix(self._color, bright, 0.2)

        c.delete("all")
        cx = cy = self.size / 2
        base = self.size * 0.27
        breathe = 0.5 + 0.5 * math.sin(t * 1.6)

        # Soft glow: rings fading out from the core.
        for i in range(10, 0, -1):
            r = base + i * 7 + level * 30
            fade = (1 - i / 11) * (0.35 + 0.4 * level + 0.15 * breathe)
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="",
                          fill=_hex(_mix(WHITE, bright, min(1.0, fade * 1.1))))
        # Core.
        for i in range(8, 0, -1):
            r = base * i / 8
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="",
                          fill=_hex(_mix(WHITE, self._color, i / 8)))  # white heart, pastel rim
        # Rippling rings.
        for j, (offset, width) in enumerate(((0, 3), (16, 2), (30, 1))):
            pts = ring_points(cx, cy, base + 18 + offset, level * (1 - j * 0.25), t + j * 0.7)
            c.create_polygon(pts, outline=_hex(_mix(self._color, deep, j * 0.35)), fill="", width=width,
                             smooth=True)
        if mode == "thinking":
            start = (t * 220) % 360
            r = base + 46
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=start, extent=110, style="arc",
                         outline=_hex(bright), width=4)
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=start + 180, extent=60, style="arc",
                         outline=_hex(deep), width=3)
        label = {"speaking": "FRIDAY", "listening": "LISTENING", "thinking": "THINKING", "idle": "FRIDAY"}[mode]
        c.create_text(cx, cy, text=label, fill=INK, font=("Segoe UI", 12, "bold"))
        if self.show_caption and s.get("text"):
            text = s["text"]
            text = text if len(text) <= 90 else text[:87] + "..."
            # A dark plate behind the caption: anti-aliased text on the see-through key colour looks ragged.
            c.create_rectangle(6, self.size + 4, self.size - 6, self.size + 50, fill="#ffffff", outline="#f4b6c8",
                               width=2)
            c.create_text(cx, self.size + 26, text=text, fill=INK, width=self.size - 20,
                          font=("Segoe UI", 10), justify="center")

    def _tick(self):
        if self.closed:
            return
        try:
            if self.hidden and self.source().get("mode") in ("speaking", "thinking"):
                self.show()
            if not self.hidden:
                self.draw()
        except Exception:  # never let drawing kill Friday
            pass
        self.root.after(33, self._tick)

    def run(self) -> None:
        self._tick()
        self.root.mainloop()


def demo_source():
    """Fake levels for `friday orb --demo` without speaking."""
    start = time.monotonic()

    def source():
        t = time.monotonic() - start
        phase = int(t // 4) % 4
        mode = ["idle", "listening", "thinking", "speaking"][phase]
        syll = abs(math.sin(t * 9)) * (0.5 + 0.5 * abs(math.sin(t * 1.3)))
        return {"mode": mode, "speak": syll if mode == "speaking" else 0.0,
                "listen": syll * 0.6 if mode == "listening" else 0.0,
                "text": {"idle": "Say \"Friday\"...", "listening": "Friday, what's on today?",
                         "thinking": "Checking your calendar", "speaking": "You have two meetings today."}[mode]}

    return source
