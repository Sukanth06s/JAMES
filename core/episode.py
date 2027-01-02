from datetime import datetime
from storage.db import (
    generate_id,
    load_all_episodes,
    load_all_observations,
    load_all_candidates,
    append_episode,
    update_episode,
    delete_episode,
    update_candidate,
    delete_candidate,
    tenant_lock,
)
from core.observation import validate_observation
from core.utils import get_current_time
from core.embeddings import embed_text, get_observation_vector, dense_vector_similarity
from core.registry import get_active_aliases
from core.retrieval import (
    token_jaccard_similarity,
    clean_str_list,
    append_unique_ci,
    has_conflicting_entities,
    compute_token_doc_freq,
    find_shared_anchor_tokens,
    is_inquiry_intent,
    tokenize,
)


# Truncates text cleanly on a word boundary so founding facts/names are never chopped mid-word.
def _truncate_word_safe(text: str, max_len: int) -> str:
    clean = (text or "").strip()
    if len(clean) <= max_len:
        return clean
    cut = clean[:max_len].rsplit(" ", 1)[0].rstrip(".,;:")
    return cut if cut else clean[:max_len].rstrip(".")


# Builds a stable, readable episode title anchored to the episode's core topics
# (first 2 topics) so follow-up subtopics never erase the original project identity.
def _build_episode_title(topics: list, participants: list) -> str:
    core_topics = [t for t in topics[:2] if str(t).strip()]
    if core_topics:
        base = " / ".join(core_topics)
        if participants:
            primary_entity = str(participants[0]).strip()
            if primary_entity and primary_entity.lower() not in base.lower():
                return f"{base} ({primary_entity})"
        return base
    if participants:
        return str(participants[0]).strip()
    return "General Context"


# Updates episode["metadata"] with a rolling "so far" summary, current_state,
# non-destructive past_participants removals, and an evolution timeline.
def _evolve_episode_metadata(
    episode: dict,
    observation: dict,
    extracted: dict | None = None
) -> None:
    meta = episode.setdefault("metadata", {})
    obs_meta = observation.get("metadata", {}) if isinstance(observation.get("metadata"), dict) else {}
    ext = extracted or {}
    # Never let read-only questions overwrite episode summaries, current_state, or remove participants
    if is_inquiry_intent(observation.get("intent")) or obs_meta.get("conversational_only"):
        return

    # 1. Handle non-destructive entity/participant removals (e.g., team or stack changes)
    remove_entities = ext.get("remove_entities") or obs_meta.get("remove_entities") or []
    if remove_entities:
        past = meta.setdefault("past_participants", [])
        remove_lower = {str(r).lower().strip() for r in remove_entities if str(r).strip()}
        kept = []
        removed_names = []
        for p in episode.get("participants", []):
            if str(p).lower().strip() in remove_lower:
                removed_names.append(p)
            else:
                kept.append(p)
        append_unique_ci(past, removed_names)
        episode["participants"] = kept
        evo = meta.setdefault("evolution", [])
        evo.append({
            "timestamp": observation.get("timestamp") or get_current_time(),
            "obs_id": observation.get("id"),
            "change": f"Removed/replaced: {', '.join(remove_entities)}",
        })

    # 2. Update rolling "so far" summary (embedded separately during retrieval)
    new_summary = (ext.get("summary") or obs_meta.get("summary") or "").strip()
    obs_text = (observation.get("text") or "").strip()
    if not new_summary and len(obs_text.split()) >= 4:
        new_summary = obs_text

    if new_summary:
        prev_summary = (meta.get("summary") or "").strip()
        active_entities = ", ".join(episode.get("participants", [])[:8])
        if not prev_summary:
            meta["summary"] = _truncate_word_safe(new_summary, 280)
        elif new_summary.lower() not in prev_summary.lower():
            active_part = f" | Active: {active_entities}" if active_entities else ""
            obs_intent = (observation.get("intent") or "").strip().lower()
            if obs_intent == "update" or obs_meta.get("attribute"):
                # Lead with the current authoritative state rather than stale superseded wording
                meta["summary"] = f"{_truncate_word_safe(new_summary, 220)}{active_part}"
            else:
                raw_origin = prev_summary.split(" | Active: ")[0].split(" | Latest: ")[0].rstrip(".")
                origin = _truncate_word_safe(raw_origin, 240)
                meta["summary"] = f"{origin}.{active_part} | Latest: {_truncate_word_safe(new_summary, 200)}"

    # 3. Track current active state separately from historical topics
    meta["current_state"] = {
        "topics": observation.get("topics", [])[:4],
        "entities": observation.get("entities", [])[:5],
        "intent": observation.get("intent", ""),
        "updated_at": observation.get("timestamp") or get_current_time(),
    }


# Creates and validates a new active episode dictionary seeded from a single unmatched observation.
def create_episode(observation: dict, extracted: dict | None = None) -> dict:
    """
    Create a new episode from a single observation.

    Called when no existing episode matches.
    """
    topics = clean_str_list(observation.get("topics"))
    participants = clean_str_list(observation.get("entities"))
    dedup_topics: list = []
    dedup_participants: list = []
    append_unique_ci(dedup_topics, topics)
    append_unique_ci(dedup_participants, participants)
    episode = {
        "episode_id": generate_id("ep"),
        "title": _build_episode_title(dedup_topics, dedup_participants),
        "status": "active",
        "topics": dedup_topics,
        "participants": dedup_participants,
        "related_observations": [
            observation["id"]
        ],
        "created_at": get_current_time(),
        "last_updated": get_current_time(),
        "metadata": {}
    }
    _evolve_episode_metadata(episode, observation, extracted=extracted)

    if not validate_episode(episode):
        raise ValueError("Invalid episode")

    return episode


# Validates that an episode dictionary has all required keys and proper list/dict types.
def validate_episode(episode):
    fields = ["episode_id", "title", "status", "topics", "participants", "related_observations", "created_at", "last_updated", "metadata"]
    for f in fields:
        if f not in episode:
            return False
    if not isinstance(episode["related_observations"], list):
        return False
    if not isinstance(episode["metadata"], dict):
        return False
    if not isinstance(episode["topics"], list):
        return False
    if not isinstance(episode["participants"], list):
        return False
    return True


# Links a new observation to an existing episode, evolves its title and rolling summary,
# handles non-destructive entity removals, and refreshes the last_updated timestamp.
_MAX_CORE_EPISODE_TOPICS = 12


def update_episode_with_observation(
    episode: dict,
    observation: dict,
    extracted: dict | None = None
) -> dict:
    if not validate_episode(episode):
        raise ValueError("Invalid episode")
    if not validate_observation(observation):
        raise ValueError("Invalid observation")

    # Keep episode core defining topics bounded so unrelated themes cannot snowball into 1 mega-episode
    existing_topics_lower = {str(t).strip().lower() for t in episode["topics"] if str(t).strip()}
    for topic in clean_str_list(observation.get("topics")):
        if topic.lower() in existing_topics_lower or len(episode["topics"]) >= _MAX_CORE_EPISODE_TOPICS:
            continue
        episode["topics"].append(topic)
        existing_topics_lower.add(topic.lower())

    append_unique_ci(episode["participants"], observation.get("entities"))

    if observation["id"] not in episode["related_observations"]:
        episode["related_observations"].append(observation["id"])

    _evolve_episode_metadata(episode, observation, extracted=extracted)
    episode["title"] = _build_episode_title(episode["topics"], episode["participants"])
    episode["last_updated"] = get_current_time()
    return episode


# Parses a "YYYY-MM-DD HH:MM:SS" timestamp string safely, returning None on invalid input.
def _parse_timestamp(ts: str) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        return datetime.strptime(ts.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


# Evaluates an observation against existing episodes using 3-zone confidence + margin guard:
# - "matched"   (score >= high_threshold AND clear margin over 2nd-best): auto-link
# - "ambiguous" (in [low_threshold, high_threshold) OR close tie < min_margin): ask user clarification
# - "unmatched" (score < low_threshold): send to candidate layer
def evaluate_episode_match(
    observation: dict,
    episodes: list,
    retrieved_context: list | None = None,
    high_threshold: float = 0.50,
    low_threshold: float = 0.35,
    min_margin: float = 0.08,
    w_dense: float = 0.65,
    w_entity: float = 0.12,
    w_topic: float = 0.23,
    max_total_bonus: float = 0.08,
    disjoint_cap: float = 0.45,
    narrative_override: float = 0.58,
    uncontested_threshold: float = 0.46,
) -> dict:
    if not episodes:
        return {
            "decision": "unmatched",
            "episode": None,
            "score": 0.0,
            "best_episode_id": None,
            "ambiguous_reason": None,
            "competing_episodes": [],
            "evaluations": [],
        }

    obs_topics = clean_str_list(observation.get("topics"))
    obs_entities = clean_str_list(observation.get("entities"))
    obs_text = str(observation.get("text") or "")
    obs_time = _parse_timestamp(observation.get("timestamp", ""))
    obs_remove_entities = clean_str_list((observation.get("metadata") or {}).get("remove_entities"))

    obs_repr = f"{obs_text} {' '.join(obs_topics)} {' '.join(obs_entities)}".strip()
    obs_vec = embed_text(obs_repr)

    retrieved_ep_ids = {
        ep.get("episode_id")
        for ep in (retrieved_context or [])
        if ep.get("episode_id") and ep.get("episode_id") != "standalone"
    }

    scored_pairs = []
    evaluations = []
    aliases = get_active_aliases()
    token_doc_freq = compute_token_doc_freq(episodes, aliases=aliases)
    corpus_size = len(episodes)

    for episode in episodes:
        ep_topics = clean_str_list(episode.get("topics"))
        ep_participants = clean_str_list(episode.get("participants"))
        ep_title = str(episode.get("title") or "")
        ep_summary = str((episode.get("metadata", {}) or {}).get("summary") or "")

        meta_dense_sim = 0.0
        if obs_vec is not None:
            # Embed episode metadata WITHOUT concatenating summary (avoids vector dilution)
            joined_topics = " / ".join(ep_topics)
            title_part = "" if ep_title == joined_topics else ep_title
            ep_repr = f"{title_part} {' '.join(ep_topics)} {' '.join(ep_participants)}".strip()
            ep_vec = embed_text(ep_repr)
            if ep_vec is not None:
                meta_dense_sim = dense_vector_similarity(obs_vec, ep_vec)

        # Separate summary embedding similarity (proven higher precision than concatenating)
        summary_dense_sim = 0.0
        if obs_vec is not None and ep_summary:
            sum_vec = embed_text(ep_summary)
            if sum_vec is not None:
                summary_dense_sim = dense_vector_similarity(obs_vec, sum_vec)

        # Separate founding similarity from trailing member similarity so conversational
        # segues across recent turns cannot bridge two unrelated themes into one mega-episode.
        rel_obs = episode.get("related_observations", []) or []
        founding_dense_sim = 0.0
        member_sims = []
        if obs_vec is not None:
            if rel_obs:
                f_vec = get_observation_vector(rel_obs[0])
                if f_vec is not None:
                    founding_dense_sim = dense_vector_similarity(obs_vec, f_vec)
            check_ids = list(rel_obs[-5:])
            if rel_obs and rel_obs[0] not in check_ids:
                check_ids.insert(0, rel_obs[0])
            for member_id in check_ids:
                member_vec = get_observation_vector(member_id)
                if member_vec is not None:
                    sim = dense_vector_similarity(obs_vec, member_vec)
                    member_sims.append((sim, member_id))

        member_sims.sort(key=lambda x: x[0], reverse=True)
        member_dense_sim = member_sims[0][0] if member_sims else 0.0
        best_member_obs_id = member_sims[0][1] if member_sims else None

        avg_top2_member_sim = (
            sum(s for s, _ in member_sims[:2]) / 2.0
            if len(member_sims) >= 2
            else 0.0
        )

        dense_sim = max(meta_dense_sim, summary_dense_sim, member_dense_sim)
        core_theme_sim = max(meta_dense_sim, summary_dense_sim, founding_dense_sim)
        entity_jaccard = token_jaccard_similarity(
            obs_entities, ep_participants, ignore_generic_entities=True, aliases=aliases
        )
        topic_jaccard = token_jaccard_similarity(obs_topics, ep_topics, aliases=aliases)

        anchor_info = find_shared_anchor_tokens(
            obs_topics, obs_entities, ep_topics, ep_participants, aliases=aliases
        )
        cross_anchors = anchor_info["cross"]
        rare_anchors: list[str] = []
        if corpus_size >= 2:
            rare_anchors = [t for t in anchor_info["union"] if token_doc_freq.get(t, 0) == 1]
        elif topic_jaccard >= 0.25 and dense_sim >= 0.25:
            rare_anchors = anchor_info["shared_topics"]
        active_anchors = sorted(set(cross_anchors) | set(rare_anchors))

        # Re-normalize weights when obs_entities is empty (e.g. rush/minimal messages)
        # so missing entities don't artificially cap the score at 0.80.
        if obs_entities:
            base_score = (w_dense * dense_sim) + (w_entity * entity_jaccard) + (w_topic * topic_jaccard)
        else:
            w_no_ent_topic = w_topic / (w_dense + w_topic) if (w_dense + w_topic) > 0 else 0.20
            base_score = ((1.0 - w_no_ent_topic) * dense_sim) + (w_no_ent_topic * topic_jaccard)

        # Cross-field project-anchor credit inside base_score so additive bonus cap stays <= 0.08.
        cross_anchor_boost = 0.0
        if cross_anchors:
            cross_anchor_boost = min(0.08, 0.06 + 0.02 * (len(cross_anchors) - 1))
            base_score += cross_anchor_boost

        retrieval_prior = 0.0
        if episode.get("episode_id") in retrieved_ep_ids and (dense_sim >= 0.30 or topic_jaccard > 0.0 or cross_anchors):
            retrieval_prior = 0.04

        recency_bonus = 0.0
        ep_time = _parse_timestamp(episode.get("last_updated", ""))
        if obs_time and ep_time and (dense_sim >= 0.35 or entity_jaccard > 0.0 or cross_anchors):
            delta_seconds = abs((obs_time - ep_time).total_seconds())
            if delta_seconds <= 600:
                recency_bonus = 0.05

        cohesion_bonus = 0.0
        if len(member_sims) >= 2 and avg_top2_member_sim >= 0.35:
            cohesion_bonus = min(0.05, round(0.08 * avg_top2_member_sim, 4))

        # Cap total additive bonuses so bonuses never overpower weak base similarity
        total_bonus = min(max_total_bonus, retrieval_prior + recency_bonus + cohesion_bonus)
        score = base_score + total_bonus

        # New-entity & conflicting-team project isolation guard
        # (fixes WB-4, generic-adjective traps, and EDGE-02 shared-owner conflicting teams):
        # When a cross-field or rare shared project anchor connects both sides, lift to the
        # ambiguous band instead of letting disjoint entities silently split the same project.
        narrative_sim = max(summary_dense_sim, member_dense_sim)
        entity_conflict = has_conflicting_entities(
            obs_entities, ep_participants, ignore_generic_entities=True, aliases=aliases
        )
        if entity_conflict and not obs_remove_entities and narrative_sim < narrative_override:
            if active_anchors:
                ambig_floor = min(disjoint_cap, low_threshold + 0.05)
                score = min(max(score, ambig_floor), disjoint_cap)
            else:
                score = min(score, disjoint_cap)

        # Never auto-match across unrelated domains solely because a recurring speaker/entity overlaps.
        # Compare against core_theme_sim rather than trailing turn-chaining when topic overlap is zero.
        if obs_topics and ep_topics and topic_jaccard == 0.0 and not cross_anchors and not obs_remove_entities:
            if core_theme_sim < 0.45 and len(rel_obs) >= 4:
                score = min(score, 0.34)
            elif core_theme_sim < 0.58:
                score = min(score, 0.44)

        # Prevent topic-less conversational streams with recurring speaker names from collapsing
        # unrelated themes into one mature episode via trailing turn-by-turn similarity.
        if (
            not obs_topics
            and not obs_remove_entities
            and not cross_anchors
            and len(rel_obs) >= 6
            and core_theme_sim < 0.58
        ):
            score = min(score, 0.34 if core_theme_sim < 0.48 else 0.44)

        # Require at least one shared entity or shared topic before auto-matching
        # (prevents boilerplate prefix similarity from merging unrelated projects)
        if entity_jaccard == 0.0 and topic_jaccard == 0.0:
            score = min(score, 0.44)

        # Require real semantic/topic correlation so additive bonuses alone never auto-link
        if dense_sim < 0.28 and topic_jaccard < 0.25:
            score = min(score, 0.45)

        obs_tok_topics = set().union(*(tokenize(t, aliases=aliases) for t in obs_topics)) if obs_topics else set()
        ep_tok_topics = set().union(*(tokenize(t, aliases=aliases) for t in ep_topics)) if ep_topics else set()
        obs_tok_ents = set().union(*(tokenize(e, aliases=aliases) for e in obs_entities)) if obs_entities else set()
        ep_tok_ents = set().union(*(tokenize(e, aliases=aliases) for e in ep_participants)) if ep_participants else set()
        shared_topics = sorted(obs_tok_topics & ep_tok_topics)
        shared_entities = sorted(obs_tok_ents & ep_tok_ents)

        evaluations.append({
            "episode_id": episode.get("episode_id"),
            "title": ep_title,
            "final_score": round(score, 4),
            "match_reasons": {
                "shared_topics": shared_topics,
                "shared_entities": shared_entities,
                "shared_anchors": active_anchors,
                "cross_field_anchors": cross_anchors,
                "rare_anchors": rare_anchors,
                "dense_sim": round(dense_sim, 4),
            },
            "metrics": {
                "meta_dense_sim": round(meta_dense_sim, 4),
                "summary_dense_sim": round(summary_dense_sim, 4),
                "member_dense_sim": round(member_dense_sim, 4),
                "best_member_obs_id": best_member_obs_id,
                "avg_top2_member_sim": round(avg_top2_member_sim, 4),
                "dense_sim": round(dense_sim, 4),
                "entity_jaccard": round(entity_jaccard, 4),
                "topic_jaccard": round(topic_jaccard, 4),
                "cross_anchor_boost": round(cross_anchor_boost, 4),
                "base_score": round(base_score, 4),
                "retrieval_prior": round(retrieval_prior, 4),
                "recency_bonus": round(recency_bonus, 4),
                "cohesion_bonus": round(cohesion_bonus, 4),
            },
        })
        scored_pairs.append((score, episode))

    evaluations.sort(key=lambda e: e["final_score"], reverse=True)
    scored_pairs.sort(key=lambda p: p[0], reverse=True)

    best_score, best_episode = scored_pairs[0]
    second_score, second_episode = scored_pairs[1] if len(scored_pairs) > 1 else (0.0, None)
    rounded_score = round(best_score, 4)

    # Margin-based ambiguity guard: if two episodes compete closely, ask user clarification
    if (
        best_episode is not None
        and second_episode is not None
        and best_score >= low_threshold
        and second_score >= low_threshold
        and (best_score - second_score) < min_margin
    ):
        return {
            "decision": "ambiguous",
            "episode": best_episode,
            "score": rounded_score,
            "best_episode_id": best_episode.get("episode_id"),
            "ambiguous_reason": "close_competition",
            "competing_episodes": [best_episode, second_episode],
            "evaluations": evaluations,
        }

    if best_episode is not None and (
        best_score >= high_threshold
        or (
            best_score >= uncontested_threshold
            and second_score < 0.25
            and (best_score - second_score) >= 0.25
            and (not obs_entities or evaluations[0]["metrics"]["entity_jaccard"] > 0.0)
        )
    ):
        return {
            "decision": "matched",
            "episode": best_episode,
            "score": rounded_score,
            "best_episode_id": best_episode.get("episode_id"),
            "ambiguous_reason": None,
            "competing_episodes": [],
            "evaluations": evaluations,
        }
    if best_episode is not None and best_score >= low_threshold:
        return {
            "decision": "ambiguous",
            "episode": best_episode,
            "score": rounded_score,
            "best_episode_id": best_episode.get("episode_id"),
            "ambiguous_reason": "gray_zone_confidence",
            "competing_episodes": [best_episode],
            "evaluations": evaluations,
        }
    return {
        "decision": "unmatched",
        "episode": None,
        "score": rounded_score,
        "best_episode_id": best_episode.get("episode_id") if best_episode else None,
        "ambiguous_reason": None,
        "competing_episodes": [],
        "evaluations": evaluations,
    }


# Backward-compatible wrapper returning the best matching episode if score >= match_threshold.
def find_matching_episode(
    observation: dict,
    episodes: list,
    match_threshold: float = 0.50
) -> dict | None:
    result = evaluate_episode_match(
        observation=observation,
        episodes=episodes,
        high_threshold=match_threshold,
        low_threshold=match_threshold,
        min_margin=0.0,
    )
    if result["decision"] == "matched":
        return result["episode"]
    return None


# Merges source_episode_id into target_episode_id (deduplicating topics, participants,
# past_participants, summaries, and related_observations) and deletes source_episode_id.
def merge_episodes(target_episode_id: str, source_episode_id: str) -> dict | None:
    if target_episode_id == source_episode_id:
        return None
    with tenant_lock():
        episodes = load_all_episodes()
        target = next((e for e in episodes if e.get("episode_id") == target_episode_id), None)
        source = next((e for e in episodes if e.get("episode_id") == source_episode_id), None)
        if not target or not source:
            return None

        append_unique_ci(target["topics"], source.get("topics"))
        append_unique_ci(target["participants"], source.get("participants"))

        t_meta = target.setdefault("metadata", {})
        s_meta = source.get("metadata") or {}
        if s_meta.get("past_participants"):
            past = t_meta.setdefault("past_participants", [])
            append_unique_ci(past, s_meta.get("past_participants"))
        # Always scrub combined past_participants (from BOTH target and source) out of active participants
        all_past = t_meta.get("past_participants") or []
        if all_past:
            past_lower = {str(p).strip().lower() for p in all_past}
            target["participants"] = [
                p for p in target["participants"] if str(p).strip().lower() not in past_lower
            ]

        s_sum = (s_meta.get("summary") or "").strip()
        t_sum = (t_meta.get("summary") or "").strip()
        if s_sum and s_sum.lower() not in t_sum.lower():
            t_meta["summary"] = _truncate_word_safe(f"{t_sum} | Merged: {s_sum}".strip(" |"), 320) if t_sum else s_sum

        combined_ids = list(target.get("related_observations", []))
        for oid in source.get("related_observations", []):
            if oid not in combined_ids:
                combined_ids.append(oid)
        all_obs_map = {o["id"]: o for o in load_all_observations() if o.get("id")}
        combined_ids.sort(key=lambda oid: (all_obs_map.get(oid, {}).get("timestamp") or "", oid))
        target["related_observations"] = combined_ids

        target["title"] = _build_episode_title(target["topics"], target["participants"])
        target["last_updated"] = get_current_time()
        update_episode(target)
        delete_episode(source_episode_id)
        from core.stable_memory import cleanup_episode_references
        cleanup_episode_references(source_episode_id)
        return target


def _rebuild_episode_from_remaining(ep: dict, all_obs_by_id: dict) -> None:
    """Rebuild an episode's topics, participants, title, and summary from its remaining observations."""
    remaining_ids = ep.get("related_observations") or []
    rem_obs = [all_obs_by_id[oid] for oid in remaining_ids if oid in all_obs_by_id]
    if rem_obs:
        rebuilt_topics: list = []
        rebuilt_parts: list = []
        for ro in rem_obs:
            append_unique_ci(rebuilt_topics, ro.get("topics"))
            append_unique_ci(rebuilt_parts, ro.get("entities"))
        past_lower = {
            str(p).strip().lower()
            for p in (ep.get("metadata") or {}).get("past_participants", [])
        }
        ep["topics"] = rebuilt_topics
        ep["participants"] = [p for p in rebuilt_parts if p.lower() not in past_lower]
        ep["title"] = _build_episode_title(ep["topics"], ep["participants"])
        ep.setdefault("metadata", {})["summary"] = _truncate_word_safe(rem_obs[-1].get("text", ""), 240)
    else:
        ep["topics"] = []
        ep["participants"] = []
        ep.setdefault("metadata", {})["summary"] = ""


def split_episode(episode_id: str, obs_ids: list[str], new_title: str = "") -> dict | None:
    """Split selected observation IDs out of an existing episode into a clean new episode."""
    move_set = {str(o).strip() for o in (obs_ids or []) if str(o).strip()}
    if not move_set:
        raise ValueError("obs_ids must be a non-empty list of observation IDs to split out.")

    with tenant_lock():
        episodes = load_all_episodes()
        src = next((e for e in episodes if e.get("episode_id") == episode_id), None)
        if src is None:
            raise ValueError(f"Episode '{episode_id}' not found.")

        src_rel = list(src.get("related_observations") or [])
        to_move = [oid for oid in src_rel if oid in move_set]
        if not to_move:
            raise ValueError("None of the specified obs_ids belong to this episode.")
        if len(to_move) >= len(src_rel):
            raise ValueError("Cannot move all observations out of the source episode; leave at least one.")

        all_obs = {o["id"]: o for o in load_all_observations() if o.get("id")}
        moved_obs = [all_obs[oid] for oid in to_move if oid in all_obs]
        if not moved_obs:
            raise ValueError("Could not find observation records for the selected IDs.")

        new_ep = create_episode(moved_obs[0])
        for o in moved_obs[1:]:
            new_ep = update_episode_with_observation(new_ep, o)
        if (new_title or "").strip():
            new_ep["title"] = new_title.strip()[:80]
        append_episode(new_ep)

        # Rebuild source episode topics/participants cleanly from remaining observations
        src["related_observations"] = [oid for oid in src_rel if oid not in move_set]
        _rebuild_episode_from_remaining(src, all_obs)
        src["last_updated"] = get_current_time()
        update_episode(src)
        return {"source_episode": src, "new_episode": new_ep}


def move_observation_to_episode(obs_id: str, target_episode_id: str) -> dict:
    """Move an observation from its current episode or candidate into target_episode_id."""
    with tenant_lock():
        all_obs_list = load_all_observations()
        all_obs = {o["id"]: o for o in all_obs_list if o.get("id")}
        obs = all_obs.get(obs_id)
        if obs is None:
            raise ValueError(f"Observation '{obs_id}' not found.")

        episodes = load_all_episodes()
        target = next((e for e in episodes if e.get("episode_id") == target_episode_id), None)
        if target is None:
            raise ValueError(f"Target episode '{target_episode_id}' not found.")

        removed_from = []
        for ep in episodes:
            if ep.get("episode_id") == target_episode_id:
                continue
            rel = ep.get("related_observations") or []
            if obs_id in rel:
                rem = [oid for oid in rel if oid != obs_id]
                if rem:
                    ep["related_observations"] = rem
                    _rebuild_episode_from_remaining(ep, all_obs)
                    ep["last_updated"] = get_current_time()
                    update_episode(ep)
                else:
                    # Remove empty zombie episode when its sole observation moves out
                    ep_id = ep.get("episode_id")
                    delete_episode(ep_id)
                    if ep_id:
                        from core.stable_memory import cleanup_episode_references
                        cleanup_episode_references(ep_id)
                removed_from.append(ep.get("episode_id"))

        for cand in load_all_candidates():
            rel = cand.get("related_observations") or []
            if obs_id in rel:
                rem = [oid for oid in rel if oid != obs_id]
                if rem:
                    cand["related_observations"] = rem
                    rem_obs = [all_obs[oid] for oid in rem if oid in all_obs]
                    if rem_obs:
                        c_topics: list = []
                        c_parts: list = []
                        for ro in rem_obs:
                            append_unique_ci(c_topics, ro.get("topics"))
                            append_unique_ci(c_parts, ro.get("entities"))
                        cand["topics"] = c_topics
                        cand["participants"] = c_parts
                        cand["title"] = " / ".join(c_topics[:3]) or cand.get("title") or "General Context"
                        cand["summary"] = _truncate_word_safe(rem_obs[-1].get("text", ""), 240)
                    cand["last_updated"] = get_current_time()
                    update_candidate(cand)
                else:
                    delete_candidate(cand["candidate_id"])
                removed_from.append(cand.get("candidate_id"))

        updated = update_episode_with_observation(target, obs)
        update_episode(updated)
        return {"observation_id": obs_id, "target_episode": updated, "removed_from": removed_from}
