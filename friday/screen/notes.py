"""
Per-app notes: short instructions Friday follows in one app only.

"When you use Excel, put totals in bold" reaches the screen model only while
Excel is the app she's working in, never anywhere else. Notes are your own
words, capped so they can't crowd the prompt, and they never switch off a
safety check: the gate doesn't read them at all.

Stored in ``data/screen/app-notes.json``. From Freefall's per-app notes (MIT,
github.com/walidboulanouar/freefall).
"""

import json
import re
from pathlib import Path

from friday.config import ROOT_DIR

NOTES_PATH = ROOT_DIR / "data" / "screen" / "app-notes.json"
MAX_APPS = 20
MAX_NOTES = 5  # per app
MAX_CHARS = 200

# Prompt-structure look-alikes are flattened, so a note can only read as the user's own words.
_MARKERS = re.compile(r"`{3,}|<\|[^|<>]*\|>|</?\s*(?:system|user|assistant|instructions?|tool)\b[^>]*>|"
                      r"\[/?INST\]|^[#>\s]+|[-=_*]{3,}", re.I)


class NotesError(ValueError):
    pass


def app_key(name: str) -> str:
    """"Microsoft Excel", "excel.exe" and "EXCEL" are all ``excel``."""
    key = " ".join(re.sub(r"\.exe$", "", (name or "").strip(), flags=re.I).lower().split())
    key = re.sub(r"^(?:the|my|microsoft|google)\s+", "", key)
    key = re.sub(r"\s+app$", "", key)
    aliases = {"word": "winword", "powerpoint": "powerpnt", "edge": "msedge", "vs code": "code", "vscode": "code",
               "visual studio code": "code", "file explorer": "explorer", "teams": "ms-teams", "paint": "mspaint"}
    return aliases.get(key, key)


def plain(text: str) -> str:
    out = " ".join(str(text).split())
    while True:
        cleaned = " ".join(_MARKERS.sub(" ", out).split())
        if cleaned == out:
            return cleaned[:MAX_CHARS]
        out = cleaned


def _load(path: Path) -> dict[str, list[str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): [str(n) for n in v][:MAX_NOTES] for k, v in data.items() if isinstance(v, list)}


def _save(data: dict[str, list[str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def add(app: str, note: str, path: Path | None = None) -> str:
    path = path or NOTES_PATH
    key, text = app_key(app), plain(note)
    if not key:
        raise NotesError("Which app is the note for?")
    if not text:
        raise NotesError("The note is empty.")
    data = _load(path)
    if key not in data and len(data) >= MAX_APPS:
        raise NotesError(f"Friday keeps notes for up to {MAX_APPS} apps. Remove one first.")
    notes = data.setdefault(key, [])
    if text in notes:
        return key
    if len(notes) >= MAX_NOTES:
        raise NotesError(f"{key} already has {MAX_NOTES} notes. Remove one first.")
    notes.append(text)
    _save(data, path)
    return key


def for_app(app: str, path: Path | None = None) -> list[str]:
    """The notes for the app in front (by process name or a word of the window title)."""
    data = _load(path or NOTES_PATH)
    key = app_key(app)
    return list(data.get(key, []))


def remove(app: str, index: int | None = None, path: Path | None = None) -> int:
    """Remove one note (1-based) or all notes of an app. Returns how many were removed."""
    path = path or NOTES_PATH
    data = _load(path)
    key = app_key(app)
    notes = data.get(key, [])
    if not notes:
        return 0
    if index is None:
        del data[key]
        removed = len(notes)
    else:
        if not 1 <= index <= len(notes):
            raise NotesError(f"{key} has {len(notes)} notes.")
        notes.pop(index - 1)
        removed = 1
        if not notes:
            del data[key]
    _save(data, path)
    return removed


def all_notes(path: Path | None = None) -> dict[str, list[str]]:
    return _load(path or NOTES_PATH)
