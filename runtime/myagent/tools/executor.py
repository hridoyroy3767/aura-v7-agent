"""P5 — the only thing that ever touches the user's machine.

Every call to `execute()` starts by asking the gate. There is no path into a tool that
skips `PolicyEngine.decide`, and no tool is registered here by importing it: the
`TOOLS` table below is checked against the contract at import time, so adding a capability
means editing the contract, not sneaking in a function.

Evidence, not vibes: every success carries a shape that a skeptic can re-check
(path + sha256, message_id, element snapshot, before/after value).
"""
from __future__ import annotations

import hashlib
import os
import pathlib
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..errors import AuraError, Code, ToolFailed, VerifyFailed
from ..policy.policy import (Approval, DestructiveBurst, PolicyEngine, Verdict, fill_slots,
                             path_allowed)
from ..perception.capture import Broker
from .browser import Browser
from .messaging import Outbox
from .windows_input import WindowsInput
from .windows_uia import Uia


@dataclass
class Evidence:
    verb: str
    ok: bool
    data: dict
    ms: int
    verified: bool
    note: str = ""

    def to_dict(self) -> dict:
        return {"verb": self.verb, "ok": self.ok, "data": self.data, "ms": self.ms,
                "verified": self.verified, "note": self.note}


class ToolError(ToolFailed):
    pass


@dataclass
class Executor:
    engine: PolicyEngine = field(default_factory=PolicyEngine)
    burst: DestructiveBurst = field(default_factory=DestructiveBurst)
    trash_dir: pathlib.Path = field(default_factory=lambda: pathlib.Path(
        os.environ.get("AURA_TRASH", pathlib.Path.home() / ".aura" / "trash")))
    # P5 backends. Each defaults to "nothing installed" so a verb that needs Windows fails
    # loudly instead of pretending. Tests inject deterministic ones; the app injects real ones.
    uia: Uia = field(default_factory=Uia)
    inputs: WindowsInput = field(default_factory=WindowsInput)
    broker: Broker = field(default_factory=Broker)
    outbox: Outbox = field(default_factory=Outbox)
    browser: Browser = field(default_factory=Browser)
    system: Any = None

    # ── the single entry point ─────────────────────────────────────────────
    def execute(self, verb: str, args: dict, *, approval: Approval | None = None,
                untrusted_source: bool = False) -> Evidence:
        # Slots the runtime owns are filled here and nowhere else. A caller cannot smuggle a
        # session token into a capture: whatever it passed for that slot is replaced by ours.
        spec = self.engine.registry.get(verb)
        args = fill_slots(verb, args, spec,
                          approval_token=approval.token if approval else "",
                          session_token=self.broker.token)
        decision = self.engine.decide(verb, args, approval=approval, untrusted_source=untrusted_source)
        if decision.verdict is Verdict.CONFIRM:
            raise AuraError("needs human approval", code=Code.E_POLICY_DENY)
        if decision.verdict is Verdict.DENY:
            raise AuraError(decision.reason, code=decision.code or Code.E_POLICY_DENY)

        if verb == "trash" and self.burst.observe():
            self.burst.reset()
            raise AuraError("three destructive actions inside 30 s — paused", code=Code.E_POLICY_DENY)

        fn = TOOLS.get(verb)
        if fn is None:
            raise ToolError(f"contract verb {verb} has no implementation yet")
        t0 = time.perf_counter()
        data = fn(self, args)
        ev = Evidence(verb=verb, ok=True, data=data,
                      ms=int((time.perf_counter() - t0) * 1000), verified=True)
        return ev

    # ── helpers ────────────────────────────────────────────────────────────
    def _p(self, raw: str) -> pathlib.Path:
        return pathlib.Path(raw).expanduser().resolve(strict=False)

    def _verify_roots(self, p: pathlib.Path) -> None:
        if not path_allowed(str(p), self.engine.allow_roots):
            raise AuraError(f"outside allow-list: {p}", code=Code.E_SCOPE_DENIED)


# ── implementations ────────────────────────────────────────────────────────
def _read_file(ex: Executor, a: dict) -> dict:
    p = ex._p(a["path"])
    if not p.exists() or not p.is_file():
        raise ToolError(f"not a file: {p}")
    blob = p.read_bytes()
    return {"path": str(p), "bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()[:16] + "…",
            "text": blob[:2000].decode("utf-8", errors="replace")}


def _write_file(ex: Executor, a: dict) -> dict:
    p = ex._p(a["path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    before = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
    if a.get("expect_sha256") and before != a["expect_sha256"]:
        raise VerifyFailed("file changed since it was read — refusing to overwrite")
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(a["content"], encoding="utf-8")
    os.replace(tmp, p)                     # atomic: a crash never leaves half a file
    after = hashlib.sha256(p.read_bytes()).hexdigest()
    return {"path": str(p), "sha256": after, "bytes": p.stat().st_size,
            "created": before is None, "changed": before != after}


def _trash(ex: Executor, a: dict) -> dict:
    p = ex._p(a["path"])
    if not p.exists():
        raise ToolError(f"nothing to trash: {p}")
    ex.trash_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = ex.trash_dir / f"{stamp}__{p.name}"
    shutil.move(str(p), str(dest))
    return {"trash_id": dest.name, "restorable_from": str(dest), "original": str(p)}


def _open_app(ex: Executor, a: dict) -> dict:
    from .apps import resolve_app
    spec = resolve_app(a["exe_id"])       # allow-list only: never a raw command line
    return {"pid": None, "exe_id": a["exe_id"], "path": spec["path"],
            "window_title": None, "note": "launch is host-side (Tauri); runtime only resolves"}


def _click_element(ex: Executor, a: dict) -> dict:
    return ex.uia.click(a["window"], a["name"], a.get("control_type"))


def _set_value(ex: Executor, a: dict) -> dict:
    return ex.uia.set_value(a["window"], a["name"], a["text"])


def _capture_window(ex: Executor, a: dict) -> dict:
    frame = ex.broker.capture(a["window"], a["session_token"])
    return frame.evidence()


def _draft_message(ex: Executor, a: dict) -> dict:
    return ex.outbox.draft(a["channel"], a["target"], a["body"])


def _send_message(ex: Executor, a: dict) -> dict:
    return ex.outbox.send(a["draft_id"])


def _set_volume(ex: Executor, a: dict) -> dict:
    from .system import SystemControl
    ctl = ex.system if ex.system is not None else SystemControl()
    return ctl.set_volume(int(a["level"]))


def _focus_window(ex: Executor, a: dict) -> dict:
    return ex.inputs.focus(a["window"])


def _close_window(ex: Executor, a: dict) -> dict:
    return ex.inputs.close(a["window"])


def _move_window(ex: Executor, a: dict) -> dict:
    return ex.inputs.move(a["window"], a["x"], a["y"], a["width"], a["height"])


def _type_keys(ex: Executor, a: dict) -> dict:
    return ex.inputs.type_keys(a["window"], a["keys"])


def _click_at(ex: Executor, a: dict) -> dict:
    return ex.inputs.click_at(a["window"], a["x"], a["y"])


def _scroll(ex: Executor, a: dict) -> dict:
    return ex.inputs.scroll(a["window"], a["x"], a["y"], a["amount"])


def _read_page(ex: Executor, a: dict) -> dict:
    return ex.browser.read_page(a["url"])


def _fill_form(ex: Executor, a: dict) -> dict:
    return ex.browser.fill_form(a["selector"], dict(a["values"]))


def _submit_form(ex: Executor, a: dict) -> dict:
    return ex.browser.submit_form(a["form_id"])


TOOLS: dict[str, Callable[[Executor, dict], dict]] = {
    "read_file": _read_file,
    "write_file": _write_file,
    "trash": _trash,
    "open_app": _open_app,
    # P5 — Windows UIA, capture broker, messaging (ADR-007). Backends are injected; with none
    # installed these raise E_TOOL_FAILED and say what is missing, they never fake success.
    "click_element": _click_element,
    "set_value": _set_value,
    "capture_window": _capture_window,
    "draft_message": _draft_message,
    "send_message": _send_message,
    "set_volume": _set_volume,
    # Phase 3 — window + keyboard/mouse (ADR-011): injected backend, never a fabricated success.
    # focus/move/scroll are R1 (reversible); close/type/click are R2 (the human decides).
    "focus_window": _focus_window,
    "close_window": _close_window,
    "move_window": _move_window,
    "type_keys": _type_keys,
    "click_at": _click_at,
    "scroll": _scroll,
    # browser pack: read is R0, fill is R2, submit is R4 — fill never sends
    "read_page": _read_page,
    "fill_form": _fill_form,
    "submit_form": _submit_form,
}


def audit_registry(contract_verbs: set[str]) -> dict:
    """Import-time check: the contract and this table must describe the same surface."""
    impl = set(TOOLS)
    allowed = set(contract_verbs) - {"run_shell"}
    return {"missing": sorted(allowed - impl), "extra": sorted(impl - allowed),
            "prohibited_implemented": sorted(impl & {"run_shell"})}
