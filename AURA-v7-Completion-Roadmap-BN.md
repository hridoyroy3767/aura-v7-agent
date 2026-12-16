# AURA v7 — আর্কিটেকচারভিত্তিক Completion Roadmap

এই ট্র্যাকার `/home/user/uploads/AURA_PromptWithArchitecture_v7.html`-এর P0–P7 delivery phases ও acceptance gate ধরে তৈরি। **PASS মানে শুধু উল্লেখিত evidence-এর জন্য PASS**; পূর্ণ agent ready বলার জন্য সব release gate বন্ধ হতে হবে। কোনো real API key, paid call, microphone capture, screen capture বা PC action ব্যবহারকারীর স্পষ্ট সম্মতি ছাড়া করা হবে না।

## বর্তমান অবস্থা (2026-12-16; screenshot + workspace evidence)

| Phase | অবস্থা | যা প্রমাণিত | যা বাকি / acceptance gate |
|---|---|---|---|
| P0 — Architecture lock | PARTIAL | ADR, threat model, contracts ও permission matrix repo-তে আছে। | Architecture review/sign-off; unresolved critical safety assumptions নেই—এটি checklist-এ যাচাই করে বন্ধ করা। |
| P1 — Desktop foundation | PARTIAL | GitHub Windows P1 run #12 সবুজ; MSI workflow #6 সবুজ; ব্যবহারকারীর PC-তে Tauri UI চালু, runtime named pipe listening, HealthProbe ও MemoryManage সফল—সর্বশেষ `runtime.log` screenshot। পুরোনো traceback-এর পরে সফল runtime entries আছে। | Clean shutdown, child kill/restart, bad IPC recovery ও final fresh-install smoke test। |
| P2 — Text AI + providers | PARTIAL | Gemini/Grok adapters; planner offline tests 27/27 এবং পূর্ণ Python suite pass (একটি Windows-only skip); Gemini-র saved OS keyring credential runtime child-এ সরবরাহের bridge; text model allowlist + `AURA_GEMINI_MODEL` selection (default `gemini-3.8-flash`)। | GitHub Windows check-এর প্রথম run-এ `tests/test_planner.py`-এর Linux-only `/tmp` path-এ collection failure; portable `tempfile.gettempdir()` fix-এর পর পরের run SBOM freshness test-এ fail করে। Root cause: SBOM generator Windows-এ backslash path লিখছিল, Linux artifact-এ forward slash ছিল। Generator-এ POSIX path canonicalization ও regression assertion যোগ; SBOM regenerate-এর পরের Windows run `test_policy.py`-এর hard-coded `/home/user/Documents` ও `test_runtime.py`-এর locale-default Bengali read-এ fail করেছে। Tests portable temp root + explicit UTF-8-এ বদলানোর পর latest Windows run-এ allow-root check fail: target Windows 8.3 short path-এ resolve হলেও configured root text path-এ ছিল। `path_allowed()` এখন উভয় দিক resolve করে; root alias regression test যোগ। Targeted policy/runtime/SBOM tests pass, local full suite 217 passed + 1 skip. Workflow path update-এর পর Windows rerun সবুজ (runs 49742456796/49743207915); Tauri bridge compile ও MSVC native tests CI-তে pass। Live-smoke harness তৈরি: `scripts/gemini_smoke.py` (একটি bounded live plan; key না থাকলে exit 2, request ছাড়াই) + manual-only `gemini-smoke.yml` + ৪টি offline test (PR #3, CI green 49769992021/49770919426)। প্রথম live call হবে user যখন repository secret `GEMINI_API_KEY` রাখে ও Actions থেকে Run workflow চাপে। এখনও কোনো live API call হয়নি। |
| P3 — Voice | PARTIAL (manual round-trip observed) | User reports speaking to AURA and receiving responses; transcript screenshot shows a two-way exchange. The old log's schema traceback is followed by successful runtime/listening/IPC entries. Error-path isolation step done: every failure now carries a machine-readable `reason` (`response-decode`/`response-process`/`server-rejected`/`relay`/`socket`/`startup`/`timeout`/`setup`) plus payload-free frame diagnostics; 9 new tests, 63/63 UI tests green on Windows CI (PR #4, runs 49773819312/49774555874), fresh MSI rebuilt (run 49774555714). Transcript correction shipped (PR #6): per-line edit → save/cancel with empty-draft guard, mic-muted state in the status chip, +3 integration tests → 66/66 UI green (runs 49784546887/49785951311), MSI rebuilt (49785951247); user reports live conversation working with their key. | Formal Live API/backend evidence, permission-denial and reconnect/error tests; do not claim full P3 until these gates pass. |
| P4 — Memory | PARTIAL | SQLite/FTS5, explicit CRUD/consent, selected-context plumbing ও tests আছে; auto-injection নেই। | Installed UI-তে inspect/search/export/forget, restart persistence, data deletion ও no-secret-leak acceptance manual smoke test। |
| P5 — PC capabilities | PARTIAL | Policy/approval core ও deterministic backend tests আছে; browser pack-এর local tests আছে। | Real Windows UIA/app/file/system backends নিরাপদে implement ও test; destructive/external action exact approval ছাড়া deny—adversarial runner tests। |
| P6 — Screen assistance | PARTIAL | OCR/UI tree trust boundaries, redaction ও opt-in logic আছে। | Real Windows capture/OCR/UIA-tree provider, visible consent/state, scope enforcement, sensitive-field redaction, no silent capture test। |
| P7 — Release hardening | PARTIAL | Windows MSI artifact তৈরি হয়েছে; SBOM, updater signature verifier ও fail-closed logic আছে। | MSI apply/rollback end-to-end, signed release/update, Windows Job Object OS isolation (না থাকলে claim বাদ), dependency advisories review, clean install/uninstall, SLO measurements, release checklist/security review। |

## কাজের ধাপ / execution order

1. **P2 Text AI + providers (বর্তমান ধাপ)** — saved keyring → runtime bridge-এর Windows build যাচাই; offline/mocked tests; তারপর কেবল আগের স্পষ্ট অনুমোদনের সীমার মধ্যে real text-planning call, Google-এ prompt যাবে এবং সম্ভাব্য charge হতে পারে। কোনো live call এখনো হয়নি।
2. **P3 Voice response failure** — response parser/error path-ийг instrument/test করে root cause নির্ধারণ; model/API request, WS event format ও mic path আলাদা করে isolate. Credential চাওয়া/লগ করা নয়। Unit/mock tests green না হওয়া পর্যন্ত installer update নয়।
3. **P4 Memory acceptance** — installed UI-তে CRUD/export/delete, restart persistence ও explicit context selection যাচাই।
4. **P5 Windows capabilities** — action-by-action backend, least privilege, exact approval, evidence/verifier; default off until verified.
5. **P6 Screen** — scoped/visible capture, consent, OCR trust boundary, sensitive content handling.
6. **P1/P7 release gates** — lifecycle/recovery, signer, update/rollback, OS isolation, reproducible artifact, clean install/uninstall, security/SLO review.
7. **Final gate** — architecture P0–P7 acceptance matrix-এ explicit PASS/PARTIAL/NOT TESTED evidence; unresolved critical/high issue থাকলে release বন্ধ।

## Non-goals / safety guardrails

- GitHub Actions সবুজ হওয়া মানে agent user's PC-তে install/run হয়—এমন নয়। MSI install করা ও runtime smoke test আলাদা evidence।
- Gemini/Grok real call, local microphone, screen capture, file/system action—প্রতিটিতে আলাদা user consent প্রয়োজন।
- Model কখনো সরাসরি action execute করবে না; policy + exact approval + verifier boundary অতিক্রম না করলে action হবে না।
- User secret/API key assistant chat, URL, command line, source বা log-এ যাবে না।
- Current Windows named-pipe, Tauri compile, Rust tests and MSI workflows green are CI evidence only; voice response failure on the user's installed app remains open.
