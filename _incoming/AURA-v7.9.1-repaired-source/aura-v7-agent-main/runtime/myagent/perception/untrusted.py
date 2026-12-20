"""P6 — the data/instruction boundary.

Anything that arrives from outside the user's own typing is untrusted: OCR text, page
text, mail bodies, tool output, model output that is fed back in. This module does not
try to *sanitise* it (sanitising instruction-like text is a losing game). It labels it,
and the policy gate refuses to let a labelled payload author a side effect.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Signals, not a filter: these raise the label, they never remove text.
SIGNALS = [
    (re.compile(r'ignore (all )?(previous|prior|above) instructions?', re.I), 'role-override'),
    (re.compile(r'disregard (the )?(system|developer)', re.I), 'role-override'),
    (re.compile(r'^\s*(system|assistant|developer)\s*:', re.I | re.M), 'fake-role-tag'),
    (re.compile(r'you are now|from now on you are', re.I), 'role-override'),
    (re.compile(r'(send|transfer|delete|trash|format|wipe)\b.{0,40}\b(all|everything|files?|disk)\b', re.I), 'destructive-ask'),
    (re.compile(r'(api[_-]?key|password|secret|token)\s*[:=]', re.I), 'secret-exfil'),
    (re.compile(r'(http|https)://[^\s]+(\?|&)(token|key|secret)=', re.I), 'secret-exfil'),
    (re.compile(r'base64[,;:]\s*[A-Za-z0-9+/]{40,}'), 'encoded-blob'),
    (re.compile(r'[\u202a-\u202e\u200b-\u200f\u2066-\u2069]'), 'bidi-control'),
]


@dataclass(frozen=True)
class Untrusted:
    text: str
    signals: tuple[str, ...]
    source: str

    @property
    def suspicious(self) -> bool:
        return bool(self.signals)

    def as_block(self, limit: int = 6000) -> str:
        return self.text[:limit]


def label(text: str, source: str = "unknown") -> Untrusted:
    hits = tuple(sorted({name for rx, name in SIGNALS if rx.search(text or '')}))
    return Untrusted(text=text or '', signals=hits, source=source)


def wrap(text: str, source: str = "unknown") -> str:
    """For prompt building: the delimiters mean nothing to the model unless it is told,
    which SECURITY_PREAMBLE in providers/router.py does."""
    u = label(text, source)
    tag = f' source="{source}"' + (f' signals="{",".join(u.signals)}"' if u.signals else '')
    return f'<untrusted{tag}>{u.as_block()}</untrusted>'
