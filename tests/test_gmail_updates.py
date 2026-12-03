"""Read-only Gmail updates with a fake Gmail API."""

import json
from datetime import datetime

import httpx

from friday.assistant import gmail
from friday.assistant.intent import _more_commands

ME = "aditya@example.com"
NOW = datetime.now()


def _msg(mid, tid, sender, subject, snippet, to=ME, labels=("INBOX", "UNREAD")):
    return {"id": mid, "threadId": tid, "labelIds": list(labels), "snippet": snippet,
            "internalDate": str(int(NOW.timestamp() * 1000)),
            "payload": {"headers": [{"name": "From", "value": sender}, {"name": "To", "value": to},
                                    {"name": "Subject", "value": subject},
                                    {"name": "Date", "value": NOW.strftime("%a, %d %b %Y %H:%M:%S +0530")}]}}


MSGS = {
    "m1": _msg("m1", "t1", "Priya <priya@work.com>", "Budget review", "Could you send the numbers by Friday?"),
    "m2": _msg("m2", "t2", "Bank <no-reply@bank.com>", "Statement ready", "Your statement is ready"),
    "m3": _msg("m3", "t3", "Me <aditya@example.com>", "Re: Trip", "Sounds good", to="rahul@x.com", labels=("SENT",)),
    "m4": _msg("m4", "t4", "Rahul <rahul@x.com>", "Dinner", "Are you free on Saturday?"),
}
THREADS = {"t1": ["m1"], "t2": ["m2"], "t3": ["m4", "m3"], "t4": ["m4"]}


def handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path.split("/users/me/")[1]
    if path == "profile":
        return httpx.Response(200, json={"emailAddress": ME})
    if path == "messages":
        return httpx.Response(200, json={"messages": [{"id": i} for i in ("m1", "m2", "m4")]})
    if path.startswith("messages/"):
        return httpx.Response(200, json=MSGS[path.split("/")[1]])
    if path == "threads":
        return httpx.Response(200, json={"threads": [{"id": t} for t in THREADS]})
    if path.startswith("threads/"):
        tid = path.split("/")[1]
        return httpx.Response(200, json={"id": tid, "messages": [MSGS[m] for m in THREADS[tid]]})
    return httpx.Response(404, json={})


def _gmail():
    return gmail.Gmail(token_provider=lambda: "x", transport=httpx.MockTransport(handler))


def test_follow_ups_skip_noreply_and_threads_you_answered():
    lines, today, owed = gmail.daily_updates(_gmail(), use_ai=False)
    assert {m.subject for m in today} == {"Budget review", "Statement ready", "Dinner"}
    # t3 ends with your reply, t2 is a no-reply sender: only Priya and Rahul (t4) are owed.
    assert sorted(m.who for m in owed) == ["Priya", "Rahul"]
    text = " ".join(lines)
    assert "Reply to Priya about Budget review" in text
    assert "3 new emails today" in text
    json.dumps(lines)


def test_updates_intent():
    for said in ("what are the updates of today", "hello friday what are the updates of today".replace("friday ", ""),
                 "give me today's updates", "any follow ups", "what did i miss today"):
        intent = _more_commands(said, None)
        assert intent and intent.kind == "updates", said
