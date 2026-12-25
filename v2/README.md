# KYLE VPN — clean v2 foundation

This is an isolated rewrite branch. It does not replace the current production entry point and does not touch the existing Railway volume or 3X-UI clients.

## Files
- `main.py`: aiogram polling bot, minimal menu, tariffs, manual-payment request, Telegram Stars flow.
- `db.py`: new SQLite schema and subscription/payment primitives.
- `xui.py`: VLESS + REALITY provisioning through 3X-UI.
- `config.py`: environment configuration.

## Required Railway variables for v2
Existing:
- `BOT_TOKEN`
- `ADMIN_ID`
- `XUI_BASE_URL` — panel origin plus Web Base Path, without trailing slash
- `XUI_INBOUND_ID`
- `XUI_SERVER_ADDRESS` — public server IP/domain used in VLESS links

For session authentication (default):
- `XUI_AUTH_MODE=session`
- `XUI_USERNAME` — 3X-UI panel username
- `XUI_PASSWORD` — 3X-UI panel password

For bearer authentication:
- `XUI_AUTH_MODE=bearer`
- `XUI_API_TOKEN`

Optional:
- `DATABASE_PATH=/app/data/kyle_vpn_v2.db`
- `SUPPORT_USERNAME=denisabi`
- `XUI_FLOW=xtls-rprx-vision`

## Important
Do not deploy this folder directly yet. The code is a foundation, not a feature-complete replacement. Before production cutover:
1. Run syntax and API integration tests against a non-production test inbound.
2. Implement and test manual-payment approval, gifts/referrals/bonuses/admin tools.
3. Confirm the provider permits commercial VPN service.
4. Back up the current Railway volume and existing 3X-UI database/clients.
5. Switch Railway start command to this entry point only after explicit approval.
6. Reset old subscriptions and Xray clients only after backup and final confirmation.

The v2 database uses a separate filename so the old database remains untouched.
