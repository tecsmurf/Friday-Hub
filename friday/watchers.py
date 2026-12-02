"""
Things Friday keeps an eye on while it runs, and speaks up about:
a low battery (at 20% and 10% by default, `assistant.battery_alerts`) and a full one.
"""

import logging
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)


class BatteryWatcher:
    """Says each warning once per discharge; plugging in resets it."""

    def __init__(self, announce: Callable[[str], None], levels: list[int] | None = None, read=None):
        from friday import desktop

        self.announce = announce
        self.levels = sorted({int(x) for x in (levels or [20, 10])}, reverse=True)
        self.read = read or desktop.battery
        self.warned: set[int] = set()
        self.full_said = False

    def check(self) -> str | None:
        reading = self.read()
        if not reading:
            return None
        percent, charging = reading
        message = None
        if charging:
            self.warned.clear()
            if percent >= 100 and not self.full_said:
                self.full_said = True
                message = "Your battery is fully charged. You can unplug."
        else:
            self.full_said = False
            due = [lvl for lvl in self.levels if percent <= lvl and lvl not in self.warned]
            if due:
                self.warned.update(lvl for lvl in self.levels if lvl >= min(due))
                message = f"Battery is at {percent}%. Please plug in your charger." if percent > 10 else \
                    f"Battery is very low, {percent}%. Plug in now or save your work."
        if message:
            self.announce(message)
        return message


def start(announce: Callable[[str], None], every_seconds: int = 120) -> threading.Thread | None:
    from friday import desktop
    from friday.config import config

    cfg = config.get("assistant", {}) or {}
    levels = cfg.get("battery_alerts", [20, 10])
    if not levels or desktop.battery() is None:
        return None
    watcher = BatteryWatcher(announce, list(levels))
    stop = threading.Event()

    def loop():
        while not stop.wait(every_seconds):
            try:
                watcher.check()
            except Exception:
                log.exception("Battery check failed")

    thread = threading.Thread(target=loop, name="friday-battery", daemon=True)
    thread.start()
    return thread
