"""
Live audio levels, for the orb UI.

The speaker publishes how loud Friday's voice is right now, and the
microphone publishes how loud the room is while Friday is listening. Anything
that wants to draw it (the orb window) reads :func:`snapshot` a few dozen times
a second. Publishing is cheap and never blocks the audio threads.
"""

import threading
import time

_lock = threading.Lock()
_state = {"mode": "idle", "speak": 0.0, "listen": 0.0, "speak_at": 0.0, "listen_at": 0.0, "text": ""}

# A level older than this counts as silence (a stream stopped mid-word).
STALE_SECONDS = 0.25


def speaking(level: float) -> None:
    """Friday's voice level, 0..1."""
    with _lock:
        _state["speak"] = max(0.0, min(1.0, float(level)))
        _state["speak_at"] = time.monotonic()


def listening(level: float) -> None:
    """Microphone level, 0..1."""
    with _lock:
        _state["listen"] = max(0.0, min(1.0, float(level)))
        _state["listen_at"] = time.monotonic()


def set_mode(mode: str, text: str = "") -> None:
    """idle | listening | thinking | speaking (with an optional caption)."""
    with _lock:
        _state["mode"] = mode
        if text or mode in ("idle", "listening"):
            _state["text"] = text


def snapshot() -> dict:
    now = time.monotonic()
    with _lock:
        s = dict(_state)
    if now - s["speak_at"] > STALE_SECONDS:
        s["speak"] = 0.0
    if now - s["listen_at"] > STALE_SECONDS:
        s["listen"] = 0.0
    return s


def to_level(rms: float) -> float:
    """Map an RMS value (0..~0.3 for speech) onto 0..1 so quiet speech still shows."""
    if rms <= 0:
        return 0.0
    return max(0.0, min(1.0, (rms ** 0.5) * 2.2))
