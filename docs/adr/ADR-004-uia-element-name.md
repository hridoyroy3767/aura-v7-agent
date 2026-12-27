# ADR-004 — UIA element-name, not coordinates

**Status:** accepted · **Lock:** hard · **Owner:** architect (P0)

## Context

A coordinate is a guess that silently becomes wrong when a window moves, a font changes or DPI scaling differs.

## Decision

UI automation targets elements by accessible name and control type through UI Automation. Pixel coordinates are not part of the tool surface.

## Consequences

- click_element / set_value take (window, name, control_type) — see contracts/tools.schema.json.
- A click that cannot resolve its element fails loudly; it never clicks "near" it.
- Some legacy apps expose no accessible names; for those the verb is unavailable rather than approximated.

## What is in the repository now

- code: `contracts/tools.schema.json → click_element.argsSchema`
- code: `runtime/myagent/tools/windows_uia.py` — `Uia.click`/`set_value` resolve by accessible
  name, check the window is in the foreground, refuse password fields, and raise `E_TOOL_FAILED`
  when there is no match or no backend.
- test: `schema rejects x/y coordinates (additionalProperties: false)`;
  `tests/test_windows_verbs.py` covers lookup-by-name, foreground refusal, disabled element,
  password refusal, and "value did not stick" verification.

## What would force a revisit

Never for the default path. A screenshot-plus-vision fallback would be a new verb with its own risk class.
