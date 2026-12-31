# Supabase যোগ করার নিয়ম

ওয়েবসাইট আর মোবাইল অ্যাপ দুটোই একই ডাটাবেস ব্যবহার করে। তাই Supabase একবার যোগ করলেই দুই জায়গায় কাজ করবে।
অ্যাপে Supabase-এর কোনো key বসাতে হয় না।

## ১. Supabase প্রজেক্ট খুলুন

1. https://supabase.com এ গিয়ে **New project** দিন। Region: **Southeast Asia (Singapore)**।
2. Database password একটা শক্ত পাসওয়ার্ড দিন এবং লিখে রাখুন।

## ২. ডাটাবেসের লিংক নিন

1. উপরে **Connect** চাপুন, তারপর **Session pooler** বেছে নিন (port 5432)।
2. লিংকটা কপি করে `[YOUR-PASSWORD]` এর জায়গায় পাসওয়ার্ড বসান।
   পাসওয়ার্ডে `@` থাকলে `%40`, `#` থাকলে `%23` লিখতে হবে।

## ৩. ছবির জন্য Storage

1. **Storage > New bucket**: নাম `media`, **Public bucket চালু**।
2. আরেকটা bucket: নাম `private`, **Public bucket বন্ধ**। এখানে প্রেসক্রিপশন আর পেমেন্টের স্ক্রিনশট থাকে, এটা কখনো public করবেন না।
3. **Storage > Settings > S3 Connection** এ S3 চালু করে **New access key** দিন। Access key আর Secret key কপি করুন। Secret একবারই দেখায়।

## ৪. `.env` ফাইলে বসান

ওয়েবসাইট ফোল্ডারের `.env` ফাইলে (হোস্টিং হলে সেখানকার Environment Variables-এ):

```
DATABASE_URL=postgresql://postgres.xxxx:PASSWORD@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=require
SUPABASE_URL=https://xxxx.supabase.co
SUPABASE_S3_REGION=ap-southeast-1
SUPABASE_S3_ACCESS_KEY=...
SUPABASE_S3_SECRET_KEY=...
ADMIN_PASSWORD=আপনার-নতুন-শক্ত-পাসওয়ার্ড
```

`.env` কখনো GitHub-এ দেবেন না।

## ৫. টেবিল তৈরি করুন

```
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py seed_data
```

সব টেবিল নিজে থেকেই তৈরি হবে। Supabase-এর SQL editor-এ কিছু লিখতে হবে না।
`seed_data` ডাক্তারের তথ্য, সময়সূচি, পেমেন্ট মাধ্যম আর নমুনা পণ্য একবার যোগ করে। পরে আবার চালালে আপনার করা পরিবর্তন মুছে যায় না।

Row Level Security (RLS) সব টেবিলে নিজে থেকে চালু হয়, তাই Supabase-এর public API দিয়ে কেউ তথ্য পড়তে পারে না।
Supabase যদি "RLS enabled, no policy" দেখায়, সেটা ঠিক আছে। কোনো policy যোগ করবেন না।

## ৬. অ্যাডমিন প্যানেল

- ওয়েবসাইট: `https://আপনার-সাইট/manage/`
- অ্যাপ: স্টাফ অ্যাকাউন্ট দিয়ে লগইন করলে Account পাতায় **Manage clinic** দেখাবে।

ইমেইল `bhuyan@ru.ac.bd`, পাসওয়ার্ড হলো `ADMIN_PASSWORD` এ যা দিয়েছেন।

প্রথমেই **Payment methods** এ গিয়ে bKash আর Nagad নম্বর ঠিক আছে কিনা দেখে নিন। শুরুতে সেখানে ক্লিনিকের ফোন নম্বর দেওয়া থাকে।

## ৭. অ্যাপকে সাইটের ঠিকানা জানান

ওয়েবসাইট হোস্ট করার পর (যেমন Render) অ্যাপ build করুন এভাবে:

```
flutter build apk --release --dart-define=SERVER_BASE_URL=https://আপনার-সাইট
```
