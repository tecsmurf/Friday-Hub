"""`friday brain ...`: ask the smart brain, and see or edit what Friday remembers."""

import typer
from rich.markup import escape
from rich.table import Table

from friday.display import console, show_info

brain_app = typer.Typer(help="Friday's brain: models, web answers and memory", no_args_is_help=True)


@brain_app.command("ask")
def ask_cmd(
    question: list[str] = typer.Argument(..., help="Your question"),
    hindi: bool = typer.Option(False, "--hindi", help="Treat it as asked in Hindi (answer in Hindi)"),
    web: bool | None = typer.Option(None, "--web/--no-web", help="Force or skip a web search"),
):
    """Answer a question with the right model, the web when needed, and memory."""
    from friday.brain import smart
    from friday.voice.speech import is_hindi

    text = " ".join(question)
    lang = "hi" if hindi or is_hindi(text) else "en"
    english = text
    if lang == "hi" and is_hindi(text):
        import asyncio

        english = asyncio.run(smart.translate(text, "en"))
    with console.status("[bright_blue]Thinking...[/]"):
        result = smart.answer_sync(english, lang=lang, original=text if lang == "hi" else "", web=web)
    console.print(f"  [bright_cyan]Friday:[/] {escape(result.text)}")
    console.print(f"  [dim]route: {result.route}{' + web' if result.used_web else ''}[/]")
    for url in result.sources:
        console.print(f"  [dim]{escape(url)}[/]")


@brain_app.command("memories")
def memories_cmd(kind: str = typer.Option("", "--kind", help="fact | preference | web | correction | learned | lesson | session | conversation")):
    """List what Friday remembers."""
    from friday.brain import context as ctx

    items = ctx.all_memories(kind or None)
    if not items:
        show_info("Nothing remembered yet.")
        return
    table = Table(show_header=True, header_style="bold cyan")
    for col in ("#", "Kind", "Memory", "When"):
        table.add_column(col)
    for m in items:
        table.add_row(str(m.id), m.kind, escape(m.text[:120]), m.created[:10])
    console.print(table)


@brain_app.command("forget")
def forget_cmd(ids: list[int] = typer.Argument(..., help="Memory numbers from `friday brain memories`")):
    """Forget memories by number."""
    from friday.brain import context as ctx

    show_info(f"Forgot {ctx.forget(ids)} memor{'y' if len(ids) == 1 else 'ies'}.")


@brain_app.command("remember")
def remember_cmd(text: list[str] = typer.Argument(..., help="A fact about you, e.g. my sister is Riya")):
    """Teach Friday a fact."""
    from friday.brain import context as ctx

    said = " ".join(text)
    learned = ctx.learn_from(said)
    if not learned:
        ctx.add("fact", f"The user asked you to remember: {said}", source="said")
    show_info("Got it.")


@brain_app.command("learn")
def learn_cmd(topic: list[str] = typer.Argument(..., help="What to learn about, e.g. electric cars in India")):
    """Read about a topic online and remember it (also: "Friday, go on the internet and learn about ...")."""
    from friday.assistant.cli import do_learn

    do_learn(" ".join(topic))


@brain_app.command("status")
def status_cmd():
    """Which model does what, and how each route has been rated."""
    from friday.brain import smart

    for role, model in smart.models_summary().items():
        console.print(f"  [cyan]{role}:[/] {escape(model or '(not set)')}")
    stats = smart._load_stats()
    for route, counts in stats.items():
        console.print(f"  [dim]{route}: {counts}[/]")


def register(app: typer.Typer) -> None:
    app.add_typer(brain_app, name="brain")
