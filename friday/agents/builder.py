"""
"Friday, make a full production-level app for X."

Friday makes a new folder under ~/FridayProjects, writes the request into
SPEC.md and hands the job to the strongest builder on this PC:

* Claude Code (the ``claude`` CLI), when installed: it plans, writes the
  code, adds tests and runs them inside that folder only. Friday asks you
  first, because it uses your Claude plan.
* otherwise Friday's own local coding agent (Qwen3 4B): fine for small
  apps and scripts, not for big production systems.

The build runs in the background; Friday tells you (out loud, and with a
desktop notification) when it finishes, with a short report. The log is in
the project folder (build.log).
"""

import logging
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

PROJECTS_DIR = Path(os.environ.get("FRIDAY_PROJECTS_DIR", Path.home() / "FridayProjects"))
TIMEOUT_SECONDS = 60 * 60

_PROMPT = """You are building a complete, production-quality application in the current folder.

What the user asked for (by voice, so read it generously):
{request}

Work like a senior engineer:
1. Write PLAN.md first: features, stack (prefer Python or a simple web stack that runs on Windows without paid
   services), folder layout, and how to run and test it.
2. Build it fully in this folder only. No placeholders or TODOs for core features. Handle errors and validate input.
3. Add automated tests and run them until they pass.
4. Write README.md: what it does, how to install, run and test it.
5. Don't push anywhere, don't publish, don't use paid APIs or keys, and don't touch files outside this folder.
6. End with a short plain-English report (under 80 words): what you built, how to run it, test results.
"""


@dataclass
class Build:
    name: str
    folder: Path
    builder: str
    started: datetime


def claude_cli() -> str | None:
    """The Claude Code CLI on this PC (PATH, or the standalone installer's ~/.local/bin)."""
    found = shutil.which(os.environ.get("CLAUDE_CODE_CMD", "claude"))
    if found:
        return found
    for candidate in (Path.home() / ".local/bin/claude.exe", Path.home() / ".local/bin/claude"):
        if candidate.exists():
            return str(candidate)
    return None


def project_name(request: str) -> str:
    words = re.sub(r"(?i)\b(?:a|an|the|full|complete|production[- ]?level|production[- ]?ready|software|app|"
                   r"application|program|tool|website|for|me|to|that|which|make|build|create|please)\b", " ", request)
    words = re.sub(r"[^a-z0-9]+", "-", words.lower()).strip("-")
    return "-".join(words.split("-")[:5]) or "friday-app"


def new_folder(request: str) -> Path:
    base = PROJECTS_DIR / project_name(request)
    folder, n = base, 2
    while folder.exists():
        folder, n = base.with_name(f"{base.name}-{n}"), n + 1
    folder.mkdir(parents=True)
    (folder / "SPEC.md").write_text(f"# Request\n\n{request}\n\n_Asked {datetime.now():%d %b %Y %H:%M}_\n",
                                    encoding="utf-8")
    return folder


def _announce(title: str, body: str) -> None:
    try:
        from friday.assistant import notify

        notify.notify(title, body)
    except Exception as exc:
        log.info("Couldn't announce the build result: %s", exc)


def _run_claude(cli: str, request: str, build: Build) -> None:
    logfile = build.folder / "build.log"
    try:
        with open(logfile, "w", encoding="utf-8") as out:
            done = subprocess.run([cli, "-p", "--permission-mode", "acceptEdits",
                                   "--allowedTools", "Bash,Read,Write,Edit,Glob,Grep"],
                                  input=_PROMPT.format(request=request), text=True, cwd=build.folder,
                                  stdout=out, stderr=subprocess.STDOUT, timeout=TIMEOUT_SECONDS,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        report = logfile.read_text(encoding="utf-8", errors="replace").strip()[-600:]
        ok = done.returncode == 0
    except subprocess.TimeoutExpired:
        ok, report = False, "It ran for an hour without finishing; what it made so far is in the folder."
    except Exception as exc:
        ok, report = False, f"Claude Code couldn't run: {exc}"
    title = f"{build.name} is ready" if ok else f"{build.name}: build stopped"
    _announce(title, f"{report} Folder: {build.folder}")


def _run_local(request: str, build: Build) -> None:
    from friday.agents import team

    task = (f"Build this in the folder {build.folder} (write every file there with write_file, full paths): "
            f"{request}. Write PLAN.md first, then the code, then README.md with how to run it.")
    try:
        old = team.MAX_STEPS
        team.MAX_STEPS = 25
        try:
            with team.allow_writes_in(build.folder):
                result = team.run_sync(task, "coding")
        finally:
            team.MAX_STEPS = old
        files = [p.name for p in build.folder.iterdir()]
        _announce(f"{build.name}: first version done",
                  f"{result.answer} Files: {', '.join(files)}. Folder: {build.folder}")
    except Exception as exc:
        _announce(f"{build.name}: build failed", f"My local coding agent stopped: {exc}")


def start_build(request: str, confirm=None) -> str:
    """Create the project folder and start building in the background. Returns what to tell the user."""
    from friday.web.safety import ask_user

    confirm = confirm or ask_user
    cli = claude_cli()
    if cli and not confirm("build it with Claude Code, which uses your Claude plan"):
        cli = None
    folder = new_folder(request)
    build = Build(folder.name, folder, "Claude Code" if cli else "my local coding agent", datetime.now())
    target = (lambda: _run_claude(cli, request, build)) if cli else (lambda: _run_local(request, build))
    threading.Thread(target=target, name=f"build-{folder.name}", daemon=False).start()
    extra = "" if cli else (" A small local model can make a first version of small apps; for a big production "
                            "app install Claude Code and ask again.")
    return (f"Started building {build.name} with {build.builder} in {folder}. It plans, writes the code and tests "
            f"it; I'll tell you when it's done.{extra}")
