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


def compose(query: str, rows: list[dict], *, news: bool) -> tuple[str, str]:
    """Return (system, user) prompts for the router — Bengali-first, citation-locked."""
    kind = "সংবাদ" if news else "সার্চ ফলাফল"
    lines = []
    for i, row in enumerate(rows, start=1):
        stamp = f" ({row['published']})" if row.get("published") else ""
        lines.append(f"[{i}] {row['title']}{stamp}\n    {row['url']}\n    {row.get('snippet') or ''}")
    body = "\n".join(lines) if lines else "(কোনো ফলাফল এসেনি)"
    system = ("তুমি AURA, একজন ভয়েস অ্যাসিস্ট্যান্ট। শুধুমাত্র নিচের ফলাফল দিয়ে "
              "উত্তর দাও — কোনো তথ্য যোগ কোরো না, আর প্রতিটি দাবির পাশে তার "
              "সূত্রের নম্বর [n] দাও। ফলাফলে যা নেই, তা বলো না। উত্তর বাংলায় দাও, "
              "চার বাক্যের বেশি নয়।")
    user = (f"প্রশ্ন: {query}\n\n{kind}:\n{body}\n\n"
            "এখন সংক্ষিপ্ত উত্তর দাও — শুধু উপরের ফলাফল থেকে।")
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
