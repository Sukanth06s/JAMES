"""
mcp_server.py
-------------
100% local MCP server for JAMES Persistent Memory (Claude Desktop, Claude Code, Gemini, OpenAI).

- Runs entirely on the local machine using ./memory/ (or ~/.james/memory/ when installed via .mcpb).
- Does NOT require GROQ_API_KEY or Supabase: the host LLM acts as the brain and passes
  extracted signals directly into JAMES.
- All internal logs go to stderr so stdout remains clean for MCP JSON-RPC.
"""

import argparse
import contextlib
import hmac
import logging
import os
import re
import sys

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
    from core.processor import confirm_ambiguous_match, ingest_observation
    from core.retrieval import format_retrieved_context_for_prompt, retrieve_context
    from storage.db import (
        load_all_candidates,
        load_all_episodes,
        load_all_observations,
        set_current_user_id,
    )

# Optional per-client local store namespace via JAMES_USER_ID (defaults to "default")
_LOCAL_USER_ID = (os.getenv("JAMES_USER_ID") or "default").strip() or "default"
set_current_user_id(_LOCAL_USER_ID)

_REMOVAL_CUE_RE = re.compile(
    r"\b(remov(e|ed|ing)|left|no longer (on|in|with|part of)|replac(e|ed|ing)|switch(ed|ing)? out|dropped|quit|resign(ed)?)\b",
    re.IGNORECASE,
)

_SERVER_INSTRUCTIONS = (
    "JAMES is the user's persistent long-term memory across conversations.\n"
    "- At the start of every conversation, and before answering anything about the user's projects, "
    "people/teammates, plans, deadlines, or preferences, call james_recall.\n"
    "- Whenever the user shares durable info (projects, teammates, deadlines, decisions, plans, "
    "preferences, progress updates), call james_remember immediately without waiting to be asked.\n"
    "- Whenever someone leaves, is replaced, or switches projects, set remove_entities to who left. "
    "A swap between two projects requires one james_remember call per project.\n"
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
) -> dict:
    """Recall persistent memory about user projects, teammates, deadlines, decisions, and preferences.

    When to call: Call at the START of every conversation and BEFORE answering any question
    about past projects, people, plans, preferences, or ongoing work — without waiting to be asked.

    Args:
        query: The user's question, project name, teammate, or topic to search.
        top_k_episodes: Maximum number of matching episodes to return.
        top_k_observations: Maximum number of matching observations to return.
    """
    with contextlib.redirect_stdout(sys.stderr):
        set_current_user_id(_LOCAL_USER_ID)
        retrieved = retrieve_context(
            query_or_message=query,
            top_k_episodes=top_k_episodes,
            top_k_observations=top_k_observations,
        )
        formatted = format_retrieved_context_for_prompt(retrieved)

    return {
        "context": formatted,
        "matches": retrieved,
        "reminder": "Set remove_entities on james_remember whenever someone leaves, is replaced, or switches projects.",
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
    added_entities: list[str] | None = None,
    removed_entities: list[str] | None = None,
    entity_types: dict[str, str] | None = None,
) -> dict:
    """Save durable user memory (projects, teammates, decisions, deadlines, preferences, team changes).

    When to call: Call IMMEDIATELY and WITHOUT being asked whenever the user shares a project,
    teammate/person, deadline/date, decision, plan, goal, preference, or progress update.
    For any team departure, replacement, or project switch, you MUST set remove_entities for who left.
    A swap across two projects requires two calls (one per project).

    Examples:
    - "Suraj is removed and Vijay is added to IndiGo":
      topics=["indigo", "stock-tracking"], entities=["Pawan", "Vijay"], remove_entities=["Suraj"], intent="update"
    - "Alice and Bob switched between Alpha and Beta projects" (2 calls):
      Call 1 (Alpha): entities=["Alice"], remove_entities=["Bob"], topics=["alpha"]
      Call 2 (Beta):  entities=["Bob"], remove_entities=["Alice"], topics=["beta"]

    Args:
        text: The factual statement, decision, or update to remember.
        topics: 1-5 concise lowercase topic/project keywords (e.g. ["indigo", "college-project"]).
        entities: Active people, projects, or tools in this update (e.g. ["Pawan", "Vijay"]).
        intent: One of "statement", "preference", "decision", "goal", "update", "fact".
        remove_entities: REQUIRED whenever someone leaves, is removed, replaced, or switches out.
            Moves them from active_participants to past_participants of the episode.
        summary: One-sentence summary of the memory.
        takeaway: Concise actionable takeaway, if any.
        added_entities: Optional structured list of newly added entities (merged with entities).
        removed_entities: Optional structured alias for remove_entities (merged with remove_entities).
        entity_types: Optional map of entity name -> type ("person" | "project" | "topic").
    """
    merged_entities = _merge_unique(entities, added_entities)
    merged_removals = _merge_unique(remove_entities, removed_entities)

    warnings: list[str] = []
    if _REMOVAL_CUE_RE.search(text or "") and not merged_removals:
        warnings.append(
            "The text mentions a removal/replacement/departure, but remove_entities is empty. "
            "Re-call james_remember with remove_entities=[...] so past_participants updates properly."
        )

    with contextlib.redirect_stdout(sys.stderr):
        set_current_user_id(_LOCAL_USER_ID)
        result = ingest_observation(
            text=text,
            topics=topics,
            entities=merged_entities,
            intent=intent,
            remove_entities=merged_removals,
            summary=summary,
            takeaway=takeaway,
            source_model="mcp-host-llm",
        )

    obs = result.get("observation") or {}
    if entity_types and obs:
        obs.setdefault("metadata", {})["entity_types"] = entity_types

    ep = result.get("episode") or {}
    cand = result.get("candidate") or {}
    pending = result.get("pending_episode") or {}
    status = result.get("status")

    if merged_removals and status not in ("matched", "promoted"):
        warnings.append(
            f"remove_entities={merged_removals} was provided, but status is '{status}' (not linked to an existing episode). "
            "Confirm the target episode with james_confirm_episode if this update belongs to an existing project."
        )

    if status in ("matched", "promoted"):
        next_step = (
            f"Saved to episode '{ep.get('title')}' ({ep.get('episode_id')}). "
            "Briefly confirm to the user what was saved."
        )
    elif status == "ambiguous":
        next_step = (
            f"Ambiguous match to '{pending.get('title')}' ({pending.get('episode_id')}). "
            f"Call james_confirm_episode(obs_id='{obs.get('id')}', episode_id='{pending.get('episode_id')}') to link it, "
            f"or call james_confirm_episode(obs_id='{obs.get('id')}') with NO episode_id/candidate_id to separate it into a new candidate."
        )
    elif status == "candidate":
        next_step = (
            f"Stored in candidate '{cand.get('title')}' ({cand.get('candidate_id')}). "
            "It will promote to a permanent episode as more related updates arrive."
        )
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
        "match_score": result.get("match_score", 0.0),
        "warnings": warnings,
        "next_step": next_step,
        "reminder": "Set remove_entities whenever someone leaves, is replaced, or switches projects.",
    }


@mcp.tool()
def james_confirm_episode(
    obs_id: str,
    episode_id: str | None = None,
    candidate_id: str | None = None,
) -> dict:
    """Confirm or split an ambiguous episode match returned by james_remember.

    When to call: Call ONLY when james_remember returns status='ambiguous' (or a wrong auto-match).
    - To LINK obs_id to an existing episode: pass episode_id='ep_...'.
    - To LINK obs_id to a candidate: pass candidate_id='cand_...'.
    - To REJECT the match and start a SEPARATE new candidate: omit both episode_id and candidate_id.
    """
    with contextlib.redirect_stdout(sys.stderr):
        set_current_user_id(_LOCAL_USER_ID)
        res = confirm_ambiguous_match(
            obs_id=obs_id,
            target_episode_id=episode_id,
            target_candidate_id=candidate_id,
        )
    res["reminder"] = "Set remove_entities whenever someone leaves, is replaced, or switches projects."
    return res


@mcp.tool()
def james_list_episodes() -> list[dict]:
    """List all permanent memory episodes with titles, topics, active_participants, and past_participants.

    When to call: Call when you need to inspect existing project episodes, check who is currently
    active vs replaced on a team, or verify where an observation landed.
    """
    with contextlib.redirect_stdout(sys.stderr):
        set_current_user_id(_LOCAL_USER_ID)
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
def james_health() -> dict:
    """Check JAMES memory server health, local storage path, and stored item counts.

    When to call: Call to verify JAMES is running or troubleshoot missing memories.
    """
    with contextlib.redirect_stdout(sys.stderr):
        set_current_user_id(_LOCAL_USER_ID)
        eps = load_all_episodes()
        cands = load_all_candidates()
        obs = load_all_observations()

    return {
        "status": "ok",
        "user_id": _LOCAL_USER_ID,
        "memory_path": os.path.abspath(MEMORY_PATH),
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


class _BearerAuthASGI:
    """Optional Bearer-token guard for Streamable HTTP mode when JAMES_MCP_TOKEN is set."""

    def __init__(self, app, token: str):
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self.token:
            headers = dict(scope.get("headers") or [])
            auth_val = headers.get(b"authorization", b"").decode("utf-8", errors="ignore")
            provided = auth_val[7:].strip() if auth_val.lower().startswith("bearer ") else ""
            if not provided or not hmac.compare_digest(provided, self.token):
                await send({
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [(b"content-type", b"application/json")],
                })
                await send({
                    "type": "http.response.body",
                    "body": b'{"error":"Unauthorized: invalid or missing Bearer token"}',
                })
                return
        await self.app(scope, receive, send)


def build_http_app():
    app = mcp.streamable_http_app()
    token = (os.getenv("JAMES_MCP_TOKEN") or "").strip()
    return _BearerAuthASGI(app, token) if token else app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JAMES local MCP server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http", "streamable-http"],
        default=os.getenv("JAMES_MCP_TRANSPORT", "stdio"),
        help="stdio for Claude Desktop/Code, http for Gemini Connectors / ChatGPT",
    )
    parser.add_argument("--host", default=os.getenv("JAMES_MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("JAMES_MCP_PORT", "8001")))
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        import uvicorn

        logging.info("Serving JAMES Streamable HTTP MCP at http://%s:%d/mcp", args.host, args.port)
        uvicorn.run(build_http_app(), host=args.host, port=args.port)
