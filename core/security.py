"""
core/security.py
----------------
Shared secret, credential, and sensitive-identifier guard used across MCP tools,
REST endpoints, and decision logbook sanitization.
"""

import re

# Matches OpenAI (sk-/sk-proj-), GitHub (ghp_/gho_/github_pat_), Google (AIza),
# Supabase (sb_secret_/sbp_), AWS (AKIA), bearer JWTs (eyJ...), SSNs, formatted
# payment card numbers, and PostgreSQL/Redis connection strings with credentials.
SENSITIVE_RE = re.compile(
    r"("
    r"\bsk-(?:proj-)?[a-zA-Z0-9_-]{20,}\b"
    r"|\bgh[pousr]_[a-zA-Z0-9_]{20,}\b"
    r"|\bgithub_pat_[a-zA-Z0-9_]{20,}\b"
    r"|\bAIza[0-9A-Za-z\-_]{20,}\b"
    r"|\bsb_secret_[0-9A-Za-z\-_]{16,}\b"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\beyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\b"
    r"|\bpostgres(?:ql)?://[^:\s]+:[^@\s]+@[^\s]+"
    r"|\b\d{3}-\d{2}-\d{4}\b"
    r"|\b(?:\d[ -]*?){13,16}\b"
    r")"
)


def has_sensitive_data(text: str | None) -> bool:
    """Return True if text appears to contain API keys, JWTs, DB credentials, SSNs, or card numbers."""
    if not text:
        return False
    return bool(SENSITIVE_RE.search(str(text)))


def redact_sensitive_text(text: str | None, max_len: int | None = None) -> str:
    """Replace sensitive tokens/credentials with [REDACTED] and optionally bound length."""
    if not text:
        return ""
    cleaned = SENSITIVE_RE.sub("[REDACTED]", str(text))
    if max_len is not None and max_len > 0 and len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned
