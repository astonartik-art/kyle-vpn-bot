# KYLE VPN — clean v2

This is an isolated rewrite branch. It does not replace the current production entry point and does not touch the existing Railway volume or 3X-UI clients.

## Implemented in this branch
- Telegram bot menu, tariffs, profile and connection screen.
- One-time 24-hour trial access via `/trial`.
- Telegram Stars, manual transfer approval, and internal balance payments.
- VLESS + REALITY client provisioning through the 3X-UI v3 clients API.
- Separate SQLite database path: `/app/data/kyle_vpn_v2.db`.
- Payment claims, atomic payment/subscription finalization, duplicate callback protection, and balance refunds when provisioning fails.
- Subscription renewal lock: purchase opens only in the final 3 days.
- RUB-only 5% cashback; no cashback for Stars or balance spending.
- Referral link, +10 RUB signup reward and +20 RUB after the referred user's first paid purchase.
- Daily +5 RUB balance bonus and daily roulette (0/5/10/20/50 RUB prizes).
- Loyalty tiers: Bronze (0–2 paid purchases), Silver (3–9), Legend (10+).
- Promo code creation and one-time redemption per user.
- User-purchased gift subscriptions from internal balance, subject to the 3-day active-subscription lock; admin-issued gifts are also supported.
- Gift activation and subscription creation are committed atomically.
- Admin commands for balance adjustment, gifts and promo codes; admin statistics and pending transfer queue.
- Railway health endpoint at `/health`.

## Required Railway variables
- `BOT_TOKEN`
- `ADMIN_ID`
- `XUI_BASE_URL` — panel origin plus Web Base Path, without trailing slash
- `XUI_INBOUND_ID`
- `XUI_SERVER_ADDRESS` — public server IP/domain used in VLESS links

Session authentication (default):
- `XUI_AUTH_MODE=session`
- `XUI_USERNAME`
- `XUI_PASSWORD`

Or Bearer authentication:
- `XUI_AUTH_MODE=bearer`
- `XUI_API_TOKEN`

Optional:
- `DATABASE_PATH=/app/data/kyle_vpn_v2.db`
- `SUPPORT_USERNAME=denisabi`
- `XUI_FLOW=xtls-rprx-vision`

## Verification and release gates
CI compiles the Python modules and runs SQLite regression tests for payment finalization, cashback, promo limits, daily bonuses, balance refunds and gift activation.

Still required before production:
1. Live integration test against the exact 3X-UI v3.12.0 panel and a disposable inbound/client.
2. End-to-end Telegram tests for Stars, manual transfer, balance checkout, gift and recovery paths.
3. Confirm commercial VPN use is permitted by the VPS provider in writing.
4. Back up the current Railway volume and the 3X-UI database/client state.
5. Explicit approval before changing the production Railway start command or resetting any existing users, subscriptions, balances or Xray clients.

Do not deploy this branch to production yet. Syntax and database tests are not proof that the live 3X-UI or payment integration works.
