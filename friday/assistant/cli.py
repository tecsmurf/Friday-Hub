"""
Personal-assistant CLI commands: ask, agenda, todo, remind, schedule,
automate, daemon, calendar.
"""

import asyncio
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import typer
from rich import box
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from friday.assistant.timeparse import TimeParseError, format_when, parse_datetime, parse_duration
from friday.display import console, show_error, show_info

todo_app = typer.Typer(help="Manage your to-do list.", no_args_is_help=True)
remind_app = typer.Typer(help="One-off and repeating reminders.", no_args_is_help=True)
automate_app = typer.Typer(help="Recurring automations (briefings, notifications, agent tasks).", no_args_is_help=True)
daemon_app = typer.Typer(help="Background daemon that delivers reminders and runs automations.", no_args_is_help=True)
calendar_app = typer.Typer(help="Google Calendar sync and .ics export.", no_args_is_help=True)


def _assistant():
    from friday.assistant.service import Assistant

    return Assistant()


def _fail(message: str, code: int = 1):
    show_error(message)
    raise typer.Exit(code)


def _when(text: str) -> datetime:
    try:
        return parse_datetime(text)
    except TimeParseError as exc:
        _fail(f"I couldn't understand the time: {exc}. Try e.g. 'tomorrow 3pm' or 'in 2 hours'.", code=2)


def _ok(message: str) -> None:
    console.print(Text("  ✓ ", style="bold green") + Text(message))


def _show_warnings(assistant) -> None:
    for warning in assistant.warnings:
        console.print(Text(f"  ! {warning}", style="yellow"))


def _daemon_hint() -> None:
    show_info("Reminders pop up while `friday daemon run` is running (`friday daemon install` starts it at log-on).")


# ── Results of high-level actions (shared by commands and `ask`) ───────


def do_schedule(title, when, duration=None, location=None, remind_before=None, force=False):
    from friday.assistant.service import SchedulingConflict

    assistant = _assistant()
    try:
        booked = assistant.schedule(title, when, duration_minutes=duration, location=location,
                                    remind_before=remind_before, allow_overlap=force)
    except SchedulingConflict as exc:
        _fail(f"{exc} Use --force to double-book, or pick another time.")
    except ValueError as exc:
        _fail(str(exc), code=2)
    e = booked.event
    where = f" at {e.location}" if e.location else ""
    synced = " (added to Google Calendar)" if e.external_id else ""
    _ok(f"Booked #{e.id} {e.title}{where}: {format_when(e.start)}-{e.end:%H:%M}{synced}")
    _show_warnings(assistant)
    if booked.reminder_at:
        show_info(f"Reminder set for {format_when(booked.reminder_at)}.")
        _daemon_hint()


def do_remind(text, when, repeat=None):
    try:
        reminder = _assistant().remind(text, when, repeat=repeat)
    except (ValueError, TimeParseError) as exc:
        _fail(str(exc), code=2)
    from friday.assistant.recurrence import describe

    extra = f", repeating {describe(reminder.rule)}" if reminder.rule else ""
    _ok(f"Reminder #{reminder.id} '{reminder.text}' at {format_when(reminder.due)}{extra}")
    _daemon_hint()


def do_todo(title, due=None, priority=2):
    try:
        todo = _assistant().add_todo(title, due=due, priority=priority)
    except ValueError as exc:
        _fail(str(exc), code=2)
    due_s = f" (due {format_when(todo.due)})" if todo.due else ""
    _ok(f"Added todo #{todo.id}: {todo.title}{due_s}")


def do_automate(schedule, action, payload=None, name=None):
    try:
        auto = _assistant().automate(schedule, action, payload, name=name)
    except (ValueError, TimeParseError) as exc:
        _fail(str(exc), code=2)
    _ok(f"Automation #{auto.id} '{auto.name}' runs {auto.schedule}; first run {format_when(auto.next_run)}")
    _daemon_hint()


def show_agenda(day: datetime | None = None):
    assistant = _assistant()
    text = assistant.briefing(day)
    head, _, body = text.partition("\n")
    console.print(f"[bold bright_cyan]{escape(head)}[/]")
    console.print(Text(body))
    _show_warnings(assistant)


def show_todos(include_done=False):
    todos = _assistant().store.list_todos(include_done=include_done)
    if not todos:
        show_info("No todos. Add one with: friday todo add \"buy milk\" --due friday")
        return
    table = Table(box=box.ROUNDED, border_style="bright_blue", title="[bold bright_cyan]Todos[/]")
    table.add_column("#", justify="right", style="dim")
    table.add_column("Todo")
    table.add_column("Due", style="cyan")
    table.add_column("Pri", justify="center")
    now = datetime.now()
    for t in todos:
        title = Text(t.title, style="strike dim" if t.done_at else "")
        due = format_when(t.due) if t.due else "-"
        if t.due and t.due < now and not t.done_at:
            due = f"[red]{escape(due)} (overdue)[/]"
        else:
            due = escape(due)
        table.add_row(str(t.id), title, due, {1: "[red]high[/]", 2: "", 3: "[dim]low[/]"}[t.priority])
    console.print(table)


# ── Spoken-style requests: time, briefing, cancel, done, free, chat ────


def _greeting(now: datetime | None = None) -> str:
    hour = (now or datetime.now()).hour
    return "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"


def show_clock(now: datetime | None = None):
    now = now or datetime.now()
    console.print(Text(f"  It's {now:%H:%M} on {now:%A} {now.day} {now:%B %Y}."))


def show_briefing(day: datetime | None = None):
    console.print(Text(f"  {_greeting()}.", style="bold"))
    if _cfg_assistant().get("location"):
        from friday.assistant import extras

        try:
            console.print(Text(f"  {extras.weather(None, day)}"))
        except Exception as exc:  # the briefing never fails over the weather
            import logging

            logging.getLogger(__name__).info("Weather unavailable for the briefing: %s", exc)
    show_agenda(day)


def _confirm(question: str) -> bool:
    from friday.web.safety import ask_user

    return ask_user(question)


def do_cancel_matching(description: str, day: datetime | None = None):
    """Cancel the appointment the user described (asks first)."""
    assistant = _assistant()
    matches = assistant.find_events(description, day)
    if not matches:
        what = f" '{description}'" if description else ""
        when = f" on {day:%A %d %B}" if day else ""
        _fail(f"I couldn't find an upcoming appointment{what}{when}.")
    if len(matches) > 1:
        names = "; ".join(f"{e.title} {format_when(e.start)}" for e in matches[:4])
        _fail(f"Which one? I found {len(matches)}: {names}. Say the name or the day.")
    event = matches[0]
    if not _confirm(f"cancel {event.title} on {format_when(event.start)}"):
        show_info(f"Okay, I kept {event.title}.")
        return
    if not assistant.cancel(event.id):
        _fail(f"{event.title} was already cancelled.")
    _ok(f"Cancelled {event.title} ({format_when(event.start)}).")
    _show_warnings(assistant)


def do_complete_matching(description: str):
    """Tick off the todo the user described."""
    assistant = _assistant()
    matches = assistant.find_todos(description)
    if not matches:
        _fail(f"I couldn't find a todo matching '{description}'.")
    if len(matches) > 1:
        names = "; ".join(t.title for t in matches[:4])
        _fail(f"Which one? I found {len(matches)}: {names}.")
    todo = matches[0]
    assistant.store.complete_todo(todo.id)
    left = len(assistant.store.list_todos())
    _ok(f"Marked '{todo.title}' as done. {left or 'No'} todo{'' if left == 1 else 's'} left.")


def show_free(day: datetime | None = None, minutes: int | None = None):
    assistant = _assistant()
    now = datetime.now()
    after = None
    if day and day.date() > now.date():
        after = day.replace(hour=0, minute=0, second=0, microsecond=0)
    need = minutes or 60
    slot = assistant.find_free_slot(need, after=after)
    _show_warnings(assistant)
    if not slot:
        _fail("I couldn't find a free slot in working hours in the next two weeks.")
    length = f"{need // 60} hour{'s' if need >= 120 else ''}" if need % 60 == 0 else f"{need} minutes"
    _ok(f"You're free for {length} from {format_when(slot)}.")


_CHAT_SYSTEM = (
    "You are Friday, a helpful, witty personal assistant like J.A.R.V.I.S. Answer in at most three short "
    "sentences that sound natural when read aloud: no markdown, lists, links or code. If the question needs "
    "live information you don't have (news, weather, prices, scores), say so briefly and suggest asking you "
    "to search or research it. Today is {today}."
)


def _notes_context(text: str) -> str:
    """Things the user asked Friday to remember that may answer the question."""
    from friday.assistant import extras

    notes = extras.find_notes(text) if any(len(w) > 3 for w in text.split()) else []
    if not notes or len(notes) == len(extras.all_notes()) and len(notes) > 3:
        return ""
    return "\nThings the user asked you to remember (use them if relevant): " + "; ".join(n.text for n in notes)


def do_updates() -> None:
    """Today's updates: email (read-only Gmail) with follow-ups you owe, then your day."""
    from friday.assistant import gmail

    if gmail.is_connected():
        try:
            with console.status("[bright_blue]Reading your email...[/]", spinner="dots"):
                lines, _today, _owed = gmail.daily_updates()
            for line in lines:
                console.print(Text(f"  {line}"))
        except gmail.GmailError as exc:
            console.print(Text(f"  I couldn't read your email: {exc}"))
        except Exception as exc:
            console.print(Text(f"  I couldn't read your email right now ({exc})."))
    else:
        console.print(Text("  Gmail isn't connected yet, so I can't read your email. Run friday gmail connect once."))
    try:
        svc = _assistant()
        now = datetime.now()
        events = svc.store.events_between(now, now.replace(hour=23, minute=59))
        if events:
            console.print(Text("  Still today: " + "; ".join(f"{e.title} at {e.start:%H:%M}" for e in events[:4]) + "."))
        todos = svc.store.list_todos()
        if todos:
            console.print(Text(f"  You have {len(todos)} open todo{'s' if len(todos) != 1 else ''}, starting with "
                               f"{todos[0].title}."))
    except Exception:
        pass


def _ctx_add(kind: str, text: str) -> None:
    try:
        from friday.brain import context as ctx

        ctx.add(kind, text, source="said")
    except Exception as exc:  # memory is a bonus
        import logging

        logging.getLogger(__name__).info("Couldn't save to memory: %s", exc)


def _ctx_search(query: str, min_score: float = 0.5) -> list:
    try:
        from friday.brain import context as ctx

        return ctx.search(query, limit=5, min_score=min_score)
    except Exception:
        return []


def _ctx_spoken(mem) -> str:
    """A memory in words fit to say back to the user."""
    import re

    text = re.sub(r"^The user asked you to remember:\s*", "", mem.text)
    text = re.sub(r"^The user says: I\b", "you", text)
    text = re.sub(r"^The user's\b", "your", text)
    text = re.sub(r"^The user is\b", "you're", text)
    text = re.sub(r"^Q: .*? A: ", "", text)
    return text


async def chat_answer(text: str) -> str:
    """A short spoken-style answer.

    Goes through Friday's smart brain (two models, web search, shared memory);
    falls back to one plain model call if that fails.
    """
    from friday.models import router as model_router

    try:
        from friday.brain import context as ctx
        from friday.brain import smart
        from friday.voice import language

        ctx.learn_from(text)
        lang = language.current() if language.replies_in_hindi() else "en"
        result = await smart.answer(text, lang=lang, original=language.original() if lang == "hi" else "")
        return result.text
    except Exception as exc:
        import logging

        logging.getLogger(__name__).info("Smart answer failed (%s); asking the model directly", exc)

    response = await model_router.chat(
        messages=[{"role": "system", "content": _CHAT_SYSTEM.format(today=f"{datetime.now():%A %d %B %Y, %H:%M}")
                   + _notes_context(text)},
                  {"role": "user", "content": text}],
        role="fast", max_tokens=300,
    )
    import re

    answer = re.sub(r"<think>.*?</think>", "", response["content"] or "", flags=re.S).strip()
    if not answer:
        raise ValueError("empty answer")
    return answer


def do_chat(text: str):
    """Answer a question; hand it to a coding agent when no LLM is reachable."""
    try:
        with console.status("[bright_blue]Thinking...[/]", spinner="dots"):
            answer = asyncio.run(chat_answer(text))
    except Exception as exc:
        import logging

        from friday.assistant import extras

        notes = extras.find_notes(text)
        words = [w for w in text.lower().split() if len(w) > 3]
        if notes and words and sum(w.strip("?") in notes[0].text.lower() for w in words) >= 2:
            console.print(Text(f"  You told me {notes[0].text}."))  # "what's the wifi password" with no model
            return
        logging.getLogger(__name__).info("Chat model unavailable (%s)", exc)
        _fail("My local brain isn't answering right now. Is Ollama running? Start it with: ollama serve")
    console.print(Text(f"  {answer}"))


# ── Your computer: apps, system controls, coding in a project ───────────


def do_voice_lock(action: str) -> None:
    from friday.voice import speaker_id

    if action == "open":
        speaker_id.set_enabled(False)
        console.print(Text("  Okay, I'll listen to everyone again. Say \"Friday, learn my voice\" to lock it to you."))
        return
    if not _speaking():
        console.print(Text("  I learn your voice by listening: say \"Friday, learn my voice\"."))
        return
    if speaker_id.enrolled() and not speaker_id.enabled():
        speaker_id.set_enabled(True)
    speaker_id.request_enrol()
    console.print(Text("  Okay."))


def do_dictate(intent) -> None:
    """Voice only: the hands-free loop picks the request up and types what is said."""
    if not _speaking():
        console.print(Text("  Dictation works by voice: say \"Friday, open Notepad and write what I say\"."))
        return
    from friday.voice import dictation

    dictation.request(notepad=intent.action != "window", initial=intent.title or "")
    console.print(Text("  Okay."))


def do_open_app(name: str):
    from friday.desktop import DesktopError, _launch, find_files, open_thing

    try:
        _ok(open_thing(name))
    except DesktopError as exc:
        files = find_files(name, limit=1)  # "open my resume pdf"
        if not files:
            _fail(str(exc))
        _launch(str(files[0]))
        _ok(f"Opening {files[0].name}.")


def do_pc(intent):
    from friday import desktop

    try:
        if intent.kind == "pc_status":
            console.print(Text(f"  {desktop.computer_status()}"))
        elif intent.kind == "find_file":
            with console.status("[bright_blue]Looking through your files...[/]"):
                files = desktop.find_files(intent.title)
            if not files:
                _fail(f"I couldn't find {intent.title} in your Desktop, Documents or Downloads (add more folders under "
                      "desktop: search_dirs).")
            console.print(Text(f"  Found {len(files)}: " + "; ".join(f.name for f in files) + ". Opening the newest."))
            desktop._launch(str(files[0]))
            console.print(Text(f"  {files[0]}", style="dim"))
        elif intent.kind == "screen":
            with console.status("[bright_blue]Looking at your screen...[/]"):
                console.print(Text(f"  {asyncio.run(desktop.describe_screen(intent.title))}"))
    except desktop.DesktopError as exc:
        _fail(str(exc))


def do_system(action: str):
    from friday.desktop import DesktopError, system_action

    if action == "empty_bin" and not _confirm("empty the recycle bin (this can't be undone)"):
        show_info("Okay, I left it.")
        return
    try:
        _ok(system_action(action))
    except DesktopError as exc:
        _fail(str(exc))


def do_project_task(task: str, project: str):
    """Run a coding agent inside a named project folder."""
    import os

    from friday.desktop import find_project

    folder = find_project(project)
    if not folder:
        _fail(f"I don't know a project called {project}. Add it to friday.yaml under desktop: projects: "
              f"(name: folder), or put your code folders under desktop: code_dirs:.")
    show_info(f"Working in {folder}")
    previous = os.getcwd()
    os.chdir(folder)
    try:
        if _agents_installed():
            from friday.cli import run as run_task

            run_task(task=[task], agent=None)
        else:
            do_agent(f"In the project folder {folder}: {task}", agent="coding")
    finally:
        os.chdir(previous)


def do_everyday(intent):
    """Weather, news, notes, timers, alarms, media."""
    from datetime import timedelta

    from friday.assistant import extras

    try:
        if intent.kind == "weather":
            with console.status("[bright_blue]Checking the weather...[/]"):
                console.print(Text(f"  {extras.weather(intent.title or None, intent.when)}"))
        elif intent.kind == "news":
            with console.status("[bright_blue]Getting the headlines...[/]"):
                titles = extras.headlines(intent.title or None)
            about = f" about {intent.title}" if intent.title else ""
            console.print(Text(f"  Top headlines{about}:"))
            for title in titles:
                console.print(Text(f"  {title}."))
        elif intent.kind == "note_add":
            extras.add_note(intent.title)
            _ctx_add("fact", f"The user asked you to remember: {intent.title}")
            _ok(f"I'll remember that {intent.title}.")
        elif intent.kind == "note_find":
            notes = extras.find_notes(intent.title)
            memories = [m for m in _ctx_search(intent.title)
                        if not any(n.text.lower() in m.text.lower() for n in notes)]
            if not notes and not memories:
                console.print(Text("  I don't have anything noted about that."))
            for note in notes:
                console.print(Text(f"  You told me {note.text} ({note.created[:10]})."))
            for mem in memories[:3]:
                console.print(Text(f"  I remember: {_ctx_spoken(mem)} ({mem.created[:10]})."))
        elif intent.kind == "note_forget":
            matches = extras.find_notes(intent.title)
            memories = _ctx_search(intent.title, min_score=0.6)
            if not matches and not memories:
                _fail("I don't have a note about that.")
            items = [n.text for n in matches] + [_ctx_spoken(m) for m in memories]
            if not _confirm(f"forget {len(items)} thing{'s' if len(items) > 1 else ''}: " + "; ".join(items)):
                show_info("Okay, I'll keep it.")
                return
            if matches:
                extras.forget_notes(intent.title)
            if memories:
                from friday.brain import context as ctx

                ctx.forget([m.id for m in memories])
            _ok("Forgotten.")
        elif intent.kind == "timer":
            if not intent.duration:
                _fail("How long should the timer be? e.g. \"set a 10 minute timer\"", code=2)
            minutes = intent.duration
            _assistant().remind(f"Your {extras.timer_label(minutes)} is done", datetime.now() + timedelta(minutes=minutes))
            label = extras.timer_label(minutes).removesuffix(" timer")
            label = re.sub(r"\b(\d+) minute$", lambda m: m.group(0) + ("s" if m.group(1) != "1" else ""), label)
            _ok(f"Timer set for {label}.")
        elif intent.kind == "alarm":
            if not intent.when:
                _fail("What time should I wake you? e.g. \"wake me up at 7am\"", code=2)
            when = extras.alarm_time(intent.when)
            _assistant().remind(intent.title or "Alarm: time to wake up", when)
            _ok(f"Alarm set for {format_when(when)}.")
        elif intent.kind == "media":
            _ok(extras.media_key(intent.action or "play_pause"))
        elif intent.kind == "play":
            from friday.desktop import _launch

            service = intent.action or str((_cfg_assistant().get("music_service") or "youtube")).lower()
            target, said = extras.play(intent.title, service)
            from friday.assistant.actions import open_music

            open_music(target, _launch)
            if said.startswith("Playing"):
                from friday.assistant.actions import remember_song

                remember_song(intent.title)
            _ok(said)
    except extras.ExtrasError as exc:
        _fail(str(exc))


def _cfg_assistant() -> dict:
    from friday.config import config

    return config.get("assistant", {}) or {}


HELP_TEXT = (
    "I can run your day: say good morning for a briefing, ask what's on tomorrow, book or cancel appointments, "
    "set reminders, timers and alarms, and keep your todo list. "
    "I can book train, flight, bus, movie and event tickets and stop at payment for you. "
    "I can open apps, files and websites, play music, check the weather and news, and remember things you tell me. "
    "I can send WhatsApps and emails after you say yes, research topics on the web, and hand coding to an AI agent. "
    "I can announce calls and take messages, look at your screen, and run your own shortcuts. "
    "I also do maths, unit and currency conversions, shopping lists, focus sessions and your spending. "
    "Just say Friday, then what you need."
)


def do_more(intent):
    """Lists, reminders, next appointment, rescheduling, phone calls, power, apps, volume, small talk."""
    from friday import desktop
    from friday.assistant import extras

    kind = intent.kind
    try:
        if kind == "smalltalk":
            console.print(Text(f"  {intent.title}"))
        elif kind == "list_reminders":
            reminders = _assistant().store.list_reminders()
            if not reminders:
                console.print(Text("  You have no reminders set."))
            for r in reminders[:8]:
                console.print(Text(f"  {r.text}, {format_when(r.due)}."))
        elif kind == "cancel_reminder":
            store = _assistant().store
            words = [w for w in intent.title.lower().split() if len(w) > 2]
            matches = [r for r in store.list_reminders() if any(w in r.text.lower() for w in words)]
            if not matches:
                _fail(f"I couldn't find a reminder about {intent.title}.")
            if len(matches) > 1:
                _fail("Which one? " + "; ".join(f"{r.text} {format_when(r.due)}" for r in matches[:4]))
            store.delete_reminder(matches[0].id)
            _ok(f"Cancelled the reminder to {matches[0].text}.")
        elif kind == "next_event":
            assistant = _assistant()
            events = assistant.find_events(intent.title) if intent.title else \
                assistant.busy(datetime.now(), datetime.now().replace(year=datetime.now().year + 1))
            events = [e for e in events if e.end > datetime.now()]
            if not events:
                _fail(f"I don't see an upcoming {intent.title + ' ' if intent.title else ''}appointment.")
            e = events[0]
            where = f" at {e.location}" if e.location else ""
            console.print(Text(f"  {e.title} is {format_when(e.start)}{where}."))
        elif kind == "reschedule":
            assistant = _assistant()
            matches = assistant.find_events(intent.title)
            if not matches:
                _fail(f"I couldn't find an upcoming {intent.title} appointment.")
            if len(matches) > 1:
                _fail("Which one? " + "; ".join(f"{e.title} {format_when(e.start)}" for e in matches[:4]))
            old = matches[0]
            if not _confirm(f"move {old.title} from {format_when(old.start)} to {format_when(intent.when)}"):
                show_info("Okay, I left it.")
                return
            minutes = int((old.end - old.start).total_seconds() // 60)
            from friday.assistant.service import SchedulingConflict

            try:
                scheduled = assistant.schedule(old.title, intent.when, minutes, old.location)
            except SchedulingConflict as exc:
                _fail(str(exc))
            assistant.cancel(old.id)
            _ok(f"Moved {old.title} to {format_when(scheduled.event.start)}.")
            _show_warnings(assistant)
        elif kind == "list_add":
            items = extras.list_add(intent.title, intent.extra["items"])
            _ok(f"Added {', '.join(intent.extra['items'])}. Your {intent.title} list has {len(items)} "
                f"item{'s' if len(items) != 1 else ''}.")
        elif kind == "list_show":
            items = extras.list_items(intent.title)
            console.print(Text(f"  Your {intent.title} list: {', '.join(items)}." if items else
                               f"  Your {intent.title} list is empty."))
        elif kind == "list_remove":
            removed = extras.list_remove(intent.title, intent.extra["items"])
            if not removed:
                _fail(f"That isn't on your {intent.title} list.")
            _ok(f"Removed {', '.join(removed)}.")
        elif kind == "list_clear":
            if not _confirm(f"clear your {intent.title} list"):
                show_info("Okay, I kept it.")
                return
            _ok(f"Cleared {extras.list_clear(intent.title)} items.")
        elif kind == "dial":
            number = desktop.contact_number(intent.title)
            if not number:
                _fail(f"I don't have a number for {intent.title}. Add it in friday.yaml under contacts:")
            if not _confirm(f"call {intent.title} ({number})"):
                show_info("Okay, not calling.")
                return
            desktop.dial(number)
            _ok(f"Calling {intent.title}.")
        elif kind == "power":
            if intent.action == "cancel":
                _ok(desktop.cancel_shutdown())
                return
            if intent.action != "sleep" and not _confirm(f"{'restart' if intent.action == 'restart' else 'shut down'} "
                                                         "the computer"):
                show_info("Okay.")
                return
            _ok(desktop.power(intent.action))
        elif kind == "close_app":
            _ok(desktop.close_app(intent.title))
        elif kind == "set_volume":
            _ok(desktop.set_volume(intent.duration or 0))
    except desktop.DesktopError as exc:
        _fail(str(exc))


def do_quick(intent):
    """Maths, conversions, dates, coin and dice, focus sessions."""
    from friday.assistant import quick
    from friday.assistant.extras import ExtrasError

    q = intent.extra["quick"]
    try:
        if q.kind == "currency":
            with console.status("[bright_blue]Checking the exchange rate...[/]"):
                text = quick.answer(q)
        else:
            text = quick.answer(q)
    except (ExtrasError, ValueError) as exc:
        _fail(str(exc))
    if q.kind == "focus":
        assistant = _assistant()
        for when, message in quick.focus_plan(q.args["minutes"], datetime.now()):
            assistant.remind(message, when)
        _ok(text)
        return
    console.print(Text(f"  {text}"))


def do_occasion(intent):
    """'Mom's birthday is on 5 March': a yearly reminder on the day, one the evening before, and a note."""
    from friday.assistant import extras
    from friday.assistant.quick import parse_day

    day = parse_day(intent.extra["date"], datetime.now().date())
    if not day:
        _fail(f"I didn't catch the date {intent.extra['date']}. Say e.g. 5 March.")
    who = intent.title
    mine = who.lower() in ("i", "me", "my", "our", "")
    label = f"your {intent.action}" if mine else f"{who}'s {intent.action}"
    assistant = _assistant()
    month = day.strftime("%B")
    assistant.remind(f"It's {label} today", datetime.now(), repeat=f"every year on {day.day} {month} at 9am")
    before = day - timedelta(days=1)
    assistant.remind(f"Tomorrow is {label}", datetime.now(),
                     repeat=f"every year on {before.day} {before.strftime('%B')} at 6pm")
    extras.add_note(f"{label[0].upper() + label[1:]} is on {day.day} {month}".replace("your ", "my ", 1))
    _ok(f"Got it. I'll remind you the evening before and on the day, every year ({day.day} {month}).")


def do_expense(intent):
    from friday.assistant import money

    if intent.action == "add":
        expense = money.add_expense(intent.extra["amount"], intent.extra["what"])
        total, _ = money.spent("month")
        _ok(f"Logged {money.money(expense.amount)} for {expense.what}. {money.money(total)} so far this month.")
    elif intent.action == "undo":
        gone = money.undo_last()
        if not gone:
            _fail("There's no expense to undo.")
        _ok(f"Removed {money.money(gone.amount)} for {gone.what}.")
    else:
        console.print(Text(f"  {money.report(intent.extra['period'], intent.extra['category'])}"))


def show_help():
    console.print(Text(f"  {HELP_TEXT}"))


_shortcut_depth = 0


def do_shortcut(name: str, steps: list[str]):
    """Run each step of a shortcut as its own request; a failed step doesn't stop the rest."""
    global _shortcut_depth
    from friday.assistant.intent import understand

    if _shortcut_depth >= 3:
        _fail(f"The shortcut {name} calls itself; I stopped.")
    _shortcut_depth += 1
    try:
        for step in steps:
            console.print(Text(f"  → {step}", style="dim"))
            try:
                run_intent(asyncio.run(understand(step, use_llm=True)), step)
            except (typer.Exit, SystemExit, typer.Abort):
                pass  # the step printed why
    finally:
        _shortcut_depth -= 1


_PLAN_PROMPT = """You are Friday, a personal assistant. Plan the user's day from the facts below.
Give at most five short spoken sentences: what to do when, fitting open todos into free time between
appointments, most important first, and one sensible break. No markdown or lists. Facts:

{facts}
"""


def do_plan_day():
    assistant = _assistant()
    facts = assistant.briefing()
    if _cfg_assistant().get("location"):
        from friday.assistant import extras

        try:
            facts += "\nWeather: " + extras.weather(None)
        except Exception:
            pass
    from friday.models import router as model_router

    try:
        with console.status("[bright_blue]Planning your day...[/]"):
            response = asyncio.run(model_router.chat(
                messages=[{"role": "user", "content": _PLAN_PROMPT.format(facts=facts)}], role="fast",
                max_tokens=400))
        import re

        plan = re.sub(r"<think>.*?</think>", "", response["content"] or "", flags=re.S).strip()
        if not plan:
            raise ValueError("empty plan")
        console.print(Text(f"  {plan}"))
    except Exception:
        todos = assistant.store.list_todos()[:3]
        slot = assistant.find_free_slot(60)
        text = "Here's your day."
        if slot:
            text += f" Your next free hour is {format_when(slot)}."
        if todos:
            text += " Good things to fit in: " + ", ".join(t.title for t in todos) + "."
        console.print(Text(f"  {text}"))
        show_agenda()


def do_message(intent, text: str):
    """WhatsApp / email through the browser. Sending needs your yes for this exact message."""
    import re
    from urllib.parse import urlparse

    from friday.assistant.messaging import build_goal, parse_message
    from friday.web import cli as web
    from friday.web.safety import ask_user

    request = intent.extra.get("message") or parse_message(text)
    if request is None:
        _fail("Who should I message, and what should it say?", code=2)
    goal, url = build_goal(request)
    confirm = ask_user
    if not request.check:
        app = "email" if request.app == "email" else "WhatsApp"
        if not ask_user(f"send {request.to} this {app}: “{request.body}”"):
            show_info("Okay, I won't send it.")
            return
        host = urlparse(url).netloc

        def confirm(question: str) -> bool:  # the send you just approved; anything else is asked again
            if host in question and re.search(r"click “(?:Send|Enter)|submit the form", question):
                return True
            return ask_user(question)

    web.do_task(goal, url=url, show=not request.check, confirm=confirm)


def do_clipboard(verb: str, lang: str = ""):
    from friday.assistant.messaging import ClipboardError, clipboard_prompt, read_clipboard, write_clipboard

    try:
        text = read_clipboard()
    except ClipboardError as exc:
        _fail(str(exc))
    if verb == "read":
        console.print(Text(f"  {text[:1500]}"))
        return
    from friday.models import router as model_router

    try:
        with console.status("[bright_blue]Working on your clipboard...[/]"):
            response = asyncio.run(model_router.chat(
                messages=[{"role": "user", "content": clipboard_prompt(verb, lang, text)}], role="fast",
                max_tokens=800))
    except Exception as exc:
        _fail(f"I need the AI model for that ({exc}).")
    import re

    result = re.sub(r"<think>.*?</think>", "", response["content"] or "", flags=re.S).strip()
    console.print(Text(f"  {result}"))
    if verb != "explain" and verb != "summarize" and write_clipboard(result):
        show_info("Copied the result to your clipboard.")


def do_call(action: str):
    from friday.calls import handler, phonelink

    try:
        console.print(Text(f"  {handler.act(action)}"))
    except phonelink.CallsUnavailable as exc:
        _fail(str(exc))


# ── Tickets ────────────────────────────────────────────────────────────


def do_ticket(intent, text: str):
    """Book tickets in a visible browser, stopping at payment for the user."""
    from friday.web.safety import ask_user
    from friday.web.tickets import parse_ticket, run_booking

    request = intent.extra.get("ticket") or parse_ticket(text)
    if request is None:
        from friday.web import cli as web

        web.do_task(f"{text}. Stop before any payment and never type payment details.", show=True)
        return
    if request.kind in ("train", "flight", "bus") and not (request.origin and request.destination):
        _fail(f"From where to where? e.g. \"book a {request.kind} ticket from Delhi to Mumbai on Friday\"", code=2)
    if request.kind in ("train", "flight", "bus") and not request.when:
        _fail("Which day should I book it for?", code=2)
    show_info(f"Booking {request.describe()} in a browser window. I'll stop before payment.")
    try:
        outcome = run_booking(request, confirm=ask_user,
                              say=lambda m: console.print(Text(f"  → {m}", style="dim")))
    except Exception as exc:
        _fail(f"The booking couldn't start: {exc}")
    console.print(Text(f"  {outcome.answer}"))
    if outcome.waiting_for_payment:
        _ok("Ready for payment. Finish paying in the browser window; Friday never enters payment details.")
    elif not outcome.success:
        raise typer.Exit(1)


# ── ask ────────────────────────────────────────────────────────────────


def ask(
    request: list[str] = typer.Argument(..., help='What you want, e.g. "remind me to call mom at 6pm"'),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show how Friday understood it without doing it"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Only use built-in rules to understand the request"),
):
    """Tell Friday what you need in plain language."""
    from friday.assistant.intent import understand

    text = " ".join(request).strip()
    if not text:
        _fail("Tell me what you need.", code=2)
    intent = asyncio.run(understand(text, use_llm=not no_llm))

    if dry_run:
        details = {k: v for k, v in vars(intent).items() if v not in (None, "", {})}
        console.print(Text(f"  Understood as: {details}"))
        return
    run_intent(intent, text)


def run_intent(intent, text: str) -> None:
    """Carry out an understood request (shared by `ask` and `voice`)."""
    if intent.kind == "schedule":
        if not intent.when:
            _fail("When should I book it? e.g. friday ask \"book dentist friday 3pm\"", code=2)
        do_schedule(intent.title, intent.when, intent.duration, intent.location)
    elif intent.kind == "remind":
        if not intent.when and not intent.repeat:
            _fail("When should I remind you? e.g. \"remind me to stretch in 30 minutes\"", code=2)
        do_remind(intent.title, intent.when or datetime.now(), repeat=intent.repeat)
    elif intent.kind == "todo":
        do_todo(intent.title, due=intent.when)
    elif intent.kind == "agenda":
        show_agenda(intent.when)
    elif intent.kind == "list_todos":
        show_todos()
    elif intent.kind == "briefing":
        show_briefing(intent.when)
    elif intent.kind == "clock":
        show_clock()
    elif intent.kind == "cancel":
        if not intent.title and not intent.when:
            _fail("Which appointment should I cancel?", code=2)
        do_cancel_matching(intent.title, intent.when)
    elif intent.kind == "done":
        do_complete_matching(intent.title)
    elif intent.kind == "free":
        show_free(intent.when, intent.duration)
    elif intent.kind == "chat":
        do_chat(text)
    elif intent.kind == "updates":
        do_updates()
    elif intent.kind == "learn":
        do_learn(intent.title)
    elif intent.kind == "dictate":
        do_dictate(intent)
    elif intent.kind == "voice_lock":
        do_voice_lock(intent.action or "enrol")
    elif intent.kind == "open_search":
        from friday.assistant.actions import web_search

        _ok(web_search(intent.action or "google", intent.title))
    elif intent.kind == "chrome_profile":
        from friday.assistant.actions import open_chrome_profile

        console.print(Text(f"  {open_chrome_profile(intent.title)}"))
    elif intent.kind in ("screen_do", "screen_task", "screen_guide", "screen_note"):
        from friday.screen.cli import run_screen_intent

        run_screen_intent(intent, text)
    elif intent.kind == "build_app":
        from friday.agents.builder import start_build

        console.print(Text(f"  {start_build(text)}"))
    elif intent.kind == "call_me":
        from friday.brain import context as ctx

        name = ctx.set_call_me(intent.title)
        console.print(Text(f"  Okay, {name}. I'll call you {name} from now on."))
    elif intent.kind == "brain_feedback":
        from friday.brain import smart

        console.print(Text("  " + smart.feedback(intent.action == "good", intent.title or "")))
    elif intent.kind == "ticket":
        do_ticket(intent, text)
    elif intent.kind in ("weather", "news", "note_add", "note_find", "note_forget", "timer", "alarm", "media", "play"):
        do_everyday(intent)
    elif intent.kind == "shortcut":
        do_shortcut(intent.title, intent.extra.get("steps") or [])
    elif intent.kind == "shortcut_add":
        from friday.assistant import shortcuts

        shortcuts.save(intent.title, intent.extra["steps"])
        _ok(f"Shortcut saved. When you say “{intent.title}”, I'll: " + "; ".join(intent.extra["steps"]) + ".")
    elif intent.kind == "shortcut_delete":
        from friday.assistant import shortcuts

        if not shortcuts.delete(intent.title):
            _fail(f"I don't have a shortcut called {intent.title}.")
        _ok(f"Deleted the shortcut {intent.title}.")
    elif intent.kind in ("smalltalk", "list_reminders", "cancel_reminder", "next_event", "reschedule", "list_add",
                         "list_show", "list_remove", "list_clear", "dial", "power", "close_app", "set_volume"):
        do_more(intent)
    elif intent.kind == "help":
        show_help()
    elif intent.kind == "quick":
        do_quick(intent)
    elif intent.kind == "occasion":
        do_occasion(intent)
    elif intent.kind == "expense":
        do_expense(intent)
    elif intent.kind == "habit":
        from friday.assistant import habits

        if intent.action == "log":
            days = habits.log(intent.title)
            _ok(f"Logged {intent.title}. " + (f"That's {days} days in a row!" if days > 1 else "Day one. Keep it up."))
        elif intent.title:
            days = habits.streak(intent.title)
            console.print(Text(f"  Your {intent.title} streak is {days} day{'s' if days != 1 else ''}."))
        else:
            console.print(Text(f"  {habits.summary()}"))
    elif intent.kind == "stopwatch":
        from friday.assistant import extras

        console.print(Text(f"  {extras.stopwatch(intent.action or 'check')}"))
    elif intent.kind == "snooze":
        from friday.assistant.daemon import last_reminder

        text = last_reminder()
        if not text:
            _fail("There's no recent reminder to snooze.")
        minutes = intent.duration or 10
        _assistant().remind(text, datetime.now() + timedelta(minutes=minutes))
        _ok(f"Okay, I'll remind you again in {minutes} minutes.")
    elif intent.kind == "recap":
        from friday.assistant.recap import day_recap, week_recap

        recap = week_recap if intent.action == "week" else day_recap
        console.print(Text(f"  {recap(_assistant().store)}"))
    elif intent.kind == "remind_on_start":
        from friday.assistant import extras

        extras.add_start_reminder(intent.title)
        _ok(f"I'll remind you to {intent.title} next time you're back at your computer.")
    elif intent.kind == "plan_day":
        do_plan_day()
    elif intent.kind in ("find_file", "pc_status", "screen"):
        do_pc(intent)
    elif intent.kind == "message":
        do_message(intent, text)
    elif intent.kind == "clipboard":
        do_clipboard(intent.action or "summarize", intent.title)
    elif intent.kind == "call":
        do_call(intent.action or "answer")
    elif intent.kind == "open_app":
        do_open_app(intent.title)
    elif intent.kind == "system":
        do_system(intent.action or "")
    elif intent.kind == "agent_task" and intent.extra.get("project"):
        do_project_task(intent.title, intent.extra["project"])
    elif intent.kind == "automate":
        if not intent.repeat:
            _fail("How often? e.g. \"every weekday at 8am brief me\"", code=2)
        action = intent.action or "agent_task"
        name = {"agent_task": None, "research": f"Research: {intent.title}"[:60],
                "web_routine": f"Routine: {intent.title}"}.get(action, intent.title)
        do_automate(intent.repeat, action, None if action == "briefing" else intent.title, name=name)
    elif intent.kind in ("research", "web_search", "web_open", "screenshot", "web_task", "routine"):
        from friday.web import cli as web

        url = intent.extra.get("url")
        if intent.kind == "research":
            web.do_research(intent.title)
        elif intent.kind == "web_search":
            if wants_answer(text) or _speaking():
                do_agent(text, "research")  # "who is the champion?" wants the answer, not ten links
            else:
                web.do_search(intent.title)
        elif intent.kind == "web_open":
            web.do_open(url)
        elif intent.kind == "screenshot":
            web.do_screenshot(url)
        elif intent.kind == "web_task":
            web.do_task(intent.title, url=url)
        else:
            web.do_routine(intent.title)
    else:
        do_agent(text)


_QUESTION_RE = re.compile(r"^(?:(?:ok(?:ay)?|so|hey|please|can you|could you|will you|would you)[, ]+)*"
                          r"(?:who|what|when|where|which|why|how|whose|is|are|was|were|did|does|do|will|tell me|"
                          r"explain|give me|find out)\b", re.I)


def wants_answer(text: str) -> bool:
    """A question ("who is...", "tell me...") rather than "search for X" (which shows the links)."""
    text = (text or "").strip()
    return bool(_QUESTION_RE.match(text)) and not re.match(r"^(?:search|google|look up|find links)\b", text, re.I)


def _speaking() -> bool:
    """True inside a voice session (a list of links is useless read aloud)."""
    return bool(getattr(console, "record", False))


def _last_question() -> str:
    from friday.brain import context as ctx

    for line in reversed(ctx.recent_conversation(4)):
        if line.startswith("User: ") and not re.search(r"(?i)\blearn\b|\bupdate yourself\b", line):
            return line[6:]
    return ""


def do_learn(topic: str) -> None:
    """Research a topic online and keep what was learned in Friday's memory."""
    from friday.brain import learn

    topic = topic or _last_question()
    if not topic:
        _fail("What should I learn about? Say e.g. \"Friday, go on the internet and learn about electric cars\".")
    try:
        with console.status(f"[bright_blue]Reading about {topic} online...[/]", spinner="dots"):
            lesson = learn.learn_sync(topic)
    except Exception as exc:
        _fail(f"I couldn't learn about {topic}: {exc}")
    console.print(Text(f"  I read {len(lesson.sources)} sources about {topic} and saved {len(lesson.facts)} facts "
                       f"to my memory. {lesson.summary}"))


def do_agent(task: str, agent: str | None = None) -> None:
    """Hand a request to Friday's own local agent team (research, coding, desktop, planner, mail, general)."""
    from friday.agents import team

    name = agent or team.pick_agent(task)
    try:
        with console.status(f"[bright_blue]Friday's {name} agent is on it...[/]", spinner="dots") as status:
            result = team.run_sync(task, name, on_step=lambda s: status.update(f"[bright_blue]{name}: {s}[/]"))
    except Exception as exc:
        import logging

        logging.getLogger(__name__).info("Local agent %s failed (%s); answering directly", name, exc)
        do_chat(task)
        return
    console.print(Text(f"  {result.answer}"))  # (the steps showed in the status line; only the answer is spoken)
    try:
        from friday.brain import context as ctx

        ctx.add_turn(task, result.answer)
    except Exception:
        pass


def _agents_installed() -> bool:
    import os
    import shutil

    cmds = (os.environ.get("CLAUDE_CODE_CMD", "claude"), os.environ.get("CODEX_CMD", "codex"),
            os.environ.get("OPENCLAW_CMD", "openclaw"))
    return any(shutil.which(c) for c in cmds)


# ── agenda / schedule / cancel ─────────────────────────────────────────


def agenda(day: Optional[list[str]] = typer.Argument(None, help="Which day, e.g. tomorrow, friday, 2026-10-14")):
    """Show the day's appointments, reminders and todos."""
    show_agenda(_when(" ".join(day)) if day else None)


def schedule(
    title: str = typer.Argument(..., help="What the appointment is"),
    at: str = typer.Option(..., "--at", help='When, e.g. "friday 3pm"'),
    duration: str = typer.Option(None, "--for", help='Length, e.g. "45m" or "1h" (default from config)'),
    where: str = typer.Option(None, "--where", help="Location"),
    remind: Optional[int] = typer.Option(None, "--remind", help="Minutes before to remind (-1 for none)"),
    force: bool = typer.Option(False, "--force", help="Book even if it overlaps another appointment"),
):
    """Book an appointment in Friday's calendar (with a reminder)."""
    minutes = None
    if duration:
        try:
            minutes = parse_duration(duration)
        except TimeParseError as exc:
            _fail(str(exc), code=2)
    do_schedule(title, _when(at), minutes, where, remind_before=remind, force=force)


def cancel(event_id: int = typer.Argument(..., help="Appointment number from `friday agenda`")):
    """Cancel an appointment (and its pending reminder)."""
    assistant = _assistant()
    if not assistant.cancel(event_id):
        _fail(f"No active appointment #{event_id}.")
    _ok(f"Cancelled appointment #{event_id}.")
    _show_warnings(assistant)


def free(
    duration: str = typer.Argument("1h", help='How long, e.g. "30m" or "2h"'),
    after: Optional[str] = typer.Option(None, "--after", help="Search from this time"),
):
    """Find the next free slot in working hours."""
    try:
        minutes = parse_duration(duration)
    except TimeParseError as exc:
        _fail(str(exc), code=2)
    assistant = _assistant()
    slot = assistant.find_free_slot(minutes, after=_when(after) if after else None)
    _show_warnings(assistant)
    if not slot:
        _fail("No free slot in the next two weeks within working hours.")
    _ok(f"Next free {duration} slot: {format_when(slot)}")


# ── todo ───────────────────────────────────────────────────────────────


@todo_app.command("add")
def todo_add(
    title: list[str] = typer.Argument(..., help="The todo"),
    due: Optional[str] = typer.Option(None, "--due", help='Due date, e.g. "friday"'),
    high: bool = typer.Option(False, "--high", help="High priority"),
    low: bool = typer.Option(False, "--low", help="Low priority"),
):
    """Add a todo."""
    do_todo(" ".join(title), due=_when(due) if due else None, priority=1 if high else 3 if low else 2)


@todo_app.command("list")
def todo_list(all_: bool = typer.Option(False, "--all", help="Include completed")):
    """List todos."""
    show_todos(include_done=all_)


@todo_app.command("done")
def todo_done(todo_id: int = typer.Argument(..., help="Todo number")):
    """Mark a todo as done."""
    if not _assistant().store.complete_todo(todo_id):
        _fail(f"No open todo #{todo_id}.")
    _ok(f"Done: #{todo_id}")


@todo_app.command("rm")
def todo_rm(todo_id: int = typer.Argument(..., help="Todo number")):
    """Delete a todo."""
    if not _assistant().store.delete_todo(todo_id):
        _fail(f"No todo #{todo_id}.")
    _ok(f"Deleted todo #{todo_id}")


# ── remind ─────────────────────────────────────────────────────────────


@remind_app.command("add")
def remind_add(
    text: list[str] = typer.Argument(..., help="What to remind you about"),
    at: str = typer.Option(..., "--at", help='When, e.g. "in 20 minutes" or "tomorrow 9am"'),
    repeat: Optional[str] = typer.Option(None, "--repeat", help='e.g. "every day at 9am", "every 2 hours"'),
):
    """Add a reminder."""
    do_remind(" ".join(text), _when(at), repeat=repeat)


@remind_app.command("list")
def remind_list():
    """List pending reminders."""
    from friday.assistant.recurrence import describe

    reminders = _assistant().store.list_reminders()
    if not reminders:
        show_info("No pending reminders.")
        return
    table = Table(box=box.ROUNDED, border_style="bright_blue", title="[bold bright_cyan]Reminders[/]")
    table.add_column("#", justify="right", style="dim")
    table.add_column("When", style="cyan")
    table.add_column("Reminder")
    table.add_column("Repeats", style="dim")
    for r in reminders:
        table.add_row(str(r.id), escape(format_when(r.due)), Text(r.text), escape(describe(r.rule)) if r.rule else "")
    console.print(table)


@remind_app.command("rm")
def remind_rm(reminder_id: int = typer.Argument(..., help="Reminder number")):
    """Delete a reminder."""
    if not _assistant().store.delete_reminder(reminder_id):
        _fail(f"No reminder #{reminder_id}.")
    _ok(f"Deleted reminder #{reminder_id}")


# ── automate ───────────────────────────────────────────────────────────


@automate_app.command("add")
def automate_add(
    schedule_: str = typer.Argument(..., metavar="SCHEDULE", help='e.g. "every weekday at 8am"'),
    brief: bool = typer.Option(False, "--brief", help="Send the daily briefing"),
    notify_: Optional[str] = typer.Option(None, "--notify", help="Show this message"),
    task: Optional[str] = typer.Option(None, "--task", help="Run this task through an AI agent"),
    research_: Optional[str] = typer.Option(None, "--research", help="Research this topic and save a cited report"),
    routine: Optional[str] = typer.Option(None, "--routine", help="Run this saved web routine"),
    name: Optional[str] = typer.Option(None, "--name", help="Label for the automation"),
):
    """Create a recurring automation."""
    payloads = {"notify": notify_, "agent_task": task, "research": research_, "web_routine": routine}
    chosen = [a for a, v in (("briefing", brief), *payloads.items()) if v]
    if len(chosen) != 1:
        _fail("Choose exactly one of --brief, --notify \"message\", --task \"prompt\", --research \"topic\" "
              "or --routine name.", code=2)
    action = chosen[0]
    if action == "web_routine":
        from friday.web.routines import RoutineError, load_routine

        try:
            load_routine(routine)
        except RoutineError as exc:
            _fail(str(exc), code=2)
    do_automate(schedule_, action, payloads.get(action), name=name)


@automate_app.command("list")
def automate_list():
    """List automations and their last result."""
    autos = _assistant().store.list_automations()
    if not autos:
        show_info('No automations. Try: friday automate add "every weekday at 8am" --brief')
        return
    table = Table(box=box.ROUNDED, border_style="bright_blue", title="[bold bright_cyan]Automations[/]")
    for col in ("#", "Name", "Schedule", "Action", "Next run", "Last"):
        table.add_column(col)
    for a in autos:
        state = "" if a.enabled else " [dim](paused)[/]"
        last = f"{a.last_status} {format_when(a.last_run)}" if a.last_run else "-"
        table.add_row(str(a.id), escape(a.name) + state, escape(a.schedule), a.action,
                      escape(format_when(a.next_run)) if a.enabled else "-", escape(last))
    console.print(table)


@automate_app.command("pause")
def automate_pause(automation_id: int):
    """Pause an automation."""
    if not _assistant().store.set_automation_enabled(automation_id, False):
        _fail(f"No automation #{automation_id}.")
    _ok(f"Paused automation #{automation_id}")


@automate_app.command("resume")
def automate_resume(automation_id: int):
    """Resume a paused automation (next run is recalculated from now)."""
    from friday.assistant.recurrence import next_run

    assistant = _assistant()
    auto = assistant.store.get_automation(automation_id)
    if not auto:
        _fail(f"No automation #{automation_id}.")
    assistant.store.set_automation_enabled(automation_id, True, next_run=next_run(auto.rule, datetime.now()))
    _ok(f"Resumed automation #{automation_id}")


@automate_app.command("rm")
def automate_rm(automation_id: int):
    """Delete an automation."""
    if not _assistant().store.delete_automation(automation_id):
        _fail(f"No automation #{automation_id}.")
    _ok(f"Deleted automation #{automation_id}")


@automate_app.command("run")
def automate_run(automation_id: int):
    """Run an automation now (doesn't change its schedule)."""
    from friday.assistant.daemon import run_automation

    assistant = _assistant()
    auto = assistant.store.get_automation(automation_id)
    if not auto:
        _fail(f"No automation #{automation_id}.")
    status, output = asyncio.run(run_automation(assistant, auto))
    assistant.store.finish_automation(automation_id, status, output)
    console.print(Text(output))
    if status != "ok":
        raise typer.Exit(1)


# ── daemon ─────────────────────────────────────────────────────────────


@daemon_app.command("run")
def daemon_run(
    tick: int = typer.Option(30, "--tick", min=5, help="Seconds between checks"),
    no_popups: bool = typer.Option(False, "--no-popups", help="Only log notifications, no desktop popups"),
):
    """Run in the foreground: deliver reminders and run automations."""
    import logging

    from friday.assistant.daemon import run_forever

    logging.getLogger().setLevel(logging.INFO)
    show_info("Friday daemon running. Press Ctrl+C to stop.")
    try:
        asyncio.run(run_forever(tick_seconds=tick, desktop=not no_popups))
    except KeyboardInterrupt:
        show_info("Stopped.")


@daemon_app.command("install")
def daemon_install():
    """Start the daemon automatically when you log in."""
    from friday.assistant.daemon import autostart_instructions, windows_install_command

    if sys.platform != "win32":
        console.print(Text(autostart_instructions()))
        return
    cmd = windows_install_command()
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        _fail(f"Task Scheduler refused: {(result.stderr or result.stdout).strip()}")
    _ok("Friday will start in the background each time you log in. Start it now with: friday daemon run")


@daemon_app.command("uninstall")
def daemon_uninstall():
    """Stop starting the daemon at log-in (Windows)."""
    from friday.assistant.daemon import TASK_NAME

    if sys.platform != "win32":
        show_info("Remove the systemd/launchd entry you created for Friday.")
        return
    result = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, text=True)
    if result.returncode != 0:
        _fail((result.stderr or result.stdout).strip())
    _ok("Removed the log-on task.")


# ── calendar ───────────────────────────────────────────────────────────


@calendar_app.command("export")
def calendar_export(
    path: Path = typer.Argument(Path("friday.ics"), help="Where to write the .ics file"),
):
    """Export appointments as an .ics file (import into Google, Outlook or Apple Calendar)."""
    count = _assistant().export_ics(path)
    _ok(f"Wrote {count} appointment(s) to {path.resolve()}")


@calendar_app.command("connect")
def calendar_connect(
    credentials: Optional[Path] = typer.Option(
        None, "--credentials", help='OAuth client JSON ("Desktop app") downloaded from Google Cloud Console'
    ),
    no_browser: bool = typer.Option(False, "--no-browser", help="Print the sign-in link instead of opening it"),
):
    """Connect Google Calendar (opens a browser to approve access)."""
    from friday.assistant import google_calendar as gc

    source = credentials or (gc.CREDENTIALS_PATH if gc.CREDENTIALS_PATH.exists() else None)
    if source is None:
        _fail(
            "Pass --credentials <file>. To get one: Google Cloud Console → enable the Google Calendar API → "
            "Credentials → Create OAuth client ID → Desktop app → Download JSON. "
            "Full steps: README → Google Calendar.",
            code=2,
        )
    try:
        account = gc.connect(source, open_browser=not no_browser)
    except gc.GoogleCalendarError as exc:
        _fail(str(exc))
    _ok(f"Google Calendar connected{f' ({account})' if account else ''}.")
    assistant = _assistant()
    pushed = assistant.sync_pending()
    if pushed:
        show_info(f"Added {pushed} upcoming Friday appointment(s) to Google Calendar.")
    _show_warnings(assistant)


@calendar_app.command("status")
def calendar_status():
    """Show whether Google Calendar is connected and reachable."""
    from datetime import timedelta

    from friday.assistant import google_calendar as gc

    if not gc.ENABLED:
        show_info("Google Calendar sync is disabled in friday.yaml (assistant.google_calendar.enabled).")
        return
    if not gc.is_connected():
        show_info("Google Calendar: not connected. Run: friday calendar connect --credentials <file>")
        return
    now = datetime.now()
    try:
        events = gc.get_provider().list_events(now, now + timedelta(days=7))
    except gc.GoogleCalendarError as exc:
        _fail(f"Google Calendar connected but not working: {exc}")
    _ok(f"Google Calendar connected (calendar '{gc.CALENDAR_ID}'); {len(events)} event(s) in the next 7 days.")


@calendar_app.command("sync")
def calendar_sync():
    """Push upcoming Friday appointments that aren't in Google Calendar yet."""
    from friday.assistant import google_calendar as gc

    if not gc.is_connected():
        _fail("Google Calendar is not connected. Run: friday calendar connect --credentials <file>")
    assistant = _assistant()
    pushed = assistant.sync_pending()
    _show_warnings(assistant)
    if assistant.warnings:
        raise typer.Exit(1)
    _ok(f"Synced {pushed} appointment(s) to Google Calendar.")


@calendar_app.command("disconnect")
def calendar_disconnect():
    """Forget the Google sign-in stored on this computer."""
    from friday.assistant import google_calendar as gc

    if gc.disconnect():
        _ok("Disconnected. Events already in Google Calendar are kept.")
        show_info("To revoke access fully: https://myaccount.google.com/permissions")
    else:
        show_info("Google Calendar was not connected.")


def register(app: typer.Typer) -> None:
    """Attach assistant commands to the main Friday CLI."""
    app.command()(ask)
    app.command()(agenda)
    app.command()(schedule)
    app.command()(cancel)
    app.command()(free)
    app.add_typer(todo_app, name="todo")
    app.add_typer(remind_app, name="remind")
    app.add_typer(automate_app, name="automate")
    app.add_typer(daemon_app, name="daemon")
    app.add_typer(calendar_app, name="calendar")
