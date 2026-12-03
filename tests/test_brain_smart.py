"""Smart brain routing, web use, memory/context layer (models and web faked)."""

import asyncio

import pytest

from friday.brain import context as ctx
from friday.brain import smart


@pytest.fixture(autouse=True)
def tmp_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(ctx, "DB_PATH", tmp_path / "context.db")
    monkeypatch.setattr(smart, "STATS_PATH", tmp_path / "stats.json")
    monkeypatch.setattr(ctx, "embed", lambda text: None)  # word matching only
    smart._last.update(route="", question="", answer="")


def test_needs_web_and_hard():
    assert smart.needs_web("what's the latest news about cricket")
    assert smart.needs_web("bitcoin price")
    assert not smart.needs_web("who wrote Hamlet")
    assert smart.is_hard("explain how vaccines work")
    assert not smart.is_hard("what is the capital of France")


def test_routes():
    assert smart.choose_route("what is the capital of France", "en") == "direct-en"
    assert smart.choose_route("what is the capital of France", "hi") == "direct-hi"
    assert smart.choose_route("explain how vaccines work step by step", "hi") == "translate-hi"


def test_bad_feedback_switches_route():
    for _ in range(3):
        smart._bump("direct-hi", "bad")
    assert smart.choose_route("what is the capital of France", "hi") == "translate-hi"


def test_unsure_answer_triggers_web():
    assert smart.model_unsure("I don't have access to real-time information.")
    assert not smart.model_unsure("Paris is the capital of France.")


def _fake_models(monkeypatch, replies):
    calls = []

    async def fake_ask(messages, role, max_tokens=400):
        calls.append((role, messages))
        return replies.pop(0)

    monkeypatch.setattr(smart, "_ask", fake_ask)
    return calls


def test_hindi_hard_goes_through_english(monkeypatch):
    calls = _fake_models(monkeypatch, ["Vaccines train the immune system.", "टीके प्रतिरक्षा तंत्र को सिखाते हैं।"])
    result = asyncio.run(smart.answer("explain how vaccines work", lang="hi", original="टीके कैसे काम करते हैं समझाओ",
                                      web=False))
    assert result.route == "translate-hi"
    assert [c[0] for c in calls] == ["brain", "hindi"]
    assert result.text.startswith("टीके")


def test_hindi_easy_goes_to_hindi_model(monkeypatch):
    calls = _fake_models(monkeypatch, ["फ्रांस की राजधानी पेरिस है।"])
    result = asyncio.run(smart.answer("what is the capital of France", lang="hi",
                                      original="फ्रांस की राजधानी क्या है", web=False))
    assert result.route == "direct-hi" and calls[0][0] == "hindi"
    assert calls[0][1][-1]["content"] == "फ्रांस की राजधानी क्या है"


def test_web_answer_is_remembered(monkeypatch):
    calls = _fake_models(monkeypatch, ["India won by 5 wickets."])

    async def fake_web(question, max_pages=3, budget=6000):
        return "[1] Match report: India beat Australia by 5 wickets.", ["https://example.com/match"]

    monkeypatch.setattr(smart, "web_context", fake_web)
    result = asyncio.run(smart.answer("who won today's cricket match"))
    assert result.used_web and result.sources == ["https://example.com/match"]
    assert "India beat Australia" in calls[0][1][0]["content"]
    assert any("India won" in m.text for m in ctx.all_memories("web"))
    # The next similar question gets it as context.
    assert "India won" in ctx.build("who won the cricket match today")


def test_correction_is_remembered(monkeypatch):
    _fake_models(monkeypatch, ["The meeting is at 3."])
    asyncio.run(smart.answer("when is my team meeting", web=False))
    reply = smart.feedback(False, "it is at 4 pm")
    assert "remember" in reply
    assert any(m.kind == "correction" and "4 pm" in m.text for m in ctx.all_memories())


def test_learn_and_forget_facts():
    ctx.learn_from("my sister is Riya")
    ctx.learn_from("I love south indian food")
    assert ctx.learn_from("what is the time?") is None
    found = ctx.search("who is my sister")
    assert found and "Riya" in found[0].text
    assert "Riya" in ctx.build("what should I gift my sister")
    gone = ctx.forget_matching("my sister")
    assert gone and not ctx.search("who is my sister")


def test_conversation_is_trimmed():
    for i in range(40):
        ctx.add_turn(f"question {i}", f"answer {i}")
    turns = ctx.recent_conversation(turns=100)
    assert len(turns) == ctx.KEEP_TURNS * 2
    assert turns[-1] == "Friday: answer 39"


def test_feedback_intents():
    from friday.assistant.intent import _more_commands

    bad = _more_commands("that's wrong, it's 4 pm", None)
    assert bad.kind == "brain_feedback" and bad.action == "bad" and bad.title == "4 pm"
    assert _more_commands("good answer", None).action == "good"


def test_call_me_and_follow_up_phrases():
    import asyncio as _asyncio

    from friday.assistant.intent import understand
    from friday.voice.session import clean_command, split_wake

    intent = _asyncio.run(understand(clean_command("And also you will call me boss"), use_llm=False))
    assert intent.kind == "call_me" and intent.title == "boss"
    assert _asyncio.run(understand("call mom", use_llm=False)).kind == "dial"
    assert _asyncio.run(understand("I want the follow up right now", use_llm=False)).kind == "updates"
    assert ctx.set_call_me("boss") == "boss" and ctx.call_me() == "boss"
    ctx.set_call_me("sir")
    assert ctx.call_me() == "sir" and len([m for m in ctx.all_memories("preference")]) == 1
    assert split_wake("what's the latest tech news, Friday?") == (True, "what's the latest tech news")
    assert split_wake("move my meeting to Friday.") == (False, "")
    assert split_wake("Okay Friday, can you share the tech news")[0]
