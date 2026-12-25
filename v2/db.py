import aiosqlite
import os
import secrets
from datetime import datetime, timezone, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    tg_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    created_at TEXT NOT NULL,
    referral_by INTEGER,
    balance_rub INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id INTEGER NOT NULL,
    plan_code TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    vless_uuid TEXT,
    FOREIGN KEY(tg_id) REFERENCES users(tg_id)
);
CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(tg_id, status);
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id INTEGER NOT NULL,
    plan_code TEXT NOT NULL,
    amount INTEGER NOT NULL,
    currency TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_charge_id TEXT UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    paid_at TEXT
);
CREATE TABLE IF NOT EXISTS gifts (
    code TEXT PRIMARY KEY,
    owner_tg_id INTEGER NOT NULL,
    plan_code TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    recipient_tg_id INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS referrals (
    referred_tg_id INTEGER PRIMARY KEY,
    inviter_tg_id INTEGER NOT NULL,
    signup_reward_paid INTEGER NOT NULL DEFAULT 0,
    purchase_reward_paid INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_claims (
    tg_id INTEGER PRIMARY KEY,
    claimed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS promo_codes (
    code TEXT PRIMARY KEY,
    bonus_rub INTEGER NOT NULL,
    max_uses INTEGER NOT NULL,
    uses INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT
);
CREATE TABLE IF NOT EXISTS promo_redemptions (
    code TEXT NOT NULL,
    tg_id INTEGER NOT NULL,
    redeemed_at TEXT NOT NULL,
    PRIMARY KEY(code,tg_id)
);
CREATE TABLE IF NOT EXISTS roulette_claims (
    tg_id INTEGER PRIMARY KEY,
    claimed_at TEXT NOT NULL,
    prize_rub INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS trial_claims (
    tg_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'processing',
    claimed_at TEXT NOT NULL
);
"""

def now_iso():
    return datetime.now(timezone.utc).isoformat()

async def init_db(path: str):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    async with aiosqlite.connect(path) as db:
        await db.executescript(SCHEMA)
        await db.commit()

async def upsert_user(path: str, user, referral_by=None):
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """INSERT INTO users(tg_id, username, first_name, created_at, referral_by)
               VALUES(?,?,?,?,?)
               ON CONFLICT(tg_id) DO UPDATE SET username=excluded.username,
               first_name=excluded.first_name""",
            (user.id, user.username or "", user.first_name or "", now_iso(), referral_by)
        )
        await db.commit()

async def get_subscription(path: str, tg_id: int):
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT * FROM subscriptions WHERE tg_id=? AND status='active'
               ORDER BY expires_at DESC LIMIT 1""", (tg_id,)
        )
        row = await cur.fetchone()
        return dict(row) if row else None

async def create_payment(path: str, tg_id: int, plan_code: str, amount: int, currency: str, provider: str):
    async with aiosqlite.connect(path) as db:
        cur = await db.execute(
            """INSERT INTO payments(tg_id,plan_code,amount,currency,provider,created_at)
               VALUES(?,?,?,?,?,?)""",
            (tg_id, plan_code, amount, currency, provider, now_iso())
        )
        await db.commit()
        return cur.lastrowid

async def record_paid_payment(path: str, payment_id: int, charge_id: str = ""):
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """UPDATE payments SET status='paid', provider_charge_id=?, paid_at=?
               WHERE id=? AND status IN ('pending','processing')""",
            (charge_id or None, now_iso(), payment_id)
        )
        await db.commit()

async def grant_subscription(path: str, tg_id: int, plan_code: str, days: int, vless_uuid: str):
    from datetime import timedelta
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT expires_at FROM subscriptions
               WHERE tg_id=? AND status='active' ORDER BY expires_at DESC LIMIT 1""",
            (tg_id,)
        )
        row = await cur.fetchone()
        now = datetime.now(timezone.utc)
        start = now
        if row:
            try:
                previous = datetime.fromisoformat(row["expires_at"])
                if previous.tzinfo is None:
                    previous = previous.replace(tzinfo=timezone.utc)
                if previous > now:
                    start = previous
            except (TypeError, ValueError):
                pass
        expires = start + timedelta(days=days)
        await db.execute(
            "UPDATE subscriptions SET status='expired' WHERE tg_id=? AND status='active'",
            (tg_id,)
        )
        await db.execute(
            """INSERT INTO subscriptions(tg_id,plan_code,starts_at,expires_at,status,vless_uuid)
               VALUES(?,?,?,?, 'active', ?)""",
            (tg_id, plan_code, now.isoformat(), expires.isoformat(), vless_uuid)
        )
        await db.commit()
        return expires

async def get_payment(path: str, payment_id: int):
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM payments WHERE id=?", (payment_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def subscription_purchase_blocked(path: str, tg_id: int, lock_days: int = 3):
    """Return remaining subscription time when renewal is still locked."""
    sub = await get_subscription(path, tg_id)
    if not sub:
        return None
    expiry = datetime.fromisoformat(sub["expires_at"])
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    remaining = expiry - datetime.now(timezone.utc)
    if remaining > __import__("datetime").timedelta(days=lock_days):
        return remaining
    return None


async def claim_payment(path: str, payment_id: int, expected_provider: str):
    """Atomically claim a pending payment so duplicate callbacks cannot provision twice."""
    async with aiosqlite.connect(path) as db:
        cur = await db.execute(
            """UPDATE payments SET status='processing'
               WHERE id=? AND status='pending' AND provider=?""",
            (payment_id, expected_provider)
        )
        await db.commit()
        return cur.rowcount == 1


async def calculate_expiry(path: str, tg_id: int, days: int):
    sub = await get_subscription(path, tg_id)
    now = datetime.now(timezone.utc)
    start = now
    if sub:
        previous = datetime.fromisoformat(sub["expires_at"])
        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=timezone.utc)
        if previous > now:
            start = previous
    return start + timedelta(days=days)


async def finalize_payment_and_grant(path: str, payment_id: int, tg_id: int, plan_code: str,
                                     days: int, vless_uuid: str, charge_id: str = "", expires_at=None):
    """Atomically mark a claimed payment paid and create its subscription."""
    expires = expires_at or await calculate_expiry(path, tg_id, days)
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute("SELECT status,tg_id,amount,currency FROM payments WHERE id=?", (payment_id,))
        payment = await cur.fetchone()
        if not payment or payment["status"] != "processing" or payment["tg_id"] != tg_id:
            raise RuntimeError("Payment is not processing or owner mismatch")
        now = datetime.now(timezone.utc)
        await db.execute("UPDATE subscriptions SET status='expired' WHERE tg_id=? AND status='active'", (tg_id,))
        await db.execute(
            """INSERT INTO subscriptions(tg_id,plan_code,starts_at,expires_at,status,vless_uuid)
               VALUES(?,?,?,?, 'active', ?)""",
            (tg_id, plan_code, now.isoformat(), expires.isoformat(), vless_uuid)
        )
        cur = await db.execute(
            """UPDATE payments SET status='paid',provider_charge_id=?,paid_at=?
               WHERE id=? AND status='processing'""",
            (charge_id or None, now.isoformat(), payment_id)
        )
        if cur.rowcount != 1:
            raise RuntimeError("Payment finalization race")
        if payment["currency"] == "RUB":
            cashback = int(payment["amount"] * 0.05)
            if cashback:
                await db.execute("UPDATE users SET balance_rub=balance_rub+? WHERE tg_id=?", (cashback,tg_id))
        cur = await db.execute(
            "UPDATE referrals SET purchase_reward_paid=1 WHERE referred_tg_id=? AND purchase_reward_paid=0",
            (tg_id,)
        )
        if cur.rowcount == 1:
            cur = await db.execute("SELECT inviter_tg_id FROM referrals WHERE referred_tg_id=?", (tg_id,))
            inviter = await cur.fetchone()
            if inviter:
                await db.execute("UPDATE users SET balance_rub=balance_rub+20 WHERE tg_id=?", (inviter[0],))
        await db.commit()
    return expires


async def attach_referral(path: str, inviter_tg_id: int, referred_tg_id: int):
    if inviter_tg_id == referred_tg_id:
        return False
    async with aiosqlite.connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute("SELECT tg_id FROM users WHERE tg_id=?", (inviter_tg_id,))
        if not await cur.fetchone():
            await db.rollback()
            return False
        try:
            await db.execute("INSERT INTO referrals(referred_tg_id,inviter_tg_id,created_at) VALUES(?,?,?)",
                             (referred_tg_id,inviter_tg_id,now_iso()))
        except aiosqlite.IntegrityError:
            await db.rollback()
            return False
        await db.execute("UPDATE users SET balance_rub=balance_rub+10 WHERE tg_id=?", (inviter_tg_id,))
        await db.execute("UPDATE referrals SET signup_reward_paid=1 WHERE referred_tg_id=?", (referred_tg_id,))
        await db.commit()
        return True

async def reward_referrer_purchase(path: str, referred_tg_id: int):
    async with aiosqlite.connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            "UPDATE referrals SET purchase_reward_paid=1 WHERE referred_tg_id=? AND purchase_reward_paid=0",
            (referred_tg_id,)
        )
        if cur.rowcount != 1:
            await db.rollback()
            return False
        cur = await db.execute("SELECT inviter_tg_id FROM referrals WHERE referred_tg_id=?", (referred_tg_id,))
        row = await cur.fetchone()
        if not row:
            await db.rollback()
            return False
        await db.execute("UPDATE users SET balance_rub=balance_rub+20 WHERE tg_id=?", (row[0],))
        await db.commit()
        return True

async def get_profile_data(path: str, tg_id: int):
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT balance_rub FROM users WHERE tg_id=?", (tg_id,))
        user = await cur.fetchone()
        cur = await db.execute("SELECT COUNT(*) AS n FROM referrals WHERE inviter_tg_id=?", (tg_id,))
        refs = await cur.fetchone()
        cur = await db.execute("SELECT COUNT(*) AS n FROM payments WHERE tg_id=? AND status='paid'", (tg_id,))
        purchases = await cur.fetchone()
        count = purchases["n"] if purchases else 0
        tier = "Legend" if count >= 10 else ("Silver" if count >= 3 else "Bronze")
        return {"balance_rub": user["balance_rub"] if user else 0,
                "referrals": refs["n"] if refs else 0, "paid_purchases": count, "tier": tier}


async def claim_daily_bonus(path: str, tg_id: int):
    async with aiosqlite.connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        now = datetime.now(timezone.utc)
        cur = await db.execute("SELECT claimed_at FROM daily_claims WHERE tg_id=?", (tg_id,))
        row = await cur.fetchone()
        if row and datetime.fromisoformat(row[0]).date() == now.date():
            await db.rollback()
            return False
        await db.execute(
            """INSERT INTO daily_claims(tg_id,claimed_at) VALUES(?,?)
               ON CONFLICT(tg_id) DO UPDATE SET claimed_at=excluded.claimed_at""",
            (tg_id,now.isoformat())
        )
        cur = await db.execute("UPDATE users SET balance_rub=balance_rub+5 WHERE tg_id=?", (tg_id,))
        if cur.rowcount != 1:
            await db.rollback()
            return False
        await db.commit()
        return True

async def redeem_promo(path: str, tg_id: int, code: str):
    code = code.upper()
    async with aiosqlite.connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM promo_codes WHERE code=?", (code,))
        promo = await cur.fetchone()
        if not promo or promo["uses"] >= promo["max_uses"]:
            await db.rollback()
            return False
        if promo["expires_at"] and datetime.fromisoformat(promo["expires_at"]) <= datetime.now(timezone.utc):
            await db.rollback()
            return False
        try:
            await db.execute("INSERT INTO promo_redemptions(code,tg_id,redeemed_at) VALUES(?,?,?)",
                             (code,tg_id,now_iso()))
        except aiosqlite.IntegrityError:
            await db.rollback()
            return False
        cur = await db.execute(
            "UPDATE promo_codes SET uses=uses+1 WHERE code=? AND uses<max_uses",
            (code,)
        )
        if cur.rowcount != 1:
            await db.rollback()
            return False
        await db.execute("UPDATE users SET balance_rub=balance_rub+? WHERE tg_id=?", (promo["bonus_rub"],tg_id))
        await db.commit()
        return True

async def create_gift(path: str, code: str, owner_tg_id: int, plan_code: str):
    async with aiosqlite.connect(path) as db:
        await db.execute("INSERT INTO gifts(code,owner_tg_id,plan_code,created_at) VALUES(?,?,?,?)",
                         (code,owner_tg_id,plan_code,now_iso()))
        await db.commit()


async def activate_gift(path: str, code: str, recipient_tg_id: int):
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM gifts WHERE code=? AND status='pending'", (code,))
        gift = await cur.fetchone()
        if not gift or gift["owner_tg_id"] == recipient_tg_id:
            return None
        cur = await db.execute("UPDATE gifts SET status='processing',recipient_tg_id=? WHERE code=? AND status='pending'",
                               (recipient_tg_id,code))
        if cur.rowcount != 1:
            return None
        await db.commit()
        return dict(gift)


async def complete_gift(path: str, code: str, success: bool):
    async with aiosqlite.connect(path) as db:
        await db.execute("UPDATE gifts SET status=? WHERE code=? AND status='processing'",
                         ("activated" if success else "pending", code))
        await db.commit()


async def admin_add_balance(path: str, tg_id: int, amount: int):
    async with aiosqlite.connect(path) as db:
        cur = await db.execute("UPDATE users SET balance_rub=balance_rub+? WHERE tg_id=?", (amount,tg_id))
        await db.commit()
        return cur.rowcount == 1


async def create_promo(path: str, code: str, bonus_rub: int, max_uses: int):
    async with aiosqlite.connect(path) as db:
        await db.execute("INSERT INTO promo_codes(code,bonus_rub,max_uses) VALUES(?,?,?)",
                         (code.upper(),bonus_rub,max_uses))
        await db.commit()


async def release_payment_claim(path: str, payment_id: int):
    async with aiosqlite.connect(path) as db:
        await db.execute("UPDATE payments SET status='pending' WHERE id=? AND status='processing'", (payment_id,))
        await db.commit()


async def create_balance_payment(path: str, tg_id: int, plan_code: str, amount: int):
    async with aiosqlite.connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute("UPDATE users SET balance_rub=balance_rub-? WHERE tg_id=? AND balance_rub>=?",
                               (amount,tg_id,amount))
        if cur.rowcount != 1:
            await db.rollback()
            return None
        cur = await db.execute(
            """INSERT INTO payments(tg_id,plan_code,amount,currency,provider,status,created_at)
               VALUES(?,?,?,'BAL','balance','processing',?)""",
            (tg_id,plan_code,amount,now_iso())
        )
        await db.commit()
        return cur.lastrowid


async def refund_balance_payment(path: str, payment_id: int):
    async with aiosqlite.connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute("SELECT tg_id,amount,status,provider FROM payments WHERE id=?", (payment_id,))
        row = await cur.fetchone()
        if not row or row[2] != "processing" or row[3] != "balance":
            await db.rollback()
            return False
        await db.execute("UPDATE users SET balance_rub=balance_rub+? WHERE tg_id=?", (row[1],row[0]))
        await db.execute("UPDATE payments SET status='failed' WHERE id=? AND status='processing'", (payment_id,))
        await db.commit()
        return True


async def finalize_gift_and_grant(path: str, code: str, recipient_tg_id: int,
                                  plan_code: str, days: int, vless_uuid: str, expires_at):
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            "SELECT status,recipient_tg_id FROM gifts WHERE code=?",
            (code,)
        )
        gift = await cur.fetchone()
        if not gift or gift["status"] != "processing" or gift["recipient_tg_id"] != recipient_tg_id:
            await db.rollback()
            raise RuntimeError("Gift is not reserved for this recipient")
        now = datetime.now(timezone.utc)
        await db.execute(
            "UPDATE subscriptions SET status='expired' WHERE tg_id=? AND status='active'",
            (recipient_tg_id,)
        )
        await db.execute(
            """INSERT INTO subscriptions(tg_id,plan_code,starts_at,expires_at,status,vless_uuid)
               VALUES(?,?,?,?, 'active', ?)""",
            (recipient_tg_id,plan_code,now.isoformat(),expires_at.isoformat(),vless_uuid)
        )
        await db.execute(
            "UPDATE gifts SET status='activated' WHERE code=? AND status='processing'",
            (code,)
        )
        await db.commit()


async def get_admin_stats(path: str):
    async with aiosqlite.connect(path) as db:
        cur = await db.execute("SELECT COUNT(*) FROM users")
        users = (await cur.fetchone())[0]
        cur = await db.execute("SELECT COUNT(*) FROM subscriptions WHERE status='active' AND expires_at>?",
                               (now_iso(),))
        active = (await cur.fetchone())[0]
        cur = await db.execute("SELECT COUNT(*) FROM payments WHERE status='pending'")
        pending = (await cur.fetchone())[0]
        cur = await db.execute("SELECT COALESCE(SUM(amount),0) FROM payments WHERE status='paid' AND currency='RUB'")
        turnover = (await cur.fetchone())[0]
        return {"users": users, "active_subscriptions": active, "pending_payments": pending, "rub_turnover": turnover}


async def get_pending_manual_payments(path: str, limit: int = 20):
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT id,tg_id,plan_code,amount,created_at FROM payments
               WHERE status='pending' AND provider='manual' ORDER BY id ASC LIMIT ?""",
            (limit,)
        )
        return [dict(row) for row in await cur.fetchall()]


async def spin_roulette(path: str, tg_id: int):
    prizes = (0, 5, 10, 20, 50)
    prize = secrets.choice(prizes)
    async with aiosqlite.connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        now = datetime.now(timezone.utc)
        cur = await db.execute("SELECT claimed_at FROM roulette_claims WHERE tg_id=?", (tg_id,))
        row = await cur.fetchone()
        if row and datetime.fromisoformat(row[0]).date() == now.date():
            await db.rollback()
            return None
        await db.execute(
            """INSERT INTO roulette_claims(tg_id,claimed_at,prize_rub) VALUES(?,?,?)
               ON CONFLICT(tg_id) DO UPDATE SET claimed_at=excluded.claimed_at,prize_rub=excluded.prize_rub""",
            (tg_id,now.isoformat(),prize)
        )
        cur = await db.execute("UPDATE users SET balance_rub=balance_rub+? WHERE tg_id=?", (prize,tg_id))
        if cur.rowcount != 1:
            await db.rollback()
            return None
        await db.commit()
        return prize


async def create_gift_from_balance(path: str, owner_tg_id: int, plan_code: str,
                                   amount: int, gift_code: str):
    async with aiosqlite.connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            "UPDATE users SET balance_rub=balance_rub-? WHERE tg_id=? AND balance_rub>=?",
            (amount,owner_tg_id,amount)
        )
        if cur.rowcount != 1:
            await db.rollback()
            return None
        now = now_iso()
        await db.execute(
            "INSERT INTO gifts(code,owner_tg_id,plan_code,created_at) VALUES(?,?,?,?)",
            (gift_code,owner_tg_id,plan_code,now)
        )
        await db.execute(
            """INSERT INTO payments(tg_id,plan_code,amount,currency,provider,provider_charge_id,status,created_at,paid_at)
               VALUES(?,?,?,'BAL','balance_gift',?,'paid',?,?)""",
            (owner_tg_id,plan_code,amount,gift_code,now,now)
        )
        cur = await db.execute(
            "UPDATE referrals SET purchase_reward_paid=1 WHERE referred_tg_id=? AND purchase_reward_paid=0",
            (owner_tg_id,)
        )
        if cur.rowcount == 1:
            cur = await db.execute("SELECT inviter_tg_id FROM referrals WHERE referred_tg_id=?", (owner_tg_id,))
            inviter = await cur.fetchone()
            if inviter:
                await db.execute("UPDATE users SET balance_rub=balance_rub+20 WHERE tg_id=?", (inviter[0],))
        await db.commit()
        return gift_code


async def claim_trial(path: str, tg_id: int):
    async with aiosqlite.connect(path) as db:
        try:
            await db.execute("INSERT INTO trial_claims(tg_id,status,claimed_at) VALUES(?,'processing',?)",
                             (tg_id,now_iso()))
            await db.commit()
            return True
        except aiosqlite.IntegrityError:
            return False


async def finalize_trial(path: str, tg_id: int, vless_uuid: str, expires_at):
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute("SELECT status FROM trial_claims WHERE tg_id=?", (tg_id,))
        row = await cur.fetchone()
        if not row or row["status"] != "processing":
            await db.rollback()
            raise RuntimeError("Trial claim is not pending")
        now = datetime.now(timezone.utc)
        await db.execute("UPDATE subscriptions SET status='expired' WHERE tg_id=? AND status='active'", (tg_id,))
        await db.execute(
            """INSERT INTO subscriptions(tg_id,plan_code,starts_at,expires_at,status,vless_uuid)
               VALUES(?, 'trial', ?, ?, 'active', ?)""",
            (tg_id,now.isoformat(),expires_at.isoformat(),vless_uuid)
        )
        await db.execute("UPDATE trial_claims SET status='activated' WHERE tg_id=?", (tg_id,))
        await db.commit()


async def release_trial_claim(path: str, tg_id: int):
    async with aiosqlite.connect(path) as db:
        await db.execute("DELETE FROM trial_claims WHERE tg_id=? AND status='processing'", (tg_id,))
        await db.commit()


async def set_payment_charge_id(path: str, payment_id: int, charge_id: str):
    async with aiosqlite.connect(path) as db:
        cur = await db.execute(
            "UPDATE payments SET provider_charge_id=? WHERE id=? AND status='processing'",
            (charge_id,payment_id)
        )
        await db.commit()
        return cur.rowcount == 1
