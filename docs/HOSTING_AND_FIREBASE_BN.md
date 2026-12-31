# ওয়েবসাইট হোস্ট করা, ডোমেইন ও ফোনের নোটিফিকেশন

দামগুলো জানুয়ারি ২০২৭-এ দেখা। কেনার আগে সাইটে আরেকবার দেখে নিন।

## ১. কোথায় হোস্ট করবেন

| | Render | Vercel |
| --- | --- | --- |
| এই ওয়েবসাইটের সাথে মিল | Django সার্ভার সবসময় চালু থাকে। `render.yaml` তৈরি আছে | ছোট ছোট function হিসেবে চলে। কোড বদলাতে হবে |
| ফ্রি প্ল্যান | ১৫ মিনিট কেউ না ঢুকলে ঘুমায়, খুলতে প্রায় ১ মিনিট লাগে। Gmail-এ ইমেইল যায় না | ব্যবসার কাজে ব্যবহার নিষেধ |
| চালু রাখার খরচ | Starter, মাসে ৭ ডলার | আলাদা Pro প্ল্যান লাগে |

**Render Starter** নিন। পরীক্ষার জন্য প্রথমে ফ্রি প্ল্যানেও দেখা যায় (`render.yaml`-এ `plan: free`)।

## ২. Render-এ চালু করা

1. https://render.com-এ GitHub দিয়ে অ্যাকাউন্ট খুলুন।
2. **New > Blueprint** থেকে এই repository ও branch বাছুন। `render.yaml` নিজে পড়ে নেবে।
3. যে ঘরগুলো চাইবে সেখানে নিজের `.env` থেকে মান বসান: `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_S3_ACCESS_KEY`, `SUPABASE_S3_SECRET_KEY`, `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `GOOGLE_CLIENT_ID`।
   - `SECRET_KEY` Render নিজে বানায়।
   - `CSRF_TRUSTED_ORIGINS`: সাইটের পুরো ঠিকানা, যেমন `https://professors-vet-care.onrender.com`
4. ছবি অবশ্যই Supabase Storage-এ যেতে হবে। Render-এর নিজের ডিস্কের ফাইল প্রতিবার নতুন সংস্করণে মুছে যায়।
5. অ্যাপে **সেটিংস > সার্ভারের ঠিকানা**-তে নতুন ঠিকানা দিন। সবার জন্য দিতে হলে অ্যাপটি এই ঠিকানা দিয়ে নতুন করে বানাতে হবে:

   ```
   flutter build apk --release --dart-define=SERVER_BASE_URL=https://আপনার-ঠিকানা
   ```

## ৩. ডোমেইন

- **.com**: Cloudflare, Namecheap বা দেশি রেজিস্ট্রার থেকে কেনা যায়। কার্ড না থাকলে দেশি রেজিস্ট্রারে bKash চলে।
- **.com.bd**: BTCL থেকে। জানুয়ারি ২০২৬-এর ঘোষণায় প্রথম বছর ৭০০ টাকা, নবায়ন ১,০২০ টাকা (সীমিত সময়ের জন্য বলা ছিল)।

ডোমেইন নিজের নামে ও ক্লিনিকের ইমেইলে কিনুন। তারপর Render-এ **Settings > Custom Domains > Add**, আর সেখানে যে DNS রেকর্ড দেখাবে তা ডোমেইনের প্যানেলে বসান। HTTPS নিজে থেকেই আসে।

ডোমেইন বসানোর পর `CSRF_TRUSTED_ORIGINS`-এ কমা দিয়ে `https://আপনার-ডোমেইন` যোগ করুন, আর Google Client ID-র **Authorized JavaScript origins**-এও যোগ করুন।

## ৪. অ্যাপ বন্ধ থাকলেও ফোনে নোটিফিকেশন (Firebase, ফ্রি)

1. https://console.firebase.google.com খুলে একটি প্রজেক্ট বানান। Google Analytics লাগবে না।
2. **Add app > Android**। Package name: `com.professorsvetcare.professors_vet_pet_care`
3. `google-services.json` নামিয়ে অ্যাপের ফোল্ডারে `android/app/`-এর ভেতরে রাখুন। তারপর অ্যাপ নতুন করে বানাতে হবে।
4. **Project settings > Service accounts > Generate new private key**। এই ফাইলটি গোপন: GitHub, চ্যাট বা কারও কাছে দেবেন না, প্রজেক্ট ফোল্ডারের বাইরে রাখুন।
   - নিজের কম্পিউটারে `.env`: `FIREBASE_SERVICE_ACCOUNT=C:/গোপন/firebase.json`
   - Render-এ: একই নামের ঘরে ফাইলের পুরো লেখাটি এক লাইনে।
5. সার্ভার আবার চালু করুন। অ্যাপে লগ ইন করলে নোটিফিকেশনের অনুমতি চাইবে।

যা যা আসবে: মেসেজ, বুকিংয়ের উত্তর, পেমেন্ট ও অর্ডারের খবর, আর ভিজিট, পরের ভিজিট ও টিকার তারিখের আগে মনে করিয়ে দেওয়া।

## ৫. প্রতিদিনের রিমাইন্ডার

সকাল ৮টার পর প্রথম যে কেউ সাইট বা অ্যাপ খুললে সেদিনের রিমাইন্ডার চলে যায়, আলাদা কিছু লাগে না। হাতে চালাতে চাইলে: `python manage.py send_reminders`
