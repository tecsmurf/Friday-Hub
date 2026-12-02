"""
Messages and email by voice, through the websites you already use.

"Send a WhatsApp to Mom saying I'll be late" opens WhatsApp Web (or Gmail
for email) in Friday's browser, finds the contact, types the message and
then asks you before pressing Send: the Send button always needs your yes.
"Check my email" / "any new WhatsApp messages" reads and sums up what's
unread without changing anything.

Sign in once with `friday web login web.whatsapp.com` / `friday web login mail.google.com`.
Also: clipboard helpers ("summarize my clipboard", "translate my clipboard to Hindi").
"""

import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

WHATSAPP = "https://web.whatsapp.com"
GMAIL = "https://mail.google.com/mail/u/0/#inbox"

_SEND_RE = re.compile(
    r"^(?:send|write)\s+(?:an?\s+)?(?P<app>whatsapp|whats app|message|text|email|mail|e-mail)(?:\s+message)?\s+to\s+"
    r"(?P<to>.+?)\s+(?:saying|that says|that|telling (?:him|her|them)|to say|:)\s+(?P<body>.+)$|"
    r"^(?P<app2>whatsapp|message|text|email|mail)\s+(?P<to2>.+?)\s+(?:saying|that|to say|:)\s+(?P<body2>.+)$|"
    r"^(?:tell)\s+(?P<to3>.+?)\s+on\s+(?P<app3>whatsapp|email)\s+(?:that\s+)?(?P<body3>.+)$", re.I)
_CHECK_RE = re.compile(
    r"^(?:check|read|show|summari[sz]e)\s+(?:me\s+)?(?:my\s+)?(?:new\s+|unread\s+|latest\s+)?"
    r"(?P<app>email|emails|mail|inbox|gmail|whatsapp|whatsapp messages|messages)$|"
    r"^(?:do i have|any|are there any)\s+(?:new\s+|unread\s+)?(?P<app2>emails?|mails?|whatsapp messages|whatsapps?|messages)"
    r"(?:\s+on whatsapp)?$", re.I)
_CLIP_RE = re.compile(
    r"^(?P<verb>summari[sz]e|read(?: out| aloud| me)?|translate|explain|fix|proofread|shorten|rewrite|reply to)\s+(?:the\s+|this\s+|my\s+)?"
    r"(?:text\s+(?:in|on)\s+(?:my\s+|the\s+)?)?clipboard(?:\s+(?:text|contents))?(?:\s+(?:in|into|to)\s+(?P<lang>[A-Za-z]+))?$",
    re.I)


@dataclass
class MessageRequest:
    app: str            # whatsapp | email
    to: str = ""
    body: str = ""
    check: bool = False


def _app(word: str) -> str:
    return "email" if re.match(r"e-?mails?|mails?|inbox|gmail", word, re.I) else "whatsapp"


def parse_message(text: str) -> MessageRequest | None:
    raw = " ".join(text.split()).strip()
    m = _SEND_RE.match(raw)
    if m:
        app = m.group("app") or m.group("app2") or m.group("app3")
        to = m.group("to") or m.group("to2") or m.group("to3")
        body = m.group("body") or m.group("body2") or m.group("body3")
        if re.match(r"(?:message|text)$", app, re.I):
            app = "whatsapp"
        return MessageRequest(_app(app), to.strip(" ,"), body.strip())
    m = _CHECK_RE.match(raw)
    if m:
        word = m.group("app") or m.group("app2")
        return MessageRequest("email" if re.search(r"mail|inbox", word, re.I) else "whatsapp", check=True)
    return None


def build_goal(request: MessageRequest) -> tuple[str, str]:
    """(goal for the browsing agent, start URL)."""
    if request.check:
        if request.app == "email":
            return ("Read the inbox. List the unread emails (sender and subject, newest first, at most 8) and sum "
                    "up anything that looks important or urgent in one sentence each. Do not open links, reply, "
                    "archive, delete or change anything. If not signed in, fail and say the user should run: "
                    "friday web login mail.google.com"), GMAIL
        return ("List the chats with unread messages (who, and the gist of the newest message) at most 8. "
                "Don't open or reply to anything beyond reading. If the page shows a QR code, fail and say the user "
                "should run: friday web login web.whatsapp.com"), WHATSAPP
    if request.app == "email":
        return (f"Write a new email to {request.to}. Click Compose, put the recipient (pick the matching contact "
                f"suggestion), a short fitting subject, and this message: {request.body!r}. Then click Send "
                "(the user will be asked to approve it). Finish with what was sent to whom. If several contacts "
                "match or none does, stop and say so instead of guessing. If not signed in, fail and say the user "
                "should run: friday web login mail.google.com"), GMAIL
    return (f"Send a WhatsApp message to {request.to}: {request.body!r}. Search the chat list for the contact, open "
            "the chat, type the message in the message box, then press Enter or click Send (the user will be "
            "asked to approve it). If several contacts match or none does, stop and say who you found instead of "
            "guessing. If the page shows a QR code, fail and say the user should run: friday web login "
            "web.whatsapp.com"), WHATSAPP


# ── Clipboard ──────────────────────────────────────────────────────────


class ClipboardError(Exception):
    pass


def parse_clipboard(text: str) -> tuple[str, str] | None:
    """('summarize'|'translate'|..., language) or None."""
    m = _CLIP_RE.match(" ".join(text.split()).strip())
    if not m:
        return None
    verb = m.group("verb").lower().replace("summarise", "summarize")
    return ("read" if verb.startswith("read") else verb), (m.group("lang") or "")


def read_clipboard() -> str:
    if sys.platform == "win32":
        cmd = [shutil.which("powershell") or "powershell", "-NoProfile", "-NonInteractive", "-Command",
               "Get-Clipboard -Raw"]
    elif sys.platform == "darwin":
        cmd = ["pbpaste"]
    else:
        tool = shutil.which("xclip") or shutil.which("wl-paste")
        if not tool:
            raise ClipboardError("No clipboard tool found (install xclip).")
        cmd = [tool, "-selection", "clipboard", "-o"] if "xclip" in tool else [tool]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    text = (out.stdout or "").strip()
    if not text:
        raise ClipboardError("Your clipboard is empty. Copy some text first.")
    return text


def write_clipboard(text: str) -> bool:
    if sys.platform == "win32":
        cmd = [shutil.which("powershell") or "powershell", "-NoProfile", "-NonInteractive", "-Command",
               "Set-Clipboard -Value $input"]
    elif sys.platform == "darwin":
        cmd = ["pbcopy"]
    else:
        tool = shutil.which("xclip")
        if not tool:
            return False
        cmd = [tool, "-selection", "clipboard"]
    try:
        subprocess.run(cmd, input=text, text=True, timeout=15, check=True)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


_CLIP_TASKS = {
    "summarize": "Summarize this in three short sentences:",
    "translate": "Translate this into {lang}. Reply with only the translation:",
    "explain": "Explain this simply in a few sentences:",
    "fix": "Fix spelling and grammar. Reply with only the corrected text:",
    "proofread": "Fix spelling and grammar. Reply with only the corrected text:",
    "shorten": "Make this shorter while keeping the meaning. Reply with only the new text:",
    "rewrite": "Rewrite this to read clearly and politely. Reply with only the new text:",
    "reply to": "Write a short, friendly reply to this message. Reply with only the reply:",
}


def clipboard_prompt(verb: str, lang: str, text: str) -> str:
    task = _CLIP_TASKS.get(verb, _CLIP_TASKS["summarize"]).format(lang=lang or "English")
    return f"{task}\n\n{text[:8000]}"
