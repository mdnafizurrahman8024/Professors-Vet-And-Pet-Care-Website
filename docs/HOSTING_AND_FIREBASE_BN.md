# ওয়েবসাইট হোস্ট করা, ডোমেইন ও ফোনের নোটিফিকেশন

দামগুলো জানুয়ারি ২০২৭-এ দেখা। কেনার আগে সাইটে আরেকবার দেখে নিন।

## ১. কোথায় হোস্ট করবেন

| | Render | Vercel |
| --- | --- | --- |
| এই ওয়েবসাইটের সাথে মিল | Django সার্ভার সবসময় চালু থাকে। `render.yaml` তৈরি আছে | ছোট ছোট function হিসেবে চলে। কোড বদলাতে হবে |
| ফ্রি প্ল্যান | ১৫ মিনিট কেউ না ঢুকলে ঘুমায়, খুলতে প্রায় ১ মিনিট লাগে। Gmail-এ ইমেইল যায় না | ব্যবসার কাজে ব্যবহার নিষেধ |
| চালু রাখার খরচ | Starter, মাসে ৭ ডলার | আলাদা Pro প্ল্যান লাগে |

প্রথমে **ফ্রি** প্ল্যানে চালিয়ে দেখুন (`render.yaml`-এ এখন `plan: free`)। গ্রাহকদের দেওয়ার আগে **Starter** করুন: Blueprint হলে `plan: starter` লিখে push করুন, Web Service হলে Render-এর **Settings**-এ প্ল্যান বদলান।

## ২. Render-এ চালু করা

1. https://render.com-এ GitHub দিয়ে অ্যাকাউন্ট খুলুন।
2. **New > Web Service > Public Git Repository**-তে এই repository-র ঠিকানা দিন। এই পথে ফ্রি প্ল্যানে কার্ড লাগে না। (**New > Blueprint** সব ঘর `render.yaml` থেকে নিজে ভরে, কিন্তু আগে কার্ড চায়।)
   - Branch: `unified-admin`, Region: **Frankfurt** (ডাটাবেজ আয়ারল্যান্ডে, তাই কাছের অঞ্চল। Singapore দিলে প্রতি পাতা কয়েক সেকেন্ড দেরি হয়), Compute: **Free**
   - Build Command: `bash build.sh`
   - Start Command: `gunicorn vetcare.wsgi:application --workers 1 --threads 8 --timeout 90`
   - Advanced > Health Check Path: `/health/`
   - **Add from .env**-এ `render.yaml`-এর বাকি মানগুলোও দিন: `PYTHON_VERSION=3.12.0`, `DEBUG=False`, `ALLOWED_HOSTS=*`, `ADMIN_EMAILS`, `SUPABASE_S3_REGION`, আর নতুন একটি লম্বা `SECRET_KEY`।
   - এভাবে দিলে push করার পর Render-এ **Manual Deploy** চাপতে হয়।
3. পাঁচটি ঘরে নিজের `.env` থেকে মান বসান: `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_S3_ACCESS_KEY`, `SUPABASE_S3_SECRET_KEY`, `GOOGLE_CLIENT_ID`।
   - `SECRET_KEY` Blueprint-এ Render নিজে বানায়।
   - ফ্রি প্ল্যানে `EMAIL_...` ঘর দেবেন না। Gmail সেখানে যায় না, আর ঘর খালি থাকলে সাইট ইমেইলের বদলে ক্লিনিককে জানাতে বলে। Starter করার পর **Environment**-এ `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` যোগ করুন।
4. ছবি অবশ্যই Supabase Storage-এ যেতে হবে। Render-এর নিজের ডিস্কের ফাইল প্রতিবার নতুন সংস্করণে মুছে যায়।
5. অ্যাপে **সেটিংস > সার্ভারের ঠিকানা**-তে নতুন ঠিকানা দিন। সবার জন্য দিতে হলে অ্যাপটি এই ঠিকানা দিয়ে নতুন করে বানাতে হবে:

   ```
   flutter build apk --release --dart-define=SERVER_BASE_URL=https://আপনার-ঠিকানা
   ```

## ৩. ঠিকানা: Render-এরটি ফ্রি, নিজের ডোমেইন ঐচ্ছিক

Render ফ্রিতে একটি ঠিকানা দেয়, যেমন `https://professors-vet-care.onrender.com`। HTTPS সহ পুরোপুরি কাজ করে, এডমিন অ্যাপ নামানো ও Google সাইন-ইনও চলে। নামটি আগে কেউ নিয়ে থাকলে শেষে কয়েকটি অক্ষর যোগ হয়। এটি দিয়েই শুরু করা যায়।

নিজের ডোমেইন শুধু ছোট ও সহজে মনে রাখার ঠিকানার জন্য। পরে যেকোনো দিন যোগ করা যায়:


- **.com**: Cloudflare, Namecheap বা দেশি রেজিস্ট্রার থেকে কেনা যায়। কার্ড না থাকলে দেশি রেজিস্ট্রারে bKash চলে।
- **.com.bd**: BTCL থেকে। জানুয়ারি ২০২৬-এর ঘোষণায় প্রথম বছর ৭০০ টাকা, নবায়ন ১,০২০ টাকা (সীমিত সময়ের জন্য বলা ছিল)।

ডোমেইন নিজের নামে ও ক্লিনিকের ইমেইলে কিনুন। তারপর Render-এ **Settings > Custom Domains > Add**, আর সেখানে যে DNS রেকর্ড দেখাবে তা ডোমেইনের প্যানেলে বসান। HTTPS নিজে থেকেই আসে।

ডোমেইন বসানোর পর Google Client ID-র **Authorized JavaScript origins**-এও যোগ করুন।

## ৪. অ্যাপ বন্ধ থাকলেও ফোনে নোটিফিকেশন (Firebase, ফ্রি)

Firebase প্রজেক্ট একটাই, Google সাইন-ইনও সেটি দিয়েই চলে। আগে `docs/EMAIL_AND_GOOGLE_BN.md`-এর ২ নম্বর অংশ করুন, তারপর:

1. **Project settings > Service accounts > Generate new private key**। এই ফাইলটি গোপন: GitHub, চ্যাট বা কারও কাছে দেবেন না, প্রজেক্ট ফোল্ডারের বাইরে রাখুন।
   - নিজের কম্পিউটারে `.env`: `FIREBASE_SERVICE_ACCOUNT=C:/গোপন/firebase.json`
   - Render-এ: একই নামের ঘরে ফাইলের পুরো লেখাটি এক লাইনে।
2. সার্ভার আবার চালু করুন। অ্যাপে লগ ইন করলে নোটিফিকেশনের অনুমতি চাইবে।

এটি শুধু গ্রাহকের অ্যাপের জন্য। এডমিনের নোটিফিকেশনে Firebase লাগে না, সেটি এডমিনের **সেটিংস** থেকে চালু হয়।

যা যা আসবে: মেসেজ, বুকিংয়ের উত্তর, পেমেন্ট ও অর্ডারের খবর, আর ভিজিট, পরের ভিজিট ও টিকার তারিখের আগে মনে করিয়ে দেওয়া।

## ৫. প্রতিদিনের রিমাইন্ডার

Starter প্ল্যানে সকাল ৮টার পর নিজে থেকেই যায়। ফ্রি প্ল্যানে বা নিজের কম্পিউটারে সকাল ৮টার পর প্রথম কেউ সাইট বা অ্যাপ খুললে যায়। হাতে চালাতে চাইলে: `python manage.py send_reminders`
