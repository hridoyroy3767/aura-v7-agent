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
