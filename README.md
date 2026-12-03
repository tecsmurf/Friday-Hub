<p align="center">
  <strong>🧠 Friday</strong><br>
  <em>A local-first, Jarvis-style personal assistant: appointments, reminders, todos,
  daily automations, and AI coding agents</em>
</p>

<p align="center">
  <a href="#install"><img src="https://img.shields.io/badge/python-≥3.10-blue?logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="License: MIT"></a>
  <a href="#features"><img src="https://img.shields.io/badge/status-alpha-orange" alt="Status: Alpha"></a>
  <a href="#ollama-setup"><img src="https://img.shields.io/badge/LLM-Ollama%20%7C%20OpenRouter-purple?logo=data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIyNCIgaGVpZ2h0PSIyNCI+PC9zdmc+" alt="LLM Providers"></a>
</p>

---

Friday is a **personal assistant that runs on your own computer**. Tell it what you need in
plain language and it books appointments (refusing double-bookings), sets reminders, keeps
your to-do list, sends you a daily briefing, and runs recurring automations in the
background. It drives a real browser (Playwright) to research topics, read pages and do tasks
on websites for you. Anything that needs real work on code or your computer is handed to an AI agent.

```bash
friday ask "book dentist friday 3pm for 45 minutes at Smile Clinic"
friday ask "remind me to call mom tomorrow at 6pm"
friday ask "every weekday at 8am brief me"
friday ask "every monday at 10am summarize my open GitHub PRs"   # runs through an AI agent
friday ask "research best budget 4K monitors 2026"                # cited report from real sources
friday ask "go to amazon.in and find the price of a kindle paperwhite"   # browser agent
friday agenda tomorrow
friday daemon install    # start the background assistant at log-on (Windows)
```

### Always on, like Jarvis

```powershell
# Windows, from the Friday-Hub folder: installs everything and starts Friday at log-on
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
```

After that Friday runs in the background every time you log in. Just say **"Friday, ..."**:

| Say | Friday |
|---|---|
| "Friday, good morning" / "brief me" | reads your day: appointments, reminders, todos, next free hour |
| "Friday, book the dentist tomorrow at 3 p.m." | books it (refuses clashes, also in Google Calendar) and sets a reminder |
| "Friday, remind me to call Mom at 6" | reminds you at 6, out loud and with a popup |
| "Friday, add a todo: renew passport" / "mark renew passport as done" | keeps your to-do list |
| "Friday, cancel my dentist appointment" | asks "Should I cancel Dentist on Thu 15:00?", acts on your yes |
| "Friday, when am I free tomorrow?" / "what time is it?" | answers |
| "Friday, research the best budget 4K monitors" | browses real sources, says the summary, saves a cited report |
| "Friday, go to amazon.in and find the price of a Kindle" | drives a browser; asks out loud before buying, sending or deleting |
| "Friday, every weekday at 8 a.m. brief me" | sets up a recurring automation |
| "Friday, who wrote Hamlet?" | answers from the local AI model |
| "Friday, what's the weather tomorrow?" / "what's the news about cricket?" | free weather (Open-Meteo) and headlines (Google News); weather is in your briefing when `assistant.location` is set |
| "Friday, remember that my locker code is 4512" / "where did I park my car?" | notes it remembers for you |
| "Friday, set a 10 minute timer" / "wake me up at 7" | timers and alarms, spoken and popped up |
| "Friday, play lofi music" / "pause" / "next song" | YouTube or Spotify, and the media keys |
| "Friday, send a WhatsApp to Mom saying I'll be late" / "email Priya saying thanks" | WhatsApp Web or Gmail in a browser window; reads the message back and sends only on your yes |
| "Friday, check my email" / "any new WhatsApp messages?" | reads and sums up what's unread, changing nothing |
| "Friday, summarize my clipboard" / "translate my clipboard to Hindi" / "fix the text in my clipboard" | works on what you copied (and copies the result back) |
| "Friday, when I say good night, read tomorrow's agenda, set an alarm for 7am and lock my computer" | creates your own shortcut; then "Friday, good night" does all of it (`friday shortcut list`) |
| "Friday, plan my day" | suggests what to do when, fitting todos around appointments |
| "Friday, find my resume pdf" / "open my resume pdf" | searches your Desktop, Documents and Downloads and opens the newest match |
| "Friday, how's my battery?" | battery, free disk space and memory |
| "Friday, what can you do?" | a spoken tour of everything above |
| "Friday, remind me when I get back to my computer to call the bank" | said when Friday next comes online; it also reads your day once each morning (`assistant.briefing_on_start`) |
| "Friday, add milk and eggs to my shopping list" / "what's on my shopping list?" | named lists (shopping, packing, groceries...) |
| "Friday, show my reminders" / "cancel my reminder to stretch" | lists and cancels reminders |
| "Friday, what's my next meeting?" / "move my dentist appointment to Friday 4pm" | next appointment; reschedules after your yes, still refusing clashes |
| "Friday, call Mom" | dials a number from `contacts:` in friday.yaml through Phone Link, after your yes |
| "Friday, close Spotify" / "set the volume to 40" / "shut down the computer" | apps, volume and power (shutdown and restart ask first; "cancel shutdown" stops it) |
| "Friday, what's 15% of 2400?" / "convert 5 km to miles" / "100 dollars in rupees" | instant answers without an AI model (currency from the free open.er-api.com rates) |
| "Friday, how many days until Christmas?" / "flip a coin" / "focus for 25 minutes" | dates, coin and dice, and focus sessions with break reminders |
| "Friday, Mom's birthday is on 5 March" / "remind me every month on the 1st to pay rent" | yearly birthday and anniversary reminders (the evening before and on the day), monthly repeats |
| "Friday, I spent 450 on groceries" / "how much did I spend on food this month?" | a private expense diary with automatic categories (`assistant.currency`) |
| (laptop battery drops to 20%) "Battery is at 20%. Please plug in your charger." | spoken low-battery and fully-charged alerts while `friday start` runs (`assistant.battery_alerts`) |
| "Friday, what did I get done today?" / "how was my week?" | evening recap: finished tasks, appointments, spending, what's still open and tomorrow's first event |
| (a reminder goes off) "Friday, snooze" / "remind me again in an hour" | brings the last reminder back later |
| "Friday, repeat that" / "take a screenshot" / "read my clipboard" / "empty the recycle bin" | repeats its last answer, saves a screenshot in Pictures\Screenshots, reads what you copied, empties the bin after your yes |
| "Friday, brightness to 40" / "turn on dark mode" / "show desktop" / "start a stopwatch" | more PC controls (brightness works on laptop screens) |
| "Friday, log my workout" / "I meditated" / "what's my workout streak?" | habit streaks, kept on your PC |
| "Friday, read me the article on bbc.com" | opens the page in Friday's browser and reads you a short summary |
| "Friday, what's on my screen?" / "explain this error" / "summarize this page" | a local vision model looks at a screenshot (`ollama pull qwen2.5vl:3b`; nothing leaves your PC) |
| "Friday, book two train tickets from Delhi to Mumbai on Friday" | searches IRCTC in a browser window, fills your details, stops at payment so you pay yourself |
| "Friday, book 2 tickets for Dune tonight" / "a flight from Bangalore to Goa next Monday" | same for movies, events, flights and buses (sites set in `web.tickets`) |
| "Friday, open Spotify" / "open my downloads" / "lock my computer" / "volume up" | controls your PC |
| "Friday, in my website project, fix the header" | runs a coding agent inside that project folder |
| (phone rings) "Call from Mom" → "Friday, take a message" | answers through Phone Link with a local AI receptionist and tells you the message |
| "Friday, fix the failing tests in my project" | hands it to a coding agent (Claude Code, Codex, OpenClaw) |
| "Hello Friday, what are the updates of today?" | reads your Gmail (read-only), says what's new and which follow-ups you owe, then what's left today (`friday gmail connect` once) |
| "Friday, आज मौसम कैसा है?" / Hinglish | understands Hindi and Hinglish (`voice.language: auto`) and answers in Hindi with a female Hindi voice |
| "Friday, what's the latest on ISRO?" | the brain searches the web for fresh facts and remembers what it found |
| "Friday, my sister is Riya" / "that's wrong, it's 4 pm" | a shared memory of facts, preferences, web findings and corrections (`friday brain memories`) |

**Two models, one memory.** English goes to Qwen3 4B; Hindi goes to Gemma 3 4B, and hard Hindi
questions are translated to English, solved by Qwen and translated back. Both read the same local
context (recent conversation, what Friday knows about you, earlier web findings, today's agenda) from
`data/context.db`, searched by meaning with `nomic-embed-text`. `friday brain ask|memories|forget|status`.

**The orb.** `friday start` shows a glowing orb (`ui.orb`) that ripples with Friday's voice, follows
yours while listening and spins while thinking. `friday orb --demo` previews it.

**Voices.** Free local Piper voices: `en_US-amy-medium` and `hi_IN-priyamvada-medium` (`voice.piper`).

Payments always stay with you: Friday's browser refuses to type card, UPI, bank, PIN or OTP
details, and every "book", "confirm" or form submission waits for your yes. Put your traveller
details under `profile:` in friday.yaml and sign in once per site with `friday web login irctc.co.in`.

Phone calls (free, no Twilio): pair your phone with Phone Link, route its audio through two free
virtual cables, set `calls.mode` to `announce` or `receptionist`. `friday calls setup` shows the
steps, `friday calls practice` lets you play the caller, `friday calls messages` lists what was taken.

Right after Friday answers you can carry on for a few seconds without saying "Friday" again
("...and add eggs too"); set `voice.follow_up_seconds` (0 turns it off).

Other ways to run it: `friday start` (in a terminal, so you see what it hears),
`friday setup` (the same checks and setup without the PowerShell script),
`friday autostart install | uninstall | status`. Its log is `data/logs/friday.log` in Friday's home folder
(`friday config` shows where that is). Without a microphone, `friday start` still delivers reminders and runs
automations.

Under the hood, Friday is also a **terminal orchestrator** for AI coding agents. One CLI
routes any task to the best available agent — Claude Code, Codex CLI, or OpenClaw —
using LLM-powered intelligent routing. Every execution is stored in short-term memory,
long-term ChromaDB semantic memory, and structured JSON task logs, enabling the system
to learn and improve over time.

Friday runs entirely on your machine. The default Ollama models are lightweight and free:

| Role | Default Model | Purpose |
|------|--------------|---------|
| 🧠 Brain | `qwen3:4b` | Planning, routing, and orchestration decisions |
| ⚡ Fast | `qwen2.5-coder:3b` | Quick coding-oriented evaluations |

> **No API keys required.** Friday works out of the box with Ollama.
> Optional cloud fallback via OpenRouter is available for when you need larger models.

---

## Table of Contents

- [Personal Assistant](#personal-assistant)
- [Browser and Research](#browser-and-research)
- [Voice](#voice)
- [Architecture](#architecture)
- [Features](#features)
- [Quick Start](#quick-start)
- [Installation](#installation)
- [Ollama Setup](#ollama-setup)
- [Agent CLIs](#agent-clis)
- [CLI Reference](#cli-reference)
- [Configuration](#configuration)
- [Project Layout](#project-layout)
- [How It Works](#how-it-works)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)

---

## Personal Assistant

Everything is stored in a local SQLite database (`<runtime home>/data/assistant.db`); nothing
leaves your machine unless an automation asks an AI agent to do something.

### Talk to it: `friday ask`

`friday ask "<anything>"` understands requests with built-in rules first (offline and
predictable), then the local Ollama model for unusual phrasing. Requests that aren't
assistant actions are run as agent tasks, like `friday run`. Use `--dry-run` to see how a
request was understood without doing it, and `--no-llm` to use rules only.

| Say | Friday does |
|-----|-------------|
| `book dentist friday 3pm for 45 minutes at Smile Clinic` | books it, checks for clashes, sets a reminder 15 min before |
| `schedule a meeting with Rahul next monday at 11am` | books "Meeting with Rahul" |
| `remind me to call mom tomorrow at 6pm` | one-off reminder |
| `remind me to drink water every 2 hours` | repeating reminder |
| `todo: finish the report by friday` | adds a todo with a due date |
| `what's on my agenda tomorrow` | shows the day's briefing |
| `every weekday at 8am brief me` | daily briefing automation |
| `every day at 9pm remind me to journal` | recurring notification |
| `every monday at 10am summarize my github notifications` | recurring AI agent task |
| `research electric scooters under 1 lakh` | cited research report ([details](#browser-and-research)) |
| `search the web for python 3.14 release date` | lists search results |
| `open example.com` / `take a screenshot of example.com` | reads the page / saves a screenshot |
| `go to amazon.in and find the price of a kindle` | browser agent does it |
| `run my check-bill routine` | replays a saved web routine |
| `every weekday at 8am research AI news` | daily research report automation |

Times understood: `in 20 minutes`, `in 2 hours`, `tomorrow 3pm`, `tonight`, `friday 10am`,
`next monday at 9`, `14 oct 3pm`, `2026-10-14 14:00`, `noon`. A bare `at 2` … `at 7` means
afternoon. Dates without a time default to 09:00.

### Direct commands

```bash
friday schedule "Dentist" --at "friday 3pm" --for 45m --where "Smile Clinic" [--remind 30] [--force]
friday agenda [tomorrow|friday|2026-10-14]     # appointments, reminders, todos, next free hour
friday free 2h [--after "monday 9am"]           # next free slot in working hours
friday cancel <appointment-#>

friday todo add "Buy milk" [--due friday] [--high|--low]
friday todo list [--all] | friday todo done <#> | friday todo rm <#>

friday remind add "Stretch" --at "in 30 minutes" [--repeat "every 2 hours"]
friday remind list | friday remind rm <#>

friday automate add "every weekday at 8am" --brief
friday automate add "every day at 9pm" --notify "Journal for 5 minutes"
friday automate add "every monday at 10am" --task "summarize my open GitHub PRs"
friday automate list | pause <#> | resume <#> | run <#> | rm <#>

friday calendar connect --credentials client_secret.json   # Google Calendar sync (see below)
friday calendar export friday.ics               # .ics for any calendar app
```

### The background daemon

Reminders and automations need Friday running in the background:

```bash
friday daemon run          # foreground; Ctrl+C to stop
friday daemon install      # Windows: start automatically at log-on (Task Scheduler)
friday daemon uninstall
```

On macOS/Linux, `friday daemon install` prints a launchd/systemd unit to add. Each
reminder is delivered exactly once as a desktop notification (Windows toast, macOS
Notification Center, Linux `notify-send`) and logged to `data/notifications.log`. If the
computer was off, overdue reminders are delivered on the next start with the time they were
due, and each missed automation runs once (not once per missed occurrence). Daily briefings
are also saved to `data/briefings/`.

Agent-task automations run through Hermes exactly like `friday run`, with the agent's normal
permissions (see [Agent CLIs](#agent-clis)), so they cannot edit files unless you allowed that.

### Assistant settings (`friday.yaml`)

```yaml
assistant:
  db_path: ./data/assistant.db
  default_duration_minutes: 30
  remind_before_minutes: 15
  workday_start: "09:00"
  workday_end: "18:00"
  google_calendar:
    enabled: true
    calendar_id: primary
```

### Google Calendar

Friday keeps its own calendar (so it works offline) and mirrors it to Google Calendar:
appointments you book go into Google, cancelling removes them, and your existing Google
events count as busy time for clash checks, `friday free` and the agenda. If Google is
unreachable, bookings are saved locally and the daemon syncs them when it's back.

One-time setup (about 5 minutes):

1. Install the Google extra: `pip install -e ".[google]"`.
2. In [Google Cloud Console](https://console.cloud.google.com/) create a project, then
   **APIs & Services → Library → Google Calendar API → Enable**.
3. **APIs & Services → OAuth consent screen**: choose *External*, fill in the app name and
   your email, and add yourself under *Test users*.
4. **Credentials → Create credentials → OAuth client ID → Application type: Desktop app**,
   then **Download JSON**.
5. Run `friday calendar connect --credentials path/to/client_secret.json` and approve in
   the browser that opens.

```bash
friday calendar status       # connected? how many events this week
friday calendar sync         # push any appointments that haven't reached Google yet
friday calendar disconnect   # forget the sign-in on this computer
```

Friday asks only for the `calendar.events` permission (read and write events; it cannot
change calendar settings or sharing). The client file and token are stored in
`<runtime home>/data/google/`, readable only by you. While the consent screen is in
*Testing* mode Google expires the sign-in after 7 days; set the publishing status to
*In production* (no verification is needed for your own use) to stay signed in.
To use a calendar other than your main one, set `assistant.google_calendar.calendar_id`.

---

## Browser and Research

Friday drives a real Chromium browser through [Playwright](https://playwright.dev/python/), so
it can read JavaScript-heavy sites, stay signed in to your accounts, and click and type like
you would.

### Setup (once)

```bash
pip install -e ".[browser]"      # or: pip install "friday-hub[browser]"
friday web setup                 # downloads Playwright's Chromium
friday web status                # checks a browser can start
```

On Windows, if the Chromium download is blocked, Friday falls back to the Microsoft Edge that
is already installed (or set `web.browser_channel: msedge`).

### Research: `friday research`

```bash
friday research "best budget 4K monitors 2026"
friday research "visa rules for Indians visiting Japan" --sources 8 --out japan.md
friday ask "compare iphone 17 and pixel 10"
friday automate add "every weekday at 8am" --research "AI news today"   # fresh report every morning
```

Friday searches the web (DuckDuckGo by default, no key needed), reads the best sources
(plain HTTP first, the real browser for sites that need JavaScript or block bots), keeps the
passages that match your question, and has the AI model write an answer that cites every
claim as `[1]`, `[2]`... with the source list at the end. Reports are saved as Markdown in
`data/research/`. With no AI model reachable (or `--no-llm`), the report quotes the most
relevant passages from each source instead, still cited.

### Browse and do things: `friday web`

```bash
friday web open example.com [--links] [--full] [--screenshot page.png] [--show]
friday web shot news.ycombinator.com hn.png [--viewport]
friday web search "python 3.14 release date"
friday web do "find the opening hours of Pune central library"          # AI-driven browsing
friday web do "find the price of a kindle paperwhite" --url amazon.in --save kindle-price
friday web login mail.google.com     # sign in once in a visible window; Friday reuses it
```

`friday web do` gives the AI model the page text and a numbered list of buttons, links and
fields; it decides each step (open, click, type, press, select, scroll) until it has the
answer. Add `--show` to watch it, and `--save <name>` to keep the steps as a routine that
replays later without the AI model. It works best with a capable model (set
`OPENROUTER_API_KEY` or use a larger Ollama model as the brain).

### Saved web routines

A routine is a list of browser steps in `data/routines/<name>.yaml`:

```yaml
description: Check my electricity bill
steps:
  - goto: https://example-power.com/login
  - fill: {target: Email, value: "${env:POWER_EMAIL}"}
  - fill: {target: Password, value: "${env:POWER_PASSWORD}"}
  - click: Sign in
  - wait: Amount due
  - extract: {target: "css=.amount-due", as: amount}
  - screenshot: bill.png
```

```bash
friday web routine new check-bill    # template to edit
friday web routine run check-bill [--show]
friday web routine list | show <name> | rm <name>
friday automate add "every monday at 9am" --routine check-bill
friday ask "run my check-bill routine"
```

Targets are what you see on the page (button text, a field's label or placeholder) or a
selector like `css=.price`. Passwords and other secrets are written as `${env:NAME}` and read
from your environment or `.env`, never stored in the routine. Steps are: `goto`, `click`,
`fill`, `press`, `select`, `wait`, `read`, `extract`, `screenshot`, `scroll`, `back`.

### Safety: Friday asks before it commits

Reading is free; committing is not. Before Friday clicks something like **Buy**, **Place
order**, **Pay**, **Send**, **Post**, **Submit**, **Confirm**, **Delete** or **Subscribe**,
submits a non-search form, or types into a card/bank field, it stops and asks
`Friday wants to click "Place order" on https://... Go ahead?`. In the background daemon
(where nobody can answer) the routine stops there and the notification says it needs your OK.
`--yes` skips the question for that one run.

### Web settings (`friday.yaml`)

```yaml
web:
  headless: true                  # false = always show the browser window
  browser_channel: ""             # "msedge" / "chrome" to use an installed browser
  timeout_seconds: 30
  profile_dir: ./data/browser-profile
  search_provider: duckduckgo     # duckduckgo | brave (BRAVE_API_KEY) | searxng
  searxng_url: ""
  research:
    max_sources: 6
    output_dir: ./data/research
```

---

## Voice

Talk to Friday and it talks back. Speech is handled on your own computer: no paid APIs, and
nothing you say is sent anywhere. Speech recognition is [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
(OpenAI's Whisper model, run locally); replies use pyttsx3 or the voice built into Windows, macOS
or Linux. Everything you say goes through the same understanding as `friday ask`, so anything
you can type there you can say.

### Setup (once)

```bash
pip install -e ".[voice]"        # or: pip install "friday-hub[voice]"
friday voice setup               # downloads the speech model (~150 MB, once), tests mic and voice
friday voice status              # shows the engines, model and microphones Friday will use
```

After the one download, voice works offline.

### Talking to Friday

```bash
friday voice                     # push-to-talk: press Enter, speak, pause; Friday answers out loud
friday voice --wake              # hands-free: say "Friday, ..." any time
friday voice --type              # type instead of speaking; replies are still spoken
friday voice --quiet             # don't speak replies, only print them
friday voice say "Hello"         # check that speech output works
```

Things to say:

- "Remind me to call Mom at 6 p.m."
- "Book the dentist tomorrow at 3 p.m. for 45 minutes"
- "What's on tomorrow?" / "Am I free this afternoon?"
- "Add a todo: renew passport by Friday" / "Show my todos"
- "Research the best budget 4K monitors" (Friday says "On it" and reads the summary when done)
- "Goodbye" / "That's all" ends the conversation; "Never mind" cancels.

In `--wake` mode, Friday ignores everything that doesn't start with its name, so "move my
meeting to Friday" won't set it off. Say just "Friday" and it answers "Yes?" and listens. It
stops listening while it talks, so it doesn't hear itself. Long answers (research reports,
coding agent results) are summed up in a sentence or two, with the rest on screen.

Friday still asks before buying, sending, posting, deleting or cancelling anything. In
hands-free mode (`--wake` and `friday start`) it asks out loud and waits for "yes" or "no";
anything unclear counts as no.

### Voice settings (`friday.yaml`)

```yaml
voice:
  stt_model: base.en              # tiny.en (fastest) | base.en | small.en (most accurate on CPU)
  language: en
  stt_device: cpu                 # "cuda" with an NVIDIA GPU
  mic_device: ""                  # number or name from `friday voice status`; "" = default
  energy_threshold: 0             # 0 = measure the room's noise at start
  silence_seconds: 0.9            # pause that ends a request
  wake_word: friday
  tts_engine: auto                # auto | pyttsx3 | system | none
  tts_voice: ""                   # part of a voice name, e.g. "Zira" or "David" on Windows
  tts_rate: 185                   # words per minute
  speak_notifications: false      # true = the daemon also reads reminders aloud (`friday start` always does)
```

If Friday cuts you off, raise `silence_seconds`. If it doesn't notice you speaking (or
starts on background noise), set `energy_threshold` by hand, e.g. `0.02` (quieter) to `0.06`.

---

## Architecture

Friday Hub follows a layered architecture with **Hermes** as the central brain.
Every task flows through the same pipeline regardless of which agent handles it:

```mermaid
flowchart TB
    subgraph USER["🖥️ User"]
        CLI["friday CLI"]
    end

    subgraph BRAIN["🧠 Hermes Brain"]
        direction TB
        INPUT["1. Receive Input"]
        MEMORY_CHECK["2. Check Memory"]
        PLAN["3. Plan Task"]
        ROUTE["4. Route to Agent"]
        EXECUTE["5. Execute"]
        LEARN["6. Learn & Store"]
    end

    subgraph ROUTING["🔀 AI Router"]
        LLM_ROUTE["LLM-Based Selection"]
        FALLBACK["Fallback Chain"]
    end

    subgraph AGENTS["🤖 Agent Adapters"]
        CLAUDE["Claude Code"]
        CODEX["Codex CLI"]
        CLAW["OpenClaw"]
    end

    subgraph MEMORY["💾 Memory System"]
        STM["Short-Term Memory<br/><small>In-process TTL store</small>"]
        LTM["Long-Term Memory<br/><small>ChromaDB vectors</small>"]
        LOGS["Task Logs<br/><small>Structured JSON</small>"]
    end

    subgraph MODELS["🔮 Model Layer"]
        OLLAMA["Ollama<br/><small>Local / Primary</small>"]
        OPENROUTER["OpenRouter<br/><small>Cloud / Fallback</small>"]
    end

    subgraph HEALTH["🏥 Health System"]
        MONITOR["Health Monitor"]
        GUARD["Version Guard"]
    end

    CLI --> INPUT
    INPUT --> MEMORY_CHECK
    MEMORY_CHECK --> PLAN
    PLAN --> ROUTE
    ROUTE --> LLM_ROUTE
    LLM_ROUTE --> FALLBACK
    FALLBACK --> EXECUTE

    EXECUTE --> CLAUDE
    EXECUTE --> CODEX
    EXECUTE --> CLAW

    MEMORY_CHECK -.-> STM
    MEMORY_CHECK -.-> LTM
    LEARN -.-> STM
    LEARN -.-> LTM
    LEARN -.-> LOGS

    LLM_ROUTE -.-> OLLAMA
    LLM_ROUTE -.-> OPENROUTER

    MONITOR -.-> AGENTS
    GUARD -.-> AGENTS

    EXECUTE --> LEARN

    style BRAIN fill:#1a1a2e,stroke:#6c63ff,color:#fff
    style ROUTING fill:#16213e,stroke:#0f3460,color:#fff
    style AGENTS fill:#0f3460,stroke:#533483,color:#fff
    style MEMORY fill:#1a1a2e,stroke:#e94560,color:#fff
    style MODELS fill:#16213e,stroke:#6c63ff,color:#fff
    style HEALTH fill:#1a1a2e,stroke:#0f3460,color:#fff
```

### Data Flow

```mermaid
sequenceDiagram
    participant U as User
    participant C as CLI
    participant H as Hermes Brain
    participant M as Memory
    participant R as AI Router
    participant A as Agent Adapter
    participant L as Learning

    U->>C: friday run "refactor auth module"
    C->>H: think(prompt)
    H->>M: Check short-term context
    H->>M: Search long-term memory
    M-->>H: Similar past tasks
    H->>R: route(task, available_agents, context)
    R-->>H: { agent: "claude-code", confidence: 0.85 }
    H->>A: execute(prompt)
    A-->>H: ExecResult { success, output, duration }
    H->>M: Store in short-term + long-term
    H->>L: Auto-evaluate result quality
    H-->>C: Final result
    C-->>U: Formatted output
```

---

## Features

### 🧠 Hermes Brain
The central orchestrator. Every task flows through Hermes, which manages the full lifecycle:
receive input → check memory → plan → route → execute → learn → return. Hermes ensures
consistent behavior regardless of which agent handles the work.

### 🔀 AI-Powered Router
Instead of hardcoded keyword matching, Friday uses an LLM to intelligently select the best
agent for each task. The router considers agent capabilities, past performance from memory,
and task characteristics to make informed routing decisions with confidence scores.

### 🤖 Agent Adapters
A unified interface wraps each supported CLI tool. Adding a new agent is as simple as
creating a thin adapter class — the base class handles detection, health checks, execution,
timeouts, and error handling automatically.

| Agent | Best For | Capabilities |
|-------|----------|-------------|
| **Claude Code** | Deep understanding, architecture, multi-file edits | `code-refactoring`, `debugging`, `architecture` |
| **Codex CLI** | Fast coding, test generation, routine tasks | `fast-coding`, `test-generation`, `sandboxed-execution` |
| **OpenClaw** | Automation, multi-platform, web tasks | `automation`, `messaging`, `web-automation` |

### 💾 Dual Memory System
- **Short-Term Memory**: In-process key-value store with TTL-based expiry. Holds the current
  conversation, active task state, and recent results. No external dependencies.
- **Long-Term Memory**: ChromaDB vector database for persistent semantic search. Find similar
  past tasks, learn from previous executions, and improve routing over time.

### 📋 Structured Task Logs
Every execution produces a detailed JSON log with task ID, timestamp, routing decision,
agent used, output, duration, and feedback. Useful for debugging, auditing, and analytics.

### 🏥 Health Monitor & Version Guard
- **Health Monitor**: Detects installed agents, checks health, and reports status.
- **Version Guard**: Tracks agent CLI versions in a lock file. When a version changes,
  runs a smoke test — if it passes, the new version is accepted; if it fails, tasks
  automatically fall back to another agent.

### 📊 Self-Improving Feedback Loop
After each task, the learning module auto-evaluates result quality and stores feedback.
Future routing decisions use this history to improve agent selection. Users can also
provide manual thumbs-up/thumbs-down feedback.

### 🔍 Project Context Awareness
The context module scans the working directory to detect project type, git status, file
structure, and frameworks. This context enriches the prompts sent to agents, producing
more relevant results.

---

## Quick Start

```bash
# 1. Install Friday Hub
pip install git+https://github.com/<your-username>/friday-hub.git

# 2. Start Ollama and pull models
ollama serve
ollama pull qwen3:4b
ollama pull qwen2.5-coder:3b

# 3. Install at least one agent CLI
npm i -g @anthropic-ai/claude-code

# 4. Run your first task
friday run "explain how the auth middleware works"
```

---

## Installation

### From GitHub

```bash
pip install git+https://github.com/<your-username>/friday-hub.git
```

### From Source (Development)

```bash
git clone https://github.com/<your-username>/friday-hub.git
cd friday-hub
python -m venv .venv
```

**Windows:**
```bash
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
```

**macOS / Linux:**
```bash
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

After installation, the `friday` command is available globally in your terminal.

---

## Ollama Setup

[Ollama](https://ollama.ai) provides free, local LLM inference. Install it, then:

```bash
# Start the Ollama server
ollama serve

# Pull the default models (~2-4 GB total)
ollama pull qwen3:4b          # Brain model — planning & routing
ollama pull qwen2.5-coder:3b  # Fast model — quick evaluations
```

### Cloud Fallback (Optional)

If Ollama is unavailable, Friday can fall back to [OpenRouter](https://openrouter.ai)
for cloud-based inference. Set your API key in `.env`:

```bash
OPENROUTER_API_KEY=sk-or-...your-key-here
```

Friday always tries Ollama first. Cloud is only used when local inference fails.

---

## Agent CLIs

Install at least one supported agent CLI. Friday auto-detects what's available on `PATH`:

```bash
# Claude Code (Anthropic) — recommended
npm i -g @anthropic-ai/claude-code

# Codex CLI (OpenAI)
npm i -g @openai/codex

# OpenClaw (needs its Gateway running; see `openclaw onboard`)
npm i -g openclaw@latest
```

How Friday calls each agent (non-interactively, without a shell):

| Agent | Command | Prompt delivery |
|-------|---------|-----------------|
| Claude Code | `claude -p` | stdin |
| Codex CLI | `codex exec -` | stdin (Codex requires a git repository by default) |
| OpenClaw | `openclaw agent --agent main --message-file <tmp>` | temp file |

> **Permissions:** in `-p` mode Claude Code only uses tools you have pre-approved, so by
> default it answers and plans but does not edit files. To let it edit, add
> `"--permission-mode", "acceptEdits"` to `execute_args` in `friday.yaml`. Codex `exec`
> runs in its own sandbox. Friday never grants agents extra permissions on its own.

Check what Friday can see:

```bash
friday status
```

---

## CLI Reference

### `friday run`

Execute a task through Hermes. The AI router selects the best agent automatically.

```bash
# Auto-route to best agent
friday run "refactor the database connection pool"

# Force a specific agent
friday run "generate unit tests for auth.py" --agent codex

# Multi-word tasks (quotes recommended)
friday run "find and fix the memory leak in the worker threads"
```

### `friday status`

Show health status for model providers and all configured agents.

```bash
friday status
```

Displays a table with provider availability (Ollama/OpenRouter), agent installation
status, versions, and health check results.

### `friday doctor`

Run full diagnostics including version guard checks.

```bash
friday doctor
```

Like `status`, but also checks for version changes and runs compatibility smoke tests.

### `friday history`

Show recent task execution history from JSON logs.

```bash
# Last 10 tasks (default)
friday history

# Last 20 tasks
friday history --count 20
```

### `friday memory`

Search long-term semantic memory for past tasks and results.

```bash
friday memory "database optimization"
friday memory "authentication bug fix"
```

Returns the most relevant past executions ranked by semantic similarity.

### `friday feedback`

Rate a past task. The rating is stored in the task log and in long-term memory, and the
router sees it next to similar tasks when choosing an agent.

```bash
friday feedback task_1791615459_855582 --good
friday feedback task_1791615459_855582 --bad --comment "edited the wrong file"
```

### Global options

`friday --verbose <command>` logs diagnostic details (routing errors, memory failures) to stderr.

Commands exit with `0` on success, `1` when a task or check fails, and `2` on usage errors.

### `friday config`

Display the current resolved configuration.

```bash
friday config
```

Shows the active config file path, runtime home directory, model settings, and
enabled agents with their priorities.

### Direct Source Execution

If you're running from the source checkout without installing:

```bash
python run.py status
python run.py run "your task here"
python run.py doctor
```

---

## Configuration

### Config Resolution Order

Friday loads configuration from the first file found:

| Priority | Source | When |
|----------|--------|------|
| 1 | `FRIDAY_CONFIG` env var | Explicit override |
| 2 | `./friday.yaml` | Current working directory |
| 3 | `friday.yaml` beside source | Source checkout |
| 4 | Packaged default | Installed via pip |

### Environment Variables

Loaded from `.env` files (or `FRIDAY_ENV_FILE`), never overriding real env vars:

```bash
# ─── Model Providers ──────────────────────────
OLLAMA_HOST=http://localhost:11434
OLLAMA_BRAIN_MODEL=qwen3:4b
OLLAMA_FAST_MODEL=qwen2.5-coder:3b

# ─── Cloud Fallback (optional) ────────────────
OPENROUTER_API_KEY=
OPENROUTER_BRAIN_MODEL=qwen/qwen-2.5-72b-instruct
OPENROUTER_FAST_MODEL=qwen/qwen-2.5-coder-32b-instruct

# ─── Agent CLI Overrides ──────────────────────
CLAUDE_CODE_CMD=claude
CODEX_CMD=codex
OPENCLAW_CMD=openclaw

# ─── Advanced ─────────────────────────────────
FRIDAY_HOME=           # Override runtime data directory
FRIDAY_CONFIG=         # Override config file path
FRIDAY_ENV_FILE=       # Override .env file path
```

### YAML Config Structure

The `friday.yaml` file controls all behavior. Environment variables are resolved
using `${VAR:-default}` syntax:

```yaml
models:
  primary_provider: ollama       # Try this first
  fallback_provider: openrouter  # Use if primary fails

  brain:                         # Planning & routing model
    ollama: qwen3:4b
    openrouter: qwen/qwen-2.5-72b-instruct
    temperature: 0.3
    max_tokens: 4096

  fast:                          # Quick evaluation model
    ollama: qwen2.5-coder:3b
    openrouter: qwen/qwen-2.5-coder-32b-instruct
    temperature: 0.2
    max_tokens: 2048

agents:
  claude-code:
    enabled: true
    priority: 1                  # Lower = preferred
    capabilities: [code-refactoring, debugging, architecture]

router:
  default_agent: claude-code     # Fallback when routing fails
  fallbacks:                     # Agent fallback chains
    claude-code: [codex, openclaw]
    codex: [claude-code, openclaw]

memory:
  short_term:
    max_entries: 50
    ttl_seconds: 3600            # 1 hour
  long_term:
    db_path: ./data/memory       # ChromaDB storage
    collection_name: friday_memory
  logs:
    directory: ./data/logs
    max_files: 200

health:
  smoke_test_timeout: 15
  version_lock_path: ./data/versions.lock.json

learning:
  enabled: true
  auto_evaluate: true
```

### Runtime Data Location

| Scenario | Data Directory |
|----------|---------------|
| `FRIDAY_HOME` is set | `$FRIDAY_HOME` |
| Using local `friday.yaml` | Same directory as config |
| Using packaged default | `~/.friday` |

---

## Project Layout

```
friday-hub/
├── run.py                    # Source entry point
├── pyproject.toml            # Package config & dependencies
├── friday.yaml               # Master configuration
├── .env.example              # Environment template
├── requirements.txt          # Pinned dependencies
│
├── friday/                   # Main package
│   ├── __init__.py           # Version & public exports
│   ├── cli.py                # Typer CLI commands
│   ├── config.py             # YAML/env config loader
│   ├── display.py            # Rich terminal output helpers
│   │
│   ├── brain/                # 🧠 Central orchestrator
│   │   ├── hermes.py         # Hermes — the main brain
│   │   └── planner.py        # LLM task decomposition
│   │
│   ├── router/               # 🔀 Intelligent routing
│   │   └── ai_router.py      # LLM-based agent selection
│   │
│   ├── adapters/             # 🤖 Agent CLI wrappers
│   │   ├── base.py           # BaseAdapter + ExecResult
│   │   ├── claude_code.py    # Claude Code adapter
│   │   ├── codex.py          # Codex CLI adapter
│   │   └── openclaw.py       # OpenClaw adapter
│   │
│   ├── memory/               # 💾 Memory subsystems
│   │   ├── short_term.py     # TTL key-value store
│   │   ├── long_term.py      # ChromaDB vector memory
│   │   └── logger.py         # Structured JSON task logs
│   │
│   ├── models/               # 🔮 LLM provider layer
│   │   ├── router.py         # Dynamic model switching
│   │   ├── parsing.py        # Robust JSON extraction from LLM replies
│   │   ├── ollama_client.py  # Ollama REST client
│   │   └── openrouter_client.py  # OpenRouter API client
│   │
│   ├── health/               # 🏥 Monitoring & resilience
│   │   ├── monitor.py        # Agent health checker
│   │   └── version_guard.py  # Version change detector
│   │
│   ├── learning/             # 📊 Self-improvement
│   │   └── feedback.py       # Auto + manual feedback
│   │
│   ├── assistant/            # 🗓️ Personal assistant
│   │   ├── store.py          # SQLite: todos, appointments, reminders, automations
│   │   ├── timeparse.py      # Natural-language dates/times
│   │   ├── recurrence.py     # "every weekday at 8am"
│   │   ├── service.py        # Scheduling, conflicts, free slots, briefing, .ics
│   │   ├── intent.py         # `friday ask` request understanding
│   │   ├── daemon.py         # Background reminders + automations
│   │   ├── notify.py         # Desktop notifications
│   │   ├── google_calendar.py # Google Calendar OAuth + sync
│   │   └── cli.py            # Assistant commands
│   │
│   ├── web/                  # 🌐 Browser + research
│   │   ├── browser.py        # Playwright browser: open, read, click, fill, screenshot
│   │   ├── safety.py         # Ask before buy/send/post/submit/delete
│   │   ├── search.py         # DuckDuckGo / Brave / SearXNG search
│   │   ├── research.py       # Search → read → cited Markdown report
│   │   ├── routines.py       # Saved, replayable web routines (YAML)
│   │   ├── agent.py          # LLM-driven browsing for `friday web do`
│   │   ├── extract.py        # Readable text from HTML
│   │   └── cli.py            # `friday research`, `friday web ...`
│   │
│   ├── voice/                # 🎙️ Voice
│   │   ├── listen.py         # Microphone, speech detection, faster-whisper
│   │   ├── speech.py         # Text-to-speech (pyttsx3 / OS voice), spoken summaries
│   │   ├── session.py        # Conversations, wake word, routing through `ask`
│   │   └── cli.py            # `friday voice ...`
│   │
│   ├── context/              # 🔍 Project awareness
│   │   └── context_manager.py # Working directory analysis
│   │
│   └── defaults/             # 📦 Packaged defaults
│       └── friday.yaml       # Fallback configuration
│
├── tests/                    # 🧪 Test suite
│   ├── test_config.py        # Config loading tests
│   ├── test_short_term.py    # Short-term memory tests
│   ├── test_feedback.py      # Feedback scoring tests
│   ├── test_adapters.py      # Adapter behavior tests
│   └── test_context.py       # Context manager tests
│
├── data/                     # Runtime data (gitignored)
│   ├── memory/               # ChromaDB files
│   └── logs/                 # Task JSON logs
│
└── context/                  # Project context cache
```

---

## How It Works

### Module Deep Dive

#### `friday/brain/hermes.py` — The Hermes Brain

Hermes is the central decision-maker. The `think()` method implements the full
task pipeline:

```
Input → Short-term memory store → Long-term memory search → Plan (if complex)
      → Route via AI router → Execute with fallback → Store results → Learn
      → Return to user
```

Key behaviors:
- **Memory-aware**: Searches past executions for context before routing
- **Fault-tolerant**: If the primary agent fails, tries each agent in its configured
  fallback chain once (not when `--agent` forces a specific agent)
- **Self-documenting**: Every step is logged with full metadata

#### `friday/router/ai_router.py` — AI Router

Uses an LLM prompt to analyze the task and select the best agent. The prompt includes:
- Available agents and their capabilities
- The user's task description
- Context from past similar tasks (from long-term memory)

Returns a structured decision with agent ID, reason, and confidence score (0.0–1.0).

#### `friday/adapters/base.py` — BaseAdapter

The adapter pattern abstracts away CLI differences. `BaseAdapter` provides:
- **Detection**: `shutil.which()` + version parsing
- **Health checks**: Optional health commands per agent
- **Execution**: Async subprocess with timeout handling
- **Status tracking**: `AdapterStatus` dataclass with install/health/version info

Concrete adapters (`ClaudeCodeAdapter`, `CodexAdapter`, `OpenClawAdapter`) only
need to call `super().__init__()` — all logic lives in the base class.

#### `friday/models/router.py` — Model Router

The **only** module other code calls for LLM inference. Transparently handles:
1. Try primary provider (Ollama, local)
2. If unavailable, try fallback (OpenRouter, cloud)
3. If both fail, raise a clear error

Supports two roles: `"brain"` (planning) and `"fast"` (quick evaluations),
each with their own model and temperature settings.

#### `friday/memory/` — Memory System

Three layers work together:
- **`short_term.py`**: Python dict with TTL. Holds conversation history (last 20
  messages), current task, and last result. Prunes automatically.
- **`long_term.py`**: ChromaDB with lazy initialization. Stores task executions as
  searchable documents. Enables "find similar past tasks" via semantic search.
- **`logger.py`**: Writes one JSON file per task to `data/logs/`. Auto-prunes
  when exceeding `max_files`. Used by `friday history`.

#### `friday/health/version_guard.py` — Version Guard

Resilience against agent CLI updates:
1. Detects the current version of each agent CLI
2. Compares against the stored version in `versions.lock.json`
3. If changed → runs a smoke test
4. If smoke test passes → accepts the new version
5. If smoke test fails → marks as incompatible, tasks fall back to other agents

#### `friday/learning/feedback.py` — Feedback Loop

Two feedback paths:
- **Automatic**: After every task, heuristically scores the result (output length,
  success/failure) and stores it in long-term memory
- **Manual**: `friday feedback <task-id> --good/--bad` tags the task with the user's rating

The router's prompt lists similar past tasks with the agent used, whether it succeeded,
and any user rating.

Future routing queries this feedback history to inform agent selection.

---

## Troubleshooting

### "No LLM providers available"

```
Error: No LLM providers available. Start Ollama or set OPENROUTER_API_KEY.
```

**Fix**: Start Ollama (`ollama serve`) or add your OpenRouter API key to `.env`.

### "No agents are available"

```
No agents are available. Install at least one: claude, codex, or openclaw.
```

**Fix**: Install at least one agent CLI and ensure it's on your `PATH`:
```bash
npm i -g @anthropic-ai/claude-code
which claude  # or: where claude (Windows)
```

### "Command timed out"

Agent execution took longer than the agent's timeout (600 seconds by default).

**Fix**: Raise `timeout` (seconds) for that agent in `friday.yaml`. Friday kills the agent's
whole process tree when the timeout hits.

### An agent shows "Warning" or "incompatible" in `friday doctor`

The agent's smoke test (`health_args`, e.g. `codex exec --help`) failed. After a CLI update,
the version guard marks the agent incompatible and stops routing to it until the smoke test
passes again. Run the command shown by `friday doctor` yourself to see the error.

### ChromaDB import errors

```
ImportError: chromadb requires sqlite3 >= 3.35.0
```

**Fix**: Upgrade your Python installation or install `pysqlite3-binary`:
```bash
pip install pysqlite3-binary
```

### Ollama model not found

Routing falls back to the default agent and `friday --verbose run ...` shows:

```
ollama: Ollama error 404 for model 'qwen3:4b': model "qwen3:4b" not found, try pulling it first
```

**Fix**: Pull the model first:
```bash
ollama pull qwen3:4b
```

---

## Privacy

- Task prompts, outputs and logs stay in the runtime data directory on your machine.
- ChromaDB's anonymous telemetry is turned off.
- On first use ChromaDB downloads its default embedding model (~80 MB) once; after that
  semantic memory works offline.
- Prompts go to whichever agent CLI runs the task, and the routing/planning prompt goes to
  OpenRouter only when Ollama is unavailable and `OPENROUTER_API_KEY` is set.

---

## Development

### Prerequisites

- Python 3.10+
- Ollama (for LLM-based features)
- At least one agent CLI (for end-to-end testing)

### Setup

```bash
git clone https://github.com/<your-username>/friday-hub.git
cd friday-hub
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -e ".[dev]"
copy .env.example .env
```

### Running Tests

Tests are designed to run **offline** — no Ollama or agent CLIs required, and they use a
temporary `FRIDAY_HOME` so your real memory and logs are untouched:

```bash
pytest -q
ruff check friday tests
```

CI (`.github/workflows/ci.yml`) runs lint and tests on Linux and Windows (Python 3.10 and
3.13) and builds the wheel.

### Code Structure Conventions

- All LLM calls go through `friday.models.router` — never call Ollama/OpenRouter directly
- Adapters inherit from `BaseAdapter` — put shared logic in the base class
- Config is loaded once at import time via `friday.config`
- External dependencies (ChromaDB) are lazy-loaded to keep startup fast
- All async code uses `asyncio` — the CLI wraps with `asyncio.run()`

---

## Roadmap

- [ ] Multi-step task execution (planner → sequential agent calls)
- [ ] Interactive mode with conversation context
- [ ] Plugin system for custom agent adapters
- [ ] Web dashboard for task history visualization
- [ ] Prompt templates and task presets
- [ ] Cost tracking for cloud API usage
- [ ] Agent performance benchmarking
- [ ] Support for more agents (Aider, Continue, etc.)

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, code style, and pull
request guidelines.

## License

[MIT](LICENSE) — Use it, fork it, build on it.
