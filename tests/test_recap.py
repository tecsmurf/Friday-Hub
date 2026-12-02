"""The evening recap."""

from datetime import datetime

import pytest

from friday.assistant import extras, money
from friday.assistant.intent import parse_rules
from friday.assistant.recap import day_recap
from friday.assistant.store import AssistantStore

NOW = datetime(2026, 12, 2, 20, 0)


@pytest.mark.parametrize("text", ["what did I get done today", "how was my day", "recap my day",
                                  "give me a summary of my day", "end of day summary"])
def test_recap_phrases(text):
    assert parse_rules(text, now=NOW).kind == "recap"


def test_recap_reads_the_day(tmp_path, monkeypatch):
    store = AssistantStore(tmp_path / "a.db")
    done = store.add_todo("renew passport")
    store.complete_todo(done.id)
    store.add_todo("call the bank")
    store.add_event("Dentist", datetime(2026, 12, 2, 15), datetime(2026, 12, 2, 16))
    store.add_event("Standup", datetime(2026, 12, 3, 9, 30), datetime(2026, 12, 3, 9, 45))
    expenses, notes = tmp_path / "e.jsonl", tmp_path / "n.jsonl"
    money.add_expense(450, "groceries", expenses, now=datetime(2026, 12, 2, 11))
    monkeypatch.setattr(money, "EXPENSES_PATH", expenses)
    monkeypatch.setattr(extras, "NOTES_PATH", notes)
    import json

    notes.write_text(json.dumps({"text": "locker code 4512", "created": "2026-12-02T10:00:00"}) + "\n")
    # complete_todo stamps the real time; pin it to today for the test
    store.conn.execute("UPDATE todos SET done_at = ? WHERE id = ?", ("2026-12-02T12:00:00", done.id))
    text = day_recap(store, now=NOW)
    assert text == ("You finished 1 task: renew passport. You had Dentist. You spent ₹450. "
                    "You asked me to remember 1 thing. 1 todo is still open, like call the bank. "
                    "Tomorrow starts with Standup at 09:30.")
