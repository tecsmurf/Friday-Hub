"""Screen control on a real Windows desktop: UI Automation, typing, capture and the input watcher.

These open Notepad and type into it, so they only run when FRIDAY_SCREEN_E2E=1
(CI's Windows job). They never run on your own PC by accident.
"""

import os
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32" or os.environ.get("FRIDAY_SCREEN_E2E") != "1",
                                reason="real Windows desktop test (set FRIDAY_SCREEN_E2E=1)")


@pytest.fixture
def notepad():
    from friday.screen import win

    win.dpi_aware()
    proc = subprocess.Popen(["notepad.exe"])
    window = None
    for _ in range(50):
        time.sleep(0.2)
        window = win.find_window("notepad")
        if window is not None:
            break
    if window is None:
        proc.kill()
        pytest.skip("Notepad didn't open a window on this machine")
    yield window
    subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)


def _text_area(elements):
    for el in elements:
        if el.role in ("document", "field") and not el.password:
            return el
    return None


def test_lists_notepad_controls(notepad):
    from friday.screen import uia

    assert uia.available() is None
    elements = uia.list_elements(notepad)
    assert elements, "UI Automation listed nothing in Notepad"
    assert [e.index for e in elements] == list(range(1, len(elements) + 1))
    assert _text_area(elements) is not None, [e.describe() for e in elements]
    assert any(e.role == "menu item" for e in elements) or any(e.role == "button" for e in elements)


def test_fills_a_field_without_the_keyboard(notepad):
    from friday.screen import uia

    area = _text_area(uia.list_elements(notepad))
    if area.role == "document":
        pytest.skip("this Notepad's text area only takes keystrokes")
    assert uia.set_text(area, "hello from friday")
    assert "hello from friday" in (uia.read_value(area) or "")


def test_types_with_sendinput_and_reads_it_back(notepad):
    from friday.screen import uia, win

    if not win.bring_to_front(notepad.hwnd):
        pytest.skip("couldn't focus Notepad on this desktop")
    area = _text_area(uia.list_elements(notepad))
    uia.focus(area)
    time.sleep(0.2)
    win.type_text("typed by Friday ✓")
    time.sleep(0.3)
    value = uia.read_value(area)
    if value is None:
        pytest.skip("Notepad's text area doesn't expose its value")
    assert "typed by Friday ✓" in value


def test_capture_and_the_screen_agent_loop(notepad):
    from friday.screen import agent, frame, win

    win.bring_to_front(notepad.hwnd)
    f = frame.capture("window", window=win.find_window("notepad"))
    assert f.width % 28 == 0 and f.height % 28 == 0 and f.window.app == "notepad"
    settings = agent.Settings(model="ollama:none", overlay=False, settle_ms=0)
    elements = agent._look(settings)[1]
    area = _text_area(elements)
    replies = iter([f'type #{area.index} "agent was here"', 'done "Typed it"'])
    result = agent.run_task("type agent was here", settings=settings,
                            ask=lambda spec, system, text, images: next(replies), confirm=lambda q: False)
    assert result.done, result.steps


def test_watcher_hooks_start_and_stop():
    from friday.screen.watch import Watcher

    w = Watcher().start()
    assert w.error is None
    w.close()
