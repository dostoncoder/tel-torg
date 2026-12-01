# Tel Torg — ombor va moliya boshqaruv tizimi

Boshlang‘ich MVP:
- FastAPI web panel
- PostgreSQL + SQLAlchemy
- Telegram bot (Aiogram 3)
- Ko‘p ombor, mahsulot, hamkor
- Kirim/chiqim va omborlararo ko‘chirish
- Hamkor balansi va to‘lovlar
- Har bir operatsiya tarixi

## 1. Ishga tushirish

1. Python 3.11+ va Docker Desktop o‘rnating.
2. `.env.example` faylidan `.env` nusxa yarating.
3. `.env` ichida `SECRET_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD` ni o‘zgartiring.
4. PostgreSQL'ni ishga tushiring:

```bash
docker compose up -d db
```

5. Virtual muhit va kutubxonalar:

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
```

6. Ilovani ishga tushiring:

```bash
uvicorn app.main:app --reload
```

7. Brauzerda http://127.0.0.1:8000 ni oching.

## 2. Telegram bot

BotFather orqali bot oching. Tokenni `.env` dagi `TELEGRAM_BOT_TOKEN` ga kiriting.
So‘ng alohida terminalda:

```bash
python -m app.telegram_bot
```

Hamkor Telegram xabarlarini olishi uchun botni avval o‘zi `/start` qilishi kerak.
Hamkor kartasida uning Telegram chat ID raqamini saqlash kerak.

## 3. Muhim eslatmalar

- Bu MVP — real savdoga chiqarishdan oldin test qilish, HTTPS, kuchli parollar,
  avtomatik backup, audit va ruxsatlar tekshiruvi zarur.
- Demo administrator login/parolini `.env` da o‘zgartirmasdan ishlatmang.
- Valyutalar alohida hisoblanadi; USD va UZS o‘zaro avtomatik qo‘shilmaydi.
- Foyda hisoboti hozircha sodda kirim/chiqim qiymatlari asosida; to‘liq tannarx,
  qaytarishlar, chegirmalar va FIFO keyingi bosqichda qo‘shiladi.
