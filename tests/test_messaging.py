"""WhatsApp / email by voice through the browser, and clipboard helpers."""

import pytest

from friday.assistant import messaging
from friday.assistant.intent import parse_rules
from friday.web import safety


@pytest.mark.parametrize("said,app,to,body,check", [
    ("send a whatsapp to Mom saying I'll be late", "whatsapp", "Mom", "I'll be late", False),
    ("text Ravi that the meeting moved to 5", "whatsapp", "Ravi", "the meeting moved to 5", False),
    ("email Priya saying thanks for the notes", "email", "Priya", "thanks for the notes", False),
    ("tell Mom on whatsapp that I reached", "whatsapp", "Mom", "I reached", False),
    ("check my email", "email", "", "", True),
    ("any new whatsapp messages", "whatsapp", "", "", True),
])
def test_parse_message(said, app, to, body, check):
    request = parse_rules(said).extra["message"]
    assert (request.app, request.to, request.body, request.check) == (app, to, body, check)


def test_goals_point_at_the_right_site_and_never_guess():
    goal, url = messaging.build_goal(messaging.MessageRequest("whatsapp", "Mom", "hi"))
    assert url.startswith("https://web.whatsapp.com") and "instead of guessing" in goal and "'hi'" in goal
    goal, url = messaging.build_goal(messaging.MessageRequest("email", check=True))
    assert "mail.google.com" in url and "Do not open links, reply, archive, delete" in goal


@pytest.fixture
def fake_task(monkeypatch):
    from friday.web import cli as web

    runs = []
    monkeypatch.setattr(web, "do_task", lambda goal, url=None, show=False, confirm=None, **k: runs.append(
        (goal, url, show, confirm)))
    return runs


def test_sending_asks_first_and_declining_sends_nothing(fake_task):
    from friday.assistant import cli as assistant_cli

    asked = []
    previous = safety.set_confirmer(lambda q: asked.append(q) or False)
    try:
        assistant_cli.run_intent(parse_rules("send a whatsapp to Mom saying I'll be late"), "")
    finally:
        safety.set_confirmer(previous)
    assert asked == ["send Mom this WhatsApp: “I'll be late”"]
    assert fake_task == []


def test_approved_send_only_covers_the_send_button(fake_task):
    from friday.assistant import cli as assistant_cli

    asked = []
    previous = safety.set_confirmer(lambda q: asked.append(q) or True)
    try:
        assistant_cli.run_intent(parse_rules("send a whatsapp to Mom saying hi"), "")
        confirm = fake_task[0][3]
        asked.clear()
        assert confirm("click “Send” on https://web.whatsapp.com/") is True and asked == []
        assert confirm("click “Delete chat” on https://web.whatsapp.com/") is True and len(asked) == 1
    finally:
        safety.set_confirmer(previous)
    assert fake_task[0][2] is True  # visible window


def test_checking_needs_no_question(fake_task):
    from friday.assistant import cli as assistant_cli

    assistant_cli.run_intent(parse_rules("check my email"), "")
    assert fake_task and fake_task[0][2] is False


@pytest.mark.parametrize("said,verb,lang", [
    ("summarize my clipboard", "summarize", ""), ("translate my clipboard to Hindi", "translate", "Hindi"),
    ("fix the text in my clipboard", "fix", ""), ("reply to my clipboard", "reply to", ""),
])
def test_clipboard_requests(said, verb, lang):
    intent = parse_rules(said)
    assert (intent.kind, intent.action, intent.title) == ("clipboard", verb, lang)


def test_clipboard_prompt():
    assert messaging.clipboard_prompt("translate", "Hindi", "hello").startswith("Translate this into Hindi")


def test_clipboard_handler(monkeypatch):
    from friday.assistant import cli as assistant_cli
    from friday.models import router

    copied = []
    monkeypatch.setattr(messaging, "read_clipboard", lambda: "teh cat sat")
    monkeypatch.setattr(messaging, "write_clipboard", lambda text: copied.append(text) or True)

    async def chat(**kwargs):
        assert "teh cat sat" in kwargs["messages"][0]["content"]
        return {"content": "The cat sat."}

    monkeypatch.setattr(router, "chat", chat)
    assistant_cli.do_clipboard("fix")
    assert copied == ["The cat sat."]
