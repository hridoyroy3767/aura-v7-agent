# ADR-001 — মডেল কখনো এক্সিকিউট করে না

**Status:** accepted · **Lock:** hard · **Owner:** architect (P0)

## Context

Prompt injection is not hypothetical: the agent reads OCR text, web pages and mail. Any design where model output can become an instruction to the OS turns a bad page into remote control.

## Decision

The LLM returns a plan of typed tool calls. It has no other channel to the machine: no shell, no code execution, no direct file handle.

## Consequences

- Every capability must exist as a contract verb — a capability we forget to declare simply does not exist.
- Planning quality is capped by the verb list; new needs require a contract change, not a prompt hack.
- The policy gate is the only thing standing between a plan and the disk, so it must be tested adversarially.

## What is in the repository now

- code: `runtime/myagent/orchestration/planner.py + runtime/myagent/tools/executor.py (TOOLS table)`
- test: `tests/test_planner.py::test_model_cannot_invent_a_tool, tests/test_executor.py::test_run_shell_has_no_implementation`

## What would force a revisit

If a future skill needs a capability the 14 verbs cannot express, add a verb with a risk class and approval requirement — never a generic "execute" escape hatch.
