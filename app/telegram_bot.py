
import asyncio
import os
from datetime import datetime
from decimal import Decimal, InvalidOperation

from aiogram import Bot, Dispatcher, F, BaseMiddleware
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton
from sqlalchemy import func, or_

from .config import settings
from .devsms import send_incoming_stock_sms
from .db import SessionLocal, Base, engine, migrate_telegram_id_column, migrate_partner_notification_column
from .models import Product, Warehouse, Partner, PartnerAccount, StockMovement, Payment, AuditLog, BotUser


class ProductForm(StatesGroup):
    sku = State()
    name = State()
    unit = State()
    note = State()

class WarehouseForm(StatesGroup):
    name = State()
    location = State()

class PartnerForm(StatesGroup):
    name = State()
    phone = State()
    chat_id = State()

class PartnerTelegramLinkForm(StatesGroup):
    partner_id = State()
    chat_id = State()

class PartnerDeleteForm(StatesGroup):
    partner_id = State()
    confirm = State()

class SearchForm(StatesGroup):
    query = State()

class MovementForm(StatesGroup):
    product = State()
    warehouse = State()
    quantity = State()
    price = State()
    currency = State()
    partner = State()
    note = State()

class PaymentForm(StatesGroup):
    partner = State()
    direction = State()
    amount = State()
    currency = State()
    note = State()

class TransferForm(StatesGroup):
    product = State()
    source = State()
    destination = State()
    quantity = State()


def kb(rows):
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=x) for x in row] for row in rows],
        resize_keyboard=True
    )


def choice_keyboard(items, include_none=False):
    buttons = [KeyboardButton(text=f"{item.id} | {item.name}") for item in items]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    if include_none:
        rows.append([KeyboardButton(text="➖ Hamkorsiz")])
    rows.append([KeyboardButton(text="❌ Bekor qilish"), KeyboardButton(text="⬅️ Bosh menyu")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


MENU = kb([
    ["📦 Mahsulotlar", "🏬 Omborlar"],
    ["🤝 Hamkorlar", "💳 To‘lovlar"],
    ["📥 Kirim", "📤 Chiqim"],
    ["🔄 Omborlararo o'tkazma", "📊 Hisobot"],
    ["📦 Ombor qoldig‘i"],
    ["👥 Botdagi foydalanuvchilar"],
])
PRODUCT_MENU = kb([
    ["➕ Mahsulot qo‘shish", "📋 Mahsulotlar ro‘yxati"],
    ["🔎 Mahsulot qidirish", "⬅️ Bosh menyu"],
])
WAREHOUSE_MENU = kb([
    ["➕ Ombor qo‘shish", "📋 Omborlar ro‘yxati"],
    ["⬅️ Bosh menyu"],
])
PARTNER_MENU = kb([
    ["➕ Hamkor qo‘shish", "📋 Hamkorlar ro‘yxati"],
    ["🔎 Hamkor qidirish", "🗑 Hamkor o‘chirish"],
    ["🆔 Telegram ID biriktirish"],
    ["🔔 Guruh ulash"],
    ["⬅️ Bosh menyu"],
])
CANCEL = kb([["❌ Bekor qilish"], ["⬅️ Bosh menyu"]])
PARTNER_HOME = kb([
    ["📥 Mening kirimlarim", "💳 Mening to‘lovlarim"],
    ["📊 Mening qarzdorligim", "📦 Mening mahsulotlarim"],
])
dp = Dispatcher()
bot = None  # Bot instance is assigned in main()


def admin_telegram_ids():
    # Railway Variables bo‘limida ADMIN_TELEGRAM_IDS=123456789,987654321 ko‘rinishida beriladi.
    raw = os.getenv("ADMIN_TELEGRAM_IDS", "")
    return {x.strip() for x in raw.split(",") if x.strip()}


def is_admin_user(user_id):
    return str(user_id) in admin_telegram_ids()


def find_partner_by_chat_id(chat_id):
    db = SessionLocal()
    try:
        return db.query(Partner).filter(
            Partner.telegram_chat_id == str(chat_id)
        ).first()
    finally:
        db.close()


async def show_home(message):
    # Admin roli har doim hamkor rolidan ustun turadi.
    if is_admin_user(message.from_user.id):
        await message.answer("Admin bosh menyusi:", reply_markup=MENU)
        return
    partner = find_partner_by_chat_id(message.from_user.id)
    if partner:
        await message.answer(
            f"Assalomu alaykum, {partner.name}! Shaxsiy hamkor panelingiz.",
            reply_markup=PARTNER_HOME
        )
        return
    await message.answer(
        "Sizning Telegram profilingiz TelTorg tizimida hamkorga biriktirilmagan. "
        "Admin bilan bog‘laning."
    )


class AccessControlMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if user is None:
            return await handler(event, data)

        # Admin ID ro‘yxatida bo‘lsa, to‘liq admin ruxsati beriladi.
        if is_admin_user(user.id):
            return await handler(event, data)

        # Admin bo‘lmagan bog‘langan foydalanuvchi faqat hamkor panelidan foydalanadi.
        partner = find_partner_by_chat_id(user.id)
        if partner:
            text = (getattr(event, "text", "") or "").strip()
            allowed = {
                "📥 Mening kirimlarim", "💳 Mening to‘lovlarim",
                "📊 Mening qarzdorligim", "📦 Mening mahsulotlarim",
                "⬅️ Bosh menyu", "/menu", "/start", "/myid", "/id", "❌ Bekor qilish"
            }
            if text in allowed:
                state = data.get("state")
                if state and text in {"📥 Mening kirimlarim", "💳 Mening to‘lovlarim", "📊 Mening qarzdorligim", "📦 Mening mahsulotlarim", "⬅️ Bosh menyu", "/menu", "/start"}:
                    await state.clear()
                return await handler(event, data)

            state = data.get("state")
            if state:
                await state.clear()
            await event.answer(
                "Siz faqat o‘zingizning hamkor panelingizdan foydalanishingiz mumkin.",
                reply_markup=PARTNER_HOME
            )
            return

        # Har qanday foydalanuvchiga /start va ID olishga ruxsat.
        text = (getattr(event, "text", "") or "").strip()
        if text in ("/start", "/myid", "/id"):
            return await handler(event, data)

        await event.answer("Kirishga ruxsat yo‘q. Admin bilan bog‘laning.")
        return


dp.message.middleware(AccessControlMiddleware())


async def send_partner_notification(partner, text):
    errors = []
    if partner.telegram_chat_id and bot is not None:
        try:
            await bot.send_message(chat_id=partner.telegram_chat_id.strip(), text=text, parse_mode="HTML")
            return "private"
        except Exception as exc:
            errors.append(str(exc))
            print(f"Private notification failed for partner {partner.id}: {exc}", flush=True)
    if partner.notification_chat_id and bot is not None:
        try:
            await bot.send_message(chat_id=partner.notification_chat_id.strip(), text=text, parse_mode="HTML")
            return "group"
        except Exception as exc:
            errors.append(str(exc))
            print(f"Group notification failed for partner {partner.id}: {exc}", flush=True)
    return "failed:" + ("; ".join(errors) if errors else "chat_id_not_configured")


def parse_positive(value, label="Miqdor"):
    try:
        n = Decimal(value.replace(",", ".").replace(" ", ""))
        if not n.is_finite() or n <= 0:
            raise ValueError
        return n
    except (InvalidOperation, ValueError, AttributeError):
        raise ValueError(f"{label} noldan katta son bo‘lishi kerak.")

def format_quantity(value):
    """Show whole quantities without database-added trailing decimal zeros."""
    return format(Decimal(str(value)).normalize(), "f")


def stock_balance(db, product_id, warehouse_id):
    rows = db.query(StockMovement.movement_type, func.sum(StockMovement.quantity)).filter(
        StockMovement.product_id == product_id,
        StockMovement.warehouse_id == warehouse_id
    ).group_by(StockMovement.movement_type).all()
    plus = sum((v or Decimal("0")) for t, v in rows if t in ("IN", "TRANSFER_IN"))
    minus = sum((v or Decimal("0")) for t, v in rows if t in ("OUT", "TRANSFER_OUT"))
    return Decimal(plus) - Decimal(minus)


def audit(db, action, details):
    db.add(AuditLog(action=action, details=details))


def partner_balances(db, partner_id=None):
    """Signed balances: positive = TelTorg owes partner; negative = partner owes TelTorg."""
    balances = {"UZS": Decimal("0"), "USD": Decimal("0"), "RUB": Decimal("0")}
    movements = db.query(StockMovement).filter(StockMovement.movement_type.in_(("IN", "OUT")))
    payments = db.query(Payment)
    if partner_id is not None:
        movements = movements.filter(StockMovement.partner_id == partner_id)
        payments = payments.filter(Payment.partner_id == partner_id)
    for movement in movements.all():
        if movement.currency in balances:
            value = movement.quantity * movement.unit_price
            balances[movement.currency] += value if movement.movement_type == "IN" else -value
    for payment in payments.all():
        if payment.currency in balances:
            balances[payment.currency] += -payment.amount if payment.direction == "TO_PARTNER" else payment.amount
    return balances


async def send_long_message(message, text, **kwargs):
    """Split long reports on line boundaries to respect Telegram's message limit."""
    chunks, current = [], ""
    for line in text.splitlines():
        candidate = line if not current else current + "\n" + line
        if len(candidate) > 3800 and current:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    for chunk in chunks:
        await message.answer(chunk, **kwargs)


async def ask_choice(message, title, rows):
    if not rows:
        await message.answer("Avval ushbu bo‘limga ma’lumot kiriting.")
        return False
    await message.answer(title + "\n" + "\n".join(f"{x.id}. {x.name}" for x in rows))
    return True


@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    user = message.from_user
    db = SessionLocal()
    try:
        record = db.get(BotUser, user.id)
        if record is None:
            record = BotUser(
                telegram_id=user.id,
                username=user.username or "",
                first_name=user.first_name or "",
                last_name=user.last_name or "",
            )
            db.add(record)
        else:
            record.username = user.username or ""
            record.first_name = user.first_name or ""
            record.last_name = user.last_name or ""
            record.last_seen_at = datetime.utcnow()
        db.commit()
    except Exception as exc:
        db.rollback()
        # Foydalanuvchining /start javobi BotUser statistikasi yozilmay qolganida
        # ham ishlashi kerak; xatoni logga yozib, menyuni ko‘rsatamiz.
        print(f"BotUser tracking error for {user.id}: {exc}", flush=True)
    finally:
        db.close()
    await show_home(message)

@dp.message(Command("myid", "id"))
async def show_telegram_id(message: Message, state: FSMContext):
    await state.clear()
    user = message.from_user
    username = f"@{user.username}" if user.username else "username mavjud emas"
    await message.answer(
        "🆔 Telegram ID ma’lumotingiz:\n\n"
        f"ID: <code>{user.id}</code>\n"
        f"Username: {username}\n\n"
        "Ushbu ID raqamini TelTorg adminiga yuboring. "
        "Admin uni hamkor profilingizga biriktiradi.",
        parse_mode="HTML"
    )

@dp.message(Command("menu"))
@dp.message(F.text == "⬅️ Bosh menyu")
async def main_menu(message: Message, state: FSMContext):
    await state.clear()
    await show_home(message)

@dp.message(F.text == "❌ Bekor qilish")
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Amaliyot bekor qilindi.", reply_markup=PARTNER_HOME if find_partner_by_chat_id(message.from_user.id) else MENU)

# PRODUCTS
@dp.message(F.text == "📦 Mahsulotlar")
async def products_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Mahsulotlar bo‘limi:", reply_markup=PRODUCT_MENU)

@dp.message(F.text == "➕ Mahsulot qo‘shish")
async def product_add_start(message: Message, state: FSMContext):
    await state.set_state(ProductForm.sku)
    await message.answer("Mahsulot SKU/kodini kiriting:", reply_markup=CANCEL)

@dp.message(ProductForm.sku)
async def product_sku(message: Message, state: FSMContext):
    sku = (message.text or "").strip()
    if not sku or len(sku) > 80:
        await message.answer("Kod 1–80 belgidan iborat bo‘lsin.")
        return
    db = SessionLocal()
    try:
        if db.query(Product).filter_by(sku=sku).first():
            await message.answer("Bu kod allaqachon mavjud. Boshqa kod kiriting:")
            return
    finally:
        db.close()
    await state.update_data(sku=sku)
    await state.set_state(ProductForm.name)
    await message.answer("Mahsulot nomini kiriting:")

@dp.message(ProductForm.name)
async def product_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not name:
        await message.answer("Mahsulot nomi bo‘sh bo‘lmasin.")
        return
    await state.update_data(name=name)
    await state.set_state(ProductForm.unit)
    await message.answer("O‘lchov birligi (dona, kg, litr...):")

@dp.message(ProductForm.unit)
async def product_unit(message: Message, state: FSMContext):
    unit = (message.text or "").strip() or "dona"
    await state.update_data(unit=unit)
    await state.set_state(ProductForm.note)
    await message.answer("Izoh kiriting. Izoh bo‘lmasa - yuboring:")

@dp.message(ProductForm.note)
async def product_note(message: Message, state: FSMContext):
    data = await state.get_data()
    note = "" if (message.text or "").strip() == "-" else (message.text or "").strip()
    db = SessionLocal()
    try:
        obj = Product(sku=data["sku"], name=data["name"], unit=data["unit"], note=note)
        db.add(obj)
        audit(db, "product_created", f'{data["sku"]}: {data["name"]}')
        db.commit()
        await message.answer(f"✅ Mahsulot saqlandi\nKod: {obj.sku}\nNomi: {obj.name}\nBirlik: {obj.unit}", reply_markup=PRODUCT_MENU)
    except Exception as e:
        db.rollback()
        await message.answer(f"Saqlashda xatolik: {e}", reply_markup=PRODUCT_MENU)
    finally:
        db.close()
        await state.clear()

@dp.message(F.text == "📋 Mahsulotlar ro‘yxati")
async def product_list(message: Message):
    db = SessionLocal()
    try:
        rows = db.query(Product).order_by(Product.name).all()
        if not rows:
            await message.answer("Mahsulotlar hali kiritilmagan.")
        else:
            txt = "📋 MAHSULOTLAR\n\n" + "\n\n".join(
                f"#{p.id} | {p.name}\nKod: {p.sku} | Birlik: {p.unit}" for p in rows)
            await send_long_message(message, txt)
    finally:
        db.close()

@dp.message(F.text == "🔎 Mahsulot qidirish")
async def product_search_start(message: Message, state: FSMContext):
    await state.set_state(SearchForm.query)
    await state.update_data(search_type="product")
    await message.answer("Mahsulot nomi yoki SKU kodini kiriting:", reply_markup=CANCEL)

@dp.message(SearchForm.query)
async def search_query(message: Message, state: FSMContext):
    data = await state.get_data()
    q = (message.text or "").strip()
    db = SessionLocal()
    try:
        if data.get("search_type") == "partner":
            rows = db.query(Partner).filter(or_(Partner.name.ilike(f"%{q}%"), Partner.phone.ilike(f"%{q}%"))).limit(20).all()
            result = "\n\n".join(f"#{x.id} {x.name}\nTel: {x.phone or '-'}" for x in rows)
        else:
            rows = db.query(Product).filter(or_(Product.name.ilike(f"%{q}%"), Product.sku.ilike(f"%{q}%"))).limit(20).all()
            result = "\n\n".join(f"#{x.id} {x.name}\nKod: {x.sku} | {x.unit}" for x in rows)
        await message.answer(result[:4000] if result else "Hech narsa topilmadi.")
    finally:
        db.close()
        await state.clear()

# WAREHOUSES
@dp.message(F.text == "🏬 Omborlar")
async def warehouses_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Omborlar bo‘limi:", reply_markup=WAREHOUSE_MENU)

@dp.message(F.text == "➕ Ombor qo‘shish")
async def warehouse_add_start(message: Message, state: FSMContext):
    await state.set_state(WarehouseForm.name)
    await message.answer("Yangi ombor nomini kiriting:", reply_markup=CANCEL)

@dp.message(WarehouseForm.name)
async def warehouse_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not name:
        await message.answer("Ombor nomi bo‘sh bo‘lmasin.")
        return
    await state.update_data(name=name)
    await state.set_state(WarehouseForm.location)
    await message.answer("Manzil yoki izoh kiriting. Bo‘lmasa - yuboring:")

@dp.message(WarehouseForm.location)
async def warehouse_location(message: Message, state: FSMContext):
    data = await state.get_data()
    location = "" if (message.text or "").strip() == "-" else (message.text or "").strip()
    db = SessionLocal()
    try:
        if db.query(Warehouse).filter_by(name=data["name"]).first():
            await message.answer("Bunday ombor mavjud.", reply_markup=WAREHOUSE_MENU)
        else:
            db.add(Warehouse(name=data["name"], location=location))
            audit(db, "warehouse_created", data["name"])
            db.commit()
            await message.answer("✅ Ombor saqlandi.", reply_markup=WAREHOUSE_MENU)
    except Exception as e:
        db.rollback()
        await message.answer(f"Xatolik: {e}", reply_markup=WAREHOUSE_MENU)
    finally:
        db.close()
        await state.clear()

@dp.message(F.text == "📋 Omborlar ro‘yxati")
async def warehouse_list(message: Message):
    db = SessionLocal()
    try:
        rows = db.query(Warehouse).order_by(Warehouse.name).all()
        await send_long_message(
            message,
            "🏬 OMBORLAR\n\n" + (
                "\n".join(f"#{x.id} {x.name} — {x.location or '-'}" for x in rows)
                if rows else "Omborlar yo‘q."
            )
        )
    finally:
        db.close()

# PARTNERS
@dp.message(F.text == "🤝 Hamkorlar")
async def partners_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Hamkorlar bo‘limi:", reply_markup=PARTNER_MENU)

@dp.message(F.text == "➕ Hamkor qo‘shish")
async def partner_add_start(message: Message, state: FSMContext):
    await state.set_state(PartnerForm.name)
    await message.answer("Hamkor nomini kiriting:", reply_markup=CANCEL)

@dp.message(PartnerForm.name)
async def partner_name(message: Message, state: FSMContext):
    await state.update_data(name=(message.text or "").strip())
    await state.set_state(PartnerForm.phone)
    await message.answer("Telefon raqami yoki - :")

@dp.message(PartnerForm.phone)
async def partner_phone(message: Message, state: FSMContext):
    await state.update_data(phone="" if (message.text or "").strip()=="-" else (message.text or "").strip())
    await state.set_state(PartnerForm.chat_id)
    await message.answer("Telegram chat ID yoki - :")

@dp.message(PartnerForm.chat_id)
async def partner_chat_id(message: Message, state: FSMContext):
    data = await state.get_data()
    chat_id = "" if (message.text or "").strip()=="-" else (message.text or "").strip()
    if not data.get("name", "").strip():
        await message.answer("Hamkor nomi bo‘sh bo‘lmasin.")
        return
    if chat_id and not chat_id.lstrip("-").isdigit():
        await message.answer("Telegram chat ID faqat raqamlardan iborat bo‘lsin yoki - yuboring.")
        return
    db = SessionLocal()
    try:
        if chat_id and db.query(Partner).filter(Partner.telegram_chat_id == chat_id).first():
            await message.answer("Bu Telegram ID boshqa hamkorga biriktirilgan.", reply_markup=PARTNER_MENU)
            return
        obj = Partner(name=data["name"], phone=data["phone"], telegram_chat_id=chat_id)
        db.add(obj)
        audit(db, "partner_created", data["name"])
        db.commit()
        await message.answer(f"✅ Hamkor saqlandi: {obj.name}\nID: {obj.id}", reply_markup=PARTNER_MENU)
    except Exception as e:
        db.rollback()
        await message.answer(f"Xatolik: {e}", reply_markup=PARTNER_MENU)
    finally:
        db.close()
        await state.clear()

@dp.message(F.text == "🆔 Telegram ID biriktirish")
async def partner_telegram_link_start(message: Message, state: FSMContext):
    if not is_admin_user(message.from_user.id):
        await message.answer("Bu amal faqat admin uchun.")
        return
    await state.clear()
    await state.set_state(PartnerTelegramLinkForm.partner_id)
    await message.answer(
        "Telegram ID biriktiriladigan hamkorning ID raqamini kiriting. "
        "Hamkorlar ro‘yxatidan # raqamni oling:",
        reply_markup=CANCEL
    )


@dp.message(PartnerTelegramLinkForm.partner_id)
async def partner_telegram_link_choose(message: Message, state: FSMContext):
    if not is_admin_user(message.from_user.id):
        await state.clear()
        await message.answer("Bu amal faqat admin uchun.")
        return
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("Hamkor ID faqat raqam bo‘lishi kerak.")
        return
    partner_id = int(raw)
    db = SessionLocal()
    try:
        partner = db.get(Partner, partner_id)
        if not partner:
            await message.answer("Bunday ID bilan hamkor topilmadi. Qayta kiriting:")
            return
        await state.update_data(partner_id=partner_id)
        await state.set_state(PartnerTelegramLinkForm.chat_id)
        await message.answer(
            f"Tanlangan hamkor: {partner.name}\n"
            "Endi hamkorning Telegram ID raqamini kiriting. "
            "Hamkor botda /start bosib, /myid yuborishi kerak."
        )
    finally:
        db.close()


@dp.message(PartnerTelegramLinkForm.chat_id)
async def partner_telegram_link_save(message: Message, state: FSMContext):
    if not is_admin_user(message.from_user.id):
        await state.clear()
        await message.answer("Bu amal faqat admin uchun.")
        return
    chat_id = (message.text or "").strip()
    if not chat_id.lstrip("-").isdigit():
        await message.answer("Telegram ID faqat raqamlardan iborat bo‘lishi kerak. Qayta kiriting:")
        return
    data = await state.get_data()
    db = SessionLocal()
    try:
        partner = db.get(Partner, data["partner_id"])
        if not partner:
            await message.answer("Hamkor topilmadi. Jarayon bekor qilindi.", reply_markup=PARTNER_MENU)
            await state.clear()
            return
        duplicate = db.query(Partner).filter(
            Partner.telegram_chat_id == chat_id,
            Partner.id != partner.id
        ).first()
        if duplicate:
            await message.answer("Bu Telegram ID boshqa hamkorga biriktirilgan. Boshqa ID kiriting:")
            return
        partner.telegram_chat_id = chat_id
        audit(db, "partner_telegram_id_linked", f"partner={partner.id}; telegram_id={chat_id}")
        db.commit()
        await message.answer(
            f"✅ Telegram ID biriktirildi.\nHamkor: {partner.name}\nTelegram ID: {chat_id}",
            reply_markup=PARTNER_MENU
        )
        await state.clear()
    except Exception as exc:
        db.rollback()
        await message.answer(f"Saqlashda xatolik: {exc}")
    finally:
        db.close()


@dp.message(F.text == "🔔 Guruh ulash")
async def partner_group_link_help(message: Message):
    if not is_admin_user(message.from_user.id):
        await message.answer("Bu amal faqat admin uchun.")
        return
    await message.answer("Botni hamkor bilan birga guruhga qo‘shing, so‘ng guruhda /setnotify HAMKOR_ID yuboring. Masalan: /setnotify 4")


@dp.message(Command("setnotify"))
async def set_partner_notification_group(message: Message):
    if not is_admin_user(message.from_user.id):
        await message.answer("Bu buyruq faqat admin uchun.")
        return
    if message.chat.type not in ("group", "supergroup"):
        await message.answer("Buyruqni guruh ichida yuboring: /setnotify HAMKOR_ID")
        return
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Foydalanish: /setnotify HAMKOR_ID")
        return
    db = SessionLocal()
    try:
        partner = db.get(Partner, int(parts[1]))
        if not partner:
            await message.answer("Hamkor topilmadi.")
            return
        partner.notification_chat_id = str(message.chat.id)
        audit(db, "partner_notification_group_linked", f"partner={partner.id}; chat={message.chat.id}")
        db.commit()
        await message.answer(f"Ulandi: {partner.name}")
    except Exception as exc:
        db.rollback()
        await message.answer(f"Xatolik: {exc}")
    finally:
        db.close()


@dp.message(F.text == "📋 Hamkorlar ro‘yxati")
async def partner_list(message: Message):
    db = SessionLocal()
    try:
        rows = db.query(Partner).order_by(Partner.name).all()
        await send_long_message(
            message,
            "🤝 HAMKORLAR\n\n" + (
                "\n\n".join(f"#{x.id} {x.name}\nTel: {x.phone or '-'}" for x in rows)
                if rows else "Hamkorlar yo‘q."
            )
        )
    finally:
        db.close()

@dp.message(F.text == "🗑 Hamkor o‘chirish")
async def partner_delete_start(message: Message, state: FSMContext):
    await state.clear()
    db = SessionLocal()
    try:
        rows = db.query(Partner).order_by(Partner.name).all()
        if not rows:
            await message.answer("O‘chirish uchun hamkor mavjud emas.", reply_markup=PARTNER_MENU)
            return
        listing = "\n".join(f"{p.id}. {p.name} — {p.phone or 'tel yo‘q'}" for p in rows)
        await state.set_state(PartnerDeleteForm.partner_id)
        await message.answer(
            "🗑 <b>HAMKORNI O‘CHIRISH</b>\n\n"
            "O‘chirmoqchi bo‘lgan hamkorning ID raqamini yuboring:\n" + listing,
            parse_mode="HTML", reply_markup=CANCEL
        )
    finally:
        db.close()


@dp.message(PartnerDeleteForm.partner_id)
async def partner_delete_choose(message: Message, state: FSMContext):
    try:
        partner_id = int((message.text or "").strip())
    except ValueError:
        await message.answer("Iltimos, hamkorning raqamli ID sini yuboring.")
        return
    db = SessionLocal()
    try:
        partner = db.get(Partner, partner_id)
        if not partner:
            await message.answer("Bunday ID bilan hamkor topilmadi. Qayta kiriting:")
            return
        await state.update_data(partner_id=partner.id, partner_name=partner.name)
        await state.set_state(PartnerDeleteForm.confirm)
        await message.answer(
            f"⚠️ <b>{partner.name}</b> hamkorini o‘chirishni tasdiqlaysizmi?\n"
            "Tasdiqlash uchun HA, bekor qilish uchun YO‘Q deb yozing.",
            parse_mode="HTML", reply_markup=CANCEL
        )
    finally:
        db.close()


@dp.message(PartnerDeleteForm.confirm)
async def partner_delete_confirm(message: Message, state: FSMContext):
    answer = (message.text or "").strip().upper()
    if answer not in ("HA", "YO‘Q", "YO'Q", "YOQ"):
        await message.answer("HA yoki YO‘Q deb javob bering.")
        return
    if answer != "HA":
        await state.clear()
        await message.answer("O‘chirish bekor qilindi.", reply_markup=PARTNER_MENU)
        return
    data = await state.get_data()
    db = SessionLocal()
    try:
        partner = db.get(Partner, data["partner_id"])
        if not partner:
            await message.answer("Hamkor topilmadi yoki avval o‘chirilgan.", reply_markup=PARTNER_MENU)
            return
        has_movements = db.query(StockMovement.id).filter_by(partner_id=partner.id).first()
        has_payments = db.query(Payment.id).filter_by(partner_id=partner.id).first()
        has_account = db.query(PartnerAccount.id).filter_by(partner_id=partner.id).first()
        if has_movements or has_payments or has_account:
            await message.answer(
                f"❗ <b>{partner.name}</b> hamkorida kirim-chiqim, to‘lov yoki kabinet tarixi mavjud. "
                "Tarixiy ma’lumotlar yo‘qolmasligi uchun uni o‘chirmadim.",
                parse_mode="HTML", reply_markup=PARTNER_MENU
            )
            return
        db.delete(partner)
        audit(db, "partner_deleted", f"id={partner.id}; name={partner.name}")
        db.commit()
        await message.answer(f"✅ {data['partner_name']} hamkor o‘chirildi.", reply_markup=PARTNER_MENU)
    except Exception as e:
        db.rollback()
        await message.answer(f"O‘chirishda xatolik: {e}", reply_markup=PARTNER_MENU)
    finally:
        db.close()
        await state.clear()


@dp.message(F.text == "🔎 Hamkor qidirish")
async def partner_search_start(message: Message, state: FSMContext):
    await state.set_state(SearchForm.query)
    await state.update_data(search_type="partner")
    await message.answer("Hamkor nomi yoki telefonini kiriting:", reply_markup=CANCEL)

# STOCK / IN / OUT
async def begin_movement(message, state, kind):
    db = SessionLocal()
    try:
        products = db.query(Product).order_by(Product.name).all()
        if not products:
            await message.answer("Avval mahsulot qo‘shing.", reply_markup=MENU)
            return
        await state.clear()
        await state.update_data(kind=kind)
        await state.set_state(MovementForm.product)
        await message.answer(
            "📦 Mahsulotni tugmalardan tanlang:",
            reply_markup=choice_keyboard(products)
        )
    finally:
        db.close()

@dp.message(F.text == "📥 Kirim")
async def movement_in(message: Message, state: FSMContext):
    await begin_movement(message, state, "IN")

@dp.message(F.text == "📤 Chiqim")
async def movement_out(message: Message, state: FSMContext):
    await begin_movement(message, state, "OUT")

@dp.message(MovementForm.product)
async def movement_product(message: Message, state: FSMContext):
    try:
        pid = int((message.text or "").split("|", 1)[0].strip())
    except (ValueError, AttributeError):
        await message.answer("Mahsulotni pastdagi tugmalardan tanlang.")
        return
    db = SessionLocal()
    try:
        product = db.get(Product, pid)
        if not product:
            await message.answer("Mahsulot topilmadi. Tugmalardan qayta tanlang.")
            return
        warehouses = db.query(Warehouse).order_by(Warehouse.name).all()
        if not warehouses:
            await message.answer("Avval ombor qo‘shing.", reply_markup=MENU)
            await state.clear()
            return
        await state.update_data(product_id=pid)
        await state.set_state(MovementForm.warehouse)
        await message.answer(
            f"🏬 {product.name} uchun omborni tanlang:",
            reply_markup=choice_keyboard(warehouses)
        )
    finally:
        db.close()

@dp.message(MovementForm.warehouse)
async def movement_warehouse(message: Message, state: FSMContext):
    try:
        wid = int((message.text or "").split("|", 1)[0].strip())
    except (ValueError, AttributeError):
        await message.answer("Omborni pastdagi tugmalardan tanlang.")
        return
    db = SessionLocal()
    try:
        warehouse = db.get(Warehouse, wid)
        if not warehouse:
            await message.answer("Ombor topilmadi. Tugmalardan qayta tanlang.")
            return
    finally:
        db.close()
    await state.update_data(warehouse_id=wid)
    await state.set_state(MovementForm.quantity)
    await message.answer("🔢 Miqdorni kiriting:", reply_markup=CANCEL)

@dp.message(MovementForm.quantity)
async def movement_quantity(message: Message, state: FSMContext):
    try: qty=parse_positive(message.text)
    except ValueError as e: await message.answer(str(e)); return
    data=await state.get_data()
    if data["kind"]=="OUT":
        db=SessionLocal()
        try:
            if stock_balance(db,data["product_id"],data["warehouse_id"]) < qty:
                await message.answer("Omborda buncha mahsulot yo‘q. Qoldiqni tekshirib, miqdorni qayta kiriting."); return
        finally: db.close()
    await state.update_data(quantity=str(qty))
    await state.set_state(MovementForm.price)
    await message.answer("Birlik narxini kiriting (bo‘lmasa 0):")

@dp.message(MovementForm.price)
async def movement_price(message: Message, state: FSMContext):
    try:
        price = Decimal((message.text or "0").replace(",", "."))
        if not price.is_finite() or price < 0:
            raise ValueError()
    except Exception:
        await message.answer("Narxni raqamda kiriting.")
        return
    await state.update_data(price=str(price))
    await state.set_state(MovementForm.currency)
    await message.answer(
        "💱 Valyutani tanlang:",
        reply_markup=kb([["UZS", "USD", "RUB"], ["❌ Bekor qilish"]])
    )

@dp.message(MovementForm.currency)
async def movement_currency(message: Message, state: FSMContext):
    currency = (message.text or "").upper().strip()
    if currency not in ("UZS", "USD", "RUB"):
        await message.answer("UZS, USD yoki RUB tugmalaridan birini bosing.")
        return
    await state.update_data(currency=currency)
    db = SessionLocal()
    try:
        partners = db.query(Partner).order_by(Partner.name).all()
    finally:
        db.close()
    await state.set_state(MovementForm.partner)
    if partners:
        await message.answer(
            "🤝 Hamkorni tanlang (ixtiyoriy):",
            reply_markup=choice_keyboard(partners, include_none=True)
        )
    else:
        await state.update_data(partner_id=None)
        await state.set_state(MovementForm.note)
        await message.answer("Izoh kiriting yoki «-» yuboring:", reply_markup=CANCEL)

@dp.message(MovementForm.partner)
async def movement_partner(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if raw == "➖ Hamkorsiz":
        partner_id = None
    else:
        try:
            partner_id = int(raw.split("|", 1)[0].strip())
        except (ValueError, AttributeError):
            await message.answer("Hamkorni tugmalardan tanlang yoki «Hamkorsiz»ni bosing.")
            return
        db = SessionLocal()
        try:
            if not db.get(Partner, partner_id):
                await message.answer("Hamkor topilmadi. Qayta tanlang.")
                return
        finally:
            db.close()
    await state.update_data(partner_id=partner_id)
    await state.set_state(MovementForm.note)
    await message.answer("📝 Izoh kiriting yoki «-» yuboring:", reply_markup=CANCEL)

@dp.message(MovementForm.note)
async def movement_note(message: Message, state: FSMContext):
    data = await state.get_data()
    db = SessionLocal()
    notification_text = None
    partner_chat_id = None
    try:
        # Lock the product row so concurrent OUT/transfer requests cannot overspend stock.
        locked_product = db.query(Product).filter(
            Product.id == data["product_id"]
        ).with_for_update().first()
        if not locked_product:
            raise ValueError("Mahsulot topilmadi.")
        if data["kind"] == "OUT":
            available = stock_balance(db, data["product_id"], data["warehouse_id"])
            if available < Decimal(data["quantity"]):
                raise ValueError(
                    f"Omborda yetarli qoldiq yo‘q. Mavjud: {available} {locked_product.unit}"
                )
        obj = StockMovement(
            product_id=data["product_id"],
            warehouse_id=data["warehouse_id"],
            partner_id=data["partner_id"],
            movement_type=data["kind"],
            quantity=Decimal(data["quantity"]),
            unit_price=Decimal(data["price"]),
            currency=data["currency"],
            note="" if (message.text or "").strip() == "-" else (message.text or "").strip()
        )
        db.add(obj)
        audit(
            db,
            "stock_" + data["kind"].lower(),
            f'product={data["product_id"]}; qty={data["quantity"]}; warehouse={data["warehouse_id"]}'
        )
        db.commit()

        partner = db.get(Partner, data["partner_id"]) if data.get("partner_id") is not None else None
        product = db.get(Product, data["product_id"])
        warehouse = db.get(Warehouse, data["warehouse_id"])
        if partner:
            if data["kind"] == "IN":
                send_incoming_stock_sms(partner, obj)
            partner_chat_id = partner.telegram_chat_id.strip() or None
            created_at = obj.created_at or datetime.utcnow()
            direction = "KIRIM" if data["kind"] == "IN" else "CHIQIM"
            notification_text = (
                f"<b>📦 MAHSULOT {direction} QILINDI</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"🤝 <b>Hamkor:</b> {partner.name}\n"
                f"📱 <b>Mahsulot:</b> {product.name if product else '-'}\n"
                f"📊 <b>Miqdori:</b> {format_quantity(obj.quantity)} {product.unit if product else ''}\n"
                f"💰 <b>Birlik narxi:</b> {obj.unit_price:,.2f} {obj.currency}\n"
                f"🏬 <b>Ombor:</b> {warehouse.name if warehouse else '-'}\n"
                f"📅 <b>Sana:</b> {created_at.strftime('%d.%m.%Y')}  {created_at.strftime('%H:%M')}"
            )
        saved_product = db.get(Product, data["product_id"])
        saved_warehouse = db.get(Warehouse, data["warehouse_id"])
        saved_partner = db.get(Partner, data["partner_id"]) if data.get("partner_id") else None
        await message.answer(
            "✅ <b>" + ("KIRIM" if data["kind"] == "IN" else "CHIQIM") + " SAQLANDI</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"📱 Mahsulot: {saved_product.name if saved_product else '-'}\n"
            f"📊 Miqdor: {format_quantity(obj.quantity)} {saved_product.unit if saved_product else ''}\n"
            f"💰 Narx: {obj.unit_price:,.2f} {obj.currency}\n"
            f"🤝 Hamkor: {saved_partner.name if saved_partner else '-'}\n"
            f"🏬 Ombor: {saved_warehouse.name if saved_warehouse else '-'}",
            parse_mode="HTML",
            reply_markup=MENU
        )

        notification_status = await send_partner_notification(partner, notification_text) if partner and notification_text else None
        if partner:
            if notification_status == "private":
                await message.answer("🔔 Hamkorga shaxsiy xabar yuborildi.")
            elif notification_status == "group":
                await message.answer("🔔 Hamkor guruhiga xabar yuborildi.")
            else:
                await message.answer("⚠️ Kirim saqlandi, lekin xabar yuborilmadi. Hamkor ID yoki guruh ulanishini tekshiring.")
    except Exception as e:
        db.rollback()
        await message.answer(f"Xatolik: {e}", reply_markup=MENU)
    finally:
        db.close()
        await state.clear()

# PARTNER PERSONAL PANEL HANDLERS
@dp.message(F.text == "📥 Mening kirimlarim")
async def partner_my_movements(message: Message):
    db = SessionLocal()
    try:
        partner = db.query(Partner).filter(Partner.telegram_chat_id == str(message.from_user.id)).first()
        if not partner:
            await message.answer("Hamkor profilingiz topilmadi.")
            return
        rows = db.query(StockMovement).filter_by(partner_id=partner.id).order_by(StockMovement.created_at.desc()).limit(30).all()
        lines = ["📥 <b>SIZNING KIRIM-CHIQIMLARINGIZ</b>", ""]
        for m in rows:
            label = "📥 Kirim" if m.movement_type == "IN" else ("📤 Chiqim" if m.movement_type == "OUT" else m.movement_type)
            lines.append(f"{label} — <b>{m.product.name}</b>\n📊 {format_quantity(m.quantity)} {m.product.unit} | 💰 {m.unit_price:,.2f} {m.currency}\n🏬 {m.warehouse.name} | 🗓 {m.created_at.strftime('%d.%m.%Y %H:%M')}\n")
        await message.answer("\n".join(lines)[:3900] if rows else "Sizga tegishli kirim yoki chiqimlar hali mavjud emas.", parse_mode="HTML", reply_markup=PARTNER_HOME)
    finally:
        db.close()

@dp.message(F.text == "💳 Mening to‘lovlarim")
async def partner_my_payments(message: Message):
    db = SessionLocal()
    try:
        partner = db.query(Partner).filter(Partner.telegram_chat_id == str(message.from_user.id)).first()
        if not partner:
            await message.answer("Hamkor profilingiz topilmadi.")
            return
        rows = db.query(Payment).filter_by(partner_id=partner.id).order_by(Payment.created_at.desc()).limit(30).all()
        lines = ["💳 <b>SIZNING TO‘LOVLARINGIZ</b>", ""]
        for p in rows:
            direction = "Hamkorga berildi" if p.direction == "TO_PARTNER" else "Hamkordan olindi"
            lines.append(f"• {direction}: <b>{p.amount:,.2f} {p.currency}</b>\n🗓 {p.created_at.strftime('%d.%m.%Y %H:%M')}\nIzoh: {p.note or '-'}\n")
        await message.answer("\n".join(lines)[:3900] if rows else "Sizda hozircha to‘lovlar mavjud emas.", parse_mode="HTML", reply_markup=PARTNER_HOME)
    finally:
        db.close()

@dp.message(F.text == "📊 Mening qarzdorligim")
async def partner_my_balance(message: Message):
    db = SessionLocal()
    try:
        partner = db.query(Partner).filter(Partner.telegram_chat_id == str(message.from_user.id)).first()
        if not partner:
            await message.answer("Hamkor profilingiz topilmadi.")
            return
        balances = partner_balances(db, partner.id)
        lines = ["📊 <b>SIZNING HISOB-KITOBINGIZ</b>", ""]
        lines += [f"💰 {code}: <b>{amount:,.2f}</b>" for code, amount in balances.items()]
        lines.append("\n<i>Musbat summa — TelTorg sizga qarzdor; manfiy summa — siz TelTorg’ga qarzdorsiz.</i>")
        await message.answer("\n".join(lines), parse_mode="HTML", reply_markup=PARTNER_HOME)
    finally:
        db.close()

@dp.message(F.text == "📦 Mening mahsulotlarim")
async def partner_my_products(message: Message):
    db = SessionLocal()
    try:
        partner = db.query(Partner).filter(Partner.telegram_chat_id == str(message.from_user.id)).first()
        if not partner:
            await message.answer("Hamkor profilingiz topilmadi.")
            return
        rows = db.query(StockMovement).filter(StockMovement.partner_id == partner.id, StockMovement.movement_type.in_(("IN", "OUT"))).all()
        totals = {}
        for m in rows:
            key = (m.product.name, m.warehouse.name, m.product.unit)
            totals[key] = totals.get(key, Decimal("0")) + (m.quantity if m.movement_type == "IN" else -m.quantity)
        lines = ["📦 <b>SIZNING MAHSULOTLARINGIZ</b>", ""]
        for (name, warehouse, unit), qty in totals.items():
            if qty:
                lines.append(f"• <b>{name}</b>\n🏬 {warehouse}: {qty} {unit}\n")
        await message.answer("\n".join(lines)[:3900] if len(lines) > 2 else "Hozircha sizga tegishli mahsulot qoldig‘i yo‘q.", parse_mode="HTML", reply_markup=PARTNER_HOME)
    finally:
        db.close()

# PAYMENTS
@dp.message(F.text == "💳 To‘lovlar")
async def payment_start(message: Message, state: FSMContext):
    db=SessionLocal()
    try:
        partners=db.query(Partner).order_by(Partner.name).all()
        if not partners: await message.answer("Avval hamkor qo‘shing."); return
        await state.set_state(PaymentForm.partner)
        await message.answer("Hamkor ID raqamini tanlang:\n"+"\n".join(f"{p.id}. {p.name}" for p in partners),reply_markup=CANCEL)
    finally: db.close()

@dp.message(PaymentForm.partner)
async def payment_partner(message: Message,state:FSMContext):
    try: pid=int(message.text)
    except: await message.answer("Hamkor ID kiriting."); return
    db=SessionLocal()
    try:
        if not db.get(Partner,pid): await message.answer("Hamkor topilmadi."); return
    finally: db.close()
    await state.update_data(partner_id=pid); await state.set_state(PaymentForm.direction)
    await message.answer("Yo‘nalish: TO_PARTNER — hamkorga berdik; FROM_PARTNER — hamkordan oldik.")

@dp.message(PaymentForm.direction)
async def payment_direction(message:Message,state:FSMContext):
    d=(message.text or "").upper().strip()
    aliases={"1":"TO_PARTNER","BERDIK":"TO_PARTNER","TO_PARTNER":"TO_PARTNER","2":"FROM_PARTNER","OLDIK":"FROM_PARTNER","FROM_PARTNER":"FROM_PARTNER"}
    if d not in aliases: await message.answer("TO_PARTNER yoki FROM_PARTNER deb yuboring."); return
    await state.update_data(direction=aliases[d]); await state.set_state(PaymentForm.amount)
    await message.answer("To‘lov summasini kiriting:")

@dp.message(PaymentForm.amount)
async def payment_amount(message:Message,state:FSMContext):
    try: amount=parse_positive(message.text,"Summa")
    except ValueError as e: await message.answer(str(e)); return
    await state.update_data(amount=str(amount)); await state.set_state(PaymentForm.currency)
    await message.answer("Valyuta: UZS, USD yoki RUB")

@dp.message(PaymentForm.currency)
async def payment_currency(message:Message,state:FSMContext):
    c=(message.text or "").upper().strip()
    if c not in ("UZS","USD","RUB"): await message.answer("UZS, USD yoki RUB kiriting."); return
    await state.update_data(currency=c); await state.set_state(PaymentForm.note)
    await message.answer("Izoh yoki - :")

@dp.message(PaymentForm.note)
async def payment_note(message:Message,state:FSMContext):
    d=await state.get_data(); db=SessionLocal()
    try:
        db.add(Payment(partner_id=d["partner_id"],direction=d["direction"],amount=Decimal(d["amount"]),currency=d["currency"],note="" if (message.text or "").strip()=="-" else (message.text or "").strip()))
        audit(db,"payment_created",f'partner={d["partner_id"]}; amount={d["amount"]} {d["currency"]}; {d["direction"]}')
        db.commit(); await message.answer("✅ To‘lov saqlandi.",reply_markup=MENU)
    except Exception as e: db.rollback(); await message.answer(f"Xatolik: {e}",reply_markup=MENU)
    finally: db.close(); await state.clear()

# TRANSFERS
@dp.message(F.text == "🔄 Omborlararo o'tkazma")
async def transfer_start(message:Message,state:FSMContext):
    db=SessionLocal()
    try:
        products=db.query(Product).all(); warehouses=db.query(Warehouse).all()
        if not products or len(warehouses)<2: await message.answer("O‘tkazma uchun kamida bitta mahsulot va ikkita ombor kerak."); return
        await state.set_state(TransferForm.product)
        await message.answer("Mahsulot ID:\n"+"\n".join(f"{p.id}. {p.name}" for p in products),reply_markup=CANCEL)
    finally: db.close()

@dp.message(TransferForm.product)
async def transfer_product(message:Message,state:FSMContext):
    try: pid=int(message.text)
    except: await message.answer("Mahsulot ID kiriting."); return
    db=SessionLocal()
    try:
        if not db.get(Product,pid): await message.answer("Mahsulot topilmadi."); return
    finally: db.close()
    await state.update_data(product_id=pid); await state.set_state(TransferForm.source)
    await message.answer("Qaysi ombordan? Ombor ID raqamini kiriting:")

@dp.message(TransferForm.source)
async def transfer_source(message:Message,state:FSMContext):
    try: wid=int(message.text)
    except: await message.answer("Ombor ID kiriting."); return
    db=SessionLocal()
    try:
        if not db.get(Warehouse,wid): await message.answer("Ombor topilmadi."); return
    finally: db.close()
    await state.update_data(source=wid); await state.set_state(TransferForm.destination)
    await message.answer("Qaysi omborga? Boshqa ombor ID raqamini kiriting:")

@dp.message(TransferForm.destination)
async def transfer_destination(message:Message,state:FSMContext):
    try: wid=int(message.text)
    except: await message.answer("Ombor ID kiriting."); return
    d=await state.get_data()
    if wid==d["source"]: await message.answer("Manba va qabul qiluvchi ombor bir xil bo‘lmasin."); return
    db=SessionLocal()
    try:
        if not db.get(Warehouse,wid): await message.answer("Ombor topilmadi."); return
    finally: db.close()
    await state.update_data(destination=wid); await state.set_state(TransferForm.quantity)
    await message.answer("Ko‘chiriladigan miqdorni kiriting:")

@dp.message(TransferForm.quantity)
async def transfer_quantity(message:Message,state:FSMContext):
    try: qty=parse_positive(message.text)
    except ValueError as e: await message.answer(str(e)); return
    d=await state.get_data(); db=SessionLocal()
    try:
        locked_product = db.query(Product).filter(
            Product.id == d["product_id"]
        ).with_for_update().first()
        if not locked_product:
            await message.answer("Mahsulot topilmadi.", reply_markup=MENU)
            return
        available = stock_balance(db, d["product_id"], d["source"])
        if available < qty:
            await message.answer(
                f"Manba omborda yetarli qoldiq yo‘q. Mavjud: {available} {locked_product.unit}"
            )
            return
        db.add(StockMovement(product_id=d["product_id"],warehouse_id=d["source"],movement_type="TRANSFER_OUT",quantity=qty))
        db.add(StockMovement(product_id=d["product_id"],warehouse_id=d["destination"],movement_type="TRANSFER_IN",quantity=qty))
        audit(db,"stock_transfer",f'product={d["product_id"]}; qty={qty}; {d["source"]}->{d["destination"]}')
        db.commit()
        await state.clear()
        await message.answer("✅ Omborlararo o‘tkazma bajarildi.", reply_markup=MENU)
    except Exception as e:
        db.rollback()
        await state.clear()
        await message.answer(f"Xatolik: {e}", reply_markup=MENU)
    finally:
        db.close()

# STOCK AND REPORTS
@dp.message(F.text == "📦 Ombor qoldig‘i")
async def stock_report(message:Message):
    db=SessionLocal()
    try:
        products=db.query(Product).all(); warehouses=db.query(Warehouse).all(); lines=[]
        for w in warehouses:
            for p in products:
                q=stock_balance(db,p.id,w.id)
                if q: lines.append(f"{w.name} — {p.name}: {q} {p.unit}")
        await message.answer("📦 OMBOR QOLDIQLARI\n\n"+("\n".join(lines) if lines else "Qoldiq mavjud emas.")[:3900])
    finally: db.close()

@dp.message(F.text == "📊 Hisobot")
async def report(message:Message):
    db=SessionLocal()
    try:
        pcount=db.query(Product).count(); wcount=db.query(Warehouse).count(); hcount=db.query(Partner).count()
        in_count = db.query(StockMovement).filter(StockMovement.movement_type == "IN").count()
        out_count = db.query(StockMovement).filter(StockMovement.movement_type == "OUT").count()
        balances = partner_balances(db)
        await message.answer(
            "📊 UMUMIY HISOBOT\n\n"
            f"Mahsulot turlari: {pcount}\nOmborlar: {wcount}\nHamkorlar: {hcount}\n"
            f"Kirim operatsiyalari: {in_count}\nChiqim operatsiyalari: {out_count}\n\n"
            f"Hisob-kitob (musbat — TelTorg hamkorga qarzdor):\n"
            f"USD: {balances['USD']:.2f}\n"
            f"UZS: {balances['UZS']:.2f}\n"
            f"RUB: {balances['RUB']:.2f}"
        )
    finally: db.close()

@dp.message(F.text == "🌐 Web panel")
async def web_panel(message:Message):
    await message.answer("🌐 Web panel: https://tel-torg-production.up.railway.app")

@dp.message(F.text == "👥 Botdagi foydalanuvchilar")
async def bot_users_list(message: Message):
    if not is_admin_user(message.from_user.id):
        await message.answer("Bu bo‘lim faqat admin uchun.")
        return
    db = SessionLocal()
    try:
        total = db.query(BotUser).count()
        rows = db.query(BotUser).order_by(BotUser.last_seen_at.desc()).all()
        if not rows:
            await message.answer("Hozircha botda /start bosgan foydalanuvchilar yo‘q.")
            return
        lines = [f"👥 BOTDAGI FOYDALANUVCHILAR | Jami: {total}", ""]
        for u in rows:
            username = f"@{u.username}" if u.username else "username yo‘q"
            name = " ".join(x for x in [u.first_name, u.last_name] if x) or "Ism yo‘q"
            partner = db.query(Partner).filter(
                Partner.telegram_chat_id == str(u.telegram_id)
            ).first()
            status = f"✅ Hamkor: {partner.name}" if partner else "⏳ Hamkorga biriktirilmagan"
            lines.append(
                f"👤 {name} ({username})\n"
                f"🆔 ID: <code>{u.telegram_id}</code>\n"
                f"{status}\n"
                f"🕒 Oxirgi faollik: {u.last_seen_at.strftime('%d.%m.%Y %H:%M')}\n"
            )
        # Telegram xabar limiti 4096 belgi; ro‘yxatni bo‘lib yuboramiz.
        output = "\n".join(lines)
        await send_long_message(message, output, parse_mode="HTML")
    finally:
        db.close()



class AdminEditForm(StatesGroup):
    payload = State()


@dp.message(Command("editproduct"))
async def edit_product_start(message: Message, state: FSMContext):
    if not is_admin_user(message.from_user.id):
        await message.answer("Bu buyruq faqat admin uchun."); return
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Foydalanish: /editproduct ID"); return
    db = SessionLocal()
    try:
        obj = db.get(Product, int(parts[1]))
        if not obj:
            await message.answer("Mahsulot topilmadi."); return
        await state.clear()
        await state.update_data(edit_type="product", edit_id=obj.id)
        await state.set_state(AdminEditForm.payload)
        await message.answer(
            "Yangi ma'lumotlarni | bilan ajratib yuboring:\n"
            "SKU | Nomi | Birlik | Izoh (izoh yo‘q bo‘lsa -)\n"
            f"Hozirgi: {obj.sku} | {obj.name} | {obj.unit} | {obj.note or '-'}",
            reply_markup=CANCEL
        )
    finally: db.close()


@dp.message(Command("editwarehouse"))
async def edit_warehouse_start(message: Message, state: FSMContext):
    if not is_admin_user(message.from_user.id):
        await message.answer("Bu buyruq faqat admin uchun."); return
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Foydalanish: /editwarehouse ID"); return
    db = SessionLocal()
    try:
        obj = db.get(Warehouse, int(parts[1]))
        if not obj:
            await message.answer("Ombor topilmadi."); return
        await state.clear()
        await state.update_data(edit_type="warehouse", edit_id=obj.id)
        await state.set_state(AdminEditForm.payload)
        await message.answer(
            "Yangi ma'lumotlarni yuboring: Ombor nomi | Manzil/izoh (- bo‘sh)",
            reply_markup=CANCEL
        )
    finally: db.close()


@dp.message(Command("editpartner"))
async def edit_partner_start(message: Message, state: FSMContext):
    if not is_admin_user(message.from_user.id):
        await message.answer("Bu buyruq faqat admin uchun."); return
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Foydalanish: /editpartner ID"); return
    db = SessionLocal()
    try:
        obj = db.get(Partner, int(parts[1]))
        if not obj:
            await message.answer("Hamkor topilmadi."); return
        await state.clear()
        await state.update_data(edit_type="partner", edit_id=obj.id)
        await state.set_state(AdminEditForm.payload)
        await message.answer(
            "Yangi ma'lumotlarni yuboring: Hamkor nomi | Telefon (- bo‘sh) | Telegram ID (- bo‘sh)",
            reply_markup=CANCEL
        )
    finally: db.close()


@dp.message(AdminEditForm.payload)
async def admin_edit_save(message: Message, state: FSMContext):
    data = await state.get_data()
    fields = [x.strip() for x in (message.text or "").split("|")]
    db = SessionLocal()
    try:
        kind, obj_id = data.get("edit_type"), data.get("edit_id")
        if kind == "product":
            if len(fields) != 4 or not all(fields[:3]):
                await message.answer("4 ta maydon yuboring: SKU | Nomi | Birlik | Izoh"); return
            obj = db.get(Product, obj_id)
            if not obj: await message.answer("Mahsulot topilmadi."); return
            duplicate = db.query(Product).filter(Product.sku == fields[0], Product.id != obj_id).first()
            if duplicate: await message.answer("Bu SKU boshqa mahsulotda ishlatilgan."); return
            obj.sku, obj.name, obj.unit, obj.note = fields[0], fields[1], fields[2], "" if fields[3] == "-" else fields[3]
        elif kind == "warehouse":
            if len(fields) != 2 or not fields[0]:
                await message.answer("2 ta maydon yuboring: Nomi | Manzil"); return
            obj = db.get(Warehouse, obj_id)
            if not obj: await message.answer("Ombor topilmadi."); return
            duplicate = db.query(Warehouse).filter(Warehouse.name == fields[0], Warehouse.id != obj_id).first()
            if duplicate: await message.answer("Bunday ombor nomi mavjud."); return
            obj.name, obj.location = fields[0], "" if fields[1] == "-" else fields[1]
        elif kind == "partner":
            if len(fields) != 3 or not fields[0]:
                await message.answer("3 ta maydon yuboring: Nomi | Telefon | Telegram ID"); return
            chat_id = "" if fields[2] == "-" else fields[2]
            if chat_id and not chat_id.lstrip("-").isdigit():
                await message.answer("Telegram ID raqam bo‘lishi kerak."); return
            obj = db.get(Partner, obj_id)
            if not obj: await message.answer("Hamkor topilmadi."); return
            if chat_id and db.query(Partner).filter(Partner.telegram_chat_id == chat_id, Partner.id != obj_id).first():
                await message.answer("Bu Telegram ID boshqa hamkorga biriktirilgan."); return
            obj.name, obj.phone, obj.telegram_chat_id = fields[0], "" if fields[1] == "-" else fields[1], chat_id
        else:
            await message.answer("Tahrirlash holati topilmadi."); return
        audit(db, kind + "_updated", f"id={obj_id}")
        db.commit()
        await message.answer("✅ Ma'lumotlar yangilandi.", reply_markup=MENU)
        await state.clear()
    except Exception as exc:
        db.rollback()
        await message.answer(f"Saqlashda xatolik: {exc}")
    finally: db.close()


@dp.message(Command("reversemove"))
async def reverse_movement(message: Message):
    if not is_admin_user(message.from_user.id):
        await message.answer("Bu buyruq faqat admin uchun."); return
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Foydalanish: /reversemove ID (faqat IN/OUT operatsiyalari)"); return
    movement_id = int(parts[1])
    db = SessionLocal()
    try:
        original = db.get(StockMovement, movement_id)
        if not original or original.movement_type not in ("IN", "OUT"):
            await message.answer("Kirim/chiqim operatsiyasi topilmadi. Omborlararo transferni bu buyruq bilan bekor qilib bo‘lmaydi."); return
        marker = f"[REVERSAL_OF_MOVEMENT:{movement_id}]"
        if db.query(StockMovement.id).filter(StockMovement.note.like(f"%{marker}%")).first():
            await message.answer("Bu operatsiya avval bekor qilingan."); return
        product = db.query(Product).filter(Product.id == original.product_id).with_for_update().first()
        reverse_type = "OUT" if original.movement_type == "IN" else "IN"
        if reverse_type == "OUT":
            available = stock_balance(db, original.product_id, original.warehouse_id)
            if available < original.quantity:
                await message.answer(f"Bekor qilish mumkin emas: omborda {available} {product.unit if product else ''} qoldi."); return
        reversal = StockMovement(
            product_id=original.product_id, warehouse_id=original.warehouse_id,
            partner_id=original.partner_id, movement_type=reverse_type,
            quantity=original.quantity, unit_price=original.unit_price,
            currency=original.currency, note=f"{marker} Asl operatsiya #{movement_id} bekor qilindi"
        )
        db.add(reversal)
        audit(db, "stock_movement_reversed", f"original={movement_id}; reversal={reverse_type}")
        db.commit()
        await message.answer(f"✅ #{movement_id} operatsiya qarama-qarshi {reverse_type} yozuvi bilan bekor qilindi.")
    except Exception as exc:
        db.rollback()
        await message.answer(f"Bekor qilishda xatolik: {exc}")
    finally: db.close()


@dp.message(Command("reversepayment"))
async def reverse_payment(message: Message):
    if not is_admin_user(message.from_user.id):
        await message.answer("Bu buyruq faqat admin uchun."); return
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Foydalanish: /reversepayment ID"); return
    payment_id = int(parts[1])
    db = SessionLocal()
    try:
        original = db.get(Payment, payment_id)
        if not original:
            await message.answer("To‘lov topilmadi."); return
        marker = f"[REVERSAL_OF_PAYMENT:{payment_id}]"
        if db.query(Payment.id).filter(Payment.note.like(f"%{marker}%")).first():
            await message.answer("Bu to‘lov avval bekor qilingan."); return
        reverse_direction = "FROM_PARTNER" if original.direction == "TO_PARTNER" else "TO_PARTNER"
        db.add(Payment(
            partner_id=original.partner_id, direction=reverse_direction,
            amount=original.amount, currency=original.currency,
            note=f"{marker} Asl to‘lov #{payment_id} bekor qilindi"
        ))
        audit(db, "payment_reversed", f"original={payment_id}; reversal={reverse_direction}")
        db.commit()
        await message.answer(f"✅ #{payment_id} to‘lov qarama-qarshi yozuv bilan bekor qilindi.")
    except Exception as exc:
        db.rollback()
        await message.answer(f"Bekor qilishda xatolik: {exc}")
    finally: db.close()


@dp.message()
async def fallback(message:Message):
    if is_admin_user(message.from_user.id):
        await message.answer("Kerakli bo‘limni menyudan tanlang yoki /menu buyrug‘ini yuboring.", reply_markup=MENU)
    elif find_partner_by_chat_id(message.from_user.id):
        await message.answer("Kerakli bo‘limni shaxsiy hamkor menyusidan tanlang.", reply_markup=PARTNER_HOME)
    else:
        await message.answer("Kirishga ruxsat yo‘q. Admin bilan bog‘laning.")


async def main():
    global bot
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN kiritilmagan")
    Base.metadata.create_all(bind=engine)
    migrate_telegram_id_column()
    migrate_partner_notification_column()
    bot = Bot(token=settings.telegram_bot_token)
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())