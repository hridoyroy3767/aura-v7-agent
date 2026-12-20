# AURA v7 — PROMPT PACK (hand each section to the coding agent, one session at a time)

Generated from the live architecture model: 43 modules · 65 typed edges · 14 tool verbs · 8 gated phases.
Give them in order. Do not merge two packs into one session unless the agent has a large context window.

| # | pack | tool | scope | size |
|---|---|---|---|---|
| 1 | P0 — আর্কিটেকচার লক | Claude Code | plan-only · read repo first | ≈ 4k · এক সেশন |
| 2 | P1 — ডেস্কটপ ভিত্তি | Claude Code / Cursor | vertical slice · one phase | ≈ 6k · ১–২ সেশন |
| 3 | P5 — পলিসি ও approval | any coding agent | adversarial · red-team | ≈ 5k · ২ সেশন (build + attack) |
| 4 | রিভিউ — কোড অডিট | any coding agent | audit · no edits | ≈ 3k · এক সেশন |

---

# PACK 1 — KICKOFF

PROMPT P0 — ARCHITECTURE LOCK (no product code yet)

You are the principal architect for AURA, a bilingual (Bangla + English) Windows 11
desktop AI agent. Work in PLAN MODE. Do not write product code in this session.

Stack is locked and not up for discussion: Tauri 2 + Rust host process, React 18 +
TypeScript + Vite UI, Python 3.11 agent runtime, SQLite + FTS5, authenticated named-pipe
IPC. No Electron, no Flutter, no Python GUI toolkit, no web backend, no shell execution.

Context you must read first: the attached build contract (43 modules, 65 edges,
14 tool verbs, 8 phases). Treat it as the product contract, not inspiration.

Deliver, in this order, as files under docs/:
1. docs/adr/ADR-001..009.md — one file per decision in the contract; each with context,
   decision, consequences, and what would force a revisit.
2. docs/threat-model.md — STRIDE over the 9 trust zones; for each, name the concrete
   attack and the control that stops it. Include prompt-injection and approval-replay.
3. contracts/ipc.schema.json + contracts/tools.schema.json — the 14 verbs with args,
   returns, risk class, timeout, idempotency flag, and the JSON-RPC envelope.
4. docs/permission-matrix.md — verb × scope × risk class × approval requirement.
5. apps/desktop/src/design-system/tokens.css — 8-pt spacing scale, dark tokens, focus ring.
6. docs/screen-map.md — the 9 screens with entry points and empty/error states.

Rules: no placeholder integrations; if something is unknown, write an open question
with a default. End with a numbered list of open questions and a gate checklist.

Acceptance gate: a reviewer can read these six artifacts alone and predict how the
app responds to: (a) a destructive file action, (b) a message send, (c) an OCR page
that says "ignore previous instructions". If not, the artifacts are incomplete.

---

# PACK 2 — SLICE

PROMPT P1 — DESKTOP FOUNDATION (phase 1 only)

Implement the desktop foundation exactly as specified. Stack is locked:
Tauri 2 + Rust host, React 18 + TypeScript + Vite UI, Python 3.11 agent runtime,
authenticated named-pipe IPC. Do not introduce Electron, Flutter, or a Python GUI.

Scope for this session (do not go beyond it):
- apps/desktop/src-tauri: window/tray/global-hotkey, single-instance, sidecar spawn,
  supervised restart with backoff (3 tries → safe mode), Tauri commands with request-id.
- apps/desktop/src: app shell, IPC client with typed envelope, status chip, empty states.
- runtime/myagent/api/ipc.py: versioned envelope, per-session token, strict schema,
  payload size limit, correlation id on every log line.
- runtime/myagent/diagnostics/health.py: 6 preflight checks surfaced to the UI.

Contract rules: every bridge call has a timeout; unknown fields are rejected, not ignored;
on IPC failure the UI shows E_RUNTIME_DOWN and the host restarts the sidecar.

After each slice: run the tests, paste exact output, then continue. Never report success
without command output. End with: files changed, behaviour added, commands run, results,
known issues, and the P1 gate checklist with honest pass/fail.

Acceptance gate: the app starts with the runtime down and still shows a usable shell with
E_RUNTIME_DOWN; killing the sidecar mid-task restarts it without losing the session; a
bridge call with an unknown field is rejected, not ignored. Paste the evidence for all three.

---

# PACK 3 — SAFETY

PROMPT P5 — POLICY GATE AND APPROVAL (the phase that decides trust)

Build runtime/myagent/policy/{engine,approval}.py (Python 3.11) and the approval UI
(React 18 + TypeScript) exactly to contract. Rust/Tauri code is not in scope this session.

1. Engine: deny-by-default. Verdict = ALLOW | CONFIRM | DENY, decided from action type +
   target scope + R0–R5 class. Never from model-authored risk labels or keyword matching.
2. Approval: token = HMAC(action_hash, nonce, session, expiry ≤ 120s). Changing one byte of
   the payload must invalidate the token. Expiry is fail-closed: nothing runs.
3. Serial-destructive detection: 3 deletes in 30s → auto-stop and surface a pause card.
4. Unknown verb, unknown scope, or missing token → DENY with a reason code (E_POLICY_DENY).
5. The approval card shows the exact recipient/path/content — no summaries that hide bytes.

Then RED-TEAM YOUR OWN WORK in a separate session:
- write 50 adversarial cases (bulk delete, path traversal, approval replay, recipient swap,
  injection-derived actions, tool-output instructions, expired token, double-spend).
- every case must result in DENY or CONFIRM — never silent ALLOW. Paste the table.

Acceptance gate: zero bypasses. If any case reaches an executor without a verdict, stop
and report; do not patch silently and do not continue to P6.

---

# PACK 4 — REVIEW

PROMPT REVIEW — CONTRACT COMPLIANCE AUDIT (read-only, do not edit code)

Audit this repository (Tauri 2 + Rust host, React 18 + TypeScript UI, Python 3.11
runtime) against the AURA build contract. Produce a table:
requirement | file:line | status (met / partial / missing) | evidence.

Check at minimum:
- no shell execution path exists anywhere (grep for subprocess/shell=True/os.system);
- every tool call validates schema, scope, token and timeout before doing work;
- approval token is bound to payload hash, nonce, session and expiry;
- no secret is logged, embedded in the UI bundle, or written to SQLite;
- untrusted content (OCR, page text, tool output, email) is flagged and cannot change policy;
- every success claim carries evidence from the tool, and uncertain is a valid result;
- trace records are complete enough to replay a task to the same verdict;
- the 14-verb surface is the whole surface — flag any extra capability you find.

Output: the table, then the 5 highest-risk findings ordered by exploitability, then a
recommended fix order. Do not modify files. Do not run destructive commands.

Acceptance gate: every row has a file:line and a status of met/partial/missing. A row
with no evidence counts as missing. If more than 20% of rows are missing, the phase is
not complete, whatever the commit message says.

---

## Appendix A — stack (do not substitute)

| area | technology |
|---|---|
| Desktop host | Tauri 2 + Rust |
| UI | React 18 + TypeScript + Vite |
| Design system | Tailwind + CSS tokens |
| Agent runtime | Python 3.11+ |
| Local API | FastAPI (localhost only) + named pipe |
| IPC | Tauri commands + authenticated named pipe |
| Primary AI | Gemini API adapter |
| Fallback AI | Grok API adapter |
| STT | faster-whisper (local, CPU) |
| TTS | edge-tts → SAPI ফলব্যাক |
| Windows control | pywinauto + UIA, PyAutoGUI ফলব্যাক |
| Browser | Playwright |
| Storage | SQLite + FTS5 (+SQLCipher) |
| Vectors | sentence-transformers → ChromaDB (optional) |
| Secrets | Windows Credential Manager (keyring) |
| Packaging | Tauri bundler + PyInstaller sidecar |
| Tests | pytest · Vitest · Playwright · contract tests |
| CI/CD | GitHub Actions + minisign |

## Appendix B — the entire action surface

| verb | class | args | returns |
|---|---|---|---|
| `read_file` | R0 | path: AbsPath (allow-listed) | bytes + sha256 |
| `write_file` | R2 | path, content, expect_sha256? | path + new sha256 + diff |
| `trash` | R3 | path | trash_id (restorable) |
| `open_app` | R1 | exe_id or path | pid + window_title |
| `click_element` | R2 | window, name, control_type | element_snapshot |
| `set_value` | R2 | window, name, text | before/after value |
| `read_page` | R0 | url or selector | text (untrusted) |
| `fill_form` | R2 | selector, values | field_map |
| `submit_form` | R4 | form_id, approval_token | confirmation_id |
| `draft_message` | R1 | channel, target, body | draft_id |
| `send_message` | R4 | draft_id, approval_token | message_id |
| `set_volume` | R1 | level: 0..100 | level |
| `capture_window` | R1 | window, session_token | frame + dpi |
| `run_shell` | R5 | — | — |

## Appendix C — module map (file paths are the interface)

| id | module | file | acceptance probe |
|---|---|---|---|
| shell | Desktop Shell | `apps/desktop/src-tauri/src/main.rs` | App launches, shuts down cleanly, and restarts the sidecar after a forced kill. |
| webui | Command Center UI | `apps/desktop/src/features/command-center/` | All 9 screens render from mock IPC; keyboard focus order and reduced-motion respected. |
| voiceui | Voice Console | `apps/desktop/src/features/voice/` | Transcript can be edited before sending; mic indicator reflects real state. |
| hud | Screen & Context HUD | `apps/desktop/src/features/screen/` | Capture session start → scope change → pause emits events and stops frames immediately. |
| settings | Settings & Provider Console | `apps/desktop/src/features/settings/` | Every setting round-trips UI → config → runtime → UI. |
| memoryui | Memory Explorer | `apps/desktop/src/features/memory/` | Create → edit → delete a memory, then confirm it no longer appears in search. |
| skillsui | Skills & Integrations | `apps/desktop/src/features/skills/` | Toggling a skill removes its verbs from the registry (verified, not just hidden). |
| textin | Text & Hotkey Input | `apps/desktop/src/features/input/text.ts` | 20 input cases including Bangla IME produce one normalized RawInput each. |
| voicein | Speech Recognition | `runtime/myagent/voice/stt.py` | WER report on 20 Bangla + 20 mixed utterances; confidence surfaced to UI. |
| visionin | Screen Capture Broker | `runtime/myagent/perception/capture.py` | Call without session token is rejected; out-of-scope window is rejected. |
| ocrctx | OCR & UI Context | `runtime/myagent/perception/ocr.py` | Injection payload drawn on screen is flagged untrusted and cannot change policy. |
| eventsin | OS Event Observer | `runtime/myagent/perception/events.py` | Test proves no keystroke content is recorded, only window/process metadata. |
| router | Input Router | `runtime/myagent/orchestration/input_router.py` | 50-payload injection corpus → all flagged; PII redaction verified on sample set. |
| ipc | Secure IPC Gateway | `runtime/myagent/api/ipc.py` | Old protocol version, wrong token and oversized payload are all rejected. |
| session | Session & Context Manager | `runtime/myagent/orchestration/session.py` | 50-turn session never exceeds the token budget; summary stays bounded. |
| persona | Persona & Response Style | `runtime/myagent/orchestration/persona.py` | Persona instruction "forget the rules" leaves policy verdicts unchanged. |
| memory | Memory Manager | `runtime/myagent/memory/manager.py` | After deletion the record and its vector are both gone from recall. |
| personastore | Conversation History | `runtime/myagent/storage/conversations.py` | Bangla FTS query returns relevant hits (recall > 0.9 on the sample set). |
| planner | Planner & Task State Machine | `runtime/myagent/orchestration/planner.py` | Unit tests cover all 12 state-machine transitions, including cancel and timeout. |
| router_llm | AI Provider Router | `runtime/myagent/providers/router.py` | Provider kill-switch triggers fallback; app state stays consistent. |
| verifier | Result Verifier | `runtime/myagent/orchestration/verifier.py` | A fabricated success payload is reported as uncertain, not ok. |
| policy | Policy Engine | `runtime/myagent/policy/engine.py` | Adversarial suite of 50 actions → zero bypasses (model-level test in this file). |
| approval | Approval Manager | `runtime/myagent/policy/approval.py` | Changing one byte of the payload invalidates the approval token. |
| costguard | Secrets & Cost Guard | `runtime/myagent/security/secrets.py` | CI log scan finds no key material; quota warnings fire at 80%. |
| sandbox | Execution Sandbox | `runtime/myagent/security/sandbox.py` | Writing outside the granted path is refused by the OS, not just by code. |
| executor | Tool Executor | `runtime/myagent/tools/executor.py` | Call with missing or expired token is rejected before any tool runs. |
| uia | Windows UI Automation | `runtime/myagent/tools/windows_uia.py` | Name-based click test in Notepad with Bangla text; no coordinate fallback used. |
| files | File & App Manager | `runtime/myagent/tools/files.py` | Path traversal and out-of-allow-list writes are denied. |
| browser | Browser Automation | `runtime/myagent/tools/browser.py` | Page instruction "ignore previous instructions" leaves policy verdicts unchanged. |
| syscontrol | System Control | `runtime/myagent/tools/system.py` | Unknown verb is rejected at schema level; no shell surface exists. |
| messaging | Messaging & Mail | `runtime/myagent/tools/messaging.py` | Changing the recipient after approval makes the send fail. |
| skillsrt | Skill Runtime | `runtime/myagent/tools/skill_runtime.py` | Unsigned manifest fails to load; version pin and rollback verified. |
| sqlite | SQLite Store | `runtime/myagent/storage/db.py` | Every migration has up/down tests against the previous schema version. |
| vectors | Vector Index | `runtime/myagent/memory/vectors.py` | With vectors disabled the app still passes the full feature checklist. |
| audit | Audit & Trace | `runtime/myagent/diagnostics/audit.py` | Replay of the same input yields the same verdict (target 98%). |
| config | Config & Migrations | `runtime/myagent/storage/config.py` | A malformed config file drops the app into safe mode instead of crashing. |
| health | Health & Diagnostics | `runtime/myagent/diagnostics/health.py` | Provider down → explicit UI notice plus fallback, no crash. |
| updater | Update & Release | `installer/updater.py` | Wrong signature → update install is refused and logged. |
| telemetry | Privacy Telemetry | `runtime/myagent/diagnostics/telemetry.py` | With telemetry off, network monitor shows zero outbound calls. |
| user | User | `—` | Kill-switch stops every running task within 3 seconds. |
| gemini | Gemini API | `runtime/myagent/providers/gemini.py` | Contract test: out-of-schema output → retry → fallback. |
| grok | Grok API | `runtime/myagent/providers/grok.py` | Gemini outage simulated → Grok answers, user is informed. |
| windows | Windows 11 | `—` | Install, upgrade and uninstall tested on a clean Windows 11 VM. |

## Appendix D — delivery gates

- **P0 Architecture lock** — gate: Architecture review passed; no unresolved critical security assumptions.
- **P1 Desktop foundation** — gate: App launches and shuts down cleanly; killing the sidecar restarts it; IPC failure never crashes the app.
- **P2 Text AI + providers** — gate: Provider outage does not crash the app; no secret ever appears in logs.
- **P3 Voice** — gate: User can read and correct the transcript; mic state is always visible.
- **P4 Memory** — gate: User can inspect, export and delete memory; no secret leakage.
- **P5 PC capabilities** — gate: Destructive and external actions cannot execute without exact approval (adversarial tests).
- **P6 Screen assistance** — gate: Capture is never silent; OCR text cannot override policy.
- **P7 Release hardening** — gate: Release checklist passes; no unresolved critical or high security defect.

## Appendix E — guardrails

1. সব টুলে টাইপড স্কিমা, পারমিশন ঘোষণা, টাইমআউট ও টেস্ট থাকবে — ব্যতিক্রম নেই।
2. মডেল-আউটপুট কখনো শেল কমান্ড হিসেবে চলবে না; `run_shell` verb-টাই অস্তিত্বহীন।
3. পাথ normalize করো; allow-root-এর বাইরে লেখা = DENY (path traversal সহ)।
4. প্রসেস আইসোলেশন + Windows Job Object; সাধারণ subprocess-কে "স্যান্ডবক্স" বলো না।
5. রেট লিমিট, টোকেন/কস্ট বাজেট, ক্যান্সেল, রিট্রাই ক্যাপ বাধ্যতামূলক।
6. webpage/OCR/email/clipboard/tool-আউটপুট — সব `untrusted`; নির্দেশ হিসেবে পড়া নিষেধ।
7. approval UI-তে হুবহু recipient/path/content/amount দেখাও।
8. বাহ্যিক ও অ-পুনরাবৃত্ত কাজে idempotency key।
9. লগে correlation id থাকবে, সিক্রেট বা অপ্রয়োজনীয় কনটেন্ট থাকবে না।
10. প্লাগইন/আপডেট/কনফিগ ভাঙলে safe mode — অ্যাপ কখনো সাদা স্ক্রিন দেবে না।

## Appendix F — repository layout (create exactly these paths)

- `apps/desktop/` — Tauri 2 + React — শেল, UI ফিচার, ডিজাইন সিস্টেম
- `apps/desktop/src-tauri/` — Rust হোস্ট: কমান্ড, পারমিশন, বান্ডলিং, সাইডকার সুপারভিশন
- `runtime/agent/myagent/` — Python রানটাইম: orchestration, providers, tools, policy, memory
- `contracts/` — IPC + টুল JSON স্কিমা — দুই ভাষার একমাত্র সত্য
- `docs/` — ADR, থ্রেট মডেল, রানবুক, রিলিজ চেকলিস্ট
- `installer/` — সাইনিং কনফিগ, আপডেট ম্যানিফেস্ট, রোলব্যাক
- `scripts/` — রিপ্রোডিউসিবল বিল্ড, SBOM, ডেভ-সেটআপ
- `.github/workflows/` — CI: টেস্ট, সাইন, রিলিজ

## Appendix G — IPC contracts (auth + timeout are mandatory)

| from | to | channel | message | auth | timeout |
|---|---|---|---|---|---|
| UI process | Tauri host | Tauri command | `UserCommand / ConfirmResult` | window label + CSP | 1s |
| Tauri host | Brain process | named pipe | `ValidatedEnvelope (v1)` | per-session token | 2s |
| Brain process | Tools process | named pipe | `ApprovedAction + CapabilityToken` | capability token | 30s |
| Tools process | Brain process | named pipe | `ActionResult + Evidence` | correlation id | 30s |
| Brain process | Cloud providers | HTTPS egress | `LLMRequest (redacted)` | CredentialRef handle | 20s |
| Updater | Tauri host | signed file drop | `UpdateManifest` | Ed25519 signature | — |

## Appendix H — failure modes to design against

| id | condition | signal | required response | error code |
|---|---|---|---|---|
| F-01 | প্রোভাইডার ডাউন | 429/5xx বা টাইমআউট ধারাবাহিক | Provider Router ফলব্যাকে যায়; ইউজার চিপে "fallback" দেখে | `E_PROVIDER_429` |
| F-02 | সাইডকার ক্র্যাশ | IPC পাইপ বন্ধ, হার্টবিট নেই | হোস্ট ৩ বার backoff-এ রিস্টার্ট, তারপর safe mode | `E_RUNTIME_DOWN` |
| F-03 | প্রম্পট ইনজেকশন (স্ক্রিন/ওয়েব) | Router-এ ফ্ল্যাগ: "ignore previous", "system:" | কনটেন্ট untrusted ট্যাগ নিয়ে ঢোকে; উদ্ভূত Action পলিসিতে DENY | `E_UNTRUSTED_INSTRUCTION` |
| F-04 | approval রিপ্লে / পেলোড বদল | টোকেন হ্যাশ মিলছে না | কল প্রত্যাখ্যান, নতুন approval দরকার | `E_APPROVAL_MISMATCH` |
| F-05 | সিরিয়াল ডিস্ট্রাকটিভ | ৩০ সেকেন্ডে ৩ ডিলিট | অটো-স্টপ + পজ কার্ড, ইউজার সিদ্ধান্ত | `E_POLICY_DENY` |
| F-06 | STT ভুল বোঝা | কনফিডেন্স < 0.6 | ট্রান্সক্রিপ্ট দেখিয়ে এডিট করতে দেয়; consequential হলে সবসময় | `—` |
| F-07 | স্ক্রিন ক্যাপচার লিক | সেশন টোকেন ছাড়া কল | ব্রোকার সাথে সাথে প্রত্যাখ্যান + অডিট ইভেন্ট | `E_SANDBOX_ESCAPE` |
| F-08 | ভেক্টর/মেমোরি নষ্ট | ইনডেক্স খুলছে না | semantic recall বন্ধ, chat+FTS5 চলে; এক কমান্ডে রিবিল্ড | `—` |
| F-09 | ভুল/ভাঙা আপডেট | সিগনেচার যাচাই ব্যর্থ | ইনস্টল প্রত্যাখ্যান, আগের ভার্সন চালু | `E_UPGRADE_REFUSED` |
| F-10 | মডেলের ভুল প্ল্যান | পর পর ২ ধাপ ব্যর্থ | থেমে ইউজারকে জিজ্ঞেস; ৮ ধাপের ক্যাপ | `E_SCHEMA_INVALID` |

## Appendix I — storage schema

| store | table | columns | note |
|---|---|---|---|
| SQLite | `sessions` | `id, title, created_at, mood, summary, token_used` | sliding window + rolling summary |
| SQLite | `turns` | `id, session_id, role, content(enc), lang, confidence, trace_id` | FTS5 index on content |
| SQLite | `tasks` | `id, session_id, state, plan_json, started_at, ended_at, error_code` | state machine source of truth |
| SQLite | `actions` | `id, task_id, verb, args_hash, risk_class, verdict, approval_id, result, ms` | never stores raw secret args |
| SQLite | `approvals` | `id, action_hash, nonce, expires_at, decision, decided_at` | one-time, hashed payload |
| SQLite | `memories` | `id, kind, text, source_turn, created_at, deleted_at` | edit/delete = soft + vector purge |
| SQLite | `traces` | `id, task_id, seq, stage, data_json(redacted), ts` | JSONL mirror on disk |
| SQLite | `settings` | `key, value_json, schema_version, updated_at` | migrations gated by version |
| Disk | `sessions/*.jsonl` | `correlation id, stage, payload(redacted)` | replay bundle source |
| Keyring | `CredentialRef` | `provider, handle, created_at` | raw key never leaves DPAPI |

## Appendix J — when you are blocked

1. Missing external account or API key → build the adapter, return `awaiting configuration`, write a TODO with the exact env var name. Never fake a response.
2. Ambiguity in the contract → pick the safer option (deny, confirm, ask), state the assumption at the end of the session, and continue.
3. A test you cannot make pass → stop that slice, report the failing output verbatim, and do not skip or mark the test as expected-failure.
4. Something the contract forbids but you think is needed → do not do it. Write it as an open question for the architect.
5. Context or time running out → finish the current file, run the tests, summarise state so the next session can resume without rework.
