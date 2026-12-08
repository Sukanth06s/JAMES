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
    from core.embeddings import remove_observation_vector, store_observation_vector
    from core.processor import confirm_ambiguous_match, ingest_observation
    from core.retrieval import format_retrieved_context_for_prompt, retrieve_context
    from storage.db import (
        delete_observation,
        get_current_user_id,
        is_postgres_enabled,
        load_all_candidates,
        load_all_episodes,
        load_all_observations,
        reset_current_database_url,
        reset_current_user_id,
        set_current_database_url,
        set_current_user_id,
        update_observation,
    )
    from storage.tenants import create_tenant, has_any_tenants, resolve_token

_LOCAL_USER_ID = (os.getenv("JAMES_USER_ID") or "default").strip() or "default"
set_current_user_id(_LOCAL_USER_ID)

_REMOVAL_CUE_RE = re.compile(
    r"\b(remov(e|ed|ing)|left|no longer (on|in|with|part of)|replac(e|ed|ing)|switch(ed|ing)? out|dropped|quit|resign(ed)?)\b",
    re.IGNORECASE,
)

# Server-side exclusion guard for secrets, API keys, and sensitive IDs
_SENSITIVE_RE = re.compile(
    r"(\bsk-[a-zA-Z0-9_-]{20,}\b|\bghp_[a-zA-Z0-9_]{20,}\b|\bAIza[0-9A-Za-z\-_]{20,}\b|\b\d{3}-\d{2}-\d{4}\b|\b(?:\d[ -]*?){13,16}\b)"
)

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
        retrieved = retrieve_context(
            query_or_message=query,
            top_k_episodes=top_k_episodes,
            top_k_observations=top_k_observations,
        )
        formatted = format_retrieved_context_for_prompt(retrieved, include_history=include_history)

    return {
        "context": formatted,
        "matches": retrieved,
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
    """
    if _SENSITIVE_RE.search(text or ""):
        return {
            "status": "rejected",
            "obs_id": None,
            "warnings": ["Rejected: input appears to contain sensitive credentials, API keys, or ID/card numbers."],
            "next_step": "Do not store secrets or ID numbers in JAMES.",
        }

    merged_entities = _merge_unique(entities, added_entities)
    merged_removals = _merge_unique(remove_entities, removed_entities)

    warnings: list[str] = []
    if _REMOVAL_CUE_RE.search(text or "") and not merged_removals:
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
    """Delete an observation from JAMES memory and remove its vector and episode/candidate links.

    When to call: Call when the user asks to delete a memory, or to clean up an incorrect entry.
    """
    with contextlib.redirect_stdout(sys.stderr):
        deleted = delete_observation(obs_id)
        if deleted:
            remove_observation_vector(obs_id)

    return {
        "status": "deleted" if deleted else "not_found",
        "obs_id": obs_id,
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
    if text and _SENSITIVE_RE.search(text):
        return {"status": "rejected", "obs_id": obs_id, "error": "Sensitive content is not allowed."}

    with contextlib.redirect_stdout(sys.stderr):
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


_SETUP_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>JAMES MCP Setup</title>
  <style>
    body{font-family:system-ui,-apple-system,sans-serif;background:#f4faf6;color:#122b1e;margin:0;padding:32px 16px}
    .card{max-width:540px;margin:0 auto;background:#fff;border:1px solid #d4e8dc;border-radius:16px;padding:28px;box-shadow:0 10px 28px rgba(15,80,45,.06)}
    h1{margin:0 0 6px;font-size:1.35rem} p{margin:0 0 18px;color:#4a6658;font-size:.92rem}
    label{display:block;font-weight:600;font-size:.86rem;margin:14px 0 6px}
    input,select{width:100%;box-sizing:border-box;padding:10px 12px;border:1px solid #c4ddd0;border-radius:10px;font-size:.94rem}
    button{margin-top:18px;width:100%;padding:11px;border:0;border-radius:10px;background:#0f8a58;color:#fff;font-weight:600;font-size:.96rem;cursor:pointer}
    button:hover{background:#0b7349}
    .box{margin-top:18px;padding:14px;border-radius:10px;background:#eef8f2;border:1px solid #bfe3cd;font-size:.86rem;word-break:break-all;display:none}
    .err{margin-top:12px;padding:10px;border-radius:8px;background:#fef2f2;border:1px solid #fecaca;color:#b91c1c;font-size:.86rem;display:none}
    code{background:#e5f2ea;padding:2px 6px;border-radius:5px}
  </style>
</head>
<body>
  <div class="card">
    <h1>JAMES Persistent Memory — Setup</h1>
    <p>Create an isolated MCP endpoint for Gemini, ChatGPT, or shared cross-model memory.</p>
    <label>Profile / Assistant Label</label>
    <input id="label" placeholder="e.g. gemini, chatgpt, or my-shared-brain" value="gemini" />
    <label>Where should your memories be stored?</label>
    <select id="mode" onchange="document.getElementById('dbWrap').style.display=this.value==='postgres'?'block':'none'">
      <option value="local">Private isolated store on JAMES server (Zero setup)</option>
      <option value="postgres">My own PostgreSQL + pgvector (Supabase / Neon)</option>
    </select>
    <div id="dbWrap" style="display:none">
      <label>Your PostgreSQL Connection String (DATABASE_URL)</label>
      <input id="dburl" type="password" placeholder="postgresql://postgres:...@.../postgres?sslmode=require" />
    </div>
    <button onclick="createTenant()">Generate My MCP URL &amp; Token</button>
    <div id="err" class="err"></div>
    <div id="out" class="box"></div>
  </div>
  <script>
    async function createTenant(){
      const err=document.getElementById('err'), out=document.getElementById('out');
      err.style.display='none'; out.style.display='none';
      const body={
        label:document.getElementById('label').value,
        storage_mode:document.getElementById('mode').value,
        database_url:document.getElementById('dburl').value
      };
      const res=await fetch('/api/tenants/create',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      const data=await res.json().catch(()=>({}));
      if(!res.ok){err.textContent=data.error||'Failed to create profile';err.style.display='block';return;}
      const base=window.location.origin;
      out.innerHTML=`<strong>Ready!</strong><br/><br/>
        <b>MCP URL (with token):</b><br/><code>${base}/mcp?token=${data.token}</code><br/><br/>
        <b>Or Base URL + Bearer Token:</b><br/>URL: <code>${base}/mcp</code><br/>Token: <code>${data.token}</code><br/><br/>
        <b>User ID:</b> <code>${data.user_id}</code> (${data.storage_mode})`;
      out.style.display='block';
    }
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
        if has_any_tenants() and tenant is None:
            logging.warning("Rejected unauthenticated /mcp request from %s", (scope.get("client") or ["unknown"])[0])
            await self._send_json(send, 401, {"error": "Unauthorized: invalid or missing token"})
            return

        uid = tenant["user_id"] if tenant else _LOCAL_USER_ID
        db_url = tenant["database_url"] if tenant else ""
        logging.info("MCP %s -> tenant=%s mode=%s", scope.get("method"), uid, tenant["storage_mode"] if tenant else "default")

        t_uid = set_current_user_id(uid)
        t_db = set_current_database_url(db_url)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_current_database_url(t_db)
            reset_current_user_id(t_uid)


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
            "memory_dir_writable": writable,
            "latency_ms": latency_ms,
        },
        status_code=200 if writable else 503,
    )


async def _handle_create_tenant(request):
    from starlette.responses import JSONResponse
    try:
        data = await request.json()
        created = create_tenant(
            user_label=data.get("label", "user"),
            storage_mode=data.get("storage_mode", "local"),
            database_url=data.get("database_url", ""),
        )
        logging.info("Created tenant user_id=%s mode=%s", created["user_id"], created["storage_mode"])
        return JSONResponse(created)
    except Exception as e:
        logging.warning("Tenant creation failed: %s", e)
        return JSONResponse({"error": str(e)}, status_code=400)


def build_http_app():
    starlette_app = mcp.streamable_http_app()
    starlette_app.add_route("/", _handle_setup_page, methods=["GET"])
    starlette_app.add_route("/health", _handle_health, methods=["GET"])
    starlette_app.add_route("/api/tenants/create", _handle_create_tenant, methods=["POST"])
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
