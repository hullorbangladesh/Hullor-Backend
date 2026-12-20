# HULLOR — Full-stack E-commerce

| অংশ | টেক | কোথায় deploy |
|---|---|---|
| `backend/` | Python · Django · DRF · JWT | **Render** (Blueprint) |
| `frontend/` | Next.js 15 (App Router) | **Vercel** |
| `admin/index.html` | একটাই HTML ফাইল (অ্যাডমিন প্যানেল) | Vercel (frontend এর সাথেই `/admin`) |
| Database + ছবি | Postgres + Storage | **Supabase** |

ফ্লো: Register/Login → Shop → Product → Cart → Checkout → **Cash on Delivery** অর্ডার → অর্ডার ট্র্যাকিং। অনলাইন পেমেন্ট নেই।
কালার থিম পুরনো সাইটের (cream · green · gold)। পুরনো কোনো প্রোডাক্ট রাখা হয়নি — admin panel থেকে নিজের প্রোডাক্ট যোগ করুন।

---
## ১) Supabase সেটআপ (একবার)
1. supabase.com → New project (পাসওয়ার্ড মনে রাখুন)।
2. **Database URL:** Project → *Connect* → **Session pooler** string কপি করুন (Render IPv4 তাই pooler লাগবে):
   `postgresql://postgres.xxxx:[PASSWORD]@aws-0-xx.pooler.supabase.com:5432/postgres` → এটাই `DATABASE_URL`।
3. **ছবির জন্য Storage:** Storage → New bucket → নাম `hullor_images`, **Public bucket** অন (না হলে আপলোড হবে কিন্তু সাইটে ছবি দেখা যাবে না)।
   Storage → *S3 Connection* থেকে নিন: Endpoint, Region, এবং **New access key** (Access key ID + Secret)।
   ছবির Public URL আলাদা দিতে হয় না — endpoint + bucket নাম থেকে কোড নিজেই বানায়।
   (Render free এ ডিস্ক স্থায়ী না, তাই Storage ছাড়া আপলোড করা ছবি হারিয়ে যাবে। চাইলে admin এ শুধু ছবির URL পেস্টও করা যায়।)

## ২) Backend → Render (Blueprint)
1. এই ফোল্ডারটা GitHub repo তে push করুন (**repo এর root এ `render.yaml` ও `manage.py` থাকবে**)।
2. Render → **New → Blueprint** → repo সিলেক্ট → Blueprint নাম দিন → **Apply**।
3. ফর্মে শুধু এই ৯টার মান চাইবে (বাকি সব `render.yaml` এ বসানো):

| Key | মান |
|---|---|
| `DATABASE_URL` | Supabase **Session pooler** string (পাসওয়ার্ডে `@ : / # ?` থাকলে URL-encode) |
| `ADMIN_PHONE` / `ADMIN_PASSWORD` | আপনার admin লগইন (প্রতি deploy এ env থেকে তৈরি/আপডেট হয়) |
| `SUPABASE_S3_ENDPOINT` | `https://<ref>.supabase.co/storage/v1/s3` |
| `SUPABASE_S3_REGION` | যেমন `ap-northeast-2` (Supabase S3 Connection পেজে যা দেখায়) |
| `SUPABASE_S3_ACCESS_KEY` / `SUPABASE_S3_SECRET_KEY` | S3 access key |
| `BULKSMSBD_API_KEY` / `BULKSMSBD_SENDER_ID` | bulksmsbd.net থেকে |

`SECRET_KEY` অটো তৈরি হয়; `CORS_ALLOWED_ORIGINS` এ `hullor-nine`, `hullor-admin-panel`, `tryhullor.com`, `www.tryhullor.com` আগে থেকেই আছে।
Build এ (`build.sh`) migrate + ক্যাটাগরি seed + admin তৈরি নিজে চলে।
Deploy শেষে `https://hullor-api.onrender.com/api/health/` খুলে `{"status":"ok"}` দেখুন। (Service নামটা অন্য কেউ নিয়ে থাকলে Render URL এ suffix যোগ করে — Dashboard এ আসল URL দেখে Vercel এর `NEXT_PUBLIC_API_URL` ও admin panel এর `API_URL` সেটাই দিন।)
> Render free প্লান ১৫ মিনিট idle থাকলে ঘুমিয়ে যায়, প্রথম রিকোয়েস্টে ~৩০–৫০ সেকেন্ড লাগে। সবসময় চালু রাখতে paid প্ল্যান বা UptimeRobot দিয়ে `/api/health/` পিং করুন।

## ৩) Frontend → Vercel
1. Vercel → Add New Project → একই repo → **Root Directory = `frontend`** (Framework: Next.js অটো)।
2. Environment Variables:
   - `NEXT_PUBLIC_API_URL` = `https://hullor-api.onrender.com/api`
   - `NEXT_PUBLIC_SITE_URL` = `https://your-site.vercel.app`
3. Deploy। তারপর Vercel এর URL টা Render এর `CORS_ALLOWED_ORIGINS` এ বসিয়ে Render redeploy করুন।

## ৪) Admin panel
- Vercel এ frontend deploy করলে অ্যাডমিন চলে আসবে **`https://your-site.vercel.app/admin`** এ (`frontend/public/admin/index.html`)।
- লগইন পেজে *API server URL* এ Render URL (`https://hullor-api.onrender.com`) বসান, `ADMIN_PHONE` + `ADMIN_PASSWORD` দিয়ে ঢুকুন। URL ব্রাউজারে সেভ থাকে। চাইলে ফাইলের উপরে `const API_URL` বদলে দিতে পারেন (দুই কপিই — `admin/index.html` ও `frontend/public/admin/index.html`)।
- চাইলে `admin/index.html` আলাদা Vercel/Netlify static সাইট হিসেবেও দেওয়া যায়।
- সেটআপের পর যা করবেন: Settings (ফোন, WhatsApp, ডেলিভারি চার্জ) → Categories (৭টা seed করা আছে) → Products (ভ্যারিয়েন্ট = সাইজ/কালার/স্টক + ছবি) → Banners (চাইলে)।
- Django এর ডিফল্ট admin ব্যাকআপ হিসেবে `/admin/` এ আছে (`https://hullor-api.onrender.com/admin/`)।

## লোকাল চালানো
```bash
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # DATABASE_URL খালি = sqlite
python manage.py migrate && python manage.py seed_demo --products   # --products = ছবি ছাড়া ৪টা ডেমো প্রোডাক্ট (ঐচ্ছিক)
python manage.py ensure_admin && python manage.py runserver

cd frontend && cp .env.example .env.local && npm install && npm run dev   # http://localhost:3000
open admin/index.html (বা: cd admin && python -m http.server 8101)
python manage.py test           # ১১টা ব্যাকএন্ড টেস্ট
```

## যা যা আছে
- **কাস্টমার:** রেজিস্টার/লগইন (মোবাইল বা ইমেইল + পাসওয়ার্ড, JWT auto-refresh), প্রোফাইল, সেভড ঠিকানা, উইশলিস্ট, কার্ট (ড্রয়ার + পেজ, সার্ভারে দাম/স্টক যাচাই), কুপন, ৬৪ জেলা সিলেক্ট, COD চেকআউট (লগইন বাধ্যতামূলক), অর্ডার সাকসেস, অর্ডার লিস্ট/ট্র্যাকিং টাইমলাইন, pending অর্ডার নিজে বাতিল, ডেলিভারির পর রিভিউ, সার্চ/ফিল্টার/সর্ট, SEO (metadata, sitemap, robots), মোবাইল রেসপন্সিভ।
- **অ্যাডমিন:** ড্যাশবোর্ড (KPI, ১৪ দিনের সেলস চার্ট), অর্ডার (স্ট্যাটাস, টাইমলাইন, ইনভয়েস প্রিন্ট, CSV), প্রোডাক্ট + ভ্যারিয়েন্ট + ছবি আপলোড, ক্যাটাগরি, ব্যানার, কুপন, কাস্টমার, রিভিউ, সাইট সেটিংস।
- **স্টক:** অর্ডারে অটো কমে; বাতিল/রিটার্নে ফেরত আসে; ওভারসেল ব্লক (transaction lock)। ডেলিভারড হলে COD "paid" হয়।

## জেনে রাখুন
- ডেলিভারি চার্জ ডিফল্ট **০** (পুরনো সাইটের মতো ফ্রি)। Admin → Settings এ ঢাকা/ঢাকার বাইরের চার্জ ও "এত টাকার উপরে ফ্রি" বদলানো যায়।
- "পাসওয়ার্ড ভুলে গেছি" (ইমেইল/SMS) নেই — কাস্টমারের পাসওয়ার্ড লাগলে `/admin/` থেকে রিসেট করুন।
- Vercel build এর সময় backend ঘুমিয়ে থাকলে হোমপেজ প্রথমে ফাঁকা দেখাতে পারে; ~১ মিনিট পর অটো রিফ্রেশ (ISR) হয়ে যায়।

## SMS OTP (রেজিস্টার ও পাসওয়ার্ড রিসেট)
- **রেজিস্টার:** নাম/ফোন/পাসওয়ার্ড দেওয়ার পর মোবাইলে ৬ ডিজিটের কোড যায়; কোড দিলে তবেই অ্যাকাউন্ট তৈরি হয়।
- **পাসওয়ার্ড ভুলে গেলে:** `/forgot-password` → ফোন নম্বর → SMS কোড → নতুন পাসওয়ার্ড। (অ্যাডমিন অ্যাকাউন্ট SMS দিয়ে রিসেট হয় না।)
- **লগইন ছাড়া অর্ডারে OTP লাগে না** (অ্যাডমিন → Settings → Checkout এ চাইলে অন করা যায়, ডিফল্ট বন্ধ)।

Render → Environment এ দিন:

| Variable | মান |
|---|---|
| `BULKSMSBD_API_KEY` | bulksmsbd.net থেকে পাওয়া API key |
| `BULKSMSBD_SENDER_ID` | Approved Sender ID |
| `REGISTER_REQUIRES_OTP` (ঐচ্ছিক) | `false` দিলে রেজিস্টারে OTP বন্ধ (SMS সমস্যায় সাময়িক), ডিফল্ট `true` |
| `OTP_DAILY_LIMIT` (ঐচ্ছিক) | দিনে সর্বোচ্চ OTP সংখ্যা, ডিফল্ট 300 |

- bulksmsbd ড্যাশবোর্ডে **IP whitelist অন রাখবেন না** (Render এর IP বদলায়, নাহলে error `1032`)।
- ব্যালেন্স শেষ হলে (`1007`) কাস্টমার "SMS পাঠানো যাচ্ছে না" দেখবে — Render Logs এ আসল কারণ লেখা থাকে।
- সুরক্ষা: একই নম্বরে ৬০ সেকেন্ডে ১টা, ঘণ্টায় ৫টা; প্রতি কোডে ৫ বার চেষ্টা; একটা কোড একবারই চলে।

## UptimeRobot দিয়ে চালু রাখা ও মনিটর (Render free প্ল্যান)
Render free প্ল্যানে সার্ভিস ১৫ মিনিট idle থাকলে ঘুমিয়ে যায় (প্রথম রিকোয়েস্টে ~৩০–৫০ সেকেন্ড লাগে)। UptimeRobot প্রতি ৫ মিনিটে পিং করলে এটা ঘুমায় না, আর বন্ধ হলে মেইলে জানায়।

1. uptimerobot.com এ ফ্রি অ্যাকাউন্ট → **+ New monitor**
2. **Monitor Type:** `HTTP(s)`
3. **URL:** `https://<আপনার-render-url>/api/health/` (উদাহরণ: `https://hullor-api-9yzj.onrender.com/api/health/`) — অবশ্যই `https://`
4. **Interval:** ৫ মিনিট (ফ্রি প্ল্যানের সর্বনিম্ন) → **Alert contacts** এ আপনার ইমেইল টিক → Create।
5. (ঐচ্ছিক) ডাটাবেস সহ চেক: আরেকটা monitor, URL `https://<render-url>/api/health/?deep=1` — DB বন্ধ থাকলে `503` দেয়, তাই UptimeRobot "Down" দেখাবে। (প্রতি পিংয়ে একটা `SELECT 1` চলে, তাই Supabase free DB-ও সক্রিয় থাকে।)

হেলথ এন্ডপয়েন্ট: `GET`/`HEAD` দুটোতেই `200 {"status":"ok"}`। এই ঠিকানাগুলোর সবগুলোই চলে (রিডাইরেক্ট ছাড়া): `/api/health/`, `/api/health`, `/healthz`, `/`। লগইন লাগে না, রেট-লিমিট নেই, ক্যাশ হয় না।
> একই Render workspace এ একাধিক free web service থাকলে মাসিক ৭৫০ ঘণ্টার ফ্রি সময় ভাগ হয়; শুধু এই একটাই থাকলে ২৪/৭ চালু রাখা যায়।

## ক্যাটাগরি → সাব-ক্যাটাগরি → কালেকশন (৩ স্তর)
অ্যাডমিনের বাম মেনুতে তিনটা আলাদা পেজ: **Categories**, **Sub-categories**, **Collections**।
- **Category** — টপ লেভেল, parent নেই। (হোমপেজে ক্যাটাগরির ছবির টাইল শুধু এগুলো।)
- **Sub-category** — parent অবশ্যই একটা Category।
- **Collection** — parent অবশ্যই একটা Sub-category।
- সব সাব-ক্যাটাগরির কালেকশন থাকতে হবে না। **পণ্য কালেকশনে বা সরাসরি সাব-ক্যাটাগরিতে** (বা ক্যাটাগরিতেও) রাখা যায় — প্রোডাক্ট ফর্মে একটা ড্রপডাউনে তিন স্তরই `Category › Sub › Collection` সাজানো থাকে।
- ওপরের কোনো স্তর দিয়ে ফিল্টার করলে (শপ পেজ, সার্চ) তার নিচের সব স্তরের পণ্য আসে। যেমন Fashion = Fashion + Men + Shirts সবার পণ্য।
- নিচে আইটেম থাকলে কোনো ক্যাটাগরি/সাব-ক্যাটাগরি মোছা যায় না (আগে নিচেরগুলো মুছুন বা সরান)।
- Collection এর নিচে আর কিছু বানানো যায় না; একটা আইটেমকে সরালে এমন জায়গায় সরানো যায় না যাতে ৩ স্তরের বেশি হয়।
- সাইটের ডিফল্ট ভাষা **English** (কুকি `hl_lang` না থাকলে); ডানের উপরের বাটনে বাংলায় বদলানো যায়।

## হোমপেজ ব্যানার ও ফুটার লেখা
অ্যাডমিন → **Banners** → Add: **Placement** বেছে নিন।
- **Rectangle slider (2:1)** — ছবি **1600 × 800 px** (ন্যূনতম 1200 × 600)। একাধিক দেওয়া যায়, নিজে নিজে স্লাইড হয়; ডেস্কটপে hover করলে তীর আসে; মোবাইল-ট্যাব-ডেস্কটপ সব জায়গায় দেখায়।
- **Square (1:1)** — ছবি **800 × 800 px** (ন্যূনতম 600 × 600)। ডেস্কটপ/ট্যাবে স্লাইডারের ডানে একক ছবি (প্রথম active টা, position অনুযায়ী); **মোবাইলে দেখায় না**।
- টাইটেল/সাবটাইটেল নেই। **Button text ও Link ঐচ্ছিক** — Button text খালি থাকলে কোনো বাটনই দেখায় না। Link খালি থাকলে ব্যানার ক্লিক হয় না।
- বাটন ছবির নিচে-বামে বসে, তাই ছবির ওই কোণ ফাঁকা রাখুন।

অ্যাডমিন → **Settings → Store → Footer text** (বাংলা + English): ফুটারে লোগোর নিচের পুরো লেখাটা এখান থেকে বদলায়।

## Meta Ads ল্যান্ডিং পেজ (একটা পণ্য, কার্ট ছাড়া সরাসরি অর্ডার)
অ্যাডমিন → **Landing pages** → New: পণ্য বেছে ভাষা (বাংলা/English), অফার দাম, কম্বো, বেনিফিট, রিভিউ, FAQ, ভিডিও, ছবি দিন। পেজের ঠিকানা: `https://<সাইট>/lp/<slug>`।
- **শুধু এই পেজেই** Meta Pixel লোড হয়। Pixel ID প্রতি পেজে আলাদা, না দিলে অ্যাডমিন → Settings → Meta Pixel এর ডিফল্ট ব্যবহার হয়।
- ইভেন্ট: `PageView`, `ViewContent`, `InitiateCheckout` (ফর্মে প্রথম ক্লিক/টাইপ), `Contact` (কল/WhatsApp ক্লিক), `Purchase` (অর্ডারের পর ধন্যবাদ পেজে)। প্রতিটি অ্যাডমিন থেকে অন/অফ।
- **Conversions API (CAPI):** Access Token দিলে একই `event_id` দিয়ে সার্ভার থেকেও ইভেন্ট যায় (Meta ডুপ্লিকেট ধরে নেয়); ফোন/নাম/জেলা SHA-256 hash করে পাঠানো হয়। টোকেন অ্যাডমিনে একবার দেওয়ার পর আর দেখা যায় না। `Test Event Code` দিলে Events Manager → Test Events এ দেখা যায়।
- অন্য পিক্সেল/GTM/GA4 স্ক্রিপ্ট: ল্যান্ডিং পেজের "Custom head code" এ পেস্ট করুন (শুধু ওই পেজে লোড হবে)।
- অর্ডার সাধারণ Orders লিস্টেই আসে (Source = Landing + UTM/fbclid); স্প্যাম ঠেকাতে honeypot, রেট-লিমিট, ১০ মিনিটে একই ফোনের একই অর্ডার ডাবল হয় না।
- বিজ্ঞাপনের URL এর শেষে এটা দিন (Meta এর URL parameters): `?utm_source=facebook&utm_medium=paid&utm_campaign={{campaign.name}}&utm_content={{ad.name}}&ad_id={{ad.id}}&adset_id={{adset.id}}&campaign_id={{campaign.id}}&placement={{placement}}`
- Graph API ভার্সন Settings থেকে বদলানো যায় (ডিফল্ট `v25.0`)। Meta ডোমেইন ভেরিফিকেশন Business Settings → Brand Safety → Domains এ করে নিন।

