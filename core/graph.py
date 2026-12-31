"""
core/graph.py
-------------
Shared live graph projection over JAMES's existing table/JSON memory stores.
Computes nodes, plain-English edges, health diagnostics (conflicts, weak links,
orphans/stuck candidates, superseded history), and ripple-impact previews
without requiring a separate Graph DB.

Designed to work identically on both `main` (local FastAPI) and
`gemini-and-gpt` (hosted multi-tenant MCP portal).
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from core.episode import _rebuild_episode_from_remaining
from core.observation import is_observation_eligible
from core.registry import canonicalize_tokens, get_active_aliases
from core.retrieval import clean_str_list, is_inquiry_intent, token_jaccard_similarity, tokenize
from core.stable_memory import cleanup_episode_references, get_user_model, list_stable_memory, remove_stable_memory_for_obs
from core.utils import get_current_time
from storage.db import (
    delete_candidate,
    delete_episode,
    delete_observation,
    load_all_candidates,
    load_all_episodes,
    load_all_observations,
    load_decision_logbook,
    tenant_lock,
    update_candidate,
    update_episode,
)

_GENERIC_TOPICS = {
    "general", "project", "management", "project management", "update",
    "updates", "status", "note", "notes", "work", "misc", "other", "info",
}

_HEALTH_PRIORITY = {
    "conflict": 5,
    "weak": 4,
    "orphan": 3,
    "superseded": 2,
    "ineligible": 1,
    "healthy": 0,
}

_SEVERITY_FOR_KIND = {
    "conflict": "high",
    "weak": "medium",
    "orphan": "low",
    "superseded": "info",
    "ineligible": "info",
}

_DECISION_PLAIN_LABELS = {
    "matched": "Strong match with this group",
    "promoted": "Promoted from waiting group into this episode",
    "ambiguous": "Uncertain match — needed double-checking",
    "candidate": "Grouped in waiting area until more notes arrive",
    "created": "Started a new memory group",
}


def _parse_ts(ts: str | None) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    raw = ts.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], fmt)
        except ValueError:
            continue
    return None


def _short_label(text: str | None, max_len: int = 44) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= max_len:
        return clean or "(empty)"
    cut = clean[:max_len].rsplit(" ", 1)[0].rstrip(".,;:")
    return (cut if cut else clean[:max_len]) + "…"


def _norm_text(text: str | None) -> str:
    return " ".join(str(text or "").lower().split()).strip(" .!?")


def _meaningful_topics(topics: list[str] | None) -> set[str]:
    out = set()
    for t in clean_str_list(topics):
        tl = t.lower().strip()
        if tl and tl not in _GENERIC_TOPICS:
            out.add(tl)
    return out


def _canon_entities(entities: list[str] | None, aliases: dict[str, str]) -> set[str]:
    cleaned = clean_str_list(entities)
    if not cleaned:
        return set()
    return {e.lower() for e in canonicalize_tokens(cleaned, aliases) if e.strip()}


def _add_flag(flags: list[dict], kind: str, message: str) -> None:
    if any(f.get("kind") == kind and f.get("message") == message for f in flags):
        return
    flags.append({
        "kind": kind,
        "severity": _SEVERITY_FOR_KIND.get(kind, "info"),
        "message": message,
    })


def _highest_health(flags: list[dict], default: str = "healthy") -> str:
    best = default
    best_p = _HEALTH_PRIORITY.get(default, 0)
    for f in flags:
        k = f.get("kind", "healthy")
        p = _HEALTH_PRIORITY.get(k, 0)
        if p > best_p:
            best = k
            best_p = p
    return best


def _plain_link_reason(
    log_entry: dict | None,
    shared_entities: list[str],
    shared_topics: list[str],
    score: float | None,
    decision: str,
) -> str:
    if decision == "promoted":
        return "Graduated from a waiting group into this confirmed episode."
    parts: list[str] = []
    if shared_entities:
        shown = ", ".join(shared_entities[:3])
        parts.append(f"Shares {shown}")
    if shared_topics:
        shown = ", ".join(shared_topics[:3])
        parts.append(f"{'and ' if parts else 'Shares '}topic{'' if len(shared_topics) == 1 else 's'}: {shown}")
    if parts:
        base = " ".join(parts) + "."
        if score is not None:
            if score >= 0.65:
                return f"{base} Strong match."
            if score >= 0.50:
                return f"{base} Good match."
            return f"{base} Weak match — double-check if this belongs here."
        return base
    if log_entry and log_entry.get("reason"):
        if decision == "ambiguous":
            return "Uncertain match — barely overlapped with this episode."
        if decision == "matched":
            return "Matched by similar meaning."
    return _DECISION_PLAIN_LABELS.get(decision, "Part of this memory group.")


def _index_latest_logs(logbook: list[dict]) -> tuple[dict[tuple[str, str], dict], dict[str, list[dict]]]:
    by_pair: dict[tuple[str, str], dict] = {}
    by_obs: dict[str, list[dict]] = {}
    for entry in (logbook or []):
        if not isinstance(entry, dict):
            continue
        oid = str(entry.get("obs_id") or "").strip()
        tid = str(entry.get("target_id") or "").strip()
        if oid:
            by_obs.setdefault(oid, []).append(entry)
        if oid and tid:
            # Entries are chronological; latest wins
            by_pair[(oid, tid)] = entry
    return by_pair, by_obs


def _index_tool_calls(tool_call_logs: list[dict] | None) -> dict[str, list[dict]]:
    by_target: dict[str, list[dict]] = {}
    for tc in (tool_call_logs or []):
        if not isinstance(tc, dict):
            continue
        idea = str(tc.get("main_idea") or "")
        for token in tokenize(idea):
            if token.startswith(("ep_", "obj_", "cand_", "sm_")):
                by_target.setdefault(token, []).append(tc)
    return by_target


def _build_node_lookup(nodes: list[dict]) -> dict[str, dict]:
    return {n["id"]: n for n in nodes}


def build_memory_graph(
    *,
    include_superseded: bool = True,
    include_stable_history: bool = False,
    tool_call_logs: list[dict] | None = None,
) -> dict[str, Any]:
    """
    Build a live `{nodes, edges, entities, stats, health_summary, flagged_items}`
    projection directly from JAMES's current memory tables.
    """
    episodes = load_all_episodes()
    observations = load_all_observations()
    candidates = load_all_candidates()
    stable_items = list_stable_memory(include_inactive=include_stable_history)
    logbook = load_decision_logbook()
    aliases = get_active_aliases()

    now = datetime.now()
    obs_by_id: dict[str, dict] = {str(o["id"]): o for o in observations if isinstance(o, dict) and o.get("id")}
    logs_by_pair, logs_by_obs = _index_latest_logs(logbook)
    tool_calls_by_id = _index_tool_calls(tool_call_logs)

    nodes: list[dict] = []
    edges: list[dict] = []
    obs_parent: dict[str, tuple[str, str]] = {}
    entity_counts: Counter[str] = Counter()
    entity_display: dict[str, str] = {}
    flagged_items: list[dict] = []

    def _track_entities(raw_entities: list[str] | None) -> list[str]:
        canon_list: list[str] = []
        for raw in clean_str_list(raw_entities):
            r_clean = raw.strip()
            cl = aliases.get(r_clean.lower(), r_clean.lower()).strip()
            if not cl:
                continue
            display = r_clean if r_clean.lower() == cl else cl
            entity_counts[cl] += 1
            entity_display.setdefault(cl, display)
            if cl not in canon_list:
                canon_list.append(cl)
        return canon_list

    # 1. Pre-map observation -> owning episode or candidate (episode wins if duplicated)
    for ep in episodes:
        if not isinstance(ep, dict) or not ep.get("episode_id"):
            continue
        ep_id = str(ep["episode_id"])
        for oid in ep.get("related_observations") or []:
            if oid in obs_by_id and oid not in obs_parent:
                obs_parent[oid] = (ep_id, "episode")

    for cand in candidates:
        if not isinstance(cand, dict) or not cand.get("candidate_id"):
            continue
        cid = str(cand["candidate_id"])
        for oid in cand.get("related_observations") or []:
            if oid in obs_by_id and oid not in obs_parent:
                obs_parent[oid] = (cid, "candidate")

    # 2. Build Episode nodes
    ep_nodes_by_id: dict[str, dict] = {}
    for ep in episodes:
        if not isinstance(ep, dict) or not ep.get("episode_id"):
            continue
        ep_id = str(ep["episode_id"])
        meta = ep.get("metadata") if isinstance(ep.get("metadata"), dict) else {}
        rel_ids = [oid for oid in (ep.get("related_observations") or []) if oid in obs_by_id]
        canon_ents = _track_entities(ep.get("participants"))
        flags: list[dict] = []
        past_lower = {str(p).strip().lower() for p in (meta.get("past_participants") or []) if str(p).strip()}

        # Check if episode has zero valid observations
        if not rel_ids:
            _add_flag(flags, "orphan", "This episode has no remaining notes attached.")

        # Check if a newer active non-inquiry observation still mentions a removed participant
        for oid in rel_ids:
            o = obs_by_id[oid]
            om = o.get("metadata") if isinstance(o.get("metadata"), dict) else {}
            if om.get("status") == "superseded" or is_inquiry_intent(o.get("intent")):
                continue
            if om.get("remove_entities"):
                continue
            o_ents = _canon_entities(o.get("entities"), aliases)
            re_mentions = sorted(past_lower & o_ents)
            if re_mentions:
                _add_flag(
                    flags,
                    "weak",
                    f"Active note {oid} still mentions removed participant: {', '.join(re_mentions)}.",
                )

        # Compute node size from observation count (bounded cleanly for UI)
        size = min(56, 26 + len(rel_ids) * 4)
        node = {
            "id": ep_id,
            "type": "episode",
            "label": ep.get("title") or ep_id,
            "short_label": _short_label(ep.get("title") or ep_id, 30),
            "subtitle": f"{len(rel_ids)} note{'' if len(rel_ids) == 1 else 's'}",
            "status": ep.get("status", "active"),
            "health": _highest_health(flags),
            "flags": flags,
            "size": size,
            "obs_count": len(rel_ids),
            "entities": canon_ents,
            "topics": clean_str_list(ep.get("topics")),
            "participants": clean_str_list(ep.get("participants")),
            "past_participants": clean_str_list(meta.get("past_participants")),
            "summary": meta.get("summary") or "",
            "created_at": ep.get("created_at") or "",
            "last_updated": ep.get("last_updated") or "",
            "related_observations": rel_ids,
            "metadata": {
                "coherence_score": meta.get("coherence_score"),
                "promotion_obs_count": meta.get("promotion_obs_count"),
                "evolution": meta.get("evolution") or [],
            },
            "recent_tool_calls": tool_calls_by_id.get(ep_id, [])[-5:],
        }
        nodes.append(node)
        ep_nodes_by_id[ep_id] = node

    # 3. Build Candidate nodes
    cand_nodes_by_id: dict[str, dict] = {}
    for cand in candidates:
        if not isinstance(cand, dict) or not cand.get("candidate_id"):
            continue
        cid = str(cand["candidate_id"])
        rel_ids = [oid for oid in (cand.get("related_observations") or []) if oid in obs_by_id]
        canon_ents = _track_entities(cand.get("participants"))
        flags: list[dict] = []

        if not rel_ids:
            _add_flag(flags, "orphan", "This waiting group has no notes left and can be flushed.")
        else:
            # Spot questions erroneously trapped in candidates (very common corruption source!)
            inquiry_ids = [oid for oid in rel_ids if is_inquiry_intent(obs_by_id[oid].get("intent"))]
            if inquiry_ids:
                _add_flag(
                    flags,
                    "weak",
                    f"Contains {len(inquiry_ids)} question{'' if len(inquiry_ids) == 1 else 's'} stored as a tentative memory — safe to flush.",
                )

            dt = _parse_ts(cand.get("last_updated") or cand.get("created_at"))
            if dt is not None:
                age_days = max(0, (now - dt).days)
                if age_days >= 7 and len(rel_ids) < 3:
                    _add_flag(
                        flags,
                        "orphan",
                        f"Stuck at {len(rel_ids)}/3 notes for {age_days} days.",
                    )

        node = {
            "id": cid,
            "type": "candidate",
            "label": cand.get("title") or cid,
            "short_label": _short_label(cand.get("title") or cid, 28),
            "subtitle": f"Waiting ({len(rel_ids)}/3)",
            "status": cand.get("status", "candidate"),
            "health": _highest_health(flags),
            "flags": flags,
            "size": 22 + len(rel_ids) * 4,
            "obs_count": len(rel_ids),
            "progress": f"{len(rel_ids)}/3",
            "entities": canon_ents,
            "topics": clean_str_list(cand.get("topics")),
            "participants": clean_str_list(cand.get("participants")),
            "summary": cand.get("summary") or "",
            "created_at": cand.get("created_at") or "",
            "last_updated": cand.get("last_updated") or "",
            "related_observations": rel_ids,
            "recent_tool_calls": tool_calls_by_id.get(cid, [])[-5:],
        }
        nodes.append(node)
        cand_nodes_by_id[cid] = node

    # 4. Build Observation nodes & membership/supersession edges
    obs_nodes_by_id: dict[str, dict] = {}
    for o in observations:
        if not isinstance(o, dict) or not o.get("id"):
            continue
        oid = str(o["id"])
        meta = o.get("metadata") if isinstance(o.get("metadata"), dict) else {}
        status = str(meta.get("status") or "active")
        is_sup = status == "superseded" or bool(meta.get("superseded_by"))
        eligible = is_observation_eligible(o)
        if is_sup and not include_superseded:
            continue

        parent_info = obs_parent.get(oid)
        parent_id, parent_type = parent_info if parent_info else (None, None)
        if not parent_id and meta.get("user_model_only"):
            # Pure identity/user-model statements already live in CORE PROFILE; skip stray UNLINKED clutter
            continue
        canon_ents = _track_entities(o.get("entities"))
        flags: list[dict] = []

        if not eligible:
            _add_flag(flags, "ineligible", "Marked as temporary/uncertain so JAMES ignores it for recall.")
        if is_sup:
            sup_by = meta.get("superseded_by")
            _add_flag(
                flags,
                "superseded",
                f"Replaced by newer note {sup_by}." if sup_by else "Replaced by a newer update.",
            )
        if eligible and not is_sup and not parent_id:
            _add_flag(flags, "orphan", "Floating note — not attached to any episode or waiting group.")
        if parent_type == "candidate" and is_inquiry_intent(o.get("intent")):
            _add_flag(
                flags,
                "weak",
                "This looks like a question that accidentally got saved in a waiting group.",
            )

        # Weak membership check inside episode
        if parent_type == "episode" and parent_id in ep_nodes_by_id:
            ep_node = ep_nodes_by_id[parent_id]
            pair_log = logs_by_pair.get((oid, parent_id))
            score = pair_log.get("final_score") if pair_log else None
            decision = str(pair_log.get("decision") or "") if pair_log else ""

            if not is_sup and pair_log and decision not in ("promoted",) and score is not None and score < 0.50:
                _add_flag(
                    flags,
                    "weak",
                    f"Borderline match when added to '{ep_node['short_label']}' — double-check if it belongs here.",
                )
            elif not is_sup and len(ep_node["related_observations"]) >= 2:
                my_topics = _meaningful_topics(o.get("topics"))
                my_ents = set(canon_ents)
                other_topics: set[str] = set()
                other_ents: set[str] = set()
                for sibling_id in ep_node["related_observations"]:
                    if sibling_id == oid:
                        continue
                    sib = obs_by_id.get(sibling_id)
                    if not sib:
                        continue
                    other_topics |= _meaningful_topics(sib.get("topics"))
                    other_ents |= _canon_entities(sib.get("entities"), aliases)
                if (my_topics or my_ents) and (other_topics or other_ents):
                    if not (my_topics & other_topics) and not (my_ents & other_ents):
                        _add_flag(
                            flags,
                            "weak",
                            f"Shares no people, projects, or topics with other notes in '{ep_node['short_label']}'.",
                        )

        node_logs = logs_by_obs.get(oid, [])
        node = {
            "id": oid,
            "type": "observation",
            "label": _short_label(o.get("text") or oid, 40),
            "short_label": _short_label(o.get("text") or oid, 26),
            "text": o.get("text") or "",
            "summary": meta.get("summary") or "",
            "intent": o.get("intent") or "",
            "status": "superseded" if is_sup else status,
            "eligible": eligible,
            "attribute": meta.get("attribute") or "",
            "source": meta.get("source") or "",
            "confidence": meta.get("confidence"),
            "valid_until": meta.get("valid_until"),
            "superseded_by": meta.get("superseded_by"),
            "parent_id": parent_id,
            "parent_type": parent_type,
            "health": _highest_health(flags),
            "flags": flags,
            "size": 10 if is_sup else 12,
            "entities": canon_ents,
            "topics": clean_str_list(o.get("topics")),
            "timestamp": o.get("timestamp") or "",
            "logs": [
                {
                    "log_id": lg.get("log_id"),
                    "timestamp": lg.get("timestamp"),
                    "decision": lg.get("decision"),
                    "target_id": lg.get("target_id"),
                    "final_score": lg.get("final_score"),
                    "reason": lg.get("reason"),
                }
                for lg in node_logs[-5:]
            ],
            "recent_tool_calls": tool_calls_by_id.get(oid, [])[-5:],
        }
        nodes.append(node)
        obs_nodes_by_id[oid] = node

    # 5. Build belongs_to / candidate_member / supersedes edges for observations
    for oid, onode in obs_nodes_by_id.items():
        pid = onode.get("parent_id")
        ptype = onode.get("parent_type")
        if pid and ptype == "episode" and pid in ep_nodes_by_id:
            pair_log = logs_by_pair.get((oid, pid))
            decision = str(pair_log.get("decision") or "matched") if pair_log else "member"
            score = pair_log.get("final_score") if pair_log else None
            evals = (pair_log or {}).get("episodes_evaluated") or []
            matched_eval = next((e for e in evals if e.get("episode_id") == pid), None)
            mr = (matched_eval or {}).get("match_reasons") or {}
            metrics = (matched_eval or {}).get("metrics") or {}
            shared_ents = clean_str_list(mr.get("shared_entities"))
            shared_tops = clean_str_list(mr.get("shared_topics"))

            edge_flags: list[dict] = []
            if onode["status"] == "superseded":
                _add_flag(edge_flags, "superseded", "Older version — replaced by a newer update.")
            for f in onode["flags"]:
                if f["kind"] == "weak":
                    _add_flag(edge_flags, "weak", f["message"])

            edge_health = _highest_health(edge_flags)
            weight = float(score) if (score is not None and score > 0) else 0.7
            if decision == "promoted":
                weight = 0.85

            edges.append({
                "id": f"e_bel_{oid}_{pid}",
                "source": oid,
                "target": pid,
                "type": "belongs_to",
                "label": _plain_link_reason(pair_log, shared_ents, shared_tops, score, decision),
                "health": edge_health,
                "flags": edge_flags,
                "weight": round(min(1.0, max(0.2, weight)), 3),
                "technical": {
                    "decision": decision,
                    "final_score": score,
                    "reason": (pair_log or {}).get("reason") or "",
                    "shared_entities": shared_ents,
                    "shared_topics": shared_tops,
                    "dense_sim": metrics.get("dense_sim"),
                    "entity_jaccard": metrics.get("entity_jaccard"),
                    "topic_jaccard": metrics.get("topic_jaccard"),
                },
            })

            # Propagate weak child alert up to parent episode badge
            if edge_health == "weak":
                _add_flag(
                    ep_nodes_by_id[pid]["flags"],
                    "weak",
                    f"Contains a weak link on note {oid} — expand to review.",
                )

        elif pid and ptype == "candidate" and pid in cand_nodes_by_id:
            edge_flags = []
            if is_inquiry_intent(onode.get("intent")):
                _add_flag(edge_flags, "weak", "Question saved in a waiting group instead of just answered.")
            edges.append({
                "id": f"e_cand_{oid}_{pid}",
                "source": oid,
                "target": pid,
                "type": "candidate_member",
                "label": (
                    "Question saved here by mistake — safe to flush."
                    if edge_flags
                    else "Waiting with related notes before becoming a full episode."
                ),
                "health": _highest_health(edge_flags),
                "flags": edge_flags,
                "weight": 0.45,
                "technical": {"parent_candidate": pid},
            })

        sup_by = onode.get("superseded_by")
        if include_superseded and sup_by and sup_by in obs_nodes_by_id:
            edges.append({
                "id": f"e_sup_{oid}_{sup_by}",
                "source": oid,
                "target": sup_by,
                "type": "supersedes",
                "label": f"Replaced by newer note {sup_by}.",
                "health": "superseded",
                "flags": [{"kind": "superseded", "severity": "info", "message": "Old version replaced."}],
                "weight": 0.35,
                "technical": {"old_obs_id": oid, "new_obs_id": sup_by},
            })

    # 6. Detect within-episode attribute conflicts between ACTIVE non-inquiry observations
    for ep_id, ep_node in ep_nodes_by_id.items():
        by_attr: dict[str, list[dict]] = {}
        for oid in ep_node["related_observations"]:
            on = obs_nodes_by_id.get(oid)
            if not on or on["status"] == "superseded" or not on["eligible"]:
                continue
            if is_inquiry_intent(on.get("intent")):
                continue
            attr = str(on.get("attribute") or "").strip().lower()
            if attr:
                by_attr.setdefault(attr, []).append(on)

        for attr, group in by_attr.items():
            if len(group) < 2:
                continue
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    a, b = group[i], group[j]
                    ta, tb = _norm_text(a["text"]), _norm_text(b["text"])
                    if ta == tb:
                        continue
                    sim = token_jaccard_similarity(list(tokenize(ta)), list(tokenize(tb)))
                    if sim >= 0.85:
                        continue
                    msg = f"Possible '{attr}' conflict between two active notes."
                    _add_flag(a["flags"], "conflict", msg)
                    _add_flag(b["flags"], "conflict", msg)
                    _add_flag(ep_node["flags"], "conflict", f"Conflict on '{attr}' — expand to decide which note to keep.")
                    edges.append({
                        "id": f"e_conf_{a['id']}_{b['id']}",
                        "source": a["id"],
                        "target": b["id"],
                        "type": "conflict",
                        "label": f"Two active notes disagree on '{attr}'. Keep the right one and flush the other.",
                        "health": "conflict",
                        "flags": [{"kind": "conflict", "severity": "high", "message": msg}],
                        "weight": 0.9,
                        "technical": {"attribute": attr, "token_similarity": round(sim, 3)},
                    })

    # 7. Build Stable User Memory nodes & edges
    stable_nodes_by_id: dict[str, dict] = {}
    for item in stable_items:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        sid = str(item["id"])
        status = str(item.get("status") or "active")
        tier = str(item.get("evidence_tier") or "")
        pinned = bool(item.get("pinned")) or tier == "explicit_pin"
        conf = float(item.get("confidence") if item.get("confidence") is not None else 0.8)
        src_ids = [str(x) for x in (item.get("source_obs_ids") or []) if x]
        live_srcs = [x for x in src_ids if x in obs_by_id]
        canon_ents = _track_entities(item.get("entities"))
        flags: list[dict] = []

        if status != "active":
            _add_flag(flags, "superseded", f"No longer active ({status}). Kept for history.")
        else:
            if conf < 0.70 and not pinned:
                _add_flag(flags, "weak", "Low-confidence saved fact — confirm or forget it.")
            if src_ids and not live_srcs and tier != "explicit_pin":
                _add_flag(flags, "orphan", "Its original source note was deleted — verify if still true.")

        node = {
            "id": sid,
            "type": "stable",
            "label": _short_label(item.get("text") or sid, 38),
            "short_label": _short_label(item.get("text") or sid, 24),
            "text": item.get("text") or "",
            "category": item.get("category") or "fact",
            "attribute": item.get("attribute") or "",
            "relation_type": item.get("relation_type") or "",
            "scope": item.get("scope") or "global",
            "evidence_tier": tier,
            "pinned": pinned,
            "status": status,
            "confidence": conf,
            "confirmations": int(item.get("confirmations") or 1),
            "version": int(item.get("version") or 1),
            "source_obs_ids": src_ids,
            "episode_id": item.get("episode_id"),
            "valid_from": item.get("valid_from") or "",
            "valid_until": item.get("valid_until"),
            "invalid_at": item.get("invalid_at"),
            "superseded_by": item.get("superseded_by"),
            "last_audn_action": item.get("last_audn_action") or "",
            "last_audn_reason": item.get("last_audn_reason") or "",
            "health": _highest_health(flags),
            "flags": flags,
            "size": 24 if pinned else 18,
            "entities": canon_ents,
            "topics": clean_str_list(item.get("topics")),
        }
        nodes.append(node)
        stable_nodes_by_id[sid] = node

    um_snapshot = get_user_model()
    rel_shared_map: dict[str, list[str]] = {}
    for rel in (um_snapshot.get("relationships") or []):
        if isinstance(rel, dict) and rel.get("status", "active") == "active":
            pname = str(rel.get("person") or "").strip().lower()
            if pname:
                rel_shared_map[pname] = [str(e) for e in (rel.get("shared_episodes") or []) if e]

    for sid, snode in stable_nodes_by_id.items():
        linked_to_obs = False
        for oid in snode["source_obs_ids"]:
            if oid in obs_nodes_by_id:
                linked_to_obs = True
                edges.append({
                    "id": f"e_der_{oid}_{sid}",
                    "source": oid,
                    "target": sid,
                    "type": "derived_from",
                    "label": "This note backs up the saved user trait.",
                    "health": "superseded" if snode["status"] != "active" else "healthy",
                    "flags": [],
                    "weight": 0.6,
                    "technical": {"evidence_tier": snode["evidence_tier"]},
                })
        anchor_eps: list[str] = []
        ep_id = snode.get("episode_id")
        if ep_id and ep_id in ep_nodes_by_id:
            anchor_eps.append(ep_id)
        if snode.get("category") == "person":
            for ent in (snode.get("entities") or []):
                for sep in rel_shared_map.get(str(ent).lower(), []):
                    if sep in ep_nodes_by_id and sep not in anchor_eps:
                        anchor_eps.append(sep)
        for aep in anchor_eps:
            edges.append({
                "id": f"e_anc_{aep}_{sid}",
                "source": aep,
                "target": sid,
                "type": "episode_anchor",
                "label": "Linked to this project episode.",
                "health": "superseded" if snode["status"] != "active" else "healthy",
                "flags": [],
                "weight": 0.55,
                "technical": {"linked_via_obs": linked_to_obs},
            })
        sup_by = snode.get("superseded_by")
        if sup_by and sup_by in stable_nodes_by_id:
            edges.append({
                "id": f"e_ssup_{sid}_{sup_by}",
                "source": sid,
                "target": sup_by,
                "type": "supersedes",
                "label": f"Updated by newer version {sup_by}.",
                "health": "superseded",
                "flags": [{"kind": "superseded", "severity": "info", "message": "Replaced by newer fact."}],
                "weight": 0.35,
                "technical": {},
            })

    # Detect conflicts among active stable memory items
    active_stable = [s for s in stable_nodes_by_id.values() if s["status"] == "active"]
    for i in range(len(active_stable)):
        for j in range(i + 1, len(active_stable)):
            a, b = active_stable[i], active_stable[j]
            if a["category"] != b["category"]:
                continue
            if not a["attribute"] or a["attribute"] != b["attribute"]:
                continue
            ents_a, ents_b = set(a["entities"]), set(b["entities"])
            if ents_a and ents_b and not (ents_a & ents_b):
                continue
            if _norm_text(a["text"]) == _norm_text(b["text"]):
                continue
            msg = f"Two active saved facts conflict on '{a['attribute']}'."
            _add_flag(a["flags"], "conflict", msg)
            _add_flag(b["flags"], "conflict", msg)
            edges.append({
                "id": f"e_sconf_{a['id']}_{b['id']}",
                "source": a["id"],
                "target": b["id"],
                "type": "conflict",
                "label": msg,
                "health": "conflict",
                "flags": [{"kind": "conflict", "severity": "high", "message": msg}],
                "weight": 0.95,
                "technical": {"category": a["category"], "attribute": a["attribute"]},
            })

    # 8. Cross-episode similarity links (spots duplicate episodes worth merging)
    ep_list = list(ep_nodes_by_id.values())
    for i in range(len(ep_list)):
        for j in range(i + 1, len(ep_list)):
            ea, eb = ep_list[i], ep_list[j]
            shared_ents = sorted(set(ea["entities"]) & set(eb["entities"]))
            shared_tops = sorted(_meaningful_topics(ea["topics"]) & _meaningful_topics(eb["topics"]))
            if len(shared_ents) >= 1 and (len(shared_ents) >= 2 or len(shared_tops) >= 1):
                label = f"Both involve {', '.join(shared_ents[:3])}"
                if shared_tops:
                    label += f" ({', '.join(shared_tops[:2])})"
                label += " — consider merging if they are the same topic."
                edges.append({
                    "id": f"e_rel_{ea['id']}_{eb['id']}",
                    "source": ea["id"],
                    "target": eb["id"],
                    "type": "relates_to",
                    "label": label,
                    "health": "healthy",
                    "flags": [],
                    "weight": 0.4,
                    "technical": {"shared_entities": shared_ents, "shared_topics": shared_tops},
                })

    # 9. Recompute final health on every node after all cross-checks & collect flagged list
    health_summary = {
        "conflicts": 0,
        "weak_links": 0,
        "orphans": 0,
        "superseded": 0,
        "ineligible": 0,
        "total_flagged": 0,
    }
    for n in nodes:
        n["health"] = _highest_health(n["flags"])
        h = n["health"]
        if h == "conflict":
            health_summary["conflicts"] += 1
        elif h == "weak":
            health_summary["weak_links"] += 1
        elif h == "orphan":
            health_summary["orphans"] += 1
        elif h == "superseded":
            health_summary["superseded"] += 1
        elif h == "ineligible":
            health_summary["ineligible"] += 1

        if h in ("conflict", "weak", "orphan"):
            top_flag = max(n["flags"], key=lambda f: _HEALTH_PRIORITY.get(f.get("kind", "healthy"), 0))
            flagged_items.append({
                "id": n["id"],
                "type": n["type"],
                "label": n["label"],
                "health": h,
                "reason": top_flag["message"],
                "parent_id": n.get("parent_id"),
            })

    flagged_items.sort(key=lambda x: (-_HEALTH_PRIORITY.get(x["health"], 0), x["type"], x["id"]))
    health_summary["total_flagged"] = len(flagged_items)

    top_entities = [
        {"key": k, "label": entity_display[k], "count": c}
        for k, c in entity_counts.most_common(18)
    ]

    return {
        "nodes": nodes,
        "edges": edges,
        "entities": top_entities,
        "user_model": um_snapshot,
        "stats": {
            "episodes": len(ep_nodes_by_id),
            "candidates": len(cand_nodes_by_id),
            "observations": len(obs_nodes_by_id),
            "stable": len(stable_nodes_by_id),
            "edges": len(edges),
            "orphaned_observations": sum(
                1 for n in obs_nodes_by_id.values() if n["health"] == "orphan"
            ),
        },
        "health_summary": health_summary,
        "flagged_items": flagged_items,
    }


def compute_observation_impact(obs_id: str) -> dict[str, Any]:
    """Preview what detaching or deleting an observation would affect."""
    episodes = load_all_episodes()
    candidates = load_all_candidates()
    stable_items = list_stable_memory(include_inactive=False)

    eps_affected = []
    for ep in episodes:
        rel = ep.get("related_observations") or []
        if obs_id in rel:
            eps_affected.append({
                "episode_id": ep.get("episode_id"),
                "title": ep.get("title"),
                "would_empty": len(rel) <= 1,
            })

    cands_affected = []
    for cand in candidates:
        rel = cand.get("related_observations") or []
        if obs_id in rel:
            cands_affected.append({
                "candidate_id": cand.get("candidate_id"),
                "title": cand.get("title"),
                "would_empty": len(rel) <= 1,
            })

    stable_affected = []
    for item in stable_items:
        srcs = [str(x) for x in (item.get("source_obs_ids") or []) if x]
        if obs_id in srcs:
            sole_backed = len(srcs) <= 1
            is_manual_pin = item.get("evidence_tier") == "explicit_pin"
            stable_affected.append({
                "id": item.get("id"),
                "text": item.get("text"),
                "will_remove": bool(sole_backed and not is_manual_pin),
            })

    return {
        "obs_id": obs_id,
        "episodes_affected": eps_affected,
        "candidates_affected": cands_affected,
        "stable_memory_affected": stable_affected,
    }


def _rebuild_candidate_metadata(cand: dict, all_obs: dict[str, dict]) -> None:
    """Rebuild a candidate's topics, participants, title, and summary from its remaining observations."""
    from core.retrieval import append_unique_ci

    rem_ids = cand.get("related_observations") or []
    rem_obs = [all_obs[oid] for oid in rem_ids if oid in all_obs]
    if rem_obs:
        topics: list[str] = []
        parts: list[str] = []
        for ro in rem_obs:
            append_unique_ci(topics, ro.get("topics"))
            append_unique_ci(parts, ro.get("entities"))
        cand["topics"] = topics
        cand["participants"] = parts
        cand["title"] = " / ".join(topics[:3]) or cand.get("title") or "General Context"
        first_text = (rem_obs[0].get("text") or "").strip()
        last_text = (rem_obs[-1].get("text") or "").strip()
        if len(rem_obs) == 1 or first_text == last_text:
            cand["summary"] = last_text[:240]
        else:
            cand["summary"] = f"{first_text[:120].rstrip('.')}. | Latest: {last_text[:130]}"


def detach_observation(obs_id: str) -> dict[str, Any]:
    """Unlink an observation from its episode/candidate without deleting the note itself."""
    with tenant_lock():
        all_obs = {o["id"]: o for o in load_all_observations() if o.get("id")}
        if obs_id not in all_obs:
            raise ValueError(f"Observation '{obs_id}' not found.")

        removed_from: list[str] = []
        deleted_containers: list[str] = []

        for ep in load_all_episodes():
            rel = ep.get("related_observations") or []
            if obs_id in rel:
                ep_id = ep.get("episode_id")
                rem = [oid for oid in rel if oid != obs_id]
                if rem:
                    ep["related_observations"] = rem
                    _rebuild_episode_from_remaining(ep, all_obs)
                    ep["last_updated"] = get_current_time()
                    update_episode(ep)
                else:
                    delete_episode(ep_id)
                    deleted_containers.append(ep_id)
                removed_from.append(ep_id)

        for cand in load_all_candidates():
            rel = cand.get("related_observations") or []
            if obs_id in rel:
                cid = cand.get("candidate_id")
                rem = [oid for oid in rel if oid != obs_id]
                if rem:
                    cand["related_observations"] = rem
                    _rebuild_candidate_metadata(cand, all_obs)
                    cand["last_updated"] = get_current_time()
                    update_candidate(cand)
                else:
                    delete_candidate(cid)
                    deleted_containers.append(cid)
                removed_from.append(cid)

        return {
            "status": "detached",
            "obs_id": obs_id,
            "removed_from": removed_from,
            "deleted_containers": deleted_containers,
        }


def move_observation_to_group(obs_id: str, target_id: str) -> dict[str, Any]:
    """Move an observation from any episode/candidate/orphan state into any episode or candidate."""
    from core.candidate import MIN_OBSERVATIONS_FOR_EPISODE, promote_candidate, update_candidate_with_observation
    from core.episode import move_observation_to_episode
    from storage.db import update_candidate

    target_clean = (target_id or "").strip()
    if not target_clean:
        raise ValueError("target_id is required.")

    # Episode target reuses existing atomic logic
    episodes = load_all_episodes()
    if any(e.get("episode_id") == target_clean for e in episodes):
        res = move_observation_to_episode(obs_id, target_clean)
        return {
            "status": "moved_to_episode",
            "obs_id": obs_id,
            "target_id": target_clean,
            "target_type": "episode",
            "target": res["target_episode"],
            "removed_from": res["removed_from"],
            "promoted": False,
        }

    # Candidate target
    with tenant_lock():
        all_obs_list = load_all_observations()
        all_obs = {o["id"]: o for o in all_obs_list if o.get("id")}
        obs = all_obs.get(obs_id)
        if obs is None:
            raise ValueError(f"Observation '{obs_id}' not found.")

        candidates = load_all_candidates()
        target_cand = next((c for c in candidates if c.get("candidate_id") == target_clean), None)
        if target_cand is None:
            raise ValueError(f"Target group '{target_clean}' not found.")

        removed_from: list[str] = []
        for ep in load_all_episodes():
            rel = ep.get("related_observations") or []
            if obs_id in rel:
                ep_id = ep.get("episode_id")
                rem = [oid for oid in rel if oid != obs_id]
                if rem:
                    ep["related_observations"] = rem
                    _rebuild_episode_from_remaining(ep, all_obs)
                    ep["last_updated"] = get_current_time()
                    update_episode(ep)
                else:
                    delete_episode(ep_id)
                    cleanup_episode_references(ep_id)
                removed_from.append(ep_id)

        for cand in candidates:
            if cand.get("candidate_id") == target_clean:
                continue
            rel = cand.get("related_observations") or []
            if obs_id in rel:
                cid = cand.get("candidate_id")
                rem = [oid for oid in rel if oid != obs_id]
                if rem:
                    cand["related_observations"] = rem
                    _rebuild_candidate_metadata(cand, all_obs)
                    cand["last_updated"] = get_current_time()
                    update_candidate(cand)
                else:
                    delete_candidate(cid)
                removed_from.append(cid)

        updated_cand = update_candidate_with_observation(target_cand, obs)
        promoted_ep = None
        if len(updated_cand.get("related_observations") or []) >= MIN_OBSERVATIONS_FOR_EPISODE:
            # Explicit user drag/move confirms these notes belong together -> bypass auto entity_conflict gate
            promoted_ep = promote_candidate(updated_cand, observations=all_obs_list, force=True)

        if promoted_ep is not None:
            return {
                "status": "moved_and_promoted",
                "obs_id": obs_id,
                "target_id": promoted_ep["episode_id"],
                "target_type": "episode",
                "target": promoted_ep,
                "removed_from": removed_from,
                "promoted": True,
            }
        return {
            "status": "moved_to_candidate",
            "obs_id": obs_id,
            "target_id": updated_cand["candidate_id"],
            "target_type": "candidate",
            "target": updated_cand,
            "removed_from": removed_from,
            "promoted": False,
        }


def flush_observation(obs_id: str) -> dict[str, Any]:
    """Delete an observation cleanly: restore wrongly superseded notes, rebuild or delete host groups, and scrub User Model."""
    from core.embeddings import remove_observation_vector
    from storage.db import update_observation

    clean_id = (obs_id or "").strip()
    if not clean_id:
        raise ValueError("Observation ID is required.")

    with tenant_lock():
        all_obs_list = load_all_observations()
        all_obs = {o["id"]: o for o in all_obs_list if o.get("id")}
        obs = all_obs.get(clean_id)
        if obs is None:
            raise ValueError(f"Observation '{clean_id}' not found.")

        restored_ids: list[str] = []
        for other in all_obs_list:
            oid = other.get("id")
            if not oid or oid == clean_id:
                continue
            meta = other.get("metadata")
            if isinstance(meta, dict) and meta.get("superseded_by") == clean_id:
                meta.pop("superseded_by", None)
                meta.pop("superseded_at", None)
                if meta.get("status") == "superseded":
                    meta["status"] = "active"
                update_observation(other)
                restored_ids.append(oid)

        removed_entities = {
            str(e).strip().lower()
            for e in ((obs.get("metadata") or {}).get("remove_entities") or [])
            if str(e).strip()
        }
        remaining_obs_map = {oid: o for oid, o in all_obs.items() if oid != clean_id}
        cleaned_episodes: list[str] = []
        deleted_episodes: list[str] = []
        for ep in load_all_episodes():
            rel = ep.get("related_observations") or []
            if clean_id not in rel:
                continue
            ep_id = ep.get("episode_id")
            rem = [oid for oid in rel if oid != clean_id]
            if rem:
                ep["related_observations"] = rem
                if removed_entities:
                    past = (ep.get("metadata") or {}).get("past_participants") or []
                    still_removed = {
                        str(e).strip().lower()
                        for oid in rem
                        if oid in remaining_obs_map
                        for e in ((remaining_obs_map[oid].get("metadata") or {}).get("remove_entities") or [])
                    }
                    reclaim = removed_entities - still_removed
                    if past and reclaim:
                        ep["metadata"]["past_participants"] = [
                            p for p in past if str(p).strip().lower() not in reclaim
                        ]
                _rebuild_episode_from_remaining(ep, remaining_obs_map)
                ep["last_updated"] = get_current_time()
                update_episode(ep)
                cleaned_episodes.append(ep_id)
            else:
                delete_episode(ep_id)
                cleanup_episode_references(ep_id)
                deleted_episodes.append(ep_id)

        cleaned_candidates: list[str] = []
        deleted_candidates: list[str] = []
        for cand in load_all_candidates():
            rel = cand.get("related_observations") or []
            if clean_id not in rel:
                continue
            cid = cand.get("candidate_id")
            rem = [oid for oid in rel if oid != clean_id]
            if rem:
                cand["related_observations"] = rem
                _rebuild_candidate_metadata(cand, remaining_obs_map)
                cand["last_updated"] = get_current_time()
                update_candidate(cand)
                cleaned_candidates.append(cid)
            else:
                delete_candidate(cid)
                deleted_candidates.append(cid)

        delete_observation(clean_id)
        remove_stable_memory_for_obs(clean_id)
        remove_observation_vector(clean_id)

        return {
            "status": "deleted",
            "obs_id": clean_id,
            "restored_observations": restored_ids,
            "updated_episodes": cleaned_episodes,
            "deleted_episodes": deleted_episodes,
            "updated_candidates": cleaned_candidates,
            "deleted_candidates": deleted_candidates,
        }


def merge_groups(source_id: str, target_id: str) -> dict[str, Any]:
    """Merge any two groups: Episode+Episode, Candidate+Candidate, or Candidate+Episode."""
    from core.candidate import MIN_OBSERVATIONS_FOR_EPISODE, promote_candidate
    from core.episode import merge_episodes, update_episode_with_observation
    from core.retrieval import append_unique_ci
    from storage.db import update_candidate

    src_id = (source_id or "").strip()
    tgt_id = (target_id or "").strip()
    if not src_id or not tgt_id or src_id == tgt_id:
        raise ValueError("Select two different groups to merge.")

    with tenant_lock():
        episodes = {e["episode_id"]: e for e in load_all_episodes() if e.get("episode_id")}
        candidates = {c["candidate_id"]: c for c in load_all_candidates() if c.get("candidate_id")}
        all_obs_list = load_all_observations()
        all_obs = {o["id"]: o for o in all_obs_list if o.get("id")}

        src_is_ep = src_id in episodes
        src_is_cand = src_id in candidates
        tgt_is_ep = tgt_id in episodes
        tgt_is_cand = tgt_id in candidates

        if not (src_is_ep or src_is_cand):
            raise ValueError(f"Source group '{src_id}' not found.")
        if not (tgt_is_ep or tgt_is_cand):
            raise ValueError(f"Target group '{tgt_id}' not found.")

        # Case 1: Episode + Episode
        if src_is_ep and tgt_is_ep:
            merged = merge_episodes(tgt_id, src_id)
            return {
                "status": "merged_episodes",
                "target_id": tgt_id,
                "target_type": "episode",
                "target": merged,
                "promoted": False,
            }

        # Case 2: Candidate + Episode (either direction -> always absorb candidate into episode)
        if src_is_ep != tgt_is_ep:
            ep = episodes[tgt_id] if tgt_is_ep else episodes[src_id]
            cand = candidates[src_id] if src_is_cand else candidates[tgt_id]
            ep_id = ep["episode_id"]
            cid = cand["candidate_id"]
            for oid in cand.get("related_observations") or []:
                obs = all_obs.get(oid)
                if obs is not None:
                    ep = update_episode_with_observation(ep, obs)
                elif oid not in ep.get("related_observations", []):
                    ep.setdefault("related_observations", []).append(oid)
            append_unique_ci(ep["topics"], cand.get("topics"))
            append_unique_ci(ep["participants"], cand.get("participants"))
            ep["last_updated"] = get_current_time()
            update_episode(ep)
            delete_candidate(cid)
            return {
                "status": "merged_candidate_into_episode",
                "target_id": ep_id,
                "target_type": "episode",
                "target": ep,
                "promoted": False,
            }

        # Case 3: Candidate + Candidate
        src_cand = candidates[src_id]
        tgt_cand = candidates[tgt_id]
        combined_ids = list(tgt_cand.get("related_observations") or [])
        for oid in src_cand.get("related_observations") or []:
            if oid not in combined_ids:
                combined_ids.append(oid)
        combined_ids.sort(key=lambda oid: (all_obs.get(oid, {}).get("timestamp") or "", oid))

        tgt_cand["related_observations"] = combined_ids
        append_unique_ci(tgt_cand["topics"], src_cand.get("topics"))
        append_unique_ci(tgt_cand["participants"], src_cand.get("participants"))
        _rebuild_candidate_metadata(tgt_cand, all_obs)
        tgt_cand["last_updated"] = get_current_time()
        update_candidate(tgt_cand)
        delete_candidate(src_id)

        promoted_ep = None
        if len(combined_ids) >= MIN_OBSERVATIONS_FOR_EPISODE:
            # Explicit user join/merge confirms these notes belong together -> bypass auto entity_conflict gate
            promoted_ep = promote_candidate(tgt_cand, observations=all_obs_list, force=True)

        if promoted_ep is not None:
            return {
                "status": "merged_and_promoted",
                "target_id": promoted_ep["episode_id"],
                "target_type": "episode",
                "target": promoted_ep,
                "promoted": True,
            }
        return {
            "status": "merged_candidates",
            "target_id": tgt_id,
            "target_type": "candidate",
            "target": tgt_cand,
            "promoted": False,
        }


def promote_candidate_by_id(candidate_id: str) -> dict[str, Any]:
    """Explicitly promote a waiting group into a permanent episode by user request."""
    from core.candidate import promote_candidate

    cid = (candidate_id or "").strip()
    with tenant_lock():
        cand = next((c for c in load_all_candidates() if c.get("candidate_id") == cid), None)
        if cand is None:
            raise ValueError(f"Waiting group '{cid}' not found.")
        all_obs_list = load_all_observations()
        ep = promote_candidate(cand, observations=all_obs_list, force=True, min_obs=1)
        if ep is None:
            raise ValueError("No eligible active notes in this waiting group to promote.")
        return {
            "status": "promoted",
            "episode_id": ep["episode_id"],
            "episode": ep,
        }


def flush_candidate(candidate_id: str, *, delete_observations: bool = False) -> dict[str, Any]:
    """Delete a candidate episode, optionally flushing its linked observations & vectors."""
    from core.embeddings import remove_observation_vector

    deleted_obs: list[str] = []
    with tenant_lock():
        cand = next((c for c in load_all_candidates() if c.get("candidate_id") == candidate_id), None)
        if cand is None:
            raise ValueError(f"Candidate '{candidate_id}' not found.")
        rel_ids = list(cand.get("related_observations") or [])
        delete_candidate(candidate_id)

        if delete_observations:
            # Never delete an observation still referenced by an episode or another candidate
            still_used: set[str] = set()
            for ep in load_all_episodes():
                still_used.update(ep.get("related_observations") or [])
            for other_c in load_all_candidates():
                still_used.update(other_c.get("related_observations") or [])
            for oid in rel_ids:
                if oid in still_used:
                    continue
                if delete_observation(oid):
                    remove_stable_memory_for_obs(oid)
                    remove_observation_vector(oid)
                    deleted_obs.append(oid)

    return {
        "status": "deleted",
        "candidate_id": candidate_id,
        "deleted_observations": deleted_obs,
    }


def flush_episode(episode_id: str, *, delete_observations: bool = False) -> dict[str, Any]:
    """Delete an episode, optionally flushing its exclusive observations & vectors."""
    from core.embeddings import remove_observation_vector

    deleted_obs: list[str] = []
    with tenant_lock():
        ep = next((e for e in load_all_episodes() if e.get("episode_id") == episode_id), None)
        if ep is None:
            raise ValueError(f"Episode '{episode_id}' not found.")
        rel_ids = list(ep.get("related_observations") or [])
        delete_episode(episode_id)
        cleanup_episode_references(episode_id)

        if delete_observations:
            still_used: set[str] = set()
            for other_ep in load_all_episodes():
                still_used.update(other_ep.get("related_observations") or [])
            for cand in load_all_candidates():
                still_used.update(cand.get("related_observations") or [])
            for oid in rel_ids:
                if oid in still_used:
                    continue
                if delete_observation(oid):
                    remove_stable_memory_for_obs(oid)
                    remove_observation_vector(oid)
                    deleted_obs.append(oid)

    return {
        "status": "deleted",
        "episode_id": episode_id,
        "deleted_observations": deleted_obs,
    }
