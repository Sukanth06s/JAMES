# JAMES Claude — Local `.mcpb` & Stdio MCP (`gemini-and-claude` branch)

> **Branch Role:** `gemini-and-claude` is the 100% local **Claude Desktop** and **Claude Code** MCP extension branch. Unlike `main` (FastAPI REST + voice) and `ORINIGINAL-actual-gemini` (hosted multi-tenant HTTP MCP + Supabase), this branch runs locally over `stdio` with zero cloud servers or external databases.

---

## 1. Why This Implementation Exists

- **Native Claude Desktop Extension (`.mcpb`):** Packages JAMES as a one-click `.mcpb` bundle (`james-memory.mcpb` v1.0.8) so Claude Desktop users can install persistent memory without running servers, configuring reverse proxies, or managing API keys.
- **100% Local Privacy:** All observations, episodes, vectors, and stable user memory stay on the user's own machine at `~/.james/memory/` (or `./memory/`).
- **Zero Server-Side LLM Cost:** Claude acts as the reasoning/extraction LLM and passes structured signals (`topics`, `entities`, `intent`, `attribute`, `remove_entities`) directly to the local MCP tools.

---

## 2. Branch-Specific Components

### 2.1 Local Stdio MCP Server ([mcp_server.py](mcp_server.py))
Exposes the full **13 JAMES MCP tools/resources** over local `stdio` transport:
- **Core Memory:** `james_recall`, `james_remember`, `james_edit`, `james_forget`, `james_confirm_episode`, `james_stable_memory`, `james_reset_memory` (requires `confirm="RESET MY MEMORY"`).
- **Episode Curation:** `james_list_episodes`, `james_merge_episodes`, `james_split_episode`, `james_move_observation`.
- **Diagnostics & Protocol:** `james_health`, `james_memory_protocol`.

### 2.2 Extension Packaging & Zero-Friction Launcher
- **[manifest.json](manifest.json):** `.mcpb` extension manifest (`v1.0.8`) declaring the Node launcher entrypoint and bundled MCP server.
- **[launcher.js](launcher.js):** Bootstraps the Python environment automatically via `uv` (`uv run` / dependency resolution) so Claude Desktop starts `mcp_server.py` reliably across Windows and macOS without manual `venv` setup.
- **[build_mcpb.py](build_mcpb.py) & [james-memory.mcpb](james-memory.mcpb):** Build script and packaged `.mcpb` archive (`v1.0.8`) respecting `.mcpbignore`.
- **[.mcp.json](.mcp.json):** Local `stdio` MCP configuration for Claude Code / CLI workflows.

---

## 3. Recent Branch Changes (`gemini-and-claude`)

1. **Wave 1–3 Sync & `.mcpb` v1.0.8 (`939c6c6`):** Synced all 13 MCP tools (`james_stable_memory`, `james_split_episode`, `james_move_observation`, `james_reset_memory`, `core/attributes.py`, `core/registry.py`, `core/security.py`), rebuilt `james-memory.mcpb` (`v1.0.8`), and dropped the obsolete Hugging Face `app.py` deployment.
2. **Offline-First Embedding Cache (synced from `main`):** Updated `core/embeddings.py` to cache `BAAI/bge-small-en-v1.5` in `.cache/fastembed` (or `FASTEMBED_CACHE_PATH`) with `local_files_only=True` first and `_EMBED_INIT_FAILED` guard so Claude Desktop restarts load locally without re-downloading.
