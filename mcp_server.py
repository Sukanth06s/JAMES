"""
mcp_server.py
-------------
100% local MCP server for JAMES Persistent Memory (Claude Desktop, Claude Code, Gemini CLI, OpenAI).

- Runs entirely on the local machine using ./memory/ (or ~/.james/memory/ when installed via .mcpb).
- Does NOT require GROQ_API_KEY, Supabase, or remote auth: the host LLM acts as the brain and passes
  extracted signals directly into JAMES.
- All internal logs go to stderr so stdout remains clean for MCP JSON-RPC.
"""

import argparse
import contextlib
import logging
import os
import re
import sys
import time

# Ensure relative paths resolve inside the JAMES bundle/project directory
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(_PROJECT_ROOT)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# When installed as an unpacked .mcpb Desktop Extension (no .git or ./memory next to script),
# persist memory in ~/.james/memory so extension updates never erase user data.
if not os.getenv("JAMES_MEMORY_PATH"):
    if not (
        os.path.isdir(os.path.join(_PROJECT_ROOT, ".git"))
        or os.path.isdir(os.path.join(_PROJECT_ROOT, "memory"))
    ):
        os.environ["JAMES_MEMORY_PATH"] = os.path.join(os.path.expanduser("~"), ".james", "memory")

# Force 100% local storage unless explicitly overridden with JAMES_USE_CLOUD_DB=1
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
    from storage.db import (
        clear_all_memory,
        delete_observation,
        get_current_user_id,
        is_postgres_enabled,
        load_all_candidates,
        load_all_episodes,
        load_all_observations,
        set_current_user_id,
        tenant_lock,
        update_observation,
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
    "- Use james_forget or james_edit to delete or correct mistakes, and james_reset_memory only with explicit user confirmation.\n"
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


@mcp.tool()
def james_recall(
    query: str,
    top_k_episodes: int = 3,
    top_k_observations: int = 4,
    include_history: bool = False,
) -> dict:
    """Recall persistent memory about user projects, teammates, deadlines, decisions, and preferences.

    When to call: Call at the START of every conversation and BEFORE answering any question
    about past projects, people, plans, preferences, or ongoing work — without waiting to be asked.

    Args:
        query: The user's question, project name, teammate, or topic to search.
        top_k_episodes: Maximum number of matching episodes to return.
        top_k_observations: Maximum number of matching observations to return.
        include_history: Set True to also include superseded/outdated observations in context.
    """
    with contextlib.redirect_stdout(sys.stderr):
        pq = prepare_query(query)
        retrieved = retrieve_context(
            query_or_message=query,
            top_k_episodes=top_k_episodes,
            top_k_observations=top_k_observations,
        )
        stable_matches = retrieve_stable_memory(
            query_tokens=pq.get("tokens", set()),
            query_vec=pq.get("vector"),
            top_k=4,
        )
        formatted = format_retrieved_context_for_prompt(
            retrieved,
            include_history=include_history,
            stable_items=stable_matches,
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
) -> dict:
    """Save durable user memory (projects, teammates, decisions, deadlines, preferences, team changes).

    When to call: Call IMMEDIATELY and WITHOUT being asked whenever the user shares a project,
    teammate/person, deadline/date, decision, plan, goal, preference, or progress update.
    For any team departure, replacement, or project switch, you MUST set remove_entities for who left.
    A swap across two projects requires two calls (one per project).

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
        "warnings": warnings,
        "next_step": next_step,
    }


@mcp.tool()
def james_forget(obs_id: str) -> dict:
    """Delete an observation from JAMES memory and remove its vector, episode/candidate links, and derived stable memory.

    When to call: Call when the user asks to delete a memory, or to clean up an incorrect entry.
    """
    with contextlib.redirect_stdout(sys.stderr):
        deleted = delete_observation(obs_id)
        stable_removed = remove_stable_memory_for_obs(obs_id)
        if deleted:
            remove_observation_vector(obs_id)

    return {
        "status": "deleted" if deleted else "not_found",
        "obs_id": obs_id,
        "stable_memory_updated": stable_removed,
    }


@mcp.tool()
def james_edit(
    obs_id: str,
    text: str | None = None,
    topics: list[str] | None = None,
    entities: list[str] | None = None,
    attribute: str | None = None,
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

            if text is not None:
                obs["text"] = text.strip()
            if topics is not None:
                obs["topics"] = [str(t).strip() for t in topics if str(t).strip()]
            if entities is not None:
                obs["entities"] = [str(e).strip() for e in entities if str(e).strip()]
            if attribute is not None:
                obs.setdefault("metadata", {})["attribute"] = attribute.strip().lower()

            update_observation(obs)
            store_observation_vector(
                obs_id=obs["id"],
                text=obs.get("text", ""),
                topics=obs.get("topics", []),
                entities=obs.get("entities", []),
            )
            derive_stable_memory_from_observation(obs, routing_status="matched")

    return {"status": "updated", "observation": obs}


@mcp.tool()
def james_confirm_episode(
    obs_id: str,
    episode_id: str | None = None,
    candidate_id: str | None = None,
) -> dict:
    """Confirm or split an ambiguous episode match returned by james_remember.

    When to call: Call when james_remember returns status='ambiguous' (or a wrong match).
    - Pass episode_id='ep_...' to link to that episode.
    - Pass candidate_id='cand_...' to link to that candidate.
    - Omit both episode_id and candidate_id to reject the match and start a separate candidate.
    """
    with contextlib.redirect_stdout(sys.stderr):
        return confirm_ambiguous_match(
            obs_id=obs_id,
            target_episode_id=episode_id,
            target_candidate_id=candidate_id,
        )


@mcp.tool()
def james_list_episodes() -> list[dict]:
    """List all permanent memory episodes with titles, topics, active_participants, and past_participants.

    When to call: Call when you need to inspect existing episodes or check active vs past members.
    """
    with contextlib.redirect_stdout(sys.stderr):
        episodes = load_all_episodes()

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
def james_merge_episodes(target_episode_id: str, source_episode_id: str) -> dict:
    """Merge two duplicate or closely related episodes into target_episode_id and remove source_episode_id.

    When to call: Call when two episodes represent the same project/context and should be combined.
    """
    with contextlib.redirect_stdout(sys.stderr):
        merged = merge_episodes(target_episode_id=target_episode_id, source_episode_id=source_episode_id)
    if merged is None:
        return {"status": "error", "error": "Could not merge episodes (check IDs are distinct and exist)."}
    return {"status": "merged", "episode": merged}


@mcp.tool()
def james_split_episode(episode_id: str, obs_ids: list[str], new_title: str = "") -> dict:
    """Split selected observation IDs out of an over-merged episode into a separate new episode.

    When to call: Call when unrelated observations were merged into one episode and should be separated.
    """
    with contextlib.redirect_stdout(sys.stderr):
        res = split_episode(episode_id=episode_id, obs_ids=obs_ids, new_title=new_title)
    return {"status": "split", **res}


@mcp.tool()
def james_move_observation(obs_id: str, target_episode_id: str) -> dict:
    """Move an existing observation from its current episode or candidate into target_episode_id.

    When to call: Call to reassign a misplaced observation to the right episode.
    """
    with contextlib.redirect_stdout(sys.stderr):
        res = move_observation_to_episode(obs_id=obs_id, target_episode_id=target_episode_id)
    return {"status": "moved", **res}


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
    """
    act = (action or "list").strip().lower()
    with contextlib.redirect_stdout(sys.stderr):
        if act == "list":
            items = list_stable_memory(include_inactive=False)
            return {"status": "ok", "count": len(items), "items": items}
        if act == "pin":
            item = pin_stable_memory(text=text, category=category, entities=entities, attribute=attribute)
            return {"status": "pinned", "item": item}
        if act == "forget":
            ok = forget_stable_memory(item_id=item_id)
            return {"status": "deleted" if ok else "not_found", "item_id": item_id}
        if act == "alias":
            aliases = register_alias(alias=alias_from, canonical=alias_to)
            return {"status": "alias_saved", "aliases": aliases}
    return {"status": "error", "error": f"Unknown action '{action}'. Use list, pin, forget, or alias."}


@mcp.tool()
def james_reset_memory(confirm: str = "") -> dict:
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

    return {
        "status": "reset",
        "user_id": get_current_user_id(),
        "counts": {
            "episodes": len(eps),
            "candidates": len(cands),
            "observations": len(obs),
        },
        "message": "All local memory has been cleared.",
    }


@mcp.tool()
def james_health() -> dict:
    """Check JAMES memory server health, active storage mode, latency, and stored counts.

    When to call: Call to verify JAMES is alive or troubleshoot missing memories.
    """
    t0 = time.perf_counter()
    with contextlib.redirect_stdout(sys.stderr):
        eps = load_all_episodes()
        cands = load_all_candidates()
        obs = load_all_observations()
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JAMES Local MCP server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http", "streamable-http"],
        default=os.getenv("JAMES_MCP_TRANSPORT", "stdio"),
        help="stdio for Claude Desktop/Code, http for local Streamable HTTP MCP",
    )
    parser.add_argument("--host", default=os.getenv("JAMES_MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("JAMES_MCP_PORT", "8001")))
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        import uvicorn

        _ACTIVE_TRANSPORT = "mcp-http"
        logging.info("Serving local JAMES MCP at http://%s:%d/mcp", args.host, args.port)
        uvicorn.run(mcp.streamable_http_app(), host=args.host, port=args.port)
