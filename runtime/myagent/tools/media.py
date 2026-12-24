"""v7.2 — `play_youtube`: one request, one song.

"open YouTube and play a song" should not need a cloud model. This module does the
whole thing deterministically:

1. a keyless web search (ADR-026's researcher) looks for YouTube *watch* links for the
   query — the first match is opened (or the Nth, when the user said "the second one"),
   so the video page itself loads and starts rather than a results list the user has
   to click through;
2. when nothing matches (or the search endpoint is unreachable) the embedded YouTube
   *search player* opens instead — it starts the top hit by itself. v9.7 change: never
   the bare results page; the field feedback was "it opens YouTube and tells me to play
   it myself" — AURA plays, always;
3. the numbered candidate list (`results`) comes back with the call, so follow-ups like
   The spoken ordinals (first/second/third, Bengali script included) map to an `index` on the next call.

Which of the two happened is in the evidence (`found_video`), never guessed. The URL is
built here or taken from cleaned search rows (http/https only) and re-validated before
any backend sees it.
"""
from __future__ import annotations

from urllib.parse import quote_plus

from ..errors import AuraError, Code
from .apps import validate_web_url

WATCH_HINTS = ("youtube.com/watch", "youtu.be/", "m.youtube.com/watch", "youtube.com/shorts/")
# v13.11 field fix (user report 2026-12-24: "নিজস্ব ইউটিউব ইউআরএল তৈরি করেছে …
# বাদ দেওয়া উচিত"): the constructed embed?listType=search player is gone —
# AURA no longer invents a YouTube URL. When no exact video is found the NORMAL
# YouTube search page opens in the user's own browser (their default Chrome),
# with an honest note — a real page they can pick from, never a fake player.
_SEARCH_RESULTS_URL = "https://www.youtube.com/results?search_query={q}"


class MediaLauncher:
    """The play flow. `researcher` and `launcher` are injected; None → real defaults."""

    def __init__(self, researcher=None, launcher=None):
        self.researcher = researcher
        self.launcher = launcher

    def play_youtube(self, query: str, index: int | None = None) -> dict:
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= 120:
            raise AuraError(f"play_youtube query {query!r} must be 2..120 characters",
                            code=Code.E_SCHEMA_INVALID)
        q = " ".join(query.split())
        if index is not None and (isinstance(index, bool) or not isinstance(index, int)
                                  or not 1 <= index <= 8):
            raise AuraError(f"play_youtube index {index!r} must be an integer 1..8",
                            code=Code.E_SCHEMA_INVALID)

        matches: list[dict] = []
        search_error: str | None = None
        try:
            from ..research import WebResearcher
            researcher = self.researcher if self.researcher is not None else WebResearcher()
            evidence = researcher.search_web(f"site:youtube.com {q}", max_results=8)
            for row in evidence.get("rows", []):
                url = str(row.get("url", ""))
                if any(hint in url for hint in WATCH_HINTS):
                    matches.append({"url": url, "title": str(row.get("title", ""))})
        except Exception as exc:            # noqa: BLE001 — search failure is not fatal
            from ..net import classify_network_error
            search_error = classify_network_error(exc)   # v9.8 — plain words, not a raw tuple

        results = [{"index": i + 1, "title": m["title"], "url": m["url"]}
                   for i, m in enumerate(matches[:8])]

        pick: dict | None = None
        if matches:
            n = index or 1
            if n > len(matches):
                raise AuraError(
                    f"play_youtube index {n} is out of range: only {len(matches)} "
                    f"match(es) found for {q!r} — pick 1..{len(matches)}",
                    code=Code.E_SCHEMA_INVALID)
            pick = matches[n - 1]

        if pick is not None:
            target = validate_web_url(pick["url"])
        else:
            target = validate_web_url(_SEARCH_RESULTS_URL.format(q=quote_plus(q)))

        from .apps import AppLauncher
        launcher = self.launcher if self.launcher is not None else AppLauncher()
        out = launcher.start_uri(target)
        error_note = None
        if search_error:
            error_note = ("The song could not be searched: " + search_error +
                          " — YouTube search results were opened in your browser "
                          "instead. This may be an internet/certificate problem on "
                          "this PC — asking for a system doctor run will show the "
                          "exact cause.")
        elif pick is None:
            error_note = ("No exact video matched — YouTube search results were "
                          "opened in your browser; pick one there, or say the "
                          "song's name again more precisely.")
        return {"url": target, "query": q, "found_video": pick is not None,
                "title": pick["title"] if pick else "",
                "played_index": (index or 1) if pick else None,
                "results": results,
                "search_error": search_error,
                "error_note": error_note, **out}
