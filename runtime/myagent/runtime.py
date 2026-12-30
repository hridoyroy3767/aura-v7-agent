"""The runtime object the host talks to: IPC in, tasks out, evidence back.

This is the seam P1 asks for. `Runtime.wire(bridge)` registers exactly the ops that exist in
contracts/ipc.schema.json, and every command goes through the same five steps:

    task → planner → policy gate → executor → verifier

Nothing in this file can skip a step, and nothing returns "success" without evidence.
"""
from __future__ import annotations

import logging
import os
import pathlib
import sys
import time
import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any

from .api.ipc import Bridge
from .errors import AuraError, Code, StepBudgetExceeded, UpgradeRefused
from .diagnostics.audit import AuditLog
from .diagnostics.health import health_report
from .orchestration.agent_prefs import load_agent_prefs, save_agent_prefs
from .orchestration.input_router import AgentRequest, Router as InputRouter
from .orchestration.planner import PlanResult, Planner
from .orchestration.persona import get_persona
from .orchestration.recovery import Recovery
from .orchestration.session import SessionManager
from .orchestration.verifier import Verifier
from .memory.embeddings import make_embedder
from .emotion.emotion_engine import EmotionEngine
from .memory.manager import (MemoryManager, load_memory_prefs, prune_on_boot,
                             save_memory_prefs)
from .perception.capture import Frame
from .perception.ocr import ContextExtractor
from .policy.policy import PolicyEngine, Verdict, load_registry
from .providers.router import Message, Router
from .storage.db import Store
from .task import IllegalTransition, State, Task
from .tools.executor import Evidence, Executor, known_written_paths

log = logging.getLogger("aura.runtime")


def _describe_pending(verb: str, args: dict) -> str:
    """v13.25.11 — one honest line for the approval banner: what will happen,
    to which target, and whether it is reversible. Derived ONLY from the
    pending verb+args (the exact payload the approval token binds), plus the
    target's current size/existence at park time — handle_confirm re-derives
    it and fails closed if it changed. The banner can never promise
    something the execution will not do."""
    def _p(key: str) -> str:
        return str(args.get(key) or "")

    def _exists(path: str) -> bool:
        try:
            return bool(path) and pathlib.Path(path).exists()
        except OSError:
            return False

    if verb == "write_file":
        t = _p("path")
        if _exists(t):
            try:
                size = pathlib.Path(t).stat().st_size
            except OSError:
                size = -1
            suffix = (f" ({size} bytes — will be replaced, not reversible)"
                      if size >= 0 else " (will be replaced, not reversible)")
            return f"Overwrite existing file {t}{suffix}"
        n = len(str(args.get("content") or "").encode("utf-8", "replace"))
        return f"Create new file {t} ({n} bytes)"
    if verb == "edit_spreadsheet":
        t = _p("path")
        cells = args.get("cells") or {}
        n = len(cells) if isinstance(cells, dict) else 0
        return (f"Modify existing spreadsheet {t} ({n} cells — previous values replaced)"
                if _exists(t) else f"Create spreadsheet {t} ({n} cells)")
    if verb in ("move_file", "copy_file", "rename_file"):
        src = _p("path")
        if verb == "rename_file":
            dst = str(pathlib.Path(src).parent / _p("new_name")) if src else _p("new_name")
        else:
            dst = _p("dest")
            if src and dst and pathlib.Path(dst).is_dir():
                dst = str(pathlib.Path(dst) / pathlib.Path(src).name)
        label = {"move_file": "Move", "copy_file": "Copy",
                 "rename_file": "Rename"}[verb]
        note = " (destination already exists)" if _exists(dst) else ""
        return f"{label} {src} → {dst}{note}"
    if verb == "zip_folder":
        return f"Zip folder {_p('path')} → {_p('dest')}"
    if verb == "trash":
        return f"Move to trash: {_p('path')} (recoverable from the Recycle Bin)"
    if verb == "send_message":
        text = str(args.get("text") or "")
        return f"Send a message via {_p('channel') or 'messaging'}: “{text[:80]}”"
    if verb == "submit_form":
        return f"Submit the form at {_p('url')}"
    if verb == "empty_recycle_bin":
        return "Empty the Recycle Bin — permanently deletes everything in it"
    if verb == "shutdown_pc":
        return "Shut down this PC"
    target = _p("path") or _p("url") or _p("dest")
    return f"{verb} {target}".strip()


@dataclass
class Runtime:
    router: Router
    store: Store
    engine: PolicyEngine = field(default_factory=PolicyEngine)
    executor: Executor | None = None
    bridge: Bridge | None = None
    tasks: dict[str, Task] = field(default_factory=dict)
    pending: dict[str, dict] = field(default_factory=dict)      # approval_id → {task_id, verb, args}
    ran_prefix: dict[str, set[int]] = field(default_factory=dict)  # task_id → ALLOW step indexes already run
    inbox: "InputRouter" = field(default_factory=InputRouter)
    extractor: ContextExtractor = field(default_factory=ContextExtractor)
    verifier: Verifier = field(default_factory=Verifier)
    recovery: Recovery = field(default_factory=Recovery)
    audit: AuditLog | None = None
    sessions: SessionManager | None = None
    memory_manager: MemoryManager | None = None
    contexts: list[AgentRequest] = field(default_factory=list)  # bounded, latest last

    def __post_init__(self):
        self.executor = self.executor or Executor(engine=self.engine)
        # one store, one truth: drafts are written to the same SQLite the traces go to
        self.executor.outbox.store = self.store
        self.executor.tool_results = self.store  # v13.25.10: known-written-paths for overwrite rule
        self.sessions = self.sessions or SessionManager(self.store)
        # v13.24: the manager gets the Gemini embedder (same key/env the chat
        # providers use). No key -> configured() False -> keyword-only search.
        self.memory_manager = self.memory_manager or MemoryManager(self.store, embedder=make_embedder())
        prune_on_boot(self.store)  # v13.26.14: retention enforced at startup too, not only on save
        self._extraction_tasks: set = set()  # fire-and-forget automatic-memory passes
        self.emotion = EmotionEngine()       # v13.25: in-memory emotion state (never persisted)
        self.executor.memory = self.memory_manager   # v7.9: verbs reach user-owned memories
        self.executor.store = self.store   # v13.26.15: PC-control gate reads prefs per call
        from .storage.db import RecipeStore, ReminderStore        # v13.15: set_reminder backs onto the store
        if getattr(self.executor, "reminders", None) is None:
            self.executor.reminders = ReminderStore(self.store)
        # v13.20: app-recipe memory — successful multi-step runs are remembered
        # and offered to the planner as hints on similar future goals.
        self.recipes = RecipeStore(self.store)
        if getattr(self.executor, "recipes", None) is None:
            self.executor.recipes = self.recipes
        self.audit = self.audit or AuditLog(self.store.conn)
        # v13.26 — Dynamic Skill Engine: best-effort like recipes; a broken
        # skills store must never stop the runtime from answering.
        self.skills = None
        try:
            from .skills.manager import SkillManager
            _registry = load_registry()
            self.skills = SkillManager(self.store.conn, tool_verbs=set(_registry))
            self.skills.ensure_builtins()
        except Exception as exc:  # noqa: BLE001
            log.warning("skill engine unavailable: %s", exc)
            _registry = load_registry()
        self.planner = Planner(self.router, self.engine, _registry)
        # MCP Phase 1 — Universal MCP Manager: best-effort like skills; a
        # broken mcp_servers.json must never stop the runtime. The SAME
        # registry dict is shared with the policy engine, because the
        # engine otherwise loads its own copy and would DENY every dynamic
        # MCP verb as "not in contract". Discovered tools register into it
        # on connect and unregister on disconnect.
        self.mcp = None
        try:
            from .mcp.manager import McpManager
            self.mcp = McpManager()
            self.engine.registry = _registry

            def _mcp_bridge(cfg, tools, added):
                for tool in tools:
                    if added:
                        _registry[tool.verb] = tool.planner_entry()
                    else:
                        _registry.pop(tool.verb, None)

            self.mcp.set_bridge(_mcp_bridge)
            self.executor.mcp = self.mcp
        except Exception as exc:  # noqa: BLE001
            log.warning("mcp manager unavailable: %s", exc)
            self.executor.mcp = None

    # ── plumbing ───────────────────────────────────────────────────────────
    def wire(self, bridge: Bridge) -> Bridge:
        """Register the contract's ops. Any op that is not in the contract cannot be wired."""
        self.bridge = bridge
        # v13.26.16: Settings → Agent limits read per call by the Bridge
        # limiter (max_concurrent_tasks), so the page is the runtime's truth.
        bridge.prefs_loader = lambda: load_agent_prefs(self.store)

        @bridge.op("UserCommand")
        async def user_command(payload: dict) -> dict:
            return await self.handle_command(payload["text"], lang=payload.get("lang", "bn"),
                                             session_id=payload.get("session_id"),
                                             untrusted=payload.get("untrusted_source", False),
                                             persona_id=payload.get("persona_id"),
                                             use_memory_context=payload.get("use_memory_context", False),
                                             memory_ids=payload.get("memory_ids"),
                                             use_screen_context=payload.get("use_screen_context", False),
                                             screen_window=payload.get("screen_window"))

        @bridge.op("ConfirmResult")
        async def confirm_result(payload: dict) -> dict:
            # v13.10: approving a step RUNS it — off the loop thread, same as above
            return await asyncio.to_thread(
                self.handle_confirm, payload["approval_id"], payload["decision"])

        @bridge.op("TaskList")
        async def task_list(payload: dict) -> dict:
            return self.handle_task_list(payload)

        @bridge.op("CancelTask")
        async def cancel_task(payload: dict) -> dict:
            t = self.tasks.get(payload["task_id"])
            if not t or t.terminal:
                raise AuraError("no such task", code=Code.E_CANCELLED)
            try:
                t.to(State.CANCELLED)
            except IllegalTransition as exc:
                raise AuraError(str(exc), code=Code.E_SCHEMA_INVALID) from exc
            self._persist_task_state(t)
            self.store.trace(t.id, 99, "cancelled", {"by": "user"})
            return {"task_id": t.id, "state": t.state.value}

        # v13.26.44 — the Tasks-page Pause/Resume buttons are REAL now. Pause
        # takes effect at the next step boundary (_pause_gate in _execute):
        # the step in flight finishes (a tool call is never interrupted
        # mid-flight), then the worker waits until resume or cancel.
        @bridge.op("PauseTask")
        async def pause_task(payload: dict) -> dict:
            t = self.tasks.get(payload["task_id"])
            if not t:
                raise AuraError("no such task", code=Code.E_SCHEMA_INVALID)
            if t.state is not State.EXECUTING:
                raise AuraError(
                    f"only a running task can be paused (this one is {t.state.value})",
                    code=Code.E_SCHEMA_INVALID)
            t.to(State.PAUSED)
            self._persist_task_state(t)
            self.store.trace(t.id, 99, "pause_requested", {"by": "user"})
            return {"task_id": t.id, "state": t.state.value}

        @bridge.op("ResumeTask")
        async def resume_task(payload: dict) -> dict:
            t = self.tasks.get(payload["task_id"])
            if not t:
                raise AuraError("no such task", code=Code.E_SCHEMA_INVALID)
            if t.state is not State.PAUSED:
                raise AuraError(
                    f"only a paused task can be resumed (this one is {t.state.value})",
                    code=Code.E_SCHEMA_INVALID)
            t.to(State.EXECUTING)
            self._persist_task_state(t)
            self.store.trace(t.id, 99, "resume_requested", {"by": "user"})
            return {"task_id": t.id, "state": t.state.value}

        @bridge.op("HealthProbe")
        async def health(payload: dict) -> dict:
            return self.health(deep=bool(payload.get("deep")))

        # AUTH-01/02 (v13.26.42) — owner speaker verification, on-device.
        # Handlers are thin: all logic lives in myagent.voiceprint.service.
        # Embedding runs off the event loop (ONNX CPU inference).
        @bridge.op("VoiceEnroll")
        async def voice_enroll(payload: dict) -> dict:
            from .voiceprint import service as voiceprint_service

            return await asyncio.to_thread(voiceprint_service.enroll, payload["samples"])

        @bridge.op("VoiceVerify")
        async def voice_verify(payload: dict) -> dict:
            from .voiceprint import service as voiceprint_service

            return await asyncio.to_thread(voiceprint_service.verify, payload["audio"])

        @bridge.op("VoiceProfile")
        async def voice_profile(payload: dict) -> dict:
            from .voiceprint import service as voiceprint_service
            from .voiceprint.embedder import ensure_model_async, model_ready

            action = str(payload.get("action") or "status")
            if action == "delete":
                return await asyncio.to_thread(voiceprint_service.delete_profile)
            if action == "download_model":
                ensure_model_async()
                return {"ok": True, "model_ready": model_ready(), **voiceprint_service.profile_status()}
            return voiceprint_service.profile_status()

        @bridge.op("ToolInvoke")
        async def tool_invoke(payload: dict) -> dict:
            return await self.handle_tool_invoke(payload)

        @bridge.op("MemoryManage")
        async def memory_manage(payload: dict) -> dict:
            return self.handle_memory_manage(payload)

        @bridge.op("SoulGet")
        async def soul_get(payload: dict) -> dict:
            return self.handle_soul_get()

        @bridge.op("SoulPut")
        async def soul_put(payload: dict) -> dict:
            return self.handle_soul_put(payload)

        @bridge.op("SkillList")
        async def skill_list(payload: dict) -> dict:
            return self.handle_skill_list()

        @bridge.op("SkillGet")
        async def skill_get(payload: dict) -> dict:
            return self.handle_skill_get(payload)

        @bridge.op("SkillImport")
        async def skill_import(payload: dict) -> dict:
            return self.handle_skill_import(payload)

        # ── MCP Phase 1: Universal MCP Manager ops ────────────────────────
        @bridge.op("McpServers")
        async def mcp_servers(payload: dict) -> dict:
            return self.handle_mcp_servers()

        @bridge.op("McpAddServer")
        async def mcp_add_server(payload: dict) -> dict:
            return await asyncio.to_thread(
                self.handle_mcp_add_server, payload)

        @bridge.op("McpRemoveServer")
        async def mcp_remove_server(payload: dict) -> dict:
            return await asyncio.to_thread(
                self.handle_mcp_remove_server, payload)

        @bridge.op("McpServerAction")
        async def mcp_server_action(payload: dict) -> dict:
            return await asyncio.to_thread(
                self.handle_mcp_server_action, payload)

        @bridge.op("McpConfigure")
        async def mcp_configure(payload: dict) -> dict:
            return self.handle_mcp_configure(payload)

        @bridge.op("McpReadResource")
        async def mcp_read_resource(payload: dict) -> dict:
            return await asyncio.to_thread(
                self.handle_mcp_read_resource, payload)

        @bridge.op("SkillEnable")
        async def skill_enable(payload: dict) -> dict:
            return self.handle_skill_enable(payload)

        @bridge.op("SkillDisable")
        async def skill_disable(payload: dict) -> dict:
            return self.handle_skill_disable(payload)

        @bridge.op("SkillConfigure")
        async def skill_configure(payload: dict) -> dict:
            return self.handle_skill_configure(payload)

        @bridge.op("SkillDelete")
        async def skill_delete(payload: dict) -> dict:
            return self.handle_skill_delete(payload)

        @bridge.op("SkillHistory")
        async def skill_history(payload: dict) -> dict:
            return self.handle_skill_history(payload)

        @bridge.op("SkillDrafts")
        async def skill_drafts(payload: dict) -> dict:
            return self.handle_skill_drafts()

        @bridge.op("SkillDraftApprove")
        async def skill_draft_approve(payload: dict) -> dict:
            return self.handle_skill_draft_approve(payload)

        @bridge.op("SkillDraftReject")
        async def skill_draft_reject(payload: dict) -> dict:
            return self.handle_skill_draft_reject(payload)

        @bridge.op("SkillExecute")
        async def skill_execute(payload: dict) -> dict:
            return await self.handle_skill_execute(payload)

        @bridge.op("SkillMarketplace")
        async def skill_marketplace(payload: dict) -> dict:
            return self.handle_skill_marketplace(payload)

        @bridge.op("SkillMarketplaceInstall")
        async def skill_marketplace_install(payload: dict) -> dict:
            return self.handle_skill_marketplace_install(payload)

        @bridge.op("SkillSyncExport")
        async def skill_sync_export(payload: dict) -> dict:
            return self.handle_skill_sync_export(payload)

        @bridge.op("SkillSyncImport")
        async def skill_sync_import(payload: dict) -> dict:
            return self.handle_skill_sync_import(payload)

        @bridge.op("SkillExecutableTrust")
        async def skill_executable_trust(payload: dict) -> dict:
            return self.handle_skill_executable_trust(payload)

        @bridge.op("SkillExecutableSet")
        async def skill_executable_set(payload: dict) -> dict:
            return self.handle_skill_executable_set(payload)

        @bridge.op("IntakeFrame")
        async def intake_frame(payload: dict) -> dict:
            # v13.10: frame OCR is synchronous and can take seconds — off the loop
            return await asyncio.to_thread(self.handle_intake, payload)

        @bridge.op("ScreenPreview")
        async def screen_preview(payload: dict) -> dict:
            # v13.12 — MEDIA LINK (STONIC-faithful): one capture for the panel
            # preview; read → base64 → delete, all here (a preview never stays
            # on disk). Runs the real take_screenshot verb behind the same
            # policy gate every other tool call goes through.
            return await asyncio.to_thread(self.handle_screen_preview)

        @bridge.op("UpdateOffer")
        async def update_offer(payload: dict) -> dict:
            """An offer is *verified*, never installed, from this path.

            Installing touches the installed binary, which the runtime process must not do
            while it is running: the host applies it after the user accepts. So this handler
            answers "is this offer signed, newer, and for my channel?" and refuses everything
            else with E_UPGRADE_REFUSED.
            """
            return self.check_update_offer(payload)

        return bridge

    def handle_screen_preview(self) -> dict:
        """v13.12 — one screenshot for the MEDIA LINK panel (STONIC's
        /v1/computer/screenshot): capture, encode, DELETE, return. Honest when
        the capture backend is missing — E_RUNTIME_DOWN, never a fake image."""
        import base64 as _b64

        if getattr(self.executor, "screen", None) is None:
            raise AuraError("screen capture backend is not installed (needs Windows)",
                            code=Code.E_RUNTIME_DOWN)
        ev = self.executor.execute("take_screenshot", {})
        path = pathlib.Path(str(ev.data["path"]))
        try:
            data = _b64.b64encode(path.read_bytes()).decode()
        finally:
            try:
                path.unlink(missing_ok=True)   # STONIC's rule: previews are not kept
            except OSError:
                pass
        return {"image_b64": data,
                "width": ev.data.get("width"),
                "height": ev.data.get("height")}

    # ── intake (P6) ────────────────────────────────────────────────────────
    def handle_intake(self, payload: dict) -> dict:
        """A frame from the host: size-bounded, PII-redacted, labelled untrusted.

        `source` decides what it means: `text` is decoded as UTF-8 and read; `screen` is a
        captured PNG that needs an OCR backend or a UI tree — with neither, this raises
        `E_TOOL_FAILED` rather than describing a screen it cannot see.
        """
        import base64
        source = str(payload.get("source", "text"))
        try:
            blob = base64.b64decode(payload.get("bytes_b64") or "", validate=True)
        except Exception as exc:
            raise AuraError(f"bytes_b64 is not valid base64: {exc}", code=Code.E_SCHEMA_INVALID) from exc
        if len(blob) > 4 * 1024 * 1024:
            raise AuraError(f"frame is {len(blob)} bytes > 4 MB", code=Code.E_PAYLOAD_TOO_LARGE)

        meta = payload.get("meta") or {}
        if source == "text":
            try:
                text = blob.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AuraError("text frame is not UTF-8", code=Code.E_SCHEMA_INVALID) from exc
            req = self.inbox.admit(text=text, source=f"ipc:text:{meta.get('origin', 'host')}",
                                   trusted_user_text=False)
        elif source == "screen":
            frame = Frame(png=blob, dpi=int(meta.get("dpi", 96)),
                          window_title=str(meta.get("window", ""))[:120])
            raw = self.extractor.extract(frame)          # raises E_TOOL_FAILED with no backend
            req = self.inbox.admit(text=raw.text, source=raw.source)
        elif source == "voice":
            # no STT backend exists in this build; a transcript frame is text, an audio frame is not
            try:
                text = blob.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AuraError("no speech-to-text backend installed",
                                code=Code.E_TOOL_FAILED) from exc
            req = self.inbox.admit(text=text, source="ipc:voice-transcript")
        else:                                              # os_event
            try:
                text = blob.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AuraError("os_event frame is not UTF-8", code=Code.E_SCHEMA_INVALID) from exc
            req = self.inbox.admit(text=text, source="ipc:os_event")

        self.contexts.append(req)
        del self.contexts[:-20]                            # bounded: latest 20
        self.store.trace("intake", len(self.contexts), "intake_frame", req.to_dict())
        return {**req.to_dict(), "suspicious": bool(req.signals)}

    # ── updates ────────────────────────────────────────────────────────────
    def check_update_offer(self, payload: dict) -> dict:
        """Verify an UpdateOffer against the trusted key ring. Never installs."""
        try:
            from installer.updater import KeyRing, Updater, UpgradeRefused as Refused
        except ImportError:
            # installer/ sits at the repo root, which is not always on sys.path when the
            # runtime is imported from runtime/. One explicit, narrow fallback — and if that
            # fails too, the refusal is still E_UPGRADE_REFUSED rather than a crash.
            root = pathlib.Path(__file__).resolve().parents[2]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            try:
                from installer.updater import KeyRing, Updater, UpgradeRefused as Refused
            except ImportError as exc:
                raise UpgradeRefused(f"updater unavailable: {exc}") from exc

        home = pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))
        up = Updater(keyring=KeyRing.load(home / "keys.json"),
                     state_path=home / "update_state.json")
        try:
            result = up.check(payload)
        except Refused as exc:
            raise UpgradeRefused(exc.reason) from exc
        self.store.trace("update", 1, "offer_checked",
                         {"version": result["version"], "newer": result["newer"],
                          "key_id": result["key_id"]})
        return result

    # ── the five steps ─────────────────────────────────────────────────────
    async def handle_command(self, text: str, *, lang: str = "bn", session_id: str | None = None,
                             untrusted: bool = False, persona_id: str | None = None,
                             use_memory_context: bool = False,
                             memory_ids: list[str] | None = None,
                             use_screen_context: bool = False,
                             screen_window: str | None = None,
                             _forced_skill_id: str | None = None) -> dict:
        # v13.11 field diagnostics: the runtime.log never carried the user's own
        # words, so a field log could not answer "which command was this?".
        # The text is the user's, on the user's own machine, already stored in
        # the session DB — a local log line is the honest way to debug routing.
        log.info("command[%s]: %s", lang, " ".join(str(text).split())[:300])
        task = Task(uuid.uuid4().hex[:12])
        self.tasks[task.id] = task
        sid = session_id or self.store.create_session(title=text[:60])
        # v13.0 — the task record is real from the first moment: goal = the user's words.
        self.store.save_task(task.id, session_id=sid, goal=text, state=task.state.value)
        history = self.sessions.context(sid) if self.sessions else None
        self.store.add_turn(sid, "user", text, lang=lang, trace_id=task.id, trusted=not untrusted)
        self.store.trace(task.id, 1, "received", {"text": text, "lang": lang, "untrusted": untrusted})

        screen_info: dict | None = None
        screen_block: str | None = None
        try:
            task.to(State.INTERPRETING)
            try:
                get_persona(persona_id)
            except ValueError as exc:
                raise AuraError("unsupported persona profile", code=Code.E_SCHEMA_INVALID) from exc
            selected_memories: list[dict] = []
            auto_memories: list[dict] = []
            if memory_ids and not use_memory_context:
                raise AuraError("memory IDs require explicit per-request consent", code=Code.E_POLICY_DENY)
            if use_memory_context:
                selected_memories = self.memory_manager.select_for_context(memory_ids or [], consent=True)
            elif not untrusted:
                # v7.7 auto-recall: a trusted user line silently gets the memories the user
                # saved themselves (provenance user_explicit, consented). Untrusted input
                # (screen text) NEVER triggers recall — it cannot even read the memories.
                auto_memories = self.memory_manager.recall(text, limit=3)
            # G2 — the screen loop: consent + a named window, then capture → OCR → admit.
            # A capture without consent (or consent without a window) is a schema error, not
            # a silent no-op; a missing backend fails the task loudly (E_TOOL_FAILED).
            if use_screen_context or screen_window:
                if not (use_screen_context and screen_window):
                    raise AuraError(
                        "screen capture needs both consent and a named window "
                        "(use_screen_context together with screen_window)",
                        code=Code.E_SCHEMA_INVALID)
                broker = self.executor.broker
                frame = broker.capture(screen_window, broker.token)   # runtime-owned token
                raw = self.extractor.extract(frame)                  # raises with no backend
                req = self.inbox.admit(text=raw.text, source=raw.source)
                self.contexts.append(req)
                del self.contexts[:-20]                              # bounded: latest 20
                screen_block = req.text                              # redacted, always untrusted
                screen_info = {"window": frame.window_title or screen_window, "kind": raw.kind,
                               "chars": len(req.text), "untrusted": True,
                               "suspicious": bool(req.signals)}
                self.store.trace("intake", len(self.contexts), "screen_context", screen_info)
            blocks = ([text] if untrusted else [])
            if screen_block is not None:
                blocks.append(screen_block)
            memory_context = selected_memories or auto_memories
            # v13.8 — the spoken ordinal follow-up ("থার্ড গানটি চালাও") is answered
            # from the REMEMBERED shown list, deterministically, before any model
            # runs — the standing requirement is "play that ordinal FROM THE SHOWN
            # RESULT LIST", and a model re-search could return a different order.
            plan: PlanResult | None = None
            if not untrusted:
                from .orchestration.local_intents import ordinal_song_index
                ordinal = ordinal_song_index(text)
                if ordinal is not None:
                    media = getattr(self, "last_media", None)
                    rows = media.get("results") if isinstance(media, dict) else None
                    if rows and 1 <= ordinal <= len(rows):
                        row = rows[ordinal - 1]
                        from .orchestration.planner import PlannedStep
                        step_args = {"url": str(row.get("url") or "")}
                        decision = self.engine.decide("open_url", step_args, untrusted_source=False)
                        plan = PlanResult(
                            steps=[PlannedStep("open_url", step_args,
                                               f"play song #{ordinal} from the shown list: "
                                               f"{row.get('title') or row.get('url')}", decision)],
                            blocked=[], question=None, provider="local",
                            needs_approval=1 if decision.verdict is Verdict.CONFIRM else 0,
                            denied=1 if decision.verdict is Verdict.DENY else 0)
                    else:
                        have = len(rows) if rows else 0
                        question = ("I do not have that many songs on the list"
                                    if have else
                                    "There is no song list yet — play a song first "
                                    "(for example: play <song name> song), then say "
                                    "'first song' / 'second song' / 'third song'.")
                        if have and ordinal > have:
                            question = (f"The list only has {have} song(s) — say a number "
                                        f"from 1 to {have}.")
                        plan = PlanResult(steps=[], blocked=[], question=question, provider="local",
                                          needs_approval=0, denied=0)
            # v13.25: defaults for the local-plan shortcut above (ordinal
            # commands build their plan without the planner block below).
            if plan is None and not untrusted and not blocks \
                    and getattr(self, "skills", None) is not None:
                # v13.26.1 — spoken/chat learned-draft approval ("approve
                # the <name> skill", "pending skills dekhao"): deterministic,
                # before any model runs; the answer rides the same local
                # question path as the ordinal-song intent above.
                try:
                    from .skills.learned import draft_intent
                    _d_action, _d_hint = draft_intent(text)
                    if _d_action is not None:
                        _d_res = self.skills.act_on_draft_intent(_d_action, _d_hint)
                        plan = PlanResult(steps=[], blocked=[],
                                          question=str(_d_res.get("message") or ""),
                                          provider="local", needs_approval=0, denied=0)
                except Exception as exc:  # noqa: BLE001 — never break planning
                    log.warning("skill draft intent skipped: %s", exc)
            emotion_hint, emotion_state = None, None
            if plan is None:
                # v13.20: offer the planner a proven recipe when this goal
                # closely matches a past success (experience-memory hint,
                # untrusted-framed like recalled memories; best-effort).
                try:
                    from .orchestration.recipes import format_hint, normalize_goal
                    match = self.recipes.find_match(normalize_goal(text))
                    if match is not None:
                        hint = {"id": f"recipe-{match['id']}", "kind": "recipe",
                                "provenance": "successful-run memory",
                                "text": format_hint(match)}
                        memory_context = [hint] + list(memory_context or [])
                except Exception:  # noqa: BLE001 — a hint must never break planning
                    pass
                # v13.21: the Soul shapes every reply's tone/identity — read
                # fresh per command so a save applies to the NEXT reply,
                # exactly as the Soul page promises. Best-effort: a broken
                # store must never break planning (load_soul already falls
                # back to defaults; this guards the rest).
                # v13.25 — emotion & empathy: read this trusted line's signals
                # and hand the planner a tone hint (None when the toggle is off
                # or the evidence is thin/neutral — never a guessed label).
                emotion_hint, emotion_state = self._emotion_hint_for(text, history, sid)
                try:
                    from .orchestration.soul import load_soul, soul_prompt
                    soul_text = soul_prompt(load_soul(self.store)) or None
                except Exception:  # noqa: BLE001
                    soul_text = None
                # v13.26 Skill Engine: match an enabled skill by metadata and
                # hand the planner its capped context (progressive disclosure).
                # Never on untrusted screen text — a skill must not be chosen
                # by page/OCR content. Best-effort: matching never breaks planning.
                skill_record = None
                skill_context = None
                skill_hist_id = None
                if getattr(self, "skills", None) is not None:
                    try:
                        if _forced_skill_id:
                            skill_context = self.skills.context_for(_forced_skill_id)
                            _row = self.skills.require(_forced_skill_id)
                            skill_record = {"id": _forced_skill_id, "name": _row.get("name", _forced_skill_id),
                                            "_score": None, "_forced": True}
                        elif not blocks:
                            skill_record, skill_context = self.skills.match_context(text)
                    except AuraError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        log.warning("skill matching skipped: %s", exc)
                        skill_record = None
                        skill_context = None
                _skill_info = None
                if skill_record:
                    _skill_info = {"id": skill_record["id"], "name": skill_record.get("name", skill_record["id"]),
                                   "score": skill_record.get("_score"),
                                   "forced": bool(skill_record.get("_forced"))}
                plan = await self.planner.plan(text, lang=lang, persona_id=persona_id,
                                                       soul=soul_text,
                                                       emotion_hint=emotion_hint,
                                                       skill_context=skill_context,
                                                       context=history.messages if history else None,
                                                       untrusted_blocks=blocks or None,
                                                       memory_context=memory_context or None,
                                                       memory_trusted=bool(auto_memories) and not selected_memories,
                                                       tool_results=self._executor_tool_results())
        except StepBudgetExceeded as exc:
            task.to(State.FAILED); task.error_code = exc.code.value
            self.store.trace(task.id, 2, "failed", {"code": exc.code.value})
            self.store.save_task(task.id, session_id=sid, goal=text, state=task.state.value,
                                 error_code=task.error_code, ended=True)
            return {"task_id": task.id, "session_id": sid, "state": task.state.value, "error": exc.to_dict()}
        except AuraError as exc:
            task.to(State.FAILED); task.error_code = exc.code.value
            self.store.trace(task.id, 2, "failed", {"code": exc.code.value, "msg": str(exc)})
            self.store.save_task(task.id, session_id=sid, goal=text, state=task.state.value,
                                 error_code=task.error_code, ended=True)
            return {"task_id": task.id, "session_id": sid, "state": task.state.value, "error": exc.to_dict()}

        skill_record = locals().get("skill_record")
        skill_hist_id = None
        _skill_info = locals().get("_skill_info")
        task.to(State.PLANNING)
        self.store.trace(task.id, 2, "plan", plan.to_dict())

        # everything in the plan must survive the gate before a human is even asked
        if plan.denied:
            task.to(State.POLICY_CHECK)
            task.to(State.CANCELLED)
            self.store.trace(task.id, 3, "denied", {"steps": [s.verb for s in plan.steps if s.decision.verdict is Verdict.DENY]})
            self.store.save_task(task.id, session_id=sid, goal=text, state=task.state.value,
                                 error_code=Code.E_POLICY_DENY.value, ended=True)
            return {"task_id": task.id, "session_id": sid, "state": task.state.value, "plan": plan.to_dict(),
                    **({"screen": screen_info} if screen_info else {}),
                    **({"memory": {"auto": [m["text"] for m in auto_memories]}} if auto_memories else {}),
                    "error": {"code": Code.E_POLICY_DENY.value, "message": "plan contains a denied step"}}

        task.to(State.POLICY_CHECK)
        if skill_record and getattr(self, "skills", None) is not None:
            skill_hist_id = self.skills.begin_execution(skill_record["id"], task.id)
        if plan.needs_approval:
            task.to(State.AWAITING_APPROVAL)
            approvals = []
            for idx, s in enumerate(plan.steps):
                if s.decision.verdict is Verdict.CONFIRM:
                    ap = self.engine.minter.mint(s.verb, s.args, s.decision.scope, self.engine.session)
                    aid = uuid.uuid4().hex
                    self.pending[aid] = {"task_id": task.id, "verb": s.verb, "args": s.args,
                                         "approval": ap, "step_index": idx,
                                         "risk_class": s.decision.risk_class,
                                         "detail": _describe_pending(s.verb, s.args),
                                         "prefix": plan.steps[:idx]}
                    approvals.append({"approval_id": aid, "verb": s.verb, "args": s.args,
                                      "risk_class": s.decision.risk_class, "expires_at": ap.expires_at,
                                      "detail": _describe_pending(s.verb, s.args)})
                    self.store.conn.execute(
                        "INSERT INTO approvals(id,action_hash,nonce,expires_at,decision) VALUES(?,?,?,?,NULL)",
                        (aid, ap.action_hash, ap.nonce, ap.expires_at))
            task.approval_id = approvals[0]["approval_id"] if approvals else None
            self.store.trace(task.id, 3, "awaiting_approval", {"count": len(approvals)})
            self.store.save_task(task.id, session_id=sid, goal=text, state=task.state.value)
            if skill_hist_id is not None and getattr(self, "skills", None) is not None:
                self.skills.finish_execution(skill_hist_id, skill_record["id"], False,
                                             error_summary="awaiting approval (not yet executed)",
                                             tools_used=[s.verb for s in plan.steps],
                                             status="awaiting_approval", count_usage=False)
            return {"task_id": task.id, "session_id": sid, "state": task.state.value, "plan": plan.to_dict(),
                    **({"skill": _skill_info} if _skill_info else {}),
                    **({"screen": screen_info} if screen_info else {}),
                    **({"memory": {"auto": [m["text"] for m in auto_memories]}} if auto_memories else {}),
                    "approvals": approvals}

        # v13.10 field fix (user runtime-3.log 2026-12-24: six runtime restarts in
        # a row, a 51 s ToolInvoke, "exceeded 90.0s" while the engine was healthy):
        # the executor is SYNCHRONOUS and used to run right here, on the IPC
        # event-loop thread — one slow tool (a vision click, a provider call)
        # froze every other request, including the host's health probes, so the
        # desktop shell concluded "the engine is down" and restarted a perfectly
        # healthy runtime. The executor now runs on a worker thread (the store's
        # sqlite connection is shared safely — see storage/db.py).
        result = await asyncio.to_thread(self._execute, task, plan)
        result["session_id"] = sid
        if _skill_info:
            result["skill"] = _skill_info
        if skill_hist_id is not None and getattr(self, "skills", None) is not None:
            _ok = str(result.get("state")) == State.COMPLETED.value
            _err = (result.get("error") or {}).get("message", "") if isinstance(result.get("error"), dict) else ""
            self.skills.finish_execution(
                skill_hist_id, skill_record["id"], _ok,
                result_summary=f"{len(plan.steps)} planned step(s), state={result.get('state')}",
                error_summary=str(_err), tools_used=[s.verb for s in plan.steps])
        # The plan travels with every completed result too — a local chatter answer
        # (plan.question) or a model clarifying question must reach the UI, and the
        # caller needs the step breakdown even when nothing needed approval.
        result["plan"] = plan.to_dict()
        if screen_info:
            result["screen"] = screen_info
        if auto_memories:
            # transparency: the reply says which saved memories it used
            result["memory"] = {"auto": [m["text"] for m in auto_memories]}
        if emotion_state:
            result["emotion"] = emotion_state
        # v7.1 research layer: after a search verb's rows are safely in `results`,
        # one bounded, citation-locked model call may restate them — never extend them.
        research = await self._summarize_search(plan, result, lang=lang)
        if research is not None:
            result["research"] = research
        due = self._collect_due_reminders()   # v13.15: surface anything now owed to the user
        if due:
            result["due_reminders"] = due
        self.store.save_task(task.id, session_id=sid, goal=text,
                             state=str(result.get("state", task.state.value)),
                             error_code=(result.get("error") or {}).get("code"),
                             ended=task.terminal)
        # v13.24 — automatic memory: a trusted line may teach AURA a durable
        # fact. Fire-and-forget (never delays this reply); the toggle and
        # categories gate inside. Untrusted lines (screen text) NEVER extract.
        if not untrusted:
            self._schedule_memory_extraction(text)
        return result

    def _collect_due_reminders(self) -> list[str]:
        """v13.15: reminder texts whose time has come (each delivered once).

        Checked at the end of a command and after a voice tool runs — AURA has
        no background ticker, so a due reminder surfaces on the user's next
        interaction rather than interrupting silence. Never raises.
        """
        store = getattr(getattr(self, "executor", None), "reminders", None)
        if store is None:
            return []
        try:
            return store.due()
        except Exception:  # noqa: BLE001 — a reminder must never break a reply
            return []

    async def handle_tool_invoke(self, payload: dict) -> dict:
        """Live voice's tool bridge: a model `toolCall` arrives here as IPC `ToolInvoke`.

        Always untrusted — a voice stream is not typed intent — so `decide()` does the
        whole job: contract check, jsonschema on the args, then execute. Since
        v13.16 the user's spoken instruction is the consent for every ALLOW verb:
        a refusal that only comes from the untrusted-source guard re-decides as
        trusted below and executes. v13.25.3: CONFIRM verdicts park as
        `pending_approval` instead of executing (generic path — EVERY
        CONFIRM verb parks, currently 9 in the contract; an earlier comment
        listing only the five high-impact ones was stale) — the
        frontend shows the same Allow/Deny banner as typed chat, waits, and
        the real result (or an honest timeout-denial) comes back to the model.
        R5 (run_shell) still refuses — its contract verdict is DENY either way.
        Other refusals come back as `{ok: false, error}` for the relay to say
        out loud, never as a silent no-op.
        """
        verb = payload.get("verb")
        args = payload.get("args")
        if not isinstance(verb, str) or not isinstance(args, dict):
            raise AuraError("ToolInvoke needs 'verb' (string) and 'args' (object)",
                            code=Code.E_SCHEMA_INVALID)
        spec = self.engine.registry.get(verb)
        if spec is None:
            raise AuraError(f"unknown tool {verb!r} — not in contract",
                            code=Code.E_SCHEMA_INVALID)
        decision = self.engine.decide(verb, args, untrusted_source=True,
                                       tool_results=self._executor_tool_results())
        # v13.11 field fix (user report 2026-12-24: "screen observation still
        # does not work"): the voice path refused EVERY R2 with
        # E_UNTRUSTED_INSTRUCTION — so the spoken screen verbs
        # (explain_screenshot / screen_click / screen_type) could literally
        # never run, and the model improvised "I cannot see the screen". A verb
        # on this path is the user's own spoken instruction relayed by the
        # model, so an untrusted-source refusal re-decides as trusted: since
        # v13.14.2 the trusted decision is ALLOW and the verb executes on the
        # ask. v13.16 widened the rescue from R2 to every risk class (the user:
        # "আমিই তো বলব" — every skill by voice); R5 still refuses because the
        # trusted decision for run_shell is DENY itself.
        if decision.verdict is not Verdict.ALLOW \
                and decision.code is Code.E_UNTRUSTED_INSTRUCTION:
            trusted = self.engine.decide(verb, args, untrusted_source=False,
                                         tool_results=self._executor_tool_results())
            if trusted.verdict in (Verdict.ALLOW, Verdict.CONFIRM):
                decision = trusted
        if decision.verdict is Verdict.CONFIRM:
            # v13.25.3 — park, never execute: mint the payload-bound token and
            # hand the frontend a pending approval (same shape as the chat
            # path's `approvals`). VoiceEngine.awaitVoiceApproval shows the
            # banner and waits ≤60 s; on timeout it denies via ConfirmResult,
            # so a parked action can never fire later on its own. Execution
            # happens only inside handle_confirm after a human "approve",
            # under the minted token (expiry + replay enforced by the minter).
            ap = self.engine.minter.mint(verb, args, decision.scope, self.engine.session)
            aid = uuid.uuid4().hex
            task = Task(uuid.uuid4().hex[:12])
            self.tasks[task.id] = task
            task.to(State.INTERPRETING)
            task.to(State.PLANNING)
            task.to(State.POLICY_CHECK)
            task.to(State.AWAITING_APPROVAL)
            self.pending[aid] = {"task_id": task.id, "verb": verb, "args": args,
                                 "approval": ap, "step_index": 0,
                                 "risk_class": decision.risk_class,
                                 "detail": _describe_pending(verb, args), "prefix": []}
            self.store.conn.execute(
                "INSERT INTO approvals(id,action_hash,nonce,expires_at,decision) VALUES(?,?,?,?,NULL)",
                (aid, ap.action_hash, ap.nonce, ap.expires_at))
            self.store.save_task(task.id, session_id="voice", goal=verb, state=task.state.value)
            return {"ok": False, "pending_approval": True, "task_id": task.id,
                    "approvals": [{"approval_id": aid, "verb": verb, "args": args,
                                   "risk_class": decision.risk_class,
                                   "expires_at": ap.expires_at,
                                   "detail": _describe_pending(verb, args)}]}
        if decision.verdict is not Verdict.ALLOW:
            raise AuraError(decision.reason or "tool refused on the voice path",
                            code=decision.code or Code.E_POLICY_DENY)
        task = Task(uuid.uuid4().hex[:12])
        self.tasks[task.id] = task
        # walk the contract's state machine honestly — a voice tool call is a task too
        task.to(State.INTERPRETING)
        task.to(State.PLANNING)
        task.to(State.POLICY_CHECK)
        task.to(State.EXECUTING)
        ev, err = await asyncio.to_thread(
            self._run_with_recovery, task, verb, args,
            risk_class=decision.risk_class or "")
        if err is not None:
            task.to(State.FAILED)
            self.store.trace(task.id, 4, "tool_failed", {"verb": verb, **err})
            return {"ok": False, "verb": verb, "task_id": task.id, "error": err}
        verified, verdict = self._verified_evidence(ev)
        due = self._collect_due_reminders()
        if due:
            verified["due_reminders"] = due
        if verdict.ok:
            task.to(State.VERIFYING)
            task.to(State.COMPLETED)
            self.audit.record(task_id=task.id, verb=verb, args=args,
                              risk_class=decision.risk_class or "", verdict="ALLOW",
                              result=ev.data, ms=ev.ms)
        else:
            task.to(State.FAILED)
            self.store.trace(task.id, 5, "verification_uncertain",
                             {"verb": verb, "reason": verdict.reason})
        return {"ok": verdict.ok, "verb": verb, "task_id": task.id,
                "result": verified, "verification": verdict.to_dict()}

    SEARCH_VERBS = ("search_web", "get_latest_news")

    @staticmethod
    def _pick_search_evidence(results) -> tuple[list[dict], str, bool] | None:
        """Which search step's rows the summary answers from: the LAST one.

        v13.26.34 field fix (session log 2026-12-30): a price question's
        plan ran `get_latest_news` first (served the previous question's
        cached news rows — `duplicate-served`, 0 ms) and `search_web`
        second with the right query. The summarizer took the FIRST step
        with rows, so the user got the previous question's news answer
        verbatim even though the Samsung search had succeeded. Rules:
        prefer the last step with rows that is NOT a duplicate-served
        copy (its `note` starts with "DUPLICATE SEARCH"); if every
        candidate is a duplicate, fall back to the last one. A stray
        early step (news habit, stale recipe hint) can no longer hijack
        the answer; single-step plans behave exactly as before.
        """
        candidates = []
        for r in results or []:
            data = r.get("data") or {}
            rows = data.get("results")
            if isinstance(rows, list) and rows:
                candidates.append((r, data, rows))
        if not candidates:
            return None
        chosen = next(
            (c for c in reversed(candidates)
             if not str(c[1].get("note") or "").startswith("DUPLICATE SEARCH")),
            candidates[-1])
        r, data, rows = chosen
        return rows, str(data.get("query") or ""), r.get("verb") == "get_latest_news"

    async def _summarize_search(self, plan: PlanResult, result: dict, *,
                                lang: str | None = None) -> dict | None:
        """The summarizer seam: rows in → short answer out, or answer=None kept raw.

        No router, no rows, or a provider failure all land here as `answer: None`
        (or no `research` key at all): the fetched rows remain the answer of record.
        """
        if result.get("state") != State.COMPLETED.value or self.router is None:
            return None
        if not any(s.verb in self.SEARCH_VERBS for s in plan.steps):
            return None
        picked = self._pick_search_evidence(result.get("results"))
        if not picked:
            return None                    # an empty result is reported as-is
        rows, query, news = picked
        from .research import compose, parse_answer
        system, user = compose(query, rows, news=news, lang=lang)
        try:
            completion = await self.router.complete(
                [Message(role="system", content=system, untrusted=False),
                 Message(role="user", content=user, untrusted=True)],
                max_tokens=600)
        except Exception:  # noqa: BLE001 — provider down: raw rows stay the answer
            return {"answer": None, "rows": len(rows), "provider": None}
        return {"answer": parse_answer(completion.text), "rows": len(rows),
                "provider": completion.provider}


    def _verified_evidence(self, evidence: Evidence) -> tuple[dict, Any]:
        result = evidence.to_dict()
        verification = self.verifier.verify(result)
        result["verification"] = verification.to_dict()
        return result, verification

    def _run_with_recovery(self, task: Task, verb: str, args: dict, *, risk_class: str = "",
                           approval: Any = None) -> tuple[Evidence | None, dict | None]:
        """Run one step under the recovery policy.

        Returns ``(evidence, None)`` on success or ``(None, error_dict)`` when the
        step must stop. A retryable failure may repeat when the contract says
        repeating the verb is safe — bounded per step by Recovery and, since
        v13.26.16, per TASK by the Settings → Agent limits budget
        (``max_replans`` retries across the whole task; 0 = never); a failed
        attempt that is not retried lands in the audit ledger with its code.
        """
        max_replans = load_agent_prefs(self.store)["max_replans"]
        attempt = 1
        while True:
            try:
                ev = self.executor.execute(verb, args, approval=approval)
                # v13.11 field diagnostics: planned steps never appeared in
                # runtime.log (only the voice path logged verbs), so a field
                # log could not show that explain_screenshot/screen_click ran
                # — or never ran. Every executed verb now lands in the log.
                log.info("tool %s ok ms=%.0f", verb, float(getattr(ev, "ms", 0) or 0))
                # v13.8 — remember the SHOWN song list: "ফার্স্ট/সেকেন্ড/থার্ড
                # গানটি চালাও" must replay that exact entry later, offline and
                # deterministically, from the list the user actually saw.
                if verb == "play_youtube" and isinstance(ev.data, dict) \
                        and isinstance(ev.data.get("results"), list) and ev.data["results"]:
                    self.last_media = {"query": str(ev.data.get("query") or ""),
                                       "results": ev.data["results"]}
                return ev, None
            except AuraError as exc:
                spec = self.engine.registry.get(verb)
                if self.recovery.allow_retry(exc, spec, attempt,
                                             max_replans=max_replans) \
                        and task.replans_used < max_replans:
                    attempt += 1
                    task.replans_used += 1
                    self.store.trace(task.id, 4, "retry",
                                     {"verb": verb, "code": exc.code.value,
                                      "attempt": attempt,
                                      "replans_used": task.replans_used})
                    continue
                self.audit.record_failure(task_id=task.id, verb=verb, args=args,
                                          risk_class=risk_class, error=exc.to_dict())
                log.info("tool %s failed code=%s msg=%s", verb, exc.code.value, str(exc)[:160])
                return None, exc.to_dict()
            except Exception as exc:  # noqa: BLE001 — v13.4 field fix, runtime.log 2026-12-24:
                # a raw backend crash (AttributeError from the pycaw API change,
                # a COM error, anything) used to escape as "unhandled error in
                # ipc op=ToolInvoke" and the user heard it as a vague
                # "mechanical error". One honest, named tool failure instead —
                # and the pipe never sees a traceback for it.
                err = AuraError(f"the {verb} tool crashed: {type(exc).__name__}: {exc}"[:300],
                                code=Code.E_TOOL_FAILED)
                self.audit.record_failure(task_id=task.id, verb=verb, args=args,
                                          risk_class=risk_class, error=err.to_dict())
                log.info("tool %s crashed %s: %s", verb, type(exc).__name__, str(exc)[:160])
                return None, err.to_dict()

    def _capture_recipe(self, task: Task, plan: PlanResult) -> None:
        """v13.20 — remember a COMPLETED multi-step run as an app recipe.

        Best-effort by design: any failure here (store closed, odd goal,
        sanitization surprise) is logged and swallowed — a memory aid must
        never break the task that just succeeded. The goal text comes from
        the task's DB row (the same source _confirm_persist reads)."""
        try:
            from .orchestration.recipes import extract_recipe
            row = self.store.conn.execute(
                "SELECT goal FROM tasks WHERE id=?", (task.id,)).fetchone()
            goal = (row["goal"] if row else "") or ""
            steps = [{"verb": step.verb, "args": dict(step.args or {})}
                     for step in plan.steps
                     if step.decision.verdict is Verdict.ALLOW]
            recipe = extract_recipe(goal, steps)
            if recipe is None:
                return
            rid = self.recipes.save(recipe["app_hint"], recipe["goal"],
                                    recipe["goal_norm"], recipe["steps"])
            log.info("recipe saved id=%s app=%r steps=%d",
                     rid, recipe["app_hint"], len(recipe["steps"]))
            # v13.26 — a proven multi-step run may propose a Learned Skill
            # draft (approval-gated; never auto-activated). Best-effort.
            if getattr(self, "skills", None) is not None:
                try:
                    self.skills.maybe_draft_from_recipe(recipe, rid)
                except Exception as exc:  # noqa: BLE001
                    log.warning("learned draft skipped: %s", exc)
        except Exception as exc:  # noqa: BLE001 — best-effort memory, never fatal
            log.warning("recipe capture skipped: %s", exc)

    def _execute(self, task: Task, plan: PlanResult) -> dict:
        task.to(State.EXECUTING)
        results: list[dict] = []
        for i, step in enumerate(plan.steps):
            # v13.26.44: boundary gate — a pause requested during the last
            # step waits here; a cancel during a step stops the REMAINING
            # steps too (previously they ran on, then VERIFYING raised).
            if not self._pause_gate(task):
                self.store.trace(task.id, 4, "cancelled", {"by": "user"})
                return {"task_id": task.id, "state": task.state.value, "results": results}
            if step.decision.verdict is not Verdict.ALLOW:
                continue
            task.count_step()
            if task.state is State.FAILED:
                return {"task_id": task.id, "state": task.state.value, "results": results,
                        "error": {"code": Code.E_STEP_BUDGET.value, "message": "step budget exceeded"}}
            # tasks that reach here were ALLOW-only, so no token is needed or accepted
            ev, err = self._run_with_recovery(task, step.verb, step.args,
                                              risk_class=step.decision.risk_class)
            if err is not None:
                task.to(State.FAILED); task.error_code = err["code"]
                self.store.trace(task.id, 4, "tool_failed", {"verb": step.verb, **err})
                return {"task_id": task.id, "state": task.state.value, "results": results,
                        "error": err}
            verified, verdict = self._verified_evidence(ev)
            results.append(verified)
            if not verdict.ok:
                task.to(State.FAILED); task.error_code = Code.E_VERIFY_FAILED.value
                self.store.trace(task.id, 5, "verification_uncertain",
                                 {"verb": step.verb, "reason": verdict.reason})
                return {"task_id": task.id, "state": task.state.value, "results": results,
                        "error": {"code": Code.E_VERIFY_FAILED.value, "message": verdict.reason}}
            self.audit.record(task_id=task.id, verb=step.verb, args=step.args,
                              risk_class=step.decision.risk_class, verdict="ALLOW",
                              result=ev.data, ms=ev.ms)
        # v13.26.44: a pause requested during the FINAL step must still be
        # honored before the terminal transitions (PAUSED → VERIFYING is
        # not a legal arrow — wait for resume/cancel first).
        if not self._pause_gate(task):
            self.store.trace(task.id, 5, "cancelled", {"by": "user"})
            return {"task_id": task.id, "state": task.state.value, "results": results}
        task.to(State.VERIFYING)
        task.to(State.COMPLETED)
        self.store.trace(task.id, 5, "completed", {"steps": len(results)})
        self._capture_recipe(task, plan)     # v13.20 — best-effort, never breaks the run
        return {"task_id": task.id, "state": task.state.value, "results": results}

    def _persist_task_state(self, task: Task) -> None:
        """Write the task's CURRENT state to its DB row (v13.26.44).

        The Tasks page reads the DB (handle_task_list), so a pause/resume/
        cancel that only changed the in-memory object stayed invisible until
        the worker thread finished — the button appeared to do nothing."""
        row = self.store.conn.execute(
            "SELECT goal, session_id FROM tasks WHERE id=?", (task.id,)).fetchone()
        self.store.save_task(
            task.id,
            session_id=(row["session_id"] if row else "") or "",
            goal=(row["goal"] if row else "") or "",
            state=task.state.value, error_code=task.error_code,
            ended=task.terminal)

    def _pause_gate(self, task: Task) -> bool:
        """Step-boundary pause (v13.26.44). Runs on the _execute worker
        thread, so a short poll is safe and the event loop stays free to
        take the resume/cancel ops. Returns False only when the task was
        cancelled while paused (or in a step just finished) — the caller
        then stops cleanly instead of running further steps or tripping
        the state machine on the VERIFYING transition."""
        if task.state is State.PAUSED:
            self.store.trace(task.id, 4, "paused", {})
            while task.state is State.PAUSED:
                time.sleep(0.1)
            self.store.trace(task.id, 4, "resumed", {"state": task.state.value})
        return task.state is not State.CANCELLED

    def _confirm_persist(self, task, decision_result: dict) -> None:
        """Keep the task record honest after a human decision (v13.0)."""
        row = self.store.conn.execute("SELECT goal, session_id FROM tasks WHERE id=?", (task.id,)).fetchone()
        goal = (row["goal"] if row else "") or ""
        sid = (row["session_id"] if row else "") or ""
        state = str(decision_result.get("state", task.state.value))
        self.store.save_task(task.id, session_id=sid, goal=goal, state=state,
                             error_code=(decision_result.get("error") or {}).get("code"),
                             ended=task.terminal)

    def _executor_tool_results(self) -> dict[str, set[str]]:
        """v13.25.10 — paths AURA has already successfully written, per verb,
        from the actions ledger. Lets policy.decide's conditional overwrite
        rule stay instant for AURA's own files while still asking before
        replacing anything the user already had."""
        return {v: known_written_paths(self.store, v)
                for v in ("write_file", "edit_spreadsheet")}

    def handle_confirm(self, approval_id: str, decision: str) -> dict:
        entry = self.pending.get(approval_id)
        if entry is None:
            raise AuraError("unknown or already-used approval", code=Code.E_APPROVAL_MISMATCH)
        task = self.tasks[entry["task_id"]]
        self.store.conn.execute("UPDATE approvals SET decision=?, decided_at=? WHERE id=?",
                                (decision, time.time(), approval_id))
        if task.terminal:
            # v13.26.44: cancelled (or finished) while the card was up — the
            # approval is moot. Answered honestly here instead of raising out
            # of the IPC handler on `task.to(State.EXECUTING)` from terminal.
            self.pending.pop(approval_id, None)
            out = {"task_id": task.id, "state": task.state.value,
                   "error": {"code": Code.E_CANCELLED.value,
                             "message": "This task is no longer running, so the action was not run."}}
            self._confirm_persist(task, out)
            return out
        if decision != "approve":
            self.pending.pop(approval_id, None)
            if task.state is State.AWAITING_APPROVAL:
                task.to(State.CANCELLED)
            out = {"task_id": task.id, "state": task.state.value, "decision": decision}
            self._confirm_persist(task, out)
            return out

        # The human said yes to exactly this payload. One approval runs one action: the
        # remaining steps of a multi-step plan each get their own decision, which is what
        # "approval is bound to the payload" means in practice.
        task.to(State.EXECUTING)
        self.pending.pop(approval_id, None)
        # v13.25.10 — fail closed on a stale approval. The token binds the
        # payload, but the WORLD can change between the banner and the yes:
        # a write_file target that did not exist when shown may exist now
        # (or the reverse), and a move/trash target may have been swapped.
        # Re-derive both signals; any drift cancels the run untouched and
        # the user simply confirms again with fresh eyes.
        # NOTE: we must NOT re-decide with the approval here — minter.verify()
        # CONSUMES the single-use nonce, and the executor's own decide() at
        # execution time is the one authoritative verify. Nor may we re-decide
        # without it: a parked conditional overwrite would fresh-CONFIRM by
        # design. The staleness signal is therefore the detail comparison:
        # it pins the target's existence+size at banner time (write_file /
        # edit_spreadsheet) and the resolved source→destination for moves.
        # Any drift fails closed below; the executor still verifies the token.
        _stale = False
        if not _stale and entry.get("detail") \
                and _describe_pending(entry["verb"], entry["args"]) != entry["detail"]:
            _stale = True
        if _stale:
            task.to(State.FAILED)
            task.error_code = Code.E_APPROVAL_MISMATCH.value
            self.store.trace(task.id, 4, "approval_stale",
                             {"verb": entry["verb"], "id": approval_id,
                              "reason": "action changed since approval — fresh confirmation needed"})
            out = {"task_id": task.id, "state": task.state.value,
                   "error": {"code": Code.E_APPROVAL_MISMATCH.value,
                             "message": "This action changed since you approved it, so it was not run. Please ask again and confirm the new version."}}
            self._confirm_persist(task, out)
            return out
        # A plan like [read_page (ALLOW), fill_form (CONFIRM)] is one intention, not two. The
        # ALLOW steps before the approved one need no approval and must exist for the approved
        # one to make sense (the page has to be open before the form is filled), so they run
        # here — now that the human said yes and the task is legitimately EXECUTING. They may
        # never run *before* the card: the contract's state machine has no executing→awaiting
        # edge, and nothing a human has not approved should start early anyway.
        pre: list[dict] = []
        ran = self.ran_prefix.setdefault(task.id, set())
        for i, st in enumerate(entry.get("prefix") or []):
            if not self._pause_gate(task):   # v13.26.44 — same boundary gate as _execute
                out = {"task_id": task.id, "state": task.state.value, "results": pre}
                self._confirm_persist(task, out)
                return out
            if i in ran or st.decision.verdict is not Verdict.ALLOW:
                continue
            pev, perr = self._run_with_recovery(task, st.verb, st.args,
                                                risk_class=st.decision.risk_class)
            if perr is not None:
                task.to(State.FAILED); task.error_code = perr["code"]
                self.store.trace(task.id, 4, "tool_failed", {"verb": st.verb, **perr})
                out = {"task_id": task.id, "state": task.state.value, "error": perr, "results": pre}
                self._confirm_persist(task, out)
                return out
            pre_item, pre_verdict = self._verified_evidence(pev)
            pre.append(pre_item)
            if not pre_verdict.ok:
                task.to(State.FAILED); task.error_code = Code.E_VERIFY_FAILED.value
                self.store.trace(task.id, 4, "verification_uncertain",
                                 {"verb": st.verb, "reason": pre_verdict.reason})
                return {"task_id": task.id, "state": task.state.value, "error": {
                    "code": Code.E_VERIFY_FAILED.value, "message": pre_verdict.reason}, "results": pre}
            ran.add(i)
            self.audit.record(task_id=task.id, verb=st.verb, args=st.args,
                              risk_class=st.decision.risk_class, verdict="ALLOW",
                              result=pev.data, ms=pev.ms)
        if not self._pause_gate(task):   # v13.26.44 — paused/cancelled before the approved run
            out = {"task_id": task.id, "state": task.state.value, "results": pre}
            self._confirm_persist(task, out)
            return out
        ev, aerr = self._run_with_recovery(task, entry["verb"], entry["args"],
                                           risk_class=entry.get("risk_class", ""),
                                           approval=entry["approval"])
        if aerr is not None:
            # The human said yes and the tool still failed. That is a real outcome, not an
            # exception to leak: record it, leave the task FAILED, and tell the UI the code.
            task.to(State.FAILED); task.error_code = aerr["code"]
            self.store.trace(task.id, 4, "tool_failed",
                             {"verb": entry["verb"], "id": approval_id, **aerr})
            out = {"task_id": task.id, "state": task.state.value, "error": aerr}
            self._confirm_persist(task, out)
            return out
        verified, verdict = self._verified_evidence(ev)
        if not verdict.ok:
            task.to(State.FAILED); task.error_code = Code.E_VERIFY_FAILED.value
            self.store.trace(task.id, 4, "verification_uncertain",
                             {"verb": entry["verb"], "id": approval_id, "reason": verdict.reason})
            out = {"task_id": task.id, "state": task.state.value, "evidence": verified,
                   "results": pre, "error": {"code": Code.E_VERIFY_FAILED.value,
                                               "message": verdict.reason}}
            self._confirm_persist(task, out)
            return out
        # The approved action gets its own ledger row, carrying the approval it ran under —
        # the one entry an auditor cares about most was previously missing from `actions`.
        self.audit.record(task_id=task.id, verb=entry["verb"], args=entry["args"],
                          risk_class=entry.get("risk_class", ""), verdict="ALLOW",
                          approval_id=approval_id, result=ev.data, ms=ev.ms)
        # A plan may hold more than one CONFIRM step. "Approval is bound to the payload" means one
        # yes runs one action — so if the plan still has approved-but-undecided steps, the task
        # parks on the next card instead of closing. Without this, the second yes hit a
        # COMPLETED task and `completed → executing` raised IllegalTransition out of the IPC
        # handler. The arrow is declared in task.CONTRACT_EXTENSIONS (executing → awaiting_approval).
        remaining = [aid for aid, e in self.pending.items()
                     if e["task_id"] == task.id and e["step_index"] > entry["step_index"]]
        if remaining:
            task.approval_deadline = None          # next card gets its own fresh window
            task.to(State.AWAITING_APPROVAL)
            self.store.trace(task.id, 4, "approved_action", {"verb": entry["verb"],
                                                             "id": approval_id,
                                                             "remaining": len(remaining)})
            out = {"task_id": task.id, "state": task.state.value, "evidence": verified,
                   "results": pre, "remaining_approvals": remaining}
            self._confirm_persist(task, out)
            return out
        task.to(State.VERIFYING)
        task.to(State.COMPLETED)
        self.store.trace(task.id, 4, "approved_action", {"verb": entry["verb"], "id": approval_id})
        out = {"task_id": task.id, "state": task.state.value, "evidence": verified,
               "results": pre}
        self._confirm_persist(task, out)
        return out

    # ── user-owned memory ops ──────────────────────────────────────────────
    def handle_task_list(self, payload: dict) -> dict:
        """v13.0 — the runtime's own task records, read-only.

        No task_id: the most recent tasks (goal, state, executed-action counts).
        With task_id: that task's executed actions and trace events. An unknown id
        is an honest E_NOT_FOUND — never an empty pretend-success."""
        task_id = payload.get("task_id")
        if task_id is not None:
            if not isinstance(task_id, str) or not task_id.strip():
                raise AuraError("task_id must be a non-empty string", code=Code.E_SCHEMA_INVALID)
            detail = self.store.task_detail(task_id.strip())
            if detail is None:
                raise AuraError(f"no task record with id {task_id!r}",
                                code=Code.E_SCHEMA_INVALID)
            return {"task": detail}
        limit = payload.get("limit", 20)
        if not isinstance(limit, int) or isinstance(limit, bool) or not (1 <= limit <= 50):
            raise AuraError("limit must be an integer between 1 and 50",
                            code=Code.E_SCHEMA_INVALID)
        return {"tasks": self.store.list_tasks(limit)}

    def handle_soul_get(self) -> dict:
        """v13.21 — the Soul GET: current values + defaults + the rendered
        prompt (single rendering source of truth; TS passes it to voice)."""
        from .orchestration.soul import DEFAULT_SOUL, load_soul, soul_prompt
        soul = load_soul(self.store)
        return {**soul, "prompt": soul_prompt(soul),
                "defaults": dict(DEFAULT_SOUL)}

    def handle_soul_put(self, payload: dict) -> dict:
        """v13.21 — the Soul PUT: merge + validate + persist. Over-cap or
        mistyped fields are E_SCHEMA_INVALID, never silently truncated."""
        from .orchestration.soul import load_soul, save_soul, soul_prompt, validate_soul
        try:
            soul = validate_soul(payload or {}, load_soul(self.store))
        except ValueError as exc:
            raise AuraError(str(exc), code=Code.E_SCHEMA_INVALID) from exc
        save_soul(self.store, soul)
        log.info("soul saved (name=%r, principles=%d)",
                 soul.get("name"), len(soul.get("principles") or []))
        return {**soul, "prompt": soul_prompt(soul)}

    # ── v13.26 Dynamic Skill Engine ops ────────────────────────────────────
    def _skills_or_raise(self):
        skills = getattr(self, "skills", None)
        if skills is None:
            raise AuraError("skill engine unavailable on this runtime",
                            code=Code.E_RUNTIME_DOWN)
        return skills

    def handle_skill_list(self) -> dict:
        return self._skills_or_raise().list_skills()

    def handle_skill_get(self, payload: dict) -> dict:
        got = self._skills_or_raise().get_skill(str(payload.get("id") or ""))
        if got is None:
            raise AuraError(f"unknown skill: {payload.get('id')!r}",
                            code=Code.E_SCHEMA_INVALID)
        return got

    def handle_skill_import(self, payload: dict) -> dict:
        return self._skills_or_raise().import_package(
            str(payload.get("path") or ""), dry_run=bool(payload.get("dry_run")))

    # ── MCP Phase 1 handlers ─────────────────────────────────────────────
    def _mcp_or_raise(self):
        if getattr(self, "mcp", None) is None:
            raise AuraError("mcp manager unavailable (see runtime log)", code=Code.E_TOOL_FAILED)
        return self.mcp

    def handle_mcp_servers(self) -> dict:
        return self._mcp_or_raise().status_payload()

    def handle_mcp_add_server(self, payload: dict) -> dict:
        return self._mcp_or_raise().add_server(
            payload.get("config") or {}, connect=bool(payload.get("connect")))

    def handle_mcp_remove_server(self, payload: dict) -> dict:
        mgr = self._mcp_or_raise()
        mgr.remove_server(str(payload.get("server_id") or ""))
        return {"ok": True}

    def handle_mcp_server_action(self, payload: dict) -> dict:
        mgr = self._mcp_or_raise()
        server_id = str(payload.get("server_id") or "")
        action = str(payload.get("action") or "")
        if action == "connect":
            return mgr.connect(server_id)
        if action == "disconnect":
            mgr.disconnect(server_id)
            return mgr.public_server(server_id)
        if action == "enable":
            return mgr.set_enabled(server_id, True)
        if action == "disable":
            return mgr.set_enabled(server_id, False)
        raise AuraError(f"unknown mcp action {action!r}", code=Code.E_TOOL_FAILED)

    def handle_mcp_configure(self, payload: dict) -> dict:
        return self._mcp_or_raise().configure(
            str(payload.get("server_id") or ""),
            read_only=payload.get("read_only"),
            enabled=payload.get("enabled"),
            auto_connect=payload.get("auto_connect"))

    def handle_mcp_read_resource(self, payload: dict) -> dict:
        return self._mcp_or_raise().read_resource(
            str(payload.get("server_id") or ""), str(payload.get("uri") or ""))

    def handle_skill_enable(self, payload: dict) -> dict:
        return self._skills_or_raise().enable(str(payload.get("id") or ""))

    def handle_skill_disable(self, payload: dict) -> dict:
        return self._skills_or_raise().disable(str(payload.get("id") or ""))

    def handle_skill_configure(self, payload: dict) -> dict:
        return self._skills_or_raise().configure(str(payload.get("id") or ""),
                                                  payload.get("config") or {})

    def handle_skill_delete(self, payload: dict) -> dict:
        return self._skills_or_raise().delete(str(payload.get("id") or ""))

    def handle_skill_history(self, payload: dict) -> dict:
        sid = str(payload.get("id") or "")
        limit = payload.get("limit") or 20
        return {"skill_id": sid,
                "history": self._skills_or_raise().history(sid, int(limit))}

    def handle_skill_drafts(self) -> dict:
        return {"drafts": self._skills_or_raise().list_drafts(status="pending")}

    def handle_skill_draft_approve(self, payload: dict) -> dict:
        return self._skills_or_raise().approve_draft(str(payload.get("id") or ""))

    def handle_skill_draft_reject(self, payload: dict) -> dict:
        return self._skills_or_raise().reject_draft(str(payload.get("id") or ""))

    async def handle_skill_execute(self, payload: dict) -> dict:
        """Run a goal with one specific enabled skill forced. Knowledge/
        learned skills go through the normal planner+policy path; an
        executable skill runs ONE declared tool in the restricted runner —
        but only past the manager gate (engine toggle ON + this exact
        digest trusted), else an honest policy deny."""
        skills = self._skills_or_raise()
        sid = str(payload.get("id") or "")
        row = skills.require(sid)
        goal = str(payload.get("goal") or "")
        if row.get("type") == "executable":
            tool = str(payload.get("tool") or "") or None
            return await asyncio.to_thread(
                skills.run_executable, sid, tool, {"goal": goal})
        skills.context_for(sid)  # pre-validate: unknown/disabled fail loudly
        return await self.handle_command(goal, _forced_skill_id=sid)

    def handle_skill_marketplace(self, payload: dict) -> dict:
        return self._skills_or_raise().marketplace_list(str(payload.get("url") or ""))

    def handle_skill_marketplace_install(self, payload: dict) -> dict:
        return self._skills_or_raise().marketplace_install(
            str(payload.get("url") or ""), str(payload.get("sha256") or ""))

    def handle_skill_sync_export(self, payload: dict) -> dict:
        return self._skills_or_raise().export_library(str(payload.get("path") or ""))

    def handle_skill_sync_import(self, payload: dict) -> dict:
        return self._skills_or_raise().import_library(str(payload.get("path") or ""))

    def handle_skill_executable_trust(self, payload: dict) -> dict:
        return self._skills_or_raise().trust_executable(str(payload.get("id") or ""))

    def handle_skill_executable_set(self, payload: dict) -> dict:
        return self._skills_or_raise().set_executable_execution_enabled(
            bool(payload.get("enabled")))

    def handle_memory_manage(self, payload: dict) -> dict:
        """Expose explicit memory CRUD, never implicit extraction or plan-context injection."""
        action = payload.get("action")
        manager = self.memory_manager
        if manager is None:
            raise AuraError("memory manager unavailable", code=Code.E_RUNTIME_DOWN)
        if action == "list":
            # v13.23 — the Memory page asks for up to 300; the store clamps.
            try:
                limit = int(payload.get("limit", 50))
            except (TypeError, ValueError):
                limit = 50
            return {"items": manager.list(limit=limit)}
        if action == "search":
            try:
                limit = int(payload.get("limit", 10))
            except (TypeError, ValueError):
                limit = 10
            return {"items": manager.search(payload.get("query", ""), limit=limit)}
        consent = payload.get("consent") is True
        if action == "remember":
            if "text" not in payload:
                raise AuraError("remember requires text", code=Code.E_SCHEMA_INVALID)
            memory_id = manager.remember(payload["text"], kind=payload.get("kind", "fact"),
                                         consent=consent)
            return {"memory_id": memory_id, "item": manager.store.get_memory(memory_id)}
        if action == "edit":
            if "memory_id" not in payload or "text" not in payload:
                raise AuraError("edit requires memory_id and text", code=Code.E_SCHEMA_INVALID)
            ok = manager.edit(payload["memory_id"], payload["text"],
                              kind=payload.get("kind"), consent=consent)
            return {"updated": ok, "item": manager.store.get_memory(payload["memory_id"]) if ok else None}
        if action == "forget":
            if "memory_id" not in payload:
                raise AuraError("forget requires memory_id", code=Code.E_SCHEMA_INVALID)
            return {"forgotten": manager.forget(payload["memory_id"], consent=consent)}
        # v13.24 — semantic search surface + automatic-memory prefs/extraction.
        if action == "stats":
            return {"stats": manager.embedding_stats()}
        if action == "reindex":
            return {"stats": manager.backfill_embeddings()}
        if action == "prefs":
            given = {k: payload[k] for k in ("automatic", "categories", "retention_days") if k in payload}
            if given:
                merged = {**load_memory_prefs(self.store), **given}
                return {"prefs": save_memory_prefs(self.store, merged)}
            return {"prefs": load_memory_prefs(self.store)}
        if action == "extract":
            # The voice hook (shim) lands here: schedule the same pass chat
            # turns use, reply immediately — extraction never blocks anyone.
            text = str(payload.get("text") or "")
            if not text.strip():
                raise AuraError("extract requires text", code=Code.E_SCHEMA_INVALID)
            self._schedule_memory_extraction(text)
            return {"scheduled": True}

        # v13.26.15 — PC control prefs ride this op too (no new IPC op): the
        # executor gate reads them per call; overlay toggles stay frontend-side.
        if action == "pc_prefs":
            from .tools.pc_prefs import load_pc_prefs, save_pc_prefs
            given = {k: payload[k] for k in ("enabled", "screen_observation", "monitor_index") if k in payload}
            if given:
                merged = {**load_pc_prefs(self.store), **given}
                return {"prefs": save_pc_prefs(self.store, merged)}
            return {"prefs": load_pc_prefs(self.store)}
        # v13.26.16 — Agent limits prefs ride this op too (no new IPC op):
        # the Bridge limiter + the per-task replan budget read them per call.
        if action == "agent_prefs":
            given = {k: payload[k] for k in ("max_concurrent_tasks",
                                             "max_concurrent_subagents",
                                             "max_replans") if k in payload}
            if given:
                merged = {**load_agent_prefs(self.store), **given}
                return {"prefs": save_agent_prefs(self.store, merged)}
            return {"prefs": load_agent_prefs(self.store)}
        # v13.25 — Emotion & Empathy surface. Prefs/state/voice ride this op
        # (no 15th IPC op); the Settings toggle gates every analysis.
        if action == "emotion_prefs":
            from .emotion.emotion_settings import load_emotion_prefs, save_emotion_prefs
            if isinstance(payload.get("automatic"), bool):
                return {"prefs": save_emotion_prefs(self.store, {"enabled": payload["automatic"]})}
            return {"prefs": load_emotion_prefs(self.store)}
        if action == "emotion_state":
            engine = getattr(self, "emotion", None)
            view = engine.state_view(str(payload.get("query") or "voice")) if engine else None
            return {"state": view}
        if action == "emotion_voice":
            from .emotion.emotion_logger import log_emotion
            from .emotion.emotion_settings import emotion_enabled
            voice_text = str(payload.get("text") or "")
            if not voice_text.strip():
                raise AuraError("emotion_voice requires text", code=Code.E_SCHEMA_INVALID)
            if not emotion_enabled(self.store):
                return {"state": None}
            engine = getattr(self, "emotion", None)
            if engine is None:
                self.emotion = engine = EmotionEngine()
            # v13.25.11: measured features + correlation meta, type-validated.
            features = {k: payload[k] for k in ("energy", "variation", "rate", "peak", "silence_s")
                        if isinstance(payload.get(k), (int, float)) and not isinstance(payload.get(k), bool)}
            if isinstance(payload.get("correlation_status"), str):
                features["correlation_status"] = payload["correlation_status"][:48]
            for _k in ("utterance_id", "audio_segment_id", "transcript_event_id", "turn_id"):
                if isinstance(payload.get(_k), int) and not isinstance(payload.get(_k), bool):
                    features[_k] = payload[_k]
            turn = engine.analyze_turn(voice_text, session_id="voice",
                                       voice_features=features or None)
            log_emotion("voice", turn.fused, source=turn.snapshot.source)
            return {"state": turn.state_view()}
        raise AuraError("unknown memory action", code=Code.E_SCHEMA_INVALID)

    def _emotion_hint_for(self, text: str, history, session_id: str):
        """v13.25 — (planner hint, small transparency dict) for one trusted
        line, or (None, None). Toggle-gated and fail-silent: analysis must
        never delay or break a reply. State stays in memory only."""
        try:
            from .emotion.emotion_logger import log_emotion
            from .emotion.emotion_settings import emotion_enabled
            if not emotion_enabled(self.store):
                return None, None
            engine = getattr(self, "emotion", None)
            if engine is None:
                self.emotion = engine = EmotionEngine()
            history_texts = [m.content for m in (history.messages if history else [])
                             if getattr(m, "role", "") == "user"
                             and not getattr(m, "untrusted", False)][-4:]
            turn = engine.analyze_turn(text, history_texts=history_texts,
                                       session_id=session_id or "main")
            log_emotion(session_id or "main", turn.fused, source=turn.snapshot.source)
            small = {"primary": turn.fused.primary, "confidence": turn.fused.confidence}
            return turn.hint, small
        except Exception:  # noqa: BLE001 — feelings must never break a reply
            return None, None

    def _schedule_memory_extraction(self, text: str) -> None:
        """v13.24 — fire-and-forget automatic extraction for one trusted user
        line. Toggle/categories gate inside the service; any failure at all
        (no provider, no key, provider error) is a quiet no-op."""
        try:
            prefs = load_memory_prefs(self.store)
            if not prefs.get("automatic", True):
                return
            router = getattr(self, "router", None)
            providers = getattr(router, "providers", None) or []
            if not any(getattr(p, "configured", lambda: False)() for p in providers):
                return

            async def _complete(messages):
                return await router.complete(messages, json_mode=True, max_tokens=320)

            async def _run() -> None:
                try:
                    from .memory.extract import extract_and_store
                    saved = await extract_and_store(self.memory_manager, _complete, text, prefs)
                    if saved:
                        log.info("memory: automatic extraction saved %d fact(s)", saved)
                except Exception:  # noqa: BLE001 — extraction must never surface
                    return

            tasks = getattr(self, "_extraction_tasks", None)
            if tasks is None:
                self._extraction_tasks = tasks = set()
            task = asyncio.create_task(_run())
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        except Exception:  # noqa: BLE001 — scheduling must never break a turn
            return

    # ── ops ────────────────────────────────────────────────────────────────
    def health(self, deep: bool = False) -> dict:
        return health_report(store=self.store, engine=self.engine,
                             providers=self.router.providers, deep=deep)
