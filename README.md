# 🚀 Instagram Downloader Telegram Bot

Telegram guruhlar va shaxsiy chatlar uchun mo'ljallangan Instagram yuklovchi bot. Guruhdagi istalgan foydalanuvchi Instagram havolasini (Reels, Post, Karusel) yuborganida, bot xabarga to'g'ridan-to'g'ri **reply** qilib, video yoki rasmni tashlab beradi.

---

## ✨ Xususiyatlari

- **Guruhlar uchun optimallashtirilgan:** Guruhda kim Instagram link tashlasa, o'sha xabarga reply qilib videoni jo'natadi.
- **Tezkor yuklash:** Birinchi navbatda Instagram CDN havolasini to'g'ridan-to'g'ri Telegram serveriga uzatadi (1–3 soniyada yuboriladi), kerak bo'lganda esa lokal yuklab olishga o'tadi.
- **To'g'ri proporsiya (Aspect Ratio):** Video o'lchamlari (`width`, `height`, `duration`) va thumbnail avtomatik aniqlanadi — videolar cho'zilib yoki buzilib ketmaydi.
- **Barcha formatlarni qo'llab-quvvatlaydi:** Reels, oddiy video/rasm postlar, karusel (albom) va `share/reel` havolalar.
- **2 bosqichli zaxira tizimi:** `parth-dl` + `yt-dlp`.

---

## ☁️ Tekin 24/7 Hosting (MacBook o'chiq paytda ham ishlashi uchun)

Bot sizning kompyuteringizga bog'liq bo'lmasdan doimiy ishlashi uchun uni **karta talab qilmaydigan tekin hosting**ga qo'yishingiz mumkin. Loyiha `Dockerfile`, `render.yaml` va `PORT` health-check serveri bilan oldindan tayyorlangan.

### 1-usul: Render.com (Tekin, karta shart emas) + cron-job.org
1. Ushbu papkani **GitHub** (Private yoki Public repo) ga yuklang (`.gitignore` `.env` faylini yashiradi, xavotir olmang).
2. [Render.com](https://render.com) ga GitHub orqali kiring -> **New +** -> **Web Service** -> repongizni tanlang.
3. Runtime sifatida **Docker** ni tanlang, Plan sifatida **Free** ni belgilang.
4. **Environment Variables** bo'limiga quyidagilarni qo'shing:
   - `BOT_TOKEN` = `@BotFather` dan olingan tokeningiz
   - `PORT` = `10000`
5. **Deploy** bosing! Render sizga `https://sizning-botingiz.onrender.com` kabi manzil beradi.
6. **Bot uxlab qolmasligi uchun (muhim):** Render Free 15 daqiqa harakatsizlikdan so'ng uxlab qoladi. Shuning oldini olish uchun [cron-job.org](https://cron-job.org) (tekin) saytida ro'yxatdan o'tib, o'sha URL'ga (`https://sizning-botingiz.onrender.com/health`) har **10 daqiqada** so'rov yuboradigan cron qo'ying. Shunda bot 24/7 tekin ishlaydi!

> **Muhim:** Botni serverga qo'yganingizdan keyin MacBook'dagi lokal nusxani to'xtating (aks holda ikkita nusxa bitta token bilan to'qnashadi).

### 2-usul: Maxsus tekin bot hostinglar (Karta shart emas)
Agar GitHub/cron-job bilan shug'ullanishni xohlamasangiz, Python Telegram botlar uchun maxsus tekin panellar ham mavjud:
- **FPS.ms** (`fps.ms`) — 24/7 ishlaydigan bepul Python konteyner beradi.
- **Lunafy** (`lunafy.run`) — karta talab qilmaydi (har 7 kunda paneldan bepul uzaytirib turish kerak).
- **Pella** (`pella.app`) — GitHub repodan to'g'ridan-to'g'ri tekin bot hosting.

---

## ⚠️ Guruhda ishlashi uchun MUHIM sozlama (Privacy Mode)

1. Telegram'da [@BotFather](https://t.me/BotFather) botiga kiring.
2. `/setprivacy` buyrug'ini yuboring.
3. Botingizni tanlang va **`Disable`** tugmasini bosing (yoki botni guruhga **Admin** qiling).

---

## 🛠 Kompyuterda (lokal) ishga tushirish

```bash
cd /Users/boburmavlonov/.gemini/antigravity/scratch/instagram-downloader-bot
./run.sh
```
