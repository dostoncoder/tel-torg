import asyncio

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (
    Message,
    ReplyKeyboardMarkup,
    KeyboardButton,
)
from .config import settings


async def main():
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN kiritilmagan")

    bot = Bot(token=settings.telegram_bot_token)
    dp = Dispatcher()

    menu = ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="📦 Mahsulotlar"),
                KeyboardButton(text="🏬 Omborlar"),
            ],
            [
                KeyboardButton(text="🤝 Hamkorlar"),
                KeyboardButton(text="💳 To‘lovlar"),
            ],
            [
                KeyboardButton(text="📥 Kirim"),
                KeyboardButton(text="📤 Chiqim"),
            ],
            [
                KeyboardButton(text="🔄 Omborlararo o'tkazma"),
                KeyboardButton(text="📊 Hisobot"),
            ],
            [
                KeyboardButton(text="🌐 Web panel"),
            ],
        ],
        resize_keyboard=True,
    )

    @dp.message(CommandStart())
    async def start(message: Message):
        await message.answer(
            "Assalomu alaykum! Tel Torg boshqaruv botiga xush kelibsiz.\n\n"
            "Kerakli bo‘limni tanlang:",
            reply_markup=menu,
        )

    @dp.message(F.text == "🌐 Web panel")
    async def web_panel(message: Message):
        await message.answer(
            "Web panel: https://tel-torg-production.up.railway.app"
        )

    @dp.message()
    async def other_messages(message: Message):
        await message.answer(
            "Bo‘lim tanlandi. Bu bo‘limning funksiyalarini keyingi bosqichda ulaymiz.",
            reply_markup=menu,
        )

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
