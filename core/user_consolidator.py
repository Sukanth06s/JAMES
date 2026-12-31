"""
core/user_consolidator.py
-------------------------
Sleep-Time / Background User Model Consolidator (Letta Sleep-Time Compute + PRIME).

Runs off the live /chat hot path so user turns stay fast:
1. Deterministic Synthesis Pass (zero LLM latency):
   - Canonicalizes & merges duplicate people/aliases across relationships[]
   - Promotes corroborated implicit_hypotheses[] (>= 2 signals or multi-episode participants)
   - Decays stale unpinned interests (> 60 days idle)
   - Purges legacy unpinned project-spec/chatter leaks from facts[] when requested
   - Recompiles Core User Dossier & resets dirty_turns
2. Optional LLM Sleep-Time Reflection Pass:
   - Synthesizes high-level user role, long-term goals, and cross-episode interests
     without ever promoting project deadlines or per-project specs into the User Model.
"""

from __future__ import annotations

import contextvars
from datetime import datetime
import json
import os
import threading
from typing import Any

from core.registry import get_active_aliases
from core.security import has_sensitive_data
from core.stable_memory import (
    _RELATION_RANK,
    _apply_goal_or_rule_signal,
    _apply_identity_signal,
    _apply_interest_signal,
    _apply_relationship_signal,
    _is_project_scoped_statement,
    _rebuild_summary_lists,
    get_user_model,
    invalidate_stable_vector_cache,
)
from core.utils import get_current_time
from llm.extractor import Extractor, _parse_json_object, get_gemini_api_key
from storage.db import (
    get_vector_cache_key,
    load_all_episodes,
    load_user_profile,
    save_user_profile,
    tenant_lock,
)

_CONSOLIDATION_MUTEX = threading.Lock()
_IN_FLIGHT_KEYS: set[str] = set()
_STALE_INTEREST_DAYS = 60


def _merge_relationship_aliases(profile: dict, aliases: dict[str, str], now: str) -> int:
    """Merge duplicate relationship entries that map to the same canonical person."""
    um = profile["user_model"]
    rels = [r for r in (um.get("relationships") or []) if isinstance(r, dict)]
    if len(rels) < 2:
        return 0

    by_canon: dict[str, dict] = {}
    merged_count = 0
    kept_inactive: list[dict] = []

    for r in rels:
        if r.get("status", "active") != "active":
            kept_inactive.append(r)
            continue
        pname = str(r.get("person") or "").strip()
        if not pname:
            continue
        canon = aliases.get(pname.lower(), pname.lower()).strip()
        target = by_canon.get(canon)
        if target is None:
            r_copy = dict(r)
            if canon != pname.lower():
                al = list(r_copy.get("aliases") or [])
                if pname not in al:
                    al.append(pname)
                r_copy["aliases"] = al
                r_copy["person"] = canon.title()
            by_canon[canon] = r_copy
        else:
            merged_count += 1
            al = list(target.get("aliases") or [])
            for candidate_alias in [pname] + list(r.get("aliases") or []):
                ca = str(candidate_alias or "").strip()
                if ca and ca.lower() != str(target.get("person") or "").lower() and ca not in al:
                    al.append(ca)
            target["aliases"] = al
            for ep in (r.get("shared_episodes") or []):
                if ep and ep not in target.setdefault("shared_episodes", []):
                    target["shared_episodes"].append(ep)
            for oid in (r.get("source_obs_ids") or []):
                if oid and oid not in target.setdefault("source_obs_ids", []):
                    target["source_obs_ids"].append(oid)
            old_rank = _RELATION_RANK.get(str(target.get("relation_type") or "collaborator"), 0)
            new_rank = _RELATION_RANK.get(str(r.get("relation_type") or "collaborator"), 0)
            if new_rank > old_rank:
                target["relation_type"] = r.get("relation_type")
            if len(str(r.get("notes") or "")) > len(str(target.get("notes") or "")):
                target["notes"] = r.get("notes")
            target["pinned"] = bool(target.get("pinned") or r.get("pinned"))
            target["confidence"] = round(max(float(target.get("confidence") or 0.7), float(r.get("confidence") or 0.7)), 3)
            target["updated_at"] = now

    if merged_count:
        um["relationships"] = list(by_canon.values()) + kept_inactive
        merged_aliases_lower = {
            str(a).strip().lower()
            for rel_entry in by_canon.values()
            for a in (rel_entry.get("aliases") or [])
            if str(a).strip()
        }
        canon_names_lower = {str(rel_entry.get("person") or "").strip().lower() for rel_entry in by_canon.values()}
        for f in (profile.get("facts") or []):
            if not isinstance(f, dict) or f.get("status", "active") != "active" or f.get("category") != "person":
                continue
            fents = {str(e).strip().lower() for e in (f.get("entities") or [])}
            if fents & merged_aliases_lower and not (fents & canon_names_lower):
                f["status"] = "superseded"
                f["invalid_at"] = now
                f["updated_at"] = now
                f["last_audn_action"] = "SUPERSEDE"
                f["last_audn_reason"] = "Merged alias person record into canonical profile entry."
        # Re-sync active mirror person cards cleanly
        for rel_entry in by_canon.values():
            _apply_relationship_signal(
                profile,
                person=rel_entry["person"],
                relation_type=rel_entry.get("relation_type") or "collaborator",
                notes=rel_entry.get("notes") or "",
                episode_id=(rel_entry.get("shared_episodes") or [None])[0],
                now=now,
                aliases=aliases,
                explicit=bool(rel_entry.get("pinned") or float(rel_entry.get("confidence") or 0) >= 0.9),
                pinned=bool(rel_entry.get("pinned")),
            )
    return merged_count


def _decay_stale_interests(um: dict, now_dt: datetime) -> int:
    changed = 0
    for intr in (um.get("interests") or []):
        if not isinstance(intr, dict) or intr.get("status", "active") != "active" or intr.get("pinned"):
            continue
        ts = str(intr.get("last_seen_at") or "")
        if not ts:
            continue
        try:
            dt = datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S")
            age_days = (now_dt - dt).total_seconds() / 86400.0
            if age_days >= _STALE_INTEREST_DAYS:
                new_aff = round(max(0.20, float(intr.get("affinity") or 0.6) * 0.85), 3)
                if new_aff != intr.get("affinity"):
                    intr["affinity"] = new_aff
                    changed += 1
        except ValueError:
            continue
    return changed


def _purge_legacy_project_chatter(profile: dict) -> int:
    """Drop old non-pinned project spec/task entries synced into facts[] before User Model gating."""
    facts = profile.get("facts") or []
    kept = []
    removed = 0
    for f in facts:
        if not isinstance(f, dict):
            continue
        cat = str(f.get("category") or "fact")
        pinned = bool(f.get("pinned")) or f.get("evidence_tier") == "explicit_pin"
        txt = str(f.get("text") or "")
        attr = str(f.get("attribute") or "")
        if not pinned and cat == "fact" and not attr.startswith("identity:") and _is_project_scoped_statement(txt, txt, attr, "fact"):
            removed += 1
            continue
        if not pinned and cat == "preference" and _is_project_scoped_statement(txt, txt, attr, "preference"):
            removed += 1
            continue
        kept.append(f)
    if removed:
        profile["facts"] = kept
    return removed


def _build_consolidation_prompt(um: dict, episodes: list[dict]) -> str:
    ep_briefs = [
        {
            "title": e.get("title", ""),
            "topics": (e.get("topics") or [])[:5],
            "participants": (e.get("participants") or [])[:6],
            "status": e.get("status", "active"),
        }
        for e in episodes[:12]
        if isinstance(e, dict)
    ]
    hyps = [
        {"dimension": h.get("dimension"), "value": h.get("value"), "signals": h.get("signal_count", 1)}
        for h in (um.get("implicit_hypotheses") or [])
        if isinstance(h, dict) and h.get("status") == "pending"
    ][:12]
    snapshot = {
        "identity": um.get("identity", {}),
        "long_term_goals": [g.get("text") for g in (um.get("long_term_goals") or []) if isinstance(g, dict) and g.get("status", "active") == "active"][:6],
        "interests": [i.get("topic") for i in (um.get("interests") or []) if isinstance(i, dict) and i.get("status", "active") == "active"][:10],
        "relationships": [
            {"person": r.get("person"), "relation": r.get("relation_type"), "episodes": r.get("shared_episodes", [])}
            for r in (um.get("relationships") or [])
            if isinstance(r, dict) and r.get("status", "active") == "active"
        ][:12],
        "global_rules": [r.get("text") for r in (um.get("global_rules") or []) if isinstance(r, dict) and r.get("status", "active") == "active"][:8],
    }
    return f"""You are running offline Sleep-Time Consolidation for JAMES's User Model.
Distill ONLY enduring, cross-project user traits from the user's current profile snapshot, pending hypotheses, and project summaries.
NEVER output per-project deadlines, budgets, temporary unavailability, hardware specs (1080p, 30fps), or single-day tasks.

Output strict JSON ONLY:
{{
  "role": "",
  "add_interests": [],
  "add_goals": [],
  "retire_goals": [],
  "relationship_upgrades": [{{"person": "", "relation_type": "friend|teammate|mentor|colleague|family|collaborator", "notes": ""}}],
  "add_global_rules": []
}}

<current_user_model>
{json.dumps(snapshot, ensure_ascii=False)}
</current_user_model>

<pending_hypotheses>
{json.dumps(hyps, ensure_ascii=False)}
</pending_hypotheses>

<active_episodes_summary>
{json.dumps(ep_briefs, ensure_ascii=False)}
</active_episodes_summary>
"""


def _run_llm_reflection(
    um_snapshot: dict,
    episodes: list[dict],
    model_tier: str = "fast",
    llm_provider: str = "groq",
) -> dict:
    try:
        prov = (llm_provider or "groq").strip().lower()
        groq_key = (os.getenv("GROQ_API_KEY") or "").strip()
        gem_key = get_gemini_api_key()
        if prov == "groq" and not groq_key:
            if gem_key:
                prov = "gemini"
            else:
                return {}
        if prov == "gemini" and not gem_key:
            if groq_key:
                prov = "groq"
            else:
                return {}
        ext = Extractor()
        prompt = _build_consolidation_prompt(um_snapshot, episodes)
        if prov == "gemini":
            raw, _ = ext._call_gemini(prompt, ext.gemini_model, max_tokens=512)
        elif prov == "ollama":
            raw, _ = ext._call_ollama(prompt, ext.ollama_model, skip_gpu_check=True)
        else:
            preset = ext.resolve_preset(model_tier)
            raw, _ = ext._call_groq(prompt, preset["model"], preset.get("reasoning_effort"), max_tokens=512)
        parsed = _parse_json_object(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception as exc:
        print(f"[user_consolidator] LLM reflection skipped: {exc}")
        return {}


def consolidate_user_model(
    use_llm: bool = False,
    model_tier: str = "fast",
    llm_provider: str = "groq",
    purge_legacy_project_chatter: bool = True,
) -> dict[str, Any]:
    """Consolidate User Model deterministically (plus optional Sleep-Time LLM synthesis)."""
    now = get_current_time()
    try:
        now_dt = datetime.strptime(now[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        now_dt = datetime.now()

    episodes = load_all_episodes()
    um_for_llm: dict | None = None
    changes = {
        "aliases_merged": 0,
        "hypotheses_promoted": 0,
        "interests_decayed": 0,
        "legacy_project_facts_purged": 0,
        "llm_updates_applied": 0,
    }

    with tenant_lock():
        profile = load_user_profile()
        um = profile["user_model"]
        aliases = get_active_aliases()

        changes["aliases_merged"] += _merge_relationship_aliases(profile, aliases, now)

        # Promote any pending hypothesis with >= 2 signals
        for hyp in (um.get("implicit_hypotheses") or []):
            if not isinstance(hyp, dict) or hyp.get("status") != "pending":
                continue
            if int(hyp.get("signal_count") or 0) < 2:
                continue
            dim = hyp.get("dimension")
            ep0 = (hyp.get("source_episodes") or [None])[0]
            obs0 = (hyp.get("source_obs_ids") or [""])[0]
            if dim == "relationship":
                if _apply_relationship_signal(
                    profile, person=hyp["value"], relation_type=hyp.get("relation_hint") or "collaborator",
                    episode_id=ep0, obs_id=obs0, now=now, aliases=aliases, explicit=False,
                ):
                    hyp["status"] = "promoted"
                    changes["hypotheses_promoted"] += 1
            elif dim == "interest":
                if _apply_interest_signal(
                    profile, topic=hyp["value"], episode_id=ep0, obs_id=obs0, now=now, explicit=False,
                ):
                    hyp["status"] = "promoted"
                    changes["hypotheses_promoted"] += 1
            elif dim == "skill":
                if _apply_identity_signal(um, profile, "skill", hyp["value"], now):
                    hyp["status"] = "promoted"
                    changes["hypotheses_promoted"] += 1

        changes["interests_decayed"] += _decay_stale_interests(um, now_dt)
        if purge_legacy_project_chatter:
            changes["legacy_project_facts_purged"] += _purge_legacy_project_chatter(profile)

        um["dirty_turns"] = 0
        um["last_consolidated_at"] = now
        _rebuild_summary_lists(profile)
        save_user_profile(profile)
        invalidate_stable_vector_cache()
        if use_llm:
            um_for_llm = dict(um)

    if use_llm and um_for_llm is not None:
        patch = _run_llm_reflection(um_for_llm, episodes, model_tier=model_tier, llm_provider=llm_provider)
        if patch:
            with tenant_lock():
                profile = load_user_profile()
                um = profile["user_model"]
                aliases = get_active_aliases()
                applied = 0

                role_val = str(patch.get("role") or "").strip()
                if role_val and not has_sensitive_data(role_val) and not um["identity"].get("role"):
                    if _apply_identity_signal(um, profile, "role", role_val, now):
                        applied += 1

                for topic in (patch.get("add_interests") or [])[:4]:
                    t_str = str(topic or "").strip()
                    if t_str and not has_sensitive_data(t_str):
                        if _apply_interest_signal(profile, topic=t_str, now=now, explicit=False):
                            applied += 1

                for goal_txt in (patch.get("add_goals") or [])[:3]:
                    g_str = str(goal_txt or "").strip()
                    if g_str and not has_sensitive_data(g_str) and not _is_project_scoped_statement(g_str, g_str, "", "goal"):
                        if _apply_goal_or_rule_signal(profile, dim="goal", text=g_str, now=now, explicit=False):
                            applied += 1

                for old_g in (patch.get("retire_goals") or [])[:3]:
                    og = str(old_g or "").strip()
                    if og:
                        _apply_goal_or_rule_signal(profile, dim="goal", text=og, now=now, action="delete")
                        applied += 1

                for rel_up in (patch.get("relationship_upgrades") or [])[:5]:
                    if isinstance(rel_up, dict) and rel_up.get("person"):
                        p_str = str(rel_up["person"]).strip()
                        if p_str and not has_sensitive_data(p_str):
                            if _apply_relationship_signal(
                                profile,
                                person=p_str,
                                relation_type=str(rel_up.get("relation_type") or "collaborator"),
                                notes=str(rel_up.get("notes") or ""),
                                now=now,
                                aliases=aliases,
                                explicit=False,
                            ):
                                applied += 1

                for rule_txt in (patch.get("add_global_rules") or [])[:3]:
                    r_str = str(rule_txt or "").strip()
                    if r_str and not has_sensitive_data(r_str) and not _is_project_scoped_statement(r_str, r_str, "", "preference"):
                        if _apply_goal_or_rule_signal(profile, dim="global_rule", text=r_str, now=now, explicit=False):
                            applied += 1

                changes["llm_updates_applied"] = applied
                _rebuild_summary_lists(profile)
                save_user_profile(profile)
                invalidate_stable_vector_cache()

    return {"status": "consolidated", "changes": changes, "user_model": get_user_model()}


def schedule_user_model_consolidation(
    dirty_threshold: int = 3,
    use_llm: bool = False,
    model_tier: str = "fast",
    llm_provider: str = "groq",
) -> bool:
    """Trigger non-blocking Sleep-Time User Model consolidation if dirty_turns >= dirty_threshold."""
    profile = load_user_profile() or {}
    dirty = int((profile.get("user_model") or {}).get("dirty_turns") or 0)
    if dirty < dirty_threshold:
        return False

    cache_key = get_vector_cache_key()
    with _CONSOLIDATION_MUTEX:
        if cache_key in _IN_FLIGHT_KEYS:
            return False
        _IN_FLIGHT_KEYS.add(cache_key)

    def _worker() -> None:
        try:
            consolidate_user_model(
                use_llm=use_llm,
                model_tier=model_tier,
                llm_provider=llm_provider,
                purge_legacy_project_chatter=False,
            )
        except Exception as exc:
            print(f"[user_consolidator] Async consolidation error: {exc}")
        finally:
            with _CONSOLIDATION_MUTEX:
                _IN_FLIGHT_KEYS.discard(cache_key)

    ctx = contextvars.copy_context()
    t = threading.Thread(target=ctx.run, args=(_worker,), daemon=True, name="james-user-consolidator")
    t.start()
    return True
