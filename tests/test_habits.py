"""Habit streaks."""

from datetime import date, datetime

import pytest

from friday.assistant import habits
from friday.assistant.intent import parse_rules

NOW = datetime(2026, 12, 2, 10, 0)


@pytest.mark.parametrize("text, action, habit", [
    ("log my workout", "log", "workout"),
    ("I worked out today", "log", "workout"),
    ("I did my meditation", "log", "meditation"),
    ("reading done for today", "log", "reading"),
    ("log a run", "log", "running"),
    ("what's my workout streak", "ask", "workout"),
    ("how are my habits", "ask", ""),
])
def test_parse(text, action, habit):
    intent = parse_rules(text, now=NOW)
    assert (intent.kind, intent.action, intent.title) == ("habit", action, habit)


@pytest.mark.parametrize("text", ["mark buy milk as done", "track my package", "log in to gmail", "log out",
                                  "log an expense of 50 for tea"])
def test_not_habits(text):
    intent = parse_rules(text, now=NOW)
    assert intent is None or intent.kind != "habit"


def test_streaks(tmp_path):
    path = tmp_path / "h.json"
    assert habits.log("workout", date(2026, 11, 30), path) == 1
    assert habits.log("gym", date(2026, 12, 1), path) == 2  # gym counts as workout
    assert habits.streak("workout", date(2026, 12, 2), path) == 2  # today not logged yet: still alive
    assert habits.log("workout", date(2026, 12, 2), path) == 3
    assert habits.log("workout", date(2026, 12, 2), path) == 3  # twice in a day counts once
    assert habits.streak("workout", date(2026, 12, 4), path) == 0
    habits.log("meditation", date(2026, 12, 1), path)
    assert habits.summary(date(2026, 12, 2), path) == \
        "meditation: 1 day streak, not done today; workout: 3 day streak."
