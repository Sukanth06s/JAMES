# JAMES — Master Architecture & Implementation Overview

> **Scope:** This document describes the shared core JAMES memory engine (`core/`, `storage/db.py`, `config.py`) common to all branches (`main`, `ORINIGINAL-actual-gemini`, and `gemini-and-claude`). For connector-specific details, see the active branch's `james_*.md` file.

---

## 1. System Overview & Design Philosophy

**JAMES** provides persistent contextual continuity across sessions. Instead of stuffing raw chat transcripts into a prompt, JAMES extracts structured signals, clusters related activity into living situations, and reconstructs minimal, high-signal working context on demand.

```text
User Input / Tool Call
        │
        ▼
[1. Security & Extraction]  ──▶ Rejects secrets; extracts topics, entities, intent, attribute
        │
        ▼
[2. Observation Layer]      ──▶ Atomic timestamped record + 384-D FastEmbed vector (vectors.npz / pgvector)
        │
        ├── Matches existing Episode? ──▶ Link to Episode + supersede conflicting attributes/entities
        ├── Ambiguous match?          ──▶ Hold for confirmation (confirm_ambiguous_match)
        ├── Matches Candidates?       ──▶ Check coherence; promote to Episode once threshold met
        └── Otherwise                 ──▶ Create/update Candidate; auto-promote if fast-promotion eligible
        │
        ▼
[3. Stable User Memory]     ──▶ Durable preferences, goals, facts, important people (explicit or recurring)
        │
        ▼
[4. Context Reconstruction] ──▶ Hybrid retrieval (dense vector + lexical + entity + recency) → LLM Working Context
```

---

## 2. Three-Tier Memory Architecture

| Layer | Purpose | Storage | Lifecycle |
| :--- | :--- | :--- | :--- |
| **1. Observations** | Raw, timestamped atomic facts/events extracted from prompts | `observations.json` + `vectors.npz` (or `observations` table + `vector(384)`) | Supersede on attribute/entity updates; expire via `valid_until`; standalone observations can decay if unlinked |
| **2. Episodes** | Coherent ongoing situations (projects, debugging threads, plans) | `episodes.json` (or `episodes` table) | Created from coherent candidates; updated as new observations link; supports merge, split, and observation move |
| **3. Stable User Memory (SUM)** | Long-term, high-confidence user facts, preferences, goals, and key people | `user_profile.json` (or `user_profiles` table) | Pinned explicitly or promoted from recurring evidence; changes only on strong contradiction or explicit forget |

### Core Design Principle
Episodes represent **coherent contexts of activity** (e.g., *"Robotic Arm Development"*), **not** generalized personality traits (e.g., *"user is mechanically driven"*). Long-term abstractions emerge from recurring lived context rather than premature psychological inference.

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

- **Hybrid Retrieval (`core/retrieval.py`):** Combines `fastembed` (`BAAI/bge-small-en-v1.5`) cosine similarity with token Jaccard, entity/topic overlap, and recency weighting, then formats a concise working-context block (`format_retrieved_context_for_prompt`) alongside relevant Stable User Memory (`core/stable_memory.py`) and alias normalization (`core/registry.py`).
- **Attribute & Entity Supersession (`core/attributes.py`, `core/processor.py`):** Updates carrying an `attribute` (e.g., `deadline`, `budget`, `stack`, `status`) or `remove_entities` mark older conflicting observations as `superseded` and update episode metadata (`past_participants`, `evolution`) so current recall stays accurate while `include_history=True` preserves full history.
- **Persistent Offline Embedding Cache (`core/embeddings.py`):**
  - `_get_embed_cache_dir()` stores ONNX weights in `<repo_root>/.cache/fastembed` (or `FASTEMBED_CACHE_PATH` / `JAMES_EMBED_CACHE_DIR`).
  - `get_embedding_model()` attempts `local_files_only=True` first so server restarts load straight from disk with zero Hugging Face Hub network checks, falling back to download only on first-run cache miss and guarding against repeated retry loops via `_EMBED_INIT_FAILED`.
  - Per-tenant LRU vector caches (`OrderedDict`, capped at `MAX_CACHED_TENANTS = 64`) use `get_vector_cache_key()` and `get_tenant_revision()` to stay thread-safe and isolated.

---

## 5. Architecture Status: Solved vs. Open Problems

| Challenge | Original Problem | Current Implementation Status |
| :--- | :--- | :--- |
| **Observation Linking** | Needed embeddings, semantic similarity, and clustering beyond keyword overlap | **Solved:** `fastembed` 384-D dense vectors + hybrid lexical/entity/topic scoring + `vectors.npz` / `pgvector` |
| **Retrieval & Working Context** | Missing context reconstruction pipeline for active queries | **Solved:** `retrieve_context()` + `format_retrieved_context_for_prompt()` + decision logbook & timings |
| **Stable User Memory Structure** | Needed structured categories instead of unstructured text | **Solved:** Categorized `user_profiles` (`interests`, `goals`, `preferences`, `important_people`, `facts`, `aliases`) |
| **Episode Boundary Segmentation** | Multi-topic projects evolving into sub-projects | **Partially Solved:** Candidate coherence checks + manual `split_episode`, `merge_episodes`, `move_observation_to_episode` |
| **Episode & SUM Decay / TTL** | Automated archival/decay of months-old episodes and stale SUM entries | **Open / Planned:** Currently relies on `valid_until` expiry, recency weighting, and explicit forget/prune (`prune_stale_candidates`) |
