"""
``friday screen``: Friday clicks, types and points in your apps.

    friday screen do "in Notepad type hello and save it as hello.txt"
    friday screen do "turn on bold" --app word --mode dry-run
    friday screen guide "where is the page setup option?"
    friday screen run "press ctrl+s"               (command lines, screen-pixel coordinates)
    friday screen look                             (what Friday sees: the active window's buttons and fields)
    friday screen notes add excel "Put totals in bold"
    friday screen status

By voice: "Friday, scroll down", "Friday, in Notepad type hello", "Friday,
click the Save button", "Friday, show me where the bold button is".
Esc twice stops her; moving the mouse or typing stops her too.
"""

import sys
import time
from typing import Optional

import typer
from rich.markup import escape
from rich.text import Text

from friday.display import console, show_error, show_info

screen_app = typer.Typer(help="Friday clicks, types and points in your apps (Esc twice stops her).",
                         no_args_is_help=True)
notes_app = typer.Typer(help="Notes Friday follows in one app only.", invoke_without_command=True)
screen_app.add_typer(notes_app, name="notes")

_CONSOLES = {"windowsterminal", "cmd", "powershell", "pwsh", "conhost", "python", "py", "openconsole", "wezterm-gui",
             "alacritty", "mintty"}


def _fail(message: str, code: int = 1):
    show_error(message)
    raise typer.Exit(code)


def _say(message: str) -> None:
    console.print(Text(f"  {message}"))


def _speaking() -> bool:
    return bool(getattr(console, "record", False))


def _step_printer(cmd, outcome) -> None:
    if _speaking():
        return  # in a voice session only the result is read out
    marks = {"ok": ("✓", "green"), "would": ("·", "cyan"), "said": ("“", "magenta"), "noted": ("·", "dim"),
             "done": ("✓", "bold green"), "inspect": ("·", "dim")}
    mark, style = marks.get(outcome.status, ("!", "yellow"))
    detail = f"  {outcome.message}" if outcome.message and outcome.status not in ("said",) else ""
    console.print(Text(f"  {mark} {cmd.line()}", style=style) + Text(detail, style="dim"))


def _countdown_if_terminal(app: Optional[str]) -> None:
    """Started from a terminal with no --app: give the user a moment to click the window to work in."""
    if app or not sys.stdin or not sys.stdin.isatty():
        return
    from friday.screen import win

    fg = win.foreground()
    if fg is None or fg.app not in _CONSOLES:
        return
    show_info("Click the window you want me to work in. Starting in 3 seconds (Esc twice stops me)...")
    time.sleep(3)


def _result(result) -> None:
    for line in result.said:
        if line != result.summary:
            _say(line)
    if result.done:
        _say(result.summary)
    else:
        _fail(result.summary)


def do_task(task: str, app: Optional[str] = None, mode: Optional[str] = None, model: Optional[str] = None,
            max_turns: Optional[int] = None, private: bool = False) -> None:
    from friday.screen import agent, planner, win

    settings = agent.Settings.load(mode=mode, max_turns=max_turns, capture="window" if private else None)
    if model:
        settings.model = model if ":" in model else f"ollama:{model}"
    if planner.sends_screen_away(settings.model) and not _speaking():
        show_info(f"Screenshots go to {settings.model.split(':', 1)[0]} for this task "
                  "(set screen.capture: window to send only the app's window).")
    try:
        if _speaking():
            result = agent.run_task(task, app=app, settings=settings)
        else:
            _countdown_if_terminal(app)
            with console.status("[bright_blue]Working on your screen (Esc twice stops me)...[/]", spinner="dots"):
                result = agent.run_task(task, app=app, settings=settings, on_step=_step_printer)
    except win.ScreenUnavailable as exc:
        _fail(str(exc))
    _result(result)


def do_guide(question: str, model: Optional[str] = None) -> None:
    from friday.screen import agent, win

    settings = agent.Settings.load()
    if model:
        settings.model = model if ":" in model else f"ollama:{model}"
    try:
        with console.status("[bright_blue]Looking at your screen...[/]", spinner="dots"):
            result = agent.guide(question, settings=settings)
    except win.ScreenUnavailable as exc:
        _fail(str(exc))
    if not result.done:
        _fail(result.summary)
    _say(result.answer or result.summary)


def run_screen_intent(intent, text: str) -> None:
    """Carry out a screen intent from ``friday ask`` or the voice loop."""
    from friday.screen import agent, notes, win

    if intent.kind == "screen_do":
        try:
            _say(agent.run_instant(intent.extra.get("commands") or []))
        except win.ScreenUnavailable as exc:
            _fail(str(exc))
    elif intent.kind == "screen_task":
        do_task(intent.title or text, app=intent.extra.get("app"))
    elif intent.kind == "screen_guide":
        do_guide(intent.title or text)
    elif intent.kind == "screen_note":
        try:
            app = notes.add(intent.extra.get("app") or "", intent.title)
        except notes.NotesError as exc:
            _fail(str(exc))
        _say(f"Got it. In {app} I'll {intent.title[0].lower() + intent.title[1:]}.")


# ── Commands ───────────────────────────────────────────────────────────


@screen_app.command("do")
def do_cmd(
    task: list[str] = typer.Argument(..., help="What to do, e.g. \"in Notepad type hello and save it\""),
    app: Optional[str] = typer.Option(None, "--app", "-a", help="Bring this app to the front first (opens it if needed)"),
    mode: Optional[str] = typer.Option(None, "--mode", "-m", help="drive | background | dry-run | guide"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what Friday would do; change nothing"),
    model: Optional[str] = typer.Option(None, "--model", help="e.g. ollama:qwen2.5vl:7b or openrouter:google/gemini-2.5-flash"),
    max_turns: Optional[int] = typer.Option(None, "--max-turns", help="Most looks at the screen (default 15)"),
    private: bool = typer.Option(False, "--private", help="Send only the app's window, not the whole screen"),
):
    """Do a task in your apps: Friday looks, clicks, types and checks until it's done."""
    from friday.screen.agent import MODES

    chosen = "dry-run" if dry_run else mode
    if chosen and chosen not in MODES:
        _fail(f"Mode must be one of: {', '.join(MODES)}", code=2)
    do_task(" ".join(task), app=app, mode=chosen, model=model, max_turns=max_turns, private=private)


@screen_app.command("guide")
def guide_cmd(
    question: list[str] = typer.Argument(..., help="e.g. \"where is the page setup option?\""),
    model: Optional[str] = typer.Option(None, "--model", help="Screen model to use"),
):
    """Ask how to do something: Friday answers and points at it on your screen (never clicks)."""
    do_guide(" ".join(question), model=model)


@screen_app.command("run")
def run_cmd(
    lines: list[str] = typer.Argument(..., help='One or more command lines, e.g. "press ctrl+s" "type \\"hi\\""'),
    dry_run: bool = typer.Option(False, "--dry-run", help="Check the lines; change nothing"),
):
    """Run screen command lines yourself (coordinates are real screen pixels)."""
    from friday.screen import agent, win

    text = "\n".join(lines)
    try:
        results = agent.run_lines(text, mode="dry-run" if dry_run else "drive")
    except win.ScreenUnavailable as exc:
        _fail(str(exc))
    failed = False
    for cmd, outcome in results:
        if cmd is None:
            console.print(Text(f"  ! {outcome.message}", style="yellow"))
            failed = True
            continue
        _step_printer(cmd, outcome)
        failed = failed or outcome.status in ("error", "denied", "declined", "stopped")
    if failed:
        raise typer.Exit(1)


@screen_app.command("look")
def look_cmd(
    save: Optional[str] = typer.Option(None, "--save", help="Also save the screenshot Friday would send (PNG)"),
    private: bool = typer.Option(False, "--private", help="Only the active window"),
):
    """Show what Friday sees: the active app and its buttons and fields."""
    from friday.screen import agent, win

    settings = agent.Settings.load(capture="window" if private else None)
    try:
        frame, elements = agent._look(settings)
    except win.ScreenUnavailable as exc:
        _fail(str(exc))
    w = frame.window
    if w is not None:
        console.print(f"  [bold]{escape(w.app or '?')}[/] - {escape(w.title[:80])}")
    console.print(f"  Screenshot: {frame.width}x{frame.height} (screen {frame.full.size[0]}x{frame.full.size[1]} "
                  f"at {frame.left},{frame.top})", highlight=False)
    if not elements:
        show_info("No buttons or fields listed for this window (UI Automation found none, or isn't available).")
    for line in agent._element_lines(elements, frame, settings.coords):
        console.print(f"  {escape(line)}")
    if save:
        with open(save, "wb") as fh:
            fh.write(frame.png())
        show_info(f"Saved {save}")


@screen_app.command("status")
def status_cmd():
    """Can Friday control the screen here? Which model, which mode?"""
    import asyncio

    from friday.screen import agent, planner, uia, win

    settings = agent.Settings.load()
    ok = Text("ok", style="green")
    console.print("[bold]Screen control[/]")
    console.print(Text("  Clicking and typing: ") + (ok if win.IS_WINDOWS else Text("Windows only", style="yellow")))
    problem = uia.available() if win.IS_WINDOWS else "Windows only"
    console.print(Text("  Buttons by name (UI Automation): ")
                  + (ok if not problem else Text(problem, style="yellow")))
    console.print(f"  Mode: {settings.mode}  (Esc twice stops; your mouse or keyboard stops her: "
                  f"{'on' if settings.takeover else 'off'})", highlight=False)
    console.print(f"  Screen model: {escape(settings.model)}"
                  + ("  [yellow](screenshots leave this PC)[/]" if planner.sends_screen_away(settings.model) else ""),
                  highlight=False)
    provider, _, model = settings.model.partition(":")
    if provider == "ollama":
        from friday.models import ollama_client

        installed = asyncio.run(ollama_client.list_models())
        have = any(m == model or m.split(":")[0] == model or m == f"{model}:latest" for m in installed)
        console.print(Text("  Model installed: ") + (ok if have else Text(f"no - run: ollama pull {model}",
                                                                            style="yellow")))
    console.print(f"  Without a vision model: plans from the button list with {escape(planner.text_spec())}",
                  highlight=False)
    console.print(f"  Capture: {settings.capture}, {settings.max_width}px wide; overlay: "
                  f"{'on' if settings.overlay else 'off'}", highlight=False)


@notes_app.callback()
def notes_list(ctx: typer.Context):
    """List per-app notes."""
    if ctx.invoked_subcommand:
        return
    from friday.screen import notes

    data = notes.all_notes()
    if not data:
        show_info('No app notes yet. Add one: friday screen notes add excel "Put totals in bold"')
        return
    for app, items in data.items():
        console.print(f"  [bold]{escape(app)}[/]")
        for i, note in enumerate(items, 1):
            console.print(f"    {i}. {escape(note)}")


@notes_app.command("add")
def notes_add(app: str = typer.Argument(..., help="App name, e.g. excel"),
              note: list[str] = typer.Argument(..., help="What Friday should do in that app")):
    """Add a note Friday follows only in one app."""
    from friday.screen import notes

    try:
        key = notes.add(app, " ".join(note))
    except notes.NotesError as exc:
        _fail(str(exc), code=2)
    console.print(Text(f"  ✓ Saved for {key}.", style="green"))


@notes_app.command("remove")
def notes_remove(app: str = typer.Argument(...),
                 number: Optional[int] = typer.Argument(None, help="Which note (default: all of them)")):
    """Remove one note, or all notes, for an app."""
    from friday.screen import notes

    try:
        removed = notes.remove(app, number)
    except notes.NotesError as exc:
        _fail(str(exc), code=2)
    if not removed:
        _fail(f"No notes for {app}.")
    console.print(Text(f"  ✓ Removed {removed} note{'s' if removed != 1 else ''}.", style="green"))


def register(app: typer.Typer) -> None:
    app.add_typer(screen_app, name="screen")

    @app.command("mcp")
    def mcp_cmd():
        """Serve Friday's screen control to other AI agents (Claude Code, Codex, Cursor) over MCP (stdio)."""
        from friday.screen.mcp import serve

        serve()
