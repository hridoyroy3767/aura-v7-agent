"""v13.22.2 — the voice-killer schema bug (user screenshot, 2026-12-25):
Google's Live server closed every session with code 1007 —
"BidiGenerateContentRequest.setup.tools[0].function_declarations[42].
parameters.properties[paragraphs].items: missing f..." — because the
`write_document` voice declaration had an `array` without `items`.
Token mint succeeded (the key was fine); the SETUP was rejected, so
voice could not start at all. Fix: the three declarations corrected and
the generator now validates every declaration at generation time.
"""
import json
import pathlib

import pytest

import agent.gen_contracts as gc

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _declarations():
    return json.loads((ROOT / "contracts" / "voice_tools.json").read_text(encoding="utf-8"))


def test_every_voice_declaration_passes_the_google_strict_validator():
    tools = _declarations()
    assert len(tools) == 86  # v13.26.26: +double_click +new_browser_tab
    for tool in tools:  # raises ValueError on the first Google-fatal flaw
        gc._validate_voice_params(tool.get("parameters") or {},
                                  f"voice tool {tool['name']!r}")


def test_the_three_field_broken_declarations_are_fixed():
    by_name = {t["name"]: t for t in _declarations()}
    paragraphs = by_name["write_document"]["parameters"]["properties"]["paragraphs"]
    assert paragraphs["type"] == "array"
    assert paragraphs["items"] == {"type": "string"}
    for verb, prop in (("edit_spreadsheet", "cells"), ("fill_form", "values")):
        schema = by_name[verb]["parameters"]["properties"][prop]
        assert schema["type"] == "object"
        assert "properties" in schema          # free-form map, declared as such


def test_validator_rejects_each_google_fatal_shape():
    bad = [
        # array without items — the exact field bug
        {"type": "object", "properties": {"p": {"type": "array"}}},
        # property without type
        {"type": "object", "properties": {"p": {"description": "x"}}},
        # type as a list (chat JSON-schema allows it; Google declarations do not)
        {"type": "object", "properties": {"p": {"type": ["string", "number"]}}},
        # object without properties
        {"type": "object", "properties": {"p": {"type": "object"}}},
        # required names an undeclared property
        {"type": "object", "properties": {"p": {"type": "string"}}, "required": ["q"]},
        # nested array-of-objects missing items.properties
        {"type": "object", "properties": {
            "p": {"type": "array", "items": {"type": "object"}}}},
    ]
    for params in bad:
        with pytest.raises(ValueError):
            gc._validate_voice_params(params, "synthetic")
    # ...and the good shapes pass untouched
    gc._validate_voice_params(
        {"type": "object", "required": ["p"],
         "properties": {"p": {"type": "array", "items": {"type": "string"}}}},
        "synthetic")


def test_generator_entry_point_validates_and_returns_all_tools():
    tools = gc.voice_tools(gc.load())
    assert len(tools) == 86  # v13.26.26: +double_click +new_browser_tab
    names = {t["name"] for t in tools}
    assert {"write_document", "edit_spreadsheet", "fill_form"} <= names
    assert "run_shell" not in names            # R5 DENY never rides voice


def test_rust_embeds_the_validated_file_not_a_copy_of_the_old_one():
    rust = (ROOT / "apps/desktop/src-tauri/src/voice.rs").read_text(encoding="utf-8")
    assert 'include_str!("../../../../contracts/voice_tools.json")' in rust
