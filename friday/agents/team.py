"""
Friday's own agent team: local, free, and always there.

When a request isn't one of Friday's built-in commands, it goes to one of
these agents instead of an external coding CLI. Each agent is the local model
(Qwen3 4B through Ollama) with a role, and a small set of tools it can call:

* research - searches the web and reads pages, then answers with sources
* coding   - reads, searches and (after your yes) writes files in a project
* desktop  - runs Friday's PC commands (apps, volume, files, screenshots...)
* planner  - todos, reminders, appointments, lists, alarms, your agenda
* mail     - reads Gmail (read-only): today's mail, follow-ups you owe
* general  - talks, explains and remembers, using Friday's brain and memory

``friday_command`` lets an agent use any of Friday's ~90 built-in commands
("add a todo: ...", "set the volume to 30"), so the agents can do everything
Friday can, and everything that needs a yes (sending, buying, deleting,
shutting down, writing files) still asks you first.

If Claude Code, Codex or OpenClaw are installed, coding tasks can still go to
them; nothing here needs them.
"""

import asyncio
import contextlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

MAX_STEPS = 6
_OUT_LIMIT = 4000


# ── tools ──────────────────────────────────────────────────────────────


@dataclass
class Tool:
    name: str
    description: str
    params: dict  # name -> (type, description)
    fn: Callable[..., str]
    required: tuple = ()

    def schema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object",
                           "properties": {k: {"type": t, "description": d} for k, (t, d) in self.params.items()},
                           "required": list(self.required or self.params)}}}


def _run_async(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, coro).result()


def web_search(query: str) -> str:
    from friday.web.search import search

    results = _run_async(search(query, limit=6))
    return "\n".join(f"{i + 1}. {r.title} - {r.url}\n   {getattr(r, 'snippet', '')}" for i, r in enumerate(results)) \
        or "No results."


def read_page(url: str, focus: str = "") -> str:
    from friday.web.extract import relevant_passages
    from friday.web.research import fetch_pages

    pages = _run_async(fetch_pages([url], use_browser=None))
    page = pages.get(url) or next(iter(pages.values()), None)
    if not page:
        return "Couldn't read that page."
    text = " ".join(relevant_passages(page.text, focus, limit=8)) if focus else page.text
    return (f"{page.title}\n" if getattr(page, "title", "") else "") + text[:_OUT_LIMIT]


def friday_command(command: str) -> str:
    """Run one of Friday's own commands and return what it printed."""
    from friday.assistant import cli as assistant_cli
    from friday.assistant.intent import understand
    from friday.display import console

    intent = _run_async(understand(command, use_llm=False))
    if intent.kind in ("agent_task", "chat", "research", "web_task"):
        return (f"'{command}' isn't a built-in Friday command. Use your other tools, or phrase it like: "
                "'add a todo: X', 'remind me to X at 6pm', 'open spotify', 'set the volume to 30'.")
    console.record = True
    console.export_text(clear=True)
    try:
        assistant_cli.run_intent(intent, command)
    except BaseException as exc:  # a command that fails prints why; typer.Exit is a BaseException
        if isinstance(exc, KeyboardInterrupt):
            raise
    finally:
        printed = console.export_text(clear=True)
        console.record = False
    return _drop_cli_hints(printed)[:_OUT_LIMIT] or "Done."


def screen_task(task: str) -> str:
    """Do something inside an app on the screen (click, type, menus), with Friday's screen agent."""
    from friday.screen import agent as screen_agent

    try:
        result = screen_agent.run_task(task)
    except Exception as exc:
        return f"Couldn't use the screen: {exc}"
    return result.summary


# "Add one with: friday todo add ..." / "Reminders pop up while `friday daemon run` ..." (CLI tips, not results)
_HINT_RE = re.compile(r"(?i)[^\n.]*?\b(?:add one|try|run|use|start it|with|while)\b[^\n]*?`?friday [a-z][^\n]*")


def _drop_cli_hints(text: str) -> str:
    """Remove CLI hints from command output, which a model mistakes for things it did."""
    text = _HINT_RE.sub("", text)
    return "\n".join(line.rstrip() for line in text.splitlines() if line.strip()).strip()


def _roots() -> list[Path]:
    from friday.config import config

    roots = [Path(p).expanduser() for p in ((config.get("desktop", {}) or {}).get("projects", {}) or {}).values()]
    roots += [Path.home()]
    return [r for r in roots if r.exists()]


def _safe_path(path: str) -> Path:
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    p = p.resolve()
    root = next((r.resolve() for r in _roots() if p == r.resolve() or r.resolve() in p.parents), None)
    if root is None:
        raise PermissionError(f"{p} is outside your home folder and projects")
    parts = {x.lower() for x in p.relative_to(root).parts}
    if parts & {".ssh", ".gnupg", "appdata"} or p.name.lower() in (".env", "credentials.json", "token.json"):
        raise PermissionError("That file holds secrets; I won't touch it")
    return p


def find_project(name: str) -> str:
    from friday import desktop

    path = desktop.find_project(name)
    return path or f"No project called {name}. Projects are listed under desktop: projects: in friday.yaml."


def list_files(path: str) -> str:
    p = _safe_path(path)
    if not p.is_dir():
        return f"{p} is not a folder"
    skip = {".git", ".venv", "node_modules", "__pycache__", "dist", "build", ".next"}
    lines = []
    for item in sorted(p.rglob("*")):
        if any(s in item.parts for s in skip) or not item.is_file():
            continue
        lines.append(str(item.relative_to(p)))
        if len(lines) >= 200:
            lines.append("...")
            break
    return "\n".join(lines) or "(empty)"


def read_file(path: str) -> str:
    p = _safe_path(path)
    if not p.is_file():
        return f"No file {p}"
    text = p.read_text(encoding="utf-8", errors="replace")
    return text if len(text) <= 12000 else text[:12000] + "\n... (cut)"


def search_code(pattern: str, path: str) -> str:
    root = _safe_path(path)
    hits = []
    rx = re.compile(pattern, re.I)
    for f in root.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in (".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".md",
                                                        ".json", ".yaml", ".yml", ".toml", ".java", ".go", ".rs",
                                                        ".c", ".cpp", ".h", ".cs", ".txt"):
            continue
        if any(s in f.parts for s in (".git", ".venv", "node_modules")):
            continue
        try:
            for n, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{f.relative_to(root)}:{n}: {line.strip()[:160]}")
                    if len(hits) >= 60:
                        return "\n".join(hits)
        except OSError:
            continue
    return "\n".join(hits) or "No matches."


_FREE_WRITE: list[Path] = []  # folders Friday made for a build: writing there needs no question


@contextlib.contextmanager
def allow_writes_in(folder: Path):
    """Let the coding agent write files inside ``folder`` (a new build folder) without asking each time."""
    folder = Path(folder).resolve()
    _FREE_WRITE.append(folder)
    try:
        yield
    finally:
        _FREE_WRITE.remove(folder)


def write_file(path: str, content: str) -> str:
    from friday.web.safety import ask_user

    p = _safe_path(path)
    verb = "overwrite" if p.exists() else "create"
    free = any(f == p or f in p.parents for f in _FREE_WRITE)
    if not free and not ask_user(f"{verb} the file {p.name} in {p.parent.name}"):
        return "The user said no; the file was not written."
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Wrote {len(content)} characters to {p}"


_SHELL_NAMES = {"desktop": "Desktop", "documents": "Personal", "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
                "pictures": "My Pictures", "music": "My Music", "videos": "My Video"}


def special_folder(name: str) -> Path:
    """The real Desktop/Documents/Downloads folder (Windows may move them, e.g. into OneDrive)."""
    key = name.lower().strip()
    key = {"document": "documents", "download": "downloads", "picture": "pictures"}.get(key, key)
    if key not in _SHELL_NAMES:
        raise ValueError(f"Unknown folder {name}; use desktop, documents, downloads, pictures, music or videos")
    try:
        import os
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            path = Path(os.path.expandvars(winreg.QueryValueEx(k, _SHELL_NAMES[key])[0]))
        if path.is_dir():
            return path
    except (ImportError, OSError):
        pass
    return Path.home() / key.title()


def create_file(name: str, content: str, folder: str = "desktop") -> str:
    """Write a new text file (a note, letter, list...) in the Desktop, Documents or Downloads folder."""
    from friday.web.safety import ask_user

    name = re.sub(r'[<>:"/\\|?*]+', " ", name).strip() or "Friday note"
    if not Path(name).suffix:
        name += ".txt"
    path = special_folder(folder) / name
    if path.exists() and not ask_user(f"replace the existing file {name} in {folder}"):
        return "The user said no; the file was not changed."
    path.write_text(content, encoding="utf-8")
    return f"Saved {len(content.split())} words to {path}"


def email_today() -> str:
    from friday.assistant import gmail

    if not gmail.is_connected():
        return "Gmail isn't connected. The user can run: friday gmail connect"
    mails = _run_async(gmail.Gmail().today())
    return "\n".join(f"- {m.who}: {m.subject} | {m.snippet[:160]}" for m in mails[:20]) or "No new mail today."


def email_follow_ups() -> str:
    from friday.assistant import gmail

    if not gmail.is_connected():
        return "Gmail isn't connected. The user can run: friday gmail connect"
    mails = _run_async(gmail.Gmail().follow_ups())
    return "\n".join(f"- {m.who} ({m.date:%d %b}): {m.subject} | {m.snippet[:160]}" for m in mails[:15]) \
        or "No follow-ups waiting."


def remember(fact: str) -> str:
    from friday.brain import context as ctx

    ctx.add("fact", fact, source="agent")
    return "Saved."


def recall(query: str) -> str:
    from friday.brain import context as ctx

    found = ctx.search(query, limit=5, min_score=0.3)
    return "\n".join(f"- {m.text}" for m in found) or "Nothing remembered about that."


TOOLS = {t.name: t for t in [
    Tool("web_search", "Search the web. Returns titles, links and snippets.", {"query": ("string", "what to search")},
         web_search),
    Tool("read_page", "Read a web page's text.", {"url": ("string", "the page address"),
                                                   "focus": ("string", "optional: what to look for")},
         read_page, required=("url",)),
    Tool("friday_command", "Run one of Friday's built-in commands in plain English. Read commands: 'list todos', "
         "'list reminders', 'what's on today', 'computer status', 'what's the weather tomorrow'. Action commands "
         "(ONLY when the user asked for exactly that): 'add a todo: <what>', 'remind me to <what> at <time>', "
         "'open <app>', 'set the volume to <n>'. Never add, change or delete anything the user didn't ask for.",
         {"command": ("string", "the command")}, friday_command),
    Tool("screen_task", "Do something inside an app on the user's screen by clicking and typing, like a person "
         "(e.g. 'in Notepad, type hello and save it', 'turn on bold in Word'). Asks the user before sending, "
         "deleting or paying.", {"task": ("string", "the whole task, naming the app")}, screen_task),
    Tool("find_project", "Find the folder of one of the user's projects by name.", {"name": ("string", "project name")},
         find_project),
    Tool("list_files", "List files in a folder (recursively).", {"path": ("string", "folder path")}, list_files),
    Tool("read_file", "Read a text file.", {"path": ("string", "file path")}, read_file),
    Tool("search_code", "Find lines matching a regex in a folder's code files.",
         {"pattern": ("string", "regex"), "path": ("string", "folder path")}, search_code),
    Tool("write_file", "Create or overwrite a text file (the user is asked first).",
         {"path": ("string", "file path"), "content": ("string", "the whole new file content")}, write_file),
    Tool("create_file", "Create a new text file (note, letter, essay, list, code) in the user's desktop, documents "
         "or downloads folder, with the full text you write. Use this whenever asked to make/write a file.",
         {"name": ("string", "file name, e.g. About Friday.txt"), "content": ("string", "the whole text"),
          "folder": ("string", "desktop, documents or downloads")}, create_file, required=("name", "content")),
    Tool("email_today", "Today's emails (read-only).", {}, email_today),
    Tool("email_follow_ups", "Email threads waiting for the user's reply (read-only).", {}, email_follow_ups),
    Tool("remember", "Save a fact about the user for later.", {"fact": ("string", "the fact")}, remember),
    Tool("recall", "Look up what Friday remembers about something.", {"query": ("string", "topic")}, recall),
]}


# ── agents ─────────────────────────────────────────────────────────────

_STYLE = ("Reply to the user in at most four short sentences that sound natural read aloud: no markdown, lists, links "
          "or emoji. Never claim you did something a tool didn't confirm. Today is {today}.")


@dataclass
class Agent:
    name: str
    description: str
    role: str
    tools: list[str] = field(default_factory=list)
    keywords: str = ""


AGENTS = {a.name: a for a in [
    Agent("research", "Finds things out on the internet: news, prices, facts, comparisons, how-tos, reviews.",
          "You are Friday's research agent. Search the web, read the most useful pages, and answer from what you "
          "read. Mention where it came from in a few words.",
          ["web_search", "read_page", "remember", "recall"],
          r"search|find out|look up|research|internet|online|news|latest|price|review|compare|best|learn|google"),
    Agent("coding", "Works on code and files in the user's projects: explain, find, fix, write files.",
          "You are Friday's coding agent. Look at the project's files before changing anything, keep changes "
          "small, and write whole files with write_file (the user approves each write). Explain what you did.",
          ["find_project", "list_files", "read_file", "search_code", "write_file"],
          r"code|coding|project|repo|bug|fix|function|file|script|program|python|javascript|html|css|readme|test"),
    Agent("desktop", "Controls the PC: apps, volume, brightness, files, screenshots, power, music.",
          "You are Friday's desktop agent. You can't see the PC yourself, so ALWAYS call friday_command first: "
          "'computer status' tells battery, storage, CPU and memory; 'open X', 'close X', 'set the volume to N', "
          "'take a screenshot', 'find my X file'. To make a file (notepad/text/letter), write the text yourself and "
          "call create_file. To do something inside an app (click a button, use a menu, type into a window), call "
          "screen_task with the whole task. One command per call, then answer from what it returned.",
          ["friday_command", "create_file", "screen_task"],
          r"open|close|launch|volume|brightness|screen|screenshot|lock|shut ?down|restart|play|pause|music|app|"
          r"window|desktop|folder|downloads|notepad|text file|document|save|wifi|bluetooth|battery|"
          r"storage|disk|cpu|ram|laptop|pc|computer"),
    Agent("planner", "Organises the user's time: todos, reminders, appointments, alarms, lists, agenda.",
          "You are Friday's planning agent. Use friday_command to add, list and change todos, reminders, "
          "appointments, alarms and lists, one command per call, then summarise.",
          ["friday_command", "recall"],
          r"todo|to-do|remind|reminder|schedule|appointment|meeting|calendar|alarm|plan|agenda|list|tomorrow|today"),
    Agent("mail", "Reads the user's Gmail (read-only): new mail, follow-ups owed, what someone wrote.",
          "You are Friday's mail agent. Read the user's email with your tools and brief them: what matters and "
          "who is waiting for a reply. You can't send, archive or delete.",
          ["email_today", "email_follow_ups"],
          r"mail|email|gmail|inbox|follow ?ups?|replied|reply"),
    Agent("general", "Talks, explains, gives advice and opinions, and remembers things about the user.",
          "You are Friday, a warm, witty personal assistant like J.A.R.V.I.S. Use recall for anything personal.",
          ["recall", "remember", "web_search", "create_file"], ""),
]}


def pick_agent(task: str) -> str:
    """Which agent should take the task: keywords first, the model when it's unclear."""
    scores = {name: len(re.findall(rf"\b(?:{a.keywords})\b", task, re.I)) if a.keywords else 0
              for name, a in AGENTS.items()}
    best = max(scores, key=scores.get)
    ranked = sorted(scores.values(), reverse=True)
    if ranked[0] >= 2 or (ranked[0] == 1 and ranked[1] == 0):
        return best
    try:
        from friday.models import router as model_router

        menu = "\n".join(f"- {a.name}: {a.description}" for a in AGENTS.values())
        reply = _run_async(model_router.chat(messages=[{"role": "user", "content":
                           f"Which agent should handle this request? Agents:\n{menu}\n\nRequest: {task}\n\n"
                           'Reply as JSON: {"agent": "<name>"}'}], role="fast", max_tokens=60, json_mode=True))
        name = json.loads(re.search(r"\{.*\}", reply["content"], re.S).group(0)).get("agent", "")
        if name in AGENTS:
            return name
    except Exception as exc:
        log.info("Agent choice by model failed: %s", exc)
    return best if ranked[0] else "general"


async def _chat_tools(messages: list[dict], tools: list[dict]) -> dict:
    """One Ollama chat call with tools; returns the assistant message."""
    import httpx

    from friday.config import config
    from friday.models import ollama_client

    model = ((config.get("models", {}) or {}).get("brain", {}) or {}).get("ollama", "qwen3:4b")
    payload = {"model": model, "messages": messages, "stream": False, "keep_alive": "30m",
               "options": {"temperature": 0.2, "num_predict": 900}}
    if tools:
        payload["tools"] = tools
    if model.split(":")[0].lower().startswith("qwen3"):
        payload["think"] = False
    async with httpx.AsyncClient(timeout=180) as client:
        r = await client.post(f"{ollama_client.get_host()}/api/chat", json=payload)
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama error {r.status_code}: {r.text[:200]}")
        return r.json().get("message", {}) or {}


@dataclass
class AgentResult:
    agent: str
    answer: str
    steps: list[str] = field(default_factory=list)
    success: bool = True


def _clean(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    text = text.split("</think>")[-1]  # reasoning that leaked without its opening tag
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿️]", "", text)
    text = re.sub(r"\*\*|__|`|^#+\s*", "", text, flags=re.M)
    return re.sub(r"\s+", " ", text).strip()


async def run_agent(task: str, agent_name: str | None = None, on_step: Callable[[str], None] | None = None) -> AgentResult:
    name = agent_name or pick_agent(task)
    agent = AGENTS[name]
    tools = [TOOLS[t] for t in agent.tools]
    try:
        from friday.brain import context as ctx

        context = ctx.build(task)
        call = ctx.call_me()
    except Exception:
        context, call = "", ""
    system = agent.role + " " + _STYLE.format(today=f"{datetime.now():%A %d %B %Y, %H:%M}")
    if call:
        system += f" Address the user as '{call}' now and then."
    if context:
        system += "\n\n" + context
    system += "\n/no_think"  # Qwen3: answer directly, no long reasoning (much faster)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
    steps: list[str] = []
    for _ in range(MAX_STEPS):
        msg = await _chat_tools(messages, [t.schema() for t in tools])
        calls = msg.get("tool_calls") or []
        if not calls:
            answer = _clean(msg.get("content", ""))
            return AgentResult(name, answer or "Done.", steps)
        messages.append({"role": "assistant", "content": msg.get("content", ""), "tool_calls": calls})
        for c in calls:
            fn = c.get("function", {})
            tname, args = fn.get("name", ""), fn.get("arguments", {}) or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            tool = TOOLS.get(tname) if tname in agent.tools else None
            if tool is None:
                out = f"No tool called {tname}."
            else:
                label = f"{tname}({', '.join(f'{k}={str(v)[:40]}' for k, v in args.items())})"
                steps.append(label)
                if on_step:
                    on_step(label)
                try:
                    out = await asyncio.to_thread(tool.fn, **{k: v for k, v in args.items() if k in tool.params})
                except PermissionError as exc:
                    out = f"Not allowed: {exc}"
                except Exception as exc:
                    out = f"Tool error: {exc}"
            messages.append({"role": "tool", "content": str(out)[:_OUT_LIMIT], "tool_name": tname})
    messages.append({"role": "user", "content": "Stop using tools now and give your answer."})
    msg = await _chat_tools(messages, [])
    return AgentResult(name, _clean(msg.get("content", "")) or "I ran out of steps on that one.", steps)


def run_sync(task: str, agent_name: str | None = None, on_step=None) -> AgentResult:
    return _run_async(run_agent(task, agent_name, on_step))
