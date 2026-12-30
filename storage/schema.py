def empty_observation():
    return {
        "id": "",
        "text": "",
        "timestamp": "",
        "topics": [],
        "entities": [],
        "intent": "",
        "metadata": {}
    }


def empty_episode():
    return {
        "episode_id": "",
        "title": "",
        "status": "",
        "topics": [],
        "participants": [],
        "related_observations": [],
        "created_at": "",
        "last_updated": "",
        "metadata": {}
    }


def empty_user_model() -> dict:
    """Structured cross-project User Model (Letta Core + LangMem Profile + PRIME + LoGo)."""
    return {
        "identity": {
            "name": "",
            "role": "",
            "location": "",
            "expertise_domains": {},
        },
        "long_term_goals": [],
        "interests": [],
        "relationships": [],
        "global_rules": [],
        "implicit_hypotheses": [],
        "core_dossier_cache": "",
        "last_consolidated_at": "",
        "dirty_turns": 0,
    }


def normalize_user_model(raw: dict | None) -> dict:
    """Return a complete normalized user_model dict without mutating caller defaults."""
    base = empty_user_model()
    if not isinstance(raw, dict):
        return base
    raw_ident = raw.get("identity") if isinstance(raw.get("identity"), dict) else {}
    base["identity"] = {
        "name": str(raw_ident.get("name") or "").strip(),
        "role": str(raw_ident.get("role") or "").strip(),
        "location": str(raw_ident.get("location") or "").strip(),
        "expertise_domains": dict(raw_ident.get("expertise_domains") or {}) if isinstance(raw_ident.get("expertise_domains"), dict) else {},
    }
    for key in ("long_term_goals", "interests", "relationships", "global_rules", "implicit_hypotheses"):
        val = raw.get(key)
        base[key] = [dict(x) if isinstance(x, dict) else x for x in val] if isinstance(val, list) else []
    base["core_dossier_cache"] = str(raw.get("core_dossier_cache") or "")
    base["last_consolidated_at"] = str(raw.get("last_consolidated_at") or "")
    try:
        base["dirty_turns"] = max(0, int(raw.get("dirty_turns") or 0))
    except (TypeError, ValueError):
        base["dirty_turns"] = 0
    return base


def empty_user_profile() -> dict:
    """Canonical top-level user_profile payload shared across JSON and PostgreSQL."""
    return {
        "name": "",
        "interests": [],
        "goals": [],
        "preferences": [],
        "important_people": [],
        "facts": [],
        "aliases": {},
        "user_model": empty_user_model(),
    }
