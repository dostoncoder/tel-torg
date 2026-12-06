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

## Railway deploy
GitHub repo: `dostoncoder/tel-torg`.

1. PostgreSQL xizmatini yarating va uning private/internal URL qiymatini `DATABASE_URL` sifatida ikkala servisga ham ulang.
2. **Web** servisi start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
3. **Bot** servisi start command: `python -m app.telegram_bot`
4. Ikkala servisga quyidagi o‘zgaruvchilarni kiriting:
   - `DATABASE_URL` — PostgreSQL ulanish manzili
   - `ENVIRONMENT=production`
   - `SECRET_KEY` — kamida 32 belgili tasodifiy maxfiy qiymat
   - `ADMIN_USERNAME` va `ADMIN_PASSWORD` — kuchli admin login/paroli
   - `TELEGRAM_BOT_TOKEN` — BotFather tokeni (bot servisida)
   - `ADMIN_TELEGRAM_IDS` — admin Telegram ID raqamlari, vergul bilan ajratiladi (masalan: `12345,67890`)
   - `WEB_APP_URL` — Railway web domeni (bot servisida)
5. Web servis uchun public domain yarating. Health tekshiruvi: `/health`.

`Procfile` web va worker jarayonlarini ko‘rsatadi; Railway'da baribir Web va Bot uchun alohida servis yaratib, tegishli start commandni tanlang.

## Xavfsizlik va ma’lumotlar
- Production rejimida ilova kuchli `SECRET_KEY`, admin paroli va PostgreSQL talab qiladi.
- Token va parollarni GitHub'ga yozmang; faqat Railway Variables/Secrets'da saqlang.
- HTTPS production cookie uchun yoqiladi.
- Productionga chiqarishdan oldin backup/restore, ruxsatlar va moliyaviy hisob-kitoblarni real ma’lumotlarda sinang.
- Hozirgi MVP FIFO tannarx, qaytarishlar, chegirmalar va to‘liq migratsiya tizimini qamramaydi.
- Jadval yaratish hozircha SQLAlchemy `create_all` orqali bajariladi; mavjud bazaga keyingi sxema o‘zgarishlarini kiritish uchun migratsiya qo‘shish zarur.

## Health
`GET /health` -> `{"status":"ok","service":"tel-torg-web"}`.
