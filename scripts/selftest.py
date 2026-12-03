"""
Self-test: give Friday typed requests against the real local models and see what she does.

Runs in a throw-away Friday home (memory, todos and reminders don't touch the
real ones) and nothing opens on screen: launching apps, Chrome and songs is
recorded instead. Writes a report to data/selftest/<time>.md in the real home.

    .venv\\Scripts\\python scripts\\selftest.py            # the built-in list
    .venv\\Scripts\\python scripts\\selftest.py "play darkhast on spotify" "what's the time"
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

REAL_ROOT = Path(__file__).resolve().parents[1]
os.environ["FRIDAY_HOME"] = tempfile.mkdtemp(prefix="friday_selftest_")
sys.path.insert(0, str(REAL_ROOT))

# (request, what a right answer looks like: intent kind expected, and words the answer should contain)
CASES: list[tuple[str, str | None, list[str]]] = [
    ("what's the time", "clock", []),
    ("what's the date today", None, []),
    ("add todo buy milk", "todo", ["milk"]),
    ("show my todos", "list_todos", ["milk"]),
    ("remind me to drink water in 20 minutes", "remind", ["water"]),
    ("what are my reminders", "list_reminders", ["water"]),
    ("remember that my favourite colour is peach", "note_add", []),
    ("what is my favourite colour", None, ["peach"]),
    ("set a timer for 5 minutes", "timer", ["5"]),
    ("play darkhast on spotify", "play", ["darkh"]),
    ("search youtube on chrome and then play hua main song", "play", ["hua main"]),
    ("can you play kesariya song", "play", ["kesariya"]),
    ("open my valorant profile on chrome", "chrome_profile", ["valorant"]),
    ("open notepad", "open_app", ["notepad"]),
    ("how is my computer doing", "pc_status", []),
    ("is my laptop okay", "pc_status", []),
    ("what's the weather in jaipur", "weather", []),
    ("what is the capital of australia", None, ["canberra"]),
    ("who is the prime minister of india", None, ["modi"]),
    ("what is 17 times 23", None, ["391"]),
    ("tell me a joke", None, []),
    ("what can you do", None, []),
    ("thanks", "smalltalk", []),
    ("call me boss", "call_me", ["boss"]),
    ("write a short poem about rain", None, []),
    ("what did I ask you a minute ago", None, []),
    ("what's my battery", "pc_status", []),
    ("is my laptop charging", "pc_status", []),
    ("search google for best pizza in jaipur", "open_search", ["google.com/search"]),
    ("look up iphone 16 on amazon", "open_search", ["amazon"]),
    ("translate good morning to hindi", None, []),
    ("lock my computer", None, ["lock"]),
    ("mute the volume", None, ["mute"]),

]


def _no_screen_side_effects(opened: list[str]) -> None:
    import subprocess
    import webbrowser

    from friday import desktop
    from friday.assistant import actions

    real_popen = subprocess.Popen

    def popen(args, *a, **k):
        first = str(args[0] if isinstance(args, (list, tuple)) else args).lower()
        if any(x in first for x in ("chrome", "notepad", "msedge", "spotify", "explorer")):
            opened.append(" ".join(map(str, args)) if isinstance(args, (list, tuple)) else str(args))
            return real_popen(["cmd", "/c", "exit"], creationflags=0x08000000)
        return real_popen(args, *a, **k)

    subprocess.Popen = popen
    desktop._launch = lambda target: opened.append(f"launch {target}")
    os.startfile = lambda target, *a: opened.append(f"startfile {target}")
    webbrowser.open = lambda url, *a, **k: opened.append(f"browser {url}") or True
    actions._press_play_on_spotify_web = lambda *a, **k: True
    # Lock, volume, brightness, screenshots, sleep: recorded, never done to the real laptop.

    def system_action(action):
        opened.append(f"system {action}")
        return f"(test) {action}"

    desktop.system_action = system_action


def run(cases) -> str:
    from friday import flight
    from friday.voice import session

    opened: list[str] = []
    _no_screen_side_effects(opened)
    lines = [f"# Friday self-test {datetime.now():%Y-%m-%d %H:%M}", ""]
    passed = 0
    for text, want_kind, want_words in cases:
        before = len(flight.recent(10_000))
        opened.clear()
        result: dict = {}
        started = time.monotonic()

        def work(text=text, result=result):
            try:
                result["answer"] = session.handle(text, say=lambda m: None)
            except BaseException as exc:  # noqa: BLE001 - a self-test reports everything
                result["answer"] = f"CRASH {type(exc).__name__}: {exc}"

        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join(120)
        took = time.monotonic() - started
        answer = result.get("answer", "TIMEOUT (120 s)")
        events = flight.recent(10_000)[before:]
        kinds = [e.get("kind") for e in events if e.get("event") == "understood"]
        kind = kinds[-1] if kinds else "?"
        problems = []
        if want_kind and kind != want_kind:
            problems.append(f"understood as {kind}, expected {want_kind}")
        low = (answer + " " + " ".join(opened)).lower()
        problems += [f"answer lacks '{w}'" for w in want_words if w.lower() not in low]
        if answer.startswith(("CRASH", "TIMEOUT")) or "Traceback" in answer:
            problems.append("crashed")
        if took > 30:
            problems.append(f"slow ({took:.0f}s)")
        ok = not problems
        passed += ok
        mark = "PASS" if ok else "FAIL"
        lines.append(f"- **{mark}** `{text}` -> {kind} in {took:.1f}s")
        lines.append(f"  - answer: {answer[:300]!r}")
        if opened:
            lines.append(f"  - would open: {opened[:3]}")
        if problems:
            lines.append(f"  - problems: {'; '.join(problems)}")
        print(lines[-3] if not opened and not problems else "\n".join(lines[-4:]), flush=True)
    lines.insert(1, f"{passed}/{len(cases)} passed")
    return "\n".join(lines)


def main():
    args = sys.argv[1:]
    cases = [(a, None, []) for a in args] if args else CASES
    report = run(cases)
    out = REAL_ROOT / "data" / "selftest" / f"{datetime.now():%Y%m%d-%H%M%S}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(f"\nReport: {out}")
    os._exit(0)


if __name__ == "__main__":
    main()
