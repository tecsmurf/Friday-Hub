"""Fixes from the 3 Dec bug list: captions, sleep/quit, dictation, Chrome profiles, songs, lessons."""

import pytest

from friday.assistant import actions
from friday.assistant.intent import parse_rules
from friday.brain import context as ctx
from friday.brain import lessons
from friday.voice import dictation
from friday.voice.session import Conversation, drop_tracebacks, is_quit, is_sleep, is_wake_up


class RecordingSpeaker:
    name = "test"

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


# ── captions never show Python internals ───────────────────────────────


def test_logging_errors_and_tracebacks_are_dropped():
    printed = "\n".join([
        "  Boss, ok",
        "--- Logging error ---",
        "Traceback (most recent call last):",
        '  File "x.py", line 1163, in emit',
        "    stream.write(msg + self.terminator)",
        "AttributeError: 'NoneType' object has no attribute 'write'",
        "Call stack:",
        '  File "a.py", line 1, in f',
        "Message: 'HTTP %s'",
        "Arguments: ('GET',",
        "URL('x'))",
        "  Friday says hi.",
        "Traceback (most recent call last):",
        '  File "b", line 2',
        "ValueError: bad",
        "2026-12-03 16:39:19,589 INFO friday.brain.smart: Answered",
        "  done",
    ])
    assert drop_tracebacks(printed) == "  Boss, ok\n  Friday says hi.\n  done"


# ── "don't listen", "wake up", "quit" ──────────────────────────────────


def test_sleep_wake_and_quit_phrases():
    for phrase in ("don't listen", "stop listening", "go to sleep", "please don't listen to me", "be quiet Friday"):
        assert is_sleep(phrase), phrase
    for phrase in ("quit", "quit Friday", "shut down", "exit", "turn yourself off"):
        assert is_quit(phrase), phrase
    assert is_wake_up("wake up") and is_wake_up("start listening")
    assert not is_sleep("don't listen to that song") and not is_quit("close the window")


def test_asleep_she_ignores_everything_but_wake_up():
    handled = []
    speaker = RecordingSpeaker()
    c = Conversation(speaker, always_on=True, handler=lambda text, say=None: handled.append(text) or "done")
    assert c.take("don't listen") is True and c.sleeping
    assert c.take("what's the time") is True and handled == []
    assert c.take("wake up") is True and not c.sleeping
    assert "back" in speaker.said[-1]
    assert c.take("quit Friday") is False


# ── dictation ──────────────────────────────────────────────────────────


def test_dictation_requests_are_recognised():
    i = parse_rules("a friday make a notepad file on desktop and then dictate what i am saying")
    assert (i.kind, i.action) == ("dictate", "notepad")
    i = parse_rules("Okay, now start writing that my name is Aditya Khabia")
    assert (i.kind, i.title) == ("dictate", "my name is Aditya Khabia")
    assert parse_rules("write what i say").kind == "dictate"


def test_spoken_punctuation_and_stop():
    assert dictation.spoken_to_text("hello comma how are you question mark new line bye full stop") == \
        "hello, how are you?\nbye."
    assert dictation.join_phrase("x", "next") == " next" and dictation.join_phrase("\n", "a") == "a"
    for phrase in ("stop dictation", "Stop.", "Friday stop", "that's it", "done"):
        assert dictation.is_stop(phrase), phrase
    assert not dictation.is_stop("stop the car at the corner")


def test_session_types_and_measures(monkeypatch):
    typed = []
    monkeypatch.setattr(dictation, "type_text", typed.append)
    monkeypatch.setattr(dictation, "focus", lambda hwnd: True)
    s = dictation.Session(dictation.Request(notepad=False, initial="Dear team"))
    monkeypatch.setattr(dictation, "_user32", type("U", (), {"GetForegroundWindow": staticmethod(lambda: 0)}),
                        raising=False)
    s.start()
    s.write("thanks for coming full stop", heard_at=0.0)
    assert typed == ["Dear team", " thanks for coming."]
    assert "5 words" in s.finish()


# ── Chrome profiles ────────────────────────────────────────────────────


def test_chrome_profile_requests():
    assert parse_rules("Open Valorant Profile on Chrome").title == "Valorant"
    assert parse_rules("Now select Valorant Profile Friday").kind == "chrome_profile"
    assert parse_rules("open chrome with my work profile").title == "work"
    assert parse_rules("open chrome").kind == "open_app"


def test_profile_matching():
    profiles = {"Default": "ADITYA", "Profile 2": "WORK Aditya", "Profile 3": "Valorant", "Profile 4": "Black"}
    assert actions.match_profile("Valorant", profiles) == "Profile 3"
    assert actions.match_profile("my work profile", profiles) == "Profile 2"
    assert actions.match_profile("valorent", profiles) == "Profile 3"
    assert actions.match_profile("gaming", profiles) is None


# ── songs ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("said,song,service", [
    ("ok now search youtube on chrome and then play hua mai song bye", "hua mai", "youtube"),
    ("play kesariya on spotify web", "kesariya", "spotify"),
    ("can you play kesariya song", "kesariya", "youtube"),
])
def test_play_anywhere_in_the_sentence(said, song, service):
    i = parse_rules(said)
    assert (i.kind, i.title, i.action) == ("play", song, service)


def test_media_keys_still_win():
    assert parse_rules("play the next song").kind == "media"
    assert parse_rules("pause the music").kind == "media"


def test_spotify_plays_the_exact_track(monkeypatch):
    from friday.assistant import extras

    monkeypatch.setattr(actions, "spotify_track", lambda q: ("133L8gUatgtOGZUn5PH20C", "Hua Main"))
    monkeypatch.setattr(extras, "spotify_app", lambda: False)
    target, said = extras.play("hua main", "spotify")
    assert target == "https://open.spotify.com/track/133L8gUatgtOGZUn5PH20C" and "Hua Main" in said


# ── learning from mistakes ─────────────────────────────────────────────


def test_failures_and_corrections_become_lessons(monkeypatch):
    monkeypatch.setattr(ctx, "embed", lambda text: None)
    lessons._reset_for_tests()
    kept = lessons.observe("open valorant profile on chrome", "Sorry, I couldn't find an app called Valorant.")
    assert kept and "failed" in kept[0]
    kept = lessons.observe("no, I meant the Chrome profile called Valorant", "Opening Chrome.")
    assert any("corrected me" in k for k in kept)
    assert lessons.lessons_for("open valorant profile on chrome")
    assert "Lessons from your own past mistakes" in ctx.build("open valorant profile on chrome")


def test_session_summary_is_kept(monkeypatch):
    monkeypatch.setattr(ctx, "embed", lambda text: None)
    lessons._reset_for_tests()
    lessons.observe("play hua main", "Playing Hua Main on YouTube.")
    lessons.observe("open notepad", "Opening Notepad.")
    summary = lessons.summarise_session(llm=lambda prompt: "The boss played a song and opened Notepad.")
    assert "Notepad" in summary
    assert any("played a song" in m.text for m in ctx.all_memories("session"))
    assert lessons.summarise_session(llm=lambda p: "x") == ""  # nothing new since


# ── only the boss's voice ──────────────────────────────────────────────


def test_voice_lock_requests():
    assert (parse_rules("Friday learn my voice").kind, parse_rules("only follow my commands").action) == \
        ("voice_lock", "enrol")
    assert parse_rules("listen to everyone").action == "open"


def test_fbank_shape():
    import numpy as np

    from friday.voice import speaker_id

    feats = speaker_id.fbank(np.random.default_rng(0).normal(0, 0.1, 16000).astype("float32"))
    assert feats.shape == (98, 80) and abs(float(feats.mean())) < 1e-3


def test_enrol_then_other_voices_are_ignored(monkeypatch, tmp_path):
    import numpy as np

    from friday.voice import speaker_id

    monkeypatch.setattr(speaker_id, "VOICE_DIR", tmp_path)
    monkeypatch.setattr(speaker_id, "OWNER_PATH", tmp_path / "owner.npy")
    monkeypatch.setattr(speaker_id, "SETTINGS_PATH", tmp_path / "speaker.json")
    boss, other = np.eye(512, dtype="float32")[0], np.eye(512, dtype="float32")[1]
    monkeypatch.setattr(speaker_id, "embed", lambda audio: boss if audio[0] > 0 else other)
    boss_audio, other_audio = np.ones(16000, "float32"), -np.ones(16000, "float32")
    assert speaker_id.is_owner(other_audio)[0]  # nobody enrolled yet: everyone counts
    result = speaker_id.enrol([boss_audio] * 5)
    assert result["phrases"] == 5 and 0.35 <= result["threshold"] <= 0.55
    assert speaker_id.is_owner(boss_audio)[0] and not speaker_id.is_owner(other_audio)[0]
    assert speaker_id.is_owner(-np.ones(4000, "float32"))[0]  # too short to judge: let it through
    speaker_id.set_enabled(False)
    assert speaker_id.is_owner(other_audio)[0]


def test_song_requests_are_heard_again_with_song_hints():
    from friday.voice.cli import _song_request

    class T:
        def transcribe_song(self, audio):
            return "Friday, play Darkhast on Spotify."

    assert _song_request(T(), [0.0], "play the cast on Spotify", "friday") == "play Darkhast on Spotify"
    assert _song_request(T(), [0.0], "what's the time", "friday") == "what's the time"
    assert actions.parse_play("play Darkhast on Spatifi") == ("Darkhast", "spotify")


def test_played_songs_become_hints(monkeypatch, tmp_path):
    monkeypatch.setattr(actions, "SONGS_PATH", tmp_path / "songs.json")
    actions.remember_song("Tera Ban Jaunga (From Kabir Singh)")
    assert actions.song_prompt().startswith("Friday, play Tera Ban Jaunga, Darkhast")


# ── Self-test findings, 3 Dec evening ──────────────────────────────────

def test_battery_questions_go_to_pc_status():
    from friday.assistant.intent import parse_rules

    for text in ("what's my battery", "what is the battery level", "is my laptop charging", "am i plugged in"):
        intent = parse_rules(text)
        assert intent and intent.kind == "pc_status", text


def test_search_a_site_opens_its_results(monkeypatch):
    from friday.assistant import actions
    from friday.assistant.intent import parse_rules

    assert actions.parse_web_search("search google for best pizza in jaipur") == ("google", "best pizza in jaipur")
    assert actions.parse_web_search("look up iphone 16 on amazon") == ("amazon", "iphone 16")
    assert actions.parse_web_search("google weather tomorrow") is None  # spoken answer, not a page
    assert actions.parse_web_search("search the repo for todo") is None
    intent = parse_rules("search youtube for lofi beats")
    assert intent.kind == "open_search" and intent.action == "youtube" and intent.title == "lofi beats"
    assert parse_rules("play darkhast on spotify").kind == "play"
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url))
    assert actions.web_search("google", "best pizza") == "Searching Google for best pizza."
    assert opened == ["https://www.google.com/search?q=best+pizza"]


def test_translate_is_a_plain_question():
    from friday.assistant.intent import is_plain_question

    assert is_plain_question("translate good morning to hindi")
    assert is_plain_question("how do you say thank you in hindi")
