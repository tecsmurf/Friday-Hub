"""Tests for always-on Friday (friday start), voice confirmations and the
spoken-style requests (time, briefing, cancel, done, free, chat)."""

import os
import threading
from datetime import datetime, timedelta

import numpy as np
import pytest
from typer.testing import CliRunner

from friday.assistant import notify
from friday.assistant.intent import looks_like_question, parse_rules, understand
from friday.assistant.service import Assistant
from friday.assistant.store import AssistantStore
from friday.voice import listen
from friday.voice.session import Conversation, parse_yes_no, voice_confirmer
from friday.web import safety

NOW = datetime(2026, 12, 2, 10, 0)  # a Wednesday


class RecordingSpeaker:
    name = "fake"

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


@pytest.fixture
def assistant(tmp_path, monkeypatch):
    store = AssistantStore(tmp_path / "a.db")
    a = Assistant(store, calendar=None)
    from friday.assistant import cli as assistant_cli

    monkeypatch.setattr(assistant_cli, "_assistant", lambda: Assistant(store, calendar=None))
    yield a
    store.close()


# ── Understanding ──────────────────────────────────────────────────────


@pytest.mark.parametrize("said,kind,title", [
    ("what time is it", "clock", ""),
    ("what's the date today", "clock", ""),
    ("good morning", "briefing", ""),
    ("brief me", "briefing", ""),
    ("cancel my dentist appointment", "cancel", "dentist"),
    ("cancel the meeting with John tomorrow", "cancel", "John"),
    ("mark buy milk as done", "done", "buy milk"),
    ("I finished the report", "done", "report"),
    ("remove eggs from my todo list", "done", "eggs"),
    ("when am I free tomorrow", "free", ""),
    ("find me a free slot for 2 hours on friday", "free", ""),
    ("add todo call bank", "todo", "call bank"),
    ("add todo call bank tomorrow", "todo", "call bank"),
    ("Add a to-do, buy milk", "todo", "buy milk"),
    ("Mark, buy milk as done", "done", "buy milk"),
    ("Marked by milk is done", "done", "by milk"),  # Whisper hearing the Windows voice
    ("add a call with Sam friday 2pm", "schedule", "Call with Sam"),
])
def test_spoken_style_requests(said, kind, title):
    intent = parse_rules(said, now=NOW)
    assert intent is not None, said
    assert (intent.kind, intent.title) == (kind, title)


def test_cancel_keeps_the_time_and_free_keeps_the_length():
    intent = parse_rules("delete my 3pm meeting on friday", now=NOW)
    assert intent.kind == "cancel" and intent.when == datetime(2026, 12, 4, 15, 0)
    free = parse_rules("find me a free slot for 2 hours on friday", now=NOW)
    assert free.duration == 120 and free.when.date() == datetime(2026, 12, 4).date()


def test_questions_go_to_chat_and_code_work_to_agents():
    import asyncio

    assert looks_like_question("who wrote hamlet")
    assert not looks_like_question("why do the tests in my repo fail")
    assert asyncio.run(understand("who wrote hamlet", use_llm=False)).kind == "chat"
    assert asyncio.run(understand("why do the tests in my repo fail", use_llm=False)).kind == "agent_task"
    assert asyncio.run(understand("refactor the auth module", use_llm=False)).kind == "agent_task"


# ── Matching what was said to stored items ──────────────────────────────


def test_find_events_by_words_day_and_time(assistant):
    soon = datetime.now() + timedelta(days=2)
    day = soon.replace(hour=0, minute=0, second=0, microsecond=0)
    dentist = assistant.schedule("Dentist", day.replace(hour=15), 30).event
    standup = assistant.schedule("Team standup", day.replace(hour=10), 15).event
    assert [e.id for e in assistant.find_events("dentist")] == [dentist.id]
    assert [e.id for e in assistant.find_events("", day.replace(hour=10))] == [standup.id]
    assert len(assistant.find_events("", day.replace(hour=9))) == 2  # 9:00 = no time given
    assert assistant.find_events("haircut") == []


def test_find_todos(assistant):
    milk = assistant.add_todo("buy milk")
    assistant.add_todo("buy eggs")
    assert [t.id for t in assistant.find_todos("buy milk")] == [milk.id]
    assert len(assistant.find_todos("buy")) == 2
    assert assistant.find_todos("") == []


def test_cancel_by_description_asks_first(assistant, monkeypatch):
    from friday.assistant import cli as assistant_cli

    when = (datetime.now() + timedelta(days=1)).replace(hour=15, minute=0, second=0, microsecond=0)
    event = assistant.schedule("Dentist", when, 30).event
    questions = []
    previous = safety.set_confirmer(lambda q: questions.append(q) or False)
    try:
        assistant_cli.do_cancel_matching("dentist")
        assert assistant.store.get_event(event.id).status == "confirmed"
        safety.set_confirmer(lambda q: questions.append(q) or True)
        assistant_cli.do_cancel_matching("dentist")
    finally:
        safety.set_confirmer(previous)
    assert assistant.store.get_event(event.id).status == "cancelled"
    assert questions and questions[0].startswith("cancel Dentist")


def test_complete_by_description(assistant):
    from friday.assistant import cli as assistant_cli

    assistant.add_todo("buy milk")
    assistant_cli.do_complete_matching("milk")
    assert assistant.store.list_todos() == []


def test_chat_without_a_model_says_how_to_fix_it(monkeypatch):
    import pytest
    import typer

    from friday import cli as main_cli
    from friday.assistant import cli as assistant_cli

    monkeypatch.setattr(main_cli, "run", lambda task, agent=None: pytest.fail("no external agent should be asked"))
    with pytest.raises(typer.Exit):
        assistant_cli.do_chat("who wrote hamlet")  # OLLAMA_HOST points at a closed port in tests


def test_chat_answer_strips_thinking(monkeypatch):
    import asyncio

    from friday.assistant import cli as assistant_cli
    from friday.models import router

    async def fake_chat(**kwargs):
        assert kwargs["messages"][0]["role"] == "system"
        return {"content": "<think>hmm</think>\nShakespeare wrote it."}

    monkeypatch.setattr(router, "chat", fake_chat)
    assert asyncio.run(assistant_cli.chat_answer("who wrote hamlet")) == "Shakespeare wrote it."


# ── Voice confirmations ────────────────────────────────────────────────


def test_trailing_noise_from_whisper_is_dropped():
    from friday.voice.session import clean_command

    assert clean_command("What time is it? //") == "What time is it"
    assert parse_rules(clean_command("What time is it? //")).kind == "clock"


def test_whisper_toto_is_a_todo():
    from friday.voice.session import clean_command

    assert clean_command("add a toto by milk.") == "add a todo by milk"
    assert parse_rules(clean_command("add a toto by milk.")).kind == "todo"
    assert clean_command("play Africa by Toto") == "play Africa by Toto"


@pytest.mark.parametrize("said,verdict", [
    ("Yes.", True), ("yeah go ahead", True), ("Okay", True), ("No!", False), ("don't", False),
    ("never mind", False), ("hmm what", None), ("", None),
])
def test_parse_yes_no(said, verdict):
    assert parse_yes_no(said) is verdict


def test_voice_confirmer_asks_again_then_refuses():
    said, answers = [], iter(["umm", "yes please"])
    confirm = voice_confirmer(said.append, lambda: next(answers))
    assert confirm("click Buy now") is True
    assert said[0] == "Should I click Buy now? Say yes or no." and "yes or a no" in said[1]

    said.clear()
    silent = voice_confirmer(said.append, lambda: "")
    assert silent("submit the form") is False
    assert said[-1] == "I'll take that as a no."


def test_ask_user_uses_the_voice_confirmer():
    previous = safety.set_confirmer(lambda q: q == "send it")
    try:
        assert safety.ask_user("send it") is True
        assert safety.ask_user("delete it") is False
        safety.set_confirmer(lambda q: 1 / 0)
        assert safety.ask_user("send it") is False  # a broken confirmer never approves
    finally:
        safety.set_confirmer(previous)


def test_always_on_goodbye_keeps_listening():
    speaker = RecordingSpeaker()
    conversation = Conversation(speaker, always_on=True, handler=lambda text, say=None: "done")
    assert conversation.take("goodbye") is True
    assert "Say Friday" in speaker.said[-1]
    assert Conversation(speaker, handler=lambda t, say=None: "").take("goodbye") is False


# ── Spoken notifications and shared speech ─────────────────────────────


def test_announcer_speaks_every_notification(monkeypatch, tmp_path):
    heard = []
    monkeypatch.setattr(notify, "_popup", lambda title, body: False)
    notify.set_announcer(lambda title, body: heard.append(notify.spoken_text(title, body)))
    try:
        notify.notify("Friday reminder", "Call mom", log_path=tmp_path / "n.log")
        notify.notify("Friday reminder", "Stretch", desktop=False, log_path=tmp_path / "n.log")
    finally:
        notify.set_announcer(None)
    assert heard == ["Reminder: Call mom", "Reminder: Stretch"]
    assert notify.spoken_text("Friday research: GPUs", "Best is X\nReport: C:\\r.md") == "Research: GPUs: Best is X"


def test_speech_worker_serialises_threads():
    from friday.jarvis import SpeechWorker

    spoken = RecordingSpeaker()
    worker = SpeechWorker(factory=lambda: spoken)
    threads = [threading.Thread(target=worker.say, args=(f"line {i}",)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(spoken.said) == [f"line {i}" for i in range(5)]
    assert worker.name == "fake"


def test_speech_worker_reports_errors():
    from friday.jarvis import SpeechWorker

    class Broken:
        name = "broken"

        def say(self, text):
            raise RuntimeError("no audio device")

    with pytest.raises(RuntimeError, match="no audio"):
        SpeechWorker(factory=Broken).say("hi")


# ── friday start: hands-free + scheduler in one process ─────────────────


class ScriptedMic:
    """A microphone that plays a script: noise floor, then each clip with pauses."""

    def __init__(self, clips):
        self.muted = False
        quiet = [np.zeros(listen.BLOCK, np.float32)] * int(1.2 / listen.BLOCK_SECONDS)
        self._blocks = list(quiet)
        for clip in clips:
            self._blocks += clip + quiet

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def flush(self):
        pass  # the script must not lose clips while Friday talks

    def blocks(self):
        while self._blocks:
            yield self._blocks.pop(0)


def _loud(seconds=1.0):
    return [np.full(listen.BLOCK, 0.2, np.float32)] * int(seconds / listen.BLOCK_SECONDS)


def test_start_runs_requests_confirms_by_voice_and_speaks(assistant, monkeypatch):
    """Wake word -> request -> spoken reply, including a spoken yes/no for a cancel."""
    from friday import jarvis

    when = (datetime.now() + timedelta(days=1)).replace(hour=15, minute=0, second=0, microsecond=0)
    assistant.schedule("Dentist", when, 30)
    heard = iter([
        "Friday, add todo buy milk.",
        "Friday, what time is it?",
        "Friday, cancel my dentist appointment.",
        "Yes.",
        "move the meeting to Friday",  # no wake word: ignored
        "Friday, mark buy milk as done.",
    ])

    class ScriptTranscriber:
        model_name = "fake"

        def load(self):
            return self

        def transcribe(self, audio):
            return next(heard, "")

    from friday import cli as main_cli
    from friday.config import config

    monkeypatch.setitem(config, "voice", {**config.get("voice", {}), "follow_up_seconds": 0})
    monkeypatch.setattr(main_cli, "run", lambda task, agent=None: pytest.fail(f"ran an agent: {task}"))
    spoken = RecordingSpeaker()
    monkeypatch.setattr(listen, "Microphone", lambda *a, **k: ScriptedMic([_loud() for _ in range(6)]))
    monkeypatch.setattr(listen, "Transcriber", lambda *a, **k: ScriptTranscriber())
    monkeypatch.setattr(jarvis, "voice_ready", lambda: None)
    monkeypatch.setattr(jarvis, "start_scheduler", lambda **k: None)
    monkeypatch.setattr(jarvis, "SpeechWorker", lambda: spoken)

    jarvis.run_jarvis()

    said = " | ".join(spoken.said)
    assert spoken.said[0].endswith("online and listening.")
    assert "Added todo" in said and "It's" in said
    assert "Should I cancel Dentist" in said and "Cancelled Dentist" in said
    assert "Marked 'buy milk' as done" in said
    assert assistant.store.list_todos() == []
    assert all(e.status == "cancelled" for e in assistant.store.events_between(when, when + timedelta(hours=1),
                                                                               include_cancelled=True))
    assert notify._announcer is None  # cleaned up
    assert safety._confirmer is None


def test_follow_up_without_the_wake_word(assistant, monkeypatch):
    from friday import jarvis
    from friday.config import config

    monkeypatch.setitem(config, "voice", {**config.get("voice", {}), "follow_up_seconds": 5, "follow_up_mode": "always"})
    heard = iter(["Friday, add todo buy milk.", "And add todo buy eggs.", "add todo buy bread"])

    class ScriptTranscriber:
        model_name = "fake"

        def load(self):
            return self

        def transcribe(self, audio):
            return next(heard, "")

    from friday.voice import cli as voice_cli

    # Reads: after answer 1, when request 2 arrives, after answer 2, when request 3 arrives.
    clock = iter([0.0, 1.0, 2.0, 100.0])
    monkeypatch.setattr(voice_cli, "_clock", lambda: next(clock, 400.0))
    spoken = RecordingSpeaker()
    monkeypatch.setattr(listen, "Microphone", lambda *a, **k: ScriptedMic([_loud() for _ in range(3)]))
    monkeypatch.setattr(listen, "Transcriber", lambda *a, **k: ScriptTranscriber())
    monkeypatch.setattr(jarvis, "voice_ready", lambda: None)
    monkeypatch.setattr(jarvis, "start_scheduler", lambda **k: None)
    monkeypatch.setattr(jarvis, "SpeechWorker", lambda: spoken)
    jarvis.run_jarvis()
    titles = [t.title for t in assistant.store.list_todos()]
    assert titles == ["buy milk", "buy eggs"]  # the third came too late to count without "Friday"


def test_start_without_voice_keeps_the_scheduler(monkeypatch):
    from friday import jarvis

    started = []
    monkeypatch.setattr(jarvis, "start_scheduler", lambda **k: started.append(k))
    monkeypatch.setattr(jarvis, "voice_ready", lambda: "voice extras missing")
    monkeypatch.setattr(jarvis, "SpeechWorker", lambda: RecordingSpeaker())

    class Stop(Exception):
        pass

    def stop_waiting(self, timeout=None):
        raise Stop

    monkeypatch.setattr(threading.Event, "wait", stop_waiting)
    with pytest.raises(Stop):
        jarvis.run_jarvis()
    assert started
    assert notify._announcer is not None  # reminders are still spoken
    notify.set_announcer(None)


def test_autostart_command_runs_friday_start(monkeypatch):
    import sys

    from friday import jarvis

    monkeypatch.setattr(sys, "platform", "win32")
    cmd = jarvis.windows_task_command()
    assert cmd[:6] == ["schtasks", "/Create", "/SC", "ONLOGON", "/TN", "FridayHub"]
    assert cmd[7].endswith("-m friday start")


def test_autostart_install_replaces_the_old_daemon_task(monkeypatch):
    import subprocess
    import sys

    from friday import jarvis

    calls = []

    class Done:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "run", lambda args, **k: calls.append(args) or Done())
    ok, message = jarvis.install_autostart()
    assert ok and "log in" in message
    assert calls[1][:3] == ["schtasks", "/Delete", "/TN"] and calls[1][3] == "FridayHubDaemon"
    assert calls[2][:2] == ["schtasks", "/Run"]


def test_start_and_setup_are_commands():
    from friday.cli import app

    result = CliRunner().invoke(app, ["--help"])
    assert "start" in result.output and "setup" in result.output and "autostart" in result.output


# ── Real speech through `friday start` (opt-in: downloads a model) ─────


@pytest.mark.skipif(not os.environ.get("FRIDAY_VOICE_E2E"),
                    reason="set FRIDAY_VOICE_E2E=1 to run (needs the voice extra and downloads a model)")
def test_real_voice_through_start(assistant, monkeypatch, tmp_path):
    from friday import jarvis
    from tests.test_voice import _read_wav_16k, _synthesize

    clips = []
    for i, line in enumerate(["Friday, add a todo buy milk.", "Friday, what time is it?",
                              "Friday, mark buy milk as done."]):
        wav = tmp_path / f"{i}.wav"
        if not _synthesize(line, wav):
            pytest.skip("no speech synthesizer on this machine")
        audio = _read_wav_16k(wav)
        clips.append([audio[j:j + listen.BLOCK] for j in range(0, len(audio) - listen.BLOCK, listen.BLOCK)])

    from friday import cli as main_cli

    monkeypatch.setattr(main_cli, "run", lambda task, agent=None: pytest.fail(f"misheard as an agent task: {task}"))
    spoken = RecordingSpeaker()
    monkeypatch.setattr(listen, "Microphone", lambda *a, **k: ScriptedMic(clips))
    monkeypatch.setattr(jarvis, "start_scheduler", lambda **k: None)
    monkeypatch.setattr(jarvis, "SpeechWorker", lambda: spoken)
    jarvis.run_jarvis()
    said = " | ".join(spoken.said)
    assert "Added todo" in said and "It's" in said and "as done" in said, said
