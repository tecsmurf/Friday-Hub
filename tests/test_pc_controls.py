"""Brightness, dark mode, show desktop and the stopwatch."""

from datetime import datetime, timedelta

import pytest

from friday.assistant import extras
from friday.assistant.intent import parse_rules

NOW = datetime(2026, 12, 2, 10, 0)


@pytest.mark.parametrize("text, kind, action", [
    ("brightness up", "system", "brightness_up"),
    ("dim the screen", "system", "brightness_down"),
    ("set brightness to 40", "system", "brightness_40"),
    ("set the brightness to 140 percent", "system", "brightness_100"),
    ("turn on dark mode", "system", "dark_mode"),
    ("turn off dark mode", "system", "light_mode"),
    ("minimize all windows", "system", "show_desktop"),
    ("start a stopwatch", "stopwatch", "start"),
    ("how long has the stopwatch been running", "stopwatch", "check"),
    ("stop the stopwatch", "stopwatch", "stop"),
])
def test_parse(text, kind, action):
    intent = parse_rules(text, now=NOW)
    assert (intent.kind, intent.action) == (kind, action)


def test_open_dark_souls_still_opens_an_app():
    assert parse_rules("open dark souls", now=NOW).kind == "open_app"


def test_stopwatch(tmp_path):
    path = tmp_path / "sw.txt"
    assert extras.stopwatch("check", NOW, path) == "The stopwatch isn't running. Say start a stopwatch."
    assert extras.stopwatch("start", NOW, path) == "Stopwatch started."
    assert extras.stopwatch("check", NOW + timedelta(seconds=75), path) == "1 minute and 15 seconds so far."
    assert extras.stopwatch("stop", NOW + timedelta(hours=1, minutes=2, seconds=5), path) == \
        "Stopped at 1 hour and 2 minutes."
    assert not path.exists()


@pytest.mark.parametrize("guess, text, expected", [
    ("quick", "what is the meaning of life?", "chat"),
    ("expense", "sort out my budget spreadsheet", "agent_task"),
    ("power", "is it safe to turn off my pc?", "chat"),
])
def test_model_guesses_that_need_rule_details_fall_back(monkeypatch, guess, text, expected):
    import asyncio

    from friday.assistant import intent as intent_mod
    from friday.models import router

    async def fake_chat(**kwargs):
        return {"content": '{"kind": "%s", "title": "x"}' % guess}

    monkeypatch.setattr(router, "chat", fake_chat)
    assert asyncio.run(intent_mod.parse_with_llm(text, now=NOW)).kind == expected


@pytest.mark.parametrize("text, kind, url", [
    ("read me the article on example.com", "web_task", "example.com"),
    ("read example.com/news aloud", "web_task", "example.com/news"),
    ("summarize bbc.com", "web_task", "bbc.com"),
    ("summarize this page", "screen", None),
    ("read me this email", "screen", None),
])
def test_reading_pages(text, kind, url):
    intent = parse_rules(text, now=NOW)
    assert intent.kind == kind and intent.extra.get("url") == url
