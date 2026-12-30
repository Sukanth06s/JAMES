HELLO 

00:49 14-06-26

Im going to create find_matching_observation function, it gets the new observation and compares it against all the existing episodes in the db and sees if anything matches. 

-> I wanted to use an LLM call or a neural network for it, but gpt recommend me to avoid using an llm cuz right, using an llm doesnt ensure determinism which is essential for memory. After a point the same epi and obse that was initially matched might not match cuz of a diff reasoing by the llm. 

soln: 

-> since its just phase 1 im going to stick to using a symbolic approach in matching the context of a observation and an episode. 

right now Ill use a symbolic system,

if topic matches -----> ill add a score of 0.5 to the total
if intent matches -----> ill add a score of 0.2 to the total
if entity matches -----> ill add a score of 0.3 to the total

if overall >0.7 add the obs to the current epi.

else create new episode.........

create new episode function is very trivial as of now, im just going to add the title, topic, intent, and the entity as it is from the observation as of now.

-----note to vijay-----: "bro as of now, I changed the the creation of the title from just taking the first topic in the observation to it joining all the topics and it is being done using a "/" to join all the topics in the obs. however in the future, when u are working with this again do ask me like making any changes to the """"create_episode"""" cuz my retrival logic works on that. 


-----note to suraj-----: suraj I restructured the architecture of the processor.py a bit and then I also added a id_counters.json file to the memory cuz it was missing. if u have any doubts in the cleaning of the processor.py, do let me know cuz earlier, the create_episode had a try and catch statement but then I deleted it and fixed the parameters for that funtion to make the code clean cuz the parameters of the functions arent going to change.



-----note to pawan------: I didnt modify any of ur code bro.

we have to chaneg the way in which we infer the title of the episode from the topics of the obs cuz just using a join is not going to cut it, but it is sufficient for phase one as of now. do let me know when u are working on this function".



future improvements: 

later on Ill change it to something that deals with sentence embeddings using,
BGE
E5
MiniLM
Nomic embeddings

then I can do a cosine similarity btwn the episode summary and the observation summary. 



future plan could be 

Phase 1
Keyword / symbolic matching

        ↓

Phase 2
Embedding similarity

        ↓

Phase 3
Hybrid retrieval
(Symbolic + Embedding + Episode metadata)

        ↓

Phase 4
LLM arbitration
(only for ambiguous matches)


---

## 28-10-2026: Retrieval Layer & Dense Embeddings (Phase 2 & Phase 3)

Finally moved from Phase 1 symbolic matching into **Phase 2 (Dense Embeddings)** & **Phase 3 (Hybrid Retrieval)**, and implemented **Option B (Binary Sidecar Vector Storage)** to decouple text from vectors.

Here is everything built, architectural decisions, teammate notes, and ways to test it:

---

### What Was Implemented

#### 1. Dense Embeddings Module (`core/embeddings.py`)
- Integrated **`BAAI/bge-small-en-v1.5`** using `fastembed` with ONNX runtime.
  - Runs 100% locally on the CPU (no GPU / PyTorch bloat, no external API latency, completely offline).
  - Generates 384-dimensional dense float vectors normalized to unit length.
- **Calibrated Cosine Similarity**: In raw embedding space, unrelated sentences often share ~0.50 ambient baseline similarity. Added a calibration formula `(raw - 0.50) / 0.50` so unrelated noise drops to `0.0`, while true semantic matches score between `0.60` and `0.95`.
- **In-Memory Cache**: Text vectors are cached in memory for sub-millisecond lookups.

#### 2. Semantic Retrieval Engine (`core/retrieval.py`)
- **Domain Concept Thesaurus (Meaning of Words)**: Added clusters for engineering concepts so synonyms match naturally:
  - `actuator` ↔ `motor` ↔ `servo` ↔ `stepper`
  - `troubleshoot` ↔ `debug` ↔ `fix` ↔ `repair` ↔ `error`
  - `torque` ↔ `force` ↔ `load` ↔ `moment`
  - `rocket` ↔ `propulsion` ↔ `cryogenic engine` ↔ `propellant`
  - `api` ↔ `rest` ↔ `fastapi` ↔ `endpoint` ↔ `backend`
- **Morphological Stemmer**: Normalizes word endings (`calculating` ↔ `calculation` ↔ `calculate`).
- **Soft Semantic Set Alignment (Soft Jaccard)**: Replaced naive exact-string intersection. When comparing topic lists, each topic bidirectionally finds its best semantic counterpart.
- **Context Reconstruction (`retrieve_context()`)**:
  - Finds top-matching episodes and their relevant member observations.
  - Formats them cleanly into `RETRIEVED INFORMATION: {retrieved_info}` for `llm/prompts.py` so the LLM gets context from past sessions.

#### 3. Binary Sidecar Vector Storage - Option B (`storage/db.py` & `memory/vectors.npz`)
- **Design decision**: Dumping 384 float numbers per observation into `observations.json` would inflate the file from 5 KB to 350+ KB of unreadable numbers.
- **Solution (Option B)**:
  - `memory/observations.json` stays pure, human-readable JSON.
  - `memory/vectors.npz` stores the compressed 384-d binary vectors indexed by `obs_id` (only ~34 KB for all observations).
  - Added `load_all_vectors()`, `save_all_vectors()`, and `append_vector()` in `storage/db.py`.
  - Added `sync_all_observation_vectors()` in `core/embeddings.py` to auto-backfill existing observations.
  - Auto-persists vectors on each new observation in `core/processor.py` step 3.

#### 4. Semantic Episode Matching (`core/episode.py`)
- Upgraded `find_matching_episode()` from naive keyword intersection to semantic matching.
- An observation with topic `["actuators"]` now correctly matches an existing episode with topic `["motor control"]`, preserving and triggering `update_episode_with_observation()`.

#### 5. Full-Stack & UI Integration
- **`api.py`**: Added `GET /retrieve?q=...` and `POST /retrieve` endpoints.
- **`frontend/src/services/api.js`**: Added `retrieveContext()` frontend client.
- **`frontend/src/components/EpisodePanel.jsx`**: Added Card **04 (Semantic Retrieval)** to display retrieved memory snippets and relevance percentages directly in the web UI.
- **`package.json`**: Fixed root startup script to run `uvicorn api:app --reload --port 8000`.

---

### Notes to Teammates

- **Note to Suraj**: The processor pipeline now automatically does Step 0 (Context Retrieval) and saves observation vectors to `memory/vectors.npz` in Step 3. I also fixed a bug in `update_candidate` in `storage/db.py` where a single candidate dictionary was accidentally overwriting the list of candidates.
- **Note to Vijay**: `create_episode()` and `update_episode_with_observation()` are preserved and still work the same. All I changed is `find_matching_episode()` so that it finds existing episodes using semantic meaning rather than requiring identical keyword strings.
- **Note to Pawan**: When `processor.py` calls `_extractor.extract()`, it now passes `retrieved_info` directly into `build_prompt(message, conversation, retrieved_info)` so the LLM receives historical episodic memory.

---

### How to Test This Manually

#### Test 1: Run the Automated Retrieval Test Suite
```powershell
python -m tests.test_retrieval
```
Verifies:
- 384-dimensional dense vector embeddings (`bge-small-en-v1.5`)
- Word semantic synonym matching (`actuator` ↔ `motor` = 0.88, `robotics` ↔ `cooking` = 0.0)
- Phrase and set soft similarity
- Semantic episode linking
- Working context retrieval

#### Test 2: Interactive Terminal Chat Loop
```powershell
python main.py
```
Try queries with synonyms and check the real-time terminal output:
1. `I need help troubleshooting the actuators and joint forces for my manipulator`
   - Notice: Retrieves `[ep_001]` ("robotics") and `[ep_012]` ("robotic arm design") with high scores.
   - Links to existing episode `[ep_001]` without creating duplicate episodes.
   - Automatically saves the new vector to `memory/vectors.npz`.
2. `How do cryogenic engines compare to solid propellants?`
   - Notice: Retrieves `[ep_013]` ("cryogenic engines") and `[ep_014]` ("solid vs liquid engines").
Type `exit` to quit.

#### Test 3: Full-Stack Web Interface
```powershell
npm start
```
1. Open `http://localhost:5173`.
2. Send a message in the **Conversation** tab.
3. Switch to the **Current Episode** tab:
   - Card 01: Shows current observation recorded.
   - Card 02: Shows selected/linked episode.
   - Card 03: Shows processing decision.
   - Card 04: **Semantic Retrieval** panel shows the exact retrieved memories and their match percentages!

#### Test 4: Verify the Sidecar Vector Store Directly
```powershell
python -c "import numpy as np; f = np.load('memory/vectors.npz'); print('Total vectors:', len(f.files)); print('Sample IDs:', f.files[:5])"
```
Confirms that binary dense vectors are stored decoupled from the JSON files.

#### Test 5: Interactive Swagger API
With the backend running, open:
`http://127.0.0.1:8000/docs`
Try the `GET /retrieve` or `POST /retrieve` endpoint with any query string.


---

## 05-12-2026: JAMES V2/V3 — Clean Orthogonal Retrieval, Guarded Memory Evolution, Tuning, 3-Tier Speed Engine & Emerald UI Overhaul

This release upgrades JAMES from the early thesaurus prototype (`55e6b9e` / `d170a92`) into an empirically tuned, hallucination-resistant, full-stack adaptive memory system with startup ONNX pre-warming, a 3-tier Groq reasoning switcher, full telemetry, and a redesigned Emerald UI.

---

### 1. Required Packages & CLI Setup Commands (Fresh Machine Setup)

#### Step 1: Python Environment & Backend Packages (Python 3.10+)
Create and activate a virtual environment (recommended), then install all required Python dependencies:

```powershell
# Create & activate virtual environment (Windows PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Core backend, embeddings & LLM dependencies
pip install fastapi uvicorn pydantic fastembed numpy groq python-dotenv

# Optional (only needed if running test chart/report generators)
pip install matplotlib
```

Verified package versions used in this release:
- `fastapi==0.139.0` (REST API + `lifespan` startup pre-warming)
- `uvicorn==0.46.0` (ASGI web server)
- `pydantic==2.13.3` (request/response schema validation)
- `fastembed==0.9.1` (local ONNX CPU runtime for `BAAI/bge-small-en-v1.5`)
- `numpy==2.2.6` (L2 vector math + `memory/vectors.npz` binary sidecar)
- `groq==1.4.0` (free-tier Groq inference client for `Fast / Balanced / Deep` tiers)
- `python-dotenv==1.2.2` (`.env` loader for `GROQ_API_KEY`)
- `matplotlib==3.10.9` (optional, parameter sweep chart generation)

#### Step 2: Environment Variable Configuration
Create a `.env` file in the repository root (`c:\...\james_v2\.env`):
```env
GROQ_API_KEY=your_groq_api_key_here
```

#### Step 3: Node / Frontend Dependencies (Node.js 18+)
```powershell
# Root dev dependency (concurrently to launch backend + frontend together)
npm install

# Frontend React 19 + Vite 8 dependencies
npm install --prefix frontend
```

#### Step 4: Run JAMES (Development & Production Build Commands)
```powershell
# Option A: Start BOTH FastAPI backend (port 8000) and Vite React frontend (port 5173) together
npm start

# Option B: Run backend only (with startup ONNX & vector store pre-warming)
python -m uvicorn api:app --reload --port 8000

# Option C: Run frontend dev server only
npm run --prefix frontend dev

# Option D: Verify production frontend bundle builds cleanly
npm run --prefix frontend build

# Option E: Run CLI terminal loop
python main.py
```

#### Step 5: Run Verification & Tuning Test Suites (In-Memory / Non-Destructive)
```powershell
# 1. Core retrieval V2 unit & separation regression tests (6/6)
python -m tests.test_retrieval

# 2. Retrieval precision, 3-zone routing & temporal ordering benchmark
python -m tests.benchmark_retrieval

# 3. Heavy 110-observation suite (pollution, hallucination, rush queries, Drone vs SCARA)
python -m tests.test_100_obs_suite

# 4. 9 White-Box invariant assertions + 202-observation Black-Box stress sweep (K=3..8)
python -m tests.test_blackbox_whitebox

# 5. 12 Red-Team adversarial edge-case tests (homonyms, shared-owner conflicts, dedup, None resilience)
python -m tests.test_adversarial_edge_cases

# 6. Sequential one-by-one empirical constant sweep (run tune_and_report.py)
python -m tests.tune_and_report
```

---

### 2. Detailed Incremental Changelog (Since Commit `55e6b9e`)

#### A. Clean 2-Signal Retrieval Engine (`core/retrieval.py` & `core/embeddings.py`)
- **Removed Bloat & False-Inflation Heuristics**: Replaced the 724-line `SEMANTIC_CLUSTERS` thesaurus, custom stemmer, recursive word similarity, and soft-Jaccard inflation with two clean orthogonal signals:
  - `score = 0.75 * calibrated_dense_sim + 0.25 * exact_query_keyword_recall`
- **Zero Self-Comparison Guarantee (`prepare_query`)**: Computes the query vector and tokens **once** before scanning storage—never using candidate observation fields as query hints.
- **Scoped Anaphora Stitching**: Prepends the previous user turn only for short turns (`<= 4` words), short demonstratives (`<= 7` words with `_AMBIGUOUS_REFS`), or pure third-person pronouns (`<= 10` words with `_PURE_PRONOUNS`), stopping long self-contained questions (e.g., `"How does this SCARA robotic arm work?"`) from bleeding earlier topics (`EDGE-01`).
- **Dual Independent Search + Founding Observation Lock**: Searches `observations.json` (`threshold=0.28, top_k=4`) and `episodes.json` (`threshold=0.28, top_k=2`) independently so observations are never hidden behind episode boundaries, and guarantees each matched episode retains its founding observation (`related_observations[0]`) so early teammate/goal facts are never crowded out.
- **Anti-Pollution Guards**:
  - `superseded_penalty = 0.45`: Automatically down-weights outdated/replaced facts (`metadata["status"] == "superseded"`).
  - `question_penalty = 0.55` + unified `is_inquiry_intent()`: Down-weights short past questions (`"inquiring"`, `"inquiry"`, `"inquiry/recalling"`, `"recalling"`, `"asking"`).
- **Separate Summary vs Metadata Embedding**: Embeds `episode.metadata["summary"]` separately from `title + topics + participants` (`max(meta_dense_sim, summary_dense_sim)`), eliminating vector dilution.
- **Generic Entity Filtering & Conflicting-Team Detector**: Added `_GENERIC_ENTITY_TOKENS` (including boilerplate words `"smart"`, `"agent"`, `"project"`, and role labels `"teammate"`, `"partner"`, `"friend"`, `"user"`) inside `token_jaccard_similarity(..., ignore_generic_entities=True)`, plus `has_conflicting_entities()` and `None`-safe string helpers (`clean_str_list`, `append_unique_ci`).
- **Dense Calibration (`core/embeddings.py`)**: Added `dense_vector_similarity()` shifting BGE's ~0.50 ambient floor via `(raw_sim - 0.50) / 0.50`, plus `reset_in_memory_vectors()` for memory clears.

#### B. 3-Zone Episode Matching, Candidate Layer & Living Evolution (`core/episode.py` & `core/candidate.py`)
- **Empirically Tuned Constants (Locked from 202-Obs Sweeps)**:
  - Episode weights: `w_dense=0.70, w_entity=0.20, w_topic=0.10` (with empty-entity rush re-normalization `0.875 * dense_sim + 0.125 * topic_jaccard` when `obs_entities=[]`).
  - Episode routing thresholds: `high_threshold=0.50`, `low_threshold=0.35`, `uncontested_threshold=0.46`, `min_margin=0.08` (`close_competition` tie guard).
  - Bounded additive bonuses: `max_total_bonus=0.08` (across retrieval prior `+0.04`, recency `+0.05`, cohesion `<= 0.05`).
  - Anti-merge guards: `disjoint_cap=0.45` (episodes) / `CANDIDATE_DISJOINT_CAP=0.38` (candidates) with `narrative_override=0.58`—prevents conflicting teams (even sharing 1 owner name like `"Sukanth"`) or shared topics with different entities (`ROV` vs `FPV`) from silently merging.
  - Candidate settings: `SIMILARITY_THRESHOLD=0.44`, `CANDIDATE_LOW_THRESHOLD=0.35`, `MIN_OBSERVATIONS_FOR_EPISODE=3` (`K=3` swept best across `K=3..8` with `97.7%` purity, `8/8` real episodes, `0/55` stray promotions).
- **Non-Destructive Memory Evolution (`_evolve_episode_metadata`, `_build_episode_title`)**:
  - Anchors episode titles to the first 2 core topics + primary entity so later subtopics never overwrite project identity (fixes the Drone + SCARA mega-cluster rename bug).
  - Moves removed entities into `metadata["past_participants"]` + chronological `metadata["evolution"]` rather than erasing history.
  - Word-safe rolling summary (`_truncate_word_safe(..., 240)` origin + active participants + latest) prevents mid-word name chopping (e.g., `"teammate nam."` bug).
  - Case/whitespace-insensitive deduplication (`append_unique_ci`) across `topics`, `participants`, and `past_participants`.
  - Candidate duplicate `obs_id` guard, rolling candidate `summary`, `prune_stale_candidates(max_age_days=14)`, and `merge_episodes()`.

#### C. Pipeline Orchestration, Storage, Superseding & Telemetry (`core/processor.py`, `storage/db.py`, `config.py`, `api.py`)
- **Read-Only Query Skip Gate**: Skips persisting pure questions/fillers (`is_inquiry_intent` or empty extraction) to stop database pollution in `observations.json`.
- **Automatic Superseding (`_mark_superseded_observations` + `db.update_observation`)**: When `remove_entities` replaces someone (e.g., *"remove Vijay and add Sid"*), older episode observations mentioning the removed entity are automatically tagged `metadata["status"] = "superseded"` so current facts always outrank stale ones.
- **Auditability & Stage Telemetry**: Added `memory/decision_logbook.json` and `memory/query_timings.json` recording stage-by-stage latencies (`retrieval_ms`, `llm_extraction_ms`, `observation_storage_ms`, `episode_matching_ms`), full episode scores, and `model_info`.
- **Human-in-the-Loop Ambiguity Endpoints (`api.py`)**: Added `POST /episodes/confirm`, `POST /episodes/merge`, `POST /candidates/prune`, `GET /logbook`, `GET /timings`, `POST /timings/clear`, `POST /memory/clear`, and `GET /models`.
- **Startup Latency Removal & Windows Encoding Guard**: FastAPI `lifespan` pre-warms `BAAI/bge-small-en-v1.5` ONNX + `vectors.npz` on server boot; `sys.stdout`/`sys.stderr` UTF-8 reconfiguration + `_log()` prevents Windows `cp1252` `UnicodeEncodeError` crashes on Greek/math symbols (`σ`, `→`).

#### D. 3-Tier Speed & Reasoning Switcher + Stronger Grounding Prompts (`llm/extractor.py`, `llm/prompts.py`)
- **3 Reasoning Presets (`MODEL_PRESETS`)**:
  - `fast`: `openai/gpt-oss-20b` (`reasoning_effort="low"`)
  - `balanced`: `openai/gpt-oss-20b` (`reasoning_effort="medium"`)
  - `deep`: `qwen/qwen3.8-27b` (`reasoning_effort="high"`)
- **JSON Mode + Receipt Capture**: Uses `response_format={"type": "json_object"}` (with safe fallback), strips `<think>...</think>` blocks if present, and returns live Groq API execution proof (`response.model`, `response.usage` token counts, `verified`).
- **Prompt Improvements (`llm/prompts.py`)**: Resolves role terms (`"my teammate"`) to real names from `RETRIEVED INFORMATION` instead of `[Teammate's Name]`, ignores generic role entities, requests single lowercase intents, and forbids fabricating unprovided test metrics.

#### E. Emerald UI Overhaul, Telemetry Side Panel & Dot-Matrix Reveal (`frontend/`)
- **Full-Width Emerald Design System (`index.css`, `App.css`)**: Replaced Vite's centered `1126px` wrapper and dark-mode contrast conflicts with responsive full-width (`1580px`) emerald/mint-accented layouts.
- **Model Switcher & Clean Side Telemetry (`Chat.jsx`, `QueryTimingsPanel.jsx`)**: 3-tier `Fast / Balanced / Deep` selector in Chat header; clean stage-breakdown cards + **Active Model** verification card (showing `Model`, `Reasoning`, `Tokens Used`, `Verified`) in the right telemetry panel without cluttering chat bubbles.
- **2x2 Bento Grids & 3-Column Workbench (`SignalPanel.jsx`, `EpisodePanel.jsx`, `MemoryBrowser.jsx`)**: Arranged `Signals` and `Current Episode` into clean 2x2 grids, fixed light-on-light retrieved observation text, and rebuilt `Memory & History` into a 3-column workbench (`Episode History` | `Candidate Memory` | `Selected Episode Inspector`).
- **Rich Chat Markdown & Dot-Matrix Transition (`FormattedMessage.jsx`, `DotMatrixTransition.jsx`, `App.jsx`)**: Supports collapsed/multi-line Markdown tables, continuous `<ol start={...}>` numbering, inline code pills, and a 60fps canvas hanging-chain dot-matrix title reveal on page transitions with a **`Transitions: On / Off`** toggle in the header.

#### F. Engineering Architecture Report & Test Suites (`tests/` & `JAMES_Architecture_and_Optimization_Report.pdf`)
- Added [JAMES_Architecture_and_Optimization_Report.pdf](JAMES_Architecture_and_Optimization_Report.pdf) (17-page visual low-level guide covering data flow, retrieval math, memory evolution, constant tuning charts, 3-generation history, and 9 major bug breakdowns).
- Added [tests/test_adversarial_edge_cases.py](tests/test_adversarial_edge_cases.py), [tests/test_blackbox_whitebox.py](tests/test_blackbox_whitebox.py), [tests/test_100_obs_suite.py](tests/test_100_obs_suite.py), [tests/benchmark_retrieval.py](tests/benchmark_retrieval.py), [tests/benchmark_candidate_sweep.py](tests/benchmark_candidate_sweep.py), and [tests/tune_and_report.py](tests/tune_and_report.py).


---

## 31-12-2026: Dual-Horizon User Model, Sleep-Time Consolidation, Interactive Visualiser & Multi-Turn Context Fixes

This milestone completes the **local branch Visualiser + Dark/Emerald UI**, fixes **multi-turn anaphora & partial spec supersession**, and replaces leaky project-fact promotion with a proper **Dual-Horizon User Model** inspired by Letta (Sleep-Time Compute + Core Block), LangMem (in-place structured profile), Mem0 / Mem0ᵍ (AUDN + person relationships), Zep/Graphiti (bi-temporal validity), PersonaMem-v2, RUMS, and LoGo.

---

### 1. What Was Implemented

#### A. Dual-Horizon User Model & Strict Project Isolation (`storage/schema.py`, `storage/db.py`, `core/stable_memory.py`)
- **Ended the Project-Spec Leak:** Removed `_EPISODE_BACKED_INTENTS` blind promotion (`"soldering right now"`, project deadlines, `1080p`, `30fps`, `Ethernet`, temporary unavailability) from Stable User Memory. Episodes (`ep_*`) exclusively own project specs, deadlines, budgets, tasks, and temporary availability.
- **Structured `user_model` Schema:** Added `empty_user_model()` / `normalize_user_model()` with backward-compatible `user_profiles.user_model` JSONB storage in SQL + JSON:
  1. **`identity`:** Editable `name`, `role`, `location`, `expertise_domains` (`My name is Sukanth` updates User Profile cleanly via `status="user_model_updated"` without spawning stray 1/3 Waiting Groups).
  2. **`long_term_goals[]`:** Durable multi-week/month goals with bi-temporal `valid_from` / `invalid_at`.
  3. **`interests[]`:** Evidence-weighted domains across sessions (`Robotics & Embedded Systems`, `Computer Vision & OpenCV`).
  4. **`relationships[]`:** Typed human edges (`friend`, `teammate`, `mentor`, `colleague`, `family`, `collaborator`) linked to `shared_episodes` without conflating temporary project unavailability.
  5. **`global_rules[]`:** Cross-project coding, tool, and communication style rules.
  6. **`implicit_hypotheses[]` (LoGo buffer):** Implicit collaborator & topic cues (`"me and Arun..."`) stage silently at `1/2 signals` (including during `ambiguous` matches or `"No, Keep Separate"` candidate splits) and promote automatically on `>= 2` independent observations or manual user confirmation.
  7. **`core_dossier_cache`:** Compact ~150-token Tier-1 User Dossier compiled automatically.

#### B. Asynchronous Sleep-Time Consolidator (`core/user_consolidator.py`)
- Added deterministic + optional LLM background consolidation (`consolidate_user_model`, `schedule_user_model_consolidation`):
  - Merges alias duplicates in `relationships[]` (e.g., `Sid` ↔ `Sidhdharth`), promotes corroborated `implicit_hypotheses[]`, decays unpinned interests idle `> 60` days, purges legacy project chatter, and runs non-blocking async synthesis after every 4 dirty `/chat` turns using `contextvars.copy_context()` for zero added chat latency.
- Added REST endpoints: `GET /user-model`, `PATCH /user-model`, and `POST /user-model/consolidate`.

#### C. Multi-Turn Context, Partial Spec Supersession & Question Guards (`core/retrieval.py`, `core/processor.py`, `llm/prompts.py`, `llm/extractor.py`)
- **Two-Tier Retrieval Injection:** Passes `core_dossier=get_core_dossier_text()` into `format_retrieved_context_for_prompt()` in both `/chat` and `/ws/voice`, alongside Tier-2 query-relevant User Model traits (`retrieve_stable_memory`, including tentative `1/2` collaborator hints on teammate queries) and isolated Episode context.
- **Anti-Hallucination Truth Hierarchy:** Excludes prior Assistant turns from retrieval query expansion while inheriting User-turn anchors across meta-retries (`"check the memory again"`), and suppresses Assistant claims conflicting with `<retrieved_memory>`.
- **Clause-Level Partial Supersession (`_compute_unreplaced_clauses`):** Updating `4k -> 1080p` supersedes only the replaced resolution clause while preserving `Ethernet` streaming and `IR sensors` as active searchable specs.
- **Typo WH-Question Guard & Identity Graph Hygiene:** Expanded `_PURE_WH_QUESTION_RE` (`whoa re`, `whos`, `wat is`, `tell me who/what`) so read-only questions never turn into `UNLINKED NOTES`, and omitted pure `user_model_only` observations from Visualiser `UNLINKED NOTES` clutter.

#### D. Interactive Visualiser, User Model Dossier & UI Fixes (`core/graph.py`, `frontend/`)
- **Live Memory Visualiser (`core/graph.py`, `Visualiser.jsx`, `Tutorial.jsx`):** Built constellation layout (`Episode`, `Waiting`, `User Model / Core Fact`, `Note`), cluster drag-select & move, group merge, candidate promote, ripple-impact modal, and interactive tutorial walkthrough.
- **User Model Dossier UI (`MemoryBrowser.jsx`, `services/api.js`, `App.css`):** Upgraded Tab 3 (`User Model`) with editable `Identity` bar, 4-quadrant structured view (`Goals`, `Relationships`, `Interests`, `Global Rules`), `Emerging Patterns` confirm/dismiss chips, and `Consolidate Now`.
- **Chat Ambiguity Chip Fix (`Chat.jsx`):** Stopped showing `"Saved to <pending_episode>"` during `ambiguous` confirmation turns; chips update cleanly after `Yes, Link` / `No, Keep Separate` or show `"Saved to User Model"` for direct identity updates.
- **Multi-Provider Support:** Added **Gemini Flash** provider discovery & selection alongside **Groq** (`Fast` / `Qwen 27B` / `Deep`) and **Ollama** GPU models.

---

### 2. Verification Suites (All Passing)

```powershell
python -m tests.test_user_model
python -m tests.test_local_vnext
python -m tests.test_context_and_supersession
python -m tests.test_retrieval
python -m tests.test_llm_and_linking_fixes
python -m tests.test_100_obs_suite

# Frontend build + lint
npm --prefix frontend run build
npx --prefix frontend oxlint frontend/src/components/Chat.jsx frontend/src/components/MemoryBrowser.jsx frontend/src/components/Visualiser.jsx frontend/src/services/api.js
```

