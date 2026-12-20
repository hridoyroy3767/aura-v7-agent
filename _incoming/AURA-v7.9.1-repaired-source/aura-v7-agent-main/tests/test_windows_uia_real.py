"""P5 — the real pywinauto UIA backend, exercised against a real window.

The window under test is a WinForms button this file raises itself: deterministic,
independent of which apps the runner image happens to ship. pywinauto is installed
by CI for this file; without it (or off Windows) the whole module skips loudly —
a skip is honest, a fake pass is not.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(os.name != "nt", reason="real UIA only exists on Windows")

pytest.importorskip("pywinauto", reason="pywinauto is not installed — CI installs it for this file")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.tools.windows_uia import Uia, WindowsUiaBackend  # noqa: E402

WINDOW_TITLE = "AURA UIA Target"

# A real top-level window with a real button whose label changes on click —
# so a passing test proves the click had an effect, not merely that it returned.
WINFORMS_SCRIPT = f"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$form = New-Object Windows.Forms.Form
$form.Text = "{WINDOW_TITLE}"
$form.Size = New-Object Drawing.Size(420, 180)
$btn = New-Object Windows.Forms.Button
$btn.Text = "Save Draft"
$btn.Size = New-Object Drawing.Size(160, 44)
$btn.Location = New-Object Drawing.Point(24, 40)
$btn.Add_Click({{ $btn.Text = "Saved" }})
$form.Controls.Add($btn)
[Windows.Forms.Application]::Run($form)
"""


@pytest.fixture
def target_window():
    """Raise the WinForms window, wait until UIA can see its button, kill it after."""
    proc = subprocess.Popen(
        ["powershell", "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-Command", WINFORMS_SCRIPT],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    backend = WindowsUiaBackend()
    deadline = time.monotonic() + 45
    seen = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            pytest.fail(f"target window process exited early with {proc.returncode}")
        try:
            backend.find(WINDOW_TITLE, "Save Draft", "button")
            seen = True
            break
        except Exception:
            time.sleep(0.5)
    if not seen:
        proc.kill()
        pytest.fail("the real UIA backend never found the target window's button")
    yield
    proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.terminate()


def test_real_uia_click_finds_and_invokes_a_real_button(target_window):
    backend = WindowsUiaBackend()
    element = backend.find(WINDOW_TITLE, "Save Draft", "button")
    snap = backend.describe(element)
    assert snap.enabled, "the target button must be enabled before we click it"
    assert snap.name == "Save Draft"
    assert snap.window_title == WINDOW_TITLE

    # The full P5 path: find by accessible name → foreground gate (none configured
    # on a headless runner, so it honestly claims nothing) → real InvokePattern.
    uia = Uia(backend=backend, foreground=None)
    out = uia.click(WINDOW_TITLE, "Save Draft", "button")
    assert out["clicked"]["name"] == "Save Draft"

    # The handler renamed the button — the click really happened on the real window.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            after = backend.describe(backend.find(WINDOW_TITLE, "Saved", "button"))
        except Exception:
            time.sleep(0.3)
            continue
        assert after.name == "Saved"
        return
    pytest.fail("the button label never changed — the click had no effect")


def test_real_uia_refuses_a_name_that_is_not_there(target_window):
    backend = WindowsUiaBackend()
    with pytest.raises(Exception) as e:
        backend.find(WINDOW_TITLE, "No Such Control", "button")
    assert "no element named" in str(e.value)
