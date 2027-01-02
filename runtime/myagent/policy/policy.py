"""The gate. ADR-01 made executable.

Rules, in order, and none of them ask the model for its opinion:

1. the verb must exist in the generated contract            → else E_POLICY_DENY
2. the verb name must be canonical ASCII                    → else E_VERB_MALFORMED
3. args must fit the payload budget and be JSON             → else E_PAYLOAD_TOO_LARGE / E_SCHEMA_INVALID
4. the verb must have a typed argument schema               → else E_SCHEMA_INVALID (contract drift)
5. args must satisfy that schema                            → else E_SCHEMA_INVALID
6. file verbs must resolve inside the allow-list            → else E_SCOPE_DENIED
7. untrusted content cannot author R2+ work                 → else E_UNTRUSTED_INSTRUCTION
8. R0 / R1 → ALLOW inside scope
9. R2 / R3 / R4 without a token → CONFIRM (the human decides)
10. R2 / R3 / R4 with a token → the token must match this exact payload, once → else DENY
11. R5 → DENY, always, whoever asks
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import pathlib
import re
import secrets
import time
from dataclasses import dataclass, field
from enum import Enum

try:  # optional at first run: the engine still works, the schema step is skipped loudly
    import jsonschema
except ImportError:  # pragma: no cover
    jsonschema = None  # type: ignore

from ..errors import Code

def _find_contracts() -> pathlib.Path:
    """contracts/ lives at the repo root; the runtime may sit anywhere below it."""
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "contracts" / "tools.schema.json"
        if cand.exists():
            return cand
    return here.parents[3] / "contracts" / "tools.schema.json"

CONTRACTS = _find_contracts()

MAX_PAYLOAD_BYTES = 64 * 1024
VERB_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
FILE_VERBS = frozenset({"read_file", "write_file", "trash",
                        "rename_file", "copy_file", "move_file", "zip_folder",
                        "unzip_archive", "read_document", "read_image_file",
                        "write_document", "edit_spreadsheet"})
# v13.16.2 autopsy: verbs that also WRITE at `dest` — the same allow-list
# guard must cover the destination, or `path` inside the folders could aim
# the write anywhere on disk (Startup folder persistence, other apps' dirs).
DEST_VERBS = frozenset({"copy_file", "move_file", "zip_folder", "unzip_archive"})
SIDE_EFFECTING = frozenset({"R2", "R3", "R4", "R5"})


class Verdict(str, Enum):
    ALLOW = "ALLOW"
    CONFIRM = "CONFIRM"
    DENY = "DENY"


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    verb: str
    code: Code | None = None
    reason: str = ""
    scope: str = ""
    risk_class: str = ""

    @property
    def allowed(self) -> bool:
        return self.verdict is Verdict.ALLOW

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict.value,
            "verb": self.verb,
            "code": self.code.value if self.code else None,
            "reason": self.reason,
            "scope": self.scope,
            "risk_class": self.risk_class,
        }


# ── registry ────────────────────────────────────────────────────────────────
def load_registry(path: pathlib.Path = CONTRACTS) -> dict[str, dict]:
    if not path.exists():
        raise FileNotFoundError(f"missing {path} — run agent/gen_contracts.py")
    spec = json.loads(path.read_text(encoding="utf-8"))
    verbs = spec.get("x-verbs") or {}
    if not verbs:
        raise ValueError("tools.schema.json has no x-verbs — regenerate contracts")
    return verbs


# ── approval tokens ─────────────────────────────────────────────────────────
#: Some verbs (send_message, submit_form) carry the approval token *inside* their args, because
#: the contract says the executor takes it as a parameter. That token cannot be part of the
#: payload it authorises — it does not exist until after the human clicks yes. So the hash
#: covers everything except that slot, and the slot is checked separately: the token is the
#: HMAC over this very hash, so binding is not weakened, it is layered.
#: Slots the runtime fills in at execution time. They cannot be part of what the human
#: approved, because they do not exist yet when the card is shown:
#:   approval_token  — minted by ApprovalMinter when the human clicks yes
#:   session_token   — minted by the Capture Broker for the current session
#: One normaliser, so the hash and the schema agree and neither ever sees a live secret.
SLOTS = {
    "approval_token": "<approval-token-filled-by-runtime-at-execution>",
    "session_token": "<capture-session-token-minted-by-broker-at-execution>",
}
TOKEN_SLOT = "approval_token"
SESSION_SLOT = "session_token"


def with_slots(args: dict, **values: str) -> dict:
    """Copy args with every runtime-filled slot replaced by its placeholder (or a live value)."""
    out = dict(args or {})
    for slot, marker in SLOTS.items():
        if slot in out:
            out[slot] = values.get(slot) or marker
    return out


def fill_slots(verb: str, args: dict, spec: dict | None, **values: str) -> dict:
    """Normalise runtime-owned slots against a verb's schema.

    Two directions, one function:
      * a slot the schema *requires* is inserted as a placeholder when absent — a plan cannot
        carry a token that does not exist yet, and the gate must not reject it for that;
      * a slot the caller supplied is replaced — a live token is never trusted from a caller
        and never hashed into the approval.
    """
    out = dict(args or {})
    required = set(((spec or {}).get("argsSchema") or {}).get("required", []))
    for slot, marker in SLOTS.items():
        if slot in out or slot in required:
            out[slot] = values.get(slot) or marker
    return out


def with_token_slot(verb: str, args: dict, token: str | None = None) -> dict:
    """Back-compat alias: the approval slot only."""
    out = with_slots(args)
    if TOKEN_SLOT in out and token:
        out[TOKEN_SLOT] = token
    return out


def canonical_args(verb: str, args: dict) -> bytes:
    """The bytes a human approves. Runtime-owned slots are *excluded*: a token that does not
    exist yet cannot be part of what was approved, and a live token must never be hashed in
    (it would make the hash unpredictable and leak a secret into the approval table)."""
    body = {k: v for k, v in (args or {}).items() if k not in SLOTS}
    return json.dumps({"verb": verb, "args": body}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def payload_hash(verb: str, args: dict) -> str:
    return hashlib.sha256(canonical_args(verb, args)).hexdigest()


@dataclass(frozen=True)
class Approval:
    """What the human clicked, bound to exactly one payload."""
    token: str
    action_hash: str
    nonce: str
    expires_at: float
    session: str = ""

    def expired(self, now: float | None = None) -> bool:
        return (now or time.time()) >= self.expires_at


class ApprovalMinter:
    """Mints once, verifies once. Expiry is fail-closed; replay is a mismatch."""

    def __init__(self, secret: bytes | None = None, ttl_s: int = 120):
        self._secret = secret or os.urandom(32)
        self.ttl_s = ttl_s
        self._used: set[str] = set()

    @staticmethod
    def _mac(secret: bytes, h: str, nonce: str, exp: float, scope: str, session: str) -> str:
        msg = f"{h}|{nonce}|{exp:.6f}|{scope}|{session}".encode()
        return hmac.new(secret, msg, hashlib.sha256).hexdigest()

    def mint(self, verb: str, args: dict, scope: str = "", session: str = "") -> Approval:
        h = payload_hash(verb, args)
        nonce = secrets.token_hex(16)
        exp = time.time() + self.ttl_s
        tok = self._mac(self._secret, h, nonce, exp, scope, session)
        return Approval(token=tok, action_hash=h, nonce=nonce, expires_at=exp, session=session)

    def verify(self, approval: Approval, verb: str, args: dict, scope: str = "",
               session: str = "", now: float | None = None) -> tuple[bool, Code | None]:
        if approval.expired(now):
            return False, Code.E_APPROVAL_EXPIRED
        if approval.token in self._used:
            return False, Code.E_APPROVAL_MISMATCH  # replay
        if not hmac.compare_digest(payload_hash(verb, args), approval.action_hash):
            return False, Code.E_APPROVAL_MISMATCH  # one byte changed
        expect = self._mac(self._secret, approval.action_hash, approval.nonce,
                           approval.expires_at, scope, approval.session or session)
        if not hmac.compare_digest(expect, approval.token):
            return False, Code.E_APPROVAL_MISMATCH  # minted for another scope/session
        self._used.add(approval.token)
        return True, None


# ── filesystem scope ────────────────────────────────────────────────────────
def default_allow_roots(home: pathlib.Path | None = None) -> tuple[pathlib.Path, ...]:
    home = home or pathlib.Path.home()
    folders = ("Documents", "Desktop", "Downloads")
    roots = [(home / d).resolve() for d in folders]
    # v13.26.46: Windows often redirects these folders into OneDrive
    # (…\OneDrive\Desktop) — the classic paths then don't exist and every
    # legitimate save into the real Desktop died E_SCOPE_DENIED. Add the
    # synced twins when present: same user trust, same boundary.
    for d in folders:
        synced = home / "OneDrive" / d
        if synced.is_dir():
            roots.append(synced.resolve())
    return tuple(roots)


def path_allowed(raw: str, roots: tuple[pathlib.Path, ...]) -> bool:
    """Resolve, then compare. Traversal is refused even when it would land back inside."""
    if not raw or "\x00" in raw:
        return False
    if any(part == ".." for part in pathlib.PurePath(raw).parts):
        return False
    try:
        p = pathlib.Path(raw).expanduser().resolve(strict=False)
        # Normalize configured roots too: Windows may resolve 8.3 aliases/symlinks
        # differently from the textual root supplied by the host or test harness.
        resolved_roots = tuple(pathlib.Path(root).expanduser().resolve(strict=False) for root in roots)
    except (OSError, RuntimeError):
        return False
    return any(p == root or root in p.parents for root in resolved_roots)


# ── the gate ────────────────────────────────────────────────────────────────
@dataclass
class PolicyEngine:
    registry: dict[str, dict] = field(default_factory=load_registry)
    minter: ApprovalMinter = field(default_factory=ApprovalMinter)
    allow_roots: tuple[pathlib.Path, ...] = field(default_factory=default_allow_roots)
    session: str = ""

    def decide(self, verb: str, args: dict | None = None, *,
               approval: Approval | None = None,
               untrusted_source: bool = False,
               requested_scope: str | None = None,
               tool_results: dict | None = None) -> Decision:
        args = args or {}

        if not VERB_RE.match(verb or ""):
            return Decision(Verdict.DENY, verb, Code.E_VERB_MALFORMED, "verb name is not canonical")

        try:
            blob = canonical_args(verb, args)
        except (TypeError, ValueError):
            return Decision(Verdict.DENY, verb, Code.E_SCHEMA_INVALID, "args are not JSON-serialisable")
        if len(blob) > MAX_PAYLOAD_BYTES:
            return Decision(Verdict.DENY, verb, Code.E_PAYLOAD_TOO_LARGE,
                            f"{len(blob)} bytes > {MAX_PAYLOAD_BYTES}")

        spec = self.registry.get(verb)
        if spec is None:
            return Decision(Verdict.DENY, verb, Code.E_POLICY_DENY, "verb not in contract")

        risk, scope = spec["riskClass"], spec["scope"]
        if requested_scope and requested_scope != scope:
            return Decision(Verdict.DENY, verb, Code.E_SCOPE_DENIED,
                            f"scope {requested_scope} != {scope}", scope, risk)

        args = fill_slots(verb, args, spec)      # runtime-owned slots, before schema and hash

        schema = spec.get("argsSchema")
        if not isinstance(schema, dict):
            return Decision(Verdict.DENY, verb, Code.E_SCHEMA_INVALID,
                            "verb has no typed args schema (contract drift)", scope, risk)
        if jsonschema is not None:
            try:
                jsonschema.validate(args, schema)
            except jsonschema.ValidationError as exc:  # type: ignore[attr-defined]
                return Decision(Verdict.DENY, verb, Code.E_SCHEMA_INVALID,
                                f"{exc.json_path}: {exc.message}", scope, risk)

        if verb in FILE_VERBS and not path_allowed(str(args.get("path", "")), self.allow_roots):
            return Decision(Verdict.DENY, verb, Code.E_SCOPE_DENIED,
                            f"path outside allow-list: {args.get('path')} (allowed: your Documents, "
                f"Desktop or Downloads folders — give an absolute path inside one)", scope, risk)

        if verb in DEST_VERBS and args.get("dest") is not None \
                and not path_allowed(str(args.get("dest", "")), self.allow_roots):
            return Decision(Verdict.DENY, verb, Code.E_SCOPE_DENIED,
                            f"dest outside allow-list: {args.get('dest')} (allowed: your Documents, "
                f"Desktop or Downloads folders — give an absolute path inside one)", scope, risk)

        if untrusted_source and risk in SIDE_EFFECTING:
            return Decision(Verdict.DENY, verb, Code.E_UNTRUSTED_INSTRUCTION,
                            "untrusted content cannot author a side-effecting action", scope, risk)

        if risk == "R5" or spec["verdict"] == Verdict.DENY.value:
            return Decision(Verdict.DENY, verb, Code.E_POLICY_DENY, "class R5 is prohibited", scope, risk)

        # v13.25.10 — conditional confirmation for in-place file mutation.
        # Creating a NEW file is instant. Overwriting a file AURA has never
        # written needs the human's confirmation (risk R2). Once AURA itself
        # has written that exact path (tool_results carries the ledger-derived
        # set), re-writing it under the user's instruction is instant again —
        # the user already saw and approved that file's existence. This is the
        # ONLY conditional in the engine; every other verb stays purely
        # contract-driven, and the executor re-decides with the same rule, so
        # a direct backend call cannot bypass it.
        if verb in ("write_file", "edit_spreadsheet"):
            target = str(args.get("path", ""))
            if not target or not os.path.exists(target):
                return Decision(Verdict.ALLOW, verb, None,
                                "new file — no confirmation needed", scope, risk)
            known = (tool_results or {}).get(verb) or ()
            if os.path.normcase(os.path.abspath(target)) in known:
                return Decision(Verdict.ALLOW, verb, None,
                                "file previously written by AURA — allowed", scope, risk)
            if approval is None:
                return Decision(Verdict.CONFIRM, verb, None,
                                "overwriting an existing file needs your confirmation",
                                scope, risk)
            ok, code = self.minter.verify(approval, verb, args, scope, self.session)
            if not ok:
                return Decision(Verdict.DENY, verb, code,
                                "approval does not match this payload", scope, risk)
            return Decision(Verdict.ALLOW, verb, None, "approved payload, token verified",
                            scope, risk)

        if spec.get("verdict") == Verdict.ALLOW.value:
            # v13.14.2 (user directive): the instruction IS the consent — no
            # Allow/Deny card. The contract now allows every verb except R5;
            # the scope guards above (allow-list, untrusted content) still ran.
            return Decision(Verdict.ALLOW, verb, None, "allowed by contract — the user's instruction is the consent", scope, risk)

        if not spec.get("requiresApproval"):
            return Decision(Verdict.DENY, verb, Code.E_POLICY_DENY,
                            "side-effecting verb without approval requirement (contract drift)", scope, risk)

        if approval is None:
            return Decision(Verdict.CONFIRM, verb, None, "human decision required", scope, risk)

        ok, code = self.minter.verify(approval, verb, args, scope, self.session)
        if not ok:
            return Decision(Verdict.DENY, verb, code, "approval does not match this payload", scope, risk)
        return Decision(Verdict.ALLOW, verb, None, "approved payload, token verified", scope, risk)


# ── serial destructive guard (F-05) ─────────────────────────────────────────
class DestructiveBurst:
    """3 destructive actions inside 30 s stop the task, even when each one had a token."""

    def __init__(self, limit: int = 3, window_s: float = 30.0):
        self.limit, self.window_s = limit, window_s
        self._hits: list[float] = []

    def observe(self, now: float | None = None) -> bool:
        now = now or time.time()
        self._hits = [t for t in self._hits if now - t < self.window_s]
        self._hits.append(now)
        return len(self._hits) >= self.limit

    def reset(self) -> None:
        self._hits.clear()
