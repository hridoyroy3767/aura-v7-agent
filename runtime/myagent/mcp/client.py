"""MCP client: JSON-RPC 2.0 over STDIO (subprocess pipes) and Streamable
HTTP (POST + SSE responses). Sync by design — the runtime calls tools from
worker threads (`asyncio.to_thread`), and a thread+queue reader is the
robust cross-platform way to bound a pipe read (select() on Windows pipes
is unreliable).

Security posture:
- subprocess: argv only, shell=False, CREATE_NO_WINDOW off-console on
  Windows; environment is a scrubbed base + the server's configured vars
  (AURA's own secrets are NOT inherited). One Windows exception, still
  shell=False: Node's `npx`/`npm` are `.cmd` batch shims, which
  CreateProcess cannot run directly (WinError 2) — those are wrapped as
  `[COMSPEC, "/c", shim, *args]` via `_resolve_argv`.
- HTTP: loopback is not required (remote servers are the point), but
  redirects are not followed blindly by urllib for POSTs, credentials
  travel only in configured headers, and every failure is named.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import urllib.error
import urllib.request

from ..errors import ToolFailed
from .models import ServerConfig

PROTOCOL_VERSION = "2025-03-26"
_MAX_PAGES = 20


class McpError(Exception):
    """Connection/protocol failure with a user-actionable message."""


def _scrubbed_env(extra: dict[str, str]) -> dict[str, str]:
    base_keys = ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "USERPROFILE",
                 "HOME", "LANG", "LC_ALL", "COMSPEC", "PATHEXT")
    env = {k: os.environ[k] for k in base_keys if k in os.environ}
    env.update(extra)
    return env


def _resolve_argv(command: str, args: list[str], *,
                  _which=shutil.which, _comspec: str | None = None) -> list[str]:
    """Argv for the stdio server process, Windows-shim aware.

    `npx`/`npm`/`yarn` on Windows are `.cmd` batch files: CreateProcess
    (what Popen uses with shell=False) refuses them, surfacing as
    `[WinError 2] The system cannot find the file specified` — the exact
    failure a catalog `npx -y <package>` server hit in the field
    (v13.26.33). Batch shims therefore run through the command
    interpreter explicitly — `[COMSPEC, "/c", shim, *args]` — which is
    still argv-only (no shell string is ever built by us; Popen quotes
    each element). Real executables (node, uvx, python) and unresolved
    names pass through unchanged, so a missing binary still fails with
    the honest OSError from Popen.
    """
    resolved = _which(command) or command
    if resolved.lower().endswith((".cmd", ".bat")):
        shell = _comspec or os.environ.get("COMSPEC") or "cmd.exe"
        return [shell, "/c", resolved, *args]
    return [resolved, *args]


class _Pending:
    __slots__ = ("event", "result", "error")

    def __init__(self):
        self.event = threading.Event()
        self.result: dict | None = None
        self.error: str = ""


class StdioTransport:
    """One long-lived server process, line-delimited JSON-RPC."""

    def __init__(self, cfg: ServerConfig, env: dict[str, str]):
        self._cfg = cfg
        self._env = env
        self._proc: subprocess.Popen | None = None
        self._id_lock = threading.Lock()
        self._next_id = 0
        self._pending: dict[int, _Pending] = {}
        # v13.26.44: optional callable(method, params) for server
        # notifications (tools/list_changed …). Set by the manager.
        self.on_notification = None
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None

    def start(self) -> None:
        cmd = _resolve_argv(self._cfg.command, list(self._cfg.args))
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            # Binary pipes + explicit UTF-8 (the MCP stdio encoding): text
            # mode would use the locale codec — cp1252 on Windows — which
            # cannot even ENCODE a Bengali query (CI-caught, v13.26.30).
            self._proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, bufsize=0,
                env=self._env, cwd=self._cfg.cwd or None,
                creationflags=creationflags)
        except OSError as exc:
            raise McpError(f"could not start {self._cfg.name!r} ({self._cfg.command}): {exc}") from exc
        self._reader = threading.Thread(target=self._read_loop, daemon=True,
                                        name=f"mcp-{self._cfg.id}-stdout")
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True,
                                               name=f"mcp-{self._cfg.id}-stderr")
        self._reader.start()
        self._stderr_thread.start()

    # -- io --------------------------------------------------------------------
    def _read_loop(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                line = raw_line.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                mid = msg.get("id")
                if mid is not None and "method" in msg:
                    self._reply_error(mid, -32601, "this client does not serve requests")
                    continue
                if mid is None and "method" in msg:
                    # v13.26.44: a server NOTIFICATION (no id) — e.g.
                    # notifications/tools/list_changed. Hand it to the
                    # manager's listener; never let it break the reader.
                    cb = self.on_notification
                    if cb is not None:
                        try:
                            cb(str(msg.get("method")), msg.get("params") or {})
                        except Exception:  # noqa: BLE001 — listener bug ≠ dead transport
                            pass
                    continue
                if isinstance(mid, int):
                    with self._lock:
                        pending = self._pending.pop(mid, None)
                    if pending is not None:
                        if "error" in msg:
                            err = msg.get("error") or {}
                            pending.error = str(err.get("message") or "server error")
                        else:
                            pending.result = msg.get("result") or {}
                        pending.event.set()
        except (OSError, ValueError):
            pass
        finally:
            # process died: fail every waiter honestly instead of hanging
            with self._lock:
                waiting = list(self._pending.values())
                self._pending.clear()
            for pending in waiting:
                pending.error = "server process ended"
                pending.event.set()

    def _drain_stderr(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            for _line in proc.stderr:
                pass        # drained so the pipe never fills; details stay in the log file
        except (OSError, ValueError):
            pass

    def _reply_error(self, mid: int, code: int, message: str) -> None:
        self._send({"jsonrpc": "2.0", "id": mid,
                    "error": {"code": code, "message": message}})

    def _send(self, payload: dict) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            raise McpError(f"{self._cfg.name!r} is not running")
        line = json.dumps(payload, ensure_ascii=False)
        with self._write_lock:
            try:
                proc.stdin.write(line.encode("utf-8") + b"\n")
                proc.stdin.flush()
            except (OSError, ValueError) as exc:
                raise McpError(f"could not write to {self._cfg.name!r}: {exc}") from exc

    # -- rpc ---------------------------------------------------------------------
    def request(self, method: str, params: dict | None = None, timeout: float = 15.0) -> dict:
        if self._proc is None:
            raise McpError(f"{self._cfg.name!r} is not running")
        with self._id_lock:
            self._next_id += 1
            mid = self._next_id
        pending = _Pending()
        with self._lock:
            self._pending[mid] = pending
        try:
            self._send({"jsonrpc": "2.0", "id": mid, "method": method,
                        "params": params or {}})
        except McpError:
            with self._lock:
                self._pending.pop(mid, None)
            raise
        if not pending.event.wait(timeout):
            with self._lock:
                self._pending.pop(mid, None)
            raise McpError(f"{self._cfg.name!r} did not answer {method} within {timeout:g}s")
        if pending.error:
            raise McpError(f"{self._cfg.name!r}: {pending.error}")
        return pending.result or {}

    def notify(self, method: str, params: dict | None = None) -> None:
        try:
            self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})
        except McpError:
            pass            # a lost notification must not kill an otherwise live session

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            proc.wait(timeout=2.0)
        except Exception:  # noqa: BLE001 — escalate politely, then firmly
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass


class HttpTransport:
    """Streamable-HTTP, stateless POST mode: JSON-RPC POSTs, JSON or SSE
    responses. (The optional standalone GET stream is not opened in Phase 1;
    servers that require it say so in their error, which we surface.)"""

    def __init__(self, cfg: ServerConfig, headers: dict[str, str]):
        self._cfg = cfg
        self._headers = headers
        self._id_lock = threading.Lock()
        self._next_id = 0
        self.on_notification = None   # v13.26.44 — same hook as stdio

    def _post(self, payload: dict, timeout: float) -> dict:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream", **self._headers}
        req = urllib.request.Request(self._cfg.url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — user-configured server URL
                ctype = (resp.headers.get_content_type() or "").lower()
                deadline_payload = resp.read(4_000_000)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                # v13.26.44: name the OAuth case honestly — AURA has no
                # browser sign-in flow, so the workable path is a static
                # token header (the $secret: reference resolves from the
                # keyring/env and is never stored in the config).
                raise McpError(
                    f"{self._cfg.name!r} refused the connection (HTTP {exc.code}). "
                    "If this server expects OAuth sign-in, AURA cannot do the browser "
                    "flow — add a static token instead (server headers: "
                    "\"Authorization\": \"$secret:MY_TOKEN\"), or check the server's "
                    "credentials/headers") from exc
            raise McpError(f"{self._cfg.name!r} answered HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise McpError(f"could not reach {self._cfg.name!r} at {self._cfg.url}: {exc}") from exc
        text = deadline_payload.decode("utf-8", "replace")
        if "text/event-stream" in ctype:
            return self._from_sse(text, payload.get("id"))
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise McpError(f"{self._cfg.name!r} returned a non-JSON response") from exc
        return parsed if isinstance(parsed, dict) else {}

    def _notify(self, method: str, params) -> None:
        cb = self.on_notification
        if cb is not None:
            try:
                cb(method, params or {})
            except Exception:  # noqa: BLE001 — listener bug ≠ failed request
                pass

    def _from_sse(self, text: str, wanted_id) -> dict:
        found: dict | None = None
        for line in text.splitlines():
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk:
                continue
            try:
                msg = json.loads(chunk)
            except ValueError:
                continue
            if isinstance(msg, dict) and "method" in msg and "id" not in msg:
                # v13.26.44: bare notification riding the SSE stream
                # (tools/list_changed …) — surface it, keep scanning.
                self._notify(str(msg["method"]), msg.get("params"))
                continue
            if isinstance(msg, dict) and (wanted_id is None or msg.get("id") == wanted_id):
                found = msg
        return found or {}

    def request(self, method: str, params: dict | None = None, timeout: float = 15.0) -> dict:
        with self._id_lock:
            self._next_id += 1
            mid = self._next_id
        msg = self._post({"jsonrpc": "2.0", "id": mid, "method": method,
                          "params": params or {}}, timeout)
        if "method" in msg and "id" not in msg:
            # v13.26.44: the server answered with a bare notification
            # instead of a result — surface it and report "no result"
            # honestly rather than mistaking it for an empty success.
            self._notify(str(msg["method"]), msg.get("params"))
            raise McpError(f"{self._cfg.name!r} sent a notification ({msg['method']}) instead of a result")
        if "error" in msg:
            err = msg.get("error") or {}
            raise McpError(f"{self._cfg.name!r}: {err.get('message') or 'server error'}")
        result = msg.get("result")
        return result if isinstance(result, dict) else {}

    def notify(self, method: str, params: dict | None = None) -> None:
        try:
            self._post({"jsonrpc": "2.0", "method": method, "params": params or {}}, 5.0)
        except McpError:
            pass

    def close(self) -> None:
        return None


class McpClient:
    """initialize + discovery + calls over either transport."""

    def __init__(self, cfg: ServerConfig, transport):
        self.cfg = cfg
        self.transport = transport
        self.server_info: dict = {}
        self.capabilities: dict = {}

    def initialize(self, version: str = "0") -> dict:
        result = self.transport.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "AURA", "version": version},
        }, timeout=15.0)
        self.server_info = result.get("serverInfo") or {}
        self.capabilities = result.get("capabilities") or {}
        self.transport.notify("notifications/initialized", {})
        return result

    def _list(self, method: str, timeout: float = 15.0) -> list[dict]:
        items: list[dict] = []
        cursor = ""
        for _ in range(_MAX_PAGES):
            params = {"cursor": cursor} if cursor else {}
            try:
                result = self.transport.request(method, params, timeout=timeout)
            except McpError as exc:
                if "not found" in str(exc).lower() or "-32601" in str(exc) or "method" in str(exc).lower():
                    return items          # capability absent: honestly empty
                raise
            for item in result.get({
                "tools/list": "tools", "resources/list": "resources",
                "prompts/list": "prompts",
            }.get(method, ""), []) or []:
                if isinstance(item, dict):
                    items.append(item)
            cursor = str(result.get("nextCursor") or "")
            if not cursor:
                break
        return items

    def list_tools(self) -> list[dict]:
        return self._list("tools/list")

    def list_resources(self) -> list[dict]:
        return self._list("resources/list")

    def list_prompts(self) -> list[dict]:
        return self._list("prompts/list")

    def read_resource(self, uri: str, timeout: float = 15.0) -> dict:
        return self.transport.request("resources/read", {"uri": uri}, timeout=timeout)

    def call_tool(self, name: str, arguments: dict, timeout: float = 30.0) -> dict:
        result = self.transport.request(
            "tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
        if result.get("isError"):
            texts = [str(c.get("text") or "") for c in (result.get("content") or [])
                     if isinstance(c, dict) and c.get("type") == "text"]
            detail = " ".join(t for t in texts if t).strip() or "the tool reported an error"
            raise ToolFailed(f"MCP tool {name!r} failed: {detail[:400]}")
        return result

    def close(self) -> None:
        self.transport.close()
