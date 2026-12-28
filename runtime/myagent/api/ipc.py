"""P1 — the IPC envelope and the bridge.

Contract rules this file enforces (nothing here is optional):

* versioned envelope, `v` must equal 7
* per-session token; a call without it is refused before anything else happens
* unknown fields are rejected, not ignored
* every op has a schema; an op that is not in contracts/ipc.schema.json cannot be called
* every call has a deadline; a reply that misses it is E_TIMEOUT, not a hang
* one correlation id per call, present in every log line

The transport is deliberately thin: this module knows nothing about Tauri. `TauriBridge`
in the desktop host and a local socket transport both speak `call()`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import pathlib
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from ..errors import Code, AuraError

log = logging.getLogger("aura.ipc")

DEFAULT_DEADLINE_MS = 15_000


def _find(name: str) -> pathlib.Path:
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "contracts" / name
        if cand.exists():
            return cand
    raise FileNotFoundError(f"contracts/{name} not found — run agent/gen_contracts.py")


@dataclass(frozen=True)
class Envelope:
    """The only shape that crosses the process boundary."""
    v: int
    id: str
    op: str
    payload: dict
    token: str
    deadline_ms: int = DEFAULT_DEADLINE_MS

    def to_dict(self) -> dict:
        return {"v": self.v, "id": self.id, "op": self.op, "payload": self.payload,
                "token": self.token, "deadline_ms": self.deadline_ms}

    @classmethod
    def parse(cls, raw: dict) -> "Envelope":
        spec = load_ipc_spec()
        allowed = set(spec["properties"])
        unknown = set(raw) - allowed
        if unknown:
            raise IpcError(Code.E_SCHEMA_INVALID, f"unknown envelope field(s): {sorted(unknown)}")
        missing = set(spec["required"]) - set(raw)
        if missing:
            raise IpcError(Code.E_SCHEMA_INVALID, f"missing envelope field(s): {sorted(missing)}")
        if raw["v"] != spec["properties"]["v"]["const"]:
            raise IpcError(Code.E_SCHEMA_INVALID, f"envelope version {raw['v']} != 7")
        if not isinstance(raw["op"], str) or raw["op"] not in OPS:
            raise IpcError(Code.E_SCHEMA_INVALID, f"unknown op {raw.get('op')!r}")
        if not isinstance(raw["payload"], dict):
            raise IpcError(Code.E_SCHEMA_INVALID, "payload must be an object")
        return cls(v=raw["v"], id=str(raw["id"]), op=raw["op"], payload=raw["payload"],
                   token=str(raw["token"]), deadline_ms=int(raw.get("deadline_ms", DEFAULT_DEADLINE_MS)))


class IpcError(AuraError):
    def __init__(self, code: Code, message: str):
        super().__init__(message, code=code)


_IPC_SPEC: dict | None = None
def load_ipc_spec() -> dict:
    global _IPC_SPEC
    if _IPC_SPEC is None:
        _IPC_SPEC = json.loads(_find("ipc.schema.json").read_text(encoding="utf-8"))
    return _IPC_SPEC

OPS: tuple[str, ...] = tuple(load_ipc_spec()["properties"]["op"]["enum"])


def require_payload_fields(op: str, payload: dict) -> None:
    """Per-op payload contract: declared fields only, nothing required silently missing.

    §7 says "unknown fields are rejected, not ignored" — and the payload is where a caller
    would smuggle `sudo: true`. Envelope.parse checks the envelope; this checks the op.
    Ops without an `x-ops` entry are left alone (none today; the enum is generated from it).
    """
    spec = load_ipc_spec().get("x-ops", {}).get(op)
    if not spec:
        return
    props = spec.get("properties", {})
    allowed, required = set(props), set(spec.get("required", []))
    unknown = set(payload) - allowed
    if unknown:
        raise IpcError(Code.E_SCHEMA_INVALID, f"{op}: unknown payload field(s): {sorted(unknown)}")
    missing = required - set(payload)
    if missing:
        raise IpcError(Code.E_SCHEMA_INVALID, f"{op}: missing payload field(s): {sorted(missing)}")
    for key, value in payload.items():
        rule = props[key]
        kind = rule.get("type")
        ok = {
            "string": isinstance(value, str),
            "boolean": isinstance(value, bool),
            "integer": isinstance(value, int) and not isinstance(value, bool),
            "number": isinstance(value, (int, float)) and not isinstance(value, bool),
            "object": isinstance(value, dict),
            "array": isinstance(value, list),
        }.get(kind, True)
        if not ok:
            raise IpcError(Code.E_SCHEMA_INVALID, f"{op}.{key}: expected {kind}")
        if "enum" in rule and value not in rule["enum"]:
            raise IpcError(Code.E_SCHEMA_INVALID, f"{op}.{key}: not one of {rule['enum']}")
        if isinstance(value, str):
            if len(value) < rule.get("minLength", 0):
                raise IpcError(Code.E_SCHEMA_INVALID, f"{op}.{key}: shorter than {rule['minLength']}")
            if "maxLength" in rule and len(value) > rule["maxLength"]:
                raise IpcError(Code.E_SCHEMA_INVALID, f"{op}.{key}: longer than {rule['maxLength']}")
        if isinstance(value, list):
            if "minItems" in rule and len(value) < rule["minItems"]:
                raise IpcError(Code.E_SCHEMA_INVALID, f"{op}.{key}: fewer than {rule['minItems']} items")
            if "maxItems" in rule and len(value) > rule["maxItems"]:
                raise IpcError(Code.E_SCHEMA_INVALID, f"{op}.{key}: more than {rule['maxItems']} items")
            item_rule = rule.get("items", {})
            for index, item in enumerate(value):
                expected = item_rule.get("type")
                if expected == "string" and not isinstance(item, str):
                    raise IpcError(Code.E_SCHEMA_INVALID, f"{op}.{key}[{index}]: expected string")
                if isinstance(item, str):
                    if len(item) < item_rule.get("minLength", 0):
                        raise IpcError(Code.E_SCHEMA_INVALID, f"{op}.{key}[{index}]: too short")
                    if "maxLength" in item_rule and len(item) > item_rule["maxLength"]:
                        raise IpcError(Code.E_SCHEMA_INVALID, f"{op}.{key}[{index}]: too long")
            if rule.get("uniqueItems") and len(set(value)) != len(value):
                raise IpcError(Code.E_SCHEMA_INVALID, f"{op}.{key}: duplicate items")
    if op == "UserCommand":
        has_ids = "memory_ids" in payload
        consented = payload.get("use_memory_context") is True
        if has_ids and (not consented or not payload["memory_ids"]):
            raise IpcError(Code.E_SCHEMA_INVALID, "memory_ids require explicit use_memory_context consent")
        if consented and not has_ids:
            raise IpcError(Code.E_SCHEMA_INVALID, "use_memory_context requires selected memory_ids")


class SessionToken:
    """Minted once at sidecar spawn, held by the host, checked on every call."""

    def __init__(self, token: str | None = None):
        self.value = token or secrets.token_urlsafe(32)

    def check(self, presented: str) -> bool:
        return secrets.compare_digest(presented, self.value)


Handler = Callable[[dict], Awaitable[dict] | dict]


class _DynamicLimiter:
    """An asyncio limit that can be resized while calls are in flight
    (v13.26.16). The Bridge used a fixed ``asyncio.Semaphore``; the
    Settings → Agent limits value must apply per call without dropping
    in-flight work — lowering the cap waits for drains, raising it wakes
    waiters through the release path."""

    def __init__(self, maximum: int) -> None:
        self.maximum = max(1, int(maximum))
        self._in_use = 0
        self._cond = asyncio.Condition()

    async def acquire(self) -> None:
        async with self._cond:
            while self._in_use >= self.maximum:
                await self._cond.wait()
            self._in_use += 1

    async def release(self) -> None:
        async with self._cond:
            self._in_use = max(0, self._in_use - 1)
            self._cond.notify_all()

    async def set_maximum(self, maximum: int) -> None:
        async with self._cond:
            self.maximum = max(1, int(maximum))
            self._cond.notify_all()

    async def __aenter__(self) -> "_DynamicLimiter":
        await self.acquire()
        return self

    async def __aexit__(self, *_exc) -> bool:
        await self.release()
        return False


@dataclass
class Bridge:
    """Router + auth + deadline. The runtime side of the pipe."""
    token: SessionToken = field(default_factory=SessionToken)
    handlers: dict[str, Handler] = field(default_factory=dict)
    max_concurrent: int = 4
    #: v13.26.16: optional () -> prefs dict; when set (Runtime.wire does),
    #: its ``max_concurrent_tasks`` becomes the live limit, read per call.
    prefs_loader: Any = None
    _limiter: _DynamicLimiter | None = None

    def _current_limit(self) -> int:
        """The live concurrency cap: the user's pref when a loader is
        wired, else the legacy field default (4). Clamped 1..8 either way —
        a corrupt pref can never wedge or flood the pipe."""
        if self.prefs_loader is not None:
            try:
                value = int(self.prefs_loader().get(
                    "max_concurrent_tasks", self.max_concurrent))
            except Exception:  # noqa: BLE001 — a broken pref keeps the old cap
                return max(1, min(8, int(self.max_concurrent)))
            return max(1, min(8, value))
        return max(1, min(8, int(self.max_concurrent)))

    def op(self, name: str):
        """Register a handler. The name must already exist in the contract."""
        if name not in OPS:
            raise IpcError(Code.E_SCHEMA_INVALID, f"op {name!r} is not in contracts/ipc.schema.json")
        def deco(fn: Handler) -> Handler:
            self.handlers[name] = fn
            return fn
        return deco

    async def call(self, raw: dict) -> dict:
        """Host → runtime. Returns a reply envelope or raises IpcError/AuraError."""
        t0 = time.perf_counter()
        env = Envelope.parse(raw)                      # schema first: nothing else sees a bad frame
        require_payload_fields(env.op, env.payload)      # the op's own contract, before the token
        if not self.token.check(env.token):
            raise IpcError(Code.E_IPC_AUTH, "session token rejected")
        handler = self.handlers.get(env.op)
        if handler is None:
            raise IpcError(Code.E_RUNTIME_DOWN, f"op {env.op} has no handler")
        if self._limiter is None:
            self._limiter = _DynamicLimiter(self._current_limit())
        elif self._current_limit() != self._limiter.maximum:
            await self._limiter.set_maximum(self._current_limit())
        timeout = max(1, env.deadline_ms) / 1000
        async with self._limiter:
            try:
                result = await asyncio.wait_for(_maybe_await(handler(env.payload)), timeout=timeout)
                reply = {"v": 7, "id": env.id, "op": env.op, "ok": True, "result": result,
                         "error": None, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2)}
            except asyncio.TimeoutError:
                err = AuraError("deadline exceeded", code=Code.E_TIMEOUT, retryable=True)
                reply = {"v": 7, "id": env.id, "op": env.op, "ok": False, "result": None,
                         "error": err.to_dict(), "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2)}
            except AuraError as err:
                reply = {"v": 7, "id": env.id, "op": env.op, "ok": False, "result": None,
                         "error": err.to_dict(), "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2)}
            except Exception as exc:  # noqa: BLE001 — v13.4 field fix, runtime.log 2026-12-24:
                # a non-AuraError crash reached server._dispatch_line as a full
                # traceback ("unhandled error in ipc op=…"). Every exception now
                # becomes an honest reply envelope right here — the same shape
                # the host already handles — and the detail is named, not lost.
                err = AuraError(f"internal error in {env.op}: {type(exc).__name__}: {exc}"[:300],
                                code=Code.E_TOOL_FAILED)
                reply = {"v": 7, "id": env.id, "op": env.op, "ok": False, "result": None,
                         "error": err.to_dict(), "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2)}
        # v13.4 field fix: the log line now names the verb of a ToolInvoke and
        # the error code of a failure — the user's runtime.log had 121k lines
        # of "ipc op=ToolInvoke ok=True ms=…" with no way to tell WHICH tool
        # ran or WHY something failed. Verb names are contract words, never
        # user text, so this stays privacy-safe.
        extra = ""
        if env.op == "ToolInvoke":
            verb = env.payload.get("verb")
            if isinstance(verb, str):
                extra += f" verb={verb}"
            # v13.11 field diagnostics: WHICH argument set reached the schema
            # gate. Field names are contract words (never user text), so this
            # stays privacy-safe — and it turns "scroll got E_SCHEMA_INVALID"
            # into "scroll was missing 'amount'" in the log.
            if not reply["ok"]:
                raw_args = env.payload.get("args")
                if isinstance(raw_args, dict):
                    extra += f" fields={sorted(str(k) for k in raw_args)}"
        if not reply["ok"] and isinstance(reply.get("error"), dict):
            code = reply["error"].get("code")
            if code:
                extra += f" code={code}"
        log.info("ipc op=%s id=%s ok=%s ms=%s%s", env.op, env.id, reply["ok"], reply["elapsed_ms"], extra)
        return reply


async def _maybe_await(value):
    if asyncio.iscoroutine(value):
        return await value
    return value


def new_envelope(op: str, payload: dict, token: str, *, deadline_ms: int = DEFAULT_DEADLINE_MS) -> dict:
    """What the host sends. Kept here so both sides build identical frames."""
    return {"v": 7, "id": str(uuid.uuid4()), "op": op, "payload": payload,
            "token": token, "deadline_ms": deadline_ms}


def error_reply(env_id: str, exc: BaseException, *, op: str | None = None) -> dict:
    """The single place an exception becomes a reply envelope.

    Two rules, both learned the hard way:
      * a *typed* AuraError/IpcError keeps its contract code and message;
      * anything else is an unknown failure — `E_TOOL_FAILED`, with a message that says so and
        does not echo an arbitrary exception string (which can carry paths or library internals).
    Before this helper, an unexpected exception in a tool came back as `E_SCHEMA_INVALID`,
    because that was the `getattr(..., "value", default)` fallback. It was wrong: the schema was
    fine; the tool crashed.
    """
    code = getattr(getattr(exc, "code", None), "value", None)
    typed = isinstance(exc, AuraError) and code is not None
    body = {"v": 7, "id": str(env_id), "ok": False, "result": None, "error": {
        "code": code if typed else Code.E_TOOL_FAILED.value,
        "message": str(exc) if typed else f"internal error in {op or 'runtime'}: {type(exc).__name__}",
        "retryable": bool(getattr(exc, "retryable", False)) and typed,
    }}
    if op:
        body["op"] = op
    return body
