"""
Habit streaks by voice: "log my workout", "I did my meditation", "reading done for today",
"what's my workout streak", "how are my habits". Stored locally in data/habits.json.
"""

import json
import re
from datetime import date, timedelta
from pathlib import Path

from friday.config import ROOT_DIR

HABITS_PATH = ROOT_DIR / "data" / "habits.json"

_ALIASES = {"workout": "workout", "work out": "workout", "worked out": "workout", "exercise": "workout",
            "exercised": "workout", "gym": "workout", "went to the gym": "workout", "meditate": "meditation",
            "meditated": "meditation", "read": "reading", "run": "running", "ran": "running", "jog": "running",
            "walked": "walk", "studied": "study", "practised": "practice", "practiced": "practice",
            "stretched": "stretching", "journaled": "journal"}


def norm(habit: str) -> str:
    habit = re.sub(r"^(?:my|the|a|an|some)\s+", "", habit.lower().strip(" .!?"))
    habit = re.sub(r"\s+(?:today|for today|session)$", "", habit)
    return _ALIASES.get(habit, habit)


def _load(path: Path | None) -> dict[str, list[str]]:
    try:
        data = json.loads((path or HABITS_PATH).read_text(encoding="utf-8"))
        return {str(k): sorted({str(d) for d in v}) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def log(habit: str, day: date | None = None, path: Path | None = None) -> int:
    """Mark ``habit`` done for ``day``; returns the current streak."""
    path = path or HABITS_PATH
    data = _load(path)
    name = norm(habit)
    days = set(data.get(name, []))
    days.add((day or date.today()).isoformat())
    data[name] = sorted(days)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return streak(name, day, path)


def streak(habit: str, today: date | None = None, path: Path | None = None) -> int:
    """Days in a row up to today (or up to yesterday, if today isn't logged yet)."""
    days = set(_load(path).get(norm(habit), []))
    day = today or date.today()
    if day.isoformat() not in days:
        day -= timedelta(days=1)
    count = 0
    while day.isoformat() in days:
        count += 1
        day -= timedelta(days=1)
    return count


def summary(today: date | None = None, path: Path | None = None) -> str:
    data = _load(path)
    if not data:
        return "You aren't tracking any habits yet. Say e.g. log my workout."
    today = today or date.today()
    parts = []
    for name in sorted(data):
        n = streak(name, today, path)
        done = today.isoformat() in data[name]
        parts.append(f"{name}: {n} day streak{'' if done else ', not done today'}")
    return "; ".join(parts) + "."


_LOG_RE = re.compile(
    r"^log\s+(?:my\s+|a\s+|the\s+)?(?P<a>[a-z ]+?)(?:\s+(?:as\s+)?done)?(?:\s+(?:for\s+)?today)?$|"
    r"^i\s+(?:did|have done)\s+(?:my\s+|the\s+)?(?P<b>[a-z ]+?)(?:\s+today)?$|"
    r"^i\s+(?P<c>worked out|exercised|meditated|went to the gym|ran|jogged|walked|studied|stretched|journaled|"
    r"practi[sc]ed)(?:\s+today)?$|"
    r"^(?P<d>[a-z ]+?)\s+done\s+(?:for\s+)?today$", re.I)
_ASK_RE = re.compile(r"^(?:what(?:'s| is)|how long is)\s+my\s+(?P<a>[a-z ]+?)\s+streak$|"
                     r"^how (?:are|is) my habits?(?: going)?$|^(?:show|list)(?: me)? my habits$|^my habits$", re.I)
_NOT_HABITS = re.compile(r"\b(expense|time|hours?|call|meeting|todo|to-do|task|reminder|it|that|this|in|into|out|"
                         r"on|off|to|from|at|with|file|files)\b", re.I)


def parse_habit(text: str) -> tuple[str, str] | None:
    raw = " ".join(text.split()).strip().rstrip("?.!")
    m = _ASK_RE.match(raw)
    if m:
        return "ask", norm(m.group("a")) if m.group("a") else ""
    m = _LOG_RE.match(raw)
    if m:
        if m.group("c"):
            return "log", norm(m.group("c"))
        habit = m.group("a") or m.group("b") or m.group("d")
        if _NOT_HABITS.search(habit) or len(habit.split()) > 4:
            return None
        if m.group("b") and norm(habit) not in set(_ALIASES.values()) | set(_load(None)):
            return None  # "I did the report" is about a todo, not a habit
        return "log", norm(habit)
    return None
