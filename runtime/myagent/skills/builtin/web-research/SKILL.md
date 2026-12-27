---
name: web-research
title: Web Research Assistant
description: Research a topic on the live web — search, read the best sources, and summarize with citations.
version: 1.0.0
category: research
keywords: [research, search, news, web, online, find out, latest]
tools: [search_web, get_latest_news, read_page, open_url]
references: [sources.md]
license: Proprietary
---

# Web Research Assistant

## Purpose
Answer questions that need current, real-world information from the web —
never from memory alone.

## When to use
The user asks to search, look up, check the latest, compare facts found
online, or read a specific page/article.

## Instructions
1. Search first with `search_web` using a focused query (add the topic's
   key terms, not a full sentence). For "today/latest news" use
   `get_latest_news` instead.
2. Open the 2–3 most relevant results with `read_page`. Prefer primary
   sources (official sites, papers, the publisher itself) over summaries
   of summaries — see references/sources.md.
3. If sources disagree, say so and show both figures.
4. Summarize in the user's language: the answer first, then the key
   details, then the source links you actually read.
5. If the user wants a page opened in their browser, use `open_url`.

## Required tools
search_web, get_latest_news, read_page, open_url

## Output expectations
A short answer with concrete facts and the links that were really read.
No invented dates, prices, or quotes — if a page would not load, say so.

## Limitations
- Search results can be stale or biased; cross-check important claims.
- Paywalled pages may return little text — report that honestly.

## Examples
- "what's the latest on X" → get_latest_news / search_web → read_page → summarize.
- "find the official price of Y" → search_web → read_page on the official result.
