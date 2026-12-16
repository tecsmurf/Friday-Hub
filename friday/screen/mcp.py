"""
``friday mcp``: lend Friday's eyes and hands to other AI agents.

An MCP server over stdio, so Claude Code, Codex or Cursor can look at your
screen, press buttons, type, run a whole screen task, or use any of
Friday's own commands ("add a todo: ...", "what's on today"), through the
same safety gate as Friday herself. Steps that would send, delete, pay or
close something are refused here, because nobody is there to say yes.

    claude mcp add friday -- friday mcp
    # Codex (~/.codex/config.toml):  [mcp_servers.friday]  command = "friday"  args = ["mcp"]

Tools: friday_observe, friday_act, friday_run_task, friday_guide, friday_stop, friday_command.
Inspired by Freefall's MCP server (MIT, github.com/walidboulanouar/freefall).
No SDK needed: MCP over stdio is newline-delimited JSON-RPC 2.0.
"""

import base64
import json
import logging
import sys
import threading

log = logging.getLogger(__name__)

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "friday", "version": "0.1.0"}
INSTRUCTIONS = ("Friday is the user's Windows assistant. friday_observe returns a screenshot and the active window's "
                "buttons and fields as #N; friday_act runs command lines (click X Y, type \"text\", press ctrl+s, "
                "press #N, type #N \"text\", scroll down 3) where X Y are pixels of the last observed screenshot. "
                "friday_run_task does a whole task by itself. Anything that sends, deletes, pays or closes is "
                "refused over MCP.")

TOOLS = [
    {"name": "friday_observe",
     "description": "Screenshot of the user's active monitor plus the active window's buttons and fields as #N. "
                    "Call before friday_act; coordinates refer to this screenshot.",
     "inputSchema": {"type": "object", "properties": {
         "private": {"type": "boolean", "description": "Only the active window, not the whole monitor"}}}},
    {"name": "friday_act",
     "description": "Run screen command lines, one per line: click X Y [right] [x2], double X Y, type \"text\", "
                    "press ctrl+s, press #N, type #N \"text\", focus #N, scroll down 3, drag X1 Y1 X2 Y2, "
                    "open \"Notepad\", wait 500. X Y are pixels of the last friday_observe screenshot.",
     "inputSchema": {"type": "object", "required": ["lines"], "properties": {
         "lines": {"type": "string", "description": "Command lines"},
         "mode": {"type": "string", "enum": ["drive", "background", "dry-run"],
                  "description": "drive = real mouse and keyboard (default); background = #N elements only; "
                                 "dry-run = check only"}}}},
    {"name": "friday_run_task",
     "description": "Let Friday's own screen agent do a whole task (look, click, type, check, repeat).",
     "inputSchema": {"type": "object", "required": ["task"], "properties": {
         "task": {"type": "string"},
         "app": {"type": "string", "description": "Bring this app to the front first"},
         "mode": {"type": "string", "enum": ["drive", "background", "dry-run"]}}}},
    {"name": "friday_guide",
     "description": "Ask how to do something on screen; Friday answers and points at it (never clicks).",
     "inputSchema": {"type": "object", "required": ["question"], "properties": {"question": {"type": "string"}}}},
    {"name": "friday_stop", "description": "Stop the screen task that is running.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "friday_command",
     "description": "Run one of Friday's built-in assistant commands in plain English, e.g. 'add a todo: call the "
                    "bank', 'remind me to stretch in 30 minutes', \"what's on today\", 'computer status'.",
     "inputSchema": {"type": "object", "required": ["command"], "properties": {"command": {"type": "string"}}}},
]


def _refuse(question: str) -> bool:
    return False  # over MCP nobody can say yes, so anything that needs a yes is refused


class Server:
    def __init__(self):
        self.frame = None
        self.elements: list = []
        self._busy = threading.Lock()

    # ── tools ──

    def observe(self, args: dict) -> list[dict]:
        from friday.screen import agent

        settings = agent.Settings.load(capture="window" if args.get("private") else None)
        self.frame, self.elements = agent._look(settings)
        w = self.frame.window
        lines = []
        if w is not None:
            lines.append(f"App in front: {w.app} - {w.title[:100]}")
        lines.append(f"Screenshot: {self.frame.width}x{self.frame.height} pixels")
        pointer = agent._pointer_in(self.frame)
        if pointer:
            lines.append(f"Mouse pointer: {pointer[0]},{pointer[1]}")
        lines += agent._element_lines(self.elements, self.frame, "pixels") or ["(no element list for this window)"]
        return [{"type": "image", "data": base64.b64encode(self.frame.png()).decode(), "mimeType": "image/png"},
                {"type": "text", "text": "\n".join(lines)}]

    def act(self, args: dict) -> tuple[list[dict], bool]:
        from friday.screen import agent

        mode = args.get("mode") or "drive"
        if mode not in ("drive", "background", "dry-run"):
            return [{"type": "text", "text": "mode must be drive, background or dry-run"}], True
        window = self.frame.window if self.frame is not None else None
        results = agent.run_lines(str(args.get("lines") or ""), mode=mode, space=self.frame,
                                  elements=self.elements, window=window, confirm=_refuse)
        report = [f"{cmd.line() if cmd else '?'} -> {outcome.short()}" for cmd, outcome in results]
        failed = any(o.status in ("error", "denied", "declined", "stopped") for _c, o in results)
        if any(c is not None and c.acts for c, _o in results):
            self.frame = None  # the screen changed: observe again before using coordinates
            self.elements = []
            report.append("(observe again before using coordinates or #N)")
        return [{"type": "text", "text": "\n".join(report) or "nothing to run"}], failed

    def run_task(self, args: dict) -> tuple[list[dict], bool]:
        from friday.screen import agent

        settings = agent.Settings.load(mode=args.get("mode") or None)
        result = agent.run_task(str(args.get("task") or ""), app=args.get("app") or None, settings=settings,
                                confirm=_refuse)
        text = result.summary + ("\n\nSteps:\n" + "\n".join(result.steps) if result.steps else "")
        return [{"type": "text", "text": text}], not result.done

    def guide(self, args: dict) -> tuple[list[dict], bool]:
        from friday.screen import agent

        result = agent.guide(str(args.get("question") or ""))
        return [{"type": "text", "text": result.answer or result.summary}], not result.done

    def command(self, args: dict) -> tuple[list[dict], bool]:
        from friday.agents.team import friday_command

        return [{"type": "text", "text": friday_command(str(args.get("command") or ""))}], False

    def call(self, name: str, args: dict) -> dict:
        from friday.screen import agent, win

        if name == "friday_stop":
            stopped = agent.stop("another agent asked me to stop")
            return {"content": [{"type": "text", "text": "Stopped." if stopped else "Nothing was running."}]}
        handlers = {"friday_observe": lambda a: (self.observe(a), False), "friday_act": self.act,
                    "friday_run_task": self.run_task, "friday_guide": self.guide, "friday_command": self.command}
        handler = handlers.get(name)
        if handler is None:
            raise KeyError(name)
        if not self._busy.acquire(blocking=False):
            return {"content": [{"type": "text", "text": "Friday is busy with another screen step."}], "isError": True}
        try:
            content, failed = handler(args or {})
        except win.ScreenUnavailable as exc:
            content, failed = [{"type": "text", "text": str(exc)}], True
        except Exception as exc:
            log.warning("MCP tool %s failed", name, exc_info=True)
            content, failed = [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], True
        finally:
            self._busy.release()
        return {"content": content, "isError": bool(failed)}

    # ── JSON-RPC ──

    def handle(self, message: dict) -> dict | None:
        method = message.get("method")
        msg_id = message.get("id")
        if msg_id is None:
            return None  # a notification (initialized, cancelled): nothing to answer
        params = message.get("params") or {}
        try:
            if method == "initialize":
                wanted = params.get("protocolVersion")
                result = {"protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                          "capabilities": {"tools": {}}, "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                try:
                    result = self.call(params.get("name", ""), params.get("arguments") or {})
                except KeyError:
                    return _error(msg_id, -32602, f"Unknown tool: {params.get('name')}")
            else:
                return _error(msg_id, -32601, f"Method not found: {method}")
        except Exception as exc:  # pragma: no cover - last resort
            return _error(msg_id, -32603, str(exc))
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def serve(stdin=None, stdout=None) -> None:
    """Answer MCP requests on stdin until it closes. Friday's own printing goes to stderr."""
    from friday.display import console

    out = stdout or sys.stdout
    sys.stdout = sys.stderr  # stray prints must never corrupt the protocol stream
    console.file = sys.stderr
    server = Server()
    for line in stdin or sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = _error(None, -32700, "Parse error")
        else:
            if isinstance(message, list):
                replies = [r for r in (server.handle(m) for m in message if isinstance(m, dict)) if r]
                if replies:
                    out.write(json.dumps(replies) + "\n")
                    out.flush()
                continue
            reply = server.handle(message) if isinstance(message, dict) else _error(None, -32600, "Invalid request")
        if reply is not None:
            out.write(json.dumps(reply) + "\n")
            out.flush()
