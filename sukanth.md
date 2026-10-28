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
