"""One bounded model call that may only *restate* the fetched rows — never extend them.

The seam the Phase 0 audit asked for: after `search_web` / `get_latest_news` returns,
the session asks the configured model for a short answer **built strictly from the
given results**, numbered citations included. The prompt is explicit that anything
missing from the rows must be left out; `parse_answer` then refuses an empty answer
and leaves the raw evidence rows as the answer of record.

No model here means no summary layer at all: `compose` still returns the rows'
prompt, `parse_answer(None)` returns None, and the caller presents the raw results.
That is the honest degradation — not a canned summary pretending to be live.
"""
from __future__ import annotations

from ..errors import ToolFailed

#: Hard ceiling on what the router may spend on one summary (recovery R0-ish: bounded).
MAX_SUMMARY_TOKENS = 600


def compose(query: str, rows: list[dict], *, news: bool,
            lang: str | None = None) -> tuple[str, str]:
    """Return (system, user) prompts for the router — citation-locked, language-following.

    `lang` is the USER's language (v13.26.35): the search `query` has
    usually been rewritten into English by the planner, so "answer in
    the language of the question" silently became "answer in English"
    for a Bangla question (field screenshot 2026-12-30). When the
    caller's language is known it wins over the query's language.
    """
    kind = "news" if news else "search results"
    lines = []
    for i, row in enumerate(rows, start=1):
        stamp = f" ({row['published']})" if row.get("published") else ""
        line = f"[{i}] {row['title']}{stamp}\n    {row['url']}\n    {row.get('snippet') or ''}"
        if row.get("excerpt"):  # v13.26.9: fetched page text — still rows only
            line += f"\n    Page text: {row['excerpt']}"
        lines.append(line)
    body = "\n".join(lines) if lines else "(no results came back)"
    if lang and lang.lower().startswith("bn"):
        lang_line = "Answer in Bangla (বাংলা script), whatever language the search query is written in. "
    elif lang and lang.lower().startswith("en"):
        lang_line = "Answer in English. "
    else:
        lang_line = ("Answer in the same language as the question "
                     "(a question gets an answer in the same language). ")
    system = ("You are AURA, a voice assistant. Answer ONLY from the results below — add "
              "nothing, cite every claim with its source number [n], and say nothing the "
              "results do not contain. " + lang_line + "At most four sentences.")
    user = (f"Question: {query}\n\n{kind}:\n{body}\n\n"
            "Answer briefly now — from the results above only.")
    return system, user


def parse_answer(text: str | None) -> str | None:
    """Empty/whitespace → None (caller keeps raw rows). Otherwise the trimmed answer."""
    if not text:
        return None
    answer = text.strip()
    return answer or None


def require_rows(payload: dict) -> list[dict]:
    rows = payload.get("results")
    if not isinstance(rows, list) or not rows:
        raise ToolFailed("no live results to summarize — reporting the empty result as-is")
    return rows
