# Audio Authentication Plan — কার কণ্ঠ শুনবে AURA? (AUTH-01 / AUTH-02)

**Status: IMPLEMENTED in v13.26.42 (gated by enrollment).** মূল design-এর
বাইরে যা বাস্তবে দাঁড়াল: Python runtime-এ Kaldi-compatible fbank (numpy) +
3D-Speaker CAM++ ONNX (28 MB, প্রথম enrollment-এ GitHub release থেকে একবার
download, তারপর সম্পূর্ণ offline/on-device) · voiceprint = Fernet-sealed
centroid (memory-র একই machine key), raw audio কখনো store হয় না · gate =
buffer-then-verify (option ক), verdicts: owner ≥0.55 / grey 0.42–0.55 /
unknown <0.42 / unavailable=fail-closed · Settings-এ enrollment flow আছে।
**Envelope ছাড়া বাকি সৎ সীমা:** threshold গুলো প্রাথমিক operating point —
আসল separation HP enrollment test দিয়ে calibrate হবে (প্রতি score log-এ
যায়); anti-replay/liveness ও multi-speaker profile এখনো future। নিচের
মূল্যবান অংশটুকু ইতিহাস হিসেবে রাখা হলো যাতে সিদ্ধান্তের কারণ দেখা যায়।

## সমস্যা (confirmed, source-verified)

- `use-live-voice.ts` এর `connectMicrophone()` mic-এর প্রতিটি frame Gemini-তে
  পাঠায়। VAD (voice-activity detection) আছে — কে বলছে তা যাচাই নেই।
- VAD ≠ speaker ID: VAD শুধু বলে "কেউ কথা বলছে", "মালিক বলছে" নয়।
- ফলে ঘরের অন্য কেউ, TV-র শব্দ, বা রেকর্ডিং চালিয়ে দিলেও agent উত্তর দেবে
  এবং tool চালাতে পারে।

## লক্ষ্য

শুধু নিবন্ধিত মালিকের কণ্ঠ agent শুনবে ও উত্তর দেবে। অজানা কণ্ঠ প্রত্যাখ্যান,
সন্দেহজনক কণ্ঠ পুনরায় জিজ্ঞাসা, যাচাই-ব্যবস্থা ভেঙে গেলে **fail-closed**
(কারো কথাই যাবে না)।

## প্রস্তাবিত mechanism

### 1. Enrollment (Settings → Voice Authentication)

- ব্যবহারকারী নিজে consent দিয়ে ৫–১০টি বাক্য পড়বেন (প্রতিটি ~৩–৫ সেকেন্ড)।
- প্রতিটি utterance থেকে local speaker-embedding model (যেমন ECAPA-TDNN /
  SpeechBrain শ্রেণির ছোট মডেল) দিয়ে একটি float vector বের করা হয়।
- **Raw audio সংরক্ষণ হয় না** — শুধু embedding centroid (গড় ভেক্টর) থাকে,
  OS secret store (DPAPI/Keychain) দিয়ে encrypt করে।
- "Delete my voice profile" button — এক ক্লিকে স্থায়ী মুছে ফেলা। Consent
  ছাড়া কোনো profile তৈরি হয় না। Enrollment-এর আগ পর্যন্ত এই feature
  সম্পূর্ণ OFF।

### 2. Verification gate (per-utterance, audio পাঠানোর আগে)

বর্তমান pipeline frame-by-frame সঙ্গে সঙ্গে পাঠায় — gate-এর জন্য দুটি সৎ
বিকল্প:

- **(ক) Buffer-then-verify:** utterance buffer করে, শেষে embedding মিলিয়ে
  তারপর পাঠানো। নিরাপদ, কিন্তু এক utterance পরিমাণ latency যোগ হয়।
- **(খ) Early-check streaming:** প্রথম ~২ সেকেন্ড যাচাই করে মালিক নিশ্চিত
  হলে বাকি stream চালু রাখা; অজানা হলে সঙ্গে সঙ্গে mute। কম latency,
  কিন্তু প্রথম ২ সেকেন্ডের audio ইতিমধ্যে চলে গেছে (Gemini শুনেছে, agent
  উত্তর দেবে না)।

সিদ্ধান্ত: **(ক)** — নিরাপত্তা আগে, latency পরে।

সিদ্ধান্তের ফলাফল (cosine similarity vs centroid, threshold device-এ
calibrate):

| ফলাফল | আচরণ |
|---|---|
| মালিক (≈ threshold-এর উপরে) | Gemini-তে পাঠানো হয় |
| অজানা (নিচে) | বাতিল + UI caption: "অন্য কণ্ঠ শনাক্ত — উপেক্ষা করা হয়েছে" |
| Grey zone (সীমান্তে) | পুনরায় বলতে বলা হয় ("আবার বলুন তো?") |
| Verifier unavailable (model load/crash) | **Fail-closed** — কিছুই যায় না, UI-তে সত্যি কারণ দেখানো হয় |

### 3. ভবিষ্যৎ (এই পরিকল্পনার বাইরে, সৎভাবে লিখে রাখা)

- **Multi-speaker profiles:** পরিবারের বিশ্বস্ত সদস্য ইত্যাদি — পরে।
- **Liveness / anti-replay:** রেকর্ড করা মালিকের কণ্ঠ চালিয়ে দেওয়ার
  আক্রমণ এই design-এ আটকায় না। Challenge-phrase (random বাক্য বলতে বলা)
  পরের ধাপের hardening হিসেবে লিখে রাখা হলো — এখনই আছে বলে claim নয়।
- Embedding নিজেই biometric data: তাই encryption + delete + consent তিনটাই
  বাধ্যতামূলক, optional নয়।

## বাস্তবায়নের আগে দরকার

1. On-device embedding model নির্বাচন (আকার/RAM: HP EliteBook 8 GB — ছোট
   model বাধ্যতামূলক) + license যাচাই।
2. HP-তে mic দিয়ে threshold calibration (নিজের কণ্ঠ vs অন্য কণ্ঠ vs TV)।
3. Buffer-then-verify pipeline-এর latency মাপা।

## SYS-01 — তিনটি lifecycle আলাদা রাখা (diagnostics)

একই "connection died" দেখতে তিনটি আলাদা স্তর মরতে পারে; log/UI-তে এদের
আলাদা নামে চেনা জরুরি:

| স্তর | মালিক | মৃত্যুর লক্ষণ | পুনরুদ্ধার |
|---|---|---|---|
| Rust sidecar supervisor (`sidecar.rs`) | Tauri shell | sidecar process crash | 3 restart → Safe Mode → 30s retry |
| Python runtime (backend) | sidecar-এর child Python | `/v1/status` উত্তর নেই | sidecar restart |
| Gemini Live session (voice) | WebView JS (`use-live-voice.ts`) | socket close / goAway | v13.26.40 supervisor: STOP পর্যন্ত অবিরাম retry |

UI-তে "Voice connection lost" দেখে sidecar মরা ধরে নেওয়া যাবে না, এবং
উল্টোটাও নয় — প্রতিটি স্তর নিজের নামে log করে।
