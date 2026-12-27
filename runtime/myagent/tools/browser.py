"""The browser pack — `read_page` (R0), `fill_form` (R2), `submit_form` (R4).

The contract's rule for this node is one sentence: "all page text enters tagged untrusted" —
everything a page says comes in labelled untrusted, and `fill_form` is separate from
`submit_form` (filling is not sending).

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

The page source is an injected `BrowserBackend`. v13.14: the real one is `HttpFetchBackend`
— a plain bounded HTTP fetch + tag-strip. AURA ships NO browser of its own anymore (the
Playwright/Chromium managed browser was removed on the user's directive); links open in
the user's default Chrome, and read_page reads the page over HTTP. Form fill/submit die
honestly in that backend (they needed a browser window). Tests also drive fakes.
"""
from __future__ import annotations

import hashlib
import re
from html.parser import HTMLParser
from dataclasses import dataclass, field
from typing import Callable, Protocol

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
            raise ToolFailed("no page-fetch backend installed")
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


# ── the real backend (v13.14): a plain HTTP fetch — NO browser of AURA's own ──
class _TextExtractor(HTMLParser):
    """Visible-text extraction: script/style/noscript never contribute."""

    _SKIP = ("script", "style", "noscript")
    _BREAK = ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.chunks: list[str] = []
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self._BREAK:
            self.chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title_parts.append(data)
        elif data.strip():
            self.chunks.append(data)


def _html_to_text(html: str) -> tuple[str, str]:
    ex = _TextExtractor()
    try:
        ex.feed(html)
    except Exception:  # noqa: BLE001 — a broken page still yields what parsed
        pass
    text = re.sub(r"[ \t]+", " ", "\n".join(ex.chunks))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return "".join(ex.title_parts).strip(), text


@dataclass
class HttpFetchBackend:
    """read_page's backend after the managed browser's removal: one bounded
    HTTPS GET + tag-strip. Honest limits: no JavaScript rendering (JS-heavy
    pages yield their server-rendered text only), no cookies or session."""

    timeout_s: float = 15.0
    max_bytes: int = 2_000_000

    def read(self, url: str) -> PageText:
        import urllib.request
        # v13.26.5: a toy UA ("AURA-reader") gets bot-walled by many sites;
        # a full Chrome UA + language headers reads like a normal browser
        # visit (still no cookies/JS — server-rendered text only).
        req = urllib.request.Request(url, headers={
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/131.0.0.0 Safari/537.36"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,bn;q=0.8"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                raw = resp.read(self.max_bytes + 1)
                charset = resp.headers.get_content_charset() or "utf-8"
        except Exception as exc:  # noqa: BLE001 — named, classified, never silent
            from ..net import classify_network_error
            raise ToolFailed(f"could not fetch {url}: {classify_network_error(exc)}") from exc
        data = raw[:self.max_bytes]
        if data[:2] == b"\x1f\x8b":  # gzip body some servers send anyway
            try:
                import gzip as _gzip
                data = _gzip.decompress(data)
            except Exception:  # noqa: BLE001 — keep raw bytes; decode replaces
                pass
        title, text = _html_to_text(data.decode(charset, errors="replace"))
        return PageText(url=url, title=title, text=text)

    def fill(self, selector: str, values: dict[str, str]) -> dict[str, str]:
        raise ToolFailed(
            "form filling needs a browser window — AURA ships no browser of "
            "its own anymore (removed v13.14); fill the form in your Chrome")

    def submit(self, selector: str) -> str:
        raise ToolFailed(
            "form submitting needs a browser window — AURA ships no browser "
            "of its own anymore (removed v13.14); submit the form in your Chrome")
