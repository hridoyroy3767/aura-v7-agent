"""v9.7 field-bug pins: the chat schema contract and the voice tool surface.

Field report: every text message answered E_SCHEMA_INVALID ("নির্দেশটা ঠিকমতো বোঝা
যায়নি") because the UI sent `lang: 'auto'` while the contract enum is bn|en —
the runtime rejected the frame before the planner ever ran. And the agent could
not scroll because the `scroll` verb (R1) was not on the voice allow-list.
"""
from __future__ import annotations

import json
import pathlib

from myagent.api import ipc

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_user_command_lang_must_be_bn_or_en():
    ipc.require_payload_fields("UserCommand", {"text": "hi", "lang": "bn"})
    ipc.require_payload_fields("UserCommand", {"text": "hi", "lang": "en"})
    try:
        ipc.require_payload_fields("UserCommand", {"text": "hi", "lang": "auto"})
    except ipc.IpcError as exc:
        assert "not one of" in str(exc)
    else:  # pragma: no cover — the regression this pins
        raise AssertionError("lang 'auto' must be rejected: the UI must resolve bn/en")


def test_scroll_is_reachable_from_the_voice_path():
    tools = json.loads((ROOT / "contracts" / "voice_tools.json").read_text(encoding="utf-8"))
    by = {t["name"]: t for t in tools}
    assert "scroll" in by, "the agent said it 'still cannot scroll' — voice needs the verb"
    assert set(by["scroll"]["parameters"]["required"]) == {"window", "x", "y", "amount"}


def test_play_youtube_voice_tool_documents_index_and_never_the_search_page():
    tools = json.loads((ROOT / "contracts" / "voice_tools.json").read_text(encoding="utf-8"))
    tool = next(t for t in tools if t["name"] == "play_youtube")
    assert "index" in tool["parameters"]["properties"]
    description = tool["description"]
    assert "NEVER" in description and "pick" in description
    assert "search page when nothing matches" not in description


def test_voice_tool_copies_are_identical():
    rust_side = (ROOT / "contracts" / "voice_tools.json").read_text(encoding="utf-8")
    ts_side = (ROOT / "apps" / "desktop" / "src" / "lib" / "voice-tools.json").read_text(encoding="utf-8")
    assert json.loads(rust_side) == json.loads(ts_side)
