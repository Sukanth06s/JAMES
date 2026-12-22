import os
import re
from datetime import datetime
from storage.db import (
    load_all_candidates,
    load_all_observations,
    append_candidate,
    update_candidate,
    delete_candidate,
    append_episode,
    generate_id,
)
from core.episode import create_episode, update_episode_with_observation
from core.observation import is_observation_eligible
from core.utils import get_current_time
from core.embeddings import embed_text, get_observation_vector, dense_vector_similarity
from core.registry import get_active_aliases
from core.retrieval import (
    _GENERIC_ENTITY_TOKENS,
    token_jaccard_similarity,
    clean_str_list,
    append_unique_ci,
    has_conflicting_entities,
    tokenize,
)

# ── Candidate settings (empirically tuned via 202-obs sweep) ──
SIMILARITY_THRESHOLD = 0.44
CANDIDATE_LOW_THRESHOLD = 0.35
CANDIDATE_DISJOINT_CAP = 0.38
CAND_CROSS_DOMAIN_CAP = 0.34
MIN_OBSERVATIONS_FOR_EPISODE = 3
MIN_PROMOTION_COHERENCE = 0.25
# Reviewer A & B consensus: keep 1-obs fast promotion DISABLED (shadow telemetry only)
ENABLE_FAST_EPISODE_PROMOTION = False

_EXPLICIT_REMEMBER_RE = re.compile(r"\b(remember that|always remember|note that|don't forget)\b", re.IGNORECASE)


def evaluate_fast_promotion_shadow(observation: dict) -> dict:
    """Shadow-only check: logs whether an observation would qualify for a fast stable-memory queue
    without skipping the Candidate layer into an Episode.
    """
    text = str(observation.get("text") or "")
    intent = str(observation.get("intent") or "").strip().lower()
    eligible = is_observation_eligible(observation)
    explicit = bool(_EXPLICIT_REMEMBER_RE.search(text))
    durable_intent = intent in {"decision", "preference", "goal"}
    would_qualify = bool(eligible and (explicit or durable_intent) and (observation.get("entities") or observation.get("topics")))
    return {
        "fast_promotion_enabled": ENABLE_FAST_EPISODE_PROMOTION,
        "would_queue_stable_shadow": would_qualify,
        "reason": "explicit_remember" if explicit else ("durable_intent" if durable_intent else "none"),
    }


# Parses a "YYYY-MM-DD HH:MM:SS" timestamp string safely.
def _parse_ts(ts: str):
    if not ts or not isinstance(ts, str):
        return None
    try:
        return datetime.strptime(ts.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


# Computes a logic-based similarity score between an observation and a candidate
# using dense vector cosine similarity (meta, seed/summary, and member vectors),
# generic-filtered token-level entity/topic Jaccard, and a bounded continuity bonus.
def calculate_score(
    observation,
    candidate,
    w_dense: float = 0.70,
    w_entity: float = 0.20,
    w_topic: float = 0.10,
    disjoint_cap: float = CANDIDATE_DISJOINT_CAP,
    aliases: dict | None = None,
    obs_vec=None,
):
    obs_topics = clean_str_list(observation.get("topics"))
    obs_entities = clean_str_list(observation.get("entities"))
    obs_text = str(observation.get("text") or "")
    obs_time = _parse_ts(observation.get("timestamp", ""))

    if obs_vec is None:
        obs_repr = f"{obs_text} {' '.join(obs_topics)} {' '.join(obs_entities)}".strip()
        obs_vec = embed_text(obs_repr)

    table = aliases if aliases is not None else get_active_aliases()

    cand_topics = clean_str_list(candidate.get("topics"))
    cand_participants = clean_str_list(candidate.get("participants"))
    cand_repr = f"{' '.join(cand_topics)} {' '.join(cand_participants)}".strip()
    cand_vec = embed_text(cand_repr)

    meta_dense_sim = (
        dense_vector_similarity(obs_vec, cand_vec)
        if (obs_vec is not None and cand_vec is not None)
        else 0.0
    )

    # Separate seed/summary embedding similarity (captures text context before promotion)
    cand_summary = candidate.get("summary") or (candidate.get("metadata") or {}).get("summary", "")
    summary_dense_sim = 0.0
    if obs_vec is not None and cand_summary:
        sum_vec = embed_text(cand_summary)
        if sum_vec is not None:
            summary_dense_sim = dense_vector_similarity(obs_vec, sum_vec)

    member_dense_sim = 0.0
    if obs_vec is not None:
        for member_id in candidate.get("related_observations", [])[-5:]:
            member_vec = get_observation_vector(member_id)
            if member_vec is not None:
                sim = dense_vector_similarity(obs_vec, member_vec)
                if sim > member_dense_sim:
                    member_dense_sim = sim

    dense_sim = max(meta_dense_sim, summary_dense_sim, member_dense_sim)
    entity_jaccard = token_jaccard_similarity(
        obs_entities, cand_participants, ignore_generic_entities=True, aliases=table
    )
    topic_jaccard = token_jaccard_similarity(obs_topics, cand_topics, aliases=table)

    # Re-normalize when obs_entities is empty so rush/minimal observations aren't penalized by 0.20
    if obs_entities:
        score = (w_dense * dense_sim) + (w_entity * entity_jaccard) + (w_topic * topic_jaccard)
    else:
        w_no_ent_topic = w_topic / (w_dense + w_topic) if (w_dense + w_topic) > 0 else 0.125
        score = ((1.0 - w_no_ent_topic) * dense_sim) + (w_no_ent_topic * topic_jaccard)

    cand_time = _parse_ts(candidate.get("last_updated", ""))
    if obs_time and cand_time and (dense_sim >= 0.35 or entity_jaccard > 0.0):
        if abs((obs_time - cand_time).total_seconds()) <= 600:
            score += 0.05

    # Disjoint-entity & conflicting-team guard: if teams conflict or have zero specific overlap
    # and weak narrative similarity (< 0.58), cap score so it asks user clarification
    # instead of silently merging (e.g. Vijay/Suraj drones vs Sneha/Gouri drones, or shared-owner conflicts).
    narrative_sim = max(summary_dense_sim, member_dense_sim)
    obs_remove_entities = clean_str_list((observation.get("metadata") or {}).get("remove_entities"))
    entity_conflict = has_conflicting_entities(
        obs_entities, cand_participants, ignore_generic_entities=True, aliases=table
    )
    if entity_conflict and not obs_remove_entities and narrative_sim < 0.58:
        score = min(score, disjoint_cap)

    # Wave 2 cross-domain guard: prevent completely unrelated candidate topics from triggering
    # unnecessary candidate-level ambiguity prompts when narrative overlap is weak.
    if obs_topics and cand_topics and topic_jaccard == 0.0 and dense_sim < 0.45 and not obs_remove_entities:
        score = min(score, CAND_CROSS_DOMAIN_CAP)

    return score


# ── Candidate creation ───────────────────────────────────

# Creates and persists a new provisional candidate from a single observation.
def create_candidate(observation):
    topics: list = []
    participants: list = []
    append_unique_ci(topics, observation.get("topics"))
    append_unique_ci(participants, observation.get("entities"))
    candidate = {
        "candidate_id": generate_id("cand"),
        "title": " / ".join(topics[:3]) or "General Context",
        "status": "candidate",
        "topics": topics,
        "participants": participants,
        "summary": (observation.get("text") or "")[:240],
        "related_observations": [observation["id"]],
        "created_at": get_current_time(),
        "last_updated": get_current_time(),
    }
    append_candidate(candidate)
    return candidate


# ── Candidate update ─────────────────────────────────────

# Attaches an observation to an existing candidate, merging unique topics, entities, and summary.
def update_candidate_with_observation(candidate, observation):
    append_unique_ci(candidate["topics"], observation.get("topics"))
    append_unique_ci(candidate["participants"], observation.get("entities"))

    obs_text = (observation.get("text") or "").strip()
    if obs_text and len(obs_text.split()) >= 4:
        prev_sum = (candidate.get("summary") or "").strip()
        if not prev_sum:
            candidate["summary"] = obs_text[:240]
        elif obs_text.lower() not in prev_sum.lower():
            first_clause = prev_sum.split(" | Latest: ")[0][:120].rstrip(".")
            candidate["summary"] = f"{first_clause}. | Latest: {obs_text[:130]}"

    if observation["id"] not in candidate["related_observations"]:
        candidate["related_observations"].append(observation["id"])
    candidate["last_updated"] = get_current_time()
    update_candidate(candidate)
    return candidate


# ── Candidate matching ───────────────────────────────────

# Evaluates an observation against existing candidates using 3-zone confidence:
# - "matched"   (score >= high_threshold): auto-attach to candidate
# - "ambiguous" (low_threshold <= score < high_threshold): ask user if same project
# - "unmatched" (score < low_threshold): create new candidate
def evaluate_candidate_match(
    observation,
    candidates,
    high_threshold: float = SIMILARITY_THRESHOLD,
    low_threshold: float = CANDIDATE_LOW_THRESHOLD,
    w_dense: float = 0.70,
    w_entity: float = 0.20,
    w_topic: float = 0.10,
    disjoint_cap: float = CANDIDATE_DISJOINT_CAP,
) -> dict:
    if not candidates:
        return {"decision": "unmatched", "candidate": None, "score": 0.0}

    best_candidate = None
    best_score = 0.0
    table = get_active_aliases()
    obs_repr = f"{str(observation.get('text') or '')} {' '.join(clean_str_list(observation.get('topics')))} {' '.join(clean_str_list(observation.get('entities')))}".strip()
    obs_vec = embed_text(obs_repr)
    for candidate in candidates:
        score = calculate_score(
            observation,
            candidate,
            w_dense=w_dense,
            w_entity=w_entity,
            w_topic=w_topic,
            disjoint_cap=disjoint_cap,
            aliases=table,
            obs_vec=obs_vec,
        )
        if score > best_score:
            best_score = score
            best_candidate = candidate

    rounded = round(best_score, 4)
    if best_candidate is not None and best_score >= high_threshold:
        return {"decision": "matched", "candidate": best_candidate, "score": rounded}
    if best_candidate is not None and best_score >= low_threshold:
        return {"decision": "ambiguous", "candidate": best_candidate, "score": rounded}
    return {"decision": "unmatched", "candidate": None, "score": rounded}


# Finds the best matching provisional candidate for an observation above SIMILARITY_THRESHOLD.
def find_matching_candidate(observation, candidates):
    best_candidate = None
    best_score = 0.0
    table = get_active_aliases()
    obs_repr = f"{str(observation.get('text') or '')} {' '.join(clean_str_list(observation.get('topics')))} {' '.join(clean_str_list(observation.get('entities')))}".strip()
    obs_vec = embed_text(obs_repr)

    for candidate in candidates:
        score = calculate_score(observation, candidate, aliases=table, obs_vec=obs_vec)
        if score > best_score:
            best_score = score
            best_candidate = candidate

    if best_candidate is not None and best_score >= SIMILARITY_THRESHOLD:
        return best_candidate
    return None


# ── Candidate promotion & pruning ────────────────────────

def check_candidate_coherence(candidate_observations: list[dict]) -> tuple[bool, float]:
    """Wave 2 promotion validation: ensure member observations form a coherent cluster
    (via shared topics/entities or >= MIN_PROMOTION_COHERENCE mean pairwise vector similarity).
    """
    if len(candidate_observations) < 2:
        return True, 1.0

    vecs = []
    for obs in candidate_observations:
        v = get_observation_vector(obs.get("id", ""))
        if v is None:
            rep = f"{obs.get('text', '')} {' '.join(obs.get('topics', []))} {' '.join(obs.get('entities', []))}".strip()
            v = embed_text(rep)
        if v is not None:
            vecs.append(v)

    pair_sims: list[float] = []
    for i in range(len(vecs)):
        for j in range(i + 1, len(vecs)):
            pair_sims.append(dense_vector_similarity(vecs[i], vecs[j]))

    mean_sim = round(sum(pair_sims) / len(pair_sims), 4) if pair_sims else 0.0

    # Check if at least two observations share a canonicalized non-generic topic or entity token
    aliases = get_active_aliases()
    shared_pair = False
    obs_topic_sets = [
        set().union(*(tokenize(t, aliases=aliases) for t in (o.get("topics") or []))) - _GENERIC_ENTITY_TOKENS
        if (o.get("topics") or []) else set()
        for o in candidate_observations
    ]
    obs_ent_sets = [
        set().union(*(tokenize(e, aliases=aliases) for e in (o.get("entities") or []))) - _GENERIC_ENTITY_TOKENS
        if (o.get("entities") or []) else set()
        for o in candidate_observations
    ]
    for i in range(len(candidate_observations)):
        for j in range(i + 1, len(candidate_observations)):
            if (obs_topic_sets[i] & obs_topic_sets[j]) or (obs_ent_sets[i] & obs_ent_sets[j]):
                shared_pair = True
                break
        if shared_pair:
            break

    is_coherent = bool(shared_pair or mean_sim >= MIN_PROMOTION_COHERENCE)
    return is_coherent, mean_sim


# Promotes a candidate into a permanent episode once it accumulates enough coherent observations,
# generating a concise title from its top topics.
def promote_candidate(candidate, observations: list | None = None):
    if observations is None:
        observations = load_all_observations()
    observation_ids = set(candidate.get("related_observations", []))

    candidate_observations = [
        observation
        for observation in observations
        if observation.get("id") in observation_ids and is_observation_eligible(observation)
    ]
    candidate_observations.sort(key=lambda o: (o.get("timestamp") or "", o.get("id") or ""))
    if len(candidate_observations) < MIN_OBSERVATIONS_FOR_EPISODE:
        return None

    coherent, coherence_score = check_candidate_coherence(candidate_observations)
    if not coherent:
        print(f"[candidate] Deferring promotion of {candidate.get('candidate_id')}: coherence={coherence_score:.4f} < {MIN_PROMOTION_COHERENCE}")
        return None

    episode = create_episode(candidate_observations[0])
    for observation in candidate_observations[1:]:
        episode = update_episode_with_observation(episode, observation)

    # Keep promoted episode title anchored to top 2 core topics
    if episode.get("topics"):
        episode["title"] = " / ".join(episode["topics"][:2])
    ep_meta = episode.setdefault("metadata", {})
    ep_meta["coherence_score"] = coherence_score
    ep_meta["promotion_obs_count"] = len(candidate_observations)

    append_episode(episode)
    delete_candidate(candidate["candidate_id"])
    return episode


# Removes stale unpromoted candidates older than max_age_days to prevent candidate clutter.
def prune_stale_candidates(max_age_days: int = 14) -> int:
    candidates = load_all_candidates()
    now = datetime.now()
    removed = 0

    for cand in candidates:
        ts = _parse_ts(cand.get("last_updated", "")) or _parse_ts(cand.get("created_at", ""))
        if ts is not None and (now - ts).days >= max_age_days:
            delete_candidate(cand["candidate_id"])
            removed += 1

    return removed


# ── Candidate processing ─────────────────────────────────

# Routes an observation through the candidate layer: matches an existing candidate or
# creates a new one, and promotes it to an episode when MIN_OBSERVATIONS_FOR_EPISODE is reached.
def process_observation(
    observation,
    force_new: bool = False,
    candidates: list | None = None,
    pre_evaluated: dict | None = None,
    observations: list | None = None,
):
    if force_new:
        matching_candidate = None
    elif pre_evaluated is not None:
        matching_candidate = (
            pre_evaluated.get("candidate")
            if pre_evaluated.get("decision") == "matched"
            else None
        )
    else:
        if candidates is None:
            candidates = load_all_candidates()
        matching_candidate = find_matching_candidate(observation, candidates)

    if matching_candidate is None:
        candidate = create_candidate(observation)
        return {
            "status": "candidate",
            "candidate": candidate,
            "episode": None,
        }

    candidate = update_candidate_with_observation(matching_candidate, observation)

    if len(candidate["related_observations"]) >= MIN_OBSERVATIONS_FOR_EPISODE:
        prev_obs_count = int((candidate.get("metadata") or {}).get("deferred_obs_count") or -1)
        if prev_obs_count == len(candidate["related_observations"]):
            return {"status": "candidate", "candidate": candidate, "episode": None}
        episode = promote_candidate(candidate, observations=observations)
        if episode is not None:
            return {
                "status": "promoted",
                "candidate": None,
                "episode": episode,
            }
        # Cache obs count so incoherent candidates don't re-run O(N^2) checks on every turn
        candidate.setdefault("metadata", {})["deferred_obs_count"] = len(candidate["related_observations"])
        return {
            "status": "candidate",
            "candidate": candidate,
            "episode": None,
        }

    return {
        "status": "candidate",
        "candidate": candidate,
        "episode": None,
    }
