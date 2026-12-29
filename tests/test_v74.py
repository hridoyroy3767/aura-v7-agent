"""v7.4 — the three promised upgrades: real video files, tab text, AI screen description.

Contract facts pinned here:
- record_screen writes a real mp4 when imageio-ffmpeg is present (bounds now 2..120),
  and honestly degrades to a capped GIF when it is not.
- read_page accepts a tab reference ("current", tab id, title fragment) and reads it
  from Aura's own browser; a URL keeps the old fetch path.
- explain_screenshot (R2, CONFIRM) sends a .png from AURA_HOME only, and labels the
  answer as AI-generated. No provider → loud failure, never a made-up description.
"""
from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "runtime"))

from myagent.errors import AuraError, Code, ToolFailed          # noqa: E402
from myagent.providers.router import Router                      # noqa: E402
from myagent.tools.executor import Executor                      # noqa: E402
from myagent.tools.screen import ScreenCapture                   # noqa: E402

WORK = ROOT / "work-v74"


class FakeFrames:
    def __init__(self, w=32, h=18, color=(10, 60, 120)):
        self.w, self.h, self.color = w, h, color

    def grab(self):
        r, g, b = self.color
        return bytes([r, g, b] * (self.w * self.h)), self.w, self.h


# ── real video files ────────────────────────────────────────────────────────

def test_record_screen_writes_a_real_mp4_video_file():
    pytest.importorskip("imageio_ffmpeg")
    home = WORK / "mp4-home"
    out = ScreenCapture(backend=FakeFrames(), home=home).record_screen(2)
    path = pathlib.Path(out["path"])
    assert path.parent == home / "recordings" and path.suffix == ".mp4"
    assert out["mime"] == "video/mp4" and out["fps"] == 8 and out["frames"] >= 4
    head = path.read_bytes()[:64]
    assert b"ftyp" in head              # the ISO base media container signature
    assert path.stat().st_size > 500


def test_record_screen_bounds_now_allow_two_minutes():
    cap = ScreenCapture(backend=FakeFrames(), home=WORK / "bound2")
    for bad in (1, 121, "90"):
        try:
            cap.record_screen(bad)
        except AuraError as exc:
            assert exc.code is Code.E_SCHEMA_INVALID
        else:
            raise AssertionError(f"seconds {bad!r} must be refused")


def test_record_screen_gif_fallback_is_labelled(monkeypatch):
    from myagent.tools import screen as screen_mod
    monkeypatch.setattr(screen_mod, "_HAS_FFMPEG", False)
    out = ScreenCapture(backend=FakeFrames(), home=WORK / "gif2").record_screen(12)
    assert out["mime"] == "image/gif"
    assert out["seconds"] == 10          # honest cap without an encoder
    assert "imageio-ffmpeg" in out["note"]


# ── tab text (Aura's own browser) ───────────────────────────────────────────

def test_read_page_fetches_urls_and_refuses_tab_refs_loudly():
    # v13.14: AURA's own browser is removed — read_page takes a URL, period.
    # Tab references ("current") fail loudly instead of reading a phantom tab.
    class FakeBrowser:
        def read_page(self, url):
            return {"url": url, "text": "fetched"}

    ex = Executor(browser=FakeBrowser())          # type: ignore[arg-type]
    from myagent.tools.executor import TOOLS
    assert TOOLS["read_page"](ex, {"url": "https://example.com/y"})["text"] == "fetched"
    try:
        TOOLS["read_page"](ex, {"url": "current"})
    except ToolFailed as exc:
        assert "http(s) URL" in str(exc)
    else:
        raise AssertionError("a tab ref must fail loudly, never invent text")


# ── AI screen description (R1 since v13.14 — no approval card) ─────────────

class FakeRouter:
    def __init__(self, text="পর্দায় একটি ইউটিউব পাতা খোলা আছে।"):
        self.text = text
        self.seen: list[bytes] = []

    def describe_image(self, png: bytes, prompt: str) -> str:
        self.seen.append(png)
        return self.text


def test_explain_screenshot_describes_a_fresh_capture_and_labels_it():
    home = WORK / "exp-home"
    import os
    old = os.environ.get("AURA_HOME")
    os.environ["AURA_HOME"] = str(home)
    try:
        fake = FakeRouter()
        ex = Executor(screen=ScreenCapture(backend=FakeFrames(), home=home),
                      router=FakeRouter())                     # type: ignore[arg-type]
        ex.router = fake
        from myagent.tools.executor import TOOLS
        out = TOOLS["explain_screenshot"](ex, {})
    finally:
        if old is None:
            os.environ.pop("AURA_HOME", None)
        else:
            os.environ["AURA_HOME"] = old
    assert "ইউটিউব" in out["description"]
    assert out["path"].startswith(str(home)) and out["path"].endswith(".png")
    assert "AI-generated" in out["label"]
    assert fake.seen and fake.seen[0].startswith(b"\x89PNG")


def test_explain_screenshot_refuses_files_outside_aura_home_and_bad_shapes():
    import os
    home = WORK / "exp-home"
    old = os.environ.get("AURA_HOME")
    os.environ["AURA_HOME"] = str(home)
    try:
        ex = Executor(router=FakeRouter())                      # type: ignore[arg-type]
        from myagent.tools.executor import TOOLS
        outside = WORK / "evil.png"
        outside.parent.mkdir(parents=True, exist_ok=True)
        outside.write_bytes(b"\x89PNG\r\n\x1a\n")
        for bad in (str(outside), str(outside.with_suffix(".txt"))):
            try:
                TOOLS["explain_screenshot"](ex, {"path": bad})
            except AuraError as exc:
                assert exc.code is Code.E_SCHEMA_INVALID
            else:
                raise AssertionError(f"path {bad!r} must be refused")
        try:
            TOOLS["explain_screenshot"](ex, {"path": str(home / "missing.png")})
        except ToolFailed:
            pass
        else:
            raise AssertionError("a missing file must fail, never describe nothing")
    finally:
        if old is None:
            os.environ.pop("AURA_HOME", None)
        else:
            os.environ["AURA_HOME"] = old


def test_explain_screenshot_without_a_provider_falls_back_to_ocr():
    # v13.26.8 contract update: no cloud provider must no longer blind the
    # agent — local OCR answers, clearly labelled. Hard failure is reserved
    # for "vision dead AND OCR read nothing" (pinned in
    # test_v13_5_vision_screen_read and test_v13_26_8_window_vision).
    home = WORK / "exp-home2"
    import os
    old = os.environ.get("AURA_HOME")
    os.environ["AURA_HOME"] = str(home)
    try:
        class _StubOcr:
            def read(self, png):
                return "screen words from ocr"
        ex = Executor(screen=ScreenCapture(backend=FakeFrames(), home=home),
                      ocr=_StubOcr())
        from myagent.tools.executor import TOOLS
        out = TOOLS["explain_screenshot"](ex, {})
        assert "screen words from ocr" in out["description"]
        assert out["label"].startswith("OCR reading")
    finally:
        if old is None:
            os.environ.pop("AURA_HOME", None)
        else:
            os.environ["AURA_HOME"] = old


def test_router_describe_image_tries_each_provider_and_sanitises_errors():
    class Boom:
        name = "boom"

        def configured(self):
            return True

        def describe_image(self, png, prompt):
            raise RuntimeError("secret token xyz")

    class Good:
        name = "good"

        def configured(self):
            return True

        def describe_image(self, png, prompt):
            return "ঠিক আছে"

    out = Router([Boom(), Good()]).describe_image(b"png", "p")
    assert out == "ঠিক আছে"
    try:
        Router([Boom()]).describe_image(b"png", "p")
    except Exception as exc:
        assert "secret" not in str(exc) and "boom" in str(exc)
    else:
        raise AssertionError("all-providers-failed must raise a sanitised error")


# ── v7.5: the packaged voice allow-list is generated, checked-in, and pinned ──

def test_voice_tools_are_generated_r0r1_and_identical_everywhere():
    """contracts/voice_tools.json (Rust include_str) and the TS copy must match,
    and every declared name must be a contract R0/R1 verb — or one of the three
    v13.11 R2 screen verbs, which ride the audio path only as approval-mediated
    REQUESTS (they park on the Allow/Deny card; see runtime._park_voice_approval).
    Any other CONFIRM/DENY verb on the audio path would bypass the cards."""
    import json
    root = pathlib.Path(__file__).resolve().parent.parent
    rust_side = json.loads((root / "contracts" / "voice_tools.json").read_text(encoding="utf-8"))
    ts_side = json.loads((root / "apps" / "desktop" / "src" / "lib" / "voice-tools.json").read_text(encoding="utf-8"))
    assert rust_side == ts_side
    schema = json.loads((root / "contracts" / "tools.schema.json").read_text(encoding="utf-8"))

    def find(d):
        if isinstance(d, dict):
            for k, v in d.items():
                if isinstance(v, dict) and "riskClass" in v:
                    yield k, v["riskClass"]
                yield from find(v)
        elif isinstance(d, list):
            for v in d:
                yield from find(v)
    risk = dict(find(schema))
    sys.path.insert(0, str(ROOT.parent / "agent"))
    from gen_contracts import VOICE_RISK_OK as screen_r2  # v13.16: renamed (was VOICE_R2_OK)
    names = [t["name"] for t in rust_side]
    assert len(names) == 86 and len(set(names)) == 86   # v13.16: every ALLOW verb (was 42); v13.20: +2; v13.26.26: +2 (double_click, new_browser_tab)
    for name in names:
        assert name in risk, f"{name} missing from the contract"
        assert risk[name] in ("R0", "R1") or name in screen_r2, \
            f"{name} is {risk[name]} — voice reaches R0/R1 + VOICE_RISK_OK only, never R5"
        assert risk[name] != "R5"
    for tool in rust_side:
        assert tool["parameters"]["type"] == "object"
