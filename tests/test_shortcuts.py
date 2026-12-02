"""Voice shortcuts and planning the day."""

import pytest
from typer.testing import CliRunner

from friday.assistant import shortcuts
from friday.assistant.intent import parse_rules


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(shortcuts, "SHORTCUTS_PATH", tmp_path / "shortcuts.json")


@pytest.mark.parametrize("said,phrase,steps", [
    ("when I say good night, read tomorrow's agenda, set an alarm for 7am and lock my computer", "good night",
     ["read tomorrow's agenda", "set an alarm for 7am", "lock my computer"]),
    ("whenever I say movie time turn the volume up and open netflix", "movie time",
     ["turn the volume up", "open netflix"]),
    ("create a shortcut called work mode: open vs code, play lofi music and then mute", "work mode",
     ["open vs code", "play lofi music", "mute"]),
])
def test_create_by_voice(said, phrase, steps):
    intent = parse_rules(said)
    assert (intent.kind, intent.title, intent.extra["steps"]) == ("shortcut_add", phrase, steps)


def test_saved_shortcut_runs_every_step_even_after_a_failure(monkeypatch):
    from friday.assistant import cli as assistant_cli

    ran = []
    original = assistant_cli.run_intent

    def fake_run(intent, text):
        if intent.kind == "shortcut":
            return original(intent, text)
        ran.append((intent.kind, text))
        if intent.kind == "system":
            import typer

            raise typer.Exit(1)

    original(parse_rules("when I say good night, lock my computer, then set an alarm for 7am"), "")
    monkeypatch.setattr(assistant_cli, "run_intent", fake_run)
    intent = parse_rules("Good night!")
    assert intent.kind == "shortcut"
    fake_run(intent, "good night")
    assert ran == [("system", "lock my computer"), ("alarm", "set an alarm for 7am")]


def test_shortcut_that_calls_itself_stops(monkeypatch):
    from friday.assistant import cli as assistant_cli

    shortcuts.save("loop", ["loop"])
    assistant_cli.run_intent(parse_rules("loop"), "loop")  # returns instead of recursing forever
    assert assistant_cli._shortcut_depth == 0


def test_config_shortcuts_and_delete(monkeypatch):
    from friday.config import config

    monkeypatch.setitem(config, "shortcuts", {"Focus": ["mute", "open vs code"]})
    assert shortcuts.lookup("focus.") == ["mute", "open vs code"]
    shortcuts.save("bye", ["lock my computer"])
    assert parse_rules("delete the shortcut bye").kind == "shortcut_delete"
    assert shortcuts.delete("bye") and not shortcuts.delete("bye")


def test_cli():
    from friday.cli import app

    runner = CliRunner()
    assert runner.invoke(app, ["shortcut", "add", "good night", "lock my computer", "mute"]).exit_code == 0
    listed = runner.invoke(app, ["shortcut", "list"]).output
    assert "good night" in listed and "lock my computer; mute" in listed
    assert runner.invoke(app, ["shortcut", "rm", "good night"]).exit_code == 0


def test_plan_day_without_a_model_still_answers(tmp_path, monkeypatch, capsys):
    from friday.assistant import cli as assistant_cli
    from friday.assistant.service import Assistant
    from friday.assistant.store import AssistantStore

    store = AssistantStore(tmp_path / "a.db")
    store.add_todo("write report")
    monkeypatch.setattr(assistant_cli, "_assistant", lambda: Assistant(store, calendar=None))
    from friday.display import console

    console.record = True
    console.export_text(clear=True)
    try:
        assistant_cli.run_intent(parse_rules("plan my day"), "plan my day")
        out = console.export_text(clear=True)
    finally:
        console.record = False
    assert "write report" in out
    store.close()
