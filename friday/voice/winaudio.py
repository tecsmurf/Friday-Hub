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


def mic_muted() -> bool | None:
    """True when Windows has the default microphone muted; None when unknown."""
    ep = _endpoint()
    if ep is None:
        return None
    try:
        return bool(ep.GetMute())
    except Exception as exc:
        log.debug("Can't read the microphone mute state: %s", exc)
        return None


def set_mic_muted(muted: bool) -> bool:
    """Mute or unmute the default microphone. Returns True when it worked."""
    ep = _endpoint()
    if ep is None:
        return False
    try:
        ep.SetMute(1 if muted else 0, None)
        return bool(ep.GetMute()) == muted
    except Exception as exc:
        log.info("Couldn't change the microphone mute state: %s", exc)
        return False


MUTED_WARNING = ("Your microphone is muted in Windows, so I can't hear you. "
                 "Press the microphone mute key, or type: friday ask unmute my microphone.")
