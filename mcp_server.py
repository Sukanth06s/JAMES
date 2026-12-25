"""
mcp_server.py
-------------
Multi-tenant JAMES Persistent Memory MCP Server (Claude, Gemini, OpenAI/ChatGPT).

- Supports both local `stdio` mode and remote Streamable HTTP (`/mcp`) with a built-in
  `/setup` onboarding page (`GET /`) where each user chooses either:
    1) Isolated storage on the Oracle VM (./memory/users/<user_id>/), OR
    2) Their own PostgreSQL + pgvector database URL (Supabase / Neon).
- Requires NO GROQ_API_KEY: the host LLM acts as the brain and passes extracted signals.
- All internal logs go to stderr so stdout stays clean for stdio JSON-RPC.
"""

import argparse
import contextlib
import json
import logging
import os
import re
import sys
import time
from urllib.parse import parse_qs

_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(_PROJECT_ROOT)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

if not os.getenv("JAMES_MEMORY_PATH"):
    if not (
        os.path.isdir(os.path.join(_PROJECT_ROOT, ".git"))
        or os.path.isdir(os.path.join(_PROJECT_ROOT, "memory"))
    ):
        os.environ["JAMES_MEMORY_PATH"] = os.path.join(os.path.expanduser("~"), ".james", "memory")

if os.getenv("JAMES_USE_CLOUD_DB") != "1":
    os.environ["DATABASE_URL"] = ""

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="[james-mcp] %(levelname)s: %(message)s",
)

from mcp.server.fastmcp import FastMCP  # noqa: E402
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402

with contextlib.redirect_stdout(sys.stderr):
    from config import MEMORY_PATH
    from core.embeddings import (
        remove_observation_vector,
        reset_in_memory_vectors,
        store_observation_vector,
    )
    from core.episode import merge_episodes, move_observation_to_episode, split_episode
    from core.processor import confirm_ambiguous_match, ingest_observation
    from core.registry import register_alias
    from core.retrieval import format_retrieved_context_for_prompt, prepare_query, retrieve_context
    from core.security import has_sensitive_data
    from core.stable_memory import (
        derive_stable_memory_from_observation,
        forget_stable_memory,
        list_stable_memory,
        pin_stable_memory,
        remove_stable_memory_for_obs,
        retrieve_stable_memory,
    )
    from core.utils import get_current_time
    from storage.db import (
        append_decision_log,
        append_tool_call_log,
        clear_all_memory,
        delete_observation,
        generate_id,
        get_current_user_id,
        is_postgres_enabled,
        load_all_candidates,
        load_all_episodes,
        load_all_observations,
        load_decision_logbook,
        load_tool_call_logs,
        reset_current_database_url,
        reset_current_user_id,
        set_current_database_url,
        set_current_user_id,
        tenant_lock,
        update_observation,
    )
    from storage.auth import (
        AuthError,
        is_supabase_auth_enabled,
        login_user,
        send_login_otp,
        verify_access_token,
        verify_login_otp,
    )
    from storage.tenants import (
        create_tenant,
        list_tenants_for_owner,
        purge_expired_retained_tenants,
        resolve_token,
        resolve_token_for_inspect,
        reveal_tenant_token,
        revoke_tenant,
    )

_LOCAL_USER_ID = (os.getenv("JAMES_USER_ID") or "default").strip() or "default"
set_current_user_id(_LOCAL_USER_ID)

_ACTIVE_TRANSPORT = "mcp-stdio"

_PARTICIPANT_REMOVAL_RE = re.compile(
    r"("
    r"\b(?:left\s+(?:the\s+|our\s+)?(?:team|project|group|company|org|[A-Z][a-zA-Z0-9_-]+)|was\s+removed|is\s+removed|removed\s+from|no\s+longer\s+(?:on|in|with|part\s+of)|dropped\s+out|quit|resign(?:ed)?)\b"
    r"|\b(?:[A-Z][a-z]{1,24}\s+left)\b"
    r"|\breplac(?:e|ed|ing)\s+(?:[A-Z][a-z]{1,24}|him|her|them|someone|teammate|member|participant|owner|lead)\s+(?:with|by)\b"
    r"|\bswitch(?:ed|ing)?\s+out\s+[A-Z][a-z]{1,24}\b"
    r")"
)


def _has_participant_removal_cue(text: str | None) -> bool:
    if not text:
        return False
    return bool(_PARTICIPANT_REMOVAL_RE.search(str(text)))

_SERVER_INSTRUCTIONS = (
    "JAMES is the user's persistent long-term memory across conversations.\n"
    "- At the start of every conversation, and before answering anything about the user's projects, "
    "people/teammates, plans, deadlines, or preferences, call james_recall.\n"
    "- Whenever the user shares durable info (projects, teammates, deadlines, decisions, plans, "
    "preferences, progress updates), call james_remember immediately without waiting to be asked.\n"
    "- Whenever someone leaves, is replaced, or switches projects, set remove_entities to who left. "
    "A swap between two projects requires one james_remember call per project.\n"
    "- Use james_forget or james_edit to delete or correct mistakes.\n"
    "- If a result returns status='ambiguous', resolve it with james_confirm_episode.\n"
    "- If a JAMES call fails or is unavailable, tell the user in that same reply."
)

mcp = FastMCP(
    "JAMES",
    instructions=_SERVER_INSTRUCTIONS,
    stateless_http=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def _merge_unique(*lists: list[str] | None) -> list[str]:
    seen = set()
    out = []
    for items in lists:
        for item in items or []:
            s = str(item or "").strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                out.append(s)
    return out


def _record_tool_action(
    decision: str,
    engine_reason: str,
    caller_reason: str = "",
    obs_id: str | None = None,
    obs_text: str = "",
    obs_topics: list[str] | None = None,
    obs_entities: list[str] | None = None,
    obs_intent: str = "",
    target_id: str | None = None,
    target_title: str | None = None,
    persist: bool = True,
) -> tuple[str, str]:
    """Record a mutating MCP tool action in decision_logbook and stderr logs."""
    caller = (caller_reason or "").strip()
    full_reason = f"{engine_reason} | Caller reason: {caller}" if caller else engine_reason
    log_id = generate_id("log") if persist else "reset"
    if persist:
        entry = {
            "log_id": log_id,
            "timestamp": get_current_time(),
            "obs_id": obs_id,
            "obs_text": (obs_text or "")[:300],
            "obs_topics": obs_topics or [],
            "obs_entities": obs_entities or [],
            "obs_intent": obs_intent or "",
            "decision": decision,
            "target_id": target_id,
            "target_title": target_title,
            "final_score": None,
            "thresholds": {},
            "reason": full_reason,
            "episodes_evaluated": [],
        }
        append_decision_log(entry)
    logging.info("Action=%s target=%s obs=%s reason=%s", decision, target_id, obs_id, full_reason)
    return log_id, full_reason


def _log_tool_call(
    tool_name: str,
    main_idea: str,
    purpose: str = "",
    status: str = "ok",
) -> str:
    """Persist a high-level MCP tool call log (tool, query main idea, LLM purpose, timestamp)."""
    call_id = generate_id("call")
    ts = get_current_time()
    idea_clean = " ".join(str(main_idea or "").split())[:300]
    purpose_clean = " ".join(str(purpose or "").split())[:300] or "Not specified by caller"
    entry = {
        "call_id": call_id,
        "timestamp": ts,
        "tool_name": tool_name,
        "main_idea": idea_clean,
        "purpose": purpose_clean,
        "status": str(status or "ok"),
    }
    try:
        append_tool_call_log(entry)
    except Exception as exc:
        logging.warning("Failed to persist tool_call_log: %s", exc)
    logging.info(
        "TOOL_CALL ts=%s tool=%s idea=%r purpose=%r status=%s",
        ts,
        tool_name,
        idea_clean,
        purpose_clean,
        status,
    )
    return call_id


@mcp.tool()
def james_recall(
    query: str,
    top_k_episodes: int = 3,
    top_k_observations: int = 4,
    include_history: bool = False,
    purpose: str = "",
) -> dict:
    """Recall persistent memory about user projects, teammates, deadlines, decisions, and preferences.

    When to call: Call at the START of every conversation and BEFORE answering any question
    about past projects, people, plans, preferences, or ongoing work — without waiting to be asked.

    Args:
        query: The user's question, project name, teammate, or topic to search.
        top_k_episodes: Maximum number of matching episodes to return.
        top_k_observations: Maximum number of matching observations to return.
        include_history: Set True to also include superseded/outdated observations in context.
        purpose: Brief explanation from the LLM for why it is calling james_recall.
    """
    with contextlib.redirect_stdout(sys.stderr):
        pq = prepare_query(query)
        retrieved = retrieve_context(
            query_or_message=query,
            top_k_episodes=top_k_episodes,
            top_k_observations=top_k_observations,
            prepared_query=pq,
        )
        stable_matches = retrieve_stable_memory(
            query_tokens=pq.get("tokens", set()),
            query_vec=pq.get("vector"),
            top_k=4,
            include_history=include_history,
        )
        formatted = format_retrieved_context_for_prompt(
            retrieved,
            include_history=include_history,
            stable_items=stable_matches,
        )
        _log_tool_call(
            tool_name="james_recall",
            main_idea=query,
            purpose=purpose or "Retrieve relevant memories for the current conversation",
            status=f"{len(retrieved)} episode match(es), {len(stable_matches)} stable",
        )

    return {
        "context": formatted,
        "matches": retrieved,
        "stable_memory": stable_matches,
    }


@mcp.tool()
def james_remember(
    text: str,
    topics: list[str],
    entities: list[str] | None = None,
    intent: str = "statement",
    remove_entities: list[str] | None = None,
    summary: str = "",
    takeaway: str = "",
    attribute: str = "",
    source: str = "user_stated",
    added_entities: list[str] | None = None,
    removed_entities: list[str] | None = None,
    entity_types: dict[str, str] | None = None,
    valid_until: str | None = None,
    eligible: bool | None = None,
    idempotency_key: str = "",
    confidence: float = 1.0,
    reason: str = "",
) -> dict:
    """Save durable user memory (projects, teammates, decisions, deadlines, preferences, team changes).

    When to call: Call IMMEDIATELY and WITHOUT being asked whenever the user shares a project,
    teammate/person, deadline/date, decision, plan, goal, preference, or progress update.
    For any team departure, replacement, or project switch, you MUST set remove_entities for who left.
    A swap across two projects requires two calls (one per project).

    Examples:
    - "Suraj is removed and Vijay is added to IndiGo":
      topics=["indigo", "stock-tracking"], entities=["Pawan", "Vijay"], remove_entities=["Suraj"], intent="update"
    - "Deadline moved from Jan 15 to Feb 1":
      topics=["indigo", "deadline"], entities=["IndiGo"], attribute="deadline", intent="update"
    - "Alice and Bob switched between Alpha and Beta projects" (2 calls):
      Call 1 (Alpha): entities=["Alice"], remove_entities=["Bob"], topics=["alpha"], intent="update"
      Call 2 (Beta):  entities=["Bob"], remove_entities=["Alice"], topics=["beta"], intent="update"

    Args:
        text: The factual statement, decision, or update to remember.
        topics: 1-5 concise lowercase topic/project keywords (e.g. ["indigo", "college-project"]).
        entities: Active people, projects, or tools in this update (e.g. ["Pawan", "Vijay"]).
        intent: One of "statement", "preference", "decision", "goal", "update", "fact".
        remove_entities: REQUIRED whenever someone leaves, is removed, replaced, or switches out.
        summary: One-sentence summary of the memory.
        takeaway: Concise actionable takeaway, if any.
        attribute: Optional key for conflict detection on updates (e.g. "deadline", "budget", "owner").
        source: Origin of the fact: "user_stated" or "model_inferred".
        added_entities: Optional structured list of newly added entities (merged with entities).
        removed_entities: Optional structured alias for remove_entities (merged with remove_entities).
        entity_types: Optional map of entity name -> type ("person" | "project" | "topic").
        valid_until: Optional ISO expiry timestamp (e.g. "2026-12-31") for time-scoped facts.
        eligible: Set False for uncertain/traceability-only notes excluded from normal recall.
        idempotency_key: Optional client deduplication key to avoid duplicate writes on retries.
        confidence: Confidence score in [0.0, 1.0].
    """
    if has_sensitive_data(text):
        return {
            "status": "rejected",
            "obs_id": None,
            "warnings": ["Rejected: input appears to contain sensitive credentials, API keys, or ID/card numbers."],
            "next_step": "Do not store secrets or ID numbers in JAMES.",
        }

    merged_entities = _merge_unique(entities, added_entities)
    merged_removals = _merge_unique(remove_entities, removed_entities)

    warnings: list[str] = []
    if _has_participant_removal_cue(text) and not merged_removals:
        warnings.append(
            "The text mentions a removal/replacement/departure, but remove_entities is empty. "
            "Re-call james_remember with remove_entities=[...] so past_participants updates properly."
        )

    with contextlib.redirect_stdout(sys.stderr):
        result = ingest_observation(
            text=text,
            topics=topics,
            entities=merged_entities,
            intent=intent,
            remove_entities=merged_removals,
            summary=summary,
            takeaway=takeaway,
            source_model="mcp-host-llm",
            attribute=attribute,
            source=source,
            entity_types=entity_types,
            eligible=eligible,
            valid_until=valid_until,
            client="mcp-host-llm",
            surface=_ACTIVE_TRANSPORT,
            idempotency_key=idempotency_key,
            confidence=confidence,
        )

    obs = result.get("observation") or {}
    ep = result.get("episode") or {}
    cand = result.get("candidate") or {}
    pending = result.get("pending_episode") or {}
    pending_cand = result.get("pending_candidate") or {}
    status = result.get("status")
    supersedes = result.get("supersedes") or []

    if supersedes:
        warnings.append(f"conflict_resolved: superseded {', '.join(supersedes)}")

    if merged_removals and status not in ("matched", "promoted"):
        warnings.append(
            f"remove_entities={merged_removals} was provided, but status is '{status}' (not linked to an existing episode). "
            "Confirm the target episode with james_confirm_episode if this update belongs to an existing project."
        )

    if status in ("matched", "promoted"):
        next_step = f"Saved to episode '{ep.get('title')}' ({ep.get('episode_id')})."
    elif status == "ambiguous":
        if pending:
            next_step = (
                f"Ambiguous match to episode '{pending.get('title')}' ({pending.get('episode_id')}). "
                f"Call james_confirm_episode(obs_id='{obs.get('id')}', episode_id='{pending.get('episode_id')}') to link, "
                f"or call james_confirm_episode(obs_id='{obs.get('id')}') with no IDs to separate into a new candidate."
            )
        elif pending_cand:
            next_step = (
                f"Ambiguous match to candidate '{pending_cand.get('title')}' ({pending_cand.get('candidate_id')}). "
                f"Call james_confirm_episode(obs_id='{obs.get('id')}', candidate_id='{pending_cand.get('candidate_id')}') to link, "
                f"or call james_confirm_episode(obs_id='{obs.get('id')}') with no IDs to separate into a new candidate."
            )
        else:
            next_step = f"Ambiguous match for {obs.get('id')}. Use james_confirm_episode to resolve."
    elif status == "candidate":
        next_step = f"Stored in candidate '{cand.get('title')}' ({cand.get('candidate_id')})."
    elif status == "recorded_ineligible":
        next_step = f"Recorded {obs.get('id')} with eligible=False (excluded from recall/promotion)."
    elif status == "idempotent_duplicate":
        next_step = f"Matched duplicate of existing observation {obs.get('id')} (confirmations incremented)."
    else:
        next_step = "No durable observation was stored (status='skipped')."

    ep_meta = (ep.get("metadata") or {}) if ep else {}
    decision_log = result.get("decision_log") or {}
    engine_reason = (decision_log.get("reason") or next_step).strip()
    caller_reason = (reason or "").strip()
    full_reason = f"{engine_reason} | Caller reason: {caller_reason}" if caller_reason else engine_reason
    retrieved_matches = result.get("retrieved") or []
    retrieved_context = (
        format_retrieved_context_for_prompt(retrieved_matches)
        if retrieved_matches
        else ""
    )
    logging.info(
        "Action=remember(%s) obs=%s ep=%s cand=%s reason=%s",
        status,
        obs.get("id"),
        ep.get("episode_id"),
        cand.get("candidate_id"),
        full_reason,
    )
    _log_tool_call(
        tool_name="james_remember",
        main_idea=f"{text} (topics={topics})",
        purpose=caller_reason or f"Store/update {intent} memory",
        status=str(status or "ok"),
    )
    return {
        "status": status,
        "obs_id": obs.get("id"),
        "episode_id": ep.get("episode_id"),
        "episode_title": ep.get("title"),
        "active_participants": ep.get("participants", []) if ep else None,
        "past_participants": ep_meta.get("past_participants", []) if ep else None,
        "candidate_id": cand.get("candidate_id"),
        "candidate_title": cand.get("title"),
        "pending_episode_id": pending.get("episode_id"),
        "pending_episode_title": pending.get("title"),
        "pending_candidate_id": pending_cand.get("candidate_id"),
        "pending_candidate_title": pending_cand.get("title"),
        "match_score": result.get("match_score", 0.0),
        "match_reasons": result.get("match_reasons") or {},
        "supersedes": supersedes,
        "retrieved_context": retrieved_context,
        "retrieved_matches": retrieved_matches,
        "log_id": decision_log.get("log_id"),
        "reasoning": full_reason,
        "warnings": warnings,
        "next_step": next_step,
    }


@mcp.tool()
def james_forget(obs_id: str, reason: str = "") -> dict:
    """Delete an observation from JAMES memory and remove its vector, episode/candidate links, and derived stable memory.

    When to call: Call when the user asks to delete a memory, or to clean up an incorrect entry.
    """
    with contextlib.redirect_stdout(sys.stderr):
        deleted = delete_observation(obs_id)
        stable_removed = remove_stable_memory_for_obs(obs_id)
        if deleted:
            remove_observation_vector(obs_id)
        engine_reason = (
            f"Deleted observation {obs_id}, removed its vector, unlinked from episodes/candidates, "
            f"and updated stable memory (removed={stable_removed})."
            if deleted
            else f"Observation {obs_id} was not found; no changes made."
        )
        log_id, full_reason = _record_tool_action(
            decision="observation_deleted" if deleted else "observation_delete_not_found",
            engine_reason=engine_reason,
            caller_reason=reason,
            obs_id=obs_id,
        )
        _log_tool_call(
            tool_name="james_forget",
            main_idea=f"Forget observation {obs_id}",
            purpose=reason or "Delete memory entry",
            status="deleted" if deleted else "not_found",
        )

    return {
        "status": "deleted" if deleted else "not_found",
        "obs_id": obs_id,
        "stable_memory_updated": stable_removed,
        "log_id": log_id,
        "reasoning": full_reason,
    }


@mcp.tool()
def james_edit(
    obs_id: str,
    text: str | None = None,
    topics: list[str] | None = None,
    entities: list[str] | None = None,
    attribute: str | None = None,
    reason: str = "",
) -> dict:
    """Edit an existing observation's text, topics, entities, or attribute key and re-embed its vector.

    When to call: Call to fix a typo, re-tag topics/entities, or correct an existing observation in place.
    """
    if text and has_sensitive_data(text):
        return {"status": "rejected", "obs_id": obs_id, "error": "Sensitive content is not allowed."}

    with contextlib.redirect_stdout(sys.stderr):
        with tenant_lock():
            observations = load_all_observations()
            obs = next((o for o in observations if o.get("id") == obs_id), None)
            if obs is None:
                return {"status": "not_found", "obs_id": obs_id}

            changed_fields = []
            if text is not None:
                obs["text"] = text.strip()
                changed_fields.append("text")
            if topics is not None:
                obs["topics"] = [str(t).strip() for t in topics if str(t).strip()]
                changed_fields.append("topics")
            if entities is not None:
                obs["entities"] = [str(e).strip() for e in entities if str(e).strip()]
                changed_fields.append("entities")
            if attribute is not None:
                obs.setdefault("metadata", {})["attribute"] = attribute.strip().lower()
                changed_fields.append("attribute")

            update_observation(obs)
            store_observation_vector(
                obs_id=obs["id"],
                text=obs.get("text", ""),
                topics=obs.get("topics", []),
                entities=obs.get("entities", []),
            )
            derive_stable_memory_from_observation(obs, routing_status="matched")
            engine_reason = (
                f"Edited observation {obs_id} fields ({', '.join(changed_fields) or 'none'}), "
                f"re-embedded dense vector, and refreshed derived stable memory."
            )
            log_id, full_reason = _record_tool_action(
                decision="observation_edited",
                engine_reason=engine_reason,
                caller_reason=reason,
                obs_id=obs_id,
                obs_text=obs.get("text", ""),
                obs_topics=obs.get("topics", []),
                obs_entities=obs.get("entities", []),
                obs_intent=obs.get("intent", ""),
            )
            _log_tool_call(
                tool_name="james_edit",
                main_idea=f"Edit {obs_id}: {obs.get('text', '')}",
                purpose=reason or f"Update fields ({', '.join(changed_fields) or 'none'})",
                status="updated",
            )

    return {"status": "updated", "observation": obs, "log_id": log_id, "reasoning": full_reason}


@mcp.tool()
def james_confirm_episode(
    obs_id: str,
    episode_id: str | None = None,
    candidate_id: str | None = None,
    reason: str = "",
) -> dict:
    """Confirm or split an ambiguous episode match returned by james_remember.

    When to call: Call when james_remember returns status='ambiguous' (or a wrong match).
    - Pass episode_id='ep_...' to link to that episode.
    - Pass candidate_id='cand_...' to link to that candidate.
    - Omit both episode_id and candidate_id to reject the match and start a separate candidate.
    """
    with contextlib.redirect_stdout(sys.stderr):
        res = confirm_ambiguous_match(
            obs_id=obs_id,
            target_episode_id=episode_id,
            target_candidate_id=candidate_id,
        )
    dlog = res.get("decision_log") or {}
    engine_reason = dlog.get("reason") or f"Confirmed match resolution for {obs_id} (status={res.get('status')})."
    caller = (reason or "").strip()
    full_reason = f"{engine_reason} | Caller reason: {caller}" if caller else engine_reason
    logging.info("Action=confirm_episode obs=%s status=%s reason=%s", obs_id, res.get("status"), full_reason)
    _log_tool_call(
        tool_name="james_confirm_episode",
        main_idea=f"Confirm {obs_id} -> {episode_id or candidate_id or 'separate'}",
        purpose=caller or "Resolve ambiguous episode match",
        status=str(res.get("status") or "ok"),
    )
    res["log_id"] = dlog.get("log_id")
    res["reasoning"] = full_reason
    return res


@mcp.tool()
def james_list_episodes(purpose: str = "") -> list[dict]:
    """List all permanent memory episodes with titles, topics, active_participants, and past_participants.

    When to call: Call when you need to inspect existing episodes or check active vs past members.
    """
    with contextlib.redirect_stdout(sys.stderr):
        episodes = load_all_episodes()
        _log_tool_call(
            tool_name="james_list_episodes",
            main_idea="List permanent memory episodes",
            purpose=purpose or "Inspect stored episodes and participants",
            status=f"{len(episodes)} episode(s)",
        )

    return [
        {
            "episode_id": ep.get("episode_id"),
            "title": ep.get("title"),
            "status": ep.get("status"),
            "topics": ep.get("topics", []),
            "active_participants": ep.get("participants", []),
            "past_participants": (ep.get("metadata") or {}).get("past_participants", []),
            "observation_count": len(ep.get("related_observations", [])),
            "last_updated": ep.get("last_updated"),
        }
        for ep in episodes
    ]


@mcp.tool()
def james_merge_episodes(target_episode_id: str, source_episode_id: str, reason: str = "") -> dict:
    """Merge two duplicate or closely related episodes into target_episode_id and remove source_episode_id.

    When to call: Call when two episodes represent the same project/context and should be combined.
    """
    with contextlib.redirect_stdout(sys.stderr):
        merged = merge_episodes(target_episode_id=target_episode_id, source_episode_id=source_episode_id)
        if merged is None:
            return {"status": "error", "error": "Could not merge episodes (check IDs are distinct and exist)."}
        log_id, full_reason = _record_tool_action(
            decision="episodes_merged",
            engine_reason=f"Merged episode {source_episode_id} into {target_episode_id} ('{merged.get('title')}').",
            caller_reason=reason,
            target_id=target_episode_id,
            target_title=merged.get("title"),
        )
        _log_tool_call(
            tool_name="james_merge_episodes",
            main_idea=f"Merge {source_episode_id} -> {target_episode_id}",
            purpose=reason or "Combine duplicate/related episodes",
            status="merged",
        )
    return {"status": "merged", "episode": merged, "log_id": log_id, "reasoning": full_reason}


@mcp.tool()
def james_split_episode(episode_id: str, obs_ids: list[str], new_title: str = "", reason: str = "") -> dict:
    """Split selected observation IDs out of an over-merged episode into a separate new episode.

    When to call: Call when unrelated observations were merged into one episode and should be separated.
    """
    with contextlib.redirect_stdout(sys.stderr):
        res = split_episode(episode_id=episode_id, obs_ids=obs_ids, new_title=new_title)
        new_ep = res.get("new_episode") or {}
        log_id, full_reason = _record_tool_action(
            decision="episode_split",
            engine_reason=(
                f"Split {len(obs_ids)} observation(s) from {episode_id} into new episode "
                f"{new_ep.get('episode_id')} ('{new_ep.get('title')}')."
            ),
            caller_reason=reason,
            target_id=new_ep.get("episode_id") or episode_id,
            target_title=new_ep.get("title"),
        )
        _log_tool_call(
            tool_name="james_split_episode",
            main_idea=f"Split {len(obs_ids)} obs from {episode_id}",
            purpose=reason or "Separate unrelated observations into new episode",
            status="split",
        )
    return {"status": "split", **res, "log_id": log_id, "reasoning": full_reason}


@mcp.tool()
def james_move_observation(obs_id: str, target_episode_id: str, reason: str = "") -> dict:
    """Move an existing observation from its current episode or candidate into target_episode_id.

    When to call: Call to reassign a misplaced observation to the right episode.
    """
    with contextlib.redirect_stdout(sys.stderr):
        res = move_observation_to_episode(obs_id=obs_id, target_episode_id=target_episode_id)
        ep = res.get("target_episode") or {}
        log_id, full_reason = _record_tool_action(
            decision="observation_moved",
            engine_reason=f"Moved observation {obs_id} into episode {target_episode_id} ('{ep.get('title')}').",
            caller_reason=reason,
            obs_id=obs_id,
            target_id=target_episode_id,
            target_title=ep.get("title"),
        )
        _log_tool_call(
            tool_name="james_move_observation",
            main_idea=f"Move {obs_id} -> {target_episode_id}",
            purpose=reason or "Reassign misplaced observation",
            status="moved",
        )
    return {"status": "moved", **res, "log_id": log_id, "reasoning": full_reason}


@mcp.tool()
def james_stable_memory(
    action: str = "list",
    item_id: str = "",
    text: str = "",
    category: str = "fact",
    entities: list[str] | None = None,
    attribute: str = "",
    alias_from: str = "",
    alias_to: str = "",
    reason: str = "",
) -> dict:
    """Inspect or curate derived Stable User Memory (durable facts, preferences, goals) and canonical aliases.

    Args:
        action: "list" | "pin" | "forget" | "alias"
        item_id: Required when action="forget" (sm_... ID from list).
        text: Required when action="pin".
        category: "fact" | "preference" | "goal" | "person" | "interest" (for pin).
        entities: Optional entities for action="pin".
        attribute: Optional attribute key for action="pin".
        alias_from: Shorthand term when action="alias" (e.g. "k8s").
        alias_to: Canonical term when action="alias" (e.g. "kubernetes").
        reason: Optional explanation for why this stable memory action is being performed.
    """
    act = (action or "list").strip().lower()
    with contextlib.redirect_stdout(sys.stderr):
        if act == "list":
            items = list_stable_memory(include_inactive=False)
            _log_tool_call(
                tool_name="james_stable_memory",
                main_idea="List stable user memory items",
                purpose=reason or "Inspect durable facts and preferences",
                status=f"{len(items)} item(s)",
            )
            return {"status": "ok", "count": len(items), "items": items}
        if act == "pin":
            item = pin_stable_memory(text=text, category=category, entities=entities, attribute=attribute)
            log_id, full_reason = _record_tool_action(
                decision="stable_memory_pinned",
                engine_reason=f"Pinned {category} item {item.get('id')} to Stable User Memory.",
                caller_reason=reason,
                obs_text=text,
                obs_entities=entities or [],
                target_id=item.get("id"),
                target_title=category,
            )
            _log_tool_call(
                tool_name="james_stable_memory",
                main_idea=f"Pin {category}: {text}",
                purpose=reason or "Save durable user fact/preference",
                status="pinned",
            )
            return {"status": "pinned", "item": item, "log_id": log_id, "reasoning": full_reason}
        if act == "forget":
            ok = forget_stable_memory(item_id=item_id)
            log_id, full_reason = _record_tool_action(
                decision="stable_memory_forgotten" if ok else "stable_memory_not_found",
                engine_reason=(
                    f"Removed Stable User Memory item {item_id}."
                    if ok
                    else f"Stable User Memory item {item_id} was not found."
                ),
                caller_reason=reason,
                target_id=item_id,
            )
            _log_tool_call(
                tool_name="james_stable_memory",
                main_idea=f"Forget stable item {item_id}",
                purpose=reason or "Remove durable fact/preference",
                status="deleted" if ok else "not_found",
            )
            return {"status": "deleted" if ok else "not_found", "item_id": item_id, "log_id": log_id, "reasoning": full_reason}
        if act == "alias":
            aliases = register_alias(alias=alias_from, canonical=alias_to)
            log_id, full_reason = _record_tool_action(
                decision="alias_registered",
                engine_reason=f"Registered canonical alias '{alias_from}' -> '{alias_to}'.",
                caller_reason=reason,
                target_id=alias_to,
                target_title=f"{alias_from} -> {alias_to}",
            )
            _log_tool_call(
                tool_name="james_stable_memory",
                main_idea=f"Register alias {alias_from} -> {alias_to}",
                purpose=reason or "Normalize entity alias",
                status="alias_saved",
            )
            return {"status": "alias_saved", "aliases": aliases, "log_id": log_id, "reasoning": full_reason}
    return {"status": "error", "error": f"Unknown action '{action}'. Use list, pin, forget, or alias."}


@mcp.tool()
def james_reset_memory(confirm: str = "", reason: str = "") -> dict:
    """Erase ALL stored memories (episodes, candidates, observations, vectors, and stable memory) for the active user only.

    WARNING: Destructive! Call ONLY when the user explicitly asks to wipe/reset all JAMES memory.
    Never call without user intent. Requires exact confirmation string confirm='RESET ALL MEMORY'.
    """
    if (confirm or "").strip().upper() != "RESET ALL MEMORY":
        return {
            "status": "confirmation_required",
            "user_id": get_current_user_id(),
            "message": (
                "Refused to wipe memory without explicit confirmation. "
                "Ask the user to confirm erasing ALL JAMES memory, then re-call with confirm='RESET ALL MEMORY'."
            ),
        }

    with contextlib.redirect_stdout(sys.stderr):
        with tenant_lock():
            clear_all_memory()
            reset_in_memory_vectors()
            eps = load_all_episodes()
            cands = load_all_candidates()
            obs = load_all_observations()
        _, full_reason = _record_tool_action(
            decision="memory_reset",
            engine_reason=f"Cleared all memory layers for user {get_current_user_id()}.",
            caller_reason=reason,
            target_id=get_current_user_id(),
            persist=False,
        )
        _log_tool_call(
            tool_name="james_reset_memory",
            main_idea=f"Reset all memory for {get_current_user_id()}",
            purpose=reason or "User requested full memory wipe",
            status="reset",
        )

    return {
        "status": "reset",
        "user_id": get_current_user_id(),
        "counts": {
            "episodes": len(eps),
            "candidates": len(cands),
            "observations": len(obs),
        },
        "reasoning": full_reason,
        "message": "All memory for this user profile has been cleared. Your MCP URL and token remain active.",
    }


@mcp.tool()
def james_health(purpose: str = "") -> dict:
    """Check JAMES memory server health, active storage mode, latency, and stored counts.

    When to call: Call to verify JAMES is alive or troubleshoot missing memories.
    """
    t0 = time.perf_counter()
    with contextlib.redirect_stdout(sys.stderr):
        eps = load_all_episodes()
        cands = load_all_candidates()
        obs = load_all_observations()
        _log_tool_call(
            tool_name="james_health",
            main_idea="Check JAMES server health and counts",
            purpose=purpose or "Verify JAMES availability",
            status="ok",
        )
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    return {
        "status": "ok",
        "user_id": get_current_user_id(),
        "storage": "postgres_pgvector" if is_postgres_enabled() else "local",
        "memory_path": os.path.abspath(MEMORY_PATH),
        "latency_ms": latency_ms,
        "counts": {
            "episodes": len(eps),
            "candidates": len(cands),
            "observations": len(obs),
        },
    }


@mcp.prompt()
def james_memory_protocol() -> str:
    """Activate JAMES's proactive recall-and-remember workflow for this chat."""
    return _SERVER_INSTRUCTIONS


_SETUP_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>JAMES Persistent Memory</title>
  <style>
    :root{--bg:#f2f8f4;--card:#fff;--border:#d7e7dd;--ink:#11261b;--muted:#587264;--accent:#0f8a58;--accent-hover:#0b7047;--soft:#eef7f1;--danger:#b91c1c}
    *{box-sizing:border-box}
    body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:linear-gradient(180deg,#ebf5ee 0%,var(--bg) 100%);color:var(--ink);margin:0;padding:28px 16px;min-height:100vh}
    .shell{max-width:760px;margin:0 auto}
    .card{background:var(--card);border:1px solid var(--border);border-radius:18px;padding:28px;box-shadow:0 12px 32px rgba(15,80,45,.07);margin-bottom:18px}
    .brand{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:18px}
    .brand-left{display:flex;align-items:center;gap:10px}
    .logo{width:34px;height:34px;border-radius:10px;background:var(--accent);color:#fff;display:grid;place-items:center;font-weight:800;font-size:1rem}
    h1{margin:0;font-size:1.3rem;letter-spacing:-.01em}
    h2{margin:0 0 6px;font-size:1.05rem}
    p{margin:0 0 14px;color:var(--muted);font-size:.9rem;line-height:1.5}
    .grid-2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
    @media (max-width:620px){.grid-2{grid-template-columns:1fr}}
    label{display:block;font-weight:600;font-size:.83rem;margin:12px 0 6px;color:#274535}
    input,select{width:100%;padding:10px 12px;border:1px solid #c6dcd0;border-radius:10px;font-size:.92rem;background:#fff;color:var(--ink);outline:none;transition:border-color .15s}
    input:focus,select:focus{border-color:var(--accent)}
    button{margin-top:14px;width:100%;padding:10px 14px;border:0;border-radius:10px;background:var(--accent);color:#fff;font-weight:600;font-size:.92rem;cursor:pointer;transition:background .15s}
    button:hover{background:var(--accent-hover)}
    .btn-sm{width:auto;margin-top:0;padding:7px 12px;font-size:.82rem;border-radius:8px}
    .btn-secondary{background:var(--soft);color:#15472e;border:1px solid #c6dcd0}
    .btn-secondary:hover{background:#dfeee5}
    .btn-danger{width:auto;margin-top:0;padding:7px 12px;font-size:.82rem;border-radius:8px;background:#fef2f2;color:var(--danger);border:1px solid #fecaca}
    .btn-danger:hover{background:#fee2e2}
    .tabs{display:flex;gap:8px;margin-bottom:16px;background:var(--soft);padding:5px;border-radius:12px;border:1px solid var(--border)}
    .tab{margin-top:0;flex:1;padding:8px 10px;background:transparent;color:#355947;border:0;border-radius:8px;font-size:.86rem}
    .tab:hover{background:#e2f0e7}
    .tab.active{background:var(--accent);color:#fff}
    .badge{display:inline-flex;align-items:center;padding:5px 11px;border-radius:999px;background:var(--soft);border:1px solid #bfe3cd;font-size:.8rem;color:#0f6c45;font-weight:600}
    .box{margin-top:16px;padding:16px;border-radius:12px;background:#f0f9f4;border:1px solid #bfe3cd;font-size:.86rem;word-break:break-all;display:none}
    .ok{margin-top:12px;padding:10px 12px;border-radius:9px;background:#eef8f2;border:1px solid #bfe3cd;color:#0f6c45;font-size:.85rem;display:none}
    .err{margin-top:12px;padding:10px 12px;border-radius:9px;background:#fef2f2;border:1px solid #fecaca;color:var(--danger);font-size:.85rem;display:none}
    .warn{padding:14px;border-radius:12px;background:#fffbeb;border:1px solid #fde68a;color:#92400e;font-size:.88rem;line-height:1.45}
    .token-row{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:13px 14px;border:1px solid #e1efe7;border-radius:12px;margin-top:10px;background:#fbfefd}
    @media (max-width:620px){.token-row{flex-direction:column;align-items:flex-start}}
    .token-actions{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
    .reveal-box{margin-top:12px;padding:14px;border-radius:12px;background:#f7fbf8;border:1px solid #c6dcd0;display:none}
    .muted{color:var(--muted);font-size:.81rem}
    code{background:#e5f2ea;padding:2px 6px;border-radius:5px;font-size:.84em}
    .row-actions{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
    .row-actions button{margin-top:0}
    .stats-row{display:flex;flex-wrap:wrap;gap:7px;margin:14px 0}
    .stat-pill{padding:4px 10px;border-radius:999px;background:var(--soft);border:1px solid #bfe3cd;font-size:.79rem;color:#0f6c45;font-weight:600}
    .mem-item{padding:12px 14px;border:1px solid #e1efe7;border-radius:11px;margin-top:10px;background:#fbfefd;font-size:.86rem}
    .mem-title{font-weight:600;color:var(--ink);margin-bottom:4px}
    .mem-reason{margin-top:6px;padding:7px 10px;border-radius:8px;background:var(--soft);color:#145334;font-size:.81rem}
    .tag{display:inline-block;padding:2px 8px;margin:5px 4px 0 0;border-radius:999px;background:#e5f2ea;color:#1b4d34;font-size:.75rem}
  </style>
</head>
<body>
  <div class="shell">
    <div class="card">
      <div class="brand">
        <div class="brand-left">
          <div class="logo">J</div>
          <div>
            <h1>JAMES Persistent Memory</h1>
            <div class="muted">Cross-chat MCP portal for Gemini &amp; ChatGPT</div>
          </div>
        </div>
        <div id="userControls" style="display:none;align-items:center;gap:8px">
          <span class="badge" id="userBadge">Signed in</span>
          <button type="button" class="btn-secondary btn-sm" onclick="signOut()">Sign Out</button>
        </div>
      </div>

      <div id="unconfigured" class="warn" style="display:none">
        <b>Authentication is not configured yet.</b><br/>
        The server admin must set <code>SUPABASE_URL</code> and <code>SUPABASE_ANON_KEY</code> and restart <code>james-mcp</code>.
      </div>

      <div id="authGate" style="display:none">
        <p>Invite-only access. Sign in with your approved account to manage MCP endpoints or unlock your memory explorer.</p>
        <div class="tabs">
          <button id="tabPass" type="button" class="tab active" onclick="switchAuthTab('password')">Email &amp; Password</button>
          <button id="tabOtp" type="button" class="tab" onclick="switchAuthTab('otp')">Email Code / Link</button>
        </div>

        <div id="passPanel">
          <div class="grid-2">
            <div>
              <label>Email</label>
              <input id="loginEmail" type="email" placeholder="you@example.com" autocomplete="email" />
            </div>
            <div>
              <label>Password</label>
              <input id="loginPassword" type="password" placeholder="••••••••" autocomplete="current-password" />
            </div>
          </div>
          <button type="button" onclick="signInPassword()">Sign In</button>
        </div>

        <div id="otpPanel" style="display:none">
          <label>Email</label>
          <input id="otpEmail" type="email" placeholder="you@example.com" autocomplete="email" />
          <button type="button" class="btn-secondary" onclick="sendOtp()">Send Sign-In Code / Magic Link</button>
          <div id="otpCodeWrap" style="display:none">
            <label>6-Digit Verification Code</label>
            <input id="otpCode" placeholder="123456" inputmode="numeric" />
            <button type="button" onclick="verifyOtp()">Verify Code &amp; Sign In</button>
          </div>
        </div>

        <div id="authOk" class="ok"></div>
        <div id="authErr" class="err"></div>
      </div>

      <div id="appPanel" style="display:none">
        <div class="tabs">
          <button type="button" class="tab active" data-nav="create" onclick="switchNav('create')">Create Endpoint</button>
          <button type="button" class="tab" data-nav="endpoints" onclick="switchNav('endpoints')">My Endpoints</button>
          <button type="button" class="tab" data-nav="memory" onclick="switchNav('memory')">Memory Explorer</button>
        </div>

        <div id="viewCreate">
          <div class="grid-2">
            <div>
              <label>Assistant / Profile Label</label>
              <input id="label" placeholder="e.g. gemini, chatgpt, shared" value="gemini" />
            </div>
            <div>
              <label>Custom User ID (optional)</label>
              <input id="customUserId" placeholder="e.g. sukanth-gemini (no random suffix)" />
            </div>
          </div>
          <label>Where should your memories be stored?</label>
          <select id="mode" onchange="document.getElementById('dbWrap').style.display=this.value==='postgres'?'block':'none'">
            <option value="local">Private isolated store on JAMES server (Zero setup)</option>
            <option value="postgres">My own PostgreSQL + pgvector (Supabase / Neon)</option>
          </select>
          <div id="dbWrap" style="display:none">
            <label>Your Memory PostgreSQL Connection String (DATABASE_URL)</label>
            <input id="dburl" type="password" placeholder="postgresql://postgres:...@.../postgres?sslmode=require" />
          </div>
          <button type="button" onclick="createTenant()">Generate MCP URL &amp; Token</button>
          <div id="err" class="err"></div>
          <div id="out" class="box"></div>
        </div>

        <div id="viewEndpoints" style="display:none">
          <p class="muted">Need to copy an old MCP URL again? Click <b>Reveal &amp; Copy URL</b> and re-enter your account password to unlock it.</p>
          <div id="revealModal" class="reveal-box">
            <b id="revealTitle">Verify Password to Reveal MCP URL</b>
            <label>Account Password</label>
            <input id="revealPassword" type="password" placeholder="Enter your JAMES login password" />
            <div class="row-actions">
              <button type="button" class="btn-sm" onclick="submitReveal()">Verify &amp; Reveal URL</button>
              <button type="button" class="btn-secondary btn-sm" onclick="closeReveal()">Cancel</button>
            </div>
            <div id="revealErr" class="err"></div>
            <div id="revealOut" class="box"></div>
          </div>
          <div id="revokeModal" class="reveal-box" style="border-color:#fecaca;background:#fffafa">
            <b id="revokeTitle">Revoke MCP Endpoint</b>
            <p class="muted" style="margin:6px 0 8px">Revoking immediately blocks Gemini &amp; ChatGPT from using this endpoint URL. Choose what to do with the stored memory:</p>
            <div class="row-actions">
              <button type="button" class="btn-secondary btn-sm" onclick="confirmRevoke('retain_30d')">Keep Memory for 30 Days</button>
              <button type="button" class="btn-danger" onclick="confirmRevoke('delete_now')">Delete All Memory Immediately</button>
              <button type="button" class="btn-secondary btn-sm" onclick="closeRevoke()">Cancel</button>
            </div>
            <div id="revokeErr" class="err"></div>
          </div>
          <div id="revokeOk" class="ok"></div>
          <div id="tokensList"></div>
        </div>

        <div id="viewMemory" style="display:none">
          <p class="muted">Paste your personal <code>jm_...</code> token, full MCP URL, or a revoked endpoint's <b>Token ID</b> (to view retained 30-day memory read-only).</p>
          <label>MCP Token / URL / Revoked Token ID</label>
          <input id="inspectToken" type="password" placeholder="jm_..., https://.../mcp?token=jm_..., or revoked token ID" autocomplete="off" />
          <div class="row-actions">
            <button type="button" class="btn-sm" onclick="inspectMemory()">Unlock &amp; View Memory</button>
            <button type="button" class="btn-secondary btn-sm" onclick="lockMemory()">Lock</button>
          </div>
          <div id="inspectErr" class="err"></div>
          <div id="memView" style="display:none">
            <div id="memRetentionBanner" class="warn" style="display:none;margin-top:12px"></div>
            <div id="memStats" class="stats-row"></div>
            <div class="tabs" style="flex-wrap:wrap">
              <button type="button" class="tab active" data-memtab="episodes" onclick="switchMemTab('episodes')">Episodes</button>
              <button type="button" class="tab" data-memtab="observations" onclick="switchMemTab('observations')">Observations</button>
              <button type="button" class="tab" data-memtab="logs" onclick="switchMemTab('logs')">Decision Logs</button>
              <button type="button" class="tab" data-memtab="toolcalls" onclick="switchMemTab('toolcalls')">Tool Calls</button>
              <button type="button" class="tab" data-memtab="stable" onclick="switchMemTab('stable')">Stable Memory</button>
              <button type="button" class="tab" data-memtab="candidates" onclick="switchMemTab('candidates')">Candidates</button>
            </div>
            <div id="memList"></div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <script>
    const TOKEN_KEY = 'james_sb_access_token';
    let authToken = sessionStorage.getItem(TOKEN_KEY) || '';
    let revealedTokens = {};
    let pendingRevealId = '';
    let pendingRevokeId = '';
    let unlockedMem = null;
    let activeMemTab = 'episodes';

    function showMsg(id, text) {
      const el = document.getElementById(id);
      if (!el) return;
      el.textContent = text;
      el.style.display = text ? 'block' : 'none';
    }

    function escapeHtml(s) {
      return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }

    async function copyText(text, btn) {
      try {
        await navigator.clipboard.writeText(text);
        if (btn) {
          const orig = btn.textContent;
          btn.textContent = 'Copied!';
          setTimeout(() => { btn.textContent = orig; }, 1400);
        }
      } catch (_) {}
    }

    function switchAuthTab(mode) {
      document.getElementById('passPanel').style.display = mode === 'password' ? 'block' : 'none';
      document.getElementById('otpPanel').style.display = mode === 'otp' ? 'block' : 'none';
      document.getElementById('tabPass').classList.toggle('active', mode === 'password');
      document.getElementById('tabOtp').classList.toggle('active', mode === 'otp');
      showMsg('authErr', '');
      showMsg('authOk', '');
    }

    function switchNav(tab) {
      document.getElementById('viewCreate').style.display = tab === 'create' ? 'block' : 'none';
      document.getElementById('viewEndpoints').style.display = tab === 'endpoints' ? 'block' : 'none';
      document.getElementById('viewMemory').style.display = tab === 'memory' ? 'block' : 'none';
      document.querySelectorAll('[data-nav]').forEach(btn => {
        btn.classList.toggle('active', btn.getAttribute('data-nav') === tab);
      });
      if (tab === 'endpoints') loadTokens();
    }

    async function apiFetch(url, opts = {}) {
      const headers = Object.assign({'Content-Type': 'application/json'}, opts.headers || {});
      if (authToken) headers['Authorization'] = 'Bearer ' + authToken;
      const res = await fetch(url, Object.assign({}, opts, {headers}));
      const data = await res.json().catch(() => ({}));
      return {res, data};
    }

    async function boot() {
      if (window.location.hash && window.location.hash.includes('access_token=')) {
        const params = new URLSearchParams(window.location.hash.slice(1));
        const magicTok = params.get('access_token');
        if (magicTok) {
          authToken = magicTok;
          sessionStorage.setItem(TOKEN_KEY, authToken);
          history.replaceState(null, '', window.location.pathname + window.location.search);
        }
      }

      const {data: cfg} = await apiFetch('/api/auth/config', {method: 'GET'});
      if (!cfg.auth_configured) {
        document.getElementById('unconfigured').style.display = 'block';
        return;
      }

      if (authToken) {
        const {res, data} = await apiFetch('/api/auth/me', {method: 'GET'});
        if (res.ok && data.user) {
          enterApp(data.user);
          return;
        }
        sessionStorage.removeItem(TOKEN_KEY);
        authToken = '';
      }
      document.getElementById('authGate').style.display = 'block';
    }

    function enterApp(user) {
      document.getElementById('authGate').style.display = 'none';
      document.getElementById('appPanel').style.display = 'block';
      document.getElementById('userControls').style.display = 'flex';
      document.getElementById('userBadge').textContent = user.email || user.user_id;
      loadTokens();
    }

    function signOut() {
      sessionStorage.removeItem(TOKEN_KEY);
      authToken = '';
      revealedTokens = {};
      closeReveal();
      closeRevoke();
      lockMemory();
      document.getElementById('appPanel').style.display = 'none';
      document.getElementById('userControls').style.display = 'none';
      document.getElementById('out').style.display = 'none';
      document.getElementById('authGate').style.display = 'block';
      showMsg('authErr', '');
      showMsg('authOk', '');
    }

    async function signInPassword() {
      showMsg('authErr', '');
      showMsg('authOk', '');
      const email = document.getElementById('loginEmail').value;
      const password = document.getElementById('loginPassword').value;
      const {res, data} = await apiFetch('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({email, password}),
      });
      if (!res.ok) {
        showMsg('authErr', data.error || 'Sign-in failed.');
        return;
      }
      authToken = data.token;
      sessionStorage.setItem(TOKEN_KEY, authToken);
      enterApp(data.user);
    }

    async function sendOtp() {
      showMsg('authErr', '');
      showMsg('authOk', '');
      const email = document.getElementById('otpEmail').value;
      const {res, data} = await apiFetch('/api/auth/otp/send', {
        method: 'POST',
        body: JSON.stringify({email, redirect_to: window.location.origin + '/'}),
      });
      if (!res.ok) {
        showMsg('authErr', data.error || 'Could not send verification code.');
        return;
      }
      document.getElementById('otpCodeWrap').style.display = 'block';
      showMsg('authOk', data.message || 'Check your email for the code or link.');
    }

    async function verifyOtp() {
      showMsg('authErr', '');
      showMsg('authOk', '');
      const email = document.getElementById('otpEmail').value;
      const code = document.getElementById('otpCode').value;
      const {res, data} = await apiFetch('/api/auth/otp/verify', {
        method: 'POST',
        body: JSON.stringify({email, code}),
      });
      if (!res.ok) {
        showMsg('authErr', data.error || 'Verification failed.');
        return;
      }
      authToken = data.token;
      sessionStorage.setItem(TOKEN_KEY, authToken);
      enterApp(data.user);
    }

    async function loadTokens() {
      const listEl = document.getElementById('tokensList');
      const {res, data} = await apiFetch('/api/tenants', {method: 'GET'});
      if (res.status === 401) { signOut(); return; }
      const items = data.tenants || [];
      if (!items.length) {
        listEl.innerHTML = '<p class="muted">No MCP endpoints created yet.</p>';
        return;
      }
      const base = window.location.origin;
      listEl.innerHTML = items.map(t => {
        const revTok = revealedTokens[t.token_id];
        const fullUrl = revTok ? `${base}/mcp?token=${revTok}` : '';
        let statusTag = '';
        let actions = '';
        if (t.revoked) {
          if (t.memory_status === 'retained_30d') {
            const d = t.days_remaining != null ? `${t.days_remaining}d left` : '30d retention';
            statusTag = ` &middot; <b>REVOKED</b> &middot; Retained (${escapeHtml(d)})`;
            actions = `
              <button type="button" class="btn-secondary btn-sm" onclick="inspectWithToken('${escapeHtml(t.token_id)}')">View Memory</button>
              <button type="button" class="btn-danger" onclick="openRevoke('${escapeHtml(t.token_id)}', '${escapeHtml(t.user_id)}', true)">Delete Now</button>`;
          } else if (t.memory_status === 'retained_shared') {
            statusTag = ' &middot; <b>REVOKED</b> &middot; Shared Store Kept';
          } else {
            statusTag = ' &middot; <b>REVOKED</b> &middot; Memory Deleted';
          }
        } else {
          actions = (revTok
            ? `<button type="button" class="btn-sm" onclick="copyText('${escapeHtml(fullUrl)}', this)">Copy URL</button>
               <button type="button" class="btn-secondary btn-sm" onclick="inspectWithToken('${escapeHtml(revTok)}')">Inspect</button>`
            : (t.recoverable ? `<button type="button" class="btn-secondary btn-sm" onclick="openReveal('${escapeHtml(t.token_id)}', '${escapeHtml(t.user_id)}')">Reveal &amp; Copy URL</button>` : '<span class="muted">Legacy</span>'))
            + ` <button type="button" class="btn-danger" onclick="openRevoke('${escapeHtml(t.token_id)}', '${escapeHtml(t.user_id)}', false)">Revoke</button>`;
        }
        return `
        <div class="token-row">
          <div>
            <b>${escapeHtml(t.label)}</b> &middot; <code>${escapeHtml(t.user_id)}</code>
            <div class="muted">ID: <code>${escapeHtml(t.token_id)}</code> &middot; ${escapeHtml(t.token_preview)} &middot; ${escapeHtml(t.storage_mode)}${statusTag}</div>
          </div>
          <div class="token-actions">${actions}</div>
        </div>`;
      }).join('');
    }

    function openReveal(tokenId, userId) {
      pendingRevealId = tokenId;
      document.getElementById('revealTitle').textContent = `Enter password to reveal MCP URL for "${userId}"`;
      document.getElementById('revealPassword').value = '';
      document.getElementById('revealOut').style.display = 'none';
      showMsg('revealErr', '');
      document.getElementById('revealModal').style.display = 'block';
    }

    function closeReveal() {
      pendingRevealId = '';
      const rm = document.getElementById('revealModal');
      if (rm) rm.style.display = 'none';
      const rp = document.getElementById('revealPassword');
      if (rp) rp.value = '';
      showMsg('revealErr', '');
    }

    async function submitReveal() {
      showMsg('revealErr', '');
      const password = document.getElementById('revealPassword').value;
      if (!password || !pendingRevealId) {
        showMsg('revealErr', 'Enter your account password.');
        return;
      }
      const {res, data} = await apiFetch('/api/tenants/reveal', {
        method: 'POST',
        body: JSON.stringify({token_id: pendingRevealId, password}),
      });
      if (res.status === 401 && !data.reveal_error) { signOut(); return; }
      if (!res.ok) {
        showMsg('revealErr', data.error || 'Could not verify password.');
        return;
      }
      revealedTokens[data.token_id] = data.token;
      const fullUrl = `${window.location.origin}/mcp?token=${data.token}`;
      const ro = document.getElementById('revealOut');
      ro.innerHTML = `<b>MCP URL for <code>${escapeHtml(data.user_id)}</code>:</b><br/><code>${escapeHtml(fullUrl)}</code>
        <div class="row-actions">
          <button type="button" class="btn-sm" onclick="copyText('${escapeHtml(fullUrl)}', this)">Copy URL</button>
          <button type="button" class="btn-secondary btn-sm" onclick="inspectWithToken('${escapeHtml(data.token)}')">Inspect Memory</button>
        </div>`;
      ro.style.display = 'block';
      document.getElementById('revealPassword').value = '';
      loadTokens();
    }

    function inspectWithToken(tok) {
      switchNav('memory');
      document.getElementById('inspectToken').value = tok;
      inspectMemory();
    }

    function openRevoke(tokenId, userId, alreadyRevoked) {
      pendingRevokeId = tokenId;
      document.getElementById('revokeTitle').textContent = alreadyRevoked
        ? `Permanently delete retained memory for "${userId}"?`
        : `Revoke MCP endpoint for "${userId}"`;
      showMsg('revokeErr', '');
      showMsg('revokeOk', '');
      document.getElementById('revokeModal').style.display = 'block';
    }

    function closeRevoke() {
      pendingRevokeId = '';
      const rm = document.getElementById('revokeModal');
      if (rm) rm.style.display = 'none';
      showMsg('revokeErr', '');
    }

    async function confirmRevoke(deleteMode) {
      if (!pendingRevokeId) return;
      showMsg('revokeErr', '');
      const {res, data} = await apiFetch('/api/tenants/revoke', {
        method: 'POST',
        body: JSON.stringify({token_id: pendingRevokeId, delete_mode: deleteMode}),
      });
      if (res.status === 401) { signOut(); return; }
      if (!res.ok) {
        showMsg('revokeErr', data.error || 'Could not revoke endpoint.');
        return;
      }
      delete revealedTokens[pendingRevokeId];
      closeRevoke();
      showMsg('revokeOk', data.message || 'Endpoint revoked.');
      loadTokens();
    }

    async function createTenant() {
      showMsg('err', '');
      document.getElementById('out').style.display = 'none';
      const body = {
        label: document.getElementById('label').value,
        user_id: document.getElementById('customUserId').value,
        storage_mode: document.getElementById('mode').value,
        database_url: document.getElementById('dburl').value,
      };
      const {res, data} = await apiFetch('/api/tenants/create', {
        method: 'POST',
        body: JSON.stringify(body),
      });
      if (res.status === 401) { signOut(); return; }
      if (!res.ok) {
        showMsg('err', data.error || 'Failed to create endpoint');
        return;
      }
      revealedTokens[data.token_id] = data.token;
      const base = window.location.origin;
      const fullUrl = `${base}/mcp?token=${data.token}`;
      const out = document.getElementById('out');
      out.innerHTML = `<strong>Endpoint Ready!</strong><br/><br/>
        <b>User ID:</b> <code>${escapeHtml(data.user_id)}</code> (${escapeHtml(data.storage_mode)})<br/><br/>
        <b>Full MCP URL:</b><br/><code>${escapeHtml(fullUrl)}</code>
        <div class="row-actions">
          <button type="button" class="btn-sm" onclick="copyText('${escapeHtml(fullUrl)}', this)">Copy Full URL</button>
          <button type="button" class="btn-secondary btn-sm" onclick="copyText('${escapeHtml(data.token)}', this)">Copy Token</button>
          <button type="button" class="btn-secondary btn-sm" onclick="inspectWithToken('${escapeHtml(data.token)}')">Open Memory Explorer</button>
        </div>`;
      out.style.display = 'block';
      document.getElementById('dburl').value = '';
      document.getElementById('inspectToken').value = data.token;
      loadTokens();
    }

    function lockMemory() {
      unlockedMem = null;
      const inp = document.getElementById('inspectToken');
      if (inp) inp.value = '';
      const mv = document.getElementById('memView');
      if (mv) mv.style.display = 'none';
      const mb = document.getElementById('memRetentionBanner');
      if (mb) { mb.style.display = 'none'; mb.textContent = ''; }
      const ml = document.getElementById('memList');
      if (ml) ml.innerHTML = '';
      showMsg('inspectErr', '');
    }

    function switchMemTab(tab) {
      activeMemTab = tab;
      document.querySelectorAll('[data-memtab]').forEach(btn => {
        btn.classList.toggle('active', btn.getAttribute('data-memtab') === tab);
      });
      renderMemTab();
    }

    async function inspectMemory() {
      showMsg('inspectErr', '');
      const tok = (document.getElementById('inspectToken').value || '').trim();
      if (!tok) {
        showMsg('inspectErr', 'Paste your jm_... token, full MCP URL, or revoked token ID first.');
        return;
      }
      const {res, data} = await apiFetch('/api/memory/inspect', {
        method: 'POST',
        body: JSON.stringify({mcp_token: tok}),
      });
      if (res.status === 401 && !data.inspect_error) { signOut(); return; }
      if (!res.ok) {
        showMsg('inspectErr', data.error || 'Could not unlock memory for this key.');
        return;
      }
      unlockedMem = data;
      const mb = document.getElementById('memRetentionBanner');
      if (data.revoked) {
        const retTxt = data.retention_until
          ? `Deletes on ${new Date(data.retention_until).toLocaleDateString()} (${data.days_remaining != null ? data.days_remaining : 0} days left).`
          : 'Memory kept because another active endpoint shares this User ID.';
        mb.textContent = `Read-only view · Revoked endpoint (ID: ${data.token_id || ''}). ${retTxt}`;
        mb.style.display = 'block';
      } else {
        mb.style.display = 'none';
        mb.textContent = '';
      }
      const c = data.counts || {};
      document.getElementById('memStats').innerHTML = `
        <span class="stat-pill">User: ${escapeHtml(data.user_id)} (${escapeHtml(data.storage_mode)})</span>
        <span class="stat-pill">Episodes: ${c.episodes || 0}</span>
        <span class="stat-pill">Observations: ${c.observations || 0}</span>
        <span class="stat-pill">Decision Logs: ${c.decision_logbook || 0}</span>
        <span class="stat-pill">Tool Calls: ${c.tool_call_logs || 0}</span>
        <span class="stat-pill">Stable: ${c.stable_memory || 0}</span>
        <span class="stat-pill">Candidates: ${c.candidates || 0}</span>
      `;
      document.getElementById('memView').style.display = 'block';
      renderMemTab();
    }

    function renderMemTab() {
      const el = document.getElementById('memList');
      if (!unlockedMem) { el.innerHTML = ''; return; }

      if (activeMemTab === 'episodes') {
        const eps = unlockedMem.episodes || [];
        if (!eps.length) { el.innerHTML = '<p class="muted">No episodes stored yet.</p>'; return; }
        el.innerHTML = eps.map(ep => {
          const past = (ep.metadata && ep.metadata.past_participants) || [];
          const summary = (ep.metadata && ep.metadata.summary) || '';
          return `<div class="mem-item">
            <div class="mem-title">${escapeHtml(ep.title || ep.episode_id)} <span class="muted">(${escapeHtml(ep.episode_id)} &middot; ${escapeHtml(ep.status)})</span></div>
            ${summary ? `<div>${escapeHtml(summary)}</div>` : ''}
            <div class="muted" style="margin-top:4px">Active: ${escapeHtml((ep.participants || []).join(', ') || 'none')}${past.length ? ' &middot; Past: ' + escapeHtml(past.join(', ')) : ''} &middot; Obs: ${(ep.related_observations || []).length}</div>
            <div>${(ep.topics || []).map(t => `<span class="tag">${escapeHtml(t)}</span>`).join('')}</div>
          </div>`;
        }).join('');
        return;
      }

      if (activeMemTab === 'observations') {
        const obs = unlockedMem.observations || [];
        if (!obs.length) { el.innerHTML = '<p class="muted">No observations stored yet.</p>'; return; }
        el.innerHTML = obs.map(o => {
          const meta = o.metadata || {};
          const st = meta.status || 'active';
          return `<div class="mem-item">
            <div class="mem-title">${escapeHtml(o.id)} <span class="muted">${escapeHtml(o.intent || '')} &middot; ${escapeHtml(st)} &middot; ${escapeHtml(o.timestamp || '')}</span></div>
            <div>${escapeHtml(o.text)}</div>
            <div class="muted" style="margin-top:4px">Entities: ${escapeHtml((o.entities || []).join(', ') || 'none')}${meta.attribute ? ' &middot; Attr: ' + escapeHtml(meta.attribute) : ''}</div>
            <div>${(o.topics || []).map(t => `<span class="tag">${escapeHtml(t)}</span>`).join('')}</div>
          </div>`;
        }).join('');
        return;
      }

      if (activeMemTab === 'logs') {
        const logs = unlockedMem.decision_logbook || [];
        if (!logs.length) { el.innerHTML = '<p class="muted">No action logs recorded yet.</p>'; return; }
        el.innerHTML = logs.map(l => `
          <div class="mem-item">
            <div class="mem-title">${escapeHtml(l.decision)} <span class="muted">${escapeHtml(l.log_id || '')} &middot; ${escapeHtml(l.timestamp || '')}</span></div>
            <div class="muted">${l.obs_id ? 'Obs: ' + escapeHtml(l.obs_id) + ' ' : ''}${l.target_id ? '&rarr; ' + escapeHtml(l.target_id) + (l.target_title ? ' (' + escapeHtml(l.target_title) + ')' : '') : ''}${l.final_score != null ? ' &middot; Score: ' + Number(l.final_score).toFixed(3) : ''}</div>
            ${l.reason ? `<div class="mem-reason"><b>Why:</b> ${escapeHtml(l.reason)}</div>` : ''}
          </div>
        `).join('');
        return;
      }

      if (activeMemTab === 'toolcalls') {
        const calls = unlockedMem.tool_call_logs || [];
        if (!calls.length) { el.innerHTML = '<p class="muted">No LLM tool calls logged yet.</p>'; return; }
        el.innerHTML = calls.map(tc => `
          <div class="mem-item">
            <div class="mem-title"><code>${escapeHtml(tc.tool_name)}</code> <span class="muted">${escapeHtml(tc.call_id || '')} &middot; ${escapeHtml(tc.timestamp || '')} &middot; ${escapeHtml(tc.status || '')}</span></div>
            <div style="margin-top:4px"><b>Main Idea:</b> ${escapeHtml(tc.main_idea || '')}</div>
            <div class="mem-reason"><b>Purpose:</b> ${escapeHtml(tc.purpose || '')}</div>
          </div>
        `).join('');
        return;
      }

      if (activeMemTab === 'stable') {
        const items = unlockedMem.stable_memory || [];
        if (!items.length) { el.innerHTML = '<p class="muted">No stable memory items stored yet.</p>'; return; }
        el.innerHTML = items.map(s => `
          <div class="mem-item">
            <div class="mem-title">[${escapeHtml(s.category || 'fact')}] ${escapeHtml(s.id)}</div>
            <div>${escapeHtml(s.text)}</div>
            <div class="muted" style="margin-top:4px">Confidence: ${escapeHtml(String(s.confidence ?? ''))} &middot; Source: ${escapeHtml(s.source || '')}</div>
          </div>
        `).join('');
        return;
      }

      const cands = unlockedMem.candidates || [];
      if (!cands.length) { el.innerHTML = '<p class="muted">No pending candidates.</p>'; return; }
      el.innerHTML = cands.map(c => `
        <div class="mem-item">
          <div class="mem-title">${escapeHtml(c.title || c.candidate_id)} <span class="muted">(${escapeHtml(c.candidate_id)} &middot; Obs: ${(c.related_observations || []).length})</span></div>
          <div class="muted">Entities: ${escapeHtml((c.participants || []).join(', ') || 'none')}</div>
          <div>${(c.topics || []).map(t => `<span class="tag">${escapeHtml(t)}</span>`).join('')}</div>
        </div>
      `).join('');
    }

    boot();
  </script>
</body>
</html>"""


class _MultiTenantAuthMiddleware:
    """ASGI middleware that isolates /mcp requests by Bearer token or ?token=... query param."""

    def __init__(self, app):
        self.app = app

    async def _send_json(self, send, status: int, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json")],
        })
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or "/"
        if not path.startswith("/mcp"):
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        auth_val = headers.get(b"authorization", b"").decode("utf-8", errors="ignore")
        token = auth_val[7:].strip() if auth_val.lower().startswith("bearer ") else ""
        if not token:
            qs = parse_qs((scope.get("query_string") or b"").decode("utf-8", errors="ignore"))
            token = (qs.get("token") or [""])[0].strip()

        tenant = resolve_token(token)
        if tenant is None:
            if os.getenv("JAMES_ALLOW_UNAUTHENTICATED_HTTP") == "1":
                tenant = {"user_id": _LOCAL_USER_ID, "storage_mode": "local", "database_url": ""}
            else:
                logging.warning("Rejected unauthenticated /mcp request from %s", (scope.get("client") or ["unknown"])[0])
                await self._send_json(send, 401, {"error": "Unauthorized: invalid or missing token"})
                return

        uid = tenant["user_id"]
        db_url = tenant["database_url"]
        logging.info("MCP %s -> tenant=%s mode=%s", scope.get("method"), uid, tenant.get("storage_mode", "default"))

        t_uid = set_current_user_id(uid)
        t_db = set_current_database_url(db_url)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_current_database_url(t_db)
            reset_current_user_id(t_uid)


def _get_authenticated_user(request):
    from starlette.responses import JSONResponse
    if not is_supabase_auth_enabled():
        return None, JSONResponse(
            {"error": "Supabase Auth is not configured on this server (set SUPABASE_URL and SUPABASE_ANON_KEY)."},
            status_code=503,
        )
    auth_header = (request.headers.get("authorization") or "").strip()
    token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
    user = verify_access_token(token)
    if not user:
        return None, JSONResponse({"error": "Unauthorized: sign in with an approved account first."}, status_code=401)
    return user, None


async def _handle_setup_page(request):
    from starlette.responses import HTMLResponse
    return HTMLResponse(_SETUP_HTML)


async def _handle_health(request):
    from starlette.responses import JSONResponse
    t0 = time.perf_counter()
    mem_dir = os.path.abspath(MEMORY_PATH)
    os.makedirs(mem_dir, exist_ok=True)
    writable = os.access(mem_dir, os.W_OK)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return JSONResponse(
        {
            "status": "ok" if writable else "degraded",
            "service": "JAMES MCP",
            "auth_configured": is_supabase_auth_enabled(),
            "memory_dir_writable": writable,
            "latency_ms": latency_ms,
        },
        status_code=200 if writable else 503,
    )


async def _handle_auth_config(request):
    from starlette.responses import JSONResponse
    return JSONResponse({
        "auth_configured": is_supabase_auth_enabled(),
        "mode": "supabase_invite_only",
    })


_REVEAL_FAILURES: dict[str, list[float]] = {}
_REVEAL_LIMIT_MAX = 5
_REVEAL_LIMIT_WINDOW_S = 300.0


def _check_reveal_rate_limit(key: str) -> bool:
    now = time.monotonic()
    hits = [t for t in _REVEAL_FAILURES.get(key, []) if (now - t) < _REVEAL_LIMIT_WINDOW_S]
    _REVEAL_FAILURES[key] = hits
    return len(hits) < _REVEAL_LIMIT_MAX


def _record_reveal_failure(key: str) -> None:
    now = time.monotonic()
    hits = [t for t in _REVEAL_FAILURES.get(key, []) if (now - t) < _REVEAL_LIMIT_WINDOW_S]
    hits.append(now)
    _REVEAL_FAILURES[key] = hits


async def _handle_auth_login(request):
    import asyncio
    from starlette.responses import JSONResponse
    try:
        data = await request.json()
        res = await asyncio.to_thread(login_user, data.get("email", ""), data.get("password", ""))
        return JSONResponse(res)
    except AuthError as ae:
        return JSONResponse({"error": str(ae)}, status_code=ae.status_code)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


async def _handle_auth_otp_send(request):
    import asyncio
    from starlette.responses import JSONResponse
    try:
        data = await request.json()
        res = await asyncio.to_thread(send_login_otp, data.get("email", ""), redirect_to=data.get("redirect_to"))
        return JSONResponse(res)
    except AuthError as ae:
        return JSONResponse({"error": str(ae)}, status_code=ae.status_code)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


async def _handle_auth_otp_verify(request):
    import asyncio
    from starlette.responses import JSONResponse
    try:
        data = await request.json()
        res = await asyncio.to_thread(verify_login_otp, data.get("email", ""), data.get("code", ""))
        return JSONResponse(res)
    except AuthError as ae:
        return JSONResponse({"error": str(ae)}, status_code=ae.status_code)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


async def _handle_auth_me(request):
    import asyncio
    from starlette.responses import JSONResponse
    user, err = await asyncio.to_thread(_get_authenticated_user, request)
    if err is not None:
        return err
    return JSONResponse({"user": user})


async def _handle_list_tenants(request):
    import asyncio
    from starlette.responses import JSONResponse
    user, err = await asyncio.to_thread(_get_authenticated_user, request)
    if err is not None:
        return err
    tenants = await asyncio.to_thread(list_tenants_for_owner, user["user_id"])
    return JSONResponse({"tenants": tenants})


async def _handle_create_tenant(request):
    import asyncio
    from starlette.responses import JSONResponse
    user, err = await asyncio.to_thread(_get_authenticated_user, request)
    if err is not None:
        return err
    try:
        data = await request.json()
        created = await asyncio.to_thread(
            create_tenant,
            user_label=data.get("label", "user"),
            storage_mode=data.get("storage_mode", "local"),
            database_url=data.get("database_url", ""),
            owner_auth_id=user["user_id"],
            owner_email=user["email"],
            custom_user_id=data.get("user_id", ""),
        )
        logging.info(
            "Created tenant user_id=%s mode=%s owner=%s",
            created["user_id"],
            created["storage_mode"],
            user["user_id"],
        )
        return JSONResponse(created)
    except Exception as e:
        logging.warning("Tenant creation failed: %s", e)
        return JSONResponse({"error": str(e)}, status_code=400)


async def _handle_revoke_tenant(request):
    import asyncio
    from starlette.responses import JSONResponse
    user, err = await asyncio.to_thread(_get_authenticated_user, request)
    if err is not None:
        return err
    try:
        data = await request.json()
        delete_mode = (data.get("delete_mode") or "retain_30d").strip()
        result = await asyncio.to_thread(
            revoke_tenant,
            data.get("token_id", ""),
            owner_auth_id=user["user_id"],
            delete_mode=delete_mode,
        )
        if not result:
            return JSONResponse({"error": "Token not found for your account."}, status_code=404)
        return JSONResponse({"status": "revoked", **result})
    except ValueError as ve:
        return JSONResponse({"error": str(ve)}, status_code=400)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


async def _handle_reveal_tenant(request):
    import asyncio
    from starlette.responses import JSONResponse
    user, err = await asyncio.to_thread(_get_authenticated_user, request)
    if err is not None:
        return err
    try:
        data = await request.json()
        password = (data.get("password") or "")
        token_id = (data.get("token_id") or "").strip()
        if not password or not token_id:
            return JSONResponse({"error": "Password and token_id are required.", "reveal_error": True}, status_code=400)
        rl_key = user["user_id"]
        if not _check_reveal_rate_limit(rl_key):
            return JSONResponse({"error": "Too many failed attempts. Try again in 5 minutes.", "reveal_error": True}, status_code=429)
        try:
            await asyncio.to_thread(login_user, user["email"], password)
        except AuthError:
            _record_reveal_failure(rl_key)
            return JSONResponse({"error": "Incorrect account password.", "reveal_error": True}, status_code=401)
        _REVEAL_FAILURES.pop(rl_key, None)
        revealed = await asyncio.to_thread(reveal_tenant_token, token_id, owner_auth_id=user["user_id"])
        if not revealed:
            return JSONResponse({"error": "Endpoint not found for your account.", "reveal_error": True}, status_code=404)
        return JSONResponse(revealed)
    except ValueError as ve:
        return JSONResponse({"error": str(ve), "reveal_error": True}, status_code=400)
    except Exception as e:
        return JSONResponse({"error": str(e), "reveal_error": True}, status_code=400)


def _extract_raw_mcp_token(raw: str) -> str:
    val = (raw or "").strip()
    if "token=" in val:
        parsed = parse_qs(val.split("?", 1)[-1])
        tok = (parsed.get("token") or [""])[0].strip()
        if tok:
            return tok
    return val


async def _handle_inspect_memory(request):
    import asyncio
    from starlette.responses import JSONResponse
    user, err = await asyncio.to_thread(_get_authenticated_user, request)
    if err is not None:
        return err
    try:
        data = await request.json()
        raw_token = _extract_raw_mcp_token(data.get("mcp_token", ""))
        try:
            tenant = await asyncio.to_thread(
                resolve_token_for_inspect,
                raw_token,
                owner_auth_id=user["user_id"],
            )
        except PermissionError as pe:
            return JSONResponse({"error": str(pe), "inspect_error": True}, status_code=403)
        except ValueError as ve:
            return JSONResponse({"error": str(ve), "inspect_error": True}, status_code=410)
        if not tenant:
            return JSONResponse({"error": "Invalid token, or endpoint memory has been deleted.", "inspect_error": True}, status_code=401)
        owner = tenant.get("owner_auth_id") or ""
        if owner and owner != user["user_id"]:
            return JSONResponse({"error": "This MCP key belongs to a different account.", "inspect_error": True}, status_code=403)

        def _load_snapshot():
            t_uid = set_current_user_id(tenant["user_id"])
            t_db = set_current_database_url(tenant.get("database_url", ""))
            try:
                eps = list(reversed(load_all_episodes()))
                obs = list(reversed(load_all_observations()))
                cands = list(reversed(load_all_candidates()))
                st = list(reversed(list_stable_memory(include_inactive=False)))
                lgs = list(reversed(load_decision_logbook(limit=100)))
                tcs = list(reversed(load_tool_call_logs(limit=150)))
                return eps, obs, cands, st, lgs, tcs
            finally:
                reset_current_database_url(t_db)
                reset_current_user_id(t_uid)

        episodes, observations, candidates, stable, logs, tool_calls = await asyncio.to_thread(_load_snapshot)

        return JSONResponse({
            "token_id": tenant.get("token_id", ""),
            "user_id": tenant["user_id"],
            "storage_mode": tenant.get("storage_mode", "local"),
            "revoked": bool(tenant.get("revoked", False)),
            "memory_status": tenant.get("memory_status", "active"),
            "retention_until": tenant.get("retention_until"),
            "days_remaining": tenant.get("days_remaining"),
            "counts": {
                "episodes": len(episodes),
                "observations": len(observations),
                "candidates": len(candidates),
                "stable_memory": len(stable),
                "decision_logbook": len(logs),
                "tool_call_logs": len(tool_calls),
            },
            "episodes": episodes[:200],
            "observations": observations[:200],
            "candidates": candidates[:200],
            "stable_memory": stable[:200],
            "decision_logbook": logs[:100],
            "tool_call_logs": tool_calls[:150],
        })
    except Exception as e:
        logging.warning("Memory inspect failed: %s", e)
        return JSONResponse({"error": f"Failed to read memory store: {e}", "inspect_error": True}, status_code=400)


def _redact_query_tokens_in_msg(msg: str) -> str:
    return re.sub(r"((?:token|access_token)=)[^\s&\"]+", r"\1[REDACTED]", msg, flags=re.IGNORECASE)


class _RedactQueryTokenFilter(logging.Filter):
    """Ensure ?token= / ?access_token= query params never appear in Uvicorn/HTTP access logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            cleaned = _redact_query_tokens_in_msg(rendered)
            if cleaned != rendered:
                record.msg = cleaned
                record.args = ()
        except Exception:
            pass
        return True


def _install_access_log_redaction() -> None:
    flt = _RedactQueryTokenFilter()
    for name in ("uvicorn.access", "uvicorn", "uvicorn.error", ""):
        lgr = logging.getLogger(name)
        if not any(isinstance(f, _RedactQueryTokenFilter) for f in lgr.filters):
            lgr.addFilter(flt)


def build_http_app():
    global _ACTIVE_TRANSPORT
    _ACTIVE_TRANSPORT = "mcp-http"
    _install_access_log_redaction()
    try:
        purge_expired_retained_tenants()
    except Exception as exc:
        logging.warning("Startup retention purge failed: %s", exc)
    starlette_app = mcp.streamable_http_app()
    starlette_app.add_route("/", _handle_setup_page, methods=["GET"])
    starlette_app.add_route("/health", _handle_health, methods=["GET"])
    starlette_app.add_route("/api/auth/config", _handle_auth_config, methods=["GET"])
    starlette_app.add_route("/api/auth/login", _handle_auth_login, methods=["POST"])
    starlette_app.add_route("/api/auth/otp/send", _handle_auth_otp_send, methods=["POST"])
    starlette_app.add_route("/api/auth/otp/verify", _handle_auth_otp_verify, methods=["POST"])
    starlette_app.add_route("/api/auth/me", _handle_auth_me, methods=["GET"])
    starlette_app.add_route("/api/tenants", _handle_list_tenants, methods=["GET"])
    starlette_app.add_route("/api/tenants/create", _handle_create_tenant, methods=["POST"])
    starlette_app.add_route("/api/tenants/reveal", _handle_reveal_tenant, methods=["POST"])
    starlette_app.add_route("/api/tenants/revoke", _handle_revoke_tenant, methods=["POST"])
    starlette_app.add_route("/api/memory/inspect", _handle_inspect_memory, methods=["POST"])
    starlette_app.add_middleware(_MultiTenantAuthMiddleware)
    return starlette_app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JAMES MCP server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http", "streamable-http"],
        default=os.getenv("JAMES_MCP_TRANSPORT", "stdio"),
        help="stdio for Claude Desktop/Code, http for Oracle / Gemini / ChatGPT",
    )
    parser.add_argument("--host", default=os.getenv("JAMES_MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("JAMES_MCP_PORT", "8001")))
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        import uvicorn

        logging.info("Serving JAMES Multi-Tenant HTTP MCP at http://%s:%d/mcp", args.host, args.port)
        uvicorn.run(build_http_app(), host=args.host, port=args.port)
