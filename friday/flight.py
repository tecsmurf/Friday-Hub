"""
Flight recorder: one JSON line per thing Friday hears and does.

data/logs/events.jsonl gets an entry for every utterance (and whether it was
for her), every request with how it was understood, what she answered and how
long it took, and every error. ``friday monitor`` shows it; it's what is read
to find out what went wrong in a live session.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

from friday.config import ROOT_DIR

EVENTS_PATH = ROOT_DIR / "data" / "logs" / "events.jsonl"
MAX_BYTES = 20 * 1024 * 1024
_lock = threading.Lock()


def record(event: str, **fields) -> None:
    """Append one event. Never raises: recording must not break Friday."""
    entry = {"ts": datetime.now().isoformat(timespec="milliseconds"), "event": event}
    for key, value in fields.items():
        if isinstance(value, float):
            value = round(value, 3)
        elif isinstance(value, str) and len(value) > 600:
            value = value[:597] + "..."
        entry[key] = value
    try:
        with _lock:
            EVENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
            if EVENTS_PATH.exists() and EVENTS_PATH.stat().st_size > MAX_BYTES:
                EVENTS_PATH.replace(EVENTS_PATH.with_suffix(".old.jsonl"))
            with open(EVENTS_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except Exception:
        pass


def recent(n: int = 50, path: Path | None = None) -> list[dict]:
    path = path or EVENTS_PATH
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-n:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def describe(e: dict) -> str:
    """One readable line for an event."""
    t = e.get("ts", "")[11:19]
    kind = e.get("event", "?")
    rest = {k: v for k, v in e.items() if k not in ("ts", "event")}
    if kind == "heard":
        flag = "" if rest.get("for_me") else " (not for me)"
        return f"{t} heard{flag}: {rest.get('text', '')}"
    if kind == "request":
        return f"{t} request: {rest.get('text', '')}"
    if kind == "understood":
        return f"{t}   -> {rest.get('kind')} {rest.get('title') or ''} {rest.get('action') or ''}".rstrip()
    if kind == "answer":
        return f"{t}   answer ({rest.get('seconds', '?')}s): {rest.get('text', '')}"
    return f"{t} {kind}: " + ", ".join(f"{k}={v}" for k, v in rest.items())
