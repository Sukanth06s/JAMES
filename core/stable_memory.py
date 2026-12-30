"""
core/stable_memory.py
---------------------
Layer 3: Evidence-Gated Stable User Memory (Mem0 AUDN + Graphiti Bi-Temporal).

Combines the best of both worlds with ZERO extra LLM latency on the hot path:
1. Active Write-Time AUDN Lifecycle (ADD / UPDATE / SUPERSEDE / DELETE / NOOP):
   - Semantic neighborhood lookup using a cached contiguous (N, 384) float32 matrix.
   - Explicit negation / reversal / attribute-conflict resolution at write time so
     retrieval never hands the LLM contradicting active facts.
   - Optional host/extractor hints (`stable_fact`, `stable_action`) supported in-line.
2. Non-Destructive Bi-Temporal History:
   - Replaced/deleted facts stay auditable (`status="superseded"|"deleted"|"archived"`,
     `valid_from`, `valid_until`, `invalid_at`, `superseded_by`, `version`, `history[]`).
3. Evidence-Gated Promotion (No Profile Bloat):
   - Explicit pins/statements, durable intents (`preference`, `goal`, `decision`),
     corroborated facts (`confirmations >= 2`), and episode-backed active facts.
   - Protects user-pinned items from silent overwrite by inferred updates.
4. Soft Retention Archival:
   - Caps active unpinned items at 120 using recency x confidence x reinforcement,
     archiving instead of silently deleting, plus up to 200 history entries.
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

_EXPLICIT_REMEMBER_RE = re.compile(
    r"\b("
    r"remember that|always remember|always use|prefer|preference|my goal is|don't forget|"
    r"i always|i never|call me|my name is|i am based in|i live in|i work as|my timezone is"
    r")\b",
    re.IGNORECASE,
)

_NEGATION_DELETE_RE = re.compile(
    r"\b("
    r"no longer|stopped using|don't use|do not use|dont use|dropped|quit using|"
    r"removed from|switched off|never use|don't prefer|do not prefer|stop using|"
    r"not using .* anymore|no more"
    r")\b",
    re.IGNORECASE,
)

_TRANSITION_RE = re.compile(
    r"\b(?:switched|migrated|moved|changed|replaced|upgraded)\s+from\s+(.{2,40}?)\s+(?:to|with)\s+(.{2,40})",
    re.IGNORECASE,
)

_SPEC_VALUE_TOKEN_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(k|p|hz|khz|mhz|ghz|fps|ms|s|sec|min|hr|hrs|h|m|cm|mm|km|kb|mb|gb|tb|usd|eur|inr|rs|v|a|w|mah|%|x)?\b",
    re.IGNORECASE,
)
_EXPLICIT_REPLACE_CUE_RE = re.compile(
    r"\b(?:not\s+[a-z0-9_-]{2,20}|instead\s+of|rather\s+than|switched|changed|replaced|migrated|updated)\b",
    re.IGNORECASE,
)
_CONVERSATIONAL_CLARIFICATION_RE = re.compile(
    r"^\s*(?:i\s+meant\b|i\s+mean\b|sorry,?\s*i\s+meant\b|no,?\s*i\s+meant\b|yes,?\s*(?:for|the)\b|for\s+my\s+[\w\s-]{2,35}$)",
    re.IGNORECASE,
)

_VALID_CATEGORIES = {"preference", "goal", "fact", "person", "interest", "decision"}
_DURABLE_INTENTS = {"preference", "goal", "decision"}
_EPISODE_BACKED_INTENTS = {
    "fact", "update", "statement", "building", "implementing",
    "planning", "learning", "debugging", "researching", "testing",
}

_MAX_ACTIVE_STABLE_ITEMS = 120
_MAX_HISTORY_STABLE_ITEMS = 200
_MAX_CACHED_TENANTS = 64

_NOOP_SIM_THRESHOLD = 0.88
_UPDATE_SIM_THRESHOLD = 0.72
_CONFLICT_SIM_THRESHOLD = 0.45

_STABLE_VEC_LOCK = RLock()
# cache_key -> (tenant_rev, signature_hash, id_to_idx, matrix)
_STABLE_VEC_CACHE: "OrderedDict[str, tuple[int, str, dict[str, int], np.ndarray]]" = OrderedDict()


def _make_item_id(category: str, attribute: str, entities: list[str], text: str) -> str:
    ent_key = ",".join(sorted({e.strip().lower() for e in (entities or []) if str(e).strip()}))
    basis = f"{category}:{attribute}:{ent_key}" if (attribute and ent_key) else f"{category}:{text.strip().lower()[:80]}"
    return "sm_" + hashlib.sha1(basis.encode("utf-8")).hexdigest()[:10]


def _make_versioned_id(base_id: str, now: str, text: str) -> str:
    digest = hashlib.sha1(f"{base_id}:{now}:{text[:40]}".encode("utf-8")).hexdigest()[:10]
    return f"sm_{digest}"


def _item_repr(item: dict) -> str:
    txt = str(item.get("text") or "").strip()
    ents = " ".join(str(e).strip() for e in (item.get("entities") or []) if str(e).strip())
    return f"{txt} {ents}".strip()


def _classify_category(obs: dict, explicit_category: str = "") -> str:
    if explicit_category in _VALID_CATEGORIES:
        return explicit_category
    intent = str(obs.get("intent") or "").strip().lower()
    if intent == "preference":
        return "preference"
    if intent == "goal":
        return "goal"
    if intent == "decision":
        return "decision"
    return "fact"


def _compute_evidence_tier(obs: dict, routing_status: str) -> str | None:
    """Return evidence tier string if observation passes evidence gating, else None."""
    if not isinstance(obs, dict):
        return None
    if not is_observation_eligible(obs) or is_observation_expired(obs):
        return None
    meta = obs.get("metadata") or {}
    if meta.get("status") == "superseded" or meta.get("conversational_only"):
        return None
    if routing_status == "ambiguous":
        return None
    text = str(obs.get("text") or "").strip()
    if not text or has_sensitive_data(text):
        return None

    intent = str(obs.get("intent") or "").strip().lower()
    if is_inquiry_intent(intent):
        return None
    if (
        _CONVERSATIONAL_CLARIFICATION_RE.match(text)
        and len(text.split()) <= 10
        and not _SPEC_VALUE_TOKEN_RE.search(text)
        and not (meta.get("stable_action") in {"add", "update", "delete"} and meta.get("stable_fact"))
    ):
        return None

    confirmations = int(meta.get("confirmations") or 1)
    if _EXPLICIT_REMEMBER_RE.search(text):
        return "explicit_stated"
    if intent in _DURABLE_INTENTS:
        return "durable_intent"
    if confirmations >= 2:
        return "corroborated"
    if routing_status in {"matched", "promoted"} and intent in _EPISODE_BACKED_INTENTS:
        return "episode_backed"
    if meta.get("stable_action") in {"add", "update", "delete"} and meta.get("stable_fact"):
        return "explicit_stated"
    return None


def _rebuild_summary_lists(profile: dict) -> None:
    """Keep legacy user_profiles summary arrays synced cleanly with active derived facts."""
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


def _retention_score(item: dict) -> float:
    """Rank unpinned active facts for soft archival (higher = keep)."""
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
    """Soft-archive lowest-retention unpinned active facts past cap; trim oldest history past 200."""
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
        to_archive = unpinned[keep_budget:]
        for item in to_archive:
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


def _invalidate_stable_vector_cache() -> None:
    key = get_vector_cache_key()
    with _STABLE_VEC_LOCK:
        _STABLE_VEC_CACHE.pop(key, None)


def _get_stable_matrix(items: list[dict]) -> tuple[dict[str, int], np.ndarray]:
    """Return cached contiguous (N, D) float32 matrix for the given stable memory items."""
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


def _is_negation_or_delete(text: str, explicit_action: str = "") -> bool:
    if (explicit_action or "").strip().lower() == "delete":
        return True
    return bool(_NEGATION_DELETE_RE.search(text or ""))


def _extract_transition_old_term(text: str) -> str:
    m = _TRANSITION_RE.search(text or "")
    if not m:
        return ""
    return m.group(1).strip(" .,;:").lower()


def _extract_value_tokens(text: str) -> set[str]:
    """Extract normalized numeric/unit spec tokens (e.g. '4k', '1080p', '60fps', '50000') for conflict diffing."""
    vals: set[str] = set()
    for num, unit in _SPEC_VALUE_TOKEN_RE.findall(text or ""):
        vals.add(f"{num}{(unit or '').lower()}")
    return vals


def _has_value_or_state_contradiction(
    new_text: str,
    raw_text: str,
    old_text: str,
    obs_intent: str = "",
    hint_action: str = "",
    old_term: str = "",
) -> bool:
    """Detect value/spec updates (e.g. 4k -> 1080p) so high cosine similarity never degrades into NOOP."""
    if old_term or obs_intent == "update" or hint_action == "update":
        return True
    if _EXPLICIT_REPLACE_CUE_RE.search(raw_text or ""):
        return True
    new_vals = _extract_value_tokens(f"{raw_text} {new_text}")
    old_vals = _extract_value_tokens(old_text)
    if new_vals != old_vals and (new_vals or old_vals):
        # e.g. '4k, 60fps' vs '1080p, 60fps' (one changed, or value swapped)
        return True
    return False


def _is_expired_item(item: dict) -> bool:
    vu = item.get("valid_until")
    if not vu:
        return False
    return is_observation_expired({"metadata": {"valid_until": vu}})


def derive_stable_memory_from_observation(
    obs: dict,
    routing_status: str,
    episode: dict | None = None,
) -> dict | None:
    """Apply Mem0-style AUDN + Graphiti bi-temporal lifecycle to Stable User Memory.

    Returns the resulting active/updated/deleted/noop record (annotated with
    `last_audn_action` and `last_audn_reason`), or None if evidence gates reject.
    """
    evidence_tier = _compute_evidence_tier(obs, routing_status)
    if evidence_tier is None:
        return None

    meta = obs.get("metadata") or {}
    hint_action = str(meta.get("stable_action") or "").strip().lower()
    if hint_action == "noop" or hint_action == "none":
        hint_action = ""
    hint_fact = str(meta.get("stable_fact") or "").strip()

    raw_text = str(obs.get("text") or "").strip()
    text = hint_fact if (hint_fact and not has_sensitive_data(hint_fact)) else raw_text
    cat = _classify_category(obs)
    entities = [str(e).strip() for e in (obs.get("entities") or []) if str(e).strip()]
    topics = [str(t).strip() for t in (obs.get("topics") or []) if str(t).strip()]
    attr = infer_observation_attribute(
        text=text,
        topics=topics,
        entities=entities,
        explicit_attribute=meta.get("attribute"),
        intent=obs.get("intent"),
        remove_entities=meta.get("remove_entities"),
    )
    obs_id = str(obs.get("id") or "")
    obs_intent = str(obs.get("intent") or "").strip().lower()
    obs_conf = float(meta.get("confidence") or 0.9)
    obs_confs = max(1, int(meta.get("confirmations") or 1))
    valid_until = meta.get("valid_until") or None
    now = get_current_time()

    with tenant_lock():
        profile = load_user_profile()
        facts = profile.setdefault("facts", [])
        if not isinstance(facts, list):
            facts = []
            profile["facts"] = facts

        active_facts = [
            f for f in facts
            if isinstance(f, dict) and f.get("status", "active") == "active"
        ]
        aliases = get_active_aliases()
        obs_ent_canon = canonicalize_tokens(entities, aliases=aliases)
        obs_tokens = tokenize(text, aliases=aliases)
        cand_id = _make_item_id(cat, attr, entities, text)
        cand_vec = embed_text(f"{text} {' '.join(entities)}".strip())
        sim_map = _score_neighbors(cand_vec, active_facts)

        # Rank active semantic neighbors (top 5)
        neighbors: list[tuple[float, dict]] = []
        for item in active_facts:
            sim = sim_map.get(str(item.get("id") or ""), 0.0)
            neighbors.append((sim, item))
        neighbors.sort(key=lambda pair: pair[0], reverse=True)
        top_neighbors = neighbors[:5]

        # ── D: DELETE (explicit negation / reversal) ──────────────────────────
        is_delete_stmt = _is_negation_or_delete(raw_text, explicit_action=hint_action)
        old_term = _extract_transition_old_term(raw_text)

        if is_delete_stmt and not old_term:
            deleted_any = []
            for sim, item in top_neighbors:
                # Only protect manually pinned items (explicit_pin) unless caller explicitly asked stable_action='delete'
                if item.get("evidence_tier") == "explicit_pin" and hint_action != "delete":
                    continue
                item_ent_canon = canonicalize_tokens(item.get("entities"), aliases=aliases)
                shared_ent = bool(obs_ent_canon and (obs_ent_canon & item_ent_canon))
                # If negation names entities (e.g. "no longer use Docker"), require matching entity
                # or very high semantic similarity (>= 0.72) so unrelated preferences (e.g. PostgreSQL) survive.
                if obs_ent_canon:
                    should_delete = shared_ent and (sim >= 0.25 or (attr and item.get("attribute") == attr)) or sim >= 0.72
                else:
                    should_delete = sim >= _UPDATE_SIM_THRESHOLD
                if should_delete:
                    item["status"] = "deleted"
                    item["pinned"] = False
                    item["invalid_at"] = now
                    item["updated_at"] = now
                    item["last_audn_action"] = "DELETE"
                    item["last_audn_reason"] = (
                        f"Invalidated by negation/removal statement ({obs_id or 'obs'}, sim={sim:.2f})."
                    )
                    deleted_any.append(item)
            if deleted_any:
                _rebuild_summary_lists(profile)
                save_user_profile(profile)
                _invalidate_stable_vector_cache()
                return deleted_any[0]

        # ── Check exact / semantic matches for NOOP, SUPERSEDE, UPDATE ────────
        norm_new = text.strip().lower()
        exact_match = next(
            (item for item in active_facts if str(item.get("text") or "").strip().lower() == norm_new),
            None,
        )
        if exact_match is not None:
            src_ids = list(exact_match.get("source_obs_ids") or [])
            if obs_id and obs_id not in src_ids:
                src_ids.append(obs_id)
            exact_match["source_obs_ids"] = src_ids
            exact_match["confirmations"] = max(int(exact_match.get("confirmations") or 1) + 1, obs_confs)
            exact_match["confidence"] = round(min(1.0, max(float(exact_match.get("confidence") or 0.8), obs_conf) + 0.02), 3)
            exact_match["updated_at"] = now
            exact_match["last_audn_action"] = "NOOP"
            exact_match["last_audn_reason"] = f"Exact duplicate reinforced (confirmations={exact_match['confirmations']})."
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
            return exact_match

        best_sim, best_item = top_neighbors[0] if top_neighbors else (0.0, None)
        best_has_conflict = (
            _has_value_or_state_contradiction(
                new_text=text,
                raw_text=raw_text,
                old_text=str(best_item.get("text") or ""),
                obs_intent=obs_intent,
                hint_action=hint_action,
                old_term=old_term,
            )
            if best_item is not None
            else False
        )

        # NOOP: semantically identical (>= 0.88) ONLY when values/specs and state match (no update/spec change)
        if best_item is not None and best_sim >= _NOOP_SIM_THRESHOLD and not best_has_conflict:
            src_ids = list(best_item.get("source_obs_ids") or [])
            if obs_id and obs_id not in src_ids:
                src_ids.append(obs_id)
            best_item["source_obs_ids"] = src_ids
            best_item["confirmations"] = max(int(best_item.get("confirmations") or 1) + 1, obs_confs)
            best_item["confidence"] = round(min(1.0, max(float(best_item.get("confidence") or 0.8), obs_conf) + 0.02), 3)
            best_item["updated_at"] = now
            best_item["last_audn_action"] = "NOOP"
            best_item["last_audn_reason"] = (
                f"Semantically identical to {best_item['id']} (sim={best_sim:.2f}); reinforced confirmations={best_item['confirmations']}."
            )
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
            return best_item

        # SUPERSEDE (bi-temporal conflict resolution):
        # 1. Explicit "switched/migrated from X to Y" matching neighbor mentioning X
        # 2. High-similarity spec/value conflict (e.g. 4k -> 1080p at sim=0.95)
        # 3. Same non-empty attribute + overlapping canonical entity (or same base id)
        conflict_targets: list[tuple[dict, str]] = []
        if old_term:
            old_tokens = tokenize(old_term, aliases=aliases)
            for sim, item in top_neighbors:
                item_tokens = tokenize(str(item.get("text") or ""), aliases=aliases) | canonicalize_tokens(
                    item.get("entities"), aliases=aliases
                )
                if (old_tokens and (old_tokens & item_tokens)) or old_term in str(item.get("text") or "").lower():
                    conflict_targets.append((item, f"transition_from='{old_term}'"))

        if not conflict_targets:
            for sim, item in top_neighbors:
                item_id = str(item.get("id") or "")
                item_attr = str(item.get("attribute") or "")
                item_ent_canon = canonicalize_tokens(item.get("entities"), aliases=aliases)
                same_id = item_id == cand_id
                same_attr_ent = bool(
                    attr and item_attr == attr
                    and (
                        (obs_ent_canon and (obs_ent_canon & item_ent_canon))
                        or (not obs_ent_canon and not item_ent_canon and item.get("category") == cat)
                    )
                )
                val_conflict = (
                    sim >= _UPDATE_SIM_THRESHOLD
                    and _has_value_or_state_contradiction(
                        new_text=text,
                        raw_text=raw_text,
                        old_text=str(item.get("text") or ""),
                        obs_intent=obs_intent,
                        hint_action=hint_action,
                        old_term=old_term,
                    )
                )
                if same_id or val_conflict or (same_attr_ent and (obs_intent == "update" or hint_action == "update" or sim < _UPDATE_SIM_THRESHOLD)):
                    # Never silently supersede a pinned preference via casual inferred remark
                    if item.get("pinned") and evidence_tier not in {"explicit_stated"} and obs_intent != "update":
                        continue
                    reason_tag = (
                        "same_id_conflict"
                        if same_id
                        else ("value_spec_update" if val_conflict else f"attribute_conflict({attr})")
                    )
                    conflict_targets.append((item, reason_tag))

        if conflict_targets:
            primary_old, conflict_tag = conflict_targets[0]
            # Check if this is actually an enrichment/UPDATE rather than a contradiction
            if (
                not old_term
                and not is_delete_stmt
                and not best_has_conflict
                and obs_intent != "update"
                and hint_action != "update"
                and best_item is primary_old
                and best_sim >= _UPDATE_SIM_THRESHOLD
                and primary_old.get("category") == cat
            ):
                src_ids = list(primary_old.get("source_obs_ids") or [])
                if obs_id and obs_id not in src_ids:
                    src_ids.append(obs_id)
                prev_text = str(primary_old.get("text") or "")
                hist = list(primary_old.get("history") or [])
                if len(text) >= len(prev_text) and text != prev_text:
                    hist.append({"text": prev_text, "replaced_at": now, "version": int(primary_old.get("version") or 1)})
                    primary_old["history"] = hist[-5:]
                    primary_old["text"] = text
                    primary_old["version"] = int(primary_old.get("version") or 1) + 1
                primary_old["entities"] = entities or primary_old.get("entities", [])
                primary_old["topics"] = topics or primary_old.get("topics", [])
                primary_old["source_obs_ids"] = src_ids
                primary_old["episode_id"] = (episode or {}).get("episode_id") or primary_old.get("episode_id")
                primary_old["confirmations"] = max(int(primary_old.get("confirmations") or 1) + 1, obs_confs)
                primary_old["confidence"] = round(min(1.0, max(float(primary_old.get("confidence") or 0.8), obs_conf)), 3)
                if valid_until:
                    primary_old["valid_until"] = valid_until
                primary_old["updated_at"] = now
                primary_old["last_audn_action"] = "UPDATE"
                primary_old["last_audn_reason"] = f"Refined {primary_old['id']} (sim={best_sim:.2f}, {conflict_tag})."
                _rebuild_summary_lists(profile)
                save_user_profile(profile)
                _invalidate_stable_vector_cache()
                return primary_old

            # True bi-temporal SUPERSEDE: preserve old version non-destructively
            new_id = _make_versioned_id(cand_id, now, text)
            if any(f.get("id") == new_id for f in facts):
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
                sup_ids.append(old_item["id"])

            new_item = {
                "id": new_id,
                "category": cat,
                "text": text,
                "attribute": attr,
                "entities": entities,
                "topics": topics,
                "source_obs_ids": [obs_id] if obs_id else [],
                "episode_id": (episode or {}).get("episode_id"),
                "confirmations": obs_confs,
                "confidence": round(min(1.0, obs_conf), 3),
                "evidence_tier": evidence_tier,
                "status": "active",
                "pinned": bool(evidence_tier == "explicit_stated" and _EXPLICIT_REMEMBER_RE.search(raw_text)),
                "valid_from": now,
                "valid_until": valid_until,
                "invalid_at": None,
                "superseded_by": None,
                "supersedes": sup_ids,
                "version": old_version + 1,
                "history": [],
                "created_at": now,
                "updated_at": now,
                "last_accessed_at": None,
                "access_count": 0,
                "last_audn_action": "SUPERSEDE",
                "last_audn_reason": f"Created v{old_version + 1} superseding {', '.join(sup_ids)} ({conflict_tag}).",
            }
            facts.append(new_item)
            _enforce_retention_caps(profile, now)
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
            _invalidate_stable_vector_cache()
            return new_item

        # ── U: UPDATE (high semantic similarity refinement in same category) ──
        if (
            best_item is not None
            and best_sim >= _UPDATE_SIM_THRESHOLD
            and best_item.get("category") == cat
            and (not attr or not best_item.get("attribute") or best_item.get("attribute") == attr)
        ):
            if not (best_item.get("pinned") and evidence_tier not in {"explicit_stated"}):
                src_ids = list(best_item.get("source_obs_ids") or [])
                if obs_id and obs_id not in src_ids:
                    src_ids.append(obs_id)
                prev_text = str(best_item.get("text") or "")
                hist = list(best_item.get("history") or [])
                if len(text) > len(prev_text):
                    hist.append({"text": prev_text, "replaced_at": now, "version": int(best_item.get("version") or 1)})
                    best_item["history"] = hist[-5:]
                    best_item["text"] = text
                    best_item["version"] = int(best_item.get("version") or 1) + 1
                best_item["source_obs_ids"] = src_ids
                best_item["entities"] = list(dict.fromkeys(list(best_item.get("entities") or []) + entities))
                best_item["topics"] = list(dict.fromkeys(list(best_item.get("topics") or []) + topics))
                best_item["episode_id"] = (episode or {}).get("episode_id") or best_item.get("episode_id")
                best_item["confirmations"] = max(int(best_item.get("confirmations") or 1) + 1, obs_confs)
                best_item["confidence"] = round(min(1.0, max(float(best_item.get("confidence") or 0.8), obs_conf)), 3)
                if valid_until:
                    best_item["valid_until"] = valid_until
                best_item["updated_at"] = now
                best_item["last_audn_action"] = "UPDATE"
                best_item["last_audn_reason"] = f"Enriched {best_item['id']} with related detail (sim={best_sim:.2f})."
                _rebuild_summary_lists(profile)
                save_user_profile(profile)
                _invalidate_stable_vector_cache()
                return best_item

        # ── A: ADD (novel evidence-gated durable fact) ────────────────────────
        final_id = cand_id
        if any(f.get("id") == final_id for f in facts):
            final_id = _make_versioned_id(cand_id, now, text)

        new_item = {
            "id": final_id,
            "category": cat,
            "text": text,
            "attribute": attr,
            "entities": entities,
            "topics": topics,
            "source_obs_ids": [obs_id] if obs_id else [],
            "episode_id": (episode or {}).get("episode_id"),
            "confirmations": obs_confs,
            "confidence": round(min(1.0, obs_conf), 3),
            "evidence_tier": evidence_tier,
            "status": "active",
            "pinned": bool(evidence_tier == "explicit_stated" and _EXPLICIT_REMEMBER_RE.search(raw_text)),
            "valid_from": now,
            "valid_until": valid_until,
            "invalid_at": None,
            "superseded_by": None,
            "supersedes": [],
            "version": 1,
            "history": [],
            "created_at": now,
            "updated_at": now,
            "last_accessed_at": None,
            "access_count": 0,
            "last_audn_action": "ADD",
            "last_audn_reason": f"Added via {evidence_tier} (nearest_sim={best_sim:.2f}).",
        }
        facts.append(new_item)
        _enforce_retention_caps(profile, now)
        _rebuild_summary_lists(profile)
        save_user_profile(profile)
        _invalidate_stable_vector_cache()
        return new_item


def sync_stable_memory_on_supersede(superseded_obs_ids: list[str] | None) -> int:
    """Deactivate derived Stable Memory items whose supporting observations were all superseded."""
    if not superseded_obs_ids:
        return 0
    sup_set = {str(o).strip() for o in superseded_obs_ids if str(o).strip()}
    if not sup_set:
        return 0
    now = get_current_time()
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
                    item["invalid_at"] = now
                    item["updated_at"] = now
                    item["last_audn_action"] = "SUPERSEDE"
                    item["last_audn_reason"] = "All supporting observations were superseded."
                changed += 1
        if changed:
            _rebuild_summary_lists(profile)
            save_user_profile(profile)
            _invalidate_stable_vector_cache()
        return changed


def remove_stable_memory_for_obs(obs_id: str) -> int:
    """Clean up derived Stable Memory references when an observation is forgotten."""
    if not obs_id:
        return 0
    now = get_current_time()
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
                if remaining or item.get("evidence_tier") == "explicit_pin":
                    item["source_obs_ids"] = remaining
                    item["updated_at"] = now
                    new_facts.append(item)
                # else: drop derived entry cleanly because all backing evidence was forgotten
            else:
                new_facts.append(item)
        if changed:
            profile["facts"] = new_facts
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
    cat = category if category in _VALID_CATEGORIES else "fact"
    ents = [str(e).strip() for e in (entities or []) if str(e).strip()]
    eff_attr = infer_observation_attribute(text=clean, entities=ents, explicit_attribute=attribute, intent=cat)
    item_id = _make_item_id(cat, eff_attr, ents, clean)
    now = get_current_time()

    with tenant_lock():
        profile = load_user_profile()
        facts = profile.setdefault("facts", [])
        existing = next((f for f in facts if isinstance(f, dict) and f.get("id") == item_id), None)
        if existing:
            prev_text = str(existing.get("text") or "")
            if prev_text and prev_text != clean:
                hist = list(existing.get("history") or [])
                hist.append({"text": prev_text, "replaced_at": now, "version": int(existing.get("version") or 1)})
                existing["history"] = hist[-5:]
                existing["version"] = int(existing.get("version") or 1) + 1
            existing["text"] = clean
            existing["category"] = cat
            existing["entities"] = ents or existing.get("entities", [])
            existing["attribute"] = eff_attr
            existing["status"] = "active"
            existing["pinned"] = True
            existing["evidence_tier"] = "explicit_pin"
            existing["invalid_at"] = None
            existing["confirmations"] = int(existing.get("confirmations") or 1) + 1
            existing["confidence"] = 1.0
            existing["updated_at"] = now
            existing["last_audn_action"] = "PIN"
            existing["last_audn_reason"] = "Explicitly pinned by user."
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
                "evidence_tier": "explicit_pin",
                "status": "active",
                "pinned": True,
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
                "last_audn_action": "PIN",
                "last_audn_reason": "Explicitly pinned by user.",
            }
            facts.append(out)
        _enforce_retention_caps(profile, now)
        _rebuild_summary_lists(profile)
        save_user_profile(profile)
        _invalidate_stable_vector_cache()
        return out


def forget_stable_memory(item_id: str, hard_delete: bool = False) -> bool:
    clean_id = (item_id or "").strip()
    if not clean_id:
        return False
    now = get_current_time()
    with tenant_lock():
        profile = load_user_profile()
        facts = profile.get("facts") or []
        if hard_delete:
            new_facts = [f for f in facts if not (isinstance(f, dict) and f.get("id") == clean_id)]
            if len(new_facts) == len(facts):
                return False
            profile["facts"] = new_facts
        else:
            target = next((f for f in facts if isinstance(f, dict) and f.get("id") == clean_id), None)
            if target is None or target.get("status") == "deleted":
                return False
            target["status"] = "deleted"
            target["pinned"] = False
            target["invalid_at"] = now
            target["updated_at"] = now
            target["last_audn_action"] = "DELETE"
            target["last_audn_reason"] = "Explicitly deleted by user."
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
    """Rank Stable User Memory items via cached (N, D) matrix matmul + canonical lexical/rare overlap + episode affinity."""
    raw_items = list_stable_memory(include_inactive=include_history)
    if not raw_items:
        return []
    items = [
        it for it in raw_items
        if include_history or (it.get("status", "active") == "active" and not _is_expired_item(it))
    ]
    if not items:
        return []

    aliases = get_active_aliases()
    canon_query = canonicalize_tokens(query_tokens, aliases=aliases)
    dense_map = _score_neighbors(query_vec, items)

    # Precompute canonical token doc-freq across active/visible stable items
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
            ep_affinity = 0.22

        conf = float(item.get("confidence") or 0.8)
        score = (0.68 * dense_sim) + (0.24 * lex_sim) + (0.08 * conf) + rare_bonus + ep_affinity
        if item.get("pinned"):
            score += 0.05
        if item.get("status", "active") != "active":
            score *= 0.85 if include_history else 0.50
        if score >= threshold:
            scored.append({**item, "_relevance_score": round(score, 4)})

    scored.sort(key=lambda x: x["_relevance_score"], reverse=True)
    return scored[:top_k]
