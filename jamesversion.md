# JAMES Engine Version Log

---

## `james_v2` (Current Core Engine)

> **Scope:** Tracks only incremental changes to the core **JAMES memory processing engine** (`core/`, `storage/db.py`, `config.py`) shared across all branches. Connector, auth, UI, and voice changes are tracked in each branch's `james_*.md` file.

### Core Processing Upgrades in `james_v2`

1. **Structured Signal Ingestion & Validation (`core/processor.py`, `core/observation.py`, `core/security.py`)**
   - Added host-LLM signal ingestion (`ingest_observation`) supporting `topics`, `entities`, `intent`, `attribute`, `remove_entities`, `valid_until`, `eligible`, `idempotency_key`, and `confidence`.
   - Added `has_sensitive_data()` guard (`core/security.py`) to reject API keys, tokens, DB credentials, SSNs, and card numbers before storage.
   - Added idempotent deduplication (`idempotency_key`), `eligible=False` traceability-only storage, and `valid_until` expiry filtering.

2. **Attribute Supersession & Entity Evolution (`core/attributes.py`, `core/processor.py`)**
   - Added attribute-keyed conflict detection (`deadline`, `budget`, `stack`, `status`, etc.) so newer updates automatically mark older conflicting observations as `superseded` (`superseded_by`) instead of returning stale facts.
   - Added `remove_entities` handling to move departed/replaced entities into episode `metadata.past_participants` and track `metadata.evolution`.

3. **Candidate Coherence & Episode Curation (`core/candidate.py`, `core/episode.py`)**
   - Added `check_candidate_coherence()` and cross-domain caps (`CAND_CROSS_DOMAIN_CAP`) to prevent unrelated observations from merging into noisy episodes, alongside fast-promotion support (`ENABLE_FAST_EPISODE_PROMOTION`).
   - Added `confirm_ambiguous_match()` to hold mid-band matches (`0.35–0.50`) for explicit confirmation or separation.
   - Added episode curation primitives: `merge_episodes()`, `split_episode()`, and `move_observation_to_episode()`.

4. **Hybrid Retrieval, Alias Registry & Stable User Memory (`core/retrieval.py`, `core/registry.py`, `core/stable_memory.py`)**
   - Upgraded retrieval to hybrid scoring combining `fastembed` (`BAAI/bge-small-en-v1.5`) 384-D dense cosine similarity with token Jaccard, entity/topic overlap, and recency weighting, plus `include_history` support.
   - Added canonical alias mapping (`core/registry.py`: `register_alias`) to normalize shorthand terms (e.g., `k8s` → `kubernetes`).
   - Added categorized **Stable User Memory** (`core/stable_memory.py`) for durable facts, preferences, goals, interests, and key people (`pin_stable_memory`, `forget_stable_memory`, `list_stable_memory`, `derive_stable_memory_from_observation`).

5. **Offline-First Embedding Cache & Concurrency (`core/embeddings.py`, `storage/db.py`, `config.py`)**
   - Added persistent local model caching (`_get_embed_cache_dir()` → `.cache/fastembed` or `FASTEMBED_CACHE_PATH`) with `local_files_only=True` offline-first loading and an `_EMBED_INIT_FAILED` guard to prevent restart re-downloads or retry loops.
   - Added thread-safe `OrderedDict` LRU vector caches (`MAX_CACHED_TENANTS = 64`), `tenant_lock()`, `get_tenant_revision()` cache invalidation, `delete_observation()`, and `JAMES_MEMORY_PATH` configuration.

6. **Auditability (`core/processor.py`, `storage/db.py`)**
   - Added persistent `decision_logbook` entries recording match scores, thresholds, and reasoning for every ingestion/curation decision, plus per-stage `query_timings`.

7. **LLM-Phase Hardening (`llm/prompts.py`, `llm/extractor.py`, `core/processor.py`)**
   - Added XML-delimited, length-bounded conversation/retrieval formatting (`max_turns=8`, `max_chars=2400`) and full Wave 1–3 schema (`attribute`, `valid_until`, `eligible`, `contains_new_fact`, `update`), plus generalized non-student system prompt.
   - Added JSON repair (`_parse_json_object`: strips `<think>` tags, code fences, prose, trailing commas), single retry on malformed JSON, normalized output (`_normalize_extracted`), and explicit `extraction_failed` → `status="error"` reporting instead of silent `"skipped"`.
   - Fixed hybrid inquiry filtering so questions with `contains_new_fact`, `attribute`, `valid_until`, or `remove_entities` are preserved instead of falsely dropped as `read_only`.
   - Added extraction-only mode (`include_response=False`) so callers that already streamed a reply (e.g., voice mode) skip duplicate response generation.

8. **Memory-Linking Integrity Fixes (`core/candidate.py`, `core/episode.py`, `core/processor.py`)**
   - Fixed `process_observation()` and `confirm_ambiguous_match()` returning `status="promoted"` with `episode=None` when `promote_candidate()` deferred promotion (low coherence or `<3` eligible obs), which previously crashed `core/processor.py` with `TypeError`.
   - Fixed `merge_episodes()` to scrub active `participants` against the **combined** `past_participants` of both `target` and `source` so departed members are never resurrected.
   - Extracted `_rebuild_episode_from_remaining()` and wired it into `move_observation_to_episode()` (alongside `split_episode()`) so moving an observation out of an episode removes stale topics/participants/summary that would otherwise hijack future linking.

9. **Multi-Turn Context, Partial Spec Supersession & Live Graph Projection (`core/retrieval.py`, `core/processor.py`, `core/graph.py`)**
   - Hardened `prepare_query()` and `wants_history_context()` so Assistant replies in `<conversation>` never contaminate retrieval queries, while short meta-retries (`"check the memory again"`) inherit topic/entity anchors from recent User turns.
   - Added Truth Hierarchy instructions in `llm/prompts.py` prioritizing `<retrieved_memory>` and User turns over prior Assistant turns, plus expanded `_PURE_WH_QUESTION_RE` typo detection (`"whoa re"`, `"whos"`, `"wat is"`) so read-only questions are skipped safely.
   - Added clause-level partial supersession (`_compute_unreplaced_clauses`) preserving non-conflicting specs (e.g., `ethernet`, `IR sensors`) when replacing a single value (e.g., `4k -> 1080p`), plus availability vs. permanent removal guards (`is_temporary_absence`, `is_availability_return`).
   - Added shared graph projection module (`core/graph.py`: `build_memory_graph`, `compute_observation_impact`, `detach_observation`, `move_observation_to_group`, `merge_groups`, `promote_candidate_by_id`, `flush_candidate`, `flush_episode`).

10. **Dual-Horizon User Model & Sleep-Time Consolidator (`core/stable_memory.py`, `core/user_consolidator.py`, `storage/schema.py`, `storage/db.py`, `llm/prompts.py`)**
    - Upgraded `user_profiles` with a structured `user_model` schema (`identity`, `long_term_goals`, `interests`, `relationships`, `global_rules`, `implicit_hypotheses`, `core_dossier_cache`) synced cleanly to top-level profile arrays and PostgreSQL `user_model` JSONB.
    - Removed `_EPISODE_BACKED_INTENTS` bloat and added `_is_project_scoped_statement()` + `is_pure_user_model_statement()` so project specs (`1080p`, `30fps`), deadlines, momentary work (`"soldering right now"`), and temporary absences stay in Episodes while identity intros update the User Model directly without stray Waiting Groups.
    - Added LoGo-style implicit cue staging (`_record_implicit_cues`: requires `>= 2` independent observations before promoting collaborators/interests, including on `ambiguous` turns) and surfaced tentative collaborators (`1/2 signals`) on relationship queries.
    - Added `core/user_consolidator.py` (`consolidate_user_model`, `schedule_user_model_consolidation`) merging duplicate relationship aliases, promoting corroborated hypotheses, decaying 60-day idle unpinned interests, and running async Sleep-Time LLM synthesis without blocking `/chat`.
    - Upgraded prompt formatting (`format_retrieved_context_for_prompt(..., core_dossier=...)`) to combine an always-on ~150-token Core User Dossier with query-relevant User Model traits and Episode context.
