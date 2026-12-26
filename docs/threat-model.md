# AURA threat model (P0)

Method: STRIDE over the nine trust zones of the v7 contract. Every row names the concrete
attack, the control that stops it, and the test that proves the control exists **today**.
"Aspirational" rows are marked — they are honest gaps, not claims.

Legend: ✅ control implemented and tested · 🟡 implemented, needs the Windows host to prove · ⬜ not built yet (open)

## 1. Client / UI zone (Tauri shell, React)

| Threat | Attack | Control | Proof |
|---|---|---|---|
| Spoofing | A local process pretends to be the runtime and asks the UI to "confirm" an action | Per-session token minted at spawn; the UI never accepts a confirm request, it only sends decisions | ✅ `test_ipc.py::test_wrong_token_is_refused` |
| Tampering | A compromised renderer sends a crafted approval decision | Envelope schema (9 ops, unknown fields rejected); decision enum; approval id is opaque | ✅ `test_ipc.py::test_unknown_field_rejected_not_ignored` |
| Information disclosure | Secrets rendered into the DOM | UI holds `CredentialRef` handles only; provider keys live in Credential Manager behind the runtime | 🟡 P1 UI not built |
| Denial of service | 10 000 IPC calls from a renderer bug | Per-op deadline, semaphore (4 concurrent), reply size caps | ✅ `test_ipc.py::test_deadline_is_enforced` |

## 2. Input / perception zone (text, voice, screen, OS events)

| Threat | Attack | Control | Proof |
|---|---|---|---|
| Spoofing | Voice/screen input claiming to be the user | Every input carries a `source`; voice has a confidence; low confidence forces transcript review before consequential actions | 🟡 needs host |
| Tampering | Prompt injection inside OCR text or a web page | Untrusted labelling + policy: an action authored by untrusted content is **DENY** for R2–R5; `RawInput.trust` cannot be constructed as trusted | ✅ `test_perception.py` + `test_perception_p6.py` + `test_planner.py::test_untrusted_context_denies_side_effects` |
| Information disclosure | Screen capture of a password field, then exfiltration | Capture requires a session token; password-field values are scrubbed from the UI tree; OCR text stays labelled untrusted; no verb can upload content | ✅ `test_perception_p6.py` (password scrub, token refusal) + `test_policy.py` |
| Information disclosure | PII in a page or screen reaching the model | One redactor, in the input router: email/phone/card/Luhn/IBAN/national-id/IP → numbered typed placeholders | ✅ `test_perception_p6.py::test_emails_phones_cards_are_replaced…` |
| Repudiation | A keylogger inside the "observer" | `EVENT_KINDS` has no key event; `audit.sh` fails the build on a keystroke-hook shape; opt-in default, history erasable | ✅ `test_perception_p6.py::test_a_keystroke_event_cannot_be_expressed` + `audit.sh` |
| Repudiation | "The agent heard me wrong" | Transcript shown, editable, stored with confidence in `turns` | ✅ `test_storage.py` |

## 3. Edge zone (router, IPC gateway)

| Threat | Attack | Control | Proof |
|---|---|---|---|
| Tampering | Envelope version downgrade (v6 frame accepted by v7 runtime) | `v` is a const 7 | ✅ `test_ipc.py::test_wrong_version_rejected` |
| Denial of service | A 100 MB frame | 1 MB read cap → `E_PAYLOAD_TOO_LARGE` | ✅ `server.py::_handle` |
| Elevation | An op that exists in neither the contract nor the bridge | `Bridge.op()` refuses to register unknown ops; `Envelope.parse` refuses unknown ops | ✅ `test_ipc.py::test_op_outside_contract_rejected` |

## 4. Core zone (session, persona, planner, verifier)

| Threat | Attack | Control | Proof |
|---|---|---|---|
| Tampering | Model returns a plan with a verb that is not in the contract | Planner drops it and reports `unknown verb: …` | ✅ `test_planner.py::test_model_cannot_invent_a_tool` |
| Denial of service | Plan with 200 steps to exhaust the user's patience/quota | 8-step cap → `E_STEP_BUDGET` | ✅ `test_planner.py::test_plan_is_capped_at_eight_steps` |
| Repudiation | Model output claimed as "the agent decided" | Plan, verdicts and evidence are traced; replay reproduces the decision | ✅ `test_storage.py::test_traces_redact_secrets_and_replay_in_order` |
| Information disclosure | Provider receives the user's secrets in a prompt | Traces redact; prompts built in one place; provider adapters never log payloads | ✅ `audit.sh` "no secret value printed" |

## 5. Policy zone (engine, approval, cost guard, sandbox) — the crown jewels

| Threat | Attack | Control | Proof |
|---|---|---|---|
| Tampering | Approval replay after a legitimate action | Single-use token set; second use is `E_APPROVAL_MISMATCH` | ✅ `test_policy.py` replay case |
| Tampering | Change one byte of the approved payload (recipient swap) | Token binds `payload_hash` | ✅ `test_policy.py` tamper case |
| Elevation | Use an approval minted for `write_file` on `send_message` | Token includes verb + scope + session | ✅ `test_policy.py` cross-verb case |
| Elevation | Unicode homoglyph verb (`wrіte_file` with Cyrillic і) | Verb names must match `^[a-z][a-z0-9_]{1,40}$` | ✅ `test_policy.py` spoof cases |
| Tampering | Path traversal (`..\..\Users\x\.ssh`) | Resolve-then-compare allow-list; `..` refused outright | ✅ 12 traversal cases |
| Elevation | Scope escalation: R0 verb asked for external scope | requested scope must equal contract scope | ✅ `test_policy.py` |
| Repudiation | Approval that expired while the user was away | `awaiting_approval` expiry → `cancelled` (fail-closed) | ✅ `test_policy.py`, `test_task.py::test_approval_expiry_cancels_fail_closed` |
| Denial of service | Serial destructive loop (3 deletes / 30 s) | `DestructiveBurst` pauses the task | ✅ `test_executor.py::test_trash_is_restorable_and_burst_guarded` |
| Elevation | `run_shell` smuggled in as a "skill" | Not in the tool table; audit fails the build if it ever is | ✅ `audit.sh` |
| Information disclosure | Approval card shows a summary, not the bytes | Card renders verb + exact args; `audit.sh` fails if a summary-only path is introduced | ✅ `ApprovalCard.test.tsx::shows the exact payload, not a summary` |

## 6. Executors zone (UIA, files, browser, system, messaging)

| Threat | Attack | Control | Proof |
|---|---|---|---|
| Tampering | Non-atomic write leaves a corrupt file after a crash | Write to `.tmp`, then `os.replace` | ✅ `test_executor.py::test_write_is_atomic_and_reports_hashes` |
| Tampering | Lost update: overwrite a file the user changed meanwhile | `expect_sha256` optimistic concurrency | ✅ `test_executor.py::test_write_refuses_when_file_changed` |
| Spoofing | `open_app` used to launch an arbitrary command line | `exe_id` must be an allow-list key | ✅ `test_executor.py`, `tools/apps.py` |
| Elevation | Pixel-coordinate click lands on "Delete" | No coordinate field exists in the schema | ✅ `tests.schema.json` rejects unknown keys |
| Information disclosure | Trash used to hide evidence | Trash move is restorable and returns `trash_id` + original path | ✅ `test_executor.py` |

## 7. Cloud zone (Gemini, Groq, OpenRouter)

| Threat | Attack | Control | Proof |
|---|---|---|---|
| Information disclosure | Prompt contains a secret from a file | Only what the planner chooses to send is sent; traces redact; no verb uploads files | 🟡 policy-level, needs review per skill |
| Denial of service | Provider 429 mid-task | Router falls back and reports `fallback_used` | ✅ `test_planner.py::test_fallback_happens_on_429_and_is_reported` |
| Spoofing | A man-in-the-middle returns a "plan" that runs a deleted file | TLS + the plan is still just steps the gate judges | ✅ by construction |
| Tampering | Model returns HTML/markdown that the UI renders as trusted | Plan is parsed as JSON only; unknown shapes are `E_SCHEMA_INVALID` | ✅ `Plan.from_json` |

## 8. Local zone (SQLite, vectors, CredentialRef, config, health, updater)

| Threat | Attack | Control | Proof |
|---|---|---|---|
| Information disclosure | Reading `aura.db` gives the user's chat history | `turns.content` sealed (Fernet); key outside the DB, 0600 | ✅ `test_storage.py::test_content_is_not_plaintext_on_disk` |
| Tampering | Rollback of a migration to break the schema | `schema_meta` version + one transaction per migration | ✅ `test_storage.py::test_migrations_are_idempotent` |
| Information disclosure | Secrets in traces | Redactor on `token/api_key/password/...` | ✅ `test_storage.py::test_traces_redact_secrets_and_replay_in_order` |
| Elevation | Unsigned update installed | Signature + sha256 verified before install; refusal keeps the old version | ⬜ P7 |

## 9. External zone (user, Windows, Gemini, Groq, OpenRouter)

| Threat | Attack | Control | Proof |
|---|---|---|---|
| Spoofing | A fake "Windows dialog" in a screenshot convinces the user to approve | Approval card shows the real payload, not the screenshot's claim; captured frames are labelled `trust: untrusted` | ✅ `test_windows_verbs.py::test_capture_succeeds_with_the_brokers_token_and_labels_the_frame_untrusted` |
| Elevation | The user is asked to approve something they cannot understand | Bangla plain-language consequence line per verb; R3/R4 require an explicit acknowledgement tick | ✅ `ApprovalCard.test.tsx` (destructive needs the tick) |

## Open items (honest list, updated 2026-12-13)

1. ~~UI approval card~~ — **built** (`apps/desktop`), driven against the real runtime in dev
   (ADR-010). Exact args, risk class, countdown, acknowledgement for R3/R4.
2. **Cost guard** — token/cost ceilings are still a module in the map, not code here.
   (`E_VAULT_LOCKED` and `E_PROVIDER_429` exist as codes; no budget accounting yet.)
3. ~~Updater signature path~~ — **built** (ADR-012): Ed25519 offer verification, fail-closed,
   rollback point recorded. The MSI apply step is injected and unproven on Windows.
4. **Sandbox for executors** — resource ceilings are now enforced in-process
   (`security/sandbox.py`: wall-clock, step budget, payload cap, sticky kill). The contract's
   Windows Job Object / restricted-token claim is **still not built** — it needs the Rust host
   and a compiled target, and `Ceiling.report()` says so in the artefact itself.
5. **Browser pack** — `read_page`, `fill_form`, `submit_form` remain declared-only.
6. **Screen OCR / UI-tree backends** — `perception/ocr.py` enforces tree-over-OCR and
   `trust: untrusted`, but the Windows OCR and UIA-tree providers are import-guarded and
   unproven here. A `screen` frame with no tree and no backend is `E_TOOL_FAILED`, never a guess.
