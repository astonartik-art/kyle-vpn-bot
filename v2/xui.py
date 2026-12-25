import aiohttp
import json
import uuid
import base64
from urllib.parse import quote
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

class XUIClient:
    def __init__(self, cfg):
        self.cfg = cfg
        self.base = cfg.xui_base_url.rstrip("/")
        self.session = None
        self._logged_in = False

    async def __aenter__(self):
        if not self.base:
            raise RuntimeError("XUI_BASE_URL is not configured")
        timeout = aiohttp.ClientTimeout(total=25)
        self.session = aiohttp.ClientSession(timeout=timeout)
        return self

    async def __aexit__(self, *exc):
        if self.session:
            await self.session.close()

    async def _login(self):
        if self._logged_in:
            return
        if self.cfg.xui_auth_mode == "bearer":
            if not self.cfg.xui_api_token:
                raise RuntimeError("XUI_API_TOKEN is empty")
            self.session.headers.update({"Authorization": f"Bearer {self.cfg.xui_api_token}"})
        else:
            if not self.cfg.xui_username or not self.cfg.xui_password:
                raise RuntimeError("Для XUI_AUTH_MODE=session задайте XUI_USERNAME и XUI_PASSWORD в Railway")
            # 3X-UI v3.x protects POST /login with CSRF. Obtain the
            # session cookie + CSRF token first, then replay the token.
            async with self.session.get(f"{self.base}/csrf-token") as csrf_response:
                csrf_body = await csrf_response.text()
                if csrf_response.status >= 400:
                    raise RuntimeError(f"3X-UI CSRF bootstrap HTTP {csrf_response.status}")
                try:
                    csrf_result = json.loads(csrf_body)
                except ValueError:
                    raise RuntimeError("3X-UI CSRF endpoint returned invalid JSON")
                csrf_token = (csrf_result.get("obj") if isinstance(csrf_result, dict) else "") or ""
                if not csrf_token:
                    raise RuntimeError("3X-UI did not return a CSRF token")
            async with self.session.post(
                f"{self.base}/login",
                json={"username": self.cfg.xui_username, "password": self.cfg.xui_password},
                headers={"X-CSRF-Token": csrf_token},
            ) as response:
                body = await response.text()
                if response.status >= 400:
                    raise RuntimeError(f"3X-UI login HTTP {response.status}")
                try:
                    result = json.loads(body)
                except ValueError:
                    raise RuntimeError("3X-UI login returned invalid JSON")
                if isinstance(result, dict) and result.get("success") is False:
                    raise RuntimeError("3X-UI rejected panel credentials")
            self.session.headers.update({"X-CSRF-Token": csrf_token})
        self._logged_in = True

    async def request(self, method, path, payload=None):
        await self._login()
        url = f"{self.base}/panel/api/{path.lstrip('/')}"
        async with self.session.request(method, url, json=payload) as response:
            raw = await response.text()
            if response.status in (401, 403):
                self._logged_in = False
                raise RuntimeError(f"3X-UI authorization failed (HTTP {response.status})")
            if response.status >= 400:
                raise RuntimeError(f"3X-UI HTTP {response.status}: {raw[:180]}")
            try:
                result = json.loads(raw)
            except ValueError:
                raise RuntimeError("3X-UI API returned invalid JSON")
            if isinstance(result, dict) and result.get("success") is False:
                raise RuntimeError(result.get("msg") or "3X-UI API rejected request")
            return result

    @staticmethod
    def _dict(value):
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            try:
                obj = json.loads(value)
                return obj if isinstance(obj, dict) else {}
            except ValueError:
                return {}
        return {}

    async def provision(self, tg_id: int, expiry):
        result = await self.request("GET", f"inbounds/get/{self.cfg.xui_inbound_id}")
        inbound = result.get("obj") or {}
        if isinstance(inbound, list):
            inbound = inbound[0] if inbound else {}
        if not inbound:
            raise RuntimeError("Configured 3X-UI inbound was not found")

        stream = self._dict(inbound.get("streamSettings"))
        reality = self._dict(stream.get("realitySettings"))
        settings = self._dict(reality.get("settings"))
        names = reality.get("serverNames") or []
        short_ids = reality.get("shortIds") or []
        public_key = settings.get("publicKey") or reality.get("publicKey")
        if not public_key and reality.get("privateKey"):
            raw_key = base64.urlsafe_b64decode(reality["privateKey"] + "=" * (-len(reality["privateKey"]) % 4))
            pub = X25519PrivateKey.from_private_bytes(raw_key).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
            public_key = base64.urlsafe_b64encode(pub).decode().rstrip("=")
        sni = (names[0] if names else "") or settings.get("serverName", "")
        short_id = short_ids[0] if short_ids else ""
        port = int(inbound.get("port") or 0)
        if (inbound.get("protocol") or "").lower() != "vless" or (stream.get("security") or "").lower() != "reality":
            raise RuntimeError("Inbound must be VLESS + REALITY")
        if not all((port, public_key, sni, short_id, self.cfg.xui_server_address)):
            raise RuntimeError("Inbound/Server settings are incomplete (port, public key, SNI, short ID or server address)")

        email = f"kyle_{tg_id}"
        inbound_settings = self._dict(inbound.get("settings"))
        clients = inbound_settings.get("clients") or []
        existing = next((c for c in clients if isinstance(c, dict) and c.get("email") == email), None)
        client_id = str(existing.get("id")) if existing else str(uuid.uuid4())
        expiry_ms = int(expiry.timestamp() * 1000)
        flow_allowed = not bool(inbound.get("disableFlow")) and stream.get("network", "tcp") == "tcp"
        flow = (existing.get("flow") or self.cfg.xui_flow) if existing and flow_allowed else (self.cfg.xui_flow if flow_allowed else "")
        client = dict(existing or {})
        client.update({"email": email, "id": client_id, "flow": flow, "expiryTime": expiry_ms,
                       "enable": True, "tgId": tg_id, "limitIp": 3, "totalGB": 0})
        if existing:
            await self.request("POST", f"clients/update/{quote(email, safe='')}", client)
        else:
            await self.request("POST", "clients/add", {"client": client, "inboundIds": [self.cfg.xui_inbound_id]})

        query = f"type={stream.get('network','tcp')}&encryption=none&security=reality&pbk={public_key}&fp=chrome&sni={sni}&sid={short_id}&spx=%2F"
        if flow:
            query += f"&flow={flow}"
        return f"vless://{client_id}@{self.cfg.xui_server_address}:{port}?{query}#KYLE%20VPN%20%7C%20Premium"
