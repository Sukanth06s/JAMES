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
import logging
import os
import secrets
import threading
from datetime import datetime, timezone

from cryptography.fernet import Fernet, InvalidToken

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
_TENANTS_LOCK = threading.RLock()
_WARNED_SECRET_FILE = False
_TENANTS_CACHE_MTIME_NS: int = -1
_TENANTS_CACHE_DATA: dict[str, dict] = {}


def _get_machine_secret() -> bytes:
    global _WARNED_SECRET_FILE
    env_sec = (os.getenv("JAMES_SERVER_SECRET") or "").strip()
    if env_sec:
        return hashlib.sha256(env_sec.encode("utf-8")).digest()
    os.makedirs(MEMORY_PATH, exist_ok=True)
    if os.path.exists(_SECRET_FILE):
        with open(_SECRET_FILE, "r", encoding="utf-8") as f:
            raw = f.read().strip()
        if raw:
            if not _WARNED_SECRET_FILE:
                logging.warning("Using on-disk .oracle_secret; set JAMES_SERVER_SECRET in env to separate key from data.")
                _WARNED_SECRET_FILE = True
            return hashlib.sha256(raw.encode("utf-8")).digest()
    raw = secrets.token_hex(32)
    with open(_SECRET_FILE, "w", encoding="utf-8") as f:
        f.write(raw)
    try:
        os.chmod(_SECRET_FILE, 0o600)
    except Exception:
        pass
    if not _WARNED_SECRET_FILE:
        logging.warning("Generated on-disk .oracle_secret; set JAMES_SERVER_SECRET in env to separate key from data.")
        _WARNED_SECRET_FILE = True
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _get_fernet() -> Fernet:
    key_b64 = base64.urlsafe_b64encode(_get_machine_secret())
    return Fernet(key_b64)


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
    token = _get_fernet().encrypt(plain.encode("utf-8")).decode("ascii")
    return f"fernet:{token}"


def _decrypt_str(token: str) -> str:
    if not token:
        return ""
    if token.startswith("fernet:"):
        raw_tok = token[len("fernet:") :].encode("ascii")
        try:
            return _get_fernet().decrypt(raw_tok).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Failed to decrypt tenant database credential with active server secret.") from exc
    ct = base64.urlsafe_b64decode(token.encode("ascii"))
    return _xor_crypt(ct, _get_machine_secret()).decode("utf-8")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def _load_tenants() -> dict[str, dict]:
    global _TENANTS_CACHE_MTIME_NS, _TENANTS_CACHE_DATA
    if not os.path.exists(_TENANTS_FILE):
        _TENANTS_CACHE_MTIME_NS = -1
        _TENANTS_CACHE_DATA = {}
        return {}
    try:
        mtime_ns = os.stat(_TENANTS_FILE).st_mtime_ns
        if mtime_ns == _TENANTS_CACHE_MTIME_NS:
            return _TENANTS_CACHE_DATA
        with open(_TENANTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        _TENANTS_CACHE_MTIME_NS = mtime_ns
        _TENANTS_CACHE_DATA = data
        return data
    except Exception:
        return {}


def _save_tenants(data: dict[str, dict]) -> None:
    global _TENANTS_CACHE_MTIME_NS, _TENANTS_CACHE_DATA
    os.makedirs(MEMORY_PATH, exist_ok=True)
    tmp = _TENANTS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, _TENANTS_FILE)
    try:
        _TENANTS_CACHE_MTIME_NS = os.stat(_TENANTS_FILE).st_mtime_ns
        _TENANTS_CACHE_DATA = data
    except Exception:
        _TENANTS_CACHE_MTIME_NS = -1


def has_any_tenants() -> bool:
    if (os.getenv("JAMES_USER_TOKENS") or "").strip():
        return True
    if (os.getenv("JAMES_MCP_TOKEN") or "").strip():
        return True
    with _TENANTS_LOCK:
        tenants = _load_tenants()
        return any(not rec.get("revoked") for rec in tenants.values())


def create_tenant(
    user_label: str,
    storage_mode: str = "local",
    database_url: str = "",
    owner_auth_id: str = "",
    owner_email: str = "",
    custom_user_id: str = "",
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
    requested_uid = sanitize_user_id(custom_user_id.strip().lower()) if (custom_user_id or "").strip() else ""
    owner_clean = (owner_auth_id or "").strip()

    raw_token = f"jm_{secrets.token_urlsafe(24)}"
    tok_hash = _hash_token(raw_token)
    token_id = tok_hash[:12]
    token_preview = f"{raw_token[:7]}...{raw_token[-4:]}"
    created_at = datetime.now(timezone.utc).isoformat()

    with _TENANTS_LOCK:
        tenants = _load_tenants()
        if requested_uid:
            for rec in tenants.values():
                if not isinstance(rec, dict):
                    continue
                if (rec.get("user_id") or "") == requested_uid:
                    if (rec.get("owner_auth_id") or "") != owner_clean:
                        raise ValueError(f"User ID '{requested_uid}' is already taken. Please choose another ID.")
                    if (rec.get("storage_mode") or "local") != mode and not rec.get("revoked"):
                        raise ValueError(
                            f"User ID '{requested_uid}' already uses '{rec.get('storage_mode', 'local')}' storage; "
                            f"use a different ID or the same storage mode."
                        )
            user_id = requested_uid
        else:
            user_id = f"{base_uid}_{secrets.token_hex(4)}"

        tenants[tok_hash] = {
            "token_id": token_id,
            "user_id": user_id,
            "label": clean_label,
            "storage_mode": mode,
            "database_url_enc": _encrypt_str(clean_db) if mode == "postgres" else "",
            "token_enc": _encrypt_str(raw_token),
            "token_preview": token_preview,
            "owner_auth_id": owner_clean,
            "owner_email": (owner_email or "").strip().lower(),
            "revoked": False,
            "created_at": created_at,
        }
        _save_tenants(tenants)

    return {
        "token": raw_token,
        "token_id": token_id,
        "token_preview": token_preview,
        "user_id": user_id,
        "label": clean_label,
        "storage_mode": mode,
        "created_at": created_at,
    }


def list_tenants_for_owner(owner_auth_id: str) -> list[dict]:
    """Return masked tenant token metadata owned by the given authenticated Supabase user."""
    owner = (owner_auth_id or "").strip()
    if not owner:
        return []
    with _TENANTS_LOCK:
        tenants = _load_tenants()

    items = []
    for tok_hash, rec in tenants.items():
        if not isinstance(rec, dict):
            continue
        if (rec.get("owner_auth_id") or "") != owner:
            continue
        items.append(
            {
                "token_id": rec.get("token_id") or tok_hash[:12],
                "user_id": rec.get("user_id", ""),
                "label": rec.get("label", "user"),
                "storage_mode": rec.get("storage_mode", "local"),
                "token_preview": rec.get("token_preview") or "jm_...",
                "recoverable": bool(rec.get("token_enc")),
                "created_at": rec.get("created_at", ""),
                "revoked": bool(rec.get("revoked", False)),
            }
        )
    items.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return items


def reveal_tenant_token(token_id: str, owner_auth_id: str) -> dict | None:
    """Decrypt and return the raw MCP token for an active endpoint owned by owner_auth_id."""
    clean_tid = (token_id or "").strip()
    owner = (owner_auth_id or "").strip()
    if not clean_tid or not owner:
        return None
    with _TENANTS_LOCK:
        tenants = _load_tenants()
        for tok_hash, rec in tenants.items():
            if not isinstance(rec, dict):
                continue
            rec_tid = rec.get("token_id") or tok_hash[:12]
            if rec_tid == clean_tid and (rec.get("owner_auth_id") or "") == owner:
                if rec.get("revoked"):
                    raise ValueError("This MCP endpoint has been revoked.")
                enc = rec.get("token_enc") or ""
                if not enc:
                    raise ValueError("This older token was created before URL recovery was enabled.")
                raw_tok = _decrypt_str(enc)
                if not raw_tok:
                    raise ValueError("Could not decrypt token (check JAMES_SERVER_SECRET).")
                return {
                    "token_id": rec_tid,
                    "user_id": rec.get("user_id", ""),
                    "label": rec.get("label", "user"),
                    "storage_mode": rec.get("storage_mode", "local"),
                    "token": raw_tok,
                }
    return None


def revoke_tenant(token_id: str, owner_auth_id: str) -> bool:
    """Revoke a tenant MCP token owned by the given authenticated Supabase user."""
    clean_tid = (token_id or "").strip()
    owner = (owner_auth_id or "").strip()
    if not clean_tid or not owner:
        return False
    with _TENANTS_LOCK:
        tenants = _load_tenants()
        for tok_hash, rec in tenants.items():
            if not isinstance(rec, dict):
                continue
            rec_tid = rec.get("token_id") or tok_hash[:12]
            if rec_tid == clean_tid and (rec.get("owner_auth_id") or "") == owner:
                rec["revoked"] = True
                rec["revoked_at"] = datetime.now(timezone.utc).isoformat()
                _save_tenants(tenants)
                return True
    return False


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
    with _TENANTS_LOCK:
        tenants = _load_tenants()
        rec = tenants.get(_hash_token(tok))
    if not rec or rec.get("revoked"):
        return None
    db_url = _decrypt_str(rec.get("database_url_enc", "")) if rec.get("storage_mode") == "postgres" else ""
    return {
        "user_id": rec["user_id"],
        "storage_mode": rec.get("storage_mode", "local"),
        "database_url": db_url,
        "owner_auth_id": rec.get("owner_auth_id", ""),
    }
