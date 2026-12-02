"""Monthly and yearly repeats, birthdays and anniversaries."""

from datetime import datetime

import pytest

from friday.assistant import cli as assistant_cli
from friday.assistant import extras
from friday.assistant.intent import parse_rules
from friday.assistant.recurrence import describe, next_run, parse_recurrence

NOW = datetime(2026, 12, 2, 10, 0)


@pytest.mark.parametrize("phrase, rule, first", [
    ("every year on 5 march", {"kind": "yearly", "month": 3, "day": 5, "time": "09:00"}, datetime(2027, 3, 5, 9)),
    ("every year on march 5 at 8am", {"kind": "yearly", "month": 3, "day": 5, "time": "08:00"},
     datetime(2027, 3, 5, 8)),
    ("every month on the 1st at 10am", {"kind": "monthly", "day": 1, "time": "10:00"}, datetime(2027, 1, 1, 10)),
    ("monthly", {"kind": "monthly", "day": 1, "time": "09:00"}, datetime(2027, 1, 1, 9)),
])
def test_monthly_and_yearly_rules(phrase, rule, first):
    assert parse_recurrence(phrase) == rule
    assert next_run(rule, NOW) == first
    assert describe(rule).startswith("every ")


def test_month_end_days_are_clamped():
    rule = parse_recurrence("every month on the 31st")
    assert next_run(rule, datetime(2027, 1, 31, 12)) == datetime(2027, 2, 28, 9)
    assert next_run(rule, datetime(2027, 2, 28, 12)) == datetime(2027, 3, 31, 9)


def test_monthly_reminder_parses():
    intent = parse_rules("remind me every month on the 1st to pay rent", now=NOW)
    assert intent.kind == "remind" and intent.title == "pay rent"
    assert parse_recurrence(intent.repeat)["kind"] == "monthly"


@pytest.mark.parametrize("text, who, date", [
    ("mom's birthday is on 5 march", "mom", "5 march"),
    ("remember that my birthday is 12th august", "my", "12th august"),
    ("our anniversary is on june 3", "our", "june 3"),
])
def test_occasions_parse(text, who, date):
    intent = parse_rules(text, now=NOW)
    assert (intent.kind, intent.title, intent.extra["date"]) == ("occasion", who, date)


def test_asking_for_a_birthday_reads_notes():
    intent = parse_rules("when is mom's birthday", now=NOW)
    assert intent.kind == "note_find"


def test_birthday_sets_two_yearly_reminders_and_a_note(tmp_path, monkeypatch):
    from friday.assistant.service import Assistant
    from friday.assistant.store import AssistantStore

    assistant = Assistant(AssistantStore(tmp_path / "a.db"), calendar=None)
    monkeypatch.setattr(assistant_cli, "_assistant", lambda: assistant)
    monkeypatch.setattr(extras, "NOTES_PATH", tmp_path / "notes.jsonl")
    assistant_cli.do_occasion(parse_rules("mom's birthday is on 5 march", now=NOW))
    reminders = sorted(assistant.store.list_reminders(), key=lambda r: (r.due.month, r.due.day))
    assert [r.text for r in reminders] == ["Tomorrow is mom's birthday", "It's mom's birthday today"]
    assert [(r.due.month, r.due.day, r.due.hour) for r in reminders] == [(3, 4, 18), (3, 5, 9)]
    assert all(r.rule["kind"] == "yearly" for r in reminders)
    assert [n.text for n in extras.find_notes("mom's birthday")] == ["Mom's birthday is on 5 March"]
