# AURA v7.4 — Security Audit Report (2026-12-19)

**Scope:** policy engine, approval system, credential handling, IPC boundary,
voice boundary, file/network tooling, dependency surface. Evidence: the audit
script (88 checks), policy/approval test suites, and code inspection cited per
finding.

## 1. Risk model (as enforced in code)

| Class | Verbs (examples) | Gate |
|---|---|---|
| R0 read-only | read_file, read_page, get_volume, get_system_status, search_web, get_latest_news, search_contact, list_browser_tabs, get_weather | auto |
| R1 reversible act | open_app, open_url, draft_message, set_volume, set_mute, adjust_volume, play_youtube, capture_window, focus_window, move_window, scroll, open_windows_settings, take_screenshot | auto |
| R2 state change | write_file, click_element, set_value, fill_form, close_window, type_keys, click_at, set_wifi_state, set_bluetooth_state, record_screen, explain_screenshot | **approval card** |
| R4 external effect | submit_form, send_message | **approval card** |
| R5 arbitrary exec | run_shell | **DENY — no approval can unlock it** |

Generated from `review_assets/AURA_v7_model.json` (37 verbs) by
`agent/gen_contracts.py`; `audit.sh` verifies model↔contract equality on every
run. `explain_screenshot` (v7.4) is R2 because **pixels leave the machine**.

## 2. Verified invariants (tests + audit checks)

1. **One decision function.** All tool risk decisions flow through
   `policy.policy.decide`; the executor's `execute()` re-checks before running.
2. **Approval tokens:** minted per exact (verb,args), constant-time comparison,
   fail-closed expiry, one-shot (replay rejected) — audit checks + approval
   tests.
3. **`run_shell` is uncallable** — no handler in `TOOLS`; the plan gate cancels
   with `E_POLICY_DENY` and offers no card (`smoke_e2e` evidence).
4. **Untrusted sources cannot author R2+.** Page text, OCR text, and voice
   tool calls (`handle_tool_invoke` uses `untrusted_source=True`) are refused
   at R2+ with a spoken/typed reason; a page's words never become a plan.
5. **Credential boundary (voice).** The long Gemini key lives only in the OS
   credential store (`provider_credentials.rs`, keyring); the webview receives
   a **one-use, short-lived token whose complete Live setup is locked** by
   Google's auth-token service (`voice.rs`; Rust tests pin `uses:1`,
   `fieldMask:""`). The webview never sees the key.
6. **File containment.** Screenshots/recordings write only under AURA_HOME;
   `explain_screenshot` accepts only `.png` under AURA_HOME (exfiltration via
   the vision provider is structurally blocked — `test_v74`); trash is
   restorable; path allow-lists for read/write.
7. **No shell execution primitives.** `audit.sh` rejects `os.system`,
   `os.popen`, `shell=True`, raw `exec(`; `subprocess.Popen` must declare
   `shell=False`.
8. **Secret hygiene.** No keys in source/logs/frontend state (audit scan +
   redaction tests; deny-list covers `google_api_key` in config writes).
9. **Network discipline.** Web fetches are scheme-checked (http/https only,
   `file:`/`javascript:` rejected); provider errors are sanitised (never echo
   upstream bodies); size caps on provider responses.
10. **Dependency surface.** `npm audit` 0 vulnerabilities; Python deps pinned
    in `requirements.lock` (incl. `imageio-ffmpeg==0.8.2`, `pillow==13.0.0`);
    SBOM regenerated on import changes (`SBOM.json`, test-enforced).

## 3. Voice-to-tool design review (the P0 about to be built)

The planned wiring — function declarations inside the **same locked token
setup**, `toolCall` frames forwarded to IPC `ToolInvoke`, execution through
`handle_tool_invoke` — **preserves** the boundary:

- The tool surface is fixed at token-mint time by the trusted Rust host to the
  curated R0/R1 voice allow-list; the webview cannot widen it (setup locked).
- Even a prompt-injected audio stream can only reach R0/R1 verbs; R2/R4 need
  a visible approval card (typed/chat flow) and `run_shell` remains deny.
- Every call re-enters the contract check + policy gate; failures return
  `ok:false` to be spoken honestly.

Residual risks (accepted, documented): R1 `open_url` from voice can open a
URL the speaker names (phishing surface) — mitigated by scheme checks + the
fact that the same verb is already auto-allowed in chat; rate/volume of calls
is bounded by the session and the plan step cap.

## 4. Findings

| ID | Severity | Finding | Action |
|---|---|---|---|
| SEC-001 | HIGH (feature gap, not a leak) | Packaged voice tool-free (`tools: []`) | Build P0 as designed above; do not weaken any gate to do it |
| SEC-002 | LOW | `explain_screenshot` sends pixels to a third-party model | R2 card names exactly what happens; docs + UI copy must keep saying so |
| SEC-003 | LOW | Recording persists to disk unencrypted | AURA_HOME local-only, bounded, approval-gated; acceptable for v7.4 |
| SEC-004 | INFO | Update signing chain not exercised end-to-end | `sign_update.py` present; laptop acceptance checklist item |

## 5. What this audit did NOT find

No credential leakage paths, no path-traversal holes in file verbs, no
approval-replay vectors, no untrusted-plan-author vectors, no shell execution
path, no dependency CVEs at scan time.
