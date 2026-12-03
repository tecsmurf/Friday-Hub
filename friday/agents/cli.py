"""``friday team``: see Friday's local agents and give one a task directly."""

import typer
from rich.text import Text

from friday.display import console

team_app = typer.Typer(help="Friday's own local agents: research, coding, desktop, planner, mail, general.")


@team_app.command("list")
def list_cmd():
    """Show the agents and the tools each can use."""
    from friday.agents.team import AGENTS

    for a in AGENTS.values():
        console.print(Text(f"  {a.name:<9}", style="bold bright_cyan") + Text(a.description))
        console.print(Text(f"            tools: {', '.join(a.tools)}", style="dim"))


@team_app.command("run")
def run_cmd(
    task: list[str] = typer.Argument(..., help="What to do"),
    agent: str = typer.Option("", "--agent", "-a", help="research | coding | desktop | planner | mail | general"),
):
    """Give a task to the best agent (or the one you name)."""
    from friday.agents.team import AGENTS
    from friday.assistant.cli import do_agent

    if agent and agent not in AGENTS:
        console.print(f"[red]No agent called {agent}.[/] Try: {', '.join(AGENTS)}")
        raise typer.Exit(2)
    do_agent(" ".join(task), agent or None)


@team_app.command("pick")
def pick_cmd(task: list[str] = typer.Argument(..., help="A request")):
    """Show which agent would take a request (without running it)."""
    from friday.agents.team import pick_agent

    console.print(Text(f"  {pick_agent(' '.join(task))}"))


def register(app: typer.Typer) -> None:
    app.add_typer(team_app, name="team")
