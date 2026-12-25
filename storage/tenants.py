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
import math
import os
import secrets
import threading
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet, InvalidToken

from config import MEMORY_PATH
from storage.db import (
    clear_all_memory,
    ensure_pg_schema,
    reset_current_database_url,
    reset_current_user_id,
    sanitize_user_id,
    set_current_database_url,
    set_current_user_id,
)

RETENTION_DAYS = 30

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


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _compute_days_remaining(retention_until: str | None, now: datetime | None = None) -> int | None:
    dt = _parse_iso_dt(retention_until)
    if dt is None:
        return None
    ref = now or datetime.now(timezone.utc)
    secs = (dt - ref).total_seconds()
    if secs <= 0:
        return 0
    return int(math.ceil(secs / 86400.0))


def _has_other_active_token_for_user(
    tenants: dict[str, dict],
    exclude_tok_hash: str,
    user_id: str,
    storage_mode: str,
) -> bool:
    for other_hash, other_rec in tenants.items():
        if other_hash == exclude_tok_hash or not isinstance(other_rec, dict):
            continue
        if other_rec.get("revoked"):
            continue
        if (other_rec.get("user_id") or "") == user_id and (other_rec.get("storage_mode") or "local") == storage_mode:
            return True
    return False


def _wipe_tenant_memory(rec: dict) -> None:
    """Wipe all stored memory (observations, episodes, candidates, stable memory, logs, vectors) for a tenant."""
    mode = rec.get("storage_mode", "local")
    db_url = _decrypt_str(rec.get("database_url_enc", "")) if mode == "postgres" else ""
    uid = rec.get("user_id", "")
    if not uid:
        return
    t_uid = set_current_user_id(uid)
    t_db = set_current_database_url(db_url)
    try:
        clear_all_memory()
        try:
            from core.embeddings import reset_in_memory_vectors
            reset_in_memory_vectors()
        except Exception as exc:
            logging.warning("Could not reset in-memory vectors for user_id=%s: %s", uid, exc)
    finally:
        reset_current_database_url(t_db)
        reset_current_user_id(t_uid)


def _derive_memory_status(rec: dict) -> str:
    if not rec.get("revoked"):
        return "active"
    return rec.get("memory_status") or "retained_30d"


def purge_expired_retained_tenants() -> int:
    """Purge memory and encrypted credentials for any revoked tenant past its 30-day retention window."""
    now = datetime.now(timezone.utc)
    purged = 0
    with _TENANTS_LOCK:
        tenants = _load_tenants()
        changed = False
        for tok_hash, rec in tenants.items():
            if not isinstance(rec, dict) or not rec.get("revoked"):
                continue
            if rec.get("memory_status") != "retained_30d":
                continue
            ret_dt = _parse_iso_dt(rec.get("retention_until"))
            if ret_dt is None or ret_dt > now:
                continue
            uid = rec.get("user_id", "")
            mode = rec.get("storage_mode", "local")
            if _has_other_active_token_for_user(tenants, tok_hash, uid, mode):
                rec["token_enc"] = ""
                rec["database_url_enc"] = ""
                rec["memory_status"] = "retained_shared"
                rec["retention_until"] = None
                changed = True
                continue
            try:
                _wipe_tenant_memory(rec)
            except Exception as exc:
                logging.warning("Retention purge failed for user_id=%s token_id=%s: %s", uid, rec.get("token_id"), exc)
                continue
            rec["token_enc"] = ""
            rec["database_url_enc"] = ""
            rec["memory_status"] = "deleted"
            rec["memory_deleted_at"] = now.isoformat()
            rec["retention_until"] = None
            changed = True
            purged += 1
            logging.info("Purged expired retained memory for user_id=%s token_id=%s", uid, rec.get("token_id"))
        if changed:
            _save_tenants(tenants)
    return purged


def list_tenants_for_owner(owner_auth_id: str) -> list[dict]:
    """Return masked tenant token metadata owned by the given authenticated Supabase user."""
    owner = (owner_auth_id or "").strip()
    if not owner:
        return []
    purge_expired_retained_tenants()
    now = datetime.now(timezone.utc)
    with _TENANTS_LOCK:
        tenants = _load_tenants()

    items = []
    for tok_hash, rec in tenants.items():
        if not isinstance(rec, dict):
            continue
        if (rec.get("owner_auth_id") or "") != owner:
            continue
        mem_status = _derive_memory_status(rec)
        ret_until = rec.get("retention_until")
        days_left = _compute_days_remaining(ret_until, now) if mem_status == "retained_30d" else None
        items.append(
            {
                "token_id": rec.get("token_id") or tok_hash[:12],
                "user_id": rec.get("user_id", ""),
                "label": rec.get("label", "user"),
                "storage_mode": rec.get("storage_mode", "local"),
                "token_preview": rec.get("token_preview") or "jm_...",
                "recoverable": bool(rec.get("token_enc")) and not rec.get("revoked"),
                "created_at": rec.get("created_at", ""),
                "revoked": bool(rec.get("revoked", False)),
                "revoked_at": rec.get("revoked_at"),
                "memory_status": mem_status,
                "retention_until": ret_until,
                "days_remaining": days_left,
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


def revoke_tenant(
    token_id: str,
    owner_auth_id: str,
    delete_mode: str = "retain_30d",
) -> dict | None:
    """Revoke a tenant MCP token and either retain memory for 30 days or delete it immediately."""
    clean_tid = (token_id or "").strip()
    owner = (owner_auth_id or "").strip()
    mode_choice = (delete_mode or "retain_30d").strip().lower()
    if mode_choice not in ("retain_30d", "delete_now"):
        raise ValueError("Invalid delete_mode; expected 'retain_30d' or 'delete_now'.")
    if not clean_tid or not owner:
        return None
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    with _TENANTS_LOCK:
        tenants = _load_tenants()
        for tok_hash, rec in tenants.items():
            if not isinstance(rec, dict):
                continue
            rec_tid = rec.get("token_id") or tok_hash[:12]
            if rec_tid != clean_tid or (rec.get("owner_auth_id") or "") != owner:
                continue

            uid = rec.get("user_id", "")
            storage_mode = rec.get("storage_mode", "local")
            shared_active = _has_other_active_token_for_user(tenants, tok_hash, uid, storage_mode)
            rec["revoked"] = True
            rec["revoked_at"] = rec.get("revoked_at") or now_iso
            rec["token_enc"] = ""

            if mode_choice == "delete_now":
                if shared_active:
                    rec["database_url_enc"] = ""
                    rec["memory_status"] = "retained_shared"
                    rec["retention_until"] = None
                    _save_tenants(tenants)
                    return {
                        "token_id": rec_tid,
                        "user_id": uid,
                        "memory_status": "retained_shared",
                        "retention_until": None,
                        "days_remaining": None,
                        "shared_active": True,
                        "message": (
                            f"Endpoint revoked. Memory for '{uid}' was NOT deleted because another "
                            "active endpoint still uses the same User ID."
                        ),
                    }
                _wipe_tenant_memory(rec)
                rec["database_url_enc"] = ""
                rec["memory_status"] = "deleted"
                rec["memory_deleted_at"] = now_iso
                rec["retention_until"] = None
                _save_tenants(tenants)
                return {
                    "token_id": rec_tid,
                    "user_id": uid,
                    "memory_status": "deleted",
                    "retention_until": None,
                    "days_remaining": None,
                    "shared_active": False,
                    "message": f"Endpoint revoked and all stored memory for '{uid}' was permanently deleted.",
                }

            # retain_30d
            if shared_active:
                rec["memory_status"] = "retained_shared"
                rec["retention_until"] = None
                _save_tenants(tenants)
                return {
                    "token_id": rec_tid,
                    "user_id": uid,
                    "memory_status": "retained_shared",
                    "retention_until": None,
                    "days_remaining": None,
                    "shared_active": True,
                    "message": (
                        f"Endpoint revoked. Memory for '{uid}' remains active because another "
                        "endpoint shares this User ID."
                    ),
                }
            ret_until = (now + timedelta(days=RETENTION_DAYS)).isoformat()
            rec["memory_status"] = "retained_30d"
            rec["retention_until"] = ret_until
            _save_tenants(tenants)
            return {
                "token_id": rec_tid,
                "user_id": uid,
                "memory_status": "retained_30d",
                "retention_until": ret_until,
                "days_remaining": RETENTION_DAYS,
                "shared_active": False,
                "message": (
                    f"Endpoint revoked. Memory for '{uid}' is retained read-only for {RETENTION_DAYS} days. "
                    f"You can view it using token ID '{rec_tid}'."
                ),
            }
    return None


def resolve_token_for_inspect(identifier: str | None, owner_auth_id: str | None = None) -> dict | None:
    """Resolve an active token OR an owner's revoked retained token_id for read-only Memory Explorer inspection."""
    ident = (identifier or "").strip()
    owner = (owner_auth_id or "").strip()
    if not ident:
        return None
    purge_expired_retained_tenants()
    now = datetime.now(timezone.utc)

    # 1. Try active env-configured tokens first
    active = resolve_token(ident)
    if active is not None:
        tok_hash = _hash_token(ident)
        with _TENANTS_LOCK:
            tenants = _load_tenants()
            rec = tenants.get(tok_hash)
        if rec:
            active["token_id"] = rec.get("token_id") or tok_hash[:12]
        active["revoked"] = False
        active["memory_status"] = "active"
        active["retention_until"] = None
        active["days_remaining"] = None
        return active

    # 2. Match _tenants.json by raw token hash OR by token_id (for revoked/retained inspection)
    tok_hash = _hash_token(ident)
    ident_low = ident.lower()
    matched_hash = None
    matched_rec = None
    with _TENANTS_LOCK:
        tenants = _load_tenants()
        if tok_hash in tenants and isinstance(tenants[tok_hash], dict):
            matched_hash = tok_hash
            matched_rec = tenants[tok_hash]
        else:
            for th, rec in tenants.items():
                if not isinstance(rec, dict):
                    continue
                rec_tid = (rec.get("token_id") or th[:12]).lower()
                if rec_tid == ident_low:
                    matched_hash = th
                    matched_rec = rec
                    break

    if not matched_rec or matched_hash is None:
        return None

    rec_owner = matched_rec.get("owner_auth_id") or ""
    if rec_owner and owner and rec_owner != owner:
        raise PermissionError("This MCP key or token ID belongs to a different account.")
    if matched_rec.get("revoked") and rec_owner and not owner:
        raise PermissionError("Sign in with the owning account to view revoked memory.")

    mem_status = _derive_memory_status(matched_rec)
    if mem_status == "deleted":
        raise ValueError("This endpoint's memory has been permanently deleted.")
    if mem_status == "retained_30d":
        days_left = _compute_days_remaining(matched_rec.get("retention_until"), now)
        if days_left is not None and days_left <= 0:
            raise ValueError("The 30-day retention period for this endpoint has expired.")
    else:
        days_left = None

    mode = matched_rec.get("storage_mode", "local")
    db_url = _decrypt_str(matched_rec.get("database_url_enc", "")) if mode == "postgres" else ""
    return {
        "token_id": matched_rec.get("token_id") or matched_hash[:12],
        "user_id": matched_rec["user_id"],
        "storage_mode": mode,
        "database_url": db_url,
        "owner_auth_id": rec_owner,
        "revoked": bool(matched_rec.get("revoked", False)),
        "memory_status": mem_status,
        "retention_until": matched_rec.get("retention_until"),
        "days_remaining": days_left,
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
