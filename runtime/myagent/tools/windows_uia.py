"""Windows UI Automation — the only place a click or a field edit is allowed to happen.

Contract rules this module exists to satisfy:

* **UIA element name, never a coordinate.** `click_element` takes `window`, `name` and an
  optional `control_type`; there is no pixel coordinate in the schema and this module would
  not know what to do with one.
* **Verify foreground and target before acting.** A click that lands on another window is
  worse than a failed click: it is an approved action executed against the wrong target.
* **No match → fail loudly.** "Element not found" is `E_TOOL_FAILED`, not a guess.
* **Password fields are never written.** `set_value` on a password control is refused before
  the OS is touched, and the refusal is not retryable.

The UIA backend is injectable. On this Linux sandbox `pywinauto` does not exist, so the
Windows implementation raises `ToolFailed` and tests drive a deterministic in-memory tree.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

from ..errors import AuraError, Code, ToolFailed

#: control types the contract allows, mapped to pywinauto's class names
CONTROL_TYPES = {
    "button": "Button",
    "edit": "Edit",
    "checkbox": "CheckBox",
    "radio": "RadioButton",
    "combobox": "ComboBox",
    "listitem": "ListItem",
    "menuitem": "MenuItem",
    "tab": "TabItem",
    "link": "Hyperlink",
}


# ── v13.26.38 (audit2 BUG-06): COM servercall-rejected resilience ─────────
# Windows CI logs for the UIA suite show repeated
# `Windows fatal exception: code 0x8001010d` (RPC_E_SERVERCALL_REJECTED —
# the target app/UIA provider was busy and rejected the call, classic when
# the calling thread has no COM initialized or no message pump). The suite
# still passed overall; these helpers make the transient-class failures
# retryable instead of surfacing as tool failures, and initialize COM on
# the calling thread before any Desktop is created.
_SERVERCALL_REJECTED = 0x8001010D


def _is_servercall_rejected(exc: BaseException) -> bool:
    hr = getattr(exc, "hresult", None)
    if isinstance(hr, int) and (hr & 0xFFFFFFFF) == _SERVERCALL_REJECTED:
        return True
    return "8001010d" in str(exc).lower()


def _ensure_com() -> None:
    """CoInitialize() on the calling thread (idempotent; already-initialized
    is fine)."""
    try:
        import pythoncom  # type: ignore
    except Exception:  # noqa: BLE001 — pywin32 absent: pywinauto path errors later
        return
    try:
        pythoncom.CoInitialize()
    except Exception:  # noqa: BLE001 — RPC_E_CHANGED_STATE etc.: already up
        pass


def _call_uia_retry(fn, attempts: int = 3, delay: float = 0.15):
    """Call `fn()`, retrying ONLY transient servercall-rejected COM errors."""
    for i in range(max(1, attempts)):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 — re-raised unless transient
            if not _is_servercall_rejected(exc) or i == attempts - 1:
                raise
            time.sleep(delay)


def _pick_hwnd(pattern: str, pairs: list) -> int | None:
    """First HWND whose title regex-matches `pattern` (pure; unit-tested)."""
    rx = re.compile(pattern)
    for hwnd, title in pairs:
        if title and rx.search(title):
            return int(hwnd)
    return None


def _find_hwnd(pattern: str):  # pragma: no cover - Windows only
    """HWND-first window lookup via plain Win32 (v13.26.39, audit3 BUG-03).

    Desktop(backend="uia").windows() pushes EVERY top-level window through
    UIA COM; one busy app rejecting its call (0x8001010D) poisons the whole
    enumeration — the CI fatal-exception stack traces land exactly there.
    EnumWindows/GetWindowText have no COM surface, so find the HWND in
    Win32 first and wrap only that one window in UIA.
    """
    try:
        import win32gui  # type: ignore
    except Exception:  # noqa: BLE001
        return None
    pairs: list = []

    def _cb(hwnd, _extra):
        try:
            if win32gui.IsWindowVisible(hwnd):
                pairs.append((hwnd, win32gui.GetWindowText(hwnd)))
        except Exception:  # noqa: BLE001 — a dying HWND must not break the scan
            pass

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:  # noqa: BLE001
        return None
    return _pick_hwnd(pattern, pairs)


@dataclass
class Snapshot:
    """What the evidence carries: enough for a human to check *which* thing was clicked."""
    window_title: str
    name: str
    control_type: str
    automation_id: str = ""
    enabled: bool = True
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    value_before: str | None = None
    value_after: str | None = None

    def digest(self) -> str:
        blob = f"{self.window_title}|{self.name}|{self.control_type}|{self.automation_id}".encode()
        return hashlib.sha256(blob).hexdigest()[:16]

    def to_dict(self) -> dict:
        return {"window_title": self.window_title, "name": self.name,
                "control_type": self.control_type, "automation_id": self.automation_id,
                "enabled": self.enabled, "rect": list(self.rect),
                "value_before": self.value_before, "value_after": self.value_after,
                "snapshot": self.digest()}


class UiaBackend(Protocol):
    """The Windows side. Two operations, both by accessible name."""

    def find(self, window_title: str, name: str, control_type: str | None) -> Any: ...
    def invoke(self, element: Any) -> None: ...
    def set_text(self, element: Any, text: str) -> str: ...     # returns value read back
    def describe(self, element: Any) -> Snapshot: ...
    def get_text(self, element: Any) -> str: ...
    def list_tabs(self, window_title: str) -> list[tuple[str, list[str]]]: ...  # (window, tab titles)
    def snapshot(self, window_title: str) -> list[dict]: ...  # v13.12 bounded element inventory


#: a control whose name or automation id matches this is treated as a password field
PASSWORD_RE = re.compile(r"(password|passwd|পাসওয়ার্ড|pin\b|secret)", re.I)

#: names that describe a field holding a credential — a *value* of this shape is refused
SECRET_NAME_RE = re.compile(r"(password|passwd|পাসওয়ার্ড|cvv|otp|api[_-]?key|token)", re.I)


def is_password_control(snap: Snapshot) -> bool:
    return bool(PASSWORD_RE.search(snap.name or "") or PASSWORD_RE.search(snap.automation_id or ""))


@dataclass
class Uia:
    """The action layer. Everything it does is by element name, after a foreground check."""

    backend: UiaBackend | None = None
    foreground: Any = None          # callable(window_title) -> bool; None = no check possible

    def _require(self) -> UiaBackend:
        if self.backend is None:
            raise ToolFailed("no UIA backend installed (needs Windows: pywinauto/comtypes)")
        return self.backend

    def click(self, window: str, name: str, control_type: str | None = None) -> dict:
        b = self._require()
        if control_type is not None and control_type not in CONTROL_TYPES:
            raise AuraError(f"unknown control_type {control_type!r}", code=Code.E_SCHEMA_INVALID)
        el = b.find(window, name, control_type)     # raises ToolFailed when there is no match
        snap = b.describe(el)
        if not snap.enabled:
            raise ToolFailed(f"element {name!r} is disabled — nothing was clicked")
        self._assert_foreground(window, snap)
        if is_password_control(snap):
            # clicking a password field is not itself a secret, but it is the prelude to one
            raise AuraError("refusing to click a credential field", code=Code.E_POLICY_DENY)
        b.invoke(el)
        return {"clicked": snap.to_dict(), "window": window}

    def set_value(self, window: str, name: str, text: str) -> dict:
        b = self._require()
        el = b.find(window, name, None)
        snap = b.describe(el)
        if is_password_control(snap):
            raise AuraError("refusing to write into a password field", code=Code.E_POLICY_DENY)
        if SECRET_NAME_RE.search(name) or SECRET_NAME_RE.search(snap.automation_id or ""):
            raise AuraError("refusing to write a credential-shaped value", code=Code.E_POLICY_DENY)
        if not snap.enabled:
            raise ToolFailed(f"element {name!r} is disabled — nothing was typed")
        self._assert_foreground(window, snap)
        before = b.get_text(el)
        after = b.set_text(el, text)
        if after != text:
            # the app transformed or truncated the input: report what is really there
            raise ToolFailed(f"value did not stick: wrote {len(text)} chars, read back {len(after)}")
        return {"field": name, "window": window, "value_before": before, "value_after": after,
                "characters": len(text), "snapshot": snap.digest()}

    def _assert_foreground(self, window: str, snap: Snapshot) -> None:
        """If a foreground check is available it must pass. No check → no claim of one."""
        if self.foreground is None:
            return
        try:
            ok = bool(self.foreground(window))
        except Exception as exc:                    # an unreadable foreground is a refusal
            raise ToolFailed(f"foreground check failed: {exc}") from exc
        if not ok:
            raise AuraError(f"window {window!r} is not in the foreground — refused to act",
                            code=Code.E_SCOPE_DENIED)

    #: window-title fragments of the browsers the launcher knows about
    BROWSER_TITLES = ("Google Chrome", "chrome", "Microsoft Edge", "Firefox", "Brave", "Opera")

    def list_tabs(self, window: str | None = None) -> dict:
        """Read-only tab inventory: which browser windows are open and what each tab is.

        Tab titles are what the OS reports — they name the page ("Song - YouTube"), so a
        human can see what is going on in each tab without touching it. No window matched
        is an honest E_TOOL_FAILED, never an empty success."""
        b = self._require()
        wanted = [window] if window else list(self.BROWSER_TITLES)
        seen: dict[str, list[str]] = {}
        for fragment in wanted:
            try:
                for win_title, tabs in b.list_tabs(fragment):
                    seen.setdefault(win_title, tabs)
            except ToolFailed:
                continue                    # this fragment matched nothing; others may
        if not seen:
            hint = window or "known browsers (Chrome/Edge/Firefox/…)"
            raise ToolFailed(f"no open browser window matched {hint} — is a browser open?")
        count = sum(len(tabs) for tabs in seen.values())
        return {"windows": [{"title": t, "tabs": tabs} for t, tabs in seen.items()],
                "count": count, "window_filter": window}


# ── v13.1 — click-by-text support: pure selection logic ─────────────────────
def pick_text_match(candidates: list[tuple[str, tuple[int, int, int, int], bool]],
                    text: str) -> tuple[str, tuple[int, int, int, int]] | None:
    """Choose the one on-screen element whose own text matches `text`.

    `candidates` are (name, rect, enabled) in tree order. The rule is
    deterministic and refuses to guess: an exact (case-insensitive) name wins;
    otherwise the SMALLEST visible enabled element whose name contains the text
    — the most specific control, not its whole container. Disabled, empty-named
    or zero-area elements never match. No match → None, and the caller falls
    back to the vision ladder instead of clicking anything."""
    wanted = (text or "").strip().casefold()
    if not wanted:
        return None
    exact: tuple[str, tuple[int, int, int, int]] | None = None
    best: tuple[int, str, tuple[int, int, int, int]] | None = None
    for name, rect, enabled in candidates:
        label = (name or "").strip()
        if not label or not enabled:
            continue
        left, top, right, bottom = (int(v) for v in rect)
        if right <= left or bottom <= top:
            continue
        folded = label.casefold()
        if folded == wanted and exact is None:
            exact = (label, (left, top, right, bottom))
        elif wanted in folded:
            area = (right - left) * (bottom - top)
            if best is None or area < best[0]:
                best = (area, label, (left, top, right, bottom))
    if exact is not None:
        return exact
    if best is not None:
        return best[1], best[2]
    return None


@dataclass
class WindowsUiaBackend:
    """pywinauto implementation. Import-guarded; only runs on Windows."""

    def _app(self, window_title: str):           # pragma: no cover - Windows only
        try:
            from pywinauto import Desktop    # type: ignore
        except ImportError as exc:
            raise ToolFailed(f"UIA backend unavailable: {exc}") from exc
        _ensure_com()
        pattern = f".*{re.escape(window_title)}.*"
        hwnd = _find_hwnd(pattern)
        if hwnd is not None:
            return _call_uia_retry(
                lambda: Desktop(backend="uia").window(handle=hwnd))
        wins = _call_uia_retry(
            lambda: Desktop(backend="uia").windows(title_re=pattern))
        if not wins:
            raise ToolFailed(f"no window matches {window_title!r}")
        return wins[0]

    def find(self, window_title: str, name: str, control_type: str | None):  # pragma: no cover
        win = self._app(window_title)
        kwargs = {"title": name}
        if control_type:
            kwargs["control_type"] = CONTROL_TYPES[control_type]
        try:
            els = _call_uia_retry(lambda: win.descendants(**kwargs))
        except Exception as exc:
            raise ToolFailed(f"element lookup failed: {exc}") from exc
        if not els:
            # v13.17: AutomationIds survive renames/translations — if no title
            # matched, one bounded scan for an exact automation_id match.
            for i, el in enumerate(win.descendants()):
                if i >= self.MAX_TEXT_SCAN:
                    break
                try:
                    if (el.element_info.automation_id or "") == name:
                        els = [el]
                        break
                except Exception:  # noqa: BLE001
                    continue
        if not els:
            raise ToolFailed(f"no element named {name!r} in window {window_title!r}")
        if len(els) > 1:
            raise ToolFailed(f"{len(els)} elements named {name!r} — refusing to guess which one")
        return els[0]

    def invoke(self, element) -> None:           # pragma: no cover - Windows only
        element.invoke()

    def set_text(self, element, text: str) -> str:      # pragma: no cover - Windows only
        element.set_edit_text(text)
        return element.window_text()

    def get_text(self, element) -> str:          # pragma: no cover - Windows only
        try:
            return element.get_value()
        except Exception:
            return element.window_text()

    def describe(self, element) -> Snapshot:     # pragma: no cover - Windows only
        r = element.rectangle()
        return Snapshot(window_title=element.top_level_parent().window_text(),
                        name=element.window_text(),
                        control_type=str(element.element_info.control_type).lower(),
                        automation_id=element.element_info.automation_id or "",
                        enabled=bool(element.is_enabled()),
                        rect=(r.left, r.top, r.right, r.bottom))

    #: scanning a whole desktop tree can be huge; the fast path only reads so far
    MAX_TEXT_SCAN = 1500

    def find_text_rect(self, window_title: str, text: str):  # pragma: no cover - Windows only
        """v13.1 — read-only: the element in `window_title` whose own visible text
        matches `text` (see `pick_text_match`). Returns a Snapshot or None.
        Never acts, never raises for 'not found' — the vision ladder takes over."""
        try:
            win = self._app(window_title)
            candidates: list[tuple[str, tuple[int, int, int, int], bool]] = []
            for i, el in enumerate(win.descendants()):
                if i >= self.MAX_TEXT_SCAN:
                    break
                try:
                    label = el.window_text() or ""
                    if not label.strip():
                        continue
                    r = el.rectangle()
                    candidates.append((label, (r.left, r.top, r.right, r.bottom),
                                       bool(el.is_enabled())))
                except Exception:  # noqa: BLE001 — one broken node never stops the scan
                    continue
            hit = pick_text_match(candidates, text)
            if hit is None:
                return None
            label, rect = hit
            for i, el in enumerate(win.descendants(title=label)):
                return self.describe(el)
            return Snapshot(window_title=window_title, name=label,
                            control_type="text", enabled=True, rect=rect)
        except ToolFailed:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ToolFailed(f"text lookup failed: {exc}") from exc

    def snapshot(self, window_title: str) -> list[dict]:  # pragma: no cover - Windows only
        """v13.12 — bounded, NAMED element inventory for analyze_screen: the
        Computer Use Engine reads the window's structure locally. Depth-bounded
        (MAX_TEXT_SCAN) and size-bounded (MAX_ELEMENTS) — never a tree dump."""
        from .computer_use import MAX_ELEMENTS
        win = self._app(window_title)
        out: list[dict] = []
        try:
            for i, el in enumerate(win.descendants()):
                if i >= self.MAX_TEXT_SCAN or len(out) >= MAX_ELEMENTS:
                    break
                try:
                    label = el.window_text() or ""
                    if not label.strip():
                        continue
                    r = el.rectangle()
                    try:
                        aid = el.element_info.automation_id or ""
                    except Exception:  # noqa: BLE001 — one broken node never stops the scan
                        aid = ""
                    out.append({
                        "name": label,
                        "control_type": str(el.element_info.control_type).lower(),
                        "rect": [r.left, r.top, r.right, r.bottom],
                        "enabled": bool(el.is_enabled()),
                        "automation_id": aid,   # v13.17: stable locator for find/ranking
                    })
                except Exception:  # noqa: BLE001 — one broken node never stops the scan
                    continue
        except Exception as exc:  # noqa: BLE001
            raise ToolFailed(f"UIA snapshot failed: {exc}") from exc
        return out

    def list_tabs(self, window_title: str) -> list[tuple[str, list[str]]]:  # pragma: no cover
        try:
            from pywinauto import Desktop    # type: ignore
        except ImportError as exc:
            raise ToolFailed(f"UIA backend unavailable: {exc}") from exc
        _ensure_com()
        wins = _call_uia_retry(
            lambda: Desktop(backend="uia").windows(title_re=f".*{re.escape(window_title)}.*"))
        out: list[tuple[str, list[str]]] = []
        for win in wins:
            try:
                els = _call_uia_retry(lambda: win.descendants(control_type="TabItem"))
                tabs = [t for t in (el.window_text() for el in els) if t]
            except Exception as exc:
                raise ToolFailed(f"tab lookup failed: {exc}") from exc
            out.append((win.window_text(), tabs))
        return out
