# AURA Browser Bridge (Chrome এক্সটেনশন)

মায়া-স্টাইল ব্রাউজার ব্রিজ — AURA ডেস্কটপ এজেন্টকে ক্রোমের ভেতরে কাজ করতে দেয়।

## ইনস্টল (Load unpacked)

1. `chrome://extensions` খোলো
2. উপরে **Developer mode** চালু করো
3. **Load unpacked** → এই `apps/chrome-extension` ফোল্ডার বেছে নাও
4. AURA desktop app-এ **প্লাগইন গ্যারেজ → ক্রোম ব্রিজ** ট্যাবে ব্রিজ URL মিলিয়ে নাও
   (ডিফল্ট: `ws://127.0.0.1:7072/aura-ext`)

## নিরাপত্তা নিয়ম

- এক্সটেনশন **শুধু 127.0.0.1**-এর লোকাল ব্রিজে কথা বলে — কোনো রিমোট সার্ভারে কিছু যায় না
- অনুমোদিত কাজের তালিকা (allow-list): `list_tabs`, `read_page_text`, `open_local_link`, `close_tab`, `ping`
- প্রতিটি কাজের আগে desktop-এর **policy gate**-এর approval লাগে — approval ছাড়া কিছুই চলে না
- পাতার লেখা **untrusted data** — সেটি কখনো নিজে থেকে কোনো কাজের নির্দেশ হতে পারে না
- `run_shell` বা যেকোনো খোলা কমান্ড এখানে নেই, থাকবেও না

## ফাইল

| ফাইল | কাজ |
| --- | --- |
| `manifest.json` | MV3 ম্যানিফেস্ট (tabs, activeTab, scripting) |
| `background.js` | WebSocket ব্রিজ + allow-list অ্যাকশন |
| `content.js` | শুধু `data-aura-bridge` মার্কার — কিছু পড়ে না |
