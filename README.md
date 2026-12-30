# JAMES — Persistent Adaptive Memory System

**JAMES** is a persistent, multi-layer memory engine that gives AI assistants long-term contextual continuity across conversations, projects, and sessions.

## Core Features

- **3-Tier Hierarchical Memory + Dual-Horizon User Model:** Organizes raw inputs into **Observations** (atomic project/session signals), **Episodes** (coherent ongoing situations & project specs), and a structured **User Model** (`identity`, `long_term_goals`, weighted `interests`, typed `relationships`, `global_rules`, and a corroborated `implicit_hypotheses` buffer kept strictly isolated from project chatter).
- **Async Sleep-Time Consolidation & Two-Tier Retrieval:** Compiles a compact always-on **Core User Dossier** (`~150` tokens) alongside query-relevant traits and `fastembed` (`BAAI/bge-small-en-v1.5`) 384-D hybrid retrieval, while background Sleep-Time passes merge aliases and refine long-term patterns with zero `/chat` latency.
- **Partial Supersession & Context Guardrails:** Supersedes updated attributes/specs cleanly without erasing unreplaced sibling details, blocks Assistant hallucinations from retrieval queries, and guards sensitive credentials (`sk-`, `ghp_`, `AIza`, SSNs, card numbers).
- **Visualiser Graph & Curated Memory Controls:** Interactive constellation map (`core/graph.py` + `Visualiser.jsx`), cluster drag-select & move, episode splitting/merging, entity alias normalization, decision logbooks, and per-stage latency telemetry.
- **Multiple Deployment Modes:**
  - **Local JAMES + Real-Time Voice (`main`):** FastAPI REST server, React UI (Light/Dark + optional Marvel theme), Groq / Gemini Flash / local Ollama GPU models, and full-duplex Deepgram `/ws/voice` streaming.
  - **Gemini & ChatGPT Remote MCP (`gemini-and-gpt`):** Multi-tenant Streamable HTTP MCP server with invite-only Supabase Auth and optional BYO Supabase `pgvector` storage.
  - **Claude Desktop / Claude Code (`claude`):** Zero-server local `.mcpb` extension (`stdio` MCP) storing everything privately on your own machine.

## Documentation Map

| File | Purpose |
| :--- | :--- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Master architecture, memory rules, and design tradeoffs shared across all branches |
| [JAMES_SETUP_GUIDE.md](JAMES_SETUP_GUIDE.md) | Unified setup guide for Local JAMES, Gemini, ChatGPT, and Claude |
| Branch doc (`james_original.md` / `james_gemini_and_gpt.md` / `james_claude.md`) | Connector-specific implementation details and change log for the active branch |
