# AURA-তে Gemini model নির্বাচন

এই নথি AURA v7-এর **text planning** provider-এর জন্য। এটি voice Live API model নির্বাচন করে না।

## বর্তমানে allowlist করা text model ID

| Google model ID | AURA ব্যবহারের নোট |
|---|---|
| `gemini-4-hydrogen` | Text planning; default নয় |
| `gemini-3.8-flash` | AURA-র বর্তমান default |
| `gemini-3.6-flash` | Text planning |
| `gemini-3.5-flash-lite` | হালকা text-planning বিকল্প |
| `gemini-3.1-flash-lite` | হালকা text-planning বিকল্প |
| `gemma-4-31b-it` | Gemini API catalog-এ থাকা Gemma option; AURA request compatibility এখনো live-এ যাচাই হয়নি |
| `gemma-4-26b-a4b-it` | Gemini API catalog-এ থাকা Gemma option; AURA request compatibility এখনো live-এ যাচাই হয়নি |

## নির্বাচন

Runtime চালুর পরিবেশে `AURA_GEMINI_MODEL` সেট করলে allowlist থেকে model নেওয়া হয়। উদাহরণ (শুধু model ID, কোনো secret নয়):

```text
AURA_GEMINI_MODEL=gemini-4-hydrogen
```

ভেরিয়েবল না থাকলে `gemini-3.8-flash` ব্যবহৃত হয়। অচেনা model ID-ও নিরাপদে default-এ ফিরে যায়। Native Windows build এই environment setting-টি runtime child-এ pass করে কি না—Windows CI verification বাকি।

## Free Tier ও গোপনীয়তা

Google-এর model/pricing পৃষ্ঠায় কিছু model-এর Free Tier দেখানো থাকলেও তা নির্দিষ্ট account-এর quota, অঞ্চলের প্রাপ্যতা, rate limit বা ভবিষ্যৎ policy নিশ্চিত করে না। Free Tier-এ জমা দেওয়া content Google-এর product উন্নত করতে ব্যবহৃত হতে পারে—সংবেদনশীল/ব্যক্তিগত তথ্য পাঠানোর আগে Google-এর বর্তমান terms পড়ুন। Grounding বা অন্য paid feature যুক্ত করলে আলাদা খরচ হতে পারে। AURA-র P2 live call এবং Gemma 4 compatibility এখনো চালানো হয়নি।

## যাচাই

- Offline tests allowlist-এর প্রতিটি model ID এবং নির্বাচিত ID request path-এ যায় কি না যাচাই করে।
- Mock tests কোনো Google network call করে না।
- Real API smoke-test আলাদা কাজ; অনুমোদিত key runtime-এ থাকলেও এই test স্বয়ংক্রিয়ভাবে চালু হয় না।

## Google-এর reference

- [Gemini API model catalog](https://ai.google.dev/gemini-api/docs/models)
- [Gemini 4 Hydrogen model details and pricing/data-use notice](https://ai.google.dev/gemini-api/docs/models/gemini-4-hydrogen)
- [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing)
