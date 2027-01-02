# AURA — build status

Last updated: 2027-01-02 · v13.26.47 · every number below is reproducible with the
commands in `README.md`.

## Current state

- **Installed product:** the GitHub `windows-msi-latest` release carries v13.26.46 EXE/MSI (CI-verified:
  frozen-runtime self-test, silent install + uninstall, version-rollback e2e).
  Source is at v13.26.47 — the 2027-01-02 HP-log fix round below; its installer
  awaits the user's go-ahead.
- **Desktop app:** Gen-1 UI on the AURA engine — chat, Providers settings (Gemini / Groq /
  OpenRouter with live model chips), Voice, Memory, Soul, Skills & tools, System Status,
  Logs & Diagnostics. 338 vitest tests / 45 files, `tsc --noEmit` clean.
- **Runtime:** 87 verbs — 77 ALLOW / 9 CONFIRM / 1 DENY (`run_shell`), DB schema v8, generated
  from `agent/aura_model.json`; 43 IPC ops; deny-by-default policy engine (HMAC-bound
  approval tokens, 120 s, single-use); offline local intents (Bangla + English);
  OpenRouter-first web research with a keyless four-index race (DuckDuckGo/Bing/Mojeek/Wikipedia) fallback;
  CDP browser layer Phase A (attach-only): rendered `read_page` + working
  `fill_form`/`submit_form` when a loopback debugging Chromium answers,
  HTTP/UIA behaviour unchanged otherwise — launch-with-consent is the next step; encrypted consented memory
  (DB schema v8, sealed embeddings); self-healing sidecar. Provider chain: the user's
  OpenAI-compatible endpoints (Gemini / Groq / OpenRouter) then native Gemini — the xAI
  Grok adapter was removed in v13.25.11 (architecture correction; no xAI dependency).
  1452 pytest passed, 21 skipped
  (Windows-only prerequisites).
- **Voice:** Gemini Live with one-use locked tokens and REAL microphone measurement
  (PCM RMS at the source; nothing simulated). Utterance boundaries come from local
  endpointing on measured PCM. Transcript↔audio correlation (v13.25.11): Gemini
  transcripts carry `{text}` and no utterance ID, so identity can never be PROVEN from
  the wire. Finals arrive in spoken order over the single ordered stream and muted
  audio never enters the completed queue, so the OLDEST unconsumed completed segment
  FIFO-matches each final (`matched_inferred_order` — inferred, never proven; live
  audio is never eligible; rate plausibility may only reject). Measured features
  (energy / variation / peak / chars-per-second rate / in-segment silence) then fuse
  with the text reading in the runtime (audio contributes an arousal band that
  re-weights text candidates — it never invents an emotion). No plausible owner →
  text-only with feature keys ABSENT. Pitch/F0 remains unavailable (no pitch tracker
  exists). System Status counters: completed / matched / text-only / pending /
  attach-refused / expired / duplicates. 82 curated voice tools (every non-DENY verb; the R5 DENY
  verb is never declared).
- **Permissions (smart scope, v13.25.3 → v13.25.10):** nine verbs park for an Allow/Deny
  confirmation — `trash`, `send_message`, `submit_form`, `empty_recycle_bin`,
  `shutdown_pc`, `move_file`, `rename_file`, `copy_file`, `zip_folder` (voice banner and
  chat card alike; cancel / reject / timeout = nothing runs). Additionally `write_file`
  and `edit_spreadsheet` confirm CONDITIONALLY in `policy.decide`: creating a new file
  is instant, overwriting a file AURA has never written asks first, and re-writing
  AURA's own known file (actions ledger) is instant again — the executor re-decides
  with the same rule, so a direct backend call cannot bypass it. The banner names the
  exact target (overwrite + size / move source→destination / delete / send) derived
  from the pending payload, and `handle_confirm` fails closed if that target changed
  since the banner. `run_shell` stays DENY. Ordinary Chrome / YouTube / search /
  volume actions remain instant. Known-file recognition (v13.25.11): the audit ledger
  had been storing Python `repr` while readers expected JSON, so AURA-created files
  were never recognized — one standardized JSON contract now serves every writer and
  reader (legacy rows read back safely; corrupt rows skipped, never trusted).
- **Computer Use Engine (v13.12, upgraded v13.17):** five verbs — `capture_screen`,
  `analyze_screen` (local OCR + UIA + Set-of-Marks numbered overlay from UIA rects —
  pixels never leave the machine), `find_ui_element` (exact UIA rect or an honest
  `found:false`; AutomationId fallback), `click_ui_element` (wait-until-enabled →
  scroll into view → UIA Invoke pattern → physical click → vision-ladder fallback;
  ALLOW class — runs directly on the user's directive; confirmation applies only to
  the five CONFIRM verbs above), `verify_action` (re-read the screen;
  `checked:false` is never a pass).
  Window verbs: `set_window_state` (minimize/maximize/restore, HWND-verified),
  `close_window` (WM_CLOSE + verified; "current window" skips AURA's own windows,
  v13.26.26), `close_browser_tab` (select + Ctrl+W in the user's Chrome),
  `new_browser_tab` (Ctrl+T with UIA tab-count read-back), `double_click` (one
  vision locate, two rapid presses — a real OS double-click).
- **Browser:** web links and YouTube always open in Chrome (user directive; the system
  default browser is used only when Chrome is absent), brought to the foreground with a
  browser-class activation fallback; `play_youtube` resolves the top hit directly so
  playback starts without a manual click.

## v13.26.47 — HP log 2027-01-02 fixes: MCP failure breaker + named errors, search relevance guard, vision breaker, window poll/enumeration (2027-01-02)

Built from the v13.26.46 HP session log (16:08–16:36). Source-only until
the user says build. What the log proved, good and bad:

- **Voice gate works.** Owner scores 0.55–0.88 vs others 0.15–0.26 across
  ~35 verifies — the 0.55/0.42 thresholds separate cleanly on HP.
  Enrollment (5 samples) and fail-closed behavior all behaved.
- **MCP auto-search engaged but the DuckDuckGo server itself is blocked:**
  every call returned isError "Failed to get the VQD" (DDG bot-protection
  for this IP — reproduced against the real npx server). Two code fixes:
  the fallback warning now NAMES the failure (was a blind "died mid-call"),
  and a search tool failing twice running is sidelined by a breaker
  (reset on reconnect/success) instead of being re-selected per search.
- **Bing junk, root-caused:** a degraded page has no results list, so the
  fallback harvested module headings (TLauncher/File Explorer for bitcoin
  queries) and the first-rows-win race crowned them. The whole-page
  fallback is removed, and the race now discards row sets with no query
  overlap — Mojeek/Wikipedia/DDG get their honest turn instead.
- **Vision fail-fast:** with all providers dead (402/429), screen clicks
  burned 35–104 s re-trying the chain per rung. A per-provider circuit
  breaker (402/model-blind 600 s, 429 60 s, other 30 s) + 35 s describe
  budget turns dead vision into an instant error + OCR fallback.
- **Windows:** open_app's 8 s activation budget was capped at ~0.3 s by
  the retry count (polls vs tries conflated) — activation now polls to
  the deadline. windows_input enumerated via pygetwindow, which returned
  [] inside the frozen sidecar while ctypes enumeration worked — it now
  rides WindowManager like everything else. `systemsettings` token maps
  to the "Settings" title.
- **Smaller:** executor anchoring scoped to FILE/DEST verbs (open_folder
  "Documents" no longer becomes Documents/Documents; bare folder names
  map to the real folders); memory extraction single-flight (6 concurrent
  dead-chain runs in 3 s → 1); mcp_resource resolves an unknown server ref
  to the only configured server (or lists them), instead of dying on
  'default'.
- **Audit round 2 (user audit of the 2027-01-02 log; evidence-graded —
  provider-quota failures are upstream, retry/reporting defects were ours):**
  the TEXT chain now shares the vision cooldown breaker (AI-01: a 429'd
  provider is skipped instantly on the next `complete()`, success clears
  it); `locate()` falls through to literal OCR word boxes when cloud
  vision raises ProviderError (V-02 — dead providers no longer abort the
  ladder; malformed replies from a live model still fail loudly, pinned);
  window verbs carry top-level `stages` + `stage_status` (W-01: launched /
  detected / visible / restored / foregrounded / verified, never collapsed
  into ok); search relevance ignores generic tokens ("today" alone no
  longer qualifies CalendarDate-style junk for a weather query, M-03);
  extraction backoff cap 600s→300s (MEM-01 partial — a fully offline
  extractor is NOT built; extraction still needs one live provider);
  Brave Search added to the MCP catalog with its `$secret:BRAVE_API_KEY`
  reference prefilled (the keyed-search answer to the DDG VQD block).
  CDP-01 needed no code: endpoint-missing already degrades to the honest
  HTTP tab listing (proven working in the log). HP-side, still yours:
  provider credits/keys (OpenRouter 402, Gemini/OpenAI-compat 429) and a
  Brave API key (or the DDG block lifting) for MCP search success.
- No contract change (87 verbs / 86 voice / 43 IPC ops). Gates: pytest
  1452 passed / 21 skipped.

## v13.26.46 — Field-log fix round: Bing parser, MCP auto-search engage, provider diagnostics + extraction backoff, file-scope edges (2027-01-01)

Built from two HP session logs (v13.26.43 + v13.26.45). Source-only until
the user says build.

- **Bing HTML results no longer return junk.** The parser demanded
  `class="b_algo"` exactly; when Bing added classes it matched nothing and
  the loose any-`<h2>` fallback harvested unrelated page modules
  ("Bitcoin price update" answered with Google Help / ChatGPT titles).
  Parsing is now sliced per b_algo block start (extra classes and nested
  `<li>` tolerated), the fallback is scoped to the results list, and
  Bing `ck/a` + news `apiclick` redirectors unwrap to the real article
  URL (excerpt fetches were dying on the redirector itself).
- **Automatic MCP search actually engages.** It never did on the HP: the
  DuckDuckGo tool (`duckduckgo_web_search` / `search`) matched no
  read-prefix, classified CONFIRM, and was filtered out — silently.
  Search-shaped tools are now classified reads (web_search category or
  `_search`/`search`/`duckduckgo` name shape), action-word tokens
  (delete/send/write/…) veto every name heuristic (`search_and_delete`
  included), and the executor logs WHY when routing declines.
- **Provider failures keep their cause.** The error sanitizer's exact
  allow-list collapsed classified reasons to a bare "unavailable", and
  the Gemini transport sites dropped the cause entirely. Classified
  reasons (DNS/SSL/timeout/refused/…) and HTTP-status detail now survive
  sanitizing; URL/key-shaped text still collapses. The planner prompt
  also says get_weather ONCE — the model was re-searching the same
  forecast behind it (wasted calls, junk rows).
- **Memory extraction backs off.** During a provider outage every user
  line re-ran the full chain and logged a WARNING (13 in one short HP
  session, ~35 in the next). Failures now cool down 30 s → doubling →
  10 min cap, reset by any success.
- **File writes stop dying on scope.** Relative paths ("report.docx")
  anchored at the sidecar cwd and failed E_SCOPE_DENIED repeatedly; the
  executor now anchors them under ~/Documents before the gate (home
  itself stays unallowlisted — ~/.aura must stay unwritable). OneDrive-
  synced Documents/Desktop/Downloads join the allow-roots when present,
  and the denial message names the allowed folders so the planner can
  correct itself.
- **Audit round 2 (deep audit of v13.26.45 main) folded in before shipping.**
  Voice auth fail-open closed: a corrupt/unreadable voiceprint now verdicts
  `profile_unavailable` (audio dropped) instead of collapsing into
  `not_enrolled` (audio streamed); profile status carries
  `state`/`profile_corrupt`; VoiceEngine arms the gate on corrupt AND on a
  failed status check (the backend verdict stays authoritative); Settings
  names the damaged state and re-enrollment replaces the file. MCP
  auto-search is category-safe: declared email/files/database tools are
  never auto-selected for web queries (`search_files`/`search_records`
  trap), and web_search-category tools win over name-signal ones. A
  connector dying mid-search now falls back to the builtin once — disconnect
  means builtin instantly, never a failed step. Sidecar stale cleanup is
  PID-scoped (runtime.pid + image re-check); the old image-name `taskkill`
  could kill any aura-runtime.exe on the machine. The legacy Grok/XAI
  credential injection and its keyring account are removed.
- **Known limitations, stated plainly.** No anti-replay/liveness detector:
  a recording of the owner's voice can pass the embedding gate (physical
  microphone control is the current mitigation). Bangla threshold
  calibration still owes HP evidence — 0.55/0.42 stand until measured.
  MCP OAuth browser flow remains unimplemented (honest 401 guidance).
- No contract change (87 verbs / 86 voice / 43 IPC ops). Gates: pytest
  1428 passed / 21 skipped.

## v13.26.45 — Automatic MCP search: generic searches ride the connected MCP search tool, no naming needed (2026-12-31)

User request: "search koro" should not require naming the DuckDuckGo MCP
every time. Now it doesn't:

- **Executor-level automatic routing.** When a connected MCP server offers
  an ALLOW-class search tool (`preferred_search_tool`: web_search category
  or a search/duckduckgo name; deterministic preference order), a generic
  `search_web`/`get_latest_news` step — chat planner or voice alike, both
  land in `Executor.execute` — runs on that MCP tool instead. Args map by
  the tool's own input schema (query/count aliases, required-arg check;
  unmappable → builtin stays). Policy re-judges the MCP verb first: a
  CONFIRM-class search tool is never routed around its approval card.
- **Evidence stays compatible.** The MCP result is normalized back into
  the builtin search shape (`{query, results[]}` — JSON-text, structured,
  and plain-text outputs all handled) so the chat summarizer seam and the
  voice function response work unchanged; the evidence carries `via_mcp`
  + server/tool names, and the runtime log says
  `automatic search preference: search_web -> MCP mcp__...`. Disconnecting
  the MCP server restores the builtin instantly; naming a tool explicitly
  still wins at plan level (.44 prompt rule).
- No contract change (87 verbs / 86 voice / 43 IPC ops). Gates: pytest
  1411 passed / 21 skipped, vitest 338 (unchanged frontend behavior).

## v13.26.44 — Full audit sweep (AUDIT_2026-12-31): real pause/resume, gate serialization, model integrity, MCP list_changed, visible failures (2026-12-31)

- **Task Pause/Resume are real.** PauseTask/ResumeTask ops (contract 41→43):
  pause takes effect at the next step boundary (`_pause_gate` in `_execute`
  and the confirm path waits on the worker thread), resume continues,
  cancel-while-paused stops cleanly — and a cancel during a step now stops
  the REMAINING steps too (they previously ran on into an illegal
  VERIFYING transition). State changes persist to the DB row immediately
  (`_persist_task_state`), so the Tasks page shows them at once; the shim's
  E_NOT_WIRED stub is gone. Dashboard buttons now key on the runtime's RAW
  states (EXECUTING/PAUSED) — the old RUNNING/QUEUED/INTERRUPTED labels
  never occur, so Pause literally never rendered; "Redo uncertain" removed
  (a verification-failed task is terminal with no retained plan — nothing
  honest for it to run). Confirming a since-cancelled task answers honestly
  instead of raising out of the IPC handler.
- **Speaker-gate ordering race fixed.** Verifies now run through a promise
  chain in flush order (utterance 2 can no longer overtake utterance 1 on
  its way to Gemini), a discard/mute bumps a generation counter so queued
  verdicts for discarded audio never forward, and the verify payload is
  capped to a 10 s prefix (full audio still forwards on owner).
- **Voice model integrity.** Exact-size readiness (was ≥ half) + SHA-256 pin
  (`53cab20b…4574b`, from the GitHub API asset digest) checked at download
  and at load; a bad file is deleted and re-download is requested.
- **MCP.** `notifications/tools/list_changed` now refreshes the server's
  tools (stdio reader thread + HTTP SSE, manager re-discovers and
  re-emits); HTTP 401/403 guidance names the OAuth limit and the static
  `$secret:` token-header path. Full OAuth browser flow remains future
  work — stated, not faked.
- **Planner tool choice.** The research guidance now says to use the best
  search tool available (builtin or `mcp__<server>__<tool>`) and that a
  tool/server the user NAMES is mandatory — the field case ("use the
  DuckDuckGo MCP" still ran builtin search) had the prompt naming only
  builtin verbs.
- **Failures are visible.** settingsError/tasksError/visualError store
  fields with page-level notes + retry (Settings banner, Tasks note, Logs
  page retrying note, task-detail error, conversations/conversation-popup
  and EmotionSet errors) — the silent `catch {}` cluster from the audit.
- **Enrollment respects the chosen mic** (Voice settings input device,
  exact constraint with default fallback). The dead `/voice/devices`
  bridge stub enumerates for real now; the shim's misleading
  "not available in this build" device error says what actually failed.
  (Audit correction: the /v1/audio/devices path and input-device capture
  were already real — see AUDIT_2026-12-31.md resolution appendix.)
- Gates: pytest 1400 passed / 21 skipped, vitest 338 passed / 45 files
  (counts unchanged), `tsc --noEmit` clean. Contract: 87 verbs / 86 voice
  tools / 43 IPC ops.

## v13.26.43 — Close-button zombie round two: main close always quits, focus counts only the main window (2026-12-30)

HP field logs (session-2026-12-30_231940.log): after closing the AURA
window, desktop-icon relaunch did NOTHING for 84 minutes (pipe listening
23:19:49, next IPC 00:43:47) while sidecars respawned under a windowless
host. Root cause is the v13.26.41 first cut itself: it kept the app
alive when an overlay was visible, and focus_existing treated a raised
overlay as success — a transparent overlay silently ate every relaunch.

- **Close = quit, always.** Main-window Destroyed now closes the
  pc-overlay and companion-overlay windows too; with zero windows left
  Tauri exits naturally (no `app.exit()` racing the event dispatch, no
  visible-overlay exemption). There is no tray, so this is the honest
  semantic: closing AURA's window closes AURA.
- **Focus counts only the main window.** The same-executable enum now
  succeeds only on a main-titled ("AURA") window (hidden counts — raise
  shows it). Overlay-only matches fall through to the dialog, whose text
  is now actionable: Task Manager -> End task -> relaunch.
- Gates: pytest 1387 passed / 21 skipped, vitest 338 passed / 45 files
  (unchanged frontend), `tsc --noEmit` clean. Contract unchanged.

## v13.26.42 — AUTH-01/02 implemented: on-device speaker verification gate (owner voice only) (2026-12-30)

User asked to start; built end-to-end, armed ONLY after enrollment (no
voiceprint => streaming is byte-identical to v13.26.41):

- **Runtime** (`myagent/voiceprint/`): Kaldi-compatible log-mel fbank
  (numpy) + 3D-Speaker CAM++ embeddings via ONNX Runtime (192-dim,
  CPU, fully on-device). The 28 MB model downloads once from the
  k2-fsa sherpa-onnx GitHub release into `<AURA_HOME>/models/` at first
  enrollment (background thread + status), then works offline.
- **Store**: only the centroid embedding is kept — Vault/Fernet-sealed
  with the same machine key as memory (`db.key`), hard delete in one
  unlink. No raw enrollment audio is ever stored.
- **Gate** (`use-live-voice.ts`): with the gate armed, mic audio is
  buffered per utterance (20 s cap), verified at the utterance
  boundary, and forwarded to Gemini ONLY on an "owner" verdict
  (cosine >= 0.55). Grey zone re-prompts; unknown voices are dropped
  with a caption ("Another voice was heard — ignored"); verifier
  unavailable fails CLOSED (nothing forwarded). Every score is logged
  for HP calibration.
- **Wiring**: 3 new IPC ops (VoiceEnroll/VoiceVerify/VoiceProfile;
  contract 38 -> 41 ops, regenerated), bridge routes, gen-1 shim
  `/v1/voiceprint/*`, VoiceEngine arming at START AI, and a Settings
  enrollment flow (5 read-aloud phrases via MediaRecorder, delete
  voiceprint). Not enrolled => zero behavior change.
- **Honest limits**: thresholds are initial CAM++ operating points;
  real same/different-speaker separation is proven by the HP
  enrollment test (scores in the session log). Anti-replay/liveness
  and multi-speaker profiles remain future hardening.
- Gates: pytest 1384 passed / 21 skipped, vitest 338 passed / 45
  files, `tsc --noEmit` clean. Verbs unchanged (87 / 86 voice).

## v13.26.41 — HP field fixes: Mute route through the gen-1 shim, single-instance zombie killed (2026-12-30)

HP report on v13.26.40: (1) "AURA is already running" dialog on every
launch, (2) Mute button does nothing. Both root-caused in source:

- **Mute (P2)** — the v13.26.40 button posted straight to the bridge
  path `/voice/mute`, but production traffic goes through the gen-1
  shim, which had no such route (404 "No route"); the optimistic toggle
  silently reverted and the mic stayed live. The shim now translates
  `/v1/agent/mute` → bridge `/voice/mute` (like start/stop), and the
  button toasts the real error instead of flipping back silently.
- **Single-instance zombie (P1)** — closing the main window destroyed
  it, but the hidden overlay windows (companion starts `visible:
  false`; pc-overlay "stays created") kept the process — and the
  instance mutex — alive with no main window anywhere and no tray to
  restore from. `FindWindowW("AURA")` then missed the "AURA desktop
  companion" overlay, so every launch dead-ended at the dialog. Two
  layers: destroying the main window now quits the app unless an
  overlay is genuinely visible; and `focus_existing` falls back to a
  title-independent same-executable EnumWindows search (by exe path)
  with an AttachThreadInput-assisted raise — so even a pre-fix
  instance's window gets found and focused instead of the dialog.
- Gates: pytest 1375 passed / 21 skipped, vitest 337 passed / 45
  files, `tsc --noEmit` clean. Contract unchanged.

## v13.26.40 — Fourth-audit field fixes: verifiable window foreground, never-dying voice supervisor, visible Mute, speaker-auth plan (2026-12-30)

Trigger: external audit + HP field log on v13.26.39 — apps opened but
foreground success was unprovable from the log, and voice died for good
after ~31s of reconnect attempts instead of recovering.

- **WIN-01 (P1)** — `WindowManager.activate()` now leaves an INFO trail in
  the session log at every stage: chosen HWND/pid/title per attempt,
  restore outcome, verified `GetForegroundWindow` value, and a final
  `success=/foreground=` verdict line. The activation mechanics (find →
  restore → SetForegroundWindow → verify → AttachThreadInput assist) were
  already real; what was missing was evidence. Real-desktop proof remains
  the opt-in `AURA_WIN_IT=1` rig (Chrome/YouTube/Settings) on the HP —
  CI green alone never claimed it.
- **VOICE-01 (P1)** — the Gemini Live supervisor no longer gives up after
  5 attempts (~31s → terminal fail → mic/socket/AudioContext released).
  It now retries until STOP AI: backoff 1s→2s→…→16s plateaus at 30s and
  resets only on a successful setup; every attempt mints a fresh token.
  Permanent refusals are classified apart (close codes 1008/4401/4403,
  auth-class mint errors) and stop once with an honest "Authentication
  error" message instead of being retried as network failures. Captions
  distinguish brief "reconnecting (attempt N)" from a long outage
  ("Network unavailable — still trying"). STOP cancels the timer and
  every retry path re-checks `userStopped`.
- **UI-01 (P2)** — production Mute/Unmute button in the Core card
  (visible whenever a voice session is live). Mute stops mic input only —
  the Gemini session stays connected; STOP AI remains the full teardown.
  The `/voice/mute` route and engine `setMuted` already existed; no
  production control reached them before.
- **AUTH-01/02 (P1) — design only, NOT implemented.** No speaker
  verification exists today (VAD ≠ speaker ID; any voice reaches Gemini).
  `AUDIO_AUTHENTICATION_PLAN.md` records the honest design: opt-in
  enrollment → local speaker embedding (no raw audio stored) → encrypted
  voiceprint with consent + delete → per-utterance verification gate
  (buffer-then-verify, fail-closed when the verifier is unavailable).
  Anti-replay/liveness and multi-speaker profiles are future hardening,
  explicitly not claimed.
- **SYS-01 (P2)** — the plan doc also separates the three lifecycles
  (Rust sidecar supervisor / Python runtime / Gemini session) so
  diagnostics stop conflating which layer died.
- Gates: pytest 1371 passed / 21 skipped, vitest 337 passed / 45 files,
  `tsc --noEmit` clean. Contract unchanged: 87 verbs, 86 voice tools,
  38 IPC ops.

## v13.26.39 — Third-audit residuals: skill process-tree kill, OCR cancel hygiene, HWND-first UIA, Pending error state, theme completion (2026-12-30)

- **BUG-01 (P1)** — skill runners no longer orphan grandchildren:
  Windows runs the child in a kill-on-close **Job Object** (assigned
  suspended, resumed after), POSIX in its own session with group-kill;
  timeout/overflow terminate the whole tree, and closing the job on
  AURA exit reaps anything left. Proven by a real grandchild-kill test.
- **BUG-02** — cancelled queued OCR calls emit no "coroutine was never
  awaited" warning (seen in Windows CI): `read()` passes a factory so
  the coroutine is born inside the worker; legacy coro callers get
  `close()` on cancel-before-start.
- **BUG-03** — UIA lookup is HWND-first: plain Win32 EnumWindows finds
  the HWND (no COM), only that window is wrapped in UIA — one busy app
  can no longer poison whole-desktop enumeration (0x8001010D). Honest
  residual: pywinauto's native layer may still PRINT the fatal-exception
  line during teardown in CI; functional calls retry and fail loudly.
- **BUG-04** — Pending drafts load failure is a visible error state with
  Retry (`draftsErr`), never indistinguishable from "no drafts".
- **BUG-05** — theme completion sweep: last cyan/blue/violet/teal tokens
  (`.sk-btn-create`, `--blue`, dashboard node colors, log/feed tints)
  remapped to copper; only semantic status green/red remain cool.
- Contract unchanged (87 / 86 / 38).

## v13.26.38 — Second-audit residuals: skill disk limit, shared OCR worker, real History/Pending, copper theme, UIA COM retry (2026-12-30)

Follow-up audit of the .37 fixes found residuals; each is closed here
(`tests/test_v13_26_38_audit2_fix.py` + behavioral vitest in gen1.test.tsx):

- **BUG-02/SK-01** — skill output now has a hard byte limit WHILE running:
  stdout/stderr pipes are pumped through counting threads (only the last
  128 KB kept), crossing 16 MiB on either stream kills the child
  (`_SkillOutputLimit` → E_TOOL_FAILED). Bounds disk as well as RAM.
- **BUG-03/OCR-01** — OCR runs on ONE shared bounded worker for every
  path (the old off-loop `asyncio.run` branch had no timeout at all;
  per-call pools leaked a thread per hung call). Queued calls cancel on
  their own timeout; a hung call occupies only the single worker thread.
- **BUG-06/UIA-01** — COM init on the calling thread + retry of transient
  servercall-rejected (0x8001010D) calls at both Desktop enumerations and
  element find. (The .37 entry's "0 matches" claim was wrong — it grepped
  an unfetchable log; corrected there.)
- **BUG-01/SK-03** — Pending tab is draft-driven: pending work lives in
  `skill_drafts` (GET /v1/skills/pending), never in the skills table; the
  tab now surfaces the drafts panel with an honest empty state. (.37's
  `pending_approval` status filter was the wrong table entirely.)
- **BUG-04/SK-02** — History tab shows REAL execution records (skill,
  start, outcome, duration, tools, error) from `skill_execution_history`;
  `list_skills` now carries `recent_history` for used skills.
- **BUG-05/UI-01** — global Black + Orange/Copper theme: accent, surfaces,
  skills section and light theme remapped from cyan/teal/violet to warm
  copper (semantic status green/red retained).
- **DOC-01** — README verification status synced to current version;
  voice-emotion limitation now describes the measured-arousal fusion
  honestly. Contract unchanged (87 / 86 / 38).

## v13.26.37 — Production-audit fixes: OCR bound, skill output cap, hybrid recall, skill cache, honest diagnostics (2026-12-30)

A full A–Z production audit (independent report, then re-verified against
source line by line) produced a bug register; every source-confirmed item
is fixed here, pin-tested in `tests/test_v13_26_37_production_audit_fix.py`:

- **OCR-01** — the 60 s OCR timeout now actually bounds the call:
  `_await_bounded` uses `shutdown(wait=False)` instead of a `with` block
  whose shutdown waited for the hung WinRT worker.
- **SK-01** — executable-skill stdout/stderr drain to disk-backed temp
  files (`_run_capped`); only the last 128 KB is read back, so a chatty
  skill cannot grow RAM without bound while running.
- **MEM-01** — `MemoryManager.recall()` searches the WHOLE store via the
  hybrid `search()` (FTS + vector when configured) instead of only the
  newest 100 rows by exact-word overlap; the old scan remains as a deduped
  fallback fill. Consent/provenance gate unchanged.
- **PERF-01** — `ensure_builtins()` skips the full re-scan of all ~3,300
  shipped skills when a stat-only tree fingerprint (paths/sizes/mtimes +
  tool verbs) matches the cached one; any real change re-scans.
- **DIAG-01** — Status page Memory/Tools checks follow real probes
  (stats reply / live status probe) instead of hardcoded `ready`.
- **SK-02/SK-03** — Skills History tab shows only actually-used skills;
  Pending shows only `pending_approval` skills (not every learned one).
- **DOC-01/MEM-02** — Settings wording matches reality (hybrid search;
  automatic memory captures what the user says, not agent task outcomes).
- **SEC-01** — jsdom bumped 25→31 (dev-only); `npm audit` now reports
  **0 vulnerabilities** (was 2 High via parse5).
- **Docs drift** — FEATURE_COMPLETION_MATRIX.md carries an archived-
  snapshot banner; the stale "five CONFIRM verbs" runtime comment now
  describes the generic CONFIRM-park path. Memory-extraction provider
  failures leave a WARNING breadcrumb in the session log.
- Not bugs (verified, left as designed): EMO-01 (voice emotion is an
  honest arousal proxy by design), SEC-02 (separate process + scrubbed
  env + digest-trust gate; still not an OS sandbox — documented).
  UIA-01 (COM 0x8001010d in Windows UIA CI) was initially mis-marked
  "0 matches": that grep ran against a log download this sandbox cannot
  fetch, so it proved nothing. The auditor's log reading (pywinauto →
  `_app()` → servercall-rejected) is treated as credible and fixed in
  v13.26.38 (COM init + rejected-call retry). Contract unchanged
  (87 verbs / 86 voice / 38 IPC ops).

## v13.26.36 — Field-log screen fixes: window match, search-loop stop, CDP noise (2026-12-30)

Five HP session logs audited (2026-12-29_234855 … 2026-12-30_111609).
Pinpointed, with log timestamps:

- **Scroll/focus "no window matches 'chrome'"** — `WindowsInputBackend._match`
  was case-SENSITIVE substring (`'chrome'` ∉ `… — Google Chrome`), had no
  launch-settle wait, and `_scroll` never resolved the token through
  WindowManager (only `_focus_window` did). Now: casefolded match,
  3 s appearance poll, refusals list the visible titles, and
  `_resolved_input_window` is shared by focus/scroll/move/type/click_at.
- **Voice search loop** — one price question reworded-searched 6×
  (~5 s each); the soft LOOP BRAKE note was ignored. At 2+ similar
  searches the latest similar result is now served from memory with a
  `DUPLICATE SEARCH — STOP SEARCHING` note (no network).
- **CDP log noise** — every excerpt fetch WARNING-logged the
  cooldown-cached probe miss (2 per search). Cooldown hits are DEBUG
  now; `_probe` also treats a raising probe HTTP call as a (cooldowned)
  failure instead of probe-storming.
- **screen_click/double_click landing points** are session-logged
  (target/point/method) — "clicked the wrong place" was previously
  undiagnosable from logs.
- **Single-instance** second launch now raises the existing "AURA"
  window (FindWindow + restore + foreground) instead of only showing
  the already-running dialog.
- Checked, not bugs: the ~2 s `get_system_status` cadence is the
  System Status page's own poller; emotion lines ran clean (neutral
  fallback); the 00:39 session's MCP add failure predates the .33
  npx fix. Contract unchanged (87 verbs / 86 voice / 38 IPC ops).

## v13.26.35 — Search answers in the user's language + top-4 excerpts (2026-12-30)

Follow-up to the v13.26.34 field test (HP screenshot): the Samsung
price question now searches correctly, but (1) the answer came back
in English — `compose()` followed the planner's English-rewritten
query language instead of the user's Bangla; the caller's `lang` now
threads into `_summarize_search` → `compose(lang=...)` and wins.
(2) Only the top-2 result pages were excerpted; a price figure often
sits on pages 3-4 — enrichment now reads the top **four** pages
(budget-guarded as before). (3) The search success log line now
carries the first four result titles (public, bounded) so a missing
fact can be pinpointed from the field log alone. Contract unchanged.

## v13.26.34 — Search summary picks the LAST search step (2026-12-30)

Field log (HP, 2026-12-30_014123): a Samsung price question ran a
2-step plan — `get_latest_news` first (duplicate-served the previous
question's cached Bangladesh news rows, 0 ms) then `search_web` with
the correct query (live rows returned). `_summarize_search` took the
**first** step with rows, so the answer repeated the previous
question's news verbatim. Fix: `_pick_search_evidence` selects the
**last non-duplicate** search step (duplicate-served copies carry a
`DUPLICATE SEARCH` note; all-duplicate falls back to the last).
Single-step behavior unchanged. 5 new tests replay the exact field
shape. Contract unchanged (87 verbs / 86 voice / 38 IPC ops).

## v13.26.33 — Windows npx/.cmd MCP launch fix (2026-12-29)

Field report (HP): the DuckDuckGo catalog server failed to connect with
`could not start 'DuckDuckGo Search' (npx): [WinError 2]`. Root cause:
Node installs `npx` as `npx.cmd`, and `subprocess.Popen(shell=False)`
(CreateProcess) cannot execute batch shims — the same failure would hit
any `npx`-based server (incl. the Filesystem catalog entry). Fix in
`mcp/client.py`: `_resolve_argv` resolves the command via
`shutil.which` (PATHEXT-aware) and wraps `.cmd`/`.bat` shims as
`[COMSPEC, "/c", shim, *args]` — still argv-only, shell=False kept.
Real executables (node/uvx/python) pass through; an unresolved name
still fails with the honest named OSError. 4 new resolver tests
(fake-Windows paths, run on any OS); contract unchanged (87 verbs /
86 voice / 38 IPC ops).

## v13.26.32 — Catalog: keyless DuckDuckGo replaces paid Brave (2026-12-29)

User feedback from the HP machine: the catalog's Brave Search entry needs a
paid API key. Replaced with **DuckDuckGo Search**
(`npx -y duckduckgo-mcp-server`, npm-verified): web/news/image search with
**no API key, signup or payment** — Node.js only, first run downloads via
npx. (AURA's built-in search stays the zero-setup keyless path — Mojeek /
Bing / Wikipedia race — MCP search servers are for users who want the
MCP-shaped tool surface.) Catalog-only change; gates re-run.

## v13.26.31 — CDP Phase B launch + MCP resources & catalog (2026-12-29)

Completes the two deferred pieces on top of v13.26.30 (user: "fix everything
remaining, then build the exe"). Contract grows 85 → **87 verbs** (77 ALLOW /
9 CONFIRM / 1 DENY), 84 → **86 voice tools**, 37 → **38 IPC ops**.

- **CDP Phase B — launch-with-consent** (`open_cdp_chrome`, R1): launches
  the user's OWN Chrome from the allow-list (never a bundled/managed
  browser — v13.14 directive intact) with `--remote-debugging-port` +
  `--remote-debugging-address=127.0.0.1` + a SEPARATE
  `~/.aura/cdp-profile` (Chrome 136+ ignores debugging switches on the
  default profile; the user's real windows/logins are untouched). An
  already-answering endpoint is reported, not relaunched; a Chrome that
  never answers is a loud refusal (bounded 12 s poll). On launch the
  backend's probe cache resets, so the next `read_page`/form verb attaches
  immediately. Optional `url` opens after launch (scheme re-validated).
- **MCP resources through the agent** (`mcp_resource`, R0): omit `uri` to
  list a connected server's resources (uri/name/mimeType, capped 50 —
  discovery now also carries them in the manager payload), pass `uri` to
  read one (`resources/read`, 20 000-char bound, audited as
  `resource:list`/`resource:read`). Unknown/ambiguous/disconnected servers
  fail loudly with the fix named. The MCP Manager page shows the resource
  list with a **Read** button backed by the new `McpReadResource` op.
- **Starter catalog** (page-level, honest): four popular servers
  (Filesystem, Brave Search, Fetch, SQLite) whose public npx/uvx launch
  lines prefill the add form — nothing downloads or runs until the user
  reviews the command and presses Add; notes say where the folder path or
  `$secret:` API-key reference goes.
- **Tests:** 8 CDP launch tests (argv shape, already-attached, bounded
  timeout, bad-scheme refusal, executor handler + probe reset) and 3 MCP
  resource tests (real HTTP server incl. read-error honesty, verb
  end-to-end through policy+executor) against injected launch doubles —
  no real Chrome exists in CI, so the launch itself is verified by argv +
  probe, and the HP check (user asks "Chrome debugging চালু করো") is the
  remaining field verification. 2 new Vitest cases (catalog prefill,
  resource Read op). Gates re-run in full before merge.

## v13.26.30 — Universal MCP Integration Phase 1 (2026-12-29)

A dedicated **MCP Client Manager** (`runtime/myagent/mcp/`) joins AURA without
touching the 85-verb contract: connect real MCP servers — local programs over
**stdio** or remote endpoints over **Streamable HTTP** — and their tools are
discovered and registered dynamically as `mcp__<server>__<tool>` verbs in the
planner/policy registries (one shared registry dict; the executor dispatches
through the manager, the verifier accepts the manager's evidence shape).

- **Discovery, nothing hardcoded:** on connect the manager lists tools,
  resources and prompts; names/descriptions/input schemas land in the
  planner's tool list and the policy engine's registry. Disconnect (or
  disable/remove) unregisters them again — the policy engine DENYs the verb
  the moment it is gone.
- **Permissions (user-approved table):** read-shaped tools
  (`readOnlyHint`, or conservative read-name heuristic: get_/list_/search_/
  read_/fetch_/query_/…) are R0/ALLOW; everything else — and anything marked
  `destructiveHint` — is R2/CONFIRM (a human confirm card; untrusted content
  can never trigger it). A per-server **read-only mode** blocks mutations at
  the manager even when policy allowed the attempt. Server processes start
  only on an explicit connect (or opt-in `auto_connect` at startup); stdio
  runs argv directly (no shell) with a scrubbed environment.
- **Categories:** Web & Search (highest priority), Email, Files, Database —
  the same core serves all four; the category sets the dashboard card and
  permission notes. Secrets are stored only as `$secret:NAME` references
  (resolved from `AURA_MCP_SECRET_<NAME>` or a 0600 secret file); literal
  secret-shaped values pasted into a config are stashed and replaced at add
  time, and exports are always redacted.
- **IPC + UI:** five ops (`McpServers`, `McpAddServer`, `McpRemoveServer`,
  `McpServerAction`, `McpConfigure`; contract now 37 ops — the 18 Skill ops
  moved from hand-edited JSON into `gen_contracts.py` so regeneration keeps
  them), routed shim → backend → runtime like skills, and a new **MCP
  Manager page** (dashboard node + route): counts, category cards, add form
  (manual or JSON import), per-server connect/disconnect/enable/read-only/
  startup/export/remove, discovered-tool list with verdicts, and the audit
  trail of MCP calls. Every call is audit-logged (ok/failed, ms, error).
- **Tested for real:** 23 Python tests run a live in-process HTTP MCP server
  (JSON + SSE), a real stdio subprocess, auth failure (401 named), secret
  stash/restart-reconnect, read-only blocking, policy ALLOW/CONFIRM/DENY and
  executor refusal — no mocked manager. 4 Vitest tests cover the page + ops
  wiring. Gates: pytest 1311 passed / 21 skipped · vitest 331/45 files ·
  tsc clean. Rust unchanged (CI check still applies).

## v13.26.29 — Field-loop fixes: search brake, vision budget, close_window (2026-12-29)

Field log `session-2026-12-29_175821.log` (HP, v13.26.28) — search itself
worked (bing, 8 rows + excerpts every time) but the session still *felt*
broken. Four findings, four fixes:

- **Search loop:** the model re-searched one question 5–8 times with
  reworded queries and never answered. The researcher now owns a
  recent-search memory: an exact duplicate is served from memory with a
  firm "answer now" note (no network call); a near-duplicate (token
  containment ≥ 0.6 within two minutes) still searches fresh but carries
  an escalating SEARCH LOOP BRAKE note with the count. The voice prompt
  gained chat's at-most-twice rule. (The executor also now keeps ONE
  researcher — it used to rebuild per call, which would have orphaned
  the memory.)
- **Vision timeouts:** screen_click / double_click died at exactly
  120 000 ms. Gemini vision used the raw provider timeout setting
  (60–180 s) and locate makes two vision calls — the stack guaranteed
  the host deadline. Vision now has `complete()`'s shared-budget
  discipline: Router.describe_image walks inside a 75 s budget, both
  providers honour `_complete_remaining`, and locate's raw+grid rungs
  share one 90 s budget. Failures now surface fast and honest.
- **close_window:** "current window" resolved to a phantom foreground
  handle absent from the enumeration; PostMessageW was refused in
  80 ms and the model paraphrased a bare refusal as a "Windows problem".
  A real enumerated window now beats a phantom fg, a
  SendMessageTimeout attempt follows a refused post, and the Win32
  error is named (5 = access denied / higher integrity, 1400 = already
  gone).
- **TaskList spam:** the diagnostics/workers poller sent limit=200
  against the contract cap of 50 — E_SCHEMA_INVALID every ~2 s. Now 50.

- Gates: pytest 1265 passed / 21 skipped, Vitest 327 passed / 44 files, tsc
  clean. Pins: `tests/test_v13_26_29_field_loop_fix.py` (16).

## v13.26.28 — Web search that actually finds things + SendInput pointer (2026-12-29)

Field report: asked about a just-released film the user could find on Google
in seconds, the agent said it had no tools / no knowledge and found nothing
online — "often", not once.

Audit found three compounding weaknesses, no hard crash among them:

- **Only two web indexes were raced** (DuckDuckGo + Bing HTML). Both
  bot-wall home IPs often enough that the pair still collapsed to an
  honest-but-useless empty on a bad afternoon. The race is now four-wide:
  Mojeek (independent, bot-tolerant HTML index) + Wikipedia OpenSearch
  (structured JSON — the reliable floor for factual questions: films,
  people, places; Bengali-script queries ask bn.wikipedia first).
- **Bangla-script queries starve on DDG/Bing** while Google
  transliterates. The researcher now retries once inside the same budget
  with the query's Latin-script tokens ("কিং মুভি King movie" → tries
  "King movie") and confesses via a `searched_as` field. Spoken Banglish
  almost always carries the English names, so this recovers the facts.
- **The voice prompt never said "search first".** It listed search_web
  among the tools but never told the live model to use it for world
  questions, so it answered from absent memory ("I have no knowledge")
  without ever searching. Chat already had the rule (v13.26.5
  research_block); voice now carries the same instruction verbatim in
  spirit: search FIRST, answer from results with dates, never claim
  ignorance before searching.

Pointer upgrade in the same release: screen clicks move from
`SetCursorPos` + legacy `mouse_event` (unverifiable, two calls) to one
atomic `SendInput` batch (absolute move + press(es) together, inserted
count verified — a refused click now fails honestly instead of reporting
success). No new verbs, no contract change.

- Gates: pytest 1249 passed / 21 skipped, Vitest 327 passed / 44 files, tsc
  clean. Pins: `tests/test_v13_26_28_search_field_fix.py` (17) +
  `tests/test_v13_26_28_sendinput_pointer.py` (7).

## v13.26.27 — Double-voice fix: playback echo gate + single instance (2026-12-29)

Field report: while talking to the agent, a doubled voice came from the other
side — "like two people talking". Three session logs showed the complaint
surviving three app restarts, ruling out a one-off stray session.

Root cause: the mic send was never gated during playback. On a laptop, the
agent's own speaker output leaks into the mic (assistant echo cancellation
alone does not always stop it); those frames reached Gemini, which heard
itself as the user and talked over itself. The utterance endpointing already
raised its start bar during playback ("echo ≠ barge-in") but only for local
aggregates — the wire path stayed open.

- **Echo gate (`use-live-voice.ts`):** while assistant audio plays, mic
  frames below `BARGE_IN_LEVEL` (0.1 ≈ RMS 0.025) are measured honestly but
  never folded or sent; with barge-in off the gate is hard during playback,
  with it on, loud real speech still passes. Gated count surfaces in
  diagnostics (`echoGatedFrames`) so the fix is verifiable on the HP.
- **Single instance (Rust host):** a named session mutex via raw Win32 FFI
  (no new crate — Cargo.lock untouched for the `--locked` build); a second
  launch shows a message and exits before any window/sidecar/voice session
  can come up beside the first.
- Gates: pytest 1225 passed / 21 skipped, Vitest 327 passed / 44 files, tsc
  clean. Pins: `tests/test_v13_26_27_double_voice_fix.py` + 4 gate cases in
  `use-live-voice.measurement.test.tsx`.

## v13.26.26 — Field fixes: transient overlay, real "close this window", double-click + new-tab verbs (2026-12-29)

HP field report on v13.26.25 (black screen confirmed fixed; desktop screenshot +
session log reviewed) raised three verb failures and one cosmetic issue:

- **No permanent screen border.** The teal fullscreen outline is transient now:
  opacity 0 while AURA is quiet, fading in only while an action runs (2.5 s tail
  after the last action) — the pill and click marker were already transient.
- **`close_window` on "current window" actually closes.** While the user speaks,
  the foreground window is AURA's own (mic pill / overlay), so resolution returned
  our own HWND and WM_CLOSE was posted to ourselves — refused in 71 ms
  ("Windows would not send the close to 'current window'"). `_resolve_target_window`
  now skips AURA's own windows (pid/title guard, like `find_window`) and takes the
  first non-own window in z-order; a stale enumeration still trusts the foreground.
- **`double_click` verb (new, R2 ALLOW).** One vision locate + two rapid presses at
  the same point (`WindowsPointerBackend.double_click_abs`); two `screen_click`s
  seconds apart never form a double-click in Chrome.
- **`new_browser_tab` verb (new, R2 ALLOW).** Ctrl+T in the user's Chrome with
  verified focus and UIA tab-count read-back before/after, mirroring
  `close_browser_tab` (that gap is why "new tab kholo" could never work).
- Contract regenerated: 85 verbs = 75 ALLOW / 9 CONFIRM / 1 DENY; 84 voice tools.
  Gates: pytest 1221 passed / 21 skipped, Vitest 323 passed / 44 files, tsc clean.
  Pins: `tests/test_v13_26_26_field_fixes.py` + overlay Vitest case.

## v13.26.1 — Skill Engine completed: voice draft approval, restricted executable execution, marketplace + sync (2026-12-27)

Closes the three items v13.26.0 deliberately left out:

- **Voice/chat learned-draft approval.** Saying "approve the <name> skill",
  "skill ta approve koro", "reject the received draft" or "pending learned
  skills dekhao" (Bangla numerals/words included) is resolved deterministically
  in `handle_command` before any model runs — no planner, no guessing: with
  several drafts pending it lists them and asks for a name. A bare "approve"
  (action-card confirmation) never triggers it; untrusted screen text never can.
- **Executable execution — restricted, OFF by default.** Three independent
  gates, all required: the engine toggle in the Skills page (default OFF,
  persisted), the skill enabled, and a recorded trust approval for the EXACT
  current package digest (any file change voids it; tampering is detected and
  refused). A run executes ONE declared tool in a separate process (frozen
  builds re-enter via `--skill-runner`) with a scrubbed environment, 30 s
  timeout-kill and capped output; every run lands in execution history. The
  UI says plainly what remains true: a separate process is NOT a sandbox —
  trusted code runs with the user's privileges while it runs.
- **Marketplace.** An https JSON index (size-capped, entry-validated) lists
  packages with SHA-256 pins; install downloads, verifies the pin, then goes
  through the same hardened import — landing DISABLED. http is refused outright.
- **Library sync.** Export writes packages + records (no secrets exist in
  skill config by construction) into any folder; import restores them DISABLED
  and skips identical skills. Point the folder at a Google Drive / Dropbox
  synced directory and the library follows the user between PCs.
- Contract: +6 ops (32 total). Gates: pytest 1068 passed / 20 skipped ·
  vitest 280 passed · tsc clean · audit 93/0/1. Installer built on explicit
  user order immediately after (workflow run 52072565109, success; CI-verified)
  and published to `windows-msi-latest` as v13.26.1. Windows-hardware behavior
  of the runner/marketplace/sync is not yet field-verified.

## v13.26.0 — Dynamic Skill Engine: knowledge + learned skills (executable execution stays disabled) (2026-12-27)

The production Skill Engine, built inside the existing architecture — no
second orchestration engine, and skills grant no permissions of their own:

- **P0 foundation.** IPC contract grown by 12 ops (26 total) with payload
  specs; DB schema v8 adds `skills`, `skill_tools`, `skill_config`,
  `skill_approvals`, `skill_execution_history`, `skill_drafts` (FK cascades,
  indexes, migration-safe). Strict manifest validation for knowledge skills
  (SKILL.md YAML frontmatter subset) and executable skills (`skill.json`:
  key whitelist, plain `.py` entrypoint, permission whitelist, no duplicate
  tools). Package security: zip-slip / absolute-path / symlink rejection,
  file-count and total-size caps, content digests.
- **P1 knowledge skills.** Folder/ZIP import installs DISABLED — never
  auto-enabled. Lifecycle: enable / disable / configure / delete (built-ins
  cannot be deleted; config rejects secret-looking keys). A deterministic
  matcher (no new embedding model) scores enabled skills against the goal;
  on match, progressive disclosure loads the SKILL.md body + declared
  references (capped) into the planner prompt under the security preamble.
  Skills Center UI (Skills page top): library with counts, import
  validate→install, details, run-with-skill, config editor, per-skill
  history — every action wired to the runtime ops, nothing simulated. Eight
  built-in starter packs on real verbs only: web-research, pdf-analyzer,
  file-organizer, windows-troubleshooter, youtube-assistant,
  document-summarizer, excel-analyst, system-info.
- **P2 self-learning.** Recipe Memory is unchanged; beside its capture, a
  successful multi-step run now drafts a parameterized learned skill into a
  pending-approval queue (paths → `{{params}}`, session/approval tokens and
  secret-looking args stripped, failed runs never drafted, duplicate
  signatures suppressed). Approving creates the skill enabled
  (trust = user_approved); rejecting archives the draft. The Skills page
  shows pending drafts with their tool list and parameters.
- **P3 executable skills — deliberately not executable yet.** Manifest
  validation, integrity digests and import/store are implemented; execution
  stays DISABLED on this build because a separate child process is not a
  sandbox. The API and UI refuse plainly (`context_for` raises a policy
  deny); no imported code has run, and none will until OS-level isolation is
  implemented and verified.
- **Invariants preserved.** The PolicyEngine still decides every step —
  matched or forced skill context only informs the planner; CONFIRM verbs
  still park for approval (the run is recorded as `awaiting_approval`
  without counting usage). The matcher is skipped when the goal came from
  untrusted screen text. Skill-engine init is best-effort: a failure there
  leaves the runtime booting normally with skills unavailable.

Gates: pytest 1061 passed / 20 skipped · vitest 280 passed / 36 files ·
`tsc --noEmit` clean · audit 93/0/1 · pyflakes clean on new/changed files.
New pins: `tests/test_skill_engine.py` (manifests, package security,
lifecycle, matcher, drafts, history, planner injection, contract).
No installer built (explicit user request only); skill import/matching on
real Windows hardware is not yet field-verified.

## v13.25.15 — Settings card renamed: "Gemini — Reasoning Brain" (2026-12-27)

User request: the Providers page's main card was still titled
"Nemotron — reasoning brain" although its endpoint is Google Gemini's —
a needless confusion. The card title now reads **"Gemini — reasoning
brain"**, and the Storage & privacy note says "Gemini (the chat brain)
receives…" (distinct from "Gemini Live (voice)"). Label-only change: the
internal provider slot id stays `nemotron` (settings schema, credential
mapping and the runtime chain are untouched — renaming those would break
saved configuration for zero user benefit).

Installer rebuilt on explicit user order immediately after this commit
(workflow run 52058871224, success; CI-verified) and published to
`windows-msi-latest` as v13.25.15 — this build also carries the v13.25.14
chat-transcript fixes, so the field machine gets both fixes at once. Gates: pytest 1018 passed / 20 skipped · vitest
279 passed · tsc clean · audit 93/0/1 · pyflakes clean.

## v13.25.14 — Voice replies now appear in the chat (Transcript Manager turn/fragment fixes) (2026-12-27)

User field report (screenshot, v13.25.13 install): the chat box shows only
his own spoken words; AURA's replies never appear as bubbles, although she
audibly answers. Three compounding defects in the v13.12 dual-side
transcription pipeline:

- **One-bubble-ever (the visible cause).** `streamVoice`/`finalizeVoice`
  searched from the tail for ANY assistant voice bubble and replaced it —
  including the PREVIOUS turn's finalized one. A session therefore kept
  exactly one assistant bubble, frozen at the first reply's slot (scrolled
  off-screen while the list auto-scrolls to the newest user bubble), its
  content silently overwritten by every later reply. Bubbles are now
  turn-scoped via the `voiceStreaming` flag: replace only while the current
  turn streams, push a new bubble otherwise; `newChat`/`openConversation`/
  session-reset clear the stale flag.
- **Fragments treated as full text.** Gemini streams `outputTranscription`
  as pieces during the reply (Google's sample prints each response's text
  as it arrives); the bridge replaced the bubble text per piece, keeping
  only the last fragment. The bridge now accumulates pieces (space-joined,
  punctuation hugging) and still accepts a cumulative snapshot verbatim.
- **Wrong bubble order.** The user bubble finalized at turnComplete — after
  the assistant bubble already existed — so replies sat ABOVE their
  commands. The user side now finalizes the moment the first reply piece
  arrives. A reconnect (v13.25.13 supervisor) also finalizes in-flight
  partials exactly once, like a close.

New pins: `bridge/transcripts.test.ts` (fragment accumulation, snapshot
acceptance, user-first ordering, greeting, barge-in) and two-turn cases in
`gen1/lib/transcript.test.ts`. Gates: pytest 1018 passed / 20 skipped ·
vitest 279 passed · tsc clean · audit 93/0/1 · pyflakes clean. Installer
NOT rebuilt (explicit-order rule): the installed release remains v13.25.13
until ordered; hardware confirmation pending on the field machine.

## v13.25.13 — Field fixes: voice session resumption, verified foreground, tab/window control (2026-12-26)

User field report on the v13.25.12 install: windows never come forward;
tab close/minimize/maximize don't work; speech is misheard and replies
flip to a wrong language mid-Bangla; voice stops mid-conversation and
must be restarted by hand; responsiveness decays over a session.

- **Voice stops (session limits) — supervisor + resumption.** Gemini Live
  connections last ~10 minutes (goAway ~60s ahead); AURA handled neither
  goAway nor sessionResumption, so the socket died and release() tore the
  mic down until manual restart. Now: `sessionResumption` enabled in the
  locked setup (Rust), latest handle kept client-side, goAway and
  unexpected drops reconnect automatically with bounded backoff
  (1s→16s, 5 attempts) via fresh one-use tokens carrying the handle; mic
  stream + AudioContext survive reconnects; the greeting is NOT resent
  and transcripts are NOT reset on resume; exhausted attempts fail with
  an honest message. Idle-socket kills (120s inactivity class) recover
  the same way. The perceived over-session decay has this as its main
  client-side cause (deaths + stale connections); model-internal drift
  inside very long single sessions remains a Live property — a fresh
  START resets it.
- **Wrong-language flips + mishearing.** Input transcription was unpinned
  (per-utterance auto-detect; Bangla latching to the wrong language and
  replies following). The locked setup now pins
  `inputAudioTranscription.languageCodes = [bn-BD, en-IN, en-US]`, and the
  system prompt explicitly forbids any language but Bangla/English.
  Capture side: AudioContext now runs at 16 kHz (browser-grade resampling
  instead of box-average aliasing) and autoGainControl is explicit.
  Residual STT errors (noise, accent) remain possible — captions show
  what was actually heard.
- **Foreground.** Two compounding causes: activation budget was 1.5–3s
  (cold Chrome on the field HP outlasts it) — 8s now at every launch path,
  poll still breaks the moment the window foregrounds; and Windows'
  foreground lock refuses the plain SwitchToThisWindow/SetForegroundWindow
  sequence from this long-lived background sidecar — WindowManager now
  makes ONE bounded AttachThreadInput-assisted attempt after the plain
  sequence (spec §6 amended with this field evidence), detach guaranteed
  in `finally`, verdict still from GetForegroundWindow only.
- **Tab close / keys to the wrong window.** windows_input focus was a bare
  SetForegroundWindow (refused silently → Ctrl+W landed in AURA's own
  window while evidence claimed success). Focus now goes through the
  verified WindowManager sequence and REFUSES loudly when the target
  can't be foregrounded. close_browser_tab reports before/after UIA tab
  counts, and its verifier shape finally matches the real handler
  evidence (the stale ("closed","tab_id") shape never matched, so every
  tab close verified "uncertain"). set_window_state gained a
  browser-class fallback for wordings like "Chrome browser" that appear
  in no title.
- Gates: pytest 1018 passed / 20 skipped · vitest 272 passed · tsc clean ·
  audit 93/0/1 · pyflakes clean. Windows hardware NOT verified for this
  round — these fixes exist precisely for the field machine to confirm.
  Installer rebuilt on explicit user order (workflow run 52049142942,
  success; self-test + install/uninstall e2e green) and published to
  `windows-msi-latest` as v13.25.13.

## v13.25.12 — Senior re-audit fixes: calculator DoS, verifier coverage, public-logs hygiene (2026-12-26)

Complete re-audit on explicit order (security, correctness, tests, docs,
dependencies), fixes below, installer rebuilt from this source on explicit
order. No EXE had been built since v13.25.6 before this round.

- **Calculator left-nested power tower (real hang/OOM).** `_calculate`
  refused right-nested towers (9**9**9) but ((9**1000)**1000)**1000 passed
  every check (each exponent is a plain literal) and asked Python for a
  ~3-billion-bit integer before any size check could run. Now: nested
  powers refused, expression length/node caps — all before evaluation.
- **Verifier coverage completed.** 19 of 82 verbs (lock_pc, calculate,
  open_folder, search_files, office_*, set_reminder, ...) had no evidence
  shape, so successful runs reported uncertain/"evidence shape" failures.
  All 82 TOOLS verbs now carry shapes mirroring their handlers, with
  discriminating rules (lock_pc requires locked=True; open_folder requires
  foreground-verified activation — the executor's own unverified verdict
  still wins). Pinned by test: set(TOOLS) ⊆ _REQUIRED.
- **Public-repo log hygiene.** logs/*.log (24 MB of runtime logs across
  three days) were TRACKED in this public repository under a v9.8
  gitignore exception. Content scan: no emails, API keys or tokens (the
  phone-pattern hits were UUID substrings) — but runtime logs can contain
  private conversation content. Runtime logs are no longer tracked; the
  logs/ folder and files stay on disk untouched (v9.8 preserved where it
  matters — locally). Historical blobs remain in git history; no history
  rewrite was performed.
- **installer/keys.json audited — safe by design, unchanged.** It holds
  update-verification PUBLIC keys only (KeyRing stores pubkeys by
  construction; the runtime loads its ring from the user's home directory,
  not this path; scripts/msi_rollback_e2e.py asserts the same). Currently
  empty; only ever committed as {"keys": {}}.
- **Bangla calm lexicon.** "আমি শান্ত আছি" and "স্বস্তি লাগছে" missed every
  calm marker and read neutral; markers added with word-boundary matching
  ("শান্তি চুক্তি" still neutral, pinned by test).
- **Firefox profile flag injection.** A profile name starting with "-"
  landed raw after "-P" and would parse as a flag; invalid names (leading
  dash, separators, surrounding whitespace) are now refused loudly.
- Elsewhere clean: no eval outside the AST-whitelisted calculator, no
  f-string SQL, subprocess always argv-list/shell=False, Tauri capabilities
  window-only, no secrets in source, npm audit (production) 0
  vulnerabilities, pyflakes clean (3 documented presence-probe imports),
  skip reasons all platform/optional-dependency honest.
- Gates: pytest 1012 passed / 20 skipped · vitest 267 passed · tsc clean ·
  audit 93/0/1. Windows hardware NOT verified for this release (pending).

## v13.25.11 — Real audio emotion, audit serialization fix, provider correction (2026-12-26)

Three P0 objectives, Phase-0 audit first. No architecture replacement, no new
dependencies, no EXE (explicit-order rule stands).

- **AuditLog serialization (root cause confirmed in source).** `AuditLog.record()`
  stored `str(result)` (Python repr) while `known_written_paths()` parsed with
  `json.loads` — on a real database every row failed silently, so AURA never
  recognized files it had created and the v13.25.10 conditional-overwrite exemption
  never fired (v13.25.10's unit test had hand-made JSON rows and missed it). Now one
  contract serves all writers/readers: `serialize_action_result` /
  `deserialize_action_result` / `validate_action_result` in `diagnostics/audit.py`
  (JSON always; Path/datetime/unicode handled; oversized results collapse to a
  marker that keeps the path but not the body). Legacy repr rows read back through
  validated `ast.literal_eval` (never `eval`); corrupt/truncated rows are skipped
  safely. No schema change → no migration; history preserved. Provenance:
  `written_path_records()` returns normalized path → {action_id, created_at, tool};
  paths normalized via abspath+normcase (relative/absolute and Windows case variants
  compare equal). End-to-end pin: chat-create then chat-update of the same file now
  stays instant through the REAL ledger; user-created files still park.
- **Real audio emotion (spec §3).** Correlation is order-inferred FIFO over
  COMPLETED segments (see Current state) with local utterance/audio-segment/
  transcript-event/turn IDs carried through bridge → runtime → state_view.
  Fusion result exposes text_emotion / audio_emotion (arousal band: calm /
  moderate / activated — audio alone cannot name a valence) / final_emotion /
  confidence / audio_available / correlation_status / evidence / utterance_id.
  Audio re-weights text candidates only; neutral words + loud audio stays neutral
  (uncertain), never over-classified. Response adaptation unchanged
  (frustrated/angry → deescalate, sad → comfort, confused → clarify, excited →
  mirror, happy → celebrate, calm → steady). Pitch/F0: still unavailable — no
  reliable estimator exists in the stack; reported as such, never fabricated.
  Residual correlation risks (documented, labeled inferred): split/merge finals
  degrade to partial/text-only; a never-transcribed segment can misattach until
  expiry (10 s) or rate-rejection; out-of-order finals consume FIFO.
- **Provider correction.** The xAI Grok adapter (`GrokProvider`, api.x.ai) was
  removed from `build_providers()` and the manual-run chain, and the class deleted;
  the chain is now the user's Gemini/Groq/OpenRouter compat endpoints then native
  Gemini. Vision (`describe_image`) is preserved via Gemini + compat providers.
  No xAI dependency, endpoint, key, or config remains in runtime code (historical
  ADR/changelog mentions left as records).
- Gates: pytest 966 passed / 20 skipped · vitest 267 passed · `tsc --noEmit` clean ·
  audit 93/0/1. Windows hardware again NOT verified for this release (pending suites).

## v13.25.10 — Voice reliability, permission hardening & runtime diagnostics (2026-12-26)

Phase-0 audit first (Gemini contract, policy engine, executor overwrite paths, status
channels), then three scoped fixes. No architecture replacement, no new dependencies,
no EXE (built only on explicit order).

- **Voice correlation → text-only contract (P0).** Verified again from the wire
  contract: Gemini Live input transcripts carry `{text}` only — no utterance ID, no
  sequence. Uniqueness/freshness/rate heuristics can reject a candidate but can never
  prove Transcript→Utterance identity (the delayed-transcript-during-new-speech case
  attaches the WRONG audio under every heuristic). So `correlateUtterance()` no longer
  attaches anything: every final goes to text-only emotion analysis with feature keys
  ABSENT (explicit unavailable, never zero). Counters remain as diagnostics
  (completed / text-only / attach-refused / expired / duplicates, last status
  `TEXT_ONLY`); session reset on reconnect clears records. The shell LevelBuffer that
  fed level-derived features is removed. Losing valid audio features here is the safe
  direction: a wrong-sounding emotion hint is worse than none.
- **Permissions (P0).** (a) `move_file` / `rename_file` / `copy_file` / `zip_folder`
  join the CONFIRM set (9 total; contracts regenerated, audit updated). (b)
  `write_file` / `edit_spreadsheet` confirm conditionally in `policy.decide` when
  overwriting an existing file AURA has never written (ledger-derived known-paths via
  `tool_results`, threaded planner → policy → executor; the executor re-decides, so
  direct backend calls cannot bypass). New files and AURA's own files stay instant.
  (c) The approval banner now carries a `detail` line derived from the exact pending
  payload (target, size, destination, reversibility), through chat + voice; the
  runtime re-derives it at confirm time and fails closed (`E_APPROVAL_MISMATCH`,
  nothing executes) if the target changed since the banner. Token semantics unchanged
  (HMAC payload-bound, 120 s, single-use; expired/replayed/tampered → DENY).
  (d) Latent bug fixed en route: the verifier had no evidence shapes for
  move/copy/rename/zip (+ edit_spreadsheet / write_document / unzip / empty_recycle_bin
  / shutdown_pc / cancel_shutdown), so approved runs reported FAILED after succeeding.
- **Diagnostics (P1).** System Status no longer hardcodes numbers: tool counts derive
  from the generated registry (83 total / 82 available / 9 approval-restricted /
  1 blocked); vector state comes from the runtime probe (enabled, indexed, total,
  last-indexed timestamp, honest keyword-only reason); `agent_rss_mb` and
  `python_version` are real runtime process facts (new `get_system_status` fields) or
  null — never fake 0; network throughput reads unavailable (not measured anywhere);
  cpu/memory degrade to null when the runtime isn't answering; partial failures
  degrade only their own block. `secret_protection` now distinguishes the two real
  stores (provider keys: OS keyring; runtime memory vault: local encrypted).
- **Docs (P1).** README/STATUS synced to v13.25.10 with real counts and an explicit
  verification-tier section. Windows-integration suites are documented as PENDING
  (real Windows + `AURA_WIN_IT=1` required) — not claimed as passed.
- Gates: pytest 946 passed / 19 skipped · vitest 263 passed · `tsc --noEmit` clean ·
  audit 93/0/1. No installer built (explicit-order rule).

## v13.25.9 — Correlation tightening + STATUS Current State rewrite (2026-12-26)

User P1: uniqueness alone is necessary, not sufficient — a sole pending
candidate may be a stale utterance whose transcript was lost, while the
arriving text belongs to speech local endpointing never segmented.
correlateUtterance now additionally requires (a) freshness: a completed
candidate must have ended ≤4 s before the transcript arrived (else STALE →
text-only), and (b) rate sanity: transcript words-per-second against the
candidate's duration must be speakable (0.5–8 w/s; gross mismatches only) —
applied to live and completed attaches alike. The attach remains an
inference (Gemini sends no utterance id); System Status labels it so and
counts `stale` separately. Tests: T3's premise reversed (6 s-old candidate
is STALE, 2.5 s still matches) plus T15 stale-survivor, T16/T17 rate
refusals, T18 live-rate regression guard (correlation suite 20/20).
STATUS.md "Current state" rewritten to v13.25.9 truth (it still described
v13.14.4 and claimed no approval card exists); README approval wording
aligned to the five-verb smart scope. The 2 s duplicate-guard tradeoff is
unchanged (safe direction). NO EXE built.

## v13.25.8 — Full A→Z audit cleanup (2026-12-26)

User-ordered complete audit + cleanup. REAL BUG fixed: `tools/business.py`
and `tools/plugins.py` were imported by tracked tests but never committed
(fresh clone = import failure) — now tracked. Removed ~216 obsolete tracked
files: review_assets screenshots/specs (28MB of v4–v7 UI captures), root
one-off reports (AURA_V7_1_*, BUG_TRACKER, DEEP_AUDIT, FEATURE_MATRIX,
SECURITY_AUDIT), tests/work-v74 generated screenshots, scripts/smoke_e2e.py;
deleted untracked _incoming capture dump; .gitignore now covers both.
The contract source model moved review_assets/AURA_v7_model.json →
agent/aura_model.json with all references updated (generators, audits,
tests) — regeneration shows zero contract drift. Kept deliberately: logs/
(user directive v9.8). pyflakes sweep: every unused import removed across
runtime/agent/scripts (only 3 documented presence-probe imports remain:
winsdk×2, PIL.Image); vulture ≥80%: zero dead code; wiring.py gained a
TYPE_CHECKING Runtime import. Module reachability verified (78 modules, no
orphans; skips are all Windows-only tests). Hardware (user PC) verification
still pending an ordered EXE build — NO EXE built this round.

## v13.25.7 — Field fixes: Chrome-first, foreground fallback, direct song play, faster voice start (2026-12-26)

User field report after v13.25.6 (voice starts again): (a) start felt slow,
(b) opened windows stayed behind AURA, (c) links opened in Edge — directive:
ALWAYS Chrome, (d) songs opened a results page instead of playing.
Fixes: voice start overlaps mic acquisition with the WS handshake and runs
Soul+emotion IPCs in parallel; per-phase timings (prep/mint/mic/socket/setup)
ride the connected detail into the SAT-LINK feed. `start_uri` launches
chrome.exe directly for http(s) (shell default only when Chrome is absent,
evidence carries `browser`), passes the child pid + a 3s settle window to
activation, and falls back to class-only browser-window activation
(`find_window` gained token-less class mode) when the title token has not
settled. `play_youtube` resolves the top hit directly from the results-page
HTML (`/watch?v=` + title; `resolved_directly` in evidence) before the
researcher fallback. Pins: tests/test_v13_25_7_field_fixes.py (8) + TS
overlap/timings pin. NO EXE built — user ordered build-on-request only.

## v13.25.6 — ROOT CAUSE fix: fake MEDIUM VAD enum broke every voice start (2026-12-26)

Field diagnosis from the user's v13.25.5 install + provider_config.json
(user-supplied): every START still failed HTTP 400 at mint. Root cause —
v13.25.1 mapped the default Settings value `medium` to
`START_SENSITIVITY_MEDIUM`/`END_SENSITIVITY_MEDIUM`, which **do not exist**
in Google's Live API (only HIGH/LOW). Google validated the whole setup and
rejected it 400. This is why voice worked on 13.22.2 (no realtimeInputConfig
block) and broke from 13.25.1 onward. Fix: `medium` = Google default (block
omitted); `low`/`high` unchanged. Defense in depth: the mint 400-ladder's
last rung also drops realtimeInputConfig. Error visibility: frontend reason
clip 220 → 900 chars; orb `.reason.err` now wraps/scrolls (max-height 110px)
instead of clipping at 2 lines. Rust unit test flipped: medium asserts NO
block. (v13.25.5's soul ladder was harmless but aimed at the wrong suspect.)

## v13.25.5 — Voice-seter field fix: mint 400 self-heal (2026-12-26)

User field report on the v13.25.4 EXE: every voice START failed with
`E_LIVE_TOKEN_REQUEST: HTTP 400` at token mint (session never opened).
The only setup growth since the last working build (v13.25.1) was
instruction length (base-prompt sentence + soul/guidance merge), so the
mint path now self-heals: on HTTP 400 it retries with the soul capped at
900 chars, then with no soul at all — the base prompt always rides in
full. Non-400 failures fail fast. Error snippet widened 160 → 900 chars
(the rejection reason previously clipped mid-message). Rust unit test
pins the cap ladder (base byte-identical at every rung); verified by the
CI installer build (no local Rust toolchain in the sandbox).

## v13.25.4 — Transcript↔utterance correlation reliability (2026-12-26)

Focused fix for the v13.25.3 correlation seam. Root cause: the shim used an
oldest-unconsumed rule — utterance A's audio could attach to transcript B
when A's transcript was missing/delayed or delivery was out of order.
Audit finding: Gemini Live `inputTranscription` carries `{text}` only (no
utterance/sequence id in the verified contract), so exact-id matching is
impossible without inventing fields. The sound substitute is a
**uniqueness proof**: audio attaches only when exactly one candidate can
own the transcript.

- **Correlation contract (`shim.ts` `correlateUtterance`)**: live utterance
  + any completed candidate → AMBIGUOUS; live alone → MATCHED (live);
  exactly one completed candidate → MATCHED; ≥2 → AMBIGUOUS; identical
  final text redelivered within 2 s of its match → DUPLICATE (can never
  steal a second utterance — legit repeats later still match); none →
  TEXT_ONLY. Non-matches post WITHOUT energy/variation/rate keys (never
  zero-filled, never stale). 20 s is expiry/cleanup only, not the matcher.
- **Lifecycle**: engine utterances now carry `startedAt` alongside
  `endedAt`, duration, mean energy, variation, peak, completion and
  consumption state; session reset (`connecting`) clears the log, consumed
  set and all counters — ids restarting at 1 in a new session cannot leak
  into the old session's records.
- **Diagnostics**: System Status shows correlation state + counters
  (completed / matched / ambiguous / expired / duplicates / text-only /
  pending) — real counts from the shim, never fabricated.
- **Tests**: new `v13-25-4-utterance-correlation.test.ts` (16 scenarios:
  normal, consecutive, delayed, missing→ambiguous, expired→fresh match,
  out-of-order, duplicate×2, legitimate repeat, ambiguous, playback
  isolation, hangover-live, interrupted-complete, session restart,
  bounded expiry, Bangla/English text-only) and
  `tests/test_v13_25_4_utterance_correlation.py` (5 Python pins: omitted
  features = unavailable ≠ zero evidence; Bangla/English/mixed text-only).
- **Gates:** pytest 916 passed / 19 skipped · vitest 261/261 · `tsc` clean ·
  audit 93/0/1. No installer built (user instruction).
- **Hardware truth:** NOT verified in the sandbox. Known residual: a
  duplicate redelivered >2 s after its match with a new utterance pending
  is indistinguishable from legitimate repetition at this seam (the
  pipeline finalizes each turn exactly once, so this is defense-in-depth
  territory, documented in code).

## v13.25.3 — Utterance boundaries + smart permission scope (2026-12-26)

Two P0s from the v13.25.3 master prompt. No EXE built (user instruction:
build only on request).

- **Real user utterance boundaries (engine):** v13.25.2 reset aggregates on
  the model's `turnComplete`, mixing response-time silence/playback into
  every emotion mean. Now the engine endpoints LOCALLY on measured PCM:
  an utterance opens after 2 consecutive above-floor frames (floor =
  normalized 0.04 ≈ RMS 0.01; the bar rises ×1.6 while the assistant plays,
  so speaker echo alone opens nothing) and ends after 1500 ms of continuous
  below-floor audio (hangover — natural pauses stay inside). Session stats,
  live utterance, completed utterances (FIFO queue of 3, unique ids) and
  assistant output are separate measurements; `turnComplete` no longer
  touches user aggregates. Server `interrupted` finalizes a substantial
  (≥4-frame) utterance as interrupted without splitting a fresh onset;
  documented `activityStart`/`activityEnd` are honored as corroborating
  boundaries when a model sends them. Mute discards an in-progress utterance
  (its audio was never sent, so it can never be mis-correlated).
- **Transcript correlation (shim):** a final user transcript consumes the
  oldest unconsumed completed utterance inside a 20 s window — or the live
  utterance snapshot if the transcript landed before hangover elapsed —
  exactly once by id. Delayed/duplicate transcripts and expired snapshots
  fall back to text-only analysis with voice features explicitly
  unavailable; stale audio is never attached (the v13.25.2 level-buffer
  fallback was removed for exactly this reason).
- **Smart permission scope (user-chosen):** five high-impact verbs park for
  an explicit human Allow/Deny — `trash` (R3), `send_message` +
  `submit_form` (R4), `empty_recycle_bin` + `shutdown_pc` (high-impact R2).
  The machinery never left (payload-bound HMAC tokens, 120 s expiry,
  single-use, AWAITING_APPROVAL, ConfirmResult, the banner): v13.14.2 had
  flipped every verdict to ALLOW; contracts now carry 77 ALLOW / 5 CONFIRM /
  1 DENY (run_shell). Chat parks via `approvals` in the reply; voice parks
  via `pending_approval` and VoiceEngine awaits the same banner (60 s →
  auto-deny). Caller-forged `approval_token` args fail schema validation
  (DENY) before verdict logic. Everything else — including all other R2
  writes/moves/clicks — stays instant.
- **Emotion accuracy:** negation handling in `text_emotion.py` — immediately
  negated markers ("ভালো লাগছে না", "not happy") are subtracted per
  occurrence, never flipped. Found by probe: a long sad Bangla utterance
  previously classified happy (0.85). Lexicon gaps filled: মনটা খারাপ /
  খারাপ লাগছে (sad), boring/বোরিং (frustrated). Sarcasm/ambiguous lines
  stay neutral (abstain > confident misread). Pitch/prosody remain
  officially unmeasured.
- **contextUpdate capability registry:** the broad model-name regex is now
  an evidence-based registry (3.8-live / 4-live / live-1 supported;
  2.5/3.1 not; unknown → startup hint only). The dedupe ref commits only
  when the engine actually sent the update.
- **Diagnostics:** System Status shows utterance state/id, endpointing
  mode, emotion confidence and per-feature availability (`null` =
  unavailable, never fabricated).
- **Gates:** pytest 911 passed / 19 skipped · vitest 245/245 · `tsc` clean ·
  audit 93/0/1. 11 legacy tests re-pinned to the new directive; 22 new
  Python pins (permissions + emotion accuracy) and 8 new TS pins
  (utterance lifecycle + correlation + registry).
- **Hardware truth:** NOT verified in the sandbox. On the user's PC:
  speak → pause naturally → speak again: two utterances, correct levels;
  ask to delete a file → Allow/Deny banner must appear before anything is
  trashed; Deny → file stays; Allow → file trashed. Say a long sad sentence
  → reply should be gentle, not cheerful.

## v13.25.2 — Voice intelligence: real measurement + per-turn emotion (2026-12-26)

Follow-up to the user's P1 finding on v13.25.1: the "real" System Status
counters were counting fixed event flags (0.15/0.4/0.5 emitted per
transcript/connection event), and the same fabricated level fed the emotion
features — nothing measured the microphone PCM. Fixed at the source:
- **Engine (`use-live-voice.ts`):** every mic callback now measures the REAL
  Float32 samples before downsampling (RMS, peak, mean-abs), a normalized
  0–1 level (`rms×4`, display only) is smoothed (attack instant, release
  ×0.72), and throttled (100 ms) `app.audio.measured` events carry the live
  level (in/out — out measured from the decoded assistant PCM), a cumulative
  processed-mic-frame counter + last-frame timestamp, voice-active estimate,
  per-UTTERANCE aggregates (mean energy, std-dev variation, peak, window
  seconds — reset on `turnComplete`/`interrupted`), and session diagnostics
  (mic permission, AudioContext state, socket state, chosen devices,
  fallback flags, playing). Muted: nothing streamed, nothing counted, level
  forced to 0 — mute can never read as speech. Raw audio is never retained.
- **Fake flags deleted:** `describeVoiceEvent()` no longer emits any level;
  levels reach the orb and the shim ONLY from measured events.
- **System Status (`shim.ts` + card):** frames_received = engine-processed
  mic frames, input/output levels = measured (output honestly `null` when
  unavailable), plus permission/selected-device-truncated/context/socket/
  fallback/playing rows; a fallback note explains itself. Device-list probe
  now triggers when EITHER kind is unnamed (was: both).
- **Emotion features honest:** each final user turn posts the engine's
  measured aggregates (energy/variation) and `rate` = transcript
  chars/second over the measured window (the Python contract — previously
  frames/sec). `state_view` now reports `uncertain` (neutral or <0.50
  confidence steers nothing) and `features_available` — pitch/prosody are
  ALWAYS false (no tracker exists; never invented).
- **Per-turn guidance (docs-verified):** Gemini 3.8 Live / 4 Live / Live 1
  support mid-session `contextUpdate` (it replaces the system instruction;
  tools untouched when omitted). The startup instruction's emotion block is
  marker-wrapped at mint time; after each analyzed turn the shim's
  `emotionHint` rebuilds base+new-block (old block stripped, never stacked)
  and the engine sends one deduped `contextUpdate`. Older models keep the
  startup hint only. Socket/model gates fail closed to a no-op.
- **Device honesty:** speaker-routing failure/unsupported now emits
  `app.device.fallback` + a pill notice and sets diagnostics (was silent);
  mic-permission probing + `devicechange` notices; denied-permission vs
  no-microphone produce different, fixable error messages.
- **VAD audit:** `voice.rs` sensitivity enums verified against the official
  Gemini Live docs (2026-12-26) — `START_SENSITIVITY_*`/`END_SENSITIVITY_*`
  in `realtimeInputConfig.automaticActivityDetection` are exactly as
  shipped; no Rust change needed. Barge-in lifecycle + cleanup paths pinned
  by tests (repeated/interrupt/stop/mute/devicechange).
- **Gates:** pytest 889 passed / 19 skipped · vitest 237/237 · `tsc` clean ·
  audit 93/0/1. No installer built (user instruction: build only on request).
- **Hardware truth:** NOT verified in the sandbox (no mic/speaker/WebView2).
  On the user's PC: speak loud/quiet → System Status levels + frames move;
  mute → zero; unplug mic → fallback note; sad turn → adapted reply same
  session (3.8-live); speaker pick on a setSinkId-less host → honest note.

## v13.25.1 — Voice settings: demo → wired (2026-12-26)

Audit finding (user asked "is it just a demo?"): the Settings → Voice
section saved five values and the live session read only two of them
(voice name + model). Input device, output device, VAD sensitivity and
barge-in were display-only — `getUserMedia` took no constraint, playback
had no sink routing, the Rust setup carried no `realtimeInputConfig`, and
the server-interrupt cut ignored the toggle. System Status audio counters
were hardcoded 0/null. All fixed, STONIC-patterns adapted (their Python
sounddevice picker + `automaticActivityDetection` block + measured output
levels are the reference; AURA uses WebRTC equivalents):
- **Input device:** exact `deviceId` constraint at session start; a
  missing pick falls back to the system default AND surfaces a pill notice
  (`app.device.fallback`), never a silent wrong mic.
- **Output device:** `AudioContext.setSinkId` feature-detected (WebView2/
  Chromium), failure keeps the system default.
- **VAD sensitivity:** new `voiceSettings.ts` parser feeds the mint; Rust
  stamps `realtimeInputConfig.automaticActivityDetection`
  START/END_SENSITIVITY_* into the locked setup from an allowlisted
  low|medium|high (garbage/absent omits the block → Google default).
- **Barge-in:** toggle gates the server-interrupt playback cut; the
  explicit UI interrupt now really cuts playback (`interrupt()` in the
  engine) instead of only unmuting.
- **Device list:** permission probe when ids are empty (fresh profile),
  numbered names for unnamed devices, empty-id entries dropped, denied =
  honest unavailable; Refresh devices button in Settings.
- **Enable voice:** START AI with voice off now lands in an honest STOPPED
  + reason (was: mint-less ERROR scream); typing keeps working.
- **Status counters:** real frames_received / input_level /
  last_frame_age_s from the level frames, reset per session.
Pins: `voiceSettings.test.ts` (6), `use-live-voice.devices.test.tsx` (7),
`v13-25-voice-settings.test.ts` (7), Rust unit tests in voice.rs (compile
via installer CI; sandbox has no cargo). Gates: pytest 884/19, vitest
209/209, tsc clean, audit 93/0/1. Device/sink behaviour is proven on the
user's PC (WebView2), everything else is test-pinned here.

## v13.25.0 — Emotion & Empathy System (2026-12-26)

A distinct system from the Soul (user-proposed design): AURA reads emotional
**signals** from the user's own words and steers its reply tone to match.
**Detection** (`runtime/myagent/emotion/`): a Bangla+English text lexicon
over 9 emotions (happy/sad/angry/frustrated/worried/confused/excited/calm/
neutral) with punctuation/caps signals; context trends over recent trusted
turns (repeated frustration, sustained low mood, mood shift); voice arousal
from coarse shell mic-level features only (energy mean/variation/rate —
Gemini Live exposes no pitch/energy API). **Fusion** re-weights text
candidates by voice closeness (voice never invents an emotion from loudness
alone) and context only strengthens a reading the current words started.
**Empathy** picks a strategy (comfort/deescalate/reassure/clarify/celebrate/
mirror/steady) behind a 0.50 confidence gate with a margin discount for
split evidence — thin or mixed evidence means no steering at all. The hint
reaches the planner after the Soul, still under the safety preamble, and
explicitly never announces the detected emotion; voice gets a short
delivery line appended to the Live setup instruction (Rust caps it at 2000
chars; the mint-retry-without-soul still protects voice start).
**Privacy:** nothing is persisted — bounded in-memory state (max 32
sessions), one `aura.emotion` log line per analyzed turn, the only store row
is the on/off prefs key; Settings → Emotion & empathy toggle (mirrored to
the runtime via MemoryManage `emotion_prefs`) gates chat hints, the voice
hook and analysis alike. Contract: MemoryManage gained emotion_prefs/
emotion_state/emotion_voice actions + energy/variation/rate fields (both
validate mirrors updated); still 14 IPC ops / 83 verbs. This release also
ships the foreground-window fix (14a3fc6): `activate_window` now scores
windows opened AFTER the snapshot (`current − before`), not the old set.
Pins: `tests/test_v13_25_emotion.py` (27), `v13-25-emotion.test.ts` (12).
Gates: pytest 884/19, vitest 189/189, tsc clean, audit 93/0/1. Real
foreground/voice behaviour is proven on the user's PC; the sandbox proves
the scoring seam, the gate, and the wiring.

## v13.24.0 — memory Phase 2: semantic search + automatic memory (2026-12-26)

Both remaining memory gaps closed (user's call):
**Semantic search.** Memories now carry vault-sealed embedding vectors
(schema v7 `memory_embeddings`, float32, same Fernet vault as the text).
Embeddings use the user's existing Gemini key (`gemini-embedding-001`,
768 dims — the same env resolution the chat providers use); writes enqueue
onto a background worker (save first, vectorize after), edits drop the
stale vector, forget/prune purge it. `search` fuses the old keyword
ranking with cosine similarity (vector-only hits need cosine >= 0.30 so
recency never rescues irrelevance); with no embedder configured the old
keyword order is bit-identical. The page chip shows the real indexed
count, and Reindex is real again: a backfill that reports
indexed/total/mode honestly. Files: `memory/embeddings.py` (embedder +
worker, fail-soft everywhere), manager hybrid search/backfill/stats,
schema v7.
**Automatic memory.** The existing Settings → Memory toggle
(automatic/categories/retention) now mirrors into the runtime
(`memory_prefs` settings row via MemoryManage `prefs`) and actually works:
after each trusted chat turn — and for each final user voice transcript —
one strict extraction pass (`memory/extract.py`) pulls durable facts the
user stated (name, preferences, projects, dates) in their own language,
max 3/line, secrets re-filtered, categories honored, toggle off = zero
provider calls. Rows land as provenance `automatic` (page-labeled,
deletable, recallable); untrusted screen text can never extract. Retention
days prune on save, as the Settings hint always promised. Contract:
MemoryManage gained stats/reindex/prefs/extract actions + automatic/
categories/retention_days fields (both validate mirrors updated).
Pins: `tests/test_v13_24_memory_phase2.py` (13), `v13-24-memory.test.ts`
(5). Gates: pytest 852/19, vitest 177/177, tsc clean, audit 93/0/1.
Installer rebuilt (v13.24.0). Live embedding quality is proven on the
user's PC (sandbox has no key); every code path degrades to keyword
search without one.

## v13.23.0 — Memory page wired to the real store (Phase 1) (2026-12-25)

The Memory page was Soul's old disease: /v1/memory lived in a browser-local
store the chat/voice engine never read, while the real (vault-sealed,
consent-gated) memories sat in the runtime unreachable from the page. Now
the shim delegates every /v1/memory route to the bridge /records/memory ->
MemoryManage (the same store `remember_memory` writes and auto-recall reads),
so page adds are recallable in chat/voice and chat-saved facts show on the
page. Page types map to runtime kinds both ways (semantic<->fact,
preference, episodic<->other, task_outcome<->project). Pre-wiring local
memories import into the runtime once on first load (removed locally only
after they land); a down runtime answers 503, never a fake empty list.
The bridge gained explicit limit/text/kind passthrough + a search route,
MemoryManage gained `limit` in the generated IPC contract (both
`validate()` mirrors reject unknown fields — without it the live calls
would fail while sandbox tests stayed green), and list clamps lifted
100 -> 300. "Reindex" is now honestly "Refresh" (keyword search scans the
live store; vector search remains off, Phase 2 undecided). Pins:
`gen1/lib/v13-23-memory.test.ts` (10, stateful fake runtime),
`tests/test_v13_23_memory_wiring.py` (4). Gates: pytest 839/19, vitest
172/172, tsc clean, audit 93/0/1. Installer rebuilt (v13.23.0).

## v13.22.2 — voice setup schema fix: the missing `items` (2026-12-25)

Google's Live server closed every session with code 1007:
`function_declarations[42].parameters.properties[paragraphs].items:
missing f...` — the Rust `include_str!` embeds `contracts/voice_tools.json`
verbatim as the session tools, and `write_document.paragraphs` was an
`array` with no `items`. The API key was fine (mint succeeded); the SETUP
was rejected, so voice could not start at all. Fixed at the source:
`paragraphs` gains `items: {type: string}`; `edit_spreadsheet.cells` and
`fill_form.values` declare `properties: {}` (free-form maps). The
generator now validates every voice declaration at generation time
(`_validate_voice_params`, Google-strict rules) so this class fails in
CI, never on the user's microphone. 5 pins in
`tests/test_v13_22_2_voice_schema.py`. Gates: pytest 835/19, vitest
162/162, tsc clean, audit 93/0/1. Installer rebuilt (v13.22.2).

## v13.22.1 — field fixes: window-callback crash + voice token start (2026-12-25)

From the user's own runtime-6.log after installing v13.22.0 (the sandbox
cannot reproduce either bug — both are Windows/Google-facing):

- **Window verbs crashed on real Windows** (`close_window`, `focus_window`,
  `type_keys`, `scroll`: "expected WinFunctionType instance instead of
  WinFunctionType"). `_configure_user32` pinned `EnumWindows.argtypes` on
  the process-global user32 function to a private callback type, and each
  caller built its own distinct WINFUNCTYPE class — Windows enforces
  callback-type identity, Linux test rigs did not. Fix:
  `_shared_enum_cb_type()` (ONE type per process, shared by window_manager
  and apps) and NO argtypes pin on the global function — callback
  instances carry their own full-width prototype. This also un-breaks
  pygetwindow, whose private callback type was being rejected under
  AURA's pin. Pins: updated v13.14/v13.13 signature tests +
  `tests/test_v13_22_1_field_fixes.py` (5).
- **Voice would not start** (every START AI failed at token mint; the
  user pressed START repeatedly, each attempt logging SoulGet ok then a
  bare `E_LIVE_TOKEN_REQUEST`). Three-layer fix: (1) Rust merges the Soul
  into the SINGLE systemInstruction part (same shape as the long-working
  pre-Soul setup) instead of a second part; (2) mint errors now carry
  Google's HTTP status + a short sanitized message (or the transport
  kind) instead of one bare code; (3) VoiceEngine retries the mint ONCE
  without the Soul before surfacing an error — the Soul can never take
  voice down. `mapErr` separates key-rejected (401/403) from network.
- Gates: pytest 830 passed / 19 skipped, vitest 162/162, tsc clean,
  audit 93/0/1 (incl. dev_bridge 13/13). Installer rebuilt from this
  commit (v13.22.1); v13.22.0 exe should be replaced.

## v13.22.0 — Tier 4 finalized: local grounding seam + ROI crop + snap-to-UIA + PiP-lite (2026-12-20)

Tier 4 (local grounding model + virtual-desktop/PiP) is now built to the
limit of what is interfaceable and testable off the user's Windows machine.
The two hardware halves — an actual GPU grounding model (UI-TARS-class) and a
separate Windows session for true PiP — remain real-machine steps: they are
documented here and wired, never simulated.

- **Local grounding rung (Rung 1.5):** `make_http_grounder(url)` in
  `tools/vision_control.py` POSTs the frame to a loopback endpoint
  (`AURA_GROUNDING_URL`, e.g. a UI-TARS/OmniParser-class server on the user's
  own GPU) and reads back one point (0..1 or thousandths, normalized by
  `_norm_coord`). It runs BEFORE the cloud vision rung; a miss, a dead
  endpoint, or bad coordinates are recorded in `attempts` and the cloud
  ladder takes over — a coordinate is never invented. Unset = today's ladder,
  byte for byte.
- **ROI crop:** when the foreground window is clearly smaller than the frame,
  the pixel rungs (local + cloud + grid) see only that window's crop —
  sharper and cheaper — and coordinates map back by the crop offset
  (origin-aware; evidence carries the screen-abs `roi` rect). Degenerate,
  full-frame, or unreadable rects keep the full frame.
- **Snap-to-element:** a vision point that lands on a real UIA element is
  replaced by that element's exact rect centre (`snapped`/`rect` evidence,
  label upgraded to the element's own name). Any UIA failure leaves the
  vision point untouched.
- **PiP-lite foreground restore:** passive `capture_window` records the
  foreground title first and puts it back if the capture path moved focus
  (`foreground_restored` evidence). Intentional clicks are never restored —
  the user asked for them. A true separate-session PiP needs a second
  Windows session on the real machine; this is the honest subset.
- **No new verb:** 83 verbs / 82 voice tools unchanged; `attempts` gains
  `roi:*` / `local:*` entries on the pixel rungs (one v13.1 pin updated).
- 18 new pins in `tests/test_v13_22_tier4_grounding.py`. Gates: pytest
  825 passed / 19 skipped, vitest 162/162, tsc clean, audit 93/0/1,
  dev_bridge 13/13.

## v13.21.0 — SOUL finalized: wired to the runtime (was a local mirage) (2026-12-25)

The Soul page previously saved only to WebView localStorage (shim.ts
admitted it: "local stores … until each surface is wired"); the planner
prompt and voice instruction never saw the text, while the page claimed
it applied to the next reply. Finalized end to end:

- **Store:** settings table key='soul' via `orchestration/soul.py` —
  reviewed DEFAULT_SOUL (name/identity/style/5 principles), hard caps
  (name 40, identity/style 600, ≤12 principles × ≤200 chars) enforced in
  BOTH the SoulPut IPC schema and validate_soul; over-cap writes are
  E_SCHEMA_INVALID, never silently truncated. Blank soul renders an
  empty prompt (built-in persona alone — pre-soul behaviour).
- **Chat:** SoulGet/SoulPut IPC ops (12 → 14 ops); the rendered block
  rides build_messages AFTER SECURITY_PREAMBLE and the reviewed persona
  ("tone and identity only — rules win conflicts"), read fresh per
  command so a save applies to the next reply, as the page promises.
- **Voice:** the Python-rendered prompt (SoulGet.prompt — one rendering
  source of truth) travels through create_gemini_live_token into the
  Live systemInstruction as a second part; Rust re-sanitizes hard
  (trim, 2000-char cap, control-char strip), following the model-id
  hardening pattern. A Rust unit test pins the append/cap/strip.
- **Page:** Reset-to-defaults button (uses SoulGet.defaults), per-field
  caps shown as hints + maxLength. Verb counts unchanged (83/82 — IPC
  ops are not verbs); 0 approval words. Pinned by
  tests/test_v13_21_soul.py (17 tests). Gates: pytest 807 passed /
  19 skipped, vitest 162/162, tsc clean, audit 93/0/1, dev_bridge 13/13.
  Installer still deferred.

## v13.20.0 — Tier 3 pair: WGC window capture + app-recipe memory (2026-12-25)

The two remaining Tier-3 items the user picked, both behind safe fallbacks:

- **WGC window capture (`perception/wgc_capture.py`):** capture_window now
  grabs through Windows.Graphics.Capture (the window's own surface — clean
  even when occluded) via a `WindowCapture` selector wired in wiring.py.
  ANY WGC failure falls back to the proven mss rectangle grab, and the
  evidence says which path took the picture (`capture_backend: wgc|mss`,
  plus `capture_note` naming the failure on fallback). Worst case on a
  machine where the blind-written D3D11 readback misbehaves is exactly
  the old behaviour, with the reason logged for the next fix round.
- **App-recipe memory (`orchestration/recipes.py` + `RecipeStore`, schema
  v6):** a COMPLETED multi-step run is remembered against its goal
  (≥2 steps, session/approval slots stripped). A similar future goal
  (Jaccard ≥ 0.8 on normalized tokens; the app word differing scores 0.6
  and never matches) offers the proven sequence to the planner as an
  untrusted-framed hint — reuse/adapt, still verified, never blind replay.
  New verbs `list_app_recipes` (R0) and `forget_recipe` (R1) make the
  memory visible and erasable. The v6 migration also backfills the
  reminders table for pre-v13.15 databases (it only existed in the v1
  block — a latent gap since v13.15, now closed).
- 83 verbs / 82 voice tools (0 approval words). Pinned by
  tests/test_v13_20_wgc_recipes.py (14 tests). Gates: pytest 790 passed /
  19 skipped, vitest 162/162, tsc clean, audit 93/0/1, dev_bridge 13/13.
  Installer still deferred per the user ("পরে") — release serves v13.18.0;
  v13.19.0 + v13.20.0 ride the next build.

## v13.19.0 — Office hybrid GUI+API step 2: live COM (2026-12-25)

Step 1 edited Office *files*; step 2 drives the already-open Word/Excel
windows through COM (tools/office_live.py — GetActiveObject, house-style
injected backend, lazy import):

- **`office_status` (NEW, R1, read-only):** Word/Excel running flags + open
  document/workbook names. A closed app reports ``running: false`` — data,
  not an error. Missing pywin32 fails loudly naming the backend.
- **`office_insert_text` (NEW, R2, voice):** type at the cursor of the open
  Word document (Selection.TypeText), verified by the Content.Text length
  delta. No Word / no document open → named ToolFailed.
- **`office_set_cell` (NEW, R2, voice):** set a cell in the open workbook
  (active or named sheet), verified by re-reading the cell. This is the
  path that works while Excel holds the file lock step 1 honestly refuses.
- 81 verbs / 80 voice tools (0 approval words). Pinned by
  tests/test_v13_19_office_live.py (10 tests: fake-backend wiring, address
  normalization, loud off-Windows failure). The COM object calls themselves
  are Windows-only and verified on the user's machine (loud-failure design).
  Gates: pytest 776 passed / 19 skipped, vitest 162/162, tsc clean,
  audit 93/0/1, dev_bridge 13/13. Installer NOT rebuilt (user: "পরে") —
  the windows-msi-latest release still serves v13.18.0.

## v13.18.0 — Office hybrid GUI+API step 1: native file APIs (2026-12-25)

The stepwise screen-control programme reaches Tier 3's first slice. Office
work was GUI-only before (and file *writing* didn't exist at all —
`read_document` only reads). Hybrid step 1 uses each app's native file API
with the GUI path untouched as fallback, verified read-back on every write:

- **`write_document` (NEW, R2, voice):** create a NEW .docx via python-docx
  (title + paragraphs) instead of typing into Word's GUI. Refuses overwrite
  (house rule); re-opens the file and compares every line before claiming
  success.
- **`edit_spreadsheet` (NEW, R2, voice):** set cells by address via openpyxl
  (creates the workbook/sheet when missing, edits in place otherwise).
  Read-back verification; formulas are written but honestly reported as
  unverified (openpyxl cannot recompute cached values). A file Excel holds
  open fails naming the lock — then the GUI path is the fallback.
- Both obey the allowed-folders path guard (FILE_VERBS — dest is `path`).
  Step 2 (live COM against the already-open Word/Excel window) and
  PowerPoint (python-pptx decision) are explicitly next slices, not here.
- 78 verbs / 77 voice tools (0 approval words). Pinned by
  tests/test_v13_18_office_hybrid.py (11 tests). Gates: pytest 766 passed /
  19 skipped, vitest 162/162, tsc clean, audit 93/0/1, dev_bridge 13/13.
  Installer rebuilt at the user's "বানাও" — this release is the first to
  carry v13.16.1 + v13.16.2 + v13.17.0 + v13.18.0 in one EXE.

## v13.17.0 — screen-control upgrade: window/tab verbs fixed (2026-12-25)

User field report: "কোন ট্যাপ নিজে থেকে মিনিমাইজ ক্লোজ করতে পারে না
ম্যাক্সিমাইজও করতে পারে না" — tabs/windows could not minimize/close/maximize
by themselves. Root causes found and fixed (research Tier 1–2, stepwise,
prior behavior preserved):

- **`set_window_state` (NEW verb, R2, voice):** minimize/maximize/restore by
  window title via HWND (SW_MINIMIZE/SW_MAXIMIZE/SW_RESTORE); the resulting
  state is read back from Windows (IsIconic/IsZoomed) and mismatches fail.
- **`close_browser_tab` rewritten:** the v13.14 blanket refusal ("AURA no
  longer has its own browser tabs") is gone — it now drives the user's OWN
  Chrome: select the named tab (UIA click), focus, Ctrl+W, with a
  list_tabs read-back. No Chrome window → loud failure, never a fake close.
- **`close_window` rewritten:** PostMessageW(WM_CLOSE) + an is_window poll
  (Win32Api.close_window/window_state, signatures pinned in
  _configure_user32). An app asking about unsaved work is reported, not
  forced (the old best-effort pygetwindow path is gone).
- **Pattern-first click ladder (Tier 1):** wait-until-enabled (bounded poll,
  still-disabled fails loudly) → scroll into view → UIA Invoke pattern →
  physical click at the rect centre → vision ladder. `via: invoke|physical`
  is reported honestly.
- **Set-of-Marks (Tier 2):** analyze_screen draws numbered boxes from the
  UIA rects it already collected onto the screenshot (no extra model) and
  returns the `marks` grounding list (capped at 40, honest truncation flag).
- **DPI awareness (Tier 1):** the sidecar sets PerMonitorV2 at startup
  (ensure_dpi_awareness) so screenshots, UIA rects and SendInput share one
  physical coordinate space on scaled (125%/150%) displays.
- **AutomationId (Tier 1):** snapshot rows carry `automation_id`; find falls
  back to an exact automation_id scan when no title matches.
- 76 verbs / 75 voice tools (every ALLOW verb; 0 approval words anywhere).
  Pinned by tests/test_v13_17_window_screen.py (20 tests). Gates:
  pytest 755 passed/19 skipped, vitest 162/162, tsc clean, audit 93/0/1,
  dev_bridge 13/13.

## v13.16.2 — full autopsy round: 6 bugs found & fixed (2026-12-25)

User-requested A-to-Z review (every new handler read line by line, policy
gate, voice path, local intents, frontend replies, connectors/backends via
the suite). Fixes, each with a regression pin in
`tests/test_v13_16_2_autopsy.py`:

1. **Policy hole (security):** the allow-list guarded `path` but never
   `dest` — copy/move/zip/unzip could write anywhere (e.g. Startup).
   `DEST_VERBS` now gets the same guard when `dest` is given.
2. **Calculator hang:** `9**9**9` computed a ~10^8-digit number (hang/OOM
   from one utterance); `1e308*10` yielded non-finite `inf` evidence.
   Exponents must be plain literals ≤ 1000; non-finite and >4096-bit
   results refused.
3. **Search roots:** `search_files` walked a hardcoded home list including
   Pictures (not an allowed root); now searches the engine's allow roots.
4. **Rename crash:** Windows-invalid names (`a:b`, trailing dot) raised
   raw OSError from `Path.rename`; validated up front.
5. **DOCX tables:** table cell text was dropped by `read_document`.
6. **Dead park machinery removed:** `_park_voice_approval` + the
   `pending_approval` IPC log branch (unreachable since v13.14.2).

Read-and-verified clean: voice rescue widening (R5 still refuses), reminder
store (fires once, survives restart), zip-slip guard, overwrite refusals,
local-intent false-positive surface ("unlock" never locks), clipboard/lock/
shutdown honest failures off-Windows. Not provable in the Linux sandbox
(real-Windows paths: clipboard, LockWorkStation, SHEmptyRecycleBin,
shutdown.exe, UIA clicks) — covered by loud-failure tests + the user's own
testing of the v13.16.0 build. Audit gained pins: no "press Allow" in
voice.rs, no approval promise in the planner preamble.

## v13.16.1 — expel the approval WORDS (2026-12-25, user field report)

The card UI was removed in v13.14.2, but its language survived in prompts:
the voice system prompt still told the model to tell the user to "press
Allow in the banner" (no banner exists), the planner preamble said screen
descriptions happen "after the user's approval", local-intent plan reasons
said "(the gate still asks)", `formatReply` kept a "press Allow or Deny"
sentence, and Settings still showed an "Ask before sensitive actions"
toggle. All removed/reworded; five regression pins added
(`tests/test_v13_16_no_approval_words.py`).

Functional companion bug: the voice rescue in `handle_tool_invoke` only
re-decided R2 verbs as trusted, so R3/R4 verbs called by voice (trash,
send_message, submit_form) were refused and the model improvised. The
rescue now covers every risk class (R5 still refuses — contract DENY).
The dead park machinery (runtime `_park_voice_approval`, frontend banner
emit) is left inert: approvals are always empty, nothing parks.

## v13.16.0 — every skill by voice (2026-12-25)

User directive ("আমিই তো বলব": the user speaks the instruction himself, so
voice gets exactly the chat rule — the instruction is the consent). The
32 verbs that were chat-only (file ops, messaging/forms, shutdown/recycle,
window geometry, screen capture/record, Wi-Fi/Bluetooth switches, document
and page reading…) are now declared for voice: **74 voice tools = every
contract-ALLOW verb**. `VOICE_R2_OK` becomes `VOICE_RISK_OK` (27 names:
the R2/R3/R4 verbs). The one verb still never declared is `run_shell` —
R5 DENY in the contract on every path, voice included; that is a contract
constant, not a voice restriction. Skills page derives it live:
75 things · 74 run instantly · 74 by voice.

## v13.15.1 — the tail of the 14: Recycle Bin + timed shutdown (2026-12-25)

`empty_recycle_bin` (SHEmptyRecycleBin, R2), `shutdown_pc {in_minutes 1..1440}`
(fixed `shutdown /s /t` argv, shell=False, ≥1-minute grace) and
`cancel_shutdown` (`shutdown /a`) complete the round: 75 verbs, 74 instant,
1 DENY. All three are deliberately **chat-only** — never on the voice list —
so a misheard word can never empty the bin or power the PC off. Off-Windows
they fail loudly (Linux's own shutdown dialect is never guessed at).
Counts: pytest/vitest follow the new pins (75 things · 74 instantly ·
42 by voice).

## v13.15.0 — "add all 14": seventeen everyday verbs + voice for the chat-only four (2026-12-25)

The user's requested skill round (all 14 suggestions accepted in one go). The
contract grows 55 → 72 verbs; 71 run instantly (0 approval — the instruction
is the consent), only `run_shell` stays DENY. Voice grows 28 → 42.

New verbs (all evidence-carrying, all failing loudly without a backend):
- **Files:** `search_files` (name search inside Documents/Desktop/Downloads/
  Pictures), `rename_file` / `copy_file` / `move_file` (refuse to overwrite),
  `zip_folder`, `unzip_archive` (zip-slip entries refused), `read_document`
  (PDF/Word/Excel text via PyMuPDF + python-docx + openpyxl — new lock pins,
  collected by the installer).
- **Everyday:** `get_clipboard` / `set_clipboard` (pywin32 clipboard),
  `list_windows` (WindowManager enumeration), `lock_pc` (LockWorkStation),
  `calculate` (AST-whitelisted arithmetic only — eval never sees an
  unvetted tree), `set_reminder` (new `reminders` table + ReminderStore;
  due texts ride the user's next interaction via `due_reminders`, each
  delivered exactly once — there is no background ticker, and the reply
  copy says so).
- **Reading & media:** `read_image_file` (photo of a page/bill → vision
  model transcript, labelled AI-generated), `play_media` (a media file, or
  the first media file of a folder, via the default player),
  `search_browser` (Google results in the user's own Chrome — the system
  browser path, never AURA's own), `browser_key` (back/forward/reload keys
  to the open Chrome window).
- **Voice joins:** `write_file`, `read_file`, `remember_memory`,
  `forget_memory` were chat-only; they now ride voice too (`VOICE_R2_OK`
  grows 3 → 6: + write_file, forget_memory, read_image_file). New verbs
  search_files/get_clipboard/set_clipboard/calculate/list_windows/lock_pc/
  play_media/search_browser/set_reminder also declare for voice.
- **Offline chat intents** (`local_intents.py`): lock ("পিসি লক করো"),
  calculate ("45*12 কত হয়" — parses the raw goal so parentheses survive),
  reminder ("৫ মিনিট পর … মনে করিয়ে দিও", clock times too — the reminder
  intent runs before recall so it never steals "মনে রাখো"), window list,
  clipboard read, find-file. "unlock" locks nothing.
- **Frontend:** friendly `formatReply` lines for all new verbs (🧮 = result,
  ⏰ reminder lines, window/file lists render as lines) + the ⏰ due-reminder
  prefix. Skills page counts derive from the registry: 72 things, 71 run
  instantly, 42 by voice. Categories stay at ten (no "Other").

Verification: pytest 722 passed / 19 skipped (26 new in
`tests/test_v13_15_new_skills.py`), vitest 162/162 (5 new reply pins),
tsc clean, audit 92/0/1, dev_bridge 13/13. Installer remains on the user's
hold — not re-run; the new deps are pinned in `requirements.lock` and
collected (`--collect-all fitz/docx`, openpyxl/lxml hidden imports) ready
for the next build.

## v13.14.4 — Skills prose truthfulness (2026-12-25)

- **Stale page prose fixed at the generator:** `send_message`/`submit_form` still showed
  the removed `approval_token`; `read_page` still mentioned tab references;
  `record_screen` prose said 2..120 against the real 2..10 schema; `system_doctor` showed
  `Needs: {}` and `recall_memory` showed a raw dict repr. All corrected via `PROSE_EN`
  overrides (the v7 model export stays untouched), pinned by test.
- Page now also hides the `Needs:` line for `none`-argument verbs.
- Gates: pytest 696 passed / 19 skipped, vitest 157/157, tsc clean, audit 92/0/1,
  dev_bridge 13/13. Installer still on HOLD per user directive.

## v13.14.3 — Skills QA pass: many-way verification + pins (2026-12-25)

- **Verified end-to-end in many ways:** policy registry ⇄ contract ⇄ desktop registry
  field parity for all 55 verbs (risk class / verdict / approval / category /
  description), voice lists mirror (28 = 28), all 55 humanized titles eyeballed
  (`wifi` → `Wi-Fi` fixed), no stale approval wording left on the page.
- **Fix:** `open_folder` sat alone in an "Other" group — now under Files & shell
  (10 groups, no orphans; pinned by test).
- **Pins added so it cannot drift silently:** Python parity tests (registry fields +
  voice-list mirror) and 3 new Skills page tests (group subtitles, Needs-line only
  when the verb takes arguments, per-row voice chip, case-insensitive/category search,
  honest empty state).
- Gates: pytest 696 passed / 19 skipped, vitest 156/156, tsc clean, audit 92/0/1,
  dev_bridge 13/13. Installer still on HOLD per user directive.

## v13.14.2 — approval card removed system-wide; Skills redesigned (2026-12-25)

- **No Allow/Deny card anywhere (user directive):** "এই অপশনটা পুরোপুরি রিমুভ করে দাও —
  আমি তো নির্দেশনা দিচ্ছি।" Every verb's contract verdict is now ALLOW with no approval
  requirement, chat and voice alike; approval-required 18 → **0**. Risk classes still
  describe each action (timeouts/scopes unchanged); `run_shell` stays the single DENY.
  What deliberately remains in code: the policy engine's scope guards — the file
  allow-list and the untrusted-content rule (screen/page text still cannot author
  actions). The voice path's R2 rescue now lands on ALLOW (spoken screen verbs execute
  instead of parking); `submit_form`/`send_message` no longer take an `approval_token`.
- **Skills page redesigned friendly (user's call):** plain human titles ("Get weather",
  technical verb id small beside it), category cards with one-line plain subtitles
  ("Apps & windows — Open apps and bring windows to the front"), badges "runs instantly" /
  "not allowed", filters Everything / Runs instantly / By voice, header counts
  "54 run instantly · 1 not allowed · 28 by voice". No risk-class jargon on the page.
- Gates: pytest 694 passed / 19 skipped, vitest 153/153, tsc clean, audit 92/0/1,
  dev_bridge 13/13. Installer stays on HOLD per user directive until he asks.

## v13.14.1 — Skills page finalized (2026-12-25)

- **Skills counts now sum honestly:** the header shows all three buckets —
  `36 automatic · 18 need approval · 1 denied · 28 voice` (the denied verb is
  `run_shell`, R5; before, it sat in none of the buckets and 35+19 read as 54
  of 55). Loading state added (no more "no matches" flash), and each verb row
  now shows its argument spec line when it takes arguments.
- **Installer workflow dangling resource fixed:** the v13.14.0 run failed at
  "Build Windows MSI" because `tauri.conf.json` still bundled the removed
  `ms-playwright` directory. Entry deleted; workflow is green-shaped again.
  Per user directive the installer build stays on HOLD until he asks.
- Gates: pytest 693 passed / 19 skipped, vitest 153/153 (2 new Skills tests),
  tsc clean, audit 92/0/1, dev_bridge 13/13.

## v13.14.0 — field-log P0.2 fixes (2026-12-25, from runtime-5.log)

- **open_app crash fixed (the `_argtypes_` TypeError):** `_configure_user32` stored the
  bare `WINFUNCTYPE` factory as EnumWindows' argtype (`getattr(ct, "WINFUNCTYPE", None)
  or ct.CFUNCTYPE` short-circuits because a class is truthy) — every EnumWindows call
  raised, so app activation died and URI opens "completed" in ~30 ms with nothing
  visible. The factory is now CALLED (`_winfunc(BOOL, HWND, LPARAM)`), `apps.window_title_for`
  uses the same discipline, and its poll helper degrades to "" instead of crashing a launch.
  Pinned by a regression test with a present-but-uncalled WINFUNCTYPE fake.
- **screen_click grab crash fixed:** `ScreenCapture` now exposes `grab_rgb()` (the
  protocol shape VisionControl consumes); the doctor capture probe uses it too.
- **explain_screenshot is R1 (user directive):** "স্ক্রিনে কি দেখা যাচ্ছে" runs
  immediately — no Allow/Deny card. Trade-off recorded: the screenshot goes to the
  user's own configured provider with no second confirmation.
- **AURA's own managed browser REMOVED (user directive):** tabview deleted, executor
  always opens links in the system default browser (Chrome), `read_page` is a bounded
  HTTP fetch (`HttpFetchBackend`), Playwright/Chromium out of requirements, packaged
  entry, and the installer workflow. play_youtube confirms via the foreground Chrome
  window title; it has no other path left to fail through except Windows itself.
- Approval-required contracts: 19 → 18. Gates: pytest 693 passed / 19 skipped,
  vitest 151/151, tsc clean, audit 92/0/1, dev_bridge 13/13.

## v13.13.1 — P0.1 foreground activation hardening (2026-12-25)

Focused hardening of v13.13.0's activation work — same architecture, five fixes:

- **FIX 1 honest executor evidence** (`executor.py`): `open_app` / `open_url` /
  `open_windows_settings` / `play_youtube` / `open_folder` no longer get an
  unconditional `ok=True, verified=True`. Evidence now separates the two facts:
  `ok` = the launch was accepted (`launched` / `shell_accepted` / `opened`,
  preserved verbatim and echoed as `launch_ok`), `verified` = the WindowManager
  VERIFIED the foreground (`foreground_ok`, plus the activation `note`).
  A started process behind other windows is reported exactly that way — never
  as a verified, visible success. Non-window verbs are untouched. The verifier
  (`orchestration/verifier.py`) refuses `ok` for any window verb whose carried
  activation verdict did not succeed, and the chat reply (`backend.ts`) now
  says "🪟 Brought to the front" or "🪟 Opened, but Windows kept it behind…".
- **FIX 2 64-bit handle safety** (`window_manager.py`): `_configure_user32`
  pins argtypes/restype for every user32 call — `GetForegroundWindow` returns
  `wintypes.HWND`, the EnumWindows callback is `WINFUNCTYPE(BOOL, HWND,
  LPARAM)`, pid out-params are `POINTER(DWORD)`, `GetWindowRect` writes a real
  `_RECT` (four c_int32 LONGs). Before this, ctypes' default 32-bit int restype
  truncated pointer-sized HWNDs on 64-bit Windows. Same pinning applied in
  `apps.window_title_for` and `perception/events.windows_foreground`.
- **FIX 3 correct window matching**: `find_window` keeps exact-pid identity
  first, then ranks token candidates — a window that APPEARED during this
  launch (pre-launch hwnd snapshot in `launch`/`start_uri`) beats pre-existing
  ones, browser-suffix titles ("- Google Chrome", "- Microsoft Edge",
  "— Mozilla Firefox") beat bare substrings, and `prefer_classes` is a HARD
  filter (Chrome_WidgetWin_1 / MozillaWindowClass for links, CabinetWClass for
  folders, ApplicationFrameWindow for Settings). An unrelated window that
  merely contains the word "youtube" is never activated.
- **FIX 4 own-window rect**: `get_window_rect` previously referenced
  `self.user32` / an undefined `_RECT` / unimported names — it raised on every
  call. It now goes through the initialized `Win32Api` backend (pinned
  signatures) and returns None on refusal; `own_window_rect` degrades to None
  (found / not-found / rect-failure / no-Windows-API all tested).
- **FIX 5 real Windows tests** (`tests/test_window_activation_win11.py`, now
  11 tests): all seven spec scenarios — Chrome foreground (isolated temp
  profile), YouTube in the system browser with class+title proof, Settings
  foreground, minimized-window restore, existing-browser reuse, honest
  denial, and no-unrelated-window-changed — plus an end-to-end Executor test.
  They are opt-in (`AURA_WIN_IT=1`, Windows only) and were NOT run in the
  Linux sandbox: mock tests prove the workflow, only the user's PC proves
  Windows (see the run command in that file's docstring).

Gates: pytest **694 passed / 20 skipped** (11 of the skips are the real-Windows
tests), vitest **151/151**, tsc + build clean, audit **92/0/1**, dev_bridge
**13/13**. Version 13.13.1 across the pinned files.

**Installer built (2026-12-25, on the user's explicit instruction lifting the
hold):** workflow run 51710058181 on windows-latest — frozen-runtime self-test
pass, silent MSI install/uninstall pass, version-rollback e2e pass — published
to the `windows-msi-latest` GitHub Release as `AURA_13.13.1_x64-setup.exe`
(359.2 MB, NSIS) and `AURA_13.13.1_x64_en-US.msi` (445.0 MB), legacy fixed
names updated too. Unsigned (no signing secrets configured — SmartScreen may
warn). The real-Windows activation tests above remain opt-in on the user's PC;
building the installer does not run them.

## v13.13.0 — P0 foreground window activation & focus management (2026-12-24)

The user's master fix: AURA opens apps but they stay BEHIND the active window —
what AURA opens must become visible/foreground whenever Windows permits, and a
started process must NEVER be reported as success without verifying the window.

**Source audit first** (per the spec): `apps.py` already had `activate_title`
(round-2), the executor's `_open_*` spread the launcher's evidence, `media.py`
merges `start_uri`'s output into play evidence — so the fix EXTENDED those seams
instead of adding a second launcher (spec §2.1). One capability genuinely did
not exist anywhere: File Explorer **at a path** (spec §5F).

- `runtime/myagent/tools/window_manager.py` (NEW): the central **WindowManager**
  — pid-first then title-token identification (never a similar-word guess; AURA's
  own pid/title window is never a target), bounded readiness wait, `IsIconic` →
  `SW_RESTORE` (9) on the TARGET only, activation sequence (switch →
  SetForegroundWindow → BringWindowToTop → switch → foreground check, bounded
  re-enumeration retries with 0.2 s sleeps — no focus-stealing loops), final
  **verification via `GetForegroundWindow`**, and the §12 WINDOW ACTIVATION
  DIAGNOSTICS report naming the real failing stage. No AttachThreadInput, no
  thread hijack (§6). Real user32 answers on Windows; off-Windows the verdict is
  `windows_api: unavailable` — honest, never a fake foreground.
- `apps.py`: `WindowsLauncher.activate_window(pid, token)` is THE seam — every
  launch path (`launch`, `start_uri`) returns `activation` + `activated_window`
  in its evidence (Chrome's single-instance handoff falls back to the title
  token; `activate_title` stays as a compat wrapper); new `open_folder` (argv-
  only Popen to explorer.exe at a validated directory) + module-level
  `resolve_folder` (known names → the real `%USERPROFILE%` folders, %VAR%
  expansion, existing-directory check, loud ToolFailed otherwise).
- `executor`: `_open_folder` handler + TOOLS entry; `gen_contracts`: `open_folder`
  R1/ALLOW (no card — the policy table supplies scope/timeout); voice 27 →
  **28** — chat registry + voice now both reach open_app / open_url /
  open_windows_settings / play_youtube / open_folder (spec §9, proven by test).
- **§26 own-UI guard**: `WindowManager.own_window_rect()` + `ComputerUse.own_rect`
  — analyze drops AURA's own elements from the inventory, find returns an honest
  miss when the only match sits inside AURA's window, click's vision rung
  refuses coordinates there (screen_click remains the intentional path for
  AURA's own UI); wired in `wiring.py`.
- **Tests**: `tests/test_v13_12_window_manager.py` (24 — the spec's §11
  scenarios: launch/restore/background/denial-with-bounded-retries/missing
  window/exited pid/multi-window-per-process/own-never-targeted, the §7 result
  shape with runtime values, the §12 report lines, §9 reachability) and
  `tests/test_window_activation_win11.py` (3 REAL Windows integration tests:
  skip unless win32 AND `AURA_WIN_IT=1` — they open one benign window, assert
  the verdict's structure and honesty, touch no system settings, and never
  force a success).

Gates: pytest **668 passed / 12 skipped** (9 → 12: +3 real-Windows, skipped off
Windows), vitest **151/151**, tsc + build clean, audit **92/0/1**, dev_bridge
**13/13**. Version 13.13.0 across the pinned files.

**Honest limits (unchanged):** this sandbox is Linux — the REAL Windows
integration tests and the installed-app checks (spec §14) can only run on the
user's PC with `AURA_WIN_IT=1`; mock tests prove the workflow, not the OS. The
exe build hold (2026-12-24: "exe file akhon build koro na. ami bolle tarpor
koro.") stands — no installer was produced this round, per that instruction
(spec §14's installer step is deliberately NOT executed).

## v13.12.0 — the Computer Use Engine + live dual-side transcription (2026-12-24)

Two features from the user's spec, one shared principle: AURA sees, acts and
re-checks on the real screen, and every word spoken on both sides of the
conversation lands in the ONE existing chat — never a second system.

**1. Computer Use Engine (`runtime/myagent/tools/computer_use.py`)** — the
five-verb loop the user asked for: `capture_screen` (a real screenshot),
`analyze_screen` (local OCR + a bounded Windows UI-Automation snapshot of the
foreground window — pixels never leave the machine), `find_ui_element` (exact
UIA rectangle, or `found:false` with the honest reason — coordinates are never
guessed), `click_ui_element` (R2: the approval card shows the exact element
name; the click uses the UIA rectangle first and VisionControl's locate ladder
as the fallback; the real x/y is reported), `verify_action` (re-reads the
screen after acting — `checked:false` when a backend is missing is never a
pass, and the `reason` names the cause so the planner retries). Wiring builds
the engine from injected backends; every missing backend is a named honest
failure at use time. Voice reaches the loop: 23 → 27 curated tools
(`analyze_screen`, `find_ui_element`, `click_ui_element`, `verify_action`;
`capture_screen` reuses `take_screenshot`'s entry). `click_ui_element` is R1 —
the user's directive: the click they asked for runs directly, no card.

**2. Live dual-side transcription (`gen1/lib/transcript.ts` + the voice
pipeline)** — one event pipeline for STT + chat + TTS: Gemini Live
`inputTranscription` partials stream into the SAME chat draft box typed chat
uses; on the turn boundary the user's final words become ONE `voice:true`
bubble and the draft clears. `outputTranscription` (the text being spoken by
the native Live audio — the repo audit confirmed this engine IS the TTS)
streams into ONE assistant bubble and freezes at the final with exactly what
was spoken. Turn guards land each side exactly once; barge-in/interruption
finalizes the partials as-is. Persistence is a save-only `POST /v1/transcript`
into the SAME bridge message store `/chat` writes (no model call — the reply
was already spoken), so history, the sidebar and the model's context all see
one conversation. Bubbles carry a small "voice" tag; the input placeholder
shows `Speaking…` while the reply streams.

**Round 2 (same day, the user's three corrections):**

- **MEDIA LINK is real (STONIC-faithful).** The panel's capture used to be a
  501 stub. Now `POST /v1/computer/screenshot` runs the new **`ScreenPreview`**
  IPC op (11 → **12 ops**): the runtime executes the real `take_screenshot`
  verb behind the normal policy gate, base64-encodes the file, **deletes it
  before replying** (STONIC's rule — a preview is never kept on disk) and
  returns `{image_b64, width, height}`. Honest panel codes: runtime/capture
  unavailable → `NOT_AVAILABLE` ("SCREEN OBSERVATION OFF"), anything else →
  `CAPTURE_FAILED`.
- **`click_ui_element` lost its approval card.** The user's directive: "ami
  take clik krte bolci tai se clik korbe … allow jodi amr hate clik korte e
  hoy tahole to jekha klick korte bolbo sekhane neje e klick korte pari." It
  is **R1/ALLOW now** (typed and voice both run it directly); `VOICE_R2_OK`
  is back to the three R2 screen verbs. Pins updated (test_v13_12,
  test_v74, audit.sh, STATUS).
- **What AURA opens now actually shows.** Root cause: `os.startfile`/Popen
  hand the URL to the browser's EXISTING window, which stays behind
  everything, and nothing ever activated it ("open kore bose thake kintu
  display te show kore na"). `WindowsLauncher` gained
  **`activate_title(token)`** — poll for the visible window whose title
  contains the token, `SW_RESTORE` only if THAT window is iconic, then
  `SwitchToThisWindow` + `SetForegroundWindow` (works from a background
  process; **nothing else is ever minimized**). `start_uri` derives the token
  from the URI it just opened (youtube.com → `youtube`, ms-settings: →
  `Settings`, unknown schemes → no token, no guess) and reports
  `activated_window`; `launch` activates the new window, falling back to the
  app's title token for single-instance browser handoffs.

**Gates:** pytest **644 passed / 9 skipped** (+18 Computer-Use, +7
Media-Link/activation tests), vitest **151 passed** (22 files, +7
Transcript-Manager, +2 MEDIA LINK), `tsc --noEmit` clean, production build
clean, `audit.sh` **92 passed / 0 failed / 1 skipped** (voice allow-list pins
27; contract-drift allow-list the seven EXTRA_VERBS),
`scripts/dev_bridge_check.py` **13/13**. Version 13.12.0 across the pinned
files. No installer was produced (user hold on exe builds — trigger
`windows-installer.yml` only on explicit request).

## v13.11.0 — voice can SEE the screen; everything opens in the user's Chrome (2026-12-24)

Field report on `runtime-4.log` (v13.10.0): "স্ক্রিন দেখতে পারছে না … স্ক্রিনে এটা করে
ওটা করো সে সম্পূর্ণ করতে পারে না" (main) and "নিজস্ব ব্রাউজারটা বাদ দেওয়া উচিত … আমার
যে ক্রোম ব্রাউজার আছে ডিফর যেটা সে সবসময় ওইটার ভিতরে কাজ করবে".

**Root cause of the screen failure (from the log + code):** the log showed ZERO screen
verbs ever invoked — and the voice path COULD NOT invoke them: `voice-tools.json`
declared only 20 R0/R1 tools (no explain_screenshot/screen_click/screen_type), and
`handle_tool_invoke` refused every R2 with E_UNTRUSTED_INSTRUCTION before a human could
be asked. The spoken command fell to the Live model, which improvised "I cannot see".

1. **Voice R2 → the approval card (the fix).** `handle_tool_invoke` now parks an R2 on
   the SAME Allow/Deny banner as typed chat (`_park_voice_approval`): mint → pending
   reply → `VoiceEngine.awaitVoiceApproval` emits `task.confirmation` → the human's
   Allow runs it through the unchanged `handle_confirm` machinery → the REAL result is
   handed back to the voice model (via `voice-approvals.ts`, resolved by the confirm
   REST in backend.ts). No answer in 60 s → honest E_TIMEOUT + deny (no ghost action).
   R3+ stays refused (pinned). voice_tools gains exactly three declarations
   (explain_screenshot, screen_click, screen_type); `gen_contracts.py` validates that
   set; voice.rs's system prompt now maps the screen verbs and drops the old
   "approvals are not part of this voice session" line.
2. **Local routing (typed path).** "স্ক্রিন দেখো/দেখাও" (bare screen word + view verb)
   → explain_screenshot; the screen word never rides into a click target or typed text
   ("স্ক্রিনে ওই বাটনে চাপ দাও" → target "ওই বাটনে"); "স্ক্রিনশট দেখাও" keeps its
   pinned meaning (file, not describe).
3. **The user's Chrome, always.** `open_url` defaults to managed:false (system browser =
   their default Chrome, instant, their profile); `play_youtube` routes the same way and
   confirms playback from the foreground window title when no managed tab exists; the
   constructed `youtube.com/embed?listType=search` URL is gone — no match now opens the
   NORMAL YouTube search page in their browser with an honest note.
4. **Field diagnostics.** runtime.log now carries the user's command text, every
   executed verb (`tool X ok/failed`), voice approvals, and the arg FIELD names of a
   schema failure — the next field log can answer "which command, which tool, why".
5. **Version 13.11.0 everywhere** (same pinned set as v13.10.0).

Gates: pytest exit 0 (619 passed / 9 skipped), vitest 142/142 (21 files), tsc --noEmit
clean, production build clean, audit.sh 92 passed / 0 failed / 1 skipped,
dev_bridge_check 13/13 over the real socket.

## v13.10.0 — version visible everywhere + the final build (2026-12-24)

The user asked for the final build ("এখন বিল্ড দাও") AND for the version to be visible in the
install file ("ইন্সটল ফাইলে ভার্সন এড কর — কত ভার্সন চলে"). The product version, frozen at
0.1.0 by convention until now, is bumped to **13.10.0** — the round number the user already
knows from every report — everywhere it is written, and pinned by tests so it can never drift:

1. **The install file's NAME carries the version**: Tauri bundles are now
   `AURA_13.10.0_x64-setup.exe` / `AURA_13.10.0_x64_en-US.msi` (productName_version_arch —
   Tauri's own naming, driven by tauri.conf.json).
2. **The app shows which version is running**: Settings → About & updates shows
   `AURA · v13.10.0` AND the exact install file that matches this build
   (`AURA_13.10.0_x64-setup.exe`); System Status shows the same app version; the runtime
   start line in the log says `AURA runtime v13.10.0 starting (pid …)` (v13.10 marker).
3. **Every version source agrees**: tauri.conf.json, Cargo.toml/Cargo.lock, package.json
   (+lock), runtime `__version__`, the desktop bridge (info + health), gen_sbom.py and
   SBOM.json — one number, `13.10.0`, verified by `tests/test_v13_11_version_consistency.py`
   (4) and `v13-11-version.test.tsx` (2), which also pin the About page and the workflow.
4. **The pre-version fixed links stay alive**: windows-installer.yml now re-uploads the same
   build under the old names (`AURA_0.1.0_x64-setup.exe` / `AURA_0.1.0_x64_en-US.msi`) with
   `--clobber`, so a link the user already saved never breaks — and the release page title
   itself now reads `AURA — Windows installers (latest: v13.10.0)`.

This build contains every fix through v13.10 (v13.3–v13.10 — screen OCR, event-loop
starvation, approval banner, "write about X", ordinal songs, honest replies, audit chain).

Gates: pytest 609 passed / 9 skipped; vitest 136/136 (20 files); tsc + production build clean;
audit.sh 92/0/1; dev_bridge 13/13.

## v13.10 — runtime-3.log audit: screen-OCR root cause, event-loop starvation, honest logs (2026-12-24)

The user sent their cumulative `runtime.log` again ("আবারো অনেক সমস্যা ধরা পড়েছে — সমাধান করো
এবং অটোক্সি করো"). Deep pass over all 121,291 lines (preserved as
`logs/user-runtime-2026-12-24-b.log`) plus a code autopsy of every path the log touched.
Real defects found and fixed — several had NEVER worked in any packaged build:

1. **Screen OCR never worked in the product (still live in current source!)** — the log's
   `RuntimeWarning: coroutine 'WindowsOcrBackend._recognize' was never awaited` ×3, last one
   TODAY. The packaged runtime dispatches every op ON its own asyncio loop; `asyncio.run()`
   inside a running loop raises BEFORE the coroutine is awaited, the executor's
   `except Exception` swallowed it into `text = ""` — so "স্ক্রিনে কী লেখা আছে" ALWAYS
   answered nothing on the user's PC. `read()` now runs the coroutine on a private thread
   with its own loop (the pattern radio.py already used), bounded by a 60 s timeout; and
   take_screenshot now says honestly which of three things happened — text below / no
   readable text on the screen / text could not be read (with the real reason logged).
2. **The executor ran ON the IPC event-loop thread** — a 51 s vision click froze every other
   request, health probes included; the desktop shell concluded "engine down" and restarted a
   healthy runtime (six `runtime listening` in a row in the log). Execution now happens on
   worker threads (`asyncio.to_thread` for _execute / _run_with_recovery / handle_confirm /
   handle_intake; the sqlite connection opened with `check_same_thread=False`, safe in
   CPython's serialized mode with autocommit). Regression-proven: the new test fails on the
   old code and passes on the new.
3. **An optional backend nobody configured was reported as "degraded"** — every start logged
   `degraded=whatsapp: whatsapp backend not configured (needs WHATSAPP_TOKEN…)`. Unconfigured
   optional backends now land in their own `optional (not configured)` list; "degraded" is
   reserved for something that was set up and broke (a real fault still lands there).
4. **The E_TIMEOUT hint taught stale advice** — "Set Settings → Providers → Timeout (s) to
   60 or more" is no longer the fix (v13.4 made the runtime honour the request's own 240 s
   deadline); the hint now states the real wait ("try again — AURA waits up to 4 minutes")
   and keeps the offline-commands guidance. The v9.9 test that pinned the old wording was
   updated to pin the truth, with the reason in the test.
5. **Every runtime start now announces itself** — `AURA runtime v0.1.0 starting (pid N,
   Python X)` in the log. The old log interleaved lines from several builds with no version,
   pid or (pre-v13.4) timestamps — diagnosing which line belonged to which build was guesswork.

Already fixed in source but MISSING from the user's installed v13.2 (explains today's log, no
new work needed): the volume crash `'AudioDevice' object has no attribute 'Activate'` (v13.4,
verified end-to-end this round against the new pycaw wrapper shape), the 90 s dispatch
E_TIMEOUT (v13.4 envelope deadline), and timestamped log lines (v13.4).

New tests: tests/test_v13_10_log_audit.py (9 — in-loop OCR reproduction, honest screenshot
messages, slow-tool-doesn't-starve-the-loop with old-code failure proof, optional-vs-degraded
wiring both ways, startup marker) + updated v98 timeout-hint pin. Gates: pytest 605 passed /
9 skipped; vitest 134/134 (19 files); tsc + production build clean; audit.sh 92/0/1;
dev_bridge 13/13.

## v13.9 — user-screenshot round: "write about X" and the vanishing Allow/Deny banner (2026-12-24)

The user sent a screenshot from the installed build: typing "write about Open Ai" and
"write about bangladesh" in chat produced ONLY the reply "⏳ This action needs your approval —
review the Allow / Deny banner at the top of the window." — four times — and no banner was
visible anywhere. "এই সমস্যাটা চেক করো নাই, এটা তোমার চোখে পড়ে নাই." Root-caused to FOUR
real defects, all fixed and regression-pinned:

1. **"write …" was a screen-typing command** — `_type_intent` accepted `write` as an English
   lead word, so a request for TEXT became a `screen_type` plan ("type 'about open ai' onto
   your screen") and the policy gate correctly asked for approval — for an action the user
   never wanted. `write …` now always goes to the model (content answer); explicit
   `type …` / `টাইপ করো …` still plan `screen_type` unchanged. Bonus false positive fixed:
   "type of file is this" is a question, not a typing command.
2. **The banner was wiped by the voice agent** — the gen1 store cleared a pending confirm
   whenever `agent.state_changed` landed on STOPPED/ERROR. With "Auto-connect on send" (ON by
   default) every chat send starts a Gemini Live session; when that start fails — exactly the
   user's machine — the state flips to ERROR milliseconds after the banner appears and the
   banner vanishes. A chat approval now clears ONLY on its own task.completed/failed/cancelled
   or when the user answers. Five new vitest pins cover the full banner life cycle.
3. **The planner was never told how to answer content requests** — SECURITY_PREAMBLE now
   instructs: essays/stories/explanations go in the "question" field with "steps": [] and the
   exact JSON shape is spelled out, so "write about Open Ai" deterministically yields the text
   in chat instead of an improvised tool plan.
4. **Our own hints taught a phrase that did not work** — error hints say 'say "run diagnostics"',
   but only singular "diagnostic" was in the local-intent roots, so the exact phrase fell
   through to the model — unavailable in exactly the situations that show those hints.
   "run diagnostics" / "run a diagnostic" / "diagnostics" now run system_doctor offline;
   negation still disarms. The approval reply text now also names the requested action and its
   arguments in the chat itself, so a user always understands what is being asked even before
   finding the banner; and voice auto-connect on send only fires when voice is actually enabled.

New tests: tests/test_v13_9_user_screenshot_bugs.py (9, incl. the user's exact sentences run
end-to-end through the real runtime with a recorded content answer, and a 23-phrase Bangla/
English routing battery) + v13-9-approval-banner.test.ts (5) + 2 formatReply pins.
Gates: pytest 596 passed / 9 skipped; vitest 134/134 (19 files); tsc + production build clean;
audit.sh 92/0/1; dev_bridge 13/13.

## v13.8 — code-by-code autopsy round: five real bugs found and fixed (2026-12-24)

The user asked for another full code autopsy ("code by code autopsy chalao, bug pele fix koro, report
dio, rating dao"). Audited this round: the approval-card chain (verified COMPLETE end to end —
banner, ConfirmResult, multi-step park-and-continue), the Rust pipe transport (no hidden client
timeout — sound), the theme store (clean), VoiceEngine (clean but swallowed the start reason), the
song/YouTube path, the error-mapping layer, and the diagnostics timing. Five real defects fixed:

1. **mapErr rewrote honest errors into wrong instructions** — generic substring matchers
   ("token", "api key", "provider", "runtime", "consent") replaced real runtime messages with
   guesses: "OpenRouter API key is not set (Settings → Providers → OpenRouter)" became "No GEMINI
   API key is set — add it in Settings → Voice". Only exact codes/phrases are recognised now;
   everything else passes through unchanged. (The v13.5 screen-read messages would have been
   clobbered by this too — 'provider' matched them.)
2. **A played song's chat reply was a bare "play_youtube → done"** — no title, no confirmation, no
   numbered list — violating the standing "named song must play then confirm" requirement.
   formatReply now renders "▶ Playing: <title>", the AURA-browser confirmation, the numbered list
   with the ordinal hint, and the honest playback/search notes.
3. **The spoken ordinal follow-up ("ফার্স্ট/সেকেন্ড/থার্ড গানটি চালাও") had NO deterministic
   handling anywhere** — it depended on the model understanding an ordinal AND on the numbered list
   surviving in history (it never did — see bug 2). The runtime now remembers the SHOWN list after
   every play_youtube and answers an ordinal command by opening that exact remembered entry
   (open_url, R1 ALLOW — instant, offline, deterministic); a polite question when there is no list
   yet or the number is out of range. ordinal_song_index is strict: ordinal + media + play words
   all required, spoken negation disarms.
4. **The doctor could outlive its own deadline** — the vision live probe was unbounded and six 8 s
   network probes could push the device self-test past its 120 s ToolInvoke limit. The probe is now
   hard-bounded to 30 s (daemon thread) and each network probe takes 5 s.
5. **A voice-start failure swallowed the real reason** — now named, bounded to 140 chars.

New tests: tests/test_v13_8_code_autopsy.py (6) + apps/desktop/src/bridge/v13-8-autopsy.test.ts (7).
Gates: pytest 587 passed/9 skipped, vitest 127/127, tsc + build clean, audit 92/0/1, dev_bridge
13/13. NOT in the user's installed v13.2 build yet — reaches the PC with the next explicit build
request.

## v13.7 — provider settings hints answer "which model should I pick?" (2026-12-24)

The user could not tell which model to choose after Test connection. The four Model ID hints in
Settings → Providers now say exactly what to pick, in plain words, matching the product's real
roles: the Nemotron card (their Google endpoint) recommends gemini-3.5-flash-lite from THEIR OWN
list (fast, proven on their key, vision-capable — the stale "Nemotron 3 Ultra deployment" wording
replaced); Groq recommends llama-3.3-70b-versatile or the biggest llama chat model and says to skip
whisper/guard models; OpenRouter says the model is OPTIONAL (empty = openrouter/auto, chat backup
and internet search both work) and that :free models cost nothing; Gemini Live says keep the
default if unsure. Placeholders updated to match ("e.g. gemini-3.5-flash-lite", "optional — empty
uses openrouter/auto"). No behaviour change — hint copy only, in the existing STONIC Field-hint
pattern. Gates: vitest 120/120, tsc + build clean, audit 92/0/1, dev_bridge 13/13.

## v13.6 — deep API-layer audit: "API-te ki somossa, connectivity thik ache kina" (2026-12-24)

The user asked for a deep inspection of the whole provider/API layer: what each API does, how it
works, whether it can work properly, and whether connectivity has problems. The audit verified the
key flow end to end (Settings UI → OS keyring → sidecar env → runtime providers — the account
names match on both sides, every save path restarts the sidecar; NO mismatch) and the
provider_config.json shape written by the desktop matches exactly what the runtime reads. Four
real defects found and fixed:

1. **A slow provider froze the whole runtime** — OpenAiCompatProvider.complete ran its synchronous
   network call directly inside the async function; the retry loop could block the single event
   loop for 2×120 s, during which HealthProbe, TaskList and even CancelTask (STOP) could not get
   through. Now `asyncio.to_thread` keeps the pipe answering.
2. **No shared time budget on a chat completion** — 2×120 s = exactly the host's 240 s UserCommand
   deadline, so a slow network still died with E_TIMEOUT. One 200 s budget now covers the whole
   chain walk (compat + native Gemini paths); every request is capped by what remains and
   exhaustion is an honest named error BEFORE the host's deadline.
3. **An OpenRouter key without a picked model silently sat out the chain** — build_providers now
   fills the documented, always-valid "openrouter/auto" (Groq deliberately gets no guessed default —
   its model ids retire without notice; an empty id keeps it out, honestly).
4. **The diagnosis could not see the user's own APIs** — the doctor's network check now probes
   api.groq.com and openrouter.ai too; a 401 on a models endpoint reads as "reachable — the server
   answered (no key sent)" instead of a failure.

Plus: the Settings "Research max results" knob was written to provider_config.json and never read —
it now drives the search verbs' default (explicit args still win, clamped 1..20). Audit facts for
the user's report: Tavily is vestigial (v11.0 moved internet research to OpenRouter; no runtime
code reads Tavily); one Gemini key serves chat + vision + Gemini Live voice; the user's own log
proves Google connectivity works on their PC (chat round trips 12.5 s / 5.2 s ok=True; the v13.2
screenshot proved the model list loads).

New tests: tests/test_v13_6_api_layer_audit.py (8). Gates: pytest 581 passed/9 skipped, vitest
120/120, tsc + build clean, audit 92/0/1, dev_bridge 13/13. NOT in the user's installed v13.2 build
yet — reaches the PC with the next explicit build request.

## v13.5 — "agent still cannot read the screen — check it": root cause found + fixed (2026-12-24)

Field report: AURA "এখনো স্ক্রিন read করতে পারে না". Full A-to-Z trace of the screen-read path found
one defect that explains the user's experience completely:

1. **`GeminiProvider.describe_image` pinned `self.model` = DEFAULT_MODEL "gemini-3.8-flash" with
   NO configured-model chain** — while the code's own v9.9 comment documents that this user's key
   only has their configured Model ID (gemini-3.5-flash-lite) proven available. So every
   explain_screenshot / screen_click vision call died on a Google 404 on THEIR machine and the
   router answered "no provider could describe the image" — the agent literally could not read the
   screen regardless of settings. Fixed: vision now walks the same verified-model chain as text
   (configured Model ID first → default → catalog, 404 walks on) — router.py.
2. **OpenAiCompatProvider gained `describe_image`** — the user's own working default slot (Gemini
   on its OpenAI-compatible endpoint, multimodal gemini-3.5-flash-lite) now carries the screenshot
   as standard OpenAI image parts; text-only models (Groq) refuse with an honest "cannot see images
   (HTTP 400)". Screen reading no longer depends on the native adapter alone.
3. **Router.describe_image honesty**: real per-provider reasons (our own error text only — raw
   exception messages stay sanitised; the test_v74 security pin caught an echo regression during
   this round and was honoured) + the final message names the Settings → Providers fix.
4. **Doctor `vision` check**: a genuine 1×1-PNG live probe through the exact call the screen verbs
   use — the diagnosis itself now says whether screen reading can work on this machine, and why
   not when it cannot.
5. Routing + product copy: plain phrasings ("স্ক্রিনটা পড়ো", "screen read koro", "screen poro") now
   deterministically plan explain_screenshot ("স্ক্রিনে কী লেখা আছে" stays on the instant OCR
   take_screenshot path; "স্ক্রিনশট দেখাও" stays with the model — pinned decision honoured); the
   planner preamble forbids "I cannot see the screen" without planning the tool first; the
   no-provider failure names Settings → Providers instead of environment variables.

New tests: tests/test_v13_5_vision_screen_read.py (19). Gates: pytest 573 passed/9 skipped, vitest
120/120, tsc + build clean, audit 92/0/1, dev_bridge 13/13. NOT in the user's installed v13.2 build
yet — reaches the PC with the next explicit build request.

## v13.4 — field-log round: the three real bugs behind "search broken / diagnostics broken / mechanical error" (2026-12-24)

The user attached `runtime-2.log` (= `logs/user-runtime-2026-12-24.log`, 121,208 lines):
"internet search still fails with a network problem; the self-diagnosis attempt failed;
something mechanical-error-like (যান্ত্রিক ত্রুটি) blocks both." The log proved three defects:

1. **pycaw API change crashed every volume verb** — `AttributeError: 'AudioDevice' object has
   no attribute 'Activate'` (log lines 97462 + 121093) in `PycawBackend._endpoint`: the shipped
   pycaw (requirements.lock) returns its own AudioDevice wrapper (.EndpointVolume, no .Activate)
   where the old code called the old raw-IMMDevice API. Fixed: dual-API support (EndpointVolume
   property first, Activate fallback, honest named ToolFailed if neither) — system.py.
2. **The pipe worker murdered slow work at 90.0s** — desktop asks 240 s for UserCommand/ConfirmResult
   (bridge.rs `deadline_ms_for`, Rust-test-pinned) but `MAX_DISPATCH_S = 90.0` clamped every dispatch
   and replied E_TIMEOUT at exactly 90.0s ("dispatch op=UserCommand … exceeded 90.0s", log line
   121060) — a slow live search inside UserCommand always died. Fixed: MAX_DISPATCH_S = 240.0 —
   server.py.
3. **The search path itself could hang for minutes** — OpenRouterProvider allowed 120 s PER REQUEST
   (2 models × 2 shapes) before the DDG fallback (18 s × 2 endpoints × 2 attempts). Fixed: one shared
   search budget (60 s web / 45 s news) — per-request cap 25 s, retries only while budget remains,
   honest named error when spent — research/providers.py + search.py.

Plus diagnosability & defense in depth: `_run_with_recovery` now converts ANY unexpected backend
crash into an honest `E_TOOL_FAILED` naming verb+exception (never again "unhandled error in ipc
op"); `Bridge.call` catches non-AuraError exceptions the same way (ipc.py); runtime.log now has
timestamps + levels (packaged_entry.py) and verb/error-code names on IPC lines; the pipe warning
names the real winerror/errno; doctor gained an `audio_live` check that performs one real volume
read (would have caught bug #1 in the diagnosis itself); sidecar.rs rotates runtime.log → .1 past
5 MB (the field file was 8 MB / 121k lines across many versions).

New tests: tests/test_v13_4_field_log_fixes.py (17). Gates: pytest 554 passed/9 skipped, vitest
120/120, tsc + build clean, audit 92/0/1, dev_bridge 13/13. Log preserved as
logs/user-runtime-2026-12-24.log (+ README row). NOT in the user's installed v13.2 build yet —
reaches the PC only with the next explicit build request.

## v13.3 — the Live test tells the truth (this pass)

Field report (user's screenshot, light theme working): Settings → Providers →
Gemini Live showed a red "Failed: Live session could not be opened (15s timeout).
The model list HAD loaded — so the key worked — but the message made it
impossible to tell what had actually failed. Three real problems fixed:

1. **The chosen Live model now drives everything.** The "Live model ID" field was
   decoration — the voice token was hardcoded to the default model in Rust. Now
   `create_gemini_live_token` takes the model, sanitises it hard (optional
   "models/" prefix, then [A-Za-z0-9._-]{1,64}; anything else falls back to the
   default), and BOTH the Test connection session and the real START AI voice
   session use the model the user picked.
2. **A working key is never painted red again.** The test's two steps are
   separated honestly: if the key + model list load, `ok` is true; a live-session
   hiccup becomes an AMBER warning — "Your key works and the model list below is
   real. The live voice session check did not complete: <exact reason>. Voice may
   still work — press START AI and speak, or press Test connection again."
3. **The exact reason is captured, not guessed.** The old code printed "(15s
   timeout)" for EVERY failure — including instant connection errors (proven in
   the old jsdom test). Now: server close codes with reason strings are reported
   ("the Live server closed the session (code 1008: …)"), connection errors say
   so, and the patience window grew 15s → 30s for slow networks to Google.

Gates: vitest 120/120 (updated the two pinned Live tests, added chosen-model +
close-code honesty tests); tsc clean; build clean (Bangla 0 / legacy-name 0);
pytest 537/9; audit 92/0; dev_bridge 13/13. Rust compiles in CI (unit tests added
for the model sanitisation).

## v13.2 — light theme (this pass)

The user asked for a light theme. The dark theme is the original STONIC look and
stays the default, untouched byte-for-byte; the light theme is opt-in:

- **Settings → Interface → Theme**: Dark / Light. Persisted in the settings store
  (`ui.theme`, sanitised — anything that is not "light" is "dark"), applied
  instantly through one attribute on `<html>`, and re-applied from storage at
  launch so there is never a flash of the wrong scheme.
- **Full light palette** in the stylesheet: every panel, the title bar, chat
  bubbles, inputs, popups, cards, task badges, logs, toasts, banners and the modal
  get explicit light colours with readable contrast. Layout, sizes and positions
  never change.
- **Orb stays visible**: bright particle looks (near-white SPEAKING, light-cyan
  LISTENING/STARTING) are deepened on the light theme; darker hues (STOPPED grey,
  ERROR red, EXECUTING blue) stay as they are. The dark theme renders identically
  to before.
- Gates: vitest 119/119 (6 new theme tests), tsc clean, build clean with the light
  block inside the shipped CSS (Bangla 0 / legacy-name 0); pytest 537/9, audit
  92/0, dev_bridge 13/13 unchanged and green.

## v13.1 — the research round (this pass)

The user gave four sources and asked for deep study, keeping whatever makes AURA
better: the JARVIS PC-assistant repo, the Self-Operating Computer framework,
current vision-based-screen-control practice, and the Web Speech API. What was
studied, and what was kept:

1. **The locate ladder** (from Self-Operating Computer's OCR hash-map + Matt
   Shumer's grid overlay + published computer-use accuracy guidance). `screen_click`
   now finds its target cheapest-and-most-exact first:
   - **UIA text fast path** — if the target's own visible label is in the
     foreground window's accessibility tree, its real rectangle is used directly:
     exact pixels, **no AI call, nothing leaves the machine**. Deterministic match
     rule (exact wins, else smallest containing enabled element); any miss or
     failure just steps down the ladder, logged honestly in `attempts`.
   - **Vision in thousandths** (as before), now with the exact frame size stated
     in the prompt for better grounding.
   - **Labelled A1–H6 grid overlay fallback** (pure stdlib drawing, no new
     dependency): when the model cannot localise from raw pixels, the same frame is
     redrawn with a grid and the model names a cell — converted to that cell's real
     center. An empty cell answer is an honest "not visible"; a malformed answer
     fails loudly. Nothing ever guess-clicks.
   The result reports `method` (uia / vision / vision-grid) and the full attempt
   trail.
2. **Screenshot space == click space** (the documented multi-monitor coordinate-drift
   bug). The real capture backend now records the virtual screen's origin — which
   is negative when a monitor sits left of the primary — and the pointer click is
   offset by it. Previously a click on such a desk landed one monitor away.
3. **Live voice captions** (the Web Speech API's interim-results idea — AURA's
   WebView2 cannot use that API, so the same behavior was built on its own Gemini
   Live engine): while the user speaks — Bangla or English — the core panel shows
   "Heard: “…”" in real time, and AURA's spoken reply as "Speaking: “…”", bounded
   to 140 characters, rendered in the existing caption slot (layout unchanged).
4. **Bangla/Banglish voice understanding** strengthened in the live system prompt
   ("gan chalao", "volume barao" understood; answer in the same language and
   script the user used).

Studied and deliberately NOT taken (honest): JARVIS's face-recognition login
(privacy-invasive), its keyword-only vocabulary (AURA's bilingual local intents
already exceed it); Self-Operating Computer's free multi-step operate loop (would
bypass AURA's per-action approval gate — a supervised version is future work);
SoM/YOLO element detection (heavy dependency for marginal gain over the grid).

Gates after v13.1: pytest 537 passed / 9 skipped (16 new); vitest 113/113 (5 new);
tsc clean; build clean, shipped bundle Bangla 0 / legacy-name 0; audit 92 passed /
0 failed (new ladder + origin pin); dev_bridge_check 13/13 over the real socket.

## v13.0 — the gaps closed (this round)

Requested by the user: work through the honest gap list and fix it.

1. **Vision-based screen control** (the headline). New `screen_click` / `screen_type`
   verbs: AURA captures the screen, asks the configured vision-capable AI (Gemini /
   Grok) to find what the user described, converts the model's normalised answer to
   real pixels, and clicks / types there — or fails honestly when it cannot see the
   target (never a guess click). Both verbs are R2: the Allow/Deny card shows the
   exact target before anything runs, untrusted input can never author them, and the
   local intent layer understands "click on X" / "X-এ ক্লিক করো" and "type X" /
   "টাইপ করো X" offline. Verified by 22 new runtime tests + contract/policy/audit pins.
2. **YouTube playback confirmation.** After starting a song in AURA's own browser,
   the runtime now confirms playback from the managed tab's real title/URL when it
   can (`playing_confirmed: true`) and says plainly when it cannot — it never claims
   playback it did not verify.
3. **Tasks page = real runtime records.** The runtime now persists every task (the
   user's own goal text, state, executed actions, trace events) and a new `TaskList`
   IPC op serves them. The Tasks page lists real records, opening one shows its real
   steps and events, "Add" runs the goal as a real command through the same planner
   and gate, and Cancel reaches the runtime's CancelTask. Pause/resume answer with an
   honest "not available in this version".
4. **Skills page = the real capability registry.** Generated from the same contract
   the policy engine enforces (49 verbs), grouped into categories, searchable, with
   honest badges: automatic / needs your approval / denied / voice-enabled. No
   invented skills anywhere.
5. **Device self-test.** System Status gained "Run device self-test": five real
   read-only (R0) checks executed through the runtime on the user's own machine, each
   reported with latency and honest unavailability — the user gets their own
   real-device proof in one click.

## v12.0 — final-version cleanup

Requested by the user: rename every remaining legacy name to AURA; no non-English UI text
and no demo/stub code anywhere in the product; treat this as the final version.

Done:

1. **Legacy name → AURA everywhere.** Window title, HTML title, every user-visible string,
   the internal `window.aura` bridge (renamed from the legacy product name), storage/export file names, the
   confirm header, and code comments. The shipped bundle now contains zero occurrences.
2. **All user-visible text is English.** Settings hints, error messages, runtime replies
   (greetings, confirmations, tool errors, doctor/health summaries, tab/media/screen
   messages), the voice greeting instruction, persona profiles, research prompts (with
   "answer in the user's language"), and the window/HTML titles.
3. **Bangla command understanding is kept** — the local-intent word lists, app-name maps,
   ordinal song selection, "remember …" phrases, secret-field detection and tab input
   matching still accept Bangla input. The model still answers in the language the user
   speaks. Zero capability was removed.
4. **Demo/stub code removed.** The dead first-generation UI (never shipped, ~100 files)
   and its tests were deleted; the in-browser fake engine was replaced by an honest
   "AURA runs as the installed desktop app" answer; "lands next/later" placeholder strings
   became final honest text ("not available in this version"); the dead "add a skill" form
   was removed; the dev-only live relay and the standalone browser-preview artifact were
   deleted; the About page now shows the real desktop host (Tauri 2 / WebView2).
5. **Documentation.** `PRIVACY.md` and `THIRD_PARTY_NOTICES.md` created (the About page
   referenced them); `README.md` rewritten for the final product; this file rewritten in
   English; outdated working documents removed (git history keeps them); ADR titles and
   quoted examples anglicized.

## Known gaps (honest, next work)

- Real-machine verification of the v13.0 features (vision click accuracy on a real
  desktop, playback confirmation timing, the device self-test on real hardware) —
  the next installer + the user's laptop prove these.
- Skill registration (add-on skills) remains honestly unavailable — the built-in
  registry is the capability surface and the page says so.
- Packaged-app acceptance items that can only be verified on a real Windows machine
  (real audio device volume read-back, real radio hardware, live WhatsApp send).

## Verification commands

```bash
cd apps/desktop && npx tsc --noEmit && npx vitest run && npm run build
PYTHONPATH=runtime python -m pytest -q        # 499 passed, 9 skipped
```
