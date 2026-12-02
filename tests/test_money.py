"""The spoken expense diary."""

from datetime import datetime

import pytest

from friday.assistant import money
from friday.assistant.intent import parse_rules

NOW = datetime(2026, 12, 2, 10, 0)  # a Wednesday


@pytest.mark.parametrize("text, action, extra", [
    ("I spent 450 on groceries", "add", {"amount": 450.0, "what": "groceries"}),
    ("paid 1,200 for electricity bill", "add", {"amount": 1200.0, "what": "electricity bill"}),
    ("spent rs 80 on chai", "add", {"amount": 80.0, "what": "chai"}),
    ("how much did I spend this week", "ask", {"period": "week", "category": ""}),
    ("how much did i spend on food this month", "ask", {"period": "month", "category": "food"}),
    ("show my expenses", "ask", {"period": "month", "category": ""}),
    ("undo my last expense", "undo", {}),
])
def test_parse(text, action, extra):
    intent = parse_rules(text, now=NOW)
    assert (intent.kind, intent.action, intent.extra) == ("expense", action, extra)


def test_pay_the_bill_is_not_an_expense():
    intent = parse_rules("pay the electricity bill", now=NOW)
    assert intent is None or intent.kind != "expense"


def test_categories():
    assert money.categorize("chai") == "food"
    assert money.categorize("Uber to office") == "travel"
    assert money.categorize("electricity bill") == "bills"
    assert money.categorize("a birthday cake thing") == "other"


def test_totals_by_period_and_category(tmp_path):
    path = tmp_path / "e.jsonl"
    money.add_expense(450, "groceries", path, now=datetime(2026, 12, 2, 9))
    money.add_expense(200, "uber", path, now=datetime(2026, 12, 1, 9))
    money.add_expense(1000, "rent", path, now=datetime(2026, 11, 28, 9))
    assert money.spent("today", path=path, now=NOW)[0] == 450
    assert money.spent("yesterday", path=path, now=NOW)[0] == 200
    assert money.spent("week", path=path, now=NOW)[0] == 650
    assert money.spent("month", path=path, now=NOW)[0] == 650
    assert money.spent("year", path=path, now=NOW)[0] == 1650
    assert money.spent("month", "food", path=path, now=NOW)[0] == 450
    assert money.spent("month", "lunch", path=path, now=NOW)[0] == 450  # lunch counts as food
    assert money.report("week", path=path, now=NOW).startswith("You spent ₹650 this week. Most on food ₹450")
    assert money.report("today", "travel", path=path, now=NOW) == "You haven't logged any spending on travel today."
    assert money.undo_last(path).what == "rent"
    assert len(money.all_expenses(path)) == 2
