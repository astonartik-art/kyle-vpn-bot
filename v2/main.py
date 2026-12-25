import asyncio
import logging
import secrets
from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, LabeledPrice, PreCheckoutQuery
from aiohttp import web

from config import Config
from db import init_db, upsert_user, get_subscription, create_payment, get_payment, claim_payment, subscription_purchase_blocked, calculate_expiry, finalize_payment_and_grant, grant_subscription, attach_referral, get_profile_data, claim_daily_bonus, redeem_promo, create_gift, activate_gift, complete_gift, admin_add_balance, create_promo, release_payment_claim, set_payment_charge_id, create_balance_payment, refund_balance_payment, finalize_gift_and_grant, get_admin_stats, get_pending_manual_payments, spin_roulette, create_gift_from_balance, claim_trial, finalize_trial, release_trial_claim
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
            [InlineKeyboardButton(text="Подарки / Бонусы", callback_data="gifts")],
            [InlineKeyboardButton(text="Поддержка", url=f"https://t.me/{cfg.support_username.lstrip('@')}")],
        ])

    @dp.message(CommandStart())
    async def start(message: Message):
        await upsert_user(cfg.database_path, message.from_user)
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) == 2 and parts[1].startswith("ref_") and parts[1][4:].isdigit():
            await attach_referral(cfg.database_path, int(parts[1][4:]), message.from_user.id)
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

    @dp.callback_query(F.data == "roulette")
    async def roulette(call: CallbackQuery):
        prize = await spin_roulette(cfg.database_path, call.from_user.id)
        if prize is None:
            await call.answer("Рулетка уже использована сегодня.", show_alert=True)
        else:
            await call.answer(f"Тебе выпало: +{prize} ₽!", show_alert=True)

    @dp.callback_query(F.data == "daily")
    async def daily_bonus(call: CallbackQuery):
        ok = await claim_daily_bonus(cfg.database_path, call.from_user.id)
        await call.answer("Начислено +5 ₽!" if ok else "Сегодня бонус уже получен.", show_alert=True)

    @dp.message(Command("trial"))
    async def trial(message: Message):
        tg_id = message.from_user.id
        sub = await get_subscription(cfg.database_path, tg_id)
        if sub:
            expiry = datetime.fromisoformat(sub["expires_at"])
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry > datetime.now(timezone.utc):
                await message.answer("Сначала дождись окончания активной подписки.")
                return
        if not await claim_trial(cfg.database_path, tg_id):
            await message.answer("Пробный доступ уже использован.")
            return
        expiry = datetime.now(timezone.utc) + timedelta(hours=24)
        try:
            async with XUIClient(cfg) as xui:
                key = await xui.provision(tg_id, expiry)
            await finalize_trial(
                cfg.database_path, tg_id,
                key.split("@",1)[0].split("://",1)[-1], expiry
            )
            await message.answer(
                "Твой пробный доступ на 24 часа активирован!\n\n"
                f"<code>{key}</code>",
                parse_mode="HTML"
            )
        except Exception:
            await release_trial_claim(cfg.database_path, tg_id)
            log.exception("Trial activation failed for tg_id=%s", tg_id)
            await message.answer("Не удалось активировать пробный доступ. Попробуй позже или напиши в поддержку.")

    @dp.message(Command("promo"))
    async def promo(message: Message):
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) != 2:
            await message.answer("Использование: /promo КОД")
            return
        ok = await redeem_promo(cfg.database_path, message.from_user.id, parts[1].strip())
        await message.answer("Промокод активирован!" if ok else "Промокод недействителен или уже использован.")

    @dp.message(Command("gift"))
    async def gift_activate(message: Message):
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) != 2:
            await message.answer("Использование: /gift КОД")
            return
        gift_data = await activate_gift(cfg.database_path, parts[1].strip(), message.from_user.id)
        if not gift_data:
            await message.answer("Подарок не найден, уже активирован или принадлежит тебе.")
            return
        plan = PLANS.get(gift_data["plan_code"])
        if not plan:
            await complete_gift(cfg.database_path, parts[1].strip(), False)
            await message.answer("Тариф подарка больше недоступен. Напиши в поддержку.")
            return
        try:
            expiry = await calculate_expiry(cfg.database_path, message.from_user.id, plan["days"])
            async with XUIClient(cfg) as xui:
                key = await xui.provision(message.from_user.id, expiry)
            await finalize_gift_and_grant(
                cfg.database_path, parts[1].strip(), message.from_user.id,
                gift_data["plan_code"], plan["days"],
                key.split("@",1)[0].split("://",1)[-1], expiry
            )
            await message.answer("Вы успешно активировали подарок 🎁\n\n"
                                 f"<code>{key}</code>", parse_mode="HTML")
        except Exception:
            await complete_gift(cfg.database_path, parts[1].strip(), False)
            log.exception("Gift activation provisioning failed")
            await message.answer("Не удалось выдать подключение. Попробуй активировать код ещё раз или напиши в поддержку.")

    @dp.message(Command("bonus_give"))
    async def bonus_give(message: Message):
        if message.from_user.id != cfg.admin_id:
            return
        parts = (message.text or "").split()
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].lstrip("-").isdigit():
            await message.answer("Формат: /bonus_give TG_ID СУММА")
            return
        amount = int(parts[2])
        if amount == 0 or abs(amount) > 100000:
            await message.answer("Сумма должна быть от -100000 до 100000, кроме нуля.")
            return
        ok = await admin_add_balance(cfg.database_path, int(parts[1]), amount)
        await message.answer("Баланс обновлён." if ok else "Пользователь не найден.")

    @dp.message(Command("promo_create"))
    async def promo_create_admin(message: Message):
        if message.from_user.id != cfg.admin_id:
            return
        parts = (message.text or "").split()
        if len(parts) != 4 or not parts[2].isdigit() or not parts[3].isdigit():
            await message.answer("Формат: /promo_create КОД БОНУС_₽ ЛИМИТ")
            return
        code, amount, limit = parts[1].upper(), int(parts[2]), int(parts[3])
        if not code.isalnum() or not 1 <= amount <= 100000 or not 1 <= limit <= 100000:
            await message.answer("Код — буквы/цифры; бонус и лимит должны быть положительными.")
            return
        try:
            await create_promo(cfg.database_path, code, amount, limit)
            await message.answer(f"Промокод {code} создан: +{amount} ₽, активаций: {limit}.")
        except Exception:
            await message.answer("Не удалось создать промокод: возможно, такой код уже существует.")

    @dp.message(Command("gift_create"))
    async def gift_create_admin(message: Message):
        if message.from_user.id != cfg.admin_id:
            return
        parts = (message.text or "").split()
        if len(parts) != 2 or parts[1] not in PLANS:
            await message.answer("Формат: /gift_create 1m|3m|12m")
            return
        code = secrets.token_urlsafe(8).replace("-", "").replace("_", "")[:10].upper()
        await create_gift(cfg.database_path, code, message.from_user.id, parts[1])
        await message.answer(f"Подарочный код: <code>{code}</code>", parse_mode="HTML")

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

    @dp.callback_query(F.data == "gifts")
    async def gifts_info(call: CallbackQuery):
        await call.message.edit_text(
            "<b>ПОДАРКИ И БОНУСЫ</b>\n\n"
            "🎁 Активировать подарок: отправь команду /gift КОД\n"
            "🎟 Промокод: /promo КОД\n"
            "💰 Ежедневный бонус: +5 ₽ в профиле\n"
            "🎰 Рулетка: один раз в день в профиле\n"
            "👥 Приглашай друзей — получай 10 ₽ за регистрацию и 20 ₽ после их первой покупки.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Купить подарок с баланса", callback_data="giftplans")],
                [InlineKeyboardButton(text="Открыть профиль", callback_data="profile")],
                [InlineKeyboardButton(text="Назад", callback_data="home")]
            ])
        )
        await call.answer()

    @dp.callback_query(F.data == "giftplans")
    async def gift_plans(call: CallbackQuery):
        rows = [
            [InlineKeyboardButton(
                text=f"Подарок · {plan['title']} · {plan['rub']} ₽",
                callback_data=f"giftbuy:{code}"
            )]
            for code, plan in PLANS.items()
        ]
        rows.append([InlineKeyboardButton(text="Назад", callback_data="gifts")])
        await call.message.edit_text(
            "Выбери срок подарочной подписки. Оплата списывается с внутреннего баланса.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
        )
        await call.answer()

    @dp.callback_query(F.data.startswith("giftbuy:"))
    async def gift_buy(call: CallbackQuery):
        code = call.data.split(":",1)[1]
        plan = PLANS.get(code)
        if not plan:
            await call.answer("Тариф подарка не найден", show_alert=True)
            return
        blocked = await subscription_purchase_blocked(cfg.database_path, call.from_user.id)
        if blocked:
            days = max(1, int(blocked.total_seconds() // 86400))
            await call.answer(f"Покупка подарка будет доступна за 3 дня до окончания подписки. Осталось примерно {days} дн.", show_alert=True)
            return
        gift_code = secrets.token_urlsafe(8).replace("-", "").replace("_", "")[:10].upper()
        created = await create_gift_from_balance(
            cfg.database_path, call.from_user.id, code, plan["rub"], gift_code
        )
        if not created:
            await call.answer("Недостаточно средств на балансе.", show_alert=True)
            return
                await call.message.edit_text(
            f"<b>Подарок куплен 🎁</b>\nТариф: {plan['title']}\nКод: <code>{created}</code>\n\n"
            "Отправь этот код другу. Он активирует его командой /gift КОД.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Подарки / Бонусы", callback_data="gifts")],
                [InlineKeyboardButton(text="Главное меню", callback_data="home")]
            ])
        )
        await call.answer("Подарок создан!")

    @dp.callback_query(F.data == "info")
    async def info(call: CallbackQuery):
        await call.message.edit_text(
            "<b>KYLE VPN · ИНФОРМАЦИЯ</b>\n\n"
            "• Пробный доступ на 24 часа: команда /trial (один раз).\n"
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
        data = await get_profile_data(cfg.database_path, call.from_user.id)
        if not sub:
            status = "Активной подписки пока нет."
        else:
            expiry = datetime.fromisoformat(sub["expires_at"])
            status = f"Подписка активна до: {expiry.astimezone(timezone.utc).strftime('%d.%m.%Y %H:%M UTC')}"
        text = (f"{status}\nБаланс: {data['balance_rub']} ₽\n"
                f"Уровень: {data['tier']} · покупок: {data['paid_purchases']}\n"
                f"Приглашено друзей: {data['referrals']}\n"
                f"Твоя ссылка: https://t.me/{(await bot.get_me()).username}?start=ref_{call.from_user.id}")
        await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="К тарифам", callback_data="plans")],
            [InlineKeyboardButton(text="Ежедневный бонус +5 ₽", callback_data="daily"),
             InlineKeyboardButton(text="Рулетка", callback_data="roulette")],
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
        await call.message.edit_text(
            f"<b>{plan['title']}</b>\nСтоимость: {plan['rub']} ₽\n\nВыбери способ оплаты:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Оплатить переводом", callback_data=f"manual:{code}")],
                [InlineKeyboardButton(text="Оплатить с баланса", callback_data=f"balance:{code}")],
                [InlineKeyboardButton(text="Оплатить Stars", callback_data=f"stars:{code}")],
                [InlineKeyboardButton(text="Назад", callback_data="plans")]
            ])
        )
        await call.answer()

    @dp.callback_query(F.data.startswith("balance:"))
    async def balance_payment(call: CallbackQuery):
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
        payment_id = await create_balance_payment(
            cfg.database_path, call.from_user.id, code, plan["rub"]
        )
        if not payment_id:
            await call.answer("Недостаточно средств на балансе.", show_alert=True)
            return
        provisioned = False
        try:
            expiry = await calculate_expiry(cfg.database_path, call.from_user.id, plan["days"])
            async with XUIClient(cfg) as xui:
                key = await xui.provision(call.from_user.id, expiry)
            provisioned = True
            await finalize_payment_and_grant(
                cfg.database_path, payment_id, call.from_user.id, code, plan["days"],
                key.split("@",1)[0].split("://",1)[-1], f"balance-{payment_id}", expiry
            )
            await reward_referrer_purchase(cfg.database_path, call.from_user.id)
            await call.message.answer(f"Оплата с баланса прошла!\n\nТвой ключ:\n<code>{key}</code>", parse_mode="HTML")
        except Exception:
            if not provisioned:
                await refund_balance_payment(cfg.database_path, payment_id)
            log.exception("Balance payment fulfillment failed: payment_id=%s", payment_id)
            await call.message.answer(
                "Не удалось завершить выдачу. "
                + ("Средства возвращены на баланс." if not provisioned else "Платёж оставлен на проверку поддержки; не оплачивай повторно.")
            )
        await call.answer()

    @dp.callback_query(F.data.startswith("manual:"))
    async def manual_payment(call: CallbackQuery):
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
            f"<b>{plan['title']}</b>\nПеревод: {plan['rub']} ₽\nНомер заявки: <code>#{payment_id}</code>\n\n"
            f"Для подтверждения оплаты напиши в поддержку: @{cfg.support_username.lstrip('@')}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Назад", callback_data=f"buy:{code}")]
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
            if not query.invoice_payload.startswith("kyle-v2:"):
                raise ValueError("Invalid invoice payload")
            payment_id = int(query.invoice_payload.split(":")[-1])
            payment = await get_payment(cfg.database_path, payment_id)
            valid = bool(
                payment
                and payment["status"] == "pending"
                and payment["provider"] == "telegram_stars"
                and payment["currency"] == "XTR"
                and query.currency == "XTR"
                and int(payment["amount"]) == query.total_amount
                and payment["tg_id"] == query.from_user.id
            )
        except (ValueError, IndexError, TypeError):
            valid = False
        await query.answer(ok=valid, error_message=None if valid else "Счёт недействителен или уже обработан.")

    @dp.message(F.successful_payment)
    async def successful_payment(message: Message):
        sp = message.successful_payment
        payment_id = None
        claimed = False
        try:
            if not sp.invoice_payload.startswith("kyle-v2:"):
                raise ValueError("Invalid invoice payload")
            payment_id = int(sp.invoice_payload.split(":")[-1])
            payment = await get_payment(cfg.database_path, payment_id)
            if not payment or payment["status"] != "pending" or payment["provider"] != "telegram_stars":
                raise RuntimeError("Unknown or already processed Stars payment")
            if payment["tg_id"] != message.from_user.id:
                raise RuntimeError("Stars payment user mismatch")
            if not await claim_payment(cfg.database_path, payment_id, "telegram_stars"):
                raise RuntimeError("Stars payment was already claimed")
            claimed = True
            await set_payment_charge_id(cfg.database_path, payment_id, sp.telegram_payment_charge_id)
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
            log.exception("Stars fulfillment failed; payment_id=%s claimed=%s", payment_id, claimed)
            await message.answer("Оплата получена, но выдача подключения требует проверки. Платёж сохранён для восстановления; не оплачивай повторно.")

    @dp.message(Command("admin"))
    async def admin(message: Message):
        if message.from_user.id != cfg.admin_id:
            return
        await message.answer(
            "<b>АДМИН-ПАНЕЛЬ KYLE VPN</b>\n\n"
            "Команды:\n"
            "/approve ID — подтвердить перевод\n/payment_recover ID — восстановить выданный, но не завершённый платёж\n"
            "/bonus_give TG_ID СУММА — изменить баланс\n"
            "/gift_create 1m|3m|12m — создать подарок\n"
            "/promo_create КОД БОНУС ЛИМИТ — создать промокод",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Статистика", callback_data="admin:stats"),
                 InlineKeyboardButton(text="Заявки", callback_data="admin:pending")]
            ])
        )

    @dp.callback_query(F.data.startswith("admin:"))
    async def admin_actions(call: CallbackQuery):
        if call.from_user.id != cfg.admin_id:
            await call.answer("Нет доступа", show_alert=True)
            return
        action = call.data.split(":",1)[1]
        if action == "stats":
            stats = await get_admin_stats(cfg.database_path)
            text = (
                "<b>СТАТИСТИКА KYLE VPN</b>\n"
                f"Пользователей: {stats['users']}\n"
                f"Активных подписок: {stats['active_subscriptions']}\n"
                f"Ожидают оплаты: {stats['pending_payments']}\n"
                f"Оборот RUB: {stats['rub_turnover']} ₽"
            )
        elif action == "pending":
            rows = await get_pending_manual_payments(cfg.database_path)
            text = "<b>ОЖИДАЮЩИЕ ПЕРЕВОДЫ</b>\n"
            if rows:
                text += "\n".join(
                    f"#{row['id']} · TG {row['tg_id']} · {row['plan_code']} · {row['amount']} ₽"
                    for row in rows
                )
                text += "\n\nПодтверждение: /approve ID"
            else:
                text += "\nНет ожидающих заявок."
        else:
            await call.answer("Раздел не найден", show_alert=True)
            return
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Статистика", callback_data="admin:stats"),
             InlineKeyboardButton(text="Заявки", callback_data="admin:pending")]
        ]))
        await call.answer()

    @dp.message(Command("payment_recover"))
    async def payment_recover(message: Message):
        if message.from_user.id != cfg.admin_id:
            return
        parts = (message.text or "").split()
        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer("Формат: /payment_recover PAYMENT_ID")
            return
        payment_id = int(parts[1])
        payment = await get_payment(cfg.database_path, payment_id)
        if not payment or payment["status"] != "processing":
            await message.answer("Платёж не найден или не требует восстановления.")
            return
        plan = PLANS.get(payment["plan_code"])
        if not plan:
            await message.answer("Тариф платежа не найден. Нужна ручная проверка.")
            return
        try:
            expiry = await calculate_expiry(cfg.database_path, payment["tg_id"], plan["days"])
            async with XUIClient(cfg) as xui:
                key = await xui.provision(payment["tg_id"], expiry)
            charge_id = payment["provider_charge_id"] or f"recovered-{payment_id}"
            await finalize_payment_and_grant(
                cfg.database_path, payment_id, payment["tg_id"], payment["plan_code"],
                plan["days"], key.split("@",1)[0].split("://",1)[-1], charge_id, expiry
            )
            await bot.send_message(
                payment["tg_id"], f"Подключение восстановлено!\n\n<code>{key}</code>", parse_mode="HTML"
            )
            await message.answer(f"Платёж #{payment_id} восстановлен.")
        except Exception:
            log.exception("Payment recovery failed: payment_id=%s", payment_id)
            await message.answer("Восстановление не удалось. Платёж оставлен в обработке; повтори позже.")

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
            await release_payment_claim(cfg.database_path, payment_id)
            log.exception("Manual payment fulfillment failed: payment_id=%s", payment_id)
            await message.answer("Не удалось выдать ключ. Заявка возвращена в ожидание; после устранения ошибки её можно подтвердить повторно.")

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
