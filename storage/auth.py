"""
storage/auth.py
---------------
Invite-only authentication backed by Supabase Auth (GoTrue REST API),
with local HMAC fallback when Supabase Auth env vars are not configured.

Public self-registration is disabled by default so only pre-approved users
(created/invited in Supabase Dashboard or listed in ALLOWED_EMAILS) can sign in.
Each authenticated user's Supabase `user.id` isolates their memory store.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from config import MEMORY_PATH
from storage.db import is_postgres_enabled, sanitize_user_id

_LOCAL_USERS_FILE = os.path.join(MEMORY_PATH, "users_auth.json")
_LOCAL_SECRET_FILE = os.path.join(MEMORY_PATH, ".auth_secret")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TOKEN_TTL_SECONDS = 60 * 60 * 24 * 14  # Local fallback only
_CACHE_TTL_SECONDS = 90
_TOKEN_CACHE: dict[str, tuple[dict, float]] = {}


class AuthError(ValueError):
    """Raised on validation, authorization, or credential errors."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _get_supabase_url() -> str:
    url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    if url:
        return url
    # Auto-derive from Supabase pooler username `postgres.<ref>` if present in DATABASE_URL
    db_url = (os.getenv("DATABASE_URL") or "").strip()
    m = re.search(r"://postgres\.([a-z0-9]+):", db_url)
    if m:
        return f"https://{m.group(1)}.supabase.co"
    return ""


def _get_supabase_anon_key() -> str:
    return (os.getenv("SUPABASE_ANON_KEY") or "").strip()


def is_supabase_auth_enabled() -> bool:
    return bool(_get_supabase_url() and _get_supabase_anon_key())


def get_allowed_emails() -> set[str]:
    raw = (os.getenv("ALLOWED_EMAILS") or "").strip()
    if not raw:
        return set()
    return {e.strip().lower() for e in re.split(r"[,;\s]+", raw) if e.strip()}


def _assert_email_allowed(email: str) -> None:
    allowed = get_allowed_emails()
    if allowed and email.strip().lower() not in allowed:
        raise AuthError("This email is not on the approved access list.", status_code=403)


def is_public_signup_enabled() -> bool:
    if is_supabase_auth_enabled():
        return False
    return (os.getenv("PUBLIC_SIGNUP_ENABLED") or "").strip().lower() == "true"


def _supabase_request(method: str, path: str, body: dict | None = None, bearer: str | None = None) -> tuple[int, dict]:
    base_url = _get_supabase_url()
    anon_key = _get_supabase_anon_key()
    url = f"{base_url}/auth/v1{path}"

    headers = {
        "apikey": anon_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"

    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as he:
        raw = he.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except Exception:
            payload = {"msg": raw}
        return he.code, payload
    except Exception as e:
        raise AuthError(f"Supabase Auth connection failed: {e}", status_code=503)


def _extract_sb_error(payload: dict, fallback: str) -> str:
    return (
        payload.get("error_description")
        or payload.get("msg")
        or payload.get("message")
        or payload.get("error")
        or fallback
    )


def _format_user(user_id: str, email: str) -> dict:
    return {
        "user_id": sanitize_user_id(user_id),
        "username": email,
        "email": email,
    }


def _cache_token(token: str, user: dict) -> None:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    _TOKEN_CACHE[digest] = (user, time.time() + _CACHE_TTL_SECONDS)


def _get_cached_token(token: str) -> dict | None:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    entry = _TOKEN_CACHE.get(digest)
    if not entry:
        return None
    user, exp = entry
    if time.time() > exp:
        _TOKEN_CACHE.pop(digest, None)
        return None
    return user


# ── Local fallback HMAC helpers (only when Supabase Auth is not configured) ──

def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * ((4 - len(encoded) % 4) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _get_local_auth_secret() -> bytes:
    env_secret = (os.getenv("AUTH_SECRET") or "").strip()
    if env_secret:
        return env_secret.encode("utf-8")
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


def _create_local_token(user_id: str, email: str) -> str:
    payload = {
        "uid": user_id,
        "email": email,
        "exp": int(time.time()) + _TOKEN_TTL_SECONDS,
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_get_local_auth_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def _verify_local_token(token: str) -> dict | None:
    if "." not in token:
        return None
    try:
        payload_b64, sig_b64 = token.strip().split(".", 1)
        expected_sig = hmac.new(_get_local_auth_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64url_decode(sig_b64), expected_sig):
            return None
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        uid = sanitize_user_id(payload.get("uid"))
        email = str(payload.get("email") or "").strip()
        if not uid or uid == "default" or not email:
            return None
        allowed = get_allowed_emails()
        if allowed and email.lower() not in allowed:
            return None
        return _format_user(uid, email)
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


# ── Public Auth API ──────────────────────────────────────────────────────────

def verify_access_token(token: str | None) -> dict | None:
    if not token:
        return None
    token = token.strip()

    if not is_supabase_auth_enabled():
        return _verify_local_token(token)

    cached = _get_cached_token(token)
    if cached is not None:
        allowed = get_allowed_emails()
        if allowed and cached["email"].lower() not in allowed:
            return None
        return cached

    try:
        status, payload = _supabase_request("GET", "/user", bearer=token)
    except AuthError:
        return None

    if status != 200 or not payload.get("id"):
        return None

    email = (payload.get("email") or "").strip()
    allowed = get_allowed_emails()
    if allowed and email.lower() not in allowed:
        return None

    user = _format_user(payload["id"], email or payload["id"])
    _cache_token(token, user)
    return user


def register_user(email: str, password: str) -> dict:
    if not is_public_signup_enabled():
        raise AuthError(
            "Sign-up is disabled. Only pre-approved accounts can sign in.",
            status_code=403,
        )
    clean_email = (email or "").strip().lower()
    if not _EMAIL_RE.match(clean_email):
        raise AuthError("Enter a valid email address.", status_code=400)
    _assert_email_allowed(clean_email)
    if not password or len(password) < 4:
        raise AuthError("Password must be at least 4 characters.", status_code=400)

    users = _load_local_users()
    if any(u.get("email", "").lower() == clean_email for u in users):
        raise AuthError("That email is already registered.", status_code=409)
    user_id = f"usr_{sanitize_user_id(clean_email.split('@')[0])}_{secrets.token_hex(4)}"
    users.append(
        {
            "user_id": user_id,
            "email": clean_email,
            "password_hash": _hash_password(password),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    _save_local_users(users)
    token = _create_local_token(user_id, clean_email)
    return {"token": token, "user": _format_user(user_id, clean_email)}


def login_user(email: str, password: str) -> dict:
    clean_email = (email or "").strip().lower()
    if not clean_email or not password:
        raise AuthError("Email and password are required.", status_code=400)
    _assert_email_allowed(clean_email)

    if is_supabase_auth_enabled():
        status, payload = _supabase_request(
            "POST",
            "/token?grant_type=password",
            body={"email": clean_email, "password": password},
        )
        if status != 200 or not payload.get("access_token"):
            msg = _extract_sb_error(payload, "Invalid email or password.")
            raise AuthError(msg, status_code=401 if status in (400, 401) else status)

        sb_user = payload.get("user") or {}
        uid = sb_user.get("id")
        resolved_email = (sb_user.get("email") or clean_email).strip().lower()
        if not uid:
            raise AuthError("Supabase Auth did not return a user ID.", status_code=500)
        _assert_email_allowed(resolved_email)

        user = _format_user(uid, resolved_email)
        token = payload["access_token"]
        _cache_token(token, user)
        return {"token": token, "user": user}

    if is_postgres_enabled():
        raise AuthError(
            "Supabase Auth is not configured on the backend (set SUPABASE_URL and SUPABASE_ANON_KEY).",
            status_code=503,
        )

    users = _load_local_users()
    record = next((u for u in users if u.get("email", "").lower() == clean_email), None)
    if not record or not _verify_password(password, record.get("password_hash", "")):
        raise AuthError("Invalid email or password.", status_code=401)

    token = _create_local_token(record["user_id"], record["email"])
    return {"token": token, "user": _format_user(record["user_id"], record["email"])}


def send_login_otp(email: str, redirect_to: str | None = None) -> dict:
    """Send a sign-in magic link / 6-digit OTP to an existing Supabase user ONLY (create_user=False)."""
    if not is_supabase_auth_enabled():
        raise AuthError("Email OTP is only available when Supabase Auth is configured.", status_code=400)
    clean_email = (email or "").strip().lower()
    if not _EMAIL_RE.match(clean_email):
        raise AuthError("Enter a valid email address.", status_code=400)
    _assert_email_allowed(clean_email)

    body: dict = {"email": clean_email, "create_user": False}
    path = "/otp"
    if redirect_to:
        from urllib.parse import quote
        path = f"/otp?redirect_to={quote(redirect_to, safe='')}"

    status, payload = _supabase_request("POST", path, body=body)
    if status not in (200, 204):
        msg = _extract_sb_error(payload, "Unable to send sign-in link (ensure user exists in Supabase).")
        raise AuthError(msg, status_code=403 if "signups not allowed" in msg.lower() else status)
    return {"status": "sent", "message": "Check your email for the sign-in code or magic link."}


def verify_login_otp(email: str, code: str) -> dict:
    """Verify a 6-digit email OTP code issued by Supabase Auth."""
    if not is_supabase_auth_enabled():
        raise AuthError("Email OTP is only available when Supabase Auth is configured.", status_code=400)
    clean_email = (email or "").strip().lower()
    clean_code = (code or "").strip()
    if not _EMAIL_RE.match(clean_email) or not clean_code:
        raise AuthError("Email and verification code are required.", status_code=400)
    _assert_email_allowed(clean_email)

    status, payload = _supabase_request(
        "POST",
        "/verify",
        body={"type": "email", "email": clean_email, "token": clean_code},
    )
    if status != 200 or not payload.get("access_token"):
        msg = _extract_sb_error(payload, "Invalid or expired verification code.")
        raise AuthError(msg, status_code=401)

    sb_user = payload.get("user") or {}
    uid = sb_user.get("id")
    resolved_email = (sb_user.get("email") or clean_email).strip().lower()
    if not uid:
        raise AuthError("Supabase Auth did not return a user ID.", status_code=500)
    _assert_email_allowed(resolved_email)

    user = _format_user(uid, resolved_email)
    token = payload["access_token"]
    _cache_token(token, user)
    return {"token": token, "user": user}
