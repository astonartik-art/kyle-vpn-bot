import os
from dataclasses import dataclass

@dataclass(frozen=True)
class Config:
    bot_token: str = os.getenv("BOT_TOKEN", "")
    admin_id: int = int(os.getenv("ADMIN_ID", "0") or 0)
    database_path: str = os.getenv("DATABASE_PATH", "/app/data/kyle_vpn_v2.db")
    support_username: str = os.getenv("SUPPORT_USERNAME", "denisabi")
    public_url: str = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    xui_base_url: str = os.getenv("XUI_BASE_URL", "").rstrip("/")
    xui_auth_mode: str = os.getenv("XUI_AUTH_MODE", "session").lower()
    xui_username: str = os.getenv("XUI_USERNAME", "")
    xui_password: str = os.getenv("XUI_PASSWORD", "")
    xui_api_token: str = os.getenv("XUI_API_TOKEN", "")
    xui_inbound_id: int = int(os.getenv("XUI_INBOUND_ID", "1") or 1)
    xui_server_address: str = os.getenv("XUI_SERVER_ADDRESS", "")
    xui_flow: str = os.getenv("XUI_FLOW", "xtls-rprx-vision")
    port: int = int(os.getenv("PORT", "8080") or 8080)

    @classmethod
    def load(cls):
        cfg = cls()
        if not cfg.bot_token:
            raise RuntimeError("BOT_TOKEN is not configured")
        if not cfg.admin_id:
            raise RuntimeError("ADMIN_ID is not configured")
        return cfg
