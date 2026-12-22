"""
core/stable_memory.py
---------------------
Layer 4: Derived Stable User Memory built on top of `user_profiles`.
Never replaces Observations or Episodes and is strictly evidence-gated:
- Rejects eligible=False, expired, sensitive, superseded, or ambiguous observations.
- Derives durable preferences, goals, facts, and key entities into structured profile entries.
- Syncs automatically on supersession, forget, and edit.
"""

import hashlib
import re
from typing import Any

from core.attributes import infer_observation_attribute
from core.embeddings import dense_vector_similarity, embed_text
from core.observation import is_observation_eligible, is_observation_expired
from core.registry import canonicalize_tokens, get_active_aliases
from core.retrieval import is_inquiry_intent, tokenize
from core.security import has_sensitive_data
from core.utils import get_current_time
from storage.db import load_user_profile, save_user_profile, tenant_lock

_EXPLICIT_REMEMBER_RE = re.compile(
    r"\b(remember that|always remember|always use|prefer|preference|my goal is|don't forget)\b",
    re.IGNORECASE,
)

_MAX_STABLE_ITEMS = 120


def _make_item_id(category: str, attribute: str, entities: list[str], text: str) -> str:
    ent_key = ",".join(sorted({e.strip().lower() for e in (entities or []) if str(e).strip()}))
    basis = f"{category}:{attribute}:{ent_key}" if (attribute and ent_key) else f"{category}:{text.strip().lower()[:80]}"
    return "sm_" + hashlib.sha1(basis.encode("utf-8")).hexdigest()[:10]


def _classify_category(obs: dict, explicit_category: str = "") -> str:
    if explicit_category in {"preference", "goal", "fact", "person", "interest"}:
        return explicit_category
    intent = str(obs.get("intent") or "").strip().lower()
    if intent == "preference":
        return "preference"
    if intent == "goal":
        return "goal"
    return "fact"


def _rebuild_summary_lists(profile: dict) -> None:
    """Keep legacy user_profiles summary arrays synced cleanly with active derived facts."""
    facts = [f for f in (profile.get("facts") or []) if isinstance(f, dict) and f.get("status", "active") == "active"]
    prefs: list[str] = []
    goals: list[str] = []
    interests: list[str] = []
    people: list[str] = []

    def _add_unique(lst: list[str], val: str):
        v = (val or "").strip()
        if v and v not in lst:
            lst.append(v)

    for item in facts:
        cat = item.get("category", "fact")
        txt = item.get("text", "")
        if cat == "preference":
            _add_unique(prefs, txt)
        elif cat == "goal":
            _add_unique(goals, txt)
        elif cat == "interest":
            _add_unique(interests, txt)
        for ent in (item.get("entities") or []):
            if cat == "person":
                _add_unique(people, ent)

    profile["preferences"] = prefs[:40]
    profile["goals"] = goals[:40]
    profile["interests"] = interests[:40]
    if people:
        profile["important_people"] = people[:40]


def _is_evidence_eligible_for_stable(obs: dict, routing_status: str) -> bool:
    if not isinstance(obs, dict):
        return False
    if not is_observation_eligible(obs) or is_observation_expired(obs):
        return False
    meta = obs.get("metadata") or {}
    if meta.get("status") == "superseded":
        return False
    if routing_status == "ambiguous":
        return False
    text = str(obs.get("text") or "").strip()
    if not text or has_sensitive_data(text):
        return False

    intent = str(obs.get("intent") or "").strip().lower()
    if is_inquiry_intent(intent):
        return False
    confirmations = int(meta.get("confirmations") or 1)
    explicit = bool(_EXPLICIT_REMEMBER_RE.search(text))

    if intent in {"preference", "goal", "decision"}:
        return True
    if explicit:
        return True
    if routing_status in {"matched", "promoted"} and intent in {"fact", "update", "statement"}:
        return True
    if confirmations >= 2:
        return True
    return False


def derive_stable_memory_from_observation(
    obs: dict,
    routing_status: str,
    episode: dict | None = None,
) -> dict | None:
    """Promote/update a derived Stable Memory entry in user_profiles if evidence gates pass."""
    if not _is_evidence_eligible_for_stable(obs, routing_status):
        return None

    with tenant_lock():
        profile = load_user_profile()
        facts = profile.setdefault("facts", [])
        if not isinstance(facts, list):
            facts = []
            profile["facts"] = facts

        meta = obs.get("metadata") or {}
        cat = _classify_category(obs)
        entities = [str(e).strip() for e in (obs.get("entities") or []) if str(e).strip()]
        topics = [str(t).strip() for t in (obs.get("topics") or []) if str(t).strip()]
        attr = infer_observation_attribute(
            text=obs.get("text"),
            topics=topics,
            entities=entities,
            explicit_attribute=meta.get("attribute"),
            intent=obs.get("intent"),
            remove_entities=meta.get("remove_entities"),
        )
        obs_id = obs.get("id", "")
        text = str(obs.get("text") or "").strip()
        cand_id = _make_item_id(cat, attr, entities, text)
        now = get_current_time()

        # Look for matching active item to update/reinforce
        obs_ent_canon = canonicalize_tokens(entities, use_profile=True)
        matched_idx = None
        for idx, item in enumerate(facts):
            if not isinstance(item, dict) or item.get("status", "active") != "active":
                continue
            if item.get("id") == cand_id:
                matched_idx = idx
                break
            if attr and item.get("attribute") == attr and obs_ent_canon:
                item_ent_canon = canonicalize_tokens(item.get("entities"), use_profile=True)
                if obs_ent_canon & item_ent_canon:
                    matched_idx = idx
                    break

        if matched_idx is not None:
            existing = facts[matched_idx]
            src_ids = list(existing.get("source_obs_ids") or [])
            if obs_id and obs_id not in src_ids:
                src_ids.append(obs_id)
            existing["source_obs_ids"] = src_ids
            # Do not replace a fuller statement with a shorter vague follow-up unless it's an update
            obs_intent = str(obs.get("intent") or "").strip().lower()
            if obs_intent == "update" or attr or len(text) >= len(existing.get("text") or ""):
                existing["text"] = text
            existing["entities"] = entities or existing.get("entities", [])
            existing["topics"] = topics or existing.get("topics", [])
            existing["episode_id"] = (episode or {}).get("episode_id") or existing.get("episode_id")
            existing["confirmations"] = max(int(existing.get("confirmations") or 1) + 1, int(meta.get("confirmations") or 1))
            existing["confidence"] = round(min(1.0, max(float(existing.get("confidence") or 0.8), float(meta.get("confidence") or 0.9))), 3)
            existing["updated_at"] = now
            target_item = existing
        else:
            target_item = {
                "id": cand_id,
                "category": cat,
                "text": text,
                "attribute": attr,
                "entities": entities,
                "topics": topics,
                "source_obs_ids": [obs_id] if obs_id else [],
                "episode_id": (episode or {}).get("episode_id"),
                "confirmations": max(1, int(meta.get("confirmations") or 1)),
                "confidence": round(float(meta.get("confidence") or 0.9), 3),
                "status": "active",
                "pinned": bool(_EXPLICIT_REMEMBER_RE.search(text)),
                "updated_at": now,
            }
            facts.append(target_item)
            if len(facts) > _MAX_STABLE_ITEMS:
                # Drop oldest unpinned inactive items first
                facts.sort(key=lambda x: (x.get("status") == "active", x.get("pinned", False), x.get("updated_at") or ""), reverse=True)
                profile["facts"] = facts[:_MAX_STABLE_ITEMS]

        _rebuild_summary_lists(profile)
        save_user_profile(profile)
        return target_item


def sync_stable_memory_on_supersede(superseded_obs_ids: list[str] | None) -> int:
    """Deactivate derived Stable Memory items whose supporting observations were all superseded."""
    if not superseded_obs_ids:
        return 0
    sup_set = {str(o).strip() for o in superseded_obs_ids if str(o).strip()}
    if not sup_set:
        return 0
    with tenant_lock():
        profile = load_user_profile()
        facts = profile.get("facts") or []
        changed = 0
        for item in facts:
            if not isinstance(item, dict) or item.get("status", "active") != "active":
                continue
            src_ids = list(item.get("source_obs_ids") or [])
            remaining = [oid for oid in src_ids if oid not in sup_set]
            if len(remaining) != len(src_ids):
                item["source_obs_ids"] = remaining
                if not remaining and not item.get("pinned"):
                    item["status"] = "superseded"
                    item["updated_at"] = get_current_time()
                changed += 1
        if changed:
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
        return changed


def remove_stable_memory_for_obs(obs_id: str) -> int:
    """Clean up derived Stable Memory references when an observation is forgotten via james_forget."""
    if not obs_id:
        return 0
    with tenant_lock():
        profile = load_user_profile()
        facts = profile.get("facts") or []
        new_facts = []
        changed = 0
        for item in facts:
            if not isinstance(item, dict):
                continue
            src_ids = list(item.get("source_obs_ids") or [])
            if obs_id in src_ids:
                changed += 1
                remaining = [oid for oid in src_ids if oid != obs_id]
                if remaining:
                    item["source_obs_ids"] = remaining
                    item["updated_at"] = get_current_time()
                    new_facts.append(item)
                # else: drop derived entry cleanly because all backing evidence was forgotten
            else:
                new_facts.append(item)
        if changed:
            profile["facts"] = new_facts
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
        return changed


def list_stable_memory(include_inactive: bool = False) -> list[dict[str, Any]]:
    profile = load_user_profile() or {}
    facts = [f for f in (profile.get("facts") or []) if isinstance(f, dict)]
    if include_inactive:
        return facts
    return [f for f in facts if f.get("status", "active") == "active"]


def pin_stable_memory(
    text: str,
    category: str = "fact",
    entities: list[str] | None = None,
    attribute: str = "",
) -> dict:
    clean = (text or "").strip()
    if not clean:
        raise ValueError("text is required to pin stable memory.")
    if has_sensitive_data(clean):
        raise ValueError("Sensitive credentials or ID numbers cannot be saved in Stable Memory.")
    cat = category if category in {"preference", "goal", "fact", "person", "interest"} else "fact"
    ents = [str(e).strip() for e in (entities or []) if str(e).strip()]
    eff_attr = infer_observation_attribute(text=clean, entities=ents, explicit_attribute=attribute, intent=cat)
    item_id = _make_item_id(cat, eff_attr, ents, clean)
    now = get_current_time()

    with tenant_lock():
        profile = load_user_profile()
        facts = profile.setdefault("facts", [])
        existing = next((f for f in facts if isinstance(f, dict) and f.get("id") == item_id), None)
        if existing:
            existing["text"] = clean
            existing["category"] = cat
            existing["entities"] = ents or existing.get("entities", [])
            existing["attribute"] = eff_attr
            existing["status"] = "active"
            existing["pinned"] = True
            existing["confirmations"] = int(existing.get("confirmations") or 1) + 1
            existing["updated_at"] = now
            out = existing
        else:
            out = {
                "id": item_id,
                "category": cat,
                "text": clean,
                "attribute": eff_attr,
                "entities": ents,
                "topics": [],
                "source_obs_ids": [],
                "episode_id": None,
                "confirmations": 1,
                "confidence": 1.0,
                "status": "active",
                "pinned": True,
                "updated_at": now,
            }
            facts.append(out)
        _rebuild_summary_lists(profile)
        save_user_profile(profile)
        return out


def forget_stable_memory(item_id: str) -> bool:
    clean_id = (item_id or "").strip()
    if not clean_id:
        return False
    with tenant_lock():
        profile = load_user_profile()
        facts = profile.get("facts") or []
        new_facts = [f for f in facts if not (isinstance(f, dict) and f.get("id") == clean_id)]
        if len(new_facts) == len(facts):
            return False
        profile["facts"] = new_facts
        _rebuild_summary_lists(profile)
        save_user_profile(profile)
        return True


def retrieve_stable_memory(
    query_tokens: set[str],
    query_vec,
    top_k: int = 4,
    threshold: float = 0.25,
) -> list[dict[str, Any]]:
    """Rank active derived Stable Memory items relevant to the query."""
    items = list_stable_memory(include_inactive=False)
    if not items:
        return []

    aliases = get_active_aliases()
    canon_query = canonicalize_tokens(query_tokens, aliases=aliases)
    scored: list[dict[str, Any]] = []
    for item in items:
        txt = str(item.get("text") or "").strip()
        if not txt:
            continue
        item_vec = embed_text(f"{txt} {' '.join(item.get('entities') or [])}".strip())
        dense_sim = dense_vector_similarity(query_vec, item_vec) if (query_vec is not None and item_vec is not None) else 0.0

        item_tokens = canonicalize_tokens(
            list(tokenize(txt, aliases=aliases)) + list(item.get("entities") or []) + list(item.get("topics") or []),
            aliases=aliases,
        )
        lex_sim = (len(canon_query & item_tokens) / len(canon_query)) if canon_query else 0.0
        score = (0.75 * dense_sim) + (0.25 * lex_sim)
        if item.get("pinned"):
            score += 0.05
        if score >= threshold:
            scored.append({**item, "_relevance_score": round(score, 4)})

    scored.sort(key=lambda x: x["_relevance_score"], reverse=True)
    return scored[:top_k]
