# JAMES — Unified Setup & Connector Guide

Welcome! **JAMES** can be run locally as a full-stack web + voice assistant or connected to **Gemini**, **ChatGPT**, and **Claude** as persistent cross-chat memory via MCP.

---

## 1. Choose Your Connector / Mode

| Mode | Branch | Best For | Where Memory Lives |
| :--- | :--- | :--- | :--- |
| **Local JAMES + Voice** | `main` | Local web UI, REST API, and real-time voice chat (`/ws/voice`) | `./memory/` on your machine |
| **Gemini (Web / Desktop)** | `gemini-and-gpt` | Hosted HTTP MCP connector (`https://34.58.153.90.sslip.io`) | JAMES Server (zero setup) **or** your own Supabase DB |
| **ChatGPT (Web / Desktop)** | `gemini-and-gpt` | Hosted HTTP MCP connector + Custom Instructions | JAMES Server (zero setup) **or** your own Supabase DB |
| **Claude Desktop / Code** | `claude` | 100% private local `.mcpb` extension (`stdio` MCP) | `~/.james/memory/` on your computer |

> **Shared vs. Isolated Memory (Gemini & ChatGPT):** Generate **two separate tokens** (`gemini`, `chatgpt`) to keep each assistant isolated, or generate **one shared token** and paste the same URL into both apps for cross-app shared memory.

---

## 2. Local JAMES + Voice (`main` branch)

### Prerequisites
- Python 3.10+, Node.js 18+
- API keys in `.env` at the repo root:
  - `GROQ_API_KEY` (Groq Fast / Qwen / Deep inference)
  - `GEMINI_API_KEY` (optional, for Gemini Flash provider)
  - `DEEPGRAM_API_KEY` (required only for real-time `/ws/voice` STT & TTS)

### Run Locally
```bash
# 1. Install Python dependencies (from repo root)
pip install -r requirements.txt
# If using voice (/ws/voice), ensure websockets, httpx, numpy, python-dotenv are installed

# 2. Install frontend dependencies
cd frontend && npm install && cd ..

# 3. Start backend (FastAPI on :8000) and frontend (Vite)
uvicorn api:app --reload --port 8000
# In a second terminal (or via root npm start):
cd frontend && npm run dev
```

*(The `BAAI/bge-small-en-v1.5` embedding model is cached locally in `.cache/fastembed` on first load so subsequent restarts load offline.)*

---

## 3. Gemini & ChatGPT Setup (`gemini-and-gpt` branch)

### Part A (Optional): Set Up Your Own Free Supabase Database
*Skip to Part B if you want **Zero Setup** (stored privately in an isolated folder on the JAMES server).*

1. Create a free project at **[https://supabase.com](https://supabase.com)** with an alphanumeric **Database Password** (avoid `@`, `#`, `:`, `/`, `%`, `?`).
2. Open **SQL Editor → `+ New query`**, paste and run the **entire 7-table schema** (`supabase_schema.sql` / block below), choosing **Run without RLS** if prompted:

```sql
create extension if not exists vector;

create table if not exists observations (
    user_id text not null default 'default',
    id text not null,
    text text not null default '',
    timestamp text not null default '',
    topics jsonb not null default '[]'::jsonb,
    entities jsonb not null default '[]'::jsonb,
    intent text not null default '',
    metadata jsonb not null default '{}'::jsonb,
    embedding vector(384),
    primary key (user_id, id)
);
create index if not exists idx_observations_user_ts on observations (user_id, timestamp);

create table if not exists episodes (
    user_id text not null default 'default',
    episode_id text not null,
    title text not null default '',
    status text not null default 'active',
    topics jsonb not null default '[]'::jsonb,
    participants jsonb not null default '[]'::jsonb,
    related_observations jsonb not null default '[]'::jsonb,
    created_at text not null default '',
    last_updated text not null default '',
    metadata jsonb not null default '{}'::jsonb,
    primary key (user_id, episode_id)
);
create index if not exists idx_episodes_user_updated on episodes (user_id, last_updated);

create table if not exists candidates (
    user_id text not null default 'default',
    candidate_id text not null,
    title text not null default '',
    status text not null default 'candidate',
    topics jsonb not null default '[]'::jsonb,
    participants jsonb not null default '[]'::jsonb,
    summary text not null default '',
    related_observations jsonb not null default '[]'::jsonb,
    created_at text not null default '',
    last_updated text not null default '',
    primary key (user_id, candidate_id)
);

create table if not exists decision_logbook (
    user_id text not null default 'default',
    log_id text not null,
    timestamp text not null default '',
    obs_id text,
    obs_text text not null default '',
    obs_topics jsonb not null default '[]'::jsonb,
    obs_entities jsonb not null default '[]'::jsonb,
    obs_intent text not null default '',
    decision text not null default '',
    target_id text,
    target_title text,
    final_score double precision,
    thresholds jsonb not null default '{}'::jsonb,
    reason text not null default '',
    episodes_evaluated jsonb not null default '[]'::jsonb,
    primary key (user_id, log_id)
);

create table if not exists query_timings (
    user_id text not null default 'default',
    timing_id text not null,
    timestamp text not null default '',
    query text not null default '',
    obs_id text,
    status text not null default '',
    model_tier text not null default 'balanced',
    model_id text not null default '',
    model_info jsonb not null default '{}'::jsonb,
    total_ms double precision not null default 0,
    breakdown jsonb not null default '{}'::jsonb,
    primary key (user_id, timing_id)
);

create table if not exists id_counters (
    user_id text not null default 'default',
    prefix text not null,
    count integer not null default 0,
    primary key (user_id, prefix)
);

create table if not exists user_profiles (
    user_id text primary key,
    name text not null default '',
    interests jsonb not null default '[]'::jsonb,
    goals jsonb not null default '[]'::jsonb,
    preferences jsonb not null default '[]'::jsonb,
    important_people jsonb not null default '[]'::jsonb,
    facts jsonb not null default '[]'::jsonb,
    aliases jsonb not null default '{}'::jsonb,
    user_model jsonb not null default '{}'::jsonb
);
alter table user_profiles add column if not exists facts jsonb not null default '[]'::jsonb;
alter table user_profiles add column if not exists aliases jsonb not null default '{}'::jsonb;
alter table user_profiles add column if not exists user_model jsonb not null default '{}'::jsonb;
```

3. Click **Connect → Connection String → URI**, switch **Method** from `Direct connection` to **`Transaction pooler` (port `6543`)**, replace `[YOUR-PASSWORD]` (removing brackets), and append `?sslmode=require`.

### Part B: Generate Your Personal MCP URL
> **Invite-Only Access:** Sign in with an approved/invited email account.

1. Open **`https://34.58.153.90.sslip.io/`** and sign in (**Email & Password** or **Email Code / Magic Link**).
2. Enter a **Profile / Assistant Label** (e.g., `gemini`, `chatgpt`, or `shared`), choose **Zero Setup** or paste your **Supabase URI**, and click **Generate My MCP URL & Token**.
3. Copy the full URL immediately (`https://34.58.153.90.sslip.io/mcp?token=jm_...` — the raw token is shown once).

### Part C: Connect Gemini or ChatGPT
- **Gemini (Web / Desktop):** **Settings (gear) → Connectors → `+ Custom`** → paste `https://34.58.153.90.sslip.io/mcp?token=jm_...` → **Next**. Optionally add `skills/james-memory/SKILL.md` under **Settings → Skills**.
- **ChatGPT (Web / Desktop):** **Settings → Connectors** (or **Developer Mode → Add custom MCP server**) → Name: `JAMES`, Server URL: `https://34.58.153.90.sslip.io/mcp?token=jm_...`, Authentication: **No Authentication** → Save and toggle **ON** in chat (`+` menu).
- **Recommended Custom Instructions** (1,351 chars — fits ChatGPT's 1,500-char limit):

```text
Use JAMES (`james_*` tools) as my persistent cross-chat memory automatically without waiting to be asked:

1. RECALL FIRST:
- Before answering anything about my projects, people, plans, deadlines, tools, or preferences, call `james_recall`.
- Set `include_history=True` if I ask about past changes.
- Never guess facts if recall returns empty; if JAMES fails or is disconnected, tell me plainly.

2. REMEMBER WHEN IMPORTANT:
- Call `james_remember` right away when I share a project, goal, preference, decision, stack, deadline, budget, team change, or progress update.
- Pass `topics` (1-5 lowercase tags), active `entities`, `intent` ("goal"|"preference"|"decision"|"fact"|"update"|"statement"), and `attribute` (e.g. "deadline", "budget", "stack", "status") on updates.
- When someone leaves, is removed, or switches projects, set `remove_entities` (two-project swaps need one call per project).
- Use `valid_until` (YYYY-MM-DD) for expiring facts.
- Never store small talk, greetings, or secrets (keys, tokens, passwords, card/SSN numbers).

3. RESOLVE & CURATE:
- On `status="ambiguous"`, ask briefly and confirm with `james_confirm_episode`.
- Use `james_edit`/`james_forget` to fix/delete entries, `james_stable_memory` to list/pin durable facts, and `james_merge_episodes`/`james_split_episode`/`james_move_observation` to reorganize episodes.
```

---

## 4. Claude Desktop / Claude Code Setup (`claude` branch)

1. Install **`uv`** once:
   - **Windows:** `winget install astral-sh.uv`
   - **macOS:** `brew install uv`
2. Grab **`james-memory.mcpb`** (`v1.0.8`) from the **`claude`** branch.
3. Open **Claude Desktop → Settings → Extensions → Advanced Settings → Install Extension...** (or drag and drop `james-memory.mcpb`) and toggle **JAMES Persistent Memory** **ON**.
4. *(Alternative for Claude Code / manual stdio)*: Checkout `claude` and point `.mcp.json` at `python mcp_server.py`.
   - All memories stay 100% local in `~/.james/memory/` (no cloud server, Supabase, or `GROQ_API_KEY` required).

---

## 5. Quick 2-Chat Verification Test

1. In Chat 1: *"I'm starting a test project called SkyBridge with Rahul and Maya, deadline May 10."* → Assistant calls `james_remember` and confirms.
2. In a brand-new Chat 2: *"Who is on my SkyBridge project and when is the deadline?"* → Assistant calls `james_recall` and answers **Rahul, Maya, May 10**.
3. Useful commands anytime: *"Remember I prefer TypeScript..."* (`james_stable_memory`), *"Edit the SkyBridge deadline to May 20"* (`james_edit`), *"Forget that last note"* (`james_forget`), or *"Reset all my JAMES memory"* (`james_reset_memory` with confirmation).
