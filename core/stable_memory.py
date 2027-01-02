"""
core/stable_memory.py
---------------------
Layer 3: Dual-Horizon User Model & Evidence-Gated Stable Memory
(Letta Core Dossier + LangMem Structured Profile + Mem0 AUDN + Graphiti Bi-Temporal + LoGo Corroboration).

Key Architectural Boundary:
- Episodes (ep_*) own project tasks, deadlines, budgets, temporary availability,
  momentary work ("soldering right now"), and project-scoped specs ("1080p", "30fps").
- Stable User Memory / User Model owns durable CROSS-PROJECT traits of the USER:
  1. Identity (`name`, `role`, `location`, `expertise_domains`)
  2. Long-Term Goals (`long_term_goals[]`, bi-temporal valid_from / invalid_at)
  3. Interests & Domain Affinities (`interests[]`, evidence-weighted across sessions)
  4. People & Relationships (`relationships[]`, typed collaborator/friend/mentor edges)
  5. Global Rules & Standing Preferences (`global_rules[]`, cross-project rules)
  6. Implicit Hypotheses (`implicit_hypotheses[]`, LoGo/PersonaMem staging buffer requiring
     >= 2 independent observations/sessions before promoting into settled traits)

Zero extra LLM calls on the live /chat hot path; deeper cross-episode synthesis runs
asynchronously via core/user_consolidator.py.
"""

from collections import OrderedDict
import hashlib
import math
import re
from threading import RLock
from typing import Any

import numpy as np

from core.attributes import infer_observation_attribute
from core.embeddings import embed_text, embed_texts_batch
from core.observation import is_observation_eligible, is_observation_expired
from core.registry import canonicalize_tokens, get_active_aliases
from core.retrieval import is_inquiry_intent, tokenize
from core.security import has_sensitive_data
from core.utils import get_current_time
from storage.db import (
    get_tenant_revision,
    get_vector_cache_key,
    load_user_profile,
    save_user_profile,
    tenant_lock,
)
from storage.schema import normalize_user_model

# ── Numeric spec unit parser & compact scope helpers ──

_SPEC_VALUE_TOKEN_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(k|p|hz|khz|mhz|ghz|fps|ms|s|sec|min|hr|hrs|h|m|cm|mm|km|kb|mb|gb|tb|usd|eur|inr|rs|v|a|w|mah|%|x)?\b",
    re.IGNORECASE,
)

_PROJECT_SPEC_UNITS = {
    "k", "p", "hz", "khz", "mhz", "ghz", "fps", "ms", "sec", "min", "hr",
    "hrs", "kb", "mb", "gb", "tb", "usd", "eur", "inr", "rs", "mah",
    "mm", "cm", "km", "v", "w", "%",
}

_EXPLICIT_REMEMBER_PHRASES = (
    "remember that", "always remember", "always use", "prefer", "preference",
    "my goal is", "my long term goal", "my long-term goal", "don't forget",
    "dont forget", "i always", "i never", "call me", "my name is",
    "i am based in", "i live in", "i work as", "my timezone is",
)
_PURE_IDENTITY_PREFIXES = ("my name is ", "call me ", "i am based in ", "i live in ", "i work as ")

_NEGATION_DELETE_PHRASES = (
    "no longer", "stopped using", "stop using", "don't use", "do not use",
    "dont use", "quit using", "removed from", "switched off", "never use",
    "don't prefer", "do not prefer", "no more", "not using",
)
_NEGATION_DELETE_WORDS = {"dropped"}

_MIXED_PROJECT_WORDS = {
    "working", "building", "started", "wiring", "soldering", "debugging",
    "project", "team", "teammate", "friend", "goal", "prefer", "deadline",
}
_MOMENTARY_PHRASES = (
    "right now", "at the moment", "going to start", "just started",
    "today we", "this week we", "for now", "for a while", "out of station",
    "on leave", "back in town", "approved at", "set to", "changed the",
)
_MOMENTARY_WORDS = {"deadline", "extended", "soldering", "perfboard", "budget", "kickoff", "assign", "assigns"}
_GLOBAL_SCOPE_PHRASES = ("always", "globally", "in general", "across all", "all my projects", "every project", "as a rule", "concise", "brief", "direct")
_EXPLICIT_REPLACE_PHRASES = ("instead of", "rather than")
_EXPLICIT_REPLACE_WORDS = {"switched", "changed", "replaced", "migrated", "updated", "not"}
_CLARIFICATION_PREFIXES = ("i meant", "i mean", "sorry i meant", "no i meant", "yes for", "for my")
_WITH_COLLAB_MARKERS = ("me and ", "together with ", "along with ", "paired with ", "working with ", "helping ")

_VALID_CATEGORIES = {"preference", "goal", "fact", "person", "interest", "decision"}
_DURABLE_GLOBAL_INTENTS = {"preference", "goal", "decision", "interest"}

_PROJECT_ONLY_ATTRIBUTES = {
    "deadline", "budget", "availability", "schedule", "team",
    "resolution", "framerate", "fps", "transfer", "sensor", "hardware", "tasks",
}

_GENERIC_STOP_TOPICS = {
    "general", "chat", "query", "question", "help", "task", "update", "status",
    "fact", "statement", "clarification", "memory", "conversation", "misc", "promo",
    "identity", "personal", "profile", "communication", "style", "user model", "user",
    "love", "hope", "kindness", "happiness", "fun", "time", "memories", "event", "events",
    "support", "encouragement", "motivation", "gratitude", "challenges", "friends", "family",
    "roots", "sentiment", "congratulations", "relaxation", "research", "career",
}

_THIRD_PARTY_SPEAKER_RE = re.compile(
    r"^(?:\[[^\]]+\]\s*)?([A-Z][a-zA-Z'-]{1,20}(?:\s+[A-Z0-9][a-zA-Z0-9'-]{0,15})?):\s+\S"
)
_SELF_OR_LABEL_PREFIXES = {
    "user", "me", "i", "you", "james", "assistant", "system",
    "note", "notes", "status", "budget", "deadline", "update", "updated",
    "changed", "fixed", "always", "never", "remember", "important", "warning",
    "error", "step", "tip", "fyi", "btw", "ps", "question", "answer",
    "project", "rule", "preference", "goal", "fact", "summary",
    "reminder", "task", "todo", "context",
}


def _is_third_party_dialogue_turn(text: str) -> bool:
    """True when text is formatted as another speaker's transcript line (e.g. 'Caroline: ...')."""
    m = _THIRD_PARTY_SPEAKER_RE.match((text or "").strip())
    if not m:
        return False
    speaker = m.group(1).strip().lower()
    words = speaker.split()
    if speaker in _SELF_OR_LABEL_PREFIXES or (words and words[0] in _SELF_OR_LABEL_PREFIXES):
        return False
    return True

_GENERIC_NON_PERSON_NAMES = {
    "me", "you", "user", "assistant", "james", "it", "this", "that", "them", "they",
    "we", "he", "she", "the", "a", "an", "my", "our", "your", "their", "some",
    "friend", "teammate", "teammates", "colleague", "mentor", "team", "robot", "robots",
    "camera", "cameras", "system", "project", "something", "someone",
    "python", "react", "fastapi", "opencv", "arduino", "lidar", "ros", "ros2", "docker",
    "postgres", "postgresql", "sqlite", "mysql", "sql", "gemini", "groq", "ollama",
    "claude", "chatgpt", "linux", "windows", "motor", "motors", "sensor", "sensors",
    "board", "code", "hardware", "software", "backend", "frontend", "ai", "ml",
}

_RELATION_RANK = {
    "family": 5, "brother": 5, "sister": 5, "partner": 5,
    "best friend": 4, "close friend": 4, "friend": 4,
    "mentor": 4, "advisor": 4, "manager": 3, "boss": 3,
    "teammate": 3, "team mate": 3, "lab partner": 3,
    "colleague": 2, "coworker": 2, "classmate": 2, "roommate": 2,
    "collaborator": 1, "contact": 0,
}

_MAX_ACTIVE_STABLE_ITEMS = 120
_MAX_HISTORY_STABLE_ITEMS = 200
_MAX_CACHED_TENANTS = 64

_NOOP_SIM_THRESHOLD = 0.88
_UPDATE_SIM_THRESHOLD = 0.72
_IMPLICIT_PROMOTE_THRESHOLD = 2

_STABLE_VEC_LOCK = RLock()
# cache_key -> (tenant_rev, signature_hash, id_to_idx, matrix)
_STABLE_VEC_CACHE: "OrderedDict[str, tuple[int, str, dict[str, int], np.ndarray]]" = OrderedDict()


# ── ID & Vector Cache Helpers ────────────────────────────────────────────────

def _make_item_id(category: str, attribute: str, entities: list[str], text: str) -> str:
    ent_key = ",".join(sorted({e.strip().lower() for e in (entities or []) if str(e).strip()}))
    basis = f"{category}:{attribute}:{ent_key}" if (attribute and ent_key) else f"{category}:{text.strip().lower()[:80]}"
    return "sm_" + hashlib.sha1(basis.encode("utf-8")).hexdigest()[:10]


def _make_model_entry_id(prefix: str, key: str) -> str:
    return f"{prefix}_" + hashlib.sha1(key.strip().lower().encode("utf-8")).hexdigest()[:10]


def _make_versioned_id(base_id: str, now: str, text: str) -> str:
    digest = hashlib.sha1(f"{base_id}:{now}:{text[:40]}".encode("utf-8")).hexdigest()[:10]
    return f"sm_{digest}"


def _item_repr(item: dict) -> str:
    txt = str(item.get("text") or "").strip()
    ents = " ".join(str(e).strip() for e in (item.get("entities") or []) if str(e).strip())
    return f"{txt} {ents}".strip()


def invalidate_stable_vector_cache() -> None:
    key = get_vector_cache_key()
    with _STABLE_VEC_LOCK:
        _STABLE_VEC_CACHE.pop(key, None)


def _invalidate_stable_vector_cache() -> None:
    invalidate_stable_vector_cache()


def _get_stable_matrix(items: list[dict]) -> tuple[dict[str, int], np.ndarray]:
    """Return cached contiguous (N, D) float32 matrix for stable memory items."""
    if not items:
        return {}, np.empty((0, 0), dtype=np.float32)

    key = get_vector_cache_key()
    rev = get_tenant_revision(key)
    reps = [(str(it.get("id") or ""), _item_repr(it)) for it in items if it.get("id") and _item_repr(it)]
    if not reps:
        return {}, np.empty((0, 0), dtype=np.float32)

    sig = hashlib.sha1("|".join(f"{iid}:{r}" for iid, r in reps).encode("utf-8")).hexdigest()[:16]
    with _STABLE_VEC_LOCK:
        cached = _STABLE_VEC_CACHE.get(key)
        if cached is not None and cached[0] == rev and cached[1] == sig:
            _STABLE_VEC_CACHE.move_to_end(key)
            return cached[2], cached[3]

    vecs = embed_texts_batch([r for _, r in reps])
    valid_ids: list[str] = []
    rows: list[np.ndarray] = []
    for (iid, _), vec in zip(reps, vecs):
        if vec is not None:
            valid_ids.append(iid)
            rows.append(np.asarray(vec, dtype=np.float32).ravel())

    if not rows:
        return {}, np.empty((0, 0), dtype=np.float32)

    matrix = np.vstack(rows).astype(np.float32, copy=False)
    id_to_idx = {iid: idx for idx, iid in enumerate(valid_ids)}

    with _STABLE_VEC_LOCK:
        _STABLE_VEC_CACHE[key] = (rev, sig, id_to_idx, matrix)
        _STABLE_VEC_CACHE.move_to_end(key)
        while len(_STABLE_VEC_CACHE) > _MAX_CACHED_TENANTS:
            _STABLE_VEC_CACHE.popitem(last=False)
    return id_to_idx, matrix


def _score_neighbors(query_vec, items: list[dict]) -> dict[str, float]:
    """Compute calibrated cosine similarity against stable items in one BLAS matmul."""
    if query_vec is None or not items:
        return {}
    id_to_idx, matrix = _get_stable_matrix(items)
    if matrix.size == 0:
        return {}
    q = np.asarray(query_vec, dtype=np.float32).ravel()
    if matrix.shape[1] != q.shape[0]:
        return {}
    raw = matrix @ q
    sims = np.clip((raw - 0.50) / 0.50, 0.0, 1.0)
    return {iid: float(sims[idx]) for iid, idx in id_to_idx.items()}


# ── Scope & Gate Classifiers ─────────────────────────────────────────────────

# ── Scope & Gate Classifiers ─────────────────────────────────────────────────

def _word_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def _has_phrase_or_word(text: str, phrases: tuple[str, ...], words: set[str] | None = None) -> bool:
    low = (text or "").lower()
    if any(p in low for p in phrases):
        return True
    if words:
        wset = set(_word_tokens(low))
        if wset & words:
            return True
    return False


def _has_explicit_remember(text: str) -> bool:
    return _has_phrase_or_word(text, _EXPLICIT_REMEMBER_PHRASES)


def _has_global_scope_cue(text: str) -> bool:
    return _has_phrase_or_word(text, _GLOBAL_SCOPE_PHRASES)


def _has_project_spec_unit(text: str) -> bool:
    return any((unit or "").lower() in _PROJECT_SPEC_UNITS for _, unit in _SPEC_VALUE_TOKEN_RE.findall(text or ""))


def _is_momentary_or_task(text: str) -> bool:
    low = (text or "").lower()
    words = _word_tokens(low)
    wset = set(words)
    if _has_phrase_or_word(low, _MOMENTARY_PHRASES, _MOMENTARY_WORDS):
        return True
    if "currently" in words:
        idx = words.index("currently")
        if idx + 1 < len(words) and words[idx + 1].endswith("ing"):
            return True
    for idx, w in enumerate(words):
        if w == "task" and idx + 1 < len(words) and words[idx + 1].isdigit():
            return True
        if w.startswith("task") and w[4:].isdigit():
            return True
    return False


def _strip_intro_salutation(text: str) -> str:
    s = (text or "").strip()
    low = s.lower()
    for p in ("hi ", "hi,", "hello ", "hello,", "hey ", "hey,"):
        if low.startswith(p):
            s = s[len(p):].lstrip(" ,!")
            break
    return s


def is_pure_user_model_statement(text: str, user_signals: list[dict] | None = None) -> bool:
    """Return True only when a turn is strictly a personal identity intro without mixed project clauses."""
    clean = (text or "").strip()
    if not clean:
        return False
    if (set(_word_tokens(clean)) & _MIXED_PROJECT_WORDS) or _is_momentary_or_task(clean) or _has_project_spec_unit(clean):
        return False
    stripped_low = _strip_intro_salutation(clean).lower()
    starts_identity = any(stripped_low.startswith(p) for p in _PURE_IDENTITY_PREFIXES)
    has_identity_phrase = any(p.strip() in stripped_low for p in _PURE_IDENTITY_PREFIXES)
    if starts_identity and len(clean.split()) <= 12:
        return True
    if user_signals and all(str(s.get("dimension") or "") == "identity" for s in user_signals):
        if len(clean.split()) <= 12 and has_identity_phrase:
            return True
    return False


def _is_project_scoped_statement(
    raw_text: str,
    text: str,
    attr: str,
    intent: str,
    user_signals: list[dict] | None = None,
) -> bool:
    """Reject project specs, deadlines, budgets, availability, and momentary tasks from User Model."""
    if user_signals and all(str(s.get("scope") or "global").strip().lower() == "project" for s in user_signals):
        return True
    combined = f"{raw_text or ''} {text or ''}".strip()
    attr_low = (attr or "").strip().lower()
    has_global_cue = _has_global_scope_cue(combined)

    # Momentary tasks / team assignments / deadlines / temporary availability always belong to Episodes
    if _is_momentary_or_task(combined) and not has_global_cue:
        return True
    if attr_low in _PROJECT_ONLY_ATTRIBUTES and not has_global_cue:
        return True

    # Project hardware/budget specs (1080p, 4k, 30fps, 60fps, 50000 USD) stay inside Episodes
    if _has_project_spec_unit(combined) and not has_global_cue:
        return True

    # If caller/LLM explicitly supplied global cross-project user_signals and passed above guards, allow it
    if user_signals:
        return False

    # Unscoped statement / building / update / debugging should NOT dump straight into User Model
    if (intent or "").lower() not in _DURABLE_GLOBAL_INTENTS and not _has_explicit_remember(raw_text or ""):
        return True
    return False


def _classify_category(obs: dict, explicit_category: str = "", user_signals: list[dict] | None = None) -> str:
    if explicit_category in _VALID_CATEGORIES:
        return explicit_category
    if user_signals:
        dim = str(user_signals[0].get("dimension") or "").strip().lower()
        dim_map = {
            "goal": "goal",
            "interest": "interest",
            "relationship": "person",
            "global_rule": "preference",
            "identity": "fact",
        }
        if dim in dim_map:
            return dim_map[dim]
    intent = str(obs.get("intent") or "").strip().lower()
    if intent in {"preference", "goal", "decision", "interest"}:
        return intent
    return "fact"


def _is_negation_or_delete(text: str, explicit_action: str = "") -> bool:
    if (explicit_action or "").strip().lower() == "delete":
        return True
    return _has_phrase_or_word(text, _NEGATION_DELETE_PHRASES, _NEGATION_DELETE_WORDS)


def _extract_transition_old_term(text: str) -> str:
    low_l = (text or "").strip().lower()
    for verb in ("switched from ", "migrated from ", "moved from ", "changed from ", "replaced from ", "upgraded from "):
        pos = low_l.find(verb)
        if pos == -1:
            continue
        after = (text or "").strip()[pos + len(verb) :]
        end = min((i for i in (after.lower().find(" to "), after.lower().find(" with ")) if i != -1), default=-1)
        if end > 1:
            return after[:end].strip(" .,;:").lower()[:40]
    return ""


def _extract_value_tokens(text: str) -> set[str]:
    return {f"{num}{(unit or '').lower()}" for num, unit in _SPEC_VALUE_TOKEN_RE.findall(text or "")}


def _has_value_or_state_contradiction(
    new_text: str,
    raw_text: str,
    old_text: str,
    obs_intent: str = "",
    hint_action: str = "",
    old_term: str = "",
) -> bool:
    if old_term or obs_intent == "update" or hint_action == "update":
        return True
    if _has_phrase_or_word(raw_text, _EXPLICIT_REPLACE_PHRASES, _EXPLICIT_REPLACE_WORDS):
        return True
    new_vals = _extract_value_tokens(f"{raw_text} {new_text}")
    old_vals = _extract_value_tokens(old_text)
    return bool(new_vals != old_vals and (new_vals or old_vals))


def _is_expired_item(item: dict) -> bool:
    vu = item.get("valid_until")
    return is_observation_expired({"metadata": {"valid_until": vu}}) if vu else False


# ── Core Dossier & Profile Summary Sync ──────────────────────────────────────

def compile_core_dossier(profile: dict) -> str:
    """Compile a compact ~150-token Tier-1 User Model block (Letta Human Block pattern)."""
    um = normalize_user_model(profile.get("user_model"))
    ident = um["identity"]
    lines: list[str] = []

    id_parts: list[str] = []
    if ident.get("name"):
        id_parts.append(f"Name: {ident['name']}")
    if ident.get("role"):
        id_parts.append(f"Role: {ident['role']}")
    if ident.get("location"):
        id_parts.append(f"Based in: {ident['location']}")
    if id_parts:
        lines.append("Identity: " + " | ".join(id_parts))

    skills = [
        f"{k} ({v.get('level', 'familiar')})" if isinstance(v, dict) else str(k)
        for k, v in (ident.get("expertise_domains") or {}).items()
    ][:4]
    if skills:
        lines.append("Strengths: " + ", ".join(skills))

    goals = [g for g in um["long_term_goals"] if isinstance(g, dict) and g.get("status", "active") == "active"]
    goals.sort(key=lambda g: (bool(g.get("pinned")), float(g.get("confidence") or 0.8)), reverse=True)
    if goals:
        lines.append("Long-Term Goals: " + "; ".join(str(g.get("text") or "").strip() for g in goals[:3] if g.get("text")))

    interests = [i for i in um["interests"] if isinstance(i, dict) and i.get("status", "active") == "active"]
    interests.sort(key=lambda i: (bool(i.get("pinned")), float(i.get("affinity") or 0.5)), reverse=True)
    if interests:
        lines.append("Interests: " + ", ".join(str(i.get("topic") or "").strip() for i in interests[:5] if i.get("topic")))

    rules = [r for r in um["global_rules"] if isinstance(r, dict) and r.get("status", "active") == "active"]
    rules.sort(key=lambda r: (bool(r.get("pinned")), float(r.get("confidence") or 0.8)), reverse=True)
    if rules:
        lines.append("Response & Tool Preferences: " + "; ".join(str(r.get("text") or "").strip() for r in rules[:4] if r.get("text")))

    dossier = "\n".join(lines).strip()
    if len(dossier) > 950:
        dossier = dossier[:947].rstrip() + "..."
    return dossier


def _rebuild_summary_lists(profile: dict) -> None:
    """Keep top-level user_profiles arrays + core_dossier_cache cleanly aligned with User Model."""
    um = normalize_user_model(profile.get("user_model"))
    profile["user_model"] = um

    if um["identity"].get("name"):
        profile["name"] = um["identity"]["name"]
    elif profile.get("name"):
        um["identity"]["name"] = str(profile["name"]).strip()

    facts = [
        f for f in (profile.get("facts") or [])
        if isinstance(f, dict) and f.get("status", "active") == "active"
    ]

    prefs: list[str] = []
    goals: list[str] = []
    interests: list[str] = []
    people: list[str] = []

    def _add_unique(lst: list[str], val: str) -> None:
        v = (val or "").strip()
        if v and v not in lst:
            lst.append(v)

    for g in um["long_term_goals"]:
        if isinstance(g, dict) and g.get("status", "active") == "active":
            _add_unique(goals, str(g.get("text") or ""))
    for intr in um["interests"]:
        if isinstance(intr, dict) and intr.get("status", "active") == "active":
            _add_unique(interests, str(intr.get("topic") or ""))
    for rel in um["relationships"]:
        if isinstance(rel, dict) and rel.get("status", "active") == "active":
            _add_unique(people, str(rel.get("person") or ""))
    for rule in um["global_rules"]:
        if isinstance(rule, dict) and rule.get("status", "active") == "active":
            _add_unique(prefs, str(rule.get("text") or ""))

    for item in facts:
        cat = item.get("category", "fact")
        txt = str(item.get("text") or "")
        if cat in {"preference", "decision"}:
            _add_unique(prefs, txt)
        elif cat == "goal":
            _add_unique(goals, txt)
        elif cat == "interest":
            _add_unique(interests, txt)
        elif cat == "person":
            for ent in (item.get("entities") or []):
                _add_unique(people, str(ent))

    profile["preferences"] = prefs[:40]
    profile["goals"] = goals[:40]
    profile["interests"] = interests[:40]
    profile["important_people"] = people[:40]
    um["core_dossier_cache"] = compile_core_dossier(profile)


def _retention_score(item: dict) -> float:
    conf = float(item.get("confidence") or 0.7)
    confs = max(1, int(item.get("confirmations") or 1))
    accesses = max(0, int(item.get("access_count") or 0))
    reinforcement = 1.0 + 0.35 * math.log1p(confs + accesses)
    ts = str(item.get("last_accessed_at") or item.get("updated_at") or "")
    recency = 1.0
    if ts:
        try:
            from datetime import datetime
            dt = datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S")
            age_days = max(0.0, (datetime.now() - dt).total_seconds() / 86400.0)
            recency = 1.0 / (1.0 + (age_days / 90.0))
        except ValueError:
            pass
    return conf * reinforcement * recency


def _enforce_retention_caps(profile: dict, now: str) -> int:
    facts = [f for f in (profile.get("facts") or []) if isinstance(f, dict)]
    active = [f for f in facts if f.get("status", "active") == "active"]
    history = [f for f in facts if f.get("status", "active") != "active"]
    archived_count = 0

    if len(active) > _MAX_ACTIVE_STABLE_ITEMS:
        pinned = [f for f in active if f.get("pinned")]
        unpinned = [f for f in active if not f.get("pinned")]
        keep_budget = max(0, _MAX_ACTIVE_STABLE_ITEMS - len(pinned))
        unpinned.sort(key=_retention_score, reverse=True)
        kept = unpinned[:keep_budget]
        for item in unpinned[keep_budget:]:
            item["status"] = "archived"
            item["invalid_at"] = now
            item["updated_at"] = now
            item["last_audn_action"] = "ARCHIVE"
            item["last_audn_reason"] = f"Soft-archived under active cap ({_MAX_ACTIVE_STABLE_ITEMS})."
            history.append(item)
            archived_count += 1
        active = pinned + kept

    if len(history) > _MAX_HISTORY_STABLE_ITEMS:
        history.sort(key=lambda x: str(x.get("invalid_at") or x.get("updated_at") or ""), reverse=True)
        history = history[:_MAX_HISTORY_STABLE_ITEMS]

    profile["facts"] = active + history
    return archived_count


# ── Structured User Model Updaters (In-Place + Bi-Temporal) ──────────────────

def _upsert_fact_mirror(
    profile: dict,
    *,
    category: str,
    text: str,
    attribute: str,
    entities: list[str],
    topics: list[str],
    obs_id: str,
    episode_id: str | None,
    evidence_tier: str,
    now: str,
    pinned: bool = False,
    confidence: float = 0.9,
    action_label: str = "ADD",
    reason_label: str = "",
    relation_type: str = "",
) -> dict:
    """Keep profile['facts'] cleanly synchronized with User Model records for search & graph projection."""
    facts = profile.setdefault("facts", [])
    cand_id = (
        _make_model_entry_id("ident", attribute)
        if str(attribute or "").startswith("identity:")
        else _make_item_id(category, attribute, entities, text)
    )
    norm_new = text.strip().lower()

    existing = next(
        (
            f for f in facts
            if isinstance(f, dict) and f.get("status", "active") == "active"
            and (f.get("id") == cand_id or str(f.get("text") or "").strip().lower() == norm_new)
        ),
        None,
    )
    if existing is not None:
        srcs = list(existing.get("source_obs_ids") or [])
        if obs_id and obs_id not in srcs:
            srcs.append(obs_id)
        if text != str(existing.get("text") or "") and (
            str(attribute or "").startswith("identity:")
            or category == "person"
            or len(text) >= len(str(existing.get("text") or ""))
        ):
            hist = list(existing.get("history") or [])
            hist.append({"text": existing.get("text", ""), "replaced_at": now, "version": int(existing.get("version") or 1)})
            existing["history"] = hist[-5:]
            existing["text"] = text
            existing["version"] = int(existing.get("version") or 1) + 1
        existing["source_obs_ids"] = srcs
        existing["entities"] = list(dict.fromkeys(list(existing.get("entities") or []) + entities))
        existing["topics"] = list(dict.fromkeys(list(existing.get("topics") or []) + topics))
        if episode_id:
            existing["episode_id"] = episode_id
        if relation_type:
            existing["relation_type"] = relation_type
        existing["confirmations"] = int(existing.get("confirmations") or 1) + 1
        existing["confidence"] = round(max(float(existing.get("confidence") or 0.8), confidence), 3)
        existing["pinned"] = bool(existing.get("pinned") or pinned)
        existing["updated_at"] = now
        existing["last_audn_action"] = "UPDATE"
        existing["last_audn_reason"] = reason_label or f"Refined {category} in User Model."
        return existing

    final_id = cand_id if not any(isinstance(f, dict) and f.get("id") == cand_id for f in facts) else _make_versioned_id(cand_id, now, text)
    item = {
        "id": final_id,
        "category": category,
        "text": text,
        "attribute": attribute,
        "relation_type": relation_type,
        "scope": "global",
        "entities": entities,
        "topics": topics,
        "source_obs_ids": [obs_id] if obs_id else [],
        "episode_id": episode_id,
        "confirmations": 1,
        "confidence": round(min(1.0, confidence), 3),
        "evidence_tier": evidence_tier,
        "status": "active",
        "pinned": bool(pinned),
        "valid_from": now,
        "valid_until": None,
        "invalid_at": None,
        "superseded_by": None,
        "supersedes": [],
        "version": 1,
        "history": [],
        "created_at": now,
        "updated_at": now,
        "last_accessed_at": None,
        "access_count": 0,
        "last_audn_action": action_label,
        "last_audn_reason": reason_label or f"Added {category} to User Model.",
    }
    facts.append(item)
    return item


def _apply_identity_signal(um: dict, profile: dict, target: str, value: str, now: str) -> bool:
    val = (value or "").strip()
    if not val or has_sensitive_data(val):
        return False
    ident = um.setdefault("identity", {"name": "", "role": "", "location": "", "expertise_domains": {}})
    tgt = (target or "").strip().lower()
    if tgt == "name" and val.lower() not in _GENERIC_NON_PERSON_NAMES:
        ident["name"] = val
        profile["name"] = val
        return True
    if tgt == "role":
        ident["role"] = val
        return True
    if tgt == "location":
        ident["location"] = val
        return True
    if tgt in {"skill", "expertise", "domain"}:
        domains = ident.setdefault("expertise_domains", {})
        key = val.lower()
        cur = domains.get(key) if isinstance(domains.get(key), dict) else {}
        domains[key] = {
            "level": cur.get("level") or "hands_on",
            "confidence": round(min(1.0, float(cur.get("confidence") or 0.75) + 0.1), 3),
            "evidence_episodes": list(cur.get("evidence_episodes") or []),
            "updated_at": now,
        }
        return True
    return False


def _apply_relationship_signal(
    profile: dict,
    *,
    person: str,
    relation_type: str = "collaborator",
    notes: str = "",
    episode_id: str | None = None,
    obs_id: str = "",
    now: str = "",
    action: str = "add",
    aliases: dict[str, str] | None = None,
    explicit: bool = True,
    pinned: bool = False,
) -> dict | None:
    raw_name = (person or "").strip(" .,!?")
    if not raw_name or len(raw_name) < 2 or raw_name.lower() in _GENERIC_NON_PERSON_NAMES or has_sensitive_data(raw_name):
        return None

    alias_map = aliases if aliases is not None else get_active_aliases()
    canon_lower = alias_map.get(raw_name.lower(), raw_name.lower()).strip()
    display_name = raw_name if raw_name.lower() == canon_lower else canon_lower.title()

    um = profile["user_model"]
    rels = um.setdefault("relationships", [])
    rel_clean = (relation_type or "collaborator").strip().lower()
    if rel_clean not in _RELATION_RANK:
        rel_clean = "collaborator"

    existing = next(
        (
            r for r in rels
            if isinstance(r, dict)
            and (
                str(r.get("person") or "").strip().lower() == canon_lower
                or str(r.get("person") or "").strip().lower() == raw_name.lower()
                or any(str(a).strip().lower() == raw_name.lower() for a in (r.get("aliases") or []))
            )
        ),
        None,
    )

    if action == "delete":
        if existing and existing.get("status", "active") == "active":
            _soft_delete_entry_everywhere(profile, existing["id"], now)
            existing["status"] = "past"
            return existing
        return None

    if existing is None:
        entry = {
            "id": _make_model_entry_id("rel", canon_lower),
            "person": display_name,
            "aliases": [raw_name] if raw_name.lower() != display_name.lower() else [],
            "relation_type": rel_clean,
            "shared_episodes": [episode_id] if episode_id else [],
            "source_obs_ids": [obs_id] if obs_id else [],
            "notes": (notes or "").strip(),
            "confidence": 0.92 if explicit else 0.78,
            "status": "active",
            "pinned": bool(pinned),
            "valid_from": now,
            "invalid_at": None,
            "updated_at": now,
        }
        rels.append(entry)
    else:
        entry = existing
        entry["status"] = "active"
        entry["invalid_at"] = None
        if raw_name.lower() != str(entry.get("person") or "").lower():
            al_list = list(entry.get("aliases") or [])
            if raw_name not in al_list:
                al_list.append(raw_name)
            entry["aliases"] = al_list
        old_rank = _RELATION_RANK.get(str(entry.get("relation_type") or "collaborator"), 0)
        new_rank = _RELATION_RANK.get(rel_clean, 0)
        if explicit or new_rank > old_rank:
            entry["relation_type"] = rel_clean if (new_rank >= old_rank or explicit) else entry.get("relation_type")
        eps = list(entry.get("shared_episodes") or [])
        if episode_id and episode_id not in eps:
            eps.append(episode_id)
        entry["shared_episodes"] = eps
        srcs = list(entry.get("source_obs_ids") or [])
        if obs_id and obs_id not in srcs:
            srcs.append(obs_id)
        entry["source_obs_ids"] = srcs
        if notes and len(notes.strip()) > len(str(entry.get("notes") or "")):
            entry["notes"] = notes.strip()
        entry["confidence"] = round(min(1.0, float(entry.get("confidence") or 0.8) + (0.08 if explicit else 0.04)), 3)
        entry["pinned"] = bool(entry.get("pinned") or pinned)
        entry["updated_at"] = now

    summary_text = f"{entry['person']} — {entry['relation_type']}"
    if entry.get("notes") and entry["notes"].lower() not in summary_text.lower():
        if len(entry["notes"]) <= 80:
            summary_text = f"{entry['person']} ({entry['relation_type']}): {entry['notes']}"
    return _upsert_fact_mirror(
        profile,
        category="person",
        text=summary_text,
        attribute="relationship",
        entities=[entry["person"]],
        topics=[entry["relation_type"]],
        obs_id=obs_id,
        episode_id=episode_id,
        evidence_tier="explicit_stated" if explicit else "corroborated",
        now=now,
        pinned=pinned,
        confidence=float(entry.get("confidence") or 0.85),
        relation_type=entry["relation_type"],
        action_label="ADD" if existing is None else "UPDATE",
        reason_label="Structured relationship tracked in User Model.",
    )


def _apply_interest_signal(
    profile: dict,
    *,
    topic: str,
    episode_id: str | None = None,
    obs_id: str = "",
    now: str = "",
    action: str = "add",
    explicit: bool = True,
    pinned: bool = False,
) -> dict | None:
    clean_topic = (topic or "").strip(" .,!?")
    low = clean_topic.lower()
    if not clean_topic or len(clean_topic) < 2 or low in _GENERIC_STOP_TOPICS or has_sensitive_data(clean_topic):
        return None

    um = profile["user_model"]
    interests = um.setdefault("interests", [])
    existing = next(
        (i for i in interests if isinstance(i, dict) and str(i.get("topic") or "").strip().lower() == low),
        None,
    )
    if action == "delete":
        if existing and existing.get("status", "active") == "active":
            _soft_delete_entry_everywhere(profile, existing["id"], now)
            return existing
        return None

    if existing is None:
        entry = {
            "id": _make_model_entry_id("int", low),
            "topic": clean_topic,
            "affinity": 0.85 if explicit else 0.65,
            "signal_count": 1 if explicit else 2,
            "evidence_episodes": [episode_id] if episode_id else [],
            "source_obs_ids": [obs_id] if obs_id else [],
            "status": "active",
            "pinned": bool(pinned),
            "valid_from": now,
            "invalid_at": None,
            "last_seen_at": now,
        }
        interests.append(entry)
    else:
        entry = existing
        entry["status"] = "active"
        entry["invalid_at"] = None
        entry["signal_count"] = int(entry.get("signal_count") or 1) + 1
        entry["affinity"] = round(min(1.0, float(entry.get("affinity") or 0.6) + (0.15 if explicit else 0.08)), 3)
        eps = list(entry.get("evidence_episodes") or [])
        if episode_id and episode_id not in eps:
            eps.append(episode_id)
        entry["evidence_episodes"] = eps
        srcs = list(entry.get("source_obs_ids") or [])
        if obs_id and obs_id not in srcs:
            srcs.append(obs_id)
        entry["source_obs_ids"] = srcs
        entry["pinned"] = bool(entry.get("pinned") or pinned)
        entry["last_seen_at"] = now

    return _upsert_fact_mirror(
        profile,
        category="interest",
        text=f"User has ongoing interest in {entry['topic']}.",
        attribute="interest",
        entities=[entry["topic"]],
        topics=[low],
        obs_id=obs_id,
        episode_id=episode_id,
        evidence_tier="explicit_stated" if explicit else "corroborated",
        now=now,
        pinned=pinned,
        confidence=float(entry["affinity"]),
        action_label="ADD" if existing is None else "UPDATE",
        reason_label="Interest tracked in User Model.",
    )


def _apply_goal_or_rule_signal(
    profile: dict,
    *,
    dim: str,  # "goal" | "global_rule"
    text: str,
    episode_id: str | None = None,
    obs_id: str = "",
    now: str = "",
    action: str = "add",
    replaces: str = "",
    explicit: bool = True,
    pinned: bool = False,
    category_override: str = "",
) -> dict | None:
    clean = (text or "").strip()
    if not clean or has_sensitive_data(clean):
        return None
    um = profile["user_model"]
    slot_key = "long_term_goals" if dim == "goal" else "global_rules"
    slot = um.setdefault(slot_key, [])
    low = clean.lower()
    repl_clean = (replaces or "").strip()
    aliases = get_active_aliases()
    repl_tokens = tokenize(repl_clean, aliases=aliases) if repl_clean else set()

    if action == "delete":
        active_slots = [e for e in slot if isinstance(e, dict) and e.get("status", "active") == "active"]
        if not active_slots:
            return None
        cand_vec = embed_text(clean)
        sim_map = _score_neighbors(cand_vec, active_slots)
        repl_sim_map = _score_neighbors(embed_text(repl_clean), active_slots) if repl_clean else {}
        cand_tokens = tokenize(clean, aliases=aliases)
        for entry in active_slots:
            etxt = str(entry.get("text") or "")
            elow = etxt.lower()
            eid = str(entry.get("id") or "")
            etoks = tokenize(etxt, aliases=aliases)
            repl_hit = bool(
                repl_clean
                and (
                    repl_clean.lower() in elow
                    or elow in repl_clean.lower()
                    or repl_sim_map.get(eid, 0.0) >= 0.42
                    or len(repl_tokens & etoks) >= 2
                )
            )
            if (
                low in elow
                or elow in low
                or repl_hit
                or sim_map.get(eid, 0.0) >= 0.55
                or (sim_map.get(eid, 0.0) >= 0.35 and len(cand_tokens & etoks) >= 1)
            ):
                _soft_delete_entry_everywhere(profile, entry["id"], now)
                return entry
        return None

    existing = next(
        (e for e in slot if isinstance(e, dict) and e.get("status", "active") == "active" and str(e.get("text") or "").strip().lower() == low),
        None,
    )

    # Detect semantic/transition/value/replaces contradictions against active goals/rules so updates supersede cleanly
    cat = category_override or ("goal" if dim == "goal" else "preference")
    superseded_ids: list[str] = []
    if existing is None:
        old_term = _extract_transition_old_term(clean)
        active_slots = [e for e in slot if isinstance(e, dict) and e.get("status", "active") == "active"]
        if active_slots:
            cand_vec = embed_text(clean)
            sim_map = _score_neighbors(cand_vec, active_slots)
            repl_sim_map = _score_neighbors(embed_text(repl_clean), active_slots) if repl_clean else {}
            old_tokens = tokenize(old_term, aliases=aliases) if old_term else set()
            for entry in active_slots:
                etxt = str(entry.get("text") or "")
                eid = str(entry.get("id") or "")
                etoks = tokenize(etxt, aliases=aliases)
                esim = sim_map.get(eid, 0.0)
                repl_sim = repl_sim_map.get(eid, 0.0)
                repl_hit = bool(
                    repl_clean
                    and (
                        repl_clean.lower() in etxt.lower()
                        or etxt.lower() in repl_clean.lower()
                        or repl_sim >= 0.42
                        or len(repl_tokens & etoks) >= 2
                        or (repl_sim >= 0.30 and len(repl_tokens & etoks) >= 1)
                    )
                )
                term_hit = bool(old_term and (old_term in etxt.lower() or (old_tokens and (old_tokens & etoks))))
                val_conflict = esim >= _UPDATE_SIM_THRESHOLD and _has_value_or_state_contradiction(
                    new_text=clean, raw_text=clean, old_text=etxt,
                    obs_intent="update" if action == "update" else "",
                    hint_action=action, old_term=old_term,
                )
                direct_rev = action == "update" and esim >= 0.38
                if repl_hit or term_hit or val_conflict or direct_rev:
                    if entry.get("pinned") and not explicit and not repl_hit:
                        continue
                    entry["status"] = "superseded"
                    entry["invalid_at"] = now
                    entry["updated_at"] = now
                    superseded_ids.append(eid)
                    # Mirror supersession onto facts[] immediately
                    for f in (profile.get("facts") or []):
                        if isinstance(f, dict) and f.get("status", "active") == "active":
                            if str(f.get("text") or "").strip().lower() == etxt.strip().lower():
                                f["status"] = "superseded"
                                f["invalid_at"] = now
                                f["updated_at"] = now
                                f["last_audn_action"] = "SUPERSEDE"
                                f["last_audn_reason"] = f"Superseded by updated {dim}."

    if existing is None:
        entry_id = _make_model_entry_id("goal" if dim == "goal" else "rule", low)
        if any(isinstance(e, dict) and e.get("id") == entry_id for e in slot):
            entry_id = f"{entry_id}_{len(slot)}"
        entry = {
            "id": entry_id,
            "text": clean,
            "horizon": "long_term" if dim == "goal" else "global",
            "evidence_episodes": [episode_id] if episode_id else [],
            "source_obs_ids": [obs_id] if obs_id else [],
            "confidence": 0.92 if explicit else 0.8,
            "status": "active",
            "pinned": bool(pinned),
            "valid_from": now,
            "invalid_at": None,
            "supersedes": superseded_ids,
            "updated_at": now,
        }
        slot.append(entry)
    else:
        entry = existing
        srcs = list(entry.get("source_obs_ids") or [])
        if obs_id and obs_id not in srcs:
            srcs.append(obs_id)
        entry["source_obs_ids"] = srcs
        eps = list(entry.get("evidence_episodes") or [])
        if episode_id and episode_id not in eps:
            eps.append(episode_id)
        entry["evidence_episodes"] = eps
        entry["pinned"] = bool(entry.get("pinned") or pinned)
        entry["updated_at"] = now

    fact_out = _upsert_fact_mirror(
        profile,
        category=cat,
        text=clean,
        attribute="goal" if dim == "goal" else "preference",
        entities=[],
        topics=[],
        obs_id=obs_id,
        episode_id=episode_id,
        evidence_tier="explicit_stated" if explicit else "corroborated",
        now=now,
        pinned=pinned,
        confidence=float(entry["confidence"]),
        action_label="SUPERSEDE" if superseded_ids else ("ADD" if existing is None else "UPDATE"),
        reason_label=f"Tracked in User Model ({slot_key}).",
    )
    if superseded_ids:
        for f in (profile.get("facts") or []):
            if isinstance(f, dict) and f.get("status") == "superseded" and f.get("invalid_at") == now and not f.get("superseded_by"):
                f["superseded_by"] = fact_out["id"]
    return fact_out


def _record_implicit_cues(
    profile: dict,
    obs: dict,
    episode: dict | None,
    now: str,
    aliases: dict[str, str],
) -> list[dict]:
    """LoGo-inspired staging buffer: capture implicit cues quietly, promote only at >= 2 signals."""
    um = profile["user_model"]
    hyps = um.setdefault("implicit_hypotheses", [])
    obs_id = str(obs.get("id") or "")
    ep_id = (episode or {}).get("episode_id")
    raw_text = str(obs.get("text") or "").strip()
    intent = str(obs.get("intent") or "").strip().lower()
    if not raw_text or has_sensitive_data(raw_text) or is_inquiry_intent(intent):
        return []

    cues: list[tuple[str, str, str, str]] = []  # (dimension, canon_key, display_val, relation_hint)

    # 1. Collaborator cues ("me and Reihan", entity_types={"Reihan": "person"})
    entity_types = (obs.get("metadata") or {}).get("entity_types") or {}
    topic_tokens = {str(t or "").strip().lower() for t in (obs.get("topics") or []) if str(t or "").strip()}
    person_candidates: set[str] = set()
    low_text = raw_text.lower()
    for mk in _WITH_COLLAB_MARKERS:
        start = 0
        while True:
            pos = low_text.find(mk, start)
            if pos == -1:
                break
            start = pos + len(mk)
            if pos > 0 and low_text[pos - 1].isalnum():
                continue
            tail = raw_text[start:].lstrip()
            first = tail.split(None, 1)[0].strip(" .,!?;:\"'") if tail else ""
            cand_name = first
            if not cand_name or not all(ch.isalpha() or ch in "-'" for ch in cand_name) or len(cand_name) < 2:
                continue
            # Guard against "working with Python/AMR/sensors" matching tools or acronyms as people
            if cand_name.isupper() and len(cand_name) >= 2:
                continue
            if cand_name.lower() in topic_tokens:
                continue
            if mk.startswith("working with ") and not cand_name[0].isupper():
                continue
            person_candidates.add(cand_name)
    for ent in (obs.get("entities") or []):
        clean_e = str(ent or "").strip()
        if not clean_e:
            continue
        etype = str(entity_types.get(clean_e) or entity_types.get(clean_e.lower()) or "").strip().lower()
        if etype == "person":
            person_candidates.add(clean_e)

    for p in person_candidates:
        pl = p.lower()
        if len(pl) < 2 or pl in _GENERIC_NON_PERSON_NAMES:
            continue
        canon = aliases.get(pl, pl).strip()
        if canon in _GENERIC_NON_PERSON_NAMES:
            continue
        cues.append(("relationship", f"rel:{canon}", canon.title(), "collaborator"))

    # 2. Meaningful domain interest cues from topics
    for t in (obs.get("topics") or []):
        tl = str(t or "").strip().lower()
        if len(tl) < 3 or tl in _GENERIC_STOP_TOPICS:
            continue
        cues.append(("interest", f"int:{tl}", str(t).strip(), ""))

    # 3. Skill domain cues when building/debugging/implementing
    if intent in {"building", "debugging", "implementing"}:
        for t in (obs.get("topics") or [])[:2]:
            tl = str(t or "").strip().lower()
            if len(tl) >= 3 and tl not in _GENERIC_STOP_TOPICS:
                cues.append(("skill", f"skill:{tl}", tl, ""))

    promoted: list[dict] = []
    for dim, hkey, display_val, rel_hint in cues:
        hyp = next((h for h in hyps if isinstance(h, dict) and h.get("key") == hkey), None)
        if hyp is None:
            hyp = {
                "id": _make_model_entry_id("hyp", hkey),
                "dimension": dim,
                "key": hkey,
                "value": display_val,
                "relation_hint": rel_hint,
                "signal_count": 1,
                "source_obs_ids": [obs_id] if obs_id else [],
                "source_episodes": [ep_id] if ep_id else [],
                "status": "pending",
                "first_seen_at": now,
                "last_seen_at": now,
            }
            hyps.append(hyp)
        else:
            srcs = list(hyp.get("source_obs_ids") or [])
            eps = list(hyp.get("source_episodes") or [])
            if ep_id and ep_id not in eps:
                eps.append(ep_id)
                hyp["source_episodes"] = eps[-20:]
            if obs_id and obs_id in srcs:
                # Even if obs_id was staged while ambiguous, sync shared_episodes onto promoted relationship
                if ep_id and dim == "relationship" and hyp.get("status") == "promoted":
                    for r in (um.get("relationships") or []):
                        if isinstance(r, dict) and str(r.get("person") or "").strip().lower() == str(hyp.get("value") or "").strip().lower():
                            seps = list(r.get("shared_episodes") or [])
                            if ep_id not in seps:
                                seps.append(ep_id)
                                r["shared_episodes"] = seps
                continue
            if obs_id:
                srcs.append(obs_id)
            hyp["source_obs_ids"] = srcs[-20:]
            hyp["signal_count"] = max(int(hyp.get("signal_count") or 1) + 1, len(hyp["source_obs_ids"]))
            hyp["last_seen_at"] = now

        # Keep already-promoted interests/relationships live (refresh last_seen_at & episode links!)
        if hyp["signal_count"] >= _IMPLICIT_PROMOTE_THRESHOLD and hyp.get("status") in {"pending", "promoted"}:
            was_pending = hyp.get("status") == "pending"
            if dim == "relationship":
                item = _apply_relationship_signal(
                    profile,
                    person=hyp["value"],
                    relation_type=hyp.get("relation_hint") or "collaborator",
                    episode_id=ep_id,
                    obs_id=obs_id,
                    now=now,
                    aliases=aliases,
                    explicit=False,
                )
                if item:
                    if was_pending:
                        promoted.append(item)
                    hyp["status"] = "promoted"
            elif dim == "interest":
                item = _apply_interest_signal(
                    profile,
                    topic=hyp["value"],
                    episode_id=ep_id,
                    obs_id=obs_id,
                    now=now,
                    explicit=False,
                )
                if item:
                    if was_pending:
                        promoted.append(item)
                    hyp["status"] = "promoted"
            elif dim == "skill":
                _apply_identity_signal(um, profile, "skill", hyp["value"], now)
                hyp["status"] = "promoted"

    if len(hyps) > 150:
        pending = [h for h in hyps if isinstance(h, dict) and h.get("status") == "pending"]
        done_h = [h for h in hyps if isinstance(h, dict) and h.get("status") != "pending"]
        pending.sort(key=lambda h: str(h.get("last_seen_at") or ""), reverse=True)
        done_h.sort(key=lambda h: str(h.get("last_seen_at") or ""), reverse=True)
        um["implicit_hypotheses"] = pending[:90] + done_h[:60]

    return promoted


# ── Primary Observation Entry Point (Mem0 AUDN + Bi-Temporal Scope Gate) ─────

def derive_stable_memory_from_observation(
    obs: dict,
    routing_status: str,
    episode: dict | None = None,
) -> dict | None:
    """Update User Model strictly for cross-project user signals & stage implicit cues safely.

    Project-bound deadlines, budgets, availability, tasks, and hardware specs stay inside
    their Episode and are NEVER promoted blindly into Stable User Memory.
    """
    if not isinstance(obs, dict):
        return None
    if not is_observation_eligible(obs) or is_observation_expired(obs):
        return None
    meta = obs.get("metadata") or {}
    if meta.get("status") == "superseded" or meta.get("conversational_only"):
        return None
    raw_text = str(obs.get("text") or "").strip()
    if not raw_text or has_sensitive_data(raw_text):
        return None

    intent = str(obs.get("intent") or "").strip().lower()
    if is_inquiry_intent(intent) and not meta.get("contains_new_fact"):
        return None
    if _is_third_party_dialogue_turn(raw_text) and not any(
        isinstance(s, dict) and str(s.get("scope") or "").strip().lower() == "user"
        for s in (meta.get("user_signals") or [])
    ):
        # Never attribute another named speaker's transcript turns to the primary User Model
        return None
    norm_clarif = " ".join(re.findall(r"[a-z]+", raw_text.lower()))
    is_clarif_phrase = any(norm_clarif == p or norm_clarif.startswith(p + " ") for p in _CLARIFICATION_PREFIXES)
    if meta.get("is_clarification") or (
        is_clarif_phrase
        and len(raw_text.split()) <= 10
        and not _SPEC_VALUE_TOKEN_RE.search(raw_text)
        and not meta.get("user_signals")
        and not (meta.get("stable_action") in {"add", "update", "delete"} and meta.get("stable_fact"))
    ):
        return None

    hint_action = str(meta.get("stable_action") or "").strip().lower()
    if hint_action in {"noop", "none"}:
        hint_action = ""
    hint_fact = str(meta.get("stable_fact") or "").strip()
    text = hint_fact if (hint_fact and not has_sensitive_data(hint_fact)) else raw_text

    entities = [str(e).strip() for e in (obs.get("entities") or []) if str(e).strip()]
    topics = [str(t).strip() for t in (obs.get("topics") or []) if str(t).strip()]
    attr = infer_observation_attribute(
        text=text,
        topics=topics,
        entities=entities,
        explicit_attribute=meta.get("attribute"),
        intent=intent,
        remove_entities=meta.get("remove_entities"),
        entity_event=str(meta.get("entity_event") or ""),
    )

    raw_signals = [s for s in (meta.get("user_signals") or []) if isinstance(s, dict)]
    user_signals = [s for s in raw_signals if str(s.get("scope") or "global").strip().lower() != "project"]
    all_structured_cues = user_signals

    now = get_current_time()
    obs_id = str(obs.get("id") or "")
    eff_episode = None if routing_status == "ambiguous" else episode
    ep_id = (eff_episode or {}).get("episode_id")

    with tenant_lock():
        profile = load_user_profile()
        um = profile["user_model"]
        aliases = get_active_aliases()

        # Always stage implicit collaborator / domain clues cleanly in LoGo buffer (zero project bloat)
        promoted_implicit = _record_implicit_cues(profile, obs, eff_episode, now, aliases)

        # Apply explicit structured User Model cues (identity, explicit relationships, long-term goals, interests)
        structured_results: list[dict] = []
        handled_global_rule_via_signals = False
        for sig in all_structured_cues:
            dim = str(sig.get("dimension") or "").strip().lower()
            s_act = str(sig.get("action") or "add").strip().lower()
            target = str(sig.get("target") or "").strip()
            rel_t = str(sig.get("relation_type") or "").strip().lower()
            val = str(sig.get("value") or target or "").strip()
            if not val or has_sensitive_data(val):
                continue

            if dim == "identity":
                if _apply_identity_signal(um, profile, target or "role", val, now):
                    res_id = _upsert_fact_mirror(
                        profile,
                        category="fact",
                        text=f"User {target or 'identity'}: {val}" if target else val,
                        attribute=f"identity:{target or 'role'}",
                        entities=[val] if target == "name" else [],
                        topics=[],
                        obs_id=obs_id,
                        episode_id=None,
                        evidence_tier="explicit_stated",
                        now=now,
                        pinned=(target == "name"),
                        confidence=0.98,
                    )
                    structured_results.append(res_id)
            elif dim == "relationship":
                if _is_momentary_or_task(val) and not rel_t:
                    continue
                res_rel = _apply_relationship_signal(
                    profile,
                    person=target or val,
                    relation_type=rel_t or "collaborator",
                    notes=val if target and val.lower() != target.lower() else "",
                    episode_id=ep_id,
                    obs_id=obs_id,
                    now=now,
                    action=s_act,
                    aliases=aliases,
                    explicit=bool(sig.get("explicit", True)),
                )
                if res_rel:
                    structured_results.append(res_rel)
            elif dim == "interest":
                if _is_momentary_or_task(val):
                    continue
                res_int = _apply_interest_signal(
                    profile,
                    topic=target or val,
                    episode_id=ep_id,
                    obs_id=obs_id,
                    now=now,
                    action=s_act,
                    explicit=bool(sig.get("explicit", True)),
                )
                if res_int:
                    structured_results.append(res_int)
            elif dim == "goal":
                if _is_project_scoped_statement(val, val, "", "goal", [sig]):
                    continue
                res_g = _apply_goal_or_rule_signal(
                    profile, dim="goal", text=val, episode_id=ep_id, obs_id=obs_id, now=now,
                    action=s_act, replaces=str(sig.get("replaces") or ""),
                    explicit=bool(sig.get("explicit", True)),
                    pinned=bool(_has_explicit_remember(raw_text)),
                )
                if res_g:
                    structured_results.append(res_g)
            elif dim == "global_rule":
                if _is_project_scoped_statement(val, val, "", "preference", [sig]):
                    continue
                handled_global_rule_via_signals = True
                res_r = _apply_goal_or_rule_signal(
                    profile, dim="global_rule", text=val, episode_id=None, obs_id=obs_id, now=now,
                    action=s_act, replaces=str(sig.get("replaces") or ""),
                    explicit=bool(sig.get("explicit", True)),
                    pinned=bool(_has_explicit_remember(raw_text)),
                )
                if res_r:
                    structured_results.append(res_r)

        # If structured user_signals already applied updates (identity/relationship/goal/interest/rule),
        # do NOT duplicate the multi-clause sentence into global_rules unless it's a pure un-signaled rule/negation.
        project_scoped = _is_project_scoped_statement(raw_text, text, attr, intent, user_signals=all_structured_cues)
        if project_scoped or handled_global_rule_via_signals or (bool(structured_results) and not _is_negation_or_delete(raw_text, hint_action)):
            um["dirty_turns"] = int(um.get("dirty_turns") or 0) + 1
            _enforce_retention_caps(profile, now)
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
            if structured_results or promoted_implicit:
                _invalidate_stable_vector_cache()
            return (structured_results or promoted_implicit or [None])[0]

        # Must pass cross-project explicit/corroborated durable gate
        confirmations = int(meta.get("confirmations") or 1)
        evidence_tier: str | None = None
        if _has_explicit_remember(raw_text):
            evidence_tier = "explicit_stated"
        elif intent in _DURABLE_GLOBAL_INTENTS:
            evidence_tier = "durable_intent"
        elif confirmations >= 2:
            evidence_tier = "corroborated"
        elif hint_action in {"add", "update", "delete"} and hint_fact:
            evidence_tier = "explicit_stated"

        if evidence_tier is None:
            um["dirty_turns"] = int(um.get("dirty_turns") or 0) + 1
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
            return (structured_results or promoted_implicit or [None])[0]

        cat = _classify_category(obs, user_signals=user_signals)
        facts = profile.setdefault("facts", [])
        active_facts = [f for f in facts if isinstance(f, dict) and f.get("status", "active") == "active"]
        obs_ent_canon = canonicalize_tokens(entities, aliases=aliases)
        cand_id = _make_item_id(cat, attr, entities, text)
        cand_vec = embed_text(f"{text} {' '.join(entities)}".strip())
        sim_map = _score_neighbors(cand_vec, active_facts)
        neighbors = sorted(((sim_map.get(str(it.get("id") or ""), 0.0), it) for it in active_facts), key=lambda p: p[0], reverse=True)
        top_neighbors = neighbors[:5]

        # ── D: DELETE ────────────────────────────────────────────────────────
        is_delete_stmt = _is_negation_or_delete(raw_text, explicit_action=hint_action)
        old_term = _extract_transition_old_term(raw_text)
        raw_tokens = tokenize(raw_text, aliases=aliases)
        if is_delete_stmt and not old_term and hint_action != "update":
            deleted_any = []
            for sim, item in top_neighbors:
                if item.get("evidence_tier") == "explicit_pin" and hint_action != "delete":
                    continue
                item_ent_canon = canonicalize_tokens(item.get("entities"), aliases=aliases)
                shared_ent = bool(obs_ent_canon and (obs_ent_canon & item_ent_canon))
                item_toks = tokenize(str(item.get("text") or ""), aliases=aliases)
                shared_lex = bool(raw_tokens & item_toks)
                if obs_ent_canon:
                    should_delete = shared_ent and (sim >= 0.25 or (attr and item.get("attribute") == attr)) or sim >= _UPDATE_SIM_THRESHOLD
                else:
                    should_delete = sim >= 0.55 or (shared_lex and sim >= 0.35)
                if should_delete:
                    item["status"] = "deleted"
                    item["pinned"] = False
                    item["invalid_at"] = now
                    item["updated_at"] = now
                    item["last_audn_action"] = "DELETE"
                    item["last_audn_reason"] = f"Invalidated by negation/removal ({obs_id or 'obs'}, sim={sim:.2f})."
                    deleted_any.append(item)
            if deleted_any:
                for d_item in deleted_any:
                    _deactivate_user_model_match(um, d_item.get("text", ""), now)
                um["dirty_turns"] = int(um.get("dirty_turns") or 0) + 1
                _rebuild_summary_lists(profile)
                save_user_profile(profile)
                _invalidate_stable_vector_cache()
                return deleted_any[0]

        # ── NOOP (exact / semantically identical) ────────────────────────────
        obs_conf = float(meta.get("confidence") or 0.9)
        obs_confs = max(1, confirmations)
        valid_until = meta.get("valid_until") or None

        best_sim, best_item = top_neighbors[0] if top_neighbors else (0.0, None)
        best_has_conflict = (
            _has_value_or_state_contradiction(
                new_text=text, raw_text=raw_text, old_text=str(best_item.get("text") or ""),
                obs_intent=intent, hint_action=hint_action, old_term=old_term,
            )
            if best_item is not None else False
        )

        if best_item is not None and best_sim >= _NOOP_SIM_THRESHOLD and not best_has_conflict:
            srcs = list(best_item.get("source_obs_ids") or [])
            if obs_id and obs_id not in srcs:
                srcs.append(obs_id)
            best_item["source_obs_ids"] = srcs
            best_item["confirmations"] = max(int(best_item.get("confirmations") or 1) + 1, obs_confs)
            best_item["confidence"] = round(min(1.0, max(float(best_item.get("confidence") or 0.8), obs_conf) + 0.02), 3)
            best_item["updated_at"] = now
            best_item["last_audn_action"] = "NOOP"
            best_item["last_audn_reason"] = f"Semantically identical to {best_item['id']} (sim={best_sim:.2f})."
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
            return best_item

        # ── SUPERSEDE / UPDATE ───────────────────────────────────────────────
        conflict_targets: list[tuple[dict, str]] = []
        if old_term:
            old_tokens = tokenize(old_term, aliases=aliases)
            for _, item in top_neighbors:
                itok = tokenize(str(item.get("text") or ""), aliases=aliases) | canonicalize_tokens(item.get("entities"), aliases=aliases)
                if (old_tokens and (old_tokens & itok)) or old_term in str(item.get("text") or "").lower():
                    conflict_targets.append((item, f"transition_from='{old_term}'"))

        if not conflict_targets:
            for sim, item in top_neighbors:
                same_id = str(item.get("id") or "") == cand_id
                item_attr = str(item.get("attribute") or "")
                item_ent = canonicalize_tokens(item.get("entities"), aliases=aliases)
                same_attr_ent = bool(
                    attr and item_attr == attr
                    and (
                        (obs_ent_canon and (obs_ent_canon & item_ent))
                        or (
                            not obs_ent_canon
                            and not item_ent
                            and (item.get("category") == cat or (attr == "preference" and item.get("category") in {"fact", "preference", "decision"}))
                        )
                    )
                )
                single_slot_attr = item_attr in {"location", "role", "budget", "deadline", "availability"}
                item_toks = tokenize(str(item.get("text") or ""), aliases=aliases)
                shared_domain = bool((tokenize(raw_text, aliases=aliases) | tokenize(text, aliases=aliases)) & item_toks)
                same_attr_conflict = bool(
                    same_attr_ent
                    and (
                        single_slot_attr
                        or (
                            (intent == "update" or hint_action == "update" or _is_negation_or_delete(raw_text))
                            and (sim >= 0.35 or (shared_domain and sim >= 0.20))
                        )
                    )
                )
                val_conflict = sim >= _UPDATE_SIM_THRESHOLD and _has_value_or_state_contradiction(
                    new_text=text, raw_text=raw_text, old_text=str(item.get("text") or ""),
                    obs_intent=intent, hint_action=hint_action, old_term=old_term,
                )
                if same_id or val_conflict or same_attr_conflict:
                    if item.get("pinned") and evidence_tier != "explicit_stated" and intent != "update" and hint_action != "update":
                        continue
                    tag = "same_id_conflict" if same_id else ("value_spec_update" if val_conflict else f"attribute_conflict({attr})")
                    conflict_targets.append((item, tag))

        if conflict_targets:
            primary_old, conflict_tag = conflict_targets[0]
            new_id = _make_versioned_id(cand_id, now, text)
            if any(isinstance(f, dict) and f.get("id") == new_id for f in facts):
                new_id = f"{new_id}_{len(facts)}"
            old_version = max(int(o.get("version") or 1) for o, _ in conflict_targets)
            sup_ids = []
            for old_item, tag in conflict_targets:
                old_item["status"] = "superseded"
                old_item["invalid_at"] = now
                old_item["superseded_by"] = new_id
                old_item["updated_at"] = now
                old_item["last_audn_action"] = "SUPERSEDE"
                old_item["last_audn_reason"] = f"Superseded by {new_id} ({tag})."
                _deactivate_user_model_match(um, old_item.get("text", ""), now)
                sup_ids.append(old_item["id"])

            new_item = {
                "id": new_id, "category": cat, "text": text, "attribute": attr, "scope": "global",
                "entities": entities, "topics": topics, "source_obs_ids": [obs_id] if obs_id else [],
                "episode_id": ep_id, "confirmations": obs_confs, "confidence": round(min(1.0, obs_conf), 3),
                "evidence_tier": evidence_tier, "status": "active",
                "pinned": bool(evidence_tier == "explicit_stated" and _has_explicit_remember(raw_text)),
                "valid_from": now, "valid_until": valid_until, "invalid_at": None, "superseded_by": None,
                "supersedes": sup_ids, "version": old_version + 1, "history": [],
                "created_at": now, "updated_at": now, "last_accessed_at": None, "access_count": 0,
                "last_audn_action": "SUPERSEDE", "last_audn_reason": f"Created v{old_version + 1} ({conflict_tag}).",
            }
            facts.append(new_item)
        else:
            # Map durable preference/goal/decision straight into User Model slot too
            dim = "goal" if cat == "goal" else "global_rule"
            eff_act = hint_action if hint_action in {"add", "update", "delete"} else ("update" if intent == "update" else "add")
            new_item = _apply_goal_or_rule_signal(
                profile,
                dim=dim,
                text=text,
                episode_id=ep_id,
                obs_id=obs_id,
                now=now,
                action=eff_act,
                explicit=(evidence_tier in {"explicit_stated", "durable_intent"}),
                pinned=bool(evidence_tier == "explicit_stated" and _has_explicit_remember(raw_text)),
                category_override=cat,
            )

        if cat in {"goal", "preference", "decision"} and conflict_targets:
            dim = "goal" if cat == "goal" else "global_rule"
            slot = um.setdefault("long_term_goals" if dim == "goal" else "global_rules", [])
            slot.append({
                "id": new_item["id"], "text": text, "horizon": "long_term" if dim == "goal" else "global",
                "evidence_episodes": [ep_id] if ep_id else [], "source_obs_ids": [obs_id] if obs_id else [],
                "confidence": new_item["confidence"], "status": "active", "pinned": new_item["pinned"],
                "valid_from": now, "invalid_at": None, "updated_at": now,
            })

        um["dirty_turns"] = int(um.get("dirty_turns") or 0) + 1
        _enforce_retention_caps(profile, now)
        _rebuild_summary_lists(profile)
        save_user_profile(profile)
        _invalidate_stable_vector_cache()
        return new_item


def _deactivate_user_model_match(um: dict, text: str, now: str) -> None:
    low = (text or "").strip().lower()
    if not low:
        return
    for key in ("long_term_goals", "global_rules"):
        for entry in (um.get(key) or []):
            if isinstance(entry, dict) and entry.get("status", "active") == "active":
                if str(entry.get("text") or "").strip().lower() == low:
                    entry["status"] = "superseded"
                    entry["invalid_at"] = now
                    entry["updated_at"] = now


def sync_stable_memory_on_supersede(superseded_obs_ids: list[str] | None) -> int:
    if not superseded_obs_ids:
        return 0
    sup_set = {str(o).strip() for o in superseded_obs_ids if str(o).strip()}
    if not sup_set:
        return 0
    now = get_current_time()
    with tenant_lock():
        profile = load_user_profile()
        um = profile["user_model"]
        changed = 0
        for item in (profile.get("facts") or []):
            if not isinstance(item, dict) or item.get("status", "active") != "active":
                continue
            srcs = list(item.get("source_obs_ids") or [])
            rem = [oid for oid in srcs if oid not in sup_set]
            if len(rem) != len(srcs):
                item["source_obs_ids"] = rem
                if not rem and not item.get("pinned"):
                    item["status"] = "superseded"
                    item["invalid_at"] = now
                    item["updated_at"] = now
                    item["last_audn_action"] = "SUPERSEDE"
                    item["last_audn_reason"] = "Supporting observations were superseded."
                    _deactivate_user_model_match(um, item.get("text", ""), now)
                changed += 1
        if changed:
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
            _invalidate_stable_vector_cache()
        return changed


def remove_stable_memory_for_obs(obs_id: str) -> int:
    """Clean up derived User Model & Stable Memory references when an observation is forgotten."""
    if not obs_id:
        return 0
    now = get_current_time()
    with tenant_lock():
        profile = load_user_profile()
        um = profile["user_model"]
        changed = 0

        new_facts = []
        for item in (profile.get("facts") or []):
            if not isinstance(item, dict):
                continue
            srcs = list(item.get("source_obs_ids") or [])
            if obs_id in srcs:
                changed += 1
                rem = [oid for oid in srcs if oid != obs_id]
                if rem or item.get("evidence_tier") == "explicit_pin":
                    item["source_obs_ids"] = rem
                    item["updated_at"] = now
                    new_facts.append(item)
            else:
                new_facts.append(item)
        if changed:
            profile["facts"] = new_facts

        for key in ("long_term_goals", "interests", "relationships", "global_rules"):
            kept = []
            for entry in (um.get(key) or []):
                if not isinstance(entry, dict):
                    continue
                srcs = list(entry.get("source_obs_ids") or [])
                if obs_id in srcs:
                    changed += 1
                    rem = [oid for oid in srcs if oid != obs_id]
                    if rem or entry.get("pinned"):
                        entry["source_obs_ids"] = rem
                        entry["updated_at"] = now
                        kept.append(entry)
                else:
                    kept.append(entry)
            um[key] = kept

        new_hyps = []
        for h in (um.get("implicit_hypotheses") or []):
            if not isinstance(h, dict):
                continue
            srcs = list(h.get("source_obs_ids") or [])
            if obs_id in srcs:
                changed += 1
                rem = [oid for oid in srcs if oid != obs_id]
                if rem:
                    h["source_obs_ids"] = rem
                    h["signal_count"] = len(rem)
                    new_hyps.append(h)
            else:
                new_hyps.append(h)
        um["implicit_hypotheses"] = new_hyps

        if changed:
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
            _invalidate_stable_vector_cache()
        return changed


# ── Public Query, Pin, Edit & Retrieval APIs ─────────────────────────────────

def cleanup_episode_references(episode_id: str) -> int:
    """Scrub a deleted episode_id from User Model episode links & facts[] without deleting user traits."""
    ep_clean = (episode_id or "").strip()
    if not ep_clean:
        return 0
    changed = 0
    with tenant_lock():
        profile = load_user_profile()
        um = profile["user_model"]
        for f in (profile.get("facts") or []):
            if isinstance(f, dict) and f.get("episode_id") == ep_clean:
                f["episode_id"] = None
                changed += 1
        for slot_key, ep_field in (
            ("long_term_goals", "evidence_episodes"),
            ("interests", "evidence_episodes"),
            ("relationships", "shared_episodes"),
            ("global_rules", "evidence_episodes"),
            ("implicit_hypotheses", "source_episodes"),
        ):
            for entry in (um.get(slot_key) or []):
                if not isinstance(entry, dict):
                    continue
                eps = list(entry.get(ep_field) or [])
                if ep_clean in eps:
                    entry[ep_field] = [e for e in eps if e != ep_clean]
                    changed += 1
        if changed:
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
            _invalidate_stable_vector_cache()
    return changed


def list_stable_memory(include_inactive: bool = False) -> list[dict[str, Any]]:
    profile = load_user_profile() or {}
    facts = [f for f in (profile.get("facts") or []) if isinstance(f, dict)]
    if include_inactive:
        return facts
    return [f for f in facts if f.get("status", "active") == "active" and not _is_expired_item(f)]


def get_stable_memory_stats() -> dict[str, Any]:
    all_facts = list_stable_memory(include_inactive=True)
    by_category: dict[str, int] = {}
    counts = {"active": 0, "pinned": 0, "superseded": 0, "deleted": 0, "archived": 0}
    for f in all_facts:
        st = str(f.get("status") or "active")
        if st == "active" and not _is_expired_item(f):
            counts["active"] += 1
            if f.get("pinned"):
                counts["pinned"] += 1
            cat = str(f.get("category") or "fact")
            by_category[cat] = by_category.get(cat, 0) + 1
        elif st in counts:
            counts[st] += 1
        else:
            counts["archived"] += 1
    return {**counts, "total_records": len(all_facts), "by_category": by_category}


def get_user_model() -> dict[str, Any]:
    """Return full structured User Model snapshot + stats for UI / REST APIs."""
    profile = load_user_profile() or {}
    um = normalize_user_model(profile.get("user_model"))
    if not um.get("core_dossier_cache"):
        um["core_dossier_cache"] = compile_core_dossier(profile)
    return {
        "identity": um["identity"],
        "long_term_goals": um["long_term_goals"],
        "interests": um["interests"],
        "relationships": um["relationships"],
        "global_rules": um["global_rules"],
        "implicit_hypotheses": [h for h in um["implicit_hypotheses"] if isinstance(h, dict) and h.get("status") == "pending"],
        "core_dossier": um["core_dossier_cache"],
        "last_consolidated_at": um["last_consolidated_at"],
        "dirty_turns": um["dirty_turns"],
        "stats": {
            "goals": sum(1 for g in um["long_term_goals"] if isinstance(g, dict) and g.get("status", "active") == "active"),
            "interests": sum(1 for i in um["interests"] if isinstance(i, dict) and i.get("status", "active") == "active"),
            "relationships": sum(1 for r in um["relationships"] if isinstance(r, dict) and r.get("status", "active") == "active"),
            "global_rules": sum(1 for r in um["global_rules"] if isinstance(r, dict) and r.get("status", "active") == "active"),
            "pending_hypotheses": sum(1 for h in um["implicit_hypotheses"] if isinstance(h, dict) and h.get("status") == "pending"),
        },
    }


def get_core_dossier_text() -> str:
    profile = load_user_profile() or {}
    um = normalize_user_model(profile.get("user_model"))
    return str(um.get("core_dossier_cache") or compile_core_dossier(profile) or "").strip()


def patch_user_model(updates: dict) -> dict[str, Any]:
    """Direct UI/API editing for identity, goals, interests, relationships, global rules, and hypotheses."""
    if not isinstance(updates, dict):
        raise ValueError("updates payload must be an object.")
    now = get_current_time()
    with tenant_lock():
        profile = load_user_profile()
        um = profile["user_model"]
        aliases = get_active_aliases()

        ident_patch = updates.get("identity")
        if isinstance(ident_patch, dict):
            for field in ("name", "role", "location"):
                if field in ident_patch:
                    val = str(ident_patch.get(field) or "").strip()
                    if val and has_sensitive_data(val):
                        raise ValueError(f"Sensitive content cannot be stored in identity.{field}.")
                    um["identity"][field] = val
                    if field == "name":
                        profile["name"] = val

        for goal_in in (updates.get("upsert_goals") or []):
            if isinstance(goal_in, dict) and goal_in.get("text"):
                _apply_goal_or_rule_signal(
                    profile, dim="goal", text=str(goal_in["text"]),
                    now=now, explicit=True, pinned=bool(goal_in.get("pinned", True)),
                )

        for rule_in in (updates.get("upsert_rules") or []):
            if isinstance(rule_in, dict) and rule_in.get("text"):
                _apply_goal_or_rule_signal(
                    profile, dim="global_rule", text=str(rule_in["text"]),
                    now=now, explicit=True, pinned=bool(rule_in.get("pinned", True)),
                )

        for int_in in (updates.get("upsert_interests") or []):
            if isinstance(int_in, dict) and int_in.get("topic"):
                _apply_interest_signal(
                    profile, topic=str(int_in["topic"]),
                    now=now, explicit=True, pinned=bool(int_in.get("pinned", True)),
                )

        for rel_in in (updates.get("upsert_relationships") or []):
            if isinstance(rel_in, dict) and rel_in.get("person"):
                _apply_relationship_signal(
                    profile,
                    person=str(rel_in["person"]),
                    relation_type=str(rel_in.get("relation_type") or "friend"),
                    notes=str(rel_in.get("notes") or ""),
                    now=now,
                    aliases=aliases,
                    explicit=True,
                    pinned=bool(rel_in.get("pinned", True)),
                )

        for del_id in (updates.get("delete_ids") or []):
            clean_del = str(del_id or "").strip()
            if clean_del:
                _soft_delete_entry_everywhere(profile, clean_del, now, hard_delete=False)

        for hyp_id in (updates.get("dismiss_hypothesis_ids") or []):
            for h in um.get("implicit_hypotheses") or []:
                if isinstance(h, dict) and h.get("id") == hyp_id:
                    h["status"] = "dismissed"

        for hyp_id in (updates.get("approve_hypothesis_ids") or []):
            for h in um.get("implicit_hypotheses") or []:
                if isinstance(h, dict) and h.get("id") == hyp_id:
                    if h.get("dimension") == "relationship":
                        _apply_relationship_signal(profile, person=h["value"], relation_type=h.get("relation_hint") or "friend", now=now, aliases=aliases, explicit=True, pinned=True)
                    elif h.get("dimension") == "interest":
                        _apply_interest_signal(profile, topic=h["value"], now=now, explicit=True, pinned=True)
                    elif h.get("dimension") == "skill":
                        _apply_identity_signal(um, profile, "skill", h["value"], now)
                    h["status"] = "promoted"

        _rebuild_summary_lists(profile)
        save_user_profile(profile)
        _invalidate_stable_vector_cache()
    return get_user_model()


def pin_stable_memory(
    text: str,
    category: str = "fact",
    entities: list[str] | None = None,
    attribute: str = "",
    relation_type: str = "",
) -> dict:
    clean = (text or "").strip()
    if not clean:
        raise ValueError("text is required to pin stable memory.")
    if has_sensitive_data(clean):
        raise ValueError("Sensitive credentials or ID numbers cannot be saved in Stable Memory.")
    cat = category if category in _VALID_CATEGORIES else "fact"
    ents = [str(e).strip() for e in (entities or []) if str(e).strip()]
    eff_attr = infer_observation_attribute(text=clean, entities=ents, explicit_attribute=attribute, intent=cat)
    now = get_current_time()

    with tenant_lock():
        profile = load_user_profile()
        aliases = get_active_aliases()
        if cat == "person":
            person_name = ents[0] if ents else clean.split()[0]
            out = _apply_relationship_signal(
                profile,
                person=person_name,
                relation_type=relation_type or "friend",
                notes=clean if clean.lower() != person_name.lower() else "",
                now=now,
                aliases=aliases,
                explicit=True,
                pinned=True,
            ) or _upsert_fact_mirror(
                profile, category="person", text=clean, attribute="relationship",
                entities=ents, topics=[], obs_id="", episode_id=None,
                evidence_tier="explicit_pin", now=now, pinned=True, confidence=1.0, action_label="PIN",
            )
        elif cat == "interest":
            out = _apply_interest_signal(
                profile, topic=ents[0] if ents else clean, now=now, explicit=True, pinned=True,
            ) or _upsert_fact_mirror(
                profile, category="interest", text=clean, attribute="interest",
                entities=ents, topics=[], obs_id="", episode_id=None,
                evidence_tier="explicit_pin", now=now, pinned=True, confidence=1.0, action_label="PIN",
            )
        elif cat in {"goal", "preference", "decision"}:
            dim = "goal" if cat == "goal" else "global_rule"
            out = _apply_goal_or_rule_signal(
                profile, dim=dim, text=clean, now=now, explicit=True, pinned=True, category_override=cat,
            )
        else:
            out = _upsert_fact_mirror(
                profile, category=cat, text=clean, attribute=eff_attr,
                entities=ents, topics=[], obs_id="", episode_id=None,
                evidence_tier="explicit_pin", now=now, pinned=True, confidence=1.0, action_label="PIN",
                reason_label="Explicitly pinned by user.",
            )

        out["pinned"] = True
        out["evidence_tier"] = "explicit_pin"
        out["confidence"] = 1.0
        out["last_audn_action"] = "PIN"
        _enforce_retention_caps(profile, now)
        _rebuild_summary_lists(profile)
        save_user_profile(profile)
        _invalidate_stable_vector_cache()
        return out


def _soft_delete_entry_everywhere(profile: dict, clean_id: str, now: str, hard_delete: bool = False) -> bool:
    """Deactivate a User Model slot OR facts[] record cleanly across both synced stores."""
    um = profile["user_model"]
    facts = profile.get("facts") or []
    removed_terms: set[str] = set()
    found = False

    if hard_delete:
        new_facts = []
        for f in facts:
            if isinstance(f, dict) and f.get("id") == clean_id:
                if f.get("text"):
                    removed_terms.add(str(f["text"]).strip().lower())
                found = True
            else:
                new_facts.append(f)
        profile["facts"] = new_facts
    else:
        for f in facts:
            if isinstance(f, dict) and f.get("id") == clean_id and f.get("status") != "deleted":
                if f.get("text"):
                    removed_terms.add(str(f["text"]).strip().lower())
                f["status"] = "deleted"
                f["pinned"] = False
                f["invalid_at"] = now
                f["updated_at"] = now
                f["last_audn_action"] = "DELETE"
                f["last_audn_reason"] = "Explicitly deleted by user."
                found = True

    for slot_key in ("long_term_goals", "interests", "relationships", "global_rules"):
        for entry in um.get(slot_key) or []:
            if not isinstance(entry, dict):
                continue
            e_id = str(entry.get("id") or "")
            e_txt = str(entry.get("text") or entry.get("topic") or entry.get("person") or "").strip().lower()
            id_match = e_id == clean_id
            txt_match = bool(e_txt and any(e_txt in rt for rt in removed_terms))
            if (id_match or txt_match) and entry.get("status", "active") != "deleted":
                if e_txt:
                    removed_terms.add(e_txt)
                entry["status"] = "deleted"
                entry["pinned"] = False
                entry["invalid_at"] = now
                entry["updated_at"] = now
                found = True

    # Mirror removal from structured User Model slot -> facts[] card
    if removed_terms:
        for f in facts:
            if not isinstance(f, dict) or f.get("status", "active") != "active":
                continue
            ftxt = str(f.get("text") or "").strip().lower()
            fents = {str(e).strip().lower() for e in (f.get("entities") or [])}
            if any(rt == ftxt or (f.get("category") in {"person", "interest"} and (rt in fents or rt in ftxt)) for rt in removed_terms):
                f["status"] = "deleted"
                f["pinned"] = False
                f["invalid_at"] = now
                f["updated_at"] = now
                f["last_audn_action"] = "DELETE"
                f["last_audn_reason"] = "Explicitly removed from User Model."
                found = True
    return found


def forget_stable_memory(item_id: str, hard_delete: bool = False) -> bool:
    clean_id = (item_id or "").strip()
    if not clean_id:
        return False
    now = get_current_time()
    with tenant_lock():
        profile = load_user_profile()
        if not _soft_delete_entry_everywhere(profile, clean_id, now, hard_delete=hard_delete):
            return False
        _rebuild_summary_lists(profile)
        save_user_profile(profile)
        _invalidate_stable_vector_cache()
        return True


def retrieve_stable_memory(
    query_tokens: set[str],
    query_vec,
    top_k: int = 6,
    threshold: float = 0.25,
    include_history: bool = False,
    boost_episode_ids: set[str] | None = None,
    boost_obs_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Tier-2 RUMS-inspired selective retrieval over cross-project User Model items."""
    aliases = get_active_aliases()
    canon_query = canonicalize_tokens(query_tokens, aliases=aliases)
    rel_query_cue = bool(
        canon_query
        & {"friend", "friends", "teammate", "teammates", "teamates", "mentor", "colleague", "partner", "team", "who"}
    )

    profile = load_user_profile() or {}
    raw_items = list_stable_memory(include_inactive=include_history)
    items = [
        it for it in raw_items
        if include_history or (it.get("status", "active") == "active" and not _is_expired_item(it))
    ]
    if not items and not rel_query_cue:
        return []

    dense_map = _score_neighbors(query_vec, items) if items else {}

    token_df: dict[str, int] = {}
    parsed_items: list[tuple[dict[str, Any], set[str]]] = []
    for item in items:
        txt = str(item.get("text") or "").strip()
        if not txt:
            continue
        item_tokens = canonicalize_tokens(
            list(tokenize(txt, aliases=aliases)) + list(item.get("entities") or []) + list(item.get("topics") or []),
            aliases=aliases,
        )
        for t in item_tokens:
            token_df[t] = token_df.get(t, 0) + 1
        parsed_items.append((item, item_tokens))

    ep_boost_set = {str(x) for x in (boost_episode_ids or []) if x and x != "standalone"}
    obs_boost_set = {str(x) for x in (boost_obs_ids or []) if x}
    rare_cutoff = max(2, len(parsed_items) // 5) if len(parsed_items) >= 5 else 1

    scored: list[dict[str, Any]] = []
    for item, item_tokens in parsed_items:
        iid = str(item.get("id") or "")
        dense_sim = dense_map.get(iid, 0.0)
        shared = canon_query & item_tokens
        lex_sim = (len(shared) / len(canon_query)) if canon_query else 0.0
        rare_hits = [t for t in shared if len(t) >= 4 and 1 <= token_df.get(t, 0) <= rare_cutoff]
        rare_bonus = min(0.28, 0.22 + 0.06 * (len(rare_hits) - 1)) if rare_hits else 0.0

        ep_affinity = 0.0
        item_ep = str(item.get("episode_id") or "")
        item_srcs = {str(o) for o in (item.get("source_obs_ids") or []) if o}
        if (item_ep and item_ep in ep_boost_set) or bool(item_srcs & obs_boost_set):
            ep_affinity = 0.20

        rel_bonus = 0.22 if (rel_query_cue and item.get("category") == "person") else 0.0
        conf = float(item.get("confidence") or 0.8)
        score = (0.65 * dense_sim) + (0.24 * lex_sim) + (0.08 * conf) + rare_bonus + ep_affinity + rel_bonus
        if item.get("pinned"):
            score += 0.05
        if item.get("status", "active") != "active":
            score *= 0.85 if include_history else 0.50
        if score >= threshold:
            scored.append({**item, "_relevance_score": round(score, 4)})

    if rel_query_cue:
        um = normalize_user_model(profile.get("user_model"))
        for hyp in (um.get("implicit_hypotheses") or []):
            if isinstance(hyp, dict) and hyp.get("status") == "pending" and hyp.get("dimension") == "relationship":
                pname = str(hyp.get("value") or "").strip()
                if pname:
                    scored.append({
                        "id": hyp.get("id", ""),
                        "category": "tentative_person",
                        "text": f"{pname} — mentioned recently as possible collaborator ({hyp.get('signal_count', 1)}/2 signals, not yet confirmed)",
                        "entities": [pname],
                        "status": "active",
                        "pinned": False,
                        "_relevance_score": 0.34,
                    })

    scored.sort(key=lambda x: x["_relevance_score"], reverse=True)
    return scored[:top_k]
