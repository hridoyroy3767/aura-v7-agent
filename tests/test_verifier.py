from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.orchestration.verifier import Verifier


def result(verb, data, *, ok=True, verified=True, ms=1):
    return {"verb": verb, "ok": ok, "verified": verified, "data": data, "ms": ms, "note": ""}


def test_fabricated_success_without_action_evidence_is_uncertain():
    checked = Verifier().verify({"ok": True, "verb": "write_file", "data": {"done": True}})
    assert checked.status == "uncertain"
    assert checked.ok is False


def test_read_page_needs_full_hash_and_untrusted_label():
    data = {"url": "https://example.test/", "title": "Example", "chars": 4,
            "truncated": False, "sha256": "a" * 64, "trust": "untrusted", "text": "text"}
    assert Verifier().verify(result("read_page", data)).status == "ok"
    data["trust"] = "trusted"
    assert Verifier().verify(result("read_page", data)).status == "uncertain"


def test_executor_failure_is_failed_not_uncertain_or_ok():
    checked = Verifier().verify(result("send_message", {}, ok=False, verified=False))
    assert checked.status == "failed" and not checked.ok


def test_open_app_resolution_is_uncertain_until_host_observes_launch():
    data = {"pid": None, "exe_id": "notepad", "path": "C:/Windows/notepad.exe",
            "window_title": None, "note": "launch is host-side (Tauri); runtime only resolves"}
    checked = Verifier().verify(result("open_app", data))
    assert checked.status == "uncertain" and not checked.ok


def test_file_write_requires_complete_hash_and_result_shape():
    data = {"path": "/safe/a.txt", "sha256": "a" * 64, "bytes": 2,
            "created": True, "changed": True}
    assert Verifier().verify(result("write_file", data)).status == "ok"
    data["sha256"] = "short"
    assert Verifier().verify(result("write_file", data)).status == "uncertain"

def test_window_and_input_verb_evidence_shapes():
    v = Verifier()
    cases = {
        "focus_window": {"window": "Notepad", "focused": True},
        "close_window": {"window": "Notepad", "closed": True},
        "move_window": {"window": "Notepad", "left": 10, "top": 20, "width": 800, "height": 600},
        "type_keys": {"window": "Notepad", "keys": "hi{ENTER}", "sent": True, "characters": 9},
        "click_at": {"window": "Notepad", "x": 40, "y": 60, "clicked": True},
        "scroll": {"window": "Notepad", "x": 5, "y": 5, "amount": -3, "scrolled": True},
    }
    for verb, data in cases.items():
        assert v.verify(result(verb, data)).status == "ok", verb


def test_window_verb_evidence_is_uncertain_when_the_os_did_not_do_it():
    v = Verifier()
    assert v.verify(result("focus_window", {"window": "Notepad", "focused": False})).status == "uncertain"
    assert v.verify(result("close_window", {"window": "Notepad"})).status == "uncertain"
    assert v.verify(result("type_keys", {"window": "Notepad", "keys": "x", "sent": False,
                                         "characters": 1})).status == "uncertain"
    assert v.verify(result("scroll", {"window": "Notepad", "x": 1, "y": 1, "amount": 0,
                                      "scrolled": True})).status == "uncertain"
    assert v.verify(result("click_at", {"window": "Notepad", "x": -1, "y": 0,
                                        "clicked": True})).status == "uncertain"
