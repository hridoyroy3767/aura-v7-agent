"""v13.26.28 — pointer upgrade: SetCursorPos+mouse_event → SendInput.

Field rationale (research round, 2026-12-29): the legacy mouse_event API
is unqueued/unverifiable — it returns void, so Windows silently refusing
a click looked exactly like success, and the move/press pair was two
separate calls with a gap between them. SendInput inserts the whole
sequence atomically and reports how many inputs it accepted.

The Win32 call itself is Windows-only (pragma: no cover) and cannot run
in CI's Linux-side unit pass beyond struct layout; what IS pinned here:
the pixel→absolute coordinate math (pure), the INPUT struct sizes the
API contract depends on, and a source scan keeping the legacy call out.
"""
from __future__ import annotations

import ctypes

import pytest

from myagent.tools.vision_control import _abs_mouse_coords, _input_structs

SRC = open("runtime/myagent/tools/vision_control.py", encoding="utf-8").read()


# ── coordinate mapping ───────────────────────────────────────────────────────

def test_abs_coords_corners_and_center():
    origin, size = (0, 0), (1920, 1080)
    assert _abs_mouse_coords(0, 0, origin, size) == (0, 0)
    assert _abs_mouse_coords(1919, 1079, origin, size) == (65535, 65535)
    dx, dy = _abs_mouse_coords(960, 540, origin, size)
    assert dx == round(960 * 65535 / 1919) and dy == round(540 * 65535 / 1079)


def test_abs_coords_negative_virtual_origin():
    # Second monitor left of the primary: virtual origin is (-1920, 0).
    origin, size = (-1920, 0), (3840, 1080)
    assert _abs_mouse_coords(-1920, 0, origin, size) == (0, 0)
    dx, _dy = _abs_mouse_coords(0, 0, origin, size)     # primary starts mid-screen
    assert dx == 32768 + 1 or dx == 32767 or dx == round(1920 * 65535 / 3839)
    assert _abs_mouse_coords(-960, 540, origin, size)[0] == round(960 * 65535 / 3839)


def test_abs_coords_clamp_out_of_range():
    assert _abs_mouse_coords(-50, 99999, (0, 0), (1920, 1080)) == (0, 65535)
    assert _abs_mouse_coords(99999, -50, (0, 0), (1920, 1080)) == (65535, 0)


def test_abs_coords_degenerate_size_never_divides_by_zero():
    assert _abs_mouse_coords(5, 5, (0, 0), (1, 1)) == (65535, 65535)


# ── Win32 struct layout ──────────────────────────────────────────────────────

@pytest.mark.skipif(ctypes.sizeof(ctypes.c_size_t) != 8,
                    reason="INPUT size pin is for the shipped x64 builds")
def test_input_struct_sizes_match_win32_x64():
    INPUT = _input_structs()
    union = INPUT._fields_[1][1]
    assert ctypes.sizeof(INPUT) == 40            # sizeof(INPUT) on x64 Windows
    assert ctypes.sizeof(union._fields_[0][1]) == 32   # MOUSEINPUT
    assert ctypes.sizeof(union._fields_[1][1]) == 24   # KEYBDINPUT


# ── regression: the legacy unverifiable call stays out ───────────────────────

def test_no_legacy_mouse_event_in_pointer_path():
    assert ".mouse_event(" not in SRC
    assert "SetCursorPos" not in SRC


def test_sendinput_batch_is_the_click_path():
    assert "SendInput(len(batch), arr" in SRC
    assert "was not clicked" in SRC        # partial insert fails honestly
    assert "user32.SendInput (atomic move+click)" in SRC
