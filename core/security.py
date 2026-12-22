"""
core/security.py
----------------
Shared secret, credential, and sensitive-identifier guard used across MCP tools,
REST endpoints, and decision logbook sanitization.
"""

import re

# Matches OpenAI/Anthropic (sk-/sk-proj-/sk-ant-), GitHub (ghp_/gho_/github_pat_),
# Slack (xoxb-/xoxp-/xoxa-/xoxr-/xoxs-), Google (AIza), Supabase (sb_secret_),
# AWS (AKIA), bearer tokens / JWTs, password assignments, SSNs, and DB URLs with credentials.
SENSITIVE_RE = re.compile(
    r"("
    r"\bsk-(?:proj-|ant-)?[a-zA-Z0-9_-]{20,}\b"
    r"|\bgh[pousr]_[a-zA-Z0-9_]{20,}\b"
    r"|\bgithub_pat_[a-zA-Z0-9_]{20,}\b"
    r"|\bxox[baprs]-[a-zA-Z0-9-]{16,}\b"
    r"|\bAIza[0-9A-Za-z\-_]{20,}\b"
    r"|\bsb_secret_[0-9A-Za-z\-_]{16,}\b"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\beyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\b"
    r"|\bBearer\s+[a-zA-Z0-9._\-]{20,}\b"
    r"|\bpostgres(?:ql)?://[^:\s]+:[^@\s]+@[^\s]+"
    r"|\bredis://[^:\s]*:[^@\s]+@[^\s]+"
    r"|\b(?:password|passwd|secret|api_key)\s*[:=]\s*['\"]?[^\s'\"]{6,}"
    r"|\b\d{3}-\d{2}-\d{4}\b"
    r")",
    re.IGNORECASE,
)

_CARD_CANDIDATE_RE = re.compile(r"\b(?:\d[ -]*?){13,16}\b")


def _passes_luhn(digits: str) -> bool:
    """Return True if a 13-16 digit string passes the Luhn payment-card checksum."""
    if not digits.isdigit() or not (13 <= len(digits) <= 16):
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return (total % 10) == 0


def _contains_card_number(text: str) -> bool:
    for m in _CARD_CANDIDATE_RE.finditer(text):
        digits = re.sub(r"[ -]", "", m.group(0))
        if _passes_luhn(digits):
            return True
    return False


def _redact_card_numbers(text: str) -> str:
    def _repl(m: re.Match) -> str:
        digits = re.sub(r"[ -]", "", m.group(0))
        return "[REDACTED]" if _passes_luhn(digits) else m.group(0)
    return _CARD_CANDIDATE_RE.sub(_repl, text)


def has_sensitive_data(text: str | None) -> bool:
    """Return True if text appears to contain API keys, JWTs, DB credentials, SSNs, or Luhn-valid card numbers."""
    if not text:
        return False
    s = str(text)
    return bool(SENSITIVE_RE.search(s) or _contains_card_number(s))


def redact_sensitive_text(text: str | None, max_len: int | None = None) -> str:
    """Replace sensitive tokens/credentials/cards with [REDACTED] and optionally bound length."""
    if not text:
        return ""
    cleaned = _redact_card_numbers(SENSITIVE_RE.sub("[REDACTED]", str(text)))
    if max_len is not None and max_len > 0 and len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned
