"""MCP Manager: owns server configs, live connections, discovered tools,
permission enforcement and the audit trail.

Lifecycle: configs persist in `<AURA_HOME>/mcp_servers.json` (secret VALUES
never do — only `$secret:NAME` references). Connections are runtime state:
after an app restart every server reads "disconnected" until reconnected
(or `auto_connect` servers, which restore() reconnects at startup). A
server process is started ONLY by an explicit connect (UI action or
auto_connect the user opted into) — never by discovery, never by a model.

Registration bridge: when set via `set_bridge`, connect/disconnect call it
with (server, tools, added) so the runtime can insert/remove planner +
policy specs. The executor reaches tools through `handler_for(verb)`, so
the global TOOLS table is never mutated.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import ToolFailed
from .client import HttpTransport, McpClient, McpError, StdioTransport, _scrubbed_env
from .models import CATEGORIES, ServerConfig, ToolDef, mcp_verb, slugify
from .models import _SECRETISH_KEY as _SECRETISH_RE


def _secretish(key: str) -> bool:
    return bool(_SECRETISH_RE.search(key))

log = logging.getLogger("aura.mcp")

_RESULT_CAP = 20_000            # chars of tool result handed to the model
_AUDIT_KEEP = 200


def _home() -> Path:
    return Path(os.environ.get("AURA_HOME") or (Path.home() / ".aura"))


def resolve_secret(name: str, home: Path) -> str | None:
    """`$secret:NAME` → env AURA_MCP_SECRET_<NAME>, else mcp_secrets.json."""
    env_key = "AURA_MCP_SECRET_" + "".join(
        ch if ch.isalnum() else "_" for ch in name.upper())
    if os.environ.get(env_key):
        return os.environ[env_key]
    try:
        data = json.loads((home / "mcp_secrets.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — no secret file is the normal case
        return None
    value = data.get(name) if isinstance(data, dict) else None
    return str(value) if value else None


def resolve_value(value: str, home: Path, server_name: str) -> str:
    if value.startswith("$secret:"):
        ref = value[len("$secret:"):]
        secret = resolve_secret(ref, home)
        if secret is None:
            raise McpError(
                f"{server_name!r} needs secret {ref!r} but it is not set "
                f"(env AURA_MCP_SECRET_{ref.upper()} or mcp_secrets.json)")
        return secret
    return value


_NON_WEB_CATEGORIES = frozenset({"email", "files", "database"})


def _search_tool_class(tool) -> int:
    """0 = declared web_search server's tool; 1 = uncategorized tool with a
    strong search name signal; 2 = not a web-search tool.

    v13.26.46 audit BUG-02: name-substring matching alone let a files
    server's `search_files` or a database server's `search_records` be
    auto-selected for WEB queries. Declared non-web categories are now
    excluded outright; uncategorized tools qualify only on the strong
    signals (duckduckgo, exactly `search`, or a `*_search` name), and
    class-0 candidates always win over class-1 in preferred_search_tool."""
    category = getattr(tool, "category", "") or ""
    if category == "web_search":
        return 0
    if category in _NON_WEB_CATEGORIES:
        return 2
    lowered = tool.name.casefold()
    hay = f"{tool.server_name} {tool.name}".casefold()
    if "duckduckgo" in hay or lowered == "search" or lowered.endswith("_search"):
        return 1
    return 2


def _is_search_tool(tool) -> bool:
    """v13.26.45: does this MCP tool do web search? Category-safe since
    v13.26.46 (audit BUG-02) — see _search_tool_class."""
    return _search_tool_class(tool) < 2


@dataclass
class _Conn:
    client: McpClient
    tools: list                     # list[ToolDef]
    resources: list = field(default_factory=list)
    prompts: list = field(default_factory=list)
    verb_of: dict = field(default_factory=dict)     # tool name -> verb


class McpManager:
    def __init__(self, home: Path | None = None):
        self._home = home or _home()
        self._path = self._home / "mcp_servers.json"
        self._lock = threading.RLock()
        self._servers: dict[str, ServerConfig] = {}
        self._conns: dict[str, _Conn] = {}
        self._errors: dict[str, str] = {}
        # v13.26.47: consecutive call failures per "server:tool" — an MCP
        # search tool that keeps erroring (field log 2027-01-02: DuckDuckGo
        # VQD bot-protection, 5/5 calls) must stop being auto-selected.
        self._call_streak: dict[str, int] = {}
        self._audit: deque = deque(maxlen=_AUDIT_KEEP)
        self._bridge = None           # callable(ServerConfig, list[ToolDef], bool)
        self._refreshing: set[str] = set()   # v13.26.44 — list_changed refresh guards
        self._load()

    # -- persistence -------------------------------------------------------------
    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — missing/corrupt starts empty, honestly logged
            return
        for raw in (data or {}).get("servers") or []:
            try:
                cfg = ServerConfig.from_dict(raw)
            except (ValueError, TypeError) as exc:
                log.warning("mcp: skipping invalid stored server %r: %s", raw, exc)
                continue
            if not cfg.id:
                cfg.id = uuid.uuid4().hex[:12]
            self._servers[cfg.id] = cfg

    def _stash_secrets(self, cfg: ServerConfig) -> None:
        """Move literal secret-shaped values out of the config into
        mcp_secrets.json (0600 best-effort) and replace them with
        `$secret:NAME` references — mcp_servers.json never holds a key."""
        changed = False
        stash: dict = {}
        for section in ("headers", "env"):
            values = getattr(cfg, section)
            for key, value in list(values.items()):
                if value and not value.startswith("$secret:") and _secretish(key):
                    ref = (slugify(cfg.name)[:16] + "_" + slugify(key)[:24]).upper()
                    values[key] = f"$secret:{ref}"
                    stash[ref] = value
                    changed = True
        if not changed:
            return
        path = self._home / "mcp_secrets.json"
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(existing, dict):
                existing = {}
        except Exception:  # noqa: BLE001 — first run / no file yet
            existing = {}
        existing.update(stash)
        self._home.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass            # Windows: ACLs differ; 0600 is best-effort there

    def _save(self) -> None:
        self._home.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1,
                   "servers": [c.to_dict() for c in self._servers.values()]}
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._path)

    # -- bridge ---------------------------------------------------------------------
    def set_bridge(self, fn) -> None:
        """fn(server, tools, added: bool) — runtime registers planner/policy."""
        self._bridge = fn
        # servers connected before the bridge existed register now
        if fn is not None:
            for sid, conn in list(self._conns.items()):
                cfg = self._servers.get(sid)
                if cfg is not None:
                    fn(cfg, list(conn.tools), True)

    def _emit(self, cfg: ServerConfig, tools: list, added: bool) -> None:
        if self._bridge is not None:
            try:
                self._bridge(cfg, list(tools), added)
            except Exception as exc:  # noqa: BLE001 — bridge must never break MCP ops
                log.warning("mcp bridge failed for %r: %s", cfg.name, exc)

    # -- config CRUD ------------------------------------------------------------------
    def add_server(self, config: dict, *, connect: bool = False) -> dict:
        cfg = ServerConfig.from_dict(config)
        with self._lock:
            if not cfg.id:
                cfg.id = uuid.uuid4().hex[:12]
            if cfg.id in self._servers:
                raise McpError(f"a server with id {cfg.id!r} already exists")
            self._stash_secrets(cfg)
            self._servers[cfg.id] = cfg
            self._save()
        log.info("mcp server added id=%s name=%r category=%s transport=%s",
                 cfg.id, cfg.name, cfg.category, cfg.transport)
        if connect:
            self.connect(cfg.id)
        return self.public_server(cfg.id)

    def remove_server(self, server_id: str) -> None:
        with self._lock:
            cfg = self._servers.get(server_id)
            if cfg is None:
                raise McpError(f"no MCP server with id {server_id!r}")
            conn = self._conns.pop(server_id, None)
            if conn is not None:
                conn.client.close()
                self._emit(cfg, conn.tools, False)
            del self._servers[server_id]
            self._errors.pop(server_id, None)
            self._save()
        log.info("mcp server removed id=%s name=%r", server_id, cfg.name)

    def configure(self, server_id: str, **kw) -> dict:
        with self._lock:
            cfg = self._servers.get(server_id)
            if cfg is None:
                raise McpError(f"no MCP server with id {server_id!r}")
            for key in ("read_only", "enabled", "auto_connect"):
                if key in kw and kw[key] is not None:
                    setattr(cfg, key, bool(kw[key]))
            self._save()
            if not cfg.enabled and server_id in self._conns:
                conn = self._conns.pop(server_id)
                conn.client.close()
                self._emit(cfg, conn.tools, False)
        return self.public_server(server_id)

    def set_enabled(self, server_id: str, enabled: bool) -> dict:
        return self.configure(server_id, enabled=enabled)

    # -- connection lifecycle ---------------------------------------------------------
    def _transport_for(self, cfg: ServerConfig):
        if cfg.transport == "stdio":
            env = {k: resolve_value(v, self._home, cfg.name) for k, v in cfg.env.items()}
            return StdioTransport(cfg, _scrubbed_env(env))
        headers = {k: resolve_value(v, self._home, cfg.name) for k, v in cfg.headers.items()}
        return HttpTransport(cfg, headers)

    def _discover(self, cfg: ServerConfig, client: McpClient) -> _Conn:
        """tools/resources/prompts discovery — shared by connect() and the
        v13.26.44 list_changed refresh so both build verbs identically."""
        tools: list = []
        taken: set[str] = set()
        conn = _Conn(client=client, tools=tools)
        for raw in client.list_tools():
            try:
                tool = ToolDef.from_mcp(cfg, raw)
            except (ValueError, TypeError):
                continue
            tool.verb = mcp_verb(cfg.name, tool.name, taken)
            taken.add(tool.verb)
            conn.verb_of[tool.name] = tool.verb
            tools.append(tool)
        conn.resources = client.list_resources()
        conn.prompts = client.list_prompts()
        return conn

    def _on_notification(self, server_id: str, method: str) -> None:
        """v13.26.44: a connected server said its tool list changed
        (notifications/tools/list_changed). Refresh on a side thread —
        stdio callbacks arrive on the transport reader thread, which must
        keep pumping responses; duplicate bursts coalesce via _refreshing."""
        if method != "notifications/tools/list_changed":
            return
        with self._lock:
            if server_id in self._refreshing:
                return
            self._refreshing.add(server_id)

        def _run() -> None:
            try:
                self._refresh_tools(server_id)
            finally:
                with self._lock:
                    self._refreshing.discard(server_id)

        threading.Thread(target=_run, name="aura-mcp-refresh", daemon=True).start()

    def _refresh_tools(self, server_id: str) -> None:
        with self._lock:
            cfg = self._servers.get(server_id)
            conn = self._conns.get(server_id)
            if cfg is None or conn is None:
                return
            try:
                fresh = self._discover(cfg, conn.client)
            except Exception as exc:  # noqa: BLE001 — keep serving the old tools
                log.warning("mcp list_changed refresh failed for %r: %s", cfg.name, exc)
                self._errors[server_id] = str(exc)
                return
            old_tools = conn.tools
            conn.tools = fresh.tools
            conn.verb_of = fresh.verb_of
            conn.resources = fresh.resources
            conn.prompts = fresh.prompts
            self._errors.pop(server_id, None)
            self._emit(cfg, old_tools, False)
            self._emit(cfg, conn.tools, True)
            log.info("mcp tools refreshed after list_changed id=%s tools=%d",
                     server_id, len(conn.tools))

    def connect(self, server_id: str) -> dict:
        with self._lock:
            cfg = self._servers.get(server_id)
            if cfg is None:
                raise McpError(f"no MCP server with id {server_id!r}")
            if not cfg.enabled:
                raise McpError(f"{cfg.name!r} is disabled — enable it first")
            old = self._conns.pop(server_id, None)
            if old is not None:
                old.client.close()
                self._emit(cfg, old.tools, False)
            transport = self._transport_for(cfg)
            # v13.26.44: hear tools/list_changed from this server for as
            # long as the connection lives (set before start/initialize so
            # an early notification is not missed).
            transport.on_notification = (
                lambda method, params, _sid=server_id: self._on_notification(_sid, method))
            client = McpClient(cfg, transport)
            try:
                if cfg.transport == "stdio":
                    transport.start()
                client.initialize()
                conn = self._discover(cfg, client)
                tools = conn.tools
            except BaseException as exc:  # noqa: BLE001 — close half-open transports
                client.close()
                self._errors[server_id] = str(exc)
                raise
            self._conns[server_id] = conn
            self._errors.pop(server_id, None)
            with self._lock:      # v13.26.47: a fresh connection earns a clean slate
                for _k in [k for k in self._call_streak if k.startswith(f"{server_id}:")]:
                    del self._call_streak[_k]
            self._emit(cfg, tools, True)
            log.info("mcp connected id=%s name=%r tools=%d resources=%d prompts=%d",
                     server_id, cfg.name, len(tools), len(conn.resources), len(conn.prompts))
            return self.public_server(server_id)

    def disconnect(self, server_id: str) -> None:
        with self._lock:
            cfg = self._servers.get(server_id)
            conn = self._conns.pop(server_id, None)
            if cfg is None or conn is None:
                return
            conn.client.close()
            self._emit(cfg, conn.tools, False)
            log.info("mcp disconnected id=%s name=%r", server_id, cfg.name)

    def restore(self) -> None:
        """Reconnect opted-in servers at startup; failures are logged, never raised."""
        for cfg in list(self._servers.values()):
            if cfg.enabled and cfg.auto_connect:
                try:
                    self.connect(cfg.id)
                except Exception as exc:  # noqa: BLE001
                    log.warning("mcp auto-connect failed for %r: %s", cfg.name, exc)

    def close_all(self) -> None:
        for sid in list(self._conns):
            self.disconnect(sid)

    # -- execution ---------------------------------------------------------------------
    def preferred_search_tool(self):
        """v13.26.45: the connected ALLOW-class MCP *search* tool, if any.

        The executor routes generic builtin searches (search_web /
        get_latest_news) here automatically — the user never has to name
        the tool. Only tools policy already judges ALLOW qualify (a
        CONFIRM-class search tool must never be reached around its
        approval card), and only CONNECTED servers count (disconnecting
        instantly restores the builtin). Deterministic preference:
        web_search category, then "search" in the tool name, then a
        DuckDuckGo tool, then verb order."""
        with self._lock:
            cands = [t for conn in self._conns.values() for t in conn.tools
                     if t.verdict == "ALLOW" and _is_search_tool(t)]
            # v13.26.47 breaker: a tool that failed its last 2 calls in a row
            # (e.g. DuckDuckGo's VQD bot-protection on this IP) is skipped —
            # re-selecting it every search just burns a call each time.
            healthy = [t for t in cands
                       if self._call_streak.get(f"{t.server_id}:{t.name}", 0) < 2]
            if cands and not healthy:
                log.info("mcp search preference: %d candidate(s) sidelined after "
                         "repeated call failures — builtin search serves", len(cands))
            cands = healthy
        if not cands:
            return None
        cands.sort(key=lambda t: (
            _search_tool_class(t),          # v13.26.46 BUG-02: declared web_search first
            t.category != "web_search",
            "search" not in t.name.casefold(),
            "duckduckgo" not in f"{t.server_name} {t.name}".casefold(),
            t.verb))
        return cands[0]

    def handler_for(self, verb: str):
        """Executor dispatch fallback: handler(ex, args) for a registered verb."""
        with self._lock:
            for sid, conn in self._conns.items():
                for tool in conn.tools:
                    if tool.verb == verb:
                        return self._make_handler(sid, tool.name)
        return None

    def _make_handler(self, server_id: str, tool_name: str):
        def handler(_ex, args: dict) -> dict:
            result = self.call_tool(server_id, tool_name, dict(args or {}))
            return {"server": server_id, "tool": tool_name, "result": result}
        return handler

    def call_tool(self, server_id: str, tool_name: str, arguments: dict) -> dict:
        cfg = self._servers.get(server_id)
        started = time.monotonic()
        if cfg is None:
            raise ToolFailed(f"no MCP server with id {server_id!r}")
        conn = self._conns.get(server_id)
        if conn is None:
            raise ToolFailed(
                f"MCP server {cfg.name!r} is not connected — connect it in MCP Manager first")
        tool = next((t for t in conn.tools if t.name == tool_name), None)
        if tool is None:
            raise ToolFailed(f"{cfg.name!r} has no tool {tool_name!r} (tools changed?)")
        if cfg.read_only and not tool.read_only:
            self._audit_append(server_id, tool_name, ok=False, ms=0,
                               error="blocked: server is read-only")
            raise ToolFailed(
                f"{cfg.name!r} is in read-only mode — {tool_name!r} would change something; "
                "turn read-only off in MCP Manager to allow it")
        try:
            raw = conn.client.call_tool(tool_name, arguments or {},
                                        timeout=cfg.call_timeout_s)
        except ToolFailed as exc:
            self._audit_append(server_id, tool_name, ok=False,
                               ms=int((time.monotonic() - started) * 1000), error=str(exc))
            with self._lock:      # v13.26.47 breaker bookkeeping
                _k = f"{server_id}:{tool_name}"
                self._call_streak[_k] = self._call_streak.get(_k, 0) + 1
            raise
        except McpError as exc:
            self._audit_append(server_id, tool_name, ok=False,
                               ms=int((time.monotonic() - started) * 1000), error=str(exc))
            with self._lock:
                _k = f"{server_id}:{tool_name}"
                self._call_streak[_k] = self._call_streak.get(_k, 0) + 1
            raise ToolFailed(str(exc)) from exc
        with self._lock:
            self._call_streak.pop(f"{server_id}:{tool_name}", None)
        result = self._shape_result(raw)
        self._audit_append(server_id, tool_name, ok=True,
                           ms=int((time.monotonic() - started) * 1000))
        log.info("mcp call server=%s tool=%s ok ms=%d", cfg.name, tool_name,
                 int((time.monotonic() - started) * 1000))
        return result

    @staticmethod
    def _shape_result(raw: dict) -> dict:
        structured = raw.get("structuredContent")
        if isinstance(structured, dict) and structured:
            payload: object = structured
        else:
            texts = []
            for chunk in raw.get("content") or []:
                if isinstance(chunk, dict) and chunk.get("type") == "text":
                    texts.append(str(chunk.get("text") or ""))
            payload = {"text": "\n".join(texts)} if texts else raw
        blob = json.dumps(payload, ensure_ascii=False, default=str)
        if len(blob) > _RESULT_CAP:
            return {"truncated": True, "preview": blob[:_RESULT_CAP]}
        return payload if isinstance(payload, dict) else {"value": payload}

    def _audit_append(self, server_id: str, tool: str, *, ok: bool, ms: int,
                      error: str = "") -> None:
        cfg = self._servers.get(server_id)
        entry = {"ts": time.time(), "server_id": server_id,
                 "server": cfg.name if cfg else server_id, "tool": tool,
                 "ok": ok, "ms": ms}
        if error:
            entry["error"] = error[:300]
        with self._lock:
            self._audit.append(entry)

    # -- resources -------------------------------------------------------------------------
    def resolve_server(self, ref: str) -> ServerConfig:
        """Name or id → config. Ambiguous names fail loudly (never a guess)."""
        ref = str(ref or "").strip()
        if not ref:
            raise ToolFailed("no MCP server named — give a server name or id")
        with self._lock:
            if ref in self._servers:
                return self._servers[ref]
            matches = [c for c in self._servers.values()
                       if c.name.casefold() == ref.casefold()]
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                raise ToolFailed(
                    f"several MCP servers are named {ref!r} — use the server id "
                    "(shown in MCP Manager)")
            raise ToolFailed(f"no MCP server named {ref!r} — add it in MCP Manager first")

    def resolve_server_or_default(self, ref: str) -> ServerConfig:
        """v13.26.47: resolve_server for the resource verbs, plus a sane
        default. Field log 2027-01-02: the planner called mcp_resource with
        server='default' (no such server) twice and died — with exactly one
        configured server the intent is unambiguous; with several, the error
        now LISTS them (name + id) so the planner can correct itself."""
        try:
            return self.resolve_server(ref)
        except ToolFailed:
            with self._lock:
                servers = list(self._servers.values())
            if len(servers) == 1:
                return servers[0]
            if not servers:
                raise ToolFailed(
                    "no MCP servers configured — add one in MCP Manager first") from None
            listing = ", ".join(f"{c.name} ({c.id})" for c in servers)
            raise ToolFailed(
                f"no MCP server named {str(ref or '')!r} — configured servers: "
                f"{listing}; pass the exact name or id") from None

    def _connected_conn(self, cfg: ServerConfig) -> _Conn:
        conn = self._conns.get(cfg.id)
        if conn is None:
            raise ToolFailed(
                f"MCP server {cfg.name!r} is not connected — connect it in MCP Manager first")
        return conn

    @staticmethod
    def _shape_resources(raw_resources) -> list:
        out = []
        for r in (raw_resources or [])[:50]:
            if isinstance(r, dict) and r.get("uri"):
                out.append({"uri": str(r.get("uri")), "name": str(r.get("name") or ""),
                            "description": str(r.get("description") or "")[:200],
                            "mimeType": str(r.get("mimeType") or "")})
        return out

    def list_resources(self, ref: str) -> dict:
        cfg = self.resolve_server_or_default(ref)
        conn = self._connected_conn(cfg)
        started = time.monotonic()
        try:
            fresh = conn.client.list_resources()
        except McpError as exc:
            self._audit_append(cfg.id, "resource:list", ok=False,
                               ms=int((time.monotonic() - started) * 1000), error=str(exc))
            raise ToolFailed(str(exc)) from exc
        conn.resources = fresh
        self._audit_append(cfg.id, "resource:list", ok=True,
                           ms=int((time.monotonic() - started) * 1000))
        return {"server": cfg.name, "server_id": cfg.id, "mode": "list",
                "resources": self._shape_resources(fresh)}

    def read_resource(self, ref: str, uri: str) -> dict:
        cfg = self.resolve_server_or_default(ref)
        conn = self._connected_conn(cfg)
        uri = str(uri or "").strip()
        if not uri:
            raise ToolFailed("no resource uri given — list the server's resources first")
        started = time.monotonic()
        try:
            raw = conn.client.read_resource(uri)
        except McpError as exc:
            self._audit_append(cfg.id, "resource:read", ok=False,
                               ms=int((time.monotonic() - started) * 1000), error=str(exc))
            raise ToolFailed(str(exc)) from exc
        contents = raw.get("contents") if isinstance(raw, dict) else None
        if not isinstance(contents, list):
            contents = []
        blob = json.dumps(contents, ensure_ascii=False, default=str)
        truncated = len(blob) > _RESULT_CAP
        if truncated:
            contents = [{"truncated": True, "preview": blob[:_RESULT_CAP]}]
        self._audit_append(cfg.id, "resource:read", ok=True,
                           ms=int((time.monotonic() - started) * 1000))
        log.info("mcp resource server=%s uri=%s ok", cfg.name, uri[:120])
        return {"server": cfg.name, "server_id": cfg.id, "mode": "read",
                "uri": uri, "contents": contents, "truncated": truncated}

    # -- views ---------------------------------------------------------------------------
    def public_server(self, server_id: str) -> dict:
        cfg = self._servers[server_id]
        conn = self._conns.get(server_id)
        state = "connected" if conn else ("error" if server_id in self._errors else "disconnected")
        view = cfg.public_dict()
        view.update({
            "state": state,
            "last_error": self._errors.get(server_id, ""),
            "tools": [t.public_dict() for t in conn.tools] if conn else [],
            "resources": len(conn.resources) if conn else 0,
            "resource_list": self._shape_resources(conn.resources) if conn else [],
            "prompts": len(conn.prompts) if conn else 0,
            "server_info": conn.client.server_info if conn else {},
        })
        return view

    def status_payload(self) -> dict:
        with self._lock:
            return {"servers": [self.public_server(s) for s in self._servers],
                    "recent_activity": list(self._audit)[-10:],
                    "categories": list(CATEGORIES)}

    def export_server(self, server_id: str) -> dict:
        cfg = self._servers.get(server_id)
        if cfg is None:
            raise McpError(f"no MCP server with id {server_id!r}")
        return cfg.public_dict()
