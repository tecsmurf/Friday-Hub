"""
Direct desktop actions that must be quick and exact: no LLM in the loop.

* Chrome profiles: "open my Valorant profile on Chrome"
* Playing songs: "search YouTube and play Hua Main", "play Kesariya on Spotify web"
* Dictation: "make a notepad file and write what I say" (the typing itself lives in
  :mod:`friday.voice.dictation`, this module only recognises the request)
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from friday.config import ROOT_DIR

# ── Chrome profiles ────────────────────────────────────────────────────


def chrome_exe() -> str | None:
    for base in (os.environ.get("PROGRAMFILES", r"C:\Program Files"),
                 os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "")):
        exe = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if exe.exists():
            return str(exe)
    from shutil import which

    return which("chrome") or which("google-chrome")


def chrome_profiles(local_state: Path | None = None) -> dict[str, str]:
    """{profile folder: shown name}, e.g. {"Profile 3": "Valorant"}."""
    path = local_state or Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data" / "Local State"
    try:
        cache = json.loads(path.read_text(encoding="utf-8")).get("profile", {}).get("info_cache", {})
    except (OSError, ValueError):
        return {}
    return {folder: str(info.get("name") or folder) for folder, info in cache.items()}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def match_profile(wanted: str, profiles: dict[str, str]) -> str | None:
    """The profile folder whose name best matches ``wanted`` ("valorant" -> "Profile 3")."""
    want = _norm(re.sub(r"(?i)\b(?:my|the|profile|account|chrome|google|friday)\b", " ", wanted))
    if not want:
        return None
    for folder, name in profiles.items():  # exact name first
        if _norm(name) == want:
            return folder
    for folder, name in profiles.items():
        n = _norm(name)
        if n and (want in n or n in want):
            return folder
    import difflib

    names = {_norm(n): f for f, n in profiles.items()}
    close = difflib.get_close_matches(want, list(names), n=1, cutoff=0.6)
    return names[close[0]] if close else None


def open_chrome_profile(wanted: str, url: str | None = None) -> str:
    """Open Chrome in the named profile. Returns what to say."""
    profiles = chrome_profiles()
    folder = match_profile(wanted, profiles)
    if not folder:
        names = ", ".join(profiles.values()) or "none found"
        return f"I couldn't find a Chrome profile called {wanted}. Your profiles are: {names}."
    exe = chrome_exe()
    if not exe:
        return "I couldn't find Chrome on this PC."
    args = [exe, f"--profile-directory={folder}"] + ([url] if url else [])
    subprocess.Popen(args, close_fds=True)
    return f"Opening Chrome with your {profiles[folder]} profile."


_PROFILE_RES = [
    re.compile(r"\b(?:open|launch|start)\s+(?:google\s+)?chrome\s+(?:with|in|on|using)\s+(?:the\s+|my\s+)?"
               r"(?P<name>[\w' -]+?)\s+profile\b", re.I),
    re.compile(r"\b(?:open|launch|start|switch to|select|use|go to)\s+(?:the\s+|my\s+)?(?P<name>[\w' -]+?)\s+"
               r"(?:chrome\s+)?profile(?:\s+(?:on|in|of|from)\s+(?:google\s+)?chrome)?\b", re.I),
    re.compile(r"\b(?:open|launch|start|switch to|select|use)\s+(?:the\s+|my\s+)?profile\s+(?:called\s+|named\s+)?"
               r"(?P<name>[\w' -]+?)(?:\s+(?:on|in)\s+(?:google\s+)?chrome)?$", re.I),
]


def parse_chrome_profile(text: str) -> str | None:
    """"Open Valorant profile on Chrome" -> "Valorant"."""
    for pattern in _PROFILE_RES:
        m = pattern.search(text.strip(" .!?"))
        if m:
            name = re.sub(r"(?i)^(?:now|then|and|also)\s+", "", m.group("name")).strip()
            name = re.sub(r"(?i)\s+(?:friday|please)$", "", name).strip()
            if name and name.lower() not in ("a", "new", "the", "this", "that", "chrome"):
                return name
    return None


# ── Playing songs ──────────────────────────────────────────────────────

_PLAY_ANYWHERE_RE = re.compile(
    r"\b(?:play|put on|start playing)\s+(?:me\s+)?(?:a\s+|some\s+|the\s+)?(?:song\s+)?(?P<song>.+?)"
    r"(?:\s+(?:song|track|music video|video|gaana))?"
    r"(?:\s+(?:on|in|from|using|via)\s+(?:the\s+)?(?:you ?tube|sp[ao]t+[iy]f[iy]e?|chrome|browser|web)(?:\s+web)?)*"
    r"(?:[\s,.!]+(?:please|for me|now|bye|friday|thanks?|thank you))*[\s.!?]*$", re.I)
_NOT_A_SONG_RE = re.compile(r"\b(?:routine|game|role|part|it safe|along|cards?|chess|cricket|football)\b", re.I)


def parse_play(text: str) -> tuple[str, str] | None:
    """(song, service) from any sentence that asks for a song to play, or None.

    "ok now search youtube on chrome and then play hua mai song bye" -> ("hua mai", "youtube").
    """
    raw = " ".join(text.split())
    m = _PLAY_ANYWHERE_RE.search(raw)
    if not m:
        return None
    song = m.group("song").strip(" ,.")
    song = re.sub(r"(?i)^(?:song|track)\s+", "", song)
    song = re.sub(r"(?i)'s$", "", re.sub(r"(?i)\s+(?:song|track)$", "", song)).strip()
    if not song or _NOT_A_SONG_RE.search(song) or song.lower() in ("it", "that", "this", "music", "something"):
        return None
    service = "spotify" if re.search(r"(?i)\bsp[ao]t+[iy]f[iy]e?\b", raw) else "youtube"
    return song, service


def spotify_track(query: str) -> tuple[str, str] | None:
    """(track id, title) of the best Spotify match, found with a normal web search (no account)."""
    import asyncio

    from friday.web import search

    try:
        results = asyncio.run(search.search(f"site:open.spotify.com/track {query}", 5))
    except Exception:
        return None
    for r in results:
        m = re.search(r"open\.spotify\.com/(?:intl-\w+/)?track/([A-Za-z0-9]{22})", r.url)
        if m:
            title = re.split(r"\s+[-|]\s+", r.title)[0].strip() or query
            return m.group(1), title
    return None


# ── Dictation requests ─────────────────────────────────────────────────

_DICTATE_RE = re.compile(
    r"\b(?:dictat\w*|(?:write|type|note)\s+(?:down\s+)?(?:what(?:ever)?|everything)\s+i\s+(?:say|speak|tell|dictate|am "
    r"(?:saying|speaking|dictating|telling))|take\s+(?:a\s+)?dictation|(?:i'?ll|i will|let me)\s+dictate|"
    r"(?:start|begin|keep)\s+(?:writing|typing)|write\s+as\s+i\s+(?:speak|say|talk))\b", re.I)
_NOTEPAD_RE = re.compile(r"\b(?:notepad|text file|txt|new file|a file|document|word file)\b", re.I)
_INITIAL_RE = re.compile(r"\b(?:start|begin|keep)\s+(?:writing|typing)\s*(?:that|this|:)?\s*(?P<text>.+)$", re.I)


def parse_dictation(text: str) -> dict | None:
    """{"notepad": bool, "initial": str} for "make a notepad file and write what I say", else None."""
    raw = " ".join(text.split())
    if not _DICTATE_RE.search(raw):
        return None
    initial = ""
    m = _INITIAL_RE.search(raw)
    if m and not re.match(r"(?i)^(?:what|whatever|everything|in|on|now|down)\b", m.group("text")):
        initial = m.group("text").strip()
    return {"notepad": bool(_NOTEPAD_RE.search(raw)), "initial": initial}


def is_windows() -> bool:
    return sys.platform == "win32"


def open_music(target: str, launch) -> None:
    """Open a song: web links in Chrome (where the boss is signed in), others with ``launch``.

    Spotify's web player doesn't start by itself, so once its tab is in front
    Friday presses Space, the web player's play/pause key.
    """
    exe = chrome_exe() if target.startswith(("http://", "https://")) else None
    if not exe:
        launch(target)
    else:
        subprocess.Popen([exe, target], close_fds=True)
    if "open.spotify.com/track/" in target and is_windows():
        import threading

        threading.Thread(target=_press_play_on_spotify_web, name="friday-spotify-play", daemon=True).start()


def _press_play_on_spotify_web(wait: float = 15.0) -> bool:
    import time

    from friday.voice import dictation

    user32 = dictation._user32
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        hwnd = user32.GetForegroundWindow()
        buf = __import__("ctypes").create_unicode_buffer(300)
        user32.GetWindowTextW(hwnd, buf, 300)
        title = buf.value.lower()
        if "spotify" in title and "chrome" in title or title.endswith("| spotify"):
            time.sleep(3.0)  # the player needs a moment after the title appears
            if user32.GetForegroundWindow() == hwnd:
                dictation._send([dictation._key(0x20), dictation._key(0x20, flags=dictation.KEYEVENTF_KEYUP)])
                return True
            return False
        time.sleep(0.3)
    return False


# ── "Only listen to my voice" ──────────────────────────────────────────

_VOICE_ENROL_RE = re.compile(
    r"\b(?:(?:learn|remember|recogni[sz]e|enrol+|register|save|train on)\s+(?:my|the boss'?s?)\s+voice|"
    r"(?:only|just)\s+(?:listen|respond|reply|obey|follow)\s+(?:to\s+)?(?:me|my (?:voice|commands?))|"
    r"(?:listen|respond)\s+(?:to\s+)?(?:only\s+)?my voice only|my voice only)\b", re.I)
_VOICE_OPEN_RE = re.compile(
    r"\b(?:listen to (?:everyone|everybody|anyone|all voices)|anyone can (?:use|talk to) you|"
    r"forget my voice|stop checking (?:my )?voice|turn off voice (?:check|lock|recognition))\b", re.I)


def parse_voice_lock(text: str) -> str | None:
    """"enrol" for "learn my voice / only listen to me", "open" for "listen to everyone"."""
    if _VOICE_OPEN_RE.search(text):
        return "open"
    if _VOICE_ENROL_RE.search(text):
        return "enrol"
    return None


# ── Song names Whisper should know ─────────────────────────────────────

_KNOWN_SONGS = [
    "Darkhast", "Kesariya", "Hua Main", "Tum Hi Ho", "Channa Mereya", "Apna Bana Le", "Raataan Lambiyan",
    "Pehle Bhi Main", "Satranga", "Heeriye", "Chaleya", "Tere Vaaste", "Phir Aur Kya Chahiye", "O Maahi",
    "Agar Tum Saath Ho", "Ilahi", "Kabira", "Tujhe Kitna Chahne Lage", "Shayad", "Jhoome Jo Pathaan",
    "Maan Meri Jaan", "Excuses", "Brown Munde", "Lover", "Softly", "Arjan Vailly", "Husn", "Khairiyat",
]
SONGS_PATH = ROOT_DIR / "data" / "voice" / "songs.json"


def _played_songs() -> list[str]:
    try:
        return [str(s) for s in json.loads(SONGS_PATH.read_text(encoding="utf-8"))][-40:]
    except (OSError, ValueError):
        return []


def remember_song(name: str) -> None:
    """Songs the boss played become hints, so they're heard right next time."""
    name = re.split(r"\s+[-|(]\s*|\s*\(", name.strip())[0].strip()
    if not name or len(name) > 40:
        return
    songs = [s for s in _played_songs() if s.lower() != name.lower()] + [name]
    try:
        SONGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SONGS_PATH.write_text(json.dumps(songs[-40:], ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def song_prompt() -> str:
    names = list(dict.fromkeys(_played_songs()[::-1] + _KNOWN_SONGS))[:45]
    return "Friday, play " + ", ".join(names) + " on Spotify or YouTube. Hindi and Punjabi song names."


# ── "search google for ..." opens the results page ─────────────────────

_SITES = {
    "google": "https://www.google.com/search?q={}",
    "youtube": "https://www.youtube.com/results?search_query={}",
    "bing": "https://www.bing.com/search?q={}",
    "amazon": "https://www.amazon.in/s?k={}",
    "flipkart": "https://www.flipkart.com/search?q={}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
    "maps": "https://www.google.com/maps/search/{}",
    "google maps": "https://www.google.com/maps/search/{}",
}
_SITE_NAMES = "|".join(sorted((re.escape(k) for k in _SITES), key=len, reverse=True))
_WEB_SEARCH_RES = [
    # "search google for best pizza", "search for X on youtube", "look up X on amazon"
    re.compile(rf"^(?:please\s+)?(?:search|look up|find)\s+(?:on\s+)?(?P<site>{_SITE_NAMES})\s+(?:for\s+)?(?P<q>.+)$", re.I),
    re.compile(rf"^(?:please\s+)?(?:search|look up|find)\s+(?:for\s+)?(?P<q>.+?)\s+(?:on|in)\s+(?P<site>{_SITE_NAMES})$",
               re.I),
]


def parse_web_search(raw: str) -> tuple[str, str] | None:
    """('google', 'best pizza in jaipur') for "search google for best pizza in jaipur"."""
    text = " ".join(raw.strip(" .!?").split())
    for pattern in _WEB_SEARCH_RES:
        m = pattern.match(text)
        if m:
            query = m.group("q").strip(" .,!?")
            if query:
                return m.group("site").lower(), query
    return None


def web_search(site: str, query: str) -> str:
    """Open the site's search results in the default browser."""
    import urllib.parse
    import webbrowser

    url = _SITES.get(site, _SITES["google"]).format(urllib.parse.quote_plus(query))
    webbrowser.open(url)
    return f"Searching {site.title()} for {query}."
