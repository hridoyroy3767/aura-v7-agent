# AURA Enterprise Agent — Architecture v5

28 modules · 47 typed edges · 8 trust boundaries

## Trust boundaries

- **Client · UI** — desktop + web view, never blocks, holds no secrets
- **Input · Channels** — text, voice, screen, OS events — opt-in, rate-limited
- **Edge · Ingest** — normalise, redact, size-limit — one auditable door
- **Core · Orchestration** — brain process, asyncio, state machine, cancellable
- **Policy · Consent** — single mandatory gate; deny-by-default
- **Executors · Sandboxed** — tools process; typed verbs only, no shell
- **Cloud · Model Providers** — sees redacted text only; never executes
- **Local · Stores** — SQLite + vectors + traces, encrypted at rest

## Request path

### 1. Client · UI

#### Desktop Shell

`ui/shell.py` · `UI process` · Client · UI · risk **low** · stage **run**

অ্যাপের মূল খোলস: লাইফসাইকেল, ট্রে, নোটিফিকেশন, কনফার্মেশন ডায়ালগ। কোনো সিদ্ধান্ত নেয় না — শুধু দেখায় আর কমান্ড পাঠায়।

| | |
|---|---|
| ইনপুট | SessionState<br>ConfirmRequest |
| আউটপুট | UserCommand<br>ConfirmResult |

সিদ্ধান্ত:
- Ctrl+Space হটকি ও ট্রে
- CONFIRM মডাল ব্লক করে না — অ্যাসিঙ্ক
- ক্র্যাশ হলে এজেন্ট আলাদা প্রসেসে বাঁচে

লাইব্রেরি: `PySide6`, `pystray`

#### Chat & Activity View

`ui/web/index.ts` · `UI process` · Client · UI · risk **low** · stage **run**

চ্যাট, লাইভ ট্রেস, অ্যাকশন টাইমলাইন ও সেটিংস — Qt WebEngine-এ। পাইথনের সাথে শুধু একটা সংকীর্ণ লোকাল ব্রিজ (typed JSON-RPC) দিয়ে কথা বলে।

| | |
|---|---|
| ইনপুট | Response<br>TraceEvent |
| আউটপুট | UserCommand<br>SettingsPatch |

সিদ্ধান্ত:
- সংকীর্ণ ব্রিজ — UI সরাসরি PC কন্ট্রোল করতে পারে না
- প্রতিটা কমান্ডে trace id
- টাইপ করা মেসেজ STT-র চেয়ে অগ্রাধিকার পায়

লাইব্রেরি: `TypeScript`, `Qt WebEngine`, `JSON-RPC`

#### Update & Release Manager

`updater/service.py` · `Updater process` · Client · UI · risk **medium** · stage **ship**

সাইনড রিলিজ ম্যানিফেস্ট যাচাই, staged ডাউনলোড, integrity চেক, আর রোলব্যাক-সহ আপডেট। আপডেট কখনো নীরবে executable বদলায় না।

| | |
|---|---|
| ইনপুট | ReleaseManifest |
| আউটপুট | UpdatePlan<br>UpdateStatus |

সিদ্ধান্ত:
- কোড-সিগনেচার + হ্যাশ যাচাই
- ইনস্টল/রিস্টার্টের আগে ইউজার সম্মতি
- A/B স্টেজিং ও রোলব্যাক পথ

লাইব্রেরি: `cryptography`, `packaging`

### 2. Input · চ্যানেল

#### Text & Hotkey Input

`input/text.py` · `UI process` · Input · Channels · risk **low** · stage **run**

টাইপ করা অনুরোধ, হটকি আর কনফিগার করা ট্রিগার। একই normalized ইভেন্ট ফরম্যাটে ঢোকে।

| | |
|---|---|
| ইনপুট | RawKeystrokes |
| আউটপুট | RawInput(text) |

সিদ্ধান্ত:
- ওয়েক-ওয়ার্ড ও হটকি অপ্ট-ইন
- IME/বাংলা কিবোর্ডে ট্রেইলিং স্পেস বাগ
- রেট লিমিট: ৩ কমান্ড/সেকেন্ড

লাইব্রেরি: `pynput`, `keyboard`

#### Voice I/O

`input/voice.py` · `Tools process` · Input · Channels · risk **low** · stage **run**

STT ও TTS — লোকাল faster-whisper প্রাইমারি, ক্লাউড STT অপশনাল। TTS-এ Piper প্রাইমারি, edge-tts ফলব্যাক।

| | |
|---|---|
| ইনপুট | UserAudio(stream) |
| আউটপুট | RawInput(transcript) |

সিদ্ধান্ত:
- অডিও ডিস্কে রাখা হয় না
- হাফ-ডুপ্লেক্স: TTS চলাকালীন মাইক বন্ধ
- ইন্টারনেট না থাকলে স্পষ্ট "টাইপ করো" নোটিশ

লাইব্রেরি: `faster-whisper`, `Piper`, `sounddevice`

#### Capture & OCR

`input/capture.py` · `Tools process` · Input · Channels · risk **medium** · stage **run**

অনুমতি নিয়ে নির্দিষ্ট রিজিয়ন ক্যাপচার, OCR, আর দরকারে ভিশন মডেলকে ছবি পাঠানো। সম্পূর্ণ স্ক্রিন কখনো ডিফল্টে যায় না।

| | |
|---|---|
| ইনপুট | CaptureRequest(region, reason) |
| আউটপুট | RawInput(ocr_text, image?, dpi) |

সিদ্ধান্ত:
- ইউজার-অনুমোদিত রিজিয়নই ডিফল্ট
- DPI/স্কেল ম্যাপিং — ১২৫%/১৫০% স্কেলে কোঅর্ডিনেট ঠিক
- রিডাকশন: পাসওয়ার্ড ফিল্ড, ব্যাঙ্ক অ্যাপ, নোটিফিকেশন ব্ল্যাকআউট

লাইব্রেরি: `mss`, `Pillow`, `tesseract`

#### OS Event Observer

`input/events.py` · `Tools process` · Input · Channels · risk **low** · stage **run**

উইন্ডো/অ্যাপ স্টেট, ফোকাস বদল, ইনপুট আইডল — শুধু অনুমোদিত সিগন্যাল। গোপন কন্টিনিউয়াস মনিটরিং নয়।

| | |
|---|---|
| ইনপুট | ObserverOptIn |
| আউটপুট | RawInput(event) |

সিদ্ধান্ত:
- প্রতি ইভেন্টে থ্রটল, ব্যাটারি-সাশ্রয়ী পোলিং
- ইউজার ইভেন্ট-হিস্ট্রি দেখতে পারে
- স্ক্রিনশট নয় — শুধু মেটাডেটা

লাইব্রেরি: `pywinauto`, `psutil`

### 3. Normalise · এক দরজা

#### Input Router

`core/input_router.py` · `Brain process` · Edge · Ingest · risk **low** · stage **run**

সব ইনপুট এক জায়গায় validate, normalize, redact — typed request বানিয়ে কোর-এ পাঠায়। এজেন্টের একমাত্র প্রবেশদ্বার, তাই এক জায়গাতেই অডিট।

| | |
|---|---|
| ইনপুট | RawInput(text|transcript|ocr|event) |
| আউটপুট | AgentRequest(id, text, images?, context, budget) |

সিদ্ধান্ত:
- সাইজ-লিমিট: টেক্সট ৮KB, ছবি ২টি
- PII রিডাকশন এখানেই (কে কী দেখবে তার একমাত্র ফিল্টার)
- প্রম্পট-ইনজেকশন স্ক্যান: "ignore previous", "system:" প্যাটার্ন ফ্ল্যাগ

লাইব্রেরি: `pydantic`, `regex`

#### Secure IPC Gateway

`core/ipc_gateway.py` · `Brain process` · Edge · Ingest · risk **low** · stage **run**

UI, brain ও tools প্রসেসের মধ্যে authenticated, versioned মেসেজ চ্যানেল। প্রতিটা মেসেজ schema-validated ও request-scoped — অর্থাৎ প্রসেস সীমানা পার হওয়া মানেই আরও একবার চেক।

| | |
|---|---|
| ইনপুট | LocalRPC(request) |
| আউটপুট | ValidatedEnvelope<br>RPCError |

সিদ্ধান্ত:
- Named pipe / localhost, per-session টোকেন
- কঠোর স্কিমা + পেলোড সাইজ লিমিট
- রিপ্লে প্রোটেকশন, টাইমআউট, correlation id

লাইব্রেরি: `pydantic`, `Named Pipes`

### 4. Understand · কনটেক্সট

#### Session & Context

`core/session.py` · `Brain process` · Core · Orchestration · risk **low** · stage **run**

কথোপকথনের সেশন, সাম্প্রতিক কনটেক্সট, সামারি ও টোকেন বাজেট। মেমোরি থেকে শুধু প্রাসঙ্গিক অংশ টানে, পুরো ডেটাবেস নয়।

| | |
|---|---|
| ইনপুট | AgentRequest |
| আউটপুট | PromptContext(msgs, budget, mood) |

সিদ্ধান্ত:
- স্লাইডিং উইন্ডো + রোলিং সামারি
- এক সেশনে সর্বোচ্চ ৩২k টোকেন বাজেট
- মুড বদলালে সেশন রিসেট হয় না

লাইব্রেরি: `SQLModel`, `tiktoken`

#### Persona & Response Style

`core/persona.py` · `Brain process` · Core · Orchestration · risk **low** · stage **run**

টোন, ভাষা (বাংলা/ইংরেজি মিক্স), প্রো-অ্যাক্টিভ কেয়ারের নিয়ম। মুড = প্রম্পট টেমপ্লেট, ম্যাজিক নয় — তাই টেস্ট ও এডিট করা যায়।

| | |
|---|---|
| ইনপুট | MoodState<br>MemorySnippet[] |
| আউটপুট | SystemPrompt |

সিদ্ধান্ত:
- টেমপ্লেট ভার্সন-কন্ট্রোলড, ইউজার-এডিটেবল
- প্রো-অ্যাক্টিভ কেয়ার: ৯০ মিনিট কাজ → ব্রেক সাজেশন
- নিরাপত্তা নির্দেশনা persona দিয়ে ওভাররাইড হয় না

লাইব্রেরি: `Jinja2`, `pydantic`

#### Memory Manager

`core/memory.py` · `Storage` · Local · Stores · risk **medium** · stage **run**

কী মনে রাখা দরকার তা ঠিক করে, সারসংক্ষেপ করে, রিটেনশন মানে — এবং ইউজারকে দেখতে/এডিট/ডিলিট করতে দেয়। সংবেদনশীল ডেটা ডিফল্টে বাদ।

| | |
|---|---|
| ইনপুট | MemoryWrite<br>MemoryQuery(text, k) |
| আউটপুট | MemoryHit[] + score |

সিদ্ধান্ত:
- recall শুধু দরকারে — প্রতি মেসেজে নয়
- ডিলিট = উৎস রেকর্ড + ভেক্টর দুটোই
- ভেক্টর স্টোর কখনো একমাত্র সত্য নয়

লাইব্রেরি: `chromadb`, `sqlite3`

### 5. Think · পরিকল্পনা

#### Planner & Task Queue

`core/planner.py` · `Brain process` · Core · Orchestration · risk **medium** · stage **run**

লক্ষ্যকে ছোট সীমিত ধাপে ভাঙে, নির্ভরতা ও অগ্রগতি ট্র্যাক করে, টাইমআউট/রিট্রাই দেয়, বাতিল করা যায়। একবারে এক ধাপ।

| | |
|---|---|
| ইনপুট | PromptContext<br>LLMPlan |
| আউটপুট | TaskPlan(steps[])<br>StepRequest |

সিদ্ধান্ত:
- সর্বোচ্চ ৮ ধাপ, প্রতি ধাপে সর্বোচ্চ ৩ টুল-কল
- স্টেট মেশিন: pending→running→blocked→done/failed
- পর পর ২ ব্যর্থতায় থেমে ইউজারকে জিজ্ঞাসা

লাইব্রেরি: `asyncio`, `pydantic`

#### Provider Router

`core/llm_router.py` · `Brain process` · Cloud · Model Providers · risk **low** · stage **run**

সব প্রোভাইডারের এক ইন্টারফেস: schema-constrained আউটপুট, টাইমআউট, 429/403-এ exponential backoff ও ফলব্যাক চেইন।

| | |
|---|---|
| ইনপুট | LLMRequest(msgs, tools, schema) |
| আউটপুট | LLMResponse(json, usage, provider) |

সিদ্ধান্ত:
- Gemini প্রাইমারি → Groq ফলব্যাক → লোকাল ছোট মডেল
- ফলব্যাক কখনো পারমিশন বদলায় না
- প্রতি কলের কস্ট/টোকেন ট্র্যাক হয়

লাইব্রেরি: `httpx`, `tenacity`, `jsonschema`

#### Secrets & Cost Guard

`core/vault.py` · `Storage` · Local · Stores · risk **high** · stage **run**

API কী OS keyring/DPAPI-তে (প্লেইন ফাইলে নয়), প্রতি প্রোভাইডারের কোটা/খরচের হিসাব, আর লগ/স্ক্রিনশটে সিক্রেট রিডাকশন।

| | |
|---|---|
| ইনপুট | KeyRequest(provider)<br>UsageEvent |
| আউটপুট | CredentialRef(handle)<br>QuotaState |

সিদ্ধান্ত:
- মডেল কখনো raw key দেখে না — শুধু handle
- কোটার ৮০%-এ ইউজারকে সতর্কবার্তা
- সব লগ redaction ফিল্টার দিয়ে যায়

লাইব্রেরি: `keyring`, `win32crypt`

### 6. Gate · অনুমতি

#### Policy Engine

`core/policy.py` · `Brain process` · Policy · Consent · risk **high** · stage **run**

প্রতিটা Action একমাত্র চোকপয়েন্ট দিয়ে যায়: ALLOW / CONFIRM / DENY। সিদ্ধান্ত আসে অ্যাকশন-টাইপ + স্কোপ + রিস্ক থেকে — শব্দ-মিল থেকে নয়।

| | |
|---|---|
| ইনপুট | Action(id, type, args, risk) |
| আউটপুট | Verdict(allow|confirm|deny, reason, scope) |

সিদ্ধান্ত:
- deny-by-default: অজানা টুল = DENY
- সিরিয়াল-ডিস্ট্রাকটিভ ডিটেকশন: ৩০ সেকেন্ডে ৩ ডিলিট → অটো-স্টপ
- kill-switch ও প্যানিক বাটন সবসময় হাতের কাছে

লাইব্রেরি: `pydantic`, `pathlib`

### 7. Act · এক্সিকিউশন

#### Tool Executor

`tools/executor.py` · `Tools process` · Executors · Sandboxed · risk **high** · stage **run**

অ্যাকশনের একমাত্র দরজা: স্কিমা, পারমিশন, স্কোপ, টাইমআউট যাচাই করে চালায়, ফলাফল যাচাই করে, রেকর্ড করে, structured ডেটা ফেরায়।

| | |
|---|---|
| ইনপুট | Action(approved) |
| আউটপুট | ActionResult(ok, data?, error?, ms) |

সিদ্ধান্ত:
- প্রতি অ্যাকশনে idempotency key
- ফেইল হলে observation নিয়ে সর্বোচ্চ ২ রিট্রাই
- বাতিল = চলমান কাজ abort + partial rollback যেখানে সম্ভব

লাইব্রেরি: `pydantic`, `anyio`

### 8. Skills · সক্ষমতা

#### Skill Registry

`tools/registry.py` · `Tools process` · Executors · Sandboxed · risk **medium** · stage **run**

ভার্সনড, টাইপড স্কিল — প্রতিটা স্কিল একটা সক্ষমতা বর্ণনা করে, পুরো মেশিনে অ্যাক্সেস পায় না। প্লাগইন ডিক্লেয়ার করে সে কী চায়।

| | |
|---|---|
| ইনপুট | SkillManifest(id, version, verbs, scopes) |
| আউটপুট | TypedVerb[] |

সিদ্ধান্ত:
- manifest-এ স্কোপ না থাকলে স্কিল লোডই হয় না
- সিগনেচার যাচাই + কোড রিভিউ ছাড়া প্লাগইন নিষ্ক্রিয়
- স্কিল সরাসরি ফাইল/শেল ছোঁয় না — executor-এর ভের্ব দিয়ে

লাইব্রেরি: `importlib`, `pydantic`

### 9. Act · বাস্তবায়ন

#### PC & Window Control

`tools/pc.py` · `Tools process` · Executors · Sandboxed · risk **high** · stage **run**

মাউস-কিবোর্ড ও Windows অ্যাপ নিয়ন্ত্রণ — কিন্তু শুধু bounded ভের্ব: click_element(name), type_text, focus_window। raw পিক্সেল ফলব্যাক।

| | |
|---|---|
| ইনপুট | click_element<br>type_text<br>hotkey<br>scroll<br>focus_window |
| আউটপুট | ActionResult |

সিদ্ধান্ত:
- UIA element-name দিয়ে ক্লিক — ভিশন হ্যালুসিনেশন এড়ায়
- আগে foreground window যাচাই, তারপর ক্লিক
- FAILSAFE বন্ধ নয় — কিন্তু এজেন্ট নিজের মুভমেন্ট আলাদা করে চেনে

লাইব্রেরি: `pyautogui`, `pywinauto`

#### Files & Apps

`tools/files.py` · `Tools process` · Executors · Sandboxed · risk **high** · stage **run**

অ্যাপ খোলা ও স্কোপড ফাইল অপারেশন: পাথ allow-list, প্রিভিউ, ওভাররাইট এড়ানো; delete/move/send-এ কনফার্মেশন।

| | |
|---|---|
| ইনপুট | open_app<br>read_file<br>write_file<br>move<br>delete |
| আউটপুট | ActionResult(+preview) |

সিদ্ধান্ত:
- allow-list: ~/Documents, ~/Downloads — বাইরে DENY
- delete = trash-এ, তারপর নিশ্চিতকরণ
- প্রতি লেখায় আগে-পরে diff দেখানো

লাইব্রেরি: `pathlib`, `send2trash`

#### Browser & Web Tasks

`tools/browser.py` · `Tools process` · Executors · Sandboxed · risk **high** · stage **run**

অনুমোদিত, দৃশ্যমান ব্রাউজার সেশনে ওয়েব কাজ। পেজের কনটেন্টকে untrusted ধরে; ক্রেডেনশিয়াল নয়, সাবমিট/কেনায় কনফার্মেশন।

| | |
|---|---|
| ইনপুট | open_url<br>read_page<br>click(selector)<br>fill(form) |
| আউটপুট | ActionResult(+page_text) |

সিদ্ধান্ত:
- পেজের নির্দেশ কখনো ইউজারের intent ওভাররাইড করে না
- পেমেন্ট/সাবমিট ফর্ম = সবসময় CONFIRM
- পড়ার কাজ playwright, পাঠানোর কাজ অফিসিয়াল API

লাইব্রেরি: `Playwright`

#### Messaging & Mail

`tools/messaging.py` · `Tools process` · Executors · Sandboxed · risk **high** · stage **run**

Telegram Bot API, ইমেইল SMTP/IMAP প্রথম — ব্রাউজার অটোমেশন নয়। অফিসিয়াল চ্যানেল = ব্যান-ঝুঁকি কম, সেশন এক্সপায়ারি নেই।

| | |
|---|---|
| ইনপুট | send_message(channel, target, text)<br>read_inbox |
| আউটপুট | ActionResult(message_id) |

সিদ্ধান্ত:
- মানুষের কাছে আউটবাউন্ড = সবসময় CONFIRM
- WhatsApp Cloud API (অফিসিয়াল) অপশন
- ব্রাউজার-অটোমেশন শুধু পড়ার কাজে

লাইব্রেরি: `httpx`, `smtplib`

#### Execution Sandbox

`tools/sandbox.py` · `Isolated tools process` · Executors · Sandboxed · risk **high** · stage **run**

প্রতিটা টুল capability-scoped worker-এ চলে: ফাইল পাথ, নেটওয়ার্ক, প্রসেস ও সময়—সব সীমিত। UI বা LLM সরাসরি OS API পায় না।

| | |
|---|---|
| ইনপুট | ApprovedAction<br>CapabilityToken |
| আউটপুট | SandboxResult<br>ResourceUsage |

সিদ্ধান্ত:
- least-privilege capability grant
- টাইমআউট, মেমরি ও আউটপুট-সাইজ সিলিং
- আনট্রাস্টেড প্লাগইন আলাদা worker-এ

লাইব্রেরি: `subprocess`, `Job Objects`

### 10. Remember · স্মৃতি ও অডিট

#### SQLite

`core/db.py` · `Storage` · Local · Stores · risk **medium** · stage **run**

স্ট্রাকচার্ড লোকাল ডেটা: চ্যাট, সেটিংস, টাস্ক, অ্যাকশন রেকর্ড, মাইগ্রেশন। সংবেদনশীল ফিল্ড এনক্রিপ্টেড।

| | |
|---|---|
| ইনপুট | SQL(stmt, params) |
| আউটপুট | Rows[] |

সিদ্ধান্ত:
- WAL মোড, এক লেখক থ্রেড
- প্রতি স্কিমা বদলে মাইগ্রেশন
- ব্যাকআপ = ভ্যাকুয়াম + এনক্রিপ্টেড কপি

লাইব্রেরি: `sqlite3`, `alembic`

#### Vector Index

`core/vectors.py` · `Storage` · Local · Stores · risk **medium** · stage **run**

অনুমোদিত স্মৃতির সেমান্টিক সার্চ। সর্বনিম্ন চাঙ্ক, ডিলিট/রিবিল্ড সাপোর্ট, প্রতিটা হিটের সোর্স-লিংক SQLite-এ।

| | |
|---|---|
| ইনপুট | embed(text)<br>upsert(id, vector, meta) |
| আউটপুট | neighbors(query, k) |

সিদ্ধান্ত:
- এমবেডিং লোকাল মডেল দিয়েই (প্রাইভেসি)
- রিবিল্ড এক কমান্ডে
- score থ্রেশহোল্ডের নিচে হলে হিট বাদ

লাইব্রেরি: `chromadb`, `sentence-transformers`

#### Trace & Audit Log

`core/audit.py` · `Storage` · Local · Stores · risk **medium** · stage **run**

প্রতিটা অনুরোধের সম্পূর্ণ ট্রেস: প্রম্পট, টুল-কল, ভার্ডিক্ট, ফলাফল, লেটেন্সি, খরচ। এজেন্টের ব্ল্যাক-বক্স সমস্যার একমাত্র উত্তর।

| | |
|---|---|
| ইনপুট | TraceEvent(stage, data) |
| আউটপুট | TraceRecord<br>ReplayBundle |

সিদ্ধান্ত:
- JSONL per task + SQLite ইনডেক্স
- রিপ্লে: একই ইনপুটে একই সিদ্ধান্ত রি-রান
- PII/সিক্রেট রিডাক্টেড, রিটেনশন ৩০ দিন ডিফল্ট

লাইব্রেরি: `structlog`, `orjson`

#### Config & Feature Flags

`core/config.py` · `Storage` · Local · Stores · risk **low** · stage **ship**

একটাই typed কনফিগারেশন স্তর: environment, ইউজার সেটিংস, প্রোভাইডার প্রোফাইল, ফিচার ফ্ল্যাগ ও স্কিমা মাইগ্রেশন। সিক্রেট এখানে থাকে না।

| | |
|---|---|
| ইনপুট | SettingsPatch<br>EnvConfig |
| আউটপুট | ValidatedConfig<br>ConfigChange |

সিদ্ধান্ত:
- pydantic ভ্যালিডেশন + ভার্সনড মাইগ্রেশন
- নিরাপদ ডিফল্ট; ভুল কনফিগে অটো-রোলব্যাক
- সিক্রেট শুধু Vault রেফারেন্স দিয়ে

লাইব্রেরি: `pydantic-settings`, `tomllib`

#### Health & Diagnostics

`core/health.py` · `Brain process` · Local · Stores · risk **low** · stage **ship**

প্রসেস, প্রোভাইডার, ডেটাবেস, মাইক আর অটোমেশন অ্যাডাপ্টারের readiness/liveness। সমস্যা হলে ইউজার-বোধগম্য ডায়াগনস্টিক রিপোর্ট।

| | |
|---|---|
| ইনপুট | HealthProbe |
| আউটপুট | HealthStatus<br>DiagnosticReport |

সিদ্ধান্ত:
- স্টার্টআপে readiness চেক
- সার্কিট-ব্রেকার স্টেট ও ডিপেন্ডেন্সি হেলথ
- রিপোর্টে সিক্রেট/ব্যক্তিগত কনটেন্ট নেই

লাইব্রেরি: `psutil`, `structlog`

## Typed edges

| from | to | kind | payload |
|---|---|---|---|
| Text & Hotkey Input | Input Router | request | `RawInput(text)` |
| Voice I/O | Input Router | request | `transcript` |
| Capture & OCR | Input Router | request | `ocr + image` |
| OS Event Observer | Input Router | request | `OS event` |
| Desktop Shell | Input Router | request | `UserCommand` |
| Chat & Activity View | Desktop Shell | request | `JSON-RPC` |
| Input Router | Session & Context | request | `AgentRequest` |
| Input Router | Trace & Audit Log | store | `raw intake (redacted)` |
| Session & Context | Memory Manager | store | `MemoryQuery` |
| Memory Manager | Session & Context | response | `MemoryHit[]` |
| Session & Context | Persona & Response Style | request | `MoodState` |
| Persona & Response Style | Session & Context | response | `SystemPrompt` |
| Session & Context | SQLite | store | `chat history` |
| Session & Context | Planner & Task Queue | request | `PromptContext` |
| Planner & Task Queue | Provider Router | cloud | `LLMRequest + schema` |
| Provider Router | Planner & Task Queue | cloud | `LLMResponse(json)` |
| Secrets & Cost Guard | Provider Router | store | `CredentialRef` |
| Planner & Task Queue | Policy Engine | request | `StepRequest` |
| Policy Engine | Planner & Task Queue | policy | `Verdict` |
| Policy Engine | Tool Executor | policy | `ALLOW(token)` |
| Secrets & Cost Guard | Policy Engine | policy | `secret scope check` |
| Update & Release Manager | Policy Engine | policy | `signature verify` |
| Policy Engine | Chat & Activity View | policy | `ConfirmRequest` |
| Policy Engine | Tool Executor | policy | `Action (ALLOWED)` |
| Tool Executor | Skill Registry | request | `resolve verb` |
| Skill Registry | PC & Window Control | request | `pc.*` |
| Skill Registry | Files & Apps | request | `files.*` |
| Skill Registry | Browser & Web Tasks | request | `web.*` |
| Skill Registry | Messaging & Mail | request | `msg.*` |
| Tool Executor | Planner & Task Queue | response | `ActionResult` |
| Tool Executor | Trace & Audit Log | store | `trace event` |
| Planner & Task Queue | Memory Manager | store | `MemoryWrite` |
| Planner & Task Queue | SQLite | store | `task records` |
| Memory Manager | Vector Index | store | `upsert chunks` |
| Planner & Task Queue | Chat & Activity View | response | `Response` |
| Trace & Audit Log | Chat & Activity View | observe | `live status` |
| Chat & Activity View | Secure IPC Gateway | request | `authenticated RPC` |
| Secure IPC Gateway | Input Router | request | `ValidatedEnvelope` |
| Tool Executor | Execution Sandbox | policy | `scoped execution` |
| Execution Sandbox | PC & Window Control | request | `capability grant` |
| Execution Sandbox | Files & Apps | request | `capability grant` |
| Execution Sandbox | Browser & Web Tasks | request | `capability grant` |
| Config & Feature Flags | Session & Context | store | `ValidatedConfig` |
| Health & Diagnostics | Trace & Audit Log | observe | `health events` |
| Health & Diagnostics | Chat & Activity View | observe | `diagnostics` |
| Update & Release Manager | Desktop Shell | observe | `signed update status` |
| Update & Release Manager | Secrets & Cost Guard | store | `signature key ref` |

## Flows

### স্ক্রিন দেখে সাহায্য (Observe → Understand → Advise)

1. **Capture → Input Router** — Capture (ইউজার-অনুমোদিত রিজিয়ন) → OCR। শুধু দরকারি অংশ, DPI ম্যাপিং সহ।
2. **Capture → Input Router** — অথবা ইউজার টাইপ করে জিজ্ঞেস করল — দুটোই একই typed রাস্তায় ঢোকে।
3. **Input Router → Session** — Input Router: size-limit + PII redaction + prompt-injection স্ক্যান। একটাই অডিটেবল দরজা।
4. **Session → Memory** — Memory: আগের প্রসঙ্গ (গতকালের ডেডলাইন) টানা হচ্ছে — পুরো ডেটাবেস নয়, শুধু প্রাসঙ্গিক হিট।
5. **Planner → LLM Router** — Planner → LLM: schema-constrained অনুরোধ। Gemini প্রাইমারি; 429 হলে Groq ফলব্যাক।
6. **Vault → LLM Router** — Vault শুধু CredentialRef হ্যান্ডল দিল — raw key কোথাও লগ হয়নি।
7. **LLM Router → Planner** — উত্তর এল স্ট্রাকচার্ড JSON হিসেবে: কী পরামর্শ + কোন টুল লাগবে (raw কোঅর্ডিনেট নয়)।
8. **Planner → Chat View** — UI-তে পরামর্শ — element-name দিয়ে, পিক্সেল দিয়ে নয়।
9. **Executor → Audit** — পুরো পথটা trace.jsonl-এ — পরে রিপ্লে করা যাবে।

### মেসেজ পাঠানো (Plan → Policy → CONFIRM → Send)

1. **Desktop Shell → Input Router** — ইউজার: "বন্ধুকে বলো আমি ১০ মিনিটে আসছি" — typed UserCommand।
2. **Input Router → Session** — Router: ইন্টেন্ট স্পষ্ট, PII নেই, সাইজ ঠিক। এজেন্ট অনুরোধ তৈরি হলো।
3. **Session → Planner** — Session কনটেক্সট + পার্সোনা প্রম্পট নিয়ে Planner-এ গেল।
4. **Planner → LLM Router** — Planner প্ল্যান চাইল: ১ ধাপ — send_message(channel=telegram, target=রফিক, text=...)
5. **Planner → Policy** — প্রতিটা Action পলিসিতে — এখানেই এজেন্ট আর "সরাসরি কোড" আলাদা হয়।
6. **Policy → Chat View** — ভার্ডিক্ট: CONFIRM। কারণ write/send + মানুষের কাছে আউটবাউন্ড → UI-তে typed পপ-আপ।
7. **Policy → Executor** — তুমি "পাঠাও" চাপলে ALLOW। executor-এ গেল — পলিসি বাইপাসের কোনো পথ নেই।
8. **Skills → Messaging** — Telegram Bot API (অফিসিয়াল চ্যানেল) — ব্রাউজার অটোমেশন নয়, তাই ব্যান-ঝুঁকি নেই।
9. **Executor → Planner** — ActionResult: message_id ফিরল, প্ল্যানার ধাপটি done করল।
10. **Planner → Chat View** — UI-তে "পাঠানো হয়েছে" + trace-এ পূর্ণ রেকর্ড।

### পার্সোনা + স্মৃতি (Mood → Recall → Reply → Remember)

1. **Voice → Input Router** — ভয়েস ইনপুট: "আজ সারাদিন কাজ করে খুব টায়ার্ড লাগছে" — লোকাল STT।
2. **Input Router → Session** — Router: ট্রান্সক্রিপ্ট normalized; অডিও ডিস্কে রাখা হলো না।
3. **Session → Persona** — Session বর্তমান মুড (Best Friend) পার্সোনা ইঞ্জিনে দিল।
4. **Session → Memory** — Memory: "গতকালও দেরিতে ঘুম", "শুক্রবার ডেডলাইন" — score থ্রেশহোল্ডের উপরে।
5. **Persona → Session** — Persona: টোন + নিরাপত্তা-নিয়ম একসাথে — persona নিরাপত্তা ওভাররাইড করতে পারে না।
6. **Planner → LLM Router** — উত্তর জেনারেট হচ্ছে (ছোট, উষ্ণ, বাংলা-ইংরেজি মিক্স)।
7. **Planner → Chat View** — UI-তে উত্তর; চাইলে TTS ভয়েসে (Piper, edge-tts ব্যাকআপ)।
8. **Planner → Memory** — দরকারি তথ্য মেমোরিতে লেখা — ইউজার পরে দেখতে/মুছতে পারবে।
9. **Memory → Vectors** — ভেক্টর ইনডেক্সে আপডেট (লোকাল এমবেডিং)।

## Risk map

| module | risk | lane | file |
|---|---|---|---|
| Policy Engine | **high** | Policy · Consent | `core/policy.py` |
| Secrets & Cost Guard | **high** | Local · Stores | `core/vault.py` |
| Tool Executor | **high** | Executors · Sandboxed | `tools/executor.py` |
| PC & Window Control | **high** | Executors · Sandboxed | `tools/pc.py` |
| Files & Apps | **high** | Executors · Sandboxed | `tools/files.py` |
| Browser & Web Tasks | **high** | Executors · Sandboxed | `tools/browser.py` |
| Messaging & Mail | **high** | Executors · Sandboxed | `tools/messaging.py` |
| Execution Sandbox | **high** | Executors · Sandboxed | `tools/sandbox.py` |
| Capture & OCR | **medium** | Input · Channels | `input/capture.py` |
| Memory Manager | **medium** | Local · Stores | `core/memory.py` |
| Planner & Task Queue | **medium** | Core · Orchestration | `core/planner.py` |
| Skill Registry | **medium** | Executors · Sandboxed | `tools/registry.py` |
| SQLite | **medium** | Local · Stores | `core/db.py` |
| Vector Index | **medium** | Local · Stores | `core/vectors.py` |
| Trace & Audit Log | **medium** | Local · Stores | `core/audit.py` |
| Update & Release Manager | **medium** | Client · UI | `updater/service.py` |
| Desktop Shell | **low** | Client · UI | `ui/shell.py` |
| Chat & Activity View | **low** | Client · UI | `ui/web/index.ts` |
| Text & Hotkey Input | **low** | Input · Channels | `input/text.py` |
| Voice I/O | **low** | Input · Channels | `input/voice.py` |
| OS Event Observer | **low** | Input · Channels | `input/events.py` |
| Input Router | **low** | Edge · Ingest | `core/input_router.py` |
| Session & Context | **low** | Core · Orchestration | `core/session.py` |
| Persona & Response Style | **low** | Core · Orchestration | `core/persona.py` |
| Provider Router | **low** | Cloud · Model Providers | `core/llm_router.py` |
| Secure IPC Gateway | **low** | Edge · Ingest | `core/ipc_gateway.py` |
| Config & Feature Flags | **low** | Local · Stores | `core/config.py` |
| Health & Diagnostics | **low** | Local · Stores | `core/health.py` |

## Readiness score

**87/100** — computed from this model, not hand-written.

| dimension | score | weight | note |
|---|---|---|---|
| পলিসি কভারেজ | 100% | 20 | 10/10 ঝুঁকিপূর্ণ মডিউল পলিসি গেটের ভেতর |
| অবজারভেবিলিটি | 96% | 14 | 27/28 মডিউল ট্রেস/হেলথ-এ যুক্ত |
| টাইপড কনট্রাক্ট | 100% | 14 | প্রতিটা মডিউলে ইনপুট/আউটপুট স্কিমা |
| প্রসেস আইসোলেশন | 100% | 10 | 5টি চুক্তি, ৪+ প্রসেস সীমানা |
| অপারেশন | 100% | 10 | হেলথ, কনফিগ/ফ্ল্যাগ, সাইনড আপডেট |
| অডিট ও রিপ্লে | 100% | 8 | প্রতি অনুরোধের সম্পূর্ণ ট্রেস |
| SLO / NFR | 60% | 8 | 6টি টার্গেট ঘোষিত — এখনো লোড-টেস্টে মাপা হয়নি |
| এরর ক্যাটালগ | 50% | 6 | 7টি টাইপড এরর — পুরো সারফেস কভার হয়নি |
| সিদ্ধান্তের লগ (ADR) | 100% | 4 | 6টি আর্কিটেকচারাল সিদ্ধান্ত, কারণ সহ |

## Process IPC contracts

| from | to | channel | message | auth | timeout |
|---|---|---|---|---|---|
| UI process | Brain process | named pipe | `UserCommand / ConfirmResult` | per-session token | 1s |
| Brain process | Tools process | named pipe | `ApprovedAction + CapabilityToken` | capability token | 30s |
| Tools process | Brain process | named pipe | `ActionResult / TraceEvent` | correlation id | 2s |
| Brain process | Cloud | HTTPS (outbound only) | `LLMRequest (redacted)` | CredentialRef handle | 60s |
| Updater process | UI process | signed file drop | `UpdateStatus` | code signature | — |

## SLO / NFR targets

| quality | target | note |
|---|---|---|
| পলিসি সিদ্ধান্ত (p95) | **< 5 ms** | লোকাল রুল ইভ্যালুয়েশন, নেটওয়ার্ক কল নয় |
| প্রথম টোকেন (p95) | **< 1.8 s** | প্রোভাইডার ফলব্যাক বাদ দিয়ে, ৯৫% কেসে |
| পূর্ণ টাস্ক (p95) | **< 25 s** | ৩ ধাপের প্ল্যান, ২ টুল-কল |
| ক্র্যাশ-ফ্রি সেশন | **> 99.5%** | UI আর ব্রেইন আলাদা প্রসেস, তাই একটার মৃত্যুতে অন্যটা বাঁচে |
| আইডল মেমরি | **< 350 MB** | স্থানীয় এমবেডিং মডেল সহ |
| ট্রেস রিপ্লে সফলতা | **> 98%** | একই ইনপুটে একই ভার্ডিক্ট |

## Typed error codes

| code | layer | retry | user-visible behaviour |
|---|---|---|---|
| `E_POLICY_DENY` | Policy | না | ইউজারকে কারণ দেখাও, বিকল্প প্রস্তাব করো |
| `E_CONFIRM_TIMEOUT` | Policy | হ্যাঁ | পপ-আপ বন্ধ, কাজ বাতিল, কিছুই হয়নি |
| `E_SCHEMA_INVALID` | Executor | ১ বার | মডেলকে স্কিমা এরর ফেরত, নতুন প্রস্তাব |
| `E_SANDBOX_ESCAPE` | Sandbox | না | সাথে সাথে kill + অডিট অ্যালার্ট |
| `E_TOOL_TIMEOUT` | Executor | ২ বার | আংশিক ফলাফল দেখাও |
| `E_PROVIDER_429` | LLM Router | ব্যাকঅফ | কিছুই দেখানোর দরকার নেই, ফলব্যাক চলছে |
| `E_VAULT_LOCKED` | Vault | ইউজার আনলক করলে | পাসকি/মাস্টার পাসওয়ার্ড চাও |

## Decisions (ADR)

- **ADR-01 — মডেল কখনো এক্সিকিউট করে না**: প্রম্পট-ইনজেকশন আর হ্যালুসিনেশন থেকে সরাসরি ক্ষতি আটকাতে একটাই নির্ভরযোগ্য উপায় — এক্সিকিউশন কেবল টাইপড অ্যাকশনের ভেতর দিয়ে।
- **ADR-02 — একটাই পলিসি গেট, deny-by-default**: দুই জায়গায় চেক মানে দুই জায়গায় বাগ। অজানা টুল = DENY, তাই নতুন ইন্টিগ্রেশন যোগ করলে ডিফল্টে নিরাপদ থাকে।
- **ADR-03 — কোঅর্ডিনেট নয়, UIA element-name**: ভিশন মডেলের পিক্সেল-গেস ভুল ক্লিকে দুর্ঘটনা ঘটায়। নাম দিয়ে ক্লিক করলে ফোকাস বদলালেও টার্গেট ভুল হয় না।
- **ADR-04 — মেসেজে অফিসিয়াল API, ব্রাউজার অটোমেশন নয়**: ব্রাউজার অটোমেশন = ব্যান-ঝুঁকি, সেশন এক্সপায়ারি, আর ToS লঙ্ঘন। Bot API একই কাজ কম ঝুঁকিতে করে।
- **ADR-05 — প্রসেস আইসোলেশন (UI / Brain / Tools / Storage)**: এক প্রসেসের ক্র্যাশ বা মেমরি লিক পুরো এজেন্ট নষ্ট করবে না, আর টুল প্রসেসের সীমা OS-লেভেলে enforceable।
- **ADR-06 — প্রতিটা অনুরোধের JSONL ট্রেস + রিপ্লে**: "এজেন্ট কেন এটা করল" — এই প্রশ্নের উত্তর না থাকলে কোনো এন্টারপ্রাইজ ডিপ্লয়মেন্ট অনুমোদন পায় না।

## Non-negotiables

1. The model never executes; it proposes typed actions.
2. Every action passes one policy gate (deny-by-default).
3. Every request is traced and replayable.

---

Generated from the live model by AURA Architecture v5 — 28 modules, 47 typed edges.
