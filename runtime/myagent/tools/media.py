"""v7.2 — `play_youtube`: one request, one song.

"ইউটিউব খোলো অমুক গানটা চালাও" should not need a cloud model. This module does the
whole thing deterministically:

1. a keyless web search (ADR-026's researcher) looks for a YouTube *watch* link for the
   query — the first match is opened, so the video page itself loads (and starts) rather
   than a results list the user has to click through;
2. when nothing matches (or the search endpoint is unreachable) the YouTube search page
   for the query opens instead — the honest fallback, always one click from playing.

Which of the two happened is in the evidence (`found_video`), never guessed. The URL is
built here or taken from cleaned search rows (http/https only) and re-validated before
any backend sees it.
"""
from __future__ import annotations

from urllib.parse import quote_plus

from ..errors import AuraError, Code
from .apps import validate_web_url

WATCH_HINTS = ("youtube.com/watch", "youtu.be/", "m.youtube.com/watch", "youtube.com/shorts/")
_SEARCH_URL = "https://www.youtube.com/results?search_query={q}"


class MediaLauncher:
    """The play flow. `researcher` and `launcher` are injected; None → real defaults."""

    def __init__(self, researcher=None, launcher=None):
        self.researcher = researcher
        self.launcher = launcher

    def play_youtube(self, query: str) -> dict:
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= 120:
            raise AuraError(f"play_youtube query {query!r} must be 2..120 characters",
                            code=Code.E_SCHEMA_INVALID)
        q = " ".join(query.split())

        found: dict | None = None
        search_error: str | None = None
        try:
            from ..research import WebResearcher
            researcher = self.researcher if self.researcher is not None else WebResearcher()
            evidence = researcher.search_web(f"site:youtube.com {q}", max_results=8)
            for row in evidence.get("rows", []):
                url = str(row.get("url", ""))
                if any(hint in url for hint in WATCH_HINTS):
                    found = {"url": url, "title": str(row.get("title", ""))}
                    break
        except Exception as exc:            # noqa: BLE001 — search failure is not fatal
            search_error = str(exc)

        if found is not None:
            target = validate_web_url(found["url"])
        else:
            target = validate_web_url(_SEARCH_URL.format(q=quote_plus(q)))

        from .apps import AppLauncher
        launcher = self.launcher if self.launcher is not None else AppLauncher()
        out = launcher.start_uri(target)
        return {"url": target, "query": q, "found_video": found is not None,
                "title": found["title"] if found else "",
                "search_error": search_error, **out}
