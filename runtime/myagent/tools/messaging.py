"""Outbound messaging — ADR-007: an official API first, a draft always before a send.

The two-step shape is the whole point of the contract:

    draft_message  (R1, ALLOW)   →  returns a draft_id, stores the exact bytes
    send_message   (R4, CONFIRM) →  takes the draft_id + the approval token, sends *that* draft

Nothing here can send text that is not in a stored draft, and nothing can send a draft the
human did not approve: the approval token is bound to the hash of `{draft_id, approval_token}`,
and the draft is looked up by id, so changing one character of the body after approval changes
the payload hash and the gate refuses it.

**What actually leaves the machine.** Only a backend can send. v7.1 wires the WhatsApp
Business Cloud API (`CloudApiBackend`, credentials from env) — without them
`send_message` fails loudly with `E_TOOL_FAILED` and says which variable is missing.
Channels with no reviewed provider (messenger, sms) refuse with the reason.
That is deliberate: a "sent" that never left is the worst possible evidence.

ADR-007 preference order per channel:

    mail     → official API (Gmail API / Graph)   | SMTP as a second-class fallback
    telegram → Bot API (official)
    whatsapp → official Cloud API only; browser automation is explicitly NOT wired here
    sms      → no API wired; refused until a provider is chosen
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib import request as urlrequest

from ..errors import AuraError, Code, ToolFailed


class NotConfigured(ToolFailed):
    """An OPTIONAL backend the user simply never set up.

    v13.10 field fix (user runtime-3.log 2026-12-24): every single start logged
    "degraded=whatsapp: whatsapp backend not configured (needs WHATSAPP_TOKEN…)"
    — ten times in one session — and a non-technical user reading their log
    reasonably counted that as one of "the many problems". A backend nobody
    asked for is not degraded; it is optional and unconfigured, and the report
    now says exactly that."""

CHANNELS = ("mail", "whatsapp", "telegram", "sms", "messenger")

#: which transport ADR-007 says to use first, and whether it is wired in this build
TRANSPORTS = {
    "mail": {"preferred": "api", "wired": "smtp_or_api", "note": "SMTP works without OAuth; Gmail API needs a key"},
    "telegram": {"preferred": "api", "wired": "bot_api", "note": "Bot API token required"},
    # v7.1: the official Cloud API is wired — real HTTP send, credentials from env.
    # Without them the send fails loudly at the backend check; nothing is faked.
    "whatsapp": {"preferred": "api", "wired": "cloud_api",
                 "note": "WhatsApp Business Cloud API (WHATSAPP_TOKEN + WHATSAPP_PHONE_NUMBER_ID); no browser automation"},
    "sms": {"preferred": "api", "wired": "none", "note": "no provider chosen"},
    # Messenger: the API exists but Meta app review gates page/PSID sends — honestly
    # unwired until that review passes. The channel is in the contract so the refusal
    # is specific, not "unknown channel".
    "messenger": {"preferred": "api", "wired": "none",
                  "note": "Meta Graph API needs app review for PSID sends; not wired in this build"},
}

#: a phone number is `+` and digits; an email has one `@`. Both are checked before a draft exists.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?\d{7,15}$")
HANDLE_RE = re.compile(r"^@?[A-Za-z0-9_]{3,32}$")


def valid_target(channel: str, target: str) -> str:
    t = (target or "").strip()
    if channel == "mail" and not EMAIL_RE.match(t):
        raise AuraError(f"not an email address: {t!r}", code=Code.E_SCHEMA_INVALID)
    if channel in ("sms", "whatsapp") and not PHONE_RE.match(t.replace(" ", "")):
        raise AuraError(f"not a phone number: {t!r}", code=Code.E_SCHEMA_INVALID)
    if channel == "messenger" and not t.isdigit():
        raise AuraError(f"not a messenger PSID (digits): {t!r}", code=Code.E_SCHEMA_INVALID)
    if channel == "telegram" and not HANDLE_RE.match(t):
        raise AuraError(f"not a telegram handle: {t!r}", code=Code.E_SCHEMA_INVALID)
    return t


@dataclass
class Draft:
    draft_id: str
    channel: str
    target: str
    body: str
    created_at: float

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(
            {"channel": self.channel, "target": self.target, "body": self.body},
            ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    def to_dict(self) -> dict:
        return {"draft_id": self.draft_id, "channel": self.channel, "target": self.target,
                "body_bytes": len(self.body.encode()), "sha256": self.digest()}


class OutboundBackend(Protocol):
    """One method per channel the operator has actually configured."""

    def available(self, channel: str) -> bool: ...
    def send(self, draft: Draft) -> str: ...        # returns a provider message id


class CloudApiBackend:
    """WhatsApp Business Cloud API — the official ADR-007 transport, really wired.

    Credentials come from the environment (`WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`)
    and are never stored, logged, or echoed: construction without both raises, so an
    unconfigured machine refuses `send_message` with the exact reason instead of
    pretending. `send` performs one HTTPS POST with stdlib urllib (no new frozen
    dependency) and returns the Graph API's own message id — the id is the evidence.
    """

    API_VERSION = "v21.0"

    def __init__(self) -> None:
        self._token = os.environ.get("WHATSAPP_TOKEN", "").strip()
        self._phone_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
        if not self._token or not self._phone_id:
            raise NotConfigured("whatsapp backend not configured (needs WHATSAPP_TOKEN "
                             "and WHATSAPP_PHONE_NUMBER_ID environment variables)")

    def available(self, channel: str) -> bool:
        return channel == "whatsapp"

    def send(self, draft: Draft) -> str:
        url = (f"https://graph.facebook.com/{self.API_VERSION}/"
               f"{self._phone_id}/messages")
        payload = {"messaging_product": "whatsapp", "to": draft.target.replace(" ", ""),
                   "type": "text", "text": {"body": draft.body}}
        req = urlrequest.Request(
            url, data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self._token}",
                     "Content-Type": "application/json"},
            method="POST")
        try:
            with urlrequest.urlopen(req, timeout=15) as resp:   # noqa: S310 — graph.facebook.com, https
                status = getattr(resp, "status", 200)
                body = resp.read(64_000)
        except Exception as exc:  # noqa: BLE001 — transport failure, named honestly
            raise ToolFailed(f"whatsapp cloud api request failed: {exc}") from exc
        try:
            data = json.loads(body.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise ToolFailed(f"whatsapp cloud api returned non-JSON (HTTP {status})") from exc
        message_id = ""
        if isinstance(data, dict):
            messages = data.get("messages")
            if isinstance(messages, list) and messages and isinstance(messages[0], dict):
                message_id = str(messages[0].get("id") or "")
        if not message_id:
            err = data.get("error", {}).get("message") if isinstance(data, dict) else None
            raise ToolFailed(f"whatsapp cloud api did not accept the message"
                             + (f": {err}" if err else f" (HTTP {status})"))
        return message_id


@dataclass
class Outbox:
    """Drafts live in SQLite where there is one, so a restart cannot lose a half-approved
    message. Without a store (unit tests, a bare Executor) they live in memory — the behaviour
    is identical; only the lifetime differs, and `persistent` says which one you have."""

    store: Any = None
    backend: OutboundBackend | None = None
    _created: bool = field(default=False, init=False)
    _mem: dict[str, "Draft"] = field(default_factory=dict, init=False)
    _sent: set[str] = field(default_factory=set, init=False)

    @property
    def persistent(self) -> bool:
        return self.store is not None

    def _table(self) -> None:
        if self._created or self.store is None:
            return
        self.store.conn.execute(
            """CREATE TABLE IF NOT EXISTS message_drafts(
                 id TEXT PRIMARY KEY, channel TEXT NOT NULL, target TEXT NOT NULL,
                 body TEXT NOT NULL, sha256 TEXT NOT NULL, sent_at REAL, message_id TEXT,
                 created_at REAL NOT NULL)""")
        self._created = True

    def draft(self, channel: str, target: str, body: str) -> dict:
        if channel not in CHANNELS:
            raise AuraError(f"unknown channel {channel!r}", code=Code.E_SCHEMA_INVALID)
        target = valid_target(channel, target)
        if not body or not body.strip():
            raise AuraError("empty body", code=Code.E_SCHEMA_INVALID)
        d = Draft(draft_id=f"d_{int(time.time()*1000):x}_{hashlib.sha1(body.encode()).hexdigest()[:8]}",
                  channel=channel, target=target, body=body, created_at=time.time())
        self._table()
        if self.store is not None:
            self.store.conn.execute(
                "INSERT OR REPLACE INTO message_drafts(id,channel,target,body,sha256,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (d.draft_id, d.channel, d.target, d.body, d.digest(), d.created_at))
        else:
            self._mem[d.draft_id] = d
        return d.to_dict()

    def load(self, draft_id: str) -> Draft:
        if self.store is None:
            d = self._mem.get(draft_id)
            if d is None:
                raise ToolFailed(f"no such draft: {draft_id}")
            if d.draft_id in self._sent:
                raise AuraError("draft was already sent — one draft, one send",
                                code=Code.E_APPROVAL_MISMATCH)
            return d
        self._table()
        row = self.store.conn.execute(
            "SELECT id,channel,target,body,created_at,sent_at FROM message_drafts WHERE id=?",
            (draft_id,)).fetchone()
        if row is None:
            raise ToolFailed(f"no such draft: {draft_id}")
        if row["sent_at"]:
            raise AuraError("draft was already sent — one draft, one send", code=Code.E_APPROVAL_MISMATCH)
        return Draft(draft_id=row["id"], channel=row["channel"], target=row["target"],
                     body=row["body"], created_at=row["created_at"])

    def send(self, draft_id: str) -> dict:
        d = self.load(draft_id)
        t = TRANSPORTS[d.channel]
        if t["wired"] == "none":
            raise ToolFailed(f"{d.channel}: no outbound backend wired ({t['note']})")
        if self.backend is None or not self.backend.available(d.channel):
            raise ToolFailed(f"{d.channel}: backend not configured ({t['note']})")
        message_id = self.backend.send(d)
        self._mark_sent(d.draft_id, message_id)
        return {"message_id": message_id, "channel": d.channel, "to": d.target,
                "sha256": d.digest(), "bytes": len(d.body.encode())}

    def _mark_sent(self, draft_id: str, message_id: str) -> None:
        self._sent.add(draft_id)          # a draft is single-use: once sent, never again
        if self.store is not None:
            self.store.conn.execute(
                "UPDATE message_drafts SET sent_at=?, message_id=? WHERE id=?",
                (time.time(), message_id, draft_id))
