# ADR-033: Memory trust model — auto-recall, explicit writes, honest forgetting

**Status:** Accepted (v7.7)
**Date:** 2026-12-19

## Context
A human-like assistant remembers. But memory is also a poison vector: a stored text
could try to steer the agent. The v7.x rule "memory in plan context ⇒ actions are
untrusted" protected against that but made memory nearly unusable for everyday
commands.

## Decision
1. **Auto-recall (read-only).** For TRUSTED user input only, `MemoryManager.recall`
   surfaces at most 3 memories, word-scored (never guessed), and ONLY records the
   user saved themselves through an explicit consented write
   (`provenance == user_explicit` + `consent_at`). The reply shows "🧠 I remember: …"
   so the user sees exactly what was used.
2. **Untrusted input never recalls.** Screen/OCR text (`untrusted=True`) gets no
   recall at all — it cannot read the memories.
3. **Writes need the user's own words.** `remember_memory` (R1) is only valid when
   the goal carries an explicit save phrase ("remember …"). The planner enforces the
   phrase in code — the model can never author a memory write by itself.
4. **Forgetting is careful.** `forget_memory` is R2 (approval card) and refuses
   unless exactly ONE memory matches — ambiguity is a loud failure, never a guess.
5. **Trust split at the planner gate.** Explicit memory selection
   (`use_memory_context`/`memory_ids`) keeps the old rule: selected memory makes
   steps untrusted. Auto-recall memories are the user's own consented words — as
   trusted as session history — and are marked `memory_trusted=True` at the gate.

## Consequences
- "what is my name?" works like asking a person; secrets still never enter memory
  (kind whitelist + redaction layers unchanged).
- Voice keeps NO memory verbs (untrusted tool path cannot write or delete memory).
- audit.sh pins the trust split so the rule cannot silently drift.
