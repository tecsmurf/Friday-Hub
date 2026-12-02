"""
Your own voice shortcuts: one phrase runs several requests.

    "Friday, when I say good night, read tomorrow's agenda, set an alarm for 7am and lock my computer"
    "Friday, good night"   -> does all three, in order

Shortcuts live in ``data/shortcuts.json`` (made by voice or `friday shortcut add`)
plus any under ``shortcuts:`` in friday.yaml. Each step is an ordinary request,
so the usual safety questions still apply to every step.
"""

import json
import re
from pathlib import Path

from friday.config import ROOT_DIR

SHORTCUTS_PATH = ROOT_DIR / "data" / "shortcuts.json"

_CREATE_RE = re.compile(
    r"^(?:when(?:ever)? i say|if i say|create a shortcut(?: called)?|make a shortcut(?: called)?|new shortcut)\s+"
    r"[\"'“]?(?P<phrase>.+?)[\"'”]?\s*[,:]\s*(?:you should\s+|please\s+|then\s+)?(?P<steps>.+)$|"
    r"^(?:when(?:ever)? i say)\s+[\"'“]?(?P<phrase2>[^,]+?)[\"'”]?\s+(?:you should|please|then|do)\s+(?P<steps2>.+)$"
    r"|^(?:when(?:ever)? i say)\s+[\"'“]?(?P<phrase3>\w+(?:\s+\w+){0,2}?)[\"'”]?\s+(?P<steps3>(?:set|read|tell|lock|"
    r"open|play|turn|mute|start|show|check|remind|add|give|brief|send|pause|book|close|search|research|run)\b.+)$",
    re.I)
_DELETE_RE = re.compile(r"^(?:delete|remove|forget)\s+(?:the\s+)?shortcut\s+[\"'“]?(.+?)[\"'”]?$", re.I)
_SPLIT_RE = re.compile(r"\s*(?:,\s*(?:and\s+)?(?:then\s+)?|\s+and then\s+|\s+then\s+|\s+and\s+(?=(?:set|read|tell|"
                       r"lock|open|play|turn|mute|start|show|check|what|remind|add|give|brief|send|pause|book|"
                       r"close|search|research|run)\b))", re.I)


def norm(phrase: str) -> str:
    phrase = re.sub(r"[^\w\s']", " ", phrase.lower())
    return re.sub(r"\s+", " ", phrase).strip()


def split_steps(text: str) -> list[str]:
    return [s.strip(" .") for s in _SPLIT_RE.split(text) if s and s.strip(" .")]


def _saved(path: Path | None = None) -> dict[str, list[str]]:
    path = path or SHORTCUTS_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {norm(k): [str(s) for s in v] for k, v in data.items() if isinstance(v, list)}
    except (OSError, ValueError):
        return {}


def all_shortcuts(path: Path | None = None) -> dict[str, list[str]]:
    from friday.config import config

    found = {norm(k): [str(s) for s in (v if isinstance(v, list) else [v])]
             for k, v in (config.get("shortcuts") or {}).items()}
    found.update(_saved(path))
    return found


def lookup(text: str, path: Path | None = None) -> list[str] | None:
    return all_shortcuts(path).get(norm(text))


def save(phrase: str, steps: list[str], path: Path | None = None) -> None:
    path = path or SHORTCUTS_PATH
    data = _saved(path)
    data[norm(phrase)] = steps
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def delete(phrase: str, path: Path | None = None) -> bool:
    path = path or SHORTCUTS_PATH
    data = _saved(path)
    if data.pop(norm(phrase), None) is None:
        return False
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return True


def parse_create(text: str) -> tuple[str, list[str]] | None:
    m = _CREATE_RE.match(" ".join(text.split()))
    if not m:
        return None
    phrase = (m.group("phrase") or m.group("phrase2") or m.group("phrase3") or "").strip()
    steps = split_steps(m.group("steps") or m.group("steps2") or m.group("steps3") or "")
    if not phrase or not steps:
        return None
    return phrase, steps


def parse_delete(text: str) -> str | None:
    m = _DELETE_RE.match(" ".join(text.split()))
    return m.group(1).strip() if m else None


# ── CLI: friday shortcut list | add | rm ───────────────────────────────


def register(app) -> None:
    import typer
    from rich.markup import escape

    from friday.display import console, show_info

    shortcut_app = typer.Typer(help="Your voice shortcuts: one phrase runs several requests.", no_args_is_help=True)

    @shortcut_app.command("list")
    def list_cmd():
        """Show your shortcuts."""
        found = all_shortcuts()
        if not found:
            show_info('No shortcuts yet. Say e.g. "Friday, when I say good night, lock my computer and mute".')
            return
        for phrase, steps in sorted(found.items()):
            console.print(f"  [bold]{escape(phrase)}[/]: {escape('; '.join(steps))}")

    @shortcut_app.command("add")
    def add_cmd(phrase: str = typer.Argument(..., help='What you say, e.g. "good night"'),
                steps: list[str] = typer.Argument(..., help="Requests to run, in order")):
        """Add or replace a shortcut."""
        save(phrase, steps)
        console.print(f"  ✓ Saved [bold]{escape(norm(phrase))}[/].")

    @shortcut_app.command("rm")
    def rm_cmd(phrase: str):
        """Delete a shortcut."""
        if not delete(phrase):
            show_info(f"No shortcut called {phrase}.")
            raise typer.Exit(1)
        console.print(f"  ✓ Deleted {escape(norm(phrase))}.")

    app.add_typer(shortcut_app, name="shortcut")
