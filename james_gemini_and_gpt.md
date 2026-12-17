# JAMES Gemini & ChatGPT — Remote Multi-Tenant HTTP MCP (`ORINIGINAL-actual-gemini` branch)

> **Branch Role:** `ORINIGINAL-actual-gemini` is the hosted, multi-tenant **Streamable HTTP MCP** server built for **Gemini** and **ChatGPT** web/desktop apps. Unlike `main` (local REST + voice) and `gemini-and-claude` (local `.mcpb` stdio), this branch runs as a public HTTPS service behind Caddy with invite-only Supabase Auth and per-tenant storage isolation.

---

## 1. Why This Implementation Exists

- **Cloud AI App Compatibility:** Gemini and ChatGPT custom connectors require a remote HTTPS MCP endpoint rather than a local `stdio` process.
- **Zero Server-Side LLM Cost:** Gemini or ChatGPT acts as the reasoning/extraction LLM and passes structured signals (`topics`, `entities`, `intent`, `attribute`, `remove_entities`) directly to JAMES MCP tools—no `GROQ_API_KEY` is needed on the server.
- **Multi-User Privacy & BYO Database:** Supports both isolated per-user folders on the GCE VM and Bring-Your-Own PostgreSQL + `pgvector` (Supabase / Neon) with zero tenant data written to the VM disk.

---

## 2. Branch-Specific Components

### 2.1 Stateless HTTP MCP Server ([mcp_server.py](mcp_server.py))
Exposes **13 MCP tools/resources** over Streamable HTTP (`/mcp`), authenticating every request via `Authorization: Bearer jm_...` or `?token=jm_...`:
- **Core Memory:** `james_recall`, `james_remember`, `james_edit`, `james_forget`, `james_confirm_episode`, `james_stable_memory`, `james_reset_memory` (requires `confirm="RESET MY MEMORY"`).
- **Episode Curation:** `james_list_episodes`, `james_merge_episodes`, `james_split_episode`, `james_move_observation`.
- **Diagnostics & Protocol:** `james_health`, `james_memory_protocol`.

### 2.2 Invite-Only Auth, Multi-Tenant Isolation & Memory Explorer (`storage/`, `mcp_server.py`)
- **[storage/auth.py](storage/auth.py):** Invite-only Supabase Auth integration (email/password + 6-digit OTP/magic link), admin invite CLI, and session verification for the web portal (`GET /`).
- **[storage/tenants.py](storage/tenants.py):** Generates `jm_...` tokens, stores only `SHA-256` token hashes in `_tenants.json`, encrypts external `DATABASE_URL` strings (`database_url_enc`), and binds `_CURRENT_USER_ID` / `_CURRENT_DATABASE_URL` per request via Python `ContextVar`s.
- **Secure-Key Memory Explorer (`POST /api/memory/inspect`):** Authenticated users can paste their `jm_...` token (or full MCP URL) in the setup portal to verify ownership, decrypt their storage connection, and inspect **Episodes**, **Observations**, **Decision Logs**, **Stable Memory**, and **Candidates**.
- **[storage/db.py](storage/db.py) & [supabase_schema.sql](supabase_schema.sql):** Dual-backend persistence supporting both local per-tenant JSON/NPZ directories and Supabase `pgvector` (7 tables, Transaction Pooler `:6543` compatible).

### 2.3 Deployment ([deploy/](deploy/))
- GCE systemd unit (`deploy/james-mcp.service`) running as non-root `james:james` on `127.0.0.1:8001` behind **Caddy** TLS (`https://34.58.153.90.sslip.io`).

---

## 3. Recent Branch Changes (`ORINIGINAL-actual-gemini`)

1. **Invite-Only Supabase Auth (`a0b0cfb`):** Locked down the setup portal so only invited/approved accounts can mint or revoke `jm_...` MCP URLs.
2. **Wave 1–3 Engine + Stable Memory (`fa52c8a`, `83df3f1`):** Added `james_stable_memory`, `james_split_episode`, `james_move_observation`, `core/attributes.py`, `core/registry.py`, `core/security.py`, and tenant-isolated vector caches.
3. **Tenant-Isolated Reset (`e99cbf4`):** Added `james_reset_memory` with an explicit confirmation string guard (`RESET MY MEMORY`) that wipes only the active user's memory.
4. **Offline-First Embedding Cache (synced from `main`):** Updated `core/embeddings.py` to cache `BAAI/bge-small-en-v1.5` in `.cache/fastembed` (or `FASTEMBED_CACHE_PATH`) with `local_files_only=True` first and `_EMBED_INIT_FAILED` guard so server restarts never re-download or loop on Hub checks.
5. **Action Reasoning, Decision Logging & Web Memory Explorer:** Every mutating MCP tool (`james_remember`, `james_edit`, `james_forget`, `james_confirm_episode`, `james_merge_episodes`, `james_split_episode`, `james_move_observation`, `james_stable_memory`, `james_reset_memory`) now accepts an optional `reason` parameter, records engine + caller reasoning in `decision_logbook`, and returns `reasoning` + `log_id`. Added `POST /api/memory/inspect` and the **Memory Explorer** UI to the login portal.
