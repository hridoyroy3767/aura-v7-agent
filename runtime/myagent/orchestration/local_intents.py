"""P2 — local-first intents: a few commands must work without a cloud planner.

Why this exists (v7.1.3): the text planner calls a remote model, and on a network where the
provider endpoint is unreachable every one of those calls ends in `E_TIMEOUT` — even though
opening YouTube needs no intelligence at all, only a browser. The user-facing rule is
simple: if the utterance *is* one of these commands, answer it here, instantly, offline.

Safety rules, all deliberate:
* matching is strict — the whole utterance must reduce to the target after stripping
  imperative dressing words; anything richer goes to the model (a false negative is fine,
  a false positive is not);
* only R0/R1 verbs are produced (open_url, open_windows_settings, get_system_status);
* the produced steps still travel through `Planner.plan`'s normal loop, so the policy
  engine judges every step exactly as it judges a model's plan — this is a faster path
  to the same gate, never a bypass.
"""
from __future__ import annotations

import re

from ..providers.router import Plan, PlanStep

#: Words that only dress up an imperative; stripped from both ends before matching.
_DRESS = {
    # Bengali imperatives / particles
    "খোলো", "খুলো", "খোলা", "ওপেন", "করো", "কর", "করেন", "করে", "চালু",
    "দাও", "দেখাও", "দেখান", "বলো", "যাও", "তো",
    # English imperatives
    "please", "open", "launch", "start", "show", "the", "for", "me", "go", "to",
}

#: A bare link only counts when nothing but dressing words surrounds it.
_URL_RE = re.compile(r"https?://[^\s<>\"'।]+", re.I)

#: Exact targets after dressing-stripped normalisation → (verb, args).
_TARGETS: dict[str, tuple[str, dict]] = {
    # YouTube — the headline request; the browser opens, no model involved.
    "ইউটিউব": ("open_url", {"url": "https://www.youtube.com"}),
    "ইউটিউবটা": ("open_url", {"url": "https://www.youtube.com"}),
    "ইউটিউবটি": ("open_url", {"url": "https://www.youtube.com"}),
    "ইউটিউবে": ("open_url", {"url": "https://www.youtube.com"}),
    "youtube": ("open_url", {"url": "https://www.youtube.com"}),
    "youtube.com": ("open_url", {"url": "https://youtube.com"}),
    "www.youtube.com": ("open_url", {"url": "https://www.youtube.com"}),
    "m.youtube.com": ("open_url", {"url": "https://m.youtube.com"}),
    # Windows Settings (home page — a named section still belongs to the model)
    "সেটিং": ("open_windows_settings", {}),
    "সেটিংস": ("open_windows_settings", {}),
    "সেটিংসে": ("open_windows_settings", {}),
    "সেটিংএ": ("open_windows_settings", {}),
    "settings": ("open_windows_settings", {}),
    "setting": ("open_windows_settings", {}),
    "windows settings": ("open_windows_settings", {}),
    # System status — a pure local read.
    "অবস্থা": ("get_system_status", {}),
    "স্ট্যাটাস": ("get_system_status", {}),
    "সিস্টেম স্ট্যাটাস": ("get_system_status", {}),
    "সিস্টেমের অবস্থা": ("get_system_status", {}),
    "status": ("get_system_status", {}),
    "system status": ("get_system_status", {}),
}


def _tokens(text: str) -> list[str]:
    lowered = text.strip().lower()
    # sentence punctuation never carries meaning here; Bengali danda included
    lowered = re.sub(r"[!?।,.;:…\"'`(){}\[\]]+", " ", lowered)
    return lowered.split()


def _reduce(tokens: list[str]) -> str:
    """Strip dressing words from both ends until only the core utterance remains."""
    while tokens and tokens[0] in _DRESS:
        tokens = tokens[1:]
    while tokens and tokens[-1] in _DRESS:
        tokens = tokens[:-1]
    return " ".join(tokens)


def local_plan(goal: str) -> Plan | None:
    """A one-step plan for a pure local command, or None → the model decides."""
    if not isinstance(goal, str) or not goal.strip():
        return None

    # 1) a bare link, opened only when nothing but dressing words surrounds it
    match = _URL_RE.search(goal)
    if match:
        url = match.group(0).rstrip(".,!?;:")
        surroundings = _URL_RE.sub(" ", goal)
        if not _reduce(_tokens(surroundings)):
            return Plan(steps=[PlanStep(verb="open_url", args={"url": url},
                                       why="local intent: open the link the user pasted")],
                        source="local")

    # 2) exact target after dressing-stripped normalisation
    core = _reduce(_tokens(goal))
    if not core:
        return None
    hit = _TARGETS.get(core)
    if hit is None:
        return None
    verb, args = hit
    return Plan(steps=[PlanStep(verb=verb, args=dict(args),
                               why=f"local intent: {core!r} needs no cloud model")],
                source="local")
