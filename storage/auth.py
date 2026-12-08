"""
storage/auth.py
---------------
Invite-only authentication backed exclusively by a dedicated Supabase Auth project
(GoTrue REST API). Zero memory data is stored in this Supabase project.

Public sign-up is disabled:
  - Email + password login checks Supabase Auth (/token?grant_type=password).
  - Email OTP / Magic Link uses create_user=False so uninvited emails cannot register.
  - Optional ALLOWED_EMAILS env var provides a second allowlist check.
"""

import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from storage.db import sanitize_user_id

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CACHE_TTL_SECONDS = 60
_TOKEN_CACHE: dict[str, tuple[dict, float]] = {}
_CACHE_LOCK = threading.Lock()


class AuthError(ValueError):
    """Raised on validation, authorization, or Supabase Auth connection errors."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _get_supabase_url() -> str:
    url = (
        os.getenv("JAMES_AUTH_SUPABASE_URL")
        or os.getenv("SUPABASE_URL")
        or ""
    ).strip().rstrip("/")
    for suffix in ("/rest/v1", "/auth/v1"):
        if url.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
    return url


def _get_supabase_anon_key() -> str:
    return (
        os.getenv("JAMES_AUTH_SUPABASE_ANON_KEY")
        or os.getenv("SUPABASE_ANON_KEY")
        or ""
    ).strip()


def is_supabase_auth_enabled() -> bool:
    """Return True only when the dedicated Auth-only Supabase project URL and anon key are set."""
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


def _require_auth_configured() -> None:
    if not is_supabase_auth_enabled():
        raise AuthError(
            "Supabase Auth is not configured on this server (set SUPABASE_URL and SUPABASE_ANON_KEY).",
            status_code=503,
        )


def _supabase_request(
    method: str,
    path: str,
    body: dict | None = None,
    bearer: str | None = None,
) -> tuple[int, dict]:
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
    except Exception as exc:
        raise AuthError(f"Supabase Auth connection failed: {exc}", status_code=503)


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
        "email": email.strip().lower(),
    }


def _cache_token(token: str, user: dict) -> None:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with _CACHE_LOCK:
        _TOKEN_CACHE[digest] = (user, time.time() + _CACHE_TTL_SECONDS)


def _get_cached_token(token: str) -> dict | None:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with _CACHE_LOCK:
        entry = _TOKEN_CACHE.get(digest)
        if not entry:
            return None
        user, exp = entry
        if time.time() > exp:
            _TOKEN_CACHE.pop(digest, None)
            return None
        return user


def clear_auth_cache() -> None:
    """Clear the in-memory Supabase JWT verification cache (useful in tests)."""
    with _CACHE_LOCK:
        _TOKEN_CACHE.clear()


def verify_access_token(token: str | None) -> dict | None:
    """Validate a Supabase access_token and verify ALLOWED_EMAILS if configured."""
    if not token or not is_supabase_auth_enabled():
        return None
    tok = token.strip()
    if not tok:
        return None

    cached = _get_cached_token(tok)
    if cached is not None:
        allowed = get_allowed_emails()
        if allowed and cached["email"].lower() not in allowed:
            return None
        return cached

    try:
        status, payload = _supabase_request("GET", "/user", bearer=tok)
    except AuthError:
        return None

    if status != 200 or not payload.get("id"):
        return None

    email = (payload.get("email") or "").strip().lower()
    if not email:
        return None
    allowed = get_allowed_emails()
    if allowed and email not in allowed:
        return None

    user = _format_user(payload["id"], email)
    _cache_token(tok, user)
    return user


def login_user(email: str, password: str) -> dict:
    """Sign in an invited/pre-created Supabase user with email and password."""
    _require_auth_configured()
    clean_email = (email or "").strip().lower()
    if not _EMAIL_RE.match(clean_email) or not password:
        raise AuthError("Valid email and password are required.", status_code=400)
    _assert_email_allowed(clean_email)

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


def send_login_otp(email: str, redirect_to: str | None = None) -> dict:
    """Send a sign-in magic link / 6-digit OTP to an existing Supabase user ONLY (create_user=False)."""
    _require_auth_configured()
    clean_email = (email or "").strip().lower()
    if not _EMAIL_RE.match(clean_email):
        raise AuthError("Enter a valid email address.", status_code=400)
    _assert_email_allowed(clean_email)

    body: dict = {"email": clean_email, "create_user": False}
    path = f"/otp?redirect_to={quote(redirect_to, safe='')}" if redirect_to else "/otp"

    status, payload = _supabase_request("POST", path, body=body)
    if status not in (200, 204):
        msg = _extract_sb_error(
            payload,
            "Unable to send sign-in code (ensure this account is invited/approved in Supabase).",
        )
        raise AuthError(msg, status_code=403 if "signups not allowed" in msg.lower() else status)
    return {"status": "sent", "message": "Check your email for the sign-in code or magic link."}


def verify_login_otp(email: str, code: str) -> dict:
    """Verify a 6-digit email OTP code issued by Supabase Auth."""
    _require_auth_configured()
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
