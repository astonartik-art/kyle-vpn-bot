import aiosqlite
import os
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
        cur = await db.execute("SELECT status,tg_id FROM payments WHERE id=?", (payment_id,))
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
        await db.commit()
    return expires
