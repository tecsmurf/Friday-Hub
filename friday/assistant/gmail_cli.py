"""`friday gmail ...`: connect read-only Gmail and hear today's updates."""

from pathlib import Path

import typer
from rich.markup import escape

from friday.display import console, show_error, show_info

gmail_app = typer.Typer(help="Read-only Gmail: today's updates and the follow-ups you owe", no_args_is_help=True)


@gmail_app.command("connect")
def connect_cmd(
    credentials: Path | None = typer.Option(None, "--credentials", "-c",
                                            help="Google 'Desktop app' OAuth client JSON (optional if Calendar is set up)"),
    no_browser: bool = typer.Option(False, "--no-browser", help="Print the sign-in link instead of opening it"),
):
    """Sign in to Gmail with read-only access (Friday can't send, archive or delete)."""
    from friday.assistant import gmail

    try:
        account = gmail.connect(credentials, open_browser=not no_browser)
    except gmail.GmailError as exc:
        show_error(str(exc))
        raise typer.Exit(1) from exc
    show_info(f"Gmail connected (read-only){' for ' + account if account else ''}. Try: friday gmail updates")


@gmail_app.command("disconnect")
def disconnect_cmd():
    """Forget the Gmail sign-in on this PC."""
    from friday.assistant import gmail

    show_info("Gmail disconnected." if gmail.disconnect() else "Gmail wasn't connected.")


@gmail_app.command("status")
def status_cmd():
    from friday.assistant import gmail

    show_info("Gmail is connected (read-only)." if gmail.is_connected() else "Gmail isn't connected. Run: friday gmail connect")


@gmail_app.command("updates")
def updates_cmd(plain: bool = typer.Option(False, "--plain", help="Don't use the AI model for the summary")):
    """Today's email and the follow-ups you owe."""
    from friday.assistant import gmail

    try:
        with console.status("[bright_blue]Reading your email...[/]"):
            lines, today, owed = gmail.daily_updates(use_ai=not plain)
    except gmail.GmailError as exc:
        show_error(str(exc))
        raise typer.Exit(1) from exc
    for line in lines:
        console.print(f"  {escape(line)}")
    if owed:
        console.print("\n  [bold]Follow-ups you owe[/]")
        for m in owed[:10]:
            console.print(f"  - {escape(m.who)}: {escape(m.subject)} [dim]({m.date:%d %b})[/]" if m.date
                          else f"  - {escape(m.who)}: {escape(m.subject)}")


def register(app: typer.Typer) -> None:
    app.add_typer(gmail_app, name="gmail")
