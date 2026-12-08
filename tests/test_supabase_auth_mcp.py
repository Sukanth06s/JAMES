"""
Tests for invite-only Supabase Auth gating on Setup UI, token ownership, revocation,
and fail-closed /mcp middleware. Runs offline without sockets or external calls.
"""

import io
import json
import os
import sys
import tempfile
import urllib.error
from unittest.mock import patch

TMP_MEM = tempfile.mkdtemp(prefix="james_auth_test_")
os.environ["JAMES_MEMORY_PATH"] = TMP_MEM
os.environ["GROQ_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""
os.environ.pop("SUPABASE_URL", None)
os.environ.pop("SUPABASE_ANON_KEY", None)
os.environ.pop("ALLOWED_EMAILS", None)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from starlette.requests import Request  # noqa: E402
import mcp_server  # noqa: E402
import storage.auth as sb_auth  # noqa: E402
from storage.db import get_current_user_id  # noqa: E402


class _FakeResponse:
    def __init__(self, status: int, body: dict):
        self.status = status
        self._raw = json.dumps(body).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _run_coro(coro):
    """Drive an async coroutine synchronously without asyncio/socketpair."""
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("Coroutine yielded unexpectedly while waiting on I/O")


def _make_request(path: str, method: str = "GET", headers: dict | None = None, body: dict | None = None) -> Request:
    raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
    raw_headers = [(b"content-type", b"application/json")]
    for k, v in (headers or {}).items():
        raw_headers.append((k.lower().encode("latin-1"), v.encode("latin-1")))
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": raw_headers,
        "query_string": b"",
        "client": ("127.0.0.1", 12345),
    }

    async def receive():
        return {"type": "http.request", "body": raw_body, "more_body": False}

    return Request(scope, receive)


def _call_mcp_middleware(middleware, path: str = "/mcp", query: str = "", headers: dict | None = None):
    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()]
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": raw_headers,
        "query_string": query.encode("utf-8"),
        "client": ("127.0.0.1", 12345),
    }
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        sent.append(msg)

    _run_coro(middleware(scope, receive, send))
    status = next((m["status"] for m in sent if m["type"] == "http.response.start"), None)
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, json.loads(body.decode("utf-8"))


def _run_tests():
    # Verify build_http_app registers expected auth + tenant + setup routes
    app = mcp_server.build_http_app()
    route_paths = {getattr(r, "path", "") for r in app.routes}
    for expected in (
        "/",
        "/health",
        "/api/auth/config",
        "/api/auth/login",
        "/api/auth/otp/send",
        "/api/auth/otp/verify",
        "/api/auth/me",
        "/api/tenants",
        "/api/tenants/create",
        "/api/tenants/revoke",
    ):
        assert expected in route_paths, f"Missing route {expected}: {route_paths}"

    seen_uids = []

    async def downstream_spy(scope, receive, send):
        seen_uids.append(get_current_user_id())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b'{"ok":true}'})

    mw = mcp_server._MultiTenantAuthMiddleware(downstream_spy)

    # 1. Fail-closed checks when Supabase Auth env vars are NOT set
    cfg = json.loads(_run_coro(mcp_server._handle_auth_config(_make_request("/api/auth/config"))).body)
    assert cfg["auth_configured"] is False, cfg

    r_create = _run_coro(
        mcp_server._handle_create_tenant(_make_request("/api/tenants/create", "POST", body={"label": "intruder"}))
    )
    assert r_create.status_code == 503, f"Expected 503 when unconfigured, got {r_create.status_code}"

    r_list = _run_coro(mcp_server._handle_list_tenants(_make_request("/api/tenants")))
    assert r_list.status_code == 503, r_list.status_code

    # Even with zero tenants, /mcp MUST reject missing token (fail closed)
    status_unauth, _ = _call_mcp_middleware(mw, path="/mcp")
    assert status_unauth == 401, f"Expected 401 fail-closed /mcp, got {status_unauth}"

    # 2. Configure Auth-only Supabase env vars (distinct from memory DATABASE_URL)
    os.environ["SUPABASE_URL"] = "https://authonlyref.supabase.co"
    os.environ["SUPABASE_ANON_KEY"] = "anon_test_key"
    os.environ["ALLOWED_EMAILS"] = "alice@example.com,bob@example.com"
    sb_auth.clear_auth_cache()

    fake_users = {
        "sb_tok_alice": {"id": "auth-uid-alice", "email": "alice@example.com"},
        "sb_tok_bob": {"id": "auth-uid-bob", "email": "bob@example.com"},
    }
    captured_otp_bodies = []

    def fake_urlopen(req, timeout=10):
        url = req.full_url
        headers = {k.lower(): v for k, v in req.header_items()}
        body = json.loads(req.data.decode("utf-8")) if req.data else {}

        if url.endswith("/auth/v1/token?grant_type=password"):
            email = body.get("email")
            if email == "alice@example.com" and body.get("password") == "goodpass":
                return _FakeResponse(200, {"access_token": "sb_tok_alice", "user": fake_users["sb_tok_alice"]})
            raise urllib.error.HTTPError(
                url, 400, "Bad Request", {}, io.BytesIO(json.dumps({"error_description": "Invalid login"}).encode())
            )

        if "/auth/v1/otp" in url:
            captured_otp_bodies.append(body)
            return _FakeResponse(200, {})

        if url.endswith("/auth/v1/verify"):
            if body.get("email") == "bob@example.com" and body.get("token") == "654321":
                return _FakeResponse(200, {"access_token": "sb_tok_bob", "user": fake_users["sb_tok_bob"]})
            raise urllib.error.HTTPError(
                url, 401, "Unauthorized", {}, io.BytesIO(json.dumps({"msg": "Invalid OTP"}).encode())
            )

        if url.endswith("/auth/v1/user"):
            auth_h = headers.get("authorization", "")
            tok = auth_h[7:].strip() if auth_h.lower().startswith("bearer ") else ""
            if tok in fake_users:
                return _FakeResponse(200, fake_users[tok])
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(b"{}"))

        raise AssertionError(f"Unexpected URL called: {url}")

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        cfg2 = json.loads(_run_coro(mcp_server._handle_auth_config(_make_request("/api/auth/config"))).body)
        assert cfg2["auth_configured"] is True

        # Unauthenticated calls rejected with 401
        assert _run_coro(mcp_server._handle_auth_me(_make_request("/api/auth/me"))).status_code == 401
        assert _run_coro(mcp_server._handle_list_tenants(_make_request("/api/tenants"))).status_code == 401
        assert (
            _run_coro(
                mcp_server._handle_create_tenant(
                    _make_request("/api/tenants/create", "POST", body={"label": "gemini"})
                )
            ).status_code
            == 401
        )

        # Non-allowlisted email rejected with 403
        r_unlisted = _run_coro(
            mcp_server._handle_auth_login(
                _make_request("/api/auth/login", "POST", body={"email": "stranger@evil.com", "password": "x"})
            )
        )
        assert r_unlisted.status_code == 403, r_unlisted.body

        # OTP send always sets create_user=False (invite-only)
        r_otp = _run_coro(
            mcp_server._handle_auth_otp_send(
                _make_request("/api/auth/otp/send", "POST", body={"email": "bob@example.com"})
            )
        )
        assert r_otp.status_code == 200, r_otp.body
        assert captured_otp_bodies and captured_otp_bodies[-1]["create_user"] is False

        # Sign in Alice (password) and Bob (OTP)
        r_a = _run_coro(
            mcp_server._handle_auth_login(
                _make_request("/api/auth/login", "POST", body={"email": "alice@example.com", "password": "goodpass"})
            )
        )
        assert r_a.status_code == 200, r_a.body
        alice_jwt = json.loads(r_a.body)["token"]

        r_b = _run_coro(
            mcp_server._handle_auth_otp_verify(
                _make_request("/api/auth/otp/verify", "POST", body={"email": "bob@example.com", "code": "654321"})
            )
        )
        assert r_b.status_code == 200, r_b.body
        bob_jwt = json.loads(r_b.body)["token"]

        # Create MCP tokens for Alice and Bob
        r_ta = _run_coro(
            mcp_server._handle_create_tenant(
                _make_request(
                    "/api/tenants/create",
                    "POST",
                    headers={"Authorization": f"Bearer {alice_jwt}"},
                    body={"label": "gemini", "storage_mode": "local"},
                )
            )
        )
        assert r_ta.status_code == 200, r_ta.body
        alice_mcp = json.loads(r_ta.body)
        assert alice_mcp["token"].startswith("jm_")

        r_tb = _run_coro(
            mcp_server._handle_create_tenant(
                _make_request(
                    "/api/tenants/create",
                    "POST",
                    headers={"Authorization": f"Bearer {bob_jwt}"},
                    body={"label": "chatgpt", "storage_mode": "local"},
                )
            )
        )
        assert r_tb.status_code == 200, r_tb.body
        bob_mcp = json.loads(r_tb.body)

        # Ownership isolation: Alice only sees Alice's token, cannot revoke Bob's
        list_a = json.loads(
            _run_coro(
                mcp_server._handle_list_tenants(
                    _make_request("/api/tenants", headers={"Authorization": f"Bearer {alice_jwt}"})
                )
            ).body
        )["tenants"]
        assert len(list_a) == 1 and list_a[0]["token_id"] == alice_mcp["token_id"], list_a

        r_cross_revoke = _run_coro(
            mcp_server._handle_revoke_tenant(
                _make_request(
                    "/api/tenants/revoke",
                    "POST",
                    headers={"Authorization": f"Bearer {alice_jwt}"},
                    body={"token_id": bob_mcp["token_id"]},
                )
            )
        )
        assert r_cross_revoke.status_code == 404, r_cross_revoke.body

        # Valid MCP token passes auth middleware & isolates user_id; invalid fails with 401
        st_bad, _ = _call_mcp_middleware(mw, path="/mcp", query="token=jm_invalid")
        assert st_bad == 401

        st_ok, _ = _call_mcp_middleware(mw, path="/mcp", query=f"token={alice_mcp['token']}")
        assert st_ok == 200
        assert seen_uids[-1] == alice_mcp["user_id"]

        # Revoke Alice's token -> immediately blocked (401)
        r_rev = _run_coro(
            mcp_server._handle_revoke_tenant(
                _make_request(
                    "/api/tenants/revoke",
                    "POST",
                    headers={"Authorization": f"Bearer {alice_jwt}"},
                    body={"token_id": alice_mcp["token_id"]},
                )
            )
        )
        assert r_rev.status_code == 200 and json.loads(r_rev.body)["status"] == "revoked", r_rev.body
        st_revoked, _ = _call_mcp_middleware(mw, path="/mcp", query=f"token={alice_mcp['token']}")
        assert st_revoked == 401

    print("ALL_SUPABASE_AUTH_MCP_TESTS_PASSED")


if __name__ == "__main__":
    import shutil
    try:
        _run_tests()
    finally:
        sb_auth.clear_auth_cache()
        shutil.rmtree(TMP_MEM, ignore_errors=True)
