"""
Your computer by voice: open apps, folders, files and websites, lock the
screen, change the volume, and find project folders for coding requests.

Apps are found, in order, in ``desktop.apps`` from friday.yaml (your own
names), a built-in list of common Windows apps, the Start menu shortcuts,
and finally the PATH. Nothing here deletes or changes files.
"""

import logging
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

log = logging.getLogger(__name__)

# Spoken name -> what to launch on Windows. URIs open the Store/UWP apps.
_WINDOWS_APPS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "files": "explorer.exe",
    "settings": "ms-settings:",
    "task manager": "taskmgr.exe",
    "command prompt": "cmd.exe",
    "terminal": "wt.exe",
    "powershell": "powershell.exe",
    "control panel": "control.exe",
    "camera": "microsoft.windows.camera:",
    "clock": "ms-clock:",
    "alarms": "ms-clock:",
    "calendar": "outlookcal:",
    "mail": "outlookmail:",
    "photos": "ms-photos:",
    "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:",
    "phone link": "ms-phone:",
    "your phone": "ms-phone:",
    "spotify": "spotify:",
    "whatsapp": "whatsapp:",
    "teams": "msteams:",
    "microsoft teams": "msteams:",
    "zoom": "zoommtg:",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "chrome": "chrome",
    "google chrome": "chrome",
    "firefox": "firefox",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
    "outlook": "outlook",
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "code": "code",
    "discord": "discord:",
    "steam": "steam:",
}

_WEBSITES = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "github": "https://github.com", "netflix": "https://www.netflix.com", "amazon": "https://www.amazon.in",
    "google drive": "https://drive.google.com", "google calendar": "https://calendar.google.com",
    "chatgpt": "https://chat.openai.com", "claude": "https://claude.ai", "linkedin": "https://www.linkedin.com",
    "twitter": "https://x.com", "x": "https://x.com", "instagram": "https://www.instagram.com",
    "maps": "https://maps.google.com", "google maps": "https://maps.google.com",
}

_FOLDERS = {
    "downloads": "Downloads", "documents": "Documents", "desktop": "Desktop", "pictures": "Pictures",
    "photos folder": "Pictures", "music": "Music", "videos": "Videos", "home": "",
}


class DesktopError(Exception):
    """The request can't be done on this computer."""


def _config() -> dict:
    from friday.config import config

    return config.get("desktop", {}) or {}


def _norm(name: str) -> str:
    name = re.sub(r"[^\w\s.+-]", " ", name.lower())
    name = re.sub(r"^(?:the|my)\s+", "", re.sub(r"\s+", " ", name).strip())
    return re.sub(r"\s+(?:app|application|program|window)$", "", name).strip()


def _start_menu_shortcut(name: str) -> Path | None:
    """A Start menu .lnk whose name contains the spoken name (Windows)."""
    roots = [Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
             Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs"]
    wanted = name.lower()
    best = None
    for root in roots:
        if not root.is_dir():
            continue
        for link in root.rglob("*.lnk"):
            stem = link.stem.lower()
            if "uninstall" in stem:
                continue
            if stem == wanted:
                return link
            if wanted in stem and (best is None or len(stem) < len(best.stem)):
                best = link
    return best


def _launch(target: str) -> None:
    """Open a file, folder, URI or program without a shell."""
    if sys.platform == "win32":
        if re.match(r"^[a-z][\w.+-]*:", target) and not re.match(r"^[a-z]:\\", target, re.I):
            os.startfile(target)  # URI (ms-settings:, spotify:, https://...)
            return
        exe = shutil.which(target)
        if exe:
            subprocess.Popen([exe], close_fds=True, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
            return
        os.startfile(target)  # files, folders, App Paths entries (winword, chrome...)
        return
    if target.startswith(("http://", "https://")):
        webbrowser.open(target)
        return
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    exe = shutil.which(target)
    args = [exe] if exe and not Path(target).exists() else [shutil.which(opener) or opener, target]
    subprocess.Popen(args, close_fds=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def resolve(name: str) -> tuple[str, str]:
    """Work out what "open <name>" means. Returns (kind, target): kind is app, folder, file or website."""
    spoken = _norm(name)
    if not spoken:
        raise DesktopError("What should I open?")
    custom = {_norm(k): str(v) for k, v in (_config().get("apps") or {}).items()}
    if spoken in custom:
        return "app", custom[spoken]
    folders = {_norm(k): str(v) for k, v in (_config().get("folders") or {}).items()}
    if spoken in folders:
        return "folder", str(Path(folders[spoken]).expanduser())
    plain = re.sub(r"\s+folder$", "", spoken)
    if plain in _FOLDERS or spoken in _FOLDERS:
        sub = _FOLDERS.get(plain, _FOLDERS.get(spoken, ""))
        return "folder", str(Path.home() / sub)
    projects = _projects()
    if plain in projects:
        return "folder", projects[plain]
    if spoken in _WEBSITES:
        return "website", _WEBSITES[spoken]
    path = Path(name.strip().strip('"')).expanduser()
    if path.is_absolute() and path.exists():
        return ("folder" if path.is_dir() else "file"), str(path)
    if sys.platform == "win32":
        if spoken in _WINDOWS_APPS:
            return "app", _WINDOWS_APPS[spoken]
        link = _start_menu_shortcut(spoken)
        if link:
            return "app", str(link)
    exe = shutil.which(spoken.replace(" ", "")) or shutil.which(spoken.replace(" ", "-"))
    if exe:
        return "app", exe
    raise DesktopError(f"I couldn't find an app called {name.strip()}. You can name it in friday.yaml under "
                       "desktop: apps:")


def open_thing(name: str) -> str:
    """Open an app/folder/file/website by its spoken name. Returns what was opened."""
    kind, target = resolve(name)
    try:
        _launch(target)
    except OSError as exc:
        raise DesktopError(f"Couldn't open {name}: {exc}") from exc
    return f"Opening {_norm(name) if kind != 'folder' else Path(target).name or 'your home folder'}."


# ── System controls ────────────────────────────────────────────────────

# Virtual-key codes sent through WScript.Shell: volume mute/down/up.
_VOLUME_KEYS = {"mute": 173, "unmute": 173, "down": 174, "up": 175}
_PS_KEYS = "$w = New-Object -ComObject WScript.Shell; 1..{n} | ForEach-Object {{ $w.SendKeys([char]{code}) }}"


def system_action(action: str) -> str:
    """lock, volume up/down/mute, sleep_display. Windows only for now."""
    if sys.platform != "win32":
        raise DesktopError("System controls work on Windows only for now.")
    if action == "lock":
        subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"], check=False)
        return "Locking the computer."
    if action.startswith("volume_"):
        direction = action.removeprefix("volume_")
        code = _VOLUME_KEYS[direction]
        presses = 1 if direction in ("mute", "unmute") else 5  # each press is 2%
        exe = shutil.which("powershell") or "powershell"
        subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", _PS_KEYS.format(n=presses, code=code)],
                       capture_output=True, timeout=15, check=False)
        return {"up": "Volume up.", "down": "Volume down.", "mute": "Muted.", "unmute": "Unmuted."}[direction]
    raise DesktopError(f"Unknown system action {action}")


# ── Projects for coding requests ───────────────────────────────────────


def _projects() -> dict[str, str]:
    """Spoken project name -> folder, from ``desktop.projects`` plus folders in ``desktop.code_dirs``."""
    cfg = _config()
    found: dict[str, str] = {}
    for root in cfg.get("code_dirs") or []:
        base = Path(str(root)).expanduser()
        if base.is_dir():
            for child in base.iterdir():
                if child.is_dir() and not child.name.startswith("."):
                    found[_norm(child.name.replace("-", " ").replace("_", " "))] = str(child)
                    found[_norm(child.name)] = str(child)
    for name, path in (cfg.get("projects") or {}).items():
        found[_norm(str(name))] = str(Path(str(path)).expanduser())
    return found


def find_project(name: str) -> str | None:
    """Folder for a spoken project name ("friday hub", "my website"), or None."""
    projects = _projects()
    spoken = re.sub(r"\s+(?:project|repo|repository|codebase|folder)$", "", _norm(name))
    if spoken in projects:
        return projects[spoken]
    squashed = spoken.replace(" ", "")
    for key, path in projects.items():
        if key.replace(" ", "").replace("-", "").replace("_", "") == squashed:
            return path
    return None
