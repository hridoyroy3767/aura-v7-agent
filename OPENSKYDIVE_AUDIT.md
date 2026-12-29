# OpenSkydive Reference Pack — AURA Audit Report

**তারিখ:** 2026-12-20
**Pack:** `AURA_OpenSkydive_Reference_Pack.zip` (191টা file, 9টা category) — OpenSkydive (voice-and-screen agent) প্রোজেক্টের Windows-কেন্দ্রিক selected copy
**License:** MIT (Copyright © 2026 Freefall contributors + Open Skydive contributors) — ব্যবহার legal, copyright notice রাখা বাধ্যতামূলক
**Method:** Read-only audit — pack-এর প্রতিটা category-র Python ও Rust module পড়ে AURA-র বর্তমান implementation-এর সাথে মিলিয়ে verdict দেওয়া হয়েছে। **কোনো code copy করা হয়নি।** এটা decision document, integration নয়।

---

## Executive Summary — সংক্ষেপে

OpenSkydive আর AURA একই ধরনের agent (screen দেখে, voice শোনে, mouse/keyboard চালায়), কিন্তু **architecture আলাদা**:

| দিক | OpenSkydive | AURA (বর্তমান) |
|---|---|---|
| Brain ↔ client | WebSocket line-grammar (`click X Y`, `type "..."`) | Typed contract verbs (87টা, generated schema থেকে) |
| Safety | Policy rules + model-based "decider" risk score | Deterministic policy gate (R0–R5) — model-এর মতামত gate-এ ঢোকে না |
| Planner | Streaming: model লিখতে লিখতেই command execute | পুরো plan (max 8 step) → policy → executor → verifier evidence |
| Capture | Full-screen continuous frame stream + change gate | Window-scoped, on-demand capture (WGC Tier-3 + mss fallback), session token |
| Input | নিজের ctypes SendInput (+ `OUR_TAG` marker) | pywinauto backend (UIA name-based click primary) |
| Voice | Gemini/OpenAI Realtime + optional local STT | Gemini Live (locked tool setup), PTT overlay |
| Providers | 15+ adapter (Gemini, OpenAI, Anthropic, DeepSeek, ChatGPT-subscription, Claude Code, local Ollama…) | Native Gemini + OpenAI-compatible router (Nemotron/Groq/OpenRouter) |
| MCP | **Server** — OpenSkydive-কে অন্য app-এর কাছে tool হিসেবে expose করে | **Client/Manager** — বাইরের MCP server consume করে (v13.26.30/.31) |
| Memory | Windows app-notes (app-ভিত্তিক ছোট notes) | Vault-sealed SQLite memory + embeddings + auto-extraction — অনেক বড় |

**সারসংক্ষেপ verdict:**

- ✅ **সরাসরি নেওয়া যায় (adapt করে):** credential-scrubbing (`redact.py`), user-input interrupt pattern, change-gate capture pattern, frame privacy self-check (`lit_outside`), utterance helpers
- 🔶 **Pattern ধার করা যায় (নিজের করে বানাতে হবে):** risky-word floor, six-clocks timing, live model catalog, Windows ACL trust check, stale-element re-check
- ⏸ **Future optional:** Gemini Computer Use backend, local STT (Python 3.12/3.13 লাগবে), subscription-CLI providers (ChatGPT/Claude Code)
- ❌ **বাদ:** line grammar, Dexter pointer lane, Rust client wholesale, MCP server অংশ, macOS/Linux অংশ, Qwen realtime (untested), draw/ink layer

AURA ইতিমধ্যে বেশিরভাগ জায়গায় সমান বা এগিয়ে আছে (memory, MCP client, verifier, local intents)। Pack-এর আসল মূল্য ৪–৫টা নির্দিষ্ট gap-এ — নিচে category অনুযায়ী বিস্তারিত।

---

## Category 01 — WINDOWS_PC_CONTROL (62 files)

Windows input + Rust client + Python `act/` layer।

### Python অংশ

| Module | কাজ | AURA-তে এখন | Verdict | কারণ |
|---|---|---|---|---|
| `act/windows.py` (554L) | ctypes SendInput, প্রতি event-এ `OUR_TAG` | pywinauto backend (`windows_input.py`) | 🔶 Pattern | Tag-সহ নিজের SendInput layer হলে user-vs-agent input আলাদা করা যায় (interrupt-এর ভিত্তি)। কিন্তু পুরো injection layer বদলানো বড় কাজ — P0 interrupt নিলে এই pattern-ই লাগবে, নাহলে time-window suppression-এর দুর্বল বিকল্প |
| `act/mapping.py` (48L) | Screenshot pixel ↔ global point, pure math | `vision_control.py`-এর ভেতরে ছড়ানো | 🔶 Pattern | ছোট, pure, test করা যায় — AURA-র coordinate math এক জায়গায় আনার সময় এই আকারটাই ideal |
| `act/events.py` (187L) | Command → OS event list (pure planning, dry-run = live-এর preview) | Executor সরাসরি backend call করে | 🔶 Pattern | "যা execute হবে তার pure preview আগে দেখা" — dry-run/test সুবিধা। AURA verifier evidence-এর সাথে মেলে, কিন্তু refactor বড় |
| `act/executor.py` (121L) | Validated command → live/dry-run dispatch | `tools/executor.py` (87 verbs) | ❌ বাদ | AURA-র executor contract-driven, অনেক বড় scope। ওদেরটা line-grammar-ভিত্তিক |
| `commands.py` (671L) | Line grammar parser (`click X Y` ইত্যাদি) | Typed verbs + JSON schema | ❌ বাদ | AURA-র design সিদ্ধান্ত: coordinate-ভিত্তিক grammar-এর বদলে UIA name-based click। Grammar নিলে contract ভাঙে |
| `elements.py` (225L) | Numbered element table (`press #12`), stale হলে `stale_target` refuse | UIA name দিয়ে resolve (`windows_uia.py`) | 🔶 Pattern | Table বাদ, কিন্তু **"act করার ঠিক আগে element re-read করে বদলে গেলে refuse"** — এই stale-check patternটা verifier-এ নেওয়া যায় (P1, ছোট) |
| `act/interrupt.py` + `interrupt_win.py` (144+198L) | Listen-only WH_KEYBOARD_LL/WH_MOUSE_LL hook; real user input = interrupt, Esc×2 = kill; নিজের event (`OUR_TAG`) ignore | শুধু global-shortcut emergency stop (Ctrl+Alt+Shift+S, `pc_control.rs`) + CancelTask | ✅ **TAKE (pattern)** | **সবচেয়ে বড় gap:** vision-control loop চলার সময় user নিজে mouse ধরলে AURA এখন থামে না — shortcut চাপতে হয়। LL hook দিয়ে "user physical input = সাথে সাথে pause" — HP field use-এ সরাসরি কাজে লাগবে। Esc×2 killswitch-ও pattern হিসেবে ভালো |
| `act/keys.py` (209L) | Key name → macOS keycode (pure data) | Windows VK mapping ভেতরে ভেতরে | ❌ বাদ (Windows অংশে) | macOS keycode অপ্রয়োজনীয়; Windows VK table AURA-র backend-েই আছে |
| `act/quartz.py` (173L) | macOS CGEvent injection | — | ❌ বাদ | macOS-only |
| `act/ax.py` (107L) | macOS Accessibility read | Windows UIA (`windows_uia.py`) | ❌ বাদ | Platform আলাদা |
| `point/` (Dexter pointer lane, ~900L) | ছোট instruction ("Search button-এ click করো") আলাদা fast model/server-কে দিয়ে mouse চালানো (msgpack WS, MLX/GPU server) | Cloud vision loop (`computer_use.py`) | ❌ বাদ | HP (8GB RAM, AMD iGPU) Dexter server চালাতে পারবে না; নতুন external server + `msgpack` dependency; cloud vision-ই HP-র জন্য সঠিক পথ (আগের সিদ্ধান্ত) |
| `_win32.py` (44L) | DPI-aware করা, `OUR_TAG` constant | DPI handling ছড়ানো | 🔶 Pattern | `ensure_dpi_aware()` এক জায়গায় — multi-monitor/DPI bug এড়াতে ছোট positive pattern |

### Rust অংশ (`clients/core` + `clients/windows`, ~30 files)

| Module | কাজ | Verdict | কারণ |
|---|---|---|---|
| `core/src/session.rs`, `protocol.rs`, `transport.rs` | Brain↔client WebSocket session, JSON schema contract | ❌ বাদ (wholesale) | AURA-র Tauri host + Python sidecar architecture-এর সাথে মেলে না; AURA-র নিজের IPC contract (38 ops, generated) ইতিমধ্যে আছে। পুরো Rust client adopt করা = rewrite — standing directive অনুযায়ী বাদ |
| `core/src/privacy.rs` (397L) | দুই capture scope (full-screen / private target-app), frame masking rules | 🔶 Pattern | AURA window-scope capture ইতিমধ্যে strict; কিন্তু "private mode = শুধু target app-এর window, বাকি black" compositing idea-টা mss fallback-এর leak-check-এর সাথে মিলিয়ে ভাবা যায় (Category 02-এর `lit_outside` দেখুন) |
| `core/src/safety.rs` (230L) | Client-side: Esc×2 stop, user-input interrupt, confirmation default-deny | 🔶 Pattern | একই interrupt verdict — Rust host-এ (Tauri-র `pc_control.rs`-এর পাশে) এই logic বসানো Python-এর চেয়ে স্বাভাবিক হতে পারে |
| `windows/src/win/capture.rs` (393L) | WGC capture (full-screen + per-window private composite) | 🔶 Pattern (idea) | AURA-তেও WGC Tier-3 আছে (`wgc_capture.py`) — implement করা শেষ। ওদের **per-window composite on black** idea-টা mss fallback-এর জন্য নতুন মূল্য দিতে পারে |
| `windows/src/win/ax.rs` + `uia.rs` | IUIAutomation cache-request দিয়ে পুরো tree একবারে read | 🔶 Pattern | AURA pywinauto দিয়ে element-by-element search করে — cache request performance-এ ভালো হতে পারে। HP-তে speed সমস্যা হলে P2 investigation |
| `windows/src/background.rs` + `win/input.rs` | **Background mode:** PostMessage দিয়ে bound window-এ input, pointer নড়ে না, foreground window steal হয় না | 🔶 **P2 বিবেচনা** | AURA এখন foreground-এ focus নিয়ে কাজ করে (close_window-এ PostMessage ব্যবহার আছে শুধু close-এর জন্য)। Pointer না নাড়িয়ে background-এ কাজ করা HP ব্যবহারকারীর জন্য বড় UX সুবিধা হতে পারে — কিন্তু সব app PostMessage input নেয় না, তাই optional mode হিসেবে |
| `windows/src/win/jpeg.rs` | WIC দিয়ে JPEG (no third-party encoder) | ❌ বাদ | AURA Pillow pinpoint আছে |
| `windows/src/win/launcher.rs` | Shell ছাড়া exact executable/shortcut launch | 🔶 Pattern | AURA-র app launcher allow-list আছে (`tools/apps.py`); shell-less launch pattern MCP stdio/window launch-এ একই নীতি |
| `app_notes.rs` | Private-mode target app-এর local notes | ❌ বাদ | AURA memory system অনেক বড় (Category 07) |

---

## Category 02 — SCREEN_VISION_CAPTURE (15 files)

| Module | কাজ | AURA-তে এখন | Verdict | কারণ |
|---|---|---|---|---|
| `capture/gate.py` — `ChangeGate` (`diff_score`, downscale, JPEG) | 96×60 thumbnail diff; screen না বদলালে frame model-কে পাঠায় না, heartbeat 2s | Capture on-demand, প্রতি turn-এ নতুন screenshot | ✅ **TAKE (pattern)** | Vision loop-এ **unchanged frame-এর জন্য cloud vision call বাঁচে** — খরচ + latency দুটোই কমে। HP-র slow loop-এর জন্য সরাসরি মূল্যবান। Pure Pillow, dependency নতুন নেই (AURA-তেও Pillow আছে) |
| `capture/ring.py` — `FrameRing` | Thread-safe ring buffer (8 frames), `wait_change_after` async wait | একটা capture-এর পর result | 🔶 Pattern | Continuous capture চালু করলেই লাগবে; on-demand মডেলে এখন দরকার নেই। ChangeGate নিলে ring-ও আসবে |
| `capture/capturer.py` | Background thread-এ continuous gated capture loop | — | 🔶 Pattern | AURA "on-demand" থেকে "continuous" মডেলে গেলে তবেই |
| `capture/backends.py` | ScreenCaptureKit (macOS) + mss fallback | mss + WGC (`capture.py`, `wgc_capture.py`) | ❌ বাদ (macOS অংশ) / 🔶 | mss ব্যবহার AURA-তেও আছে; SCK macOS-only |
| `capture/displays_win.py` (90L) | Win32 display enumeration, DPI-aware, negative origin (secondary monitor) | ছড়ানো | 🔶 Pattern | Multi-monitor + DPI scaling-এর coordinate bug-এর classic উৎস — HP-তে field test-এর আগে এই pure module-এর সাথে তুলনা করা ভালো |
| `privacy.py` (`lit_outside`) | Target box-এর বাইরে কত % pixel "lit" — capture আসলেই target-এ সীমাবদ্ধ কিনা self-check | নেই | ✅ **TAKE (pattern)** | AURA-র mss fallback rectangle capture করে — উপরে অন্য window থাকলে সেটাও frame-এ ঢোকে। `lit_outside` দিয়ে সন্দেহজনক capture নিজে ধরিয়ে দেওয়া যায়; WGC path-এও sanity check হিসেবে |
| `draw.py` | Screen-এ shape/ink আঁকা (guide mode) | Overlay outline (`pc_control.rs`) আছে | ❌ বাদ | Windows-এ ওদের draw এখনো TODO; AURA overlay ইতিমধ্যে আছে |
| `elements.py` | (Category 01-এ cover) | — | — | একই file দুই category-তে copy |

---

## Category 03 — AGENT_BRAIN_PLANNER (20 files)

| Module | কাজ | AURA-তে এখন | Verdict | কারণ |
|---|---|---|---|---|
| `brain/loop.py` (1279L) | Streaming planner: model লিখতে লিখতেই line parse → safety → dispatch; turn শেষে screen-change wait | `planner.py` (8-step plan) + `computer_use` loop | ❌ বাদ (wholesale) / 🔶 একটা অংশ | Streaming dispatch AURA-র policy+verifier model-এর সাথে মেলে না — AURA ইচ্ছাকৃতভাবে পুরো plan আগে দেখে। **কিন্তু** "action-এর পর screen react করার জন্য অপেক্ষা, তারপর নতুন frame" — এই app-response wait patternটা computer_use loop-এ আছে কিনা যাচাই করা ভালো |
| `brain/prompt.py` (337L) | Planner prompt + per-turn context (frame age, element table, platform) | `providers/router.py` prompt + session context | 🔶 Pattern | Prompt-এর গঠন (platform-aware shortcuts: Windows-এ ctrl, macOS-এ cmd) — AURA prompt-এ platform hint আছে কিনা check করার মতো ছোট জিনিস |
| `instant.py` (310L) | Model call-এর আগেই ছোট English grammar: `scroll down a page`, `again`, `a little more` (15s repeat window) | `local_intents.py` (913L) — Banglaসহ অনেক বড় | 🔶 Pattern (ছোট) | AURA এগিয়ে আছে। একমাত্র নতুন nicety: **repeat-scroll** ("আরেকবার/একটু বেশি") 15-second window — local intents-এ যোগ করা যায় |
| `live/agent.py` (730L) | Always-on realtime session (mic+screen এক WebSocket-এ), function call → line command | Gemini Live voice (Rust host, locked tools) | ❌ বাদ (wholesale) | AURA-র voice architecture আলাদা ও shipped; Live screen-streaming AURA-র on-demand capture নীতির বিপরীত |
| `live/gemini.py` (186L) | Gemini Live backend | `voice.rs` + Gemini Live provider | 🔶 তুলনা | AURA-র locked-setup (short-lived token) security model ওদের চেয়ে strong — বদলানোর দরকার নেই; শুধু frame-rate cap (≤1fps) idea-টা note |
| `live/resolve.py` (403L) | Spoken target ("search field", "second result") resolve: 1) AX tree (free) 2) grounding model | UIA name-first (`windows_uia.py`), OCR-এ UIA wins | 🔶 Pattern | নীতি একই — AURA ইতিমধ্যে "সস্তা প্রথমে" করে। Ordinal handling ("second result") UX-এর জন্য ছোট addition হতে পারে |
| `live/qwen.py` (73L) | Qwen Omni realtime | — | ❌ বাদ | File-এ নিজেই লেখা: "EXPERIMENTAL and UNTESTED" — key ছাড়া চলবে না |
| `live/openai.py` | OpenAI Realtime backend | — | ❌ বাদ | AURA Gemini Live-এ voice; দ্বিতীয় realtime stack বোঝা বাড়ায় |
| `clock.py` (106L) | প্রতি action-এর **ছয়টা clock** (observation/transport/inference/dispatch/app_response/feedback, ms-এ) | Diagnostics/audit আলাদা | 🔶 **Pattern (P1)** | HP-র "slow কেন" জাতীয় bug debug-এ gold — AURA computer_use loop-এ timing evidence যোগ করলে field log থেকেই বোঝা যাবে কোন stage সময় খাচ্ছে। ছোট, pure module |
| `server/session.py` (1139L) + `dispatch.py` | WS session, task store, ack-সহ dispatch | IPC runtime (`runtime.py`, 38 ops) | ❌ বাদ | AURA-র IPC contract generated ও pin-tested; ওদের server ধার নেওয়ার অর্থ দুই system মেশানো |
| `types.py` | Shared dataclasses | AURA-র নিজের models | ❌ বাদ | সরাসরি dependency ছাড়া copy করার মতো কিছু নেই |

---

## Category 04 — AI_MODEL_PROVIDERS (28 files)

| Module | কাজ | AURA-তে এখন | Verdict | কারণ |
|---|---|---|---|---|
| `providers/gemini.py`, `openai_compatible.py`, `openrouter.py`, `deepseek.py`, `vercel.py` | httpx SSE streaming adapter-সমূহ | Native Gemini + OpenAI-compat router | 🔶 বেশিরভাগ covered | DeepSeek/Vercel/OpenRouter — OpenAI-compatible endpoint, AURA router-এ base_url দিলেই চলে। একমাত্র আসল gap: **Anthropic native** (Messages API format আলাদা) — Claude API key দিয়ে চালাতে চাইলে P2 addition |
| `providers/gemini_computer_use.py` (558L) | Gemini-র native `computerUse` tool (0-999 grid) ওদের line-এ map | নিজের vision loop + verifier (87 verbs) | ⏸ **Future optional** | Native computer-use model grounding-এ strong হতে পারে, কিন্তু AURA-র contract-first design-এর বাইরে — নিলে router-এর পেছনে *optional backend* হিসেবে, verifier evidence সহ। Replacement হিসেবে নয়। HP-তে field test ছাড়া সিদ্ধান্ত নয় |
| `providers/chatgpt.py` (1011L) + `claude_code.py` (226L) | User-এর signed-in Codex/Claude Code CLI দিয়ে plan — **API key ছাড়া subscription ব্যবহার** | API-key providers | ⏸ **Future optional** | Free-ব্যবহারকারীর জন্য আকর্ষণীয় (আগের "paid key নয়" নীতির সাথে মেলে), কিন্তু HP-তে Codex/Claude CLI + subscription আছে কিনা অনিশ্চিত, subprocess trust complexity বেশি। `windows_trust.py`-এর ACL check ছাড়া নেওয়া যাবে না |
| `providers/windows_trust.py` (209L) | Trusted executable-এর Windows ACL check (fail-closed): exe ও তার folder untrusted principal দিয়ে replace করা যায় কিনা | নেই | 🔶 **Pattern (P1 security)** | AURA এখন MCP stdio server launch করে (npx ইত্যাদি) — executable path ACL verify করা সেই attack surface-এর জন্য সরাসরি প্রাসঙ্গিক। ছোট, self-contained |
| `providers/anthropic.py` | Anthropic Messages SSE | নেই (OpenAI-compat-এর বাইরে) | ⏸ Optional | শুধু Claude key ব্যবহারের জন্য |
| `decide/base.py` + adapters (`gemini_decisions`, `openai_decisions`, `jev`, `structured`, `nemotron`) | Bounded typed judgments ("risk score", "step done?", "addressed to agent?") দেওয়া ছোট model layer | Deterministic policy + verifier | ❌ বাদ (remote decider) | AURA-র স্পষ্ট নীতি: *"rules... none of them ask the model for its opinion"*। Model-based risk score safety gate-এ ঢোকালে সেই নীতি ভাঙে। নিচের `local.py` pattern-টাই AURA-র নীতির সাথে মেলে |
| `decide/local.py` (121L) | **Offline heuristic**: risky-word regex (send/delete/pay/credentials + 9 ভাষা), imperative detection | Policy R0–R5 (verb-based) | 🔶 **Pattern (P1)** | Verb-based policy ধরতে পারে না: "Send button-এ click" বা typed text যাতে "password" আছে — **risky-word floor** হিসেবে deterministic wordlist (Banglaসহ) নিলে CONFIRM trigger বাড়ে, model লাগে না। AURA philosophy-র সাথে পুরো সামঞ্জস্যপূর্ণ |
| `decide/fake.py` | Scripted decider (test-এর জন্য) | Test doubles আছে | 🔶 Pattern | Decider না নিলেও "scripted fake backend" test pattern AURA-তে ইতিমধ্যে ব্যবহৃত |
| `catalog.py` (227L) | OpenRouter/Vercel-এর public model list fetch (key ছাড়া), vision+tools filter, 24h cache | Manual provider/model config | 🔶 **Pattern (P1)** | Settings-এ "কোন model screen+tool চালাতে পারে" live দেখানো যায়; cache-সহ ছোট module। User-এর free-model খোঁজার জন্যও কাজে লাগবে |
| `config.py` (392L) | TOML + env + CLI layered config, key env registry | DB settings + OS keychain + env seam | ❌ বাদ (wholesale) | AURA keychain-based secret model ওদের চেয়ে strong (secret config file-এ যায় না — AURA নীতি)। Layered config ধারণাটা পরিচিত, নেওয়ার কিছু নেই |

---

## Category 05 — VOICE_AUDIO_STT_TTS (14 files)

| Module | কাজ | AURA-তে এখন | Verdict | কারণ |
|---|---|---|---|---|
| `audio/local_speech.py` (400L) | On-device STT: Parakeet/Canary/Whisper ONNX, SHA-256 pinned model download | Gemini Live voice (cloud) | ⏸ **Defer** | শর্ত: **Python 3.12/3.13 only** (`onnx-asr` extra) — AURA sidecar Python version-এর সাথে compatibility check ছাড়া অসম্ভব। HP 8GB RAM-এ Whisper-small চললেও Gemini Live ইতিমধ্যে কাজ করে। Offline voice জরুরি হলে আগে Python 3.12 sidecar সিদ্ধান্ত, তারপর এটা। বিকল্প হিসেবে `faster-whisper` (3.11 wheel আছে) route-ও বিবেচ্য |
| `audio/vad.py` (89L) | Pure-Python energy VAD (adaptive noise floor, hangover) | Gemini server VAD (HIGH/LOW) | 🔶 Pattern | Local STT/PTT mode না এলে দরকার নেই। এলে এই ছোট module-এর আকারটাই ঠিক |
| `audio/utterance.py` (142L) | Silence gate (নীরব recording cloud-এ পাঠায় না), noise-tag পরিষ্কার, whole-utterance stop words (বহুভাষিক) | PTT overlay (Rust), voice emotion ইত্যাদি | ✅ **TAKE (pattern, ছোট)** | তিনটা ছোট helper-ই portable: (1) silence পাঠানোর আগে থামানো — privacy + খরচ, (2) `[BLANK_AUDIO]` জাতীয় tag পরিষ্কার, (3) "stop" একা বললে task থামাও — **Bangla stop word ("বন্ধ করো" ইত্যাদি) যোগ করে** AURA-তে নেওয়া যায় |
| `audio/voice.py` (239L) | VAD → partial STT → "addressed to agent" → callback pipeline | Gemini Live session | ❌ বাদ | Pipeline-এর প্রতিটা ধাপ AURA-তে Gemini-র ভেতরে; আলাদা pipeline মানে দ্বিতীয় voice stack |
| `audio/windows_voice.py` (344L) | English regex দিয়ে Windows voice command ("open chrome and type...") | `local_intents.py` Banglaসহ | ❌ বাদ | AURA local intents-এর subset মাত্র, English-only |
| `audio/fast_english.py` | Local English command recognition (Windows launcher) | — | ❌ বাদ | English-only, AURA-র চেয়ে ছোট |
| `audio/stt.py` (373L) | Pluggable cloud STT (OpenAI/Groq-compatible transcription) | — | ⏸ Optional | শুধু non-realtime voice mode এলে |
| `audio/speak.py` (223L) | OS voice দিয়ে reply পড়া (CLI-র জন্য) | Gemini Live audio output + media tools | ❌ বাদ | Desktop app-এ Gemini audio-ই যথেষ্ট |
| `audio/sources.py` | WAV/mic chunk source | Rust host audio | ❌ বাদ | Test utility মূলত |
| `cli.py` (1576L) | পুরো CLI (`run|doctor|replay|bench|serve|mcp|update`) | Tauri desktop app | ❌ বাদ | Form factor আলাদা |

---

## Category 06 — SAFETY_PRIVACY_APPROVAL (10 files)

| Module | কাজ | AURA-তে এখন | Verdict | কারণ |
|---|---|---|---|---|
| `safety/gate.py` (324L) | 4 স্তর: hard-deny (shell text অবfuscation undoসহ — `s\udo` ধরা) → always-confirm combos → decider risk score → **risky element-name floor** ("Delete"/"Send"/"Pay" button নাম হলেই confirm) | Deterministic R0–R5 policy (`policy.py`) + CONFIRM banner | 🔶 **দুটো pattern P1** | (1) **Risky-word floor**: verb-based policy-এর blind spot ঢাকে — pixel click কোন button-এ পড়ল তার নাম দেখে confirm। AURA-র UIA name-এর সাথে সরাসরি মেলে। (2) **Deny-text obfuscation undo**: shell-text verbs (`run_shell` DENY) ইতিমধ্যে বন্ধ, কিন্তু typed text-এ `s\udo` জাতীয় trick verifier/policy-তে ধরার pattern ভালো। (3) Decider risk score — ❌ (Category 04-এ ব্যাখ্যা) |
| `safety/killswitch.py` (31L) | Esc×2 in 1s → সব বন্ধ (pure logic) | Emergency shortcut (ভিন্ন keycombo) | 🔶 Pattern | Esc×2 intuitive; কিন্তু AURA বেছে নিয়েছে configurable global shortcut — দুটো একসাথে রাখা যায় (shortcut primary, Esc×2 secondary) |
| `act/interrupt.py` + `interrupt_win.py` | (Category 01) | নেই | ✅ **TAKE (pattern) — এই category-র সবচেয়ে গুরুত্বপূর্ণ** | LL hook + OUR_TAG মিলিয়ে একটাই feature: user physical input → agent pause। AURA-তে এখন সবচেয়ে বড় safety/UX gap |
| `privacy.py` (`FrameGuard`) | Capture target-app-এ সীমাবদ্ধ কিনা `lit_outside` দিয়ে যাচাই, না হলে run refuse | Window-scope broker (attack আটকায়, কিন্তু capture-এর পর self-check নেই) | ✅ **TAKE (pattern)** | Category 02-এ বিস্তারিত। mss fallback-এর জন্য বিশেষভাবে জরুরি |
| `redact.py` (102L) | Provider error/log-এ credential scrub: configured key values + token shapes (`sk-...`, `AIza...`, Bearer, JWT, `?key=`) | PII redaction (`input_router.py`), secret-key redaction (`storage/db.py`) — কিন্তু **provider-error echo scrub নেই** | ✅ **TAKE (adapt করে)** | সবচেয়ে সহজ, সর্বোচ্চ ROI-এর একটা: ছোট pure module, নতুন dependency নেই। AURA-র secret source (OS keychain) থেকে values নিয়ে adapt করতে হবে। Log/session log-এ key ফাঁস হওয়ার ঝুঁকি সরাসরি কমে |

---

## Category 07 — MEMORY_NOTES_MCP_PROTOCOL (7 files)

| Module | কাজ | AURA-তে এখন | Verdict | কারণ |
|---|---|---|---|---|
| `mcp/__init__.py` (269L) | OpenSkydive **MCP server**: অন্য agent (Claude Code ইত্যাদি) OpenSkydive-এর computer-use tool call করতে পারে; Bearer token ≥32 chars, `hmac.compare_digest` | AURA MCP **client/manager** (v13.26.30/.31) | ❌ এখন বাদ / 🔶 Future | দিক উল্টো — AURA consume করে, ওরা expose করে। ভবিষ্যতে "AURA-কে MCP server হিসেবে expose" feature এলে token-auth pattern-টা সরাসরি কাজে লাগবে। এখন scope নয় |
| `protocol/openskydive-protocol.v1.json` + README | Brain↔client WS contract, JSON Schema 2020-12, `additionalProperties: false` | `contracts/ipc.schema.json` v7 (generated) | 🔶 Pattern only | Schema-ভিত্তিক contract + spec-test idea AURA-তে ইতিমধ্যে আছে (generated contracts + pin tests)। ওদের `x-events/x-direction` annotation ধরনটা documentation-এর জন্য আকর্ষণীয়, কিন্তু schema বদলানোর কারণ নেই |
| `clients/core/src/protocol.rs` + tests/spec.rs | Rust structs vs JSON schema auto-check | Contract pin tests (pytest + Vitest + Rust voice list test) | 🔶 Pattern | "দুই ভাষার contract এক schema থেকে যাচাই" — AURA-তেও একই নীতি (gen_contracts.py)। নতুন কিছু শেখার নেই, শুধু নিশ্চিতকরণ |
| `user_group.py` (30L) | Linux user-private-group permission check | — | ❌ বাদ | Linux-only, Windows product-এ প্রযোজ্য নয় |
| `app_notes.rs` | Windows app-ভিত্তিক notes | Memory manager (সাধারণ, vault-sealed) | ❌ বাদ | AURA memory category অনুযায়ী অনেক বেশি general |

**সতর্কতা (pack README-ও বলেছে):** এটা "memory system" নয় — pack-এর নামে থাকলেও conversation memory হিসেবে নেওয়ার কিছু এখানে নেই। AURA-র memory (manager + extract + embeddings) এই category-র সবকিছুর চেয়ে বড়।

---

## Category 08 — TESTS_AND_VALIDATION (20 files)

AURA-তে এখন **116টা test file, 1322 pytest + Vitest suite** — সংখ্যায় AURA এগিয়ে। তবু pattern হিসেবে তিনটা জিনিস মূল্যবান:

| Pattern | বিবরণ | Verdict |
|---|---|---|
| Fake backend everywhere (`fakes.rs`, `fake.py` decider/provider, session_fake) | OS/model/network ছাড়াই পুরো session test — CI-তে live machine ছাড়া চলে | 🔶 AURA-তেও একই নীতি (in-memory backend, fake dispatcher) — শুধু `test_windows_input.py`-এর "fake dispatcher দিয়ে pure translation test" আকারটা পরিষ্কার |
| Fixture app E2E (`bin/fixture.rs` — known secret-সহ borderless test window) | নিজের desktop-ই test target, secrets leak test করা যায় | 🔶 **HP field verification-এর জন্য idea** — আসল Chrome/app না ছুঁয়ে controlled window-এ end-to-end যাচাই |
| Windows-specific test split (`test_windows_display/input/policy/voice`) | Platform-gated test যাতে Linux CI-তেও Windows logic verify হয় (mock handle দিয়ে) | 🔶 Pattern | AURA CI Windows-এ চলায় আংশিক covered; mock-boundary শৈলীটা CDP/MCP test-এ ইতিমধ্যে ব্যবহৃত |

বাকি test file (`test_brain`, `test_live` 847L ইত্যাদি) ওদের architecture-এর সাথে বাঁধা — copy করার মতো নয়।

---

## Category 09 — PROJECT_REFERENCE_AND_BUILD (15 files)

| জিনিস | Verdict | কারণ |
|---|---|---|
| `LICENSE` (MIT) | ✅ **সব port-এর শর্ত** | কোনো module adapt করলেই: (1) MIT copyright notice `THIRD_PARTY_NOTICES.md`-এ যোগ, (2) source file-এ attribution header, (3) SBOM regen (AURA প্রক্রিয়া অনুযায়ী)। MIT মানে royalty/permission সমস্যা নেই |
| `pyproject.toml` — exact pin philosophy | 🔶 নিশ্চিতকরণ | ওদের "exact pins on purpose... bump deliberately" — AURA `requirements.lock`-এ একই নীতি। Dependency-set review-এর মনোভাব দুই প্রোজেক্টেই মেলে |
| `clients/deny.toml` (cargo-audit config) | 🔶 ছোট borrow | AURA CI-তে cargo licensing/audit gate যোগ করা যায় (optional, P2) |
| `packaging/OpenSkydive.wxs` + `build-msi.ps1` | ❌ বাদ | AURA Tauri MSI installer-ই যথেষ্ট; WiX আলাদা করে নেওয়ার কারণ নেই |
| `Makefile`, `.env.example`, `SECURITY.md`, `CONTRIBUTING.md` | ❌ বাদ | AURA-র নিজের build/docs প্রক্রিয়া আছে |
| `clients/Cargo.lock` | ❌ বাদ | ওদের workspace-এর lockfile; AURA `Cargo.lock` আলাদা |

---

## Priority Roadmap — কী নিলে কী লাভ (recommendation)

### P0 — ছোট, দ্রুত, সরাসরি মূল্য

1. **`redact.py` adapt করা** — provider error ও session log-এ credential scrub। Keychain-এর secret values source হিসেবে। আকার: ~100L pure module + test। ঝুঁকি: প্রায় শূন্য।
2. **User-input interrupt** — LL hook (listen-only) + agent input-কে আলাদা করার ব্যবস্থা → vision loop-এ user physical input = সাথে সাথে pause, Esc×2 = kill। সিদ্ধান্তের জায়গা: (ক) injection-এ `OUR_TAG` দিতে হলে AURA-র SendInput path pywinauto থেকে নিজের ctypes layer-এ নিতে হবে (বেশি কাজ, সঠিক), অথবা (খ) নিজের action-এর পর ছোট সময়-জানালায় input ignore করা (দুর্বল, ভুল pause হতে পারে)। **(ক) recommend**, Rust host-এ hook হলে ভালো (global-shortcut ইতিমধ্যে সেখানে)।
3. **ChangeGate pattern** — computer_use/vision loop-এ unchanged frame skip (thumbnail diff + heartbeat)। Cloud vision খরচ/latency কমে।

### P1 — এরপর

4. **Risky-word floor** — UIA element নাম বা typed text-এ send/delete/pay/credential শব্দ থাকলে CONFIRM (deterministic, Bangla wordlistসহ)। Policy/verifier স্তরে।
5. **`lit_outside` self-check** — mss fallback capture-এ leak সন্দেহ হলে loud warn/refuse।
6. **Six-clocks timing** — computer_use diagnostics-এ per-action timing evidence (HP field log-এর জন্য)।
7. **Windows ACL trust check** — MCP stdio executable launch-এর আগে (post-MCP security hardening)।
8. **Live model catalog** — provider settings-এ vision+tools-capable model list (24h cache)।
9. **Utterance helpers** — silence gate + transcript clean + Bangla stop-words।
10. **Stale-element re-check** — click-এর ঠিক আগে element নাম/rect মিলিয়ে দেখা।

### P2 — শর্তসাপেক্ষে

11. **Background input mode** (PostMessage, pointer steal ছাড়া) — ঐচ্ছিক mode হিসেবে; সব app নেয় না।
12. **Gemini Computer Use backend** — router-এর পেছনে optional; HP field test-এর পর সিদ্ধান্ত।
13. **Anthropic native adapter** — শুধু Claude API key ব্যবহারের চাহিদা থাকলে।
14. **Local STT** — Python 3.12/3.13 sidecar সিদ্ধান্তের পর; নাহলে faster-whisper বিকল্প।
15. **cargo-deny CI gate**, **fixture-app E2E** (HP verification-এর সময়)।

### স্পষ্টভাবে বাদ

- Line grammar ও পুরো brain/server session architecture
- Dexter pointer lane (external GPU/MLX server — HP-তে অসম্ভব)
- Rust client wholesale adopt (rewrite — standing directive-এর বিরুদ্ধে)
- Remote/LLM decider (`jev`, Decisions API) — AURA নীতির সাথে সাংঘর্ষিক
- MCP server অংশ (এখন scope নয়; ভবিষ্যতে pattern হিসেবে আসতে পারে)
- Qwen realtime (untested), OpenAI Realtime (দ্বিতীয় voice stack), macOS/Linux client অংশ, draw/ink
- Grok-সম্পর্কিত কিছুই pack-এ **নেই** — সুতরাং Grok ফেরত আনার প্রশ্নই ওঠে না; AURA-র Grok-বর্জন সিদ্ধান্ত অপরিবর্তিত

---

## Integration Rules (যেকোনো port-এর আগে)

1. **Copy-paste নয়, adapt:** ওদের module AURA contract (87 verbs / 38 IPC ops) মেনে নিজের করে লিখতে হবে; line-grammar বা ওদের `types.py`-এর উপর নির্ভরশীল code সরাসরি আসবে না।
2. **License:** MIT notice + `THIRD_PARTY_NOTICES.md` আপডেট + SBOM regen — একই commit-এ।
3. **নতুন dependency হলে:** `requirements.lock` pin + frozen sidecar impact যাচাই (Pillow ইতিমধ্যে আছে — P0-এর তিনটার কোনোটারই নতুন dep লাগবে না)।
4. **Test pin:** প্রতিটা port-এর সাথে নিজের test; count-pin (verbs/ops বদলালে) আপডেট।
5. **HP field verification:** interrupt/change-gate-এর মতো আচরণ-বদলের জিনিস HP-তে আসল desktop-এ যাচাই ছাড়া "done" নয়।
6. **Secret নীতি অপরিবর্তিত:** key শুধু OS keychain-এ; `redact.py` adapt-ও একই source থেকে values নেবে, config file থেকে নয়।

---

## শেষ কথা

Pack-টা "নতুন agent বানানোর কাঁচামাল" হিসেবে ভালো, কিন্তু AURA ইতিমধ্যে একই সমস্যার নিজস্ব উত্তর অনেক জায়গায় বানিয়ে ফেলেছে (memory, MCP client, verifier, local intents, CDP)। Pack থেকে আসল লাভ **পাঁচটা নির্দিষ্ট gap**-এ: credential scrub, user-interrupt, change-gate, risky-word floor, frame-leak self-check। এগুলো ছোট, AURA নীতির সাথে মেলে, এবং প্রতিটা আলাদাভাবে ship করা যায়।

**পরবর্তী ধাপের সিদ্ধান্ত user-এর:** P0 তিনটার কোনটা দিয়ে শুরু করা হবে — নাকি আগে HP field verification (interrupt ছাড়াই বর্তমান build যাচাই) শেষ করা হবে।
