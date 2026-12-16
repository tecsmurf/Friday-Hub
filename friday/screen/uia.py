"""
Buttons, fields and menus by name, through Windows UI Automation.

UI Automation is the accessibility interface screen readers use. It lists
what's in a window (buttons, text fields, links, tabs, menu items) with
names and positions, and it can press, toggle, select or fill them without
moving your mouse. The screen agent shows the model this list as ``#N``
items, so a small local model can say ``press #12`` instead of guessing
pixels, which is faster and far more reliable.

Password field values are never read, and Friday never types into them.

Uses ``comtypes`` (installed with Friday's voice extra, or ``pip install
comtypes``). One cached query per look keeps it quick even for big apps.
"""

import logging
import threading
from dataclasses import dataclass, field

from friday.screen import win

log = logging.getLogger(__name__)

# UI Automation control types Friday can act on -> short role names
ROLES = {
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "field", 50005: "link", 50007: "list item",
    50011: "menu item", 50013: "radio", 50015: "slider", 50016: "spinner", 50019: "tab", 50024: "tree item",
    50029: "item", 50030: "document", 50031: "split button",
}
TYPEABLE = frozenset({"field", "document", "combobox"})

# Property and pattern ids (UIAutomationClient.h)
P_BOUNDS, P_PID, P_TYPE, P_NAME, P_FOCUSED, P_ENABLED, P_AUTOID, P_PASSWORD, P_OFFSCREEN = (
    30001, 30002, 30003, 30005, 30008, 30010, 30011, 30019, 30022)
P_VALUE, P_READONLY, P_TOGGLE_STATE, P_EXPANDED = 30045, 30046, 30086, 30070
INVOKE, VALUE, EXPAND, SELECT_ITEM, TOGGLE, LEGACY = 10000, 10002, 10005, 10010, 10015, 10018
SCOPE_DESCENDANTS = 4

MAX_ELEMENTS = 120


class UIAError(RuntimeError):
    """UI Automation isn't available, or an element can't be used."""


class StaleElement(UIAError):
    """The element changed or went away since the list was made."""


@dataclass
class Element:
    index: int
    role: str
    name: str
    rect: tuple[int, int, int, int]  # screen px: left, top, right, bottom
    value: str | None = None
    enabled: bool = True
    password: bool = False
    focused: bool = False
    checked: bool | None = None
    expanded: bool | None = None
    automation_id: str = ""
    popup: bool = False  # in an open menu or popup, on top of the window
    ref: object = field(default=None, repr=False, compare=False)

    @property
    def center(self) -> tuple[int, int]:
        left, top, right, bottom = self.rect
        return (left + right) // 2, (top + bottom) // 2

    def describe(self, to_image=None) -> str:
        """``#3 button "Save" at 412,230`` (in screenshot pixels when ``to_image`` maps them)."""
        x, y = self.center
        if to_image:
            x, y = to_image(x, y)
        bits = [f"#{self.index}", self.role, f'"{self.name[:60]}"' if self.name else '""']
        if self.password:
            bits.append("(password)")
        elif self.value:
            bits.append(f'value="{self.value[:40]}"')
        if self.checked is not None:
            bits.append("(checked)" if self.checked else "(unchecked)")
        if self.expanded is not None:
            bits.append("(open)" if self.expanded else "(closed)")
        if self.focused:
            bits.append("(focused)")
        if not self.enabled:
            bits.append("(disabled)")
        if self.popup:
            bits.append("(in open menu)")
        bits.append(f"at {x},{y}")
        return " ".join(bits)


# ── The COM side ───────────────────────────────────────────────────────

_client = None
_local = threading.local()


def _automation():
    """(IUIAutomation, generated module) for this thread; COM is set up on first use."""
    global _client
    if not win.IS_WINDOWS:
        raise UIAError("UI Automation is a Windows feature.")
    cached = getattr(_local, "automation", None)
    if cached is not None:
        return cached, _client
    try:
        import comtypes
        import comtypes.client
    except ImportError as exc:
        raise UIAError("Pressing buttons by name needs comtypes: pip install comtypes") from exc
    try:
        comtypes.CoInitializeEx(comtypes.COINIT_APARTMENTTHREADED)
    except Exception:
        pass  # this thread already has COM (in another mode): use it as it is
    if _client is None:
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as uia_module

        _client = uia_module
    _local.automation = comtypes.client.CreateObject(_client.CUIAutomation, interface=_client.IUIAutomation)
    return _local.automation, _client


def available() -> str | None:
    """None when UI Automation works here, else why not."""
    try:
        _automation()
        return None
    except Exception as exc:
        return str(exc)


def _rect(r) -> tuple[int, int, int, int]:
    return int(r.left), int(r.top), int(r.right), int(r.bottom)


def _cached(el, pid):
    try:
        value = el.GetCachedPropertyValue(pid)
    except Exception:
        return None
    return value if isinstance(value, (str, int, bool)) else None


def _collect(automation, mod, hwnd: int, popup: bool) -> list[Element]:
    request = automation.CreateCacheRequest()
    for pid in (P_BOUNDS, P_TYPE, P_NAME, P_FOCUSED, P_ENABLED, P_AUTOID, P_PASSWORD, P_VALUE,
                P_TOGGLE_STATE, P_EXPANDED, P_OFFSCREEN):
        request.AddProperty(pid)
    condition = None
    for control_type in ROLES:
        c = automation.CreatePropertyCondition(P_TYPE, control_type)
        condition = c if condition is None else automation.CreateOrCondition(condition, c)
    condition = automation.CreateAndCondition(condition, automation.CreatePropertyCondition(P_OFFSCREEN, False))
    root = automation.ElementFromHandle(hwnd)
    found = root.FindAllBuildCache(SCOPE_DESCENDANTS, condition, request)
    out: list[Element] = []
    for i in range(found.Length if found else 0):
        el = found.GetElement(i)
        try:
            role = ROLES.get(int(el.CachedControlType), "")
            rect = _rect(el.CachedBoundingRectangle)
            name = " ".join((el.CachedName or "").split())
            password = bool(el.CachedIsPassword)
        except Exception:
            continue
        if not role or rect[2] - rect[0] < 3 or rect[3] - rect[1] < 3:
            continue
        if not name and role not in TYPEABLE:
            continue
        value = None if password else _cached(el, P_VALUE)
        toggle = _cached(el, P_TOGGLE_STATE)
        expand = _cached(el, P_EXPANDED)
        out.append(Element(
            index=0, role=role, name=name, rect=rect, ref=el, popup=popup, password=password,
            value=" ".join(str(value).split())[:200] if isinstance(value, str) and value else None,
            enabled=bool(el.CachedIsEnabled), focused=bool(_cached(el, P_FOCUSED)),
            checked=None if toggle is None or role not in ("checkbox", "radio", "button") or toggle == 2
            else toggle == 1,
            expanded=None if expand is None or expand == 3 else expand in (1, 2),
            automation_id=str(_cached(el, P_AUTOID) or ""),
        ))
    return out


def list_elements(window: "win.Window", limit: int = MAX_ELEMENTS) -> list[Element]:
    """What can be pressed or filled in ``window`` (and any menu open over it), numbered from 1."""
    automation, mod = _automation()
    popups: list[Element] = []
    try:
        # Open menus and dropdowns are their own top-level windows: list them first, they're on top.
        for w in win.popups_over(window):
            popups += _collect(automation, mod, w.hwnd, popup=True)
    except Exception as exc:
        log.debug("popup scan failed: %s", exc)
    try:
        main = _collect(automation, mod, window.hwnd, popup=False)
    except Exception as exc:
        raise UIAError(f"couldn't read {window.app or 'the window'} ({exc})") from exc
    seen, elements = set(), []
    for el in popups + main:
        key = (el.role, el.name, el.rect)
        if key in seen:
            continue
        seen.add(key)
        el.index = len(elements) + 1
        elements.append(el)
        if len(elements) >= limit:
            break
    return elements


def element_at(x: int, y: int) -> Element | None:
    """What's under a screen point (for the safety check before a click)."""
    try:
        from ctypes import wintypes

        automation, _mod = _automation()
        el = automation.ElementFromPoint(wintypes.POINT(int(x), int(y)))
        return _live(el, 0)
    except Exception as exc:
        log.debug("element_at failed: %s", exc)
        return None


def focused() -> Element | None:
    """The element that has keyboard focus (what typing would go into)."""
    try:
        automation, _mod = _automation()
        return _live(automation.GetFocusedElement(), 0)
    except Exception as exc:
        log.debug("focused element failed: %s", exc)
        return None


def _live(el, index: int) -> Element | None:
    if not el:
        return None
    role = ROLES.get(int(el.CurrentControlType), "other")
    return Element(index=index, role=role, name=" ".join((el.CurrentName or "").split()),
                   rect=_rect(el.CurrentBoundingRectangle), password=bool(el.CurrentIsPassword),
                   enabled=bool(el.CurrentIsEnabled), ref=el)


def _check_fresh(element: Element) -> None:
    """Refuse to act on an element whose name or place changed since the list was made."""
    try:
        name = " ".join((element.ref.CurrentName or "").split())
        rect = _rect(element.ref.CurrentBoundingRectangle)
    except Exception as exc:
        raise StaleElement(f"#{element.index} is gone; the window changed") from exc
    if name != element.name:
        raise StaleElement(f"#{element.index} changed from {element.name!r} to {name!r}")
    moved = max(abs(a - b) for a, b in zip(rect, element.rect))
    if moved > 40:
        raise StaleElement(f"#{element.index} moved; the window changed")


def _pattern(element: Element, pattern_id: int, interface_name: str):
    _automation_obj, mod = _automation()
    try:
        unknown = element.ref.GetCurrentPattern(pattern_id)
    except Exception:
        return None
    if not unknown:
        return None
    return unknown.QueryInterface(getattr(mod, interface_name))


def press(element: Element) -> str:
    """Press, toggle, select or open an element without moving the mouse. Returns what was done."""
    _check_fresh(element)
    if element.role in ("field", "document"):
        element.ref.SetFocus()  # "pressing" a text box means putting the cursor in it
        return "focused"
    attempts = (
        (INVOKE, "IUIAutomationInvokePattern", lambda p: p.Invoke(), "pressed"),
        (TOGGLE, "IUIAutomationTogglePattern", lambda p: p.Toggle(), "toggled"),
        (SELECT_ITEM, "IUIAutomationSelectionItemPattern", lambda p: p.Select(), "selected"),
        (EXPAND, "IUIAutomationExpandCollapsePattern",
         lambda p: p.Collapse() if p.CurrentExpandCollapseState in (1, 2) else p.Expand(), "opened"),
        (LEGACY, "IUIAutomationLegacyIAccessiblePattern", lambda p: p.DoDefaultAction(), "pressed"),
    )
    for pattern_id, interface, act, verb in attempts:
        pattern = _pattern(element, pattern_id, interface)
        if pattern is None:
            continue
        try:
            act(pattern)
            return verb
        except Exception as exc:
            log.debug("pattern %s failed on %s: %s", pattern_id, element.name, exc)
    if element.role in TYPEABLE:
        element.ref.SetFocus()
        return "focused"
    raise UIAError(f"#{element.index} can't be pressed directly")


def focus(element: Element) -> None:
    _check_fresh(element)
    element.ref.SetFocus()


def set_text(element: Element, text: str) -> bool:
    """Replace a field's text without the keyboard. False when the field doesn't allow that
    (then focus it and type instead)."""
    if element.password:
        raise UIAError("Friday never types into password fields.")
    _check_fresh(element)
    pattern = _pattern(element, VALUE, "IUIAutomationValuePattern")
    if pattern is None:
        return False
    try:
        if pattern.CurrentIsReadOnly:
            raise UIAError(f"#{element.index} is read-only")
        pattern.SetValue(text)
        return True
    except UIAError:
        raise
    except Exception as exc:
        log.debug("SetValue failed on %s: %s", element.name, exc)
        return False


def read_value(element: Element) -> str | None:
    if element.password:
        return None
    pattern = _pattern(element, VALUE, "IUIAutomationValuePattern")
    try:
        return pattern.CurrentValue if pattern is not None else None
    except Exception:
        return None
