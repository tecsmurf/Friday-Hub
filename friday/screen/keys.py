"""
Key names for the screen commands, and their Windows virtual-key codes.

``press ctrl+shift+t`` is parsed here: names are normalised ("control",
"ctl" and "ctrl" are all ``ctrl``; "return" is ``enter``) and checked, so a
model that writes a key Windows doesn't have gets a clear error instead of a
random key. Pure data: safe to import on any OS.

Adapted from Freefall (MIT, github.com/walidboulanouar/freefall), with
Windows names: ``delete`` is the Delete key, ``backspace`` the one above Enter.
"""

VK: dict[str, int] = {}
for _ch in "abcdefghijklmnopqrstuvwxyz":
    VK[_ch] = ord(_ch.upper())
for _ch in "0123456789":
    VK[_ch] = ord(_ch)
VK.update({
    "=": 0xBB, "+": 0xBB, "-": 0xBD, "[": 0xDB, "]": 0xDD, "'": 0xDE, ";": 0xBA, "\\": 0xDC, ",": 0xBC,
    "/": 0xBF, ".": 0xBE, "`": 0xC0,
    "enter": 0x0D, "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "escape": 0x1B,
    "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "capslock": 0x14, "printscreen": 0x2C,
    "menu": 0x5D,
    "volumeup": 0xAF, "volumedown": 0xAE, "mute": 0xAD, "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1,
    "win": 0x5B, "shift": 0xA0, "ctrl": 0xA2, "alt": 0xA4,
})
for _n in range(1, 13):
    VK[f"f{_n}"] = 0x6F + _n

# Keys Windows wants flagged as "extended" (the grey block, arrows, Win, menu).
EXTENDED = frozenset({0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x5B, 0x5D})

MODIFIERS = ("ctrl", "shift", "alt", "win")

ALIASES = {
    "control": "ctrl", "ctl": "ctrl", "strg": "ctrl", "^": "ctrl",
    "option": "alt", "opt": "alt", "altgr": "alt",
    "cmd": "win", "command": "win", "super": "win", "meta": "win", "windows": "win", "winkey": "win", "start": "win",
    "return": "enter", "ret": "enter", "esc": "escape", "del": "delete", "bksp": "backspace",
    "ins": "insert", "pgup": "pageup", "pgdn": "pagedown", "page_up": "pageup", "page_down": "pagedown",
    "arrowleft": "left", "arrowright": "right", "arrowup": "up", "arrowdown": "down",
    "leftarrow": "left", "rightarrow": "right", "uparrow": "up", "downarrow": "down",
    "spacebar": "space", "prtsc": "printscreen", "prtscn": "printscreen", "print": "printscreen",
    "apps": "menu", "contextmenu": "menu",
    "minus": "-", "equal": "=", "equals": "=", "plus": "+", "comma": ",", "period": ".", "dot": ".",
    "slash": "/", "backslash": "\\", "semicolon": ";", "quote": "'", "backtick": "`", "grave": "`",
    "volume_up": "volumeup", "volume_down": "volumedown", "play": "playpause", "pause": "playpause",
}


def normalize(name: str) -> str | None:
    """The canonical key name, or None if Friday doesn't know that key."""
    key = (name or "").strip().lower()
    if not key:
        return None
    if len(key) == 1 and key in VK:
        return key
    key = key.replace(" ", "")
    key = ALIASES.get(key, key)
    return key if key in VK else None


def parse_combo(combo: str) -> list[str] | None:
    """``"ctrl+shift+t"`` -> ``["ctrl", "shift", "t"]``; None if any key is unknown.

    ``ctrl++`` is Ctrl and the plus key. Modifiers come first, in a fixed
    order, so ``t+ctrl`` and ``ctrl+t`` press the same thing.
    """
    text = (combo or "").strip()
    if not text or text == "+":
        return None
    parts = text.replace(" ", "").split("+")
    if text.endswith("++"):
        parts = parts[:-2] + ["+"]
    keys: list[str] = []
    for part in parts:
        key = normalize(part)
        if key is None:
            return None
        if key not in keys:
            keys.append(key)
    mods = [k for k in MODIFIERS if k in keys]
    rest = [k for k in keys if k not in MODIFIERS]
    if len(rest) > 1:
        return None  # "ctrl+a+b" is not one chord
    return mods + rest or None


def chord(keys) -> str:
    return "+".join(keys)
