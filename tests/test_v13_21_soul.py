"""v13.21 — the Soul, finalized (it was previously a shim-local mirage).

Before this round the Soul page saved to WebView localStorage only; the
planner prompt and the voice instruction never saw it, while the page
promised "applies to the next reply and the next voice session". Now:

* storage is the settings table (key='soul') via orchestration/soul.py —
  validate (caps, types) + render (soul_prompt) in one reviewed place;
* SoulGet/SoulPut IPC ops (14 total) expose it; SoulGet also returns
  ``defaults`` (the page's Reset button) and the rendered ``prompt``
  (single rendering source of truth);
* chat: the prompt rides build_messages AFTER SECURITY_PREAMBLE and the
  reviewed persona — tone/identity only, rules win conflicts (asserted);
* voice: the rendered prompt travels through create_gemini_live_token
  into the Live systemInstruction (Rust side sanitizes again).

A blank soul renders as an empty prompt — the built-in persona alone
shapes tone, exactly the pre-soul behaviour. Nothing here can grant a
capability: the block itself says so, and the preamble order enforces it.
"""

import json
import sys
from pathlib import Path

import pytest

from myagent.errors import AuraError
from myagent.orchestration.soul import (
    DEFAULT_SOUL,
    load_soul,
    save_soul,
    soul_prompt,
    validate_soul,
)
from myagent.providers.router import build_messages
from myagent.storage.db import Store

REPO = Path(__file__).resolve().parent.parent


# ── validate: caps are loud, never silent truncation ───────────────────────
def test_defaults_validate_clean():
    out = validate_soul({}, DEFAULT_SOUL)
    assert out == DEFAULT_SOUL


def test_validate_merges_onto_base():
    out = validate_soul({"style": "Short and blunt."}, DEFAULT_SOUL)
    assert out["style"] == "Short and blunt."
    assert out["name"] == DEFAULT_SOUL["name"]          # untouched fields stay


@pytest.mark.parametrize("raw,needle", [
    ({"name": "x" * 41}, "soul.name"),
    ({"identity": "x" * 601}, "soul.identity"),
    ({"style": "x" * 601}, "soul.style"),
    ({"name": 42}, "soul.name must be a string"),
    ({"principles": ["ok"] * 13}, "max 12"),
    ({"principles": ["x" * 201]}, "max 200"),
    ({"principles": "not-a-list"}, "list of strings"),
    ({"principles": [1, 2]}, "list of strings"),
])
def test_validate_rejects_overcap_loudly(raw, needle):
    with pytest.raises(ValueError, match=needle.replace(".", "\\.")):
        validate_soul(raw, DEFAULT_SOUL)


def test_validate_strips_blank_principle_lines():
    out = validate_soul({"principles": ["  one  ", "", "   ", "two"]}, DEFAULT_SOUL)
    assert out["principles"] == ["one", "two"]


# ── render: framing + blank-means-silent ───────────────────────────────────
def test_blank_soul_renders_nothing():
    assert soul_prompt({"name": "AURA", "identity": "", "style": "",
                        "principles": []}) == ""
    assert soul_prompt({"name": "", "identity": "", "style": "",
                        "principles": []}) == ""


def test_prompt_framing_and_sections():
    text = soul_prompt(DEFAULT_SOUL)
    assert text.startswith("User-customized Soul")
    assert "never changes safety rules" in text
    assert "rules win" in text
    assert f"Name: {DEFAULT_SOUL['name']}" in text
    assert DEFAULT_SOUL["identity"][:30] in text
    assert f"- {DEFAULT_SOUL['principles'][0]}" in text
    custom = soul_prompt({"name": "Rafid", "identity": "", "style": "",
                          "principles": []})
    assert "Name: Rafid" in custom and "Identity:" not in custom


# ── store roundtrip ────────────────────────────────────────────────────────
def test_store_roundtrip_and_defaults(tmp_path):
    store = Store(tmp_path / "t.db")
    assert load_soul(store) == DEFAULT_SOUL              # never saved → defaults
    custom = validate_soul({"name": "Rafid", "style": "Short."}, DEFAULT_SOUL)
    save_soul(store, custom)
    again = load_soul(store)
    assert again["name"] == "Rafid" and again["style"] == "Short."
    assert again["identity"] == DEFAULT_SOUL["identity"]


# ── prompt layering: preamble < persona < soul < tools ────────────────────
def test_soul_sits_under_the_security_preamble():
    soul = soul_prompt(DEFAULT_SOUL)
    msgs = build_messages("hello", tools=[], lang="en", soul=soul)
    sys_text = msgs[0].content
    i_preamble = sys_text.find("planning half of AURA")   # SECURITY_PREAMBLE head
    i_all = sys_text.find("Communication style only")     # reviewed persona block
    i_soul = sys_text.find("User-customized Soul")
    i_tools = sys_text.find("Available tools")
    assert 0 <= i_preamble < i_all < i_soul < i_tools
    # and with no soul, the prompt is exactly the pre-soul composition
    plain = build_messages("hello", tools=[], lang="en")[0].content
    assert "User-customized Soul" not in plain


# ── contract surface: ops exist with the caps in the schema ────────────────
def test_soul_ops_in_contract():
    spec = json.loads((REPO / "contracts" / "ipc.schema.json").read_text())
    ops = spec["properties"]["op"]["enum"]
    assert "SoulGet" in ops and "SoulPut" in ops and len(ops) == 43  # v13.26: +12 Skill ops; MCP Phase 1 +5; v13.26.42 +3 Voice ops; v13.26.44 +2 task pause/resume
    put = spec["x-ops"]["SoulPut"]["properties"]
    assert put["name"]["maxLength"] == 40
    assert put["identity"]["maxLength"] == 600
    assert put["principles"]["maxItems"] == 12
    assert put["principles"]["items"]["maxLength"] == 200


# ── runtime handlers (the exact methods the ops dispatch to) ───────────────
def test_runtime_soul_handlers(tmp_path):
    from myagent.runtime import Runtime
    rt = Runtime.__new__(Runtime)
    rt.store = Store(tmp_path / "t.db")

    got = Runtime.handle_soul_get(rt)
    assert got["name"] == DEFAULT_SOUL["name"]
    assert got["defaults"] == DEFAULT_SOUL
    assert "User-customized Soul" in got["prompt"]

    saved = Runtime.handle_soul_put(rt, {"name": "Rafid", "style": "Blunt."})
    assert saved["name"] == "Rafid" and saved["style"] == "Blunt."
    assert "Name: Rafid" in saved["prompt"]

    with pytest.raises(AuraError) as exc:
        Runtime.handle_soul_put(rt, {"identity": "x" * 601})
    assert exc.value.code.value == "E_SCHEMA_INVALID"
    # the rejected write changed nothing
    assert Runtime.handle_soul_get(rt)["name"] == "Rafid"
    rt.store.conn.close()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
