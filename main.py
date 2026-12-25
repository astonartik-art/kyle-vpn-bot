
import asyncio
import os
import sqlite3
import secrets
import aiosqlite
import aiohttp
import asyncssh
from aiohttp import web
import json
import base64
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
import uuid
import hmac
import hashlib
from urllib.parse import quote, urlencode

from datetime import datetime, timedelta, timezone
from html import escape

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    BotCommand,
    LabeledPrice,
    PreCheckoutQuery,
    WebAppInfo,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove
)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = os.getenv("ADMIN_ID")
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
PUBLIC_BASE_URL = (os.getenv("PUBLIC_BASE_URL") or (f"https://{os.getenv('RAILWAY_PUBLIC_DOMAIN')}" if os.getenv("RAILWAY_PUBLIC_DOMAIN") else "")).strip().rstrip("/")
MINIAPP_API_SECRET = os.getenv("MINIAPP_API_SECRET", "")
DATA_DIR = "/app/data"
DB_NAME = os.path.join(DATA_DIR, "kyle_vpn.db")
LEGACY_DB_NAME = os.path.join(os.getcwd(), "kyle_vpn.db")
REFERRAL_REWARD_RUBLES = 10

bot = Bot(token=TOKEN) if TOKEN else None
dp = Dispatcher()

# Active support category per user while they compose a support request.
SUPPORT_SESSIONS = {}
# Short-lived input state for bonus transfers.
BONUS_TRANSFER_SESSIONS = {}

TRIAL_HOURS = 24

TARIFFS = {
    "1": {"name": "STANDARD · 1 месяц", "price": 99, "stars": 59, "days": 30},
    "2": {"name": "COMFORT · 2 месяца", "price": 279, "stars": 125, "days": 60},
    "3": {"name": "OPTIMUM · 3 месяца", "price": 399, "stars": 179, "days": 90},
    "4": {"name": "PLUS · 4 месяца", "price": 499, "stars": 224, "days": 120},
    "5": {"name": "ADVANCED · 5 месяцев", "price": 599, "stars": 269, "days": 150},
    "6": {"name": "PREMIUM · 6 месяцев", "price": 699, "stars": 314, "days": 180},
    "7": {"name": "EXPERT · 7 месяцев", "price": 799, "stars": 359, "days": 210},
    "8": {"name": "PRO · 8 месяцев", "price": 899, "stars": 404, "days": 240},
    "9": {"name": "VIP · 9 месяцев", "price": 949, "stars": 427, "days": 270},
    "10": {"name": "MAX · 10 месяцев", "price": 1049, "stars": 472, "days": 300},
    "12": {"name": "ULTRA · 12 месяцев", "price": 1199, "stars": 539, "days": 365},
    "15": {"name": "LEGEND · 15 месяцев", "price": 1399, "stars": 629, "days": 450},
    "18": {"name": "ELITE · 18 месяцев", "price": 1599, "stars": 719, "days": 540},
    "24": {"name": "INFINITY · 24 месяца", "price": 1999, "stars": 899, "days": 720},
}


def persistent_bottom_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="▶️ Start"), KeyboardButton(text="🆘 Поддержка")]
        ],
        resize_keyboard=True,
        is_persistent=True
    )


def navigation_menu(back_callback="home", back_text="⬅️ Назад", extra_rows=None):
    rows = list(extra_rows or [])
    rows.append([
        InlineKeyboardButton(text=back_text, callback_data=back_callback),
        InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_menu():
    # Premium compact layout; Telegram controls the actual button styling.
    rows = [
        [
            InlineKeyboardButton(text="🎄 Тарифы", callback_data="shop"),
            InlineKeyboardButton(text="🎁 Подарки", callback_data="gifts_bonus")
        ],
        [
            InlineKeyboardButton(text="👤 Профиль", callback_data="profile"),
            InlineKeyboardButton(text="❄️ Подключение", callback_data="connection")
        ],
        [
            InlineKeyboardButton(text="▶️ Start", callback_data="start_button"),
            InlineKeyboardButton(text="💬 Поддержка", callback_data="help")
        ],
    ]
    if WEBAPP_URL:
        rows.insert(0, [
            InlineKeyboardButton(
                text="✨ Открыть KYLE VPN",
                web_app=WebAppInfo(url=WEBAPP_URL)
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_main_menu(chat_id, text):
    # Send the main menu and its inline buttons together in one API call.
    # Do not attach ReplyKeyboardRemove here: Telegram cannot show a reply
    # keyboard removal and an inline keyboard on the same message.
    return await bot.send_message(
        chat_id,
        text,
        reply_markup=main_menu(),
        parse_mode="HTML"
    )


def main_menu_text():
    lines = [
        "🎄 <b>НОВОГОДНЕЕ НАСТРОЕНИЕ</b>",
        "<b>ＫＹＬＥ  ＶＰＮ</b>",
        "<b>PREMIUM VPN SERVICE · WINTER EDITION</b>",
        "",
        "✧ ━━━━━━━ ❄️ ━━━━━━━ ✧",
        "<b>ТВОЯ СВОБОДА В ИНТЕРНЕТЕ</b>",
        "Встречай новый год на своей волне.",
        "✧ ━━━━━━━ 🎄 ━━━━━━━ ✧",
        "",
        "<b>✦ ПРЕИМУЩЕСТВА KYLE VPN</b>",
        "│ 🎁  24 часа пробного доступа",
        "│ 🪙  +10 ₽ за приглашённого друга",
        "│ 💸  5% кэшбэка за покупку тарифа",
        "│ 🎁  Возможность подарить VPN",
        "│ 🎡  Колесо фортуны",
        "│ 🔐  Защищённое подключение",
        "│ ⚡  Высокая скорость",
        "│ 📶  Стабильное соединение",
        "│ 💎  Премиальное качество",
        "",
        "✧ ━━━━━━━━━━━━━ ✧",
        "<b>ВЫБИРАЙ СВОЙ РАЗДЕЛ</b>",
        "Пусть новый год начнётся с комфортного подключения.",
        "Нажми на нужную кнопку ниже  <b>↓</b>  ❄️"
    ]
    return chr(10).join(lines)


def tariff_price_html(tariff):
    return '<b>' + str(tariff['price']) + ' ₽</b>'

def tariff_checkout_price_html(tariff):
    if tariff['price'] == 99:
        return '<s>149 ₽</s> <b>99 ₽</b>'
    if tariff['price'] == 399:
        return '<s>599 ₽</s> <b>399 ₽</b>'
    return tariff_price_html(tariff)

def tariff_button_price(tariff):
    price = str(tariff['price']) + '₽'
    stickers = {
        279: ' 🎯',
        499: ' 🚀',
        599: ' ⭐',
        699: ' 👑',
        799: ' 💠',
        899: ' ⚡',
        949: ' 🏆',
        1049: ' 💫',
        1199: ' 💎',
        1399: ' 🥇',
        1599: ' 🌟',
        1999: ' ♾️',
    }
    if tariff['price'] == 99:
        return price + ' 🏷️'
    if tariff['price'] == 399:
        return price + ' 🔥'
    return price + stickers.get(tariff['price'], '')

def shop_menu():
    short_names = {
        "STANDARD": "STD",
        "COMFORT": "COMF",
        "OPTIMUM": "OPT",
        "PLUS": "PLUS",
        "ADVANCED": "ADV",
        "PREMIUM": "PREM",
        "EXPERT": "EXP",
        "PRO": "PRO",
        "VIP": "VIP",
        "MAX": "MAX",
        "ULTRA": "ULTRA",
        "LEGEND": "LEG",
        "ELITE": "ELITE",
        "INFINITY": "INF",
    }
    rows = []
    tariff_buttons = []
    for key, tariff in TARIFFS.items():
        name = tariff["name"].split(" · ")[0]
        label = short_names.get(name, name[:5].upper())
        tariff_buttons.append(
            InlineKeyboardButton(
                text=f"{label} · {key}м · {tariff_button_price(tariff)}",
                callback_data=f"buy_{key}"
            )
        )
    for index in range(0, len(tariff_buttons), 2):
        rows.append(tariff_buttons[index:index + 2])
    rows.append([
        InlineKeyboardButton(text="⬅️ Назад", callback_data="home"),
        InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)

async def init_db():
    # Keep SQLite data on the Railway Volume. On first startup, safely
    # copy the existing database into the mounted directory if present.
    os.makedirs(DATA_DIR, exist_ok=True)

    if (
        not os.path.exists(DB_NAME)
        and os.path.exists(LEGACY_DB_NAME)
        and os.path.realpath(LEGACY_DB_NAME) != os.path.realpath(DB_NAME)
    ):
        with sqlite3.connect(LEGACY_DB_NAME) as source_db:
            with sqlite3.connect(DB_NAME) as target_db:
                source_db.backup(target_db)
        print("Existing KYLE VPN database copied to persistent Volume.")

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                tg_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                trial_used INTEGER DEFAULT 0,
                subscription_until TEXT,
                balance INTEGER DEFAULT 0,
                referred_by INTEGER
            )
        """)

        # Добавляем новые поля, если база уже существовала
        cursor = await db.execute("PRAGMA table_info(users)")
        columns = [row[1] for row in await cursor.fetchall()]

        if "balance" not in columns:
            await db.execute(
                "ALTER TABLE users ADD COLUMN balance INTEGER DEFAULT 0"
            )

        if "referred_by" not in columns:
            await db.execute(
                "ALTER TABLE users ADD COLUMN referred_by INTEGER"
            )

        # Existing users already received the persistent bottom keyboard.
        # New users get it once, on their first /start.
        if "bottom_keyboard_installed" not in columns:
            await db.execute(
                "ALTER TABLE users ADD COLUMN bottom_keyboard_installed INTEGER DEFAULT 0"
            )
            await db.execute(
                "UPDATE users SET bottom_keyboard_installed = 1"
            )

        if "vpn_disabled" not in columns:
            await db.execute(
                "ALTER TABLE users ADD COLUMN vpn_disabled INTEGER DEFAULT 0"
            )

        await db.execute("""
            CREATE TABLE IF NOT EXISTS subscription_reminders (
                tg_id INTEGER NOT NULL,
                subscription_until TEXT NOT NULL,
                reminder_type TEXT NOT NULL,
                sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (tg_id, subscription_until, reminder_type)
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS renewal_authorizations (
                tg_id INTEGER PRIMARY KEY,
                authorized_until TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS promo_codes (
                code TEXT PRIMARY KEY,
                days INTEGER NOT NULL,
                max_uses INTEGER NOT NULL,
                uses_count INTEGER NOT NULL DEFAULT 0,
                expires_at TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                created_by INTEGER
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS promo_redemptions (
                code TEXT NOT NULL,
                tg_id INTEGER NOT NULL,
                redeemed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (code, tg_id)
            )
        """)

        redemption_columns = await db.execute("PRAGMA table_info(promo_redemptions)")
        redemption_column_names = {row[1] for row in await redemption_columns.fetchall()}
        if "revoked_at" not in redemption_column_names:
            await db.execute("ALTER TABLE promo_redemptions ADD COLUMN revoked_at TEXT")

        await db.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                payload TEXT PRIMARY KEY,
                tg_id INTEGER NOT NULL,
                tariff_key TEXT NOT NULL,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                charge_id TEXT UNIQUE,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                paid_at TEXT
            )
        """)

        payment_columns_cursor = await db.execute("PRAGMA table_info(payments)")
        payment_columns = {row[1] for row in await payment_columns_cursor.fetchall()}
        if "order_type" not in payment_columns:
            await db.execute("ALTER TABLE payments ADD COLUMN order_type TEXT NOT NULL DEFAULT 'subscription'")
        if "cancel_token" not in payment_columns:
            await db.execute("ALTER TABLE payments ADD COLUMN cancel_token TEXT")
        if "invoice_message_id" not in payment_columns:
            await db.execute("ALTER TABLE payments ADD COLUMN invoice_message_id INTEGER")

        await db.execute("""
            CREATE TABLE IF NOT EXISTS manual_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                tariff_key TEXT NOT NULL,
                amount INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'awaiting_payment',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                reported_at TEXT,
                confirmed_at TEXT
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS gift_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                buyer_tg_id INTEGER NOT NULL,
                tariff_key TEXT NOT NULL,
                amount INTEGER NOT NULL,
                payment_method TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending_payment',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                expires_at TEXT,
                redeemed_by INTEGER,
                redeemed_at TEXT
            )
        """)

        manual_columns_cursor = await db.execute("PRAGMA table_info(manual_orders)")
        manual_columns = {row[1] for row in await manual_columns_cursor.fetchall()}
        if "order_type" not in manual_columns:
            await db.execute("ALTER TABLE manual_orders ADD COLUMN order_type TEXT NOT NULL DEFAULT 'subscription'")
        if "gift_order_id" not in manual_columns:
            await db.execute("ALTER TABLE manual_orders ADD COLUMN gift_order_id INTEGER")

        await db.execute("""
            CREATE TABLE IF NOT EXISTS bonus_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                amount INTEGER NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS referral_purchase_rewards (
                invitee_tg_id INTEGER PRIMARY KEY,
                referrer_tg_id INTEGER NOT NULL,
                amount INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cashback_rewards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_type TEXT NOT NULL,
                source_id TEXT NOT NULL,
                tg_id INTEGER NOT NULL,
                purchase_amount INTEGER NOT NULL,
                cashback_amount INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(source_type, source_id)
            )
        """)
        # Не выдаём новую награду за друзей, которые оплатили подписку до запуска реферальной программы 2.0.
        await db.execute("""
            INSERT OR IGNORE INTO referral_purchase_rewards
                (invitee_tg_id, referrer_tg_id, amount)
            SELECT u.tg_id, u.referred_by, 0
            FROM users u
            WHERE u.referred_by IS NOT NULL
              AND (
                  EXISTS (
                      SELECT 1 FROM payments p
                      WHERE p.tg_id = u.tg_id AND p.status = 'paid'
                  )
                  OR EXISTS (
                      SELECT 1 FROM manual_orders mo
                      WHERE mo.tg_id = u.tg_id
                        AND mo.status = 'paid'
                        AND mo.order_type = 'subscription'
                  )
              )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS bonus_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                tariff_key TEXT NOT NULL,
                amount INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'processing',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                completed_at TEXT
            )
        """)
        bonus_order_columns_cursor = await db.execute("PRAGMA table_info(bonus_orders)")
        bonus_order_columns = {row[1] for row in await bonus_order_columns_cursor.fetchall()}
        if "source_message_id" not in bonus_order_columns:
            await db.execute("ALTER TABLE bonus_orders ADD COLUMN source_message_id INTEGER")
        # Один экран может быть переиспользован для разных тарифов.
        # Защищаем от повтора только сочетание пользователь + экран + тариф.
        await db.execute("DROP INDEX IF EXISTS idx_bonus_orders_source_message")
        await db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_bonus_orders_source_message_tariff "
            "ON bonus_orders(tg_id, source_message_id, tariff_key) "
            "WHERE source_message_id IS NOT NULL"
        )
        await db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_bonus_orders_one_processing "
            "ON bonus_orders(tg_id) WHERE status = 'processing'"
        )
        await db.execute("""
            CREATE TABLE IF NOT EXISTS wheel_spins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                spin_type TEXT NOT NULL,
                prize INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_wheel_spins_user_type ON wheel_spins(tg_id, spin_type, id)"
        )
        await db.execute("""
            CREATE TABLE IF NOT EXISTS daily_bonus_claims (
                tg_id INTEGER PRIMARY KEY,
                last_claim_date TEXT NOT NULL,
                streak INTEGER NOT NULL DEFAULT 1
            )
        """)

        # IDs of bot messages are persisted so /start can clean old screens,
        # including after a Railway restart.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS bot_messages_to_cleanup (
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (chat_id, message_id)
            )
        """)

        await db.commit()


async def register_user(user, referrer_id=None):
    """Регистрирует нового пользователя и начисляет бонус пригласившему."""

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("BEGIN IMMEDIATE")

        referrer_exists = False

        if referrer_id and referrer_id != user.id:
            cursor = await db.execute(
                "SELECT tg_id FROM users WHERE tg_id = ?",
                (referrer_id,)
            )
            referrer_exists = await cursor.fetchone() is not None

        referred_by = referrer_id if referrer_exists else None

        cursor = await db.execute("""
            INSERT OR IGNORE INTO users
                (tg_id, username, first_name, referred_by)
            VALUES (?, ?, ?, ?)
        """, (
            user.id,
            user.username,
            user.first_name,
            referred_by
        ))

        is_new = cursor.rowcount == 1
        rewarded = False

        if is_new and referrer_exists:
            await db.execute(
                "UPDATE users SET balance = COALESCE(balance, 0) + ? WHERE tg_id = ?",
                (REFERRAL_REWARD_RUBLES, referrer_id)
            )
            await db.execute(
                "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
                (referrer_id, REFERRAL_REWARD_RUBLES, "Приглашение нового пользователя")
            )
            rewarded = True

        await db.commit()

    if rewarded:
        try:
            inviter = await get_user(referrer_id)
            current_balance = int(inviter["balance"] or 0) if inviter else REFERRAL_REWARD_RUBLES
            await bot.send_message(
                referrer_id,
                "🎉 <b>Бонус за приглашение начислен!</b>\n"
                f"➕ На баланс добавлено: <b>+{REFERRAL_REWARD_RUBLES} ₽</b>\n"
                f"💰 Твой баланс: <b>{current_balance} ₽</b>\n\n"
                "Бонус можно потратить на покупку VPN-тарифа.",
                parse_mode="HTML"
            )
        except Exception as exc:
            print(f"Referral reward notification failed for {referrer_id}: {str(exc)[:200]}")

    return rewarded


async def award_cashback(db, tg_id, purchase_amount, source_type, source_id):
    """Начисляет 5% кэшбэка за денежную покупку подписки, не допуская повторов."""
    purchase_amount = int(purchase_amount or 0)
    cashback_amount = (purchase_amount * 5 + 50) // 100
    if purchase_amount <= 0 or cashback_amount <= 0:
        return None

    cursor = await db.execute(
        """
        INSERT OR IGNORE INTO cashback_rewards
            (source_type, source_id, tg_id, purchase_amount, cashback_amount)
        VALUES (?, ?, ?, ?, ?)
        """,
        (source_type, str(source_id), tg_id, purchase_amount, cashback_amount)
    )
    if cursor.rowcount != 1:
        return None

    await db.execute(
        "UPDATE users SET balance = COALESCE(balance, 0) + ? WHERE tg_id = ?",
        (cashback_amount, tg_id)
    )
    await db.execute(
        "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
        (tg_id, cashback_amount, f"Кэшбэк 5% за покупку подписки #{source_id}")
    )
    cursor = await db.execute("SELECT balance FROM users WHERE tg_id = ?", (tg_id,))
    row = await cursor.fetchone()
    return cashback_amount, int(row[0] or 0) if row else cashback_amount


async def notify_cashback(tg_id, cashback_amount, balance):
    try:
        await bot.send_message(
            tg_id,
            "💸 <b>ТЕБЕ НАЧИСЛЕН КЭШБЭК KYLE VPN!</b>\n"
            f"🎁 Возвращено на бонусный баланс: <b>+{cashback_amount} ₽</b>\n"
            f"💰 Твой бонусный баланс: <b>{balance} ₽</b>\n\n"
            "Используй бонусы при следующей покупке подписки!",
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Cashback notification failed for {tg_id}: {str(exc)[:180]}")


async def award_referral_purchase_bonus(db, invitee_tg_id):
    """Начисляет пригласившему +20 ₽ за первую подтверждённую денежную покупку друга."""
    cursor = await db.execute(
        "SELECT referred_by FROM users WHERE tg_id = ?",
        (invitee_tg_id,)
    )
    row = await cursor.fetchone()
    referrer_id = row[0] if row else None
    if not referrer_id or referrer_id == invitee_tg_id:
        return None

    reward = 20
    cursor = await db.execute(
        """
        INSERT OR IGNORE INTO referral_purchase_rewards
            (invitee_tg_id, referrer_tg_id, amount)
        VALUES (?, ?, ?)
        """,
        (invitee_tg_id, referrer_id, reward)
    )
    if cursor.rowcount != 1:
        return None

    await db.execute(
        "UPDATE users SET balance = COALESCE(balance, 0) + ? WHERE tg_id = ?",
        (reward, referrer_id)
    )
    await db.execute(
        "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
        (referrer_id, reward, f"Первая покупка приглашённого пользователя {invitee_tg_id}")
    )
    cursor = await db.execute(
        "SELECT balance FROM users WHERE tg_id = ?",
        (referrer_id,)
    )
    balance_row = await cursor.fetchone()
    return referrer_id, int(balance_row[0] or 0) if balance_row else reward


async def notify_referral_purchase_bonus(referrer_id, balance):
    try:
        await bot.send_message(
            referrer_id,
            "💸 <b>Твой друг совершил первую покупку!</b>\n"
            "🎉 Дополнительная награда: <b>+20 ₽</b>\n"
            f"💰 Твой бонусный баланс: <b>{balance} ₽</b>\n\n"
            "Спасибо, что помогаешь KYLE VPN расти!",
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Referral purchase reward notification failed for {referrer_id}: {str(exc)[:200]}")


async def save_user(user):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO users (tg_id, username, first_name)
            VALUES (?, ?, ?)
        """, (user.id, user.username, user.first_name))
        await db.commit()


async def get_user(tg_id):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM users WHERE tg_id = ?",
            (tg_id,)
        )
        return await cursor.fetchone()


async def get_bonus_balance(tg_id):
    """Единый источник бонусного баланса для всех экранов — users.balance."""
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT COALESCE(balance, 0) FROM users WHERE tg_id = ?",
            (tg_id,)
        )
        row = await cursor.fetchone()
        return int(row[0] or 0) if row else 0


SUBSCRIPTION_RENEWAL_WINDOW = timedelta(days=3)


def subscription_renewal_block_reason(subscription_until, now=None):
    """Запрещает повторную покупку, пока до окончания активной подписки больше 3 дней."""
    if not subscription_until:
        return None
    now = now or datetime.now(timezone.utc)
    try:
        expiry = datetime.fromisoformat(subscription_until)
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        else:
            expiry = expiry.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None

    remaining = expiry - now
    if remaining <= SUBSCRIPTION_RENEWAL_WINDOW:
        return None

    days_left = max(1, int((remaining.total_seconds() + 86399) // 86400))
    renewal_date = expiry - SUBSCRIPTION_RENEWAL_WINDOW
    return (
        "⛔ <b>ПОВТОРНАЯ ПОКУПКА ПОКА НЕДОСТУПНА</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "У тебя уже есть активная подписка KYLE VPN.\n\n"
        f"📅 Действует до: <b>{format_date(expiry.isoformat())}</b>\n"
        f"⏳ Осталось примерно: <b>{days_left} дн.</b>\n\n"
        "Продление откроется за 3 дня до окончания подписки — "
        f"<b>{format_date(renewal_date.isoformat())}</b>.\n"
        "Мы также пришлём уведомление, когда продление станет доступно.\n\n"
        "Если хочешь купить дополнительный срок уже сейчас, выбери досрочное продление ниже."
    )


def renewal_prompt_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Да, продлить досрочно", callback_data="renewal_force_yes")],
        [InlineKeyboardButton(text="❌ Нет, отмена", callback_data="home")]
    ])

def gift_renewal_prompt_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Да, продолжить покупку подарка", callback_data="gift_renewal_force_yes")],
        [InlineKeyboardButton(text="❌ Нет, отмена", callback_data="gifts_bonus")]
    ])


async def has_renewal_authorization(tg_id, subscription_until):
    if not subscription_until:
        return False
    now_text = datetime.now(timezone.utc).isoformat()
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT 1 FROM renewal_authorizations "
            "WHERE tg_id = ? AND authorized_until = ? AND expires_at > ?",
            (tg_id, subscription_until, now_text)
        )
        return await cursor.fetchone() is not None


async def grant_renewal_authorization(tg_id):
    user = await get_user(tg_id)
    subscription_until = user["subscription_until"] if user else None
    if not subscription_until:
        return False
    expires_at = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT INTO renewal_authorizations (tg_id, authorized_until, expires_at) "
            "VALUES (?, ?, ?) ON CONFLICT(tg_id) DO UPDATE SET "
            "authorized_until = excluded.authorized_until, expires_at = excluded.expires_at",
            (tg_id, subscription_until, expires_at)
        )
        await db.commit()
    return True


async def clear_renewal_authorization(tg_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "DELETE FROM renewal_authorizations WHERE tg_id = ?",
            (tg_id,)
        )
        await db.commit()


async def get_subscription_renewal_block_reason(tg_id):
    user = await get_user(tg_id)
    subscription_until = user["subscription_until"] if user else None
    if await has_renewal_authorization(tg_id, subscription_until):
        return None
    return subscription_renewal_block_reason(subscription_until)


@dp.callback_query(F.data == "gift_renewal_force_yes")
async def gift_renewal_force_yes(callback: CallbackQuery):
    if not await grant_renewal_authorization(callback.from_user.id):
        await callback.answer("Активная подписка не найдена.", show_alert=True)
        return
    await callback.answer("Досрочная покупка подарка разрешена.")
    await gift_shop(callback)


@dp.callback_query(F.data == "renewal_force_yes")
async def renewal_force_yes(callback: CallbackQuery):
    if not await grant_renewal_authorization(callback.from_user.id):
        await callback.answer("Активная подписка не найдена.", show_alert=True)
        return
    await callback.message.edit_text(
        "✅ <b>ДОСРОЧНОЕ ПРОДЛЕНИЕ РАЗРЕШЕНО</b>\n"
        "━━━━━━━━━━━━━\n"
        "Выбери тариф — его срок добавится к текущей дате окончания подписки.\n"
        "Разрешение действует, пока ты находишься в меню покупки. При выходе потребуется подтвердить досрочное продление снова.",
        reply_markup=shop_menu(),
        parse_mode="HTML"
    )
    await callback.answer("Можно выбрать тариф.")


async def activate_subscription(tg_id, days):
    now = datetime.now(timezone.utc)

    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT subscription_until FROM users WHERE tg_id = ?",
            (tg_id,)
        )
        row = await cursor.fetchone()

        start = now

        if row and row[0]:
            try:
                current_end = datetime.fromisoformat(row[0])
                if current_end > now:
                    start = current_end
            except ValueError:
                pass

        new_end = start + timedelta(days=days)

        await db.execute("""
            UPDATE users
            SET subscription_until = ?
            WHERE tg_id = ?
        """, (new_end.isoformat(), tg_id))

        await db.commit()

    return new_end


MOSCOW_TZ = timezone(timedelta(hours=3), "МСК")


def format_date(value):
    """Форматирует сохранённые UTC-даты в едином часовом поясе Москвы."""
    try:
        dt = datetime.fromisoformat(value)
        # SQLite CURRENT_TIMESTAMP и старые записи хранят UTC без указания зоны.
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(MOSCOW_TZ).strftime("%d.%m.%Y %H:%M МСК")
    except (ValueError, TypeError):
        return "Неизвестно"


async def make_gift_link(code):
    me = await bot.get_me()
    return f"https://t.me/{me.username}?start=gift_{code}"


def gift_share_keyboard(link):
    share_url = "https://t.me/share/url?" + urlencode({
        "url": link,
        "text": "Тебе подарок от KYLE VPN!"
    })
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📤 Отправить подарок другу", url=share_url)],
        [InlineKeyboardButton(text="⬅️ Подарки и бонусы", callback_data="gifts_bonus")]
    ])


XUI_BASE_URL = (os.getenv("XUI_BASE_URL") or "").rstrip("/")
XUI_API_TOKEN = os.getenv("XUI_API_TOKEN") or ""
XUI_INBOUND_ID = os.getenv("XUI_INBOUND_ID") or "1"
XUI_SERVER_ADDRESS = os.getenv("XUI_SERVER_ADDRESS") or "48.102.245.45"
XUI_FLOW = os.getenv("XUI_FLOW") or "xtls-rprx-vision"
PAYMENT_PROVIDER_TOKEN = os.getenv("PAYMENT_PROVIDER_TOKEN") or ""


async def xui_request(method, path, payload=None):
    if not XUI_BASE_URL or not XUI_API_TOKEN:
        raise RuntimeError("Не заданы XUI_BASE_URL или XUI_API_TOKEN в Railway")
    url = f"{XUI_BASE_URL}/panel/api/{path.lstrip('/')}"
    headers = {"Authorization": f"Bearer {XUI_API_TOKEN}"}
    timeout = aiohttp.ClientTimeout(total=20)
    connector = aiohttp.TCPConnector(ssl=False)
    async with aiohttp.ClientSession(
        headers=headers, timeout=timeout, connector=connector
    ) as session:
        async with session.request(method, url, json=payload) as response:
            raw = await response.text()
            if response.status >= 400:
                raise RuntimeError(f"3X-UI HTTP {response.status}: {raw[:250]}")
            try:
                data = json.loads(raw)
            except ValueError:
                raise RuntimeError("3X-UI API вернул не JSON")
            if isinstance(data, dict) and data.get("success") is False:
                raise RuntimeError(data.get("msg") or "Ошибка 3X-UI API")
            return data


def _as_dict(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            result = json.loads(value)
            return result if isinstance(result, dict) else {}
        except ValueError:
            return {}
    return {}


async def ensure_vpn_client(tg_id, expiry, rotate_key=False):
    inbound_result = await xui_request(
        "GET", f"inbounds/get/{int(XUI_INBOUND_ID)}"
    )
    inbound = inbound_result.get("obj") or {}
    if isinstance(inbound, list):
        inbound = inbound[0] if inbound else {}
    if not inbound:
        raise RuntimeError("Inbound не найден")

    stream = _as_dict(inbound.get("streamSettings"))
    reality = _as_dict(stream.get("realitySettings"))
    settings = _as_dict(reality.get("settings"))
    names = reality.get("serverNames") or []
    short_ids = reality.get("shortIds") or []
    public_key = settings.get("publicKey") or reality.get("publicKey")
    # 3X-UI/Xray may store only the Reality private key in the inbound.
    # Derive the matching public key locally instead of requiring a saved publicKey field.
    if not public_key and reality.get("privateKey"):
        try:
            private_raw = base64.urlsafe_b64decode(
                reality["privateKey"] + "=" * (-len(reality["privateKey"]) % 4)
            )
            public_raw = X25519PrivateKey.from_private_bytes(private_raw).public_key().public_bytes(
                Encoding.Raw, PublicFormat.Raw
            )
            public_key = base64.urlsafe_b64encode(public_raw).decode("ascii").rstrip("=")
        except Exception as exc:
            raise RuntimeError("Не удалось вычислить публичный Reality-ключ из privateKey") from exc
    sni = (names[0] if names else "") or settings.get("serverName")
    short_id = short_ids[0] if short_ids else ""
    fingerprint = settings.get("fingerprint") or "chrome"
    spider_x = settings.get("spiderX") or "/"
    network = stream.get("network") or "tcp"
    port = int(inbound.get("port") or 0)
    security = (stream.get("security") or "").lower()
    protocol = (inbound.get("protocol") or "").lower()
    # 3X-UI 3.12.0 stores the client's flow per inbound and clears it when
    # the inbound does not support TLS flow or has DisableFlow enabled.
    # Do not issue a Vision key that the panel will silently strip.
    flow_allowed = (
        protocol == "vless"
        and security == "reality"
        and network == "tcp"
        and not bool(inbound.get("disableFlow"))
    )

    if protocol != "vless" or not port or security != "reality" or not public_key or not sni or not short_id:
        raise RuntimeError("Inbound должен быть VLESS REALITY с корректными ключом, SNI и Short ID")

    email = f"kyle_{tg_id}"
    expiry_ms = int(expiry.timestamp() * 1000)
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT COALESCE(vpn_disabled, 0) FROM users WHERE tg_id = ?",
            (tg_id,)
        )
        access_row = await cursor.fetchone()
    client_enabled = not bool(access_row[0]) if access_row else True

    # Read the actual Xray client UUID from the inbound settings.
    # The separate clients/get endpoint may return a numeric database ID,
    # which is NOT a valid VLESS UUID.
    inbound_settings = _as_dict(inbound.get("settings"))
    inbound_clients = inbound_settings.get("clients") or []
    existing_client = next(
        (item for item in inbound_clients
         if isinstance(item, dict) and item.get("email") == email),
        None
    )
    client_uuid = existing_client.get("id") if existing_client else None
    if client_uuid:
        try:
            client_uuid = str(uuid.UUID(str(client_uuid)))
        except (ValueError, TypeError, AttributeError):
            raise RuntimeError("В 3X-UI у существующего клиента некорректный UUID")

        if rotate_key:
            # Replace the Xray UUID so every previously copied VLESS key stops authenticating.
            client_uuid = str(uuid.uuid4())

        # Send the complete client record. Some 3X-UI builds replace the
        # stored client object on update; a partial body can silently clear
        # flow and break Reality connections after UUID rotation.
        client_flow = (
            (existing_client.get("flow") or XUI_FLOW) if flow_allowed else ""
        )
        update_payload = dict(existing_client)
        update_payload.update({
            "email": email,
            "id": client_uuid,
            "flow": client_flow,
            "expiryTime": expiry_ms,
            "enable": client_enabled,
            "tgId": tg_id,
            "limitIp": 3
        })

        await xui_request(
            "POST", f"clients/update/{quote(email, safe='')}",
            update_payload
        )

        # Verify the panel stored both credentials and flow before returning
        # a key, including on subscription refreshes.
        verified_result = await xui_request(
            "GET", f"inbounds/get/{int(XUI_INBOUND_ID)}"
        )
        verified_inbound = verified_result.get("obj") or {}
        if isinstance(verified_inbound, list):
            verified_inbound = verified_inbound[0] if verified_inbound else {}
        verified_clients = _as_dict(verified_inbound.get("settings")).get("clients") or []
        verified_client = next(
            (item for item in verified_clients
             if isinstance(item, dict) and item.get("email") == email),
            None
        )
        if (
            not verified_client
            or str(verified_client.get("id")) != client_uuid
            or (verified_client.get("flow") or "") != (client_flow or "")
        ):
            raise RuntimeError(
                "3X-UI не подтвердил UUID и Flow подключения; ключ не выдан."
            )
    else:
        client_uuid = str(uuid.uuid4())
        client_flow = XUI_FLOW if flow_allowed else ""
        await xui_request("POST", "clients/add", {
            "client": {
                "email": email, "id": client_uuid, "flow": client_flow,
                "expiryTime": expiry_ms, "totalGB": 0, "limitIp": 3,
                "tgId": tg_id, "enable": client_enabled,
                "comment": f"KYLE VPN Telegram {tg_id}"
            },
            "inboundIds": [int(XUI_INBOUND_ID)]
        })

        # Verify the newly created client as well. A successful API response
        # alone is not enough if this panel build normalizes client fields.
        verified_result = await xui_request(
            "GET", f"inbounds/get/{int(XUI_INBOUND_ID)}"
        )
        verified_inbound = verified_result.get("obj") or {}
        if isinstance(verified_inbound, list):
            verified_inbound = verified_inbound[0] if verified_inbound else {}
        verified_clients = _as_dict(verified_inbound.get("settings")).get("clients") or []
        verified_client = next(
            (item for item in verified_clients
             if isinstance(item, dict) and item.get("email") == email),
            None
        )
        if (
            not verified_client
            or str(verified_client.get("id")) != client_uuid
            or (verified_client.get("flow") or "") != (client_flow or "")
        ):
            raise RuntimeError(
                "3X-UI создал клиента, но не подтвердил UUID и Flow подключения."
            )

    query_params = {
        "type": network, "encryption": "none", "security": "reality",
        "pbk": public_key, "fp": fingerprint, "sni": sni,
        "sid": short_id, "spx": spider_x
    }
    if client_flow:
        query_params["flow"] = client_flow
    query = urlencode(query_params)
    profile_name = "🇩🇪 KYLE VPN | Premium"
    return (
        f"vless://{client_uuid}@{XUI_SERVER_ADDRESS}:{port}"
        f"?{query}#{quote(profile_name)}"
    )


async def vpn_link_or_error(tg_id, expiry, rotate_key=False):
    try:
        return await ensure_vpn_client(tg_id, expiry, rotate_key=rotate_key), None
    except Exception as exc:
        print(f"VPN provisioning failed for {tg_id}: {str(exc)[:300]}")
        return None, "Не удалось создать VPN-подключение. Напиши в поддержку."


def happ_import_button(vpn_link):
    # Telegram inline URL buttons reject custom happ:// schemes.
    # Open the bot's connection screen instead; the VLESS key is shown in message text.
    return InlineKeyboardButton(
        text="🌐 МОИ ПОДКЛЮЧЕНИЯ",
        callback_data="connection"
    )


def main_menu_with_happ(vpn_link):
    markup = main_menu()
    markup.inline_keyboard.insert(0, [happ_import_button(vpn_link)])
    return markup


XUI_BASE_URL = (os.getenv("XUI_BASE_URL") or "").rstrip("/")
XUI_API_TOKEN = os.getenv("XUI_API_TOKEN") or ""
XUI_INBOUND_ID = os.getenv("XUI_INBOUND_ID") or "1"


async def xui_get_inbound():
    if not XUI_BASE_URL or not XUI_API_TOKEN:
        raise RuntimeError("Не заданы XUI_BASE_URL или XUI_API_TOKEN в Railway")
    url = f"{XUI_BASE_URL}/panel/api/inbounds/get/{int(XUI_INBOUND_ID)}"
    headers = {"Authorization": f"Bearer {XUI_API_TOKEN}"}
    timeout = aiohttp.ClientTimeout(total=20)
    connector = aiohttp.TCPConnector(ssl=False)
    async with aiohttp.ClientSession(
        headers=headers, timeout=timeout, connector=connector
    ) as session:
        async with session.get(url) as response:
            raw = await response.text()
            if response.status >= 400:
                raise RuntimeError(f"HTTP {response.status}: {raw[:200]}")
            try:
                data = await response.json(content_type=None)
            except Exception:
                raise RuntimeError("Панель вернула не JSON — проверь XUI_BASE_URL")
    if not data.get("success"):
        raise RuntimeError(data.get("msg") or "3X-UI API отклонил запрос")
    inbound = data.get("obj") or {}
    if isinstance(inbound, list):
        inbound = inbound[0] if inbound else {}
    if not inbound:
        raise RuntimeError("Inbound с таким ID не найден")
    try:
        stream = inbound.get("streamSettings") or {}
        if isinstance(stream, str):
            stream = json.loads(stream)
        security = stream.get("security", "unknown")
    except Exception:
        security = "unknown"
    return {
        "id": inbound.get("id"),
        "remark": inbound.get("remark") or "без названия",
        "port": inbound.get("port"),
        "protocol": inbound.get("protocol"),
        "security": security
    }


async def remember_bot_message(chat_id, message_id):
    """Persist an outgoing bot message so it can be removed on the next /start."""
    try:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "INSERT OR IGNORE INTO bot_messages_to_cleanup (chat_id, message_id) VALUES (?, ?)",
                (int(chat_id), int(message_id))
            )
            await db.commit()
    except Exception as exc:
        print(f"Could not remember bot message {message_id}: {str(exc)[:160]}")


async def cleanup_previous_bot_messages(chat_id, exclude_message_id=None):
    """Delete tracked bot messages, optionally keeping the screen being navigated."""
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT message_id FROM bot_messages_to_cleanup WHERE chat_id = ? ORDER BY message_id",
            (int(chat_id),)
        )
        rows = await cursor.fetchall()

    deleted = 0
    for (message_id,) in rows:
        if exclude_message_id is not None and int(message_id) == int(exclude_message_id):
            continue
        try:
            await bot.delete_message(chat_id=int(chat_id), message_id=int(message_id))
            deleted += 1
            async with aiosqlite.connect(DB_NAME) as db:
                await db.execute(
                    "DELETE FROM bot_messages_to_cleanup WHERE chat_id = ? AND message_id = ?",
                    (int(chat_id), int(message_id))
                )
                await db.commit()
        except Exception as exc:
            # Keep the ID so a later Start can retry (for example after a temporary API error).
            print(f"Message cleanup deferred ({message_id}): {str(exc)[:120]}")
    return deleted

async def cleanup_after_callback(handler, event, data):
    """Keep admin navigation to one active screen without affecting user menus."""
    callback = event
    callback_data = str(getattr(callback, "data", "") or "")
    # Ограничиваем очистку только кнопками админ-панели.
    # Обычная навигация пользователей не затрагивается.
    if (
        not ADMIN_ID
        or str(getattr(getattr(callback, "from_user", None), "id", "")) != ADMIN_ID
        or not (callback_data.startswith("admin_") or callback_data == "home")
    ):
        return await handler(event, data)

    chat_id = getattr(getattr(callback, "message", None), "chat", None)
    message_id = getattr(getattr(callback, "message", None), "message_id", None)
    if chat_id is None or message_id is None:
        return await handler(event, data)

    chat_id = int(chat_id.id)
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT message_id FROM bot_messages_to_cleanup WHERE chat_id = ?",
            (chat_id,)
        )
        before_ids = {int(row[0]) for row in await cursor.fetchall()}

    try:
        return await handler(event, data)
    finally:
        try:
            async with aiosqlite.connect(DB_NAME) as db:
                cursor = await db.execute(
                    "SELECT message_id FROM bot_messages_to_cleanup WHERE chat_id = ? ORDER BY message_id",
                    (chat_id,)
                )
                current_ids = {int(row[0]) for row in await cursor.fetchall()}

            # If the handler sent a replacement screen, keep the newest one.
            # If it edited the current screen in place, keep that message instead.
            new_ids = current_ids - before_ids
            keep_id = max(new_ids) if new_ids else int(message_id)

            for old_id in sorted(current_ids):
                if old_id == keep_id:
                    continue
                try:
                    await bot.delete_message(chat_id=chat_id, message_id=old_id)
                    async with aiosqlite.connect(DB_NAME) as db:
                        await db.execute(
                            "DELETE FROM bot_messages_to_cleanup WHERE chat_id = ? AND message_id = ?",
                            (chat_id, old_id)
                        )
                        await db.commit()
                except Exception as exc:
                    print(f"Callback screen cleanup deferred ({old_id}): {str(exc)[:120]}")
        except Exception as exc:
            print(f"Callback cleanup failed: {str(exc)[:160]}")


def apply_winter_theme_to_method(method):
    """Apply the temporary New Year visual language to every Telegram screen."""
    method_name = type(method).__name__
    if method_name in {"AnswerCallbackQuery", "AnswerPreCheckoutQuery"}:
        return

    parse_mode = getattr(method, "parse_mode", None)
    is_html = str(parse_mode or "").upper() == "HTML"
    prefix = (
        "🎄 <b>KYLE VPN · НОВОГОДНИЙ СЕЗОН</b>\n✧ ━━━━━━━━━━━━━ ❄️ ━━━━━━━━━━━━━ ✧\n"
        if is_html
        else "🎄 KYLE VPN · НОВОГОДНИЙ СЕЗОН\n✧ ━━━━━━━━━━━━━ ❄️ ━━━━━━━━━━━━━ ✧\n"
    )
    suffix = "\n\n❄️ <i>С теплом, KYLE VPN</i> ✦" if is_html else "\n\n❄️ С теплом, KYLE VPN ✦"

    for field, limit in (("text", 4096), ("caption", 1024)):
        value = getattr(method, field, None)
        if not isinstance(value, str) or not value.strip():
            continue
        if (
            "KYLE VPN · НОВОГОДНИЙ СЕЗОН" in value
            or "НОВОГОД" in value.upper()
            or "ЗИМН" in value.upper()
            or "WINTER EDITION" in value.upper()
        ):
            continue
        if len(value) + len(prefix) + len(suffix) <= limit:
            try:
                setattr(method, field, prefix + value + suffix)
            except (AttributeError, TypeError, ValueError):
                pass

    # Telegram has no custom button colors; a subtle champagne marker gives
    # every inline and reply keyboard the same seasonal visual language.
    markup = None if method_name == "SendInvoice" else getattr(method, "reply_markup", None)
    if markup is not None:
        # Keep reply-keyboard labels unchanged: handlers rely on their exact
        # text ("▶️ Start", "🆘 Поддержка"). Inline buttons use callback_data
        # and can safely receive the seasonal marker.
        rows = getattr(markup, "inline_keyboard", None) or []
        for row in rows:
            for button in row:
                label = getattr(button, "text", None)
                if isinstance(label, str) and label and not label.startswith(("✧ ", "🎄 ")):
                    if len(label) <= 58:
                        try:
                            button.text = "✧ " + label
                        except (AttributeError, TypeError, ValueError):
                            pass

    # Keep payment data untouched; only add a seasonal touch to invoice copy.
    if method_name == "SendInvoice":
        title = getattr(method, "title", None)
        description = getattr(method, "description", None)
        if isinstance(title, str) and len(title) <= 27 and "🎄" not in title:
            method.title = title + " 🎄"
        if isinstance(description, str) and len(description) <= 220 and "НОВОГОДНИЙ СЕЗОН" not in description:
            method.description = description + " Новогодний сезон KYLE VPN 🎄"


async def track_outgoing_messages(make_request, bot_instance, method):
    """Apply the seasonal theme and track outgoing messages for cleanup on /start."""
    apply_winter_theme_to_method(method)
    result = await make_request(bot_instance, method)
    try:
        # Keep the message that installs the persistent Start/Support keyboard.
        if isinstance(getattr(method, "reply_markup", None), ReplyKeyboardMarkup):
            return result

        # Track text, media, and other methods returning Message objects.
        # Some methods (for example editMessageText with inline mode) return bool
        # and cannot provide a chat/message ID here.
        messages = result if isinstance(result, (list, tuple)) else [result]
        for sent_message in messages:
            message_id = getattr(sent_message, "message_id", None)
            result_chat = getattr(sent_message, "chat", None)
            chat_id = getattr(result_chat, "id", None) or getattr(method, "chat_id", None)
            if message_id is not None and chat_id is not None:
                await remember_bot_message(chat_id, message_id)
    except (TypeError, ValueError, AttributeError):
        pass
    except Exception as exc:
        print(f"Outgoing message tracking failed: {str(exc)[:160]}")
    return result

@dp.message(CommandStart())
@dp.message(F.text == "▶️ Start")
async def start(message: Message):
    # Remove old bot screens first, then remove the /start/Start trigger itself.
    await cleanup_previous_bot_messages(message.chat.id)
    try:
        await message.delete()
    except Exception as exc:
        print(f"Start command cleanup skipped: {str(exc)[:120]}")

    referrer_id = None

    parts = (message.text or "").split(maxsplit=1)

    gift_code = None
    if len(parts) > 1 and parts[1].startswith("ref_"):
        try:
            referrer_id = int(parts[1][4:])
        except ValueError:
            pass
    elif len(parts) > 1 and parts[1].startswith("gift_"):
        gift_code = parts[1][5:]

    rewarded = await register_user(
        message.from_user,
        referrer_id
    )

    welcome = main_menu_text()

    if rewarded:
        welcome += "\n\n🎉 Твой друг пригласил тебя в KYLE VPN!"

    if gift_code:
        async with aiosqlite.connect(DB_NAME) as db:
            cursor = await db.execute(
                "SELECT tariff_key, status FROM gift_orders WHERE code = ?",
                (gift_code,)
            )
            gift = await cursor.fetchone()
        if gift and gift[1] == "available":
            tariff = TARIFFS.get(gift[0], {})
            gift_notice = await message.answer(
                "🎁 <b>ТЕБЕ ПОДАРИЛИ KYLE VPN!</b>\n"
                " ━━━━━━━━━━━━━ \n"
                f"📦 Подписка: <b>{escape(tariff.get('name', 'VPN'))}</b>\n"
                "Нажми «Активировать подарок», чтобы добавить подарочный срок к своей подписке.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🎁 Активировать подарок", callback_data=f"gift_redeem_{gift_code}")],
                    [
                        InlineKeyboardButton(text="🏠 Главное меню", callback_data="home"),
                        InlineKeyboardButton(text="🌐 Подключение", callback_data="connection_gift_locked")
                    ]
                ]),
                parse_mode="HTML"
            )
            await remember_bot_message(message.chat.id, gift_notice.message_id)
            return

    if message.text == "▶️ Start":
        # The persistent bottom keyboard is already installed; don't resend
        # the welcome message on every tap of the Start button.
        await send_main_menu(message.chat.id, welcome)
        return

    await send_main_menu(message.chat.id, welcome)


@dp.callback_query(F.data == "start_button")
async def start_from_button(callback: CallbackQuery):
    await callback.answer("Обновляю главное меню…")
    await cleanup_previous_bot_messages(callback.message.chat.id)
    await register_user(callback.from_user)
    welcome = main_menu_text()
    await send_main_menu(callback.message.chat.id, welcome)


@dp.callback_query(F.data == "information")
async def information_menu(callback: CallbackQuery):
    await callback.message.edit_text(
        "ℹ️ <b>ИНФОРМАЦИЯ KYLE VPN</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "Выбери нужный раздел:",
        reply_markup=navigation_menu(
            back_callback="help",
            back_text="⬅️ Назад",
            extra_rows=[
                [InlineKeyboardButton(text="ℹ️ О сервисе", url="https://kyle-vpn-site.vercel.app/about.html")],
                [InlineKeyboardButton(text="📄 Правила", url="https://kyle-vpn-site.vercel.app/terms.html")],
                [InlineKeyboardButton(text="🔐 Приватность", url="https://kyle-vpn-site.vercel.app/privacy.html")]
            ]
        ),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.in_({"home", "home_gift_success"}))
async def home(callback: CallbackQuery):
    await clear_renewal_authorization(callback.from_user.id)
    # Удаляем предыдущие сообщения бота в чате, оставляя текущий экран,
    # который сейчас будет заменён главным меню.
    await cleanup_previous_bot_messages(
        callback.message.chat.id,
        exclude_message_id=callback.message.message_id
    )
    await remember_bot_message(
        callback.message.chat.id,
        callback.message.message_id
    )
    welcome_text = main_menu_text()
    if callback.data == "home_gift_success":
        welcome_text += "\n\n🎁 <b>Вы успешно активировали подарок!</b>"

    await callback.message.edit_text(
        welcome_text,
        reply_markup=main_menu(),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "bonus_transfer_done")
async def bonus_transfer_done(callback: CallbackQuery):
    await callback.answer()
    chat_id = callback.message.chat.id

    # Убираем предыдущие сообщения бота, затем закрываем само уведомление.
    await cleanup_previous_bot_messages(chat_id)
    try:
        await callback.message.delete()
    except Exception as exc:
        print(f"Could not delete bonus transfer confirmation: {str(exc)[:120]}")

    menu_message = await send_main_menu(chat_id, main_menu_text())
    await remember_bot_message(chat_id, menu_message.message_id)


@dp.callback_query(F.data == "home_delete_notice")
async def home_delete_notice(callback: CallbackQuery):
    # Скрываем только уведомление о подарке, не меняя меню и другие сообщения.
    await callback.message.delete()
    await callback.answer()


@dp.callback_query(F.data == "admin_home")
async def admin_home(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await callback.message.edit_text(
        "🛠 <b>ПАНЕЛЬ АДМИНИСТРАТОРА</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "Управление KYLE VPN. Выбери действие:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🎁 Выдать подписку", callback_data="admin_grant_help"),
                InlineKeyboardButton(text="🔎 Проверить", callback_data="admin_check_help")
            ],
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats"),
                InlineKeyboardButton(text="👥 Пользователи", callback_data="admin_users")
            ],
            [
                InlineKeyboardButton(text="📡 Мониторинг", callback_data="admin_monitor"),
                InlineKeyboardButton(text="📋 Заявки", callback_data="admin_orders")
            ],
            [
                InlineKeyboardButton(text="🎟 Промокоды", callback_data="admin_promo_help"),
                InlineKeyboardButton(text="🔍 Поиск", callback_data="admin_search")
            ],
            [InlineKeyboardButton(text="⏳ Подписки", callback_data="admin_subscriptions")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")]
        ]),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "admin_orders")
async def admin_orders(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return

    status_labels = {
        "awaiting_payment": "🕓 Ожидает оплаты / отметки клиента",
        "payment_reported": "🔔 Клиент сообщил об оплате — нужна проверка",
        "processing": "⚙️ Выдаётся VPN",
        "paid": "✅ Оплачена и VPN выдан",
        "rejected": "❌ Отклонена"
    }

    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT status, COUNT(*) AS amount FROM manual_orders GROUP BY status"
        )
        counts = {row["status"]: row["amount"] for row in await cursor.fetchall()}
        cursor = await db.execute("""
            SELECT o.*, u.username, u.first_name
            FROM manual_orders o
            LEFT JOIN users u ON u.tg_id = o.tg_id
            ORDER BY o.id DESC
            LIMIT 15
        """)
        orders = await cursor.fetchall()

    total = sum(counts.values())
    lines = [
        "📋 <b>ЗАЯВКИ KYLE VPN</b>",
        " ━━━━━━━━━━━━━ ",
        f"📨 Всего создано: <b>{total}</b>",
        f"🕓 Ждут оплаты / отметки: <b>{counts.get('awaiting_payment', 0)}</b>",
        f"🔔 Пришли на проверку: <b>{counts.get('payment_reported', 0)}</b>",
        f"⚙️ Выдаётся VPN: <b>{counts.get('processing', 0)}</b>",
        f"✅ Оплачены: <b>{counts.get('paid', 0)}</b>",
        f"❌ Отклонены: <b>{counts.get('rejected', 0)}</b>",
        "",
        "<b>Последние 15 заявок:</b>"
    ]

    action_rows = []
    if not orders:
        lines.append("Заявок пока нет.")
    else:
        for order in orders:
            name = escape(order["first_name"] or "Без имени")
            username = f"@{escape(order['username'])}" if order["username"] else "без username"
            tariff = TARIFFS.get(order["tariff_key"], {})
            status = status_labels.get(order["status"], escape(order["status"]))
            lines.append(
                f"\n<b>#{order['id']}</b> · {escape(tariff.get('name', order['tariff_key']))} · "
                f"<b>{order['amount']} ₽</b>\n"
                f"👤 {name} ({username}) · <code>{order['tg_id']}</code>\n"
                f"{status}\n"
                f"🗓 {escape(order['created_at'] or '')}"
            )
            if order["status"] == "payment_reported":
                action_rows.append([
                    InlineKeyboardButton(
                        text=f"✅ Выдать #{order['id']}",
                        callback_data=f"admin_order_confirm_{order['id']}"
                    ),
                    InlineKeyboardButton(
                        text=f"❌ Отказать #{order['id']}",
                        callback_data=f"admin_order_reject_{order['id']}"
                    )
                ])

    action_rows.append([
        InlineKeyboardButton(text="🔄 Обновить заявки", callback_data="admin_orders")
    ])

    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=navigation_menu(
            back_callback="admin_home",
            back_text="⬅️ В админ-панель",
            extra_rows=action_rows
        ),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "promo_info")
async def promo_info(callback: CallbackQuery):
    # Keep navigation in the same Telegram message: edit the current menu
    # instead of sending a new message that would duplicate the menu on Back.
    await callback.message.edit_text(
        "🎟 <b>ПРАЗДНИЧНЫЕ ПРОМОКОДЫ KYLE VPN</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "<b>ПРОМОКОДЫ СКОРО ПОЯВЯТСЯ💜</b>\n"
        "Каждый код можно активировать один раз на аккаунт. "
        "У промокодов есть лимит активаций и срок действия.",
        reply_markup=navigation_menu(
            back_callback="gifts_bonus",
            back_text="⬅️ Подарки и бонусы",
        ),
        parse_mode="HTML"
    )
    await callback.answer()

@dp.callback_query(F.data == "promo_help")
async def promo_help(callback: CallbackQuery):
    await callback.message.edit_text(
        "🎁 <b>АКТИВАЦИЯ ПРАЗДНИЧНОГО ПРОМОКОДА</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "Введи команду и свой код одним сообщением:\n"
        "<code>/promo KYLE2026</code>\n\n"
        "Если код действителен, бонусные дни автоматически добавятся к подписке.",
        reply_markup=navigation_menu(
            back_callback="gifts_bonus",
            back_text="⬅️ Подарки и бонусы"
        ),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.message(Command("bonus_add"))
async def admin_add_bonus(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != str(ADMIN_ID):
        await message.answer("⛔ Эта команда доступна только администратору.")
        return

    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer(
            "💰 <b>Начисление рублей на бонусный баланс</b>\n\n"
            "Использование: <code>/bonus_add 500</code>\n"
            "Укажи целое число рублей от 1 до 1000000.",
            parse_mode="HTML"
        )
        return

    try:
        amount = int(parts[1])
    except ValueError:
        await message.answer("❌ Укажи сумму целым числом. Например: <code>/bonus_add 500</code>", parse_mode="HTML")
        return

    if amount < 1 or amount > 1_000_000:
        await message.answer("❌ Сумма должна быть от 1 до 1 000 000 ₽.")
        return

    await save_user(message.from_user)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("BEGIN IMMEDIATE")
        await db.execute(
            "UPDATE users SET balance = COALESCE(balance, 0) + ? WHERE tg_id = ?",
            (amount, message.from_user.id)
        )
        await db.execute(
            "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
            (message.from_user.id, amount, "Ручное начисление администратором")
        )
        cursor = await db.execute(
            "SELECT balance FROM users WHERE tg_id = ?",
            (message.from_user.id,)
        )
        row = await cursor.fetchone()
        new_balance = int(row[0] or 0) if row else amount
        await db.commit()

    await message.answer(
        "✅ <b>Рубли успешно начислены!</b>\n"
        f"➕ Начислено: <b>+{amount} ₽</b>\n"
        f"💰 Текущий баланс: <b>{new_balance} ₽</b>",
        parse_mode="HTML"
    )


@dp.message(Command("bonus_audit"))
async def admin_bonus_audit(message: Message):
    """Диагностика расхождения баланса и незавершённых покупок; ничего не изменяет."""
    if not ADMIN_ID or str(message.from_user.id) != str(ADMIN_ID):
        await message.answer("⛔ Эта команда доступна только администратору.")
        return
    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer(
            "Формат: <code>/bonus_audit TELEGRAM_ID</code>\n"
            "Команда покажет баланс, сумму операций и незавершённые заказы.",
            parse_mode="HTML"
        )
        return
    try:
        target_id = int(parts[1])
        if target_id <= 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Укажи корректный Telegram ID.")
        return

    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT COALESCE(balance, 0) FROM users WHERE tg_id = ?",
            (target_id,)
        )
        user_row = await cursor.fetchone()
        cursor = await db.execute(
            "SELECT COALESCE(SUM(amount), 0), COUNT(*) FROM bonus_transactions WHERE tg_id = ?",
            (target_id,)
        )
        ledger_row = await cursor.fetchone()
        cursor = await db.execute(
            "SELECT id, tariff_key, amount, status, created_at FROM bonus_orders "
            "WHERE tg_id = ? ORDER BY id DESC LIMIT 8",
            (target_id,)
        )
        orders = await cursor.fetchall()
        cursor = await db.execute(
            "SELECT amount, reason, created_at FROM bonus_transactions "
            "WHERE tg_id = ? ORDER BY id DESC LIMIT 8",
            (target_id,)
        )
        transactions = await cursor.fetchall()

    if not user_row:
        await message.answer("❌ Пользователь не найден.")
        return
    balance = int(user_row[0] or 0)
    ledger_total = int(ledger_row[0] or 0) if ledger_row else 0
    lines = [
        "🔎 <b>ПРОВЕРКА БОНУСНОГО БАЛАНСА</b>",
        f"👤 ID: <code>{target_id}</code>",
        f"💰 Баланс users: <b>{balance} ₽</b>",
        f"📚 Сумма истории: <b>{ledger_total} ₽</b>",
        f"🧾 Операций: <b>{int(ledger_row[1] or 0) if ledger_row else 0}</b>",
        f"⚖️ Разница: <b>{balance - ledger_total} ₽</b>",
        "",
        "<b>Последние заказы:</b>"
    ]
    if orders:
        for order_id, tariff_key, amount, status, created_at in orders:
            lines.append(
                f"#{order_id} · {escape(str(tariff_key))} · {amount} ₽ · "
                f"<b>{escape(str(status))}</b> · {escape(str(created_at))}"
            )
    else:
        lines.append("Заказов нет.")
    lines.append("\n<b>Последние операции:</b>")
    if transactions:
        for amount, reason, created_at in transactions:
            sign = "+" if int(amount or 0) > 0 else ""
            lines.append(
                f"{sign}{int(amount or 0)} ₽ · {escape(str(reason))} · {escape(str(created_at))}"
            )
    else:
        lines.append("Операций нет.")
    await message.answer("\n".join(lines), parse_mode="HTML")


@dp.message(Command("bonus_give"))
async def admin_give_bonus(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != str(ADMIN_ID):
        await message.answer("⛔ Эта команда доступна только администратору.")
        return

    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer(
            "💰 <b>Начисление бонусных рублей клиенту</b>\n\n"
            "Использование: <code>/bonus_give TELEGRAM_ID СУММА</code>\n"
            "Пример: <code>/bonus_give 123456789 500</code>\n\n"
            "Можно начислить от 1 до 1 000 000 ₽ существующему пользователю бота.",
            parse_mode="HTML"
        )
        return

    try:
        target_id = int(parts[1])
        amount = int(parts[2])
        if target_id <= 0 or not 1 <= amount <= 1_000_000:
            raise ValueError
    except ValueError:
        await message.answer(
            "❌ Проверь Telegram ID и сумму. ID должен быть положительным числом, "
            "сумма — от 1 до 1 000 000 ₽."
        )
        return

    try:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "SELECT balance FROM users WHERE tg_id = ?",
                (target_id,)
            )
            row = await cursor.fetchone()
            if not row:
                await db.rollback()
                await message.answer(
                    "❌ Пользователь не найден в базе KYLE VPN. "
                    "Проверь Telegram ID: клиент должен хотя бы один раз запустить бота."
                )
                return

            await db.execute(
                "UPDATE users SET balance = COALESCE(balance, 0) + ? WHERE tg_id = ?",
                (amount, target_id)
            )
            await db.execute(
                "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
                (target_id, amount, f"Ручное начисление администратором {message.from_user.id}")
            )
            cursor = await db.execute(
                "SELECT balance FROM users WHERE tg_id = ?",
                (target_id,)
            )
            balance_row = await cursor.fetchone()
            new_balance = int(balance_row[0] or 0) if balance_row else amount
            await db.commit()
    except Exception as exc:
        print(f"Admin bonus transfer failed for {target_id}: {str(exc)[:200]}")
        await message.answer("⚠️ Не удалось начислить бонусы. Проверь логи Railway.")
        return

    confirmation = await message.answer(
        "✅ <b>Бонусы клиенту начислены!</b>\n"
        f"👤 Telegram ID: <code>{target_id}</code>\n"
        f"➕ Начислено: <b>+{amount} ₽</b>\n"
        f"💰 Новый баланс: <b>{new_balance} ₽</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")]
        ]),
        parse_mode="HTML"
    )
    await remember_bot_message(message.chat.id, confirmation.message_id)
    try:
        bonus_notice = await bot.send_message(
            target_id,
            "🎁 <b>Тебе начислены бонусные рубли KYLE VPN!</b>\n"
            f"➕ Начислено: <b>+{amount} ₽</b>\n"
            f"💰 Твой бонусный баланс: <b>{new_balance} ₽</b>\n\n"
            "Бонусы можно использовать при покупке VPN-подписки.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="👤 Профиль", callback_data="profile"),
                InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")
            ]]),
            parse_mode="HTML"
        )
        await remember_bot_message(target_id, bonus_notice.message_id)
    except Exception as exc:
        print(f"Could not notify bonus recipient {target_id}: {str(exc)[:200]}")


@dp.message(Command("referral_reward"))
async def admin_recover_referral_reward(message: Message):
    """Восстанавливает пропущенные +20 ₽ за первую денежную покупку приглашённого."""
    if not ADMIN_ID or str(message.from_user.id) != str(ADMIN_ID):
        await message.answer("⛔ Эта команда доступна только администратору.")
        return

    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer(
            "🎁 <b>Восстановление реферальной награды</b>\n\n"
            "Использование: <code>/referral_reward TELEGRAM_ID_ДРУГА</code>\n"
            "Команда проверит подтверждённую денежную покупку и начислит пригласившему "
            "+20 ₽, только если награда ещё не выдавалась.",
            parse_mode="HTML"
        )
        return

    try:
        invitee_id = int(parts[1])
        if invitee_id <= 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Укажи корректный Telegram ID приглашённого.")
        return

    try:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "SELECT referred_by FROM users WHERE tg_id = ?",
                (invitee_id,)
            )
            invitee = await cursor.fetchone()
            if not invitee or not invitee[0] or int(invitee[0]) == invitee_id:
                await db.rollback()
                await message.answer("❌ Пользователь не найден или у него нет пригласившего.")
                return

            referrer_id = int(invitee[0])
            cursor = await db.execute(
                """
                SELECT
                    EXISTS(
                        SELECT 1 FROM payments
                        WHERE tg_id = ? AND status = 'paid'
                    )
                    OR EXISTS(
                        SELECT 1 FROM manual_orders
                        WHERE tg_id = ? AND status = 'paid'
                          AND order_type = 'subscription'
                    )
                """,
                (invitee_id, invitee_id)
            )
            has_cash_purchase = bool((await cursor.fetchone())[0])
            if not has_cash_purchase:
                await db.rollback()
                await message.answer(
                    "❌ Не найдена подтверждённая денежная покупка. "
                    "Подарочные заказы и покупки за бонусный баланс не учитываются."
                )
                return

            cursor = await db.execute(
                "SELECT amount FROM referral_purchase_rewards WHERE invitee_tg_id = ?",
                (invitee_id,)
            )
            reward_row = await cursor.fetchone()
            if reward_row and int(reward_row[0] or 0) >= 20:
                await db.rollback()
                await message.answer("ℹ️ Награда +20 ₽ за этого пользователя уже была начислена.")
                return

            if reward_row:
                await db.execute(
                    """
                    UPDATE referral_purchase_rewards
                    SET referrer_tg_id = ?, amount = 20, created_at = CURRENT_TIMESTAMP
                    WHERE invitee_tg_id = ? AND amount = 0
                    """,
                    (referrer_id, invitee_id)
                )
                cursor = await db.execute("SELECT changes()")
                if int((await cursor.fetchone())[0]) != 1:
                    await db.rollback()
                    await message.answer("⚠️ Запись награды изменилась. Повтори проверку.")
                    return
            else:
                await db.execute(
                    """
                    INSERT INTO referral_purchase_rewards
                        (invitee_tg_id, referrer_tg_id, amount)
                    VALUES (?, ?, 20)
                    """,
                    (invitee_id, referrer_id)
                )

            await db.execute(
                "UPDATE users SET balance = COALESCE(balance, 0) + 20 WHERE tg_id = ?",
                (referrer_id,)
            )
            await db.execute(
                """
                INSERT INTO bonus_transactions (tg_id, amount, reason)
                VALUES (?, 20, ?)
                """,
                (referrer_id, f"Восстановление награды за первую покупку приглашённого {invitee_id}")
            )
            cursor = await db.execute(
                "SELECT balance FROM users WHERE tg_id = ?",
                (referrer_id,)
            )
            balance_row = await cursor.fetchone()
            if not balance_row:
                await db.rollback()
                await message.answer("❌ Пригласивший не найден. Начисление отменено.")
                return
            new_balance = int(balance_row[0] or 0)
            await db.commit()
    except Exception as exc:
        print(f"Referral reward recovery failed for invitee {invitee_id}: {str(exc)[:200]}")
        await message.answer("⚠️ Не удалось восстановить награду. Проверь логи Railway.")
        return

    await message.answer(
        "✅ <b>Реферальная награда восстановлена!</b>\n"
        f"👤 Пригласивший: <code>{referrer_id}</code>\n"
        f"👥 Покупатель: <code>{invitee_id}</code>\n"
        "➕ Начислено: <b>+20 ₽</b>\n"
        f"💰 Новый баланс: <b>{new_balance} ₽</b>",
        parse_mode="HTML"
    )
    try:
        await bot.send_message(
            referrer_id,
            "💸 <b>Тебе восстановлена награда за первую покупку друга!</b>\n"
            "🎉 Начислено: <b>+20 ₽</b>\n"
            f"💰 Твой бонусный баланс: <b>{new_balance} ₽</b>",
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Referral reward recovery notification failed for {referrer_id}: {str(exc)[:200]}")


@dp.message(Command("promo"))
async def redeem_promo(message: Message):
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2:
        await message.answer("Формат: /promo ПРОМОКОД")
        return

    code = parts[1].strip().upper()
    if not code or len(code) > 32:
        await message.answer("❌ Некорректный промокод.")
        return

    await save_user(message.from_user)
    now = datetime.now(timezone.utc)
    try:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("BEGIN IMMEDIATE")
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM promo_codes WHERE code = ?", (code,)
            )
            promo = await cursor.fetchone()
            if not promo:
                await db.rollback()
                await message.answer("❌ Такой промокод не найден.")
                return

            if promo["expires_at"]:
                expiry = datetime.fromisoformat(promo["expires_at"])
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
                if expiry <= now:
                    await db.rollback()
                    await message.answer("⌛ Срок действия промокода истёк.")
                    return

            if int(promo["uses_count"]) >= int(promo["max_uses"]):
                await db.rollback()
                await message.answer("❌ Лимит активаций этого промокода исчерпан.")
                return

            cursor = await db.execute(
                "SELECT 1 FROM promo_redemptions WHERE code = ? AND tg_id = ?",
                (code, message.from_user.id)
            )
            if await cursor.fetchone():
                await db.rollback()
                await message.answer("ℹ️ Ты уже активировал этот промокод.")
                return

            cursor = await db.execute(
                "SELECT subscription_until FROM users WHERE tg_id = ?",
                (message.from_user.id,)
            )
            user_row = await cursor.fetchone()
            start_at = now
            if user_row and user_row[0]:
                current_end = datetime.fromisoformat(user_row[0])
                if current_end.tzinfo is None:
                    current_end = current_end.replace(tzinfo=timezone.utc)
                if current_end > now:
                    start_at = current_end

            new_end = start_at + timedelta(days=int(promo["days"]))
            await db.execute(
                "UPDATE users SET subscription_until = ? WHERE tg_id = ?",
                (new_end.isoformat(), message.from_user.id)
            )
            await db.execute(
                "INSERT INTO promo_redemptions (code, tg_id) VALUES (?, ?)",
                (code, message.from_user.id)
            )
            await db.execute(
                "UPDATE promo_codes SET uses_count = uses_count + 1 WHERE code = ?",
                (code,)
            )
            await db.commit()

        link, error = await vpn_link_or_error(message.from_user.id, new_end)
        result = (
            "\n\nНажми кнопку ниже, чтобы добавить VPN в Happ."
            if link else f"\n⚠️ {escape(error or 'Не удалось обновить VPN-ссылку')}"
        )
        await message.answer(
            "🎉 <b>ПРОМОКОД АКТИВИРОВАН!</b>\n"
            f"🎟 Код: <b>{escape(code)}</b>\n"
            f"➕ Начислено дней: <b>{int(promo['days'])}</b>\n"
            f"📅 Подписка действует до: <b>{format_date(new_end.isoformat())}</b>"
            + result,
            parse_mode="HTML",
            reply_markup=navigation_menu(
                back_callback="gifts_bonus",
                back_text="⬅️ Подарки и бонусы",
                extra_rows=[[happ_import_button(link)]] if link else []
            )
        )
    except Exception as exc:
        print(f"Promo redemption failed for {message.from_user.id}: {str(exc)[:200]}")
        await message.answer("⚠️ Не удалось активировать промокод. Попробуй позже или напиши в поддержку.")


@dp.callback_query(F.data == "admin_promo_help")
async def admin_promo_help(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await callback.message.answer(
        "🎟 <b>УПРАВЛЕНИЕ ПРОМОКОДАМИ</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "<b>Создать:</b>\n"
        "<code>/promocreate CODE DAYS USES</code>\n"
        "Например: <code>/promocreate KYLE2026 7 100</code>\n\n"
        "<b>Создать с датой окончания (UTC):</b>\n"
        "<code>/promocreate CODE DAYS USES YYYY-MM-DD</code>\n\n"
        "<b>Список и статистика:</b> <code>/promos</code>\n"
        "Промокод можно активировать один раз на пользователя.",
        reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель"),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.message(Command("promocreate"))
async def create_promo(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return
    parts = (message.text or "").split()
    if len(parts) not in (4, 5):
        await message.answer(
            "Формат: /promocreate CODE DAYS USES [YYYY-MM-DD]\n"
            "Пример: /promocreate KYLE2026 7 100"
        )
        return
    code = parts[1].upper()
    if not code.isascii() or not all(ch.isalnum() or ch in "_-" for ch in code) or not 3 <= len(code) <= 32:
        await message.answer("❌ Код: от 3 до 32 символов, только латинские буквы, цифры, _ и -.")
        return
    try:
        days = int(parts[2])
        uses = int(parts[3])
        if not 1 <= days <= 3650 or not 1 <= uses <= 1000000:
            raise ValueError
        expires_at = None
        if len(parts) == 5:
            expires_at = datetime.strptime(parts[4], "%Y-%m-%d").replace(
                hour=23, minute=59, second=59, tzinfo=timezone.utc
            ).isoformat()
            if datetime.fromisoformat(expires_at) <= datetime.now(timezone.utc):
                raise ValueError
    except ValueError:
        await message.answer("❌ Проверь дни, лимит активаций и дату YYYY-MM-DD.")
        return

    try:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                """
                INSERT INTO promo_codes (code, days, max_uses, expires_at, created_by)
                VALUES (?, ?, ?, ?, ?)
                """,
                (code, days, uses, expires_at, message.from_user.id)
            )
            await db.commit()
    except aiosqlite.IntegrityError:
        await message.answer("❌ Такой промокод уже существует. Используй другое название.")
        return

    await message.answer(
        "✅ <b>Промокод создан!</b>\n"
        f"🎟 Код: <code>{escape(code)}</code>\n"
        f"➕ Бонус: <b>{days} дней</b>\n"
        f"🔢 Активаций: <b>до {uses}</b>\n"
        f"⌛ До: <b>{format_date(expires_at) if expires_at else 'без срока'}</b>",
        parse_mode="HTML"
    )


@dp.message(Command("promos"))
async def list_promos(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT code, days, max_uses, uses_count, expires_at FROM promo_codes ORDER BY created_at DESC LIMIT 30"
        )
        promos = await cursor.fetchall()
    if not promos:
        await message.answer("🎟 Промокодов пока нет.")
        return
    lines = ["🎟 <b>ПРОМОКОДЫ KYLE VPN</b>", ""]
    for promo in promos:
        state = "🟢 активен" if int(promo["uses_count"]) < int(promo["max_uses"]) else "🔴 лимит исчерпан"
        if promo["expires_at"] and datetime.fromisoformat(promo["expires_at"]) <= datetime.now(timezone.utc):
            state = "⌛ истёк"
        lines.append(
            f"• <code>{escape(promo['code'])}</code> — +{promo['days']} дн.\n"
            f"  Использовано: {promo['uses_count']}/{promo['max_uses']} · {state}"
        )
    await message.answer("\n".join(lines), parse_mode="HTML")



@dp.message(Command("promorevoke"))
async def revoke_promo_days(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return

    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer(
            "Формат: /promorevoke TELEGRAM_ID CODE\n"
            "Пример: /promorevoke 123456789 KYLE2026\n\n"
            "Команда снимет бонусные дни этого промокода, не удаляя остальные дни подписки."
        )
        return

    try:
        target_id = int(parts[1])
    except ValueError:
        await message.answer("❌ Telegram ID должен быть числом.")
        return
    code = parts[2].strip().upper()
    now = datetime.now(timezone.utc)

    try:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("BEGIN IMMEDIATE")
            db.row_factory = aiosqlite.Row

            cursor = await db.execute(
                """
                SELECT r.code, r.tg_id, r.revoked_at, p.days
                FROM promo_redemptions r
                JOIN promo_codes p ON p.code = r.code
                WHERE r.code = ? AND r.tg_id = ?
                """,
                (code, target_id)
            )
            redemption = await cursor.fetchone()
            if not redemption:
                await db.rollback()
                await message.answer("❌ Активация этого промокода у пользователя не найдена.")
                return
            if redemption["revoked_at"]:
                await db.rollback()
                await message.answer("ℹ️ Бонус по этому промокоду уже был отменён.")
                return

            cursor = await db.execute(
                "SELECT subscription_until FROM users WHERE tg_id = ?",
                (target_id,)
            )
            user_row = await cursor.fetchone()
            if not user_row or not user_row[0]:
                await db.rollback()
                await message.answer("❌ У пользователя нет даты окончания подписки.")
                return

            current_end = datetime.fromisoformat(user_row[0])
            if current_end.tzinfo is None:
                current_end = current_end.replace(tzinfo=timezone.utc)
            new_end = current_end - timedelta(days=int(redemption["days"]))

            await db.execute(
                "UPDATE users SET subscription_until = ? WHERE tg_id = ?",
                (new_end.isoformat(), target_id)
            )
            await db.execute(
                "UPDATE promo_redemptions SET revoked_at = ? WHERE code = ? AND tg_id = ?",
                (now.isoformat(), code, target_id)
            )
            await db.commit()

        link, error = await vpn_link_or_error(target_id, new_end)
        status = (
            "VPN-срок синхронизирован с сервером."
            if link else f"⚠️ Не удалось синхронизировать сервер: {escape(error or 'ошибка')}. Проверь подключение вручную."
        )
        await message.answer(
            "↩️ <b>БОНУС ПРОМОКОДА ОТМЕНЁН</b>\n"
            f"Пользователь: <code>{target_id}</code>\n"
            f"Промокод: <code>{escape(code)}</code>\n"
            f"Снято дней: <b>{int(redemption['days'])}</b>\n"
            f"Новая дата окончания: <b>{format_date(new_end.isoformat())}</b>\n"
            f"{status}",
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Promo revoke failed for {target_id} / {code}: {str(exc)[:200]}")
        await message.answer("⚠️ Не удалось отменить бонус. Проверь логи Railway.")


@dp.message(Command("shop"))
@dp.callback_query(F.data == "shop")
async def shop(event):
    user_id = event.from_user.id
    block_reason = await get_subscription_renewal_block_reason(user_id)
    if block_reason:
        if isinstance(event, Message):
            await event.answer(
                block_reason,
                reply_markup=renewal_prompt_keyboard(),
                parse_mode="HTML"
            )
        else:
            await event.message.edit_text(
                block_reason,
                reply_markup=renewal_prompt_keyboard(),
                parse_mode="HTML"
            )
            await event.answer()
        return

    text = (
        " 🎄 <b>ЗИМНИЕ ТАРИФЫ KYLE VPN</b>\n"
        " ✧ ━━━━━━━━━━━━━ ✧\n"
        "Выбери подходящий срок подписки и оставайся на связи в новом году.\n\n"
        "📱 До 3 одновременных подключений на одной подписке.\n"
        "✨ После оплаты срок автоматически добавится к текущему.\n"
        " Надёжное подключение каждый день."
    )

    if isinstance(event, Message):
        await event.answer(text, reply_markup=shop_menu(), parse_mode="HTML")
    else:
        await event.message.edit_text(
            text, reply_markup=shop_menu(), parse_mode="HTML"
        )
        await event.answer()


@dp.message(Command("referral"))
async def referral_command(message: Message):
    await show_referral(message)


@dp.callback_query(F.data == "referral")
async def referral(callback: CallbackQuery):
    await show_referral(callback)


async def show_referral(event):
    user = await get_user(event.from_user.id)
    if not user:
        await save_user(event.from_user)

    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT COUNT(*) FROM users WHERE referred_by = ?",
            (event.from_user.id,)
        )
        referrals_count = (await cursor.fetchone())[0]
        cursor = await db.execute(
            "SELECT COUNT(*) FROM referral_purchase_rewards WHERE referrer_tg_id = ?",
            (event.from_user.id,)
        )
        paid_referrals_count = (await cursor.fetchone())[0]
        cursor = await db.execute(
            """
            SELECT COALESCE(SUM(amount), 0)
            FROM bonus_transactions
            WHERE tg_id = ?
              AND (
                  reason = 'Приглашение нового пользователя'
                  OR reason LIKE 'Первая покупка приглашённого пользователя %'
                  OR reason LIKE 'Восстановление награды за первую покупку приглашённого %'
              )
            """,
            (event.from_user.id,)
        )
        referral_earned = int((await cursor.fetchone())[0] or 0)

    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{event.from_user.id}"
    text = (
        " <b>ПРИГЛАШАЙ ДРУЗЕЙ — ПОЛУЧАЙ БОНУСЫ</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "Приглашай друзей и получай приятные бонусы!\n\n"
        "🎁 <b>Твои награды:</b>\n"
        "• +10 ₽ — за регистрацию нового друга по твоей ссылке.\n"
        "• +20 ₽ — когда друг впервые оплачивает собственную подписку деньгами.\n"
        "🔒 Каждая награда начисляется только один раз. Покупки за бонусы и подарочные заказы не учитываются.\n"
        "💳 Бонусные рубли можно потратить на покупку VPN-тарифа.\n\n"
        f"👥 Друзья: <b>{referrals_count}</b> · Оплатили: <b>{paid_referrals_count}</b>\n"
        f"💰 Заработано: <b>{referral_earned} ₽</b>\n\n"
        f"🔗 <b>Твоя ссылка:</b>\n<code>{link}</code>"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="⬅️ Подарки и бонусы", callback_data="gifts_bonus"),
            InlineKeyboardButton(
                text="📤 Поделиться",
                url=f"https://t.me/share/url?url={link}&text=Попробуй%20KYLE%20VPN!"
            )
        ]
    ])
    if isinstance(event, Message):
        await event.answer(text, reply_markup=keyboard, parse_mode="HTML")
    else:
        await event.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        await event.answer()

@dp.callback_query(F.data == "gifts_bonus")
async def gifts_bonus(callback: CallbackQuery):
    await clear_renewal_authorization(callback.from_user.id)
    await cleanup_previous_bot_messages(
        callback.message.chat.id,
        exclude_message_id=callback.message.message_id
    )
    await remember_bot_message(
        callback.message.chat.id,
        callback.message.message_id
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🧪 Пробник", callback_data="trial"),
            InlineKeyboardButton(text="💎 Бонус дня", callback_data="daily_bonus")
        ],
        [
            InlineKeyboardButton(text="🛍 Мои подарки", callback_data="my_gifts"),
            InlineKeyboardButton(text="🎟️ Промокод", callback_data="promo_info")
        ],
        [
            InlineKeyboardButton(text="🎁 Подарить VPN", callback_data="gift_shop"),
            InlineKeyboardButton(text="🎡 Колесо удачи", callback_data="wheel")
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="home"),
            InlineKeyboardButton(text="👥 Пригласить", callback_data="referral")
        ],
        [
            InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")
        ]
    ])
    await callback.message.edit_text(
        " 🎁 <b>НОВОГОДНИЕ ПОДАРКИ И БОНУСЫ</b>\n"
        " ✧ ━━━━━━━━━━━━━ ✧\n"
        "Здесь собраны подарочные подписки, бонусы и специальные возможности.\n\n"
        "✨ Выбирай, чем порадуешь себя или друзей:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await callback.answer()


DAILY_BONUS_REWARDS = (5, 7, 10, 12, 15, 20, 30)


async def daily_bonus_status(tg_id):
    today = datetime.now(timezone.utc).date()
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT last_claim_date, streak FROM daily_bonus_claims WHERE tg_id = ?",
            (tg_id,)
        )
        row = await cursor.fetchone()

    if not row:
        return True, 1, DAILY_BONUS_REWARDS[0]
    try:
        last_date = datetime.fromisoformat(row[0]).date()
    except (TypeError, ValueError):
        return True, 1, DAILY_BONUS_REWARDS[0]
    if last_date == today:
        return False, min(max(int(row[1] or 1), 1), 7), 0
    if last_date == today - timedelta(days=1):
        next_streak = int(row[1] or 1) + 1
        if next_streak > 7:
            next_streak = 1
    else:
        next_streak = 1
    return True, next_streak, DAILY_BONUS_REWARDS[next_streak - 1]


@dp.callback_query(F.data == "daily_bonus")
async def daily_bonus_open(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)
    if not user:
        await save_user(callback.from_user)
        user = await get_user(callback.from_user.id)
    available, streak, reward = await daily_bonus_status(callback.from_user.id)
    balance = await get_bonus_balance(callback.from_user.id)
    if available:
        status = f"🎁 Сегодня доступно: <b>+{reward} ₽</b>\n🔥 День серии: <b>{streak}/7</b>"
        claim_rows = [[InlineKeyboardButton(text=f"🎁 Забрать +{reward} ₽", callback_data="daily_bonus_claim")]]
    else:
        status = (
            "✅ Сегодняшний бонус уже получен!\n"
            f"🔥 Текущая серия: <b>{streak}/7</b>\n"
            "⏳ Новый бонус будет доступен после 00:00 UTC."
        )
        claim_rows = []
    await callback.message.edit_text(
        "🎁 <b>ЕЖЕДНЕВНЫЙ БОНУС KYLE VPN</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "Заходи каждый день и получай бонусные рубли!\n\n"
        "🎯 <b>Награды за 7 дней:</b>\n"
        "1 день — 5 ₽ · 2 день — 7 ₽ · 3 день — 10 ₽\n"
        "4 день — 12 ₽ · 5 день — 15 ₽ · 6 день — 20 ₽\n"
        "7 день — <b>30 ₽ 💎</b>\n\n"
        f"{status}\n\n"
        f"💰 Бонусный баланс: <b>{balance} ₽</b>\n"
        "<i>Пропустишь календарный день — серия начнётся заново. После 7-го дня цикл повторяется.</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=claim_rows + [[
            InlineKeyboardButton(text="⬅️ Подарки и бонусы", callback_data="gifts_bonus")
        ]]),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "daily_bonus_claim")
async def daily_bonus_claim(callback: CallbackQuery):
    today = datetime.now(timezone.utc).date()
    today_text = today.isoformat()
    streak = 1
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("BEGIN IMMEDIATE")
        cursor = await db.execute(
            "SELECT last_claim_date, streak FROM daily_bonus_claims WHERE tg_id = ?",
            (callback.from_user.id,)
        )
        row = await cursor.fetchone()
        if row:
            try:
                last_date = datetime.fromisoformat(row[0]).date()
            except (TypeError, ValueError):
                last_date = None
            if last_date == today:
                await db.rollback()
                await callback.answer("Сегодня ты уже забрал ежедневный бонус!", show_alert=True)
                return
            if last_date == today - timedelta(days=1):
                streak = int(row[1] or 1) + 1
                if streak > 7:
                    streak = 1
        reward = DAILY_BONUS_REWARDS[streak - 1]
        await db.execute(
            """
            INSERT INTO daily_bonus_claims (tg_id, last_claim_date, streak)
            VALUES (?, ?, ?)
            ON CONFLICT(tg_id) DO UPDATE SET
                last_claim_date = excluded.last_claim_date,
                streak = excluded.streak
            """,
            (callback.from_user.id, today_text, streak)
        )
        await db.execute(
            "UPDATE users SET balance = COALESCE(balance, 0) + ? WHERE tg_id = ?",
            (reward, callback.from_user.id)
        )
        await db.execute(
            "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
            (callback.from_user.id, reward, f"Ежедневный бонус · день {streak}/7")
        )
        cursor = await db.execute("SELECT balance FROM users WHERE tg_id = ?", (callback.from_user.id,))
        balance_row = await cursor.fetchone()
        balance = int(balance_row[0] or 0) if balance_row else reward
        await db.commit()
    await callback.message.edit_text(
        "🎉 <b>ЕЖЕДНЕВНЫЙ БОНУС ПОЛУЧЕН!</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"🎁 Начислено: <b>+{reward} ₽</b>\n"
        f"🔥 Серия: <b>{streak}/7 дней</b>\n"
        f"💰 Бонусный баланс: <b>{balance} ₽</b>\n\n"
        "Возвращайся завтра за следующей наградой! 💜",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎁 К ежедневным бонусам", callback_data="daily_bonus")],
            [InlineKeyboardButton(text="⬅️ Подарки и бонусы", callback_data="gifts_bonus")]
        ]),
        parse_mode="HTML"
    )
    await callback.answer(f"+{reward} ₽ начислено!")


@dp.callback_query(F.data == "trial")
async def trial(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)
    if not user:
        await save_user(callback.from_user)
        user = await get_user(callback.from_user.id)

    if user["trial_used"]:
        await callback.answer(
            "Пробный период уже активирован. Перейдите во вкладку «Подключение» в главном меню 💜",
            show_alert=True
        )
        return

    end = await activate_subscription(callback.from_user.id, TRIAL_HOURS / 24)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "UPDATE users SET trial_used = 1 WHERE tg_id = ?",
            (callback.from_user.id,)
        )
        await db.commit()

    vpn_link, vpn_error = await vpn_link_or_error(callback.from_user.id, end)
    vpn_details = (
        "\n\n📱 Для подключения открой «Мои подключения» и выбери нужное приложение.\n"
        "Для HAPP используй кнопку импорта подписки. Не добавляй одновременно и подписку, и ручной ключ — появятся дубли."
        if vpn_link else f"\n⚠️ {escape(vpn_error or 'Не удалось получить ссылку подключения')}"
    )

    await callback.message.edit_text(
        " <b>ПРОБНЫЙ ДОСТУП АКТИВИРОВАН!</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "⏱ Срок: <b>24 часа</b>\n"
        f"📅 До: <b>{format_date(end.isoformat())}</b>"
        + vpn_details,
        reply_markup=navigation_menu(
            back_callback="gifts_bonus",
            back_text="⬅️ Подарки и бонусы",
            extra_rows=(
                [[happ_import_button(vpn_link)]] if vpn_link else []
            ) + [[
                InlineKeyboardButton(text="👤 Мой кабинет", callback_data="profile"),
                InlineKeyboardButton(text=" Тарифы", callback_data="shop")
            ]]
        ),
        parse_mode="HTML"
    )
    await callback.answer("Пробный период активирован!")


@dp.callback_query(F.data == "gift_shop")
async def gift_shop(callback: CallbackQuery):
    block_reason = await get_subscription_renewal_block_reason(callback.from_user.id)
    if block_reason:
        await callback.message.edit_text(
            block_reason,
            reply_markup=gift_renewal_prompt_keyboard(),
            parse_mode="HTML"
        )
        await callback.answer()
        return

    short_names = {
        "STANDARD": "STD",
        "COMFORT": "COMF",
        "OPTIMUM": "OPT",
        "PLUS": "PLUS",
        "ADVANCED": "ADV",
        "PREMIUM": "PREM",
        "EXPERT": "EXP",
        "PRO": "PRO",
        "VIP": "VIP",
        "MAX": "MAX",
        "ULTRA": "ULTRA",
        "LEGEND": "LEG",
        "ELITE": "ELITE",
        "INFINITY": "INF",
    }
    tariff_buttons = []
    for key, tariff in TARIFFS.items():
        name = tariff["name"].split(" · ")[0]
        label = short_names.get(name, name[:5].upper())
        tariff_buttons.append(
            InlineKeyboardButton(
                text=f"{label} · {key}м · {tariff_button_price(tariff)}",
                callback_data=f"gift_buy_{key}"
            )
        )

    rows = [
        tariff_buttons[index:index + 2]
        for index in range(0, len(tariff_buttons), 2)
    ]
    rows.append([InlineKeyboardButton(text="⬅️ Подарки и бонусы", callback_data="gifts_bonus")])

    await callback.message.edit_text(
        "🎁 <b>ПОДАРОЧНЫЕ ТАРИФЫ KYLE VPN</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "Выбери срок подарочной подписки.\n"
        "После оплаты получишь ссылку для отправки другу.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("gift_buy_"))
async def gift_buy(callback: CallbackQuery):
    key = callback.data.replace("gift_buy_", "")
    tariff = TARIFFS.get(key)
    if not tariff:
        await callback.answer("Тариф не найден.", show_alert=True)
        return
    block_reason = await get_subscription_renewal_block_reason(callback.from_user.id)
    if block_reason:
        await callback.message.edit_text(
            block_reason,
            reply_markup=gift_renewal_prompt_keyboard(),
            parse_mode="HTML"
        )
        await callback.answer()
        return
    user = await get_user(callback.from_user.id)
    balance = await get_bonus_balance(callback.from_user.id)
    await callback.message.edit_text(
        " <b>ОФОРМЛЕНИЕ ПОДАРКА KYLE VPN</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"📦 Тариф: <b>{tariff['name']}</b>\n"
        f"💳 Стоимость: {tariff_price_html(tariff)}\n"
        f"💰 Твой бонусный баланс: <b>{balance} ₽</b>\n\n"
        "Выбери способ оплаты:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text=f"⭐ Stars · {tariff['stars']}", callback_data=f"gift_stars_buy_{key}"),
                InlineKeyboardButton(text=f"💰 Бонусы · {tariff['price']} ₽", callback_data=f"gift_bonus_buy_{key}")
            ],
            [
                InlineKeyboardButton(text="⬅️ Тарифы", callback_data="gift_shop"),
                InlineKeyboardButton(text="💳 Оплата", callback_data=f"gift_regular_buy_{key}")
            ]
        ]),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("gift_stars_buy_"))
async def gift_stars_buy(callback: CallbackQuery):
    key = callback.data.replace("gift_stars_buy_", "")
    tariff = TARIFFS.get(key)
    if not tariff:
        await callback.answer("Тариф не найден.", show_alert=True)
        return

    block_reason = await get_subscription_renewal_block_reason(callback.from_user.id)
    if block_reason:
        await callback.message.edit_text(
            block_reason,
            reply_markup=gift_renewal_prompt_keyboard(),
            parse_mode="HTML"
        )
        await callback.answer()
        return

    await save_user(callback.from_user)
    payload = f"kyle_gift_stars_{callback.from_user.id}_{key}_{uuid.uuid4().hex}"
    cancel_token = uuid.uuid4().hex[:16]
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT INTO payments (payload, tg_id, tariff_key, amount, currency, status, order_type, cancel_token) "
            "VALUES (?, ?, ?, ?, 'XTR', 'pending', 'gift', ?)",
            (payload, callback.from_user.id, key, tariff["stars"], cancel_token)
        )
        await db.commit()

    try:
        invoice_message = await bot.send_invoice(
            chat_id=callback.from_user.id,
            title=f"KYLE VPN — Подарок {tariff['name']}",
            description=f"Подарочная подписка KYLE VPN на {tariff['days']} дней.",
            payload=payload,
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=f"Подарок {tariff['name']}", amount=tariff["stars"])]
        )
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "UPDATE payments SET invoice_message_id = ? WHERE payload = ? AND tg_id = ?",
                (invoice_message.message_id, payload, callback.from_user.id)
            )
            await db.commit()
        await callback.answer("Счёт на подарок в Telegram Stars отправлен.")
        try:
            await bot.send_message(
                chat_id=callback.from_user.id,
                text="Если передумал оплачивать подарок, заказ можно отменить кнопкой ниже.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="❌ Отменить заказ", callback_data=f"stars_cancel_{cancel_token}")
                ]])
            )
        except Exception as prompt_exc:
            print(f"Gift Stars cancel prompt failed for {callback.from_user.id}: {str(prompt_exc)[:180]}")
    except Exception as exc:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "UPDATE payments SET status = 'failed' WHERE payload = ? AND status = 'pending'",
                (payload,)
            )
            await db.commit()
        print(f"Gift Telegram Stars invoice failed for {callback.from_user.id}: {str(exc)[:180]}")
        await callback.answer("Не удалось создать счёт. Попробуй ещё раз.", show_alert=True)


@dp.callback_query(F.data.startswith("gift_bonus_buy_"))
async def gift_bonus_buy(callback: CallbackQuery):
    key = callback.data.replace("gift_bonus_buy_", "")
    tariff = TARIFFS.get(key)
    if not tariff:
        await callback.answer("Тариф не найден.", show_alert=True)
        return
    block_reason = await get_subscription_renewal_block_reason(callback.from_user.id)
    if block_reason:
        await callback.message.edit_text(
            block_reason,
            reply_markup=gift_renewal_prompt_keyboard(),
            parse_mode="HTML"
        )
        await callback.answer()
        return
    await save_user(callback.from_user)
    code = secrets.token_urlsafe(9).replace("-", "").replace("_", "")
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(days=30)).isoformat()
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("BEGIN IMMEDIATE")
        cursor = await db.execute(
            "SELECT balance FROM users WHERE tg_id = ?",
            (callback.from_user.id,)
        )
        row = await cursor.fetchone()
        balance = int(row[0] or 0) if row else 0
        if balance < tariff["price"]:
            await db.rollback()
            await callback.answer(
                f"Недостаточно бонусов: {balance} ₽ из {tariff['price']} ₽.",
                show_alert=True
            )
            return
        cursor = await db.execute(
            "UPDATE users SET balance = balance - ? WHERE tg_id = ? AND balance >= ?",
            (tariff["price"], callback.from_user.id, tariff["price"])
        )
        if cursor.rowcount != 1:
            await db.rollback()
            await callback.answer("Не удалось списать бонусы. Попробуй ещё раз.", show_alert=True)
            return
        await db.execute(
            "INSERT INTO gift_orders (code, buyer_tg_id, tariff_key, amount, payment_method, status, expires_at) "
            "VALUES (?, ?, ?, ?, 'bonus', 'available', ?)",
            (code, callback.from_user.id, key, tariff["price"], expires_at)
        )
        await db.execute(
            "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
            (callback.from_user.id, -tariff["price"], f"Покупка подарка KYLE VPN · {tariff['name']}")
        )
        await db.execute(
            "DELETE FROM renewal_authorizations WHERE tg_id = ?",
            (callback.from_user.id,)
        )
        await db.commit()
    link = await make_gift_link(code)
    await callback.message.edit_text(
        "🎁 <b>ТВОЙ ПОДАРОК ГОТОВ!</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"📦 Подписка: <b>{tariff['name']}</b>\n"
        f"💸 Списано: <b>{tariff['price']} ₽</b> бонусами\n"
        "⏳ Ссылка действует 30 дней.\n\n"
        f"🔗 <code>{escape(link)}</code>\n\n"
        "Перешли ссылку другу. Он откроет бота и нажмёт «Активировать подарок».",
        reply_markup=gift_share_keyboard(link),
        parse_mode="HTML"
    )
    await callback.answer("Подарок создан!")


@dp.callback_query(F.data.startswith("gift_regular_buy_"))
async def gift_regular_buy(callback: CallbackQuery):
    key = callback.data.replace("gift_regular_buy_", "")
    tariff = TARIFFS.get(key)
    if not tariff:
        await callback.answer("Тариф не найден.", show_alert=True)
        return
    block_reason = await get_subscription_renewal_block_reason(callback.from_user.id)
    if block_reason:
        await callback.message.edit_text(
            block_reason,
            reply_markup=gift_renewal_prompt_keyboard(),
            parse_mode="HTML"
        )
        await callback.answer()
        return
    await save_user(callback.from_user)
    code = secrets.token_urlsafe(9).replace("-", "").replace("_", "")
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("BEGIN IMMEDIATE")
        cursor = await db.execute(
            "INSERT INTO gift_orders (code, buyer_tg_id, tariff_key, amount, payment_method, status) "
            "VALUES (?, ?, ?, ?, 'manual', 'pending_payment')",
            (code, callback.from_user.id, key, tariff["price"])
        )
        gift_id = cursor.lastrowid
        cursor = await db.execute(
            "INSERT INTO manual_orders (tg_id, tariff_key, amount, status, order_type, gift_order_id) "
            "VALUES (?, ?, ?, 'awaiting_payment', 'gift', ?)",
            (callback.from_user.id, key, tariff["price"], gift_id)
        )
        manual_id = cursor.lastrowid
        await db.execute(
            "DELETE FROM renewal_authorizations WHERE tg_id = ?",
            (callback.from_user.id,)
        )
        await db.commit()
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="⬅️ К оплате", callback_data=f"gift_buy_{key}"),
            InlineKeyboardButton(text="✅ Я оплатил", callback_data=f"order_report_{manual_id}")
        ],
        [
            InlineKeyboardButton(text="⬅️ К подаркам", callback_data="gifts_bonus"),
            InlineKeyboardButton(text="🆘 Чат поддержки", url="https://t.me/denisabi")
        ]
    ])
    await callback.message.edit_text(
        "🎁 <b>ОПЛАТА ПОДАРКА</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"📦 Тариф: <b>{tariff['name']}</b>\n"
        f"💳 К оплате: {tariff_price_html(tariff)}\n"
        f"🧾 Заявка: <code>#{manual_id}</code>\n\n"
        "После перевода нажми «Я оплатил» — мы проверим поступление средств "
        "и после подтверждения автоматически пришлём тебе готовую ссылку на подарок.\n\n"
        "<b>Реквизиты для оплаты:</b>\n"
        "✦ <code>2204321425276680</code> ✦\n\n"
        "Для удобства, можешь также уточнить реквизиты в поддержке 💜",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await callback.answer("Заявка на подарок создана.")


@dp.callback_query(F.data == "my_gifts")
async def my_gifts(callback: CallbackQuery):
    buyer_id = callback.from_user.id
    now = datetime.now(timezone.utc)

    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, code, tariff_key, amount, status, created_at,
                   expires_at, redeemed_at
            FROM gift_orders
            WHERE buyer_tg_id = ?
            ORDER BY id DESC
            LIMIT 20
            """,
            (buyer_id,)
        )
        gifts = await cursor.fetchall()

    if not gifts:
        await callback.message.edit_text(
            "🎁 <b>МОИ ПОДАРКИ</b>\n"
            " ━━━━━━━━━━━━━ \n"
            "Здесь будут отображаться подарочные подписки, которые ты оформил.\n\n"
            "Пока подарков нет — самое время порадовать друга!",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [
                    InlineKeyboardButton(text="⬅️ Подарки и бонусы", callback_data="gifts_bonus"),
                    InlineKeyboardButton(text="🎁 Подарить", callback_data="gift_shop")
                ]
            ]),
            parse_mode="HTML"
        )
        await callback.answer()
        return

    lines = [
        "🎁 <b>МОИ ПОДАРКИ</b>",
        " ━━━━━━━━━━━━━ "
    ]
    rows = []
    expired_ids = []

    for gift in gifts:
        tariff = TARIFFS.get(gift["tariff_key"], {})
        tariff_name = tariff.get("name", "VPN")
        status = gift["status"]

        if status == "available" and gift["expires_at"]:
            try:
                expiry = datetime.fromisoformat(gift["expires_at"])
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
                if expiry <= now:
                    status = "expired"
                    expired_ids.append(gift["id"])
            except ValueError:
                pass

        status_labels = {
            "pending_payment": "🕓 Ожидает оплаты",
            "available": "🟢 Ожидает активации",
            "redeeming": "⚙️ Активируется",
            "redeemed": "✅ Активирован",
            "expired": "⌛ Срок действия истёк",
            "rejected": "❌ Оплата отклонена",
            "refunded": "💰 Возвращён покупателю"
        }
        lines.extend([
            "",
            f"<b>Подарок #{gift['id']} · {escape(tariff_name)}</b>",
            f"💳 Стоимость: <b>{int(gift['amount'])} ₽</b>",
            f"📅 Покупка: {format_date(gift['created_at'])}",
            f"Статус: <b>{status_labels.get(status, 'Статус уточняется')}</b>"
        ])
        if status == "redeemed" and gift["redeemed_at"]:
            lines.append(f"🎉 Активирован: {format_date(gift['redeemed_at'])}")
        elif status == "available":
            rows.append([
                InlineKeyboardButton(
                    text=f"🔗 Получить ссылку · #{gift['id']}",
                    callback_data=f"gift_link_{gift['id']}"
                )
            ])

    if expired_ids:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.executemany(
                "UPDATE gift_orders SET status = 'expired' WHERE id = ? AND status = 'available'",
                [(gift_id,) for gift_id in expired_ids]
            )
            await db.commit()

    rows.append([
        InlineKeyboardButton(text="⬅️ Подарки и бонусы", callback_data="gifts_bonus"),
        InlineKeyboardButton(text="🎁 Подарить", callback_data="gift_shop")
    ])
    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("gift_link_"))
async def gift_link_again(callback: CallbackQuery):
    try:
        gift_id = int(callback.data.replace("gift_link_", "", 1))
    except ValueError:
        await callback.answer("Некорректный номер подарка.", show_alert=True)
        return

    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM gift_orders WHERE id = ? AND buyer_tg_id = ?",
            (gift_id, callback.from_user.id)
        )
        gift = await cursor.fetchone()

    if not gift or gift["status"] != "available":
        await callback.answer("Ссылка недоступна: подарок уже активирован или ожидает оплаты.", show_alert=True)
        return

    if gift["expires_at"]:
        try:
            expiry = datetime.fromisoformat(gift["expires_at"])
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= datetime.now(timezone.utc):
                async with aiosqlite.connect(DB_NAME) as db:
                    await db.execute(
                        "UPDATE gift_orders SET status = 'expired' WHERE id = ? AND status = 'available'",
                        (gift_id,)
                    )
                    await db.commit()
                await callback.answer("Срок действия подарка истёк.", show_alert=True)
                return
        except ValueError:
            await callback.answer("Не удалось проверить срок подарка. Напиши в поддержку.", show_alert=True)
            return

    tariff = TARIFFS.get(gift["tariff_key"], {})
    link = await make_gift_link(gift["code"])
    await callback.message.edit_text(
        "🎁 <b>ТВОЙ ПОДАРОК ГОТОВ К ОТПРАВКЕ</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"📦 Тариф: <b>{escape(tariff.get('name', 'VPN'))}</b>\n"
        f"📅 Куплен: <b>{format_date(gift['created_at'])}</b>\n"
        "⏳ Ссылка действует 30 дней с момента покупки.\n\n"
        f"🔗 <code>{escape(link)}</code>\n\n"
        "Отправь ссылку другу — он сможет активировать подарок в боте.",
        reply_markup=gift_share_keyboard(link),
        parse_mode="HTML"
    )
    await callback.answer("Ссылка на подарок готова!")


@dp.callback_query(F.data.startswith("gift_redeem_"))
async def gift_redeem(callback: CallbackQuery):
    code = callback.data.replace("gift_redeem_", "")
    await save_user(callback.from_user)
    now = datetime.now(timezone.utc)
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE")
        cursor = await db.execute("SELECT * FROM gift_orders WHERE code = ?", (code,))
        gift = await cursor.fetchone()
        if not gift or gift["status"] != "available":
            await db.rollback()
            await callback.answer("Этот подарок недоступен или уже активирован.", show_alert=True)
            return
        if gift["expires_at"]:
            try:
                expiry = datetime.fromisoformat(gift["expires_at"])
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
                if expiry <= now:
                    await db.execute("UPDATE gift_orders SET status = 'expired' WHERE id = ?", (gift["id"],))
                    await db.commit()
                    await callback.answer("Срок действия подарка истёк.", show_alert=True)
                    return
            except ValueError:
                await db.rollback()
                await callback.answer("Не удалось проверить срок подарка. Напиши в поддержку.", show_alert=True)
                return
        tariff = TARIFFS.get(gift["tariff_key"])
        if not tariff:
            await db.rollback()
            await callback.answer("Тариф подарка не найден. Напиши в поддержку.", show_alert=True)
            return
        # Активная подписка не мешает принять подарок:
        # подарочный срок добавляется к текущей дате окончания ниже.

        cursor = await db.execute(
            "UPDATE gift_orders SET status = 'redeeming', redeemed_by = ? WHERE id = ? AND status = 'available'",
            (callback.from_user.id, gift["id"])
        )
        if cursor.rowcount != 1:
            await db.rollback()
            await callback.answer("Подарок уже забрали.", show_alert=True)
            return
        await db.commit()

    try:
        recipient = await get_user(callback.from_user.id)
        start_at = now
        if recipient and recipient["subscription_until"]:
            try:
                current_end = datetime.fromisoformat(recipient["subscription_until"])
                if current_end.tzinfo is None:
                    current_end = current_end.replace(tzinfo=timezone.utc)
                if current_end > now:
                    start_at = current_end
            except ValueError:
                pass
        end = start_at + timedelta(days=tariff["days"])
        vpn_link = await ensure_vpn_client(callback.from_user.id, end)
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "UPDATE gift_orders SET status = 'redeemed', redeemed_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND status = 'redeeming' AND redeemed_by = ?",
                (gift["id"], callback.from_user.id)
            )
            if cursor.rowcount != 1:
                await db.rollback()
                raise RuntimeError("Статус подарка изменился во время активации")
            await db.execute(
                "UPDATE users SET subscription_until = ? WHERE tg_id = ?",
                (end.isoformat(), callback.from_user.id)
            )
            await db.commit()
    except Exception as exc:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "UPDATE gift_orders SET status = 'available', redeemed_by = NULL "
                "WHERE id = ? AND status = 'redeeming' AND redeemed_by = ?",
                (gift["id"], callback.from_user.id)
            )
            await db.commit()
        print(f"Gift redemption failed for gift {gift['id']}: {str(exc)[:220]}")
        await callback.answer("Не удалось активировать VPN. Подарок сохранён, попробуй ещё раз.", show_alert=True)
        return

    await callback.message.edit_text(
        "🎉 <b>ПОДАРОК УСПЕШНО АКТИВИРОВАН!</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"📦 Подписка: <b>{tariff['name']}</b>\n"
        f"📅 Действует до: <b>{format_date(end.isoformat())}</b>\n\n"
        "Нажми кнопку ниже, чтобы открыть подключение и добавить VPN в Happ, V2Ray, INCY или HitWave.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🏠 Главное меню", callback_data="home_gift_success"),
            InlineKeyboardButton(text="🌐 Подключение", callback_data="connection")
        ]]),
        parse_mode="HTML"
    )
    await remember_bot_message(callback.message.chat.id, callback.message.message_id)
    try:
        buyer_notice = await bot.send_message(
            gift["buyer_tg_id"],
            f"🎁 Твой подарок KYLE VPN активирован!\n"
            f"Получатель: <code>{callback.from_user.id}</code>\n"
            f"Тариф: <b>{escape(tariff['name'])}</b>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="Ок", callback_data="home_delete_notice")
            ]]),
            parse_mode="HTML"
        )
        await remember_bot_message(gift["buyer_tg_id"], buyer_notice.message_id)
    except Exception as exc:
        print(f"Gift buyer notification failed: {str(exc)[:160]}")
    await callback.answer("Подарок активирован!")


@dp.callback_query(F.data.startswith("buy_"))
async def buy(callback: CallbackQuery):
    key = callback.data.replace("buy_", "")
    tariff = TARIFFS.get(key)
    if not tariff:
        await callback.answer("Тариф не найден.", show_alert=True)
        return

    block_reason = await get_subscription_renewal_block_reason(callback.from_user.id)
    if block_reason:
        await callback.answer("Продление пока недоступно.", show_alert=True)
        await callback.message.edit_text(
            block_reason,
            reply_markup=renewal_prompt_keyboard(),
            parse_mode="HTML"
        )
        return

    user = await get_user(callback.from_user.id)
    balance = await get_bonus_balance(callback.from_user.id)
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"⭐ Stars · {tariff['stars']} ⭐", callback_data=f"stars_buy_{key}"),
            InlineKeyboardButton(text=f"💰 Бонусы · {tariff['price']} ₽", callback_data=f"bonus_buy_{key}")
        ],
        [
            InlineKeyboardButton(text="⬅️ К тарифам", callback_data="shop"),
            InlineKeyboardButton(text="💳 Перевод", callback_data=f"regular_buy_{key}")
        ],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")]
    ])
    await callback.message.edit_text(
        "🛒 <b>ВЫБОР СПОСОБА ОПЛАТЫ</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "New: Оплата звездами!🫰⭐️\n\n"
        f"📦 Тариф: <b>{tariff['name']}</b>\n"
        f"💳 Стоимость: {tariff_checkout_price_html(tariff)}\n"
        f"💰 Твой бонусный баланс: <b>{balance} ₽</b>\n\n"
        "Выбери способ оплаты. Для оплаты бонусами, на балансе должна быть вся сумма.",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("stars_buy_"))
async def stars_buy(callback: CallbackQuery):
    key = callback.data.replace("stars_buy_", "")
    tariff = TARIFFS.get(key)
    if not tariff:
        await callback.answer("Тариф не найден.", show_alert=True)
        return

    block_reason = await get_subscription_renewal_block_reason(callback.from_user.id)
    if block_reason:
        await callback.answer("Продление пока недоступно.", show_alert=True)
        await callback.message.edit_text(
            block_reason,
            reply_markup=renewal_prompt_keyboard(),
            parse_mode="HTML"
        )
        return

    payload = f"kyle_stars_{callback.from_user.id}_{key}_{uuid.uuid4().hex}"
    cancel_token = uuid.uuid4().hex[:16]
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT INTO payments (payload, tg_id, tariff_key, amount, currency, status, cancel_token) "
            "VALUES (?, ?, ?, ?, 'XTR', 'pending', ?)",
            (payload, callback.from_user.id, key, tariff["stars"], cancel_token)
        )
        await db.commit()

    try:
        invoice_message = await bot.send_invoice(
            chat_id=callback.from_user.id,
            title=f"KYLE VPN — {tariff['name']}",
            description=f"Подписка KYLE VPN на {tariff['days']} дней.",
            payload=payload,
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=tariff["name"], amount=tariff["stars"])]
        )
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "UPDATE payments SET invoice_message_id = ? WHERE payload = ? AND tg_id = ?",
                (invoice_message.message_id, payload, callback.from_user.id)
            )
            await db.commit()
        await callback.answer("Счёт в Telegram Stars отправлен.")
        try:
            await bot.send_message(
                chat_id=callback.from_user.id,
                text="Если передумал оплачивать подписку, заказ можно отменить кнопкой ниже.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="❌ Отменить заказ", callback_data=f"stars_cancel_{cancel_token}")
                ]])
            )
        except Exception as prompt_exc:
            print(f"Stars cancel prompt failed for {callback.from_user.id}: {str(prompt_exc)[:180]}")
    except Exception as exc:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "UPDATE payments SET status = 'failed' WHERE payload = ? AND status = 'pending'",
                (payload,)
            )
            await db.commit()
        print(f"Telegram Stars invoice failed for {callback.from_user.id}: {str(exc)[:180]}")
        await callback.answer("Не удалось создать счёт. Попробуй ещё раз.", show_alert=True)


@dp.callback_query(F.data.startswith("stars_cancel_"))
async def cancel_stars_order(callback: CallbackQuery):
    cancel_token = callback.data.replace("stars_cancel_", "", 1)
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT payload, status, invoice_message_id FROM payments WHERE cancel_token = ? AND tg_id = ? AND currency = 'XTR'",
            (cancel_token, callback.from_user.id)
        )
        payment = await cursor.fetchone()
        if not payment:
            await callback.answer("Заказ не найден.", show_alert=True)
            return
        if payment[1] != "pending":
            await callback.answer("Этот заказ уже оплачен или обработан.", show_alert=True)
            return
        cursor = await db.execute(
            "UPDATE payments SET status = 'cancelled' WHERE payload = ? AND tg_id = ? AND status = 'pending'",
            (payment[0], callback.from_user.id)
        )
        if cursor.rowcount != 1:
            await db.rollback()
            await callback.answer("Заказ уже обработан.", show_alert=True)
            return
        await db.commit()

    # Remove the Telegram Stars invoice and all tracked bot screens from this checkout,
    # including the cancellation prompt and the "Быстрые действия" message.
    invoice_message_id = payment[2]
    if invoice_message_id:
        try:
            await bot.delete_message(
                chat_id=callback.message.chat.id,
                message_id=int(invoice_message_id)
            )
        except Exception as exc:
            print(f"Stars invoice cleanup skipped ({invoice_message_id}): {str(exc)[:140]}")

    await cleanup_previous_bot_messages(callback.message.chat.id)
    await callback.answer("Заказ отменён.")

    # Show a fresh main menu instead of leaving a cancellation notice in the chat.
    await bot.send_message(
        chat_id=callback.message.chat.id,
        text=main_menu_text(),
        reply_markup=main_menu(),
        parse_mode="HTML"
    )


@dp.callback_query(F.data.startswith("regular_buy_"))
async def regular_buy(callback: CallbackQuery):
    key = callback.data.replace("regular_buy_", "")
    tariff = TARIFFS.get(key)
    if not tariff:
        await callback.answer("Тариф не найден.", show_alert=True)
        return

    block_reason = await get_subscription_renewal_block_reason(callback.from_user.id)
    if block_reason:
        await callback.answer("Продление пока недоступно.", show_alert=True)
        await callback.message.edit_text(
            block_reason,
            reply_markup=renewal_prompt_keyboard(),
            parse_mode="HTML"
        )
        return

    await save_user(callback.from_user)
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "INSERT INTO manual_orders (tg_id, tariff_key, amount, status) VALUES (?, ?, ?, 'awaiting_payment')",
            (callback.from_user.id, key, tariff["price"])
        )
        order_id = cursor.lastrowid
        await db.commit()

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Оплатил", callback_data=f"order_report_{order_id}"),
            InlineKeyboardButton(text="💬 Поддержка", url="https://t.me/denisabi")
        ],
        [
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"order_cancel_{order_id}"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="home")
        ]
    ])
    await callback.message.edit_text(
        "🛒 <b>ОФОРМЛЕНИЕ ПОДПИСКИ KYLE VPN</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"📦 Тариф: <b>{tariff['name']}</b>\n"
        f"💳 К оплате: {tariff_price_html(tariff)}\n"
        f"🧾 Номер заявки: <code>#{order_id}</code>\n\n"
        "После перевода нажми «Я оплатил» — "
        "мы проверим поступление средств и после подтверждения выдадим VPN-доступ.\n\n"
        "<b>Реквизиты для оплаты:</b>\n"
        "✦ <code>2204321425276680</code> ✦\n\n"
        "Для удобства, можете также уточнить реквизиты в поддержке💜",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await callback.answer("Заявка создана.")


@dp.callback_query(F.data.startswith("order_cancel_"))
async def cancel_manual_order(callback: CallbackQuery):
    try:
        order_id = int(callback.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Некорректный номер заказа.", show_alert=True)
        return

    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT status FROM manual_orders WHERE id = ? AND tg_id = ?",
            (order_id, callback.from_user.id)
        )
        order = await cursor.fetchone()
        if not order:
            await callback.answer("Заказ не найден.", show_alert=True)
            return
        if order[0] != "awaiting_payment":
            await callback.answer("Этот заказ уже нельзя отменить.", show_alert=True)
            return
        cursor = await db.execute(
            "UPDATE manual_orders SET status = 'cancelled' "
            "WHERE id = ? AND tg_id = ? AND status = 'awaiting_payment'",
            (order_id, callback.from_user.id)
        )
        if cursor.rowcount != 1:
            await db.rollback()
            await callback.answer("Заказ уже обработан.", show_alert=True)
            return
        await db.commit()

    await callback.message.edit_text(
        "❌ <b>ЗАКАЗ ОТМЕНЁН</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"Заявка: <code>#{order_id}</code>\n"
        "Перевод по этому заказу больше не ожидается. Если захочешь купить VPN, выбери тариф заново.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="⬅️ Назад", callback_data="shop"),
                InlineKeyboardButton(text="🏠 Меню", callback_data="home")
            ]
        ]),
        parse_mode="HTML"
    )
    await callback.answer("Заказ отменён.")


@dp.callback_query(F.data.startswith("bonus_buy_"))
async def bonus_buy(callback: CallbackQuery):
    key = callback.data.replace("bonus_buy_", "")
    tariff = TARIFFS.get(key)
    if not tariff:
        await callback.answer("Тариф не найден.", show_alert=True)
        return

    block_reason = await get_subscription_renewal_block_reason(callback.from_user.id)
    if block_reason:
        await callback.answer("Продление пока недоступно.", show_alert=True)
        await callback.message.edit_text(
            block_reason,
            reply_markup=renewal_prompt_keyboard(),
            parse_mode="HTML"
        )
        return

    balance = await get_bonus_balance(callback.from_user.id)
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"✅ Да, оплатить · {tariff['price']} ₽", callback_data=f"bonus_confirm_{key}")],
        [InlineKeyboardButton(text="❌ Нет, отмена", callback_data=f"buy_{key}")]
    ])
    await callback.message.edit_text(
        "⚠️ <b>ПОДТВЕРЖДЕНИЕ ОПЛАТЫ</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"Ты действительно хочешь оплатить тариф <b>{tariff['name']}</b> бонусами?\n\n"
        f"💰 К списанию: <b>{tariff['price']} ₽</b>\n"
        f"👛 Текущий баланс: <b>{balance} ₽</b>\n\n"
        "После подтверждения бонусы будут списаны, а VPN-доступ активирован.",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("bonus_confirm_"))
async def bonus_confirm(callback: CallbackQuery):
    # Acknowledge immediately so Telegram does not keep the button spinner active
    # while the VPN provisioning request is running.
    await callback.answer("Проверяю бонусный баланс...")
    key = callback.data.replace("bonus_confirm_", "")
    tariff = TARIFFS.get(key)
    if not tariff:
        await callback.message.answer("Тариф не найден.")
        return

    block_reason = await get_subscription_renewal_block_reason(callback.from_user.id)
    if block_reason:
        await callback.message.answer(
            block_reason,
            reply_markup=renewal_prompt_keyboard(),
            parse_mode="HTML"
        )
        return

    await save_user(callback.from_user)
    order_id = None
    balance = 0
    resumed_order = False
    source_message_id = callback.message.message_id
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("BEGIN IMMEDIATE")

        cursor = await db.execute(
            "SELECT subscription_until FROM users WHERE tg_id = ?",
            (callback.from_user.id,)
        )
        subscription_row = await cursor.fetchone()
        authorized_cursor = await db.execute(
            "SELECT 1 FROM renewal_authorizations "
            "WHERE tg_id = ? AND authorized_until = ? AND expires_at > ?",
            (
                callback.from_user.id,
                subscription_row[0] if subscription_row else None,
                datetime.now(timezone.utc).isoformat()
            )
        )
        force_authorized = await authorized_cursor.fetchone() is not None
        renewal_block = None if force_authorized else subscription_renewal_block_reason(
            subscription_row[0] if subscription_row else None
        )
        if renewal_block:
            await db.rollback()
            await callback.message.answer(
                renewal_block,
                reply_markup=renewal_prompt_keyboard(),
                parse_mode="HTML"
            )
            return

        # Один и тот же экран оплаты не может создать два списания.
        cursor = await db.execute(
            "SELECT id, tariff_key, status FROM bonus_orders "
            "WHERE tg_id = ? AND source_message_id = ? AND tariff_key = ? LIMIT 1",
            (callback.from_user.id, source_message_id, key)
        )
        same_screen_order = await cursor.fetchone()
        if same_screen_order:
            existing_id, existing_key, existing_status = same_screen_order
            if existing_status == "paid":
                await db.rollback()
                await callback.message.answer(
                    f"✅ Заказ #{existing_id} с этого экрана уже оплачен. "
                    "Повторное списание не выполнено."
                )
                return
            if existing_status != "processing":
                await db.rollback()
                await callback.message.answer(
                    f"⚠️ Заказ #{existing_id} уже завершён со статусом «{existing_status}». "
                    "Открой тарифы и создай новую заявку."
                )
                return
            # Свежий processing-заказ не запускаем второй раз. Старый оставляем
            # для безопасного восстановления ниже, без повторного списания.

        # Не запускаем параллельную выдачу доступа и не списываем повторно,
        # пока предыдущий бонусный заказ этого пользователя обрабатывается.
        cursor = await db.execute(
            "SELECT id, tariff_key, amount, created_at FROM bonus_orders "
            "WHERE tg_id = ? AND status = 'processing' ORDER BY id DESC LIMIT 1",
            (callback.from_user.id,)
        )
        pending_order = await cursor.fetchone()
        if pending_order:
            pending_id, pending_key, pending_amount, pending_created_at = pending_order
            try:
                pending_age = (
                    datetime.now() - datetime.strptime(
                        pending_created_at, "%Y-%m-%d %H:%M:%S"
                    )
                ).total_seconds()
            except (TypeError, ValueError):
                pending_age = 0
            if pending_age < 600:
                await db.rollback()
                await callback.message.answer(
                    f"⏳ Заказ #{pending_id} ещё обрабатывается. "
                    "Новое списание не выполнено. Дождись результата или обратись в поддержку."
                )
                return
            order_id = int(pending_id)
            pending_tariff = TARIFFS.get(pending_key)
            if not pending_tariff:
                await db.rollback()
                await callback.message.answer(
                    f"Найден незавершённый заказ #{order_id}, но его тариф больше недоступен. "
                    "Напиши в поддержку — средства не списывай повторно."
                )
                return
            key = pending_key
            tariff = pending_tariff
            resumed_order = True
        else:
            cursor = await db.execute(
                "SELECT balance FROM users WHERE tg_id = ?",
                (callback.from_user.id,)
            )
            row = await cursor.fetchone()
            balance = int(row[0] or 0) if row else 0

            if balance >= tariff["price"]:
                cursor = await db.execute(
                    "UPDATE users SET balance = balance - ? WHERE tg_id = ? AND balance >= ?",
                    (tariff["price"], callback.from_user.id, tariff["price"])
                )
                if cursor.rowcount == 1:
                    cursor = await db.execute(
                        "INSERT INTO bonus_orders "
                        "(tg_id, tariff_key, amount, status, source_message_id) "
                        "VALUES (?, ?, ?, 'processing', ?)",
                        (callback.from_user.id, key, tariff["price"], source_message_id)
                    )
                    order_id = cursor.lastrowid
                    await db.execute(
                        "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
                        (callback.from_user.id, -tariff["price"], f"Покупка тарифа {tariff['name']} · заказ #{order_id}")
                    )

        if order_id:
            await db.commit()
        else:
            await db.rollback()

    if not order_id:
        await callback.message.edit_text(
            f"❌ <b>НЕДОСТАТОЧНО БОНУСОВ</b>\n"
            " ━━━━━━━━━━━━━ \n"
            f"👛 На балансе: <b>{balance} ₽</b>\n"
            f"💰 Нужно: <b>{tariff['price']} ₽</b>\n\n"
            "Пополните бонусный баланс или вернитесь к выбору способа оплаты.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="❌ Нет, отмена", callback_data=f"buy_{key}")
            ]]),
            parse_mode="HTML"
        )
        return

    try:
        target_user = await get_user(callback.from_user.id)
        now = datetime.now(timezone.utc)
        start_at = now
        current_until = target_user["subscription_until"] if target_user else None
        if current_until:
            try:
                current_end = datetime.fromisoformat(current_until)
                if current_end.tzinfo is None:
                    current_end = current_end.replace(tzinfo=timezone.utc)
                if current_end > now:
                    start_at = current_end
            except ValueError:
                pass

        end = start_at + timedelta(days=tariff["days"])
        vpn_link = await ensure_vpn_client(callback.from_user.id, end)

        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "UPDATE users SET subscription_until = ? WHERE tg_id = ?",
                (end.isoformat(), callback.from_user.id)
            )
            await db.execute(
                "UPDATE bonus_orders SET status = 'paid', completed_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'processing'",
                (order_id,)
            )
            await db.commit()
    except Exception as exc:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "UPDATE bonus_orders SET status = 'failed' WHERE id = ? AND status = 'processing'",
                (order_id,)
            )
            if cursor.rowcount == 1:
                await db.execute(
                    "UPDATE users SET balance = COALESCE(balance, 0) + ? WHERE tg_id = ?",
                    (tariff["price"], callback.from_user.id)
                )
                await db.execute(
                    "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
                    (callback.from_user.id, tariff["price"], f"Возврат за неудачную активацию заказа #{order_id}")
                )
            await db.commit()
        await callback.message.edit_text(
            "⚠️ <b>Не удалось активировать VPN</b>\n"
            "Сумма возвращена на бонусный баланс. Попробуй позже или напиши в поддержку.",
            reply_markup=navigation_menu(back_callback="shop"),
            parse_mode="HTML"
        )
        print(f"Bonus purchase {order_id} failed: {str(exc)[:220]}")
        return

    updated_user = await get_user(callback.from_user.id)
    new_balance = int(updated_user["balance"] or 0) if updated_user else 0

    # Send the actual VLESS key in the animated success message. Custom app
    # schemes such as happ:// are rejected by Telegram inline URL buttons;
    # the raw key can be copied into Happ, INCY or V2Ray.
    success_text = (
        ("🔄 <b>НЕЗАВЕРШЁННЫЙ ЗАКАЗ ВОССТАНОВЛЕН</b>\n\n" if resumed_order else "") +
        "🎉 <b>ПОЗДРАВЛЯЕМ С ПОКУПКОЙ KYLE VPN!</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"📦 Тариф: <b>{escape(tariff['name'])}</b>\n"
        f"💸 Списано: <b>{tariff['price']} ₽</b> бонусами\n"
        f"💰 Остаток бонусов: <b>{new_balance} ₽</b>\n"
        f"📅 Подписка действует до: <b>{format_date(end.isoformat())}</b>\n\n"
        "🟢 <b>VPN ДОСТУП АКТИВИРОВАН!</b>\n"
        "📱 <b>КАК ПОДКЛЮЧИТЬСЯ:</b>\n"
        "Открой «Мои подключения» и выбери HAPP. Используй импорт подписки — не добавляй тот же ключ вручную, иначе появится дубль. 🚀"
    )
    await callback.message.answer(
        success_text,
        reply_markup=navigation_menu(extra_rows=[[
            InlineKeyboardButton(text="🌐 Мои подключения", callback_data="connection"),
            InlineKeyboardButton(text="👤 Мой кабинет", callback_data="profile")
        ], [
            InlineKeyboardButton(text="🛒 Тарифы", callback_data="shop")
        ]]),
        parse_mode="HTML",
        message_effect_id="5046509860389126442"
    )

@dp.callback_query(F.data.startswith("order_report_"))
async def order_reported(callback: CallbackQuery):
    try:
        order_id = int(callback.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Некорректная заявка.", show_alert=True)
        return

    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM manual_orders WHERE id = ? AND tg_id = ?",
            (order_id, callback.from_user.id)
        )
        order = await cursor.fetchone()
        if not order:
            await callback.answer("Заявка не найдена.", show_alert=True)
            return
        if order["status"] != "awaiting_payment":
            await callback.answer("Эта заявка уже отправлена на проверку.", show_alert=True)
            return
        await db.execute(
            """
            UPDATE manual_orders
            SET status = 'payment_reported', reported_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status = 'awaiting_payment'
            """,
            (order_id,)
        )
        await db.commit()

    tariff = TARIFFS.get(order["tariff_key"], {})
    user = await get_user(callback.from_user.id)
    username = f"@{escape(user['username'])}" if user and user["username"] else "не указан"
    admin_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="✅ Подтвердить оплату и выдать VPN",
            callback_data=f"admin_order_confirm_{order_id}"
        )],
        [InlineKeyboardButton(
            text="❌ Отказать в выдаче",
            callback_data=f"admin_order_reject_{order_id}"
        )]
    ])
    try:
        await bot.send_message(
            int(ADMIN_ID),
            "💳 <b>ПОКУПАТЕЛЬ СООБЩИЛ ОБ ОПЛАТЕ</b>\n"
            " ━━━━━━━━━━━━━ \n"
            f"Заявка: <code>#{order_id}</code>\n"
            f"Покупатель: {escape(user['first_name'] or 'Без имени') if user else 'Без имени'}\n"
            f"Username: {username}\n"
            f"Telegram ID: <code>{callback.from_user.id}</code>\n"
            f"Тариф: <b>{escape(tariff.get('name', 'Неизвестно'))}</b>\n"
            f"Сумма: <b>{order['amount']} ₽</b>\n\n"
            "Проверь поступление денег. Только после фактической проверки нажми подтверждение.",
            reply_markup=admin_keyboard,
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Could not notify admin about order {order_id}: {str(exc)[:180]}")
        await callback.answer("Не удалось уведомить поддержку. Напиши напрямую.", show_alert=True)
        return

    await callback.message.edit_text(
        "🕓 <b>ОПЛАТА ОТПРАВЛЕНА НА ПРОВЕРКУ</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"Заявка: <code>#{order_id}</code>\n"
        "Мы проверим поступление средств. После подтверждения бот автоматически "
        "активирует подписку и пришлёт ссылку для Happ.",
        reply_markup=navigation_menu(back_callback="home"),
        parse_mode="HTML"
    )
    await callback.answer("Уведомление отправлено.")


@dp.callback_query(F.data.startswith("admin_order_reject_"))
async def admin_reject_manual_order(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return

    try:
        order_id = int(callback.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Некорректная заявка.", show_alert=True)
        return

    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM manual_orders WHERE id = ?",
            (order_id,)
        )
        order = await cursor.fetchone()
        if not order:
            await callback.answer("Заявка не найдена.", show_alert=True)
            return
        if order["status"] != "payment_reported":
            await callback.answer("Заявка уже обработана.", show_alert=True)
            return
        cursor = await db.execute(
            """
            UPDATE manual_orders
            SET status = 'rejected'
            WHERE id = ? AND status = 'payment_reported'
            """,
            (order_id,)
        )
        if cursor.rowcount != 1:
            await db.rollback()
            await callback.answer("Заявка уже обрабатывается или обработана.", show_alert=True)
            return
        if order["order_type"] == "gift" and order["gift_order_id"]:
            await db.execute(
                "UPDATE gift_orders SET status = 'rejected' WHERE id = ? AND status = 'pending_payment'",
                (order["gift_order_id"],)
            )
        await db.commit()

    try:
        await bot.send_message(
            order["tg_id"],
            "❌ <b>ЗАЯВКА НА ОПЛАТУ ОТКЛОНЕНА</b>\n"
            " ━━━━━━━━━━━━━ \n"
            f"Заявка: <code>#{order_id}</code>\n"
            "Мы не смогли подтвердить оплату. VPN-доступ не активирован. "
            "Если ты уже перевёл деньги или считаешь, что произошла ошибка, "
            "напиши в поддержку: @denisabi.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")
            ]]),
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Could not notify user about rejected order {order_id}: {str(exc)[:180]}")

    await callback.message.edit_text(
        "❌ <b>ВЫДАЧА ОТКЛОНЕНА</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"Заявка: <code>#{order_id}</code>\n"
        f"Пользователь: <code>{order['tg_id']}</code>\n"
        "Статус заявки изменён на «Отклонена». VPN-доступ не выдавался.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")
        ]]),
        parse_mode="HTML"
    )
    await callback.answer("Заявка отклонена.")


@dp.callback_query(F.data.startswith("admin_order_confirm_"))
async def admin_confirm_manual_order(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return

    try:
        order_id = int(callback.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Некорректная заявка.", show_alert=True)
        return

    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM manual_orders WHERE id = ?",
            (order_id,)
        )
        order = await cursor.fetchone()
        if not order:
            await callback.answer("Заявка не найдена.", show_alert=True)
            return
        if order["status"] != "payment_reported":
            await callback.answer("Заявка уже обработана или ещё не отправлена на проверку.", show_alert=True)
            return
        # Повторно не проверяем окно продления на этапе подтверждения оплаты.
        # Заказ уже был создан через regular_buy, где клиент прошёл проверку
        # активной подписки и, при необходимости, явно разрешил досрочное продление.
        # Возврат клиента в главное меню может очистить временное разрешение,
        # но не должен отменять уже созданную и оплаченную заявку.
        cursor = await db.execute(
            "UPDATE manual_orders SET status = 'processing' WHERE id = ? AND status = 'payment_reported'",
            (order_id,)
        )
        if cursor.rowcount != 1:
            await db.rollback()
            await callback.answer("Заявка уже обрабатывается или обработана.", show_alert=True)
            return
        await db.commit()

    tariff = TARIFFS.get(order["tariff_key"])
    if not tariff:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "UPDATE manual_orders SET status = 'payment_reported' WHERE id = ?",
                (order_id,)
            )
            await db.commit()
        await callback.answer("Тариф не найден.", show_alert=True)
        return

    if order["order_type"] == "gift":
        now = datetime.now(timezone.utc)
        gift_expiry = (now + timedelta(days=30)).isoformat()
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "UPDATE gift_orders SET status = 'available', expires_at = ? "
                "WHERE id = ? AND status = 'pending_payment'",
                (gift_expiry, order["gift_order_id"])
            )
            if cursor.rowcount != 1:
                await db.execute(
                    "UPDATE manual_orders SET status = 'payment_reported' "
                    "WHERE id = ? AND status = 'processing'",
                    (order_id,)
                )
                await db.commit()
                await callback.answer("Подарочный заказ не найден или уже обработан. Заявка возвращена на проверку.", show_alert=True)
                return
            cursor = await db.execute(
                "UPDATE manual_orders SET status = 'paid', confirmed_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND status = 'processing'",
                (order_id,)
            )
            if cursor.rowcount != 1:
                await db.rollback()
                await callback.answer("Не удалось завершить заявку. Попробуй обновить список.", show_alert=True)
                return
            await db.commit()
        async with aiosqlite.connect(DB_NAME) as db:
            cursor = await db.execute(
                "SELECT code FROM gift_orders WHERE id = ?",
                (order["gift_order_id"],)
            )
            gift_row = await cursor.fetchone()
        link = await make_gift_link(gift_row[0])
        try:
            await bot.send_message(
                order["tg_id"],
                "🎉 <b>ОПЛАТА ПОДТВЕРЖДЕНА — ПОДАРОК ГОТОВ!</b>\n"
                " ━━━━━━━━━━━━━ \n"
                f"📦 Тариф: <b>{escape(tariff['name'])}</b>\n"
                "⏳ Ссылка действует 30 дней.\n\n"
                f"🔗 <code>{escape(link)}</code>\n\n"
                "Перешли ссылку другу. Он нажмёт «Активировать подарок», и VPN подключится автоматически.",
                reply_markup=gift_share_keyboard(link),
                parse_mode="HTML"
            )
        except Exception as exc:
            print(f"Could not send gift link for manual order {order_id}: {str(exc)[:180]}")
        await callback.message.edit_text(
            "✅ <b>ОПЛАТА ПОДАРКА ПОДТВЕРЖДЕНА</b>\n"
            " ━━━━━━━━━━━━━ \n"
            f"Заявка: <code>#{order_id}</code>\n"
            f"Покупатель: <code>{order['tg_id']}</code>\n"
            f"Тариф: <b>{escape(tariff['name'])}</b>\n"
            "Готовая ссылка отправлена покупателю.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")]
            ]),
            parse_mode="HTML"
        )
        await callback.answer("Подарок создан и отправлен покупателю.")
        return

    try:
        target_user = await get_user(order["tg_id"])
        if not target_user:
            raise RuntimeError("Пользователь не найден в базе бота")

        now = datetime.now(timezone.utc)
        start_at = now
        current_until = target_user["subscription_until"]
        if current_until:
            try:
                current_end = datetime.fromisoformat(current_until)
                if current_end.tzinfo is None:
                    current_end = current_end.replace(tzinfo=timezone.utc)
                if current_end > now:
                    start_at = current_end
            except ValueError:
                pass

        end = start_at + timedelta(days=tariff["days"])
        vpn_link = await ensure_vpn_client(order["tg_id"], end)

        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "UPDATE users SET subscription_until = ? WHERE tg_id = ?",
                (end.isoformat(), order["tg_id"])
            )
            # Разрешение на досрочное продление одноразовое: после выдачи срока удаляем его.
            await db.execute(
                "DELETE FROM renewal_authorizations WHERE tg_id = ?",
                (order["tg_id"],)
            )
            await db.commit()
    except Exception as exc:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "UPDATE manual_orders SET status = 'payment_reported' WHERE id = ?",
                (order_id,)
            )
            await db.commit()
        await callback.message.answer(
            f"⚠️ Оплата отмечена, но не удалось выдать VPN: <code>{escape(str(exc)[:220])}</code>\n"
            "Заявка возвращена на проверку — попробуй ещё раз после устранения ошибки.",
            parse_mode="HTML"
        )
        await callback.answer("Не удалось выдать доступ.", show_alert=True)
        return

    referral_purchase_reward = None
    cashback_reward = None
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("BEGIN IMMEDIATE")
        cursor = await db.execute(
            """
            UPDATE manual_orders
            SET status = 'paid', confirmed_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status = 'processing'
            """,
            (order_id,)
        )
        if cursor.rowcount != 1:
            await db.rollback()
            await callback.answer("Заявка уже была обработана.", show_alert=True)
            return
        referral_purchase_reward = await award_referral_purchase_bonus(
            db, order["tg_id"]
        )
        cashback_reward = await award_cashback(
            db, order["tg_id"], order["amount"], "manual_order", order_id
        )
        await db.commit()

    if referral_purchase_reward:
        await notify_referral_purchase_bonus(*referral_purchase_reward)
    if cashback_reward:
        await notify_cashback(order["tg_id"], *cashback_reward)

    try:
        await bot.send_message(
            order["tg_id"],
            "🎉 <b>ОПЛАТА ПОДТВЕРЖДЕНА — KYLE VPN АКТИВИРОВАН!</b>\n"
            " ━━━━━━━━━━━━━ \n"
            f"📦 Тариф: <b>{tariff['name']}</b>\n"
            f"📅 Действует до: <b>{format_date(end.isoformat())}</b>\n\n"
            "Нажми кнопку ниже, чтобы открыть подключение и добавить его в Happ, V2Ray, INCY или HitWave. Приятного пользования! 🚀",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[happ_import_button(vpn_link)]]),
            parse_mode="HTML",
            message_effect_id="5046509860389126442"
        )
    except Exception as exc:
        print(f"Could not send activation message to {order['tg_id']}: {str(exc)[:180]}")

    await callback.message.edit_text(
        "✅ <b>ОПЛАТА ПОДТВЕРЖДЕНА</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"Заявка: <code>#{order_id}</code>\n"
        f"Пользователь: <code>{order['tg_id']}</code>\n"
        f"Тариф: <b>{tariff['name']}</b> · {tariff['price']} ₽\n"
        f"Подписка до: <b>{format_date(end.isoformat())}</b>\n"
        "VPN-подключение создано и отправлено клиенту.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🛠 В админ-панель", callback_data="admin_home")],
            [InlineKeyboardButton(text="📋 К заявкам", callback_data="admin_orders")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")]
        ]),
        parse_mode="HTML"
    )
    await callback.answer("Оплата подтверждена, VPN выдан.")



@dp.pre_checkout_query()
async def process_pre_checkout(query: PreCheckoutQuery):
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("""
            SELECT tg_id, amount, currency, status
            FROM payments
            WHERE payload = ?
        """, (query.invoice_payload,))
        payment = await cursor.fetchone()

    valid = (
        payment is not None
        and payment[0] == query.from_user.id
        and payment[1] == query.total_amount
        and payment[2] == query.currency
        and query.currency in ("RUB", "XTR")
        and payment[3] == "pending"
    )

    if valid:
        renewal_block = await get_subscription_renewal_block_reason(query.from_user.id)
        if renewal_block:
            valid = False

    if not valid:
        await query.answer(
            ok=False,
            error_message="Счёт недействителен или уже обработан. Продление доступно за 3 дня до окончания."
        )
        return

    await query.answer(ok=True)


@dp.message(F.successful_payment)
async def successful_payment(message: Message):
    payment_info = message.successful_payment
    payload = payment_info.invoice_payload
    charge_id = payment_info.telegram_payment_charge_id
    now = datetime.now(timezone.utc)

    referral_purchase_reward = None
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE")

        cursor = await db.execute(
            "SELECT * FROM payments WHERE payload = ?",
            (payload,)
        )
        payment = await cursor.fetchone()

        if (
            not payment
            or payment["tg_id"] != message.from_user.id
            or payment["currency"] not in ("RUB", "XTR")
            or payment["amount"] != payment_info.total_amount
            or payment_info.currency != payment["currency"]
        ):
            await db.rollback()
            await message.answer(
                "₽ Платёж подтверждён, но бот не смог сопоставить его со счётом. "
                "Напиши в поддержку @denisabi и приложи идентификатор платежа:\n"
                f"<code>{escape(charge_id)}</code>",
                parse_mode="HTML"
            )
            return

        if payment["status"] == "paid":
            await db.rollback()
            await message.answer("✅ Этот платёж уже был обработан.")
            return

        tariff = TARIFFS.get(payment["tariff_key"])
        if not tariff:
            await db.rollback()
            await message.answer(
                "Платёж получен, но тариф не найден. Напиши в поддержку @denisabi."
            )
            return

        if payment["order_type"] == "gift":
            code = secrets.token_urlsafe(9).replace("-", "").replace("_", "")
            gift_expires_at = (now + timedelta(days=30)).isoformat()
            await db.execute(
                "INSERT INTO gift_orders (code, buyer_tg_id, tariff_key, amount, payment_method, status, expires_at) "
                "VALUES (?, ?, ?, ?, 'stars', 'available', ?)",
                (code, message.from_user.id, payment["tariff_key"], tariff["price"], gift_expires_at)
            )
            await db.execute(
                "UPDATE payments SET status = 'paid', charge_id = ?, paid_at = ? "
                "WHERE payload = ? AND status = 'pending'",
                (charge_id, now.isoformat(), payload)
            )
            await db.execute(
                "DELETE FROM renewal_authorizations WHERE tg_id = ?",
                (message.from_user.id,)
            )
            await db.commit()
            gift_link = await make_gift_link(code)
            await message.answer(
                "🎁 <b>ТВОЙ ПОДАРОК ГОТОВ!</b>\n"
                "━━━━━━━━━━━━━\n"
                f"📦 Подписка: <b>{tariff['name']}</b>\n"
                f"💸 Оплачено: <b>{payment_info.total_amount} ⭐</b>\n"
                "⏳ Ссылка действует 30 дней.\n\n"
                f"🔗 <code>{escape(gift_link)}</code>\n\n"
                "Перешли ссылку другу — он сможет активировать подарок в боте.",
                reply_markup=gift_share_keyboard(gift_link),
                parse_mode="HTML"
            )
            return

        cursor = await db.execute(
            "SELECT subscription_until FROM users WHERE tg_id = ?",
            (message.from_user.id,)
        )
        user_row = await cursor.fetchone()
        authorized_cursor = await db.execute(
            "SELECT 1 FROM renewal_authorizations "
            "WHERE tg_id = ? AND authorized_until = ? AND expires_at > ?",
            (
                message.from_user.id,
                user_row["subscription_until"] if user_row else None,
                now.isoformat()
            )
        )
        force_authorized = await authorized_cursor.fetchone() is not None
        renewal_block = None if force_authorized else subscription_renewal_block_reason(
            user_row["subscription_until"] if user_row else None
        )
        if renewal_block:
            await db.execute(
                "UPDATE payments SET status = 'refund_required', charge_id = ?, paid_at = ? "
                "WHERE payload = ? AND status = 'pending'",
                (charge_id, now.isoformat(), payload)
            )
            await db.commit()
            try:
                if ADMIN_ID:
                    await bot.send_message(
                        int(ADMIN_ID),
                        "⚠️ <b>ПЛАТЁЖ ТРЕБУЕТ ВОЗВРАТА</b>\n"
                        f"Пользователь: <code>{message.from_user.id}</code>\n"
                        f"Платёж: <code>{escape(charge_id)}</code>\n"
                        "Покупка пришла после изменения срока подписки; доступ повторно не продлён.",
                        parse_mode="HTML"
                    )
            except Exception as exc:
                print(f"Could not notify admin about refund-required payment: {str(exc)[:160]}")
            await message.answer(
                "⚠️ Платёж получен, но подписка уже активна и продление пока закрыто. "
                "Напиши в поддержку @denisabi для возврата средств."
            )
            return

        start_at = now
        if user_row and user_row["subscription_until"]:
            try:
                current_end = datetime.fromisoformat(user_row["subscription_until"])
                if current_end > now:
                    start_at = current_end
            except ValueError:
                pass

        new_end = start_at + timedelta(days=tariff["days"])

        await db.execute("""
            UPDATE users
            SET subscription_until = ?
            WHERE tg_id = ?
        """, (new_end.isoformat(), message.from_user.id))

        await db.execute("""
            UPDATE payments
            SET status = 'paid', charge_id = ?, paid_at = ?
            WHERE payload = ? AND status = 'pending'
        """, (charge_id, now.isoformat(), payload))

        referral_purchase_reward = await award_referral_purchase_bonus(
            db, message.from_user.id
        )
        # Кэшбэк начисляется только за оплату рублями.
        # Telegram Stars не дают бонусный кешбэк.
        cashback_reward = None
        if payment["currency"] == "RUB":
            cashback_reward = await award_cashback(
                db, message.from_user.id, payment["amount"], "telegram_payment", payload
            )
        await db.commit()

    if referral_purchase_reward:
        try:
            await notify_referral_purchase_bonus(*referral_purchase_reward)
        except Exception as exc:
            print(f"Referral purchase notification failed for {message.from_user.id}: {str(exc)[:200]}")
    if cashback_reward:
        try:
            await notify_cashback(message.from_user.id, *cashback_reward)
        except Exception as exc:
            print(f"Cashback notification failed for {message.from_user.id}: {str(exc)[:200]}")

    try:
        vpn_link, vpn_error = await vpn_link_or_error(message.from_user.id, new_end)
    except Exception as exc:
        print(f"VPN link generation failed after payment for {message.from_user.id}: {str(exc)[:200]}")
        vpn_link, vpn_error = None, "Подписка активирована, но ссылку подключения не удалось получить. Открой профиль или обратись в поддержку."
    vpn_details = (
        "\n\n📱 Для подключения открой «Мои подключения» и выбери нужное приложение.\n"
        "Для HAPP используй кнопку импорта подписки. Не добавляй одновременно и подписку, и ручной ключ — появятся дубли."
        if vpn_link else f"\n⚠️ {escape(vpn_error or 'Не удалось получить ссылку подключения')}"
    )

    paid_label = (
        f"{payment_info.total_amount / 100:.2f} ₽"
        if payment_info.currency == "RUB"
        else f"{payment_info.total_amount} ⭐"
    )
    confirmation_text = (
        " <b>ПОКУПКА ПРОШЛА УСПЕШНО!</b>\n"
        "Спасибо, что выбираешь KYLE VPN. С наступающими праздниками! ✨\n\n"
        f"Тариф: <b>{tariff['name']}</b>\n"
        f"Оплачено: <b>{paid_label}</b>\n"
        f"Подписка действует до: <b>{format_date(new_end.isoformat())}</b>"
        + vpn_details
    )
    confirmation_markup = main_menu_with_happ(vpn_link) if vpn_link else main_menu()
    try:
        await message.answer(
            confirmation_text,
            reply_markup=confirmation_markup,
            parse_mode="HTML",
            message_effect_id="5046509860389126442"
        )
    except Exception as exc:
        print(f"Payment confirmation with message effect failed for {message.from_user.id}: {str(exc)[:200]}")
        await message.answer(
            confirmation_text,
            reply_markup=confirmation_markup,
            parse_mode="HTML"
        )



WHEEL_PAID_SPIN_PRICE = 10


def wheel_menu_keyboard(free_available):
    free_text = "🎡 Прокрутить"
    rows = [
        [
            InlineKeyboardButton(text=free_text, callback_data="wheel_spin_free" if free_available else "wheel_free_wait"),
            InlineKeyboardButton(text="💰 За 10 ₽", callback_data="wheel_spin_paid")
        ],
        [
            InlineKeyboardButton(text="⬅️ Подарки и бонусы", callback_data="gifts_bonus"),
            InlineKeyboardButton(text="📜 История", callback_data="wheel_history")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def wheel_free_available(tg_id):
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT created_at FROM wheel_spins WHERE tg_id = ? AND spin_type = 'free' ORDER BY id DESC LIMIT 1",
            (tg_id,)
        )
        row = await cursor.fetchone()
    if not row:
        return True
    try:
        last_spin = datetime.fromisoformat(row[0])
        if last_spin.tzinfo is None:
            last_spin = last_spin.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - last_spin >= timedelta(hours=24)
    except (TypeError, ValueError):
        return False


def wheel_prize():
    # 35% — без выигрыша; остальные сектора начисляют бонусные рубли.
    roll = secrets.randbelow(100)
    if roll < 35:
        return 0
    if roll < 65:
        return 2
    if roll < 85:
        return 5
    if roll < 95:
        return 10
    if roll < 99:
        return 25
    return 50


@dp.callback_query(F.data == "wheel")
async def wheel_open(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)
    if not user:
        await save_user(callback.from_user)
        user = await get_user(callback.from_user.id)
    balance = await get_bonus_balance(callback.from_user.id)
    free_available = await wheel_free_available(callback.from_user.id)
    free_text = "доступно сейчас" if free_available else "будет доступно через 24 часа после прошлого бесплатного вращения"
    await callback.message.edit_text(
        " <b>КОЛЕСО ФОРТУНЫ KYLE VPN</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "Испытай удачу и получи бонусные рубли на свой баланс!\n\n"
        f"🎁 Бесплатная попытка: <b>{free_text}</b>\n"
        f"💰 Дополнительное вращение: <b>{WHEEL_PAID_SPIN_PRICE} ₽</b>\n"
        f"👛 Твой баланс: <b>{balance} ₽</b>\n\n"
        "<i>Выигрыш сразу зачисляется на бонусный баланс.</i>",
        reply_markup=wheel_menu_keyboard(free_available),
        parse_mode="HTML"
    )
    await callback.answer()


async def perform_wheel_spin(tg_id, spin_type):
    if spin_type not in ("free", "paid"):
        return False, "Неизвестный тип вращения.", 0, 0
    prize = wheel_prize()
    now = datetime.now(timezone.utc)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("BEGIN IMMEDIATE")
        if spin_type == "free":
            cursor = await db.execute(
                "SELECT created_at FROM wheel_spins WHERE tg_id = ? AND spin_type = 'free' ORDER BY id DESC LIMIT 1",
                (tg_id,)
            )
            row = await cursor.fetchone()
            if row:
                try:
                    last_spin = datetime.fromisoformat(row[0])
                    if last_spin.tzinfo is None:
                        last_spin = last_spin.replace(tzinfo=timezone.utc)
                except (TypeError, ValueError):
                    await db.rollback()
                    return False, "Не удалось проверить время предыдущего вращения. Попробуй позже.", 0, 0
                if now - last_spin < timedelta(hours=24):
                    await db.rollback()
                    return False, "Бесплатное вращение будет доступно через 24 часа после прошлого.", 0, 0
        else:
            cursor = await db.execute("SELECT balance FROM users WHERE tg_id = ?", (tg_id,))
            row = await cursor.fetchone()
            balance = int(row[0] or 0) if row else 0
            if balance < WHEEL_PAID_SPIN_PRICE:
                await db.rollback()
                return False, f"Недостаточно бонусов. Нужно {WHEEL_PAID_SPIN_PRICE} ₽, на балансе {balance} ₽.", 0, balance
            await db.execute(
                "UPDATE users SET balance = COALESCE(balance, 0) - ? WHERE tg_id = ?",
                (WHEEL_PAID_SPIN_PRICE, tg_id)
            )
            await db.execute(
                "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
                (tg_id, -WHEEL_PAID_SPIN_PRICE, "Дополнительное вращение колеса фортуны")
            )
        if prize:
            await db.execute(
                "UPDATE users SET balance = COALESCE(balance, 0) + ? WHERE tg_id = ?",
                (prize, tg_id)
            )
            await db.execute(
                "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
                (tg_id, prize, "Выигрыш в колесе фортуны")
            )
        await db.execute(
            "INSERT INTO wheel_spins (tg_id, spin_type, prize, created_at) VALUES (?, ?, ?, ?)",
            (tg_id, spin_type, prize, now.isoformat())
        )
        cursor = await db.execute("SELECT balance FROM users WHERE tg_id = ?", (tg_id,))
        balance_row = await cursor.fetchone()
        balance = int(balance_row[0] or 0) if balance_row else 0
        await db.commit()
    return True, "", prize, balance


@dp.callback_query(F.data.in_({"wheel_spin_free", "wheel_spin_paid"}))
async def wheel_spin(callback: CallbackQuery):
    spin_type = "free" if callback.data == "wheel_spin_free" else "paid"
    ok, error, prize, balance = await perform_wheel_spin(callback.from_user.id, spin_type)
    if not ok:
        await callback.answer(error, show_alert=True)
        return
    if prize:
        result = f"🎉 <b>ПОЗДРАВЛЯЕМ!</b>\nТы выиграл <b>{prize} ₽</b>!"
    else:
        result = "🙂 В этот раз без выигрыша. Удача обязательно улыбнётся в следующий раз!"
    free_available = await wheel_free_available(callback.from_user.id)
    await callback.message.edit_text(
        "🎡 <b>ТВОЁ ВРАЩЕНИЕ ЗАВЕРШЕНО!</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"{result}\n\n"
        f"💰 Бонусный баланс: <b>{balance} ₽</b>\n"
        + ("🎁 Бесплатное вращение уже использовано." if not free_available else "🎁 Бесплатное вращение доступно."),
        reply_markup=wheel_menu_keyboard(free_available),
        parse_mode="HTML"
    )
    await callback.answer("Готово!")


@dp.callback_query(F.data == "wheel_free_wait")
async def wheel_free_wait(callback: CallbackQuery):
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT created_at FROM wheel_spins WHERE tg_id = ? AND spin_type = 'free' ORDER BY id DESC LIMIT 1",
            (callback.from_user.id,)
        )
        row = await cursor.fetchone()

    if not row:
        await callback.answer("Бесплатное вращение доступно. Открой колесо заново.", show_alert=True)
        return

    try:
        last_spin = datetime.fromisoformat(row[0])
        if last_spin.tzinfo is None:
            last_spin = last_spin.replace(tzinfo=timezone.utc)
        remaining = timedelta(hours=24) - (datetime.now(timezone.utc) - last_spin)
    except (TypeError, ValueError):
        await callback.answer("Не удалось проверить время. Попробуй открыть колесо заново.", show_alert=True)
        return

    if remaining.total_seconds() <= 0:
        await callback.answer("Бесплатное вращение уже доступно! Открой колесо заново.", show_alert=True)
        return

    total_minutes = max(1, int((remaining.total_seconds() + 59) // 60))
    hours, minutes = divmod(total_minutes, 60)
    wait_text = f"{hours} ч. {minutes} мин." if hours else f"{minutes} мин."
    await callback.answer(f"⏳ Бесплатное вращение будет доступно через {wait_text}.", show_alert=True)


@dp.callback_query(F.data == "wheel_history")
async def wheel_history(callback: CallbackQuery):
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT spin_type, prize, created_at FROM wheel_spins WHERE tg_id = ? ORDER BY id DESC LIMIT 10",
            (callback.from_user.id,)
        )
        rows = await cursor.fetchall()
    lines = ["📜 <b>ИСТОРИЯ КОЛЕСА ФОРТУНЫ</b>", " ━━━━━━━━━━━━━ "]
    if not rows:
        lines.append("Пока вращений не было.")
    else:
        for spin_type, prize, created_at in rows:
            kind = "Бесплатное" if spin_type == "free" else "За 10 ₽"
            result = f"+{prize} ₽" if prize else "Без выигрыша"
            lines.append(f"\n• <b>{kind}</b> — {result}\n  📅 {format_date(created_at)}")
    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="⬅️ Назад", callback_data="gifts_bonus")
        ]]),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "bonus_transfer_start")
async def bonus_transfer_start(callback: CallbackQuery):
    balance = await get_bonus_balance(callback.from_user.id)
    if balance < 1:
        await callback.answer("На бонусном балансе пока нет средств.", show_alert=True)
        return
    BONUS_TRANSFER_SESSIONS[callback.from_user.id] = {"step": "recipient"}
    await callback.message.answer(
        "🎁 <b>ПЕРЕВОД БОНУСОВ ДРУГУ</b>\n\n"
        f"Доступно: <b>{balance} ₽</b>\n"
        "Отправь Telegram ID друга или его @username.\n\n"
        "<i>Друг должен хотя бы один раз запустить KYLE VPN.</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="❌ Отмена", callback_data="bonus_transfer_cancel")
        ]]),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "bonus_transfer_cancel")
async def bonus_transfer_cancel(callback: CallbackQuery):
    BONUS_TRANSFER_SESSIONS.pop(callback.from_user.id, None)
    await callback.message.edit_text("Перевод бонусов отменён.")
    await callback.answer()


@dp.callback_query(F.data.startswith("bonus_transfer_confirm_"))
async def bonus_transfer_confirm(callback: CallbackQuery):
    try:
        _, _, _, recipient_text, amount_text = callback.data.split("_")
        recipient_id = int(recipient_text)
        amount = int(amount_text)
    except (ValueError, AttributeError):
        await callback.answer("Некорректные данные перевода.", show_alert=True)
        return

    sender_id = callback.from_user.id
    pending = BONUS_TRANSFER_SESSIONS.get(sender_id)
    if (
        not pending
        or pending.get("step") != "confirm"
        or pending.get("recipient_id") != recipient_id
        or pending.get("amount") != amount
    ):
        await callback.answer("Подтверждение устарело. Начни перевод заново.", show_alert=True)
        return
    # Consume the pending confirmation before the first await: duplicate taps cannot replay it.
    BONUS_TRANSFER_SESSIONS.pop(sender_id, None)
    if recipient_id == sender_id or amount < 1 or amount > 1000:
        await callback.answer("Некорректные параметры перевода.", show_alert=True)
        return

    try:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "SELECT balance FROM users WHERE tg_id = ?", (sender_id,)
            )
            sender = await cursor.fetchone()
            cursor = await db.execute(
                "SELECT first_name FROM users WHERE tg_id = ?", (recipient_id,)
            )
            recipient = await cursor.fetchone()
            if not sender or not recipient:
                await db.rollback()
                await callback.answer("Отправитель или получатель не найден.", show_alert=True)
                return

            balance = int(sender[0] or 0)
            if balance < amount:
                await db.rollback()
                await callback.answer("Недостаточно бонусов. Обнови профиль.", show_alert=True)
                return

            cursor = await db.execute(
                "SELECT COUNT(*) FROM bonus_transactions "
                "WHERE tg_id = ? AND amount < 0 AND reason LIKE 'Перевод бонусов пользователю%' "
                "AND created_at >= datetime('now', '-1 day')",
                (sender_id,)
            )
            transfer_count = int((await cursor.fetchone())[0] or 0)
            if transfer_count >= 3:
                await db.rollback()
                await callback.answer("Достигнут лимит: не более 3 переводов за 24 часа.", show_alert=True)
                return

            cursor = await db.execute(
                "SELECT COALESCE(SUM(-amount), 0) FROM bonus_transactions "
                "WHERE tg_id = ? AND amount < 0 AND reason LIKE 'Перевод бонусов пользователю%' "
                "AND created_at >= datetime('now', '-1 day')",
                (sender_id,)
            )
            sent_today = int((await cursor.fetchone())[0] or 0)
            if sent_today + amount > 3000:
                await db.rollback()
                await callback.answer("Лимит переводов за 24 часа — 3000 ₽.", show_alert=True)
                return

            await db.execute(
                "UPDATE users SET balance = COALESCE(balance, 0) - ? WHERE tg_id = ?",
                (amount, sender_id)
            )
            await db.execute(
                "UPDATE users SET balance = COALESCE(balance, 0) + ? WHERE tg_id = ?",
                (amount, recipient_id)
            )
            await db.execute(
                "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
                (sender_id, -amount, f"Перевод бонусов пользователю {recipient_id}")
            )
            await db.execute(
                "INSERT INTO bonus_transactions (tg_id, amount, reason) VALUES (?, ?, ?)",
                (recipient_id, amount, f"Получен перевод бонусов от пользователя {sender_id}")
            )
            cursor = await db.execute(
                "SELECT balance FROM users WHERE tg_id = ?", (sender_id,)
            )
            sender_balance = int((await cursor.fetchone())[0] or 0)
            cursor = await db.execute(
                "SELECT balance FROM users WHERE tg_id = ?", (recipient_id,)
            )
            recipient_balance = int((await cursor.fetchone())[0] or 0)
            await db.commit()
    except Exception as exc:
        print(f"Bonus transfer failed for {sender_id}: {str(exc)[:220]}")
        await callback.answer("Не удалось выполнить перевод. Балансы не изменены.", show_alert=True)
        return

    await callback.message.edit_text(
        "🎄 <b>KYLE VPN · НОВОГОДНИЙ СЕЗОН</b>\n"
        "✧ ━━━━━━━━━━━━━ ❄️ ━━━━━━━━━━━━━ ✧\n"
        "✅ <b>ПЕРЕВОД ВЫПОЛНЕН</b>\n\n"
        f"Переведено: <b>{amount} ₽</b>\n"
        f"Остаток на твоём балансе: <b>{sender_balance} ₽</b>\n\n"
        "❄️ С теплом, KYLE VPN ✦",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="ок", callback_data="bonus_transfer_done")
        ]]),
        parse_mode="HTML"
    )
    try:
        recipient_notice = await bot.send_message(
            recipient_id,
            "🎄 <b>KYLE VPN · НОВОГОДНИЙ СЕЗОН</b>\n"
            "✧ ━━━━━━━━━━━━━ ❄️ ━━━━━━━━━━━━━ ✧\n"
            "🎁 <b>ТЕБЕ ПЕРЕВЕЛИ БОНУСЫ KYLE VPN!</b>\n"
            f"Получено: <b>+{amount} ₽</b>\n"
            f"От пользователя: <code>{sender_id}</code>\n"
            f"Твой бонусный баланс: <b>{recipient_balance} ₽</b>\n\n"
            "❄️ С теплом, KYLE VPN ✦",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="ок", callback_data="bonus_transfer_done")
            ]]),
            parse_mode="HTML"
        )
        await remember_bot_message(recipient_id, recipient_notice.message_id)
    except Exception as exc:
        print(f"Bonus transfer notification failed for {recipient_id}: {str(exc)[:180]}")
    await callback.answer("Бонусы переведены!")


@dp.message(Command("profile"))
@dp.callback_query(F.data == "profile")
async def profile(event):
    if isinstance(event, CallbackQuery):
        # Убираем индикатор ожидания сразу: мониторинг VPN может отвечать медленно.
        await event.answer("Обновляю профиль…")
    user = await get_user(event.from_user.id)
    if not user:
        await save_user(event.from_user)
        user = await get_user(event.from_user.id)

    subscription = user["subscription_until"]
    now = datetime.now(timezone.utc)
    active = False
    if subscription:
        try:
            active = datetime.fromisoformat(subscription) > now
        except (ValueError, TypeError):
            pass

    days_left_text = ""
    if active:
        expiry = datetime.fromisoformat(subscription)
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        days_left = max(0, int((expiry - now).total_seconds() + 86399) // 86400)
        days_left_text = f"\n⏳ Осталось дней: <b>{days_left}</b>"

    status = (
        f"🟢 Активна до {format_date(subscription)}"
        if active else "🔴 Не активна"
    )
    # Обновляем баланс после сетевого мониторинга: пользователь мог получить
    # кэшбэк/бонус или потратить средства, пока профиль загружал статистику.
    user = await get_user(event.from_user.id) or user
    bonus_balance = await get_bonus_balance(event.from_user.id)

    # Lifetime spend combines successful Telegram payments (stored in kopecks)
    # and manually confirmed orders (stored in rubles).
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM payments "
            "WHERE tg_id = ? AND status = 'paid' AND paid_at IS NOT NULL",
            (event.from_user.id,)
        )
        digital_spend = int((await cursor.fetchone())[0] or 0) / 100
        cursor = await db.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM manual_orders "
            "WHERE tg_id = ? AND status = 'paid' AND confirmed_at IS NOT NULL AND order_type = 'subscription'",
            (event.from_user.id,)
        )
        manual_spend = int((await cursor.fetchone())[0] or 0)

    lifetime_spend = digital_spend + manual_spend
    ranks = [
        (0, "👤 GUEST", 149),
        (149, "⚪ STANDARD", 279),
        (279, "🔹 COMFORT", 399),
        (399, "🔷 OPTIMUM", 499),
        (499, "🟦 PLUS", 599),
        (599, "🟪 ADVANCED", 699),
        (699, "💠 PREMIUM", 799),
        (799, "🚀 EXPERT", 899),
        (899, "⭐ PRO", 949),
        (949, "🌟 VIP", 1049),
        (1049, "🏅 MAX", 1199),
        (1199, "🔥 ULTRA", 1399),
        (1399, "👑 LEGEND", 1599),
        (1599, "💎 ELITE", 1999),
        (1999, "♾️ INFINITY", None),
    ]
    rank_index = max(i for i, (threshold, _, _) in enumerate(ranks) if lifetime_spend >= threshold)
    rank_threshold, rank_name, next_threshold = ranks[rank_index]
    if next_threshold is None:
        rank_progress = "🏆 Максимальный ранг достигнут!"
    else:
        remaining = max(0, next_threshold - lifetime_spend)
        progress = min(10, int((lifetime_spend - rank_threshold) / (next_threshold - rank_threshold) * 10))
        progress_bar = "▰" * progress + "▱" * (10 - progress)
        rank_progress = (
            f"Прогресс: <code>{progress_bar}</code>\n"
            f"До следующего ранга: <b>{remaining:.0f} ₽</b>"
        )

    rank_text = (
        f"<b>{rank_name}</b>\n"
        f"Покупки за всё время: <b>{lifetime_spend:.0f} ₽</b>\n"
        f"{rank_progress}"
    )
    traffic_text = "\n📊 Трафик: пока нет данных"
    activity_text = "\n📡 Статус соединения: нет данных"
    try:
        rows, _, _, _, _ = await get_monitoring_snapshot()
        own = next(
            (item for item in rows if int(item["tg_id"]) == int(event.from_user.id)),
            None
        )
        if own:
            total = own["up"] + own["down"]
            traffic_text = (
                f"\n📊 Использовано трафика: <b>{format_traffic_bytes(total)}</b>"
                f"\n⬆️ Отправлено: {format_traffic_bytes(own['up'])}"
                f"\n⬇️ Получено: {format_traffic_bytes(own['down'])}"
            )
            if own["online"]:
                activity_text = "\n📡 Статус соединения: 🟢 Сейчас онлайн"
            else:
                activity_text = (
                    "\n📡 Статус соединения: ⚪ Не в сети"
                    f"\n🕓 Последняя активность: {format_last_online(own['last_online'])}"
                )
    except Exception as exc:
        print(f"Profile monitoring lookup failed for {event.from_user.id}: {str(exc)[:180]}")

    access_note = ""
    if int(user["vpn_disabled"] or 0):
        access_note = "\n🚫 VPN-доступ отключён администратором"

    subscription_label = (
        "🟢 <b>ДОСТУП АКТИВЕН</b>" if active
        else "⚪ <b>НЕТ АКТИВНОЙ ПОДПИСКИ</b>"
    )
    connection_label = (
        "🟢 В сети" if "🟢 Сейчас онлайн" in activity_text
        else "⚪ Не в сети" if "⚪ Не в сети" in activity_text
        else "⚪ Нет данных"
    )
    text = (
        "🎄 <b>𝐊𝐘𝐋𝐄 𝐕𝐏𝐍 · ТВОЙ ПРОФИЛЬ</b>\n"
        "<b>НОВОГОДНИЙ ЛИЧНЫЙ КАБИНЕТ</b> ✧\n\n"
        f"Рады видеть, <b>{escape(user['first_name'] or 'Пользователь')}</b>!\n"
        f"ID <code>{event.from_user.id}</code>\n\n"
        "🏆 <b>ТВОЙ ПЕРСОНАЛЬНЫЙ УРОВЕНЬ</b>\n"
        f"{rank_text}\n\n"
        "📡 <b>СТАТУС ПОДПИСКИ</b>\n"
        f"{subscription_label}\n"
        f"{'Действует до: <b>' + format_date(subscription) + '</b>' if active else 'Выбери тариф, чтобы открыть доступ.'}"
        f"{days_left_text}\n\n"
        "💎 <b>БОНУСНЫЙ СЧЁТ</b>\n"
        f"<b>{bonus_balance} ₽</b>"
        f"{access_note}\n\n"
        "📊 <b>СЕТЕВАЯ АКТИВНОСТЬ</b>\n"
        f"Подключение: <b>{connection_label}</b>"
        f"{traffic_text}"
        f"{activity_text if 'Последняя активность' in activity_text else ''}\n\n"
        "🎁 <b>ТВОИ ПРИВИЛЕГИИ</b>\n"
        f"Пробный период: <b>{'Уже использован' if user['trial_used'] else 'Можно активировать'}</b>\n"
        f"Друзей приглашено: <b>{await referral_count(event.from_user.id)}</b>"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📜 История покупок", callback_data="payment_history"),
            InlineKeyboardButton(text="💰 История бонусов", callback_data="bonus_history")
        ],
        [InlineKeyboardButton(text="🎁 Перевести бонусы другу", callback_data="bonus_transfer_start")],
        [
            InlineKeyboardButton(text="🔄 Обновить", callback_data="profile"),
            InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")
        ]
    ])
    if isinstance(event, Message):
        await event.answer(text, reply_markup=keyboard, parse_mode="HTML")
    else:
        await event.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")


@dp.callback_query(F.data == "payment_history")
async def payment_history(callback: CallbackQuery):
    user_id = callback.from_user.id
    items = []

    status_labels = {
        "paid": "✅ Оплачен",
        "pending": "🕓 Ожидает оплаты",
        "awaiting_payment": "🕓 Ожидает перевод",
        "payment_reported": "🔎 Проверяется",
        "processing": "⚙️ Обрабатывается",
        "failed": "❌ Не выполнен",
        "rejected": "❌ Отменено",
        "cancelled": "❌ Отменено",
    }

    async with aiosqlite.connect(DB_NAME) as db:
        # Telegram Stars: сумма хранится в звёздах, не в рублях.
        cursor = await db.execute(
            "SELECT tariff_key, amount, currency, status, created_at, paid_at "
            "FROM payments WHERE tg_id = ?",
            (user_id,)
        )
        for tariff_key, amount, currency, status, created_at, paid_at in await cursor.fetchall():
            tariff = TARIFFS.get(str(tariff_key), {})
            items.append({
                "date": paid_at or created_at,
                "name": tariff.get("name", "Тариф " + str(tariff_key)),
                "amount": f"{int(amount or 0)} ⭐" if currency == "XTR" else f"{int(amount or 0)} ₽",
                "method": "Telegram Stars ⭐" if currency == "XTR" else "Онлайн-оплата",
                "status": status_labels.get(status, status),
            })

        # Переводы: показываем и оплаченные, и ожидающие проверки заявки.
        cursor = await db.execute(
            "SELECT tariff_key, amount, status, created_at, confirmed_at, order_type "
            "FROM manual_orders WHERE tg_id = ?",
            (user_id,)
        )
        for tariff_key, amount, status, created_at, confirmed_at, order_type in await cursor.fetchall():
            if order_type != "subscription":
                continue
            tariff = TARIFFS.get(str(tariff_key), {})
            items.append({
                "date": confirmed_at or created_at,
                "name": tariff.get("name", "Тариф " + str(tariff_key)),
                "amount": f"{int(amount or 0)} ₽",
                "method": "Переводом 💳",
                "status": status_labels.get(status, status),
            })

        # Покупки за бонусы учитываются отдельно от обычных платежей.
        cursor = await db.execute(
            "SELECT tariff_key, amount, status, created_at, completed_at "
            "FROM bonus_orders WHERE tg_id = ?",
            (user_id,)
        )
        for tariff_key, amount, status, created_at, completed_at in await cursor.fetchall():
            tariff = TARIFFS.get(str(tariff_key), {})
            items.append({
                "date": completed_at or created_at,
                "name": tariff.get("name", "Тариф " + str(tariff_key)),
                "amount": f"{int(amount or 0)} ₽",
                "method": "Бонусный баланс 💰",
                "status": status_labels.get(status, status),
            })

    items.sort(key=lambda item: item["date"] or "", reverse=True)
    lines = ["📜 <b>ИСТОРИЯ ПОКУПОК KYLE VPN</b>", " ━━━━━━━━━━━━━ "]
    if not items:
        lines.append("Покупок пока нет. Самое время выбрать свой тариф! 🚀")
    else:
        for index, item in enumerate(items[:10], 1):
            lines.append(
                f"\n<b>{index}. {escape(item['name'])}</b>\n"
                f"💳 Сумма: <b>{escape(item['amount'])}</b>\n"
                f"🧾 Способ: {escape(item['method'])}\n"
                f"📌 Статус: {escape(item['status'])}\n"
                f"📅 Дата: {format_date(item['date'])}"
            )
        if len(items) > 10:
            lines.append(f"\nПоказаны последние 10 из {len(items)} заказов.")

    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=navigation_menu(back_callback="profile"),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "bonus_history")
async def bonus_history(callback: CallbackQuery):
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT amount, reason, created_at FROM bonus_transactions WHERE tg_id = ? ORDER BY id DESC LIMIT 10",
            (callback.from_user.id,)
        )
        rows = await cursor.fetchall()

    balance = await get_bonus_balance(callback.from_user.id)
    lines = [
        "💰 <b>ИСТОРИЯ БОНУСНОГО БАЛАНСА</b>",
        " ━━━━━━━━━━━━━ ",
        f"Текущий баланс: <b>{balance} ₽</b>",
    ]
    if not rows:
        lines.append("\nОпераций пока нет.")
    else:
        for amount, reason, created_at in rows:
            sign = "+" if amount > 0 else ""
            lines.append(
                f"\n• <b>{sign}{amount} ₽</b> — {escape(reason)}"
                f"\n  📅 {format_date(created_at)}"
            )

    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=navigation_menu(back_callback="profile"),
        parse_mode="HTML"
    )
    await callback.answer()


async def referral_count(tg_id):
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT COUNT(*) FROM users WHERE referred_by = ?",
            (tg_id,)
        )
        return (await cursor.fetchone())[0]

@dp.callback_query(F.data == "connection_gift_locked")
async def connection_gift_locked(callback: CallbackQuery):
    await callback.answer("Сначала активируйте подарок 🫶", show_alert=True)


@dp.callback_query(F.data == "connection")
async def connection(callback: CallbackQuery):
    # Сразу убираем индикатор ожидания Telegram, не дожидаясь ответа VPN-панели.
    await callback.answer("Загружаю подключения…")
    try:
        user = await get_user(callback.from_user.id)
        subscription = user["subscription_until"] if user else None
        active = False
        expiry = None

        if subscription:
            try:
                expiry = datetime.fromisoformat(subscription)
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
                active = expiry > datetime.now(timezone.utc)
            except (ValueError, TypeError):
                active = False

        # Показываем, сколько оплаченного подарочного срока уже активировано.
        async with aiosqlite.connect(DB_NAME) as db:
            cursor = await db.execute(
                "SELECT tariff_key FROM gift_orders WHERE redeemed_by = ? AND status = 'redeemed'",
                (callback.from_user.id,)
            )
            redeemed_gifts = await cursor.fetchall()
        gifted_days = sum(
            int(TARIFFS.get(row[0], {}).get("days", 0))
            for row in redeemed_gifts
        )
        gifted_months = gifted_days // 30
        gifted_remainder = gifted_days % 30
        gift_period_text = ""
        if gifted_days:
            gift_period_text = (
                f"🎁 Подарочные месяцы: <b>{gifted_months} мес."
                + (f" + {gifted_remainder} дн." if gifted_remainder else "")
                + "</b>\n"
            )

        vpn_link = None
        if active:
            vpn_link, vpn_error = await vpn_link_or_error(
                callback.from_user.id, expiry
            )
            vpn_details = (
                f"\n\n🔑 <b>ТВОЙ КЛЮЧ ДЛЯ ПОДКЛЮЧЕНИЯ:</b>\n<code>{escape(vpn_link)}</code>\n\n"
                "Ключ ниже — запасной вариант для ручного импорта. Для HAPP нажми кнопку 🚀 HAPP ниже и импортируй подписку. Не используй оба способа одновременно — иначе появится дубль."
                if vpn_link else f"\n⚠️ {escape(vpn_error or 'Не удалось получить ссылку')}"
            )
            text = (
                "❄️ <b>ПОДКЛЮЧЕНИЕ KYLE VPN</b>\n"
                " ✧ ━━━━━━━━━━━━━ ✧\n"
                "🟢 Подписка активна.\n"
                f"📅 Действует до: <b>{format_date(subscription)}</b>\n"
                + gift_period_text
                + "📱 Лимит: до 3 одновременных IP-подключений."
                + vpn_details
            )
        else:
            text = (
                "🌍 <b>МОИ ПОДКЛЮЧЕНИЯ</b>\n"
                " ✧ ━━━━━━━━━━━━━ ✧\n"
                "🔴 Активной подписки пока нет.\n\n"
                "Выбери тариф или активируй пробный период."
            )

        await cleanup_previous_bot_messages(
            callback.message.chat.id,
            exclude_message_id=callback.message.message_id
        )
        await remember_bot_message(
            callback.message.chat.id,
            callback.message.message_id
        )
        keyboard_rows = []
        if active and vpn_link and PUBLIC_BASE_URL:
            for app_key, app_title in (
                ("happ", "🚀 HAPP"),
                ("incy", "🔗 INCY"),
                ("hitwave", "📡 HITWAVE")
            ):
                signed_url = build_app_import_url(callback.from_user.id, app_key)
                keyboard_rows.append([InlineKeyboardButton(text=app_title, url=signed_url)])
        elif active and vpn_link:
            text += "\n\n⚠️ Кнопки автоматического импорта временно недоступны. Скопируй ключ выше и добавь его в приложение."
        keyboard_rows.append([
            InlineKeyboardButton(text="👤 Профиль", callback_data="profile"),
            InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")
        ])
        await callback.message.edit_text(
            text,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard_rows),
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Connection menu failed for {callback.from_user.id}: {str(exc)[:300]}")
        try:
            await callback.message.answer(
                "⚠️ Не удалось открыть раздел подключений. Попробуй ещё раз или напиши в поддержку.",
                reply_markup=navigation_menu()
            )
        except Exception as send_exc:
            print(f"Connection fallback failed: {str(send_exc)[:200]}")


def support_menu_content():
    text = (
        "🎅 <b>НОВОГОДНЯЯ ПОДДЕРЖКА KYLE VPN</b>\n"
        " ✧ ━━━━━━━━━━━━━ ✧\n"
        "Если возникли вопросы по оплате, подписке или подключению VPN — "
        "мы поможем разобраться.\n\n"
        "💬 <b>Связь с администратором:</b> @denisabi\n"
        "Нажми кнопку ниже, чтобы открыть личный чат и написать нам."
    )
    keyboard = navigation_menu(extra_rows=[
        [InlineKeyboardButton(text="💬 Написать @denisabi", url="https://t.me/denisabi")]
    ])
    return text, keyboard


@dp.message(Command("help"))
@dp.message(F.text.in_({"🆘 Поддержка", "Поддержка"}))
async def help_message_handler(message: Message):
    text, keyboard = support_menu_content()
    await message.answer(text, reply_markup=keyboard, parse_mode="HTML")


@dp.callback_query(F.data == "help")
async def help_callback_handler(callback: CallbackQuery):
    # Acknowledge immediately so Telegram does not keep the button in loading state.
    await callback.answer()
    text, keyboard = support_menu_content()
    try:
        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    except Exception as exc:
        print(f"Support menu edit failed for {callback.from_user.id}: {str(exc)[:240]}")
        await callback.message.answer(text, reply_markup=keyboard, parse_mode="HTML")


@dp.callback_query(F.data.startswith("support_cat_"))
async def support_category_handler(callback: CallbackQuery):
    # Ignore stale category buttons while support is temporarily disabled.
    await callback.message.edit_text(
        main_menu_text(),
        reply_markup=main_menu(),
        parse_mode="HTML"
    )
    await callback.answer()
    return

    categories = {
        "support_cat_connection": ("🔌 <b>КАТЕГОРИЯ: ПОДКЛЮЧЕНИЕ</b>", "Расскажи, на каком устройстве используешь VPN и что происходит при подключении."),
        "support_cat_payment": ("💳 <b>КАТЕГОРИЯ: ОПЛАТА</b>", "Укажи способ оплаты и номер заявки, если он есть. Не отправляй данные банковской карты."),
        "support_cat_subscription": ("📅 <b>КАТЕГОРИЯ: ПОДПИСКА</b>", "Опиши, что случилось с подпиской. Если есть номер заказа, приложи его."),
        "support_cat_gifts": ("🎁 <b>КАТЕГОРИЯ: ПОДАРКИ И БОНУСЫ</b>", "Расскажи, что не получилось с подарком, бонусами или промокодом."),
        "support_cat_other": ("👨‍💻 <b>КАТЕГОРИЯ: ДРУГОЙ ВОПРОС</b>", "Кратко опиши свой вопрос.")
    }
    title, prompt = categories.get(callback.data, categories["support_cat_other"])
    SUPPORT_SESSIONS[callback.from_user.id] = {
        "category": title,
        "prompt_message_id": callback.message.message_id
    }
    text = (
        "🆘 <b>ОБРАЩЕНИЕ В ПОДДЕРЖКУ KYLE VPN</b>\n"
        f"{title}\n"
        "━━━━━━━━━━━━━\n"
        f"{prompt}\n\n"
        "✉️ Отправь сообщение сюда — мы передадим его администратору."
    )
    keyboard = navigation_menu(
        back_callback="support_cancel",
        back_text="✖️ Отменить обращение"
    )
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    await callback.answer()


@dp.callback_query(F.data == "support_cancel")
async def support_cancel_handler(callback: CallbackQuery):
    SUPPORT_SESSIONS.pop(callback.from_user.id, None)
    await callback.message.edit_text(
        "Обращение отменено. Если понадобится помощь, выбери категорию снова.",
        reply_markup=navigation_menu(back_callback="help", back_text="⬅️ К поддержке")
    )
    await callback.answer()


@dp.message(lambda message: message.chat.type == "private" and message.from_user is not None and message.from_user.id in SUPPORT_SESSIONS)
async def support_message_handler(message: Message):
    session = SUPPORT_SESSIONS.get(message.from_user.id)
    if not session or not ADMIN_ID:
        return
    category = session.get("category") if isinstance(session, dict) else session
    user = message.from_user
    full_name = escape(user.full_name or "Без имени")
    username = f"@{escape(user.username)}" if user.username else "не указан"
    problem_text = message.text or message.caption or ""
    header = (
        "🆘 <b>НОВОЕ ОБРАЩЕНИЕ KYLE VPN</b>\n"
        f"{category}\n"
        "━━━━━━━━━━━━━\n"
        f"👤 Клиент: {full_name}\n"
        f"🔗 Username: {username}\n"
        f"🆔 ID: <code>{user.id}</code>\n"
        "━━━━━━━━━━━━━\n"
        f"📝 <b>ТЕКСТ ПРОБЛЕМЫ:</b>\n{escape(problem_text) if problem_text else 'Сообщение во вложении'}"
    )
    try:
        admin_chat_id = int(ADMIN_ID)
        if admin_chat_id <= 0:
            raise ValueError("ADMIN_ID должен быть личным Telegram ID администратора")
        await bot.send_message(admin_chat_id, header, parse_mode="HTML")
        if not problem_text or message.photo or message.document or message.video or message.voice or message.audio:
            await bot.copy_message(
                chat_id=admin_chat_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id
            )
        SUPPORT_SESSIONS.pop(user.id, None)
        try:
            await message.delete()
        except Exception as delete_exc:
            print(f"Support user-message cleanup failed: {str(delete_exc)[:200]}")
        try:
            await bot.edit_message_text(
                chat_id=message.chat.id,
                message_id=session.get("prompt_message_id"),
                text=main_menu_text(),
                reply_markup=main_menu(),
                parse_mode="HTML"
            )
        except Exception as menu_exc:
            print(f"Support menu restore failed: {str(menu_exc)[:200]}")
    except Exception as exc:
        print(f"Support forwarding failed: {str(exc)[:300]}")
        await message.answer("⚠️ Не удалось отправить обращение. Попробуй позже или напиши напрямую @denisabi.")


@dp.message(Command("xuitest"))
async def xui_test(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return
    try:
        inbound = await xui_get_inbound()
        await message.answer(
            "✅ <b>Связь с 3X-UI работает!</b>\n"
            f"Подключение: <b>{escape(str(inbound['remark']))}</b>\n"
            f"ID: <code>{inbound['id']}</code> · Порт: <code>{inbound['port']}</code>\n"
            f"Протокол: <code>{escape(str(inbound['protocol']))}</code> · Защита: <code>{escape(str(inbound['security']))}</code>",
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"3X-UI connection test failed: {str(exc)[:300]}")
        await message.answer(
            "❌ Не удалось связаться с 3X-UI. Проверь XUI_BASE_URL, токен и Web Base Path в Railway.\n"
            f"Причина: <code>{escape(str(exc)[:250])}</code>",
            parse_mode="HTML"
        )


@dp.message(Command("myid"))
async def my_id(message: Message):
    await message.answer(
        f"Твой Telegram ID: <code>{message.from_user.id}</code>",
        reply_markup=navigation_menu(),
        parse_mode="HTML"
    )


@dp.message(Command("grant"))
async def grant_subscription(message: Message):
    """Admin-only manual subscription activation for testing and support."""
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return

    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer(
            "Формат: /grant TELEGRAM_ID ДНИ\n"
            "Пример: /grant 123456789 30",
            reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель")
        )
        return

    try:
        target_id = int(parts[1])
        days = int(parts[2])
        if target_id <= 0 or days < 1 or days > 3650:
            raise ValueError
    except ValueError:
        await message.answer(
            "Укажи корректный Telegram ID и срок от 1 до 3650 дней.",
            reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель")
        )
        return

    user = await get_user(target_id)
    if not user:
        await message.answer(
            "Пользователь ещё не запускал бота. "
            "Попроси его нажать /start, затем повтори команду.",
            reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель")
        )
        return

    end = await activate_subscription(target_id, days)
    vpn_link, vpn_error = await vpn_link_or_error(target_id, end)
    vpn_details = (
        "\n\nКнопка подключения отправлена пользователю."
        if vpn_link else f"\n⚠️ {vpn_error}"
    )
    await message.answer(
        "✅ Подписка активирована вручную.\n"
        f"Пользователь: <code>{target_id}</code>\n"
        f"Срок: {days} дн.\n"
        f"До: <b>{format_date(end.isoformat())}</b>"
        + vpn_details,
        reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель"),
        parse_mode="HTML"
    )

    try:
        await bot.send_message(
            target_id,
            "🎉 Твоя подписка KYLE VPN активирована!\n"
            f"Действует до: <b>{format_date(end.isoformat())}</b>.\n"
            "Нажми кнопку ниже, чтобы добавить VPN в Happ."
            if vpn_link else "⚠️ Не удалось подготовить ссылку подключения. Напиши в поддержку.",
            reply_markup=(
                InlineKeyboardMarkup(inline_keyboard=[[happ_import_button(vpn_link)]])
                if vpn_link else None
            ),
            parse_mode="HTML"
        )
    except Exception:
        pass


@dp.message(Command("admin"))
async def admin_panel(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return
    # Сначала очищаем все ранее отправленные ботом сообщения в этом чате,
    # затем удаляем команду и показываем только одну актуальную панель.
    await cleanup_previous_bot_messages(message.chat.id)
    try:
        await message.delete()
    except Exception as exc:
        print(f"Admin command cleanup skipped: {str(exc)[:120]}")

    await message.answer(
        "🛠 <b>ПАНЕЛЬ АДМИНИСТРАТОРА</b>\n"
        " ━━━━━━━━━━━━━ \n"
        "Управление KYLE VPN. Выбери действие:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🎁 Выдать подписку", callback_data="admin_grant_help"),
                InlineKeyboardButton(text="🔎 Проверить", callback_data="admin_check_help")
            ],
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats"),
                InlineKeyboardButton(text="👥 Пользователи", callback_data="admin_users")
            ],
            [
                InlineKeyboardButton(text="📡 Мониторинг", callback_data="admin_monitor"),
                InlineKeyboardButton(text="📋 Заявки", callback_data="admin_orders")
            ],
            [
                InlineKeyboardButton(text="🎟 Промокоды", callback_data="admin_promo_help"),
                InlineKeyboardButton(text="🔍 Поиск", callback_data="admin_search")
            ],
            [InlineKeyboardButton(text="⏳ Подписки", callback_data="admin_subscriptions")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")]
        ]),
        parse_mode="HTML"
    )

@dp.callback_query(F.data == "admin_grant_help")
async def admin_grant_help(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await callback.message.answer(
        "🎁 <b>ВЫДАЧА ПОДПИСКИ</b>\n\n"
        "Выдать подписку:\n<code>/grant TELEGRAM_ID ДНИ</code>\n"
        "Например: <code>/grant 123456789 30</code>\n\n"
        "Полностью аннулировать:\n<code>/revoke TELEGRAM_ID</code>\n"
        "Например: <code>/revoke 123456789</code>\n\n"
        "Также аннулирование доступно кнопкой в карточке пользователя.",
        reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель"),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "admin_check_help")
async def admin_check_help(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await callback.message.answer(
        "🔎 <b>ПРОВЕРКА ПОДПИСКИ</b>\n\n"
        "Отправь команду:\n<code>/check TELEGRAM_ID</code>\n"
        "Например: <code>/check 123456789</code>",
        reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель"),
        parse_mode="HTML"
    )
    await callback.answer()

@dp.message(Command("check"))
async def check_subscription(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return

    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer(
            "Формат: /check TELEGRAM_ID",
            reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель")
        )
        return

    try:
        target_id = int(parts[1])
    except ValueError:
        await message.answer(
            "Укажи корректный Telegram ID.",
            reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель")
        )
        return

    user = await get_user(target_id)
    if not user:
        await message.answer(
            "Пользователь не найден в базе бота.",
            reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель")
        )
        return

    until = user["subscription_until"]
    active = False
    if until:
        try:
            active = datetime.fromisoformat(until) > datetime.now(timezone.utc)
        except ValueError:
            pass

    await message.answer(
        "🔎 <b>Статус подписки</b>\n\n"
        f"Telegram ID: <code>{target_id}</code>\n"
        f"Пользователь: {escape(user['first_name'] or 'Без имени')}\n"
        f"Статус: {'🟢 Активна' if active else '🔴 Не активна'}\n"
        f"Действует до: {format_date(until) if until else 'Нет подписки'}",
        reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель"),
        parse_mode="HTML"
    )


@dp.callback_query(F.data == "admin_users")
async def admin_users(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return

    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            SELECT tg_id, username, first_name, created_at, subscription_until
            FROM users
            ORDER BY created_at DESC
            LIMIT 10
        """)
        users = await cursor.fetchall()

    if not users:
        text = "👥 <b>Пользователей пока нет.</b>"
    else:
        lines = ["👥 <b>Последние 10 пользователей</b>", ""]
        now = datetime.now(timezone.utc)
        for user in users:
            until = user["subscription_until"]
            active = False
            if until:
                try:
                    active = datetime.fromisoformat(until) > now
                except ValueError:
                    pass
            name = escape(user["first_name"] or "Без имени")
            username = f" (@{escape(user['username'])})" if user["username"] else ""
            status = "🟢 Активна" if active else "🔴 Не активна"
            lines.append(
                f"• <b>{name}</b>{username}\n"
                f"  ID: <code>{user['tg_id']}</code> · {status}\n"
                f"  📅 Регистрация: {format_date(user['created_at'])}"
            )
        text = "\n".join(lines)

    await callback.message.answer(
        text,
        reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель"),
        parse_mode="HTML"
    )
    await callback.answer()


def format_traffic_bytes(value):
    try:
        size = max(0, float(value or 0))
    except (TypeError, ValueError):
        size = 0
    units = ("Б", "КБ", "МБ", "ГБ", "ТБ")
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "Б" else f"{int(size)} Б"
        size /= 1024


def format_last_online(timestamp):
    try:
        value = int(timestamp or 0)
        if value <= 0:
            return "ещё не подключался"
        if value < 100000000000:
            value *= 1000
        moment = datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        return moment.astimezone(MOSCOW_TZ).strftime("%d.%m.%Y %H:%M МСК")
    except (TypeError, ValueError, OSError, OverflowError):
        return "нет данных"


async def get_monitoring_snapshot():
    # The inbound list includes per-client upload/download counters.
    inbound_list = await xui_request("GET", "inbounds/list")
    inbounds = inbound_list.get("obj") or []
    if isinstance(inbounds, dict):
        inbounds = [inbounds]
    inbound = next(
        (item for item in inbounds
         if isinstance(item, dict) and str(item.get("id")) == str(XUI_INBOUND_ID)),
        None
    )
    if inbound is None:
        inbound_result = await xui_request(
            "GET", f"inbounds/get/{int(XUI_INBOUND_ID)}"
        )
        inbound = inbound_result.get("obj") or {}
        if isinstance(inbound, list):
            inbound = inbound[0] if inbound else {}
    if not inbound:
        raise RuntimeError("Не удалось получить inbound и статистику клиентов")

    stats = inbound.get("clientStats") or []
    if isinstance(stats, str):
        try:
            stats = json.loads(stats)
        except ValueError:
            stats = []
    if isinstance(stats, dict):
        stats = list(stats.values())

    # Fallback for panel versions that omit clientStats from inbound responses.
    if not stats:
        async with aiosqlite.connect(DB_NAME) as db:
            cursor = await db.execute("SELECT tg_id FROM users")
            user_ids = [row[0] for row in await cursor.fetchall()]
        for user_id in user_ids:
            try:
                result = await xui_request(
                    "GET", f"inbounds/getClientTraffics/{quote(f'kyle_{user_id}', safe='')}"
                )
                item = result.get("obj")
                if isinstance(item, dict):
                    stats.append(item)
            except Exception as exc:
                print(f"Traffic lookup failed for {user_id}: {str(exc)[:160]}")

    online_emails = set()
    online_error = None
    try:
        online_result = await xui_request("POST", "inbounds/onlines")
        online_obj = online_result.get("obj") or []
        if isinstance(online_obj, str):
            online_obj = json.loads(online_obj)
        if isinstance(online_obj, list):
            online_emails = {str(item) for item in online_obj}
    except Exception as exc:
        online_error = str(exc)[:180]
        # Some panel builds expose the same method under /clients.
        try:
            online_result = await xui_request("POST", "clients/onlines")
            online_obj = online_result.get("obj") or []
            if isinstance(online_obj, str):
                online_obj = json.loads(online_obj)
            if isinstance(online_obj, list):
                online_emails = {str(item) for item in online_obj}
                online_error = None
        except Exception as fallback_exc:
            online_error = str(fallback_exc)[:180]

    last_online = {}
    last_error = None
    try:
        last_result = await xui_request("POST", "inbounds/lastOnline")
        last_online = last_result.get("obj") or {}
        if isinstance(last_online, str):
            last_online = json.loads(last_online)
        if not isinstance(last_online, dict):
            last_online = {}
    except Exception as exc:
        last_error = str(exc)[:180]
        try:
            last_result = await xui_request("POST", "clients/lastOnline")
            last_online = last_result.get("obj") or {}
            if isinstance(last_online, str):
                last_online = json.loads(last_online)
            if not isinstance(last_online, dict):
                last_online = {}
            last_error = None
        except Exception as fallback_exc:
            last_error = str(fallback_exc)[:180]

    by_email = {
        str(item.get("email")): item
        for item in stats
        if isinstance(item, dict) and item.get("email")
    }
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            SELECT
                u.tg_id, u.username, u.first_name, u.created_at, u.subscription_until,
                (
                    SELECT MAX(p.paid_at)
                    FROM payments p
                    WHERE p.tg_id = u.tg_id
                      AND p.status = 'paid'
                      AND p.order_type = 'subscription'
                ) AS last_paid_at,
                (
                    SELECT MAX(m.confirmed_at)
                    FROM manual_orders m
                    WHERE m.tg_id = u.tg_id
                      AND m.status = 'paid'
                      AND m.order_type = 'subscription'
                ) AS last_manual_paid_at
            FROM users u
            ORDER BY u.created_at DESC
        """)
        users = await cursor.fetchall()

    rows = []
    total_up = 0
    total_down = 0
    for user in users:
        email = f"kyle_{user['tg_id']}"
        stat = by_email.get(email, {})
        up = int(stat.get("up") or 0)
        down = int(stat.get("down") or 0)
        total_up += up
        total_down += down
        paid_dates = [
            value for value in (user["last_paid_at"], user["last_manual_paid_at"])
            if value
        ]
        last_payment_at = max(paid_dates) if paid_dates else None
        rows.append({
            "tg_id": user["tg_id"],
            "name": user["first_name"] or "Пользователь",
            "username": user["username"],
            "email": email,
            "created_at": user["created_at"],
            "subscription_until": user["subscription_until"],
            "last_payment_at": last_payment_at,
            "up": up,
            "down": down,
            "online": email in online_emails,
            "last_online": last_online.get(email),
            "has_stats": bool(stat)
        })

    rows.sort(key=lambda item: item["up"] + item["down"], reverse=True)
    return rows, total_up, total_down, online_error, last_error


@dp.callback_query(F.data == "admin_monitor")
async def admin_monitor(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return

    await callback.answer("Проверяю сервер и клиентов 3X-UI…")
    try:
        rows, total_up, total_down, online_error, last_error = await get_monitoring_snapshot()
    except Exception as exc:
        await callback.message.edit_text(
            "⚠️ <b>Не удалось получить мониторинг 3X-UI.</b>\n"
            f"<code>{escape(str(exc)[:300])}</code>",
            reply_markup=navigation_menu(
                back_callback="admin_home", back_text="⬅️ В админ-панель"
            ),
            parse_mode="HTML"
        )
        return

    server_lines = []
    try:
        status_result = await xui_request("GET", "server/status")
        status = status_result.get("obj") or {}
        if isinstance(status, list):
            status = status[0] if status else {}
        if not isinstance(status, dict) or not status:
            raise RuntimeError("Панель не вернула показатели сервера")

        def status_value(value, suffix=""):
            if value is None or value == "":
                return "нет данных"
            if isinstance(value, (int, float)):
                return f"{value:.1f}{suffix}" if isinstance(value, float) else f"{value}{suffix}"
            return escape(str(value)[:80])

        cpu = status.get("cpu")
        mem = status.get("mem") or {}
        disk = status.get("disk") or {}
        xray = status.get("xray") or {}
        if not isinstance(mem, dict): mem = {}
        if not isinstance(disk, dict): disk = {}
        if not isinstance(xray, dict): xray = {}
        server_lines.append("<b>🖥 СОСТОЯНИЕ СЕРВЕРА</b>")
        server_lines.append(f"⚙️ CPU: <b>{status_value(cpu, '%')}</b>")
        if mem:
            mem_used = mem.get("current")
            mem_total = mem.get("total")
            mem_text = (
                f"{format_traffic_bytes(mem_used)} / {format_traffic_bytes(mem_total)}"
                if mem_used is not None and mem_total else status_value(mem_used)
            )
            server_lines.append(f"🧠 RAM: <b>{mem_text}</b>")
        else:
            server_lines.append("🧠 RAM: нет данных")
        if disk:
            disk_used = disk.get("current")
            disk_total = disk.get("total")
            disk_text = (
                f"{format_traffic_bytes(disk_used)} / {format_traffic_bytes(disk_total)}"
                if disk_used is not None and disk_total else status_value(disk_used)
            )
            server_lines.append(f"💾 Диск: <b>{disk_text}</b>")
        else:
            server_lines.append("💾 Диск: нет данных")
        server_lines.append(f"⏱ Uptime: <b>{status_value(status.get('uptime'))}</b>")
        xray_state = str(xray.get("state") or "").strip().lower()
        xray_running = xray_state in ("running", "run", "started", "true", "1")
        server_lines.append(
            f"🛡 Xray: <b>{'🟢 Работает' if xray_running else ('🔴 Остановлен' if xray_state in ('stop', 'stopped', 'false', '0') else '⚪ Нет подтверждения статуса')}</b>"
        )
        if xray.get("version"):
            server_lines.append(f"🔖 Версия Xray: <code>{escape(str(xray['version'])[:50])}</code>")
        if xray.get("clientCount") is not None:
            server_lines.append(f"👥 Клиентов в Xray: <b>{status_value(xray.get('clientCount'))}</b>")
    except Exception as exc:
        server_lines = [
            "<b>🖥 СОСТОЯНИЕ СЕРВЕРА</b>",
            "⚠️ Метрики CPU/RAM/диска недоступны через API этой панели.",
            f"<code>{escape(str(exc)[:180])}</code>"
        ]

    online_count = sum(1 for item in rows if item["online"])
    lines = [
        "📡 <b>МОНИТОРИНГ KYLE VPN</b>",
        " ━━━━━━━━━━━━━ ",
        *server_lines,
        "",
        "<b>📶 СТАТИСТИКА ПОДКЛЮЧЕНИЙ</b>",
        f"👥 Пользователей в базе: <b>{len(rows)}</b>",
        f"🟢 Сейчас онлайн: <b>{online_count}</b>",
        f"⬆️ Отправлено: <b>{format_traffic_bytes(total_up)}</b>",
        f"⬇️ Получено: <b>{format_traffic_bytes(total_down)}</b>",
        f"📊 Всего трафика: <b>{format_traffic_bytes(total_up + total_down)}</b>",
        f"📅 Отчёт: <b>{datetime.now(MOSCOW_TZ).strftime('%d.%m.%Y %H:%M МСК')}</b>",
        "",
        "<b>КЛИЕНТСКАЯ АНАЛИТИКА · ТОП ПО ТРАФИКУ</b>"
    ]

    if not rows:
        lines.append("Пользователей пока нет.")
    else:
        for item in rows[:10]:
            name = escape(str(item["name"]))
            username = f" (@{escape(item['username'])})" if item["username"] else ""
            status = "🟢 Онлайн" if item["online"] else "⚪ Не в сети"
            last_text = "сейчас" if item["online"] else format_last_online(item["last_online"])
            traffic = format_traffic_bytes(item["up"] + item["down"])
            until = item["subscription_until"]
            expiry_text = "не указано"
            remaining_text = "нет активного периода"
            if until:
                try:
                    expiry_dt = datetime.fromisoformat(until)
                    if expiry_dt.tzinfo is None:
                        expiry_dt = expiry_dt.replace(tzinfo=timezone.utc)
                    expiry_text = format_date(until)
                    seconds_left = (expiry_dt - datetime.now(timezone.utc)).total_seconds()
                    if seconds_left > 0:
                        days_left = int((seconds_left + 86399) // 86400)
                        remaining_text = f"{days_left} дн. осталось"
                    else:
                        remaining_text = "срок истёк"
                except (TypeError, ValueError):
                    expiry_text = "дата не распознана"
            period_start = format_date(item["last_payment_at"]) if item["last_payment_at"] else "нет данных об оплате"
            lines.append(
                f"\n<b>{name}</b>{username}\n"
                f"🆔 ID: <code>{item['tg_id']}</code> · {status}\n"
                f"📅 Регистрация: {format_date(item['created_at'])}\n"
                f"🧾 Последнее продление: {period_start}\n"
                f"📡 Подписка до: <b>{expiry_text}</b>\n"
                f"⏳ Период: {remaining_text}\n"
                f"⬆️ Отправлено: {format_traffic_bytes(item['up'])}\n"
                f"⬇️ Получено: {format_traffic_bytes(item['down'])}\n"
                f"📊 Всего трафика: <b>{traffic}</b>\n"
                f"🕒 Последняя активность: {last_text}"
            )
            if not item["has_stats"]:
                lines.append("⚠️ Счётчики трафика пока не найдены.")
        if len(rows) > 10:
            lines.append(f"\nПоказаны первые 10 из {len(rows)} пользователей.")

    if online_error:
        lines.append("\n⚠️ Онлайн-статус недоступен в API этой версии панели.")
    if last_error:
        lines.append("⚠️ Время последней активности недоступно в API этой версии панели.")

    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=navigation_menu(
            back_callback="admin_home", back_text="⬅️ В админ-панель",
            extra_rows=[
                [InlineKeyboardButton(text="🔄 Обновить мониторинг", callback_data="admin_monitor")],
                [InlineKeyboardButton(text="🧹 Очистить RAM", callback_data="admin_ram_confirm")]
            ]
        ),
        parse_mode="HTML"
    )


@dp.callback_query(F.data == "admin_ram_confirm")
async def admin_ram_confirm(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Да, очистить RAM", callback_data="admin_ram_execute")],
        [InlineKeyboardButton(text="↩️ Отмена", callback_data="admin_monitor")]
    ])
    await callback.message.edit_text(
        "🧹 <b>Очистка RAM</b>\n\n"
        "Будет очищен файловый кэш Linux. VPN и Xray перезапускаться не будут. "
        "Кэш может снова заполниться автоматически — это нормальная работа Linux.\n\n"
        "Продолжить?",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "admin_ram_execute")
async def admin_ram_execute(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return

    host = os.getenv("VPS_HOST", "").strip()
    port_text = os.getenv("VPS_PORT", "22").strip()
    username = os.getenv("VPS_USER", "").strip()
    password = os.getenv("VPS_PASSWORD", "")
    known_hosts_line = os.getenv("VPS_SSH_KNOWN_HOSTS", "").strip()

    if not all((host, username, password, known_hosts_line)):
        await callback.answer("Не настроены переменные SSH в Railway.", show_alert=True)
        return

    try:
        port = int(port_text)
        if not (1 <= port <= 65535):
            raise ValueError("Invalid SSH port")
    except ValueError:
        await callback.answer("Некорректный VPS_PORT.", show_alert=True)
        return

    await callback.answer("Подключаюсь к серверу…")
    await callback.message.edit_text(
        "⏳ <b>Выполняю безопасную очистку RAM…</b>",
        parse_mode="HTML"
    )

    stage = "SSH-подключение"
    try:
        print(
            f"[RAM] Starting SSH connection to {host}:{port} as {username}",
            flush=True
        )
        async with asyncssh.connect(
            host,
            port=port,
            username=username,
            password=password,
            known_hosts=[known_hosts_line],
            agent_path=None,
            client_keys=[],
            connect_timeout=15,
            login_timeout=15
        ) as conn:
            stage = "выполнение команды очистки"
            print("[RAM] SSH connected; running maintenance command", flush=True)
            result = await conn.run(
                "sudo -n /usr/local/sbin/kyle-ram-maintenance",
                check=True,
                timeout=30
            )

        stage = "получение результата"
        output = (result.stdout or "").strip()
        if not output:
            output = "Команда выполнена, но сервер не вернул показатели RAM."
        print("[RAM] Maintenance command completed successfully", flush=True)
        await callback.message.edit_text(
            "✅ <b>Очистка RAM выполнена</b>\n\n"
            f"<pre>{escape(output[:3000])}</pre>\n"
            "🛡 Xray не перезапускался.",
            reply_markup=navigation_menu(
                back_callback="admin_monitor", back_text="⬅️ К мониторингу"
            ),
            parse_mode="HTML"
        )
    except Exception as exc:
        error_text = f"[RAM] Failure during {stage}: {type(exc).__name__}: {exc}"
        print(error_text[:1000], flush=True)
        try:
            await callback.message.edit_text(
                "⚠️ <b>Не удалось выполнить очистку RAM.</b>\n"
                f"Этап: <b>{escape(stage)}</b>\n"
                f"<code>{escape(str(exc)[:400])}</code>",
                reply_markup=navigation_menu(
                    back_callback="admin_monitor", back_text="⬅️ К мониторингу"
                ),
                parse_mode="HTML"
            )
        except Exception as telegram_exc:
            print(
                f"[RAM] Failed to report error to Telegram: "
                f"{type(telegram_exc).__name__}: {telegram_exc}",
                flush=True
            )


def admin_user_keyboard(tg_id, enabled=None):
    rows = []
    if enabled is True:
        rows.append([InlineKeyboardButton(
            text="🚫 Отключить VPN", callback_data=f"admin_access_confirm_disable_{tg_id}"
        )])
    elif enabled is False:
        rows.append([InlineKeyboardButton(
            text="🟢 Восстановить VPN", callback_data=f"admin_access_confirm_enable_{tg_id}"
        )])
    rows.append([InlineKeyboardButton(
        text="⏳ Продлить на 30 дней", callback_data=f"admin_extend_confirm_{tg_id}"
    )])
    rows.append([InlineKeyboardButton(
        text="🗑 Аннулировать подписку", callback_data=f"admin_revoke_confirm_{tg_id}"
    )])
    rows.append([InlineKeyboardButton(
        text="🆕 Сбросить пользователя", callback_data=f"admin_reset_confirm_{tg_id}"
    )])
    rows.append([InlineKeyboardButton(
        text="🔄 Обновить карточку", callback_data=f"admin_user_{tg_id}"
    )])
    return navigation_menu(
        back_callback="admin_home", back_text="⬅️ В админ-панель", extra_rows=rows
    )


async def render_admin_user(callback, tg_id):
    user = await get_user(tg_id)
    if not user:
        await callback.message.answer("Пользователь не найден в базе бота.")
        return

    until = user["subscription_until"]
    now = datetime.now(timezone.utc)
    expiry = None
    active = False
    if until:
        try:
            expiry = datetime.fromisoformat(until)
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            else:
                expiry = expiry.astimezone(timezone.utc)
            active = expiry > now
        except (ValueError, TypeError):
            expiry = None
    remaining = (
        f"{max(0, int((expiry - now).total_seconds() + 86399) // 86400)} дн."
        if active and expiry else ("срок истёк" if until else "нет подписки")
    )

    enabled = None
    client_uuid = None
    xui_note = ""
    try:
        result = await xui_request("GET", f"inbounds/get/{int(XUI_INBOUND_ID)}")
        inbound = result.get("obj") or {}
        if isinstance(inbound, list):
            inbound = inbound[0] if inbound else {}
        settings = _as_dict(inbound.get("settings"))
        clients = settings.get("clients") or []
        client = next((item for item in clients
                       if isinstance(item, dict) and item.get("email") == f"kyle_{tg_id}"), None)
        if client:
            enabled = bool(client.get("enable", True))
            client_uuid = client.get("id")
        else:
            xui_note = "\n⚠️ Клиент не найден в 3X-UI."
    except Exception as exc:
        xui_note = f"\n⚠️ Не удалось проверить 3X-UI: {escape(str(exc)[:160])}"

    # Pull the same traffic/online counters used by the admin monitoring screen.
    traffic_text = "📊 Трафик: нет данных"
    activity_text = "📡 Активность: нет данных"
    try:
        snapshot, _, _, _, _ = await get_monitoring_snapshot()
        own = next((item for item in snapshot if int(item["tg_id"]) == int(tg_id)), None)
        if own:
            traffic_text = (
                f"⬆️ Отправлено: {format_traffic_bytes(own['up'])}\n"
                f"⬇️ Получено: {format_traffic_bytes(own['down'])}\n"
                f"📊 Всего: <b>{format_traffic_bytes(own['up'] + own['down'])}</b>"
            )
            activity_text = (
                "🟢 Сейчас онлайн" if own["online"]
                else f"⚪ Не в сети\n🕒 Последняя активность: {format_last_online(own['last_online'])}"
            )
    except Exception as exc:
        activity_text = f"⚠️ Не удалось загрузить активность: {escape(str(exc)[:120])}"

    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            SELECT
                COUNT(*) AS paid_count,
                COALESCE(SUM(CASE WHEN currency = 'XTR' THEN amount ELSE 0 END), 0) AS stars_total,
                COALESCE(SUM(CASE WHEN currency != 'XTR' THEN amount ELSE 0 END), 0) AS other_total,
                MAX(paid_at) AS last_paid_at
            FROM payments
            WHERE tg_id = ? AND status = 'paid'
        """, (tg_id,))
        payment = await cursor.fetchone()
        cursor = await db.execute("""
            SELECT COUNT(*) AS paid_count, COALESCE(SUM(amount), 0) AS total,
                   MAX(confirmed_at) AS last_paid_at
            FROM manual_orders
            WHERE tg_id = ? AND status = 'paid'
        """, (tg_id,))
        manual = await cursor.fetchone()
        cursor = await db.execute("""
            SELECT COUNT(*) AS completed_count, COALESCE(SUM(amount), 0) AS total
            FROM bonus_orders
            WHERE tg_id = ? AND status = 'paid'
        """, (tg_id,))
        bonus = await cursor.fetchone()
        cursor = await db.execute(
            "SELECT COUNT(*) FROM users WHERE referred_by = ?", (tg_id,)
        )
        referrals = int((await cursor.fetchone())[0] or 0)
        cursor = await db.execute(
            "SELECT COUNT(*) FROM gift_orders WHERE buyer_tg_id = ? AND status IN ('available', 'redeeming', 'redeemed', 'expired')",
            (tg_id,)
        )
        gifts_bought = int((await cursor.fetchone())[0] or 0)
        cursor = await db.execute(
            "SELECT COUNT(*) FROM gift_orders WHERE redeemed_by = ?", (tg_id,)
        )
        gifts_received = int((await cursor.fetchone())[0] or 0)

    bonus_balance = await get_bonus_balance(tg_id)
    paid_count = int(payment["paid_count"] or 0) + int(manual["paid_count"] or 0)
    paid_rubles = int(manual["total"] or 0) + round(int(payment["other_total"] or 0) / 100)
    stars_total = int(payment["stars_total"] or 0)
    bonus_count = int(bonus["completed_count"] or 0)
    last_paid_dates = [
        value for value in (payment["last_paid_at"], manual["last_paid_at"]) if value
    ]
    last_payment = format_date(max(last_paid_dates)) if last_paid_dates else "нет данных"
    created_at = format_date(user["created_at"]) if user["created_at"] else "неизвестно"

    username = f"@{escape(user['username'])}" if user["username"] else "не указан"
    first_name = escape(user["first_name"] or "Без имени")
    sub_status = "🟢 Активна" if active else "🔴 Не активна"
    access_status = (
        "🟢 Включён" if enabled is True else
        "🚫 Отключён" if enabled is False else "❔ Неизвестен"
    )
    body = (
        "👤 <b>КАРТОЧКА ПОЛЬЗОВАТЕЛЯ · PRO</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Имя: <b>{first_name}</b>\n"
        f"Username: {username}\n"
        f"Telegram ID: <code>{tg_id}</code>\n"
        f"Регистрация: <b>{created_at}</b>\n\n"
        "<b>📡 ПОДПИСКА И ДОСТУП</b>\n"
        f"Статус: {sub_status}\n"
        f"Действует до: <b>{format_date(until) if until else 'Нет подписки'}</b>\n"
        f"Осталось: <b>{remaining}</b>\n"
        f"Доступ в 3X-UI: {access_status}"
        f"{xui_note}\n"
        f"UUID: <code>{escape(str(client_uuid)) if client_uuid else 'не найден'}</code>\n\n"
        "<b>💳 ПОКУПКИ И ОПЛАТЫ</b>\n"
        f"Оплаченных заказов: <b>{paid_count}</b>\n"
        f"Оплачено рублями: <b>{paid_rubles} ₽</b>\n"
        f"Оплачено Stars: <b>{stars_total} ⭐</b>\n"
        f"Покупок за бонусы: <b>{bonus_count}</b>\n"
        f"Последняя оплата: <b>{last_payment}</b>\n"
        f"Бонусный баланс: <b>{bonus_balance} ₽</b>\n\n"
        "<b>🎁 АКТИВНОСТЬ И ПРИВИЛЕГИИ</b>\n"
        f"Приглашено друзей: <b>{referrals}</b>\n"
        f"Подарков куплено: <b>{gifts_bought}</b> · получено: <b>{gifts_received}</b>\n"
        f"Пробный период: <b>{'Использован' if user['trial_used'] else 'Не использован'}</b>\n\n"
        "<b>📶 СЕТЕВАЯ АКТИВНОСТЬ</b>\n"
        f"{activity_text}\n{traffic_text}\n\n"
        "Выбери действие:"
    )
    await callback.message.answer(
        body, reply_markup=admin_user_keyboard(tg_id, enabled), parse_mode="HTML"
    )



@dp.callback_query(F.data == "admin_search")
async def admin_search_help(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await callback.message.answer(
        "🔍 <b>ПОИСК ПОЛЬЗОВАТЕЛЕЙ</b>\n\n"
        "Отправь команду с Telegram ID, username или именем:\n"
        "<code>/find 123456789</code>\n"
        "<code>/find username</code>\n"
        "<code>/find Алексей</code>",
        reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель"),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.message(Command("find"))
async def admin_find_user(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Формат: /find TELEGRAM_ID или /find имя/username")
        return
    query = parts[1].strip().lstrip("@")
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        if query.isdigit():
            cursor = await db.execute(
                "SELECT tg_id, username, first_name FROM users WHERE tg_id = ? LIMIT 10",
                (int(query),)
            )
        else:
            pattern = f"%{query}%"
            cursor = await db.execute("""
                SELECT tg_id, username, first_name FROM users
                WHERE username LIKE ? OR first_name LIKE ?
                ORDER BY created_at DESC LIMIT 10
            """, (pattern, pattern))
        found = await cursor.fetchall()
    if not found:
        await message.answer(
            "Ничего не найдено. Пользователь должен хотя бы один раз запустить бота.",
            reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель")
        )
        return
    rows = []
    for user in found:
        title = escape(user["first_name"] or "Без имени")
        if user["username"]:
            title += f" · @{escape(user['username'])}"
        rows.append([InlineKeyboardButton(
            text=f"{title} · {user['tg_id']}",
            callback_data=f"admin_user_{user['tg_id']}"
        )])
    await message.answer(
        f"🔍 Найдено: <b>{len(found)}</b>. Выбери пользователя:",
        reply_markup=navigation_menu(
            back_callback="admin_home", back_text="⬅️ В админ-панель", extra_rows=rows
        ),
        parse_mode="HTML"
    )


@dp.callback_query(F.data.startswith("admin_user_"))
async def admin_user_card(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    try:
        tg_id = int(callback.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Некорректный ID.", show_alert=True)
        return
    await callback.answer("Загружаю карточку…")
    await render_admin_user(callback, tg_id)


@dp.callback_query(F.data == "admin_subscriptions")
async def admin_subscriptions(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    now = datetime.now(timezone.utc)
    soon = (now + timedelta(days=7)).isoformat()
    now_text = now.isoformat()
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            SELECT tg_id, username, first_name, subscription_until FROM users
            WHERE subscription_until IS NOT NULL
              AND subscription_until > ? AND subscription_until <= ?
            ORDER BY subscription_until ASC LIMIT 20
        """, (now_text, soon))
        expiring = await cursor.fetchall()
        cursor = await db.execute("""
            SELECT COUNT(*) FROM users
            WHERE subscription_until IS NOT NULL AND subscription_until <= ?
        """, (now_text,))
        expired_count = (await cursor.fetchone())[0]
        cursor = await db.execute("""
            SELECT COUNT(*) FROM users
            WHERE subscription_until IS NOT NULL AND subscription_until > ?
        """, (now_text,))
        active_count = (await cursor.fetchone())[0]

    lines = [
        "⏳ <b>УПРАВЛЕНИЕ ПОДПИСКАМИ</b>",
        " ━━━━━━━━━━━━━ ",
        f"🟢 Активных: <b>{active_count}</b>",
        f"⚠️ Истекают за 7 дней: <b>{len(expiring)}</b>",
        f"🔴 Истекли: <b>{expired_count}</b>",
        "",
        "<b>Скоро заканчиваются:</b>"
    ]
    rows = []
    for user in expiring:
        name = escape(user["first_name"] or "Без имени")
        remaining = max(0, (datetime.fromisoformat(user["subscription_until"]) - now).days)
        lines.append(
            f"• {name} · <code>{user['tg_id']}</code>\n"
            f"  До: {format_date(user['subscription_until'])} · осталось ~{remaining} дн."
        )
        rows.append([InlineKeyboardButton(
            text=f"👤 {name} · {user['tg_id']}",
            callback_data=f"admin_user_{user['tg_id']}"
        )])
    if not expiring:
        lines.append("Нет подписок, заканчивающихся в ближайшие 7 дней.")
    await callback.message.answer(
        "\n".join(lines),
        reply_markup=navigation_menu(
            back_callback="admin_home", back_text="⬅️ В админ-панель", extra_rows=rows
        ),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin_access_confirm_"))
async def admin_access_confirm(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    try:
        action, tg_id = callback.data.rsplit("_", 2)[-2:]
        tg_id = int(tg_id)
    except (ValueError, IndexError):
        await callback.answer("Некорректное действие.", show_alert=True)
        return
    enable = action == "enable"
    label = "восстановить" if enable else "отключить"
    rows = [[
        InlineKeyboardButton(
            text=f"✅ Да, {label}",
            callback_data=f"admin_access_apply_{action}_{tg_id}"
        ),
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"admin_user_{tg_id}")
    ]]
    await callback.message.answer(
        f"Подтверди: {label} VPN для пользователя <code>{tg_id}</code>?",
        reply_markup=navigation_menu(
            back_callback=f"admin_user_{tg_id}", back_text="⬅️ К карточке", extra_rows=rows
        ),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin_access_apply_"))
async def admin_access_apply(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    parts = callback.data.split("_")
    try:
        action, tg_id = parts[-2], int(parts[-1])
    except (ValueError, IndexError):
        await callback.answer("Некорректное действие.", show_alert=True)
        return
    if action not in ("enable", "disable"):
        await callback.answer("Некорректное действие.", show_alert=True)
        return
    user = await get_user(tg_id)
    if not user:
        await callback.answer("Пользователь не найден.", show_alert=True)
        return
    try:
        if action == "enable":
            until = user["subscription_until"]
            if not until or datetime.fromisoformat(until) <= datetime.now(timezone.utc):
                await callback.answer("Подписка истекла. Сначала продли её.", show_alert=True)
                return
            await xui_request(
                "POST", f"clients/update/{quote(f'kyle_{tg_id}', safe='')}",
                {"enable": True}
            )
            async with aiosqlite.connect(DB_NAME) as db:
                await db.execute("UPDATE users SET vpn_disabled = 0 WHERE tg_id = ?", (tg_id,))
                await db.commit()
            result_text = "🟢 VPN-доступ восстановлен."
        else:
            await xui_request(
                "POST", f"clients/update/{quote(f'kyle_{tg_id}', safe='')}",
                {"enable": False}
            )
            async with aiosqlite.connect(DB_NAME) as db:
                await db.execute("UPDATE users SET vpn_disabled = 1 WHERE tg_id = ?", (tg_id,))
                await db.commit()
            result_text = "🚫 VPN-доступ отключён."
    except Exception as exc:
        await callback.message.answer(
            f"⚠️ Не удалось изменить доступ: <code>{escape(str(exc)[:250])}</code>",
            parse_mode="HTML"
        )
        await callback.answer()
        return
    await callback.answer("Готово.")
    await callback.message.answer(
        f"{result_text}\nПользователь: <code>{tg_id}</code>",
        reply_markup=navigation_menu(
            back_callback=f"admin_user_{tg_id}", back_text="⬅️ К карточке"
        ),
        parse_mode="HTML"
    )
    try:
        await bot.send_message(
            tg_id,
            "🟢 VPN-доступ восстановлен администратором." if action == "enable"
            else "🚫 VPN-доступ временно отключён администратором."
        )
    except Exception:
        pass


async def revoke_subscription_for_admin(tg_id):
    user = await get_user(tg_id)
    if not user:
        raise ValueError("Пользователь не найден в базе бота.")

    result = await xui_request("GET", f"inbounds/get/{int(XUI_INBOUND_ID)}")
    inbound = result.get("obj") or {}
    if isinstance(inbound, list):
        inbound = inbound[0] if inbound else {}
    settings = _as_dict(inbound.get("settings"))
    clients = settings.get("clients") or []
    client = next((item for item in clients
                   if isinstance(item, dict) and item.get("email") == f"kyle_{tg_id}"), None)
    if client:
        await xui_request(
            "POST", f"clients/update/{quote(f'kyle_{tg_id}', safe='')}",
            {"enable": False, "expiryTime": int(datetime.now(timezone.utc).timestamp() * 1000)}
        )

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "UPDATE users SET subscription_until = NULL, vpn_disabled = 0 WHERE tg_id = ?",
            (tg_id,)
        )
        await db.execute("DELETE FROM subscription_reminders WHERE tg_id = ?", (tg_id,))
        await db.commit()
    return bool(client)


async def reset_user_to_newbie(tg_id, admin_id):
    """Reset non-financial progress while preserving immutable payment/order audit."""
    # Disable and expire the 3X-UI client first. If this fails, do not reset local state.
    client_found = await revoke_subscription_for_admin(tg_id)

    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("""
            CREATE TABLE IF NOT EXISTS user_reset_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                reset_by INTEGER NOT NULL,
                snapshot_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("BEGIN IMMEDIATE")

        cursor = await db.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,))
        user_row = await cursor.fetchone()
        if not user_row:
            await db.rollback()
            raise ValueError("Пользователь не найден в базе бота.")

        snapshot = {"users": dict(user_row), "tables": {}}
        progress_tables = {
            "bonus_transactions": "tg_id",
            "promo_redemptions": "tg_id",
            "wheel_spins": "tg_id",
            "daily_bonus_claims": "tg_id",
            "subscription_reminders": "tg_id",
            "renewal_authorizations": "tg_id",
        }
        for table, key_column in progress_tables.items():
            cursor = await db.execute(
                f"SELECT * FROM {table} WHERE {key_column} = ?", (tg_id,)
            )
            snapshot["tables"][table] = [dict(row) for row in await cursor.fetchall()]

        await db.execute(
            "INSERT INTO user_reset_audit (tg_id, reset_by, snapshot_json) VALUES (?, ?, ?)",
            (tg_id, admin_id, json.dumps(snapshot, ensure_ascii=False, default=str))
        )

        # Restore promo-code availability for this user's archived redemptions.
        await db.execute("""
            UPDATE promo_codes
            SET uses_count = MAX(0, uses_count - (
                SELECT COUNT(*) FROM promo_redemptions pr
                WHERE pr.code = promo_codes.code AND pr.tg_id = ?
                  AND pr.revoked_at IS NULL
            ))
            WHERE code IN (SELECT code FROM promo_redemptions WHERE tg_id = ?)
        """, (tg_id, tg_id))

        for table, key_column in progress_tables.items():
            await db.execute(f"DELETE FROM {table} WHERE {key_column} = ?", (tg_id,))

        await db.execute("""
            UPDATE users
            SET created_at = CURRENT_TIMESTAMP,
                trial_used = 0,
                subscription_until = NULL,
                balance = 0,
                referred_by = NULL,
                vpn_disabled = 0
            WHERE tg_id = ?
        """, (tg_id,))
        await db.commit()

    return client_found


@dp.message(Command("resetuser"))
async def reset_user_command(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return
    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer(
            "Формат: /resetuser TELEGRAM_ID\nПример: /resetuser 123456789",
            reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель")
        )
        return
    try:
        tg_id = int(parts[1])
        if tg_id <= 0 or not await get_user(tg_id):
            raise ValueError
    except ValueError:
        await message.answer("Укажи корректный ID существующего пользователя.")
        return

    rows = [[
        InlineKeyboardButton(text="🆕 Да, сбросить полностью", callback_data=f"admin_reset_apply_{tg_id}"),
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"admin_user_{tg_id}")
    ]]
    await message.answer(
        "⚠️ <b>СБРОС ПОЛЬЗОВАТЕЛЯ ДО НОВИЧКА</b>\n\n"
        f"Telegram ID: <code>{tg_id}</code>\n\n"
        "Будут сброшены подписка и пробник, бонусный баланс и история бонусов, "
        "промокоды пользователя, ежедневные бонусы, колесо удачи и реферальная привязка.\n\n"
        "Оплаты, подтверждённые заказы и подарочные операции останутся в финансовом архиве. "
        "Перед сбросом текущие данные сохранятся в закрытом журнале аудита.\n\n"
        "<b>Действие необратимо из интерфейса.</b> Подтверди сброс.",
        reply_markup=navigation_menu(
            back_callback=f"admin_user_{tg_id}", back_text="⬅️ К карточке", extra_rows=rows
        ),
        parse_mode="HTML"
    )


@dp.callback_query(F.data.startswith("admin_reset_confirm_"))
async def admin_reset_confirm(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    try:
        tg_id = int(callback.data.rsplit("_", 1)[1])
    except ValueError:
        await callback.answer("Некорректный ID.", show_alert=True)
        return
    rows = [[
        InlineKeyboardButton(text="🆕 Да, сбросить полностью", callback_data=f"admin_reset_apply_{tg_id}"),
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"admin_user_{tg_id}")
    ]]
    await callback.message.answer(
        "⚠️ <b>СБРОС ДО НОВИЧКА</b>\n\n"
        f"Пользователь <code>{tg_id}</code>.\n"
        "Подписка будет отключена в 3X-UI, пробник и бонусный прогресс обнулятся. "
        "Финансовые платежи и заказы сохранятся. Снимок прежнего состояния попадёт в журнал аудита.\n\n"
        "Подтвердить?",
        reply_markup=navigation_menu(
            back_callback=f"admin_user_{tg_id}", back_text="⬅️ К карточке", extra_rows=rows
        ),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin_reset_apply_"))
async def admin_reset_apply(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    try:
        tg_id = int(callback.data.rsplit("_", 1)[1])
        client_found = await reset_user_to_newbie(tg_id, callback.from_user.id)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except Exception as exc:
        print(f"Admin user reset failed for {callback.data}: {str(exc)[:250]}")
        await callback.message.answer(
            "⚠️ Сброс не выполнен. Проверь доступность 3X-UI и повтори попытку. "
            f"Подробности: <code>{escape(str(exc)[:180])}</code>",
            parse_mode="HTML"
        )
        await callback.answer()
        return

    await callback.answer("Пользователь сброшен до новичка.")
    await callback.message.answer(
        "🆕 <b>ПОЛЬЗОВАТЕЛЬ СБРОШЕН ДО НОВИЧКА</b>\n"
        f"Telegram ID: <code>{tg_id}</code>\n"
        f"Клиент 3X-UI: {'отключён и срок обнулён' if client_found else 'не найден'}\n"
        "Пробник: доступен заново\n"
        "Бонусный баланс: 0 ₽\n"
        "Пользовательская статистика: сброшена\n"
        "Финансовые записи: сохранены в истории\n"
        "Архив прежнего состояния: сохранён.",
        reply_markup=navigation_menu(
            back_callback=f"admin_user_{tg_id}", back_text="⬅️ К карточке"
        ),
        parse_mode="HTML"
    )


@dp.callback_query(F.data.startswith("admin_revoke_confirm_"))
async def admin_revoke_confirm(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    try:
        tg_id = int(callback.data.rsplit("_", 1)[1])
    except ValueError:
        await callback.answer("Некорректный ID.", show_alert=True)
        return
    rows = [[
        InlineKeyboardButton(text="🗑 Да, аннулировать полностью",
                             callback_data=f"admin_revoke_apply_{tg_id}"),
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"admin_user_{tg_id}")
    ]]
    await callback.message.answer(
        "⚠️ <b>Полное аннулирование подписки</b>\n\n"
        f"Пользователь: <code>{tg_id}</code>\n"
        "Срок подписки будет удалён из базы, VPN-клиент отключён в 3X-UI. "
        "Для повторного доступа потребуется выдать новую подписку.",
        reply_markup=navigation_menu(back_callback=f"admin_user_{tg_id}",
                                     back_text="⬅️ К карточке", extra_rows=rows),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin_revoke_apply_"))
async def admin_revoke_apply(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    try:
        tg_id = int(callback.data.rsplit("_", 1)[1])
        client_found = await revoke_subscription_for_admin(tg_id)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except Exception as exc:
        await callback.message.answer(
            f"⚠️ Не удалось аннулировать подписку: <code>{escape(str(exc)[:250])}</code>",
            parse_mode="HTML"
        )
        await callback.answer()
        return
    await callback.answer("Подписка аннулирована.")
    await callback.message.answer(
        "🗑 <b>Подписка полностью аннулирована.</b>\n"
        f"Telegram ID: <code>{tg_id}</code>\n"
        f"Клиент 3X-UI: {'отключён' if client_found else 'не найден'}\n"
        "Срок действия удалён из базы.",
        reply_markup=navigation_menu(back_callback=f"admin_user_{tg_id}",
                                     back_text="⬅️ К карточке"),
        parse_mode="HTML"
    )
    try:
        await bot.send_message(
            tg_id,
            "🚫 Твоя подписка KYLE VPN была аннулирована администратором. "
            "Для восстановления доступа необходимо оформить новую подписку."
        )
    except Exception:
        pass


@dp.message(Command("revoke"))
async def revoke_subscription_command(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return
    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer(
            "Формат: /revoke TELEGRAM_ID\nПример: /revoke 123456789",
            reply_markup=navigation_menu(back_callback="admin_home",
                                         back_text="⬅️ В админ-панель")
        )
        return
    try:
        tg_id = int(parts[1])
        if tg_id <= 0:
            raise ValueError
        client_found = await revoke_subscription_for_admin(tg_id)
    except ValueError as exc:
        await message.answer(str(exc) or "Укажи корректный Telegram ID.")
        return
    except Exception as exc:
        await message.answer(
            f"⚠️ Не удалось аннулировать подписку: <code>{escape(str(exc)[:250])}</code>",
            parse_mode="HTML"
        )
        return
    await message.answer(
        "🗑 <b>Подписка полностью аннулирована.</b>\n"
        f"Telegram ID: <code>{tg_id}</code>\n"
        f"Клиент 3X-UI: {'отключён' if client_found else 'не найден'}",
        reply_markup=navigation_menu(back_callback="admin_home",
                                     back_text="⬅️ В админ-панель"),
        parse_mode="HTML"
    )
    try:
        await bot.send_message(
            tg_id,
            "🚫 Твоя подписка KYLE VPN была аннулирована администратором. "
            "Для восстановления доступа необходимо оформить новую подписку."
        )
    except Exception:
        pass


@dp.callback_query(F.data.startswith("admin_extend_confirm_"))
async def admin_extend_confirm(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    try:
        tg_id = int(callback.data.rsplit("_", 1)[1])
    except ValueError:
        await callback.answer("Некорректный ID.", show_alert=True)
        return
    rows = [[
        InlineKeyboardButton(
            text="✅ Продлить на 30 дней",
            callback_data=f"admin_extend_apply_{tg_id}"
        ),
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"admin_user_{tg_id}")
    ]]
    await callback.message.answer(
        f"Подтверди продление подписки пользователя <code>{tg_id}</code> на 30 дней.",
        reply_markup=navigation_menu(
            back_callback=f"admin_user_{tg_id}", back_text="⬅️ К карточке", extra_rows=rows
        ),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin_extend_apply_"))
async def admin_extend_apply(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    try:
        tg_id = int(callback.data.rsplit("_", 1)[1])
    except ValueError:
        await callback.answer("Некорректный ID.", show_alert=True)
        return
    if not await get_user(tg_id):
        await callback.answer("Пользователь не найден.", show_alert=True)
        return
    end = await activate_subscription(tg_id, 30)
    link, error = await vpn_link_or_error(tg_id, end)
    await callback.answer("Подписка продлена.")
    await callback.message.answer(
        "✅ Подписка продлена на 30 дней.\n"
        f"Пользователь: <code>{tg_id}</code>\n"
        f"Действует до: <b>{format_date(end.isoformat())}</b>\n"
        + ("\nКнопка подключения отправлена пользователю." if link else f"⚠️ {escape(error or 'Не удалось обновить VPN')}"),
        reply_markup=navigation_menu(
            back_callback=f"admin_user_{tg_id}", back_text="⬅️ К карточке"
        ),
        parse_mode="HTML"
    )
    try:
        await bot.send_message(
            tg_id,
            f"🎉 Твоя подписка KYLE VPN продлена на 30 дней!\n"
            f"Действует до: <b>{format_date(end.isoformat())}</b>.\n"
            "Нажми кнопку ниже, чтобы добавить VPN в Happ."
            if link else
            f"Действует до: <b>{format_date(end.isoformat())}</b>.\n"
            f"⚠️ {escape(error or 'Не удалось обновить VPN')}",
            reply_markup=(
                InlineKeyboardMarkup(inline_keyboard=[[happ_import_button(link)]])
                if link else None
            ),
            parse_mode="HTML"
        )
    except Exception:
        pass


async def collect_admin_analytics():
    now = datetime.now(timezone.utc)
    now_text = now.isoformat()
    cutoff_7d = (now - timedelta(days=7)).isoformat()
    cutoff_30d = (now - timedelta(days=30)).isoformat()

    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT COUNT(*) FROM users")
        users_count = (await cursor.fetchone())[0]
        cursor = await db.execute(
            "SELECT COUNT(*) FROM users WHERE subscription_until IS NOT NULL AND subscription_until > ?",
            (now_text,)
        )
        active_count = (await cursor.fetchone())[0]
        cursor = await db.execute("SELECT COALESCE(SUM(balance), 0) FROM users")
        referral_balance = (await cursor.fetchone())[0]
        cursor = await db.execute(
            "SELECT COUNT(*) FROM users WHERE datetime(created_at) >= datetime(?)",
            (cutoff_7d,)
        )
        new_7d = (await cursor.fetchone())[0]
        cursor = await db.execute(
            "SELECT COUNT(*) FROM users WHERE datetime(created_at) >= datetime(?)",
            (cutoff_30d,)
        )
        new_30d = (await cursor.fetchone())[0]

        revenue = {}
        periods = [
            ("За всё время", None),
            ("За 30 дней", cutoff_30d),
            ("За 7 дней", cutoff_7d)
        ]
        for label, cutoff in periods:
            if cutoff:
                cursor = await db.execute(
                    "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM payments "
                    "WHERE status = 'paid' AND paid_at IS NOT NULL AND datetime(paid_at) >= datetime(?)",
                    (cutoff,)
                )
                digital_count, digital_amount = await cursor.fetchone()
                cursor = await db.execute(
                    "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM manual_orders "
                    "WHERE status = 'paid' AND confirmed_at IS NOT NULL AND datetime(confirmed_at) >= datetime(?)",
                    (cutoff,)
                )
            else:
                cursor = await db.execute(
                    "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM payments "
                    "WHERE status = 'paid' AND paid_at IS NOT NULL"
                )
                digital_count, digital_amount = await cursor.fetchone()
                cursor = await db.execute(
                    "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM manual_orders "
                    "WHERE status = 'paid' AND confirmed_at IS NOT NULL"
                )
            manual_count, manual_amount = await cursor.fetchone()
            revenue[label] = {
                "count": int(digital_count or 0) + int(manual_count or 0),
                "amount": float(digital_amount or 0) / 100 + float(manual_amount or 0)
            }

    return {
        "users": users_count,
        "active": active_count,
        "new_7d": new_7d,
        "new_30d": new_30d,
        "referral_balance": referral_balance,
        "revenue": revenue
    }


def format_admin_analytics(data):
    revenue = data["revenue"]
    return (
        "📊 <b>АНАЛИТИКА KYLE VPN</b>\n"
        " ━━━━━━━━━━━━━ \n"
        f"👥 Всего пользователей: <b>{data['users']}</b>\n"
        f"🟢 Активных подписок: <b>{data['active']}</b>\n"
        f"🆕 Новых за 7 дней: <b>{data['new_7d']}</b>\n"
        f"🆕 Новых за 30 дней: <b>{data['new_30d']}</b>\n\n"
        "💰 <b>ПОДТВЕРЖДЁННАЯ ВЫРУЧКА</b>\n"
        f"За всё время: <b>{revenue['За всё время']['amount']:.0f} ₽</b> · оплат: {revenue['За всё время']['count']}\n"
        f"За 30 дней: <b>{revenue['За 30 дней']['amount']:.0f} ₽</b> · оплат: {revenue['За 30 дней']['count']}\n"
        f"За 7 дней: <b>{revenue['За 7 дней']['amount']:.0f} ₽</b> · оплат: {revenue['За 7 дней']['count']}\n\n"
        f"🎁 Бонусный баланс пользователей: <b>{data['referral_balance']} ₽</b>\n"
        "<i>Учитываются только успешные платежи и заявки, подтверждённые администратором. Ожидающие оплаты не входят в выручку.</i>"
    )


@dp.callback_query(F.data == "admin_stats")
async def admin_stats_button(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    try:
        data = await collect_admin_analytics()
        await callback.message.answer(
            format_admin_analytics(data),
            reply_markup=navigation_menu(
                back_callback="admin_home", back_text="⬅️ В админ-панель",
                extra_rows=[[
                    InlineKeyboardButton(text="🔄 Обновить аналитику", callback_data="admin_stats")
                ]]
            ),
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Admin analytics failed: {str(exc)[:200]}")
        await callback.message.answer(
            "⚠️ Не удалось загрузить аналитику. Проверь логи бота.",
            reply_markup=navigation_menu(back_callback="admin_home", back_text="⬅️ В админ-панель")
        )
    await callback.answer()


@dp.message(Command("stats"))
async def admin_stats(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return
    try:
        data = await collect_admin_analytics()
        await message.answer(
            format_admin_analytics(data),
            reply_markup=navigation_menu(
                back_callback="admin_home", back_text="⬅️ В админ-панель",
                extra_rows=[[
                    InlineKeyboardButton(text="🔄 Обновить аналитику", callback_data="admin_stats")
                ]]
            ),
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Admin analytics command failed: {str(exc)[:200]}")
        await message.answer("⚠️ Не удалось загрузить аналитику. Проверь логи бота.")


async def send_subscription_reminder(user_id, subscription_until, reminder_type):
    expiry = datetime.fromisoformat(subscription_until)
    if reminder_type == "3d":
        title = "⏳ До окончания KYLE VPN осталось 3 дня"
        detail = "Твоя подписка скоро закончится. Продли её заранее, чтобы не потерять доступ."
    elif reminder_type == "1d":
        title = "⚠️ Завтра заканчивается KYLE VPN"
        detail = "Остался всего 1 день подписки. Продли её, чтобы VPN продолжил работать."
    else:
        title = "🔴 Подписка KYLE VPN закончилась"
        detail = "Срок подписки истёк. Выбери тариф, чтобы снова пользоваться VPN."

    message = (
        f"<b>{title}</b>\n\n"
        f"{detail}\n"
        f"📅 Дата окончания: <b>{format_date(subscription_until)}</b>"
    )
    await bot.send_message(
        chat_id=user_id,
        text=message,
        reply_markup=navigation_menu(extra_rows=[[
            InlineKeyboardButton(text="🛒 Продлить подписку", callback_data="shop")
        ]]),
        parse_mode="HTML"
    )

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            """
            INSERT OR IGNORE INTO subscription_reminders
                (tg_id, subscription_until, reminder_type)
            VALUES (?, ?, ?)
            """,
            (user_id, subscription_until, reminder_type)
        )
        await db.commit()


async def check_subscription_reminders():
    now = datetime.now(timezone.utc)
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT tg_id, subscription_until
            FROM users
            WHERE subscription_until IS NOT NULL
            """
        )
        users = await cursor.fetchall()

    for user in users:
        user_id = int(user["tg_id"])
        subscription_until = user["subscription_until"]
        try:
            expiry = datetime.fromisoformat(subscription_until)
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            remaining = expiry - now

            if remaining.total_seconds() <= 0:
                # Do not send stale expiration notices for old subscriptions.
                if remaining < -timedelta(hours=24):
                    continue
                reminder_type = "expired"
            elif remaining <= timedelta(days=1):
                reminder_type = "1d"
            elif remaining <= timedelta(days=3):
                reminder_type = "3d"
            else:
                continue

            async with aiosqlite.connect(DB_NAME) as db:
                cursor = await db.execute(
                    """
                    SELECT 1 FROM subscription_reminders
                    WHERE tg_id = ? AND subscription_until = ? AND reminder_type = ?
                    """,
                    (user_id, subscription_until, reminder_type)
                )
                already_sent = await cursor.fetchone()

            if already_sent:
                continue

            try:
                await send_subscription_reminder(
                    user_id, subscription_until, reminder_type
                )
                print(
                    f"Subscription reminder {reminder_type} sent to {user_id}"
                )
            except Exception as exc:
                print(
                    f"Subscription reminder failed for {user_id}: {str(exc)[:180]}"
                )
        except (TypeError, ValueError) as exc:
            print(f"Invalid subscription date for {user_id}: {str(exc)[:120]}")


async def subscription_reminder_loop():
    while True:
        try:
            await check_subscription_reminders()
        except Exception as exc:
            print(f"Subscription reminder loop error: {str(exc)[:200]}")
        await asyncio.sleep(6 * 60 * 60)



def miniapp_api_authorized(request):
    supplied = request.headers.get("X-Kyle-Internal-Token", "")
    return bool(MINIAPP_API_SECRET) and secrets.compare_digest(
        supplied, MINIAPP_API_SECRET
    )


def miniapp_parse_tg_id(request):
    try:
        tg_id = int(request.query.get("tg_id", ""))
        return tg_id if tg_id > 0 else None
    except (TypeError, ValueError):
        return None


async def miniapp_api_overview(request):
    if not miniapp_api_authorized(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    tg_id = miniapp_parse_tg_id(request)
    if not tg_id:
        return web.json_response({"error": "Invalid user"}, status=400)

    user = await get_user(tg_id)
    if not user:
        return web.json_response({"error": "User not found"}, status=404)

    now = datetime.now(timezone.utc)
    subscription_until = user["subscription_until"]
    active = False
    days_left = 0
    if subscription_until:
        try:
            expiry = datetime.fromisoformat(subscription_until)
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            active = expiry > now
            if active:
                days_left = max(0, int((expiry - now).total_seconds() + 86399) // 86400)
        except (TypeError, ValueError):
            pass

    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM payments "
            "WHERE tg_id = ? AND status = 'paid' AND paid_at IS NOT NULL",
            (tg_id,)
        )
        digital_spend = int((await cursor.fetchone())[0] or 0) / 100
        cursor = await db.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM manual_orders "
            "WHERE tg_id = ? AND status = 'paid' AND confirmed_at IS NOT NULL",
            (tg_id,)
        )
        manual_spend = int((await cursor.fetchone())[0] or 0)
        cursor = await db.execute(
            "SELECT COUNT(*) FROM users WHERE referred_by = ?",
            (tg_id,)
        )
        referral_count = int((await cursor.fetchone())[0] or 0)

    lifetime_spend = digital_spend + manual_spend
    ranks = [
        (0, "Бронза", 500),
        (500, "Серебро", 1500),
        (1500, "Золото", 3000),
        (3000, "Алмаз", 5000),
        (5000, "Легенда", None),
    ]
    rank_index = max(
        i for i, (threshold, _, _) in enumerate(ranks)
        if lifetime_spend >= threshold
    )
    rank_threshold, rank_name, next_threshold = ranks[rank_index]
    rank_progress = 100 if next_threshold is None else min(
        100,
        max(0, int((lifetime_spend - rank_threshold) /
                   (next_threshold - rank_threshold) * 100))
    )

    return web.json_response({
        "user": {
            "id": tg_id,
            "first_name": user["first_name"] or "",
            "username": user["username"] or ""
        },
        "subscription": {
            "active": active,
            "until": subscription_until,
            "days_left": days_left,
            "trial_used": bool(user["trial_used"]),
            "vpn_disabled": bool(user["vpn_disabled"] or 0)
        },
        "balance": await get_bonus_balance(tg_id),
        "rank": {
            "name": rank_name,
            "lifetime_spend": round(lifetime_spend, 2),
            "progress": rank_progress,
            "next_threshold": next_threshold
        },
        "referral_count": referral_count,
        "wheel": {
            "free_available": await wheel_free_available(tg_id),
            "paid_spin_price": WHEEL_PAID_SPIN_PRICE
        }
    })


async def miniapp_api_history(request):
    if not miniapp_api_authorized(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    tg_id = miniapp_parse_tg_id(request)
    if not tg_id:
        return web.json_response({"error": "Invalid user"}, status=400)

    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT amount, reason, created_at FROM bonus_transactions "
            "WHERE tg_id = ? ORDER BY id DESC LIMIT 20",
            (tg_id,)
        )
        transactions = [dict(row) for row in await cursor.fetchall()]
        cursor = await db.execute(
            "SELECT spin_type, prize, created_at FROM wheel_spins "
            "WHERE tg_id = ? ORDER BY id DESC LIMIT 10",
            (tg_id,)
        )
        spins = [dict(row) for row in await cursor.fetchall()]

    return web.json_response({
        "transactions": transactions,
        "spins": spins
    })


async def miniapp_api_wheel_spin(request):
    if not miniapp_api_authorized(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request"}, status=400)

    try:
        tg_id = int(payload.get("tg_id", 0))
    except (TypeError, ValueError):
        tg_id = 0
    spin_type = payload.get("spin_type")
    if tg_id <= 0 or spin_type not in ("free", "paid"):
        return web.json_response({"error": "Invalid spin request"}, status=400)

    user = await get_user(tg_id)
    if not user:
        return web.json_response({"error": "User not found"}, status=404)

    ok, error, prize, balance = await perform_wheel_spin(tg_id, spin_type)
    if not ok:
        return web.json_response({"error": error, "balance": balance}, status=409)
    return web.json_response({
        "ok": True,
        "spin_type": spin_type,
        "prize": prize,
        "balance": balance
    })


def build_app_import_url(tg_id, app_key):
    expires = int(datetime.now(timezone.utc).timestamp()) + 600
    payload = f"{int(tg_id)}:{app_key}:{expires}"
    signature = hmac.new(
        (TOKEN or "").encode(),
        payload.encode(),
        hashlib.sha256
    ).hexdigest()
    return f"{PUBLIC_BASE_URL}/connect/{app_key}/{int(tg_id)}/{expires}/{signature}"


def build_happ_subscription_url(tg_id):
    signature = hmac.new(
        (TOKEN or "").encode(),
        f"happ-subscription:{int(tg_id)}".encode(),
        hashlib.sha256
    ).hexdigest()
    return f"{PUBLIC_BASE_URL}/sub/{int(tg_id)}/{signature}"


async def happ_subscription(request):
    try:
        tg_id = int(request.match_info["tg_id"])
    except (KeyError, TypeError, ValueError):
        raise web.HTTPBadRequest()
    signature = request.match_info.get("signature", "")
    expected = hmac.new(
        (TOKEN or "").encode(),
        f"happ-subscription:{tg_id}".encode(),
        hashlib.sha256
    ).hexdigest()
    if tg_id <= 0 or not hmac.compare_digest(signature, expected):
        raise web.HTTPForbidden(text="Ссылка подписки недействительна.")

    user = await get_user(tg_id)
    if not user or not user["subscription_until"]:
        raise web.HTTPForbidden(text="Активная подписка не найдена.")
    try:
        expiry = datetime.fromisoformat(user["subscription_until"])
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= datetime.now(timezone.utc):
            raise web.HTTPForbidden(text="Подписка закончилась.")
    except (TypeError, ValueError):
        raise web.HTTPForbidden(text="Не удалось проверить срок подписки.")

    vpn_link, error = await vpn_link_or_error(tg_id, expiry)
    if not vpn_link:
        raise web.HTTPServiceUnavailable(text=error or "Не удалось получить VPN-ключ.")

    # Happ accepts subscription metadata both in HTTP headers and as
    # comment directives in the decoded subscription body.
    # This account uses an unlimited traffic plan (total=0).
    upload = 0
    download = 0
    try:
        traffic_result = await xui_request(
            "GET", f"inbounds/getClientTraffics/{quote(f'kyle_{tg_id}', safe='')}"
        )
        traffic = traffic_result.get("obj") or {}
        if isinstance(traffic, dict):
            upload = max(0, int(traffic.get("up") or 0))
            download = max(0, int(traffic.get("down") or 0))
    except Exception as exc:
        # Traffic counters are informational; never make a valid subscription
        # unavailable because a particular 3X-UI build lacks this endpoint.
        print(f"HAPP traffic lookup failed for {tg_id}: {str(exc)[:180]}")

    expire_ts = int(expiry.timestamp())
    userinfo = (
        f"upload={upload}; download={download}; total=0; expire={expire_ts}"
    )
    title = "KYLE VPN | Premium"
    update_interval_hours = 24

    subscription_text = "\n".join((
        f"#profile-title: {title}",
        f"#profile-update-interval: {update_interval_hours}",
        f"#subscription-userinfo: {userinfo}",
        vpn_link,
    ))
    body = base64.b64encode(subscription_text.encode("utf-8")).decode("ascii")
    return web.Response(
        text=body,
        content_type="text/plain",
        charset="utf-8",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "profile-title": title,
            "profile-update-interval": str(update_interval_hours),
            "subscription-userinfo": userinfo,
        }
    )


async def app_import_redirect(request):
    app_key = request.match_info.get("app", "")
    if app_key not in ("happ", "incy", "hitwave"):
        raise web.HTTPNotFound()
    try:
        tg_id = int(request.match_info["tg_id"])
        expires = int(request.match_info["expires"])
    except (KeyError, TypeError, ValueError):
        raise web.HTTPBadRequest()
    signature = request.match_info.get("signature", "")
    payload = f"{tg_id}:{app_key}:{expires}"
    expected = hmac.new((TOKEN or "").encode(), payload.encode(), hashlib.sha256).hexdigest()
    now_ts = int(datetime.now(timezone.utc).timestamp())
    if (tg_id <= 0 or expires < now_ts or expires > now_ts + 660
            or not hmac.compare_digest(signature, expected)):
        raise web.HTTPForbidden(text="Ссылка недействительна или устарела. Вернись в бот и попробуй снова.")

    user = await get_user(tg_id)
    if not user or not user["subscription_until"]:
        raise web.HTTPForbidden(text="Активная подписка не найдена. Вернись в KYLE VPN.")
    try:
        expiry = datetime.fromisoformat(user["subscription_until"])
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= datetime.now(timezone.utc):
            raise web.HTTPForbidden(text="Подписка закончилась. Продли её в KYLE VPN.")
    except (TypeError, ValueError):
        raise web.HTTPForbidden(text="Не удалось проверить срок подписки.")

    vpn_link, error = await vpn_link_or_error(tg_id, expiry)
    if not vpn_link:
        raise web.HTTPServiceUnavailable(text=error or "Не удалось получить VPN-ключ.")

    if app_key == "incy":
        # INCY expects the VLESS URI directly after incy://add/.
        # Preserve its original query and fragment instead of re-encoding them.
        target_url = f"incy://add/{vpn_link}"
        app_name = "INCY"
        open_action = f'<a class="open-app" href="{escape(target_url, quote=True)}">🔗 Открыть INCY</a>'
        auto_open_script = ""
    elif app_key == "happ":
        subscription_url = build_happ_subscription_url(tg_id)
        import_payload = quote(subscription_url, safe=":/?&=@")
        target_url = f"happ://add/{import_payload}"
        app_name = "HAPP"
        open_action = f'<a class="open-app" href="{escape(target_url, quote=True)}">🚀 Открыть HAPP</a>'
        auto_open_script = ""
    else:
        # HitWave scheme is not verified: never send a generic vless:// URL,
        # because iOS/Android may route it to another registered VPN client.
        target_url = ""
        app_name = "HITWAVE"
        open_action = '<p><b>Автооткрытие HitWave пока не подтверждено.</b><br>Скопируй ключ ниже и импортируй его в HitWave.</p>'
        auto_open_script = ""

    safe_key = escape(vpn_link)
    safe_name = escape(app_name)
    page = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>KYLE VPN — импорт подключения</title>
<style>
body{{margin:0;background:#111;color:#f5f5f5;font:16px Arial,sans-serif;display:grid;place-items:center;min-height:100vh}}
main{{width:min(440px,calc(100% - 40px));background:#202020;border:1px solid #444;border-radius:18px;padding:24px;box-sizing:border-box}}
button,a{{display:block;width:100%;box-sizing:border-box;border:0;border-radius:12px;padding:14px;margin-top:12px;background:#eee;color:#111;text-align:center;text-decoration:none;font-weight:bold;font-size:16px}}
.open-app{{background:#39d98a;color:#111;font-size:18px;padding:17px}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#111;padding:12px;border-radius:10px;font-size:12px}}
small{{color:#aaa}}
</style></head><body><main>
<h2>🚀 KYLE VPN · {safe_name}</h2>
<p>Нажми кнопку ниже — приложение откроется и получит твой персональный ключ.</p>
{open_action}
<p><small>Если импорт не сработал — скопируй ключ вручную.</small></p>
<pre id="key">{safe_key}</pre>
<button onclick="navigator.clipboard.writeText(document.getElementById('key').innerText).then(()=>this.innerText='Скопировано ✓')">Скопировать ключ</button>
</main><script>
{auto_open_script}
</script></body></html>"""
    return web.Response(text=page, content_type="text/html")


async def start_miniapp_api():
    app = web.Application(client_max_size=16 * 1024)
    app.router.add_get("/connect/{app}/{tg_id}/{expires}/{signature}", app_import_redirect)
    app.router.add_get("/sub/{tg_id}/{signature}", happ_subscription)
    app.router.add_get("/miniapp/overview", miniapp_api_overview)
    app.router.add_get("/miniapp/history", miniapp_api_history)
    app.router.add_post("/miniapp/wheel/spin", miniapp_api_wheel_spin)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", "8080"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"KYLE VPN Mini App API listening on port {port}")
    return runner


@dp.message()
async def bonus_transfer_input(message: Message):
    session = BONUS_TRANSFER_SESSIONS.get(message.from_user.id)
    if not session or not message.text or message.text.startswith("/"):
        return

    value = message.text.strip()
    if session.get("step") == "recipient":
        recipient = None
        async with aiosqlite.connect(DB_NAME) as db:
            db.row_factory = aiosqlite.Row
            if value.startswith("@"):
                cursor = await db.execute(
                    "SELECT tg_id, first_name, username FROM users WHERE lower(username) = lower(?)",
                    (value[1:],)
                )
            elif value.isdigit():
                cursor = await db.execute(
                    "SELECT tg_id, first_name, username FROM users WHERE tg_id = ?",
                    (int(value),)
                )
            else:
                await message.answer("❌ Введи числовой Telegram ID или @username.")
                return
            recipient = await cursor.fetchone()

        if not recipient:
            await message.answer(
                "❌ Не нашёл такого пользователя. Он должен открыть бота хотя бы один раз.\n"
                "Попробуй ещё раз или нажми «Отмена»."
            )
            return
        if int(recipient["tg_id"]) == message.from_user.id:
            await message.answer("❌ Нельзя переводить бонусы самому себе. Укажи другого пользователя.")
            return

        session["recipient_id"] = int(recipient["tg_id"])
        session["recipient_name"] = recipient["first_name"] or (
            "@" + recipient["username"] if recipient["username"] else "пользователь"
        )
        session["step"] = "amount"
        await message.answer(
            f"Получатель: <b>{escape(session['recipient_name'])}</b>\n"
            f"ID: <code>{session['recipient_id']}</code>\n\n"
            "Теперь отправь сумму перевода целым числом от 1 до 1000 ₽.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="❌ Отмена", callback_data="bonus_transfer_cancel")
            ]]),
            parse_mode="HTML"
        )
        return

    if session.get("step") == "amount":
        if not value.isdigit():
            await message.answer("❌ Укажи сумму целым числом от 1 до 1000 ₽.")
            return
        amount = int(value)
        if amount < 1 or amount > 1000:
            await message.answer("❌ За один перевод можно отправить от 1 до 1000 ₽.")
            return
        balance = await get_bonus_balance(message.from_user.id)
        if amount > balance:
            await message.answer(f"❌ Недостаточно бонусов. Сейчас доступно: <b>{balance} ₽</b>.")
            return
        recipient_id = int(session["recipient_id"])
        recipient_name = session["recipient_name"]
        session["step"] = "confirm"
        session["amount"] = amount
        await message.answer(
            "🔎 <b>ПРОВЕРЬ ПЕРЕВОД</b>\n\n"
            f"Получатель: <b>{escape(recipient_name)}</b>\n"
            f"Telegram ID: <code>{recipient_id}</code>\n"
            f"Сумма: <b>{amount} ₽</b>\n"
            f"Твой баланс после перевода: <b>{balance - amount} ₽</b>\n\n"
            "После подтверждения отменить перевод будет нельзя.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="✅ Подтвердить перевод",
                    callback_data=f"bonus_transfer_confirm_{recipient_id}_{amount}"
                )],
                [InlineKeyboardButton(text="❌ Отмена", callback_data="bonus_transfer_cancel")]
            ]),
            parse_mode="HTML"
        )




async def main():
    if not TOKEN:
        raise RuntimeError("Не задана переменная BOT_TOKEN в Railway")

    await init_db()

    # Track outgoing messages and keep callback navigation to one active screen.
    bot.session.middleware.register(track_outgoing_messages)
    dp.callback_query.outer_middleware(cleanup_after_callback)

    api_runner = await start_miniapp_api()

    # Hide Telegram's bot command menu beside the message composer.
    await bot.set_my_commands([])

    print("KYLE VPN запущен!")
    reminder_task = asyncio.create_task(subscription_reminder_loop())
    try:
        await dp.start_polling(bot)
    finally:
        reminder_task.cancel()
        try:
            await reminder_task
        except asyncio.CancelledError:
            pass
        await api_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
