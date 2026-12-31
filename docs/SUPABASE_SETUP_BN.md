# Supabase যোগ করার নিয়ম

ওয়েবসাইট আর মোবাইল অ্যাপ দুটোই একই ডাটাবেস ব্যবহার করে। তাই Supabase একবার যোগ করলেই দুই জায়গায় কাজ করবে।
অ্যাপে Supabase-এর কোনো key বসাতে হয় না।

## ১. Supabase প্রজেক্ট খুলুন

1. https://supabase.com এ গিয়ে **New project** দিন। Region: **Southeast Asia (Singapore)**।
2. Database password একটা শক্ত পাসওয়ার্ড দিন এবং লিখে রাখুন।

## ২. তিনটা জিনিস হাতের কাছে রাখুন

1. **Database link:** উপরে **Connect** চাপুন, **Session pooler** বেছে নিয়ে লিংকটা কপি করুন। পাসওয়ার্ড বসাতে হবে না।
2. **Database password:** প্রজেক্ট খোলার সময় যেটা দিয়েছিলেন। ভুলে গেলে Database > Settings থেকে নতুন করে দিন।
3. **S3 access key:** **Storage > S3** এ S3 চালু করে **New access key** দিন। Secret key একবারই দেখায়।

Bucket নিজে বানাতে হবে না, পরের ধাপ বানিয়ে দেবে।

## ৩. একটা কমান্ড চালান

ওয়েবসাইট ফোল্ডারে:

```
python setup_supabase.py
```

এটা লিংক, পাসওয়ার্ড আর key চাইবে (লেখার সময় দেখা যাবে না), তারপর নিজে থেকেই:

- ডাটাবেস আর ছবির storage কাজ করছে কিনা পরীক্ষা করবে,
- `media` (সবাই দেখতে পারে) আর `private` (প্রেসক্রিপশন, পেমেন্টের স্ক্রিনশট; শুধু অ্যাডমিন) bucket বানাবে,
- সব `.env` ফাইলে সেভ করবে, টেবিল বানাবে, আর অ্যাডমিনের পাসওয়ার্ড সেট করতে বলবে।

`.env` কখনো GitHub-এ দেবেন না, আর পাসওয়ার্ড বা key কাউকে মেসেজে পাঠাবেন না।

হোস্টিং-এ (যেমন Render) `.env`-এর `DATABASE_URL` আর `SUPABASE_...` লাইনগুলো Environment Variables-এ বসান।

## ৪. নিরাপত্তা

Row Level Security (RLS) সব টেবিলে নিজে থেকে চালু হয়, তাই Supabase-এর public API দিয়ে কেউ তথ্য পড়তে পারে না।
Supabase যদি "RLS enabled, no policy" দেখায়, সেটা ঠিক আছে। কোনো policy যোগ করবেন না।

## ৫. অ্যাডমিন প্যানেল

- ওয়েবসাইট: `https://আপনার-সাইট/manage/`
- অ্যাপ: লগইন করলে Account পাতায় **Manage clinic** দেখাবে।

শুধু `professorsvetandpetcare@gmail.com` দিয়ে ঢোকা যায়। অন্য কোনো অ্যাকাউন্ট পারবে না।
পাসওয়ার্ড বদলাতে: `python manage.py set_admin`

**Payments** পাতায় সব পেমেন্ট এক জায়গায়: টাকা পেলে **Approve**, না পেলে **Not found**।

প্রথমেই **Payment methods** এ গিয়ে bKash আর Nagad নম্বর ঠিক আছে কিনা দেখে নিন। শুরুতে সেখানে ক্লিনিকের ফোন নম্বর দেওয়া থাকে।

## ৬. অ্যাপকে সাইটের ঠিকানা জানান

ওয়েবসাইট হোস্ট করার পর (যেমন Render) অ্যাপ build করুন এভাবে:

```
flutter build apk --release --dart-define=SERVER_BASE_URL=https://আপনার-সাইট
```
