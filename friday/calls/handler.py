"""
What Friday does when the phone rings (``calls.mode`` in friday.yaml):

* ``announce``: say "Call from Mom" and wait for "Friday, answer",
  "Friday, decline" or "Friday, take a message".
* ``receptionist``: let it ring ``ring_seconds``, then answer with the AI
  receptionist and tell you the message afterwards.
* ``off``: do nothing (the default until you've set up the audio cables).
"""

import logging
import threading
import time
from collections.abc import Callable

from friday.calls import phonelink
from friday.calls.receptionist import Receptionist, run_call

log = logging.getLogger(__name__)

_pending: phonelink.IncomingCall | None = None
_lock = threading.Lock()


def settings() -> dict:
    return phonelink._settings()


def mode() -> str:
    return str(settings().get("mode") or "off").lower()


def pending() -> phonelink.IncomingCall | None:
    return _pending


def take_message(call: phonelink.IncomingCall | None, announce: Callable[[str], None], answer_fn=None,
                 audio_factory=None) -> str:
    """Answer and run the receptionist on the call. Returns what to tell the owner."""
    global _pending
    with _lock:
        _pending = None
    caller = call.caller if call else ""
    if not (answer_fn or phonelink.answer)():
        return "I couldn't pick up the call. It may have stopped ringing."
    try:
        with (audio_factory or phonelink.CallAudio)() as audio:
            record = run_call(Receptionist(caller=caller), audio.speak, audio.listen, notify_owner=False)
    except Exception as exc:
        log.exception("Receptionist call failed")
        return f"The call with {caller or 'the caller'} failed: {exc}"
    summary = record.summary()
    from friday.assistant.notify import notify

    notify("Friday call" + (" (urgent)" if record.urgent else ""), summary)  # announced by `friday start`
    return summary


def on_ring(call: phonelink.IncomingCall, announce: Callable[[str], None]) -> None:
    """Called by the watcher when a new call starts ringing."""
    global _pending
    current = mode()
    with _lock:
        _pending = call
    if current == "receptionist":
        announce(f"Call from {call.caller}. I'll take a message.")
        time.sleep(float(settings().get("ring_seconds") or 8))
        if _pending is call:  # you didn't answer or decline it yourself meanwhile
            take_message(call, announce)
        return
    announce(f"Call from {call.caller}. Say Friday answer, Friday decline, or Friday take a message.")


def act(action: str, announce: Callable[[str], None] | None = None) -> str:
    """Voice commands for a ringing call: answer, decline, message."""
    global _pending
    announce = announce or (lambda text: None)
    call = _pending
    if action == "answer":
        with _lock:
            _pending = None
        return "Answering. You're on with them through the computer." if phonelink.answer() else \
            "There's no call ringing to answer."
    if action == "decline":
        with _lock:
            _pending = None
        if not phonelink.decline():
            return "There's no call ringing to decline."
        text = str(settings().get("decline_text") or "").strip()
        return "Declined." + (" (Phone Link sends your quick reply if you set one up.)" if text else "")
    if action == "message":
        return take_message(call, announce)
    raise ValueError(action)


def start_watching(announce: Callable[[str], None]) -> phonelink.CallWatcher | None:
    """Watch for calls when calls.mode is announce or receptionist (Windows only)."""
    import sys

    if mode() not in ("announce", "receptionist") or sys.platform != "win32":
        return None
    watcher = phonelink.CallWatcher(lambda call: threading.Thread(
        target=on_ring, args=(call, announce), daemon=True).start(),
        interval=float(settings().get("poll_seconds") or 1.0))
    watcher.start()
    return watcher
