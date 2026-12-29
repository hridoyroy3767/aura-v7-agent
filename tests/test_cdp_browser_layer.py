"""CDP browser layer, Phase A (attach-only) — the transport and backend.

Chrome 136+ ignores --remote-debugging-port on the DEFAULT profile dir
(Google's security hardening), so this layer PROBES a loopback endpoint
and attaches when one answers; otherwise every verb keeps its exact
pre-CDP behaviour (HTTP read fallback, honest form refusal). No browser
is auto-launched and the user's Chrome is never restarted.

Coverage: the RFC6455 codec (incl. the RFC's own accept vector), frame
parsing across chunk boundaries, an in-process fake CDP server driven
end-to-end over real sockets (createTarget/navigate/evaluate/close,
fill-form probe + evaluate), HTTP fallback + probe cooldown with
injected fakes, and the loopback-only guard.
"""
from __future__ import annotations

import base64
import hashlib
import json
import socket
import threading

import pytest

from myagent.errors import ToolFailed
from myagent.tools import browser_cdp as C

# ── 1. WebSocket codec (pure) ────────────────────────────────────────────────

def test_rfc6455_accept_vector():
    # the worked example from RFC 6455 §1.3
    assert C.ws_accept_key("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="


@pytest.mark.parametrize("size", [0, 3, 125, 126, 200, 70000])
def test_frame_roundtrip_all_length_tiers(size):
    payload = bytes((i * 7) % 256 for i in range(size))
    wire = C.encode_frame(payload, opcode=0x1, mask_key=b"\x01\x02\x03\x04")
    frames = C.FrameParser().feed(wire)
    assert frames == [(True, 0x1, payload)]


def test_frame_parser_handles_arbitrary_chunking():
    wire = C.encode_frame(b"hello cdp world", opcode=0x1, mask_key=b"\x05\x06\x07\x08")
    parser = C.FrameParser()
    out = []
    for i in range(len(wire)):
        out += parser.feed(wire[i:i + 1])
    assert out == [(True, 0x1, b"hello cdp world")]


def test_frame_parser_two_frames_one_feed():
    a = C.encode_frame(b"one", mask_key=b"\x00" * 4)
    b = C.encode_frame(b"two", mask_key=b"\x00" * 4)
    assert C.FrameParser().feed(a + b) == [(True, 1, b"one"), (True, 1, b"two")]


def test_unmasked_server_frame_parses():
    payload = b"server says hi"
    wire = bytes([0x81, len(payload)]) + payload          # FIN+text, no mask bit
    assert C.FrameParser().feed(wire) == [(True, 1, payload)]


# ── 2. launch args + port (pure) ─────────────────────────────────────────────

def test_cdp_launch_args_are_loopback_and_non_default(monkeypatch):
    monkeypatch.delenv("AURA_CDP_PORT", raising=False)
    args = C.cdp_launch_args("/tmp/some/profile")
    assert "--remote-debugging-port=9222" in args
    assert "--remote-debugging-address=127.0.0.1" in args
    assert "--user-data-dir=/tmp/some/profile" in args
    assert not any(a.startswith("--remote-debugging-address=0") for a in args)


def test_cdp_port_env_override_and_validation(monkeypatch):
    monkeypatch.setenv("AURA_CDP_PORT", "9333")
    assert C.cdp_port() == 9333
    monkeypatch.setenv("AURA_CDP_PORT", "99999")
    assert C.cdp_port() == C.CDP_DEFAULT_PORT
    monkeypatch.setenv("AURA_CDP_PORT", "garbage")
    assert C.cdp_port() == C.CDP_DEFAULT_PORT


def test_loopback_guard_refuses_before_any_socket():
    with pytest.raises(C.CdpError, match="non-loopback"):
        C.WsClient.connect("ws://192.0.2.1:9222/devtools/browser/x", timeout=0.5)
    with pytest.raises(C.CdpError):
        C.WsClient.connect("http://127.0.0.1:9222/devtools/browser/x", timeout=0.5)


# ── 3. discovery parsing ─────────────────────────────────────────────────────

def test_probe_requires_a_websocket_url():
    assert C.probe_cdp(http_get=lambda url, timeout=1.0: {"Browser": "x"}) is None
    ok = {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/1"}
    assert C.probe_cdp(http_get=lambda url, timeout=1.0: ok) == ok
    assert C.probe_cdp(http_get=lambda url, timeout=1.0: None) is None


def test_list_targets_filters_to_well_formed_pages():
    raw = [
        {"id": "1", "type": "page", "title": "A", "url": "https://a.example"},
        {"id": "2", "type": "service_worker", "title": "", "url": ""},
        {"id": "3", "type": "page", "title": "B"},                 # no url → dropped
        "junk",
        {"id": "4", "type": "background_page", "title": "C", "url": "chrome://x"},
    ]
    out = C.list_page_targets(http_get=lambda url, timeout=1.0: raw)
    assert [t["id"] for t in out] == ["1"]


# ── 4. fallback behaviour with injected fakes (no Chrome anywhere) ───────────

class _FakeHttp:
    def __init__(self, title="HTTP Title", text="http text"):
        self.reads: list[str] = []
        self._page = C.PageText(url="", title=title, text=text)

    def read(self, url):
        self.reads.append(url)
        return C.PageText(url=url, title=self._page.title, text=self._page.text)

    def fill(self, selector, values):
        raise ToolFailed("form filling needs a browser window — HTTP SENTINEL")

    def submit(self, selector):
        raise ToolFailed("form submitting needs a browser window — HTTP SENTINEL")


def _dead_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_unattached_read_falls_back_to_http():
    fb = _FakeHttp()
    backend = C.CdpBackend(fallback=fb, port=_dead_port())
    page = backend.read("https://example.com/x")
    assert page.title == "HTTP Title" and page.text == "http text"
    assert fb.reads == ["https://example.com/x"]


def test_unattached_fill_submit_keep_the_honest_refusal():
    backend = C.CdpBackend(fallback=_FakeHttp(), port=_dead_port())
    with pytest.raises(ToolFailed, match="HTTP SENTINEL"):
        backend.fill("#f", {"name": "x"})
    with pytest.raises(ToolFailed, match="HTTP SENTINEL"):
        backend.submit("#f")
    assert backend.list_tabs() is None


def test_probe_failure_cools_down():
    calls = {"n": 0}
    clock = {"t": 1000.0}

    def fake_get(url, timeout=1.0):
        calls["n"] += 1
        return None

    backend = C.CdpBackend(fallback=_FakeHttp(), _http_get=fake_get,
                           _now=lambda: clock["t"])
    backend.read("https://example.com/a")
    backend.read("https://example.com/b")
    assert calls["n"] == 1                       # second read: still cooling down
    clock["t"] += C._PROBE_COOLDOWN_S + 1
    backend.read("https://example.com/c")
    assert calls["n"] == 2                       # window passed → re-probe


def test_off_loopback_endpoint_never_attaches():
    fb = _FakeHttp()
    evil = {"webSocketDebuggerUrl": "ws://192.0.2.1:9222/devtools/browser/x"}
    backend = C.CdpBackend(fallback=fb, _http_get=lambda url, timeout=1.0: evil)
    page = backend.read("https://example.com/x")
    assert page.title == "HTTP Title"            # fell back, never dialled out


# ── 5. end-to-end against a fake CDP server (real sockets) ───────────────────

def _server_frame(payload: bytes) -> bytes:
    n = len(payload)
    if n < 126:
        head = bytes([0x81, n])
    elif n <= 0xFFFF:
        head = bytes([0x81, 126]) + n.to_bytes(2, "big")
    else:
        head = bytes([0x81, 127]) + n.to_bytes(8, "big")
    return head + payload


class _FakeCdpServer:
    """One listener serving HTTP discovery + WS CDP, thread per connection."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        self.created: list[dict] = []
        self.closed: list[str] = []
        self.navigated: list[str] = []
        self.forms_filled: list[str] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self.sock.close()

    def _accept_loop(self):
        self.sock.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except (socket.timeout, OSError):
                continue
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _targets_json(self):
        base = f"ws://127.0.0.1:{self.port}"
        targets = [{
            "id": "P1", "type": "page", "title": "Form page",
            "url": "https://example.com/form",
            "webSocketDebuggerUrl": f"{base}/devtools/page/P1",
        }]
        if self.created:
            targets.append({
                "id": "T1", "type": "page", "title": "about:blank",
                "url": "about:blank",
                "webSocketDebuggerUrl": f"{base}/devtools/page/T1",
            })
        return targets

    def _handle(self, conn: socket.socket):
        try:
            conn.settimeout(10.0)
            raw = b""
            while b"\r\n\r\n" not in raw:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                raw += chunk
            head, _, rest = raw.partition(b"\r\n\r\n")
            lines = head.decode("utf-8", "replace").split("\r\n")
            path = lines[0].split(" ")[1]
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            if path == "/json/version":
                body = json.dumps({
                    "Browser": "Chrome/Fake",
                    "webSocketDebuggerUrl":
                        f"ws://127.0.0.1:{self.port}/devtools/browser/fake-1",
                }).encode()
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                             b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
                return
            if path == "/json/list":
                body = json.dumps(self._targets_json()).encode()
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                             b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
                return
            # websocket upgrade
            key = headers.get("sec-websocket-key", "")
            accept = base64.b64encode(
                hashlib.sha1((key + C._WS_GUID).encode()).digest()).decode()
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                          "Connection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
            self._ws_loop(conn, rest, path)
        except (OSError, ValueError):
            return
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _ws_loop(self, conn, rest: bytes, path: str):
        parser = C.FrameParser()
        pending = parser.feed(rest)
        buf = b""
        is_browser = "/devtools/browser/" in path
        while True:
            while not pending:
                chunk = conn.recv(65536)
                if not chunk:
                    return
                pending += parser.feed(chunk)
            fin, opcode, payload = pending.pop(0)
            if opcode == 0x8:
                return
            if opcode == 0x9:
                conn.sendall(_server_frame(payload))
                continue
            if opcode not in (0x1, 0x0):
                continue
            try:
                msg = json.loads(payload.decode("utf-8", "replace"))
            except ValueError:
                continue
            reply = self._dispatch(msg, path, is_browser)
            if reply is not None:
                conn.sendall(_server_frame(json.dumps(reply).encode()))

    def _dispatch(self, msg, path, is_browser):
        method = msg.get("method", "")
        params = msg.get("params") or {}
        mid = msg.get("id")
        if is_browser and method == "Target.createTarget":
            self.created.append(params)
            return {"id": mid, "result": {"targetId": "T1"}}
        if is_browser and method == "Target.closeTarget":
            self.closed.append(str(params.get("targetId")))
            return {"id": mid, "result": {}}
        if method == "Page.enable":
            return {"id": mid, "result": {}}
        if method == "Page.navigate":
            self.navigated.append(str(params.get("url")))
            return {"id": mid, "result": {"frameId": "F1"}}
        if method == "Runtime.evaluate":
            expr = str(params.get("expression") or "")
            return {"id": mid, "result": {"result": {"value": self._eval(expr, path)}}}
        return {"id": mid, "result": {}}

    def _eval(self, expr, path):
        if "document.readyState" in expr:
            return "complete"
        if "innerText" in expr:
            return {"title": "Rendered Title",
                    "text": "Hello from the rendered page (JS ran)."}
        if expr.startswith("!!document.querySelector"):
            return path.endswith("/P1")          # only P1 actually has the form
        if "dispatchEvent" in expr:
            self.forms_filled.append(expr)
            return {"name": "Rahim", "city": "Khulna"}
        if "requestSubmit" in expr:
            return "https://example.com/form/done"
        return None


def test_cdp_read_end_to_end():
    with _FakeCdpServer() as server:
        backend = C.CdpBackend(fallback=_FakeHttp(), port=server.port)
        page = backend.read("https://example.com/article")
    assert page.title == "Rendered Title"
    assert "rendered page" in page.text
    assert server.created and server.created[0].get("background") is True
    assert server.navigated == ["https://example.com/article"]
    assert server.closed == ["T1"]               # background tab cleaned up


def test_cdp_fill_end_to_end_targets_the_form_page():
    with _FakeCdpServer() as server:
        backend = C.CdpBackend(fallback=_FakeHttp(), port=server.port)
        got = backend.fill("#signup", {"name": "Rahim", "city": "Khulna"})
    assert got == {"name": "Rahim", "city": "Khulna"}
    assert len(server.forms_filled) == 1


def test_cdp_submit_end_to_end():
    with _FakeCdpServer() as server:
        backend = C.CdpBackend(fallback=_FakeHttp(), port=server.port)
        confirm = backend.submit("#signup")
    assert confirm == "https://example.com/form/done"


def test_cdp_list_tabs_when_attached():
    with _FakeCdpServer() as server:
        backend = C.CdpBackend(fallback=_FakeHttp(), port=server.port)
        tabs = backend.list_tabs()
    assert tabs and tabs[0]["id"] == "P1" and tabs[0]["title"] == "Form page"
