"""
storage/tenants.py
------------------
Multi-tenant token registry for remote HTTP /mcp hosting (Gemini & ChatGPT).
Each token maps to an isolated (user_id, storage_mode, database_url) profile:
  - storage_mode == "local":  stores data in ./memory/users/<user_id>/ on the server.
  - storage_mode == "postgres": connects to the user's own PostgreSQL + pgvector DB.
"""

import base64
import hashlib
import json
import os
import secrets
from datetime import datetime, timezone

from config import MEMORY_PATH
from storage.db import (
    ensure_pg_schema,
    reset_current_database_url,
    reset_current_user_id,
    sanitize_user_id,
    set_current_database_url,
    set_current_user_id,
)

_TENANTS_FILE = os.path.join(MEMORY_PATH, "_tenants.json")
_SECRET_FILE = os.path.join(MEMORY_PATH, ".oracle_secret")


def _get_machine_secret() -> bytes:
    env_sec = (os.getenv("JAMES_SERVER_SECRET") or "").strip()
    if env_sec:
        return hashlib.sha256(env_sec.encode("utf-8")).digest()
    os.makedirs(MEMORY_PATH, exist_ok=True)
    if os.path.exists(_SECRET_FILE):
        with open(_SECRET_FILE, "r", encoding="utf-8") as f:
            raw = f.read().strip()
        if raw:
            return hashlib.sha256(raw.encode("utf-8")).digest()
    raw = secrets.token_hex(32)
    with open(_SECRET_FILE, "w", encoding="utf-8") as f:
        f.write(raw)
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _xor_crypt(data: bytes, key: bytes) -> bytes:
    stream = bytearray()
    counter = 0
    while len(stream) < len(data):
        stream.extend(hashlib.sha256(key + counter.to_bytes(4, "big")).digest())
        counter += 1
    return bytes(a ^ b for a, b in zip(data, stream))


def _encrypt_str(plain: str) -> str:
    if not plain:
        return ""
    ct = _xor_crypt(plain.encode("utf-8"), _get_machine_secret())
    return base64.urlsafe_b64encode(ct).decode("ascii")


def _decrypt_str(token: str) -> str:
    if not token:
        return ""
    ct = base64.urlsafe_b64decode(token.encode("ascii"))
    return _xor_crypt(ct, _get_machine_secret()).decode("utf-8")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def _load_tenants() -> dict[str, dict]:
    if not os.path.exists(_TENANTS_FILE):
        return {}
    try:
        with open(_TENANTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_tenants(data: dict[str, dict]) -> None:
    os.makedirs(MEMORY_PATH, exist_ok=True)
    tmp = _TENANTS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, _TENANTS_FILE)


def has_any_tenants() -> bool:
    if (os.getenv("JAMES_USER_TOKENS") or "").strip():
        return True
    if (os.getenv("JAMES_MCP_TOKEN") or "").strip():
        return True
    return bool(_load_tenants())


def create_tenant(
    user_label: str,
    storage_mode: str = "local",
    database_url: str = "",
) -> dict:
    """Create a personal API token mapped to an isolated user_id and storage backend."""
    clean_label = (user_label or "user").strip()[:48] or "user"
    mode = "postgres" if storage_mode == "postgres" else "local"
    clean_db = (database_url or "").strip()

    if mode == "postgres":
        if not clean_db:
            raise ValueError("database_url is required when storage_mode is 'postgres'.")
        t_db = set_current_database_url(clean_db)
        try:
            ok, err = ensure_pg_schema()
            if not ok:
                raise ValueError(f"Could not connect to PostgreSQL: {err}")
        finally:
            reset_current_database_url(t_db)

    base_uid = sanitize_user_id(clean_label.lower())
    user_id = f"{base_uid}_{secrets.token_hex(4)}"
    raw_token = f"jm_{secrets.token_urlsafe(24)}"
    tok_hash = _hash_token(raw_token)

    tenants = _load_tenants()
    tenants[tok_hash] = {
        "user_id": user_id,
        "label": clean_label,
        "storage_mode": mode,
        "database_url_enc": _encrypt_str(clean_db) if mode == "postgres" else "",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _save_tenants(tenants)

    return {
        "token": raw_token,
        "user_id": user_id,
        "label": clean_label,
        "storage_mode": mode,
    }


def resolve_token(raw_token: str | None) -> dict | None:
    """Resolve a Bearer/?token= string into {user_id, storage_mode, database_url} or None."""
    if not raw_token:
        return None
    tok = raw_token.strip()

    # 1. Static env map: JAMES_USER_TOKENS="tok1:user1,tok2:user2"
    raw_map = (os.getenv("JAMES_USER_TOKENS") or "").strip()
    if raw_map:
        for pair in raw_map.split(","):
            if ":" in pair:
                t_val, u_val = pair.split(":", 1)
                if secrets.compare_digest(tok, t_val.strip()):
                    return {
                        "user_id": sanitize_user_id(u_val.strip()),
                        "storage_mode": "local",
                        "database_url": "",
                    }

    # 2. Single-token env override: JAMES_MCP_TOKEN
    single = (os.getenv("JAMES_MCP_TOKEN") or "").strip()
    if single and secrets.compare_digest(tok, single):
        uid = sanitize_user_id(os.getenv("JAMES_USER_ID") or "default")
        return {"user_id": uid, "storage_mode": "local", "database_url": ""}

    # 3. Registered tenants in _tenants.json
    tenants = _load_tenants()
    rec = tenants.get(_hash_token(tok))
    if not rec:
        return None
    db_url = _decrypt_str(rec.get("database_url_enc", "")) if rec.get("storage_mode") == "postgres" else ""
    return {
        "user_id": rec["user_id"],
        "storage_mode": rec.get("storage_mode", "local"),
        "database_url": db_url,
    }
