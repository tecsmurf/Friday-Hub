"""Call attending: the receptionist, Phone Link control and the voice commands."""

import json
import sys

import pytest
from typer.testing import CliRunner

from friday.assistant.intent import parse_rules
from friday.calls import handler, phonelink, receptionist
from friday.calls.receptionist import CallRecord, Receptionist, load_messages, run_call, save_message


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    from friday.config import config

    monkeypatch.setattr(receptionist, "MESSAGES_PATH", tmp_path / "messages.jsonl")
    monkeypatch.setitem(config, "profile", {"name": "Aditya Kumar"})
    monkeypatch.setitem(config, "calls", {"mode": "announce", "ring_seconds": 0})
    handler._pending = None


def scripted(free="tomorrow 10:00"):
    return Receptionist(caller="+91 98xxxx", use_llm=False, free_text=free)


def test_scripted_call_takes_a_message():
    r = scripted()
    assert r.greeting().startswith("Hi, this is Friday, Aditya's assistant")
    assert "What would you like me to pass on" in r.hear("Hi, this is Ravi")
    assert "Got it" in r.hear("The demo moved to 5pm, it's urgent")
    assert "should be free tomorrow 10:00" in r.hear("When will he be free?")
    assert r.hear("No, that's all, bye").endswith("Goodbye.")
    assert r.ended
    record = r.record
    assert (record.name, record.urgent) == ("Ravi", True)
    assert "demo moved to 5pm" in record.message
    assert record.summary().startswith("Urgent: Ravi called (+91 98xxxx): The demo")


def test_llm_call_uses_the_model_and_keeps_rules_in_the_prompt():
    seen = []

    def llm(messages):
        seen.append(messages)
        return json.dumps({"say": "Thanks Meera, I'll tell Aditya.", "name": "Meera",
                           "message": "Call back about rent", "urgent": False, "end": True})

    r = Receptionist(caller="Meera", llm=llm, free_text="today 16:00")
    r.greeting()
    assert r.hear("It's Meera, please ask him to call me back about rent") == "Thanks Meera, I'll tell Aditya."
    assert r.ended and r.record.message == "Call back about rent"
    system = seen[0][0]["content"]
    assert "Never agree to, book, buy, pay" in system and "today 16:00" in system
    assert seen[0][-1] == {"role": "user", "content": "It's Meera, please ask him to call me back about rent"}


def test_falls_back_to_the_script_without_a_model():
    r = Receptionist(free_text="later")  # tests point Ollama at a closed port
    r.greeting()
    assert "pass on" in r.hear("This is Sam")
    assert r.use_llm is False


def test_call_ends_after_silence_or_too_many_turns():
    said = []
    record = run_call(scripted(), said.append, lambda: "", notify_owner=False)
    assert "I can't hear you" in said[-1] and record.message == ""

    said.clear()
    r = scripted()
    record = run_call(r, said.append, lambda: "blah blah", notify_owner=False)
    assert r.ended and len([t for t in record.transcript if t[0] == "caller"]) <= receptionist.MAX_TURNS


def test_messages_are_saved_and_listed():
    save_message(CallRecord(caller="Mom", name="Mom", message="Call me"))
    save_message(CallRecord(caller="Bank", message="KYC", urgent=True, transcript=[("caller", "hi")]))
    records = load_messages()
    assert [r.caller for r in records] == ["Mom", "Bank"]
    assert records[1].transcript == [("caller", "hi")]


# ── Phone Link control ─────────────────────────────────────────────────


def test_probe_reads_powershell_json(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(phonelink.shutil, "which", lambda name: "powershell.exe")
    calls = []

    class Out:
        stdout = 'noise\n{"incoming":true,"caller":"Mom","pressed":true}\n'
        stderr = ""

    def runner(args, env, **kwargs):
        calls.append(env)
        return Out()

    assert phonelink.probe("accept", runner=runner) == {"incoming": True, "caller": "Mom", "pressed": True}
    assert calls[0]["FRIDAY_CALL_ACTION"] == "accept" and "Answer" in calls[0]["FRIDAY_ACCEPT"]


def test_probe_needs_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(phonelink.CallsUnavailable):
        phonelink.probe()


def test_watcher_reports_each_call_once():
    states = iter([{"incoming": False}, {"incoming": True, "caller": "Mom"}, {"incoming": True, "caller": "Mom"},
                   {"incoming": False}, {"incoming": True, "caller": "Bank"}])
    watcher = phonelink.CallWatcher(lambda call: None, probe_fn=lambda: next(states))
    results = [watcher.check() for _ in range(5)]
    assert [c.caller if c else None for c in results] == [None, "Mom", None, None, "Bank"]


def test_announce_mode_then_voice_commands(monkeypatch):
    said = []
    handler.on_ring(phonelink.IncomingCall("Mom"), said.append)
    assert said == ["Call from Mom. Say Friday answer, Friday decline, or Friday take a message."]
    assert handler.pending().caller == "Mom"

    monkeypatch.setattr(phonelink, "decline", lambda: True)
    assert handler.act("decline") == "Declined."
    assert handler.pending() is None


def test_take_a_message_over_the_call_audio(monkeypatch):
    notified = []
    monkeypatch.setattr("friday.assistant.notify.notify", lambda title, body, **k: notified.append((title, body)))
    heard = iter(["This is Ravi", "Running late", "no"])
    spoken = []

    class FakeAudio:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def speak(self, text):
            spoken.append(text)

        def listen(self):
            return next(heard, "")

    monkeypatch.setattr(receptionist, "_default_llm", lambda m: (_ for _ in ()).throw(RuntimeError("no model")))
    summary = handler.take_message(phonelink.IncomingCall("Ravi"), lambda t: None, answer_fn=lambda: True,
                                   audio_factory=FakeAudio)
    assert summary == "Ravi called: Running late"
    assert spoken[0].startswith("Hi, this is Friday") and notified[0][1] == summary
    assert load_messages()[-1].message == "Running late"


def test_receptionist_mode_answers_by_itself(monkeypatch):
    from friday.config import config

    monkeypatch.setitem(config, "calls", {"mode": "receptionist", "ring_seconds": 0})
    taken = []
    monkeypatch.setattr(handler, "take_message", lambda call, announce: taken.append(call.caller))
    said = []
    handler.on_ring(phonelink.IncomingCall("Bank"), said.append)
    assert said == ["Call from Bank. I'll take a message."] and taken == ["Bank"]


def test_no_watching_when_off_or_not_windows(monkeypatch):
    from friday.config import config

    monkeypatch.setitem(config, "calls", {"mode": "off"})
    assert handler.start_watching(print) is None
    monkeypatch.setitem(config, "calls", {"mode": "announce"})
    monkeypatch.setattr(sys, "platform", "linux")
    assert handler.start_watching(print) is None


@pytest.mark.parametrize("said,action", [
    ("answer the call", "answer"), ("pick up", "answer"), ("decline the call", "decline"),
    ("take a message", "message"), ("take it for me", "message"),
])
def test_call_voice_commands(said, action):
    intent = parse_rules(said)
    assert (intent.kind, intent.action) == ("call", action)


def test_take_the_bins_out_is_not_a_call():
    intent = parse_rules("take the bins out")
    assert intent is None or intent.kind != "call"


def test_practice_by_typing(monkeypatch):
    from friday.cli import app
    from friday.voice import speech

    monkeypatch.setattr(speech, "get_speaker", lambda *a, **k: speech.SilentSpeaker())
    monkeypatch.setattr(receptionist, "_default_llm", lambda m: (_ for _ in ()).throw(RuntimeError("no model")))
    result = CliRunner().invoke(app, ["calls", "practice", "--type"], input="This is Ravi\nRunning late\nno\n")
    assert result.exit_code == 0, result.output
    assert "Message saved" in result.output and "Running late" in result.output
    assert CliRunner().invoke(app, ["calls", "messages"]).exit_code == 0
    assert "VoiceMeeter" in CliRunner().invoke(app, ["calls", "setup"]).output
