# AURA Local Grounding Model — PC-তে বসানোর গাইড (Tier 4)

এই গাইডটা পড়ে আপনি নিজের Windows PC-তে একটা ছোট AI মডেল চালু করতে
পারবেন, যেটা স্ক্রিনশট দেখে "কোন বাটনটা কোথায়" বলে দেবে — ইন্টারনেট/cloud
ছাড়াই। AURA তখন cloud-কে ছবি পাঠানোর আগেই আপনার PC-র এই মডেলকে জিজ্ঞাসা
করবে (v13.22 Tier 4)। মডেল না পেলে বা fail করলে AURA আগের মতো cloud-এ
যাবে — কিছুই ভাঙবে না।

> সত্যি কথাটা আগে বলে রাখি: এই server script-টা AURA installer-এর ভেতরে
> নেই (installer-এ শুধু AURA runtime থাকে)। script-টা GitHub repo থেকে
> নামিয়ে নিতে হবে। আর এখানে (sandbox) GPU না থাকায় আসল মডেল দিয়ে
> চালিয়ে দেখা হয়নি — protocol (AURA ↔ server কথা বলার নিয়ম) test করা,
> মডেলের ওজন (weights) প্রথম run-এ আপনার PC-তেই download হবে।

---

## যা যা লাগবে

| জিনিস | ব্যাখ্যা |
|---|---|
| Windows PC | যেটায় AURA চলবে |
| Python 3.11 | python.org থেকে; install-এর সময় **"Add python.exe to PATH"** টিক দেবেন |
| Internet (একবার) | প্রথম run-এ মডেল download হবে (Qwen ~6 GB / Florence ~1.5 GB) |
| GPU (ঐচ্ছিক) | NVIDIA GPU থাকলে Qwen মডেল দ্রুত চলবে (~7 GB VRAM)। না থাকলে Florence মডেল CPU-তেই চলবে, একটু আস্তে ও কম নিখুঁত |

## ধাপ ১ — Python আছে কিনা দেখুন

নতুন terminal (PowerShell) খুলে লিখুন:

```
python --version
```

`Python 3.11.x` দেখালে ঠিক আছে। না দেখালে python.org থেকে 3.11 নামিয়ে
install করুন (PATH-এ যোগ করার টিকসহ)।

## ধাপ ২ — script-টা নামান

1. GitHub repo খুলুন: `hridoyroy3767/aura-v7-agent` → branch
   `arena/f308eca2-aura-v7-agent`
2. `scripts/grounding_server.py` ফাইলটা খুলে **Download raw file** চাপুন
3. একটা folder বানান, যেমন `C:\grounding`, তার ভেতরে ফাইলটা রাখুন

## ধাপ ৩ — দরকারি package install করুন

একই folder-এ terminal খুলে (PowerShell):

```
python -m venv venv
venv\Scripts\activate
```

এখন আপনার PC-তে GPU (NVIDIA) থাকলে:

```
pip install torch --index-url https://download.pytorch.org/whl/cu124
pip install transformers pillow qwen-vl-utils einops timm
```

GPU না থাকলে (CPU):

```
pip install torch transformers pillow einops timm
```

> torch-এর CUDA wheel টা বড় (~2.5 GB) — একবারই লাগবে, সময় নেবে।

## ধাপ ৪ — server চালু করুন

একই terminal-এ (venv active থাকতে হবে):

GPU থাকলে (recommended, নিখুঁত):

```
python grounding_server.py
```

GPU না থাকলে / দুর্বল PC হলে:

```
python grounding_server.py --backend florence
```

প্রথমবার মডেলের ওজন download হবে — কয়েক মিনিট লাগতে পারে। শেষে দেখবেন:

```
[grounding] listening on http://127.0.0.1:8765/ground
```

**এই terminal-টা বন্ধ করবেন না** — minimized করে রাখুন। যতক্ষণ server
চলবে, AURA ততক্ষণ local মডেল ব্যবহার করবে। বন্ধ করলেই AURA আবার cloud-এ
ফিরে যাবে (কোনো error হবে না)।

## ধাপ ৫ — AURA-কে বলুন কোথায় আছে

Windows-এ environment variable বসাতে হবে — **একবারই**:

1. `Win + R` চাপুন → `sysdm.cpl` লিখে Enter
2. **Advanced** tab → **Environment Variables...**
3. উপরের অংশে (**User variables**) → **New...**
4. Variable name: `AURA_GROUNDING_URL`
   Variable value: `http://127.0.0.1:8765/ground`
5. OK → OK করে বন্ধ করুন
6. **AURA বন্ধ করে আবার চালু করুন** (env variable app restart-এর পরই
   কার্যকর হয়)

> PowerShell পছন্দ হলে (নতুন PowerShell session-এ একবার):
> `[Environment]::SetEnvironmentVariable("AURA_GROUNDING_URL","http://127.0.0.1:8765/ground","User")`

## ধাপ ৬ — কাজ হচ্ছে কিনা পরীক্ষা করুন

1. AURA-কে বলুন, যেমন: *"screen-এ Settings-এর gear icon-টা কোথায় খুঁজে
   দাও"* — অথবা কোনো button-এ click করতে বলুন।
2. AURA app-এর **Logs** পেজে / `C:\Users\<আপনার নাম>\.aura\runtime.log`
   ফাইলে দেখুন — ওই কাজের `method` যদি **`local-grounding`** দেখায়,
   বুঝবেন আপনার PC-র মডেলই উত্তর দিয়েছে। ✅
3. Server-এর terminal-এও দেখতে পাবেন: `[grounding] '...' -> {'x': ..., 'y': ...}`

`method: vision` দেখালে মানে local মডেল উত্তর দেয়নি — নিচের
troubleshooting দেখুন।

---

## Troubleshooting

| সমস্যা | কারণ ও সমাধান |
|---|---|
| AURA-র log-এ `local:ToolFailed` / "grounding endpoint unreachable" | Server চলছে না, অথবা env variable-এর port মিলছে না। Server terminal চালু আছে কিনা দেখুন; দুটো জায়গাতেই port `8765` মিলছে কিনা মেলান। |
| সব কাজই ধীর (প্রতি খোঁজায় ~20 সেকেন্ড) | CPU-তে Qwen মডেল খুব ধীর — 20 সেকেন্ডের বেশি লাগলে AURA নিজে থেকেই cloud-এ চলে যায়। GPU ব্যবহার করুন, অথবা `--backend florence` চালান। |
| "CUDA out of memory" / VRAM error | GPU-র মেমরি কম। `--backend florence` চালান (অনেক হালকা)। |
| মডেল ভুল জায়গা দেখায় | মডেলটা ওই ছবিতে ভুল বুঝেছে। Florence ব্যবহার করলে Qwen চেষ্টা করুন; আরেকটু স্পষ্ট করে বলুন কোন বাটন (যেমন "সবুজ Save বাটন")। |
| Server চালু করলে package error | venv active আছে কিনা দেখুন (terminal-এর শুরুতে `(venv)` দেখাবে)। না থাকলে `venv\Scripts\activate` চালান। |
| AURA restart-এর পরও local কাজ করে না | env variable বসানোর পর AURA **পুরোপুরি বন্ধ করে** আবার খুলেছেন কিনা দেখুন। System tray থেকে Quit করুন। |

## বন্ধ করা

- Server বন্ধ: server-এর terminal-এ `Ctrl+C`।
- স্থায়ীভাবে বন্ধ করতে চাইলে: Step ৫-এর মতো Environment Variables
  খুলে `AURA_GROUNDING_URL` delete করুন, AURA restart করুন।
- দুটোর কোনোটাই না করলেও সমস্যা নেই — server বন্ধ থাকলে AURA অটোমেটিক
  cloud ব্যবহার করবে।

## নিরাপত্তা নোট

Server শুধু `127.0.0.1` (নিজের PC)-তে listen করে — বাইরের কেউ connect
করতে পারবে না। ছবি PC-র বাইরে কোথাও যায় না; মডেলটাও আপনার PC-তেই চলে।
Port বদলাতে চাইলে: `python grounding_server.py --port 9000` চালিয়ে
env variable-এও port বদলে দিন।
