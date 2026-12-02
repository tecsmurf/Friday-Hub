"""
Recurrence rules for automations and repeating reminders.

Supported phrasings (case-insensitive):

    "every day at 9am", "daily 07:30", "every weekday at 8:45",
    "weekends at 10", "every monday and thursday at 18:00",
    "every 2 hours", "every 30 minutes", "hourly"

A rule is a small JSON-serialisable dict:
    {"kind": "interval", "minutes": 120}
    {"kind": "weekly", "days": [0, 3], "time": "18:00"}   # 0 = Monday
    {"kind": "monthly", "day": 1, "time": "09:00"}        # "every month on the 1st"
    {"kind": "yearly", "month": 3, "day": 5, "time": "09:00"}   # "every year on 5 March"
"""

import calendar
import re
from datetime import datetime, timedelta

from friday.assistant.timeparse import _UNITS, _WEEKDAY_ALIASES, TimeParseError, _find_time

MIN_INTERVAL_MINUTES = 5


def parse_recurrence(text: str) -> dict:
    """Parse a recurrence phrase into a rule dict. Raises TimeParseError."""
    lowered = " ".join(text.lower().split())

    if re.search(r"\bhourly\b", lowered):
        return {"kind": "interval", "minutes": 60}

    interval = re.search(r"\bevery\s+(\d+)\s*([a-z]+)", lowered)
    if interval and interval.group(2) in _UNITS and _UNITS[interval.group(2)] < 1440:
        minutes = int(interval.group(1)) * _UNITS[interval.group(2)]
        if minutes < MIN_INTERVAL_MINUTES:
            raise TimeParseError(f"interval must be at least {MIN_INTERVAL_MINUTES} minutes")
        return {"kind": "interval", "minutes": minutes}
    if re.search(r"\bevery\s+(an?\s+)?hour\b", lowered):
        return {"kind": "interval", "minutes": 60}

    yearly = _yearly(lowered)
    if yearly:
        return yearly
    monthly = re.search(r"\b(?:every|each)\s+month\b|\bmonthly\b", lowered)
    if monthly:
        day = re.search(r"\b(?:on\s+)?(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)\b", lowered)
        clock = _find_time(re.sub(r"\b\d{1,2}(?:st|nd|rd|th)\b", "", lowered))
        return {"kind": "monthly", "day": int(day.group(1)) if day else 1,
                "time": f"{clock[0]:02d}:{clock[1]:02d}" if clock else "09:00"}

    clock = _find_time(lowered)
    if clock is None:
        bare = re.search(r"\b(?:at\s+)?(\d{1,2})\b(?!\s*(?:min|hour|day))", lowered)
        if bare and int(bare.group(1)) < 24:
            clock = (int(bare.group(1)), 0)
    time_str = f"{clock[0]:02d}:{clock[1]:02d}" if clock else "09:00"

    if re.search(r"\b(weekdays?|every\s+workday|workdays|mon(day)?\s*-\s*fri(day)?)\b", lowered):
        days = [0, 1, 2, 3, 4]
    elif re.search(r"\bweekends?\b", lowered):
        days = [5, 6]
    elif re.search(r"\b(daily|every\s+day|everyday|each\s+day|every\s+morning|every\s+evening|every\s+night)\b", lowered):
        days = list(range(7))
        if clock is None and "evening" in lowered:
            time_str = "18:00"
        elif clock is None and "night" in lowered:
            time_str = "21:00"
    else:
        names = sorted(_WEEKDAY_ALIASES, key=len, reverse=True)
        found = re.findall(r"\b(" + "|".join(names) + r")s?\b", lowered)
        days = sorted({_WEEKDAY_ALIASES[n] for n in found})
        if not days:
            raise TimeParseError(f"could not understand recurrence {text!r}")

    return {"kind": "weekly", "days": days, "time": time_str}


_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_MONTHS.update({m[:3]: i for m, i in list(_MONTHS.items())})
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))


def _yearly(lowered: str) -> dict | None:
    if not re.search(r"\b(?:every|each)\s+year\b|\byearly\b|\bannually\b|\bbirthday\b|\banniversary\b", lowered):
        return None
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH_RE})\b|\b({_MONTH_RE})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b",
                  lowered)
    if not m:
        return None
    day, month = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
    rest = lowered[:m.start()] + lowered[m.end():]
    clock = _find_time(rest)
    return {"kind": "yearly", "month": _MONTHS[month], "day": int(day),
            "time": f"{clock[0]:02d}:{clock[1]:02d}" if clock else "09:00"}


def _on_day(year: int, month: int, day: int, hour: int, minute: int) -> datetime:
    return datetime(year, month, min(day, calendar.monthrange(year, month)[1]), hour, minute)


def next_run(rule: dict, after: datetime) -> datetime:
    """The first run strictly after ``after``."""
    after = after.replace(second=0, microsecond=0)
    if rule["kind"] == "interval":
        return after + timedelta(minutes=int(rule["minutes"]))
    if rule["kind"] == "weekly":
        hour, minute = (int(x) for x in rule["time"].split(":"))
        for offset in range(0, 8):
            day = after + timedelta(days=offset)
            candidate = day.replace(hour=hour, minute=minute)
            if candidate.weekday() in rule["days"] and candidate > after:
                return candidate
    if rule["kind"] in ("monthly", "yearly"):
        hour, minute = (int(x) for x in rule["time"].split(":"))
        year, month = after.year, after.month
        for _ in range(30):
            if rule["kind"] == "yearly":
                candidate = _on_day(year, rule["month"], rule["day"], hour, minute)
                year += 1
            else:
                candidate = _on_day(year, month, rule["day"], hour, minute)
                year, month = (year + 1, 1) if month == 12 else (year, month + 1)
            if candidate > after:
                return candidate
    raise ValueError(f"invalid recurrence rule: {rule!r}")


def describe(rule: dict) -> str:
    """Short human description of a rule."""
    if rule["kind"] == "interval":
        minutes = int(rule["minutes"])
        if minutes % 60 == 0:
            hours = minutes // 60
            return "every hour" if hours == 1 else f"every {hours} hours"
        return f"every {minutes} minutes"
    if rule["kind"] == "monthly":
        return f"every month on day {rule['day']} at {rule['time']}"
    if rule["kind"] == "yearly":
        return f"every year on {rule['day']} {calendar.month_name[rule['month']]} at {rule['time']}"
    days = rule["days"]
    if days == list(range(7)):
        label = "every day"
    elif days == [0, 1, 2, 3, 4]:
        label = "weekdays"
    elif days == [5, 6]:
        label = "weekends"
    else:
        label = ", ".join(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][d] for d in days)
    return f"{label} at {rule['time']}"
