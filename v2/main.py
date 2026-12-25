import asyncio
import logging
from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, LabeledPrice, PreCheckoutQuery
from aiohttp import web

from config import Config
from db import init_db, upsert_user, get_subscription, create_payment, get_payment, claim_payment, subscription_purchase_blocked, calculate_expiry, finalize_payment_and_grant
from xui import XUIClient

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("kyle-vpn-v2")

PLANS = {
    "1m": {"title": "STANDARD · 1 месяц", "rub": 149, "stars": 59, "days": 30},
    "3m": {"title": "OPTIMUM · 3 месяца", "rub": 399, "stars": 179, "days": 90},
    "12m": {"title": "ULTRA · 12 месяцев", "rub": 1199, "stars": 539, "days": 365},
}

async def main():
    cfg = Config.load()
    await init_db(cfg.database_path)
    bot = Bot(cfg.bot_token)
    dp = Dispatcher()

    def menu():
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Тарифы", callback_data="plans"),
             InlineKeyboardButton(text="Профиль", callback_data="profile")],
            [InlineKeyboardButton(text="Подключение", callback_data="connect"),
             InlineKeyboardButton(text="Информация", callback_data="info")],
            [InlineKeyboardButton(text="Поддержка", url=f"https://t.me/{cfg.support_username.lstrip('@')}")],
        ])

    @dp.message(CommandStart())
    async def start(message: Message):
        await upsert_user(cfg.database_path, message.from_user)
        await message.answer(
            "<b>KYLE VPN</b>\nБыстрый и защищённый доступ к сети.",
            reply_markup=menu(), parse_mode="HTML"
        )

    @dp.callback_query(F.data == "plans")
    async def plans(call: CallbackQuery):
        rows = [[InlineKeyboardButton(
            text=f"{p['title']} · {p['rub']} ₽",
            callback_data=f"buy:{code}"
        )] for code, p in PLANS.items()]
        rows.append([InlineKeyboardButton(text="Назад", callback_data="home")])
        await call.message.edit_text("Выбери тариф:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        await call.answer()

    @dp.callback_query(F.data == "home")
    async def home(call: CallbackQuery):
        await call.message.edit_text("<b>KYLE VPN</b>", reply_markup=menu(), parse_mode="HTML")
        await call.answer()

    @dp.callback_query(F.data == "connect")
    async def connect(call: CallbackQuery):
        sub = await get_subscription(cfg.database_path, call.from_user.id)
        if not sub:
            await call.answer("Активная подписка не найдена", show_alert=True)
            return
        expiry = datetime.fromisoformat(sub["expires_at"])
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= datetime.now(timezone.utc):
            await call.answer("Срок подписки закончился", show_alert=True)
            return
        try:
            async with XUIClient(cfg) as xui:
                key = await xui.provision(call.from_user.id, expiry)
            await call.message.edit_text(
                "<b>ТВОЁ ПОДКЛЮЧЕНИЕ KYLE VPN</b>\n\n"
                "Скопируй ключ и добавь его в HAPP, INCY или HitWave.\n"
                "До 3 одновременных подключений.\n\n"
                f"<code>{key}</code>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="Назад", callback_data="home")]
                ])
            )
        except Exception:
            log.exception("Connection screen failed for tg_id=%s", call.from_user.id)
            await call.answer("Не удалось получить ключ. Напиши в поддержку.", show_alert=True)
            return
        await call.answer()

    @dp.callback_query(F.data == "info")
    async def info(call: CallbackQuery):
        await call.message.edit_text(
            "<b>KYLE VPN · ИНФОРМАЦИЯ</b>\n\n"
            "• До 3 одновременных подключений.\n"
            "• Поддерживаются HAPP, INCY и HitWave.\n"
            "• Если автоматический импорт не сработал, используй ручное копирование VLESS-ключа.\n"
            "• По вопросам оплаты и подключения: @"
            + cfg.support_username.lstrip("@"),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Назад", callback_data="home")]
            ])
        )
        await call.answer()

    @dp.callback_query(F.data == "profile")
    async def profile(call: CallbackQuery):
        sub = await get_subscription(cfg.database_path, call.from_user.id)
        if not sub:
            text = "Активной подписки пока нет."
        else:
            expiry = datetime.fromisoformat(sub["expires_at"])
            text = f"Подписка активна до: {expiry.astimezone(timezone.utc).strftime('%d.%m.%Y %H:%M UTC')}"
        await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="К тарифам", callback_data="plans")],
            [InlineKeyboardButton(text="Назад", callback_data="home")]
        ]))
        await call.answer()

    @dp.callback_query(F.data.startswith("buy:"))
    async def buy(call: CallbackQuery):
        code = call.data.split(":", 1)[1]
        plan = PLANS.get(code)
        if not plan:
            await call.answer("Тариф не найден", show_alert=True)
            return
        blocked = await subscription_purchase_blocked(cfg.database_path, call.from_user.id)
        if blocked:
            days = max(1, int(blocked.total_seconds() // 86400))
            await call.answer(f"Продление будет доступно за 3 дня до окончания. Осталось примерно {days} дн.", show_alert=True)
            return
        payment_id = await create_payment(cfg.database_path, call.from_user.id, code, plan["rub"], "RUB", "manual")
        await call.message.edit_text(
            f"<b>{plan['title']}</b>\nСтоимость: {plan['rub']} ₽\n\nДля оплаты переводом напиши в поддержку: @{cfg.support_username.lstrip('@')}\nНомер заявки: <code>#{payment_id}</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Оплатить Stars", callback_data=f"stars:{code}")],
                [InlineKeyboardButton(text="Назад", callback_data="plans")]
            ])
        )
        await call.answer()

    @dp.callback_query(F.data.startswith("stars:"))
    async def stars(call: CallbackQuery):
        code = call.data.split(":", 1)[1]
        plan = PLANS.get(code)
        if not plan:
            await call.answer("Тариф не найден", show_alert=True)
            return
        blocked = await subscription_purchase_blocked(cfg.database_path, call.from_user.id)
        if blocked:
            days = max(1, int(blocked.total_seconds() // 86400))
            await call.answer(f"Продление будет доступно за 3 дня до окончания. Осталось примерно {days} дн.", show_alert=True)
            return
        payment_id = await create_payment(cfg.database_path, call.from_user.id, code, plan["stars"], "XTR", "telegram_stars")
        await bot.send_invoice(
            chat_id=call.from_user.id, title=plan["title"], description=f"KYLE VPN — {plan['days']} дней",
            payload=f"kyle-v2:{payment_id}", currency="XTR",
            prices=[LabeledPrice(label=plan["title"], amount=plan["stars"])]
        )
        await call.answer()

    @dp.pre_checkout_query()
    async def pre_checkout(query: PreCheckoutQuery):
        try:
            payment_id = int(query.invoice_payload.split(":")[-1])
            payment = await get_payment(cfg.database_path, payment_id)
            valid = bool(
                payment
                and payment["status"] == "pending"
                and payment["provider"] == "telegram_stars"
                and payment["currency"] == "XTR"
                and payment["tg_id"] == query.from_user.id
            )
        except (ValueError, IndexError, TypeError):
            valid = False
        await query.answer(ok=valid, error_message=None if valid else "Счёт недействителен или уже обработан.")

    @dp.message(F.successful_payment)
    async def successful_payment(message: Message):
        sp = message.successful_payment
        try:
            payment_id = int(sp.invoice_payload.split(":")[-1])
            payment = await get_payment(cfg.database_path, payment_id)
            if not payment or payment["status"] != "pending" or payment["provider"] != "telegram_stars":
                raise RuntimeError("Unknown or already processed Stars payment")
            if payment["tg_id"] != message.from_user.id:
                raise RuntimeError("Stars payment user mismatch")
            if not await claim_payment(cfg.database_path, payment_id, "telegram_stars"):
                raise RuntimeError("Stars payment was already claimed")
            code = payment["plan_code"]
            tg_id = payment["tg_id"]
            plan = PLANS[code]
            if sp.currency != "XTR" or sp.total_amount != int(payment["amount"]):
                raise RuntimeError("Stars amount/currency mismatch")
            expiry = await calculate_expiry(cfg.database_path, tg_id, plan["days"])
            async with XUIClient(cfg) as xui:
                key = await xui.provision(tg_id, expiry)
            await finalize_payment_and_grant(
                cfg.database_path, payment_id, tg_id, code, plan["days"],
                key.split("@",1)[0].split("://",1)[-1], sp.telegram_payment_charge_id, expiry
            )
            await message.answer(f"Оплата прошла!\n\nТвой ключ:\n<code>{key}</code>", parse_mode="HTML")
        except Exception:
            log.exception("Stars fulfillment failed")
            await message.answer("Оплата получена, но выдача подключения требует проверки поддержки. Не оплачивай повторно.")

    @dp.message(Command("admin"))
    async def admin(message: Message):
        if message.from_user.id != cfg.admin_id:
            return
        await message.answer("Админ-панель KYLE VPN\nКоманда: /approve PAYMENT_ID")

    @dp.message(Command("approve"))
    async def approve(message: Message):
        if message.from_user.id != cfg.admin_id:
            return
        parts = (message.text or "").split()
        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer("Формат: /approve PAYMENT_ID")
            return
        payment_id = int(parts[1])
        payment = await get_payment(cfg.database_path, payment_id)
        if not payment or payment["status"] != "pending" or payment["provider"] != "manual":
            await message.answer("Заявка не найдена, уже обработана или не является переводом.")
            return
        if not await claim_payment(cfg.database_path, payment_id, "manual"):
            await message.answer("Заявка уже обрабатывается или была подтверждена.")
            return
        plan = PLANS.get(payment["plan_code"])
        if not plan:
            await message.answer("Тариф заявки больше не существует. Ничего не изменено.")
            return
        try:
            expiry = await calculate_expiry(cfg.database_path, payment["tg_id"], plan["days"])
            async with XUIClient(cfg) as xui:
                key = await xui.provision(payment["tg_id"], expiry)
            await finalize_payment_and_grant(
                cfg.database_path, payment_id, payment["tg_id"], payment["plan_code"],
                plan["days"], key.split("@", 1)[0].split("://", 1)[-1],
                f"manual-{payment_id}", expiry
            )
            await bot.send_message(
                payment["tg_id"],
                f"Оплата подтверждена!\n\nТвой ключ:\n<code>{key}</code>",
                parse_mode="HTML"
            )
            await message.answer(f"Заявка #{payment_id} подтверждена, ключ выдан.")
        except Exception:
            log.exception("Manual payment fulfillment failed: payment_id=%s", payment_id)
            await message.answer("Не удалось выдать ключ. Заявка осталась на проверке; повторно подтверждать не нужно.")

    health_app = web.Application()
    health_app.router.add_get("/health", lambda request: web.json_response({"status": "ok", "service": "kyle-vpn-v2"}))
    runner = web.AppRunner(health_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", cfg.port)
    await site.start()

    await bot.delete_webhook(drop_pending_updates=False)
    log.info("KYLE VPN v2 starting; database=%s; health_port=%s", cfg.database_path, cfg.port)
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())
