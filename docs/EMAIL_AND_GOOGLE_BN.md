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

## ২. Google সাইন-ইন (একটাই প্রজেক্ট, একটাই ID)

একটি Firebase প্রজেক্ট বানালেই ওয়েবসাইট, অ্যাপ ও এডমিন তিনটির Google সাইন-ইন হয়ে যায়। আলাদা করে client বানাতে হয় না, Firebase নিজেই বানায়। আপনি **শুধু একটি ID** কপি করবেন।

1. https://console.firebase.google.com > **Create a project**। Google Analytics লাগবে না।
2. **Add app > Android**
   - Package name: `com.professorsvetcare.professors_vet_pet_care`
   - SHA-1: এই কম্পিউটারে বানানো অ্যাপেরটি দেখতে:
     `keytool -list -v -keystore "%USERPROFILE%\.android\debug.keystore" -alias androiddebugkey -storepass android`
     (Play Store-এ দিলে Play Console-এর **App signing** পাতার SHA-1-টিও একই জায়গায় যোগ করবেন।)
   - `google-services.json` নামিয়ে অ্যাপের ফোল্ডারে `android/app/`-এর ভেতরে রাখুন।
3. **Authentication > Sign-in method > Google > Enable > Save**
4. একই জায়গায় **Web SDK configuration** খুলে **Web client ID** কপি করে `.env`-এ লিখুন (শেষে `.apps.googleusercontent.com`):

   ```
   GOOGLE_CLIENT_ID=xxxxx.apps.googleusercontent.com
   ```

5. ওয়েবসাইটের ঠিকানা জানিয়ে দিন: https://console.cloud.google.com/auth/clients > একই প্রজেক্ট > **Web client (auto created by Google Service)** > **Authorized JavaScript origins**
   - `https://আপনার-সাইট.onrender.com`
   - পরীক্ষার জন্য `http://localhost` ও `http://localhost:8000`
6. সার্ভার আবার চালু করুন। বাটনটি ওয়েবসাইট, অ্যাপ ও এডমিনে নিজে থেকেই আসবে।

তালিকায় একটি Android client-ও দেখবেন। Google সেটি দিয়ে অ্যাপটি আসল কি না মিলিয়ে নেয়। কোথাও লিখতে হয় না। Client **secret**-ও লাগে না।

## ৩. হোস্ট করার আগে নতুন SECRET_KEY

`.env`-এর `SECRET_KEY` অবশ্যই নিজের গোপন key হতে হবে। উদাহরণের key থাকলে হোস্ট করা সাইট চালু হবে না। নতুন key বানাতে:

```
python -c "import secrets; print(secrets.token_urlsafe(50))"
```
