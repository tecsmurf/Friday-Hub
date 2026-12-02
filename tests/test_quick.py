"""Quick answers: maths, conversions, dates, coin and dice, focus sessions."""

import random
from datetime import date, datetime

import pytest

from friday.assistant import quick
from friday.assistant.intent import parse_rules

TODAY = date(2026, 12, 2)
NOW = datetime(2026, 12, 2, 10, 0)


@pytest.mark.parametrize("text, expected", [
    ("what's 15% of 2400", "That's 360."),
    ("what is 2 plus 2 times 3", "That's 8."),
    ("calculate 100 divided by 8", "That's 12.5."),
    ("what is the square root of 144", "That's 12."),
    ("what's 2^10", "That's 1,024."),
    ("convert 5 km to miles", "5 km is 3.1069 miles."),
    ("30 celsius to fahrenheit", "30 celsius is 86 fahrenheit."),
    ("2 gb in mb", "2 gb is 2,048 mb."),
    ("how many days until christmas", "23 days until christmas, on Friday 25 December."),
    ("what day is 26 january", "26 January 2027 is a Tuesday."),
])
def test_quick_answers(text, expected):
    intent = parse_rules(text, now=NOW)
    assert intent.kind == "quick"
    assert quick.answer(intent.extra["quick"], today=TODAY) == expected


def test_coin_and_dice_use_the_random_source():
    rng = random.Random(1)
    assert quick.answer(quick.parse_quick("flip a coin"), rng=rng) in ("Heads.", "Tails.")
    roll = quick.parse_quick("roll 2 dice")
    assert roll.args == {"count": 2, "sides": 6}
    assert quick.answer(roll, rng=rng).endswith("in total.")


def test_currency_uses_the_free_rate_api():
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"rates": {"INR": 84.5}}

    class Client:
        def get(self, url):
            assert url.endswith("/latest/USD")
            return Response()

    q = quick.parse_quick("100 dollars in rupees")
    assert q.kind == "currency" and (q.args["from"], q.args["to"]) == ("USD", "INR")
    assert quick.answer(q, client=Client()) == "100 USD is about 8,450 INR."


def test_focus_session_sets_break_reminders():
    q = quick.parse_quick("focus for 1 hour")
    assert q.args["minutes"] == 60
    plan = quick.focus_plan(60, NOW)
    assert [m for _, m in plan] == ["Halfway through your focus session. Keep going.",
                                    "Focus session done. Take a 10 minute break."]
    assert quick.parse_quick("start a pomodoro").args["minutes"] == 25


@pytest.mark.parametrize("text", ["remind me in 5 minutes to stretch", "set a 10 minute timer",
                                  "book dentist tomorrow at 3", "wake me up at 7", "what's 5 apples",
                                  "import os"])
def test_not_quick(text):
    intent = parse_rules(text, now=NOW)
    assert intent is None or intent.kind != "quick"


def test_calculate_refuses_code():
    for bad in ("__import__('os')", "2 ** 1000", "open(1)"):
        with pytest.raises(ValueError):
            quick.calculate(bad)
