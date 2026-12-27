"""Skill marketplace client (v13.26.1) — index fetch + digest-verified download.

A "marketplace" here is deliberately boring: an HTTPS URL serving one JSON
index ``{"skills": [{id, name, version, description, url, sha256}, ...]}``
where each ``url`` points at a skill package ZIP whose SHA-256 the index
pins. Downloading only ever feeds the existing hardened import pipeline
(zip-slip/size/symlink guards, manifest validation) and the result lands
DISABLED like every import. There is no account, no auto-update, and no
code execution — the marketplace can suggest packages, never install-run
anything behind the user's back.

The ``opener`` parameter is the test seam: production uses urllib with an
explicit timeout; tests inject a fake returning canned bytes.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import urllib.request

from ..errors import AuraError, Code
from .models import MAX_PACKAGE_BYTES

MAX_INDEX_BYTES = 1024 * 1024
_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _err(message: str) -> AuraError:
    return AuraError(message, code=Code.E_SCHEMA_INVALID)


def _https_url(url: str, what: str) -> str:
    url = str(url or "").strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise _err(f"{what} must be an https URL (got: {url[:80]!r})")
    return url


def _read_capped(opener, url: str, cap: int, what: str) -> bytes:
    try:
        resp = opener(url, timeout=20)
        try:
            data = resp.read(cap + 1)
        finally:
            close = getattr(resp, "close", None)
            if callable(close):
                close()
    except AuraError:
        raise
    except Exception as exc:  # noqa: BLE001 — surface network failure honestly
        raise _err(f"marketplace {what} fetch failed: {exc}") from exc
    if len(data) > cap:
        raise _err(f"marketplace {what} exceeds the size limit ({cap} bytes)")
    return data


def default_opener(url: str, timeout: float = 20):
    req = urllib.request.Request(url, headers={"User-Agent": "AURA-SkillMarketplace/1.0"})
    return urllib.request.urlopen(req, timeout=timeout)


def validate_entry(raw: object, index: int) -> dict:
    if not isinstance(raw, dict):
        raise _err(f"marketplace entry #{index} is not an object")
    sid = str(raw.get("id") or "")
    if not _ID_RE.match(sid) or len(sid) > 128:
        raise _err(f"marketplace entry #{index} has an invalid id: {sid!r}")
    sha = str(raw.get("sha256") or "").lower()
    if not _SHA256_RE.match(sha):
        raise _err(f"marketplace entry {sid!r} has no valid sha256 pin")
    return {
        "id": sid,
        "name": str(raw.get("name") or sid)[:120],
        "version": str(raw.get("version") or "")[:32],
        "description": str(raw.get("description") or "")[:500],
        "url": _https_url(str(raw.get("url") or ""), f"package for {sid}"),
        "sha256": sha,
    }


def fetch_index(url: str, opener=default_opener) -> list[dict]:
    """GET + validate the marketplace index. Nothing is installed."""
    url = _https_url(url, "marketplace index")
    data = _read_capped(opener, url, MAX_INDEX_BYTES, "index")
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _err(f"marketplace index is not valid JSON: {exc}") from exc
    entries = doc.get("skills") if isinstance(doc, dict) else None
    if not isinstance(entries, list):
        raise _err("marketplace index must be an object with a 'skills' list")
    if len(entries) > 500:
        raise _err("marketplace index lists too many skills (max 500)")
    return [validate_entry(e, i) for i, e in enumerate(entries)]


def download_package(url: str, sha256: str, opener=default_opener) -> bytes:
    """GET a package ZIP and verify its SHA-256 pin before anything sees it."""
    url = _https_url(url, "marketplace package")
    sha = str(sha256 or "").lower()
    if not _SHA256_RE.match(sha):
        raise _err("marketplace install requires a sha256 pin")
    data = _read_capped(opener, url, MAX_PACKAGE_BYTES, "package")
    digest = hashlib.sha256(data).hexdigest()
    if digest != sha:
        raise _err(f"marketplace package digest mismatch (pinned {sha[:12]}…, "
                   f"downloaded {digest[:12]}…) — refusing to install")
    return data
