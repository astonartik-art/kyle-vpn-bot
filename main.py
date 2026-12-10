
import asyncio
import os
import aiosqlite

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    BotCommand
)

TOKEN = os.getenv("BOT_TOKEN")
DB_NAME = "kyle_vpn.db"

bot = Bot(token=TOKEN) if TOKEN else None
dp = Dispatcher()


def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛒 Купить VPN", callback_data="shop")],
        [InlineKeyboardButton(text="👤 Личный кабинет", callback_data="profile")],
        [InlineKeyboardButton(text="🌍 Мои подключения", callback_data="connection")],
        [InlineKeyboardButton(text="🆘 Поддержка", callback_data="help")]
    ])


async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                tg_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()


async def save_user(user):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO users (tg_id, username, first_name)
            VALUES (?, ?, ?)
        """, (user.id, user.username, user.first_name))
        await db.commit()


@dp.message(CommandStart())
async def start(message: Message):
    await save_user(message.from_user)
    await message.answer(
        "🛡 <b>Добро пожаловать в KYLE VPN!</b>\n\n"
        "Твой личный VPN-сервис.\n"
        "Покупай подписку и управляй подключением прямо здесь.\n\n"
        "Выбери нужный раздел:",
        reply_markup=main_menu(),
        parse_mode="HTML"
    )


@dp.message(Command("shop"))
@dp.callback_query(F.data == "shop")
async def shop(event):
    text = (
        "🛒 <b>Магазин KYLE VPN</b>\n\n"
        "Скоро здесь появятся тарифы на 1, 3, 6 и 12 месяцев.\n\n"
        "Автоматическую оплату подключим следующим этапом."
    )
    if isinstance(event, Message):
        await event.answer(text, reply_markup=main_menu(), parse_mode="HTML")
    else:
        await event.message.edit_text(text, reply_markup=main_menu(), parse_mode="HTML")


@dp.message(Command("profile"))
@dp.callback_query(F.data == "profile")
async def profile(event):
    user = event.from_user
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT created_at FROM users WHERE tg_id = ?",
            (user.id,)
        )
        row = await cursor.fetchone()

    registered = row[0] if row else "Неизвестно"
    text = (
        "👤 <b>Личный кабинет</b>\n\n"
        f"Имя: {user.first_name}\n"
        f"Telegram ID: <code>{user.id}</code>\n"
        f"Регистрация: {registered}\n\n"
        "Подписка: пока не активна"
    )

    if isinstance(event, Message):
        await event.answer(text, reply_markup=main_menu(), parse_mode="HTML")
    else:
        await event.message.edit_text(text, reply_markup=main_menu(), parse_mode="HTML")


@dp.callback_query(F.data == "connection")
async def connection(callback: CallbackQuery):
    await callback.message.edit_text(
        "🌍 <b>Мои подключения</b>\n\n"
        "У тебя пока нет активной VPN-подписки.\n"
        "После покупки здесь появится конфигурация подключения.",
        reply_markup=main_menu(),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.message(Command("help"))
@dp.callback_query(F.data == "help")
async def help_handler(event):
    text = (
        "🆘 <b>Поддержка KYLE VPN</b>\n\n"
        "Если возникнут вопросы по оплате или подключению, "
        "напиши в службу поддержки.\n\n"
        "Контакт поддержки добавим перед запуском."
    )
    if isinstance(event, Message):
        await event.answer(text, reply_markup=main_menu(), parse_mode="HTML")
    else:
        await event.message.edit_text(text, reply_markup=main_menu(), parse_mode="HTML")


async def main():
    if not TOKEN:
        raise RuntimeError("Не задана переменная BOT_TOKEN в Railway")

    await init_db()

    await bot.set_my_commands([
        BotCommand(command="start", description="Главное меню"),
        BotCommand(command="shop", description="Купить VPN"),
        BotCommand(command="profile", description="Личный кабинет"),
        BotCommand(command="help", description="Поддержка")
    ])

    print("KYLE VPN запущен!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
