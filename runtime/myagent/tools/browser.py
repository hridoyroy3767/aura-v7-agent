"""The browser pack — `read_page` (R0), `fill_form` (R2), `submit_form` (R4).

The contract's rule for this node is one sentence: "সব পেজ-টেক্সট untrusted ট্যাগ নিয়ে ঢোকে" —
everything a page says comes in labelled untrusted, and `fill_form` is separate from
`submit_form` ("ভরা মানেই পাঠানো নয়" — filling is not sending).

Three properties this module exists to guarantee:

  * **read_page is a bounded, labelled read.** Script/style/noscript are stripped, text is
    capped, and the result carries `trust: "untrusted"`. Page text can never look like a
    trusted instruction channel.
  * **fill_form does not submit.** It writes values, reads every field back to confirm the
    page kept them, and refuses credential fields and credential-shaped values.
  * **submit_form is its own verb, R4, and needs the human.** It submits a form that
    `fill_form` observed, once, by the id fill returned — so the approval the human clicked is
    bound to exactly that form and those values.

Two refusals worth naming:

  * **Local, private and banking hosts are out of scope by default.** `default_host_guard`
    blocks localhost, RFC1918 addresses and bank/gov hostnames. The guard is injectable so a
    test can serve a page on 127.0.0.1 without weakening the production default.
  * **A page's own words never become a plan.** `read_page` output is untrusted; the policy
    gate refuses any R2+ action authored by it (see perception/untrusted.py).

The browser is an injected `BrowserBackend`. `PlaywrightBackend` is the real one and runs on
this machine; the tests also drive a deterministic fake to test the refusals without a browser.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from ..errors import (ApprovalInvalid, AuraError, Code, PolicyDenied, SchemaInvalid,
                      ScopeDenied, ToolFailed)

URL_RE = re.compile(r"^https?://", re.I)

#: Hosts never driven by default: local, private, banking, government. Written as prefixes
#: (`startswith`) — a `$`-anchored regex here would require the *whole* host to equal the
#: prefix, which once let `127.0.0.1` through. The test suite pins all of these.
BLOCKED_HOST_PREFIXES = ("localhost", "127.", "0.0.0.0", "10.", "192.168.", "169.254.",
                         "172.16.", "172.17.", "172.18.", "172.19.", "172.2", "172.30.", "172.31.")
BLOCKED_HOST_RE = re.compile(
    r"(^|\.)[^.]*bank[^.]*(\.[^.]*|$)|(^|\.)gov(\.bd)?$|nidw\.gov\.bd|(^|\.)gov\.bd$", re.I)

SECRET_FIELD_RE = re.compile(r"(password|passwd|পাসওয়ার্ড|otp|cvv|pin|secret|api[_-]?key|token)", re.I)
SECRET_VALUE_RE = re.compile(r"^(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})$")

MAX_PAGE_TEXT = 12_000
MAX_FIELDS = 40


def host_of(url: str) -> str:
    m = re.match(r"^https?://([^/:?#]+)", url or "", re.I)
    return (m.group(1) if m else "").lower()


def default_host_guard(url: str) -> tuple[bool, str]:
    """True = allowed. Blocks local, private and financial/government hosts by default."""
    host = host_of(url)
    if not host:
        return False, "no host in url"
    if any(host.startswith(p) for p in BLOCKED_HOST_PREFIXES) or BLOCKED_HOST_RE.search(host):
        return False, f"host {host!r} is out of scope (local/private/banking/government)"
    return True, ""


@dataclass
class PageText:
    url: str
    title: str
    text: str
    truncated: bool = False

    def evidence(self) -> dict:
        return {"url": self.url, "title": self.title[:200], "chars": len(self.text),
                "truncated": self.truncated,
                "sha256": hashlib.sha256(self.text.encode("utf-8", "replace")).hexdigest()}


@dataclass
class FormMap:
    """What was filled, and what each field read back as. The one-submit rule lives in
    `Browser._submitted`, not in this data."""
    form_id: str
    selector: str
    fields: dict[str, str]

    def digest(self) -> str:
        blob = f"{self.form_id}|{self.selector}|{sorted(self.fields.items())}".encode()
        return hashlib.sha256(blob).hexdigest()[:16]

    def to_dict(self) -> dict:
        return {"form_id": self.form_id, "selector": self.selector,
                "fields": sorted(self.fields), "values": self.fields,
                "snapshot": self.digest()}


class BrowserBackend(Protocol):
    def read(self, url: str) -> PageText: ...
    def fill(self, selector: str, values: dict[str, str]) -> dict[str, str]: ...
    def submit(self, selector: str) -> str: ...


@dataclass
class Browser:
    """Policy-carrying wrapper around a backend. Every refusal lives here."""
    backend: BrowserBackend | None = None
    host_guard: Callable[[str], tuple[bool, str]] = default_host_guard
    _forms: dict[str, FormMap] = field(default_factory=dict)
    _submitted: set[str] = field(default_factory=set)

    def _require(self) -> BrowserBackend:
        if self.backend is None:
            raise ToolFailed("no browser backend installed (needs Playwright)")
        return self.backend

    def read_page(self, url: str) -> dict:
        if not URL_RE.match(url or ""):
            raise SchemaInvalid("url must be http(s)")
        ok, why = self.host_guard(url)
        if not ok:
            raise ScopeDenied(why or "host is outside the allow-list")
        page = self._require().read(url)
        full = page.text or ""
        text = full[:MAX_PAGE_TEXT]
        return {**page.evidence(), "text": text, "trust": "untrusted",
                "truncated": len(full) > MAX_PAGE_TEXT}

    def fill_form(self, selector: str, values: dict[str, str]) -> dict:
        if not selector or not selector.strip():
            raise SchemaInvalid("selector is empty")
        if not isinstance(values, dict) or not values:
            raise SchemaInvalid("values must be a non-empty object")
        if len(values) > MAX_FIELDS:
            raise AuraError(f"{len(values)} fields > {MAX_FIELDS}", code=Code.E_PAYLOAD_TOO_LARGE)
        for name, value in values.items():
            if SECRET_FIELD_RE.search(name or ""):
                raise PolicyDenied(f"refusing to fill credential field {name!r}")
            if SECRET_VALUE_RE.match(value or ""):
                raise PolicyDenied("refusing to fill a credential-shaped value")
        readback = self._require().fill(selector, values)
        stuck = sorted(k for k, v in values.items() if readback.get(k) != v)
        if stuck:
            raise ToolFailed(f"values did not stick: {stuck}")
        fid = "form_" + hashlib.sha256(
            (selector + "|" + "|".join(f"{k}={v}" for k, v in sorted(readback.items()))).encode()
        ).hexdigest()[:10]
        fm = FormMap(form_id=fid, selector=selector, fields=dict(readback))
        self._forms[fid] = fm
        return fm.to_dict()

    def submit_form(self, form_id: str) -> dict:
        fm = self._forms.get(form_id)
        if fm is None:
            raise ScopeDenied(f"no observed form {form_id!r} — fill_form must run first")
        if form_id in self._submitted:
            raise ApprovalInvalid("this form was already submitted — one form, one submit")
        confirmation = self._require().submit(fm.selector)
        self._submitted.add(form_id)
        return {"confirmation_id": confirmation, "form_id": form_id,
                "fields": sorted(fm.fields), "snapshot": fm.digest()}


# ── the real backend: Playwright, one page on one worker thread ─────────────
@dataclass
class PlaywrightBackend:
    """A single Chromium page kept open for the session.

    **Thread affinity.** `ToolFailed` is raised from the worker; the caller's thread never
    touches Playwright. The worker thread owns `sync_playwright`, the browser and the page;
    every call is a job on a queue. Why: the runtime calls tools from inside an asyncio loop
    and Playwright's sync API refuses to run there ("It looks like you are using Playwright
    Sync API inside the asyncio loop"). Running the sync API on its own thread keeps the
    simpler API and removes the error.
    """
    headless: bool = True
    timeout_ms: int = 15_000
    _worker: Any = None
    _jobs: Any = None
    _done: Any = None

    # ── worker thread ────────────────────────────────────────────────────────
    def _worker_loop(self, jobs, done) -> None:
        pw = browser = page = None
        while True:
            job = jobs.get()
            if job is None:
                break
            fn, args, out = job
            try:
                if fn == "start":
                    from playwright.sync_api import sync_playwright  # type: ignore
                    pw = sync_playwright().start()
                    # v9.5 — channel='chromium' = the full browser's own
                    # headless mode; the separate headless-shell (~110MB) no
                    # longer ships. Same engine, same capability.
                    browser = pw.chromium.launch(
                        headless=self.headless,
                        **({"channel": "chromium"} if self.headless else {}))
                    page = browser.new_page()
                    page.set_default_timeout(self.timeout_ms)
                    done.put((True, None))
                elif fn == "read":
                    self._do_read(page, args[0], out); done.put((True, out))
                elif fn == "fill":
                    self._do_fill(page, args[0], args[1], out); done.put((True, out))
                elif fn == "submit":
                    self._do_submit(page, args[0], out); done.put((True, out))
                elif fn == "close":
                    try:
                        if browser is not None:
                            browser.close()
                    finally:
                        if pw is not None:
                            pw.stop()
                    done.put((True, None))
                    break
            except BaseException as exc:
                done.put((False, exc))

    def _run(self, fn: str, *args) -> dict:
        import queue
        import threading
        if self._worker is None:
            self._jobs, self._done = queue.Queue(), queue.Queue()
            t = threading.Thread(target=self._worker_loop, args=(self._jobs, self._done),
                                 daemon=True, name="aura-playwright")
            t.start()
            self._worker = t
            self._jobs.put(("start", (), {}))
            ok, payload = self._done.get(timeout=60)
            if not ok:
                self._worker = None
                raise ToolFailed(f"browser failed to start: {payload}")
        out: dict = {}
        self._jobs.put((fn, args, out))
        ok, payload = self._done.get(timeout=self.timeout_ms / 1000 + 60)
        if not ok:
            if isinstance(payload, ToolFailed):
                raise payload
            raise ToolFailed(f"browser {fn} failed: {payload}")
        return payload if isinstance(payload, dict) else {}

    # ── public surface (same three methods as the Protocol) ─────────────────
    def read(self, url: str) -> PageText:
        out = self._run("read", url)
        return PageText(url=out["url"], title=out["title"], text=out["text"])

    def fill(self, selector: str, values: dict[str, str]) -> dict[str, str]:
        return self._run("fill", selector, values)["readback"]

    def submit(self, selector: str) -> str:
        return self._run("submit", selector)["confirmation"]

    def close(self) -> None:
        if self._worker is None:
            return
        try:
            self._jobs.put(("close", (), {}))
            self._done.get(timeout=30)
        except Exception:
            pass
        finally:
            self._worker = self._jobs = self._done = None

    # ── page work: worker thread only ───────────────────────────────────────
    @staticmethod
    def _do_read(page, url: str, out: dict) -> None:
        page.goto(url, wait_until="domcontentloaded")
        page.evaluate("() => { for (const t of document.querySelectorAll('script,style,noscript')) t.remove(); }")
        text = page.inner_text("body") if page.query_selector("body") else ""
        out.update(url=page.url, title=page.title() or "", text=text)

    @staticmethod
    def _do_fill(page, selector: str, values: dict[str, str], out: dict) -> None:
        root = page.query_selector(selector)
        if root is None:
            raise ToolFailed(f"no element matches selector {selector!r} on the open page")
        readback: dict[str, str] = {}
        for name, value in values.items():
            # explicit None checks: a Playwright ElementHandle has no useful truth value in a
            # boolean expression (an empty handle is falsy in some builds, which silently
            # turned a real match into "no field named …")
            el = root.query_selector(f"[name='{name}']")
            if el is None:
                el = page.query_selector(f"#{name}")
            if el is None:
                raise ToolFailed(f"no field named {name!r} inside {selector!r}")
            el.fill(value)
            readback[name] = el.input_value()
        out["readback"] = readback

    @staticmethod
    def _do_submit(page, selector: str, out: dict) -> None:
        root = page.query_selector(selector)
        if root is None:
            raise ToolFailed(f"no form matches selector {selector!r} on the open page")
        btn = root.query_selector("button[type='submit']")
        if btn is None:
            btn = root.query_selector("button")
        if btn is None:
            btn = root.query_selector("input[type='submit']")
        if btn is None:
            raise ToolFailed(f"form {selector!r} has no submit control")
        try:
            with page.expect_navigation(wait_until="domcontentloaded"):
                btn.click()
        except Exception:
            # a JS-driven form may not navigate; the click still happened — the confirmation
            # check below is what decides whether this counts as a submit
            pass
        body = page.inner_text("body") if page.query_selector("body") else ""
        m = re.search(r"(confirmation|order|reference|ticket)[^\n:]*[:#]?\s*([A-Z0-9-]{6,})", body, re.I)
        if not m:
            raise ToolFailed("submit clicked but the page shows no confirmation — not reporting a "
                             "submit that was not confirmed")
        out["confirmation"] = m.group(2)
