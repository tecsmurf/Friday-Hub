"""Lists, reminders, next appointment, rescheduling, calls, power, apps, volume and small talk."""

from datetime import datetime

import pytest
import typer

from friday import desktop
from friday.assistant import cli as assistant_cli
from friday.assistant import extras
from friday.assistant.intent import parse_rules
from friday.config import config

NOW = datetime(2026, 12, 2, 10, 0)


@pytest.mark.parametrize("text, kind", [
    ("show me my reminders", "list_reminders"),
    ("what reminders do i have", "list_reminders"),
    ("what's my next meeting", "next_event"),
    ("thank you friday", "smalltalk"),
    ("start my day", "briefing"),
    ("cancel shutdown", "power"),
    ("shut down the computer", "power"),
    ("restart my pc", "power"),
    ("close spotify", "close_app"),
    ("set the volume to 50", "set_volume"),
    ("call mom", "dial"),
    ("add milk and eggs to my shopping list", "list_add"),
    ("what's on my shopping list", "list_show"),
    ("remove milk from my shopping list", "list_remove"),
    ("clear my shopping list", "list_clear"),
    ("what's the price of bitcoin", "web_search"),
])
def test_more_commands_parse(text, kind):
    intent = parse_rules(text, now=NOW)
    assert intent is not None and intent.kind == kind, (text, intent)


def test_details_of_parsed_commands():
    assert parse_rules("cancel my reminder to stretch", now=NOW).title == "stretch"
    assert parse_rules("when is my dentist appointment", now=NOW).title == "dentist"
    moved = parse_rules("move my dentist appointment to friday 4pm", now=NOW)
    assert moved.kind == "reschedule" and moved.title == "dentist"
    assert (moved.when.weekday(), moved.when.hour) == (4, 16)
    assert parse_rules("add milk, eggs and bread to my shopping list", now=NOW).extra["items"] == \
        ["milk", "eggs", "bread"]
    assert parse_rules("cancel shutdown", now=NOW).action == "cancel"
    assert parse_rules("restart my pc", now=NOW).action == "restart"
    assert parse_rules("set the volume to 150", now=NOW).duration == 100
    assert parse_rules("call my mom", now=NOW).title == "mom"


@pytest.mark.parametrize("text", ["call a meeting with sam tomorrow", "close the tab", "add todo call bank"])
def test_lookalikes_do_not_become_new_commands(text):
    intent = parse_rules(text, now=NOW)
    assert intent is None or intent.kind not in ("dial", "close_app", "list_add")


def test_shopping_list_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(extras, "LISTS_PATH", tmp_path / "lists.json")
    assert extras.list_add("shopping", ["milk", "Eggs"]) == ["milk", "Eggs"]
    assert extras.list_add("Shopping", ["eggs", "bread"]) == ["milk", "Eggs", "bread"]
    assert extras.list_remove("shopping", ["egg"]) == ["Eggs"]
    assert extras.list_items("shopping") == ["milk", "bread"]
    assert extras.list_clear("shopping") == 2
    assert extras.list_items("shopping") == []


def test_dial_uses_contacts_and_asks_first(monkeypatch):
    monkeypatch.setitem(config, "contacts", {"Mom": "+91 98765 43210"})
    assert desktop.contact_number("mom") == "+91 98765 43210"
    assert desktop.contact_number("9876543210") == "9876543210"
    assert desktop.contact_number("nobody") is None
    dialled, asked = [], []
    monkeypatch.setattr(desktop, "dial", dialled.append)
    monkeypatch.setattr(assistant_cli, "_confirm", lambda q: asked.append(q) or False)
    assistant_cli.do_more(parse_rules("call mom", now=NOW))
    assert asked == ["call mom (+91 98765 43210)"] and dialled == []
    monkeypatch.setattr(assistant_cli, "_confirm", lambda q: True)
    assistant_cli.do_more(parse_rules("call mom", now=NOW))
    assert dialled == ["+91 98765 43210"]


def test_unknown_contact_is_explained(monkeypatch):
    monkeypatch.setitem(config, "contacts", {})
    with pytest.raises(typer.Exit):
        assistant_cli.do_more(parse_rules("call bob", now=NOW))


def test_shutdown_needs_a_yes_but_sleep_and_cancel_do_not(monkeypatch):
    done = []
    monkeypatch.setattr(desktop, "power", lambda action: done.append(action) or "ok")
    monkeypatch.setattr(desktop, "cancel_shutdown", lambda: done.append("cancel") or "Cancelled.")
    monkeypatch.setattr(assistant_cli, "_confirm", lambda q: False)
    assistant_cli.do_more(parse_rules("shut down the computer", now=NOW))
    assistant_cli.do_more(parse_rules("sleep", now=NOW))
    assistant_cli.do_more(parse_rules("cancel shutdown", now=NOW))
    assert done == ["sleep", "cancel"]


def test_cancel_reminder_by_words(tmp_path, monkeypatch):
    from friday.assistant.service import Assistant
    from friday.assistant.store import AssistantStore

    store = AssistantStore(tmp_path / "a.db")
    assistant = Assistant(store, calendar=None)
    monkeypatch.setattr(assistant_cli, "_assistant", lambda: assistant)
    store.add_reminder("stretch your back", datetime(2030, 1, 1, 9))
    store.add_reminder("drink water", datetime(2030, 1, 1, 10))
    assistant_cli.do_more(parse_rules("cancel my reminder to stretch", now=NOW))
    assert [r.text for r in store.list_reminders()] == ["drink water"]
