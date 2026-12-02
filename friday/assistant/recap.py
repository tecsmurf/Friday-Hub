"""
"What did I get done today?": an evening recap from Friday's own records:
finished todos, today's appointments, money spent, things you asked it to remember,
what's still open, and the first thing tomorrow.
"""

from datetime import datetime, timedelta
from pathlib import Path

from friday.assistant.store import AssistantStore


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def day_recap(store: AssistantStore, now: datetime | None = None, notes_path: Path | None = None,
              expenses_path: Path | None = None) -> str:
    from friday.assistant import extras, money

    now = now or datetime.now()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    lines = []
    done = [t.title for t in store.list_todos(include_done=True) if t.done_at and start <= t.done_at <= now]
    lines.append(f"You finished {len(done)} task{'s' if len(done) != 1 else ''}: {_join(done[:5])}." if done
                 else "You didn't tick off any tasks today.")
    events = [e.title for e in store.events_between(start, now) if e.start <= now]
    if events:
        lines.append(f"You had {_join(events[:4])}.")
    total, _ = money.spent("today", path=expenses_path, now=now)
    if total:
        lines.append(f"You spent {money.money(total)}.")
    notes = [n.text for n in extras.all_notes(notes_path) if n.created[:10] == now.date().isoformat()]
    if notes:
        lines.append(f"You asked me to remember {len(notes)} thing{'s' if len(notes) != 1 else ''}.")
    left = store.list_todos()
    if left:
        lines.append(f"{len(left)} todo{'s are' if len(left) != 1 else ' is'} still open, like {left[0].title}.")
    tomorrow = start + timedelta(days=1)
    first = store.events_between(tomorrow, tomorrow + timedelta(days=1))
    lines.append(f"Tomorrow starts with {first[0].title} at {first[0].start:%H:%M}." if first
                 else "Nothing is booked for tomorrow yet.")
    return " ".join(lines)


def week_recap(store: AssistantStore, now: datetime | None = None, expenses_path: Path | None = None,
               habits_path: Path | None = None) -> str:
    """'How was my week?': since Monday, plus a look at the week ahead."""
    from friday.assistant import habits, money

    now = now or datetime.now()
    start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    lines = []
    done = [t.title for t in store.list_todos(include_done=True) if t.done_at and start <= t.done_at <= now]
    lines.append(f"This week you finished {len(done)} task{'s' if len(done) != 1 else ''}"
                 + (f", including {_join(done[:3])}." if done else "."))
    events = [e for e in store.events_between(start, now) if e.start <= now]
    if events:
        lines.append(f"You had {len(events)} appointment{'s' if len(events) != 1 else ''}.")
    total, by = money.spent("week", path=expenses_path, now=now)
    if total:
        top = max(by.items(), key=lambda kv: kv[1])[0]
        lines.append(f"You spent {money.money(total)}, mostly on {top}.")
    tracked = habits._load(habits_path)
    if tracked:
        lines.append("Habits: " + habits.summary(now.date(), habits_path))
    left = store.list_todos()
    if left:
        lines.append(f"{len(left)} todo{'s are' if len(left) != 1 else ' is'} still open.")
    next_start = start + timedelta(days=7)
    ahead = store.events_between(next_start, next_start + timedelta(days=7))
    lines.append(f"Next week you have {len(ahead)} appointment{'s' if len(ahead) != 1 else ''}"
                 + (f", starting with {ahead[0].title} on {ahead[0].start:%A}." if ahead else "."))
    return " ".join(lines)
