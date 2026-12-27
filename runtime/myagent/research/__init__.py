"""Live web research (v7.1) — the MISSING gap from the Phase 0 audit.

Nothing here fabricates: a provider fetches, a parser extracts, the researcher passes
the rows through with URLs intact, and (in the session) one bounded model call turns
those rows into a short answer that may only restate them. Provider failure surfaces
as `E_TOOL_FAILED` with the real reason — an answer of "no result" is a result, a
made-up one never is.
"""
from .providers import (  # noqa: F401 — re-exported vocabulary
    DuckDuckGoProvider,
    OpenRouterProvider,
    SearchError,
    SearchProvider,
    SearchResult,
    provider_from_env,
)
from .search import WebResearcher  # noqa: F401
from .summarize import compose, parse_answer  # noqa: F401

__all__ = [
    "DuckDuckGoProvider", "OpenRouterProvider", "SearchError",
    "SearchProvider", "SearchResult", "provider_from_env",
    "WebResearcher", "compose", "parse_answer",
]
