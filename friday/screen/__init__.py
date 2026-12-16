"""
Screen control: Friday clicks, types, scrolls and points in your apps.

* :mod:`friday.screen.instant`  - "scroll down", "next tab", "press ctrl+s": no model, instant
* :mod:`friday.screen.agent`    - look, plan, act, check: whole tasks ("in Notepad, type hello and save it")
* :mod:`friday.screen.uia`      - buttons and fields by name (Windows UI Automation)
* :mod:`friday.screen.safety`   - asks before send/delete/pay/close; never types passwords
* :mod:`friday.screen.watch`    - Esc twice stops her; your mouse or keyboard wins
* :mod:`friday.screen.overlay`  - the pink ring where she's about to click, and Guide mode drawings
* :mod:`friday.screen.mcp`      - ``friday mcp``: lend these hands to Claude Code, Codex or Cursor

Ideas and parts adapted from Freefall (MIT, Copyright (c) 2026 Freefall
contributors, github.com/walidboulanouar/freefall), rebuilt for Friday on Windows.
"""
