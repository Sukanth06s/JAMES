"""
core/registry.py
----------------
Lightweight canonical alias lookup beside JAMES's existing layers (no separate store).
Maps common shorthand aliases to canonical tokens and supports per-tenant aliases
persisted inside user_profiles["aliases"].
"""

from collections import OrderedDict
import threading
from typing import Iterable
from storage.db import (
    get_tenant_revision,
    get_vector_cache_key,
    load_user_profile,
    save_user_profile,
    tenant_lock,
)

_MAX_CACHED_ALIAS_TENANTS = 64
_ALIAS_CACHE_LOCK = threading.Lock()
_ALIAS_CACHE: "OrderedDict[str, tuple[int, dict[str, str]]]" = OrderedDict()

DEFAULT_ALIASES: dict[str, str] = {
    "k8s": "kubernetes",
    "kube": "kubernetes",
    "pg": "postgres",
    "postgresql": "postgres",
    "js": "javascript",
    "ts": "typescript",
    "py": "python",
    "sb": "supabase",
    "gcp": "google-cloud",
    "gh": "github",
    "ui": "frontend",
    "ux": "frontend",
    "db": "database",
    "rag": "retrieval",
}


def get_active_aliases() -> dict[str, str]:
    key = get_vector_cache_key()
    rev = get_tenant_revision(key)
    with _ALIAS_CACHE_LOCK:
        cached = _ALIAS_CACHE.get(key)
        if cached is not None and cached[0] == rev:
            _ALIAS_CACHE.move_to_end(key)
            return cached[1]

    fresh_rev = get_tenant_revision(key)
    merged = dict(DEFAULT_ALIASES)
    try:
        profile = load_user_profile() or {}
        custom = profile.get("aliases") or {}
        if isinstance(custom, dict):
            for k, v in custom.items():
                ck = str(k or "").strip().lower()
                cv = str(v or "").strip().lower()
                if ck and cv:
                    merged[ck] = cv
    except Exception:
        pass
    with _ALIAS_CACHE_LOCK:
        _ALIAS_CACHE[key] = (fresh_rev, merged)
        _ALIAS_CACHE.move_to_end(key)
        while len(_ALIAS_CACHE) > _MAX_CACHED_ALIAS_TENANTS:
            _ALIAS_CACHE.popitem(last=False)
    return merged


def canonicalize_term(term: str, aliases: dict[str, str] | None = None) -> str:
    clean = str(term or "").strip().lower()
    if not clean:
        return ""
    table = aliases if aliases is not None else DEFAULT_ALIASES
    return table.get(clean, clean)


def canonicalize_tokens(
    items: Iterable[str] | None,
    use_profile: bool = False,
    aliases: dict[str, str] | None = None,
) -> set[str]:
    table = aliases if aliases is not None else (get_active_aliases() if use_profile else DEFAULT_ALIASES)
    out: set[str] = set()
    for item in (items or []):
        clean = str(item or "").strip().lower()
        if not clean:
            continue
        out.add(canonicalize_term(clean, table))
        for part in clean.replace("-", " ").replace("_", " ").split():
            if part:
                out.add(canonicalize_term(part, table))
    return out


def register_alias(alias: str, canonical: str) -> dict[str, str]:
    clean_a = str(alias or "").strip().lower()
    clean_c = str(canonical or "").strip().lower()
    if not clean_a or not clean_c:
        raise ValueError("Both alias and canonical term must be non-empty.")
    with tenant_lock():
        profile = load_user_profile()
        aliases = profile.setdefault("aliases", {})
        if not isinstance(aliases, dict):
            aliases = {}
            profile["aliases"] = aliases
        aliases[clean_a] = clean_c
        save_user_profile(profile)
        return dict(aliases)
