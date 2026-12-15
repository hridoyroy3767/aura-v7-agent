"""P6 — the input router: the one door every outside byte passes through before a prompt.

The contract's notes for this node, turned into rules:

  * size limits: text 8 KB, at most 2 images — enforced here, not hoped for upstream
  * **PII redaction happens here and only here** — one filter, one place to audit
  * prompt-injection scan: "ignore previous", "system:" patterns are flagged, never removed

Why one place: a second redactor somewhere else is a second redactor that drifts. Why flag and
not strip: removing text that looks like an instruction is a losing game (the attacker chooses
what gets removed); the label travels with the text and the policy gate refuses to let an
untrusted payload author a side effect (see perception/untrusted.py).

Two classes of thing, handled differently on purpose:

  * **PII** (emails, phones, card numbers, national IDs) — *redacted* to a typed placeholder
    `[email#1]`, `[phone#1]`, numbered so a prompt can still say "same number as before".
    This is about data minimisation: the model does not need the raw value.
  * **Injection signals** — *flagged* (`signals=[...]`) and kept verbatim. The words may be
    the user's own; only the gate decides what they may cause.

The output is a typed `AgentRequest`: after this point nothing is loose text.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from ..errors import AuraError, Code
from ..perception.untrusted import label

MAX_TEXT_BYTES = 8 * 1024
MAX_IMAGES = 2

# ── PII patterns, ordered so the greedy ones run first ──────────────────────
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_PHONE_BD = re.compile(r"(?:\+?880|0)1[3-9]\d{8}\b|\+\d{10,15}\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_NID_BD = re.compile(r"\b\d{10}\b|\b\d{17}\b")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def luhn_ok(digits: str) -> bool:
    """Only treat a 13–19 digit run as a card number if it passes the checksum."""
    nums = [int(c) for c in digits[::-1] if c.isdigit()]
    if not 13 <= len(nums) <= 19:
        return False
    total = 0
    for i, n in enumerate(nums):
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _spans(text: str) -> list[tuple[int, int, str]]:
    """Find PII spans, longest-match-first so a card number is not also a phone number."""
    found: list[tuple[int, int, str]] = []
    for m in _CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if luhn_ok(digits):
            found.append((m.start(), m.end(), "card"))
    for kind, rx in (("email", _EMAIL), ("iban", _IBAN), ("phone", _PHONE_BD),
                     ("id", _NID_BD), ("ip", _IPV4)):
        for m in rx.finditer(text):
            if not any(a <= m.start() < b or a < m.end() <= b for a, b, _ in found):
                found.append((m.start(), m.end(), kind))
    found.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    return found


@dataclass
class Redaction:
    text: str
    counts: dict[str, int]               # kind → how many spans were replaced
    original_sha256: str                 # so the trace proves which input produced this

    @property
    def changed(self) -> bool:
        return bool(self.counts)


def redact_pii(text: str) -> Redaction:
    """Replace PII with numbered, typed placeholders. Deterministic for the same input."""
    spans = _spans(text or "")
    if not spans:
        return Redaction(text=text or "", counts={}, original_sha256=_sha(text or ""))

    out: list[str] = []
    cursor = 0
    counters: dict[str, int] = {}
    seen: dict[tuple[str, str], str] = {}          # same value twice → same placeholder
    for start, end, kind in spans:
        if start < cursor:                          # overlapping span already replaced
            continue
        value = text[start:end]
        key = (kind, value)
        if key not in seen:
            counters[kind] = counters.get(kind, 0) + 1
            seen[key] = f"[{kind}#{counters[kind]}]"
        out.append(text[cursor:start])
        out.append(seen[key])
        cursor = end
    out.append(text[cursor:])
    return Redaction(text="".join(out), counts=counters, original_sha256=_sha(text or ""))


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()[:16]


@dataclass(frozen=True)
class AgentRequest:
    """Typed from here on. `untrusted` is true unless the user typed it in the box themselves."""
    id: str
    text: str
    source: str
    images: tuple[bytes, ...] = ()
    untrusted: bool = True
    signals: tuple[str, ...] = ()
    redactions: dict[str, int] = field(default_factory=dict)
    budget_tokens: int = 1024

    def to_dict(self) -> dict:
        return {"id": self.id, "source": self.source, "chars": len(self.text),
                "images": len(self.images), "untrusted": self.untrusted,
                "signals": list(self.signals), "redactions": dict(self.redactions),
                "budget_tokens": self.budget_tokens}


class Router:
    """RawInput in, AgentRequest out. Refuses what is too big; redacts; flags; never strips."""

    def __init__(self, *, max_text_bytes: int = MAX_TEXT_BYTES, max_images: int = MAX_IMAGES):
        self.max_text_bytes = max_text_bytes
        self.max_images = max_images

    def admit(self, *, text: str, source: str, images: list[bytes] | tuple[bytes, ...] = (),
              trusted_user_text: bool = False, request_id: str = "", budget_tokens: int = 1024) -> AgentRequest:
        if len(images) > self.max_images:
            raise AuraError(f"{len(images)} images > {self.max_images} allowed",
                            code=Code.E_PAYLOAD_TOO_LARGE)
        for i, img in enumerate(images):
            if not img:
                raise AuraError(f"image #{i} is empty", code=Code.E_SCHEMA_INVALID)
            if len(img) > 4 * 1024 * 1024:
                raise AuraError(f"image #{i} is {len(img)} bytes > 4 MB", code=Code.E_PAYLOAD_TOO_LARGE)

        # size is checked on the bytes, before redaction: redaction must not be a way to
        # smuggle an oversized payload past the limit
        raw_bytes = len((text or "").encode("utf-8"))
        if raw_bytes > self.max_text_bytes:
            raise AuraError(f"{raw_bytes} bytes > {self.max_text_bytes} limit",
                            code=Code.E_PAYLOAD_TOO_LARGE)

        red = redact_pii(text or "")
        untrusted = not trusted_user_text
        # the signal scan runs on the *redacted* text: the model will see that text, so that
        # is the text whose instructions matter
        u = label(red.text, source)
        return AgentRequest(
            id=request_id or _sha(source + red.original_sha256)[:12],
            text=red.text, source=source, images=tuple(images),
            untrusted=untrusted, signals=u.signals, redactions=red.counts,
            budget_tokens=budget_tokens,
        )
