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
from datetime import datetime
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
    """lock, volume up/down/mute, screenshot, empty_bin. Windows only for now (screenshot works anywhere)."""
    if action == "screenshot":
        folder = Path.home() / "Pictures" / "Screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"Friday {datetime.now():%Y-%m-%d %H%M%S}.png"
        path.write_bytes(screenshot_png())
        return f"Screenshot saved in Pictures, Screenshots, as {path.name}."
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
    if action.startswith("brightness_"):
        level = action.removeprefix("brightness_")
        if level in ("up", "down"):
            current = "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness"
            step = "+ 20" if level == "up" else "- 20"
            target = f"[Math]::Max(0, [Math]::Min(100, ({current}) {step}))"
        else:
            target = str(int(level))
        script = (f"$b = {target}; (Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
                  ".WmiSetBrightness(1, $b) | Out-Null; $b")
        exe = shutil.which("powershell") or "powershell"
        out = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                             timeout=20, check=False)
        if out.returncode != 0:
            raise DesktopError("I can't change the brightness on this screen (external monitors usually don't allow it).")
        return f"Brightness {out.stdout.strip() or level}%."
    if action in ("dark_mode", "light_mode"):
        value = 0 if action == "dark_mode" else 1
        key = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        script = (f"Set-ItemProperty -Path '{key}' -Name AppsUseLightTheme -Value {value}; "
                  f"Set-ItemProperty -Path '{key}' -Name SystemUsesLightTheme -Value {value}")
        exe = shutil.which("powershell") or "powershell"
        subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, timeout=20,
                       check=False)
        return "Dark mode on." if value == 0 else "Light mode on."
    if action == "show_desktop":
        exe = shutil.which("powershell") or "powershell"
        subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command",
                        "(New-Object -ComObject Shell.Application).MinimizeAll()"], capture_output=True, timeout=20,
                       check=False)
        return "Here's your desktop."
    if action == "empty_bin":
        exe = shutil.which("powershell") or "powershell"
        subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", "Clear-RecycleBin -Force -ErrorAction SilentlyContinue"],
                       capture_output=True, timeout=120, check=False)
        return "Emptied the recycle bin."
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


# ── Finding files ──────────────────────────────────────────────────────

_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "AppData", "Library", ".cache", "site-packages"}
_KIND_EXT = {
    "pdf": {".pdf"}, "document": {".pdf", ".doc", ".docx", ".odt", ".txt", ".md"}, "doc": {".doc", ".docx"},
    "word": {".doc", ".docx"}, "excel": {".xls", ".xlsx", ".csv"}, "spreadsheet": {".xls", ".xlsx", ".csv", ".ods"},
    "presentation": {".ppt", ".pptx", ".key"}, "powerpoint": {".ppt", ".pptx"}, "slides": {".ppt", ".pptx"},
    "photo": {".jpg", ".jpeg", ".png", ".heic"}, "picture": {".jpg", ".jpeg", ".png", ".heic"},
    "image": {".jpg", ".jpeg", ".png", ".gif", ".webp"}, "video": {".mp4", ".mkv", ".mov", ".avi"},
    "song": {".mp3", ".m4a", ".wav", ".flac"}, "music": {".mp3", ".m4a", ".wav", ".flac"},
}


def search_roots() -> list[Path]:
    roots = [Path(str(p)).expanduser() for p in (_config().get("search_dirs") or [])]
    if not roots:
        home = Path.home()
        roots = [home / d for d in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music", "OneDrive")]
    return [r for r in roots if r.is_dir()]


def find_files(query: str, roots: list[Path] | None = None, limit: int = 5, max_seen: int = 60_000) -> list[Path]:
    """Files whose names contain the words of ``query`` ("my resume pdf"), newest first."""
    words = [w for w in re.findall(r"\w+", query.lower()) if w not in ("my", "the", "a", "file", "files", "called",
                                                                      "named", "latest", "last")]
    exts: set[str] = set()
    for w in list(words):
        if w in _KIND_EXT:
            exts |= _KIND_EXT[w]
            words.remove(w)
    if not words and not exts:
        return []
    found: list[tuple[float, Path]] = []
    seen = 0
    for root in roots or search_roots():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not d.startswith(".")]
            for name in filenames:
                seen += 1
                lower = name.lower()
                if exts and Path(lower).suffix not in exts:
                    continue
                if all(w in lower for w in words):
                    path = Path(dirpath) / name
                    try:
                        found.append((path.stat().st_mtime, path))
                    except OSError:
                        continue
            if seen > max_seen:
                break
    return [p for _, p in sorted(found, reverse=True)[:limit]]


# ── Computer status ────────────────────────────────────────────────────

_PS_BATTERY = ("$b = Get-CimInstance Win32_Battery | Select-Object -First 1; "
               "if ($b) { \"$($b.EstimatedChargeRemaining)|$($b.BatteryStatus)\" }")


def battery() -> tuple[int, bool] | None:
    """(percent, charging), or None on a desktop PC without a battery."""
    if sys.platform == "win32":
        exe = shutil.which("powershell") or "powershell"
        try:
            out = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", _PS_BATTERY], capture_output=True,
                                 text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
        if "|" in out:
            charge, state = out.split("|", 1)
            try:
                return int(float(charge)), state.strip() in ("2", "6", "7", "8", "9")
            except ValueError:
                return None
        return None
    for bat in Path("/sys/class/power_supply").glob("BAT*"):
        try:
            charge = int((bat / "capacity").read_text().strip())
            status = (bat / "status").read_text().strip().lower()
            return charge, status in ("charging", "full")
        except (OSError, ValueError):
            return None
    return None


def computer_status() -> str:
    """Battery, disk space and memory in one spoken sentence."""
    parts = []
    reading = battery()
    if reading:
        parts.append(f"Battery is at {reading[0]}%{' and charging' if reading[1] else ''}")
    disk = shutil.disk_usage(Path.home().anchor or "/")
    parts.append(f"{disk.free / 1e9:.0f} gigabytes free on your main drive")
    try:
        import psutil  # optional

        mem = psutil.virtual_memory()
        parts.append(f"memory {mem.percent:.0f}% used")
    except Exception:
        pass
    text = ", ".join(parts)
    return text[:1].upper() + text[1:] + "."


# ── Looking at the screen ──────────────────────────────────────────────


def screenshot_png() -> bytes:
    """The whole screen as PNG bytes."""
    try:
        from PIL import ImageGrab

        import io

        buf = io.BytesIO()
        ImageGrab.grab(all_screens=True).save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:
        if sys.platform != "win32":
            raise DesktopError(f"Couldn't capture the screen ({exc}). Install Pillow: pip install pillow") from exc
    import tempfile

    path = Path(tempfile.mkstemp(suffix=".png")[1])
    script = ("Add-Type -AssemblyName System.Windows.Forms, System.Drawing; "
              "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
              "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
              "$g = [System.Drawing.Graphics]::FromImage($bmp); $g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); "
              "$bmp.Save($env:SHOT, [System.Drawing.Imaging.ImageFormat]::Png)")
    try:
        subprocess.run([shutil.which("powershell") or "powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       env={**os.environ, "SHOT": str(path)}, check=True, timeout=30, capture_output=True)
        return path.read_bytes()
    finally:
        try:
            path.unlink()
        except OSError:
            pass


def vision_model() -> str:
    from friday.config import config

    return str(((config.get("models", {}) or {}).get("vision", {}) or {}).get("ollama") or "qwen2.5vl:3b")


async def describe_screen(question: str, png: bytes | None = None, client=None) -> str:
    """Ask the local vision model about the screen (Ollama, images stay on this PC)."""
    import base64

    import httpx

    from friday.models import ollama_client

    png = png if png is not None else screenshot_png()
    payload = {
        "model": vision_model(), "stream": False,
        "messages": [{"role": "user", "images": [base64.b64encode(png).decode()],
                      "content": f"This is a screenshot of the user's computer screen. {question} "
                                 "Answer in at most four short sentences that sound natural read aloud."}],
    }
    owns = client is None
    client = client or httpx.AsyncClient(timeout=180)
    try:
        response = await client.post(f"{ollama_client.get_host()}/api/chat", json=payload)
    except httpx.HTTPError as exc:
        raise DesktopError("Looking at the screen needs Ollama running with a vision model "
                           f"(ollama pull {vision_model()}).") from exc
    finally:
        if owns:
            await client.aclose()
    if response.status_code == 404:
        raise DesktopError(f"The vision model isn't installed. Run: ollama pull {vision_model()}")
    response.raise_for_status()
    return ((response.json().get("message") or {}).get("content") or "").strip() or "I couldn't make it out."


# ── Phone calls, power, closing apps, exact volume ─────────────────────


def contact_number(name: str) -> str | None:
    from friday.config import config

    contacts = {_norm(str(k)): str(v) for k, v in (config.get("contacts") or {}).items()}
    spoken = _norm(name)
    if spoken in contacts:
        return contacts[spoken]
    digits = re.sub(r"[^\d+]", "", name)
    return digits if len(digits.lstrip("+")) >= 6 else None


def dial(number: str) -> None:
    """Start a phone call through the PC's calling app (Phone Link handles tel: links)."""
    _launch(f"tel:{re.sub(r'[^0-9+*#]', '', number)}")


_POWER = {
    "shutdown": ["shutdown", "/s", "/t", "30"],
    "restart": ["shutdown", "/r", "/t", "30"],
    "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
}


def power(action: str) -> str:
    if sys.platform != "win32":
        raise DesktopError("Power controls work on Windows only for now.")
    subprocess.run(_POWER[action], check=False)
    return {"shutdown": "Shutting down in 30 seconds. Say cancel shutdown to stop it.",
            "restart": "Restarting in 30 seconds. Say cancel shutdown to stop it.", "sleep": "Going to sleep."}[action]


def cancel_shutdown() -> str:
    if sys.platform == "win32":
        subprocess.run(["shutdown", "/a"], check=False)
    return "Cancelled."


_PROCESS_NAMES = {"vs code": "Code.exe", "vscode": "Code.exe", "code": "Code.exe", "chrome": "chrome.exe",
                  "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe",
                  "word": "WINWORD.EXE", "excel": "EXCEL.EXE", "powerpoint": "POWERPNT.EXE", "notepad": "notepad.exe",
                  "spotify": "Spotify.exe", "teams": "ms-teams.exe", "whatsapp": "WhatsApp.exe",
                  "discord": "Discord.exe", "zoom": "Zoom.exe", "firefox": "firefox.exe", "calculator":
                  "CalculatorApp.exe", "steam": "steam.exe", "outlook": "OUTLOOK.EXE"}


def close_app(name: str) -> str:
    """Ask an app to close (like clicking X: it can still ask to save your work)."""
    if sys.platform != "win32":
        raise DesktopError("Closing apps works on Windows only for now.")
    spoken = _norm(name)
    exe = _PROCESS_NAMES.get(spoken) or (spoken.replace(" ", "") + ".exe")
    result = subprocess.run(["taskkill", "/IM", exe], capture_output=True, text=True)
    if result.returncode != 0:
        raise DesktopError(f"{name} doesn't seem to be running.")
    return f"Closing {spoken}."


def set_volume(percent: int) -> str:
    if sys.platform != "win32":
        raise DesktopError("Volume control works on Windows only for now.")
    exe = shutil.which("powershell") or "powershell"
    # Each volume key is 2%: go to zero, then up to the level.
    script = ("$w = New-Object -ComObject WScript.Shell; 1..50 | ForEach-Object { $w.SendKeys([char]174) }; "
              f"if ({percent // 2} -gt 0) {{ 1..{max(1, percent // 2)} | ForEach-Object {{ $w.SendKeys([char]175) }} }}")
    subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, timeout=30,
                   check=False)
    return f"Volume set to {percent - percent % 2}%."
