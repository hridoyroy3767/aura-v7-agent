"""v13.1 — the research round: grid-overlay fallback, click-by-text via UIA, and
screenshot-space == click-space on multi-monitor desks.

The user asked AURA to study four sources deeply (the JARVIS assistant repo, the
Self-Operating Computer framework, current vision-based-screen-control practice,
and the Web Speech API) and keep what makes AURA better. These tests pin the
runtime half of what was kept:

1. the locate ladder answers cheapest-first — accessibility text, then vision in
   thousandths, then the labelled A1-H6 grid overlay — and every rung is honest;
2. a target whose own text is on screen is found WITHOUT any AI call and without
   any pixel leaving the machine;
3. a click computed in frame space lands at the right screen-absolute pixel even
   when the captured virtual screen starts at a negative origin.
"""
import pytest

from myagent.errors import ToolFailed
from myagent.tools.vision_control import (
    GRID_COLS, GRID_ROWS, UiaTextFinder, VisionControl,
    cell_center, draw_grid, parse_cell_reply, parse_locate_reply,
)
from myagent.tools.windows_uia import pick_text_match

W, H = 160, 120


def solid(width=W, height=H, rgb=(30, 30, 30)):
    return bytes(rgb) * (width * height)


class Frames:
    """Fake frame source; `origin` mirrors MssBackend's virtual-screen origin."""

    def __init__(self, width=W, height=H, rgb=(30, 30, 30), origin=None):
        self.width, self.height, self.rgb = width, height, rgb
        if origin is not None:
            self.origin = origin
        self.grabs = 0

    def grab(self):
        self.grabs += 1
        return solid(self.width, self.height, self.rgb), self.width, self.height


class Pointer:
    def __init__(self):
        self.clicks, self.typed = [], []

    def click_abs(self, x, y):
        self.clicks.append((x, y))
        return {"x": x, "y": y, "source": "fake"}

    def type_text(self, text):
        self.typed.append(text)
        return {"chars": len(text), "source": "fake"}


def vision_replies(*replies):
    """A fake vision model that answers each call with the next canned reply."""
    calls = []

    def vision(png, prompt):
        calls.append((png, prompt))
        return replies[len(calls) - 1]

    return vision, calls


# ── 1. the grid overlay itself ───────────────────────────────────────────────
def test_grid_overlay_draws_lines_and_labels_deterministically():
    base = solid()
    over = draw_grid(base, W, H)
    assert len(over) == len(base)
    assert over != base                                  # something was drawn
    stride = W * 3
    x_line = round(1 * W / GRID_COLS)
    assert over[60 * stride + x_line * 3: 60 * stride + x_line * 3 + 3] == bytes((255, 0, 255))
    y_line = round(1 * H / GRID_ROWS)
    assert over[y_line * stride + 5 * 3: y_line * stride + 5 * 3 + 3] == bytes((255, 0, 255))
    # a label plate sits in the top-left corner of cell A1 (drawn from pixel 2,2)
    plate = (2 * W + 2) * 3
    assert bytes(over[plate:plate + 3]) == bytes((0, 0, 0))
    assert draw_grid(base, W, H) == over                  # deterministic
    assert base == solid()                               # the input is untouched


def test_grid_overlay_refuses_an_empty_frame():
    with pytest.raises(ToolFailed):
        draw_grid(b"", W, H)
    with pytest.raises(ToolFailed):
        draw_grid(solid(), 0, H)


def test_cell_center_is_the_real_middle_of_the_named_cell():
    assert cell_center("A1", 800, 600) == (50, 50)       # 100x100 cells → center
    assert cell_center("H6", 800, 600) == (750, 550)
    assert cell_center(" c4 ", 800, 600) == (250, 350)   # tolerant of case/space
    for bad in ("", "Z9", "A0", "Q1", "hello", "A"):
        with pytest.raises(ToolFailed):
            cell_center(bad, 800, 600)


def test_parse_cell_reply_shapes():
    assert parse_cell_reply('{"cell": "C4"}') == {"found": True, "cell": "C4"}
    assert parse_cell_reply('sure thing: {"cell": "b2"} done') == {"found": True, "cell": "b2"}
    assert parse_cell_reply('{"cell": ""}') == {"found": False, "cell": ""}
    assert parse_cell_reply('{"found": false, "x": 0, "y": 0}') == {"found": False, "cell": ""}
    for bad in ("no json here", '{"cell": 4}', '{"answer": "C4"}', "{broken}"):
        with pytest.raises(ToolFailed):
            parse_cell_reply(bad)


# ── 2. the locate ladder ─────────────────────────────────────────────────────
def test_uia_text_hit_answers_first_with_no_vision_call_at_all():
    pointer = Pointer()
    vision, calls = vision_replies('{"found": true, "x": 500, "y": 500, "label": "AI"}')
    control = VisionControl(frames=Frames(), vision=vision, pointer=pointer,
                            uia_find=lambda t: {"label": "Settings", "rect": (40, 20, 80, 40)})
    out = control.locate("Settings")
    assert out["found"] is True and out["method"] == "uia"
    assert (out["x"], out["y"]) == (60, 30)               # the rect's real center
    assert out["label"] == "Settings"
    assert calls == []                                   # no AI call, no pixels sent
    assert out["attempts"] == ["uia:found"]


def test_uia_miss_and_failure_fall_through_to_vision_honestly():
    for finder in (lambda t: None,                       # no match
                   lambda t: (_ for _ in ()).throw(RuntimeError("no foreground window")),
                   lambda t: {"label": "x", "rect": (10, 10, 10, 10)}):  # empty rect
        vision, calls = vision_replies('{"found": true, "x": 500, "y": 500, "label": "OK"}')
        control = VisionControl(frames=Frames(), vision=vision, pointer=Pointer(),
                                uia_find=finder)
        out = control.locate("OK button")
        assert out["found"] is True and out["method"] == "vision"
        assert len(calls) == 1
        assert out["attempts"][0].startswith("uia:") and out["attempts"][-1] == "vision:found"


def test_vision_direct_hit_reports_its_method_and_the_frame_size_in_the_prompt():
    vision, calls = vision_replies('{"found": true, "x": 250, "y": 500, "label": "gear"}')
    control = VisionControl(frames=Frames(width=1920, height=1080, rgb=(1, 2, 3)),
                            vision=vision, pointer=Pointer())
    out = control.locate("the settings gear")
    assert out["method"] == "vision"
    assert "1920x1080 pixels" in calls[0][1]             # grounding hygiene
    assert "the settings gear" in calls[0][1]


def test_grid_fallback_runs_only_after_a_honest_not_found_and_lands_in_the_cell():
    pointer = Pointer()
    vision, calls = vision_replies('{"found": false, "x": 0, "y": 0, "label": ""}',
                                   '{"cell": "B2"}')
    control = VisionControl(frames=Frames(width=800, height=600), vision=vision, pointer=pointer)
    out = control.click_target("the tiny wifi icon")
    assert out["clicked"] is True and out["method"] == "vision-grid"
    assert out["label"] == "the tiny wifi icon"
    assert pointer.clicks == [(150, 150)]                # center of cell B2 (100x100 cells)
    assert len(calls) == 2
    assert calls[1][0] != calls[0][0]                   # second frame HAS the grid drawn
    assert "grid overlay" in calls[1][1] and "A-H" in calls[1][1]
    # v13.22 Tier 4: the pixel rungs now log the ROI decision and the local
    #grounder seat (both "full"/"unavailable" when nothing is wired) before vision.
    assert out["attempts"] == ["uia:unavailable", "roi:full", "local:unavailable",
                               "vision:not-found", "grid:found"]


def test_grid_empty_answer_is_a_honest_not_found_and_nothing_is_clicked():
    pointer = Pointer()
    vision, _ = vision_replies('{"found": false, "x": 0, "y": 0, "label": ""}',
                               '{"cell": ""}')
    control = VisionControl(frames=Frames(), vision=vision, pointer=pointer)
    with pytest.raises(ToolFailed) as exc:
        control.click_target("the purple elephant")
    assert "could not find" in str(exc.value)
    assert pointer.clicks == []


def test_malformed_grid_answer_fails_loudly_never_clicks():
    pointer = Pointer()
    vision, _ = vision_replies('{"found": false, "x": 0, "y": 0, "label": ""}',
                               'the cell is probably C4 I think')
    control = VisionControl(frames=Frames(), vision=vision, pointer=pointer)
    with pytest.raises(ToolFailed) as exc:
        control.click_target("anything")
    assert "no JSON object" in str(exc.value) and "not touched" in str(exc.value)
    assert pointer.clicks == []


def test_malformed_direct_answer_still_fails_before_any_grid_pass():
    pointer = Pointer()
    vision, calls = vision_replies('I see a button near the top')
    control = VisionControl(frames=Frames(), vision=vision, pointer=pointer)
    with pytest.raises(ToolFailed):
        control.click_target("anything")
    assert len(calls) == 1                               # no second guessing pass
    assert pointer.clicks == []


# ── 3. screenshot space == click space, even on a multi-monitor desk ─────────
def test_negative_virtual_screen_origin_offsets_the_click_to_screen_space():
    pointer = Pointer()
    vision, _ = vision_replies('{"found": true, "x": 500, "y": 500, "label": "OK"}')
    control = VisionControl(frames=Frames(width=100, height=80, origin=(-1920, 200)),
                            vision=vision, pointer=pointer)
    out = control.click_target("OK button")
    assert (out["x"], out["y"]) == (50, 40)              # frame space, as always
    assert (out["screen_x"], out["screen_y"]) == (50 - 1920, 40 + 200)
    assert pointer.clicks == [(50 - 1920, 40 + 200)]     # screen-absolute
    assert out["screen"]["origin"] == [-1920, 200]


def test_uia_rects_are_screen_absolute_and_land_correctly_with_an_origin():
    pointer = Pointer()
    control = VisionControl(frames=Frames(width=200, height=100, origin=(-1000, 0)),
                            vision=None, pointer=pointer,
                            uia_find=lambda t: {"label": "OK", "rect": (-960, 20, -940, 40)})
    out = control.click_target("OK")
    assert (out["x"], out["y"]) == (50, 30)              # frame space: center of rect minus origin
    assert pointer.clicks == [(-950, 30)]               # back to screen space


# ── 4. the pure text-match rule behind click-by-text ─────────────────────────
def test_pick_text_match_prefers_exact_then_smallest_containing():
    cands = [
        ("Settings", (0, 0, 400, 300), True),           # the window itself: big, exact
        ("Settings", (10, 10, 90, 40), True),           # the button: small, exact
        ("Open settings menu", (10, 50, 200, 80), True),
    ]
    # exact wins over containing regardless of order
    assert pick_text_match(cands, "settings") == ("Settings", (0, 0, 400, 300))
    # no exact → smallest containing element, not its container
    assert pick_text_match([cands[0], cands[2]], "settings menu") == ("Open settings menu", (10, 50, 200, 80))


def test_pick_text_match_skips_disabled_empty_and_zero_area():
    cands = [
        ("Wi-Fi", (0, 0, 100, 30), False),              # disabled — never clicked
        ("", (0, 0, 100, 30), True),                    # nameless
        ("Wi-Fi", (50, 5, 50, 30), True),               # zero area
    ]
    assert pick_text_match(cands, "wi-fi") is None
    assert pick_text_match(cands, "") is None
    assert pick_text_match([], "wi-fi") is None


def test_uia_text_finder_reports_rects_and_refuses_without_a_foreground():
    class Snap:
        name, rect = "Play", (5, 5, 95, 35)

    class Backend:
        def find_text_rect(self, title, text):
            assert title == "Notepad" and text == "Play"
            return Snap()

    finder = UiaTextFinder(backend=Backend(), foreground_title=lambda: "Notepad")
    assert finder.find("Play") == {"label": "Play", "rect": (5, 5, 95, 35)}
    no_fg = UiaTextFinder(backend=Backend(), foreground_title=lambda: None)
    with pytest.raises(ToolFailed):
        no_fg.find("Play")                              # honest, ladder steps over it
