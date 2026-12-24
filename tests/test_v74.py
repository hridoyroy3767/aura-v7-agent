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
from myagent.tools.tabview import MAX_TEXT_CHARS, TabView        # noqa: E402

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

class FakeTabBackend:
    def __init__(self):
        self.opened = []
        self._tabs = []

    def open(self, url):
        t = {"tab_id": f"tab-{len(self._tabs)+1}", "title": f"Page {len(self._tabs)+1}", "url": url}
        self._tabs.append(t)
        self.opened.append(url)
        return dict(t)

    def tabs(self):
        return [dict(t) for t in self._tabs]

    def read_text(self, tab_id):
        return "  শিরোনাম\n  এটি ট্যাবের ভেতরের লেখা। " + "x" * (MAX_TEXT_CHARS + 50)

    def close(self, tab_id):
        self._tabs = [t for t in self._tabs if t["tab_id"] != tab_id]


def test_tabview_reads_the_current_tab_and_matches_by_title():
    tv = TabView(backend=FakeTabBackend())
    t1 = tv.open("https://example.com/a")
    tv.open("https://example.com/b")
    by_current = tv.read_text("current")
    assert by_current["tab_id"] == "tab-2"
    by_title = tv.read_text("page 1")
    assert by_title["tab_id"] == t1["tab_id"]
    assert by_title["text"].startswith("শিরোনাম")
    assert by_title["truncated"] is True and by_title["chars"] == MAX_TEXT_CHARS
    assert tv.list()[0]["url"] == "https://example.com/a"


def test_tabview_fails_loudly_without_a_browser_or_a_tab():
    try:
        TabView(backend=None).read_text("current")
    except ToolFailed as exc:
        assert "read_page" in str(exc) or "URL" in str(exc)
    else:
        raise AssertionError("no backend must fail with a hint, never invent text")
    try:
        TabView(backend=FakeTabBackend()).read_text("current")
    except ToolFailed as exc:
        assert "No AURA tab is open" in str(exc)
    else:
        raise AssertionError("no open tabs must fail, never invent text")


def test_read_page_routes_tab_refs_to_the_tabview_and_urls_to_the_fetcher():
    class FakeBrowser:
        def read_page(self, url):
            return {"url": url, "text": "fetched"}

    class FakeTabView(TabView):
        pass

    tv = TabView(backend=FakeTabBackend())
    tv.open("https://example.com/x")
    ex = Executor(browser=FakeBrowser(), tabview=tv)          # type: ignore[arg-type]
    from myagent.tools.executor import TOOLS
    assert TOOLS["read_page"](ex, {"url": "https://example.com/y"})["text"] == "fetched"
    got = TOOLS["read_page"](ex, {"url": "current"})
    assert got["tab_id"] == "tab-1" and "ট্যাবের" in got["text"]


# ── AI screen description (R2) ──────────────────────────────────────────────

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


def test_explain_screenshot_without_a_provider_says_so():
    home = WORK / "exp-home2"
    import os
    old = os.environ.get("AURA_HOME")
    os.environ["AURA_HOME"] = str(home)
    try:
        ex = Executor(screen=ScreenCapture(backend=FakeFrames(), home=home))
        from myagent.tools.executor import TOOLS
        try:
            TOOLS["explain_screenshot"](ex, {})
        except ToolFailed as exc:
            assert "প্রোভাইডার" in str(exc) or "provider" in str(exc).lower()
        else:
            raise AssertionError("no provider must fail honestly")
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
    screen_r2 = {"explain_screenshot", "screen_click", "screen_type"}   # v13.11 (click_ui_element is R1 since v13.12)
    names = [t["name"] for t in rust_side]
    assert len(names) == 27 and len(set(names)) == 27   # v13.12: + analyze/find/click/verify
    for name in names:
        assert name in risk, f"{name} missing from the contract"
        assert risk[name] in ("R0", "R1") or (risk[name] == "R2" and name in screen_r2), \
            f"{name} is {risk[name]} — voice may only reach R0/R1 or the approval-mediated screen verbs"
    for tool in rust_side:
        assert tool["parameters"]["type"] == "object"
