"""P5 — the only thing that ever touches the user's machine.

Every call to `execute()` starts by asking the gate. There is no path into a tool that
skips `PolicyEngine.decide`, and no tool is registered here by importing it: the
`TOOLS` table below is checked against the contract at import time, so adding a capability
means editing the contract, not sneaking in a function.

Evidence, not vibes: every success carries a shape that a skeptic can re-check
(path + sha256, message_id, element snapshot, before/after value).
"""
from __future__ import annotations

import logging

log = logging.getLogger("aura.executor")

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


#: P0.1 FIX 1 — the verbs whose success has TWO facts (launch vs foreground).
_WINDOW_VERBS = frozenset({"open_app", "open_url", "open_windows_settings",
                           "play_youtube", "open_folder"})


def _launch_fact(verb: str, data: dict) -> bool:
    """Did the OS actually accept this launch? (process_started /
    shell_accepted / opened — the launcher's own facts, kept separate from
    the WINDOW's foreground verdict, which lives in `activation`.)"""
    if verb == "open_app":
        return data.get("launched") is True
    if verb == "open_folder":
        return data.get("opened") is True
    return data.get("shell_accepted") is True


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
    brightness: Any = None     # v9.9 BrightnessControl (brightness.py) — same honesty rule
    # v7.7: the memory store (only the runtime attaches it) — remember/forget
    # fail loudly without it; secrets are refused inside MemoryManager.
    memory: Any = None
    # v7.1 backends — None means "not installed here" and every verb below fails
    # loudly at use time with that exact reason (same honesty rule as `system`).
    launcher: Any = None       # AppLauncher (apps.py) — open_app / ms-settings door
    status: Any = None         # StatusProbe (status.py) — get_system_status
    radio: Any = None          # RadioControl (radio.py) — Wi-Fi / Bluetooth switches
    contacts: Any = None       # ContactBook (contacts.py) — None → AURA_HOME file
    research: Any = None       # WebResearcher (research/) — None → env-seamed provider
    weather: Any = None        # WeatherProbe (weather.py) — None → loud failure at use
    screen: Any = None         # ScreenCapture (screen.py) — None → loud failure at use
    ocr: Any = None            # OcrBackend.read(png)->str (perception/ocr) — scan text
    tabview: Any = None        # TabView (tabview.py) — Aura's own readable browser tabs
    router: Any = None         # Router (providers/router.py) — screenshot explanation (R2)
    vision_control: Any = None  # v13.0 VisionControl (vision_control.py) — see the screen, then click/type (R2)
    cue: Any = None             # v13.12 Computer Use Engine (computer_use.py) — capture → analyze → find → click → verify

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
        ok, verified, note = True, True, ""
        if verb in _WINDOW_VERBS and isinstance(data, dict):
            # P0.1 FIX 1 — honest evidence for window verbs. A process
            # starting is NOT a window becoming visible/foreground, so the
            # old unconditional ok=True/verified=True is replaced by two
            # separate facts the evidence now always distinguishes:
            #   launch_ok     — the OS accepted the launch (process started /
            #                   shell accepted the URI). This decides `ok`.
            #   foreground_ok — the WindowManager VERIFIED the window is the
            #                   foreground one. This decides `verified`.
            # A blocked foreground therefore never reads as a verified
            # success, and a successful launch is never rewritten as a
            # failed launch. Non-window verbs are untouched.
            act = data.get("activation")
            launch_ok = _launch_fact(verb, data)
            fg_ok = isinstance(act, dict) and act.get("success") is True
            data = {**data, "launch_ok": bool(launch_ok),
                    "foreground_ok": bool(fg_ok)}
            ok = bool(launch_ok)
            if isinstance(act, dict):
                verified = bool(fg_ok)
                if not fg_ok:
                    note = str(act.get("note")
                               or "the window was opened, but bringing it to "
                                  "the foreground was not verified")[:300]
            elif data.get("managed") is True:
                # AURA's own managed browser tab: the visible tab IS the
                # evidence (no WindowManager activation applies to it).
                verified = True
            else:
                # No activation verdict came back at all — foreground is
                # UNVERIFIED, and unverified is never reported as success.
                verified = False
                note = "foreground activation was not verified"
        ev = Evidence(verb=verb, ok=ok, data=data,
                      ms=int((time.perf_counter() - t0) * 1000),
                      verified=verified, note=note)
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
    """v7.1: really launches. Allow-list key only — the path comes from the list,
    never from the caller, and the evidence carries the OS's own pid + window title.
    v7.9.2: an optional `profile` names the browser profile to open into (chrome/
    edge/firefox) — resolved against the browser's own Local State, never guessed."""
    from .apps import AppLauncher, browser_profile_arg, resolve_app
    spec = resolve_app(a["exe_id"])       # allow-list only: never a raw command line
    profile = str(a.get("profile") or "").strip()
    if profile:
        # resolve the name BEFORE anything launches: a missing profile is a refusal
        # that lists the names that exist — never a silent launch into "Default".
        spec = {**spec, "profile": profile,
                "profile_args": browser_profile_arg(a["exe_id"], profile)}
    launcher = ex.launcher if ex.launcher is not None else AppLauncher()
    return launcher.launch(a["exe_id"], spec)


def _open_folder(ex: Executor, a: dict) -> dict:
    """v13.12 P0 (spec §5F): File Explorer AT a real directory — 'Open
    Downloads' opens the actual Explorer window at that folder. The path is
    resolved and existence-checked first (known name → the real user profile
    folder), then the launcher opens it argv-only and the central
    WindowManager brings the window to the front with a verified verdict."""
    from .apps import AppLauncher, resolve_folder
    resolved = resolve_folder(a["path"])   # existing directory, or a loud refusal
    launcher = ex.launcher if ex.launcher is not None else AppLauncher()
    out = launcher.open_folder(resolved)
    return {"folder": a["path"], **out}


def _open_url(ex: Executor, a: dict) -> dict:
    """Open a website. v13.11 default: **the system browser — the user's own
    default Chrome** (the user's directive 2026-12-24: "নিজস্ব ব্রাউজারটা বাদ
    দেওয়া উচিত … আমার যে ক্রোম ব্রাউজার আছে ডিফর যেটা সে সবসময় ওইটার ভিতরে
    কাজ করবে" — AURA's own browser window is gone from this path; links open
    in the browser the user already uses, instantly, with their own profile).
    managed:true opts into AURA's own visible browser (its tab text can be read
    later) — used by read-page flows, never the default. When the owned browser
    is unavailable the system browser opens WITH an honest fallback note.

    The scheme check runs before any backend: only http/https ever reaches
    anything that launches; `file:`, `javascript:` and friends are E_SCHEMA_INVALID.
    """
    from .apps import AppLauncher, validate_web_url
    url = validate_web_url(a["url"])
    if a.get("managed", False):
        from ..net import classify_network_error
        last_exc: Exception | None = None
        for attempt in (1, 2):        # v9.8 — one retry: cold browser + slow network
            try:
                from .tabview import TabView
                tv = ex.tabview if ex.tabview is not None else TabView()
                ex.tabview = tv
                out = tv.open(url)
                return {"url": url, "managed": True, "backend": "aura-browser",
                        "shell_accepted": True, **out}
            except Exception as exc:
                last_exc = exc
        launcher = ex.launcher if ex.launcher is not None else AppLauncher()
        out = launcher.start_uri(url)
        why = classify_network_error(last_exc) if last_exc else "unknown"
        return {"url": url, "managed": False, "backend": "system",
                "fallback_note": f"The AURA browser could not start ({why}) — "
                                 f"the link was opened in the system browser instead.",
                "network_reason": why,
                **out}
    launcher = ex.launcher if ex.launcher is not None else AppLauncher()
    out = launcher.start_uri(url)
    return {"url": url, "managed": False, **out}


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


# ── v7.1: volume get/mute, status, settings, radios, research, contacts ──────
# Same honesty rule everywhere: injected backend or E_TOOL_FAILED naming what is
# missing. Evidence comes back from the OS (or the live provider), never echoed.
def _set_mute(ex: Executor, a: dict) -> dict:
    from .system import SystemControl
    ctl = ex.system if ex.system is not None else SystemControl()
    return ctl.set_mute(bool(a["muted"]))


def _get_volume(ex: Executor, a: dict) -> dict:
    from .system import SystemControl
    ctl = ex.system if ex.system is not None else SystemControl()
    return ctl.get_volume()


def _get_system_status(ex: Executor, a: dict) -> dict:
    from .status import StatusProbe
    probe = ex.status if ex.status is not None else StatusProbe()
    return probe.snapshot()


def _open_windows_settings(ex: Executor, a: dict) -> dict:
    from .apps import AppLauncher
    from .status import settings_uri
    section = a.get("section")            # None/"" → Settings home, still a real request
    uri = settings_uri(section)           # fixed map, no caller-built strings
    launcher = ex.launcher if ex.launcher is not None else AppLauncher()
    out = launcher.start_uri(uri)
    return {"section": section, "uri": uri, **out}


def _set_wifi_state(ex: Executor, a: dict) -> dict:
    from .radio import RadioControl
    ctl = ex.radio if ex.radio is not None else RadioControl()
    return ctl.set_state("wifi", bool(a["enabled"]))


def _set_bluetooth_state(ex: Executor, a: dict) -> dict:
    from .radio import RadioControl
    ctl = ex.radio if ex.radio is not None else RadioControl()
    return ctl.set_state("bluetooth", bool(a["enabled"]))


def _research_default_max_results() -> int:
    """v13.6 — the Settings → Providers "Research max results" knob existed but
    nothing ever read it (dead knob). It now drives the verbs' default; an
    explicit arg still wins, and a broken value falls back to 8."""
    from ..providers.router import provider_config
    try:
        research = provider_config().get("research")
        value = research.get("maxResults") if isinstance(research, dict) else None
        return max(1, min(int(value), 20)) if value is not None else 8
    except (TypeError, ValueError):
        return 8


def _search_web(ex: Executor, a: dict) -> dict:
    from ..research import WebResearcher
    researcher = ex.research if ex.research is not None else WebResearcher()
    return researcher.search_web(a["query"],
                                 max_results=int(a.get("max_results", _research_default_max_results())))


def _get_latest_news(ex: Executor, a: dict) -> dict:
    from ..research import WebResearcher
    researcher = ex.research if ex.research is not None else WebResearcher()
    # the contract's slot for news is `topic` (2..120), not `query`
    return researcher.get_latest_news(a["topic"],
                                      max_results=int(a.get("max_results", _research_default_max_results())))


def _search_contact(ex: Executor, a: dict) -> dict:
    from .contacts import ContactBook
    book = ex.contacts if ex.contacts is not None else ContactBook()
    return book.search(a["name"], platform=a.get("platform"))


def _set_volume(ex: Executor, a: dict) -> dict:
    from .system import SystemControl
    ctl = ex.system if ex.system is not None else SystemControl()
    return ctl.set_volume(int(a["level"]))


def _set_brightness(ex: Executor, a: dict) -> dict:
    """v9.9 — screen brightness: absolute level OR relative delta, never both.
    The field bug ("britness kamao" → E_TIMEOUT) existed because this verb did
    not exist at all; brightness is a local change like the volume and must not
    need the cloud model."""
    from .brightness import BrightnessControl
    ctl = ex.brightness if ex.brightness is not None else BrightnessControl()
    return ctl.set_brightness(level=a.get("level"), delta=a.get("delta"))


def _adjust_volume(ex: Executor, a: dict) -> dict:
    from .system import SystemControl
    ctl = ex.system if ex.system is not None else SystemControl()
    return ctl.adjust_volume(int(a["delta"]))


def _system_doctor(ex: Executor, a: dict) -> dict:
    from .doctor import doctor_report
    return doctor_report(ex, getattr(ex, "router", None))


def _play_youtube(ex: Executor, a: dict) -> dict:
    """One-shot YouTube play — v13.11: it opens in **the user's own default
    browser** (their Chrome), same routing truth as open_url's new default.
    The song URL itself is opened directly, so the player starts on its own."""
    from .media import MediaLauncher

    class _SystemFirstLauncher:
        """start_uri() adapter: always the system browser (the user's Chrome)."""

        def __init__(self, ex: Executor):
            self.ex = ex

        def start_uri(self, url: str) -> dict:
            return _open_url(self.ex, {"url": url, "managed": False})

    out = MediaLauncher(researcher=ex.research,
                        launcher=_SystemFirstLauncher(ex)).play_youtube(
                            a["query"], index=a.get("index"))
    # v13.0 — confirm the playback when possible: the started video's title (or
    # its watch URL) showing up in a real managed tab is evidence the player
    # opened on the right song. v13.11 — the system browser has no tabs we can
    # read, so the fallback evidence is the FOREGROUND window title after the
    # launch: Chrome shows "<video title> - YouTube - Google Chrome" for the
    # tab it just opened. Either way the reply is honest when nothing matches.
    confirmed = False
    tab_title = ""
    try:
        tabs = ex.tabview.list() if ex.tabview is not None else []
        want_title = str(out.get("title") or "")
        want_url = str(out.get("url") or "")
        tokens = [w.casefold() for w in want_title.split() if len(w) >= 4]
        for tab in tabs:
            title = str(tab.get("title", ""))
            url = str(tab.get("url", ""))
            low = title.casefold()
            if (want_url and want_url in url) or (tokens and any(w in low for w in tokens)):
                confirmed = True
                tab_title = title
                break
        if not confirmed and (tokens or want_url):
            import time as _time
            _time.sleep(1.5)            # the window needs a moment to focus
            from ..perception.events import windows_foreground
            fg = str(windows_foreground() or "")
            low_fg = fg.casefold()
            if fg and (("youtube" in low_fg and tokens and any(w in low_fg for w in tokens))
                       or (want_url and want_url in fg)):
                confirmed = True
                tab_title = fg
    except Exception:            # noqa: BLE001 — confirmation is best-effort, the play already ran
        confirmed = False
    out["playing_confirmed"] = confirmed
    if confirmed:
        out["playing_tab_title"] = tab_title
    else:
        out["playback_note"] = ("the player was started; playback could not be confirmed "
                                "from the browser tabs yet (the page may still be loading)")
    return out


def _list_browser_tabs(ex: Executor, a: dict) -> dict:
    out = dict(ex.uia.list_tabs(a.get("window")))
    if ex.tabview is not None:
        aura = ex.tabview.list()
        if aura:
            out["aura_tabs"] = aura
    return out


def _get_weather(ex: Executor, a: dict) -> dict:
    from .weather import WeatherProbe
    probe = ex.weather if ex.weather is not None else WeatherProbe()
    return probe.get_weather(a.get("location"))


def _media_control(ex: Executor, a: dict) -> dict:
    action = str(a.get("action", ""))
    if action not in {"play_pause", "next", "previous", "stop"}:
        raise ToolFailed(f"unknown media action {action!r} — use play_pause/next/previous/stop")
    out = ex.inputs.media(action)          # raises ToolFailed without a Windows backend
    return {"action": action, **out}


def _close_browser_tab(ex: Executor, a: dict) -> dict:
    from .tabview import TabView
    tv = ex.tabview if ex.tabview is not None else TabView()
    ex.tabview = tv
    return tv.close(str(a.get("tab", "")))


def _switch_browser_tab(ex: Executor, a: dict) -> dict:
    window = str(a.get("window", "")).strip()
    if not window:
        raise ToolFailed("switch_browser_tab needs a window name")
    direction = str(a.get("direction") or "next")
    if direction not in {"next", "previous"}:
        raise ToolFailed(f"unknown direction {direction!r} — use next/previous")
    # v9.3 — AURA's own tabs first: `window` doubles as a managed-tab ref (id,
    # title substring, or 'current'). The keyboard path below stays for the
    # user's own browser windows and is exactly what the tests pin.
    try:
        from .tabview import TabView
        tv = ex.tabview if ex.tabview is not None else TabView()
        ex.tabview = tv
        if tv.list():
            out = tv.activate(window)
            return {"window": window, "direction": direction,
                    "keys": "managed:activate", "switched": True, **out}
    except ToolFailed:
        pass
    keys = "^+{TAB}" if direction == "previous" else "^{TAB}"
    ex.inputs.focus(window)                # loud without a backend
    ex.inputs.type_keys(window, keys)
    return {"window": window, "direction": direction, "keys": keys, "switched": True}


def _recall_memory(ex: Executor, a: dict) -> dict:
    """Search what the user saved — read-only; an honest empty result is a real answer."""
    query = (a.get("query") or "").strip()
    if not 2 <= len(query) <= 200:
        raise ToolFailed("recall_memory query must be 2..200 characters")
    mem = ex.memory
    if mem is None:
        raise ToolFailed("memory layer not available in this session")
    rows = mem.search(query, limit=5) or mem.recall(query, limit=5)
    return {"query": query, "count": len(rows),
            "rows": [{"id": r.get("id", ""), "kind": r.get("kind", "fact"),
                      "text": r.get("text", "")} for r in rows]}


def _remember_memory(ex: Executor, a: dict) -> dict:
    mem = ex.memory
    if mem is None:
        raise ToolFailed("memory store not attached (E_NO_BACKEND) — nothing was saved")
    text = str(a.get("text", "")).strip()
    kind = str(a.get("kind") or "fact")
    try:
        mid = mem.remember(text, kind=kind, consent=True)   # consent = the user's explicit "remember this"
    except AuraError as exc:
        raise ToolFailed(str(exc)) from exc
    return {"memory_id": mid, "text": text, "kind": kind, "saved": True}


def _forget_memory(ex: Executor, a: dict) -> dict:
    mem = ex.memory
    if mem is None:
        raise ToolFailed("memory store not attached (E_NO_BACKEND) — nothing was forgotten")
    query = str(a.get("query", "")).strip()
    matches = mem.search(query, limit=5)
    if not matches:
        raise ToolFailed(f"no memory matched {query!r} — nothing was forgotten")
    if len(matches) > 1:
        sample = "; ".join(m["text"][:40] for m in matches[:3])
        raise ToolFailed(f"{len(matches)} memories match ({sample}) — say which one to forget")
    target = matches[0]
    ok = mem.forget(target["id"], consent=True)
    return {"forgotten": bool(ok), "memory_id": target["id"], "text": target["text"]}


def _list_wifi_networks(ex: Executor, a: dict) -> dict:
    return ex.radio.list_networks()


def _connect_wifi(ex: Executor, a: dict) -> dict:
    return ex.radio.connect(a["ssid"])


def _default_ocr() -> Any:
    """The real Windows OCR behind the same protocol, or None (degrade, never fake)."""
    try:
        from ..perception.ocr import WindowsOcrBackend
        return WindowsOcrBackend()
    except Exception:                       # pragma: no cover - import availability
        return None


def _take_screenshot(ex: Executor, a: dict) -> dict:
    from .screen import ScreenCapture
    cap = ex.screen if ex.screen is not None else ScreenCapture()
    out = cap.take_screenshot()
    # v9 (reference `screen.ocr` port): the scan itself carries the text — instant,
    # no AI provider, always labelled untrusted. Best effort: a machine without
    # an OCR backend simply returns the PNG as before.
    reader = ex.ocr if ex.ocr is not None else _default_ocr()
    if reader is not None:
        ocr_error = ""
        try:
            import pathlib as _pl
            text = (reader.read(_pl.Path(out["path"]).read_bytes()) or "").strip()
        except Exception as exc:  # noqa: BLE001 — named, never silent
            text = ""
            ocr_error = f"{type(exc).__name__}: {exc}"[:200]
            log.warning("screenshot OCR failed: %s", ocr_error)
        if text:
            out["text"] = text[:8000]
            out["text_trust"] = "untrusted"
            out["message"] = "Text read from the screenshot is below."
        elif ocr_error:
            # v13.10 field fix: the old code swallowed every OCR failure into a
            # silent "" and the reply showed a bare file path — the user could
            # not tell "the screen has no text" from "reading the screen broke".
            out["message"] = ("The screenshot was taken, but its text could not be "
                              f"read ({ocr_error}).")
        else:
            out["message"] = "The screenshot was taken — no readable text was found on it."
    return out


def _record_screen(ex: Executor, a: dict) -> dict:
    from .screen import ScreenCapture
    cap = ex.screen if ex.screen is not None else ScreenCapture()
    return cap.record_screen(int(a["seconds"]))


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
    """v7.4: a real URL fetches page text as always. Anything else — "current",
    a tab id like "tab-2", a title fragment — is read from **Aura's own browser**
    tab list (tabview). Text from a page is untrusted evidence, never a plan."""
    ref = (a.get("url") or "").strip()
    if ref.lower().startswith(("http://", "https://", "about:")):
        return ex.browser.read_page(ref)
    if ex.tabview is None:
        from .tabview import TabView
        ex.tabview = TabView()
    return ex.tabview.read_text(ref)


def _explain_screenshot(ex: Executor, a: dict) -> dict:
    """R2: describe a screenshot with the configured AI. Fresh capture when no
    path is given. The pixels leave the machine ONLY here, ONLY after the user's
    approval card, and only if the path is a .png under AURA_HOME (no arbitrary
    file ever reaches the provider). The description is labelled AI-generated."""
    import pathlib as _pl
    home = _pl.Path(os.environ.get("AURA_HOME", _pl.Path.home() / ".aura")).resolve()
    path = (a.get("path") or "").strip()
    if path:
        p = _pl.Path(path).resolve()
        if p.suffix.lower() != ".png":
            raise AuraError("explain_screenshot path must be a .png file",
                            code=Code.E_SCHEMA_INVALID)
        if not str(p).startswith(str(home)):
            raise AuraError("explain_screenshot only reads .png files under AURA_HOME",
                            code=Code.E_SCHEMA_INVALID)
        if not p.is_file():
            raise ToolFailed(f"File not found: {p}")
        png = p.read_bytes()
    else:
        from .screen import ScreenCapture
        cap = ex.screen if ex.screen is not None else ScreenCapture()
        shot = cap.take_screenshot()
        p = _pl.Path(shot["path"])
        png = p.read_bytes()
    if len(png) > 8_000_000:
        raise ToolFailed("The screenshot is too large (over 8 MB) — it could not be sent to the AI")
    if ex.router is None:
        # v13.5 field fix: the old text named environment variables — dev-speak
        # the user could never act on. Say what to do in the product instead.
        raise ToolFailed(
            "No AI provider is configured — screen reading needs a Gemini or "
            "OpenRouter API key. Add one in Settings → Providers, then try again.")
    prompt = ("Briefly describe what is on this screenshot, in the user's language "
              "(under 100 words). Say only what is actually visible; do not guess.")
    desc = ex.router.describe_image(png, prompt)
    return {
        "description": str(desc).strip(),
        "path": str(p),
        "label": "AI-generated description — small errors are possible",
    }


def _fill_form(ex: Executor, a: dict) -> dict:
    return ex.browser.fill_form(a["selector"], dict(a["values"]))


def _submit_form(ex: Executor, a: dict) -> dict:
    return ex.browser.submit_form(a["form_id"])


def _require_vision_control(ex: Executor):
    if ex.vision_control is None:
        raise ToolFailed(
            "vision-based screen control is not installed here — it needs Windows "
            "(capture + mouse/keyboard) and a vision-capable AI provider")
    return ex.vision_control


def _screen_click(ex: Executor, a: dict) -> dict:
    """R2: look at the screen with the configured AI, find what the user described,
    click its center. The pixels leave the machine only for this one vision call,
    only after the user's approval card. Not found = a loud failure, never a guess."""
    return _require_vision_control(ex).click_target(a["target"])


def _screen_type(ex: Executor, a: dict) -> dict:
    """R2: type text into the focused control — or click the described target first,
    then type. Same approval + vision rules as screen_click."""
    return _require_vision_control(ex).type_text(a["text"], a.get("target"))


# ── v13.12 — the Computer Use Engine (the user's spec): capture → analyze →
# find → click → verify. `capture_screen` shares take_screenshot's handler
# (same backend, same evidence keys); the rest need the injected engine and
# fail honestly when it is absent — never a fabricated screen result.
def _require_cue(ex: Executor):
    if ex.cue is None:
        raise ToolFailed(
            "the Computer Use Engine is not available (needs Windows: screen "
            "capture, OCR and UIA backends) — nothing was read or clicked")
    return ex.cue


def _capture_screen(ex: Executor, a: dict) -> dict:
    return _take_screenshot(ex, a)


def _analyze_screen(ex: Executor, a: dict) -> dict:
    return _require_cue(ex).analyze(a.get("window"))


def _find_ui_element(ex: Executor, a: dict) -> dict:
    return _require_cue(ex).find(a["name"], a.get("window"), a.get("control_type"))


def _click_ui_element(ex: Executor, a: dict) -> dict:
    return _require_cue(ex).click(a["name"], a.get("window"), a.get("control_type"))


def _verify_action(ex: Executor, a: dict) -> dict:
    return _require_cue(ex).verify(
        expect_text=a.get("expect_text"),
        expect_element=a.get("expect_element"),
        expect_gone=a.get("expect_gone"),
        window=a.get("window"),
    )


TOOLS: dict[str, Callable[[Executor, dict], dict]] = {
    "read_file": _read_file,
    "write_file": _write_file,
    "trash": _trash,
    "open_app": _open_app,
    "open_folder": _open_folder,
    "open_url": _open_url,
    # P5 — Windows UIA, capture broker, messaging (ADR-007). Backends are injected; with none
    # installed these raise E_TOOL_FAILED and say what is missing, they never fake success.
    "click_element": _click_element,
    "set_value": _set_value,
    "capture_window": _capture_window,
    "draft_message": _draft_message,
    "send_message": _send_message,
    "set_volume": _set_volume,
    # v9.9 — screen brightness ("britness kamao" works with no network at all).
    "set_brightness": _set_brightness,
    # v7.2 — relative volume, one-shot YouTube play, browser-tab inventory (ADR-028).
    "adjust_volume": _adjust_volume,
    "play_youtube": _play_youtube,
    "system_doctor": _system_doctor,
    "list_browser_tabs": _list_browser_tabs,
    # v7.3 — live weather, screenshot, bounded screen recording (ADR-029).
    "get_weather": _get_weather,
    "take_screenshot": _take_screenshot,
    "record_screen": _record_screen,
    "explain_screenshot": _explain_screenshot,
    # v13.0 — vision-based screen control: locate by looking, then act (R2).
    "screen_click": _screen_click,
    "screen_type": _screen_type,
    # v13.12 — the Computer Use Engine (5 verbs; click is R1 — the user asked for it).
    "capture_screen": _capture_screen,
    "analyze_screen": _analyze_screen,
    "find_ui_element": _find_ui_element,
    "click_ui_element": _click_ui_element,
    "verify_action": _verify_action,
    "media_control": _media_control,
    "close_browser_tab": _close_browser_tab,
    "switch_browser_tab": _switch_browser_tab,
    "recall_memory": _recall_memory,
    "remember_memory": _remember_memory,
    "forget_memory": _forget_memory,
    "list_wifi_networks": _list_wifi_networks,
    "connect_wifi": _connect_wifi,
    # v7.1 — volume read/mute, system status, settings door, radios, live research,
    # contacts: same injection rule, all contract-registered (audit_registry enforces it).
    "get_volume": _get_volume,
    "set_mute": _set_mute,
    "get_system_status": _get_system_status,
    "open_windows_settings": _open_windows_settings,
    "set_wifi_state": _set_wifi_state,
    "set_bluetooth_state": _set_bluetooth_state,
    "search_web": _search_web,
    "get_latest_news": _get_latest_news,
    "search_contact": _search_contact,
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
