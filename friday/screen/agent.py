"""
The screen agent: look, plan, act, look again, until the task is done.

Each turn Friday takes a screenshot of the monitor you're using, lists the
active window's buttons and fields (UI Automation), and asks the screen model
for the next few command lines. Every line passes the safety gate and then
runs, in one of four modes:

* ``drive``      - the real mouse and keyboard, like a person (the default)
* ``background`` - only buttons and fields by name; your pointer never moves
* ``dry-run``    - one look: she shows where she would act and changes nothing
* ``guide``      - she explains and points on screen; she never clicks or types

You stay in charge: Esc twice stops her at once, touching the mouse or
keyboard stops her in drive mode, and she asks before sending, deleting,
paying or closing things. Ideas from Freefall (MIT,
github.com/walidboulanouar/freefall), rebuilt for Friday on Windows.
"""

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field

from friday.screen import commands as cmdmod
from friday.screen import frame as framemod
from friday.screen import instant, planner, safety, win
from friday.screen import uia as uiamod
from friday.screen.commands import NOTCH_PX, Command
from friday.screen.watch import Watcher

log = logging.getLogger(__name__)

MODES = ("drive", "background", "dry-run", "guide")
_current: list[Watcher] = []  # the running task's watcher, so "stop" from anywhere reaches it
_lock = threading.Lock()


def stop(reason: str = "you asked me to stop") -> bool:
    """Stop whatever screen task is running (voice "stop", the MCP stop tool). True if one was running."""
    with _lock:
        running = list(_current)
    for watcher in running:
        watcher.stop(reason)
    return bool(running)


def running() -> bool:
    with _lock:
        return bool(_current)


@dataclass
class Settings:
    mode: str = "drive"
    model: str = ""
    max_turns: int = 15
    capture: str = "monitor"
    max_width: int = framemod.DEFAULT_MAX_WIDTH
    coords: str = "pixels"
    elements: bool = True
    overlay: bool = True
    takeover: bool = True
    settle_ms: int = 700

    @classmethod
    def load(cls, **overrides) -> "Settings":
        from friday.config import config

        cfg = config.get("screen", {}) or {}
        s = cls(
            mode=str(cfg.get("mode") or "drive"),
            model=planner.vision_spec(),
            max_turns=int(cfg.get("max_turns") or 15),
            capture=str(cfg.get("capture") or "monitor"),
            max_width=int(cfg.get("max_width") or framemod.DEFAULT_MAX_WIDTH),
            coords=str(cfg.get("coordinates") or "pixels"),
            elements=bool(cfg.get("elements", True)),
            overlay=bool(cfg.get("overlay", True)),
            takeover=bool(cfg.get("stop_when_you_touch", True)),
        )
        for key, value in overrides.items():
            if value is not None:
                setattr(s, key, value)
        if s.mode not in MODES:
            s.mode = "drive"
        return s


@dataclass
class Outcome:
    status: str  # ok | would | said | noted | done | denied | declined | stopped | error | inspect | skipped
    message: str = ""

    def short(self) -> str:
        return self.status + (f": {self.message}" if self.message else "")


@dataclass
class Result:
    done: bool
    summary: str
    steps: list[str] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    answer: str = ""


class ScreenSpace:
    """Coordinates that already are real screen pixels (commands typed by hand, instant commands)."""

    left = top = 0
    width = height = 100_000

    def __init__(self, window=None):
        self.window = window

    def contains(self, x: int, y: int) -> bool:
        return -50_000 <= x <= 50_000 and -50_000 <= y <= 50_000

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        return int(round(x)), int(round(y))

    def to_image(self, x: float, y: float) -> tuple[int, int]:
        return int(round(x)), int(round(y))


def _run_async(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _default_confirm(question: str) -> bool:
    from friday.web.safety import ask_user

    return ask_user(question)


class Executor:
    """Runs command lines in one mode against one look at the screen."""

    def __init__(self, mode: str = "drive", space=None, elements=(), window=None, confirm=None,
                 watcher: Watcher | None = None, overlay=None, coords: str = "pixels", backend=None, ui=None):
        self.mode = mode
        self.space = space or ScreenSpace(window)
        self.elements = list(elements)
        self.window = window if window is not None else getattr(self.space, "window", None)
        self.confirm = confirm or _default_confirm
        self.watcher = watcher
        self.overlay = overlay
        self.coords = coords
        self.backend = backend or win
        self.ui = ui or uiamod
        self.said: list[str] = []
        self.notes: list[str] = []
        self.answer = ""
        self.shapes: list[dict] = []
        self.inspect_png: bytes | None = None
        self.last_typed = ""

    # ── helpers ──

    def stopped(self) -> str | None:
        if self.watcher is not None and self.watcher.stopped.is_set():
            return self.watcher.reason or "stopped"
        return None

    def _point(self, x: int, y: int) -> tuple[int, int]:
        """A command's X Y -> a real screen pixel (checked to be on the screenshot)."""
        if self.coords == "1000" and not isinstance(self.space, ScreenSpace):
            x, y = x * self.space.width / 1000, y * self.space.height / 1000
        if not self.space.contains(int(x), int(y)):
            raise ValueError(f"{int(x)},{int(y)} is outside the screenshot")
        return self.space.to_screen(x, y)

    def _element(self, n: int):
        if not 1 <= n <= len(self.elements):
            raise LookupError(f"there is no #{n} in this window's list" if self.elements
                              else "there's no element list for this window; use X Y")
        return self.elements[n - 1]

    def _pointer(self) -> tuple[int, int] | None:
        try:
            return self.backend.cursor()
        except Exception:
            return None

    def _where_pointer(self) -> tuple[int, int]:
        pos = self._pointer()
        if pos is not None:
            return pos
        w = self.window
        if w is not None and getattr(w, "rect", None):
            left, top, right, bottom = w.rect
            return (left + right) // 2, (top + bottom) // 2
        raise ValueError("I can't tell where the mouse pointer is")

    def _describe_target(self, target) -> str:
        if target is None:
            return ""
        name = getattr(target, "name", "")
        return f" ({getattr(target, 'role', '')} “{name[:40]}”)" if name else ""

    def _record(self, cmd: Command, outcome: Outcome) -> Outcome:
        try:
            from friday import flight

            flight.record("screen", mode=self.mode, line=cmd.line(), status=outcome.status, message=outcome.message,
                          app=getattr(self.window, "app", ""))
        except Exception:
            pass
        return outcome

    # ── one command ──

    def run(self, cmd: Command) -> Outcome:
        reason = self.stopped()
        if reason:
            return Outcome("stopped", reason)
        try:
            outcome = self._run(cmd)
        except (ValueError, LookupError) as exc:
            outcome = Outcome("error", str(exc))
        except uiamod.UIAError as exc:
            outcome = Outcome("error", str(exc))
        except win.ScreenUnavailable as exc:
            outcome = Outcome("error", str(exc))
        except Exception as exc:  # never let one bad step crash Friday
            log.warning("screen command %s failed", cmd.line(), exc_info=True)
            outcome = Outcome("error", f"{type(exc).__name__}: {exc}")
        reason = self.stopped()
        if reason and outcome.status not in ("done", "declined"):
            outcome = Outcome("stopped", reason)
        return self._record(cmd, outcome)

    def _run(self, cmd: Command) -> Outcome:
        verb = cmd.verb
        if verb == "say":
            self.said.append(cmd.text)
            return Outcome("said", cmd.text)
        if verb == "answer":
            self.answer = cmd.text
            return Outcome("said", cmd.text)
        if verb == "note":
            self.notes.append(cmd.text)
            return Outcome("noted")
        if verb == "done":
            return Outcome("done", cmd.text)
        if verb == "wait":
            ms = cmd.nums[0] if cmd.nums else 1000
            if self.mode not in ("dry-run",):
                if self.watcher is not None:
                    self.watcher.stopped.wait(ms / 1000)
                else:
                    time.sleep(ms / 1000)
            return Outcome("ok")
        if verb == "inspect":
            x, y, w, h = cmd.nums
            if isinstance(self.space, framemod.Frame):
                self.inspect_png = self.space.crop_png(x, y, w, h)
                return Outcome("inspect", f"close-up of {x} {y} {w} {h}")
            return Outcome("error", "inspect needs a screenshot")
        if cmd.draws:
            return self._draw(cmd)
        return self._act(cmd)

    def _draw(self, cmd: Command) -> Outcome:
        if cmd.verb == "clear":
            self.shapes.clear()
            if self.overlay:
                self.overlay.clear()
            return Outcome("ok")
        shape: dict = {"kind": cmd.verb, "text": cmd.text}
        if cmd.element is not None:
            el = self._element(cmd.element)
            left, top, right, bottom = el.rect
            if cmd.verb == "box":
                shape.update(x=left - 4, y=top - 4, w=right - left + 8, h=bottom - top + 8)
            else:
                shape["kind"] = "point"
                shape["x"], shape["y"] = el.center
        elif cmd.verb == "point" or cmd.verb == "label":
            shape["x"], shape["y"] = self._point(*cmd.nums[:2])
        elif cmd.verb == "box":
            x, y, w, h = cmd.nums
            shape["x"], shape["y"] = self._point(x, y)
            x2, y2 = self._point(x + w, y + h)
            shape["w"], shape["h"] = x2 - shape["x"], y2 - shape["y"]
        elif cmd.verb == "circle":
            x, y, r = cmd.nums
            shape["x"], shape["y"] = self._point(x, y)
            shape["r"] = max(8, int(r * getattr(self.space, "sx", 1.0)))
        elif cmd.verb == "arrow":
            x1, y1, x2, y2 = cmd.nums
            shape["x"], shape["y"] = self._point(x1, y1)
            shape["x2"], shape["y2"] = self._point(x2, y2)
        elif cmd.verb == "step":
            n, x, y = cmd.nums
            shape["n"] = n
            shape["x"], shape["y"] = self._point(x, y)
        self.shapes.append(shape)
        return Outcome("ok")

    def flush_drawings(self, seconds: float = 20) -> None:
        if self.overlay and self.shapes:
            self.overlay.draw(self.shapes, seconds)
        self.shapes = []

    def _act(self, cmd: Command) -> Outcome:
        if self.mode == "guide":
            return Outcome("denied", "Guide mode only shows; it never clicks or types.")
        verb = cmd.verb
        if verb == "open":
            return self._open(cmd.text)

        target = None
        point: tuple[int, int] | None = None
        if cmd.element is not None:
            target = self._element(cmd.element)
            point = target.center
        elif verb in ("click", "double", "move"):
            point = self._point(*cmd.nums[:2]) if cmd.nums else self._where_pointer()
        elif verb == "drag":
            point = self._point(*cmd.nums[:2])
        elif verb == "scroll":
            point = self._point(*cmd.nums[:2]) if len(cmd.nums) == 4 else self._where_pointer()

        if target is None and verb in ("click", "double", "drag") and point is not None:
            target = self._lookup(lambda: self.ui.element_at(*point))
        elif target is None and verb in ("type", "press"):
            target = self._lookup(self.ui.focused)

        verdict = safety.check(cmd, target, self.window)
        if verdict.action == safety.DENY:
            return Outcome("denied", verdict.reason)
        if verdict.action == safety.CONFIRM:
            question = verdict.reason
            if verb == "press" and cmd.keys == ("enter",) and self.last_typed and "message" in question:
                question = question.replace("the message", f"the message “{safety._short(self.last_typed)}”")
            if self.mode == "dry-run":
                return Outcome("would", f"ask first: {question}")
            pause = self.watcher.pause() if self.watcher is not None else _Null()
            with pause:
                approved = bool(self.confirm(question))
            if not approved:
                return Outcome("declined", f"Okay, I stopped before I could {question}.")

        if self.mode == "dry-run":
            if point is not None and self.overlay:
                self.overlay.ring(*point, label=_short_line(cmd))
            spot = f" at {point[0]},{point[1]}" if point else ""
            return Outcome("would", f"{cmd.line()}{spot}{self._describe_target(target)}")
        if self.mode == "background":
            return self._background(cmd, target)
        return self._drive(cmd, target, point)

    def _lookup(self, fn):
        if not win.IS_WINDOWS and self.ui is uiamod:
            return None
        try:
            return fn()
        except Exception:
            return None

    def _background(self, cmd: Command, target) -> Outcome:
        if cmd.element is None:
            return Outcome("denied", "Background mode only uses buttons and fields by name (press #N, type #N). "
                                     "Use drive mode for clicks and keys.")
        if cmd.verb == "press":
            return Outcome("ok", self.ui.press(target))
        if cmd.verb == "focus":
            self.ui.focus(target)
            return Outcome("ok", "focused")
        if cmd.verb == "type":
            if getattr(target, "role", "") == "document" or not self.ui.set_text(target, cmd.text):
                return Outcome("denied", f"#{cmd.element} only takes typing from the keyboard; use drive mode.")
            self.last_typed = cmd.text
            return Outcome("ok", "filled in")
        return Outcome("denied", "Background mode can't do that; use drive mode.")

    def _drive(self, cmd: Command, target, point) -> Outcome:
        b = self.backend
        verb = cmd.verb
        if point is not None and self.overlay and verb in ("click", "double", "drag", "press", "type", "focus"):
            self.overlay.ring(*point, label=_short_line(cmd), seconds=0.9)
        if cmd.element is not None:
            if verb == "focus":
                self.ui.focus(target)
                return Outcome("ok", "focused")
            if verb == "press":
                try:
                    return Outcome("ok", self.ui.press(target))
                except uiamod.StaleElement:
                    raise
                except uiamod.UIAError:
                    b.click(*target.center)
                    return Outcome("ok", "clicked")
            if verb == "type":
                if getattr(target, "role", "") != "document" and self.ui.set_text(target, cmd.text):
                    self.last_typed = cmd.text
                    return Outcome("ok", "filled in")
                self.ui.focus(target)
                time.sleep(0.05)
                b.type_text(cmd.text)
                self.last_typed = cmd.text
                return Outcome("ok", "typed")
        if verb == "click":
            b.click(point[0], point[1], cmd.button, cmd.count)
        elif verb == "move":
            b.move_to(*point)
        elif verb == "drag":
            x2, y2 = self._point(*cmd.nums[2:4])
            b.drag(point[0], point[1], x2, y2)
        elif verb == "scroll":
            dx, dy = cmd.nums[-2:]
            down = int(round(dy / NOTCH_PX)) or (1 if dy > 0 else -1 if dy < 0 else 0)
            right = int(round(dx / NOTCH_PX)) or (1 if dx > 0 else -1 if dx < 0 else 0)
            b.scroll(point[0], point[1], down, right)
            instant.remember_scroll(dx, dy)
        elif verb == "type":
            b.type_text(cmd.text)
            self.last_typed = cmd.text
        elif verb == "press":
            b.send_keys(cmd.keys)
            if cmd.keys == ("enter",):
                self.last_typed = ""
        else:
            return Outcome("error", f"can't {verb} here")
        return Outcome("ok")

    def _open(self, name: str) -> Outcome:
        if self.mode == "dry-run":
            return Outcome("would", f'open "{name}"')
        if win.IS_WINDOWS:
            found = win.find_window(name)
            if found is not None:
                if win.bring_to_front(found.hwnd):
                    return Outcome("ok", f"switched to {found.app or found.title}")
        from friday.desktop import DesktopError, open_thing

        before = win.foreground() if win.IS_WINDOWS else None
        try:
            message = open_thing(name)
        except DesktopError as exc:
            return Outcome("error", str(exc))
        if win.IS_WINDOWS:
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and not self.stopped():
                now = win.foreground()
                if now and (before is None or now.hwnd != before.hwnd):
                    break
                time.sleep(0.2)
        return Outcome("ok", message)


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _short_line(cmd: Command) -> str:
    if cmd.verb == "type":
        return "typing"
    if cmd.verb == "press" and cmd.keys:
        return "+".join(cmd.keys)
    return {"click": "click", "double": "double click", "drag": "drag", "press": "press"}.get(cmd.verb, "")


# ── Whole tasks ────────────────────────────────────────────────────────


def _look(settings: Settings, ui=None):
    ui = ui or uiamod
    frame = framemod.capture(settings.capture, max_width=settings.max_width)
    elements = []
    if settings.elements and win.IS_WINDOWS and frame.window is not None:
        try:
            elements = ui.list_elements(frame.window)
        except Exception as exc:
            log.info("no element list for %s: %s", getattr(frame.window, "app", "?"), exc)
    return frame, elements


def _element_lines(elements, frame, coords: str) -> list[str]:
    def to_image(x, y):
        ix, iy = frame.to_image(x, y)
        if coords == "1000":
            return int(ix * 1000 / frame.width), int(iy * 1000 / frame.height)
        return ix, iy

    return [el.describe(to_image) for el in elements]


def _pointer_in(frame) -> tuple[int, int] | None:
    pos = win.cursor()
    if pos is None:
        return None
    x, y = frame.to_image(*pos)
    return (x, y) if frame.contains(x, y) else None


def _focus_app(app: str) -> str | None:
    """Bring the app to the front (opening it if needed). Returns a problem, or None."""
    if not win.IS_WINDOWS:
        return None
    found = win.find_window(app)
    if found is not None:
        return None if win.bring_to_front(found.hwnd) else f"I couldn't bring {app} to the front."
    from friday.desktop import DesktopError, open_thing

    try:
        open_thing(app)
    except DesktopError as exc:
        return str(exc)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        time.sleep(0.4)
        found = win.find_window(app)
        if found is not None:
            win.bring_to_front(found.hwnd)
            time.sleep(0.6)
            return None
    return f"I opened {app} but couldn't find its window."


def run_task(task: str, *, mode: str | None = None, app: str | None = None, settings: Settings | None = None,
             confirm=None, on_step=None, look=None, ask=None, backend=None, ui=None) -> Result:
    """Do ``task`` on the screen. ``look``/``ask``/``backend``/``ui`` are swappable for tests."""
    s = settings or Settings.load()
    mode = mode or s.mode
    if mode == "guide":
        return guide(task, settings=s, look=look, ask=ask, ui=ui)
    if not win.IS_WINDOWS and mode != "dry-run" and look is None:
        raise win.ScreenUnavailable("Clicking and typing in other apps works on Windows only.")
    win.dpi_aware()
    if app:
        problem = _focus_app(app)
        if problem:
            return Result(False, problem)
    look = look or (lambda: _look(s, ui))
    ask = ask or (lambda spec, system, text, images: _run_async(planner.ask(spec, system, text, images)))
    from friday.screen import notes as app_notes

    watcher = Watcher(takeover=s.takeover and mode == "drive")
    if mode in ("drive", "background") and win.IS_WINDOWS and backend is None:
        watcher.start()
        if watcher.error:
            log.info("input watcher: %s", watcher.error)
    with _lock:
        _current.append(watcher)
    overlay = None
    history: list[str] = []
    notes: list[str] = []
    said: list[str] = []
    try:
        spec, see, last, strikes = s.model, True, "", 0
        inspect_png, inspect_desc = None, ""
        turns = 1 if mode == "dry-run" else s.max_turns
        turn = 0
        while turn < turns:
            turn += 1
            if watcher.stopped.is_set():
                return Result(False, f"Stopped: {watcher.reason}.", history, said)
            frame, elements = look()
            if overlay is None and s.overlay and win.IS_WINDOWS and backend is None and frame.window is not None:
                from friday.screen.overlay import Overlay

                overlay = Overlay(win.monitor_rect(frame.window.hwnd)).start()
            window = frame.window
            text = planner.turn_text(
                task, window=window, size=(frame.width, frame.height), pointer=_pointer_in(frame) if see else None,
                elements=_element_lines(elements, frame, s.coords),
                app_notes=app_notes.for_app(window.app) if window is not None else [], notes=notes,
                history=history, last=last, see=see, inspect=inspect_desc, coords=s.coords)
            images = ([frame.png()] + ([inspect_png] if inspect_png else [])) if see else []
            try:
                reply = ask(spec, planner.DRIVE_PROMPT, text, images)
            except planner.ModelUnavailable as exc:
                if see and elements:
                    log.info("vision model unavailable (%s); planning from the element list", exc)
                    see, spec, turn = False, planner.text_spec(), turn - 1
                    continue
                return Result(False, str(exc), history, said)
            commands, rejected = cmdmod.parse_reply(reply, limit=planner.MAX_COMMANDS_PER_TURN)
            if not commands:
                strikes += 1
                if strikes >= 2:
                    return Result(False, "I couldn't work out what to do on the screen.", history, said)
                last = ("Your reply had no valid commands" + (f" ({rejected[0][:80]!r})" if rejected else "")
                        + ". Reply with command lines only, like: press #3")
                continue
            strikes, inspect_png, inspect_desc, last = 0, None, "", ""
            ex = Executor(mode, frame, elements, window, confirm, watcher, overlay, s.coords, backend, ui)
            ex.notes = notes
            for cmd in commands:
                if not see and cmd.verb in ("click", "double", "drag", "move") and cmd.nums:
                    outcome = Outcome("error", "you can't see the screen; use press #N or keys")
                else:
                    outcome = ex.run(cmd)
                history.append(f"{turn}. {cmd.line()} -> {outcome.short()}")
                if on_step:
                    on_step(cmd, outcome)
                if outcome.status == "said":
                    said.append(outcome.message)
                if outcome.status == "done":
                    ex.flush_drawings()
                    summary = cmd.text or (said[-1] if said else "Done.")
                    return Result(True, summary, history, said)
                if outcome.status in ("stopped", "declined"):
                    message = outcome.message if outcome.status == "declined" else f"Stopped: {outcome.message}."
                    return Result(False, message, history, said)
                if outcome.status == "inspect":
                    inspect_png, inspect_desc = ex.inspect_png, outcome.message.replace("close-up of ", "")
                    break
                if outcome.status in ("error", "denied"):
                    last = f"{cmd.line()} failed: {outcome.message}"
                    break
                if cmd.verb == "open" and outcome.status == "ok":
                    break
            ex.flush_drawings()
            if mode == "dry-run":
                planned = [h.split(" -> ", 1)[1].removeprefix("would: ") for h in history if " -> would" in h]
                return Result(True, "Dry run, nothing changed. I would: " + "; ".join(planned) if planned
                              else "Dry run: I had nothing to do.", history, said)
            if watcher.stopped.wait(s.settle_ms / 1000):
                return Result(False, f"Stopped: {watcher.reason}.", history, said)
        return Result(False, "I ran out of steps before finishing. Here's how far I got: "
                      + "; ".join(h.split(". ", 1)[1].split(" -> ")[0] for h in history[-4:]), history, said)
    finally:
        with _lock:
            if watcher in _current:
                _current.remove(watcher)
        watcher.close()
        if overlay is not None:
            overlay.close()
        if mode == "drive" and win.IS_WINDOWS and backend is None:
            win.release_all()


def guide(question: str, *, settings: Settings | None = None, look=None, ask=None, ui=None,
          seconds: float = 25) -> Result:
    """Answer "how do I...?" about what's on screen, and point at it. Never clicks or types."""
    s = settings or Settings.load()
    look = look or (lambda: _look(s, ui))
    ask = ask or (lambda spec, system, text, images: _run_async(planner.ask(spec, system, text, images,
                                                                             max_tokens=700)))
    frame, elements = look()
    from friday.screen import notes as app_notes

    window = frame.window
    spec, see = s.model, True
    for _attempt in range(2):
        text = planner.turn_text(
            question, window=window, size=(frame.width, frame.height), elements=_element_lines(elements, frame, s.coords),
            app_notes=app_notes.for_app(window.app) if window is not None else [], see=see, coords=s.coords)
        try:
            reply = ask(spec, planner.GUIDE_PROMPT, text, [frame.png()] if see else [])
            break
        except planner.ModelUnavailable as exc:
            if see and elements:
                see, spec = False, planner.text_spec()
                continue
            return Result(False, str(exc))
    commands, _rejected = cmdmod.parse_reply(reply, limit=14)
    overlay = None
    if s.overlay and win.IS_WINDOWS and window is not None:
        from friday.screen.overlay import Overlay

        overlay = Overlay(win.monitor_rect(window.hwnd)).start()
    ex = Executor("guide", frame, elements, window, overlay=overlay, coords=s.coords, ui=ui)
    steps = []
    for cmd in commands:
        outcome = ex.run(cmd)
        steps.append(f"{cmd.line()} -> {outcome.short()}")
        if outcome.status == "done":
            break
    answer = ex.answer or " ".join(ex.said) or ""
    drawn = len(ex.shapes)
    ex.flush_drawings(seconds)
    if overlay is not None:
        if answer:
            overlay.card(answer, seconds)
        overlay.close(linger=True)
    if not answer and not drawn:
        return Result(False, "I couldn't find that on your screen.", steps)
    if not answer:
        answer = "Look where I've pointed on your screen."
    return Result(True, answer, steps, answer=answer)


def run_lines(text: str, *, mode: str = "drive", space=None, elements=(), window=None, confirm=None,
              backend=None, ui=None, overlay=None) -> list[tuple[Command | None, Outcome]]:
    """Run hand-written command lines (``friday screen run``, MCP ``act``, instant commands)."""
    commands: list[Command] = []
    results: list[tuple[Command | None, Outcome]] = []
    for line in cmdmod.normalize_reply(text):
        try:
            commands.append(cmdmod.parse_line(line))
        except cmdmod.CommandError as exc:
            results.append((None, Outcome("error", f"{line[:60]}: {exc}")))
    return results + run_commands(commands, mode=mode, space=space, elements=elements, window=window,
                                  confirm=confirm, backend=backend, ui=ui, overlay=overlay)


def run_commands(commands: list[Command], *, mode: str = "drive", space=None, elements=(), window=None,
                 confirm=None, backend=None, ui=None, overlay=None) -> list[tuple[Command, Outcome]]:
    if mode != "dry-run" and not win.IS_WINDOWS and backend is None:
        raise win.ScreenUnavailable("Clicking and typing in other apps works on Windows only.")
    win.dpi_aware()
    if window is None and win.IS_WINDOWS:
        window = win.foreground()
    watcher = Watcher(takeover=False)
    with _lock:
        _current.append(watcher)
    try:
        ex = Executor(mode, space or ScreenSpace(window), elements, window, confirm, watcher, overlay,
                      backend=backend, ui=ui)
        results = []
        for cmd in commands:
            outcome = ex.run(cmd)
            results.append((cmd, outcome))
            if outcome.status in ("stopped", "declined", "denied", "error", "done"):
                break
        ex.flush_drawings()
        return results
    finally:
        with _lock:
            if watcher in _current:
                _current.remove(watcher)


def run_instant(commands: list[Command], *, confirm=None, backend=None, ui=None) -> str:
    """Run an instant command (no model) and say what happened in a few words."""
    results = run_commands(commands, mode="drive", confirm=confirm, backend=backend, ui=ui)
    if not results:
        return "Nothing to do."
    cmd, outcome = results[-1]
    if outcome.status in ("denied", "declined", "stopped"):
        return outcome.message
    if outcome.status == "error":
        return f"I couldn't do that: {outcome.message}"
    if cmd.verb == "scroll":
        return "Scrolled."
    if cmd.verb == "type":
        return "Typed it."
    if cmd.verb == "click":
        return {2: "Double-clicked."}.get(cmd.count, "Right-clicked." if cmd.button == "right" else "Clicked.")
    return "Done."
