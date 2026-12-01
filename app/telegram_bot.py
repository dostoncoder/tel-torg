import asyncio
from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import Message
from .config import settings

async def main():
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN .env faylida kiritilmagan")
    bot = Bot(settings.telegram_bot_token)
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def start(message: Message):
        await message.answer(
            "Assalomu alaykum! Tel Torg xabarnoma botiga xush kelibsiz.\n"
            "Hamkor xabarnomalarini olish uchun administratorga Telegram profilingizni bog‘lashini ayting."
        )

    @dp.message()
    async def help_message(message: Message):
        await message.answer("Bu bot Tel Torg tizimidan xabarnomalar yuborish uchun ishlaydi.")

    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
