"""
Gmail, read-only: "Hello Friday, what are the updates of today?"

Friday reads (never sends, archives or deletes) your Gmail through Google's
API with the ``gmail.readonly`` permission, then tells you:

* what's new today, most important first (promotions and social are skipped)
* the follow-ups you owe: recent threads where someone wrote to you, asked
  something or is waiting, and you haven't replied
* your day: appointments, reminders and todos

Setup (once, about 5 minutes; the same Google Cloud project as Calendar works):

1. In Google Cloud Console enable the **Gmail API** for your project.
2. Add the scope ``.../auth/gmail.readonly`` on the OAuth consent screen
   (your own account as a test user is enough).
3. Run ``friday gmail connect`` (it reuses Calendar's client file if you
   connected Calendar, or pass ``--credentials client_secret.json``).

The token is stored only on this PC in ``data/google/gmail_token.json``.
"""

import asyncio
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

import httpx

from friday.assistant.google_calendar import CREDENTIALS_PATH, GOOGLE_DIR, _write_private

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
API = "https://gmail.googleapis.com/gmail/v1/users/me"
TOKEN_PATH = GOOGLE_DIR / "gmail_token.json"
_SKIP_QUERY = "-category:promotions -category:social -category:forums"
_ASKING_RE = re.compile(r"\?|\b(please|could you|can you|would you|let me know|lmk|reply|respond|confirm|"
                        r"waiting|follow(?:ing)? up|reminder|deadline|asap|urgent|by (?:today|tomorrow|eod|monday|"
                        r"tuesday|wednesday|thursday|friday)|kindly|need your|your (?:approval|input|feedback))\b", re.I)
_NOREPLY_RE = re.compile(r"no-?reply|do-?not-?reply|notifications?@|mailer-daemon|newsletter|updates?@|alerts?@|"
                         r"info@|news@|marketing@|support@", re.I)


class GmailError(RuntimeError):
    pass


@dataclass
class Mail:
    id: str
    thread_id: str
    sender: str
    sender_email: str
    subject: str
    snippet: str
    date: datetime | None
    unread: bool = False
    important: bool = False
    labels: list[str] = field(default_factory=list)

    @property
    def who(self) -> str:
        return self.sender or self.sender_email.split("@")[0]


# ── sign-in ────────────────────────────────────────────────────────────


def is_connected() -> bool:
    return TOKEN_PATH.exists()


def connect(credentials_file: Path | None = None, open_browser: bool = True) -> str:
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise GmailError('Google sign-in isn\'t installed. Run: pip install -e ".[google]"') from exc
    if credentials_file:
        credentials_file = Path(credentials_file).expanduser()
        if not credentials_file.exists():
            raise GmailError(f"Credentials file not found: {credentials_file}")
        data = json.loads(credentials_file.read_text(encoding="utf-8"))
        if "installed" not in data:
            raise GmailError('That is not a "Desktop app" OAuth client file.')
        GOOGLE_DIR.mkdir(parents=True, exist_ok=True)
        if credentials_file.resolve() != CREDENTIALS_PATH.resolve():
            shutil.copyfile(credentials_file, CREDENTIALS_PATH)
            os.chmod(CREDENTIALS_PATH, 0o600)
    if not CREDENTIALS_PATH.exists():
        raise GmailError("No Google client file yet. Run: friday gmail connect --credentials <client_secret.json> "
                         "(see `friday gmail --help`).")
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=open_browser,
                                  authorization_prompt_message="Approve Friday (read-only Gmail) in your browser: {url}")
    _write_private(TOKEN_PATH, creds.to_json())
    return getattr(creds, "account", "") or ""


def disconnect() -> bool:
    if TOKEN_PATH.exists():
        TOKEN_PATH.unlink()
        return True
    return False


def _token() -> str:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
    except ImportError as exc:
        raise GmailError('Google sign-in isn\'t installed. Run: pip install -e ".[google]"') from exc
    if not TOKEN_PATH.exists():
        raise GmailError("Gmail isn't connected yet. Run: friday gmail connect")
    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if not creds.valid:
        if not creds.refresh_token:
            raise GmailError("Gmail sign-in expired. Run: friday gmail connect")
        try:
            creds.refresh(Request())
        except Exception as exc:
            raise GmailError(f"Couldn't refresh the Gmail sign-in ({exc}). Run: friday gmail connect") from exc
        _write_private(TOKEN_PATH, creds.to_json())
    return creds.token


# ── reading ────────────────────────────────────────────────────────────


class Gmail:
    """A tiny read-only Gmail client. ``token_provider``/``transport`` are injectable for tests."""

    def __init__(self, token_provider=None, transport=None):
        self._token = token_provider or _token
        self._transport = transport
        self._me = ""

    async def _get(self, client: httpx.AsyncClient, path: str, **params) -> dict:
        resp = await client.get(f"{API}/{path}", params=params,
                                headers={"Authorization": f"Bearer {self._token()}"})
        if resp.status_code == 401:
            raise GmailError("Gmail sign-in expired. Run: friday gmail connect")
        if resp.status_code == 403:
            raise GmailError("Gmail refused (is the Gmail API enabled for your Google project?)")
        resp.raise_for_status()
        return resp.json()

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=20, transport=self._transport)

    async def me(self, client) -> str:
        if not self._me:
            self._me = (await self._get(client, "profile")).get("emailAddress", "").lower()
        return self._me

    @staticmethod
    def _parse(msg: dict) -> Mail:
        headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
        name, email = parseaddr(headers.get("from", ""))
        try:
            date = parsedate_to_datetime(headers["date"]).astimezone().replace(tzinfo=None)
        except Exception:
            date = (datetime.fromtimestamp(int(msg["internalDate"]) / 1000) if msg.get("internalDate") else None)
        labels = msg.get("labelIds", []) or []
        return Mail(id=msg["id"], thread_id=msg.get("threadId", ""), sender=name.strip('"'), sender_email=email.lower(),
                    subject=headers.get("subject", "(no subject)"), snippet=_unescape(msg.get("snippet", "")),
                    date=date, unread="UNREAD" in labels, important="IMPORTANT" in labels, labels=labels)

    async def _messages(self, client, query: str, limit: int) -> list[Mail]:
        listing = await self._get(client, "messages", q=query, maxResults=limit)
        ids = [m["id"] for m in listing.get("messages", [])]
        sem = asyncio.Semaphore(6)

        async def one(mid):
            async with sem:
                return await self._get(client, f"messages/{mid}", format="metadata",
                                       metadataHeaders=["From", "To", "Subject", "Date"])
        msgs = await asyncio.gather(*(one(i) for i in ids))
        return [self._parse(m) for m in msgs]

    async def today(self, limit: int = 25) -> list[Mail]:
        """Today's mail in the inbox (no promotions/social), important and unread first."""
        async with self._client() as client:
            mails = await self._messages(client, f"in:inbox newer_than:1d {_SKIP_QUERY}", limit)
        start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(hours=3)
        mails = [m for m in mails if not m.date or m.date >= start]
        mails.sort(key=lambda m: (m.important, m.unread, m.date or datetime.min), reverse=True)
        return mails

    async def follow_ups(self, days: int = 7, limit: int = 30) -> list[Mail]:
        """Threads where the last message is to you, from a person, and asks or waits for something."""
        async with self._client() as client:
            me = await self.me(client)
            listing = await self._get(client, "threads", q=f"in:inbox newer_than:{days}d {_SKIP_QUERY}",
                                      maxResults=limit)
            sem = asyncio.Semaphore(6)

            async def one(tid):
                async with sem:
                    return await self._get(client, f"threads/{tid}", format="metadata",
                                           metadataHeaders=["From", "To", "Cc", "Subject", "Date"])
            threads = await asyncio.gather(*(one(t["id"]) for t in listing.get("threads", [])))
        owed = []
        for thread in threads:
            msgs = thread.get("messages", [])
            if not msgs:
                continue
            last = self._parse(msgs[-1])
            if me and last.sender_email == me:
                continue  # you wrote last: the ball is in their court
            if _NOREPLY_RE.search(last.sender_email):
                continue
            to = {h["name"].lower(): h["value"] for h in msgs[-1].get("payload", {}).get("headers", [])}
            if me and me not in (to.get("to", "") + to.get("cc", "")).lower():
                continue  # a list or a bcc, not a person writing to you
            if _ASKING_RE.search(last.subject + " " + last.snippet) or last.important:
                owed.append(last)
        owed.sort(key=lambda m: m.date or datetime.min, reverse=True)
        return owed


def _unescape(text: str) -> str:
    import html

    return re.sub(r"\s+", " ", html.unescape(text)).strip()


# ── the spoken update ──────────────────────────────────────────────────


def _age(dt: datetime | None, now: datetime) -> str:
    if not dt:
        return ""
    days = (now.date() - dt.date()).days
    return "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago"


def plain_summary(today: list[Mail], owed: list[Mail], now: datetime | None = None) -> list[str]:
    """Spoken lines without an AI model."""
    now = now or datetime.now()
    lines = []
    if today:
        unread = sum(m.unread for m in today)
        lines.append(f"You have {len(today)} new email{'s' if len(today) != 1 else ''} today"
                     + (f", {unread} unread." if unread else "."))
        for m in today[:5]:
            lines.append(f"From {m.who}: {m.subject}.")
    else:
        lines.append("No new emails today.")
    if owed:
        lines.append(f"You owe {len(owed)} follow-up{'s' if len(owed) != 1 else ''}:")
        for m in owed[:5]:
            lines.append(f"Reply to {m.who} about {m.subject} ({_age(m.date, now)}).")
    else:
        lines.append("No follow-ups waiting on you.")
    return lines


async def ai_summary(today: list[Mail], owed: list[Mail]) -> str:
    """A short spoken briefing written by the local model from subjects and snippets."""
    from friday.models import router as model_router

    def fmt(m: Mail) -> str:
        flags = ",".join(f for f, on in (("unread", m.unread), ("important", m.important)) if on)
        return f"- {m.who} <{m.sender_email}> | {m.subject} | {m.snippet[:220]} | {flags}"

    prompt = ("You are Friday, a personal assistant, briefing the user out loud about their email. In at most 6 "
              "short spoken sentences, no lists or markdown: say how many new emails there are today and what the "
              "important ones are about (skip routine notifications), then the follow-ups they owe, naming who is "
              "waiting and what they need. Be specific and brief.\n\nTODAY'S EMAILS:\n"
              + ("\n".join(fmt(m) for m in today[:20]) or "(none)")
              + "\n\nTHREADS WAITING FOR THE USER'S REPLY:\n" + ("\n".join(fmt(m) for m in owed[:10]) or "(none)"))
    reply = await model_router.chat(messages=[{"role": "user", "content": prompt}], role="brain", max_tokens=400)
    return re.sub(r"<think>.*?</think>", "", reply.get("content", ""), flags=re.S).strip()


def daily_updates(gmail: Gmail | None = None, use_ai: bool = True) -> tuple[list[str], list[Mail], list[Mail]]:
    """(lines to say, today's mail, follow-ups)."""
    gmail = gmail or Gmail()

    async def fetch():
        return await asyncio.gather(gmail.today(), gmail.follow_ups())

    today, owed = asyncio.run(fetch())
    if use_ai and (today or owed):
        try:
            text = asyncio.run(ai_summary(today, owed))
            if text:
                return [text], today, owed
        except Exception as exc:
            log.info("No model for the email summary (%s); using the plain one", exc)
    return plain_summary(today, owed), today, owed
