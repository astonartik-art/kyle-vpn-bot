
import asyncio
import os
import sqlite3
import secrets
import aiosqlite
import aiohttp
import json
import uuid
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
    PreCheckoutQuery
)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = os.getenv("ADMIN_ID")
DATA_DIR = "/app/data"
DB_NAME = os.path.join(DATA_DIR, "kyle_vpn.db")
LEGACY_DB_NAME = os.path.join(os.getcwd(), "kyle_vpn.db")
REFERRAL_REWARD_DAYS = 1

bot = Bot(token=TOKEN) if TOKEN else None
dp = Dispatcher()

TRIAL_HOURS = 24

TARIFFS = {
    "1": {"name": "1 месяц", "price": 149, "stars": 100, "days": 30},
    "3": {"name": "3 месяца", "price": 399, "stars": 270, "days": 90},
    "6": {"name": "6 месяцев", "price": 699, "stars": 470, "days": 180},
    "12": {"name": "12 месяцев", "price": 1199, "stars": 800, "days": 365},
}


def navigation_menu(back_callback="home", back_text="⬅️ Назад", extra_rows=None):
    rows = list(extra_rows or [])
    rows.append([
        InlineKeyboardButton(text=back_text, callback_data=back_callback),
        InlineKeyboardButton(text="⌂ Главное меню", callback_data="home")
    ])
    rows.append([
        InlineKeyboardButton(text="▶️ Start", callback_data="start_button")
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_menu():
    # Balanced two-column grid with full-width primary actions.
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🛒 Купить подписку", callback_data="shop"),
            InlineKeyboardButton(text="🎁 Пробный период", callback_data="trial")
        ],
        [
            InlineKeyboardButton(text="👤 Личный кабинет", callback_data="profile"),
            InlineKeyboardButton(text="🌍 Мои подключения", callback_data="connection")
        ],
        [InlineKeyboardButton(text="⚡ Проверить соединение", callback_data="vpn_speed_test")],
        [InlineKeyboardButton(text="👥 Пригласить друга  ·  +1 день", callback_data="referral")],
        [
            InlineKeyboardButton(text="🎟 Промокоды", callback_data="promo_info"),
            InlineKeyboardButton(text="🆘 Поддержка", callback_data="help")
        ],
        [
            InlineKeyboardButton(text="ℹ️ О сервисе", url="https://kyle-vpn-site.vercel.app/about.html"),
            InlineKeyboardButton(text="🔐 Конфиденциальность", url="https://kyle-vpn-site.vercel.app/privacy.html")
        ],
        [InlineKeyboardButton(text="📄 Правила использования", url="https://kyle-vpn-site.vercel.app/terms.html")],
        [InlineKeyboardButton(text="▶️ Start", callback_data="start_button")]
    ])


def shop_menu():
    rows = []
    items = list(TARIFFS.items())
    for index in range(0, len(items), 2):
        rows.append([
            InlineKeyboardButton(
                text=f"{tariff['name']}  ·  {tariff['price']} ₽",
                callback_data=f"buy_{key}"
            )
            for key, tariff in items[index:index + 2]
        ])
    rows.append([
        InlineKeyboardButton(text="⬅️ Назад", callback_data="home"),
        InlineKeyboardButton(text="⌂ Главное меню", callback_data="home")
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
            cursor = await db.execute(
                "SELECT subscription_until FROM users WHERE tg_id = ?",
                (referrer_id,)
            )
            referrer = await cursor.fetchone()
            now = datetime.now(timezone.utc)
            start_at = now

            if referrer and referrer[0]:
                try:
                    current_end = datetime.fromisoformat(referrer[0])
                    if current_end > now:
                        start_at = current_end
                except ValueError:
                    pass

            new_end = start_at + timedelta(days=REFERRAL_REWARD_DAYS)
            await db.execute("""
                UPDATE users
                SET subscription_until = ?
                WHERE tg_id = ?
            """, (new_end.isoformat(), referrer_id))

            rewarded = True

        await db.commit()

    # Keep the 3X-UI client expiry in sync with the database after referral rewards.
    # This also re-enables a previously expired client when the bonus starts a new day.
    if rewarded:
        try:
            vpn_link, vpn_error = await vpn_link_or_error(referrer_id, new_end)
            if vpn_link:
                await bot.send_message(
                    referrer_id,
                    "🎉 <b>Тебе начислен бонус за приглашение!</b>\n"
                    f"➕ +{REFERRAL_REWARD_DAYS} день подписки.\n"
                    f"📅 Действует до: <b>{format_date(new_end.isoformat())}</b>\n\n"
                    "🔗 Обновлённая ссылка для Happy:\n"
                    f"<code>{escape(vpn_link)}</code>",
                    parse_mode="HTML"
                )
            else:
                print(f"Referral VPN sync failed for {referrer_id}: {vpn_error}")
                await bot.send_message(
                    referrer_id,
                    "🎉 Тебе начислен +1 день подписки за приглашение!\n"
                    "Открой «Мои подключения», чтобы обновить VPN-ссылку."
                )
        except Exception as exc:
            print(f"Referral reward notification failed for {referrer_id}: {str(exc)[:200]}")

    return rewarded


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


def format_date(value):
    try:
        dt = datetime.fromisoformat(value)
        return dt.astimezone(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
    except (ValueError, TypeError):
        return "Неизвестно"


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


async def ensure_vpn_client(tg_id, expiry):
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
    sni = (names[0] if names else "") or settings.get("serverName")
    short_id = short_ids[0] if short_ids else ""
    fingerprint = settings.get("fingerprint") or "chrome"
    spider_x = settings.get("spiderX") or "/"
    network = stream.get("network") or "tcp"
    port = int(inbound.get("port") or 0)

    if not port or stream.get("security") != "reality" or not public_key or not sni or not short_id:
        raise RuntimeError("Не удалось прочитать параметры VLESS REALITY из inbound")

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

        await xui_request(
            "POST", f"clients/update/{quote(email, safe='')}",
            {"expiryTime": expiry_ms, "enable": client_enabled, "tgId": tg_id, "limitIp": 3}
        )
    else:
        client_uuid = str(uuid.uuid4())
        await xui_request("POST", "clients/add", {
            "client": {
                "email": email, "id": client_uuid, "flow": XUI_FLOW,
                "expiryTime": expiry_ms, "totalGB": 0, "limitIp": 3,
                "tgId": tg_id, "enable": client_enabled,
                "comment": f"KYLE VPN Telegram {tg_id}"
            },
            "inboundIds": [int(XUI_INBOUND_ID)]
        })

    query = urlencode({
        "type": network, "encryption": "none", "security": "reality",
        "pbk": public_key, "fp": fingerprint, "sni": sni,
        "sid": short_id, "spx": spider_x, "flow": XUI_FLOW
    })
    expiry_label = expiry.astimezone(timezone.utc).strftime("%d.%m.%Y")
    profile_name = f"🇩🇪 Germany | KYLE VPN | До {expiry_label}"
    return (
        f"vless://{client_uuid}@{XUI_SERVER_ADDRESS}:{port}"
        f"?{query}#{quote(profile_name)}"
    )


async def vpn_link_or_error(tg_id, expiry):
    try:
        return await ensure_vpn_client(tg_id, expiry), None
    except Exception as exc:
        print(f"VPN provisioning failed for {tg_id}: {str(exc)[:300]}")
        return None, "Не удалось создать VPN-подключение. Напиши в поддержку."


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


@dp.message(CommandStart())
async def start(message: Message):
    referrer_id = None

    parts = (message.text or "").split(maxsplit=1)

    if len(parts) > 1 and parts[1].startswith("ref_"):
        try:
            referrer_id = int(parts[1][4:])
        except ValueError:
            pass

    rewarded = await register_user(
        message.from_user,
        referrer_id
    )

    welcome = (
        "🛡 <b>K Y L E   V P N</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<b>СВОБОДА. СКОРОСТЬ. ЗАЩИТА.</b>\n\n"
        "Твой личный центр управления VPN.\n"
        "Подписка, подключения и бонусы — в одном месте.\n\n"
        "┌ 🎁 <b>24 часа</b> пробного доступа\n"
        "└ 👥 <b>+1 день</b> за приглашённого друга\n\n"
        "<b>ВЫБЕРИ НУЖНЫЙ РАЗДЕЛ</b>  ↓"
    )

    if rewarded:
        welcome += "\n\n🎉 Твой друг пригласил тебя в KYLE VPN!"

    await message.answer(
        welcome,
        reply_markup=main_menu(),
        parse_mode="HTML"
    )


@dp.callback_query(F.data == "start_button")
async def start_from_button(callback: CallbackQuery):
    await callback.answer("Обновляю главное меню…")
    # Удаляем предыдущее сообщение бота с кнопкой Start, чтобы не копить экраны.
    try:
        await callback.message.delete()
    except Exception as exc:
        print(f"Start message cleanup skipped: {str(exc)[:160]}")
    await register_user(callback.from_user)
    welcome = (
        "🛡 <b>K Y L E   V P N</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<b>СВОБОДА. СКОРОСТЬ. ЗАЩИТА.</b>\n\n"
        "Твой личный центр управления VPN.\n"
        "Подписка, подключения и бонусы — в одном месте.\n\n"
        "┌ 🎁 <b>24 часа</b> пробного доступа\n"
        "└ 👥 <b>+1 день</b> за приглашённого друга\n\n"
        "<b>ВЫБЕРИ НУЖНЫЙ РАЗДЕЛ</b>  ↓"
    )
    await callback.message.answer(
        welcome,
        reply_markup=main_menu(),
        parse_mode="HTML"
    )


@dp.callback_query(F.data == "home")
async def home(callback: CallbackQuery):
    await callback.message.edit_text(
        "🛡 <b>K Y L E   V P N</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<b>ТВОЙ ИНТЕРНЕТ. ТВОИ ПРАВИЛА.</b>\n\n"
        "Управляй подпиской и подключениями.\n"
        "Все возможности сервиса — ниже  ↓",
        reply_markup=main_menu(),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "admin_home")
async def admin_home(callback: CallbackQuery):
    if not ADMIN_ID or str(callback.from_user.id) != ADMIN_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await callback.message.edit_text(
        "🛠 <b>ПАНЕЛЬ АДМИНИСТРАТОРА</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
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
            [InlineKeyboardButton(text="⌂ Главное меню", callback_data="home")]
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
        "━━━━━━━━━━━━━━━━━━",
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
    await callback.message.answer(
        "🎟 <b>ПРОМОКОДЫ KYLE VPN</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Промокоды дают дополнительные дни подписки.\n"
        "Актуальные коды публикуются во время акций KYLE VPN.\n\n"
        "Каждый код можно активировать один раз на аккаунт. "
        "У промокодов есть лимит активаций и срок действия.",
        reply_markup=navigation_menu(extra_rows=[
            [InlineKeyboardButton(text="✅ Активировать промокод", callback_data="promo_help")]
        ]),
        parse_mode="HTML"
    )
    await callback.answer()

@dp.callback_query(F.data == "promo_help")
async def promo_help(callback: CallbackQuery):
    await callback.message.answer(
        "🎟 <b>АКТИВАЦИЯ ПРОМОКОДА</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Введи команду и свой код одним сообщением:\n"
        "<code>/promo KYLE2026</code>\n\n"
        "Если код действителен, бонусные дни автоматически добавятся к подписке.",
        reply_markup=navigation_menu(),
        parse_mode="HTML"
    )
    await callback.answer()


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
            f"\n🔗 Ссылка для Happy:\n<code>{escape(link)}</code>"
            if link else f"\n⚠️ {escape(error or 'Не удалось обновить VPN-ссылку')}"
        )
        await message.answer(
            "🎉 <b>ПРОМОКОД АКТИВИРОВАН!</b>\n"
            f"🎟 Код: <b>{escape(code)}</b>\n"
            f"➕ Начислено дней: <b>{int(promo['days'])}</b>\n"
            f"📅 Подписка действует до: <b>{format_date(new_end.isoformat())}</b>"
            + result,
            parse_mode="HTML",
            reply_markup=navigation_menu()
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
        "━━━━━━━━━━━━━━━━━━\n"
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
    text = (
        "🛒 <b>ТАРИФЫ KYLE VPN</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Выбери срок подписки. Оплата производится в рублях.\n\n"
        "📱 До 3 одновременных подключений на одной подписке.\n"
        "₽ После оплаты срок подписки автоматически добавится к текущему."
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

    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{event.from_user.id}"
    text = (
        "👥 <b>ПРИГЛАШЕНИЕ ДРУЗЕЙ</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Делись своей ссылкой и получай бонусы!\n\n"
        "🎁 <b>Награда:</b> +1 день подписки за каждого нового друга.\n"
        "🔒 Бонус начисляется один раз, когда новый пользователь впервые запускает бота по твоей ссылке.\n\n"
        f"👤 Приглашено друзей: <b>{referrals_count}</b>\n\n"
        f"🔗 <b>Твоя ссылка:</b>\n<code>{link}</code>"
    )
    keyboard = navigation_menu(extra_rows=[[
        InlineKeyboardButton(
            text="📤 Поделиться приглашением",
            url=f"https://t.me/share/url?url={link}&text=Попробуй%20KYLE%20VPN!"
        )
    ]])
    if isinstance(event, Message):
        await event.answer(text, reply_markup=keyboard, parse_mode="HTML")
    else:
        await event.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        await event.answer()

@dp.callback_query(F.data == "trial")
async def trial(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)
    if not user:
        await save_user(callback.from_user)
        user = await get_user(callback.from_user.id)

    if user["trial_used"]:
        await callback.answer(
            "Пробный период уже использован.",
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
        f"\n🔗 <b>Ссылка для Happy:</b>\n<code>{escape(vpn_link)}</code>"
        if vpn_link else f"\n⚠️ {vpn_error}"
    )

    await callback.message.edit_text(
        "🎁 <b>ПРОБНЫЙ ПЕРИОД АКТИВИРОВАН</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "⏱ Срок: <b>24 часа</b>\n"
        f"📅 До: <b>{format_date(end.isoformat())}</b>"
        + vpn_details,
        reply_markup=navigation_menu(extra_rows=[[
            InlineKeyboardButton(text="👤 Мой кабинет", callback_data="profile"),
            InlineKeyboardButton(text="🛒 Тарифы", callback_data="shop")
        ]]),
        parse_mode="HTML"
    )
    await callback.answer("Пробный период активирован!")

@dp.callback_query(F.data.startswith("buy_"))
async def buy(callback: CallbackQuery):
    key = callback.data.replace("buy_", "")
    tariff = TARIFFS.get(key)

    if not tariff:
        await callback.answer("Тариф не найден.", show_alert=True)
        return

    await save_user(callback.from_user)
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            """
            INSERT INTO manual_orders (tg_id, tariff_key, amount, status)
            VALUES (?, ?, ?, 'awaiting_payment')
            """,
            (callback.from_user.id, key, tariff["price"])
        )
        order_id = cursor.lastrowid
        await db.commit()

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🆘 Перейти в чат поддержки",
            url="https://t.me/denisabi"
        )],
        [InlineKeyboardButton(
            text="✅ Я оплатил",
            callback_data=f"order_report_{order_id}"
        )],
        [
            InlineKeyboardButton(text="⬅️ К тарифам", callback_data="shop"),
            InlineKeyboardButton(text="⌂ Главное меню", callback_data="home")
        ]
    ])

    await callback.message.edit_text(
        "🛒 <b>ОФОРМЛЕНИЕ ПОДПИСКИ KYLE VPN</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📦 Тариф: <b>{tariff['name']}</b>\n"
        f"💳 К оплате: <b>{tariff['price']} ₽</b>\n"
        f"🧾 Номер заявки: <code>#{order_id}</code>\n\n"
        "⚠️ Сейчас наблюдаются временные технические трудности на стороне платежей. "
        "Приносим извинения за неудобства. Для оплаты напиши в нашу службу поддержки. "
        "После перевода вернись сюда и нажми «Я оплатил» — мы проверим поступление "
        "средств и после подтверждения бот автоматически выдаст VPN-доступ.",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await callback.answer("Заявка создана.") 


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
            "━━━━━━━━━━━━━━━━━━\n"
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
        "━━━━━━━━━━━━━━━━━━\n"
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
        await db.execute(
            """
            UPDATE manual_orders
            SET status = 'rejected'
            WHERE id = ? AND status = 'payment_reported'
            """,
            (order_id,)
        )
        await db.commit()

    try:
        await bot.send_message(
            order["tg_id"],
            "❌ <b>ЗАЯВКА НА ОПЛАТУ ОТКЛОНЕНА</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Заявка: <code>#{order_id}</code>\n"
            "Мы не смогли подтвердить оплату. VPN-доступ не активирован. "
            "Если ты уже перевёл деньги или считаешь, что произошла ошибка, "
            "напиши в поддержку: @denisabi.",
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Could not notify user about rejected order {order_id}: {str(exc)[:180]}")

    await callback.message.edit_text(
        "❌ <b>ВЫДАЧА ОТКЛОНЕНА</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Заявка: <code>#{order_id}</code>\n"
        f"Пользователь: <code>{order['tg_id']}</code>\n"
        "Статус заявки изменён на «Отклонена». VPN-доступ не выдавался.",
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
        await db.execute(
            "UPDATE manual_orders SET status = 'processing' WHERE id = ? AND status = 'payment_reported'",
            (order_id,)
        )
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

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            """
            UPDATE manual_orders
            SET status = 'paid', confirmed_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (order_id,)
        )
        await db.commit()

    try:
        await bot.send_message(
            order["tg_id"],
            "🎉 <b>ОПЛАТА ПОДТВЕРЖДЕНА — KYLE VPN АКТИВИРОВАН!</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"📦 Тариф: <b>{tariff['name']}</b>\n"
            f"📅 Действует до: <b>{format_date(end.isoformat())}</b>\n\n"
            "🔗 Твоя ссылка для Happ:\n"
            f"<code>{escape(vpn_link)}</code>\n\n"
            "Добавь ссылку в Happ и подключайся. Приятного пользования!",
            parse_mode="HTML"
        )
    except Exception as exc:
        print(f"Could not send activation message to {order['tg_id']}: {str(exc)[:180]}")

    await callback.message.edit_text(
        "✅ <b>ОПЛАТА ПОДТВЕРЖДЕНА</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Заявка: <code>#{order_id}</code>\n"
        f"Пользователь: <code>{order['tg_id']}</code>\n"
        f"Тариф: <b>{tariff['name']}</b> · {tariff['price']} ₽\n"
        f"Подписка до: <b>{format_date(end.isoformat())}</b>\n"
        "VPN-подключение создано и отправлено клиенту.",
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
        and payment[2] == query.currency == "RUB"
        and payment[3] == "pending"
    )

    if not valid:
        await query.answer(
            ok=False,
            error_message="Счёт недействителен или уже обработан. Открой магазин и создай новый."
        )
        return

    await query.answer(ok=True)


@dp.message(F.successful_payment)
async def successful_payment(message: Message):
    payment_info = message.successful_payment
    payload = payment_info.invoice_payload
    charge_id = payment_info.telegram_payment_charge_id
    now = datetime.now(timezone.utc)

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
            or payment["currency"] != "RUB"
            or payment["amount"] != payment_info.total_amount
            or payment_info.currency != "RUB"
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

        cursor = await db.execute(
            "SELECT subscription_until FROM users WHERE tg_id = ?",
            (message.from_user.id,)
        )
        user_row = await cursor.fetchone()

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

        await db.commit()

    vpn_link, vpn_error = await vpn_link_or_error(message.from_user.id, new_end)
    vpn_details = (
        f"\n🔗 <b>Ссылка для Happy:</b>\n<code>{escape(vpn_link)}</code>"
        if vpn_link else f"\n⚠️ {vpn_error}"
    )

    await message.answer(
        "🎉 <b>Оплата прошла успешно!</b>\n\n"
        f"Тариф: <b>{tariff['name']}</b>\n"
        f"Оплачено: <b>{payment_info.total_amount / 100:.2f} ₽</b>\n"
        f"Подписка действует до: <b>{format_date(new_end.isoformat())}</b>"
        + vpn_details,
        reply_markup=main_menu(),
        parse_mode="HTML"
    )

@dp.message(Command("profile"))
@dp.callback_query(F.data == "profile")
async def profile(event):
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

    status = (
        f"🟢 Активна до {format_date(subscription)}"
        if active else "🔴 Не активна"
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

    text = (
        "👤 <b>ЛИЧНЫЙ КАБИНЕТ KYLE VPN</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Имя: <b>{escape(user['first_name'] or 'Пользователь')}</b>\n"
        f"ID: <code>{event.from_user.id}</code>\n\n"
        f"📡 Подписка: <b>{status}</b>"
        f"{access_note}"
        f"{traffic_text}"
        f"{activity_text}\n\n"
        f"🎁 Пробный период: <b>{'Использован' if user['trial_used'] else 'Доступен'}</b>\n"
        f"👥 Приглашено друзей: <b>{await referral_count(event.from_user.id)}</b>"
    )
    keyboard = navigation_menu(extra_rows=[
        [
            InlineKeyboardButton(text="💳 Оплаты", callback_data="payment_history"),
            InlineKeyboardButton(text="🌐 Подключения", callback_data="connection")
        ],
        [
            InlineKeyboardButton(text="🔄 Обновить", callback_data="profile"),
            InlineKeyboardButton(text="🛒 Тарифы", callback_data="shop")
        ]
    ])
    if isinstance(event, Message):
        await event.answer(text, reply_markup=keyboard, parse_mode="HTML")
    else:
        await event.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        await event.answer()


@dp.callback_query(F.data == "payment_history")
async def payment_history(callback: CallbackQuery):
    user_id = callback.from_user.id
    items = []
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "SELECT tariff_key, amount, paid_at FROM payments WHERE tg_id = ? AND status = 'paid' AND paid_at IS NOT NULL",
            (user_id,)
        )
        for tariff_key, amount, paid_at in await cursor.fetchall():
            tariff = TARIFFS.get(str(tariff_key), {})
            items.append({
                "date": paid_at,
                "amount": float(amount or 0) / 100,
                "name": tariff.get("name", "Тариф " + str(tariff_key))
            })
        cursor = await db.execute(
            "SELECT tariff_key, amount, confirmed_at FROM manual_orders WHERE tg_id = ? AND status = 'paid' AND confirmed_at IS NOT NULL",
            (user_id,)
        )
        for tariff_key, amount, confirmed_at in await cursor.fetchall():
            tariff = TARIFFS.get(str(tariff_key), {})
            items.append({
                "date": confirmed_at,
                "amount": float(amount or 0),
                "name": tariff.get("name", "Тариф " + str(tariff_key))
            })

    items.sort(key=lambda item: item["date"] or "", reverse=True)
    lines = ["💳 <b>ИСТОРИЯ ОПЛАТ KYLE VPN</b>", "━━━━━━━━━━━━━━━━━━"]
    if not items:
        lines.append("Подтверждённых оплат пока нет.")
    else:
        for item in items[:10]:
            lines.append(
                "\n• <b>" + escape(item["name"]) + "</b> — "
                + f"{item['amount']:.0f} ₽\n  📅 {format_date(item['date'])}"
            )
        if len(items) > 10:
            lines.append(f"\nПоказаны последние 10 из {len(items)} оплат.")

    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=navigation_menu(extra_rows=[[
            InlineKeyboardButton(text="👤 Вернуться в кабинет", callback_data="profile"),
            InlineKeyboardButton(text="🛒 Тарифы", callback_data="shop")
        ]]),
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

@dp.callback_query(F.data == "connection")
async def connection(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)
    subscription = user["subscription_until"] if user else None
    active = False
    if subscription:
        try:
            active = datetime.fromisoformat(subscription) > datetime.now(timezone.utc)
        except (ValueError, TypeError):
            pass

    if active:
        vpn_link, vpn_error = await vpn_link_or_error(
            callback.from_user.id, datetime.fromisoformat(subscription)
        )
        vpn_details = (
            f"\n🔗 <b>Ссылка для Happy:</b>\n<code>{escape(vpn_link)}</code>"
            if vpn_link else f"\n⚠️ {escape(vpn_error or 'Не удалось получить ссылку')}"
        )
        text = (
            "🌍 <b>МОИ ПОДКЛЮЧЕНИЯ</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "🟢 Подписка активна.\n"
            f"📅 Действует до: <b>{format_date(subscription)}</b>\n"
            "📱 Лимит: до 3 одновременных IP-подключений."
            + vpn_details
        )
    else:
        text = (
            "🌍 <b>МОИ ПОДКЛЮЧЕНИЯ</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "🔴 Активной подписки пока нет.\n\n"
            "Выбери тариф или активируй пробный период."
        )

    await callback.message.edit_text(
        text,
        reply_markup=navigation_menu(extra_rows=[[
            InlineKeyboardButton(text="🛒 Тарифы", callback_data="shop"),
            InlineKeyboardButton(text="👤 Кабинет", callback_data="profile")
        ]]),
        parse_mode="HTML"
    )
    await callback.answer()


# Free support assistant: expanded local knowledge base; no paid API required.
AI_SUPPORT_SESSIONS = set()

# The assistant uses curated, verified service information and flexible phrase matching.
# It does not invent account/payment status or claim to be a generative AI.
AI_SUPPORT_SMALLTALK = [
    (("привет", "прив", "здравствуй", "добрый день", "доброе утро", "добрый вечер", "хай", "hello", "hi", "hey"),
     "Привет! 👋 Рад тебя видеть. Я помощник KYLE VPN. Могу подсказать по подключению, Happ, подписке, оплате и ошибкам. Что случилось?"),
    (("как дела", "как ты", "что нового", "как поживаешь"),
     "Всё отлично, спасибо! 😊 Готов помочь с KYLE VPN. Что хочешь узнать?"),
    (("все работает", "всё работает", "все хорошо", "всё хорошо", "все отлично", "всё отлично", "работает отлично", "все ок", "всё ок", "все норм", "всё нормально", "проблем нет", "все починилось", "все заработало"),
     "Отлично! 😎 Рад, что всё работает. Если что-то понадобится по KYLE VPN — я рядом. Хорошего пользования!"),
    (("спасибо", "благодарю", "спс", "пасиб", "thanks", "thank you"),
     "Всегда пожалуйста! 🤝 Если появятся вопросы по KYLE VPN — пиши."),
    (("пока", "до свидания", "до встречи", "увидимся", "бай", "bye"),
     "До встречи! 👋 Хорошего дня и стабильного соединения!"),
    (("кто ты", "ты кто", "что ты умеешь", "что умеешь", "помощник"),
     "Я бесплатный помощник поддержки KYLE VPN. Подсказываю по установке Happ, настройке подключения, подпискам, пробному периоду, приглашениям и типовым ошибкам. Я не вижу личные платежи и не могу менять подписки."),
    (("что такое vpn", "зачем нужен vpn", "как работает vpn"),
     "VPN создаёт зашифрованное соединение между устройством и VPN-сервером. Он может помогать защищать трафик в недоверенных сетях и менять видимый для сайтов IP-адрес. Сам по себе VPN не делает пользователя полностью анонимным и не защищает от всех угроз."),
    (("ты ии", "ты робот", "ты настоящий"),
     "Я автоматический помощник KYLE VPN на базе локальной базы ответов. Он бесплатный и не использует платный AI API. Если не найду надёжный ответ, подскажу, как связаться с оператором.")
]

AI_SUPPORT_KB = [
    {
        "keys": ("happ", "happy", "установ", "приложен", "добавить vpn", "добавить впн", "подключить vpn", "подключить впн", "импорт", "вставить ссылку", "куда вставить", "как добавить", "настроить приложение"),
        "answer": (
            "📱 <b>Как добавить KYLE VPN в Happ</b>\n\n"
            "1. Открой в боте раздел «Мои подключения».\n"
            "2. Скопируй личную ссылку подключения. Не пересылай её посторонним.\n"
            "3. Открой Happ и нажми «+» для добавления конфигурации.\n"
            "4. Выбери импорт из буфера обмена или вставь ссылку.\n"
            "5. Сохрани профиль и нажми «Подключить».\n\n"
            "Если пункты меню отличаются, напиши, пожалуйста, Android у тебя или iPhone."
        )
    },
    {
        "keys": ("не работает", "ничего не работает", "не грузит", "не открывает", "не открываются сайты", "сайты не открываются", "нет интернета", "интернет пропал", "без интернета", "подключен но", "подключился но", "есть подключение но", "нет сети", "сеть не работает"),
        "answer": (
            "🌐 <b>VPN подключён, но интернет не работает</b>\n\n"
            "1. Отключи VPN и проверь интернет без него.\n"
            "2. Если без VPN интернет тоже не работает — проверь Wi-Fi или мобильную сеть.\n"
            "3. Включи VPN снова.\n"
            "4. Переключись между Wi-Fi и мобильным интернетом.\n"
            "5. Проверь, не включён ли другой VPN, прокси или DNS-фильтр.\n"
            "6. Обнови Happ и перезапусти приложение.\n\n"
            "Напиши, пожалуйста: проблема на Wi-Fi, мобильной сети или на обеих?"
        )
    },
    {
        "keys": ("отключается", "выключается", "сам выключается", "сам отключается", "обрывается", "обрыв", "разрыв", "часто отключ", "теряет соединение", "отваливается", "отвалился", "дисконнект", "disconnect"),
        "answer": (
            "🔄 <b>VPN сам отключается или обрывается</b>\n\n"
            "1. Обнови Happ до последней версии.\n"
            "2. Перезапусти Happ и подключение.\n"
            "3. Проверь работу через другую сеть — Wi-Fi или мобильную.\n"
            "4. На Android отключи для Happ ограничения батареи и фоновую активность, если они включены.\n"
            "5. Проверь, не переключается ли телефон автоматически между Wi-Fi и мобильной сетью.\n\n"
            "Чтобы точнее разобраться, напиши модель телефона и через какую сеть происходит обрыв."
        )
    },
    {
        "keys": ("ошибка", "не подключается", "не соединяется", "не коннектится", "коннект", "connection", "timeout", "failed", "refused", "handshake", "ошибка подключения", "вечное подключение", "крутится", "не запускается vpn", "не включается"),
        "answer": (
            "⚠️ <b>Не получается подключиться</b>\n\n"
            "1. Открой «Мои подключения» и скопируй актуальную ссылку заново.\n"
            "2. Удали старый профиль из Happ и добавь актуальный.\n"
            "3. Убедись, что выбран именно профиль KYLE VPN.\n"
            "4. Проверь подключение через другую сеть.\n"
            "5. Перезапусти приложение и телефон.\n\n"
            "Если видишь текст ошибки — пришли только сам текст, без VPN-ссылки и личных данных."
        )
    },
    {
        "keys": ("медленно", "низкая скорость", "скорость", "тормозит", "лагает", "лаг", "пинг", "задержка", "долго грузит", "медленный интернет", "плохая скорость"),
        "answer": (
            "🚀 <b>Низкая скорость или высокий пинг</b>\n\n"
            "1. Проверь скорость интернета без VPN и с VPN для сравнения.\n"
            "2. Попробуй другую сеть: Wi-Fi вместо мобильной или наоборот.\n"
            "3. Закрой приложения, которые активно загружают данные.\n"
            "4. Перезапусти Happ и подключение.\n"
            "5. Проверь, повторяется ли проблема в разное время.\n\n"
            "Скорость зависит от сети, устройства, маршрута и нагрузки. Напиши, пожалуйста, на какой сети и в каком приложении заметно тормозит."
        )
    },
    {
        "keys": ("айфон", "iphone", "ios", "андроид", "android", "самсунг", "xiaomi", "редми", "redmi", "honor", "хуавей", "huawei", "телефон", "планшет"),
        "answer": (
            "📲 <b>Помощь с устройством</b>\n\n"
            "KYLE VPN можно настроить в приложении Happ. Для точной инструкции важно знать систему устройства.\n"
            "Напиши модель телефона и версию системы, если знаешь. Не присылай пароли, коды подтверждения или личную VPN-ссылку."
        )
    },
    {
        "keys": ("вай фай", "wi-fi", "wifi", "роутер", "домашний интернет", "мобильный интернет", "мобильная сеть", "мтс", "билайн", "мегафон", "теле2", "t2", "оператор связи", "сотовая сеть"),
        "answer": (
            "📡 <b>Проблема с определённой сетью</b>\n\n"
            "1. Проверь, работает ли VPN через Wi-Fi и отдельно через мобильный интернет.\n"
            "2. Если проблема только на одной сети — перезапусти роутер или включи/выключи авиарежим на телефоне.\n"
            "3. Проверь, не включены ли на устройстве другой VPN, прокси или частный DNS.\n\n"
            "Напиши название оператора или тип сети и точный симптом — подберу следующие шаги."
        )
    },
    {
        "keys": ("пробн", "триал", "24 часа", "бесплатн", "тестовый доступ", "тестовый период"),
        "answer": (
            "🎁 <b>Пробный доступ</b>\n\n"
            "В главном меню нажми «Пробный период». Доступ предоставляется на 24 часа, если он ещё не использовался.\n"
            "Если бот сообщает, что пробный период уже активирован, напиши оператору @denisabi."
        )
    },
    {
        "keys": ("приглас", "реферал", "реферальн", "ссылка другу", "другу отправ", "бонус", "получить день", "за друга"),
        "answer": (
            "👥 <b>Бонус за приглашение</b>\n\n"
            "Открой в главном меню «Пригласить друга» и отправь знакомому свою персональную ссылку.\n"
            "За каждого нового пользователя, который впервые запускает бота по твоей ссылке, начисляется +1 день подписки.\n"
            "Если бонус не пришёл, напиши оператору @denisabi."
        )
    },
    {
        "keys": ("купить", "тариф", "цена", "стоимость", "сколько стоит", "оплат", "платеж", "платёж", "чек", "деньги", "возврат", "перевел", "перевёл", "списали", "оплатил", "оплатила", "покупка"),
        "answer": (
            "🛒 <b>Тарифы и оплата</b>\n\n"
            "Открой в главном меню раздел «Купить подписку» — там отображаются доступные тарифы и цены.\n"
            "Если уже оплатил, нажми «Я оплатил» в своей заявке. Проверить поступление денег и оформить возврат может только оператор @denisabi.\n"
            "Не отправляй данные банковской карты, пароли или коды из SMS."
        )
    },
    {
        "keys": ("подписка", "сколько действует", "мой срок", "закончилась", "закончится", "продлить", "личный кабинет", "остаток дней", "сколько дней", "доступ закончился", "нет доступа"),
        "answer": (
            "👤 <b>Информация о подписке</b>\n\n"
            "Открой «Личный кабинет» — там отображается статус и дата окончания подписки.\n"
            "Чтобы продлить доступ, выбери «Купить подписку». Если дата неверная или доступ отключён, напиши оператору @denisabi."
        )
    },
    {
        "keys": ("сколько устройств", "несколько устройств", "два телефона", "три телефона", "компьютер", "ноутбук", "одновременно", "лимит устройств", "лимит ip"),
        "answer": (
            "📱 <b>Подключение нескольких устройств</b>\n\n"
            "Одна подписка KYLE VPN поддерживает до 3 одновременных IP-подключений. Если нужно подключить больше устройств или возникло ограничение, уточни это у оператора @denisabi."
        )
    },
    {
        "keys": ("промокод", "промо код", "купон", "активировать код", "код скидки"),
        "answer": (
            "🎟 <b>Промокод</b>\n\n"
            "Если у тебя есть промокод, отправь команду /promo и следуй подсказкам бота. Условия и срок действия зависят от конкретного кода.\n"
            "Если код не принимается, напиши оператору @denisabi."
        )
    },
    {
        "keys": ("оператор", "человек", "специалист", "живой человек", "сотрудник", "связаться", "позвать", "поддержка", "админ", "администратор"),
        "answer": "👨‍💻 <b>Связь с оператором</b>\n\nНапиши напрямую: @denisabi\n\nНе отправляй пароли, коды подтверждения, API-ключи и полную VPN-ссылку."
    },
    {
        "keys": ("безопасно", "безопасность", "конфиденциальность", "приватность", "данные", "лог", "логи", "анонимность"),
        "answer": (
            "🔐 <b>Безопасность и конфиденциальность</b>\n\n"
            "VPN шифрует трафик на участке между устройством и VPN-сервером, но не гарантирует полную анонимность и не защищает от фишинга, вирусов или передачи данных мошенникам.\n"
            "Не передавай никому свою VPN-ссылку, пароли, коды подтверждения и данные банковских карт. Политика сервиса доступна в разделе «Конфиденциальность» главного меню."
        )
    }
]



# Расширенная локальная языковая база: тысячи комбинаций разговорных формулировок.
# Все варианты ведут к существующим проверенным ответам, ничего не выдумывая о статусе клиента.
AI_SUPPORT_EXPANSION = {
    "не работает": {
        "index": 1,
        "cores": ("не работает", "вообще не работает", "ничего не работает", "не грузит", "не открывает сайты", "нет интернета", "интернет пропал", "подключен но нет интернета", "впн не дает интернет", "после подключения нет сети", "сайты не открываются", "приложения не работают", "не могу зайти", "не могу открыть сайты", "интернет не идет", "сеть пропала", "все зависло", "все перестало работать", "не грузятся приложения", "не грузится ютуб", "не работает телеграм"),
        "aliases": ("инет отвалился", "инет не пашет", "инет лежит", "ничего не грузится", "вообще глухо", "впн включен а толку ноль", "подрубил впн и пропал интернет", "после впн нет инета", "с впн сайты лежат", "не открывается нифига", "не фурычит", "не пашет", "все сломалось", "куда делся интернет", "пропала сеть")
    },
    "отключается": {
        "index": 2,
        "cores": ("сам отключается", "сам выключается", "постоянно отваливается", "соединение обрывается", "впн вылетает", "впн слетает", "теряет подключение", "каждые несколько минут отключается", "не держит соединение", "соединение нестабильное", "постоянные обрывы", "часто разрывает соединение", "отключается в фоне", "отрубается сам", "вылетает подключение"),
        "aliases": ("опять отвалился", "впн отвалился", "коннект пропадает", "дисконнектит", "кикает с впн", "сам вырубается", "сам отрубается", "связь рвется", "связь обрывает", "не держится", "отлетает", "отваливается каждые пять минут")
    },
    "ошибка": {
        "index": 3,
        "cores": ("не подключается", "не коннектится", "не соединяется", "не могу подключиться", "ошибка подключения", "висит подключение", "долго подключается", "не запускается впн", "не включается впн", "бесконечное подключение", "не проходит соединение", "пишет ошибку", "выдает ошибку", "connection failed", "connection timeout", "handshake failed", "connection refused"),
        "aliases": ("не конектит", "не коннектит", "коннект не идет", "не цепляется", "не цепанулся", "не цепляет", "не подрубается", "не подключает", "впн не стартует", "крутится и все", "крутит бесконечно", "висит на подключении", "пишет фейл", "выдает фейлед", "что за ошибка")
    },
    "медленно": {
        "index": 4,
        "cores": ("очень медленно работает", "интернет стал медленным", "низкая скорость интернета", "скорость упала", "плохая скорость", "высокий пинг", "большая задержка", "видео тормозит", "видео долго грузится", "игры лагают", "плохой пинг", "медленно открываются сайты", "скорость через впн", "тормозит интернет", "долго загружает"),
        "aliases": ("инет еле ползет", "все лагает", "лагает жутко", "пинг конский", "пинг скачет", "скорость никакая", "скорость просела", "ютуб тормозит", "видосы не тянет", "играть невозможно", "все тупит", "инет медленный", "долго думает")
    },
    "устройство": {
        "index": 5,
        "cores": ("как настроить на айфоне", "как настроить на андроиде", "на айфоне не работает", "на андроиде не работает", "на телефоне не работает", "установка на телефон", "настройка приложения", "какое приложение скачать", "где скачать happ", "как установить happ", "поддерживает ли iphone", "поддерживает ли android"),
        "aliases": ("у меня айфон", "у меня андроид", "я с айфона", "я с андроида", "телефон самсунг", "телефон сяоми", "на мобиле", "на смартфоне", "для телефона", "для планшета")
    },
    "сеть": {
        "index": 6,
        "cores": ("на вайфае не работает", "на мобильном интернете не работает", "через вай фай не подключается", "через мобильную сеть не подключается", "на домашнем интернете проблема", "на роутере проблема", "через оператора не работает", "на мтс не работает", "на билайне не работает", "на мегафоне не работает", "на теле2 не работает", "на t2 не работает"),
        "aliases": ("вайфай не тянет", "вай фай отваливается", "по вайфаю беда", "по мобильной сети беда", "с симки не работает", "с домашнего инета не работает", "на раздаче не работает", "через раздачу интернета", "на другом интернете работает", "только на вайфае", "только с мобильного")
    },
    "пробный период": {
        "index": 7,
        "cores": ("как получить пробный период", "как включить пробник", "хочу попробовать бесплатно", "есть бесплатный доступ", "сколько длится пробный период", "пробный доступ на сутки", "не дает пробный период", "уже использовал пробный период"),
        "aliases": ("дай тест", "можно тест", "тест на день", "хочу потестить", "хочу попробовать", "бесплатно попробовать", "триал", "тестовый впн", "пробник", "сутки бесплатно")
    },
    "приглашение": {
        "index": 8,
        "cores": ("как пригласить друга", "где моя реферальная ссылка", "как получить бонус за друга", "не начислили бонус", "пригласил друга бонус не пришел", "сколько дают за приглашение", "как работает реферальная программа"),
        "aliases": ("рефка", "реф ссылка", "рефералка", "пригласительная ссылка", "бонус за рефку", "друг зарегистрировался", "плюс день за друга", "как заработать день")
    },
    "оплата": {
        "index": 9,
        "cores": ("как оплатить подписку", "какие есть тарифы", "сколько стоит подписка", "где купить впн", "оплата не проходит", "деньги списались", "оплатил но доступа нет", "как вернуть деньги", "не пришел платеж", "не вижу кнопку оплаты", "как продлить тариф"),
        "aliases": ("кинул деньги", "перевел оплату", "оплатка", "платежка", "списало бабки", "деньги ушли", "оплата зависла", "чек отправил", "купить доступ", "почем подписка", "сколько руб", "какая цена")
    },
    "подписка": {
        "index": 10,
        "cores": ("когда закончится подписка", "сколько осталось подписки", "как узнать срок подписки", "подписка закончилась", "продлить впн", "доступ истек", "подписка активна", "не вижу свою подписку", "почему нет доступа", "как проверить подписку"),
        "aliases": ("мой впн закончился", "срок вышел", "доступ кончился", "сколько дней осталось", "до какого числа действует", "продление", "продлить доступ", "подписочка", "мой тариф", "статус подписки")
    },
    "устройства": {
        "index": 11,
        "cores": ("можно подключить два телефона", "сколько устройств можно подключить", "работает на компьютере", "можно на ноутбуке", "подключить несколько устройств", "одновременно на нескольких устройствах", "лимит подключений", "не подключается второе устройство"),
        "aliases": ("на пк", "на комп", "на ноут", "на втором телефоне", "еще один телефон", "несколько гаджетов", "сколько айпи", "лимит устройств")
    },
    "промокод": {
        "index": 12,
        "cores": ("куда вводить промокод", "как активировать промокод", "промокод не работает", "код не принимается", "есть скидочный код", "где взять промокод", "как применить купон"),
        "aliases": ("промик", "промик не работает", "купончик", "код на скидку", "скидка по коду", "активация кода")
    },
    "оператор": {
        "index": 13,
        "cores": ("позови оператора", "хочу поговорить с человеком", "нужен живой специалист", "как написать администратору", "свяжите с поддержкой", "позвать админа", "где служба поддержки"),
        "aliases": ("человек есть", "оператор онлайн", "админ тут", "позови человека", "соедини с человеком", "живую поддержку", "хочу к оператору")
    },
    "безопасность": {
        "index": 14,
        "cores": ("безопасно ли пользоваться vpn", "защищает ли vpn данные", "видно ли мои сайты", "сохраняются ли логи", "vpn делает анонимным", "кто видит мой ip", "можно ли доверять vpn", "как защищены данные"),
        "aliases": ("меня видно", "следят ли за мной", "палится ли айпи", "скрывает ли айпи", "безопасно ли это", "мои данные в безопасности")
    }
}

AI_SUPPORT_PREFIXES = (
    "", "помоги ", "подскажи ", "объясни ", "скажи ", "у меня ", "бро ", "привет ", "слушай ",
    "пожалуйста ", "можешь помочь ", "что делать если ", "почему ", "как исправить ", "такая проблема ",
    "столкнулся с тем что ", "у меня проблема ", "не понимаю почему ", "вопрос ", "подскажи пожалуйста "
)
AI_SUPPORT_SUFFIXES = (
    "", " пожалуйста", " бро", " что делать", " помоги разобраться", " подскажи решение",
    " как исправить", " почему так", " уже давно", " прямо сейчас", " после обновления",
    " на телефоне", " на айфоне", " на андроиде", " дома", " снова", " опять"
)

def expand_support_phrases():
    for group in AI_SUPPORT_EXPANSION.values():
        index = group["index"]
        if index >= len(AI_SUPPORT_KB):
            continue
        item = AI_SUPPORT_KB[index]
        phrases = set(item["keys"])
        phrases.update(group["cores"])
        phrases.update(group["aliases"])
        for core in group["cores"] + group["aliases"]:
            for prefix in AI_SUPPORT_PREFIXES:
                for suffix in AI_SUPPORT_SUFFIXES:
                    candidate = (prefix + core + suffix).strip()
                    if len(candidate) >= 5:
                        phrases.add(candidate)
        item["keys"] = tuple(phrases)

expand_support_phrases()

def normalize_support_text(value):
    import re
    value = (value or "").lower().replace("ё", "е")
    value = re.sub(r"https?://\S+|vless://\S+", " ", value)
    value = re.sub(r"[^a-zа-я0-9+]+", " ", value)
    return " ".join(value.split())


def find_support_answer(user_text):
    normalized = normalize_support_text(user_text)
    if not normalized:
        return None

    # Short social messages should not fall through to the technical FAQ.
    for phrases, answer in AI_SUPPORT_SMALLTALK:
        if normalized in phrases or any(
            normalized.startswith(phrase + " ") for phrase in phrases
        ):
            return answer

    # Match longer phrases first to avoid broad words winning too early.
    candidates = []
    for item in AI_SUPPORT_KB:
        for key in item["keys"]:
            normalized_key = normalize_support_text(key)
            if normalized_key and normalized_key in normalized:
                candidates.append((len(normalized_key), item["answer"]))
    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    # General help requests: ask what happened instead of showing the fallback.
    help_requests = (
        "помоги", "помогите", "помощь", "нужна помощь",
        "подскажи", "подскажите", "выручай", "что делать",
        "есть вопрос", "у меня вопрос", "help", "can you help",
    )
    if any(phrase in normalized for phrase in help_requests):
        return (
            "Конечно, помогу! 😊 Напиши, что именно случилось. "
            "Например: не подключается VPN, пропал интернет, Happ выдаёт ошибку "
            "или вопрос по подписке. Разберёмся пошагово."
        )

    return None


def ai_support_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔚 Завершить диалог", callback_data="ai_support_end")],
        [InlineKeyboardButton(text="👨‍💻 Оператор", url="https://t.me/denisabi")]
    ])


@dp.callback_query(F.data == "ai_support_start")
async def ai_support_start(callback: CallbackQuery):
    AI_SUPPORT_SESSIONS.add(callback.from_user.id)
    await callback.message.edit_text(
        "🧠 <b>УМНАЯ ПОДДЕРЖКА KYLE VPN</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Привет! Я бесплатный помощник KYLE VPN. Понимаю обычные вопросы и разные формулировки.\n\n"
        "Могу помочь с Happ, установкой, подключением, скоростью, ошибками, подпиской, оплатой и пробным периодом.\n\n"
        "Напиши вопрос своими словами. Не отправляй пароли, коды подтверждения, API-ключи и полные VPN-ссылки.",
        reply_markup=ai_support_keyboard(),
        parse_mode="HTML"
    )
    await callback.answer("Поддержка включена")


@dp.callback_query(F.data == "ai_support_end")
async def ai_support_end(callback: CallbackQuery):
    AI_SUPPORT_SESSIONS.discard(callback.from_user.id)
    await callback.message.edit_text(
        "✅ Диалог с помощником завершён. Если понадобится помощь, "
        "снова открой раздел «Поддержка».",
        reply_markup=navigation_menu(back_callback="help"),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.message(F.text, lambda message: message.from_user.id in AI_SUPPORT_SESSIONS and not (message.text or "").startswith("/"))
async def ai_support_message(message: Message):
    user_text = (message.text or "").strip()
    if not user_text:
        return
    if len(user_text) > 2000:
        await message.answer("Сообщение слишком длинное. Отправь, пожалуйста, короче.")
        return

    answer = find_support_answer(user_text)
    if answer is None:
        answer = (
            "🤔 Пока не уверен, что правильно понял вопрос.\n\n"
            "Попробуй описать проблему чуть подробнее: что нажимаешь, что происходит и какое устройство используешь.\n"
            "Я могу помочь с установкой Happ, подключением, интернетом, скоростью, подпиской, оплатой и ошибками.\n\n"
            "Если нужна помощь человека — напиши оператору @denisabi. Не отправляй пароли, коды подтверждения, API-ключи или полную VPN-ссылку."
        )

    await message.answer(
        answer,
        reply_markup=ai_support_keyboard(),
        parse_mode="HTML"
    )


@dp.callback_query(F.data == "vpn_speed_test")
async def vpn_speed_test(callback: CallbackQuery):
    """Проверяет доступность VPN-порта и задержку TCP-подключения с сервера бота."""
    await callback.answer("Проверяю соединение…")
    status_message = await callback.message.answer(
        "⚡ <b>ПРОВЕРКА VPN-СОЕДИНЕНИЯ</b>\n"
        "Проверяю доступность VPN-сервера и время отклика…",
        parse_mode="HTML"
    )

    try:
        inbound = await xui_get_inbound()
        port = int(inbound.get("port") or 0)
        if not port:
            raise RuntimeError("У VPN-сервера не найден порт подключения")

        started = asyncio.get_running_loop().time()
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(XUI_SERVER_ADDRESS, port),
            timeout=5
        )
        latency_ms = round((asyncio.get_running_loop().time() - started) * 1000)
        writer.close()
        await writer.wait_closed()

        if latency_ms < 100:
            quality = "🟢 Отличный отклик"
        elif latency_ms < 250:
            quality = "🟡 Нормальный отклик"
        else:
            quality = "🟠 Высокая задержка"

        result_text = (
            "⚡ <b>РЕЗУЛЬТАТ ПРОВЕРКИ</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "🟢 VPN-сервер доступен\n"
            f"📡 Время TCP-отклика: <b>{latency_ms} мс</b>\n"
            f"📍 Сервер: <code>{escape(XUI_SERVER_ADDRESS)}</code>\n"
            f"🔌 Порт: <code>{port}</code>\n"
            f"{quality}\n\n"
            "<i>Это проверка доступности сервера из бота, а не измерение "
            "скорости интернета на твоём устройстве через VPN.</i>"
        )
    except asyncio.TimeoutError:
        result_text = (
            "🔴 <b>VPN-сервер не ответил за 5 секунд.</b>\n"
            "Возможно, сервер или порт временно недоступен. Попробуй позже."
        )
    except Exception as exc:
        print(f"VPN connectivity test failed: {str(exc)[:200]}")
        result_text = (
            "⚠️ <b>Не удалось проверить VPN-сервер.</b>\n"
            "Проверь подключение позже или напиши в поддержку."
        )

    await status_message.edit_text(
        result_text,
        reply_markup=navigation_menu(back_callback="home"),
        parse_mode="HTML"
    )


@dp.message(Command("help"))
@dp.callback_query(F.data == "help")
async def help_handler(event):
    text = (
        "🆘 <b>ЦЕНТР ПОДДЕРЖКИ KYLE VPN</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Мы поможем разобраться с ботом и подпиской.\n\n"
        "💬 Нажми кнопку ниже, чтобы связаться с поддержкой.\n"
        "📚 Информация о сервисе и правила доступны на сайте."
    )
    keyboard = navigation_menu(extra_rows=[
        [InlineKeyboardButton(text="🧠 Умная поддержка", callback_data="ai_support_start")],
        [InlineKeyboardButton(text="💬 Написать оператору", url="https://t.me/denisabi")],
        [
            InlineKeyboardButton(text="ℹ️ О сервисе", url="https://kyle-vpn-site.vercel.app/about.html"),
            InlineKeyboardButton(text="📄 Правила", url="https://kyle-vpn-site.vercel.app/terms.html")
        ],
        [InlineKeyboardButton(text="🔐 Конфиденциальность", url="https://kyle-vpn-site.vercel.app/privacy.html")]
    ])
    if isinstance(event, Message):
        await event.answer(text, reply_markup=keyboard, parse_mode="HTML")
    else:
        await event.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        await event.answer()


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
        f"\nСсылка для Happy:\n<code>{escape(vpn_link)}</code>"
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
            "Реальный VPN-доступ будет доступен после запуска сервера.",
            parse_mode="HTML"
        )
    except Exception:
        pass


@dp.message(Command("admin"))
async def admin_panel(message: Message):
    if not ADMIN_ID or str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return
    await message.answer(
        "🛠 <b>ПАНЕЛЬ АДМИНИСТРАТОРА</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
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
                f"  ID: <code>{user['tg_id']}</code> · {status}"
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
        return moment.strftime("%d.%m.%Y %H:%M UTC")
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
            SELECT tg_id, username, first_name, subscription_until
            FROM users
            ORDER BY created_at DESC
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
        rows.append({
            "tg_id": user["tg_id"],
            "name": user["first_name"] or "Пользователь",
            "username": user["username"],
            "email": email,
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

    await callback.answer("Получаю данные 3X-UI…")
    try:
        rows, total_up, total_down, online_error, last_error = await get_monitoring_snapshot()
    except Exception as exc:
        await callback.message.answer(
            "⚠️ <b>Не удалось получить мониторинг 3X-UI.</b>\n"
            f"<code>{escape(str(exc)[:300])}</code>",
            reply_markup=navigation_menu(
                back_callback="admin_home", back_text="⬅️ В админ-панель"
            ),
            parse_mode="HTML"
        )
        return

    online_count = sum(1 for item in rows if item["online"])
    lines = [
        "📡 <b>МОНИТОРИНГ KYLE VPN</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"👥 Пользователей: <b>{len(rows)}</b>",
        f"🟢 Сейчас онлайн: <b>{online_count}</b>",
        f"⬆️ Отправлено: <b>{format_traffic_bytes(total_up)}</b>",
        f"⬇️ Получено: <b>{format_traffic_bytes(total_down)}</b>",
        f"📊 Всего трафика: <b>{format_traffic_bytes(total_up + total_down)}</b>",
        "",
        "<b>Пользователи по трафику:</b>"
    ]

    if not rows:
        lines.append("Пользователей пока нет.")
    else:
        for item in rows[:15]:
            name = escape(str(item["name"]))
            username = f" (@{escape(item['username'])})" if item["username"] else ""
            status = "🟢 Онлайн" if item["online"] else "⚪ Не в сети"
            if item["online"]:
                last_text = "сейчас"
            else:
                last_text = format_last_online(item["last_online"])
            traffic = format_traffic_bytes(item["up"] + item["down"])
            lines.append(
                f"\n<b>{name}</b>{username}\n"
                f"ID: <code>{item['tg_id']}</code> · {status}\n"
                f"⬆️ {format_traffic_bytes(item['up'])}  "
                f"⬇️ {format_traffic_bytes(item['down'])}\n"
                f"Всего: <b>{traffic}</b> · Был: {last_text}"
            )
            if not item["has_stats"]:
                lines.append("⚠️ Счётчики трафика пока не найдены.")
        if len(rows) > 15:
            lines.append(f"\nПоказаны первые 15 из {len(rows)} пользователей.")

    if online_error:
        lines.append("\n⚠️ Онлайн-статус недоступен в API этой версии панели.")
    if last_error:
        lines.append("⚠️ Время последней активности недоступно в API этой версии панели.")

    await callback.message.answer(
        "\n".join(lines),
        reply_markup=navigation_menu(
            back_callback="admin_home", back_text="⬅️ В админ-панель",
            extra_rows=[[
                InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_monitor")
            ]]
        ),
        parse_mode="HTML"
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
    active = False
    if until:
        try:
            active = datetime.fromisoformat(until) > datetime.now(timezone.utc)
        except (ValueError, TypeError):
            pass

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

    username = f"@{escape(user['username'])}" if user["username"] else "не указан"
    first_name = escape(user["first_name"] or "Без имени")
    sub_status = "🟢 Активна" if active else "🔴 Не активна"
    access_status = (
        "🟢 Включён" if enabled is True else
        "🚫 Отключён" if enabled is False else "❔ Неизвестен"
    )
    body = (
        "👤 <b>КАРТОЧКА ПОЛЬЗОВАТЕЛЯ</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Имя: <b>{first_name}</b>\n"
        f"Username: {username}\n"
        f"Telegram ID: <code>{tg_id}</code>\n"
        f"ID клиента (UUID): <code>{escape(str(client_uuid)) if client_uuid else 'не найден'}</code>\n"
        f"Подписка: {sub_status}\n"
        f"Действует до: <b>{format_date(until) if until else 'Нет подписки'}</b>\n"
        f"Доступ в 3X-UI: {access_status}"
        f"{xui_note}\n\n"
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
        "━━━━━━━━━━━━━━━━━━",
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
        + (f"Ссылка для Happy:\n<code>{escape(link)}</code>" if link else f"⚠️ {escape(error or 'Не удалось обновить VPN') }"),
        reply_markup=navigation_menu(
            back_callback=f"admin_user_{tg_id}", back_text="⬅️ К карточке"
        ),
        parse_mode="HTML"
    )
    try:
        await bot.send_message(
            tg_id,
            f"🎉 Твоя подписка KYLE VPN продлена на 30 дней!\n"
            f"Действует до: <b>{format_date(end.isoformat())}</b>.",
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
        "━━━━━━━━━━━━━━━━━━\n"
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


async def main():
    if not TOKEN:
        raise RuntimeError("Не задана переменная BOT_TOKEN в Railway")

    await init_db()

    await bot.set_my_commands([
        BotCommand(command="start", description="Главное меню"),
        BotCommand(command="shop", description="Купить VPN"),
        BotCommand(command="profile", description="Личный кабинет"),
        BotCommand(command="referral", description="Пригласить друга и получить +1 день"),
        BotCommand(command="help", description="Поддержка"),
        BotCommand(command="admin", description="Админ-панель"),
        BotCommand(command="check", description="Администратор: проверить подписку"),
        BotCommand(command="grant", description="Администратор: выдать тестовую подписку"),
        BotCommand(command="stats", description="Администратор: статистика"),
        BotCommand(command="promo", description="Активировать промокод"),
        BotCommand(command="promos", description="Администратор: список промокодов"),
        BotCommand(command="promocreate", description="Администратор: создать промокод"),
        BotCommand(command="promorevoke", description="Администратор: отменить бонус промокода"),
        BotCommand(command="myid", description="Показать мой Telegram ID")
    ])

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


if __name__ == "__main__":
    asyncio.run(main())
