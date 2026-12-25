"""The user-side grounding server (scripts/grounding_server.py) speaks
AURA's Tier-4 protocol exactly: POST {"image_b64", "prompt"} -> {"x","y"}.

These tests pin the pure helpers and the HTTP layer with a fake locate
function. The real model weights cannot run in this sandbox (no GPU /
model-host access) and are never simulated — the protocol around them is
what is proven here; the model glue is exercised on the user's machine.
"""
import importlib.util
import json
import pathlib
import threading
import urllib.error
import urllib.request

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "grounding_server", ROOT / "scripts" / "grounding_server.py")
gs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gs)


# ── pure helpers ────────────────────────────────────────────────────────────
def test_norm_point_unit_thousandths_and_refusals():
    assert gs.norm_point(0.5, 0.25) == {"x": 0.5, "y": 0.25}
    assert gs.norm_point(500, 250) == {"x": 0.5, "y": 0.25}
    assert gs.norm_point("500", "0.25") == {"x": 0.5, "y": 0.25}
    for bad in ((5000, 0.5), (-1, 0.5), (None, 0.5), (True, 0.5), ("soon", 0.5)):
        assert gs.norm_point(*bad) is None, bad


def test_bbox_center_norm_pixels_clamped_and_degenerate():
    assert gs.bbox_center_norm([100, 50, 300, 150], 1000, 500) == {"x": 0.2, "y": 0.2}
    assert gs.bbox_center_norm([900, 400, 1200, 600], 1000, 500) == {"x": 1.0, "y": 1.0}
    assert gs.bbox_center_norm([10, 10, 10, 20], 1000, 500) is None   # empty box
    assert gs.bbox_center_norm([0, 0, 5, 5], 0, 500) is None          # no width
    assert gs.bbox_center_norm(["a", 0, 1, 1], 100, 100) is None


def test_parse_point_json_tolerates_fences_and_prose_but_nothing_else():
    assert gs.parse_point_json('{"x": 500, "y": 250}') == {"x": 0.5, "y": 0.25}
    assert gs.parse_point_json('```json\n{"x": 0.25, "y": 0.75}\n```') == {"x": 0.25, "y": 0.75}
    assert gs.parse_point_json('The centre is {"x": 123, "y": 456} roughly.') == \
        {"x": 0.123, "y": 0.456}
    assert gs.parse_point_json("I cannot see it") is None
    assert gs.parse_point_json('{"x": 5000, "y": 1}') is None
    assert gs.parse_point_json(None) is None


# ── HTTP layer ──────────────────────────────────────────────────────────────
class _Server:
    def __init__(self, locate):
        self.server = gs.build_server(locate, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def post(self, body: bytes):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/ground", data=body,
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode())


@pytest.fixture()
def png_b64():
    import base64

    from myagent.tools.screen import png_bytes

    return base64.b64encode(png_bytes(b"\x01\x02\x03" * 4, 2, 2)).decode("ascii")


def test_http_round_trip_matches_aura_protocol(png_b64):
    seen = []

    def locate(image, target):
        seen.append((image.size, target))
        return {"x": 0.5, "y": 0.25}

    srv = _Server(locate)
    try:
        code, body = srv.post(json.dumps(
            {"image_b64": png_b64, "prompt": "the Save button"}).encode())
    finally:
        srv.stop()
    assert code == 200 and body == {"x": 0.5, "y": 0.25}
    assert seen == [((2, 2), "the Save button")]   # frame decoded, target passed


def test_http_not_found_and_bad_requests_are_honest(png_b64):
    srv = _Server(lambda image, target: None)
    try:
        code, body = srv.post(json.dumps(
            {"image_b64": png_b64, "prompt": "missing thing"}).encode())
        assert code == 200 and body == {"x": None, "y": None}   # AURA falls through

        code, body = srv.post(b"not json at all")
        assert code == 400 and "error" in body

        code, body = srv.post(json.dumps({"image_b64": png_b64}).encode())
        assert code == 400                                       # prompt required

        code, body = srv.post(json.dumps(
            {"image_b64": "!!!not-base64!!!", "prompt": "x"}).encode())
        assert code == 400                                       # undecodable image
    finally:
        srv.stop()


def test_http_model_error_is_a_named_500_not_a_fake_point(png_b64):
    def boom(image, target):
        raise RuntimeError("cuda out of memory")

    srv = _Server(boom)
    try:
        code, body = srv.post(json.dumps(
            {"image_b64": png_b64, "prompt": "x"}).encode())
    finally:
        srv.stop()
    assert code == 500 and "RuntimeError" in body["error"]


def test_script_has_no_third_party_import_at_module_level():
    # The SBOM scans scripts/*.py for `import x` lines; this standalone tool
    # must stay out of the app build it is not part of (lazy importlib only).
    import re

    text = (ROOT / "scripts" / "grounding_server.py").read_text(encoding="utf-8")
    imported = set(re.findall(r"^\s*(?:from|import)\s+([A-Za-z_]\w*)", text, re.M))
    stdlib = {"__future__", "argparse", "base64", "io", "json", "re", "sys",
              "http", "importlib", "PIL"}
    assert imported <= stdlib, imported - stdlib
