<div align="center">

# Friday

### A local-first, Jarvis-style personal assistant for your PC

**Say "Friday, …" and it books appointments without clashes, sets reminders, keeps your to-dos, reads your day, researches the web with sources, drives a real browser, controls your computer and hands real coding work to AI agents. Everything runs on your own machine with free local models.**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Typer](https://img.shields.io/badge/CLI-Typer%20%2B%20Rich-000000)
![Ollama](https://img.shields.io/badge/LLM-Ollama%20(local)%20%C2%B7%20OpenRouter%20(fallback)-black?logo=ollama&logoColor=white)
![Whisper](https://img.shields.io/badge/Speech-faster--whisper%20%2B%20Piper-6E4AFF)
![Playwright](https://img.shields.io/badge/Browser-Playwright-2EAD33?logo=playwright&logoColor=white)
![Platform](https://img.shields.io/badge/Best%20on-Windows-0078D6?logo=windows&logoColor=white)
![Tests](https://img.shields.io/badge/tests-397-success)
![License](https://img.shields.io/badge/license-MIT-green)

</div>

---

## Table of Contents

- [Overview](#overview)
- [What Friday Can Do](#what-friday-can-do)
- [Architecture](#architecture)
- [How a Request Is Understood](#how-a-request-is-understood)
- [Request Lifecycle](#request-lifecycle)
- [The Always-On Process](#the-always-on-process)
- [Models](#models)
- [Safety Model](#safety-model)
- [Getting Started](#getting-started)
- [First-Day Walkthrough](#first-day-walkthrough)
- [CLI Reference](#cli-reference)
- [Configuration](#configuration)
- [Where Your Data Lives](#where-your-data-lives)
- [Project Structure](#project-structure)
- [Development](#development)
- [Further Reading](#further-reading)

---

## Overview

Friday is a **personal assistant that lives on your computer**. You can talk to it, type to it with `friday ask "…"`, or let it run in the background from log-on. It understands English, Hindi and Hinglish, answers out loud with free local neural voices, and keeps a memory of what it has learned about you.

It has three layers:

1. **Assistant core.** Deterministic and offline: appointments with clash checks, reminders, to-dos, lists, recurring automations, a daily briefing, timers, expenses and habits. All of it is stored in local SQLite.
2. **Brain.** Local Ollama models (Qwen3 4B for English, Gemma 3 4B for Hindi) answer free-form questions. They share one searchable memory and can search the web when a question needs fresh facts.
3. **Hands.** A Playwright browser agent, PC controls, read-only Gmail, Google Calendar sync and a phone receptionist. Real software work is routed to coding agents: Claude Code, Codex CLI or OpenClaw.

> **No API keys required.** Friday works out of the box with Ollama. OpenRouter is an optional cloud fallback.

---

## What Friday Can Do

| Area | Examples |
|---|---|
| **Calendar** | "book dentist friday 3pm for 45 minutes" (refuses double-bookings) · "when am I free tomorrow?" · "move my dentist appointment to Friday 4pm" |
| **Reminders & to-dos** | "remind me to call mom at 6" · "add a todo: renew passport" · "remind me every month on the 1st to pay rent" |
| **Automations** | "every weekday at 8am brief me" · "every monday at 10am summarize my open GitHub PRs" |
| **Briefings** | "good morning" reads appointments, reminders, to-dos, weather and your next free hour · "what did I get done today?" |
| **Research** | "research the best budget 4K monitors" writes a cited Markdown report from real sources |
| **Browser tasks** | "go to amazon.in and find the price of a Kindle" · train, flight, bus and movie bookings that stop at payment |
| **Your PC** | open or close apps, volume, brightness, dark mode, lock, screenshots, find files, battery and disk status |
| **Everyday** | weather (Open-Meteo), news (Google News), timers, alarms, notes, unit and currency conversion, a focus timer |
| **Messages** | read and summarize unread Gmail (read-only) · WhatsApp Web and Gmail drafts that send only after your yes |
| **Memory** | "my sister is Riya" · "that's wrong, it's 4 pm" · "where did I park my car?" |
| **Vision** | "what's on my screen?" / "explain this error" using a local vision model |
| **Use your apps** | "in Notepad, type hello and save it" · "click the Save button" · "scroll down" / "next tab" / "again" with no AI call · "show me how to change the font size" draws arrows on your screen · Esc twice stops her ([Screen control](docs/SCREEN.md)) |
| **Coding** | "in my website project, fix the header" runs a coding agent inside that folder · "make a full app for X" builds it in `~/FridayProjects` |
| **Phone calls** | announces callers, or takes a message as an AI receptionist, through Windows Phone Link |

The full list of phrases is in the [User Guide](docs/USER_GUIDE.md#always-on-like-jarvis).

---

## Architecture

```mermaid
flowchart TB
    subgraph IN["Ways in"]
        ASK["friday ask …<br/>typed request"]
        VOICE["friday start / friday voice<br/>mic → faster-whisper → wake word"]
        SCHED["Scheduler / daemon<br/>reminders · automations"]
        RUN["friday run …<br/>coding task"]
    end

    INTENT["assistant/intent.py<br/>rules → LLM classifier → fallback"]

    subgraph CORE["Assistant core (deterministic, offline)"]
        SVC["service.py<br/>schedule · remind · todo · automate · briefing"]
        QUICK["quick.py · extras.py<br/>maths · units · weather · news · timers"]
        STORE[("assistant.db<br/>SQLite, WAL")]
    end

    subgraph BRAIN["Brain"]
        SMART["brain/smart.py<br/>English → Qwen3 4B · Hindi → Gemma 3 4B"]
        CTX[("context.db<br/>conversation · facts · preferences<br/>web findings · corrections")]
        TEAM["agents/team.py<br/>research · coding · desktop<br/>planner · mail · general"]
    end

    subgraph HANDS["Hands"]
        WEB["web/<br/>Playwright browser · research<br/>browsing agent · routines"]
        SAFE{{"web/safety.py<br/>confirm before commit<br/>never types payment data"}}
        DESK["desktop.py<br/>apps · files · volume · vision"]
        GOOG["Google Calendar sync<br/>Gmail (read-only)"]
        CALLS["calls/<br/>Phone Link receptionist"]
    end

    subgraph ORCH["Coding-agent orchestrator"]
        HERMES["brain/hermes.py<br/>memory → plan → route → learn"]
        ROUTER["router/ai_router.py<br/>LLM routing + fallback chain"]
        AGENTS["Claude Code · Codex CLI · OpenClaw"]
        MEM[("Short-term TTL memory<br/>ChromaDB long-term<br/>JSON task logs")]
    end

    subgraph MODELS["models/router.py"]
        OLL["Ollama (primary)"]
        OR["OpenRouter (fallback)"]
    end

    ASK & VOICE --> INTENT
    SCHED --> SVC
    INTENT --> SVC & QUICK & SMART & TEAM & WEB & DESK & CALLS
    SVC --> STORE
    SVC <--> GOOG
    SMART <--> CTX
    TEAM --> WEB & DESK
    WEB --> SAFE
    RUN --> HERMES
    INTENT -- "project coding task" --> HERMES
    SCHED -- "agent automations" --> HERMES
    HERMES --> ROUTER --> AGENTS
    HERMES <--> MEM
    SMART & TEAM & INTENT & ROUTER -.-> MODELS
```

| Package | Responsibility |
|---|---|
| `friday/cli.py` | Typer app; registers every command group (assistant, web, voice, jarvis, calls, brain, gmail, team, shortcuts) |
| `friday/assistant/` | Intent parsing, time parsing, SQLite store, scheduling service, daemon, Google Calendar, Gmail, quick answers, extras, habits, money, shortcuts, recap |
| `friday/brain/` | Hermes orchestrator, smart bilingual answers, shared context memory, lessons and learning, planner |
| `friday/agents/` | Friday's six local tool-using agents and the app builder |
| `friday/web/` | Playwright browser, search providers, page extraction, research reports, browsing agent, routines, ticket booking, safety gate |
| `friday/voice/` | Microphone capture, Whisper STT, Piper/pyttsx3/system TTS, sessions, wake word, dictation, speaker ID |
| `friday/router/` · `friday/adapters/` | LLM-based choice between coding CLIs, and the subprocess adapters for them |
| `friday/models/` | Ollama and OpenRouter clients behind one router |
| `friday/memory/` · `friday/learning/` · `friday/health/` | Task memory, feedback loop, health monitor and version guard for the agent CLIs |
| `friday/jarvis.py` | `friday start`: scheduler + voice + orb in one process, `friday setup`, log-on autostart |
| `friday/calls/` | Phone Link integration and the AI receptionist |

---

## How a Request Is Understood

Clear requests never touch an LLM. Times are always parsed by `timeparse.py` and are never taken from the model's output.

```mermaid
flowchart LR
    T["Request text"] --> R{"Deterministic rules<br/>parse_rules()"}
    R -- match --> I["Intent<br/>schedule · remind · todo · agenda · web_task · …"]
    R -- no match --> Q{"Plain question?"}
    Q -- yes --> CHAT["chat → brain/smart.py"]
    Q -- no --> L{"LLM classifier<br/>parse_with_llm()"}
    L -- plausible --> I
    L -- implausible / offline --> F{"Looks like a question?"}
    F -- yes --> CHAT
    F -- no --> AG["agent_task → local agent team<br/>(or a coding CLI inside a project)"]
    I --> X["run_intent() → handler"]
```

Use `friday ask --dry-run "…"` to see how a request was understood, or `--no-llm` to use the rules only.

---

## Request Lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor U as You
    participant M as Mic + faster-whisper
    participant S as Voice session
    participant I as Intent parser
    participant H as Handler
    participant B as Brain / agents
    participant DB as assistant.db / context.db
    participant TTS as Piper voice

    U->>M: "Friday, book the dentist tomorrow at 3"
    M->>S: transcript (offline)
    S->>S: wake word "Friday" found
    S->>I: understand(text)
    I-->>S: Intent(schedule, "dentist", tomorrow 15:00)
    S->>H: run_intent()
    H->>DB: clash check → insert event + reminder
    H-->>S: "Booked Dentist on Tue 15:00"
    S->>TTS: speak reply
    TTS-->>U: 🔊
    Note over S: follow-up window: answer again<br/>without saying "Friday" (voice.follow_up_seconds)
    U->>M: "what's the latest on ISRO?"
    S->>I: understand → chat
    I->>B: smart answer
    B->>B: needs fresh facts → web search
    B->>DB: save web finding + turn
    B-->>U: spoken answer
```

---

## The Always-On Process

`friday start` runs everything in one process, and `friday autostart install` launches it at log-on through Windows Task Scheduler.

```mermaid
flowchart LR
    START["friday start"] --> SCHED["Scheduler thread<br/>tick every 10 s"]
    START --> VOICE["Hands-free voice loop<br/>wake word: Friday"]
    START --> ORB["Glowing orb window<br/>(ui.orb)"]
    START --> WATCH["Watchers<br/>battery 20 % / 10 % / full"]
    START --> BRIEF["Morning briefing on first start<br/>(assistant.briefing_on_start)"]

    SCHED --> REM["Due reminders<br/>spoken + desktop popup"]
    SCHED --> AUTO["Due automations<br/>claimed first, then run"]
    SCHED --> SYNC["Google Calendar sync"]
    AUTO --> KIND{"action"}
    KIND --> B1["briefing / notify"]
    KIND --> B2["research → cited report"]
    KIND --> B3["web routine replay"]
    KIND --> B4["agent task → Hermes"]
```

The daemon **claims** an automation by moving its `next_run` forward before running it. A crash or a second daemon therefore never runs the same job twice. Work missed while the PC was off runs once on the next start. If there is no microphone, `friday start` still delivers reminders and runs automations.

---

## Models

| Role | Default (Ollama) | Cloud fallback (OpenRouter) | Used for |
|---|---|---|---|
| Brain | `qwen3:4b-instruct-2507-q4_K_M` | `qwen/qwen-2.5-72b-instruct` | Answers, intent classification, agents, routing |
| Fast | same as brain (one model in GPU memory) | `qwen/qwen-2.5-coder-32b-instruct` | Quick evaluations |
| Hindi | `gemma3:4b` | `google/gemma-3-27b-it` | Hindi/Hinglish answers and translation |
| Vision | `qwen2.5vl:3b` | — | "What's on my screen?" and screen control (`qwen2.5vl:7b` clicks more accurately) |
| Embeddings | `nomic-embed-text` | — | Searching `context.db` by meaning |
| Speech-to-text | faster-whisper `small` (multilingual) | — | Offline transcription, GPU when available |
| Text-to-speech | Piper `en_US-amy-medium` / `hi_IN-priyamvada-medium` | — | Free local neural voices |

Hard Hindi questions (explain, compare, plan, maths, code) are translated to English by Gemma, solved by Qwen, and translated back.

---

## Safety Model

| Guard | What it does |
|---|---|
| **Confirm before commit** | Buying, sending, posting, submitting or deleting in the browser needs your yes (`web/safety.py`). The background daemon cannot ask, so such steps stop and report instead of acting. |
| **No payment data** | The browser refuses to type card, UPI, bank, PIN or OTP details. Ticket bookings stop at the payment page and you pay yourself. |
| **Messages** | WhatsApp and email are read back to you and sent only after your yes. Gmail access is read-only. |
| **Destructive PC actions** | Shutdown, restart, emptying the recycle bin and cancelling appointments all ask first. |
| **Screen control** | Never types into password, card or OTP fields or runs dangerous shell text. Send, Pay, Delete, Enter in chat apps and Alt+F4 ask first. Esc twice, or touching the mouse or keyboard, stops her at once. |
| **Coding agents** | The local coding agent asks before each file write. The app builder asks before using your Claude plan. |
| **Receptionist** | Only takes messages and says when you're free. It never books, pays, agrees to anything or shares other details. |
| **Local by default** | Speech, memory, vision and the default models all run on your PC. Nothing is sent to the cloud unless you set `OPENROUTER_API_KEY`. |

---

## Getting Started

### Prerequisites

| Requirement | Why |
|---|---|
| **Python 3.10+** | Runtime |
| **[Ollama](https://ollama.com)** | Local AI models (optional: common requests work without it) |
| A microphone and speakers | Voice (optional) |
| Claude Code, Codex CLI or OpenClaw | Coding tasks (optional) |

### Option A: one command on Windows (recommended)

From the cloned folder in PowerShell:

```powershell
git clone https://github.com/tecsmurf/Friday-Hub.git
cd Friday-Hub
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
```

The script makes a `.venv` and installs Friday with the `voice`, `browser`, `google` and `screen` extras. It adds `friday` to your user PATH, then runs `friday setup`, which:

1. installs any missing optional features
2. downloads Chromium for Playwright (falls back to Microsoft Edge)
3. downloads the Whisper speech model and tests your mic and speakers
4. checks Ollama or OpenRouter and looks for coding-agent CLIs
5. checks the Google Calendar connection
6. registers Friday to start at log-on

It is safe to run again; it only adds what is missing.

### Option B: manual install (any OS)

```bash
git clone https://github.com/tecsmurf/Friday-Hub.git
cd Friday-Hub
python -m venv .venv
source .venv/bin/activate                 # Windows: .venv\Scripts\activate
pip install -e ".[voice,browser,google,screen]"  # or just `pip install -e .` for the core
cp .env.example .env                      # Windows: copy .env.example .env
friday setup
```

| Extra | Adds |
|---|---|
| `voice` | faster-whisper, sounddevice, pyttsx3, Piper TTS, pycaw (Windows volume) |
| `browser` | Playwright |
| `google` | Google Calendar and Gmail OAuth |
| `screen` | Pillow and comtypes: clicking, typing and UI Automation in your apps |
| `gpu` | CUDA libraries for faster Whisper on NVIDIA GPUs |
| `dev` | pytest, ruff, Playwright, Google auth |

### Pull the local models

```bash
ollama pull qwen3:4b-instruct-2507-q4_K_M   # brain (or set OLLAMA_BRAIN_MODEL)
ollama pull gemma3:4b                       # Hindi
ollama pull nomic-embed-text                # memory search
ollama pull qwen2.5vl:3b                    # optional: "what's on my screen?" and screen control (7b is sharper)
```

> `.env.example` sets `OLLAMA_BRAIN_MODEL=qwen3:4b`. After you copy it to `.env`, pull that tag too, or change the value.

### Optional connections

```bash
friday calendar connect --credentials client_secret.json   # Google Calendar (OAuth desktop client)
friday gmail connect                                       # read-only Gmail
friday web login irctc.co.in                               # sign in once; the session is kept
npm i -g @anthropic-ai/claude-code                         # a coding agent for `friday run`
```

---

## First-Day Walkthrough

1. **Check everything is ready.**
   ```bash
   friday doctor          # providers, agent CLIs, health
   friday voice status    # mic, speech model, voices
   ```
2. **Try a typed request** and see how Friday understood it:
   ```bash
   friday ask --dry-run "book dentist friday 3pm for 45 minutes at Smile Clinic"
   friday ask "book dentist friday 3pm for 45 minutes at Smile Clinic"
   friday agenda friday
   ```
3. **Set up a routine:** `friday ask "every weekday at 8am brief me"`, then `friday automate list`.
4. **Talk to it.** Run `friday voice` (push-to-talk: press Enter and speak) or `friday voice --wake` (hands-free).
5. **Go always-on.** Run `friday start` (add `--no-voice` for the scheduler only) or `friday autostart install`. From then on, just say *"Friday, …"*.
6. **Research something:** `friday research "best budget 4K monitors 2026"`. The cited report is saved under `data/research/`.
7. **Let it remember:** say *"Friday, my sister is Riya"*. You can check later with `friday brain memories`.
8. **Hand off code:** `friday run "explain how the auth middleware works"` routes it to the best installed coding agent.
9. **If something misbehaves**, run `friday voice monitor` to see the flight recorder (`data/logs/events.jsonl`).

---

## CLI Reference

<details>
<summary><b>All commands</b> (run <code>friday &lt;command&gt; --help</code> for options)</summary>

| Group | Commands |
|---|---|
| **Talk** | `ask` · `voice` (`--wake`, `say`, `status`, `setup`, `monitor`) · `start` · `orb` |
| **Calendar** | `agenda` · `schedule` · `cancel` · `free` · `calendar connect / status / sync / export / disconnect` |
| **Tasks** | `todo add / list / done / rm` · `remind add / list / rm` |
| **Automations** | `automate add / list / pause / resume / rm / run` · `daemon run / install / uninstall` |
| **Web** | `research` · `web open / shot / search / do / login / setup / status` · `web routine list / new / show / run / rm` |
| **Screen** | `screen do / guide / run / look / status` · `screen notes add / remove` · `mcp` (lets Claude Code use your screen) |
| **Brain** | `brain ask / memories / remember / forget / learn / status` |
| **Agents** | `team list / run / pick` (local agents) · `run` (coding CLIs) · `status` · `doctor` · `history` · `memory` · `feedback` |
| **Gmail** | `gmail connect / status / updates / disconnect` |
| **Calls** | `calls setup / status / practice / messages / answer / decline` |
| **Shortcuts** | `shortcut list / add / rm` |
| **System** | `setup` · `autostart install / uninstall / status` · `config` |

Global option: `-v / --verbose` logs diagnostics to stderr. Exit codes: `0` success, `1` failure, `2` usage error.

From a source checkout without installing: `python run.py <command>` or `python -m friday <command>`.

</details>

---

## Configuration

Friday reads `friday.yaml` from the first of these locations that exists:

| Priority | Source |
|---|---|
| 1 | `FRIDAY_CONFIG` environment variable |
| 2 | `./friday.yaml` in the current directory |
| 3 | `friday.yaml` beside the source checkout |
| 4 | The packaged default (`friday/defaults/friday.yaml`) |

`${VAR:-default}` values are filled from the environment or `.env`. Real environment variables always win.

| `friday.yaml` section | Controls |
|---|---|
| `models` | Brain, fast, Hindi and vision models per provider |
| `agents` · `router` | Coding CLIs (command, args, priority, timeout) and their fallback chain |
| `assistant` | City, news region, currency, battery alerts, music service, workday hours, reminder lead time, Google Calendar |
| `web` | Headless mode, browser channel, search provider (`duckduckgo` / `brave` / `searxng`), research sources, ticket sites |
| `profile` · `contacts` | Your traveller details for bookings, and names to dial |
| `desktop` | Your own app, folder and project names, and where to search for files |
| `screen` | Screen control mode, vision model, capture size, overlay, stop-on-touch |
| `voice` | Whisper model, language (`auto` = English + Hindi), wake word, follow-up window, TTS engine and Piper voices |
| `calls` | `off` / `announce` / `receptionist` and the virtual audio devices |
| `memory` · `health` · `learning` · `ui` | Agent memory limits, version lock, feedback loop, the orb |

| Environment variable | Purpose |
|---|---|
| `OLLAMA_HOST` | Ollama server (default `http://localhost:11434`) |
| `OLLAMA_BRAIN_MODEL` · `OLLAMA_FAST_MODEL` · `OLLAMA_HINDI_MODEL` · `OLLAMA_VISION_MODEL` | Model overrides |
| `OPENROUTER_API_KEY` (+ `OPENROUTER_*_MODEL`) | Optional cloud fallback |
| `CLAUDE_CODE_CMD` · `CODEX_CMD` · `OPENCLAW_CMD` | Paths to the coding CLIs |
| `BRAVE_API_KEY` | When `web.search_provider: brave` |
| `FRIDAY_CONFIG` · `FRIDAY_ENV_FILE` · `FRIDAY_HOME` | Config file, `.env` file and data folder |

---

## Where Your Data Lives

The data folder is `FRIDAY_HOME` if set. Otherwise it is the folder of the `friday.yaml` in use, or `~/.friday` with the packaged default. Run `friday config` to see it.

| Path | Contents |
|---|---|
| `data/assistant.db` | Appointments, reminders, to-dos, automations |
| `data/notes.jsonl` · `lists.json` · `habits.json` · `expenses.jsonl` | Notes, named lists, habit streaks, expense diary |
| `data/context.db` | Conversation, facts, preferences, web findings, corrections (with embeddings) |
| `data/memory/` | ChromaDB long-term memory of coding-agent tasks |
| `data/logs/` | Task logs, `friday.log`, flight recorder `events.jsonl` |
| `data/research/` · `data/screenshots/` · `data/routines/` | Reports, screenshots, saved web routines |
| `data/browser-profile/` | Browser sign-ins from `friday web login` |

---

## Project Structure

```text
Friday-Hub/
├── friday/
│   ├── cli.py · jarvis.py · desktop.py · display.py · flight.py · watchers.py · config.py
│   ├── assistant/      # intent, timeparse, store, service, daemon, calendar, gmail, quick, extras, …
│   ├── brain/          # hermes, smart, context, lessons, learn, planner
│   ├── agents/         # local agent team + app builder
│   ├── web/            # browser, search, extract, research, agent, routines, tickets, safety
│   ├── screen/         # click/type in any app, UI Automation, screen agent, guide overlay, MCP server
│   ├── voice/          # listen, speech, session, dictation, language, speaker_id, winaudio
│   ├── calls/          # Phone Link + receptionist
│   ├── router/ · adapters/ · models/ · memory/ · learning/ · health/ · context/
│   ├── ui/orb.py
│   └── defaults/friday.yaml
├── scripts/            # install-windows.ps1, selftest.py, voicetest.py
├── tests/              # 33 test modules, offline by default
├── docs/               # USER_GUIDE.md, ENGINEERING_LOG.md, final-report.md, jarvis-test-checklist.md
├── friday.yaml · .env.example · pyproject.toml · run.py
└── .github/workflows/ci.yml
```

---

## Development

```bash
pip install -e ".[dev,voice]"
pytest -q                 # 397 tests; offline, using a temporary FRIDAY_HOME
ruff check friday tests
python scripts/selftest.py
```

**CI** (GitHub Actions) runs on Ubuntu and Windows with Python 3.10 and 3.13. It runs ruff, then pytest with real browser tests, and on 3.13 a real speech round trip (OS voice → Whisper → intent). It then smoke-tests the CLI, builds the wheel and checks that the default config is packaged.

House rules: every LLM call goes through `friday.models.router`; coding-CLI adapters extend `BaseAdapter`; heavy dependencies (ChromaDB, Whisper, Playwright) are imported lazily so the CLI starts fast. See [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Further Reading

| Document | What's inside |
|---|---|
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | The complete guide: every phrase, browser, voice, calls, Google setup, troubleshooting |
| [docs/SCREEN.md](docs/SCREEN.md) | Screen control: phrases, modes, safety, MCP and settings |
| [docs/ENGINEERING_LOG.md](docs/ENGINEERING_LOG.md) | Design decisions and fixes over time |
| [docs/jarvis-test-checklist.md](docs/jarvis-test-checklist.md) | Manual test checklist for the always-on assistant |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup and pull-request guidelines |

## License

[MIT](LICENSE). Screen control is based on ideas from Freefall (MIT); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
