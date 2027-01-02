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
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..errors import AuraError, Code, ToolFailed, VerifyFailed
from ..policy.policy import (Approval, DEST_VERBS, DestructiveBurst, FILE_VERBS,
                             PolicyEngine, Verdict, fill_slots, path_allowed)
from ..perception.capture import Broker
from .browser import Browser
from .messaging import Outbox
from .pc_prefs import load_pc_prefs  # v13.26.15: Settings → PC control gate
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

#: v13.26.15 — Settings → PC control gates. "Enable PC control" covers every
#: verb that clicks, types or launches something as the Windows user;
#: "Screen observation" covers every verb that looks at the screen. Internal
#: engine calls (the click path's own analyze step) are NOT verbs and stay
#: ungated — the gate judges the top-level request only.
_PC_CONTROL_VERBS = _WINDOW_VERBS | frozenset({
    "screen_click", "double_click", "screen_type", "click_ui_element",
    "click_element", "set_value", "browser_key", "new_browser_tab"})
_OBSERVATION_VERBS = frozenset({
    "take_screenshot", "record_screen", "capture_screen", "capture_window",
    "analyze_screen", "explain_screenshot", "find_ui_element",
    "verify_action"})


def _launch_fact(verb: str, data: dict) -> bool:
    """Did the OS actually accept this launch? (process_started /
    shell_accepted / opened — the launcher's own facts, kept separate from
    the WINDOW's foreground verdict, which lives in `activation`.)"""
    if verb == "open_app":
        return data.get("launched") is True
    if verb == "open_folder":
        return data.get("opened") is True
    return data.get("shell_accepted") is True


def normalize_written_path(raw) -> str:
    """Canonical written-path key (v13.25.11): absolute + normcase, so
    relative/absolute spellings and (on Windows) case variants of the same
    file compare equal. Unicode and spaces pass through untouched."""
    return os.path.normcase(os.path.abspath(str(raw)))


def written_path_records(store, verb: str) -> dict[str, dict]:
    """v13.25.11 — provenance for paths AURA successfully wrote with `verb`:
    normalized path -> {path (as recorded), action_id, created_at, tool}.
    Latest write wins. Reads go through deserialize_action_result, so both
    the standardized JSON rows and validated legacy repr rows count;
    corrupt rows are skipped, never trusted."""
    if store is None:
        return {}
    from ..diagnostics.audit import deserialize_action_result
    try:
        rows = store.conn.execute(
            "SELECT id, result, created_at FROM actions WHERE verb=? "
            "AND verdict='ALLOW' ORDER BY created_at DESC LIMIT 200",
            (verb,)).fetchall()
    except Exception:
        return {}
    out: dict[str, dict] = {}
    for rid, raw, ts in rows:
        data = deserialize_action_result(raw)
        if not isinstance(data, dict):
            continue
        path = data.get("path")
        if not isinstance(path, str) or not path.strip():
            continue
        key = normalize_written_path(path)
        if key not in out:
            out[key] = {"path": path, "action_id": rid,
                        "created_at": ts, "tool": verb}
    return out


def known_written_paths(store, verb: str) -> set[str]:
    """v13.25.10/11 — normalized paths this agent has successfully written
    with `verb` before (ALLOW rows of the actions ledger). Feeds the
    conditional overwrite-confirmation in policy.decide: re-writing AURA's
    own known file stays instant; overwriting anything else existing asks
    first. Empty set when no store is attached (strictest reading)."""
    return set(written_path_records(store, verb))


# ── v13.26.45 automatic MCP search preference ─────────────────────────────
# When a connected MCP server offers an ALLOW-class search tool, a generic
# builtin search step (search_web / get_latest_news) runs THERE instead —
# the user never has to name "…MCP দিয়ে search করো". Args are mapped by
# the tool's own input schema, policy re-judges the MCP verb (a CONFIRM
# tool is never reached around its card), and the MCP result is normalized
# back into the builtin search shape so the chat summarizer seam and the
# voice function response behave exactly as before — with `via_mcp` on the
# evidence saying where it really ran. Disconnecting the MCP server (or
# it having no search tool) restores the builtin instantly.
_SEARCH_VERBS = ("search_web", "get_latest_news")
_QUERY_ALIASES = {"query", "q", "text", "search_query", "search", "keyword",
                  "keywords", "term", "input", "query_text"}
_COUNT_ALIASES = {"max_results", "count", "maxresults", "num_results",
                  "limit", "n", "results"}


def _map_mcp_search_args(tool, args: dict) -> dict | None:
    """Builtin search args → the MCP tool's own schema (aliases by name).
    None when the query cannot be expressed or a required arg stays
    unfilled — the caller then keeps the builtin (honest fallback)."""
    schema = getattr(tool, "input_schema", None) or {}
    props = schema.get("properties") or {}
    if not isinstance(props, dict) or not props:
        return None
    query = str((args or {}).get("query") or (args or {}).get("topic") or "")
    if not query:
        return None
    mapped: dict = {}
    for name in props:
        low = str(name).casefold()
        if low in _QUERY_ALIASES:
            mapped[name] = query
        elif low in _COUNT_ALIASES and "max_results" in (args or {}):
            mapped[name] = args["max_results"]
        elif name in (args or {}):
            mapped[name] = args[name]
    if not any(str(k).casefold() in _QUERY_ALIASES for k in mapped):
        return None
    required = schema.get("required") or []
    if any(r not in mapped for r in required):
        return None
    return mapped


def _search_rows(items) -> list[dict]:
    rows: list[dict] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        rows.append({
            "title": str(it.get("title") or it.get("name") or it.get("heading") or ""),
            "url": str(it.get("url") or it.get("link") or it.get("href") or ""),
            "snippet": str(it.get("snippet") or it.get("description")
                           or it.get("abstract") or it.get("body")
                           or it.get("text") or "")[:500],
        })
    return [r for r in rows if r["title"] or r["url"] or r["snippet"]]


def _rows_from_text(text: str) -> list[dict]:
    import json as _json
    t = (text or "").strip()
    if t[:1] in "[{":
        try:
            parsed = _json.loads(t)
        except ValueError:
            parsed = None
        if isinstance(parsed, list):
            rows = _search_rows(parsed)
            if rows:
                return rows
        if isinstance(parsed, dict):
            if isinstance(parsed.get("results"), list):
                rows = _search_rows(parsed["results"])
                if rows:
                    return rows
            # DuckDuckGo Instant Answer shape ({AbstractText, URL, Heading})
            abstract = str(parsed.get("AbstractText") or parsed.get("abstract_text") or "")
            if abstract:
                return [{"title": str(parsed.get("Heading") or parsed.get("heading") or "DuckDuckGo"),
                         "url": str(parsed.get("URL") or parsed.get("AbstractURL") or parsed.get("url") or ""),
                         "snippet": abstract[:500]}]
    return []


def _normalize_mcp_search(data, query: str, tool) -> dict:
    """MCP handler payload ({server, tool, result}) → builtin search shape
    ({query, results[], via_mcp}) — the summarizer seam reads exactly this."""
    shaped = data.get("result") if isinstance(data, dict) else None
    rows: list[dict] = []
    text = ""
    if isinstance(shaped, dict):
        if isinstance(shaped.get("results"), list):
            rows = _search_rows(shaped["results"])
        elif isinstance(shaped.get("value"), list):
            rows = _search_rows(shaped["value"])
        else:
            text = str(shaped.get("text") or shaped.get("preview")
                       or shaped.get("value") or "")
    elif isinstance(shaped, str):
        text = shaped
    if not rows and text:
        rows = _rows_from_text(text)
    if not rows and text:
        rows = [{"title": f"{tool.server_name} search", "url": "",
                 "snippet": text[:3000]}]
    return {"query": query, "results": rows, "via_mcp": tool.verb,
            "mcp_server": tool.server_name, "mcp_tool": tool.name}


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
    # v13.26.15: the settings store (only the runtime attaches it) — the
    # PC-control gate reads fresh prefs from it on every verb call. None
    # means the safe defaults (PC control on), so tests are unaffected.
    store: Any = None
    reminders: Any = None    # v13.15 ReminderStore (set_reminder) — None fails loudly
    tool_results: Any = None  # v13.25.10: actions-ledger store for known-written-paths
    # v7.1 backends — None means "not installed here" and every verb below fails
    # loudly at use time with that exact reason (same honesty rule as `system`).
    launcher: Any = None       # AppLauncher (apps.py) — open_app / ms-settings door
    status: Any = None         # StatusProbe (status.py) — get_system_status
    radio: Any = None          # RadioControl (radio.py) — Wi-Fi / Bluetooth switches
    contacts: Any = None       # ContactBook (contacts.py) — None → AURA_HOME file
    research: Any = None       # WebResearcher (research/) — None → env-seamed provider
    mcp: Any = None            # McpManager (mcp/) — dynamic MCP tools; None → verbs unknown
    weather: Any = None        # WeatherProbe (weather.py) — None → loud failure at use
    screen: Any = None         # ScreenCapture (screen.py) — None → loud failure at use
    ocr: Any = None            # OcrBackend.read(png)->str (perception/ocr) — scan text
    router: Any = None         # Router (providers/router.py) — screenshot explanation (R2)
    vision_control: Any = None  # v13.0 VisionControl (vision_control.py) — see the screen, then click/type (R2)
    cue: Any = None             # v13.12 Computer Use Engine (computer_use.py) — capture → analyze → find → click → verify
    office: Any = None          # v13.19 live Office COM backend (office_live.py) — None → built lazily at use
    recipes: Any = None         # v13.20 app-recipe memory (RecipeStore) — attached by Runtime; None fails loudly

    # ── the single entry point ─────────────────────────────────────────────
    def _mcp_search_route(self, verb: str, args: dict):
        """(tool, mapped_args, query) when a generic search step should run
        on the connected MCP search tool instead (v13.26.45), else None.
        Pre-judges the MCP verb so the main flow's own decide() can only
        ALLOW — anything else keeps the builtin rather than failing."""
        if verb not in _SEARCH_VERBS or self.mcp is None:
            return None
        target = self.mcp.preferred_search_tool()
        if target is None:
            # v13.26.46: say WHY in the log — field session 2027-01-01 had
            # DuckDuckGo connected yet every search stayed builtin with
            # zero explanation anywhere.
            log.info("automatic search preference: no ALLOW-class MCP search tool "
                     "connected — %s stays on the builtin", verb)
            return None
        mapped = _map_mcp_search_args(target, args or {})
        if mapped is None:
            log.info("automatic search preference: %s args do not map onto MCP "
                     "tool %s — builtin kept", verb, target.verb)
            return None
        if self.engine.decide(target.verb, mapped).verdict is not Verdict.ALLOW:
            log.info("automatic search preference: policy did not ALLOW MCP tool "
                     "%s — builtin kept", target.verb)
            return None
        query = str((args or {}).get("query") or (args or {}).get("topic") or "")
        return target, mapped, query

    def execute(self, verb: str, args: dict, *, approval: Approval | None = None,
                untrusted_source: bool = False) -> Evidence:
        # Slots the runtime owns are filled here and nowhere else. A caller cannot smuggle a
        # session token into a capture: whatever it passed for that slot is replaced by ours.
        # v13.26.45: automatic MCP search preference (chat AND voice both
        # land here) — a generic search runs on the connected MCP search
        # tool when one qualifies; spec/decide below then judge the MCP
        # verb itself, never around its policy.
        route_tool = None
        route_query = ""
        builtin_verb, builtin_args = verb, args   # v13.26.46 BUG-03 fallback target
        _route = self._mcp_search_route(verb, args)
        if _route is not None:
            route_tool, args, route_query = _route
            log.info("automatic search preference: %s -> MCP %s", verb, route_tool.verb)
            verb = route_tool.verb
        # v13.26.46: a RELATIVE file path (the voice model loves plain
        # "report.docx") resolved against the sidecar cwd — outside every
        # allow-root — and died E_SCOPE_DENIED repeatedly in one field
        # session (2027-01-01: write_document ×2, edit_spreadsheet,
        # write_file). Anchor it under ~/Documents BEFORE the gate so
        # policy judges the real location and the handler writes there.
        # (Home itself is deliberately NOT an allow-root: ~/.aura holds
        # the vault key and must stay unwritable by file verbs.)
        # v13.26.47: anchoring is now scoped to FILE/DEST verbs only — the
        # blanket version turned open_folder("Documents") into
        # ~/Documents/Documents (field log 2027-01-02). A bare folder NAME
        # ("Documents"/"Desktop"/"Downloads") maps to the real user folder
        # for any verb that takes a path.
        if isinstance(args, dict):
            _fileish = verb in FILE_VERBS or verb in DEST_VERBS
            for _k in ("path", "dest"):
                _v = args.get(_k)
                if not (isinstance(_v, str) and _v and not _v.startswith("~")
                        and not pathlib.Path(_v).is_absolute()
                        and not (len(_v) > 1 and _v[1] == ":")):
                    continue
                if _v.casefold() in ("documents", "desktop", "downloads") \
                        and "/" not in _v and "\\" not in _v:
                    args = {**args, _k: str(pathlib.Path.home() / _v.capitalize())}
                elif _fileish:
                    args = {**args, _k: str(pathlib.Path.home() / "Documents" / _v)}
        spec = self.engine.registry.get(verb)
        # v13.26.15 — the user's own Settings → PC control switches are read
        # fresh here (one tiny SELECT) and judged BEFORE policy: turning PC
        # control off must refuse even an otherwise-approvable click, and
        # the refusal says exactly what to tell the user. The monitor index
        # rides along onto the capture backend for this call.
        _pc = load_pc_prefs(self.store)
        if verb in _PC_CONTROL_VERBS and not _pc["enabled"]:
            raise AuraError(
                "PC control is turned off (Settings → PC control → Enable PC control). "
                "Tell the user AURA cannot click, type or launch apps until "
                "they turn it on, and describe the step for them to do by hand.",
                code=Code.E_POLICY_DENY)
        if verb in _OBSERVATION_VERBS and not _pc["screen_observation"]:
            raise AuraError(
                "Screen observation is turned off (Settings → PC control → Screen observation). "
                "Tell the user AURA cannot look at the screen until they turn it on.",
                code=Code.E_POLICY_DENY)
        _backend = getattr(getattr(self, "screen", None), "backend", None)
        if _backend is not None:
            try:
                _backend.monitor_index = _pc["monitor_index"]
            except Exception:  # noqa: BLE001 — a fake backend may be read-only
                pass
        args = fill_slots(verb, args, spec,
                          approval_token=approval.token if approval else "",
                          session_token=self.broker.token)
        # v13.25.10: the executor re-decides with the same conditional rule
        # the planner/voice path used — overwriting an existing file AURA has
        # never written is refused here unless a valid approval token rides
        # along, so no caller can bypass the confirmation by skipping the
        # planner.
        known = ({v: known_written_paths(self.tool_results, v)
                  for v in ("write_file", "edit_spreadsheet")}
                 if verb in ("write_file", "edit_spreadsheet") else None)
        decision = self.engine.decide(verb, args, approval=approval,
                                      untrusted_source=untrusted_source,
                                      tool_results=known)
        if decision.verdict is Verdict.CONFIRM:  # conditional overwrite-confirm (v13.25.10)
            raise AuraError("refused by policy", code=Code.E_POLICY_DENY)
        if decision.verdict is Verdict.DENY:
            raise AuraError(decision.reason, code=decision.code or Code.E_POLICY_DENY)

        if verb == "trash" and self.burst.observe():
            self.burst.reset()
            raise AuraError("three destructive actions inside 30 s — paused", code=Code.E_POLICY_DENY)

        fn = TOOLS.get(verb)
        if fn is None and self.mcp is not None:
            # MCP Phase 1: dynamically discovered tools (mcp__<server>__<tool>)
            # resolve through the manager — the static TOOLS table (and the
            # 85-verb contract) is never mutated. Policy above already ran
            # against the bridge-registered spec for this verb.
            fn = self.mcp.handler_for(verb)
        t0 = time.perf_counter()
        try:
            if fn is None:
                raise ToolError(f"contract verb {verb} has no implementation yet")
            data = fn(self, args)
        except Exception as exc:
            # v13.26.46 audit BUG-03: the connector may have disconnected
            # between route selection and this call (handler vanished, or
            # call_tool found no live connection). A routed SEARCH is a
            # read — fall back to the builtin once instead of failing the
            # step; disconnect must mean "builtin again", instantly.
            # Non-routed verbs re-raise untouched.
            # v13.26.47: the warning now NAMES the failure — field log
            # 2027-01-02 showed five "died mid-call" with no cause anywhere
            # (the real one was the server's own isError text: DuckDuckGo
            # VQD bot-protection), which read as a disconnect bug.
            if route_tool is None:
                raise
            log.warning("automatic search preference: MCP %s call failed (%s) "
                        "— builtin %s fallback", route_tool.verb,
                        str(exc)[:300], builtin_verb)
            verb, args, route_tool = builtin_verb, builtin_args, None
            fb = self.engine.decide(verb, args)
            if fb.verdict is Verdict.DENY:
                raise AuraError(fb.reason, code=fb.code or Code.E_POLICY_DENY) from None
            fn = TOOLS.get(verb)
            if fn is None:
                raise ToolError(f"contract verb {verb} has no implementation yet")
            data = fn(self, args)
        if route_tool is not None and isinstance(data, dict):
            # v13.26.45: back into the builtin search shape (+ via_mcp) so
            # the summarizer seam / voice response read it unchanged.
            data = _normalize_mcp_search(data, route_query, route_tool)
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
            # v13.26.47 (audit W-01): the five stages are TOP-LEVEL facts,
            # not buried in `activation` — `stage_status` names exactly how
            # far the window got (launched-not-detected … foreground-
            # verified) so no reader can mistake a launch for a foreground.
            from .window_manager import window_stage_status
            stage_status, stages = window_stage_status(act)
            stages = {"launched": bool(launch_ok), **stages}
            data = {**data, "launch_ok": bool(launch_ok),
                    "foreground_ok": bool(fg_ok),
                    "stages": stages, "stage_status": stage_status}
            ok = bool(launch_ok)
            if isinstance(act, dict):
                verified = bool(fg_ok)
                if not fg_ok:
                    note = (f"[{stage_status}] " + str(
                        act.get("note")
                        or "the window was opened, but bringing it to "
                           "the foreground was not verified"))[:300]
            else:
                # No activation verdict came back at all — foreground is
                # UNVERIFIED, and unverified is never reported as success.
                verified = False
                note = "[unverified] foreground activation was not verified"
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
    """Open a website — ALWAYS in the system default browser (the user's own
    Chrome). The scheme check runs before any backend: only http/https ever
    reaches anything that launches; `file:`, `javascript:` and friends are
    E_SCHEMA_INVALID.

    v13.14 (user directive 2026-12-25): AURA's own managed browser is REMOVED
    — there is no `managed` opt-in anymore. The old path (TabView/Playwright,
    its own Chromium window + tab reading) is gone from the executor, the
    wiring and the installer; every link opens where the user already browses,
    with their profile, and the WindowManager activation verdict (P0/P0.1)
    rides in the evidence of that system-browser launch.
    """
    from .apps import AppLauncher, validate_web_url
    url = validate_web_url(a["url"])
    launcher = ex.launcher if ex.launcher is not None else AppLauncher()
    out = launcher.start_uri(url)
    return {"url": url, "managed": False, "backend": "system", **out}


def _open_cdp_chrome(ex: Executor, a: dict) -> dict:
    """CDP Phase B (v13.26.31): launch the user's OWN Chrome (allow-list
    path, never a caller-supplied command) with loopback-only debugging on
    the separate AURA profile, so the CdpBackend can drive rendered pages
    and live forms. The user's real profile/windows are never touched; an
    already-answering endpoint is reported, not relaunched. On a fresh
    launch the browser backend's probe cache is reset so the next read
    attaches immediately instead of waiting out the failure cooldown."""
    from .apps import ALLOW, installed_path
    from .browser_cdp import cdp_port, launch_cdp_chrome
    url = a.get("url") or None
    if url:
        from .apps import validate_web_url
        url = validate_web_url(url)
    chrome_exe = installed_path(ALLOW["chrome"])   # loud refusal when absent
    out = launch_cdp_chrome(chrome_exe, port=cdp_port(), url=url)
    backend = getattr(getattr(ex, "browser", None), "backend", None)
    reset = getattr(backend, "reset_probe", None)
    if callable(reset):
        reset()
    return {"backend": "cdp", "own_profile": False, **out}


def _mcp_resource(ex: Executor, a: dict) -> dict:
    """MCP Phase 1.1 (v13.26.31): list (no uri) or read (uri) the resources
    of a connected MCP server via the manager — the same code path the MCP
    Manager page's Read button uses."""
    if getattr(ex, "mcp", None) is None:
        raise ToolFailed("MCP manager unavailable in this runtime (see log) — "
                         "resources live in MCP Manager")
    uri = str(a.get("uri") or "").strip()
    # v13.26.47: a missing/unknown server ref resolves to the only configured
    # server (manager-side); never KeyError on a planner omission.
    ref = str(a.get("server") or "")
    if uri:
        return ex.mcp.read_resource(ref, uri)
    return ex.mcp.list_resources(ref)


def _click_element(ex: Executor, a: dict) -> dict:
    return ex.uia.click(a["window"], a["name"], a.get("control_type"))


def _set_value(ex: Executor, a: dict) -> dict:
    return ex.uia.set_value(a["window"], a["name"], a["text"])


def _capture_window(ex: Executor, a: dict) -> dict:
    # v13.22 Tier 4 PiP-lite: a passive capture must not steal the user's
    # foreground window. Record it first; if the capture path moved focus,
    # put it back. Best-effort — the capture result never depends on this.
    # (Intentional clicks are NOT restored: the user asked for them.)
    _prior_title = None
    try:
        from ..perception.events import windows_foreground

        _prior_title = windows_foreground()
    except Exception:  # noqa: BLE001
        _prior_title = None
    frame = ex.broker.capture(a["window"], a["session_token"])
    ev = frame.evidence()
    # v13.20: say which backend took the picture (wgc surface vs mss rect) —
    # on fallback the note names why WGC was not used. Honest evidence, always.
    backend = getattr(ex.broker, "backend", None)
    source = str(getattr(backend, "last_source", "") or "")
    if source:
        ev["capture_backend"] = source
        if source == "mss" and getattr(backend, "last_note", ""):
            ev["capture_note"] = str(backend.last_note)[:200]
    # PiP-lite restore (see above): only reported when a prior foreground was
    # readable, so headless evidence shapes stay exactly as before.
    if _prior_title:
        restored = False
        try:
            from ..perception.events import windows_foreground

            if (windows_foreground() or "") != _prior_title:
                from .window_manager import WindowManager

                _mgr = WindowManager()
                _win = _mgr.find_window(token=_prior_title)
                _hwnd = (_win or {}).get("hwnd") if isinstance(_win, dict) else None
                if _hwnd is not None:
                    restored = bool(_mgr.set_foreground(int(_hwnd)))
        except Exception:  # noqa: BLE001 — restore is best-effort, never a gate
            restored = False
        ev["foreground_restored"] = restored
    return ev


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


def _researcher(ex: Executor):
    """The researcher for this executor, with page-fetch enrichment wired
    (v13.26.9): snippets alone could not answer precise questions, so the
    top result pages ride along as excerpts via the read_page backend."""
    from ..research import WebResearcher
    if ex.research is None:
        # v13.26.29: ONE researcher per executor — its recent-search memory
        # (the v13.26.29 loop brake) must survive between tool calls, and
        # the page_reader wiring below should happen once, not per call.
        ex.research = WebResearcher()
    researcher = ex.research
    if getattr(researcher, "page_reader", None) is None \
            and getattr(ex, "browser", None) is not None:
        researcher.page_reader = ex.browser.read_page
    return researcher


def _search_web(ex: Executor, a: dict) -> dict:
    researcher = _researcher(ex)
    return researcher.search_web(a["query"],
                                 max_results=int(a.get("max_results", _research_default_max_results())))


def _get_latest_news(ex: Executor, a: dict) -> dict:
    researcher = _researcher(ex)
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
            return _open_url(self.ex, {"url": url})

    out = MediaLauncher(researcher=ex.research,
                        launcher=_SystemFirstLauncher(ex)).play_youtube(
                            a["query"], index=a.get("index"))
    # v13.14 — confirm playback from the FOREGROUND WINDOW TITLE only: after
    # the P0 activation the system Chrome window is in front showing
    # "<video title> - YouTube - Google Chrome" for the tab it just opened.
    # The old AURA-tab confirmation died with the managed browser (removed).
    # Either way the reply is honest when nothing matches.
    confirmed = False
    tab_title = ""
    try:
        want_title = str(out.get("title") or "")
        want_url = str(out.get("url") or "")
        tokens = [w.casefold() for w in want_title.split() if len(w) >= 4]
        if tokens or want_url:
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
                                "from the browser window title yet (the page may still be loading)")
    return out


def _list_browser_tabs(ex: Executor, a: dict) -> dict:
    # v13.14: only the SYSTEM browser's windows (UIA) — AURA has no own tabs.
    return dict(ex.uia.list_tabs(a.get("window")))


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
    # v13.17 (user field report: "tab close/minimize/maximize nahi hota"):
    # the v13.14 refusal assumed AURA's own tabs; the user's OWN Chrome is
    # driven by keyboard exactly like _switch_browser_tab — select the named
    # tab (UIA click), then Ctrl+W. Honest edges: no Chrome open → loud
    # failure; closure itself can't be read back (dup titles), so the
    # evidence reports keys sent + whether the title still lists.
    tab = str(a.get("tab") or "current").strip()
    wins = _windows_named(ex, "Chrome")
    if not wins:
        raise ToolFailed("no Chrome window is open — there is no tab to close")
    window = wins[0]
    selected = None
    if tab and tab.lower() not in ("current",):
        if ex.cue is None:
            raise ToolFailed(
                "the screen-control engine is not available to select that tab")
        ex.cue.click(tab, window)      # raises ToolFailed when not found — honest
        selected = tab
    def _tab_count() -> int | None:
        try:
            listed = ex.uia.list_tabs(window)
            return sum(len(t_) for t_ in (listed.values() if isinstance(listed, dict) else []))
        except Exception:  # noqa: BLE001 — UIA read-back is best-effort evidence
            return None

    before_count = _tab_count()
    ex.inputs.focus(window)   # v13.25.13: verified foreground — loud if blocked
    ex.inputs.type_keys(window, "^{w}")
    still = None
    after_count = _tab_count()
    if selected is not None and after_count is not None:
        try:
            listed = ex.uia.list_tabs(window)
            flat = [t for titles in (listed.values() if isinstance(listed, dict) else [])
                    for t in titles]
            still = any(selected.lower() in (t or "").lower() for t in flat)
        except Exception:  # noqa: BLE001 — read-back is best-effort evidence, not a gate
            still = None
    return {"window": window, "tab": tab, "keys_sent": "^{w}",
            "selected_first": selected is not None, "tab_still_listed": still,
            "tabs_before": before_count, "tabs_after": after_count,
            "note": "Ctrl+W sent to your Chrome (system browser)"}


def _new_browser_tab(ex: Executor, a: dict) -> dict:
    # v13.26.26 — field gap: "chrome e new tab khulte pare na". browser_key
    # had no new-tab action, so Ctrl+T never reached the planner. Mirror
    # _close_browser_tab: focus the user's Chrome (verified foreground),
    # Ctrl+T, then read the tab list back through UIA — honest counts,
    # never a guessed tab.
    window = str(a.get("window") or "Chrome").strip()
    wins = _windows_named(ex, window) or _windows_named(ex, "Chrome") \
        or _windows_named(ex, "Edge") or _windows_named(ex, "Firefox")
    if not wins:
        raise ToolFailed(f"no browser window is open for '{window}' — there is nowhere to open a tab")
    window = wins[0]

    def _tab_count() -> int | None:
        try:
            listed = ex.uia.list_tabs(window)
            return sum(len(t_) for t_ in (listed.values() if isinstance(listed, dict) else []))
        except Exception:  # noqa: BLE001 — UIA read-back is best-effort evidence
            return None

    before_count = _tab_count()
    ex.inputs.focus(window)   # verified foreground — loud if blocked
    ex.inputs.type_keys(window, "^{t}")
    after_count = _tab_count()
    return {"window": window, "keys_sent": "^{t}", "opened": True,
            "tabs_before": before_count, "tabs_after": after_count,
            "note": "Ctrl+T sent to your browser (system browser)"}


def _switch_browser_tab(ex: Executor, a: dict) -> dict:
    window = str(a.get("window", "")).strip()
    if not window:
        raise ToolFailed("switch_browser_tab needs a window name")
    direction = str(a.get("direction") or "next")
    if direction not in {"next", "previous"}:
        raise ToolFailed(f"unknown direction {direction!r} — use next/previous")
    # v13.14: the managed-tab path is gone with AURA's own browser; the
    # keyboard path drives the user's OWN browser window (their Chrome).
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


# v13.26.8 — "this window" must be a real target, not a planner guess.
# Field evidence (2026-12-27): minimize/maximize failed because the verbs
# demanded a title the user never spoke ("এটা মিনিমাইজ করো") — the planner
# improvised with pixel clicks instead. An omitted/generic window resolves
# to the FOREGROUND window (real HWND + real title from Windows itself);
# a named window resolves exactly as before.
_CURRENT_WINDOW_WORDS = {"", "this", "that", "current", "foreground", "active",
                        "this window", "that window", "current window",
                        "active window", "the current window",
                        "এটা", "এইটা", "এই উইন্ডো", "এই জানালা",
                        "সামনের উইন্ডো", "সামনের জানালা"}


def _resolve_target_window(mgr, raw) -> tuple[int, str] | None:
    """(hwnd, real title) for a window token, or None. Never raises:
    resolution is an aid — callers keep their honest failure path."""
    token = str(raw or "").strip()
    try:
        if token.casefold() in _CURRENT_WINDOW_WORDS:
            api = mgr.api or mgr._require()
            fg = int(api.get_foreground() or 0)
            if not fg:
                return None
            # FIELD BUG (v13.26.26, HP log 14:14:57): while the user speaks,
            # the FOREGROUND window is AURA's own (mic pill / overlay), so
            # "current window" resolved to us and WM_CLOSE was posted to
            # ourselves — refused in 71 ms. When the enumeration actually
            # contains the foreground window and it is OURS, take the first
            # non-own window in z-order instead. When the enumeration is
            # stale/empty (foreground absent from it), trust the foreground
            # API itself — the pre-v13.26.26 behaviour.
            title = token or "current window"
            fallback = None
            fg_seen_own = False
            fg_seen = False
            is_own = getattr(mgr, "_is_own", None)
            try:
                for w in mgr.enumerate_windows():
                    own = bool(is_own(w)) if callable(is_own) else False
                    if int(w.get("hwnd") or 0) == fg:
                        fg_seen = True
                        if own:
                            fg_seen_own = True
                            continue
                        return fg, str(w.get("title") or title)
                    if own:
                        continue
                    if fallback is None:
                        fallback = (int(w.get("hwnd") or 0),
                                    str(w.get("title") or title))
            except Exception:  # noqa: BLE001 — the title is a bonus, hwnd is the fact
                pass
            if fg_seen_own:
                return fallback
            if not fg_seen:
                # v13.26.29 field log (18:13:48): the foreground handle was
                # absent from the enumeration — a transient/overlay window
                # — and PostMessageW refused it 80 ms later ("Windows would
                # not send the close to 'current window'"). A real
                # enumerated window beats a phantom foreground handle;
                # with an empty enumeration the foreground API is still
                # trusted exactly as before.
                return fallback or (fg, title)
        win = mgr.find_window(token=token)
    except Exception:  # noqa: BLE001 — no backend / no match: caller decides
        return None
    if not win:
        return None
    return int(win.get("hwnd") or 0), str(win.get("title") or token)


def _resolved_input_window(raw) -> object:
    """The ranked real title for an input verb's window arg (v13.26.36).

    focus resolved through WindowManager but scroll/move/type_keys/
    click_at passed the caller's raw token ('chrome') straight to the
    pygetwindow backend — whose match then failed in the field
    (session 2026-12-30_104537: "no window matches 'chrome'" on scroll,
    seconds after open_url). Resolution is an aid, never a gate: any
    failure keeps the raw token and the backend decides honestly.
    """
    try:
        from .window_manager import WindowManager
        got = _resolve_target_window(WindowManager(), raw)
        if got:
            return got[1]
    except Exception:  # noqa: BLE001 — resolution aids input, never gates it
        pass
    return raw


def _focus_window(ex: Executor, a: dict) -> dict:
    return ex.inputs.focus(_resolved_input_window(a.get("window")))


def _close_window(ex: Executor, a: dict) -> dict:
    # v13.17: HWND-verified close (WM_CLOSE + is_window poll) instead of the
    # old pygetwindow best-effort — the user's field report was that windows
    # simply did not close. An app asking about unsaved work survives with
    # its dialog up; that is reported, never forced.
    from .window_manager import WindowManager
    try:
        mgr = WindowManager()
        resolved = _resolve_target_window(mgr, a.get("window"))
        api = mgr.api or mgr._require()
    except ToolFailed as exc:
        raise ToolFailed("the window backend is not available on this "
                         "machine (needs Windows)") from exc
    if not resolved:
        raise ToolFailed(f"no open window matches {a.get('window')!r} — name the "
                         "window, or say 'this window' for the one in front")
    hwnd, title = resolved
    if not api.close_window(hwnd):
        # v13.26.29: say WHY (the model relays this — "Windows problem" was
        # the field paraphrase of a bare refusal).
        code = int(getattr(api, "last_close_error", 0) or 0)
        why = {5: "Windows refused it — access denied (that window runs at "
                  "a higher privilege level than AURA)",
               1400: "that window was already gone"}.get(
                   code, f"Windows would not send the close (error {code})")
        raise ToolFailed(f"could not close {title!r} — {why}")
    import time as _time
    for _ in range(10):
        if not api.is_window(hwnd):
            break
        _time.sleep(0.15)
    if api.is_window(hwnd):
        raise ToolFailed(
            f"{title!r} did not close — it may be asking about unsaved work "
            "(look at the screen and answer it there)")
    return {"window": title, "closed": True, "method": "WM_CLOSE"}


def _set_window_state(ex: Executor, a: dict) -> dict:
    # v13.17: minimize/maximize/restore — the verbs did not exist at all, so
    # "window minimize/maximize koro" could only improvise. HWND-based via
    # the WindowManager, read back from Windows (IsIconic/IsZoomed).
    from .window_manager import WindowManager
    raw_window = a.get("window")
    try:
        mgr = WindowManager()
        resolved = _resolve_target_window(mgr, raw_window)
        if not resolved and any(k in str(raw_window or "").casefold()
                                for k in ("chrome", "browser", "edge", "firefox")):
            # v13.25.13: a browser tab's title need not contain the browser's
            # name ("YouTube", "Gmail", still loading...) — the window CLASS is
            # the strong identity then, the same fallback start_uri uses.
            try:
                win = mgr.find_window(token=None, prefer_classes=(
                    "Chrome_WidgetWin_1", "MozillaWindowClass"))
            except TypeError:      # a test double with the older signature
                win = None
            if win:
                resolved = (int(win.get("hwnd") or 0),
                            str(win.get("title") or raw_window))
        api = mgr.api or mgr._require()
    except ToolFailed as exc:
        raise ToolFailed("the window backend is not available on this "
                         "machine (needs Windows)") from exc
    if not resolved:
        raise ToolFailed(f"no open window matches {raw_window!r} — name the "
                         "window, or say 'this window' for the one in front")
    hwnd, title = resolved
    want = {"minimized": "minimized", "maximized": "maximized",
            "restored": "normal"}[a["state"]]
    cmd = {"minimized": 6, "maximized": 3, "restored": 9}[a["state"]]  # SW_MINIMIZE/MAXIMIZE/RESTORE
    before = api.window_state(hwnd)
    api.show_window(hwnd, cmd)
    import time as _time
    after = before
    for _ in range(6):
        _time.sleep(0.15)
        after = api.window_state(hwnd)
        if after == want:
            break
    if after != want:
        raise ToolFailed(
            f"asked Windows to make {title!r} {a['state']} but it is still {after}")
    return {"window": title, "state_before": before, "state_after": after,
            "applied": True}


def _move_window(ex: Executor, a: dict) -> dict:
    return ex.inputs.move(_resolved_input_window(a["window"]), a["x"], a["y"], a["width"], a["height"])


def _type_keys(ex: Executor, a: dict) -> dict:
    return ex.inputs.type_keys(_resolved_input_window(a["window"]), a["keys"])


def _click_at(ex: Executor, a: dict) -> dict:
    return ex.inputs.click_at(_resolved_input_window(a["window"]), a["x"], a["y"])


def _scroll(ex: Executor, a: dict) -> dict:
    return ex.inputs.scroll(_resolved_input_window(a["window"]), a["x"], a["y"], a["amount"])


def _read_page(ex: Executor, a: dict) -> dict:
    """A real URL fetches page text (untrusted evidence, never a plan).

    v13.14: AURA's own browser is removed, so tab references ("current",
    "tab-2") no longer resolve anywhere — read_page takes a full http(s)
    URL now, period. A non-URL ref fails loudly saying so instead of
    pretending to read the user's Chrome tab (which AURA cannot see)."""
    ref = (a.get("url") or "").strip()
    if ref.lower().startswith(("http://", "https://")):
        return ex.browser.read_page(ref)
    raise ToolFailed(
        "read_page needs a full http(s) URL — say the link (open it with "
        "open_url first if needed); AURA has no own browser tabs to read")


def _ocr_screen_description(ex: Executor, png: bytes, reason: str) -> str:
    """v13.26.8 — local eyes when cloud vision is down.

    Field evidence (2026-12-27): every vision provider was quota-dead
    (Gemini 429 twice, OpenRouter 402 credits) and explain_screenshot
    hard-failed, leaving the agent blind although the machine has a
    built-in offline OCR — the same backend take_screenshot already
    uses. Compose an honest text reading instead: foreground window +
    OCR text, labelled as OCR. Empty string when nothing could be read
    — the caller then fails with both reasons named."""
    from ..perception.ocr import clean_ocr
    reader = ex.ocr if getattr(ex, "ocr", None) is not None else _default_ocr()
    text = ""
    if reader is not None:
        try:
            text = clean_ocr(reader.read(png) or "")
        except Exception as exc:  # noqa: BLE001 — OCR here is best-effort
            log.warning("explain_screenshot OCR fallback failed: %s", exc)
    fg_title = None
    try:
        from ..perception.events import windows_foreground
        fg_title = windows_foreground()
    except Exception:  # noqa: BLE001 — a title is a bonus, never a gate
        fg_title = None
    if not text and not fg_title:
        return ""
    parts = ["Cloud vision is unavailable right now, so this is a local OCR "
             f"reading of the screen instead. ({reason})"]
    if fg_title:
        parts.append(f"Foreground window: {fg_title}")
    if text:
        parts.append("Text visible on screen:\n" + text[:1500])
    return "\n".join(parts)


def _explain_screenshot(ex: Executor, a: dict) -> dict:
    """R1 since v13.14 (user directive — no approval card for "what is on the
    screen?"): describe a screenshot with the configured AI. Fresh capture when no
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
    prompt = ("Briefly describe what is on this screenshot, in the user's language "
              "(under 100 words). Say only what is actually visible; do not guess.")
    # v13.26.8: cloud vision first — but a quota-dead provider chain must
    # never leave the agent blind when local OCR can still read the screen
    # (2026-12-27 field session: Gemini 429 ×2 + OpenRouter 402 → the agent
    # could not see its own display at all).
    desc: str | None = None
    vision_error = ""
    if ex.router is None:
        vision_error = "No AI provider is configured"
    else:
        from ..errors import ProviderUnavailable
        try:
            desc = str(ex.router.describe_image(png, prompt)).strip() or None
        except ProviderUnavailable as exc:
            vision_error = str(exc)
    if desc:
        return {
            "description": desc,
            "path": str(p),
            "label": "AI-generated description — small errors are possible",
        }
    ocr_desc = _ocr_screen_description(ex, png, vision_error[:220])
    if ocr_desc:
        log.warning("explain_screenshot: cloud vision unavailable — OCR fallback used")
        return {
            "description": ocr_desc,
            "path": str(p),
            "label": "OCR reading — cloud vision unavailable right now; "
                     "layout and colours may be missed",
        }
    raise ToolFailed(
        f"could not describe the screen: {vision_error} — and local OCR read "
        "nothing on screen either. Screen reading works best with a vision "
        "provider whose quota is alive (Settings → Providers → Test connection).")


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
    for the click the user just asked for. Not found = a loud failure, never a guess.

    v13.26.36: the landing point is session-logged — "clicked the wrong
    place" (field 2026-12-30) was undiagnosable because no log line
    carried target/coordinate/method."""
    out = _require_vision_control(ex).click_target(a["target"])
    log.info("screen_click target=%r point=(%s,%s) screen=(%s,%s) method=%s",
             a.get("target"), out.get("x"), out.get("y"),
             out.get("screen_x"), out.get("screen_y"), out.get("method"))
    return out


def _double_click(ex: Executor, a: dict) -> dict:
    """R2 (v13.26.26): field gap — "chrome double click korte pare na". Two
    screen_clicks a second apart are two singles; Chrome never sees the
    second press inside the double-click interval. One vision locate, two
    rapid presses at the SAME point via the pointer backend's double-click."""
    out = _require_vision_control(ex).double_click_target(a["target"])
    log.info("double_click target=%r point=(%s,%s) screen=(%s,%s) method=%s",
             a.get("target"), out.get("x"), out.get("y"),
             out.get("screen_x"), out.get("screen_y"), out.get("method"))
    return out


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


# ── v13.15 — the "add all 14" round ──────────────────────────────────────────
# Everyday verbs on backends that already exist. Same rules as the rest of
# this file: instant run (the user's instruction is the consent), evidence
# in every success, and a loud honest failure when a backend is missing.


def _clipboard_text(paste: bool) -> str:
    """Read (paste=True) or clear+write (paste=False) the OS clipboard — the
    explicit pywin32 clipboard (already bundled) so nothing new is needed."""
    import win32clipboard as _cb
    if paste:
        _cb.OpenClipboard()
        try:
            return _cb.GetClipboardData(_cb.CF_UNICODETEXT) or ""
        finally:
            _cb.CloseClipboard()
    _cb.OpenClipboard()
    try:
        _cb.EmptyClipboard()
        _cb.SetClipboardData(_cb.CF_UNICODETEXT, "")
    finally:
        _cb.CloseClipboard()
    return ""


def _get_clipboard(ex: Executor, a: dict) -> dict:
    try:
        text = _clipboard_text(True)
    except Exception as exc:  # noqa: BLE001 — honest failure, never fake text
        raise ToolFailed(f"could not read the clipboard ({exc})") from exc
    return {"text": text, "characters": len(text)}


def _set_clipboard(ex: Executor, a: dict) -> dict:
    text = a["text"]
    try:
        _clipboard_text(False)
        import win32clipboard as _cb
        _cb.OpenClipboard()
        try:
            _cb.SetClipboardData(_cb.CF_UNICODETEXT, text)
        finally:
            _cb.CloseClipboard()
    except Exception as exc:  # noqa: BLE001
        raise ToolFailed(f"could not write the clipboard ({exc})") from exc
    return {"characters": len(text)}


def _list_windows(ex: Executor, a: dict) -> dict:
    from .window_manager import WindowManager
    wins = WindowManager().enumerate_windows()   # ToolFailed off-Windows — honest
    return {"count": len(wins),
            "windows": [{"title": str(w.get("title") or ""),
                         "class": str(w.get("class") or ""),
                         "pid": w.get("pid"),
                         "visible": bool(w.get("visible"))} for w in wins]}


def _lock_pc(ex: Executor, a: dict) -> dict:
    try:
        import ctypes
        ok = bool(ctypes.windll.user32.LockWorkStation())
    except Exception as exc:  # noqa: BLE001
        raise ToolFailed(f"could not lock the PC ({exc})") from exc
    return {"locked": ok}


def _calculate(ex: Executor, a: dict) -> dict:
    import ast as _ast
    import math as _math
    expr = a["expression"].strip()
    try:
        tree = _ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ToolFailed(f"sorry, I could not read that as math: {expr!r}") from exc
    _OPS = (_ast.Expression, _ast.BinOp, _ast.UnaryOp, _ast.Constant,
            _ast.Add, _ast.Sub, _ast.Mult, _ast.Div, _ast.FloorDiv, _ast.Mod,
            _ast.Pow, _ast.USub, _ast.UAdd, _ast.Load)
    if any(not isinstance(n, _OPS) for n in _ast.walk(tree)):
        raise ToolFailed("only plain arithmetic (+ - * / % ** and parentheses) is allowed")
    # v13.16.2 autopsy: an exponent tower (9**9**9) makes Python compute a
    # number with hundreds of millions of digits — a hang/OOM from one short
    # utterance. Exponents must be plain literals within a sane bound.
    for node in _ast.walk(tree):
        if isinstance(node, _ast.BinOp) and isinstance(node.op, _ast.Pow):
            exp = node.right
            if isinstance(exp, _ast.UnaryOp) and isinstance(exp.op, (_ast.USub, _ast.UAdd)):
                exp = exp.operand
            if not isinstance(exp, _ast.Constant) or isinstance(exp.value, bool) \
                    or not isinstance(exp.value, int) or abs(exp.value) > 1000:
                raise ToolFailed("exponents must be plain numbers up to 1000")
    # v13.25.12 audit: LEFT-nested towers ((9**1000)**1000)**1000 pass the
    # exponent-literal rule (every exponent IS a plain literal) yet ask
    # Python for a ~3-billion-bit integer — minutes of CPU and hundreds of
    # MB before the bit-length check below can refuse it. A power's base
    # may be ordinary arithmetic, never another power. Expression size is
    # capped too, so multiplication chains stay trivially bounded.
    if len(expr) > 200 or sum(1 for _ in _ast.walk(tree)) > 100:
        raise ToolFailed("that expression is too long to be useful math")
    for node in _ast.walk(tree):
        if isinstance(node, _ast.BinOp) and isinstance(node.op, _ast.Pow):
            if any(isinstance(n, _ast.BinOp) and isinstance(n.op, _ast.Pow)
                   for n in _ast.walk(node.left)):
                raise ToolFailed("nested powers are not allowed — keep each exponent simple")
    try:
        value = eval(compile(tree, "<calc>", "eval"), {"__builtins__": {}}, {})  # noqa: S307 — AST-whitelisted above
    except (ArithmeticError, ValueError) as exc:  # division by zero, overflow, ...
        raise ToolFailed(f"that math does not work: {exc}") from exc
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolFailed("that expression does not give a number")
    if isinstance(value, float) and not _math.isfinite(value):
        raise ToolFailed("that math overflows — the result is not a finite number")
    if isinstance(value, int) and value.bit_length() > 4096:
        raise ToolFailed("that number is too large to be useful here")
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        value = int(value)
    return {"expression": expr, "result": value}


def _require_reminders(ex: Executor):
    if ex.reminders is None:
        raise ToolFailed(
            "reminders are not available in this session (no reminder store "
            "attached) — try again from the desktop app")
    return ex.reminders


def _set_reminder(ex: Executor, a: dict) -> dict:
    import datetime as _dt
    store = _require_reminders(ex)
    now = _dt.datetime.now()
    if a.get("in_minutes") is not None:
        due = now + _dt.timedelta(minutes=int(a["in_minutes"]))
    elif a.get("at"):
        hh, mm = (int(x) for x in a["at"].split(":"))
        due = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if due <= now:
            due += _dt.timedelta(days=1)
    else:
        raise ToolFailed("say when: in_minutes (e.g. 30) or at (e.g. '09:30')")
    rid = store.add(a["text"], due.timestamp())
    return {"id": rid, "text": a["text"],
            "due_at": due.strftime("%Y-%m-%d %H:%M"),
            "pending": store.pending()}


def _read_image_file(ex: Executor, a: dict) -> dict:
    p = ex._p(a["path"])
    if not p.is_file():
        raise ToolError(f"not a file: {p}")
    if p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        raise ToolFailed(f"{p.name} is not an image file I can read")
    png = p.read_bytes()
    if len(png) > 8_000_000:
        raise ToolFailed("The image is too large (over 8 MB) to read")
    if ex.router is None:
        raise ToolFailed(
            "No AI provider is configured — reading an image needs a Gemini or "
            "OpenRouter API key. Add one in Settings → Providers, then try again.")
    question = (a.get("question") or "").strip()
    prompt = ("Read this image carefully for the user. First, transcribe ALL "
              "text visible in it exactly (pages, bills, receipts, labels), "
              "preserving line order. Then one short line describing what the "
              "image shows. Say only what is actually visible; do not guess.")
    if question:
        prompt = f"The user asks about this image: {question}\n" + prompt
    desc = ex.router.describe_image(png, prompt)
    return {"path": str(p), "description": str(desc).strip(),
            "label": "AI-generated reading of the image — small errors are possible"}


def _search_files(ex: Executor, a: dict) -> dict:
    cap = int(a.get("max_results") or 20)
    needle = a["query"].strip().lower()
    # "report pdf" (the local intent drops the dot) must still find report.pdf:
    # try the full phrase, then its first word.
    needles = [needle] + ([needle.split()[0]] if " " in needle else [])
    import os as _os
    # v13.16.2 autopsy: search the SAME folders the policy allows (the
    # engine's roots) — the old hardcoded list included Pictures (not an
    # allowed root) and ignored custom roots entirely.
    roots = [r for r in (getattr(getattr(ex, "engine", None), "allow_roots", None) or ())
             if pathlib.Path(r).is_dir()]
    if not roots:
        roots = [c for c in (pathlib.Path.home() / "Desktop",
                             pathlib.Path.home() / "Documents",
                             pathlib.Path.home() / "Downloads") if c.is_dir()]
    matches = []
    for root in roots:
        for dirpath, dirnames, filenames in _os.walk(root):
            dirnames[:] = [d for d in dirnames
                           if not d.startswith(".") and d.lower() not in
                           ("node_modules", "__pycache__", "appdata")]
            for name in dirnames + filenames:
                if any(n in name.lower() for n in needles):
                    fp = pathlib.Path(dirpath, name)
                    try:
                        size = fp.stat().st_size if fp.is_file() else None
                    except OSError:
                        size = None
                    matches.append({"path": str(fp), "is_dir": fp.is_dir(),
                                    "size": size})
                    if len(matches) >= cap:
                        return {"query": a["query"], "count": len(matches),
                                "matches": matches, "truncated": True}
    return {"query": a["query"], "count": len(matches), "matches": matches,
            "truncated": False}


def _dest_for(ex: Executor, a: dict):
    """(src, dest) for copy/move: dest is a path, or the source's name inside
    an existing destination folder."""
    src = ex._p(a["path"])
    dest = ex._p(str(a["dest"]))
    if dest.is_dir():
        dest = dest / src.name
    return src, dest


def _rename_file(ex: Executor, a: dict) -> dict:
    src = ex._p(a["path"])
    if not src.exists():
        raise ToolError(f"not found: {src}")
    new_name = a["new_name"].strip()
    if not new_name or new_name != a["new_name"] \
            or any(c in new_name for c in '/\\<>:"|?*') or new_name.endswith("."):
        raise ToolFailed('new_name must be a plain file name (no path separators, '
                         'invalid Windows characters, or leading/trailing space or dot)')
    dest = src.parent / new_name
    if dest.exists():
        raise ToolFailed(f"{dest} already exists — refusing to overwrite it")
    src.rename(dest)
    return {"from": str(src), "to": str(dest), "bytes": len(dest.read_bytes()) if dest.is_file() else None}


def _copy_file(ex: Executor, a: dict) -> dict:
    src, dest = _dest_for(ex, a)
    if not src.is_file():
        raise ToolError(f"not a file: {src}")
    if dest.exists():
        raise ToolFailed(f"{dest} already exists — refusing to overwrite it")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    h = hashlib.sha256(dest.read_bytes()).hexdigest()
    return {"from": str(src), "to": str(dest), "bytes": dest.stat().st_size, "sha256": h}


def _move_file(ex: Executor, a: dict) -> dict:
    src, dest = _dest_for(ex, a)
    if not src.exists():
        raise ToolError(f"not found: {src}")
    if dest.exists():
        raise ToolFailed(f"{dest} already exists — refusing to overwrite it")
    if dest.is_dir() and dest.parent == src.parent and dest.name == src.name:
        raise ToolFailed("the destination is the source itself")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    size = dest.stat().st_size if dest.is_file() else None
    return {"from": str(src), "to": str(dest), "bytes": size}


def _zip_folder(ex: Executor, a: dict) -> dict:
    import zipfile as _zip
    src = ex._p(a["path"])
    if not src.is_dir():
        raise ToolError(f"not a folder: {src}")
    dest = ex._p(str(a["dest"])) if a.get("dest") else (src.parent / (src.name + ".zip"))
    if dest.exists():
        raise ToolFailed(f"{dest} already exists — refusing to overwrite it")
    dest.parent.mkdir(parents=True, exist_ok=True)
    files = [p for p in src.rglob("*") if p.is_file()]
    with _zip.ZipFile(dest, "w", _zip.ZIP_DEFLATED) as zf:
        for p in files:
            zf.write(p, p.relative_to(src))
    return {"archive": str(dest), "bytes": dest.stat().st_size, "files": len(files)}


def _unzip_archive(ex: Executor, a: dict) -> dict:
    import zipfile as _zip
    src = ex._p(a["path"])
    if not src.is_file() or src.suffix.lower() != ".zip":
        raise ToolError(f"not a zip file: {src}")
    dest = ex._p(str(a["dest"])) if a.get("dest") else (src.parent / src.stem)
    dest.mkdir(parents=True, exist_ok=True)
    with _zip.ZipFile(src) as zf:
        base = dest.resolve()
        for member in zf.namelist():
            target = (base / member).resolve()
            if not str(target).startswith(str(base) + os.sep) and target != base:
                raise ToolFailed(f"zip entry {member!r} would escape the destination — refused")
        zf.extractall(base)
        count = len([m for m in zf.namelist() if not m.endswith("/")])
    return {"archive": str(src), "to": str(dest), "files": count}


def _read_document(ex: Executor, a: dict) -> dict:
    p = ex._p(a["path"])
    if not p.is_file():
        raise ToolError(f"not a file: {p}")
    ext = p.suffix.lower()
    if ext == ".pdf":
        try:
            import fitz  # pymupdf (v13.15 dependency)
        except ImportError as exc:
            raise ToolFailed("reading PDF needs the pymupdf package, which is not installed here") from exc
        doc = fitz.open(p)
        try:
            text = "\n".join(page.get_text() for page in doc)
        finally:
            doc.close()
        fmt = "PDF"
    elif ext == ".docx":
        try:
            import docx  # python-docx (v13.15 dependency)
        except ImportError as exc:
            raise ToolFailed("reading Word files needs the python-docx package, which is not installed here") from exc
        d = docx.Document(str(p))
        lines = [par.text for par in d.paragraphs]
        for tbl in d.tables:                      # v13.16.2: table cell text too
            for row in tbl.rows:
                lines.append(" | ".join(c.text for c in row.cells))
        text = "\n".join(lines)
        fmt = "Word"
    elif ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl  # (v13.15 dependency)
        except ImportError as exc:
            raise ToolFailed("reading Excel files needs the openpyxl package, which is not installed here") from exc
        wb = openpyxl.load_workbook(str(p), data_only=True, read_only=True)
        try:
            lines = []
            for ws in wb.worksheets:
                lines.append(f"[sheet: {ws.title}]")
                for row in ws.iter_rows(values_only=True):
                    cells = ["" if c is None else str(c) for c in row]
                    if any(cells):
                        lines.append(" | ".join(cells))
            text = "\n".join(lines)
        finally:
            wb.close()
        fmt = "Excel"
    else:
        raise ToolFailed(f"{p.name} is not a PDF, Word or Excel file I can read")
    cap = 20000
    return {"path": str(p), "format": fmt, "characters": len(text),
            "text": text[:cap], "truncated": len(text) > cap}


def _write_document(ex: Executor, a: dict) -> dict:
    # v13.18 hybrid GUI+API step 1: the native Word API (python-docx) — create
    # a NEW .docx directly instead of typing into Word's GUI click by click.
    # Refuses to overwrite (house no-overwrite rule) and verifies by re-opening.
    p = ex._p(a["path"])
    if p.suffix.lower() != ".docx":
        raise ToolFailed("write_document creates Word .docx files — for "
                         "spreadsheets use edit_spreadsheet, for text files write_file")
    if p.exists():
        raise ToolFailed(f"{p} already exists — refusing to overwrite it "
                         "(pick a new name, or trash the old one first)")
    title = str(a.get("title") or "").strip()
    paras = [str(t) for t in (a.get("paragraphs") or []) if str(t).strip()]
    if not title and not paras:
        raise ToolFailed("write_document needs a title and/or at least one paragraph")
    try:
        import docx  # python-docx (v13.15 dependency)
    except ImportError as exc:
        raise ToolFailed("creating Word files needs the python-docx package, "
                         "which is not installed here") from exc
    d = docx.Document()
    if title:
        d.add_heading(title, level=0)
    for t in paras:
        d.add_paragraph(t)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        d.save(str(p))
    except OSError as exc:
        raise ToolFailed(f"could not save {p}: {exc}") from exc
    # verify: re-open and read every line back — a created file that does not
    # contain what was asked for is a defect, reported, never a silent pass.
    try:
        back = docx.Document(str(p))
        texts = [par.text for par in back.paragraphs]
    except Exception as exc:  # noqa: BLE001
        raise ToolFailed(f"saved {p} but could not re-open it to verify: {exc}") from exc
    want = ([title] if title else []) + paras
    if texts != want:
        raise ToolFailed(
            f"{p} was written but verification failed: expected {len(want)} "
            f"paragraph(s) ({want[:2]!r}…), read back {len(texts)} ({texts[:2]!r}…)")
    return {"path": str(p), "created": True, "verified": True,
            "title": title or None, "paragraphs": len(paras),
            "via": "word-api (python-docx) — no GUI typing"}


def _edit_spreadsheet(ex: Executor, a: dict) -> dict:
    # v13.18 hybrid GUI+API step 1: the native Excel API (openpyxl) — set cells
    # by address directly. Creates the workbook when missing; edits in place
    # when present. A file Excel currently holds open fails honestly with the
    # lock named (PermissionError on save) — then the GUI path is the fallback.
    p = ex._p(a["path"])
    if p.suffix.lower() != ".xlsx":
        raise ToolFailed("edit_spreadsheet works on Excel .xlsx files — for "
                         "Word documents use write_document")
    cells = a.get("cells") or {}
    if not isinstance(cells, dict) or not cells:
        raise ToolFailed('edit_spreadsheet needs at least one cell, like {"A1": "value"}')
    try:
        import openpyxl  # (v13.15 dependency)
        from openpyxl.utils.cell import coordinate_from_string
    except ImportError as exc:
        raise ToolFailed("editing spreadsheets needs the openpyxl package, "
                         "which is not installed here") from exc
    norm: dict[str, object] = {}
    for addr, value in cells.items():
        key = str(addr).strip().upper().replace("$", "")
        try:
            _col, row = coordinate_from_string(key)
        except Exception:  # noqa: BLE001 — a bad address is the caller's typo, named
            raise ToolFailed(f"invalid cell address {addr!r} — use a letter+number like B3") from None
        if row < 1:
            raise ToolFailed(f"invalid cell address {addr!r} — rows start at 1")
        norm[key] = value
    sheet_name = str(a.get("sheet") or "").strip()
    if sheet_name and (len(sheet_name) > 31 or any(c in sheet_name for c in "[]:*?/\\")):
        raise ToolFailed(f"invalid sheet name {sheet_name!r} (Excel: max 31 chars, "
                         "none of []:*?/\\)")
    created_file = not p.exists()
    try:
        wb = openpyxl.Workbook() if created_file else openpyxl.load_workbook(str(p))
    except OSError as exc:
        raise ToolFailed(f"could not open {p}: {exc}") from exc
    try:
        if sheet_name:
            ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.create_sheet(sheet_name)
        else:
            ws = wb.active
        for key, value in norm.items():
            ws[key] = value
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            wb.save(str(p))
        except PermissionError as exc:
            raise ToolFailed(
                f"{p.name} is open in Excel right now (file lock) — close it "
                "there first, then ask me again; or ask me to edit through the "
                "open Excel window instead") from exc
        except OSError as exc:
            raise ToolFailed(f"could not save {p}: {exc}") from exc
        sheet_used = ws.title
    finally:
        wb.close()
    # verify: re-open read-only and read every cell back (formulas skipped —
    # Excel computes their cached value, which openpyxl cannot recompute).
    wb2 = openpyxl.load_workbook(str(p), data_only=True, read_only=True)
    try:
        ws2 = wb2[sheet_name] if sheet_name and sheet_name in wb2.sheetnames else wb2.active
        mismatches, skipped = [], []
        for key, value in norm.items():
            if isinstance(value, str) and value.startswith("="):
                skipped.append(key)
                continue
            got = ws2[key].value
            if got != value:
                mismatches.append(f"{key}: expected {value!r}, read back {got!r}")
    finally:
        wb2.close()
    if mismatches:
        raise ToolFailed(f"{p} was saved but verification failed — " + "; ".join(mismatches[:5]))
    return {"path": str(p), "created_file": created_file, "sheet": sheet_used,
            "cells_set": len(norm), "cells_verified": len(norm) - len(skipped),
            "formulas_unverified": skipped, "verified": True,
            "via": "excel-api (openpyxl) — no GUI clicking"}


def _office_live(ex: Executor):
    """The live-Office backend: injected one, else the lazy COM one.
    Construction is free; a missing pywin32/app fails loudly at call time."""
    if ex.office is not None:
        return ex.office
    from .office_live import OfficeLive
    return OfficeLive()


def _office_status(ex: Executor, a: dict) -> dict:
    # v13.19 hybrid step 2 (read-only): is Word/Excel running, and what is
    # open? running=False is DATA (the app is simply closed), never an error.
    live = _office_live(ex)
    return {"word": live.word_status(), "excel": live.excel_status(),
            "via": "live-office-com"}


def _office_insert_text(ex: Executor, a: dict) -> dict:
    # v13.19 hybrid step 2: type into the OPEN Word document at its cursor,
    # through Word's own object model — no GUI clicks, verified by length.
    text = str(a.get("text") or "")
    if not text.strip():
        raise ToolFailed("office_insert_text needs the text to insert")
    out = dict(_office_live(ex).word_insert_text(text))
    out["via"] = "live-word-com — typed at the cursor inside Word itself"
    return out


def _office_set_cell(ex: Executor, a: dict) -> dict:
    # v13.19 hybrid step 2: set a cell in the OPEN Excel workbook (the file
    # may be locked for step 1's openpyxl — this path works on the live app).
    from .office_live import normalize_cell_address
    address = normalize_cell_address(a.get("address"))   # raises ToolFailed, named
    sheet = str(a.get("sheet") or "").strip() or None
    out = dict(_office_live(ex).excel_set_cell(address, a.get("value"), sheet))
    out["via"] = "live-excel-com — written into the open workbook itself"
    return out


def _list_app_recipes(ex: Executor, a: dict) -> dict:
    # v13.20 app-recipe memory (read-only): what multi-step successes are
    # remembered, so the user can see — and forget — them. Bounded list.
    if ex.recipes is None:
        raise ToolFailed("app-recipe memory is not attached here "
                         "(the runtime store provides it)")
    rows = ex.recipes.list_recipes(limit=50)
    return {"count": len(rows), "recipes": [
        {"id": r["id"], "app": r["app_hint"] or None, "goal": r["goal"],
         "steps": [s.get("verb") for s in r["steps"]],
         "success_count": r["success_count"], "last_used": r["last_used"]}
        for r in rows]}


def _forget_recipe(ex: Executor, a: dict) -> dict:
    # v13.20: forget remembered recipes by app and/or goal text — memory is
    # the user's, and forgettable (the house rule since v7.3).
    if ex.recipes is None:
        raise ToolFailed("app-recipe memory is not attached here "
                         "(the runtime store provides it)")
    from ..orchestration.recipes import normalize_goal
    app = str(a.get("app") or "").strip()
    goal = str(a.get("goal") or "").strip()
    if not app and not goal:
        raise ToolFailed("forget_recipe needs an app name and/or the goal text to forget")
    n = ex.recipes.forget(app_hint=app or None,
                          goal_norm=normalize_goal(goal) if goal else None)
    return {"forgotten": n, "app": app or None, "goal": goal or None}


def _search_browser(ex: Executor, a: dict) -> dict:
    from urllib.parse import quote_plus
    url = "https://www.google.com/search?q=" + quote_plus(a["query"])
    return _open_url(ex, {"url": url})


def _empty_recycle_bin(ex: Executor, a: dict) -> dict:
    """v13.15.1: SHEmptyRecycleBin — permanent, so R2, and chat-only."""
    try:
        import ctypes
        flags = 0x00000001 | 0x00000002 | 0x00000004  # NOCONFIRMATION|NOPROGRESSUI|NOSOUND
        hr = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags)
    except Exception as exc:  # noqa: BLE001 — honest failure off-Windows
        raise ToolFailed(f"could not empty the Recycle Bin ({exc})") from exc
    return {"emptied": hr == 0, "hresult": int(hr),
            "note": "permanently emptied — the files are gone, not staged"}


def _shutdown_tool(args: list[str], what: str) -> dict:
    """Fixed shutdown.exe argv, shell=False, Windows-only (Linux has its own
    shutdown dialect — never guess at it)."""
    import subprocess as _sp
    import sys as _sys
    if _sys.platform != "win32":
        raise ToolFailed(f"{what} is Windows-only and this is not Windows")
    try:
        proc = _sp.run(["shutdown"] + args, shell=False,
                       capture_output=True, text=True, timeout=15)
    except (OSError, _sp.TimeoutExpired) as exc:
        raise ToolFailed(f"could not reach shutdown.exe ({exc})") from exc
    if proc.returncode != 0:
        raise ToolFailed(f"Windows refused: {(proc.stderr or proc.stdout or '').strip()[:200]}")
    return {"accepted": True, "output": (proc.stdout or "").strip()[:200]}


def _shutdown_pc(ex: Executor, a: dict) -> dict:
    secs = int(a["in_minutes"]) * 60
    out = _shutdown_tool(["/s", "/t", str(secs)], "timed shutdown")
    return {"in_minutes": int(a["in_minutes"]), "seconds": secs, **out,
            "note": "say 'shutdown cancel koro' to call it off"}


def _cancel_shutdown(ex: Executor, a: dict) -> dict:
    out = _shutdown_tool(["/a"], "cancelling a shutdown")
    return {"cancelled": True, **out}


def _windows_named(ex: Executor, name: str) -> list[str]:
    """Window titles matching a name substring (shared by browser_key)."""
    from .window_manager import WindowManager
    titles = []
    for w in WindowManager().enumerate_windows():
        title = str(w.get("title") or "")
        if title.strip() and name.lower() in title.lower():
            titles.append(title)
    return titles


def _browser_key(ex: Executor, a: dict) -> dict:
    action = a["action"]
    if ex.inputs is None:
        raise ToolFailed("no keyboard backend is installed here — browser navigation keys need one")
    wins = _windows_named(ex, "Chrome")
    if not wins:
        raise ToolFailed("no Chrome window is open to send that key to")
    fg = wins[0]
    keys = {"back": "{Browser_Back}", "forward": "{Browser_Forward}",
            "reload": "{F5}"}[action]
    ex.inputs.type_keys(fg, keys)
    return {"window": fg, "action": action, "keys_sent": keys}


_MEDIA_EXTS = frozenset({".mp3", ".wav", ".flac", ".m4a", ".ogg", ".wma",
                         ".mp4", ".mkv", ".webm", ".avi", ".mov"})


def _play_media(ex: Executor, a: dict) -> dict:
    if ex.launcher is None:
        raise ToolFailed(
            "no app launcher is installed here — open_app / play_media need one")
    p = ex._p(a["path"])
    target = p
    if p.is_dir():
        songs = sorted(f for f in p.iterdir()
                       if f.is_file() and f.suffix.lower() in _MEDIA_EXTS)
        if not songs:
            raise ToolFailed(f"no music or video file found in {p}")
        target = songs[0]
    if not target.is_file():
        raise ToolError(f"not found: {p}")
    if target.suffix.lower() not in _MEDIA_EXTS:
        raise ToolFailed(f"{target.name} does not look like a media file")
    ex.launcher.start_file(str(target))  # raises ToolFailed if the player refuses
    return {"path": str(target), "opened": True, "from_folder": p.is_dir(),
            "note": "opened with the default player (no player tracking)"}



TOOLS: dict[str, Callable[[Executor, dict], dict]] = {
    "read_file": _read_file,
    "write_file": _write_file,
    "trash": _trash,
    # v13.15 — the "add all 14" round (R0/R1 run instantly; R2 are the file
    # operations + reading an image with the vision model).
    "search_files": _search_files,
    "get_clipboard": _get_clipboard,
    "set_clipboard": _set_clipboard,
    "list_windows": _list_windows,
    "lock_pc": _lock_pc,
    "calculate": _calculate,
    "set_reminder": _set_reminder,
    "read_image_file": _read_image_file,
    "rename_file": _rename_file,
    "copy_file": _copy_file,
    "move_file": _move_file,
    "zip_folder": _zip_folder,
    "unzip_archive": _unzip_archive,
    "read_document": _read_document,
    "write_document": _write_document,
    "edit_spreadsheet": _edit_spreadsheet,
    "office_status": _office_status,
    "office_insert_text": _office_insert_text,
    "office_set_cell": _office_set_cell,
    "list_app_recipes": _list_app_recipes,
    "forget_recipe": _forget_recipe,
    "search_browser": _search_browser,
    "browser_key": _browser_key,
    "play_media": _play_media,
    # v13.15.1 — recycle bin + timed shutdown (chat-only: a misheard voice
    # word must never empty the bin or power the PC off)
    "empty_recycle_bin": _empty_recycle_bin,
    "shutdown_pc": _shutdown_pc,
    "cancel_shutdown": _cancel_shutdown,
    "open_app": _open_app,
    # v13.26.31 — CDP Phase B launch + MCP resources (see handlers above).
    "open_cdp_chrome": _open_cdp_chrome,
    "mcp_resource": _mcp_resource,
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
    "double_click": _double_click,
    "screen_type": _screen_type,
    # v13.12 — the Computer Use Engine (5 verbs; click is R1 — the user asked for it).
    "capture_screen": _capture_screen,
    "analyze_screen": _analyze_screen,
    "find_ui_element": _find_ui_element,
    "click_ui_element": _click_ui_element,
    "verify_action": _verify_action,
    "media_control": _media_control,
    "close_browser_tab": _close_browser_tab,
    "new_browser_tab": _new_browser_tab,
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
    "set_window_state": _set_window_state,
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
