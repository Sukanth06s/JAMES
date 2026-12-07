"""
mcp_server.py
-------------
100% local stdio MCP server for JAMES (Claude Desktop, Claude Code, Gemini CLI).

- Runs entirely on the local machine using ./memory/ JSON + vectors.npz + FastEmbed.
- Does NOT require GROQ_API_KEY or Supabase: the host LLM (Claude / Gemini) acts as
  the conversational brain and passes extracted signals directly into JAMES.
- All internal logs are redirected to stderr so stdout remains clean for JSON-RPC.
"""

import argparse
import contextlib
import hmac
import logging
import os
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
    from core.processor import confirm_ambiguous_match, ingest_observation
    from core.retrieval import format_retrieved_context_for_prompt, retrieve_context
    from storage.db import load_all_episodes, set_current_user_id

# Optional per-client local store namespace via JAMES_USER_ID (defaults to "default")
_LOCAL_USER_ID = (os.getenv("JAMES_USER_ID") or "default").strip() or "default"
set_current_user_id(_LOCAL_USER_ID)

_SERVER_INSTRUCTIONS = (
    "JAMES is the user's persistent long-term memory system. Follow this protocol automatically in every chat:\n"
    "1. RECALL AT START: Call james_recall at the start of conversations and before answering questions "
    "about ongoing projects, teammates, deadlines, preferences, or past decisions.\n"
    "2. REMEMBER PROACTIVELY: Call james_remember IMMEDIATELY and WITHOUT being asked whenever the user "
    "shares durable or useful context — a project, teammate/person name, deadline/date, goal, plan, "
    "decision, task split, preference, or progress update. Do NOT wait for the user to say 'remember'. "
    "Briefly confirm what was saved.\n"
    "3. DO NOT MICRO-MANAGE STORAGE: Never manually edit files or invent episode/candidate IDs; always let "
    "james_remember and james_recall handle vectorization, clustering, and retrieval."
)

mcp = FastMCP(
    "JAMES",
    instructions=_SERVER_INSTRUCTIONS,
    stateless_http=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


@mcp.tool()
def james_recall(
    query: str,
    top_k_episodes: int = 3,
    top_k_observations: int = 4,
) -> dict:
    """
    PROACTIVE REQUIREMENT: Call this at the START of every conversation and BEFORE answering
    any question that could involve the user's projects, teammates, deadlines, preferences,
    goals, or past decisions — without waiting to be asked.

    Searches JAMES local persistent memory (FastEmbed 384-D dense vectors + lexical + episodes)
    and returns relevant context for answering the user.

    Args:
        query: The user's question, project name, topic, or search query.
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
    }


@mcp.tool()
def james_remember(
    text: str,
    topics: list[str],
    entities: list[str],
    intent: str = "statement",
    remove_entities: list[str] | None = None,
    summary: str = "",
    takeaway: str = "",
) -> dict:
    """
    PROACTIVE REQUIREMENT: Call this IMMEDIATELY and WITHOUT being asked whenever the user
    shares ANY durable or valuable information: a new project, teammate/person name, deadline
    or date range, decision, plan, goal, task split, workflow preference, or progress update.
    Do NOT wait for the user to ask you to save it. Briefly tell the user what was saved.
    Skip only pure greetings, simple standalone questions, or throwaway requests.

    Runs the full JAMES pipeline locally: creates an observation, computes FastEmbed 384-D
    vector, matches/promotes episodes and candidates, handles superseded facts, and logs
    the decision.

    Args:
        text: The user's message or distilled factual statement to store.
        topics: 1-5 concise lowercase topic keywords (e.g. ["college-project", "indigo", "stock-tracking"]).
        entities: Key named entities, tools, projects, dates, or people (e.g. ["IndiGo", "Pawan", "Suraj"]).
        intent: One of "statement", "preference", "decision", "goal", "update", "fact".
        remove_entities: Entities explicitly replaced/removed by this update, if any.
        summary: One-sentence summary of the memory.
        takeaway: Concise actionable takeaway, if any.
    """
    with contextlib.redirect_stdout(sys.stderr):
        set_current_user_id(_LOCAL_USER_ID)
        result = ingest_observation(
            text=text,
            topics=topics,
            entities=entities,
            intent=intent,
            remove_entities=remove_entities,
            summary=summary,
            takeaway=takeaway,
            source_model="mcp-host-llm",
        )

    obs = result.get("observation") or {}
    ep = result.get("episode") or {}
    cand = result.get("candidate") or {}
    pending = result.get("pending_episode") or {}

    return {
        "status": result.get("status"),
        "obs_id": obs.get("id"),
        "episode_id": ep.get("episode_id"),
        "episode_title": ep.get("title"),
        "candidate_id": cand.get("candidate_id"),
        "candidate_title": cand.get("title"),
        "pending_episode_id": pending.get("episode_id"),
        "pending_episode_title": pending.get("title"),
        "match_score": result.get("match_score", 0.0),
    }


@mcp.tool()
def james_confirm_episode(
    obs_id: str,
    episode_id: str | None = None,
    candidate_id: str | None = None,
) -> dict:
    """
    Resolve an ambiguous match returned by james_remember by linking the observation
    to a specific episode/candidate (or omit both IDs to start a new candidate).
    """
    with contextlib.redirect_stdout(sys.stderr):
        set_current_user_id(_LOCAL_USER_ID)
        return confirm_ambiguous_match(
            obs_id=obs_id,
            target_episode_id=episode_id,
            target_candidate_id=candidate_id,
        )


@mcp.tool()
def james_list_episodes() -> list[dict]:
    """
    List all permanent episodes currently stored in JAMES local memory.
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
            "observation_count": len(ep.get("related_observations", [])),
            "last_updated": ep.get("last_updated"),
        }
        for ep in episodes
    ]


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
