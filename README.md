# Tel Torg — ombor va moliya boshqaruv tizimi

FastAPI web panel, PostgreSQL/SQLAlchemy va Aiogram 3 Telegram bot.

## Imkoniyatlar
- Ko‘p ombor, mahsulot va hamkorlarni boshqarish
- Kirim, chiqim va omborlararo ko‘chirish
- Ombor qoldiqlari
- Hamkor balansi va to‘lovlar (UZS, USD, RUB)
- Telegram admin va hamkor panellari
- Operatsiyalar auditi

## Lokal ishga tushirish
1. Python 3.11+ va Docker o‘rnating.
2. `.env.example` faylidan `.env` nusxa oling. Lokal muhit uchun `ENVIRONMENT=development` qo‘ying va PostgreSQL ma’lumotlarini moslang.
3. PostgreSQL: `docker compose up -d db`
4. Kutubxonalar: `pip install -r requirements.txt`
5. Web: `uvicorn app.main:app --reload`
6. Bot (alohida terminal): `python -m app.telegram_bot`

## Bepul hosting (Render + Neon)
GitHub repo: `dostoncoder/tel-torg`. Loyihada `render.yaml` Blueprint tayyorlangan.

1. Neon'da bepul PostgreSQL project yarating va pooled yoki direct connection stringni oling.
2. Render'da **New → Blueprint** orqali ushbu GitHub repository va `fix/production-readiness` branchini tanlang.
3. Render yaratgan `tel-torg` web servisiga quyidagi Environment Variables qiymatlarini kiriting:
   - `DATABASE_URL` — Neon PostgreSQL connection string (agar `postgresql://` bilan boshlansa, kod psycopg formatiga o'tkazadi)
   - `TELEGRAM_BOT_TOKEN` — BotFather tokeni
   - `ADMIN_TELEGRAM_IDS` — admin Telegram ID raqamlari, vergul bilan ajratiladi
   - `ADMIN_USERNAME` va `ADMIN_PASSWORD` — kuchli admin login/paroli
   - `WEB_APP_URL` — Render servisining HTTPS manzili, masalan `https://tel-torg.onrender.com`
   - `SECRET_KEY` va `WEBHOOK_SECRET` — kamida 32 belgili tasodifiy maxfiy qiymatlar
   - `ENVIRONMENT=production`
4. Deploy tugagach `/health` manzilini ochib tekshiring. Telegram webhook avtomatik o'rnatiladi.

Sayt va bot bitta bepul web servisda ishlaydi. Render bepul servis 15 daqiqa trafik bo'lmasa uxlaydi; keyingi so'rovda uyg'onishi bir daqiqagacha vaqt olishi mumkin. Neon Free tarifida 1 GB saqlash va oyiga 100 compute-hour mavjud. Bu bepul MVP/test uchun; doimiy uzluksiz ish kafolatlanmaydi.

## Xavfsizlik va ma’lumotlar
- Production rejimida ilova kuchli `SECRET_KEY`, admin paroli va PostgreSQL talab qiladi.
- Token va parollarni GitHub'ga yozmang; faqat Railway Variables/Secrets'da saqlang.
- HTTPS production cookie uchun yoqiladi.
- Productionga chiqarishdan oldin backup/restore, ruxsatlar va moliyaviy hisob-kitoblarni real ma’lumotlarda sinang.
- Hozirgi MVP FIFO tannarx, qaytarishlar, chegirmalar va to‘liq migratsiya tizimini qamramaydi.
- Jadval yaratish hozircha SQLAlchemy `create_all` orqali bajariladi; mavjud bazaga keyingi sxema o‘zgarishlarini kiritish uchun migratsiya qo‘shish zarur.

## Health
`GET /health` -> `{"status":"ok","service":"tel-torg-web"}`.
