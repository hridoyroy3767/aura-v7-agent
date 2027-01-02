"""v13.24 — automatic memory extraction (the Settings → Memory toggle).

One job: read ONE line the user themselves said/typed and pull out the
durable facts worth keeping (their name, preferences, projects, dates),
in their own language, as standalone sentences. It is deliberately strict:

* only what the line actually states — no inference, no guessing;
* never commands/tasks/questions (nothing to remember in "open Notepad");
* never secrets (the manager's credential patterns re-check every row);
* at most 3 memories per line, kinds limited to the four runtime kinds;
* categories come from the user's Settings checkboxes — an unchecked
  category is never extracted;
* the whole pass is fail-silent: no provider, bad JSON, timeout — the chat
  reply already went out and is never delayed or broken by extraction.

Writes go through MemoryManager.store_automatic (provenance "automatic"),
so everything saved here is visible — and deletable — on the Memory page,
exactly like a fact the user saved by hand.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Awaitable, Callable

from .manager import KIND_TO_UI_CATEGORY, MEMORY_KINDS, looks_like_secret

log = logging.getLogger(__name__)

MAX_PER_TURN = 3
MIN_LINE_CHARS = 8

# v13.26.46 — provider-outage backoff. Field logs (2026-12-31/2027-01-01):
# with every provider down, EACH user line re-ran the full provider chain
# and logged another WARNING — 13 in one short session, ~35 in the next.
# Extraction is best-effort background work; backing off loses nothing
# (the line is gone either way once its turn ends) and keeps a dead
# provider from being hammered + the log spammed. 30 s → doubling → 10 min
# cap; any successful completion resets the streak.
_BACKOFF_BASE_S = 30.0
_BACKOFF_CAP_S = 300.0   # v13.26.47: 600s→300s — with single-flight the streak
                         # is real attempts now; 5 min max rest is plenty
_fail_streak = 0
_backoff_until = 0.0
_inflight = False   # v13.26.47: one extraction at a time (see below)

EXTRACTION_SYSTEM = """You extract durable memories from ONE line the user just said to their computer assistant.

Save ONLY facts the line itself states that will still matter later:
- personal facts: their name, family, where they live/study/work, things they own;
- preferences: likes, dislikes, habits, and how they want the assistant to behave or answer;
- projects: ongoing work, studies, or goals they mention as theirs;
- important dates (birthday, deadlines) stated as theirs.

NEVER save:
- passwords, keys, tokens, card numbers, or anything secret;
- one-off commands or tasks ("open Notepad", "search for X") — nothing durable is stated;
- questions ("what is my name?" states nothing);
- momentary feelings or requests ("I'm tired", "hurry up");
- anything about other people that the user did not state as a fact of their own life;
- anything you are inferring or unsure about. When in doubt, leave it out.

Write each memory as one short standalone sentence (max ~40 words) in the
SAME language the user used (Bangla line -> Bangla memory). Give each a
kind: "fact" (personal facts and dates), "preference" (likes and how they
want things done), "project" (ongoing work/study), or "other".

Reply with ONLY a JSON array of {"text": "...", "kind": "..."} objects,
at most 3. Reply [] when the line states nothing durable."""

CompleteFn = Callable[[list], Awaitable[Any]]


def parse_extractions(raw: str) -> list[dict]:
    """Defensively parse the model's reply into clean {text, kind} rows."""
    text = raw or ""
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(text[start:end + 1])
    except (ValueError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        body = str(item.get("text") or "").strip()
        kind = str(item.get("kind") or "fact").strip().lower()
        if kind not in MEMORY_KINDS:
            kind = "fact"
        if not (8 <= len(body) <= 500) or looks_like_secret(body):
            continue
        key = body.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append({"text": body, "kind": kind})
        if len(out) >= MAX_PER_TURN:
            break
    return out


async def extract_and_store(manager: Any, complete: CompleteFn,
                            user_text: str, prefs: dict) -> int:
    """Run one extraction pass for one trusted user line. Returns rows saved;
    every failure mode is a quiet 0 (extraction must never break a turn)."""
    if not prefs.get("automatic", True):
        return 0
    line = (user_text or "").strip()
    if len(line) < MIN_LINE_CHARS:
        return 0
    global _fail_streak, _backoff_until, _inflight
    if time.monotonic() < _backoff_until:
        return 0                       # v13.26.46: provider outage — don't hammer it
    if _inflight:
        # v13.26.47: field log 2027-01-02 showed SIX extraction warnings in
        # 3 seconds — concurrent turns all passed the backoff check before
        # the first failure armed it, each re-running the dead chain.
        # One extraction at a time; overlapping lines simply skip.
        return 0
    _inflight = True
    from ..providers.router import Message  # local: keeps import graph simple
    messages = [Message(role="system", content=EXTRACTION_SYSTEM),
                Message(role="user", content=line)]
    try:
        completion = await complete(messages)
    except Exception as exc:  # noqa: BLE001 — provider down: nothing saved, no harm
        # v13.26.37: still fail-silent for the TURN, but leave a session-log
        # breadcrumb — "no memory was saved" must be diagnosable, not mute.
        # v13.26.46: …and back off, so a dead provider isn't retried on
        # every line (the breadcrumb repeats only on real attempts).
        _fail_streak += 1
        _delay = min(_BACKOFF_BASE_S * (2 ** (_fail_streak - 1)), _BACKOFF_CAP_S)
        _backoff_until = time.monotonic() + _delay
        log.warning("memory extraction skipped (provider failed: %s) — backing off %.0fs",
                    exc, _delay)
        return 0
    finally:
        _inflight = False
    _fail_streak = 0
    _backoff_until = 0.0
    raw = getattr(completion, "text", completion if isinstance(completion, str) else "")
    enabled_categories = set(prefs.get("categories") or [])
    saved = 0
    for item in parse_extractions(str(raw or "")):
        if KIND_TO_UI_CATEGORY.get(item["kind"], "semantic") not in enabled_categories:
            continue
        try:
            manager.store_automatic(item["text"], kind=item["kind"])
            saved += 1
        except Exception:  # noqa: BLE001 — one bad row never blocks the rest
            continue
        if saved >= MAX_PER_TURN:
            break
    return saved
