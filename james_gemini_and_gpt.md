# JAMES Gemini & ChatGPT — Remote Multi-Tenant HTTP MCP (`gemini-and-gpt` branch)

> **Branch Role:** `gemini-and-gpt` is the hosted, multi-tenant **Streamable HTTP MCP** server built for **Gemini** and **ChatGPT** web/desktop apps. Unlike `main` (local REST + voice) and `claude` (local `.mcpb` stdio), this branch runs as a public HTTPS service behind Caddy with invite-only Supabase Auth and per-tenant storage isolation.

---

## 1. Why This Implementation Exists

- **Cloud AI App Compatibility:** Gemini and ChatGPT custom connectors require a remote HTTPS MCP endpoint rather than a local `stdio` process.
- **Zero Server-Side LLM Cost:** Gemini or ChatGPT acts as the reasoning/extraction LLM and passes structured signals (`topics`, `entities`, `intent`, `attribute`, `remove_entities`) directly to JAMES MCP tools—no `GROQ_API_KEY` is needed on the server.
- **Multi-User Privacy & BYO Database:** Supports both isolated per-user folders on the GCE VM and Bring-Your-Own PostgreSQL + `pgvector` (Supabase / Neon) with zero tenant data written to the VM disk.

---

## 2. Branch-Specific Components

### 2.1 Stateless HTTP MCP Server ([mcp_server.py](mcp_server.py))
Exposes **12 MCP tools** and **1 MCP prompt** over Streamable HTTP (`/mcp`), authenticating every request via `Authorization: Bearer jm_...` or `?token=jm_...`.

#### Exact Tool Signatures & Descriptions Exposed to GPT / Gemini
FastMCP generates each tool's JSON schema directly from its Python signature and docstring below—this is the exact contract and guidance GPT / Gemini see before calling a tool:

##### 1. `james_recall(query: str, top_k_episodes: int = 3, top_k_observations: int = 4, include_history: bool = False) -> dict`
> Recall persistent memory about user projects, teammates, deadlines, decisions, and preferences.  
> **When to call:** Call at the START of every conversation and BEFORE answering any question about past projects, people, plans, preferences, or ongoing work — without waiting to be asked.
- `query`: The user's question, project name, teammate, or topic to search.
- `top_k_episodes` (`3`): Maximum number of matching episodes to return.
- `top_k_observations` (`4`): Maximum number of matching observations to return.
- `include_history` (`False`): Set `True` to also include superseded/outdated observations in context.

##### 2. `james_remember(text: str, topics: list[str], entities: list[str] | None = None, intent: str = 'statement', remove_entities: list[str] | None = None, summary: str = '', takeaway: str = '', attribute: str = '', source: str = 'user_stated', added_entities: list[str] | None = None, removed_entities: list[str] | None = None, entity_types: dict[str, str] | None = None, valid_until: str | None = None, eligible: bool | None = None, idempotency_key: str = '', confidence: float = 1.0, reason: str = '') -> dict`
> Save durable user memory (projects, teammates, decisions, deadlines, preferences, team changes).  
> **When to call:** Call IMMEDIATELY and WITHOUT being asked whenever the user shares a project, teammate/person, deadline/date, decision, plan, goal, preference, or progress update. For any team departure, replacement, or project switch, you MUST set `remove_entities` for who left. A swap across two projects requires two calls (one per project).
- **Examples shown to LLM:**
  - *"Suraj is removed and Vijay is added to IndiGo"*: `topics=["indigo", "stock-tracking"], entities=["Pawan", "Vijay"], remove_entities=["Suraj"], intent="update"`
  - *"Deadline moved from Jan 15 to Feb 1"*: `topics=["indigo", "deadline"], entities=["IndiGo"], attribute="deadline", intent="update"`
  - *"Alice and Bob switched between Alpha and Beta projects"* (2 calls): Call 1 (Alpha) `entities=["Alice"], remove_entities=["Bob"], topics=["alpha"], intent="update"`; Call 2 (Beta) `entities=["Bob"], remove_entities=["Alice"], topics=["beta"], intent="update"`
- **Args:** `text`, `topics` (1–5 lowercase tags), `entities`, `intent` (`"statement" | "preference" | "decision" | "goal" | "update" | "fact"`), `remove_entities`, `summary`, `takeaway`, `attribute`, `source` (`"user_stated" | "model_inferred"`), `added_entities`, `removed_entities`, `entity_types`, `valid_until` (`"YYYY-MM-DD"`), `eligible`, `idempotency_key`, `confidence`, `reason`.
- **Returns:** `status`, `obs_id`, `episode_id`, `episode_title`, `active_participants`, `past_participants`, `candidate_id`, `pending_episode_id`, `match_score`, `match_reasons`, `supersedes`, `retrieved_context`, `retrieved_matches`, `log_id`, `reasoning`, `warnings`, `next_step`.

##### 3. `james_forget(obs_id: str, reason: str = '') -> dict`
> Delete an observation from JAMES memory and remove its vector, episode/candidate links, and derived stable memory.  
> **When to call:** Call when the user asks to delete a memory, or to clean up an incorrect entry.

##### 4. `james_edit(obs_id: str, text: str | None = None, topics: list[str] | None = None, entities: list[str] | None = None, attribute: str | None = None, reason: str = '') -> dict`
> Edit an existing observation's text, topics, entities, or attribute key and re-embed its vector.  
> **When to call:** Call to fix a typo, re-tag topics/entities, or correct an existing observation in place.

##### 5. `james_confirm_episode(obs_id: str, episode_id: str | None = None, candidate_id: str | None = None, reason: str = '') -> dict`
> Confirm or split an ambiguous episode match returned by `james_remember`.  
> **When to call:** Call when `james_remember` returns `status='ambiguous'` (or a wrong match). Pass `episode_id='ep_...'` to link to that episode, `candidate_id='cand_...'` to link to that candidate, or omit both to reject the match and start a separate candidate.

##### 6. `james_list_episodes() -> list[dict]`
> List all permanent memory episodes with titles, topics, `active_participants`, and `past_participants`.  
> **When to call:** Call when you need to inspect existing episodes or check active vs past members.

##### 7. `james_merge_episodes(target_episode_id: str, source_episode_id: str, reason: str = '') -> dict`
> Merge two duplicate or closely related episodes into `target_episode_id` and remove `source_episode_id`.  
> **When to call:** Call when two episodes represent the same project/context and should be combined.

##### 8. `james_split_episode(episode_id: str, obs_ids: list[str], new_title: str = '', reason: str = '') -> dict`
> Split selected observation IDs out of an over-merged episode into a separate new episode.  
> **When to call:** Call when unrelated observations were merged into one episode and should be separated.

##### 9. `james_move_observation(obs_id: str, target_episode_id: str, reason: str = '') -> dict`
> Move an existing observation from its current episode or candidate into `target_episode_id`.  
> **When to call:** Call to reassign a misplaced observation to the right episode.

##### 10. `james_stable_memory(action: str = 'list', item_id: str = '', text: str = '', category: str = 'fact', entities: list[str] | None = None, attribute: str = '', alias_from: str = '', alias_to: str = '', reason: str = '') -> dict`
> Inspect or curate derived Stable User Memory (durable facts, preferences, goals) and canonical aliases.
- `action`: `"list" | "pin" | "forget" | "alias"`
- `item_id`: Required when `action="forget"` (`sm_...` ID from list).
- `text`: Required when `action="pin"`.
- `category`: `"fact" | "preference" | "goal" | "person" | "interest"` (for `pin`).
- `entities`, `attribute`: Optional metadata for `action="pin"`.
- `alias_from`, `alias_to`: Shorthand → canonical mapping for `action="alias"` (e.g., `"k8s"` → `"kubernetes"`).
- `reason`: Optional explanation for why this stable memory action is being performed.

##### 11. `james_reset_memory(confirm: str = '', reason: str = '') -> dict`
> Erase ALL stored memories (episodes, candidates, observations, vectors, and stable memory) for the active user only.  
> **WARNING:** Destructive! Call ONLY when the user explicitly asks to wipe/reset all JAMES memory. Never call without user intent. Requires exact confirmation string `confirm='RESET ALL MEMORY'`.

##### 12. `james_health() -> dict`
> Check JAMES memory server health, active storage mode, latency, and stored counts.  
> **When to call:** Call to verify JAMES is alive or troubleshoot missing memories.

##### MCP Prompt: `james_memory_protocol() -> str`
> Activate JAMES's proactive recall-and-remember workflow for this chat.

### 2.2 Invite-Only Auth, Multi-Tenant Isolation & Memory Explorer (`storage/`, `mcp_server.py`)
- **[storage/auth.py](storage/auth.py):** Invite-only Supabase Auth integration (email/password + 6-digit OTP/magic link), admin invite CLI, and session verification for the web portal (`GET /`).
- **[storage/tenants.py](storage/tenants.py):** Generates `jm_...` tokens, stores only `SHA-256` token hashes in `_tenants.json`, encrypts external `DATABASE_URL` strings (`database_url_enc`), and binds `_CURRENT_USER_ID` / `_CURRENT_DATABASE_URL` per request via Python `ContextVar`s.
- **Secure-Key Memory Explorer (`POST /api/memory/inspect`):** Authenticated users can paste their `jm_...` token (or full MCP URL) in the setup portal to verify ownership, decrypt their storage connection, and inspect **Episodes**, **Observations**, **Decision Logs**, **Stable Memory**, and **Candidates**.
- **[storage/db.py](storage/db.py) & [supabase_schema.sql](supabase_schema.sql):** Dual-backend persistence supporting both local per-tenant JSON/NPZ directories and Supabase `pgvector` (7 tables, Transaction Pooler `:6543` compatible).

### 2.3 Deployment ([deploy/](deploy/))
- GCE systemd unit (`deploy/james-mcp.service`) running as non-root `james:james` on `127.0.0.1:8001` behind **Caddy** TLS (`https://34.58.153.90.sslip.io`).

---

## 3. Recent Branch Changes (`gemini-and-gpt`)

1. **Invite-Only Supabase Auth (`a0b0cfb`):** Locked down the setup portal so only invited/approved accounts can mint or revoke `jm_...` MCP URLs.
2. **Wave 1–3 Engine + Stable Memory (`fa52c8a`, `83df3f1`):** Added `james_stable_memory`, `james_split_episode`, `james_move_observation`, `core/attributes.py`, `core/registry.py`, `core/security.py`, and tenant-isolated vector caches.
3. **Tenant-Isolated Reset (`e99cbf4`):** Added `james_reset_memory` with an explicit confirmation string guard (`RESET MY MEMORY`) that wipes only the active user's memory.
4. **Offline-First Embedding Cache (synced from `main`):** Updated `core/embeddings.py` to cache `BAAI/bge-small-en-v1.5` in `.cache/fastembed` (or `FASTEMBED_CACHE_PATH`) with `local_files_only=True` first and `_EMBED_INIT_FAILED` guard so server restarts never re-download or loop on Hub checks.
5. **Action Reasoning, Decision Logging & Web Memory Explorer (`7fdc4a2`, `4ffd003`):** Every mutating MCP tool (`james_remember`, `james_edit`, `james_forget`, `james_confirm_episode`, `james_merge_episodes`, `james_split_episode`, `james_move_observation`, `james_stable_memory`, `james_reset_memory`) now accepts an optional `reason` parameter, records engine + caller reasoning in `decision_logbook`, and returns `reasoning` + `log_id`. `james_remember` also returns `retrieved_context` and `retrieved_matches`. Added `POST /api/memory/inspect` and the **Memory Explorer** UI to the login portal.
6. **Custom User IDs, Password-Verified URL Recovery & 3-Tab Portal UI (`a79f95f`):** Added `custom_user_id` support in `create_tenant()` with ownership collision checks, encrypted `token_enc` + `POST /api/tenants/reveal` (re-verifies Supabase password before revealing old `jm_...` URLs), and redesigned the portal into 3 tabs (**Create Endpoint**, **My Endpoints**, **Memory Explorer**).
7. **LLM Tool Call Log (`tool_call_logs`):** Added persistent `tool_call_logs` (`tool_call_logs.json` + Postgres `tool_call_logs` table) recording `timestamp`, `tool_name`, `main_idea` (query/action summary), `purpose` (LLM's stated reason), and `status` for every MCP tool call, viewable in the **Tool Calls** tab of Memory Explorer.
