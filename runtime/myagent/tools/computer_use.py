"""v13.12 — the **Computer Use Engine** (the user's spec, 2026-12-24).

Five verbs, one loop — capture → analyze → find → click → verify, with the
verify reason naming the cause so the planner can retry:

1. ``capture_screen`` — a real screenshot of the current Windows screen.
2. ``analyze_screen``  — OCR + Windows UI Automation: the screen's TEXT and its
   UI elements, structured. Strictly LOCAL: pixels never leave the machine
   (the AI-vision description of a screenshot is the separate R2
   ``explain_screenshot`` verb).
3. ``find_ui_element`` — locate one named element in the UIA tree (read-only);
   an honest ``found: false`` when it is not there — never a guessed rect.
4. ``click_ui_element`` — the executable action: the UIA tree's real rectangle
   first (exact pixels, no AI), then the vision locate ladder as the fallback
   (injected as ``vision_fallback`` — the same ladder ``screen_click`` uses).
   R1 since the user's directive (2026-12-24): "ami take clik krte bolci tai se
   clik korbe" — the click they asked for runs directly, no approval card.
5. ``verify_action`` — re-read the screen AFTER the action (OCR text present /
   absent, UIA element present) and report ``checked`` honestly when a needed
   backend is missing — verification never fakes a pass.

Every backend is injected (the house style): on this Linux sandbox the real
Windows ones do not exist, tests drive fakes, and a missing backend is a named
``ToolFailed`` at use time — never a fabricated result.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ..errors import ToolFailed

MAX_ELEMENTS = 120          # bounded element inventory — a tree dump is not a plan
MAX_TEXT = 6_000            # bounded OCR text (chars)
MAX_REASON = 200


@dataclass
class ComputerUse:
    """See → understand → act → re-check. Every backend injected."""

    frames: Any = None                 # ScreenCapture-shaped: take_screenshot() -> {path, ...}
    ocr: Any = None                    # OcrBackend-shaped: read(png: bytes) -> str
    uia: Any = None                    # UiaBackend-shaped: find(...) / snapshot(...)
    pointer: Any = None                # click_abs(x, y)
    foreground: Callable[[], str | None] | None = None
    #: R2 click's second rung: `target -> {clicked, x, y, label}` (the injected
    #: VisionControl.click_target). None → a UIA miss fails honestly with the
    #: hint to use screen_click, never a blind click.
    vision_fallback: Callable[[str], dict] | None = None
    #: v13.12 P0 (spec §26): `() -> (l, t, r, b) | None` — AURA's OWN window
    #: rect. find/click/analyze skip anything whose center sits inside it, so
    #: the engine never accidentally targets AURA's own application UI (the
    #: intentional path for AURA's own buttons stays screen_click).
    own_rect: Callable[[], tuple | None] | None = None

    def _is_own_hit(self, rect) -> bool:
        """True when the element's CENTER falls inside AURA's own window."""
        if self.own_rect is None or not rect or len(rect) != 4:
            return False
        try:
            own = self.own_rect()
        except Exception:  # noqa: BLE001 — an unknown own rect excludes nothing
            return False
        if not own or len(own) != 4:
            return False
        try:
            l, t, r, b = (int(v) for v in rect)
            ol, ot, orr, ob = (int(v) for v in own)
        except (TypeError, ValueError):
            return False
        cx, cy = (l + r) // 2, (t + b) // 2
        return ol <= cx <= orr and ot <= cy <= ob

    # ── 1. capture ─────────────────────────────────────────────────────────
    def capture(self) -> dict:
        if self.frames is None:
            raise ToolFailed("screen capture is not installed (needs Windows: mss)")
        out = self.frames.take_screenshot()
        if not isinstance(out, dict) or not out.get("path"):
            raise ToolFailed("the capture backend returned no screenshot — nothing was analyzed")
        return {"captured": True, **out}

    def _png(self) -> bytes:
        shot = self.capture()
        import pathlib
        return pathlib.Path(shot["path"]).read_bytes()

    def _title(self, window: str | None) -> str:
        title = (window or "").strip()
        if title:
            return title
        if self.foreground is not None:
            title = str(self.foreground() or "").strip()
        if not title:
            raise ToolFailed("no window name given and no foreground window is readable")
        return title

    # ── 2. analyze (LOCAL: OCR + UIA, pixels stay on the machine) ──────────
    def analyze(self, window: str | None = None) -> dict:
        title = (window or "").strip()
        if not title and self.foreground is not None:
            title = str(self.foreground() or "").strip()
        text = ""
        ocr_ok = False
        if self.ocr is not None:
            try:
                text = str(self.ocr.read(self._png()) or "")
                ocr_ok = True
            except Exception as exc:  # noqa: BLE001 — a named, honest partial result
                text = f"[ocr failed: {type(exc).__name__}: {exc}]"[:MAX_REASON]
        elements: list[dict] = []
        uia_ok = False
        if self.uia is not None and title:
            try:
                elements = list(self.uia.snapshot(title) or [])[:MAX_ELEMENTS]
                if self.own_rect is not None:
                    # spec §26: AURA's own UI is not part of the app's inventory
                    elements = [e for e in elements
                                if not self._is_own_hit(e.get("rect") or [])]
                uia_ok = True
            except Exception:  # noqa: BLE001 — OCR-only analysis is still real
                elements = []
        if not ocr_ok and not uia_ok:
            raise ToolFailed(
                "analyze_screen needs the OCR or UIA backend — neither is available "
                "on this machine (needs Windows)")
        return {
            "window": title or "(whole screen)",
            "text": text[:MAX_TEXT],
            "chars": len(text),
            "elements": elements,
            "elements_count": len(elements),
            "ocr_checked": ocr_ok,
            "uia_checked": uia_ok,
            "trust": "local OCR + UIA — nothing left this machine",
        }

    # ── 3. find (read-only, exact UIA rect) ────────────────────────────────
    def find(self, name: str, window: str | None = None,
             control_type: str | None = None) -> dict:
        if self.uia is None:
            raise ToolFailed("find_ui_element needs the Windows UIA backend (pywinauto)")
        title = self._title(window)
        try:
            snap = self.uia.find(title, name, control_type)
        except Exception:  # noqa: BLE001 — "no match" is a result, not a crash
            snap = None
        if snap is None:
            return {"found": False, "name": name, "window": title,
                    "reason": ("not in this window's UIA tree — try screen_click "
                               "(vision locate) or analyze_screen to see what is there")[:MAX_REASON]}
        # The backend may return its bounded Snapshot (.rect) or the live
        # pywinauto element (rectangle()/window_text()) — read either honestly.
        if hasattr(snap, "rect"):
            rect = tuple(getattr(snap, "rect", ()) or ())
            label = str(getattr(snap, "name", "") or name)
            ctype = str(getattr(snap, "control_type", "") or "")
        else:
            try:
                r = snap.rectangle()
                rect = (r.left, r.top, r.right, r.bottom)
                label = str(snap.window_text() or name)
                ctype = str(getattr(getattr(snap, "element_info", None),
                                    "control_type", "") or "")
            except Exception:  # noqa: BLE001 — an unreadable node has no rect to click
                rect, label, ctype = (), name, ""
        if self._is_own_hit(rect):
            # spec §26: never let the CUE act on AURA's own application UI —
            # an honest miss with the reason (screen_click is the intentional
            # path when the user really means AURA's own window).
            return {"found": False, "name": name, "window": title,
                    "reason": ("the match sits inside AURA's own window — the "
                               "CUE will not act on AURA's own UI; use "
                               "screen_click if that is really the target")[:MAX_REASON]}
        return {"found": True, "name": name, "window": title,
                "label": label, "control_type": ctype,
                "rect": [int(v) for v in rect] if len(rect) == 4 else [],
                "source": "uia"}

    # ── 4. click (R1: the user asked for THIS click — it runs directly) ────
    def click(self, name: str, window: str | None = None,
              control_type: str | None = None) -> dict:
        if self.uia is None and self.vision_fallback is None:
            raise ToolFailed(
                "click_ui_element needs the Windows UIA backend or the vision "
                "locate ladder — neither is available on this machine")
        # rung 1 — the UIA tree's own rectangle: exact pixels, no AI call.
        # A refusal here (no readable window title) falls through to vision.
        if self.uia is not None:
            try:
                hit = self.find(name, window, control_type)
            except ToolFailed:
                hit = {"found": False}
            if hit.get("found") and len(hit.get("rect") or []) == 4:
                if self.pointer is None:
                    raise ToolFailed("no pointer backend installed (needs Windows)")
                l, t, r, b = hit["rect"]
                x, y = (l + r) // 2, (t + b) // 2
                self.pointer.click_abs(int(x), int(y))
                return {"clicked": True, "method": "uia", "name": name,
                        "label": hit.get("label") or name, "window": hit.get("window", ""),
                        "x": int(x), "y": int(y)}
        # rung 2 — the vision locate ladder (same one screen_click uses).
        if self.vision_fallback is not None:
            out = dict(self.vision_fallback(name))
            if out.get("x") is not None and out.get("y") is not None and \
                    self._is_own_hit([out["x"] - 1, out["y"] - 1,
                                      out["x"] + 1, out["y"] + 1]):
                raise ToolFailed(
                    "the vision locate for that name lands on AURA's own window "
                    "— the CUE will not click AURA's own UI (use screen_click "
                    "if that is really the target)")
            out.setdefault("clicked", True)
            out.setdefault("method", "vision")
            out.setdefault("name", name)
            return out
        raise ToolFailed(
            f"{name!r} was not found in the UIA tree and no vision fallback is "
            "installed — nothing was clicked (try screen_click)")

    # ── 5. verify (re-read the screen after the action) ────────────────────
    def verify(self, expect_text: str | None = None, expect_element: str | None = None,
               expect_gone: str | None = None, window: str | None = None) -> dict:
        if not (expect_text or expect_element or expect_gone):
            raise ToolFailed(
                "verify_action needs something to check: expect_text (OCR), "
                "expect_element (UIA), or expect_gone (both must no longer show it)")
        title = (window or "").strip()
        if not title and self.foreground is not None:
            title = str(self.foreground() or "").strip()
        query = (expect_text or expect_element or expect_gone or "")[:120]
        reasons: list[str] = []
        checked_any = False
        verified = True

        if expect_text:
            if self.ocr is None:
                verified = False
                reasons.append("OCR unavailable — expect_text could not be checked")
            else:
                try:
                    hay = str(self.ocr.read(self._png()) or "").casefold()
                    checked_any = True
                    if expect_text.casefold() not in hay:
                        verified = False
                        reasons.append(f"OCR does not contain {expect_text!r}")
                except Exception as exc:  # noqa: BLE001
                    verified = False
                    reasons.append(f"OCR failed: {type(exc).__name__}"[:MAX_REASON])

        if expect_element:
            if self.uia is None:
                verified = False
                reasons.append("UIA unavailable — expect_element could not be checked")
            elif not title:
                verified = False
                reasons.append("no window title — expect_element could not be checked")
            else:
                try:
                    el = self.uia.find(title, expect_element, None)
                except Exception:  # noqa: BLE001 — not found is the answer
                    el = None
                checked_any = True
                if el is None:
                    verified = False
                    reasons.append(f"UIA tree has no element named {expect_element!r}")

        if expect_gone:
            # "gone" must be true in BOTH readable channels; a missing channel
            # cannot prove presence — but it also cannot prove absence, so say so.
            gone_ok = True
            if self.ocr is not None:
                try:
                    hay = str(self.ocr.read(self._png()) or "").casefold()
                    checked_any = True
                    if expect_gone.casefold() in hay:
                        gone_ok = False
                        reasons.append(f"OCR still shows {expect_gone!r}")
                except Exception as exc:  # noqa: BLE001
                    gone_ok = False
                    reasons.append(f"OCR failed: {type(exc).__name__}"[:MAX_REASON])
            if self.uia is not None and title:
                try:
                    el = self.uia.find(title, expect_gone, None)
                except Exception:  # noqa: BLE001 — absent ✓
                    el = None
                checked_any = True
                if el is not None:
                    gone_ok = False
                    reasons.append(f"UIA still shows {expect_gone!r}")
            if self.ocr is None and self.uia is None:
                gone_ok = False
                reasons.append("no backend available — absence could not be checked")
            if not gone_ok:
                verified = False

        if not checked_any:
            verified = False
            if not reasons:
                reasons.append("no backend was available to run the check")
        return {"checked": checked_any, "verified": bool(verified),
                "reason": ("; ".join(reasons) if reasons
                           else "the screen shows what was expected")[:MAX_REASON],
                "query": query, "window": title}
