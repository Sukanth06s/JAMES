# JAMES — Master Architecture & Implementation Overview

> **Scope:** This document describes the shared core JAMES memory engine (`core/`, `storage/db.py`, `config.py`) common to all branches (`main`, `gemini-and-gpt`, and `claude`). For connector-specific details, see the active branch's `james_*.md` file.

---

## 1. System Overview & Design Philosophy

**JAMES** provides persistent contextual continuity across sessions. Instead of stuffing raw chat transcripts into a prompt, JAMES extracts structured signals, clusters related activity into living situations, and reconstructs minimal, high-signal working context on demand.

```text
User Input / Tool Call
        │
        ▼
[1. Security & Extraction]  ──▶ Rejects secrets; extracts topics, entities, intent, attribute, user_signals
        │
        ├── Pure User Identity? ──▶ Updates User Model directly without spawning stray Waiting Groups
        ▼
[2. Observation Layer]      ──▶ Atomic timestamped record + 384-D FastEmbed vector (vectors.npz / pgvector)
        │
        ├── Matches existing Episode? ──▶ Link to Episode + partial spec/attribute/entity supersession
        ├── Ambiguous match?          ──▶ Hold for confirmation (confirm_ambiguous_match); stage implicit cues
        ├── Matches Candidates?       ──▶ Check coherence; promote to Episode once threshold met
        └── Otherwise                 ──▶ Create/update Candidate; auto-promote if anchor/fast-promotion eligible
        │
        ▼
[3. Dual-Horizon User Model]──▶ Fast Explicit Gate + LoGo Implicit Buffer (>= 2 signals)
        │                       + Async Sleep-Time Consolidator (user_consolidator.py)
        ▼
[4. Two-Tier Retrieval]     ──▶ Always-On Core User Dossier (~150 tokens) + Query-Relevant Facets
                                + Hybrid Episode/Observation Context + Visual Graph Projection (graph.py)
```

---

## 2. Three-Tier Memory Architecture

| Layer | Purpose | Storage | Lifecycle |
| :--- | :--- | :--- | :--- |
| **1. Observations** | Raw, timestamped atomic facts/events extracted from prompts | `observations.json` + `vectors.npz` (or `observations` table + `vector(384)`) | Partial spec/attribute/entity supersession; expires via `valid_until`; read-only inquiries skipped |
| **2. Episodes** | Coherent ongoing situations (projects, debugging threads, plans, specs) | `episodes.json` (or `episodes` table) | Created from coherent candidates or anchor auto-promotion; updated as new observations link; supports merge, split, and move |
| **3. Dual-Horizon User Model (SUM)** | Cross-project identity, long-term goals, weighted interests, typed people relationships, and global rules | `user_profile.json` / `user_profiles` (`user_model` JSONB + `facts[]` sync) | Project tasks/specs strictly excluded; explicit traits update immediately; implicit cues stage in `implicit_hypotheses` (`>= 2` signals) and refine via async Sleep-Time Consolidation |

### Core Design Principle (Project vs. Person Separation)
- **Episodes (`ep_*`)** own **project state, tasks, deadlines, budgets, temporary unavailability, and project-scoped specs** (e.g., `1080p`, `30fps`, `Ethernet` inside a camera build).
- **User Model (`user_model`)** owns **who the user is across projects**: `identity` (`name`, `role`, `location`, `expertise_domains`), `long_term_goals[]`, evidence-weighted `interests[]`, typed `relationships[]` (`friend`, `teammate`, `mentor`, `collaborator`), `global_rules[]`, and an `implicit_hypotheses[]` corroboration buffer — compiled into a compact `core_dossier_cache`.

---

## 3. Extraction & Memory Formation Rules

### 3.1 Observation Schema & Signal Rules
Every stored observation tracks `id`, `text`, `timestamp`, `topics`, `entities`, `intent`, and `metadata` (`status`, `superseded_by`, `attribute`, `source`, `valid_until`, `idempotency_key`, `confidence`).

1. **Topics (1–5 lowercase tags):** Broad, reusable domains explicitly mentioned in the input (e.g., `["robotics", "motor control"]`), never inferred traits (`"engineering enthusiast"`) or overly narrow model numbers (`"servo x100"`).
2. **Entities:** Explicitly named people, projects, organizations, tools, or places (e.g., `["Jason", "Arduino"]`), never unstated generic roles (`"friend"`).
3. **Intent:** Activity classification (`"statement"`, `"fact"`, `"preference"`, `"goal"`, `"decision"`, `"update"`, `"question"`, `"none"`).
4. **Store vs. Ignore:**
   - **Store:** Projects, goals, collaborators, tools/stacks, preferences, deadlines, budgets, progress updates.
   - **Ignore:** Greetings (`"Hi"`), small acknowledgements (`"Cool"`, `"Thanks"`), conversation filler (`"Okay"`), and sensitive credentials (`sk-`, `ghp_`, `AIza`, SSNs, 13–16 digit card numbers) blocked by `core/security.py`.

### 3.2 Episode Formation & Maintenance
1. **Link to Existing Episode:** Score new observations against active episodes using hybrid semantic + lexical + entity/topic similarity.
2. **Ambiguity Guard:** When the top match falls in the ambiguous band, hold and request confirmation (`confirm_ambiguous_match`) rather than silently misfiling.
3. **Candidate Buffer & Coherence:** Unmatched observations accumulate in `candidates.json`. Candidate promotion (`promote_candidate`) checks coherence (`check_candidate_coherence`) and cross-domain caps before creating an `ep_xxx` episode.
4. **Curation Operations:** Episodes can be merged (`merge_episodes`), split (`split_episode`), or have individual observations moved (`move_observation_to_episode`) or deleted (`delete_observation`).

---

## 4. Retrieval, Supersession & Caching

- **Two-Tier Retrieval & Working Context (`core/retrieval.py`):** Always injects a compact **Core User Profile Dossier** (`get_core_dossier_text()`), selectively pulls query-relevant User Model facets (`relationships`, `interests`, `global_rules`) alongside hybrid `fastembed` (`BAAI/bge-small-en-v1.5`) Episodic + Observation search, and strips prior Assistant replies from query expansion so Assistant hallucinations cannot poison retrieval.
- **Partial Spec / Attribute / Entity Supersession (`core/attributes.py`, `core/processor.py`):** Updates carrying an explicit or value-diffed attribute (e.g., `4k -> 1080p` via `_compute_unreplaced_clauses`) or `remove_entities` supersede only superseded clauses while retaining unreplaced siblings (e.g., `Ethernet`, `IR sensors`), and track `past_participants` + `evolution` non-destructively while `include_history=True` preserves full history.
- **Sleep-Time Consolidation & Live Graph Projection (`core/user_consolidator.py`, `core/graph.py`):** Asynchronous background passes merge canonical aliases across `relationships[]`, promote `>= 2`-signal `implicit_hypotheses[]`, decay 60-day idle unpinned interests, and recompile `core_dossier_cache` with zero live `/chat` latency; `build_memory_graph()` computes live nodes, edges, conflict/weak/orphan diagnostics, and ripple-impact previews directly over existing tables/JSON stores.
- **Persistent Offline Embedding Cache (`core/embeddings.py`):**
  - `_get_embed_cache_dir()` stores ONNX weights in `<repo_root>/.cache/fastembed` (or `FASTEMBED_CACHE_PATH` / `JAMES_EMBED_CACHE_DIR`).
  - `get_embedding_model()` attempts `local_files_only=True` first so server restarts load straight from disk with zero Hugging Face Hub network checks, falling back to download only on first-run cache miss and guarding against repeated retry loops via `_EMBED_INIT_FAILED`.
  - Per-tenant LRU vector caches (`OrderedDict`, capped at `MAX_CACHED_TENANTS = 64`) use `get_vector_cache_key()` and `get_tenant_revision()` to stay thread-safe and isolated.

---

## 5. Architecture Status: Solved vs. Open Problems

| Challenge | Original Problem | Current Implementation Status |
| :--- | :--- | :--- |
| **Observation Linking** | Needed embeddings, semantic similarity, and clustering beyond keyword overlap | **Solved:** `fastembed` 384-D dense vectors + hybrid lexical/entity/topic scoring + `vectors.npz` / `pgvector` |
| **Retrieval & Working Context** | Missing context reconstruction pipeline for active queries | **Solved:** Two-tier User Dossier + hybrid `retrieve_context()` + Truth Hierarchy + decision logbook & timings |
| **Dual-Horizon User Model** | Project chatter/specs leaked into `facts[]` while `name`/`interests`/`goals`/`people` stayed empty | **Solved:** Strict project-vs-user gate, typed `user_model` slots, LoGo `implicit_hypotheses` buffer, & async `user_consolidator` |
| **Visual Curation & Diagnostics** | Needed non-nerdy inspection & flushing of corrupted/conflicting/outdated memory | **Solved:** `core/graph.py` + interactive `Visualiser` (`Cluster` drag-select, move, merge, flush, impact preview) |
| **Episode & SUM Decay / TTL** | Automated archival/decay of months-old episodes and stale entries | **Partially Solved:** 60-day interest decay + `valid_until` expiry + retention soft-archival (`120` active / `200` history) + `prune_stale_candidates` |
