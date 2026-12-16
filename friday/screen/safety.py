"""
The safety gate every screen action passes before it runs.

Same promise as the rest of Friday: she can click, type and scroll freely,
but she **asks first** before anything you can't take back (sending a
message, posting, deleting, buying or paying, signing out, closing a window
with unsaved work), and she **never** types passwords, card, UPI, bank or
OTP details, or dangerous terminal commands.

Each check sees the command, the element it lands on (the ``#N`` element,
what's under a click, or the focused field for typing and Enter) and the
app's window, and answers allow, confirm (with the question to ask) or deny
(with the reason). Rules only; no model decides what is safe.
"""

import re
from dataclasses import dataclass

from friday.screen.commands import Command
from friday.web.safety import is_payment_field, is_sensitive_label

ALLOW, CONFIRM, DENY = "allow", "confirm", "deny"


@dataclass(frozen=True)
class Verdict:
    action: str
    reason: str = ""

    @property
    def allowed(self) -> bool:
        return self.action == ALLOW


_DESKTOP_RISKY = re.compile(
    r"\b(uninstall|remove|erase|discard|don'?t save|do not save|reset|wipe|format|sign out|log ?out|"
    r"empty|end task|permanently|move to (?:the )?(?:recycle bin|trash)|clear (?:all|history|data)|"
    r"factory|deactivate|close account)\b", re.I)

# Typing these anywhere is refused: they wipe files, disks or settings, or run code from the internet.
_DANGEROUS_TEXT = re.compile(
    r"\brm\s+-[a-z]*(?:rf|fr)|\brm\s+-[a-z]*r[a-z]*\s+-[a-z]*f|\b(?:del|erase)\s+/[sqf]|\b(?:rd|rmdir)\s+/s|"
    r"\bformat(?:\.com)?\s+[a-z]:|\bremove-item\b[^\n]*-recurse|\bdiskpart\b|\bcipher\s+/w|\bvssadmin\s+delete|"
    r"\bbcdedit\b|\breg(?:\.exe)?\s+delete|\bmkfs\b|\bdd\s+if=|\bset-executionpolicy\s+(?:unrestricted|bypass)|"
    r"\b(?:iex|invoke-expression)\b|\b(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b[^\n]*\|\s*"
    r"(?:sh|bash|zsh|powershell|pwsh|python\d?|cmd)\b|\bnet\s+user\b[^\n]*/add|\bnet\s+localgroup\s+administrators|"
    r"\bshutdown(?:\.exe)?\s+/[srp]|\b:\(\)\s*\{|\bstop-computer\b|\brestart-computer\b",
    re.I)

_MESSAGING_APPS = frozenset({"whatsapp", "whatsapp.root", "telegram", "signal", "discord", "slack", "ms-teams", "teams",
                             "skype", "messenger", "olk", "outlook", "hxoutlook", "thunderbird", "mail", "zoom"})
_MESSAGING_TITLES = re.compile(r"\b(whatsapp|telegram|discord|slack|messenger|instagram|microsoft teams|"
                               r"skype|signal|linkedin messaging|direct messages?|chat)\b", re.I)
_FILE_APPS = frozenset({"explorer"})

# Key chords that send, close or delete: asked first, wherever they're pressed.
_RISKY_CHORDS = {
    ("alt", "f4"): "close the window (alt+F4)",
    ("ctrl", "w"): "close this tab or window (ctrl+W)",
    ("ctrl", "shift", "w"): "close the window (ctrl+shift+W)",
    ("ctrl", "q"): "quit the app (ctrl+Q)",
    ("shift", "delete"): "permanently delete the selection (shift+Delete)",
    ("ctrl", "enter"): "send (ctrl+Enter)",
    ("ctrl", "shift", "enter"): "send (ctrl+shift+Enter)",
    ("alt", "s"): "send (alt+S)",
    ("ctrl", "shift", "delete"): "clear browsing data (ctrl+shift+Delete)",
}


def _app(window) -> str:
    return (getattr(window, "app", "") or "").lower()


def _title(window) -> str:
    return getattr(window, "title", "") or ""


def is_messaging(window) -> bool:
    return _app(window) in _MESSAGING_APPS or bool(_MESSAGING_TITLES.search(_title(window)))


def risky_name(name: str) -> bool:
    return is_sensitive_label(name) or bool(_DESKTOP_RISKY.search(name or ""))


_SPOKEN_NAMES = {"whatsapp": "WhatsApp", "whatsapp.root": "WhatsApp", "msedge": "Edge", "chrome": "Chrome",
                 "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "olk": "Outlook", "outlook": "Outlook",
                 "ms-teams": "Teams", "explorer": "File Explorer", "windowsterminal": "Terminal", "code": "VS Code",
                 "systemsettings": "Settings", "notepad": "Notepad", "mspaint": "Paint", "firefox": "Firefox"}


def app_name(window) -> str:
    """The app's name as you'd say it ("winword" is Word)."""
    app = _app(window)
    return _SPOKEN_NAMES.get(app, app.capitalize())


def _where(window) -> str:
    name = app_name(window)
    return f" in {name}" if name else ""


def check(cmd: Command, target=None, window=None) -> Verdict:
    """Allow, confirm or deny one command. ``target`` is the element it lands on (or None)."""
    name = (getattr(target, "name", "") or "").strip()
    role = getattr(target, "role", "") or ""
    where = _where(window)

    if cmd.verb == "type":
        if getattr(target, "password", False):
            return Verdict(DENY, "Friday never types passwords. Please type it yourself.")
        if name and is_payment_field(f"{name} {getattr(target, 'automation_id', '')}"):
            return Verdict(DENY, "Friday never types card, UPI, bank or OTP details. Please type them yourself.")
        if _DANGEROUS_TEXT.search(cmd.text):
            return Verdict(DENY, "That text is a command that could wipe files or run code from the internet, "
                                 "so Friday won't type it.")
        if "\n" in cmd.text and is_messaging(window):
            return Verdict(CONFIRM, f"send the message “{_short(cmd.text)}”{where}")
        return Verdict(ALLOW)

    if cmd.verb == "press" and cmd.keys:
        keys = tuple(cmd.keys)
        if keys in _RISKY_CHORDS:
            return Verdict(CONFIRM, _RISKY_CHORDS[keys] + where)
        if keys == ("enter",):
            if role == "button" and name and risky_name(name):
                return Verdict(CONFIRM, f"press “{name[:60]}”{where}")
            if is_messaging(window):
                return Verdict(CONFIRM, f"send the message{where}")
        if keys in (("delete",), ("ctrl", "d")) and _app(window) in _FILE_APPS:
            return Verdict(CONFIRM, "delete the selected files")
        return Verdict(ALLOW)

    if cmd.verb in ("click", "press", "double") or (cmd.verb == "drag" and target is not None):
        if cmd.verb == "click" and cmd.button != "left" and cmd.count == 1:
            return Verdict(ALLOW)  # a right click only opens a menu
        if name and risky_name(name):
            return Verdict(CONFIRM, f"{'click' if cmd.verb == 'click' else 'press'} “{name[:60]}”{where}")
        return Verdict(ALLOW)

    return Verdict(ALLOW)


def _short(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
