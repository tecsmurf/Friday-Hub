"""
Windows microphone mute state.

A muted microphone records digital silence, so Friday would just never hear
anything. These helpers let Friday notice that and say so, and let you say
"Friday, mute my microphone" / "unmute my microphone". They need ``pycaw``
(installed with the voice extra on Windows); without it they report unknown.
"""

import logging
import sys

log = logging.getLogger(__name__)


def _endpoint():
    if sys.platform != "win32":
        return None
    try:
        from pycaw.pycaw import AudioUtilities

        mic = AudioUtilities.GetMicrophone()
        if mic is None:
            return None
        if hasattr(mic, "EndpointVolume"):  # newer pycaw wraps the device
            return mic.EndpointVolume
        from ctypes import POINTER, cast

        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioEndpointVolume

        iface = mic.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(iface, POINTER(IAudioEndpointVolume))
    except Exception as exc:
        log.debug("Can't reach the microphone's volume control: %s", exc)
        return None


def _in_com_thread(work, default):
    """Run ``work(endpoint)`` on its own thread with COM set up and torn down there.

    COM objects released later by the garbage collector on another thread (or
    after COM was shut down) crash Python with an access violation, so every
    object is created, used and released inside this one thread.
    """
    import threading

    result = [default]

    def run():
        try:
            import comtypes

            comtypes.CoInitialize()
        except Exception as exc:
            log.debug("COM isn't available: %s", exc)
            return
        try:
            ep = _endpoint()
            if ep is not None:
                result[0] = work(ep)
            del ep
        except Exception as exc:
            log.debug("Microphone volume control failed: %s", exc)
        finally:
            import gc

            gc.collect()
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass

    if sys.platform != "win32":
        return default
    t = threading.Thread(target=run, name="friday-mic-com", daemon=True)
    t.start()
    t.join(10)
    return result[0]


def mic_muted() -> bool | None:
    """True when Windows has the default microphone muted; None when unknown."""
    return _in_com_thread(lambda ep: bool(ep.GetMute()), None)


def set_mic_muted(muted: bool) -> bool:
    """Mute or unmute the default microphone. Returns True when it worked."""

    def work(ep):
        ep.SetMute(1 if muted else 0, None)
        return bool(ep.GetMute()) == muted

    return _in_com_thread(work, False)


MUTED_WARNING = ("Your microphone is muted in Windows, so I can't hear you. "
                 "Press the microphone mute key, or type: friday ask unmute my microphone.")
