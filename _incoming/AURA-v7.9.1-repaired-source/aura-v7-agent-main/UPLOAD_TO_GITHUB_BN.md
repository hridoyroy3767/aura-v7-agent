# GitHub-এ AURA project তোলার গাইড (Windows)

আপনার `aura-v7-agent` private repo তৈরি হয়েছে, কিন্তু এখনো খালি। `arena-test` ব্যবহার করবেন না।

## ১) ZIP নামিয়ে Extract করুন

1. Arena chat-এর `AURA-GitHub-Upload.zip` ডাউনলোড করুন।
2. Windows **Downloads**-এ ZIP-এ right-click → **Extract All…** → **Extract**।
3. Extract হওয়া `AURA-GitHub-Upload` folder-টি রাখুন।

## ২) খালি GitHub repo GitHub Desktop-এ clone করুন

1. GitHub repo পেজে **Set up in GitHub Desktop** চাপুন। prompt এলে **Open GitHub Desktop** অনুমতি দিন।
2. GitHub Desktop-এ **Clone** dialog এলে স্থানীয় folder-এর পথ বেছে **Clone** চাপুন। (GitHub Desktop না থাকলে [এখান থেকে ইনস্টল](https://desktop.github.com/) করে একই account-এ sign in করুন।)
3. Clone শেষ হলে local `aura-v7-agent` folder খুলুন। এটি এখন খালি repo folder।

## ৩) ZIP-এর project files cloned folder-এ কপি করুন

1. `AURA-GitHub-Upload` extracted folder খুলুন। `Ctrl+A`, তারপর `Ctrl+C` চাপুন।
2. `.gitignore`-এর মতো hidden file-ও কপি করতে File Explorer-এ **View → Show → Hidden items** চালু রাখুন।
3. local `aura-v7-agent` folder-এ ফিরে `Ctrl+V` চাপুন। **ভেতরের সব ফাইল/ফোল্ডার** কপি করবেন; `AURA-GitHub-Upload` folder-টিকে আরেকটি folder হিসেবে ঢোকাবেন না।

## ৪) Commit ও Push করুন

1. GitHub Desktop-এ ফিরে **Changes** তালিকা দেখুন; project files দেখা উচিত।
2. Summary ঘরে `Initial AURA v7 source upload` লিখুন, **Commit to main** চাপুন।
3. উপরে **Push origin** চাপুন। এটি আপনার private `aura-v7-agent` repo-তে files পাঠাবে। কোনো API key বা password paste করবেন না।

## ৫) Windows workflow চালান

GitHub repo পেজে **Actions → Windows P1 native checks → Run workflow** চাপুন; `main` বেছে run শুরু করুন। Run link পাঠান। সবুজ হলে ফল যাচাই করব; লাল হলে failed step-এর error text পাঠান (কোনো secret থাকলে আগে মুছে দিন)।
