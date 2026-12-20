# ADR-026: Live web research is keyless-first, URL-locked, and summarised under citation

- **Status:** Accepted
- **Date:** 2026-12-18

## Context

Phase 0 classified web search/news as MISSING: `runtime/myagent/research/` did not
exist, and the contract's `search_web` / `get_latest_news` (R0) had no implementation.
Two hard rules collide here: the master prompt demands **live, dated, sourced** results
with **zero fabricated news**, and the privacy stance says the default must not require
handing user queries to a keyed account.

## Decision

- **Providers behind one seam** (`SearchProvider`): DuckDuckGo's HTML endpoint serves
  `search_web` with no key; Bing's news RSS serves `get_latest_news` with real
  `pubDate` timestamps parsed by stdlib. `AURA_RESEARCH_FIXTURE` swaps in a recorded
  page for tests/demos (`live: false`); `AURA_NEWS_RSS_URL` is the user-supplied
  escape hatch. Provider failure → `E_TOOL_FAILED` naming the cause — never an
  empty "no results" dressed up as success.
- **Shape enforcement, not repair:** every row must carry an `http(s)` URL or it is
  dropped; titles/snippets are length-bounded; `published` is the source's own date
  or `null`. The raw rows are the evidence of record and always survive to the UI
  (links included).
- **One bounded summariser** in `handle_command` after execution: if the plan ran a
  search verb, a single `router.complete` (≤600 tokens) is asked to restate *only*
  the fetched rows with `[n]` citations, in Bengali, ≤4 sentences. The prompt forbids
  adding anything; `parse_answer` rejects an empty reply. No router / no rows / any
  provider error → `research.answer = null` and the raw rows remain the answer.
  The chat renders the answer **and** the rows' URLs, so links are visible even when
  no model spoke.

## Consequences

- Research never fabricates: there is no code path that produces a result row without
  fetching it, and no code path that produces an answer without rows.
- The summariser is additive — deleting it degrades to raw results, not to silence.
- Live endpoints are exercised only by fixture tests in CI; a live smoke test needs
  outbound network and stays an explicit, manually-run check (never claimed as
  verified in STATUS.md until it runs).

## Verification

- `tests/test_v71.py` — DDG parser (redirect unwrap, `javascript:` dropped), RSS
  dates, query bounds, fixture researcher rows, compose/parse locks.
- `tests/test_runtime.py` + `test_v71.py` — search plan end-to-end keeps rows when the
  summary model is absent.
- `contracts/tools.schema.json` — `search_web(query)` / `get_latest_news(topic)` R0,
  regenerated from the model.
