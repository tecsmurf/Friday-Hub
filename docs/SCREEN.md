# Screen control: Friday uses your apps

Friday can click, type, scroll and press keys in any Windows app, press buttons
by their name, point at things on your screen to show you how to do something,
and remember per-app notes. Everything runs locally with a free Ollama vision
model by default.

The ideas and the command language come from
[Freefall](https://github.com/walidboulanouar/freefall) (MIT). They were rebuilt
natively inside Friday, so they work with Friday's voice, safety checks and
models. See [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

## Setup (Windows)

```powershell
pip install -e ".[screen]"        # Pillow and comtypes (UI Automation)
ollama pull qwen2.5vl:7b          # recommended; qwen2.5vl:3b works but misses more clicks
friday screen status              # checks input, UI Automation and the model
```

To use the 7B model, set `screen.model: "ollama:qwen2.5vl:7b"` in `friday.yaml`,
or pass `--model ollama:qwen2.5vl:7b` to `friday screen do`. With no vision model
at all, Friday still plans from the window's list of buttons and fields using the
normal brain model.

## Stopping her

* **Press Esc twice** (within a second) at any time.
* **Touch the mouse or keyboard** while she is driving. Any click, key or scroll,
  or a mouse move of more than 40 px, stops the task. Turn this off with
  `screen.stop_when_you_touch: false`.
* Say **"Friday!"** in voice mode.
* `friday_stop` over MCP.

## What you can say

### Instant commands (no AI call, a few milliseconds)

| Say | Does |
|---|---|
| "scroll down", "scroll up 5", "scroll down a bit", "page down", "scroll to the top" | scrolls where the pointer is |
| "again", "a little more" | repeats the last scroll (within 15 seconds) |
| "next tab", "previous tab", "new tab", "close this tab", "reopen the closed tab" | tab shortcuts (closing asks first) |
| "zoom in", "zoom out", "reset zoom", "full screen" | zoom and F11 |
| "go back", "go forward", "reload", "find on the page" | browser navigation |
| "undo", "redo", "copy", "paste", "cut", "select all", "save this" | editing shortcuts |
| "switch window", "maximize the window", "minimize this window", "snap left" | window shortcuts |
| "press ctrl+s", "press enter", "hit escape" | any key or chord |
| "click", "double click", "right click" | at the mouse pointer |
| "type \"see you at 5\"" | types into the focused field |

### Tasks in an app (the screen agent)

* "In Notepad, type hello and save it"
* "Open Excel and make the first row bold"
* "Click the Save button", "turn on the Bluetooth toggle"
* "On my screen, reply thanks to the last message"
* "Take control and sort these files by date"

Friday looks at the screen, picks the next few steps, does them, and looks
again until the task is done (15 looks at most). A pink ring shows where she is
about to click. The screenshot overlay is hidden from her own screenshots.

### Guide mode (she points, never clicks)

* "Show me how to change the font size"
* "Where is the export button?"
* "Point to the settings icon"
* "How do I add a page number here?"

Friday answers out loud and draws arrows, boxes and numbered steps on a
see-through layer over your screen. Your clicks go straight through it.

### Per-app notes

* "In Excel, always put totals in bold"
* "App note for Outlook: my manager is Priya"

Notes are used only when Friday works in that app. Manage them with
`friday screen notes`, `friday screen notes add excel "..."` and
`friday screen notes remove excel 1`. They are stored in
`data/screen/app-notes.json`.

## Commands

| Command | What it does |
|---|---|
| `friday screen do "task"` | Runs a task. `--app Notepad` brings the app to the front (opening it if needed). `--dry-run` shows what she'd do and changes nothing. `--mode background` uses buttons by name only, so your pointer never moves. `--private` sends only that app's window to the model. |
| `friday screen guide "question"` | Guide mode. |
| `friday screen run "press ctrl+s"` | Runs command lines yourself (one per line, real screen pixels). |
| `friday screen look` | Shows the active app and its numbered buttons and fields. `--save shot.png` saves the screenshot. |
| `friday screen status` | Checks what works on this PC. |
| `friday screen notes` | Lists, adds and removes per-app notes. |
| `friday mcp` | Starts an MCP server so other agents can use the screen (see below). |

## Modes

| Mode | Behaviour |
|---|---|
| `drive` (default) | Real mouse and keyboard. |
| `background` | Only presses buttons and fills fields by name (UI Automation). Your pointer never moves, but she can't click things that have no name. |
| `dry-run` | One look, then a list of what she would do. Nothing changes. |
| `guide` | Draws on the screen and answers. Never clicks or types. |

## Safety

Every step passes a rule check before it runs:

* **Never:** typing into password fields, card, UPI, PIN or OTP fields, or typing
  dangerous shell commands (`rm -rf`, `format`, `del /s`, `Remove-Item -Recurse`,
  `diskpart`, piping a download into a shell, adding users, shutdown).
* **Asks first:** pressing Send, Pay, Buy, Delete, Submit, Post and similar
  buttons; pressing Enter in a messaging app or after typing a message; Alt+F4,
  Ctrl+W, Ctrl+Q, Shift+Delete and similar chords; deleting in File Explorer.
  In voice mode she asks out loud; say yes or no. If you say no, the task stops.
* Over MCP nothing that needs a yes is allowed. It is refused, and the calling
  agent is told why.
* Screenshots stay on your PC unless you set a cloud model (`openrouter:...`).
  `friday screen status` warns when they would leave the PC.

## Use the screen from Claude Code (MCP)

```bash
claude mcp add friday -- friday mcp
```

Tools: `friday_observe` (screenshot plus numbered elements), `friday_act`
(command lines such as `press #3` or `type "hello"`), `friday_run_task`,
`friday_guide`, `friday_stop` and `friday_command` (any normal Friday request).

## Settings (`friday.yaml`, `screen:` section)

| Key | Default | Meaning |
|---|---|---|
| `mode` | `drive` | `drive` / `background` / `dry-run` / `guide` |
| `model` | `""` | `""` uses `models.vision`. Also `ollama:<tag>`, `openrouter:<model>`, or `openai-compatible:<model>` with `base_url` (LM Studio, vLLM; key in `SCREEN_API_KEY`) |
| `max_turns` | `15` | most looks at the screen per task |
| `capture` | `monitor` | `monitor` or `window` (only the app's window is sent) |
| `max_width` | `1288` | screenshot width the model sees |
| `coordinates` | `pixels` | `pixels`, or `1000` for models that answer on a 0-1000 grid |
| `elements` | `true` | list buttons and fields so the model can say `press #3` |
| `overlay` | `true` | pink ring and Guide drawings |
| `stop_when_you_touch` | `true` | your mouse or keyboard stops her |

## The command language

The model (or you, with `friday screen run`) answers with one command per line:

```text
move X Y                click X Y [left|right|middle] [xN]     double X Y
drag X1 Y1 X2 Y2        scroll X Y DX DY                       scroll down [N]
type "text"             press KEY[+KEY]                         open "App, folder or site"
press #N                type #N "text"                          focus #N
say "short reply"       note "remember this"                    wait MS
inspect X Y W H         done "summary"
answer "text"           point X Y ["label"]     box X Y W H ["label"]     circle X Y R
arrow X1 Y1 X2 Y2       step K X Y ["label"]    label X Y "text"           clear
```

Small models often answer as `click(412, 230)`, JSON tool calls or numbered
lists. Friday converts those before checking them.

## Troubleshooting

* **"Windows only"**: clicking, typing and UI Automation need Windows.
* **Clicks land in the wrong place**: try `qwen2.5vl:7b`, `capture: window`, or
  `coordinates: 1000` if your model answers on a 0-1000 grid.
* **Nothing happens in an admin app**: Windows blocks input from a normal
  program into apps running as administrator. Run Friday as administrator too,
  or use the app without elevation.
* **She stops by herself**: you probably moved the mouse. Keep your hands off
  while she drives, or set `stop_when_you_touch: false`.
