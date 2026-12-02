"""
Ticket booking: trains, flights, buses, movies and events.

"Book two train tickets from Delhi to Mumbai on Friday" becomes a goal for
the browsing agent on the right site (configurable under ``web.tickets``).
Friday works in a visible browser window, searches, picks the best match,
fills in passenger details from ``profile`` in friday.yaml, and goes as far
as the payment page. There it stops and hands the window to you:

* it never types card, UPI, bank, PIN or OTP details (the browser refuses);
* every "book", "confirm", "continue to pay" or form submission needs your
  explicit yes first (spoken in hands-free mode);
* nothing about your payment is stored.
"""

import asyncio
import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime

log = logging.getLogger(__name__)

TICKET_KINDS = ("train", "flight", "bus", "movie", "event")

DEFAULT_SITES = {
    "train": "https://www.irctc.co.in/nget/train-search",
    "flight": "https://www.google.com/travel/flights",
    "bus": "https://www.redbus.in",
    "movie": "https://in.bookmyshow.com",
    "event": "https://in.bookmyshow.com/explore/events",
}

_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "couple of": 2, "pair of": 2}
_KIND_WORDS = {
    "train": "train", "rail": "train", "railway": "train",
    "flight": "flight", "plane": "flight", "air": "flight", "airline": "flight",
    "bus": "bus", "coach": "bus",
    "movie": "movie", "film": "movie", "cinema": "movie",
    "concert": "event", "show": "event", "event": "event", "match": "event", "game": "event", "play": "event",
    "comedy": "event", "gig": "event", "festival": "event",
}
_COUNT = r"(?:(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|couple of|pair of)\s+)?"
_KIND = "|".join(sorted(_KIND_WORDS, key=len, reverse=True))
_TICKET_RE = re.compile(
    rf"^(?:please\s+)?(?:book|buy|get|find|reserve|purchase)\s+(?:me\s+|us\s+)?{_COUNT}"
    rf"(?:(?P<kind1>{_KIND})\s+)?(?:tickets?|seats?|reservations?)\b(?P<rest>.*)$", re.I)
_TRAVEL_RE = re.compile(
    rf"^(?:please\s+)?(?:book|get|find|reserve)\s+(?:me\s+|us\s+)?{_COUNT}(?P<kind2>train|flight|bus)\b(?P<rest>.*)$",
    re.I)
_ROUTE_RE = re.compile(r"\bfrom\s+(?P<origin>[A-Za-z][\w .'-]*?)\s+to\s+(?P<dest>[A-Za-z][\w .'-]*?)"
                       r"(?=\s+(?:on|at|for|this|next|tomorrow|today|tonight|in|by)\b|[,.]|$)", re.I)
_FOR_PEOPLE_RE = re.compile(r"\bfor\s+(\d+|two|three|four|five|six)\s+(?:people|persons|adults|passengers|of us)\b",
                            re.I)


@dataclass
class TicketRequest:
    kind: str
    count: int = 1
    origin: str = ""
    destination: str = ""
    when: datetime | None = None
    what: str = ""  # movie / event name
    city: str = ""
    notes: str = ""
    extra: dict = field(default_factory=dict)

    def describe(self) -> str:
        noun = "ticket" if self.count == 1 else "tickets"
        parts = [f"{self.count} {self.kind} {noun}"]
        if self.what:
            parts.append(f"for {self.what}")
        if self.origin and self.destination:
            parts.append(f"from {self.origin} to {self.destination}")
        if self.city:
            parts.append(f"in {self.city}")
        if self.when:
            parts.append(f"on {self.when:%A %d %B}" + (f" around {self.when:%H:%M}" if self.extra.get("timed") else ""))
        return " ".join(parts)


def _count(word: str | None) -> int:
    if not word:
        return 1
    word = word.lower()
    return int(word) if word.isdigit() else _NUMBERS.get(word, 1)


def parse_ticket(text: str, now: datetime | None = None) -> TicketRequest | None:
    """Understand a ticket request, or None when it isn't one."""
    from friday.assistant.intent import extract_datetime

    raw = " ".join(text.split()).strip(" .!?")
    m = _TICKET_RE.match(raw) or _TRAVEL_RE.match(raw)
    if not m:
        return None
    count = _count(m.group(1))
    rest = m.group("rest")
    kind_word = (m.groupdict().get("kind1") or m.groupdict().get("kind2") or "").lower()
    kind = _KIND_WORDS.get(kind_word, "")
    people = _FOR_PEOPLE_RE.search(rest)
    if people:
        count = _count(people.group(1))
        rest = rest[: people.start()] + rest[people.end():]
    origin = dest = ""
    route = _ROUTE_RE.search(rest)
    if route:
        origin, dest = route.group("origin").strip(), route.group("dest").strip()
        rest = rest[: route.start()] + " " + rest[route.end():]
    timed = bool(re.search(r"\d\s*(?:am|pm)|\d:\d\d|noon|tonight|evening|morning|afternoon", rest, re.I))
    when, rest = extract_datetime(rest, now=now)
    city = ""
    in_city = re.search(r"\b(?:in|at)\s+([A-Z][\w'-]*(?:\s+[A-Z][\w'-]*)*)\s*$", rest)
    if in_city:
        city, rest = in_city.group(1), rest[: in_city.start()]
    what = re.sub(r"^\s*(?:for|to|of)\s+(?:the\s+)?", "", rest).strip(" ,.")
    what = re.sub(r"\s+(?:movie|film|show|concert|event|match)$", "", what, flags=re.I).strip()
    if not kind:
        lowered = raw.lower()
        kind = next((k for w, k in _KIND_WORDS.items() if re.search(rf"\b{w}\b", lowered)), "")
        if not kind:
            kind = "train" if origin else "event"
    if kind in ("train", "flight", "bus"):
        what = ""
    elif kind == "event" and re.search(r"\b(movie|film|cinema)\b", raw, re.I):
        kind = "movie"
    return TicketRequest(kind=kind, count=count, origin=origin, destination=dest, when=when, what=what,
                         city=city, extra={"timed": timed})


# ── Building the agent's goal ───────────────────────────────────────────


def _settings() -> dict:
    from friday.config import config

    return ((config.get("web", {}) or {}).get("tickets", {}) or {})


def site_for(kind: str) -> str:
    sites = {**DEFAULT_SITES, **(_settings().get("sites") or {})}
    return str(sites.get(kind) or DEFAULT_SITES["event"])


def _profile_text() -> str:
    from friday.config import config

    profile = config.get("profile", {}) or {}
    keep = ("name", "age", "gender", "phone", "email", "city", "berth_preference", "seat_preference", "meal_preference")
    details = [f"{k.replace('_', ' ')}: {profile[k]}" for k in keep if profile.get(k)]
    for i, extra in enumerate(profile.get("travellers") or [], 2):
        if isinstance(extra, dict):
            details.append(f"traveller {i}: " + ", ".join(f"{k} {v}" for k, v in extra.items() if v))
    return "; ".join(details) or "(none saved: if the site needs passenger details, stop and say which ones)"


GOAL_TEMPLATE = """Book {what}.
Work on this site and its pages only. Steps: search with the details given, pick the option that best fits
(the user's time if given; otherwise a sensible choice balancing price and timing; for movies the nearest
cinema and the next show time), select {count} seat(s)/ticket(s), and fill in traveller/contact details from
this profile: {profile}. {preferences}
If the site asks you to sign in and you are not signed in, stop with action "fail" and say the user should
run: friday web login {host}
STOP as soon as you reach the payment step (card, UPI, net banking, wallet, or a "Pay" button): answer with
action "done" and give the chosen option, date/time, seats and total price, and say payment is waiting.
NEVER type or choose payment details, NEVER enter an OTP, and never click Pay.
If something the user asked for is not available, say so and give the closest alternatives instead of guessing."""


def build_goal(request: TicketRequest) -> tuple[str, str]:
    """(goal for the browsing agent, start URL)."""
    from urllib.parse import urlparse

    url = site_for(request.kind)
    prefs = str(_settings().get("preferences") or "").strip()
    goal = GOAL_TEMPLATE.format(
        what=request.describe(), count=request.count, profile=_profile_text(),
        preferences=f"User preferences: {prefs}." if prefs else "",
        host=urlparse(url).netloc or url,
    )
    return goal, url


# ── Running it with a hand-over at payment ─────────────────────────────


@dataclass
class TicketOutcome:
    answer: str
    success: bool
    final_url: str = ""
    waiting_for_payment: bool = False


def run_booking(request: TicketRequest, confirm, say=None, llm=None, max_steps: int | None = None,
                headless: bool = False, handoff_minutes: float | None = None,
                browser_factory=None) -> TicketOutcome:
    """Drive the booking in a visible browser; return once it reaches payment (or fails).

    When payment is waiting, the browser window stays open on a background
    thread for ``handoff_minutes`` (default 20) or until you close it, so you
    can pay yourself while Friday keeps listening.
    """
    from friday.web.agent import run_agent

    goal, url = build_goal(request)
    steps = max_steps or int(_settings().get("max_steps") or 35)
    wait_minutes = handoff_minutes if handoff_minutes is not None else float(_settings().get("handoff_minutes") or 20)
    done = threading.Event()
    outcome: dict = {}

    def factory():
        if browser_factory:
            return browser_factory()
        from friday.web.browser import Browser

        return Browser(headless=headless, profile=True, confirm=confirm)

    async def _drive():
        async with factory() as browser:
            try:
                result = await run_agent(goal, browser, start_url=url, llm=llm, max_steps=steps, say=say)
            except Exception as exc:
                outcome["result"] = TicketOutcome(f"The booking stopped: {exc}", False)
                done.set()
                return
            waiting = result.success and bool(re.search(r"\bpay(ment)?\b", result.answer, re.I))
            outcome["result"] = TicketOutcome(result.answer, result.success, result.final_url, waiting)
            done.set()
            if waiting and not headless and wait_minutes > 0:
                # Hand the window over: keep it open until the user closes it (or time runs out).
                closed = asyncio.Event()
                browser.page.on("close", lambda *_: closed.set())
                try:
                    await asyncio.wait_for(closed.wait(), timeout=wait_minutes * 60)
                except asyncio.TimeoutError:
                    log.info("Payment window left open for %s minutes; closing it", wait_minutes)

    errors: list[BaseException] = []

    def _thread():
        try:
            asyncio.run(_drive())
        except BaseException as exc:  # browser failed to start etc.
            errors.append(exc)
        finally:
            done.set()

    worker = threading.Thread(target=_thread, name="friday-tickets", daemon=True)
    worker.start()
    done.wait()
    if errors and "result" not in outcome:
        raise errors[0]
    if not outcome.get("result", TicketOutcome("", False)).waiting_for_payment:
        worker.join(timeout=30)
    return outcome.get("result") or TicketOutcome("I couldn't finish this booking.", False)
