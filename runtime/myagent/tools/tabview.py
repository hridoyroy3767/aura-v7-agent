"""v7.4 — `tabview`: **Aura's own browser window**, whose tab text we can read.

The user's directive allows the agent to use "its own browser or my Chrome".
Their own Chrome stays exactly as it is (open_url without the managed flag keeps
launching the system browser). When the user then asks to read this tab's text,
the text can only be read from a browser we hold a handle to — so Aura can also
open links in its **own** Chromium window (Playwright, persistent profile under
AURA_HOME/browser-profile) and read each tab's inner text back, bounded and
labelled exactly like `read_page`.

Degrade rule (the house style): Playwright or its Chromium download missing →
`TabView.open`/`read_text` raise ToolFailed with an actionable hint and the
caller falls back to the system browser / URL re-fetch. Never a fake tab.

Security: text read from a page is untrusted content — it returns as evidence
and can never become a plan (policy rule 7 already blocks that). No cookie,
password, or form data is read; only visible inner text, capped in size.
"""
from __future__ import annotations

import os
import pathlib
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Protocol


def _focus(page: Any) -> None:
    """Put this tab and its window in front (the user must SEE the browser)."""
    try:
        page.bring_to_front()
    except Exception:  # noqa: BLE001 — display focus is best-effort
        pass
    try:
        import pygetwindow as gw
        title = (page.title() or "")[:60]
        for win in gw.getWindowsWithTitle(title) if title else []:
            try:
                if win.isMinimized:
                    win.restore()
                win.activate()
                break
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass

from ..errors import Code, ToolFailed

MAX_TEXT_CHARS = 24_000


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "")).strip()


class TabBackend(Protocol):
    def open(self, url: str) -> dict: ...
    def tabs(self) -> list[dict]: ...
    def read_text(self, tab_id: str) -> str: ...
    def close(self, tab_id: str) -> None: ...


@dataclass
class TabView:
    """Registry over a TabBackend. Fakes implement the protocol in tests."""

    backend: Any = None        # TabBackend-shaped; None → loud failure, never a fake
    home: pathlib.Path | None = None
    _seq: int = 0
    _order: list[str] = field(default_factory=list)

    def _require(self) -> TabBackend:
        if self.backend is None:
            raise ToolFailed(
                "Our browser (Playwright/Chromium) is not available — "
                "run `pip install playwright && playwright install chromium`, "
                "or pass the URL directly to read_page."
            )
        return self.backend

    def open(self, url: str) -> dict:
        back = self._require()
        out = dict(back.open(url))
        self._order.append(out["tab_id"])
        return out

    def list(self) -> list[dict]:
        if self.backend is None:
            return []
        return [dict(t) for t in self.backend.tabs()]

    def read_text(self, ref: str) -> dict:
        """Read one tab's visible text. `ref` is a tab id, a title substring,
        or "current"/"active" (or the Bengali-script "this tab") for the most recently opened tab."""
        back = self._require()
        tabs = back.tabs()
        if not tabs:
            raise ToolFailed("No AURA tab is open — open a link with open_url (managed) first.")
        key = _norm(ref).lower()
        chosen = None
        if key in ("", "current", "active", "এই ট্যাব", "current tab", "this tab"):
            live = {t["tab_id"] for t in tabs}
            for tid in reversed(self._order):
                if tid in live:
                    chosen = tid
                    break
            chosen = chosen or tabs[-1]["tab_id"]
        else:
            for t in tabs:
                if t["tab_id"] == ref or key in _norm(t.get("title", "")).lower() \
                        or key in _norm(t.get("url", "")).lower():
                    chosen = t["tab_id"]
                    break
        if chosen is None:
            raise ToolFailed(f"Tab not found: {ref!r} — open tabs: "
                             + ", ".join(f"{t['tab_id']}({t.get('title','')[:30]})" for t in tabs))
        text = _norm(back.read_text(chosen))
        meta = next(t for t in tabs if t["tab_id"] == chosen)
        return {
            "tab_id": chosen,
            "title": meta.get("title", ""),
            "url": meta.get("url", ""),
            "text": text[:MAX_TEXT_CHARS],
            "chars": min(len(text), MAX_TEXT_CHARS),
            "truncated": len(text) > MAX_TEXT_CHARS,
        }

    def _resolve(self, ref: str, tabs: list[dict]) -> str:
        """The same tab lookup read_text uses: id, title/url substring, or 'current'."""
        key = _norm(ref).lower()
        if key in ("", "current", "active", "এই ট্যাব", "current tab", "this tab"):
            live = {t["tab_id"] for t in tabs}
            for tid in reversed(self._order):
                if tid in live:
                    return tid
            return tabs[-1]["tab_id"]
        for t in tabs:
            if t["tab_id"] == ref or key in _norm(t.get("title", "")).lower() \
                    or key in _norm(t.get("url", "")).lower():
                return t["tab_id"]
        raise ToolFailed(f"Tab not found: {ref!r} — open tabs: "
                         + ", ".join(f"{t['tab_id']}({t.get('title','')[:30]})" for t in tabs))

    def activate(self, ref: str) -> dict:
        """Bring one owned tab (and its window) to the front — v9.3."""
        back = self._require()
        tabs = back.tabs()
        if not tabs:
            raise ToolFailed("No AURA tab is open — there is nothing to switch to.")
        chosen = self._resolve(ref, tabs)
        out = back.activate(chosen) if hasattr(back, "activate") \
            else {"tab_id": chosen}
        return dict(out, activated=True, tab_id=chosen)

    def close(self, ref: str) -> dict:
        """Close one managed tab (v7.8). Same lookup rules as read_text; loud on no match."""
        back = self._require()
        tabs = back.tabs()
        if not tabs:
            raise ToolFailed("No AURA tab is open — there is nothing to close.")
        chosen = self._resolve(ref, tabs)
        meta = next(t for t in tabs if t["tab_id"] == chosen)
        back.close(chosen)
        if chosen in self._order:
            self._order.remove(chosen)
        return {"closed": True, "tab_id": chosen,
                "title": meta.get("title", ""), "url": meta.get("url", "")}


class PlaywrightTabBackend:
    """The real backend: one persistent Chromium on its own worker thread.

    Same thread-affinity contract as browser.PlaywrightBackend — Playwright's
    sync API is never touched from the caller's thread; jobs go through queues.
    The profile lives under AURA_HOME/browser-profile so the user's own Chrome
    profile is never read or touched.
    """

    def __init__(self, home: pathlib.Path | None = None):  # pragma: no cover - Windows
        self.home = home
        self._jobs: Any = None
        self._done: Any = None
        self._thread: Any = None

    # ── worker thread ──────────────────────────────────────────────────────
    def _worker_loop(self, jobs, done) -> None:  # pragma: no cover - Windows
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:
            done.put(("err", ToolFailed(f"Playwright is not available: {exc}")))
            return
        with sync_playwright() as pw:
            base = self.home or pathlib.Path(
                os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))
            # v9.3 — the shipped Chromium lives next to the installed app
            # (`<install>/ms-playwright`); dev machines use playwright's own
            # default cache. Only set the env when a bundled dir exists.
            for cand in (pathlib.Path(sys.executable).resolve().parent.parent
                         / "ms-playwright", base / "ms-playwright"):
                if cand.is_dir() and os.environ.get("PLAYWRIGHT_BROWSERS_PATH") is None:
                    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(cand)
                    break
            profile = base / "browser-profile"
            profile.mkdir(parents=True, exist_ok=True)
            headless = os.environ.get("AURA_BROWSER_HEADLESS", "") not in ("", "0", "false")
            # v9.5 — headless runs use channel='chromium': the full browser's own
            # headless mode, so the ~110MB headless-shell never needs to ship
            # (capability identical: same engine, same rendering).
            ctx = pw.chromium.launch_persistent_context(
                str(profile), headless=headless,
                # v9.7 — videos must START themselves when AURA opens a song page:
                # without this flag Chromium's autoplay policy blocks playback until
                # a click, which is exactly the "play it yourself" experience the
                # user rejected.
                args=["--window-size=1280,860", "--autoplay-policy=no-user-gesture-required"],
                **({"channel": "chromium"} if headless else {}))
            pages = {}      # tab_id -> page
            seq = 0
            while True:
                fn, arg, res = jobs.get()
                if fn == "stop":
                    try:
                        ctx.close()
                    except Exception:
                        pass
                    done.put(("ok", None))
                    return
                try:
                    if fn == "open":
                        seq += 1
                        page = ctx.new_page()
                        page.goto(arg, wait_until="domcontentloaded", timeout=45_000)
                        tid = f"tab-{seq}"
                        pages[tid] = page
                        _focus(page)
                        done.put(("ok", {"tab_id": tid,
                                         "title": page.title()[:120], "url": page.url}))
                    elif fn == "activate":
                        page = pages[arg]
                        _focus(page)
                        done.put(("ok", {"tab_id": arg, "title": page.title()[:120],
                                         "url": page.url}))
                    elif fn == "tabs":
                        out = []
                        for tid, page in list(pages.items()):
                            try:
                                out.append({"tab_id": tid,
                                            "title": page.title()[:120], "url": page.url})
                            except Exception:
                                out.append({"tab_id": tid, "title": "", "url": ""})
                        done.put(("ok", out))
                    elif fn == "read":
                        page = pages[arg]
                        text = page.evaluate(
                            "() => document.body ? document.body.innerText : ''")
                        done.put(("ok", text or ""))
                    elif fn == "close":
                        page = pages.pop(arg, None)
                        if page is not None:
                            page.close()
                        done.put(("ok", None))
                    else:
                        done.put(("err", ToolFailed(f"unknown tabview job {fn!r}")))
                except Exception as exc:  # surface as a typed failure
                    done.put(("err", ToolFailed(f"tabview job failed: {exc}")))

    def _call(self, fn: str, arg: Any = None, timeout: float = 60) -> Any:
        import queue
        import threading
        if self._thread is None:
            self._jobs, self._done = queue.Queue(), queue.Queue()
            self._thread = threading.Thread(
                target=self._worker_loop, args=(self._jobs, self._done), daemon=True)
            self._thread.start()
        self._jobs.put((fn, arg, None))
        kind, payload = self._done.get(timeout=timeout)
        if kind == "err":
            raise payload
        return payload

    def open(self, url: str) -> dict:
        return self._call("open", url, timeout=90)

    def activate(self, tab_id: str) -> dict:
        return self._call("activate", tab_id)

    def tabs(self) -> list[dict]:
        return self._call("tabs")

    def read_text(self, tab_id: str) -> str:
        return self._call("read", tab_id)

    def close(self, tab_id: str) -> None:
        self._call("close", tab_id)

    def shutdown(self) -> None:
        if self._thread is not None:
            self._call("stop")
