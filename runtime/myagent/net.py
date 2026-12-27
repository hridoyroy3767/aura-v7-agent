"""One https door for the whole runtime: the frozen build must trust the same
certificates the machine trusts — and say WHAT failed when it cannot.

Field bug (2026-12-23, user machine): every YouTube/web action answered
"network connection error" while the voice engine (WebView2/Rust, system
trust store) worked fine. The frozen PyInstaller runtime has a history of not
finding the OS certificate store (classic CERTIFICATE_VERIFY_FAILED); the
build already collects certifi (`--collect-all certifi`) but nothing USED it.

This module is the single place that fixes that:
* `ssl_context()` — certifi's CA bundle first, OS default as the fallback;
* `https_open()` — urlopen through that context, proxy-aware (urllib reads
  the Windows proxy settings via getproxies on its own);
* `classify_network_error()` — SSL / DNS / proxy / timeout / refused, named
  in plain words so tools can report the TRUE cause instead of a vague
  "network error" that the LLM has to improvise around.
"""
from __future__ import annotations

import gzip
import json
import socket
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlparse

# v13.26.7 field fix (2026-12-27 session): the old UA ended in
# (the old bot-named suffix) — it announced "bot" to every search engine, so
# DuckDuckGo served anomaly pages and Bing served challenge pages, and
# live search came back empty on the user's PC while the browser (real
# Chrome UA) worked fine. One real browser UA — the same string
# tools/browser.py read_page sends — plus language headers now ride on
# every fetch this runtime makes.
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
       "AppleWebKit/537.36 (KHTML, like Gecko) "
       "Chrome/131.0.0.0 Safari/537.36")
_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
_ACCEPT_LANGUAGE = "en-US,en;q=0.9,bn;q=0.8"
MAX_RESPONSE = 5 * 1024 * 1024


def ssl_context() -> ssl.SSLContext:
    """Certifi's bundle when it exists, else the OS default context."""
    try:
        import certifi  # bundled into the frozen runtime (--collect-all certifi)
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001 — certifi missing must never break the call
        return ssl.create_default_context()


def https_open(url: str, timeout: float) -> bytes:
    """GET one https URL through the certifi trust store. Raises OSError-ish."""
    req = urllib.request.Request(url, headers={
        "User-Agent": _UA, "Accept": _ACCEPT, "Accept-Language": _ACCEPT_LANGUAGE})
    context = ssl_context()
    with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:  # noqa: S310 — our own https URLs
        if getattr(resp, "status", 200) >= 400:
            raise urllib.error.HTTPError(url, resp.status, f"HTTP {resp.status}", resp.headers, None)
        try:
            encoding = (resp.headers.get("Content-Encoding", "") or "").lower()
        except Exception:  # noqa: BLE001 — a header oddity must not fail the fetch
            encoding = ""
        raw = resp.read()
    # v13.26.7: some endpoints gzip anyway; a gzipped page parses to zero
    # rows and looks exactly like "search is broken". Decompress here, once.
    if "gzip" in encoding:
        try:
            return gzip.decompress(raw)
        except OSError:
            return raw
    return raw


def https_post_json(url: str, headers: dict[str, str], payload: dict, timeout: float) -> dict:
    """POST one JSON document through the certifi trust store and parse the reply."""
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body,
        headers={"content-type": "application/json", "User-Agent": _UA, **headers},
        method="POST",
    )
    context = ssl_context()
    with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:  # noqa: S310 — our own https URLs
        raw = resp.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise OSError("response exceeded the size limit")
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise OSError(f"malformed JSON response: {exc}") from exc


def classify_network_error(exc: BaseException) -> str:
    """One plain-word sentence naming the real failure. Never empty."""
    if isinstance(exc, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(exc):
        return ("SSL certificate check failed (the frozen runtime could not verify the "
                "site's certificate) — this is an AURA certificate-store problem, not the website")
    if isinstance(exc, ssl.SSLError):
        return f"SSL/TLS handshake failed ({exc.__class__.__name__}: {exc})"
    reason = getattr(exc, "reason", None)
    text = f"{exc} {reason}"
    low = text.lower()
    if isinstance(exc, socket.gaierror) or "getaddrinfo" in low or "name or service not known" in low \
            or "11001" in low or "getaddrinfo failed" in low:
        return "DNS lookup failed (the site name could not be resolved — internet or DNS problem on this PC)"
    if isinstance(exc, (socket.timeout, TimeoutError)) or "timed out" in low or "timeout" in low:
        return "the request timed out (slow or blocked connection)"
    if "proxy" in low:
        return "proxy problem (this PC's proxy settings could not be used)"
    if isinstance(exc, ConnectionRefusedError) or "refused" in low:
        return "connection refused (the site or a firewall rejected the connection)"
    if isinstance(exc, urllib.error.HTTPError):
        return f"the site answered with an HTTP error ({exc.code})"
    return f"network request failed ({exc.__class__.__name__}: {exc})"


def probe(url: str, timeout: float = 8.0) -> tuple[bool, str]:
    """One tiny https probe: (ok, plain-words detail). Used by system_doctor."""
    try:
        https_open(url, timeout)
        return True, "reachable"
    except Exception as exc:  # noqa: BLE001 — the detail IS the product
        return False, classify_network_error(exc)


def host_of(url: str) -> str:
    try:
        return urlparse(url).hostname or url
    except Exception:  # noqa: BLE001
        return url


def urlopen_ctx(req, timeout: float):
    """urlopen through the certifi trust store. Same HTTPError semantics as
    urllib.request.urlopen — callers keep their status-code handling."""
    return urllib.request.urlopen(req, timeout=timeout, context=ssl_context())
