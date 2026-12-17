# JAMES — Persistent Adaptive Memory System

**JAMES** is a persistent, multi-layer memory engine that gives AI assistants long-term contextual continuity across conversations, projects, and sessions.

## Core Features

- **3-Tier Hierarchical Memory:** Organizes raw inputs into **Observations** (atomic signals), **Episodes** (coherent ongoing situations), and **Stable User Memory** (long-term preferences, goals, facts, and people).
- **Hybrid Semantic + Lexical Retrieval:** Combines `fastembed` (`BAAI/bge-small-en-v1.5`) 384-D dense vector similarity with token Jaccard, entity, topic, and recency scoring—cached locally on disk for fast offline startup.
- **Temporal & Attribute Supersession:** Automatically detects and supersedes outdated facts (e.g., changing a project deadline, stack, or team member) while preserving historical audit trails when needed.
- **Candidate Coherence & Ambiguity Guard:** Holds uncertain observations in a candidate buffer until recurring evidence justifies promoting an episode, and surfaces ambiguous matches for explicit confirmation.
- **Curated Memory Controls:** Supports episode merging, splitting, observation moving, entity/alias resolution, sensitive-data filtering (`sk-`, `ghp_`, `AIza`, SSNs, card numbers), decision logbooks, and per-stage latency timings.
- **Multiple Deployment Modes:**
  - **Local JAMES + Real-Time Voice (`main`):** FastAPI REST server, React UI, and full-duplex Deepgram/Groq `/ws/voice` streaming pipeline.
  - **Gemini & ChatGPT Remote MCP (`ORINIGINAL-actual-gemini`):** Multi-tenant Streamable HTTP MCP server with invite-only Supabase Auth and optional BYO Supabase `pgvector` storage.
  - **Claude Desktop / Claude Code (`gemini-and-claude`):** Zero-server local `.mcpb` extension (`stdio` MCP) storing everything privately on your own machine.

## Documentation Map

| File | Purpose |
| :--- | :--- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Master architecture, memory rules, and design tradeoffs shared across all branches |
| [JAMES_SETUP_GUIDE.md](JAMES_SETUP_GUIDE.md) | Unified setup guide for Local JAMES, Gemini, ChatGPT, and Claude |
| Branch doc (`james_original.md` / `james_gemini_and_gpt.md` / `james_claude.md`) | Connector-specific implementation details and change log for the active branch |
