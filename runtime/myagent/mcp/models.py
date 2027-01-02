"""MCP domain models: server configs, tool definitions, permission classes.

The permission table (user-approved design, 2026-12-29):

    category        read tools     mutating tools
    web_search      ALLOW (R0)     CONFIRM (R2)
    email           ALLOW (R0)     CONFIRM (R2)   (send = human confirms)
    files           ALLOW (R0)     CONFIRM (R2)
    database        ALLOW (R0)     CONFIRM (R2)

MCP tool annotations refine this: `readOnlyHint: true` is authoritative,
`destructiveHint: true` always lands on CONFIRM, and a conservative
name heuristic (get_/list_/search_/read_/fetch_/query_/find_/…) treats
unannotated read-shaped tools as reads. One `_classify` result drives
both the policy spec registered for the planner AND the manager's
read-only-mode enforcement, so the two can never disagree.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

CATEGORIES = ("web_search", "email", "files", "database")
TRANSPORTS = ("stdio", "http")

#: name prefixes that read like reads when a server sends no annotations
READ_PREFIXES = ("get_", "list_", "search_", "read_", "fetch_", "query_",
                 "find_", "describe_", "check_", "count_", "show_", "lookup_")

_SECRETISH_KEY = re.compile(r"(key|token|secret|password|passwd|auth|credential)", re.I)
_SLUG_RE = re.compile(r"[^a-z0-9_]+")


def slugify(text: str, fallback: str = "x") -> str:
    out = _SLUG_RE.sub("_", (text or "").casefold()).strip("_")
    return out or fallback


def mcp_verb(server_name: str, tool_name: str, taken: set[str]) -> str:
    """`mcp__<server>__<tool>` fitting VERB_RE (`^[a-z][a-z0-9_]{1,40}$`)."""
    base = (f"mcp__{slugify(server_name)[:12].strip('_')}__"
            f"{slugify(tool_name)[:18].strip('_')}")
    if base not in taken:
        return base
    digest = hashlib.sha1(f"{server_name}\0{tool_name}".encode()).hexdigest()[:4]
    return f"{base[:36]}_{digest}"


@dataclass
class ServerConfig:
    """One user-configured MCP server. Secrets are NEVER stored here —
    values are `$secret:NAME` references resolved at connect time."""

    name: str
    category: str
    transport: str = "stdio"
    command: str = ""
    args: list = field(default_factory=list)
    cwd: str = ""
    url: str = ""
    headers: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)
    enabled: bool = True
    read_only: bool = False
    auto_connect: bool = False
    call_timeout_s: float = 30.0
    id: str = ""

    # -- validation -----------------------------------------------------------
    @classmethod
    def from_dict(cls, data: dict) -> "ServerConfig":
        if not isinstance(data, dict):
            raise ValueError("server config must be an object")
        name = str(data.get("name") or "").strip()
        if not name or len(name) > 80:
            raise ValueError("server name is required (1..80 chars)")
        category = str(data.get("category") or "").strip()
        if category not in CATEGORIES:
            raise ValueError(f"category must be one of {', '.join(CATEGORIES)}")
        transport = str(data.get("transport") or "stdio").strip()
        if transport not in TRANSPORTS:
            raise ValueError("transport must be stdio or http")
        args = data.get("args") or []
        if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
            raise ValueError("args must be a list of strings")
        headers = data.get("headers") or {}
        env = data.get("env") or {}
        if not isinstance(headers, dict) or not isinstance(env, dict):
            raise ValueError("headers/env must be objects")
        cfg = cls(
            id=str(data.get("id") or "").strip(),
            name=name, category=category, transport=transport,
            command=str(data.get("command") or "").strip(),
            args=list(args),
            cwd=str(data.get("cwd") or "").strip(),
            url=str(data.get("url") or "").strip(),
            headers={str(k): str(v) for k, v in headers.items()},
            env={str(k): str(v) for k, v in env.items()},
            enabled=data.get("enabled") is not False,
            read_only=bool(data.get("read_only")),
            auto_connect=bool(data.get("auto_connect")),
            call_timeout_s=float(data.get("call_timeout_s") or 30.0),
        )
        if cfg.transport == "stdio" and not cfg.command:
            raise ValueError("stdio transport needs a command (program to run; no shell is used)")
        if cfg.transport == "http" and not cfg.url.startswith(("http://", "https://")):
            raise ValueError("http transport needs an http(s) url")
        return cfg

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "category": self.category,
                "transport": self.transport, "command": self.command,
                "args": list(self.args), "cwd": self.cwd, "url": self.url,
                "headers": dict(self.headers), "env": dict(self.env),
                "enabled": self.enabled, "read_only": self.read_only,
                "auto_connect": self.auto_connect,
                "call_timeout_s": self.call_timeout_s}

    def public_dict(self) -> dict:
        """Export/UI shape: secret-shaped values become $secret: references
        so a literal key pasted into a field never travels or persists."""
        out = self.to_dict()
        for section in ("headers", "env"):
            redacted = {}
            for key, value in out[section].items():
                if value.startswith("$secret:") or _SECRETISH_KEY.search(key):
                    redacted[key] = value if value.startswith("$secret:") else "$secret:REDACTED"
                else:
                    redacted[key] = value
            out[section] = redacted
        return out


@dataclass
class ToolDef:
    server_id: str
    server_name: str
    category: str
    name: str
    description: str = ""
    input_schema: dict = field(default_factory=dict)
    annotations: dict = field(default_factory=dict)
    verb: str = ""                      # assigned at registration
    read_only: bool = False
    destructive: bool = False
    risk_class: str = "R2"
    verdict: str = "CONFIRM"            # ALLOW | CONFIRM

    @classmethod
    def from_mcp(cls, server: ServerConfig, raw: dict) -> "ToolDef":
        name = str(raw.get("name") or "").strip()
        if not name:
            raise ValueError("tool without a name")
        schema = raw.get("inputSchema")
        if not isinstance(schema, dict):
            schema = {}
        ann = raw.get("annotations")
        if not isinstance(ann, dict):
            ann = {}
        read_only, destructive, risk, verdict = classify_tool(
            server.category, name, ann)
        return cls(
            server_id=server.id, server_name=server.name,
            category=server.category, name=name,
            description=str(raw.get("description") or "").strip(),
            input_schema=schema, annotations=ann,
            read_only=read_only, destructive=destructive,
            risk_class=risk, verdict=verdict)

    def public_dict(self) -> dict:
        return {"name": self.name, "verb": self.verb,
                "description": self.description[:300],
                "read_only": self.read_only, "destructive": self.destructive,
                "risk_class": self.risk_class, "verdict": self.verdict,
                "input_schema": self.input_schema}

    # -- planner/policy spec ---------------------------------------------------
    def policy_spec(self) -> dict:
        return {"riskClass": self.risk_class, "scope": "mcp",
                "verdict": self.verdict,
                "requiresApproval": self.verdict != "ALLOW",
                "argsSchema": args_schema_for(self),
                "argsSpec": args_spec_for(self)}

    def planner_entry(self) -> dict:
        """The dict build_messages() renders + the policy spec, one shape:
        planner.tools values carry riskClass/scope/argsSpec (router.py)."""
        spec = self.policy_spec()
        return {"verb": self.verb, "riskClass": self.risk_class,
                "scope": "mcp", "argsSpec": spec["argsSpec"],
                "verdict": self.verdict,
                "requiresApproval": spec["requiresApproval"],
                "argsSchema": spec["argsSchema"]}


def classify_tool(category: str, name: str, annotations: dict) -> tuple[bool, bool, str, str]:
    """(read_only, destructive, risk_class, verdict) for one MCP tool."""
    ann = annotations or {}
    destructive = ann.get("destructiveHint") is True
    if destructive:
        return False, True, "R2", "CONFIRM"
    if ann.get("readOnlyHint") is True:
        return True, False, "R0", "ALLOW"
    lowered = name.casefold()
    # v13.26.46: action-word TOKENS veto every name heuristic below (and
    # the old prefix rule: `search_and_delete` used to pass as a read).
    # Token match, not substring — `list_posts` / `fetch_updates` stay reads.
    _action_words = ("delete", "remove", "send", "create", "write", "update",
                     "move", "trash", "pay", "post", "publish", "drop")
    _tokens = set(re.split(r"[^a-z0-9]+", lowered)) - {""}   # _SLUG_RE keeps "_"
    _has_action = bool(_tokens & set(_action_words))
    heuristic = (ann.get("readOnlyHint") is not False and not _has_action
                 and any(lowered.startswith(p) for p in READ_PREFIXES))
    if heuristic:
        return True, False, "R0", "ALLOW"
    # v13.26.46: search-shaped tools are reads. Field case (2027-01-01):
    # DuckDuckGo MCP's `duckduckgo_web_search` / `search` matched no
    # READ_PREFIX (prefix-only match), classified CONFIRM, and automatic
    # MCP search routing could therefore never engage — searches silently
    # stayed on the builtin while the MCP server sat connected. A
    # web_search-category server's search tool qualifies by construction;
    # the name-shape rule covers mis-categorized servers.
    if not _has_action:
        if category == "web_search" and "search" in lowered:
            return True, False, "R0", "ALLOW"
        if lowered == "search" or lowered.endswith("_search") or "duckduckgo" in lowered:
            return True, False, "R0", "ALLOW"
    # category default: anything not provably a read needs the human
    return False, False, "R2", "CONFIRM"


def args_schema_for(tool: ToolDef) -> dict:
    schema = dict(tool.input_schema or {})
    schema.setdefault("type", "object")
    if schema.get("type") != "object":
        schema = {"type": "object", "properties": {}}
    schema.setdefault("properties", {})
    # models legitimately add harmless extras; strict rejection would DENY
    # otherwise-good calls. The TOOL's own required/type rules still apply.
    schema.setdefault("additionalProperties", True)
    return schema


def args_spec_for(tool: ToolDef) -> str:
    props = args_schema_for(tool).get("properties") or {}
    required = set(args_schema_for(tool).get("required") or [])
    bits = []
    for key in sorted(props):
        kind = (props.get(key) or {}).get("type", "any")
        bits.append(f"{key}{'*' if key in required else ''}: {kind}")
    desc = " ".join(tool.description.split())[:140]
    spec = f"MCP {tool.name} on {tool.server_name} ({tool.category})"
    if desc:
        spec += f" — {desc}"
    spec += f" Args: {', '.join(bits) if bits else '(none)'}"
    return spec[:300]
