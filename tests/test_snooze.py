"""Snooze, "repeat that", screenshots, the recycle bin and reading the clipboard."""

from datetime import datetime

import pytest

from friday import desktop
from friday.assistant import cli as assistant_cli
from friday.assistant import daemon
from friday.assistant.intent import parse_rules
from friday.voice.session import Conversation

NOW = datetime(2026, 12, 2, 10, 0)


@pytest.mark.parametrize("text, minutes", [("snooze", 10), ("snooze for 5 minutes", 5),
                                           ("remind me again in 1 hour", 60), ("remind me later", 10)])
def test_snooze_parse(text, minutes):
    intent = parse_rules(text, now=NOW)
    assert (intent.kind, intent.duration) == ("snooze", minutes)


@pytest.mark.parametrize("text, kind, action", [
    ("what's my todo list", "list_todos", None),
    ("what do i need to do today", "list_todos", None),
    ("take a screenshot", "system", "screenshot"),
    ("empty the recycle bin", "system", "empty_bin"),
    ("read my clipboard", "clipboard", "read"),
])
def test_new_phrases(text, kind, action):
    intent = parse_rules(text, now=NOW)
    assert (intent.kind, intent.action) == (kind, action)


def test_snooze_brings_back_the_last_reminder(tmp_path, monkeypatch):
    from friday.assistant.service import Assistant
    from friday.assistant.store import AssistantStore

    monkeypatch.setattr(daemon, "LAST_REMINDER_PATH", tmp_path / "last.txt")
    assistant = Assistant(AssistantStore(tmp_path / "a.db"), calendar=None)
    monkeypatch.setattr(assistant_cli, "_assistant", lambda: assistant)
    import typer

    with pytest.raises(typer.Exit):
        assistant_cli.run_intent(parse_rules("snooze", now=NOW), "snooze")
    daemon.remember_last_reminder("Take your pills")
    assistant_cli.run_intent(parse_rules("snooze for 5 minutes", now=NOW), "snooze for 5 minutes")
    (reminder,) = assistant.store.list_reminders()
    assert reminder.text == "Take your pills"
    assert 4 <= (reminder.due - datetime.now()).total_seconds() / 60 <= 5


def test_emptying_the_bin_asks_first(monkeypatch):
    ran = []
    monkeypatch.setattr(desktop, "system_action", lambda action: ran.append(action) or "done")
    monkeypatch.setattr(assistant_cli, "_confirm", lambda q: False)
    assistant_cli.do_system("empty_bin")
    assert ran == []


def test_screenshot_is_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(desktop, "screenshot_png", lambda: b"PNG")
    message = desktop.system_action("screenshot")
    (saved,) = (tmp_path / "Pictures" / "Screenshots").iterdir()
    assert saved.read_bytes() == b"PNG" and saved.name in message


def test_read_clipboard_needs_no_model(monkeypatch):
    from friday.assistant import messaging

    monkeypatch.setattr(messaging, "read_clipboard", lambda: "Meeting moved to 4pm")
    printed = []
    monkeypatch.setattr(assistant_cli.console, "print", lambda *a, **k: printed.append(str(a[0])))
    assistant_cli.do_clipboard("read")
    assert printed == ["  Meeting moved to 4pm"]


def test_repeat_that_says_the_last_answer_again():
    said = []

    class Speaker:
        def say(self, text):
            said.append(text)

    conversation = Conversation(Speaker(), handler=lambda command, say=None: "It's 22 degrees.")
    conversation.take("repeat that")
    conversation.take("what's the weather")
    conversation.take("say that again")
    assert said == ["I haven't said anything yet.", "It's 22 degrees.", "It's 22 degrees."]
