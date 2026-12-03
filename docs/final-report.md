# Friday — audit, fixes and personal-assistant build

Repository: tecsmurf/Friday-Hub · Draft PR: https://github.com/tecsmurf/Friday-Hub/pull/1
Detailed defect table and evidence: `docs/ENGINEERING_LOG.md` in the PR.

## 1. Project understanding
Friday is a local-first Python CLI (Typer + Rich). Originally it routed coding tasks to
agent CLIs (Claude Code, Codex, OpenClaw) using a local Ollama model (OpenRouter fallback),
with ChromaDB memory, JSON task logs and a version guard. Per your new direction it is now
also a Jarvis-style personal assistant: appointments, reminders, todos, daily briefings and
recurring automations, with a background daemon on your PC.

## 2. Original problems (root causes)
- Codex never worked: `codex "<prompt>"` opens the TUI and fails without a terminal.
- OpenClaw never worked but looked successful: `openclaw run` doesn't exist and exits 0.
- Health checks always passed (errors swallowed; Claude's `--doctor` flag doesn't exist), so
  the version guard could never catch a broken update, and its verdict was ignored anyway.
- After all agents failed, the first agent ran a second time.
- Command injection via legacy `execute_pattern` configs (shell string, only `"` escaped).
- Windows: npm `.cmd` agents couldn't be launched; long prompts hit cmd.exe's 8 KB limit.
- Router could pick an uninstalled agent; `--agent X` silently switched agents.
- Agent output with `[...]` crashed/garbled the terminal; failures exited 0.
- `OLLAMA_HOST` in `.env` ignored; real provider errors hidden.
- Tests wrote into your real memory database; one test asserted the wrong value.

## 3. Implemented changes
- Core: rewritten agent execution (no shell, prompt via stdin/temp file, process-tree kill,
  per-agent timeout), working health checks and version guard, fixed fallback/routing,
  safe output, exit codes, `friday feedback`, `--verbose`, privacy (ChromaDB telemetry off).
- Assistant (`friday/assistant/`): `friday ask`, `schedule`, `agenda`, `free`, `cancel`,
  `todo`, `remind`, `automate`, `daemon run/install`, `calendar export`.
- CI workflow (Linux + Windows, Python 3.10/3.13, lint, tests, wheel build).

## 4. Testing (actually run)
| Check | Result |
|---|---|
| `pytest -q` | 175 passed (baseline was 57 passed / 1 failed) |
| New core regression tests on old code | 26 of 32 fail, proving they catch the bugs |
| `ruff check friday tests` | clean |
| `python -m build` | wheel builds, default config included |
| Real `friday run` via Claude Code | correct answer in 5.9 s, logged, feedback recorded |
| Assistant CLI flow | book, clash refused, remind, todos, automations, agenda, .ics |
| `python -m friday daemon run` | delivered a due reminder, ran and rescheduled an automation |
| GitHub CI | green on Linux and Windows, Python 3.10 and 3.13, plus wheel build |

Not tested: Codex/OpenClaw task execution (no credentials/gateway here; interfaces checked
against the real binaries), Ollama/OpenRouter inference (no server/key), Windows toasts and
Task Scheduler install (no Windows machine; unit-tested and covered by CI's Windows run).

## 5. Security
Fixed: command injection, path traversal in task IDs, notification text injection avoided by
design, ChromaDB telemetry off. Open: chromadb 1.5.9 advisories affect its HTTP server/RBAC
only, which Friday doesn't use; no fixed version exists yet.

## 6. Performance (measured)
`friday status` with three agents at 0.3 s per call: 4.35 s → 1.70 s.

## 7. Deployment
Friday is a local desktop tool, so nothing was deployed to the cloud. "Deployment" is
`pip install` from the repo plus `friday daemon install` on your PC.

## 8. Incomplete / blocked
- Google Calendar sync: built and unit-tested; a real sign-in needs your OAuth client file.
- Email, messaging and voice input: not started.
- Multi-step plan execution for agent tasks: planner output is only a routing hint.

## 9. Production readiness
Implemented and tested locally on Linux: core orchestration and the assistant. Not yet
verified on Windows (your platform) beyond unit tests; treat it as a solid beta until CI's
Windows run is green and you've tried `friday daemon install` on your PC.

## 10. Next steps
1. Review and merge PR #1, then on your PC: `pip install -e ".[google]"`,
   `friday calendar connect --credentials <file>`, `friday daemon install`.
2. Try `friday ask "..."` for bookings, reminders and todos.
3. Then: email triage and messaging automations, voice input.
