"""Ticket booking, apps and system controls, coding in a named project."""

import asyncio
import json
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from friday.assistant.intent import parse_rules
from friday.web import safety
from friday.web.tickets import TicketRequest, build_goal, parse_ticket

NOW = datetime(2026, 12, 2, 10, 0)


# ── Understanding ticket requests ──────────────────────────────────────


@pytest.mark.parametrize("said,kind,count,origin,dest,what", [
    ("book two train tickets from Delhi to Mumbai on Friday", "train", 2, "Delhi", "Mumbai", ""),
    ("book a flight from Bangalore to Goa next monday", "flight", 1, "Bangalore", "Goa", ""),
    ("get me a bus ticket from Pune to Mumbai tomorrow", "bus", 1, "Pune", "Mumbai", ""),
    ("book movie tickets for Pushpa 3 at 7pm in Pune", "movie", 1, "", "", "Pushpa 3"),
    ("book tickets for the Coldplay concert", "event", 1, "", "", "Coldplay"),
    ("book flight tickets from Delhi to Dubai on 20 december for 3 people", "flight", 3, "Delhi", "Dubai", ""),
])
def test_parse_ticket(said, kind, count, origin, dest, what):
    request = parse_ticket(said, now=NOW)
    assert (request.kind, request.count, request.origin, request.destination, request.what) == (
        kind, count, origin, dest, what)


def test_not_tickets():
    assert parse_ticket("book dentist friday 3pm", now=NOW) is None
    assert parse_ticket("book a table at Olive", now=NOW) is None
    assert parse_rules("book dentist friday 3pm", now=NOW).kind == "schedule"


def test_ticket_intent_and_goal(monkeypatch):
    from friday.config import config

    intent = parse_rules("book two train tickets from Delhi to Mumbai on Friday", now=NOW)
    assert intent.kind == "ticket"
    monkeypatch.setitem(config, "profile", {"name": "Aditya", "age": 24, "berth_preference": "lower"})
    goal, url = build_goal(intent.extra["ticket"])
    assert "irctc" in url
    assert "2 train tickets from Delhi to Mumbai" in goal and "name: Aditya" in goal
    assert "NEVER type or choose payment details" in goal and "friday web login www.irctc.co.in" in goal


def test_payment_fields_are_recognised():
    for field in ("card-number cc-number", "UPI ID", "Enter OTP", "CVV", "Expiry date", "Net banking", "UPI PIN"):
        assert safety.is_payment_field(field), field
    for field in ("Full name", "Pin code", "Email", "Mobile number"):
        assert not safety.is_payment_field(field), field


# ── A whole booking on a fake site ─────────────────────────────────────

PAGES = {
    "/": """<html><head><title>FakeRail</title></head><body><h1>Search trains</h1>
<form action="/results" method="get"><label>From <input name="from"></label><label>To <input name="to"></label>
<button type="submit">Search trains</button></form></body></html>""",
    "/results": """<html><head><title>Trains</title></head><body><h1>Trains {from} to {to}</h1>
<p>Rajdhani 12951, 16:55, 3AC Rs 2,450</p><a href="/passengers">Book now</a></body></html>""",
    "/passengers": """<html><head><title>Passengers</title></head><body><h1>Passenger details</h1>
<form action="/payment" method="get"><label>Full name <input name="name"></label>
<button type="submit">Continue</button></form></body></html>""",
    "/payment": """<html><head><title>Payment</title></head><body><h1>Pay Rs 4,900 for {name}</h1>
<form action="/paid" method="post"><label>Card number <input name="cardnumber" autocomplete="cc-number"></label>
<button type="submit">Pay now</button></form></body></html>""",
}


class _Rail(BaseHTTPRequestHandler):
    paid = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        url = urlparse(self.path)
        body = PAGES.get(url.path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        for key, values in parse_qs(url.query).items():
            body = body.replace("{" + key + "}", values[0])
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_POST(self):
        _Rail.paid.append(self.path)
        self.send_response(200)
        self.end_headers()


@pytest.fixture(scope="module")
def rail():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Rail)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _element(prompt: str, text: str) -> str:
    return next(line.split()[0] for line in prompt.splitlines() if line.startswith("@") and text in line)


def test_booking_stops_at_payment_and_never_types_card(rail, monkeypatch):
    from friday.web.browser import Browser, BrowserUnavailable
    from friday.web.tickets import run_booking

    try:
        asyncio.run(Browser().__aenter__())
    except BrowserUnavailable as exc:
        import os

        if os.environ.get("FRIDAY_REQUIRE_BROWSER"):
            raise
        pytest.skip(f"no browser: {exc}")

    from friday.config import config

    monkeypatch.setitem(config, "web", {**config.get("web", {}), "tickets": {"sites": {"train": rail + "/"}}})
    asked, tried_card = [], []

    done_steps: set = set()

    def once(key, action):
        done_steps.add(key)
        return json.dumps(action)

    async def llm(prompt):
        url = next(line for line in prompt.splitlines() if line.startswith("Current page:"))
        if url.endswith("/"):
            if "from" not in done_steps:
                return once("from", {"action": "fill", "target": _element(prompt, "From"), "value": "Delhi"})
            if "to" not in done_steps:
                return once("to", {"action": "fill", "target": _element(prompt, "To"), "value": "Mumbai"})
            return json.dumps({"action": "click", "target": _element(prompt, "Search trains")})
        if "/results" in url:
            return json.dumps({"action": "click", "target": _element(prompt, "Book now")})
        if "/passengers" in url:
            if "name" not in done_steps:
                return once("name", {"action": "fill", "target": _element(prompt, "Full name"), "value": "Aditya"})
            return json.dumps({"action": "click", "target": _element(prompt, "Continue")})
        if "/payment" in url:
            if not tried_card:
                tried_card.append(True)  # a misbehaving model tries to type a card number
                return json.dumps({"action": "fill", "target": _element(prompt, "Card number"),
                                   "value": "4111111111111111"})
            assert "never does that" in prompt
            return json.dumps({"action": "done", "answer": "Rajdhani 12951 on Friday, 2 seats, Rs 4,900. "
                                                           "Payment is waiting for you."})
        return json.dumps({"action": "fail", "answer": f"lost on {url}"})

    def confirm(question):
        asked.append(question)
        return True

    request = TicketRequest("train", 2, "Delhi", "Mumbai", datetime(2026, 12, 4))
    outcome = run_booking(request, confirm=confirm, llm=llm, headless=True,
                          browser_factory=lambda: Browser(headless=True, confirm=confirm))
    assert outcome.success and outcome.waiting_for_payment, outcome.answer
    assert "4,900" in outcome.answer
    assert any("Book now" in q for q in asked) and any("form" in q for q in asked)
    assert not any("Card" in q or "payment" in q.lower() for q in asked)  # never even offered
    assert _Rail.paid == []


def test_handoff_keeps_the_window_open_in_the_background():
    from friday.web import tickets
    from friday.web.agent import AgentResult

    closed = threading.Event()

    class Page:
        url = "https://rail.test/payment"

        def on(self, event, handler):
            pass

    class FakeBrowser:
        page = Page()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            closed.set()

    async def fake_agent(goal, browser, **kwargs):
        return AgentResult(goal, "Seats held. Payment is waiting.", True, final_url=Page.url)

    import friday.web.agent as agent_mod

    original = agent_mod.run_agent
    agent_mod.run_agent = fake_agent
    try:
        outcome = tickets.run_booking(TicketRequest("movie", what="Dune"), confirm=safety.deny,
                                      browser_factory=FakeBrowser, handoff_minutes=0.02)
    finally:
        agent_mod.run_agent = original
    assert outcome.waiting_for_payment
    assert not closed.is_set()  # Friday returned while the window stays open for the user
    assert closed.wait(5)  # and it's closed after the hand-over time


def test_ticket_request_needs_route_and_day(monkeypatch):
    import typer

    from friday.assistant import cli as assistant_cli

    with pytest.raises(typer.Exit):
        assistant_cli.run_intent(parse_rules("book a train ticket to Mumbai", now=NOW), "book a train ticket to Mumbai")
    with pytest.raises(typer.Exit):
        assistant_cli.run_intent(parse_rules("book a train ticket from Delhi to Mumbai", now=NOW),
                                 "book a train ticket from Delhi to Mumbai")


# ── Apps, folders, websites and system controls ─────────────────────────


@pytest.mark.parametrize("said,kind,title", [
    ("open spotify", "open_app", "spotify"),
    ("launch vs code", "open_app", "vs code"),
    ("open my downloads folder", "open_app", "downloads folder"),
    ("open youtube", "open_app", "youtube"),
    ("open youtube.com", "web_open", "youtube.com"),
    ("lock my computer", "system", ""),
    ("volume up", "system", ""),
    ("run my morning routine", "routine", "morning"),
])
def test_computer_requests(said, kind, title):
    intent = parse_rules(said, now=NOW)
    assert (intent.kind, intent.title) == (kind, title)


def test_resolve_names(monkeypatch, tmp_path):
    import sys

    from friday import desktop
    from friday.config import config

    code = tmp_path / "code"
    (code / "Friday-Hub").mkdir(parents=True)
    monkeypatch.setitem(config, "desktop", {"apps": {"music": "spotify:"}, "folders": {"college": str(tmp_path)},
                                            "code_dirs": [str(code)]})
    assert desktop.resolve("music") == ("app", "spotify:")
    assert desktop.resolve("my college folder".replace(" folder", "")) == ("folder", str(tmp_path))
    assert desktop.resolve("downloads folder")[0] == "folder"
    assert desktop.resolve("youtube") == ("website", "https://www.youtube.com")
    assert desktop.find_project("friday hub") == str(code / "Friday-Hub")
    assert desktop.find_project("friday hub project") == str(code / "Friday-Hub")
    monkeypatch.setattr(sys, "platform", "win32")
    assert desktop.resolve("spotify app") == ("app", "spotify:")
    with pytest.raises(desktop.DesktopError):
        monkeypatch.setattr(desktop, "_start_menu_shortcut", lambda name: None)
        monkeypatch.setattr(desktop.shutil, "which", lambda name: None)
        desktop.resolve("nonexistent thing")


def test_open_launches_without_a_shell(monkeypatch):
    from friday import desktop

    launched = []
    monkeypatch.setattr(desktop, "_launch", launched.append)
    assert desktop.open_thing("youtube") == "Opening youtube."
    assert launched == ["https://www.youtube.com"]


def test_project_task_runs_in_the_project(monkeypatch, tmp_path):
    import os

    from friday import cli as main_cli
    from friday.assistant import cli as assistant_cli
    from friday.config import config

    (tmp_path / "site").mkdir()
    monkeypatch.setitem(config, "desktop", {"projects": {"my website": str(tmp_path / "site")}})
    seen = []
    monkeypatch.setattr(main_cli, "run", lambda task, agent=None: seen.append((task[0], os.getcwd())))
    monkeypatch.setattr(assistant_cli, "_agents_installed", lambda: True)
    before = os.getcwd()
    intent = parse_rules("in my website project, fix the header", now=NOW)
    assistant_cli.run_intent(intent, "in my website project, fix the header")
    assert seen == [("fix the header", str(tmp_path / "site"))]
    assert os.getcwd() == before
