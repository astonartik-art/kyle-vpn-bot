# KYLE VPN Mini App — backup prototype

This is an isolated Telegram Mini App prototype on branch `miniapp-backup`.

## Safety / separation
- The default `main` branch and production bot entrypoint were not modified.
- This UI is a visual prototype only. It does not read subscription data, create payments, activate promo codes, or provision VPN access.
- Do not put Telegram bot tokens, 3X-UI credentials, private keys, or subscription secrets in frontend code.
- Before production use, add a separate backend that validates Telegram WebApp `initData` server-side and reads only the required user data.

## Preview
The static app entrypoint is `miniapp/index.html`.
For a separate Vercel project, import this repository, select branch `miniapp-backup`, and set Root Directory to `miniapp`. This creates an independent deployment; it does not change the existing website or bot.

## Later integration
Only after review and explicit approval:
1. Deploy this folder as its own HTTPS site.
2. Add a separate backend/API with server-side Telegram initData validation.
3. Connect the UI to the existing subscription system through a restricted API.
4. Add a Telegram bot Web App launch button as a separate, reviewed change. Until then, the current bot remains untouched.
