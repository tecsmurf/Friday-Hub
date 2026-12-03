"""Hindi/English voice, audio levels and the orb's geometry (no audio devices needed)."""

import math

from friday.voice import language, levels
from friday.voice.session import parse_yes_no
from friday.voice.speech import is_hindi, piper_voice_url


def test_is_hindi():
    assert is_hindi("नमस्ते, आज क्या है?")
    assert not is_hindi("What's on today?")
    assert not is_hindi("")
    assert is_hindi("आपकी 3 meetings हैं आज")


def test_piper_voice_url():
    assert piper_voice_url("hi_IN-priyamvada-medium").endswith("/hi/hi_IN/priyamvada/medium")
    assert piper_voice_url("en_US-amy-medium").endswith("/en/en_US/amy/medium")


def test_hindi_yes_no():
    assert parse_yes_no("हाँ") is True
    assert parse_yes_no("haan kar do") is True
    assert parse_yes_no("नहीं") is False
    assert parse_yes_no("yes") is True
    assert parse_yes_no("banana") is None


def test_fixed_hindi_replies_need_no_model():
    assert language.to_hindi("Okay.") == "ठीक है।"
    assert language.to_hindi("") == ""


def test_current_language_switches():
    language.set_current("hi")
    assert language.current() == "hi"
    language.set_current("en")
    assert language.current() == "en"


def test_levels_go_stale():
    levels.speaking(0.8)
    assert levels.snapshot()["speak"] > 0.5
    levels.set_mode("thinking", "checking")
    snap = levels.snapshot()
    assert snap["mode"] == "thinking" and snap["text"] == "checking"
    levels.set_mode("idle")
    assert levels.to_level(0) == 0
    assert 0 < levels.to_level(0.05) <= 1


def test_ring_is_round_when_silent():
    from friday.ui.orb import ring_points

    pts = ring_points(100, 100, 50, level=0.0, t=1.0, n=60)
    radii = [math.hypot(pts[i] - 100, pts[i + 1] - 100) for i in range(0, len(pts), 2)]
    assert max(radii) - min(radii) < 1e-6
    loud = ring_points(100, 100, 50, level=1.0, t=1.0, n=60)
    radii = [math.hypot(loud[i] - 100, loud[i + 1] - 100) for i in range(0, len(loud), 2)]
    assert max(radii) - min(radii) > 5


def test_auto_language_uses_multilingual_model(monkeypatch):
    from friday.voice import listen

    monkeypatch.setattr(language, "mode", lambda: "auto")
    t = listen.Transcriber(model="base.en")
    assert t.auto and t.model_name == "base"
    monkeypatch.setattr(language, "mode", lambda: "en")
    t = listen.Transcriber(model="base.en")
    assert not t.auto and t.model_name == "base.en"


def test_hindi_wake_word():
    from friday.voice.session import split_wake, strip_wake_anywhere

    assert split_wake("फ्राइडे, आज मौसम कैसा है?") == (True, "आज मौसम कैसा है")
    assert strip_wake_anywhere("How is the weather today on Friday?") == "How is the weather today"
    assert split_wake("move my meeting to friday") == (False, "")


def test_refers_back_to_the_sentence_before():
    from friday.voice.session import refers_back

    assert refers_back("search that news, why you still listening")
    assert refers_back("")
    assert refers_back("do it")
    assert not refers_back("what time is it")
    assert not refers_back("search for cheap flights to Goa")


def test_news_phrasing():
    import asyncio

    from friday.assistant.intent import understand

    for said, topic in (("can you share the tech news of today fast", "tech"), ("latest tech news of today", "tech"),
                        ("news about cricket", "cricket"), ("what's the news", "")):
        intent = asyncio.run(understand(said, use_llm=False))
        assert (intent.kind, intent.title) == ("news", topic), said
