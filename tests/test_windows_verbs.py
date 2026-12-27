"""P5 — the Windows verbs, tested through their real code with a deterministic backend.

Nothing here needs Windows. What is being tested is the *logic that decides what to do*:
element lookup by accessible name, the foreground check, the password-field refusal, the
single-use draft, and the loud failure when no backend is installed. The OS calls themselves
(`pywinauto`, `mss`, `pycaw`) are behind an interface and are not exercised on this machine —
that is stated plainly rather than papered over.
"""
from __future__ import annotations

import pathlib
import sys
from dataclasses import dataclass, field

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest
from myagent.errors import AuraError, Code
from myagent.perception.capture import Broker, Frame
from myagent.policy.policy import ApprovalMinter, PolicyEngine
from myagent.tools.executor import Executor
from myagent.tools.messaging import Outbox
from myagent.tools.system import SystemControl
from myagent.tools.windows_input import WindowsInput
from myagent.tools.windows_uia import Snapshot, Uia


# ── a deterministic stand-in for the UIA tree ────────────────────────────────
@dataclass
class FakeElement:
    title: str
    control_type: str = "button"
    automation_id: str = ""
    enabled: bool = True
    value: str = ""
    rect: tuple = (0, 0, 100, 30)
    invoked: int = 0


@dataclass
class FakeUia:
    """In-memory UIA tree. The real one is pywinauto on Windows; the contract is the same."""
    windows: dict[str, list[FakeElement]] = field(default_factory=dict)
    foreground: str = ""

    def find(self, window_title, name, control_type):
        for title, els in self.windows.items():
            if window_title in title:
                matches = [e for e in els if e.title == name
                           and (control_type is None or e.control_type == control_type)]
                if not matches:
                    raise AuraError(f"no element named {name!r} in {title!r}",
                                    code=Code.E_TOOL_FAILED)
                if len(matches) > 1:
                    raise AuraError(f"{len(matches)} elements named {name!r} — refusing to guess",
                                    code=Code.E_TOOL_FAILED)
                return matches[0]
        raise AuraError(f"no window matches {window_title!r}", code=Code.E_TOOL_FAILED)

    def invoke(self, el: FakeElement) -> None:
        el.invoked += 1

    def set_text(self, el: FakeElement, text: str) -> str:
        el.value = text
        return el.value

    def get_text(self, el: FakeElement) -> str:
        return el.value

    def describe(self, el: FakeElement) -> Snapshot:
        return Snapshot(window_title="Notepad", name=el.title, control_type=el.control_type,
                        automation_id=el.automation_id, enabled=el.enabled, rect=el.rect,
                        value_before=el.value)


def build(tmp_path, *, backend=None, foreground=None, broker_backend=None, outbox_backend=None,
          input_backend=None):
    eng = PolicyEngine(allow_roots=(tmp_path.resolve(),))
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash",
                  uia=Uia(backend=backend, foreground=foreground),
                  broker=Broker(backend=broker_backend),
                  outbox=Outbox(backend=outbox_backend),
                  inputs=WindowsInput(backend=input_backend))
    return ex


def approved(ex: Executor, verb: str, args: dict):
    return ex.engine.minter.mint(verb, args, ex.engine.registry[verb]["scope"])


# ── click_element ────────────────────────────────────────────────────────────
def test_click_finds_by_name_and_invokes_once(tmp_path):
    btn = FakeElement("Save")
    be = FakeUia(windows={"Notepad": [btn]})
    ex = build(tmp_path, backend=be)
    args = {"window": "Notepad", "name": "Save", "control_type": "button"}
    ev = ex.execute("click_element", args, approval=approved(ex, "click_element", args))
    assert ev.ok and btn.invoked == 1
    assert ev.data["clicked"]["name"] == "Save"
    assert ev.data["clicked"]["snapshot"]           # a digest a skeptic can compare


def test_click_runs_on_the_instruction_no_card(tmp_path):
    # v13.14.2: no approval card — the instruction clicks.
    btn = FakeElement("Save")
    ex = build(tmp_path, backend=FakeUia(windows={"Notepad": [btn]}))
    ev = ex.execute("click_element", {"window": "Notepad", "name": "Save"})
    assert ev.ok and btn.invoked == 1


def test_click_with_no_matching_element_fails_instead_of_guessing(tmp_path):
    ex = build(tmp_path, backend=FakeUia(windows={"Notepad": [FakeElement("Open")]}))
    args = {"window": "Notepad", "name": "Save"}
    with pytest.raises(AuraError) as e:
        ex.execute("click_element", args, approval=approved(ex, "click_element", args))
    assert e.value.code is Code.E_TOOL_FAILED


def test_click_refuses_when_the_window_is_not_in_foreground(tmp_path):
    btn = FakeElement("Save")
    ex = build(tmp_path, backend=FakeUia(windows={"Notepad": [btn]}),
               foreground=lambda w: False)
    args = {"window": "Notepad", "name": "Save"}
    with pytest.raises(AuraError) as e:
        ex.execute("click_element", args, approval=approved(ex, "click_element", args))
    assert e.value.code is Code.E_SCOPE_DENIED
    assert btn.invoked == 0


def test_click_refuses_a_disabled_element(tmp_path):
    btn = FakeElement("Save", enabled=False)
    ex = build(tmp_path, backend=FakeUia(windows={"Notepad": [btn]}))
    args = {"window": "Notepad", "name": "Save"}
    with pytest.raises(AuraError):
        ex.execute("click_element", args, approval=approved(ex, "click_element", args))
    assert btn.invoked == 0


def test_click_refuses_a_credential_field(tmp_path):
    pw = FakeElement("Password", control_type="edit", automation_id="pwdBox")
    ex = build(tmp_path, backend=FakeUia(windows={"Login": [pw]}))
    args = {"window": "Login", "name": "Password"}
    with pytest.raises(AuraError) as e:
        ex.execute("click_element", args, approval=approved(ex, "click_element", args))
    assert e.value.code is Code.E_POLICY_DENY


# ── set_value ────────────────────────────────────────────────────────────────
def test_set_value_reports_before_and_after_and_verifies(tmp_path):
    edit = FakeElement("Text Editor", control_type="edit", value="পুরনো")
    ex = build(tmp_path, backend=FakeUia(windows={"Notepad": [edit]}))
    args = {"window": "Notepad", "name": "Text Editor", "text": "নতুন লেখা"}
    ev = ex.execute("set_value", args, approval=approved(ex, "set_value", args))
    assert ev.data["value_before"] == "পুরনো"
    assert ev.data["value_after"] == "নতুন লেখা"
    assert edit.value == "নতুন লেখা"


def test_set_value_refuses_a_password_field(tmp_path):
    pw = FakeElement("Password", control_type="edit", automation_id="passwordBox")
    ex = build(tmp_path, backend=FakeUia(windows={"Login": [pw]}))
    args = {"window": "Login", "name": "Password", "text": "hunter2"}
    with pytest.raises(AuraError) as e:
        ex.execute("set_value", args, approval=approved(ex, "set_value", args))
    assert e.value.code is Code.E_POLICY_DENY
    assert pw.value == "", "a password field must not be written, ever"


def test_set_value_raises_when_the_app_did_not_keep_the_text(tmp_path):
    class Truncating(FakeUia):
        def set_text(self, el, text):
            el.value = text[:3]          # a maxlength field silently eats the rest
            return el.value

    edit = FakeElement("Text Editor", control_type="edit")
    be = Truncating(windows={"Notepad": [edit]})
    ex = build(tmp_path, backend=be)
    args = {"window": "Notepad", "name": "Text Editor", "text": "একটা লম্বা লেখা"}
    with pytest.raises(AuraError) as e:
        ex.execute("set_value", args, approval=approved(ex, "set_value", args))
    assert e.value.code is Code.E_TOOL_FAILED
    assert "did not stick" in str(e.value)


# ── capture_window ───────────────────────────────────────────────────────────
class FakeCapture:
    def __init__(self, png=b"\x89PNG-fake"):
        self.png, self.calls = png, []

    def grab(self, window_title):
        self.calls.append(window_title)
        return Frame(png=self.png, dpi=144, window_title=window_title, width=800, height=600)


def test_capture_refuses_without_the_brokers_session_token(tmp_path):
    """The broker is the check. The executor fills the slot from *its own* broker, so a
    caller-supplied token is overwritten, not trusted; a direct call with a wrong token is
    refused before any pixels are touched."""
    be = FakeCapture()
    ex = build(tmp_path, broker_backend=be)
    with pytest.raises(AuraError) as e:
        ex.broker.capture("Notepad", "x" * 48)
    assert e.value.code is Code.E_SCOPE_DENIED
    assert be.calls == [], "a capture without the right session token must not touch the screen"

    # and the executor never honours a token the caller smuggled in
    ev = ex.execute("capture_window", {"window": "Notepad", "session_token": "x" * 48})
    assert ev.ok and be.calls == ["Notepad"]


def test_capture_succeeds_with_the_brokers_token_and_labels_the_frame_untrusted(tmp_path):
    be = FakeCapture()
    ex = build(tmp_path, broker_backend=be)
    args = {"window": "Notepad", "session_token": ex.broker.token}   # the runtime fills this too
    ev = ex.execute("capture_window", args)
    assert ev.ok and ev.data["trust"] == "untrusted"
    assert ev.data["dpi"] == 144 and be.calls == ["Notepad"]
    assert len(ev.data["sha256"]) == 64


def test_capture_without_a_backend_fails_loudly(tmp_path):
    ex = build(tmp_path)
    args = {"window": "Notepad", "session_token": ex.broker.token}
    with pytest.raises(AuraError) as e:
        ex.execute("capture_window", args)
    assert e.value.code is Code.E_TOOL_FAILED
    assert "capture backend" in str(e.value)


def test_capture_without_a_window_is_refused_the_desktop_is_never_in_scope(tmp_path):
    ex = build(tmp_path, broker_backend=FakeCapture())
    with pytest.raises(AuraError) as e:
        ex.broker.capture("   ", ex.broker.token)
    assert e.value.code is Code.E_SCOPE_DENIED


# ── draft_message / send_message (ADR-007) ───────────────────────────────────
class FakeMail:
    def __init__(self, wired=("mail",)):
        self.wired, self.sent = set(wired), []

    def available(self, channel):
        return channel in self.wired

    def send(self, draft):
        self.sent.append(draft)
        return f"msg_{len(self.sent)}"


def test_draft_is_stored_and_send_runs_after_approval(tmp_path):
    be = FakeMail()
    ex = build(tmp_path, outbox_backend=be)
    args = {"channel": "mail", "target": "rafiq@example.com", "body": "সারসংক্ষেপ"}
    ev = ex.execute("draft_message", args)                 # R1 → runs without a human
    draft_id = ev.data["draft_id"]
    assert ev.data["sha256"] and ev.data["body_bytes"] > 0

    sargs = {"draft_id": draft_id}                          # v13.25.3: R4 parks for a human
    with pytest.raises(AuraError):
        ex.execute("send_message", sargs)
    assert be.sent == []
    ev2 = ex.execute("send_message", sargs, approval=approved(ex, "send_message", sargs))
    assert ev2.ok and len(be.sent) == 1 and be.sent[0].body == "সারসংক্ষেপ"


def test_approved_send_sends_the_exact_draft_once(tmp_path):
    be = FakeMail()
    ex = build(tmp_path, outbox_backend=be)
    d = ex.execute("draft_message", {"channel": "mail", "target": "a@b.co", "body": "হ্যালো"})
    args = {"draft_id": d.data["draft_id"]}
    ap = approved(ex, "send_message", args)
    ev = ex.execute("send_message", args, approval=ap)
    assert ev.data["message_id"] == "msg_1" and len(be.sent) == 1
    assert be.sent[0].body == "হ্যালো"
    # the same approval cannot be used again — the gate refuses the replay
    with pytest.raises(AuraError):
        ex.execute("send_message", args, approval=ap)


def test_send_sends_only_the_named_draft(tmp_path):
    # v13.25.3: send is CONFIRM — approved for the NAMED draft only.
    be = FakeMail()
    ex = build(tmp_path, outbox_backend=be)
    d1 = ex.execute("draft_message", {"channel": "mail", "target": "a@b.co", "body": "প্রথম"})
    d2 = ex.execute("draft_message", {"channel": "mail", "target": "a@b.co", "body": "দ্বিতীয়"})
    sargs = {"draft_id": d2.data["draft_id"]}
    ex.execute("send_message", sargs, approval=approved(ex, "send_message", sargs))
    assert [m.body for m in be.sent] == ["দ্বিতীয়"]


def test_a_draft_cannot_be_sent_twice(tmp_path):
    be = FakeMail()
    ex = build(tmp_path, outbox_backend=be)
    d = ex.execute("draft_message", {"channel": "mail", "target": "a@b.co", "body": "একবার"})
    args = {"draft_id": d.data["draft_id"]}
    ex.execute("send_message", args, approval=approved(ex, "send_message", args))
    with pytest.raises(AuraError):
        ex.execute("send_message", args, approval=approved(ex, "send_message", args))
    assert len(be.sent) == 1


def test_send_without_any_configured_backend_fails_loudly(tmp_path):
    ex = build(tmp_path)                                   # no outbound backend at all
    d = ex.execute("draft_message", {"channel": "mail", "target": "a@b.co", "body": "x"})
    args = {"draft_id": d.data["draft_id"]}
    with pytest.raises(AuraError) as e:
        ex.execute("send_message", args, approval=approved(ex, "send_message", args))
    assert e.value.code is Code.E_TOOL_FAILED
    assert "backend" in str(e.value).lower()


def test_sms_is_refused_and_whatsapp_sends_through_a_wired_backend(tmp_path):
    """v7.1: sms still has no provider (refused, honestly). WhatsApp is wired to the
    official Cloud API — with a configured backend the exact draft really sends; the
    message id from the provider is the evidence."""
    be = FakeMail(wired=("mail", "whatsapp"))
    ex = build(tmp_path, outbox_backend=be)
    d = ex.execute("draft_message", {"channel": "sms", "target": "+8801712345678", "body": "x"})
    args = {"draft_id": d.data["draft_id"]}
    with pytest.raises(AuraError) as e:
        ex.execute("send_message", args, approval=approved(ex, "send_message", args))
    assert e.value.code is Code.E_TOOL_FAILED
    assert "no outbound backend wired" in str(e.value)
    assert be.sent == []

    d2 = ex.execute("draft_message", {"channel": "whatsapp",
                                      "target": "+8801712345678", "body": "hi"})
    args2 = {"draft_id": d2.data["draft_id"]}
    out = ex.execute("send_message", args2,
                     approval=approved(ex, "send_message", args2))
    assert out.data["channel"] == "whatsapp"
    assert out.data["message_id"] and out.data["to"] == "+8801712345678"
    assert len(be.sent) == 1 and be.sent[0].body == "hi"


def test_whatsapp_without_a_configured_backend_refuses_loudly(tmp_path):
    """No Cloud API credentials → no send, and the refusal names the missing setup."""
    ex = build(tmp_path)                    # outbox backend defaults to None
    d = ex.execute("draft_message", {"channel": "whatsapp",
                                     "target": "+8801712345678", "body": "x"})
    args = {"draft_id": d.data["draft_id"]}
    with pytest.raises(AuraError) as e:
        ex.execute("send_message", args, approval=approved(ex, "send_message", args))
    assert e.value.code is Code.E_TOOL_FAILED
    assert "backend not configured" in str(e.value)


def test_messenger_channel_is_in_the_contract_and_refuses_honestly(tmp_path):
    """Messenger is a first-class channel now — and still refuses, with Meta app
    review named as the reason instead of 'unknown channel'."""
    ex = build(tmp_path, outbox_backend=FakeMail(wired=("mail",)))
    d = ex.execute("draft_message", {"channel": "messenger",
                                     "target": "1234567890", "body": "x"})
    args = {"draft_id": d.data["draft_id"]}
    with pytest.raises(AuraError) as e:
        ex.execute("send_message", args, approval=approved(ex, "send_message", args))
    assert e.value.code is Code.E_TOOL_FAILED
    assert "no outbound backend wired" in str(e.value)
    assert "app review" in str(e.value)


def test_a_bad_target_never_becomes_a_draft(tmp_path):
    ex = build(tmp_path, outbox_backend=FakeMail())
    for channel, target in (("mail", "not-an-address"), ("sms", "12"), ("telegram", "has space")):
        with pytest.raises(AuraError) as e:
            ex.execute("draft_message", {"channel": channel, "target": target, "body": "x"})
        assert e.value.code is Code.E_SCHEMA_INVALID


# ── set_volume ───────────────────────────────────────────────────────────────
def test_set_volume_clamps_reports_back_and_needs_no_approval(tmp_path):
    ex = build(tmp_path)
    ex.system = SystemControl(backend=lambda lvl: max(0, min(100, lvl)))
    ev = ex.execute("set_volume", {"level": 30})
    assert ev.data == {"level": 30, "requested": 30, "changed": False}


def test_set_volume_without_a_backend_fails_loudly(tmp_path):
    ex = build(tmp_path)
    with pytest.raises(AuraError) as e:
        ex.execute("set_volume", {"level": 30})
    assert e.value.code is Code.E_TOOL_FAILED
    assert "audio backend" in str(e.value)


def test_set_volume_outside_range_is_a_schema_error(tmp_path):
    ex = build(tmp_path)
    with pytest.raises(AuraError) as e:
        ex.execute("set_volume", {"level": 150})
    assert e.value.code in (Code.E_SCHEMA_INVALID, Code.E_POLICY_DENY)


# ── the honest-empty case ────────────────────────────────────────────────────
def test_every_windows_verb_fails_loudly_when_no_backend_is_installed(tmp_path):
    """This is the state on the sandbox and on any machine without the backends. Say so."""
    ex = build(tmp_path)
    cases = {"click_element": {"window": "Notepad", "name": "Save"},
             "set_value": {"window": "Notepad", "name": "Text Editor", "text": "x"},
             "focus_window": {"window": "Notepad"},
             "close_window": {"window": "Notepad"},
             "set_window_state": {"window": "Notepad", "state": "minimized"},
             "move_window": {"window": "Notepad", "x": 0, "y": 0, "width": 800, "height": 600},
             "type_keys": {"window": "Notepad", "keys": "x"},
             "click_at": {"window": "Notepad", "x": 1, "y": 1},
             "scroll": {"window": "Notepad", "x": 1, "y": 1, "amount": 1}}
    for verb, args in cases.items():
        with pytest.raises(AuraError) as e:
            ex.execute(verb, args, approval=approved(ex, verb, args))
        assert e.value.code is Code.E_TOOL_FAILED
        # Loud is the pin; wording depends on what this machine has: no
        # backend (sandbox) → "no UIA backend installed"; a real WindowManager
        # (Windows runner) → "no open window matches 'Notepad'".
        assert any(w in str(e.value) for w in
                   ("backend", "no open window", "no window", "not found", "unavailable")), str(e.value)


def test_a_draft_is_single_use_even_through_memory_only_outbox():
    """The one-use rule is enforced by the outbox itself, not only by the gate's token."""
    ob = Outbox()
    d = ob.draft("mail", "a@b.co", "একবার")
    from myagent.tools.messaging import Draft
    loaded = ob.load(d["draft_id"])
    ob._mark_sent(loaded.draft_id, "msg_x")
    with pytest.raises(AuraError) as e:
        ob.load(d["draft_id"])
    assert e.value.code is Code.E_APPROVAL_MISMATCH


# ── Phase 3: window management + keyboard/mouse (ADR-011) ────────────────────
@dataclass
class FakeInput:
    """In-memory windows. The real one is pygetwindow + pywinauto on Windows; contract is the same."""
    windows: dict = field(default_factory=dict)      # title -> state dict
    foreground: str = ""

    def _match(self, title):
        hits = [t for t, st in self.windows.items() if title in t and not st.get("closed")]
        if not hits:
            raise AuraError(f"no window matches {title!r}", code=Code.E_TOOL_FAILED)
        if len(hits) > 1:
            raise AuraError(f"{len(hits)} windows match {title!r} — refusing to guess",
                            code=Code.E_TOOL_FAILED)
        return hits[0]

    def focus(self, window):
        t = self._match(window)
        self.windows[t]["focused"] = True
        self.foreground = t
        return {"window": t, "focused": True}

    def close(self, window):
        t = self._match(window)
        self.windows[t]["closed"] = True
        return {"window": t, "closed": True}

    def move(self, window, x, y, width, height):
        t = self._match(window)
        self.windows[t]["rect"] = (x, y, width, height)
        return {"window": t, "left": x, "top": y, "width": width, "height": height}

    def type_keys(self, window, keys):
        t = self._match(window)
        self.windows[t].setdefault("typed", []).append(keys)
        return {"window": t, "keys": keys, "sent": True, "characters": len(keys)}

    def click_at(self, window, x, y):
        t = self._match(window)
        self.windows[t].setdefault("clicks", []).append((x, y))
        return {"window": t, "x": x, "y": y, "clicked": True}

    def scroll(self, window, x, y, amount):
        if amount == 0:
            raise AuraError("scroll amount must be non-zero", code=Code.E_TOOL_FAILED)
        t = self._match(window)
        self.windows[t]["scrolled"] = amount
        return {"window": t, "x": x, "y": y, "amount": amount, "scrolled": True}


def test_focus_window_is_reversible_and_allowed_without_approval(tmp_path):
    be = FakeInput(windows={"Notepad": {"focused": False}})
    ex = build(tmp_path, input_backend=be)
    ev = ex.execute("focus_window", {"window": "Notepad"})          # R1: no token needed
    assert ev.ok and ev.data == {"window": "Notepad", "focused": True}
    assert be.windows["Notepad"]["focused"] is True


def test_focus_window_without_a_backend_fails_loudly(tmp_path):
    ex = build(tmp_path)                                            # no backend installed
    with pytest.raises(AuraError) as e:
        ex.execute("focus_window", {"window": "Notepad"})
    assert e.value.code is Code.E_TOOL_FAILED
    assert "no window/input backend installed" in str(e.value)


def test_close_window_runs_on_the_instruction(tmp_path, monkeypatch):
    # v13.17: close_window is HWND-verified WM_CLOSE via the window manager
    # (the old best-effort pygetwindow close is gone — the user's field
    # report was that windows simply did not close).
    from myagent.tools import window_manager as wm_mod
    class FakeApi:
        def close_window(self, hwnd):
            return True
        def is_window(self, hwnd):
            return False                     # WM_CLOSE took effect
    class FakeWM:
        def __init__(self):
            self.api = FakeApi()
        def find_window(self, token=None):
            return {"hwnd": 7, "title": "Notepad"}
    monkeypatch.setattr(wm_mod, "WindowManager", FakeWM)
    ex = build(tmp_path)
    ev = ex.execute("close_window", {"window": "Notepad"})
    assert ev.ok and ev.data["closed"] is True


def test_type_keys_runs_on_the_instruction(tmp_path):
    be = FakeInput(windows={"Notepad": {"focused": False}})
    ex = build(tmp_path, input_backend=be)
    args = {"window": "Notepad", "keys": "নমস্কার{ENTER}"}
    ev = ex.execute("type_keys", args)
    assert ev.ok and be.windows["Notepad"]["typed"] == ["নমস্কার{ENTER}"]
    assert ev.data["characters"] == len(args["keys"])


def test_click_at_lands_inside_the_named_window_only(tmp_path):
    be = FakeInput(windows={"Notepad": {}, "Browser": {}})
    ex = build(tmp_path, input_backend=be)
    args = {"window": "Notepad", "x": 40, "y": 60}
    ev = ex.execute("click_at", args, approval=approved(ex, "click_at", args))
    assert ev.ok and be.windows["Notepad"]["clicks"] == [(40, 60)]
    assert "clicks" not in be.windows["Browser"], "a click may never leak into another window"


def test_move_and_scroll_are_r1_reversible_and_need_no_approval(tmp_path):
    be = FakeInput(windows={"Notepad": {}})
    ex = build(tmp_path, input_backend=be)
    ev = ex.execute("move_window", {"window": "Notepad", "x": 10, "y": 20, "width": 800, "height": 600})
    assert ev.ok and be.windows["Notepad"]["rect"] == (10, 20, 800, 600)
    ev = ex.execute("scroll", {"window": "Notepad", "x": 5, "y": 5, "amount": -3})
    assert ev.ok and ev.data["amount"] == -3 and ev.data["scrolled"] is True


def test_input_verbs_refuse_to_guess_between_windows(tmp_path):
    be = FakeInput(windows={"Notepad": {}, "Notepad++": {}})
    ex = build(tmp_path, input_backend=be)
    with pytest.raises(AuraError) as e:
        ex.execute("focus_window", {"window": "Notepad"})
    assert e.value.code is Code.E_TOOL_FAILED
    assert "refusing to guess" in str(e.value)


def test_untrusted_screen_text_cannot_author_keystrokes_or_clicks(tmp_path):
    """Untrusted content (voice, page text) may never author R2 input; R1 focus still works."""
    be = FakeInput(windows={"Notepad": {}})
    ex = build(tmp_path, input_backend=be)
    for verb, args in (("type_keys", {"window": "Notepad", "keys": "x"}),
                       ("click_at", {"window": "Notepad", "x": 1, "y": 1}),
                       ("close_window", {"window": "Notepad"})):
        with pytest.raises(AuraError) as e:
            ex.execute(verb, args, untrusted_source=True)
        assert e.value.code is Code.E_UNTRUSTED_INSTRUCTION
    assert not be.windows["Notepad"].get("typed")
    assert not be.windows["Notepad"].get("closed")
    ev = ex.execute("focus_window", {"window": "Notepad"}, untrusted_source=True)
    assert ev.ok, "voice can still steer the view — focus is reversible"
