import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))
from db import (
    init_db, upsert_user, create_payment, claim_payment,
    finalize_payment_and_grant, get_subscription, get_profile_data,
    claim_daily_bonus, create_promo, redeem_promo, create_balance_payment,
    refund_balance_payment, activate_gift, create_gift, complete_gift, finalize_gift_and_grant, spin_roulette, attach_referral, reward_referrer_purchase, create_gift_from_balance, claim_trial, finalize_trial, release_trial_claim,
)


class DatabaseFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".sqlite")
        os.close(handle)
        await init_db(self.path)
        await upsert_user(self.path, SimpleNamespace(id=101, username="tester", first_name="Test"))
        await upsert_user(self.path, SimpleNamespace(id=202, username="friend", first_name="Friend"))

    async def asyncTearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    async def test_payment_claim_is_single_use_and_grant_is_atomic(self):
        payment_id = await create_payment(self.path, 101, "1m", 149, "RUB", "manual")
        self.assertTrue(await claim_payment(self.path, payment_id, "manual"))
        self.assertFalse(await claim_payment(self.path, payment_id, "manual"))
        await finalize_payment_and_grant(
            self.path, payment_id, 101, "1m", 30, "uuid-101", "manual-test"
        )
        payment_id2 = await create_payment(self.path, 101, "1m", 149, "RUB", "manual")
        self.assertTrue(await claim_payment(self.path, payment_id2, "manual"))
        sub = await get_subscription(self.path, 101)
        self.assertIsNotNone(sub)
        self.assertEqual(sub["vless_uuid"], "uuid-101")
        profile = await get_profile_data(self.path, 101)
        self.assertEqual(profile["balance_rub"], 7)

    async def test_referral_rewards_are_once_only(self):
        self.assertTrue(await attach_referral(self.path, 101, 202))
        self.assertFalse(await attach_referral(self.path, 101, 202))
        payment_id = await create_payment(self.path, 202, "1m", 149, "RUB", "manual")
        self.assertTrue(await claim_payment(self.path, payment_id, "manual"))
        await finalize_payment_and_grant(self.path, payment_id, 202, "1m", 30, "friend-uuid", "manual-ref")
        self.assertFalse(await reward_referrer_purchase(self.path, 202))
        profile = await get_profile_data(self.path, 101)
        self.assertEqual(profile["balance_rub"], 30)
        self.assertEqual(profile["referrals"], 1)

    async def test_daily_bonus_and_promo_are_not_repeatable(self):
        self.assertTrue(await claim_daily_bonus(self.path, 101))
        self.assertFalse(await claim_daily_bonus(self.path, 101))
        await create_promo(self.path, "WELCOME", 25, 1)
        self.assertTrue(await redeem_promo(self.path, 101, "welcome"))
        self.assertFalse(await redeem_promo(self.path, 101, "WELCOME"))
        self.assertFalse(await redeem_promo(self.path, 202, "WELCOME"))
        profile = await get_profile_data(self.path, 101)
        self.assertEqual(profile["balance_rub"], 30)

    async def test_balance_purchase_refunds_once(self):
        await create_promo(self.path, "FUNDS", 200, 1)
        self.assertTrue(await redeem_promo(self.path, 101, "FUNDS"))
        payment_id = await create_balance_payment(self.path, 101, "1m", 149)
        self.assertIsNotNone(payment_id)
        self.assertFalse(await create_balance_payment(self.path, 202, "1m", 149))
        self.assertTrue(await refund_balance_payment(self.path, payment_id))
        self.assertFalse(await refund_balance_payment(self.path, payment_id))
        profile = await get_profile_data(self.path, 101)
        self.assertEqual(profile["balance_rub"], 200)

    async def test_roulette_is_daily_and_rewards_are_recorded(self):
        prize = await spin_roulette(self.path, 101)
        self.assertIn(prize, (0, 5, 10, 20, 50))
        self.assertIsNone(await spin_roulette(self.path, 101))

    async def test_paid_gift_purchase_debits_balance_and_creates_code(self):
        await create_promo(self.path, "GIFTCOIN", 200, 1)
        self.assertTrue(await redeem_promo(self.path, 101, "GIFTCOIN"))
        code = await create_gift_from_balance(self.path, 101, "1m", 149, "PAIDGIFT1")
        self.assertEqual(code, "PAIDGIFT1")
        self.assertIsNone(await create_gift_from_balance(self.path, 202, "1m", 149, "NOFUNDS"))
        profile = await get_profile_data(self.path, 101)
        self.assertEqual(profile["balance_rub"], 51)
        gift = await activate_gift(self.path, "PAIDGIFT1", 202)
        self.assertIsNotNone(gift)

    async def test_trial_is_one_time_and_finalizes_subscription(self):
        from datetime import datetime, timedelta, timezone
        self.assertTrue(await claim_trial(self.path, 101))
        self.assertFalse(await claim_trial(self.path, 101))
        expiry = datetime.now(timezone.utc) + timedelta(hours=24)
        await finalize_trial(self.path, 101, "trial-uuid", expiry)
        self.assertFalse(await claim_trial(self.path, 101))
        sub = await get_subscription(self.path, 101)
        self.assertEqual(sub["plan_code"], "trial")
        self.assertEqual(sub["vless_uuid"], "trial-uuid")
        self.assertTrue(await claim_trial(self.path, 202))
        await release_trial_claim(self.path, 202)
        self.assertTrue(await claim_trial(self.path, 202))

    async def test_gift_code_can_only_be_reserved_once(self):
        await create_gift(self.path, "GIFT123", 101, "1m")
        gift = await activate_gift(self.path, "GIFT123", 202)
        self.assertIsNotNone(gift)
        self.assertIsNone(await activate_gift(self.path, "GIFT123", 101))
        self.assertIsNone(await activate_gift(self.path, "GIFT123", 202))
        from datetime import datetime, timedelta, timezone
        expiry = datetime.now(timezone.utc) + timedelta(days=30)
        await finalize_gift_and_grant(self.path, "GIFT123", 202, "1m", 30, "uuid-202", expiry)
        self.assertIsNone(await activate_gift(self.path, "GIFT123", 202))
        sub = await get_subscription(self.path, 202)
        self.assertEqual(sub["vless_uuid"], "uuid-202")


if __name__ == "__main__":
    unittest.main()
