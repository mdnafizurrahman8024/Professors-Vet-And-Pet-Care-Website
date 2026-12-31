# ইমেইল, কোড (OTP) ও Google সাইন-ইন চালু করা

দুটোই ফ্রি। সেট না করা পর্যন্ত এই অপশনগুলো ওয়েবসাইট ও অ্যাপে লুকানো থাকে, বাকি সব চলে।
গোপন তথ্য শুধু `.env` ফাইলে (বা হোস্টিংয়ের Environment অংশে) লিখবেন। GitHub, চ্যাট বা স্ক্রিনশটে দেবেন না।

## ১. ইমেইল (নোটিফিকেশন, লগইন কোড, পাসওয়ার্ড ভুলে গেলে)

1. ক্লিনিকের Gmail-এ ঢুকে **2-Step Verification** চালু করুন: https://myaccount.google.com/security
2. https://myaccount.google.com/apppasswords খুলে একটি **App password** বানান। ১৬ অক্ষরের একটি পাসওয়ার্ড দেখাবে।
3. `.env` ফাইলে লিখুন:

   ```
   EMAIL_HOST=smtp.gmail.com
   EMAIL_PORT=587
   EMAIL_HOST_USER=ক্লিনিকের-ইমেইল
   EMAIL_HOST_PASSWORD=১৬-অক্ষরের-app-password
   ```

4. সার্ভার বন্ধ করে আবার চালু করুন।

এরপর যা যা চলবে:

- নতুন বুকিং, অর্ডার, পেমেন্ট বা মেসেজ এলে ক্লিনিকের ইমেইলে খবর যাবে।
- বুকিং গ্রহণ বা অন্য সময় দিলে মালিকের ইমেইলে যাবে।
- "ইমেইল কোড দিয়ে লগ ইন" ও "পাসওয়ার্ড ভুলে গেছেন" কাজ করবে। কোড ৬ সংখ্যার, ১০ মিনিট চলে, ৫ বার ভুল হলে বাতিল।

Render-এর ফ্রি প্ল্যানে Gmail দিয়ে ইমেইল যায় না (তারা ৫৮৭ পোর্ট বন্ধ রাখে)। Starter প্ল্যানে যায়।

SMS-এ কোড পাঠাতে টাকা লাগে, তাই ইমেইল কোড রাখা হয়েছে। সাধারণ Gmail থেকে দিনে প্রায় ৫০০টি ইমেইল পাঠানো যায়।

## ২. Google সাইন-ইন

ফোনের নোটিফিকেশনও চালু করতে চাইলে আগে `docs/HOSTING_AND_FIREBASE_BN.md` অনুযায়ী Firebase প্রজেক্ট বানান। তখন নিচের ১ নম্বর ধাপে নতুন প্রজেক্ট না বানিয়ে সেটিই বেছে নিন।

1. https://console.cloud.google.com খুলে একটি প্রজেক্ট বানান।
2. **Google Auth Platform** থেকে অ্যাপের নাম ও ইমেইল দিন, Audience **External** রাখুন, পরে **Publish** করুন।
3. **Clients > Create client > Web application**
   - Authorized JavaScript origins: আপনার ওয়েবসাইটের ঠিকানা, আর পরীক্ষার জন্য `http://localhost` ও `http://localhost:8010`
   - যে **Client ID** পাবেন (শেষে `.apps.googleusercontent.com`) সেটি `.env`-এ লিখুন:

   ```
   GOOGLE_CLIENT_ID=xxxxx.apps.googleusercontent.com
   ```

4. অ্যাপের জন্য **Create client > Android**
   - Package name: `com.professorsvetcare.professors_vet_pet_care`
   - SHA-1: যে key দিয়ে অ্যাপ সই করা হয় তার SHA-1। এই কম্পিউটারে বানানো অ্যাপের SHA-1 দেখতে:
     `keytool -list -v -keystore "%USERPROFILE%\.android\debug.keystore" -alias androiddebugkey -storepass android`
     Play Store-এ দেওয়ার পর Play Console-এর **App signing** পাতার SHA-1 দিয়ে আরেকটি Android client বানাতে হবে।
   - Android client-এর ID কোথাও লিখতে হয় না, শুধু বানানো থাকলেই হয়।
5. সার্ভার আবার চালু করুন। বাটনটি নিজে থেকেই আসবে, অ্যাপ নতুন করে বানাতে হবে না।

Client **secret** এখানে লাগে না।

## ৩. হোস্ট করার আগে নতুন SECRET_KEY

`.env`-এর `SECRET_KEY` অবশ্যই নিজের গোপন key হতে হবে। উদাহরণের key থাকলে হোস্ট করা সাইট চালু হবে না। নতুন key বানাতে:

```
python -c "import secrets; print(secrets.token_urlsafe(50))"
```
