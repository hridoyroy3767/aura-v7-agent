"""CDP browser layer (Phase A) — drive a Chromium browser over the DevTools
Protocol instead of pixels: real rendered `read_page`, working `fill_form` /
`submit_form`, accurate tab lists.

Why this exists: the HTTP-fetch backend (v13.14) reads server-rendered text
only — no JavaScript, no cookies — and form fill/submit are honestly dead
("needs a browser window"). CDP gives the rendered DOM: `document.body.
innerText` after the page's own scripts ran, real field values set with
input/change events, real form submission. Research (2026-12-29) put DOM/
a11y-tree control at ~96% task success vs ~73% for screenshot clicking.

Chrome 136+ reality (Google's own blog, 2025-03): `--remote-debugging-port`
and `--remote-debugging-pipe` are IGNORED on the default user-data dir —
debugging requires a non-default `--user-data-dir`. So Phase A is
**attach-only**: we probe `http://127.0.0.1:<port>/json/version` (loopback
only, always) and use CDP when a debugging Chromium answers; otherwise
every verb behaves EXACTLY as before (HTTP fetch for reads, UIA for tabs,
the honest v13.14 refusal for forms). Nothing auto-launches and nothing
restarts the user's Chrome — launch-with-consent is the next step.

Transport: a minimal RFC6455 WebSocket client on stdlib sockets (no new
dependency — Playwright was deliberately removed in v13.14 and stays out;
the frozen exe ships only what's in requirements.lock). The codec is pure
and unit-tested; the client is exercised against an in-process fake CDP
server in the test suite.

Trust boundary (unchanged from browser.py): every page text comes back
tagged untrusted by the Browser wrapper, the host guard runs before the
backend, and credential-shaped fills are refused by the wrapper. CDP
itself is loopback-only: we refuse non-loopback ws URLs outright.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

from ..errors import ToolFailed
from .browser import PageText

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
CDP_DEFAULT_PORT = 9222
_PROBE_COOLDOWN_S = 20.0        # failed probes retry at most this often
_HTTP_TIMEOUT_S = 1.0
_NAVIGATE_WAIT_S = 15.0
_EVALUATE_TIMEOUT_S = 15.0
_MAX_TEXT_CHARS = 65536         # innerText slice bound over the wire

log_name = "aura.browser.cdp"


class CdpError(Exception):
    """CDP transport/protocol failure, worded for the caller."""


def _log():
    import logging
    return logging.getLogger(log_name)


# ── endpoint discovery ───────────────────────────────────────────────────────

def cdp_port() -> int:
    """The loopback CDP port: AURA_CDP_PORT when sane, else 9222."""
    raw = os.environ.get("AURA_CDP_PORT") or ""
    try:
        port = int(raw)
    except ValueError:
        return CDP_DEFAULT_PORT
    return port if 1024 <= port <= 65535 else CDP_DEFAULT_PORT


def default_cdp_profile_dir() -> str:
    """AURA's managed, NON-DEFAULT Chrome profile dir (Chrome 136+ requires
    a non-default --user-data-dir for debugging). Phase B launches here."""
    return os.path.join(os.path.expanduser("~"), ".aura", "cdp-profile")


def cdp_launch_args(profile_dir: str | None = None, port: int | None = None) -> list[str]:
    """Flags for a CDP-enabled Chromium launch. Loopback bind is explicit —
    never 0.0.0.0 (a debugging port reachable from the network hands the
    browser to anyone who can reach it)."""
    return [f"--remote-debugging-port={port or cdp_port()}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={profile_dir or default_cdp_profile_dir()}"]


def launch_cdp_chrome(chrome_exe: str, profile_dir: str | None = None,
                      port: int | None = None, url: str | None = None, *,
                      popen=None, probe=None, sleep=None,
                      attempts: int = 24, interval_s: float = 0.5) -> dict:
    """Phase B (v13.26.31): launch the user's OWN Chrome with loopback-only
    debugging on a SEPARATE AURA profile — never a bundled browser, never
    the user's default profile (Chrome 136+ silently ignores the debugging
    switches there, and their windows/logins stay untouched either way).

    Already answering on the port → nothing launched (`already_attached`).
    Otherwise argv-only Popen (no shell), then poll the loopback probe a
    bounded number of times; a Chrome that never answers is a loud
    ToolFailed, never a guessed success. `popen`/`probe`/`sleep` are
    injectable for tests.
    """
    import subprocess

    if popen is None:
        popen = subprocess.Popen
    if probe is None:
        probe = probe_cdp
    if sleep is None:
        sleep = time.sleep
    resolved_port = port or cdp_port()
    resolved_profile = profile_dir or default_cdp_profile_dir()
    if url is not None:
        url = url.strip()
        if not url.lower().startswith(("http://", "https://")) or len(url) < 10:
            raise ToolFailed(f"not an http(s) page to open: {url[:80]!r}")
    try:
        version = probe(resolved_port)
    except Exception:  # noqa: BLE001 — probe must never break the launch path
        version = None
    if isinstance(version, dict) and version.get("webSocketDebuggerUrl"):
        return {"launched": False, "already_attached": True,
                "port": resolved_port, "profile_dir": resolved_profile,
                "browser": str(version.get("Browser") or "")}
    os.makedirs(resolved_profile, exist_ok=True)
    argv = [chrome_exe] + cdp_launch_args(resolved_profile, resolved_port)
    if url:
        argv.append(url)
    creationflags = 0
    if os.name == "nt":
        creationflags = (getattr(subprocess, "DETACHED_PROCESS", 0)
                         | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    try:
        proc = popen(argv, shell=False, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=creationflags,
                     close_fds=True)
    except OSError as exc:
        raise ToolFailed(f"could not start Chrome ({chrome_exe}): {exc}") from exc
    pid = getattr(proc, "pid", None)
    for _ in range(max(1, attempts)):
        sleep(interval_s)
        try:
            version = probe(resolved_port)
        except Exception:  # noqa: BLE001
            version = None
        if isinstance(version, dict) and version.get("webSocketDebuggerUrl"):
            return {"launched": True, "already_attached": False, "pid": pid,
                    "port": resolved_port, "profile_dir": resolved_profile,
                    "browser": str(version.get("Browser") or "")}
    raise ToolFailed(
        f"Chrome started (pid {pid}) but its loopback debugging port "
        f"{resolved_port} did not answer within {attempts * interval_s:g}s — "
        "it may have exited, or another Chrome is using the AURA profile. "
        "Your own Chrome window was not touched; try again or close the "
        "debugging Chrome first.")


def _http_get_json(url: str, timeout: float = _HTTP_TIMEOUT_S):
    """GET + JSON-parse, or None on ANY failure (discovery must be quiet)."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "AURA-CDP-probe"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — loopback discovery
            return json.loads(resp.read(1_000_000).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001 — discovery failure is a normal outcome
        return None


def probe_cdp(port: int | None = None, timeout: float = _HTTP_TIMEOUT_S,
              http_get=_http_get_json) -> dict | None:
    """{'webSocketDebuggerUrl': …} when a loopback CDP endpoint answers."""
    data = http_get(f"http://127.0.0.1:{port or cdp_port()}/json/version", timeout)
    if isinstance(data, dict) and isinstance(data.get("webSocketDebuggerUrl"), str):
        return data
    return None


def list_page_targets(port: int | None = None, timeout: float = _HTTP_TIMEOUT_S,
                      http_get=_http_get_json) -> list[dict]:
    """CDP page targets via /json/list ([] when nothing answers)."""
    data = http_get(f"http://127.0.0.1:{port or cdp_port()}/json/list", timeout)
    if not isinstance(data, list):
        return []
    return [t for t in data if isinstance(t, dict) and t.get("type") == "page"
            and isinstance(t.get("id"), str) and isinstance(t.get("title"), str)
            and isinstance(t.get("url"), str)]


# ── WebSocket codec (pure, tested) ───────────────────────────────────────────

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def ws_accept_key(key: str) -> str:
    digest = hashlib.sha1((key + _WS_GUID).encode()).digest()
    return base64.b64encode(digest).decode()


def encode_frame(payload: bytes, opcode: int = 0x1, mask_key: bytes | None = None) -> bytes:
    """One FIN client frame (client→server frames must be masked)."""
    if mask_key is None:
        mask_key = os.urandom(4)
    head = bytearray([0x80 | opcode])
    n = len(payload)
    if n < 126:
        head.append(0x80 | n)
    elif n <= 0xFFFF:
        head.append(0x80 | 126)
        head += struct.pack(">H", n)
    else:
        head.append(0x80 | 127)
        head += struct.pack(">Q", n)
    masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return bytes(head) + mask_key + masked


class FrameParser:
    """Incremental frame splitter: feed() → [(fin, opcode, payload)]."""

    def __init__(self):
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[tuple[bool, int, bytes]]:
        self._buf += data
        out: list[tuple[bool, int, bytes]] = []
        while True:
            frame = self._try_parse()
            if frame is None:
                return out
            out.append(frame)

    def _try_parse(self):
        buf = self._buf
        if len(buf) < 2:
            return None
        fin = bool(buf[0] & 0x80)
        opcode = buf[0] & 0x0F
        masked = bool(buf[1] & 0x80)
        ln = buf[1] & 0x7F
        pos = 2
        if ln == 126:
            if len(buf) < pos + 2:
                return None
            ln = struct.unpack(">H", bytes(buf[pos:pos + 2]))[0]
            pos += 2
        elif ln == 127:
            if len(buf) < pos + 8:
                return None
            ln = struct.unpack(">Q", bytes(buf[pos:pos + 8]))[0]
            pos += 8
        mask_key = b""
        if masked:
            if len(buf) < pos + 4:
                return None
            mask_key = bytes(buf[pos:pos + 4])
            pos += 4
        if len(buf) < pos + ln:
            return None
        payload = bytes(buf[pos:pos + ln])
        del self._buf[:pos + ln]
        if masked:
            payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
        return fin, opcode, payload


# ── WebSocket client (sockets, loopback only) ────────────────────────────────

class WsClient:
    def __init__(self, sock: socket.socket):
        self._sock = sock
        self._parser = FrameParser()
        self._pending: list[tuple[bool, int, bytes]] = []

    @classmethod
    def connect(cls, url: str, timeout: float = 5.0) -> "WsClient":
        parsed = urlparse(url)
        if parsed.scheme not in ("ws", "wss") or parsed.hostname not in LOOPBACK_HOSTS:
            raise CdpError(f"refusing non-loopback CDP websocket: {url[:60]}")
        if parsed.scheme == "wss":   # CDP loopback is plain ws; never dial TLS here
            raise CdpError("CDP endpoint must be ws:// on loopback")
        host = parsed.hostname
        port = parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        key = base64.b64encode(os.urandom(16)).decode()
        sock = socket.create_connection((host, port), timeout=timeout)
        try:
            request = (
                f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
            sock.sendall(request.encode())
            raw = b""
            while b"\r\n\r\n" not in raw:
                chunk = sock.recv(4096)
                if not chunk:
                    raise CdpError("Chrome closed the CDP handshake")
                raw += chunk
                if len(raw) > 65536:
                    raise CdpError("CDP handshake response too large")
            head, _, rest = raw.partition(b"\r\n\r\n")
            status = head.split(b"\r\n", 1)[0].decode("utf-8", "replace")
            if " 101" not in status:
                raise CdpError(f"Chrome refused the CDP websocket ({status.strip()[:60]})")
            headers = {}
            for line in head.decode("utf-8", "replace").split("\r\n")[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            if headers.get("sec-websocket-accept") != ws_accept_key(key):
                raise CdpError("CDP websocket handshake key mismatch")
        except Exception:
            sock.close()
            raise
        client = cls(sock)
        if rest:
            client._pending += client._parser.feed(rest)
        return client

    def send_text(self, text: str) -> None:
        self._sock.sendall(encode_frame(text.encode("utf-8"), opcode=0x1))

    def _next_frame(self, deadline: float):
        while not self._pending:
            left = deadline - time.monotonic()
            if left <= 0:
                raise CdpError("timed out waiting for Chrome over CDP")
            self._sock.settimeout(left)
            try:
                chunk = self._sock.recv(65536)
            except socket.timeout:
                raise CdpError("timed out waiting for Chrome over CDP") from None
            except OSError as exc:
                raise CdpError(f"CDP socket failed: {exc}") from exc
            if not chunk:
                raise CdpError("Chrome closed the CDP connection")
            self._pending += self._parser.feed(chunk)
        return self._pending.pop(0)

    def recv_text(self, timeout: float = 15.0) -> str:
        deadline = time.monotonic() + timeout
        parts: list[bytes] = []
        while True:
            fin, opcode, payload = self._next_frame(deadline)
            if opcode == 0x9:      # ping → pong, same payload
                self._sock.sendall(encode_frame(payload, opcode=0xA))
                continue
            if opcode == 0xA:      # pong
                continue
            if opcode == 0x8:
                raise CdpError("Chrome closed the CDP connection")
            parts.append(payload)  # text (0x1) or continuation (0x0)
            if fin:
                return b"".join(parts).decode("utf-8", "replace")

    def close(self) -> None:
        try:
            self._sock.sendall(encode_frame(b"", opcode=0x8))
        except Exception:  # noqa: BLE001 — close is best-effort
            pass
        try:
            self._sock.close()
        except Exception:  # noqa: BLE001
            pass


# ── CDP session over one websocket ───────────────────────────────────────────

class CdpSession:
    def __init__(self, ws: WsClient):
        self._ws = ws
        self._next_id = 0

    def call(self, method: str, params: dict | None = None, timeout: float = 15.0) -> dict:
        self._next_id += 1
        mid = self._next_id
        self._ws.send_text(json.dumps({"id": mid, "method": method,
                                       "params": params or {}}))
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise CdpError(f"CDP {method} timed out")
            try:
                text = self._ws.recv_text(timeout=left)
            except CdpError as exc:
                raise CdpError(f"CDP {method} failed: {exc}") from exc
            try:
                msg = json.loads(text)
            except (ValueError, TypeError):
                continue                    # stray frame; keep waiting for ours
            if not isinstance(msg, dict) or msg.get("id") != mid:
                continue                    # an event, not our reply
            if "error" in msg:
                err = msg["error"] or {}
                raise CdpError(f"CDP {method} error: {err.get('message', 'unknown')}")
            result = msg.get("result")
            return result if isinstance(result, dict) else {}

    def evaluate(self, expression: str, timeout: float = _EVALUATE_TIMEOUT_S):
        result = self.call("Runtime.evaluate",
                           {"expression": expression, "returnByValue": True},
                           timeout=timeout)
        details = result.get("exceptionDetails")
        if details:
            exc = ((details.get("exception") or {}).get("description")
                   or details.get("text") or "page script failed")
            raise CdpError(f"page script failed: {str(exc).splitlines()[0][:200]}")
        inner = result.get("result") or {}
        return inner.get("value")

    def close(self) -> None:
        self._ws.close()


# ── the backend ──────────────────────────────────────────────────────────────

_READ_EXPR = ("(() => { const b = document.body; return {"
              " title: document.title || '',"
              f" text: b ? b.innerText.slice(0, {_MAX_TEXT_CHARS}) : ''"
              " }; })()")

_FILL_BODY = """(() => {
  const form = document.querySelector(%(sel)s);
  if (!form) throw new Error('no form matches the selector on this page');
  const vals = %(vals)s;
  const out = {};
  const setVal = (el, v) => {
    const proto = el instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value');
    if (setter && setter.set) setter.set.call(el, v); else el.value = v;
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
  };
  for (const [k, v] of Object.entries(vals)) {
    const esc = (window.CSS && CSS.escape) ? CSS.escape(k) : k;
    const el = form.querySelector('[name="' + esc + '"]')
      || form.querySelector('#' + esc)
      || document.getElementById(k);
    if (el) { setVal(el, String(v)); out[k] = el.value; }
  }
  return out;
})()"""

_SUBMIT_EXPR = ("(() => { const form = document.querySelector(%(sel)s);"
                " if (!form) throw new Error('no form matches the selector on this page');"
                " const action = form.action || location.href;"
                " if (form.requestSubmit) form.requestSubmit(); else form.submit();"
                " return action; })()")

_HAS_FORM_EXPR = "!!document.querySelector(%(sel)s)"


def _fill_expr(selector: str, values: dict[str, str]) -> str:
    return _FILL_BODY % {"sel": json.dumps(selector), "vals": json.dumps(values)}


@dataclass
class CdpBackend:
    """BrowserBackend over CDP, with an HTTP fallback for reads.

    Attach is probe-only and lazy: the first operation probes the loopback
    endpoint; success is cached, failure cools down (_PROBE_COOLDOWN_S) so
    search-excerpt enrichment never probe-storms. Unattached, read() is the
    fallback's read and fill/submit raise the fallback's honest refusal —
    behaviour identical to HttpFetchBackend alone."""

    fallback: object | None = None           # HttpFetchBackend in production
    port: int | None = None
    _http_get: object = _http_get_json
    _now: object = time.time
    _probe_failed_at: float = 0.0
    _version: dict | None = None
    _cooldown_hit: bool = False   # v13.26.36: last _probe answered from cooldown

    # -- attach ---------------------------------------------------------------
    def _probe(self) -> dict | None:
        if self._version is not None:
            return self._version
        now = float(self._now())
        self._cooldown_hit = False
        if self._probe_failed_at and now - self._probe_failed_at < _PROBE_COOLDOWN_S:
            self._cooldown_hit = True
            return None
        try:
            version = probe_cdp(port=self.port, http_get=self._http_get)
        except Exception:  # noqa: BLE001 — a broken probe is a failed probe:
            version = None       # cooldown below still applies (no probe-storm)
        if version is None:
            self._probe_failed_at = now
            return None
        self._version = version
        _log().info("cdp attached: %s", version.get("Browser", "Chromium"))
        return version

    def attached(self) -> bool:
        return self._probe() is not None

    def reset_probe(self) -> None:
        """Forget failure/success cache — called after a Phase B launch so
        the very next read probes the just-started endpoint instead of
        serving the rest of the failure cooldown (20 s)."""
        self._version = None
        self._probe_failed_at = 0.0

    def _targets(self) -> list[dict]:
        return list_page_targets(port=self.port, http_get=self._http_get)

    def list_tabs(self) -> list[dict] | None:
        """[{id, title, url}] for page targets, or None when unattached."""
        if self._probe() is None:
            return None
        return [{"id": t["id"], "title": t["title"], "url": t["url"]}
                for t in self._targets()]

    # -- sessions ---------------------------------------------------------------
    def _browser_session(self) -> CdpSession:
        version = self._probe()
        if version is None:
            raise CdpError("no CDP endpoint answered on loopback")
        return CdpSession(WsClient.connect(version["webSocketDebuggerUrl"]))

    def _target_session(self, target: dict) -> CdpSession:
        ws_url = target.get("webSocketDebuggerUrl") or \
            f"ws://127.0.0.1:{self.port or cdp_port()}/devtools/page/{target['id']}"
        return CdpSession(WsClient.connect(ws_url))

    def _new_page_session(self, url: str) -> tuple[CdpSession, str]:
        """Background target → navigate → wait for load. Returns (session,
        target_id); the CALLER closes the target when done."""
        browser = self._browser_session()
        target_id = ""
        try:
            try:
                created = browser.call("Target.createTarget",
                                       {"url": "about:blank", "background": True})
            except CdpError:
                created = browser.call("Target.createTarget", {"url": "about:blank"})
            target_id = str(created.get("targetId") or "")
            if not target_id:
                raise CdpError("Chrome did not return a target id")
            target = None
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline and target is None:
                for t in self._targets():
                    if t["id"] == target_id:
                        target = t
                        break
                if target is None:
                    time.sleep(0.1)
            if target is None:
                raise CdpError("the new tab never appeared in Chrome's target list")
        finally:
            browser.close()
        session = self._target_session(target)
        try:
            session.call("Page.enable", timeout=5.0)
            nav = session.call("Page.navigate", {"url": url}, timeout=10.0)
            if nav.get("errorText"):
                raise CdpError(f"navigation failed: {nav['errorText']}")
            deadline = time.monotonic() + _NAVIGATE_WAIT_S
            while time.monotonic() < deadline:
                state = session.evaluate("document.readyState", timeout=5.0)
                if state == "complete":
                    break
                time.sleep(0.25)
        except Exception:
            session.close()
            self._close_target(target_id)
            raise
        return session, target_id

    def _close_target(self, target_id: str) -> None:
        try:
            browser = self._browser_session()
            try:
                browser.call("Target.closeTarget", {"targetId": target_id}, timeout=5.0)
            finally:
                browser.close()
        except Exception:  # noqa: BLE001 — cleanup is best-effort
            pass

    def _find_form_session(self, selector: str) -> tuple[CdpSession, str] | None:
        """The first open page target that actually contains the form."""
        probe = _HAS_FORM_EXPR % {"sel": json.dumps(selector)}
        for target in self._targets()[:12]:
            session = None
            try:
                session = self._target_session(target)
                if session.evaluate(probe, timeout=5.0) is True:
                    return session, str(target["id"])
            except Exception:  # noqa: BLE001 — a dead target just isn't this page
                pass
            if session is not None:
                session.close()
        return None

    # -- BrowserBackend protocol --------------------------------------------------
    def read(self, url: str) -> PageText:
        try:
            return self._read_cdp(url)
        except Exception as exc:  # noqa: BLE001 — CDP is an upgrade, never a gate
            # v13.26.36: a cooldown-cached "not attached" is the normal
            # state on a machine whose Chrome has no debugging port —
            # WARNING per excerpt fetch buried real failures in the
            # field log. Only a freshly-probed failure warns.
            if self._cooldown_hit:
                _log().debug("cdp not attached (probe cooldown) %s — HTTP fallback", url[:80])
            else:
                _log().warning("cdp read failed for %s (%s) — HTTP fallback", url[:80], exc)
            if self.fallback is None:
                raise ToolFailed(f"could not read {url}: {exc}") from exc
            return self.fallback.read(url)  # type: ignore[attr-defined]

    def _read_cdp(self, url: str) -> PageText:
        if self._probe() is None:
            raise CdpError("no CDP endpoint answered on loopback")
        session, target_id = self._new_page_session(url)
        try:
            data = session.evaluate(_READ_EXPR)
        finally:
            session.close()
            self._close_target(target_id)
        if not isinstance(data, dict):
            raise CdpError("page read returned no data")
        title = str(data.get("title") or "")
        text = str(data.get("text") or "")
        if not text.strip():
            raise CdpError("the rendered page has no readable text yet")
        return PageText(url=url, title=title, text=text)

    def fill(self, selector: str, values: dict[str, str]) -> dict[str, str]:
        if self._probe() is None:
            if self.fallback is not None:
                return self.fallback.fill(selector, values)  # type: ignore[attr-defined]
            raise ToolFailed(
                "form filling needs a browser window — no CDP-capable Chrome is "
                "attached (launch Chrome with remote debugging, or fill the form "
                "in your Chrome)")
        found = self._find_form_session(selector)
        if found is None:
            raise ToolFailed(
                f"no open Chrome page contains a form matching {selector!r} — "
                "open the page first, then fill it")
        session, _tid = found
        try:
            data = session.evaluate(_fill_expr(selector, values))
        finally:
            session.close()
        if not isinstance(data, dict):
            raise ToolFailed("the page did not report back the filled values")
        return {str(k): str(v) for k, v in data.items()}

    def submit(self, selector: str) -> str:
        if self._probe() is None:
            if self.fallback is not None:
                return self.fallback.submit(selector)  # type: ignore[attr-defined]
            raise ToolFailed(
                "form submitting needs a browser window — no CDP-capable Chrome is "
                "attached (launch Chrome with remote debugging, or submit the form "
                "in your Chrome)")
        found = self._find_form_session(selector)
        if found is None:
            raise ToolFailed(
                f"no open Chrome page contains a form matching {selector!r} — "
                "open the page first, then submit it")
        session, _tid = found
        try:
            action = session.evaluate(_SUBMIT_EXPR % {"sel": json.dumps(selector)})
        finally:
            session.close()
        return str(action or selector)

