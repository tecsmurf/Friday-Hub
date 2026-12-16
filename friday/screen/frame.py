"""
What the screen agent sees: a screenshot sized for the model.

Friday captures the monitor you're working on (or just the app's window in
private mode, so nothing else is sent), shrinks it to the model's size and
remembers how to map the model's pixels back to real screen pixels.

Sizes are whole multiples of 28 pixels: Qwen2.5-VL, Friday's default local
vision model, cuts images into 28-pixel patches, and at those sizes the
coordinates it answers with are pixels of exactly the image we sent.
"""

import io
import time
from dataclasses import dataclass, field

from friday.screen import win

PATCH = 28
DEFAULT_MAX_WIDTH = 1288  # 46 patches; a 16:9 screen becomes 1288 x 700


@dataclass
class Frame:
    image: object  # PIL.Image the model sees
    full: object  # PIL.Image at screen resolution (for "inspect" crops)
    left: int  # screen pixel of the image's top-left corner
    top: int
    window: "win.Window | None" = None
    taken: float = field(default_factory=time.monotonic)

    @property
    def width(self) -> int:
        return self.image.size[0]

    @property
    def height(self) -> int:
        return self.image.size[1]

    @property
    def sx(self) -> float:
        return self.full.size[0] / self.image.size[0]

    @property
    def sy(self) -> float:
        return self.full.size[1] / self.image.size[1]

    def contains(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        """A pixel of the model's image -> a real screen pixel."""
        return self.left + int(round(x * self.sx)), self.top + int(round(y * self.sy))

    def to_image(self, x: float, y: float) -> tuple[int, int]:
        """A real screen pixel -> a pixel of the model's image."""
        return int(round((x - self.left) / self.sx)), int(round((y - self.top) / self.sy))

    def png(self) -> bytes:
        return _png(self.image)

    def crop_png(self, x: int, y: int, w: int, h: int, max_width: int = DEFAULT_MAX_WIDTH) -> bytes:
        """A close-up of part of the image (model pixels), taken from the full-resolution capture."""
        left, top = int(x * self.sx), int(y * self.sy)
        right, bottom = int((x + w) * self.sx), int((y + h) * self.sy)
        part = self.full.crop((max(0, left), max(0, top), min(self.full.size[0], right),
                               min(self.full.size[1], bottom)))
        return _png(fit(part, max_width, upscale=True))


def _png(image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def model_size(width: int, height: int, max_width: int = DEFAULT_MAX_WIDTH, upscale: bool = False) -> tuple[int, int]:
    """The size to send: at most ``max_width`` wide, aspect kept, both sides a multiple of 28."""
    scale = max_width / width if (width > max_width or upscale) else 1.0
    w = max(PATCH, int(width * scale) // PATCH * PATCH)
    h = max(PATCH, int(round(height * scale)) // PATCH * PATCH)
    return w, h


def fit(image, max_width: int = DEFAULT_MAX_WIDTH, upscale: bool = False):
    from PIL import Image

    size = model_size(image.size[0], image.size[1], max_width, upscale)
    if size == image.size:
        return image
    return image.convert("RGB").resize(size, Image.Resampling.LANCZOS)


def from_image(full, left: int = 0, top: int = 0, window=None, max_width: int = DEFAULT_MAX_WIDTH) -> Frame:
    return Frame(image=fit(full, max_width), full=full, left=left, top=top, window=window)


def capture(region: str = "monitor", window: "win.Window | None" = None,
            max_width: int = DEFAULT_MAX_WIDTH) -> Frame:
    """Screenshot the monitor showing the active window (``region="window"``: only that window)."""
    try:
        from PIL import ImageGrab
    except ImportError as exc:
        raise win.ScreenUnavailable("Seeing the screen needs Pillow: pip install pillow") from exc
    if not win.IS_WINDOWS:
        try:
            full = ImageGrab.grab()
        except Exception as exc:
            raise win.ScreenUnavailable(f"Couldn't capture the screen ({exc}).") from exc
        return from_image(full.convert("RGB"), max_width=max_width)
    win.dpi_aware()
    window = window or win.foreground()
    if region == "window" and window and not window.minimized and window.width > 50 and window.height > 50:
        bbox = window.rect
    else:
        bbox = win.monitor_rect(window.hwnd if window else None)
    try:
        full = ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")
    except OSError as exc:
        raise win.ScreenUnavailable("Couldn't capture the screen. Is it locked?") from exc
    return from_image(full, left=bbox[0], top=bbox[1], window=window, max_width=max_width)
