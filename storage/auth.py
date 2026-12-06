"""
storage/auth.py
---------------
User registration, login, and HMAC-SHA256 Bearer token authentication.
Supports both Supabase PostgreSQL (when DATABASE_URL is set) and local JSON
fallback (./memory/users_auth.json) so local dev and cloud hosting work seamlessly.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone

from config import MEMORY_PATH
from storage.db import (
    _get_pg_conn,
    ensure_pg_schema,
    is_postgres_enabled,
    sanitize_user_id,
)

_LOCAL_USERS_FILE = os.path.join(MEMORY_PATH, "users_auth.json")
_LOCAL_SECRET_FILE = os.path.join(MEMORY_PATH, ".auth_secret")
_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
_TOKEN_TTL_SECONDS = 60 * 60 * 24 * 14  # 14 days


class AuthError(ValueError):
    """Raised on validation or credential errors."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * ((4 - len(encoded) % 4) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _get_auth_secret() -> bytes:
    env_secret = (os.getenv("AUTH_SECRET") or "").strip()
    if env_secret:
        return env_secret.encode("utf-8")

    db_url = (os.getenv("DATABASE_URL") or "").strip()
    if db_url:
        return hashlib.sha256(f"james-auth:{db_url}".encode("utf-8")).digest()

    os.makedirs(MEMORY_PATH, exist_ok=True)
    if os.path.exists(_LOCAL_SECRET_FILE):
        with open(_LOCAL_SECRET_FILE, "r", encoding="utf-8") as f:
            secret = f.read().strip()
        if secret:
            return secret.encode("utf-8")

    secret = secrets.token_hex(32)
    with open(_LOCAL_SECRET_FILE, "w", encoding="utf-8") as f:
        f.write(secret)
    return secret.encode("utf-8")


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return f"pbkdf2_sha256${salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, salt_hex, digest_hex = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_access_token(user_id: str, username: str) -> str:
    payload = {
        "uid": user_id,
        "uname": username,
        "exp": int(time.time()) + _TOKEN_TTL_SECONDS,
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_get_auth_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_access_token(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig_b64 = token.strip().split(".", 1)
        expected_sig = hmac.new(_get_auth_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(actual_sig, expected_sig):
            return None
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        uid = sanitize_user_id(payload.get("uid"))
        uname = str(payload.get("uname") or "").strip()
        if not uid or uid == "default" or not uname:
            return None
        return {"user_id": uid, "username": uname}
    except Exception:
        return None


def _load_local_users() -> list[dict]:
    if not os.path.exists(_LOCAL_USERS_FILE):
        return []
    try:
        with open(_LOCAL_USERS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_local_users(users: list[dict]) -> None:
    os.makedirs(MEMORY_PATH, exist_ok=True)
    tmp = _LOCAL_USERS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(users, f, indent=2)
    os.replace(tmp, _LOCAL_USERS_FILE)


def register_user(username: str, password: str) -> dict:
    clean_username = (username or "").strip()
    if not _USERNAME_RE.match(clean_username):
        raise AuthError(
            "Username must be 3-32 characters (letters, numbers, _, ., or -).",
            status_code=400,
        )
    if not password or len(password) < 4:
        raise AuthError("Password must be at least 4 characters.", status_code=400)

    user_id = f"usr_{sanitize_user_id(clean_username.lower())}_{secrets.token_hex(4)}"
    pw_hash = _hash_password(password)
    created_at = datetime.now(timezone.utc).isoformat()

    if not is_postgres_enabled():
        users = _load_local_users()
        if any(u.get("username", "").lower() == clean_username.lower() for u in users):
            raise AuthError("That username is already taken.", status_code=409)
        users.append(
            {
                "user_id": user_id,
                "username": clean_username,
                "password_hash": pw_hash,
                "created_at": created_at,
            }
        )
        _save_local_users(users)
    else:
        ok, err = ensure_pg_schema()
        if not ok:
            raise AuthError(f"Database unavailable: {err}", status_code=503)
        with _get_pg_conn() as conn:
            existing = conn.execute(
                "SELECT 1 FROM users WHERE LOWER(username) = LOWER(%s)",
                (clean_username,),
            ).fetchone()
            if existing:
                raise AuthError("That username is already taken.", status_code=409)
            conn.execute(
                "INSERT INTO users (user_id, username, password_hash, created_at) VALUES (%s, %s, %s, %s)",
                (user_id, clean_username, pw_hash, created_at),
            )

    token = create_access_token(user_id, clean_username)
    return {
        "token": token,
        "user": {"user_id": user_id, "username": clean_username},
    }


def login_user(username: str, password: str) -> dict:
    clean_username = (username or "").strip()
    if not clean_username or not password:
        raise AuthError("Username and password are required.", status_code=400)

    record = None
    if not is_postgres_enabled():
        users = _load_local_users()
        for u in users:
            if u.get("username", "").lower() == clean_username.lower():
                record = u
                break
    else:
        ok, err = ensure_pg_schema()
        if not ok:
            raise AuthError(f"Database unavailable: {err}", status_code=503)
        with _get_pg_conn() as conn:
            row = conn.execute(
                "SELECT user_id, username, password_hash FROM users WHERE LOWER(username) = LOWER(%s)",
                (clean_username,),
            ).fetchone()
            if row:
                record = {"user_id": row[0], "username": row[1], "password_hash": row[2]}

    if not record or not _verify_password(password, record.get("password_hash", "")):
        raise AuthError("Invalid username or password.", status_code=401)

    token = create_access_token(record["user_id"], record["username"])
    return {
        "token": token,
        "user": {"user_id": record["user_id"], "username": record["username"]},
    }
