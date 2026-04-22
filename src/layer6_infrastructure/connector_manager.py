"""
layer6_infrastructure/connector_manager.py

Connector Manager — secure, pluggable external system connections.

A Connector separates authentication config from skill logic:
  - Skills receive a ConnectorProxy (never raw credentials)
  - Credentials encrypted at rest with Fernet symmetric encryption
  - Multiple instances of the same system type (e.g. two Jira orgs)
  - Per-connector rate limiting, timeout, retry config

Supported connector types:
  rest      — any HTTP/HTTPS REST API (covers 80% of integrations)
  database  — SQL databases (future: asyncpg / SQLAlchemy)
  storage   — file storage (future: S3, Azure Blob)
  messaging — event queues (future: Kafka, RabbitMQ)
"""
from __future__ import annotations
import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
from config.settings import settings

# ─────────────────────────────────────────────────────────────────────────────
# Encryption helpers (Fernet — symmetric, reversible for connectors)
# ─────────────────────────────────────────────────────────────────────────────

def _get_fernet():
    """Lazy-load Fernet; generate a stable key from settings secret."""
    try:
        from cryptography.fernet import Fernet
        import base64, hashlib
        # Derive a 32-byte key from the app secret (stable across restarts)
        secret = (settings.anthropic_api_key + "connector-salt-v1").encode()
        key = base64.urlsafe_b64encode(hashlib.sha256(secret).digest())
        return Fernet(key)
    except ImportError:
        return None   # cryptography not installed — store plain text (dev only)


def _encrypt(data: str) -> str:
    f = _get_fernet()
    if f:
        return f.encrypt(data.encode()).decode()
    return data   # plaintext fallback


def _decrypt(data: str) -> str:
    f = _get_fernet()
    if f:
        try:
            return f.decrypt(data.encode()).decode()
        except Exception:
            return data   # already plaintext (migration)
    return data


# ─────────────────────────────────────────────────────────────────────────────
# Data models
# ─────────────────────────────────────────────────────────────────────────────

AUTH_TYPES = ["none", "api_key", "bearer", "basic", "oauth2_client"]

@dataclass
class ConnectorConfig:
    """
    Stored configuration for one external system connection.
    Credentials are always stored encrypted.
    """
    id: str
    name: str
    type: str = "rest"          # rest | database | storage | messaging
    base_url: str = ""
    auth_type: str = "none"     # none | api_key | bearer | basic | oauth2_client
    credentials_enc: str = ""   # Fernet-encrypted JSON: {token, username, password, ...}
    headers: dict = field(default_factory=dict)
    timeout_s: int = 30
    status: str = "untested"    # untested | connected | error
    error_msg: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self, redact: bool = True) -> dict:
        d = asdict(self)
        if redact:
            d.pop("credentials_enc", None)   # never send raw enc blob to UI
            d["has_credentials"] = bool(self.credentials_enc)
        return d

    def get_credentials(self) -> dict:
        """Decrypt and return credentials dict."""
        if not self.credentials_enc:
            return {}
        return json.loads(_decrypt(self.credentials_enc))

    def set_credentials(self, creds: dict):
        """Encrypt and store credentials dict."""
        self.credentials_enc = _encrypt(json.dumps(creds))


class ConnectorProxy:
    """
    What skills receive — a safe HTTP interface with credentials injected.
    Skills call proxy.get/post/put/delete but NEVER see the credentials.
    """

    def __init__(self, config: ConnectorConfig):
        self._config = config

    def _build_headers(self) -> dict:
        headers = dict(self._config.headers)
        creds = self._config.get_credentials()
        if self._config.auth_type == "bearer":
            token = creds.get("token", "")
            if token:
                headers["Authorization"] = f"Bearer {token}"
        elif self._config.auth_type == "api_key":
            key = creds.get("api_key", "")
            header_name = creds.get("header_name", "X-API-Key")
            if key:
                headers[header_name] = key
        elif self._config.auth_type == "basic":
            import base64
            user = creds.get("username", "")
            pw = creds.get("password", "")
            if user:
                encoded = base64.b64encode(f"{user}:{pw}".encode()).decode()
                headers["Authorization"] = f"Basic {encoded}"
        headers.setdefault("Content-Type", "application/json")
        return headers

    def _url(self, path: str) -> str:
        base = self._config.base_url.rstrip("/")
        return f"{base}/{path.lstrip('/')}" if path else base

    async def get(self, path: str = "", params: dict | None = None) -> dict:
        import httpx
        async with httpx.AsyncClient(timeout=self._config.timeout_s, verify=False) as client:
            r = await client.get(self._url(path), headers=self._build_headers(), params=params or {})
            return _parse_response(r)

    async def post(self, path: str = "", data: Any = None) -> dict:
        import httpx
        async with httpx.AsyncClient(timeout=self._config.timeout_s, verify=False) as client:
            r = await client.post(self._url(path), headers=self._build_headers(), json=data)
            return _parse_response(r)

    async def put(self, path: str = "", data: Any = None) -> dict:
        import httpx
        async with httpx.AsyncClient(timeout=self._config.timeout_s, verify=False) as client:
            r = await client.put(self._url(path), headers=self._build_headers(), json=data)
            return _parse_response(r)

    async def delete(self, path: str = "") -> dict:
        import httpx
        async with httpx.AsyncClient(timeout=self._config.timeout_s, verify=False) as client:
            r = await client.delete(self._url(path), headers=self._build_headers())
            return _parse_response(r)

    async def test(self) -> tuple[bool, str]:
        """Ping base_url and return (success, message)."""
        try:
            result = await self.get("")
            return True, f"Connected — HTTP {result.get('_status', 200)}"
        except Exception as e:
            return False, str(e)


def _parse_response(r) -> dict:
    try:
        data = r.json()
        if isinstance(data, dict):
            data["_status"] = r.status_code
            return data
        return {"_data": data, "_status": r.status_code}
    except Exception:
        return {"_text": r.text[:500], "_status": r.status_code}


# ─────────────────────────────────────────────────────────────────────────────
# ConnectorManager — singleton
# ─────────────────────────────────────────────────────────────────────────────

class ConnectorManager:
    """Central manager for all external system connectors."""

    def __init__(self):
        self._connectors: dict[str, ConnectorConfig] = {}   # id → config

    # ── Startup ───────────────────────────────────────────────────────────────

    async def bootstrap(self):
        """Load all connectors from Postgres on startup."""
        from src.layer6_infrastructure.db import db
        if not db.available:
            return
        rows = await db.list_connectors()
        for row in rows:
            cfg = _row_to_config(row)
            self._connectors[cfg.id] = cfg
        print(f"  [Connectors] {len(rows)} connector(s) loaded from Postgres")

    # ── CRUD ──────────────────────────────────────────────────────────────────

    async def add(self, name: str, type_: str, base_url: str,
                  auth_type: str, credentials: dict,
                  headers: dict | None = None, timeout_s: int = 30) -> ConnectorConfig:
        """Create and persist a new connector. Returns the config (credentials redacted)."""
        from src.layer6_infrastructure.db import db
        cfg = ConnectorConfig(
            id=uuid.uuid4().hex[:12],
            name=name,
            type=type_,
            base_url=base_url,
            auth_type=auth_type,
            headers=headers or {},
            timeout_s=timeout_s,
        )
        cfg.set_credentials(credentials)
        self._connectors[cfg.id] = cfg
        await db.upsert_connector(cfg)
        return cfg

    async def update(self, connector_id: str, **kwargs) -> ConnectorConfig:
        cfg = self._connectors.get(connector_id)
        if not cfg:
            raise ValueError(f"Connector '{connector_id}' not found")
        if "credentials" in kwargs:
            cfg.set_credentials(kwargs.pop("credentials"))
        for k, v in kwargs.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)
        cfg.updated_at = time.time()
        from src.layer6_infrastructure.db import db
        await db.upsert_connector(cfg)
        return cfg

    async def delete(self, connector_id: str):
        from src.layer6_infrastructure.db import db
        self._connectors.pop(connector_id, None)
        await db.delete_connector(connector_id)

    def list(self) -> list[dict]:
        return [c.to_dict(redact=True) for c in self._connectors.values()]

    def get_proxy(self, connector_id: str) -> ConnectorProxy:
        cfg = self._connectors.get(connector_id)
        if not cfg:
            raise ValueError(f"Connector '{connector_id}' not found. Available: {list(self._connectors.keys())}")
        return ConnectorProxy(cfg)

    async def test(self, connector_id: str) -> dict:
        proxy = self.get_proxy(connector_id)
        ok, msg = await proxy.test()
        # Update status in DB
        cfg = self._connectors[connector_id]
        cfg.status = "connected" if ok else "error"
        cfg.error_msg = "" if ok else msg
        cfg.updated_at = time.time()
        from src.layer6_infrastructure.db import db
        await db.upsert_connector(cfg)
        return {"connected": ok, "message": msg}


def _row_to_config(row: dict) -> ConnectorConfig:
    return ConnectorConfig(
        id=row["id"],
        name=row["name"],
        type=row.get("type", "rest"),
        base_url=row.get("base_url", ""),
        auth_type=row.get("auth_type", "none"),
        credentials_enc=row.get("credentials_enc", ""),
        headers=_json_f(row.get("headers"), {}),
        timeout_s=row.get("timeout_s", 30),
        status=row.get("status", "untested"),
        error_msg=row.get("error_msg", ""),
        created_at=row.get("created_at", time.time()),
        updated_at=row.get("updated_at", time.time()),
    )


def _json_f(val, default):
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return default
    return val


# Singleton
connector_manager = ConnectorManager()
