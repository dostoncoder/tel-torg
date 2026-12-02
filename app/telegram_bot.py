

import asyncio

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton

from .config import settings
from .db import SessionLocal
from .models import Product


class ProductForm(StatesGroup):
    sku = State()
    name = State()
    unit = State()
    note = State()


menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="📦 Mahsulotlar"), KeyboardButton(text="🏬 Omborlar")],
        [KeyboardButton(text="🤝 Hamkorlar"), KeyboardButton(text="💳 To‘lovlar")],
        [KeyboardButton(text="📥 Kirim"), KeyboardButton(text="📤 Chiqim")],
        [KeyboardButton(text="🔄 Omborlararo o'tkazma"), KeyboardButton(text="📊 Hisobot")],
        [KeyboardButton(text="🌐 Web panel")],
    ],
    resize_keyboard=True
)

product_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="➕ Mahsulot qo‘shish")],
        [KeyboardButton(text="📋 Mahsulotlar ro‘yxati")],
        [KeyboardButton(text="🔎 Mahsulot qidirish")],
        [KeyboardButton(text="⬅️ Bosh menyu")],
    ],
    resize_keyboard=True
)

dp = Dispatcher()


@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "Assalomu alaykum! Tel Torg boshqaruv botiga xush kelibsiz.",
        reply_markup=menu
    )


@dp.message(F.text == "📦 Mahsulotlar")
async def products_menu(message: Message):
    await message.answer("Mahsulotlar bo‘limi:", reply_markup=product_menu)


@dp.message(F.text == "⬅️ Bosh menyu")
async def back_menu(message: Message):
    await message.answer("Bosh menyu:", reply_markup=menu)


@dp.message(F.text == "➕ Mahsulot qo‘shish")
async def add_product(message: Message, state: FSMContext):
    await state.set_state(ProductForm.sku)
    await message.answer("Mahsulot kodini (SKU) kiriting:")


@dp.message(ProductForm.sku)
async def product_sku(message: Message, state: FSMContext):
    sku = message.text.strip()

    db = SessionLocal()
    try:
        exists = db.query(Product).filter(Product.sku == sku).first()
    finally:
        db.close()

    if exists:
        await message.answer("Bu mahsulot kodi mavjud. Boshqa kod kiriting:")
        return

    await state.update_data(sku=sku)
    await state.set_state(ProductForm.name)
    await message.answer("Mahsulot nomini kiriting:")


@dp.message(ProductForm.name)
async def product_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text.strip())
    await state.set_state(ProductForm.unit)
    await message.answer("O‘lchov birligini kiriting (dona, kg, litr va hokazo):")


@dp.message(ProductForm.unit)
async def product_unit(message: Message, state: FSMContext):
    await state.update_data(unit=message.text.strip())
    await state.set_state(ProductForm.note)
    await message.answer("Izoh kiriting. Izoh bo‘lmasa - belgisi yuboring:")


@dp.message(ProductForm.note)
async def product_note(message: Message, state: FSMContext):
    data = await state.get_data()
    note = "" if message.text.strip() == "-" else message.text.strip()

    db = SessionLocal()
    try:
        product = Product(
            sku=data["sku"],
            name=data["name"],
            unit=data["unit"],
            note=note
        )
        db.add(product)
        db.commit()
        await message.answer(
            f"✅ Mahsulot saqlandi!\n\n"
            f"Kod: {data['sku']}\n"
            f"Nomi: {data['name']}\n"
            f"O‘lchov: {data['unit']}",
            reply_markup=product_menu
        )
    except Exception as e:
        db.rollback()
        await message.answer(f"Xatolik: {e}")
    finally:
        db.close()
        await state.clear()


@dp.message(F.text == "📋 Mahsulotlar ro‘yxati")
async def product_list(message: Message):
    db = SessionLocal()
    try:
        products = db.query(Product).order_by(Product.id.desc()).limit(30).all()

        if not products:
            await message.answer("Hozircha mahsulotlar mavjud emas.")
            return

        text = "📋 MAHSULOTLAR RO‘YXATI:\n\n"
        for p in products:
            text += f"🔹 {p.name}\nKod: {p.sku}\nO‘lchov: {p.unit}\n\n"

        await message.answer(text)
    finally:
        db.close()


@dp.message(F.text == "🔎 Mahsulot qidirish")
async def search_product(message: Message, state: FSMContext):
    await state.set_state("search_product")
    await message.answer("Mahsulot nomi yoki kodini kiriting:")


@dp.message(F.state == "search_product")
async def search_result(message: Message, state: FSMContext):
    query = message.text.strip()

    db = SessionLocal()
    try:
        products = db.query(Product).filter(
            (Product.name.ilike(f"%{query}%")) |
            (Product.sku.ilike(f"%{query}%"))
        ).limit(20).all()

        if not products:
            await message.answer("Mahsulot topilmadi.")
        else:
            for p in products:
                await message.answer(
                    f"📦 {p.name}\nKod: {p.sku}\nO‘lchov: {p.unit}\nIzoh: {p.note or '-'}"
                )
    finally:
        db.close()
        await state.clear()


@dp.message(F.text == "🌐 Web panel")
async def web_panel(message: Message):
    await message.answer("Web panel: https://tel-torg-production.up.railway.app")


@dp.message()
async def other_messages(message: Message):
    await message.answer(
        "Kerakli bo‘limni menyudan tanlang.",
        reply_markup=menu
    )


async def main():
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN kiritilmagan")

    bot = Bot(token=settings.telegram_bot_token)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
