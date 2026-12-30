# JAMES Original — Local Web App & Real-Time Voice (`main` branch)

> **Branch Role:** `main` is the standalone local JAMES implementation combining the Wave 1–3 memory engine + Dual-Horizon User Model, a FastAPI REST server, a React web UI (including interactive **Visualiser**, **User Model Dossier**, **Tutorial**, & **Command Palette**), multi-provider LLM switching (`Groq`, `Gemini Flash`, `Ollama`), and a full-duplex real-time streaming voice pipeline. Unlike `gemini-and-gpt` and `claude`, `main` does **not** expose an MCP server or Supabase multi-tenant auth.

---

## 1. Why This Implementation Exists

- **Direct Local Control:** Provides an immediate HTTP/REST + browser UI loop for testing memory formation, episode curation, decision logbooks, and query timings locally without external auth or MCP clients.
- **Real-Time Voice Interaction:** Integrates the `suraj-voice` streaming pipeline directly into `api.py` (`/ws/voice`) and `frontend/` so users can speak naturally with wake-word/VAD detection, barge-in support, and low-latency TTS playback backed by JAMES memory retrieval.

---

## 2. Branch-Specific Components & Endpoints

### 2.1 FastAPI Server ([api.py](api.py))
| Endpoint | Purpose |
| :--- | :--- |
| `GET /models`, `GET /ollama/models`, `POST /ollama/load`, `GET /gemini/models` | Lists available Groq presets, discovers/loads GPU Ollama models, and discovers Gemini Flash models |
| `POST /chat` | Guards input with `has_sensitive_data()`, runs `process_input()`, and schedules async User Model Sleep-Time consolidation |
| `GET` / `POST /retrieve` | Queries `retrieve_context()` directly for inspection/debugging |
| `GET /episodes`, `GET /episodes/{id}`, `GET /episodes/{id}/observations` | Inspects episodes and linked observations |
| `POST /episodes/confirm`, `POST /episodes/merge`, `POST /episodes/split`, `POST /episodes/move` | Full interactive episode curation |
| `DELETE /observations/{obs_id}` | Deletes an observation, its User Model/stable links, and its vector entry |
| `GET /graph`, `GET /observations/{obs_id}/impact`, `POST /observations/{obs_id}/detach` | Live Visualiser graph projection, ripple-impact preview, and note detaching |
| `POST /graph/move-observation`, `POST /graph/merge-groups`, `POST /candidates/{id}/promote`, `DELETE /candidates/{id}`, `DELETE /episodes/{id}` | Interactive Visualiser group move/merge, manual candidate promotion, and flush actions |
| `GET /user-model`, `PATCH /user-model`, `POST /user-model/consolidate` | Reads/edits structured User Model (Identity, Goals, Interests, Relationships, Rules, Hypotheses) and triggers Sleep-Time consolidation |
| `GET /stable-memory`, `POST /stable-memory/pin`, `DELETE /stable-memory/{id}` | Lists, pins, and forgets Stable User Memory / User Model items |
| `POST /aliases` | Registers canonical entity aliases via `register_alias()` |
| `GET /candidates`, `POST /candidates/prune` | Inspects and prunes stale candidates |
| `GET /logbook`, `GET /timings`, `POST /timings/clear`, `POST /memory/clear` | Audit logbook, latency breakdowns, and local memory reset |
| `WS /ws/voice` | Full-duplex streaming voice pipeline (`voice_websocket`) |

### 2.2 Streaming Voice Pipeline (`voice/`)
- **[voice/config.py](voice/config.py):** `VoiceConfig` dataclass & `.env` loading (`DEEPGRAM_API_KEY`, sample rates, VAD/chunk thresholds).
- **[voice/stt.py](voice/stt.py):** `DeepgramLiveClient` streaming Speech-to-Text over `websockets`.
- **[voice/vad.py](voice/vad.py):** Energy/frame-based Voice Activity Detection (`numpy`).
- **[voice/wake_word.py](voice/wake_word.py) & [voice/speech_format.py](voice/speech_format.py):** Wake-word extraction (`extract_wake_command`) and `sanitize_for_speech()` text cleanup for TTS.
- **[voice/tts.py](voice/tts.py):** `SentenceChunker`, `clean_spoken_chunk`, and `stream_deepgram_tts_pcm` over `httpx`.

### 2.3 React Frontend (`frontend/`)
- **[frontend/public/pcm-processor.js](frontend/public/pcm-processor.js):** `AudioWorklet` capturing raw 16-bit PCM mic frames.
- **[frontend/src/hooks/useVoiceChat.js](frontend/src/hooks/useVoiceChat.js):** WebSocket client hook managing mic streaming, TTS audio queue, and barge-in interruption.
- **[frontend/src/components/Chat.jsx](frontend/src/components/Chat.jsx) & [frontend/src/App.css](frontend/src/App.css):** Voice toggle/status controls, multi-provider switcher (`Groq` / `Gemini` / `Ollama`), reply memory attribution chips, and light/dark + optional Marvel aesthetic theming (`PixelTrees.jsx`, `PixelSpidey.jsx`, `CommandPalette.jsx`).
- **[frontend/src/components/Visualiser.jsx](frontend/src/components/Visualiser.jsx) & [frontend/src/components/Tutorial.jsx](frontend/src/components/Tutorial.jsx):** Interactive memory constellation map (`Episode`, `Waiting`, `User Model / Core Fact`, `Note`), cluster drag-select & move, group merge, flush/impact modals, and step-by-step interactive guide.
- **[frontend/src/components/MemoryBrowser.jsx](frontend/src/components/MemoryBrowser.jsx):** Day-grouped Episode timeline, Undo-buffered delete, Waiting Group inspection, and structured **User Model** dossier tab (Identity, Goals, Interests, Relationships, Global Rules, Emerging Patterns, Sleep-Time Consolidate button).

---

## 3. Recent Branch Changes (`main`)

1. **Wave 1–3 + Local REST Alignment (`58f68c8`):** Upgraded local `main` to parity with the Wave 1–3 engine (`core/stable_memory.py`, `core/attributes.py`, `core/registry.py`, `core/security.py`), `JAMES_MEMORY_PATH` support in `config.py`, and added REST endpoints for split/move/stable-memory/aliases/delete.
2. **Voice Pipeline Merge (`4a8f331`):** Merged `suraj-voice` (`c4160f1`) into `main`, resolving `api.py` imports so `/ws/voice` runs alongside all Wave 1–3 REST endpoints.
3. **Offline-First Local Embedding Cache (`4a8f331`):** Updated `core/embeddings.py` to cache `BAAI/bge-small-en-v1.5` in `.cache/fastembed` with `local_files_only=True` first and an `_EMBED_INIT_FAILED` single-attempt guard so server restarts never re-download or loop on Hub checks.
4. **Live Memory Snapshot & Explicit `"Enable Hey JAMES"` Wake-Word UI (`8b1aefd`):**
   - Updated `/ws/voice` in `api.py` and `useVoiceChat.js` to emit and handle `memory_result` so voice turns update Current Observation, Selected Episode, Retrieved Episodes, Signals, and Timings in real time.
   - Added the **Live Memory Snapshot** card in `QueryTimingsPanel.jsx` so Current Observation, Routed Episode/Candidate, and Retrieved Episodes appear directly in the Conversation sidebar (plus `entities` and `attribute` in `EpisodePanel.jsx`).
   - Replaced silent mic auto-start with an opt-in **Enable Hey JAMES** toggle button (`toggleRecognition`) and clear state indicator banner (`wake_listening` → `listening` → `thinking` → `speaking`) in `Chat.jsx`.
5. **Deepgram Endpointing & Turn-Commit Tuning (`2063bf0`):** Increased `dg_endpointing_ms` (`800ms`), `dg_utterance_end_ms` (`1800ms`), `commit_hold_ms` (`900ms`), and `commit_hold_extend_ms` (`1800ms`) in `voice/config.py`, enabled `punctuate=true` in `voice/stt.py`, cancelled pending commit-hold timers on `dg_interim` speech, added `1800ms` fallback hold on non-`speech_final` finals, and added overlap-safe transcript merging (`_append_merged_transcript`) in `api.py`.
6. **Online (Groq) / Offline (Ollama GPU) Switcher (`c8211cf`):** Added `GET /ollama/models` and `POST /ollama/load` in `api.py` + `llm/extractor.py` to query installed local Ollama models (`/api/tags`), verify GPU VRAM residency (`/api/ps` `size_vram > 0`), and gate prompting in `Chat.jsx`, `POST /chat`, and `/ws/voice` until a valid local model is loaded into GPU.
7. **LLM-Phase Hardening & Voice Extraction-Only Mode:** Updated `llm/prompts.py`, `llm/extractor.py`, and `core/processor.py` with bounded XML-delimited prompts, full Wave 1–3 schema, JSON repair + single retry, explicit `status="error"` on LLM failure, hybrid inquiry preservation (`contains_new_fact`), and `include_response=False` in `/ws/voice` background ingestion.
8. **Gemini Flash Provider, Visualiser Tab & Dark/Marvel UI Overhaul (`29fff56` – `972d28f`):**
   - Added Gemini Flash API provider + live model selector alongside Groq (`Fast 20B` / `Qwen 27B` / `Deep`) and local Ollama GPU models.
   - Built interactive Visualiser constellation tab (`core/graph.py` + `Visualiser.jsx` + `Tutorial.jsx`), unified single-header dark/cream themes, `Ctrl+K` command palette, cluster select-and-move, partial spec supersession, and clean multi-turn anaphora isolation.
9. **Dual-Horizon User Model & Sleep-Time Consolidation:**
   - Replaced leaky episode-backed `facts[]` promotion with strict project-vs-user isolation (`core/stable_memory.py`), structured `user_model` storage (`identity`, `long_term_goals`, `interests`, `relationships`, `global_rules`, `implicit_hypotheses`, `core_dossier_cache`), and non-blocking async Sleep-Time Consolidation (`core/user_consolidator.py` + `/user-model/*` endpoints + `MemoryBrowser.jsx` User Model dossier + `Chat.jsx` / `Visualiser.jsx` fixes).
