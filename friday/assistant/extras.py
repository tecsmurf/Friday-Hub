"""
Everyday extras: weather, news headlines, notes ("remember that..."),
timers and alarms, and media keys. All free, no accounts or API keys:
weather from Open-Meteo, news from Google News RSS.
"""

import json
import logging
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote_plus

from friday.config import ROOT_DIR

log = logging.getLogger(__name__)

NOTES_PATH = ROOT_DIR / "data" / "notes.jsonl"
TIMEOUT = 10


def _cfg() -> dict:
    from friday.config import config

    return config.get("assistant", {}) or {}


# ── Weather (Open-Meteo, no key) ───────────────────────────────────────

_CODES = {
    0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
    82: "violent showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms",
    96: "thunderstorms with hail", 99: "thunderstorms with heavy hail",
}


class ExtrasError(Exception):
    """A friendly reason the request couldn't be done."""


def _get(url: str, client=None):
    import httpx

    owns = client is None
    client = client or httpx.Client(timeout=TIMEOUT, follow_redirects=True,
                                    headers={"User-Agent": "Friday-assistant/1.0"})
    try:
        response = client.get(url)
        response.raise_for_status()
        return response
    except Exception as exc:
        raise ExtrasError(f"I couldn't reach {url.split('/')[2]} ({type(exc).__name__}).") from exc
    finally:
        if owns:
            client.close()


def geocode(place: str, client=None) -> tuple[float, float, str]:
    data = _get(f"https://geocoding-api.open-meteo.com/v1/search?name={quote_plus(place)}&count=1&language=en",
                client).json()
    results = data.get("results") or []
    if not results:
        raise ExtrasError(f"I couldn't find a place called {place}.")
    top = results[0]
    return float(top["latitude"]), float(top["longitude"]), top.get("name") or place


def weather(place: str | None = None, day: datetime | None = None, client=None, now: datetime | None = None) -> str:
    """A spoken weather report for now/today, or for ``day`` (up to a week ahead)."""
    place = (place or str(_cfg().get("location") or "")).strip()
    if not place:
        raise ExtrasError("Which city? Say e.g. \"weather in Pune\", or set assistant.location in friday.yaml.")
    lat, lon, name = geocode(place, client)
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
           "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
           "&timezone=auto&forecast_days=7")
    data = _get(url, client).json()
    now = now or datetime.now()
    daily = data.get("daily") or {}
    dates = daily.get("time") or []
    target = (day or now).date().isoformat()
    if day and day.date() != now.date():
        if target not in dates:
            raise ExtrasError("I only have the forecast for the next 7 days.")
        i = dates.index(target)
        label = "Tomorrow" if (day.date() - now.date()).days == 1 else f"On {day:%A}"
        return (f"{label} in {name}: {_CODES.get(daily['weather_code'][i], 'mixed weather')}, "
                f"{round(daily['temperature_2m_min'][i])} to {round(daily['temperature_2m_max'][i])} degrees, "
                f"{daily['precipitation_probability_max'][i] or 0}% chance of rain.")
    cur = data.get("current") or {}
    text = (f"It's {round(cur.get('temperature_2m', 0))} degrees and {_CODES.get(cur.get('weather_code'), 'mixed')} "
            f"in {name}")
    if abs((cur.get("apparent_temperature") or 0) - (cur.get("temperature_2m") or 0)) >= 3:
        text += f", feels like {round(cur['apparent_temperature'])}"
    text += "."
    if target in dates:
        i = dates.index(target)
        rain = daily["precipitation_probability_max"][i] or 0
        text += (f" Today {round(daily['temperature_2m_min'][i])} to {round(daily['temperature_2m_max'][i])}"
                 f"{f', {rain}% chance of rain' if rain >= 20 else ''}.")
    return text


# ── News (Google News RSS) ─────────────────────────────────────────────


def headlines(topic: str | None = None, count: int = 5, client=None) -> list[str]:
    region = str(_cfg().get("news_region") or "IN")
    lang = str(_cfg().get("news_language") or "en")
    params = f"hl={lang}-{region}&gl={region}&ceid={region}:{lang}"
    url = (f"https://news.google.com/rss/search?q={quote_plus(topic)}&{params}" if topic
           else f"https://news.google.com/rss?{params}")
    root = ET.fromstring(_get(url, client).content)
    titles = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        title = re.sub(r"\s+-\s+[^-]+$", "", title)  # drop " - Publisher"
        if title and title not in titles:
            titles.append(title)
        if len(titles) >= count:
            break
    if not titles:
        raise ExtrasError("I couldn't find any news" + (f" about {topic}." if topic else "."))
    return titles


# ── Notes ("remember that...") ─────────────────────────────────────────


@dataclass
class Note:
    text: str
    created: str


def add_note(text: str, path: Path | None = None) -> Note:
    path = path or NOTES_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    note = Note(text.strip(), datetime.now().isoformat(timespec="seconds"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(note.__dict__, ensure_ascii=False) + "\n")
    return note


def all_notes(path: Path | None = None) -> list[Note]:
    path = path or NOTES_PATH
    if not path.exists():
        return []
    notes = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            notes.append(Note(**json.loads(line)))
        except (ValueError, TypeError):
            continue
    return notes


_STOP = {"the", "a", "an", "my", "is", "what", "about", "did", "i", "you", "me", "tell", "of", "to", "do", "where",
         "remember", "say", "said", "know", "your", "for", "on", "in", "it"}


def find_notes(query: str, path: Path | None = None) -> list[Note]:
    words = [w for w in re.findall(r"\w+", query.lower()) if w not in _STOP]
    notes = all_notes(path)
    if not words:
        return notes[-5:]

    def score(note: Note) -> int:
        text = note.text.lower()
        return sum(1 for w in words if w in text or (len(w) > 3 and w.rstrip("s") in text))

    scored = [(score(n), i, n) for i, n in enumerate(notes)]
    best = max((s for s, _, _ in scored), default=0)
    return [n for s, _, n in sorted(scored, key=lambda t: -t[1]) if best and s == best][:3]


def forget_notes(query: str, path: Path | None = None) -> int:
    path = path or NOTES_PATH
    doomed = {(n.text, n.created) for n in find_notes(query, path)} if query.strip() else set()
    if not doomed:
        return 0
    keep = [n for n in all_notes(path) if (n.text, n.created) not in doomed]
    path.write_text("".join(json.dumps(n.__dict__, ensure_ascii=False) + "\n" for n in keep), encoding="utf-8")
    return len(doomed)


# ── Timers and alarms ──────────────────────────────────────────────────


def timer_label(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} minute timer"
    hours, rest = divmod(minutes, 60)
    return f"{hours} hour{'s' if hours > 1 else ''}" + (f" {rest} minute" if rest else "") + " timer"


def alarm_time(when: datetime, now: datetime | None = None) -> datetime:
    """'Wake me up at 7' said at 22:00 means tomorrow 07:00."""
    now = now or datetime.now()
    while when <= now:
        when += timedelta(days=1)
    return when


# ── Media keys ─────────────────────────────────────────────────────────

_MEDIA_KEYS = {"play_pause": 179, "next": 176, "previous": 177, "stop": 178}


def media_key(action: str) -> str:
    if sys.platform != "win32":
        raise ExtrasError("Media controls work on Windows only for now.")
    import shutil

    code = _MEDIA_KEYS[action]
    exe = shutil.which("powershell") or "powershell"
    subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command",
                    f"(New-Object -ComObject WScript.Shell).SendKeys([char]{code})"],
                   capture_output=True, timeout=15, check=False)
    return {"play_pause": "Okay.", "next": "Next track.", "previous": "Previous track.", "stop": "Stopped."}[action]


def play_url(query: str, service: str = "youtube") -> str:
    """Where to play ``query``: a YouTube search, or Spotify's search."""
    if service == "spotify":
        return f"spotify:search:{quote_plus(query)}"
    return f"https://www.youtube.com/results?search_query={quote_plus(query)}"


_BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/130.0 Safari/537.36")


def youtube_first_video(query: str, timeout: float = 10) -> tuple[str, str] | None:
    """(watch URL, title) of YouTube's top result for ``query``, or None. Read-only; no account needed."""
    import json
    import re

    import httpx

    try:
        r = httpx.get("https://www.youtube.com/results", params={"search_query": query},
                      headers={"User-Agent": _BROWSER_UA, "Accept-Language": "en"}, cookies={"CONSENT": "YES+1"},
                      timeout=timeout, follow_redirects=True)
    except httpx.HTTPError:
        return None
    m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})".*?"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"',
                  r.text, re.S)
    if not m:
        ids = re.findall(r'"videoId":"([\w-]{11})"', r.text)
        return (f"https://www.youtube.com/watch?v={ids[0]}", query) if ids else None
    try:
        title = json.loads(f'"{m.group(2)}"')
    except ValueError:
        title = query
    return f"https://www.youtube.com/watch?v={m.group(1)}", title


def spotify_app() -> bool:
    """Whether the Spotify desktop app (Store or installer) is on this PC."""
    import os
    import shutil
    import sys
    from pathlib import Path

    if sys.platform != "win32":
        return bool(shutil.which("spotify"))
    if (Path(os.environ.get("APPDATA", "")) / "Spotify" / "Spotify.exe").exists():
        return True
    try:
        import winreg

        winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"spotify\shell\open\command").Close()
        return True
    except OSError:
        return False


def play(query: str, service: str = "youtube") -> tuple[str, str]:
    """(what to open, what to say) to actually start ``query`` playing."""
    from urllib.parse import quote

    if service == "spotify":
        from friday.assistant.actions import spotify_track

        track = spotify_track(query)
        if track and spotify_app():
            return f"spotify:track:{track[0]}", f"Playing {track[1]} on Spotify."
        if track:
            return f"https://open.spotify.com/track/{track[0]}", f"Playing {track[1]} on Spotify web."
        if spotify_app():
            return f"spotify:search:{quote_plus(query)}", f"Opening {query} in Spotify."
        return (f"https://open.spotify.com/search/{quote(query)}",
                f"I couldn't find {query} on Spotify, so I opened Spotify's search for it.")
    found = youtube_first_video(query)
    if found:
        title = found[1] if found[1].isascii() and len(found[1]) <= 80 else query  # titles can come in Hindi
        return found[0], f"Playing {title} on YouTube."
    return play_url(query, "youtube"), f"I couldn't pick a video, so here are YouTube's results for {query}."


# ── "Remind me when I'm back at my computer" ───────────────────────────

START_REMINDERS_PATH = ROOT_DIR / "data" / "start_reminders.json"


def add_start_reminder(text: str, path: Path | None = None) -> None:
    path = path or START_REMINDERS_PATH
    items = pending_start_reminders(path)
    items.append(text.strip())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")


def pending_start_reminders(path: Path | None = None) -> list[str]:
    path = path or START_REMINDERS_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [str(x) for x in data] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def take_start_reminders(path: Path | None = None) -> list[str]:
    """The reminders waiting for your return, removed once read."""
    path = path or START_REMINDERS_PATH
    items = pending_start_reminders(path)
    if items:
        try:
            path.unlink()
        except OSError:
            pass
    return items


# ── Named lists: shopping, packing, groceries... ───────────────────────

LISTS_PATH = ROOT_DIR / "data" / "lists.json"


def _lists(path: Path | None = None) -> dict[str, list[str]]:
    try:
        data = json.loads((path or LISTS_PATH).read_text(encoding="utf-8"))
        return {str(k): [str(i) for i in v] for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_lists(data: dict, path: Path | None = None) -> None:
    path = path or LISTS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def list_items(name: str, path: Path | None = None) -> list[str]:
    return _lists(path).get(name.lower().strip(), [])


def list_add(name: str, items: list[str], path: Path | None = None) -> list[str]:
    data = _lists(path)
    current = data.setdefault(name.lower().strip(), [])
    for item in items:
        if item.lower() not in (i.lower() for i in current):
            current.append(item)
    _save_lists(data, path)
    return current


def list_remove(name: str, items: list[str], path: Path | None = None) -> list[str]:
    """Remove items (loose match); returns what was removed."""
    data = _lists(path)
    current = data.get(name.lower().strip(), [])
    removed = []
    for item in items:
        for existing in list(current):
            if item.lower() == existing.lower() or item.lower() in existing.lower():
                current.remove(existing)
                removed.append(existing)
                break
    _save_lists(data, path)
    return removed


def list_clear(name: str, path: Path | None = None) -> int:
    data = _lists(path)
    count = len(data.pop(name.lower().strip(), []))
    _save_lists(data, path)
    return count


# ── Stopwatch ──────────────────────────────────────────────────────────

STOPWATCH_PATH = ROOT_DIR / "data" / "stopwatch.txt"


def _say_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    parts = [f"{hours} hour{'s' if hours != 1 else ''}"] if hours else []
    if minutes:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    if secs and not hours:
        parts.append(f"{secs} second{'s' if secs != 1 else ''}")
    return " and ".join(parts) or "less than a second"


def stopwatch(action: str, now: datetime | None = None, path: Path | None = None) -> str:
    """start | check | stop. Survives a restart of Friday because the start time is on disk."""
    path = path or STOPWATCH_PATH
    now = now or datetime.now()
    try:
        started = datetime.fromisoformat(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        started = None
    if action == "start":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(now.isoformat(), encoding="utf-8")
        return "Stopwatch started." if not started else "Stopwatch restarted."
    if not started:
        return "The stopwatch isn't running. Say start a stopwatch."
    elapsed = _say_duration((now - started).total_seconds())
    if action == "stop":
        try:
            path.unlink()
        except OSError:
            pass
        return f"Stopped at {elapsed}."
    return f"{elapsed[:1].upper() + elapsed[1:]} so far."
