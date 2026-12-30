import os
import sys
from contextlib import asynccontextmanager
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

# Ensure Windows consoles running under cp1252 never crash on Unicode LLM output
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
import asyncio
import json
import struct
import threading
import time
import httpx
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from core.processor import process_input, confirm_ambiguous_match
from core.episode import merge_episodes, move_observation_to_episode, split_episode
from core.candidate import prune_stale_candidates
from core.graph import (
    build_memory_graph,
    compute_observation_impact,
    detach_observation,
    flush_candidate,
    flush_episode,
    merge_groups,
    move_observation_to_group,
    promote_candidate_by_id,
)
from core.registry import register_alias
from core.retrieval import (
    prepare_query,
    retrieve_context,
    format_retrieved_context_for_prompt,
    retrieve_relevant_episodes,
    retrieve_relevant_observations,
    wants_history_context,
)
from core.security import has_sensitive_data
from core.stable_memory import (
    forget_stable_memory,
    get_core_dossier_text,
    get_stable_memory_stats,
    get_user_model,
    list_stable_memory,
    patch_user_model,
    pin_stable_memory,
    remove_stable_memory_for_obs,
    retrieve_stable_memory,
)
from core.user_consolidator import consolidate_user_model, schedule_user_model_consolidation
from core.embeddings import (
    get_embedding_model,
    _ensure_vector_store_loaded,
    remove_observation_vector,
    reset_in_memory_vectors,
)
from llm.client import get_groq_client
from llm.extractor import (
    DEFAULT_GEMINI_MODEL,
    GEMINI_API_BASE,
    MODEL_PRESETS,
    OLLAMA_HOST,
    get_gemini_api_key,
    is_ollama_model_loaded_in_gpu,
    list_gemini_models,
    list_ollama_models,
    load_ollama_model_to_gpu,
)
from storage.db import (
    load_all_episodes,
    load_all_observations,
    load_all_candidates,
    load_decision_logbook,
    load_query_timings,
    delete_observation,
    clear_all_memory,
    clear_query_timings,
)
from voice import (
    VoiceConfig,
    DeepgramLiveClient,
    SentenceChunker,
    stream_deepgram_tts_pcm,
    clean_spoken_chunk,
    extract_wake_command,
    is_hallucination,
    is_echo_bleed,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Pre-warm dense embedding model & vector sidecar store at startup (eliminates first-query cold start)
    get_embedding_model()
    _ensure_vector_store_loaded()
    yield


app=FastAPI(
    title="JAMES API",
    description="API for the JAMES Persistent Adaptive Assistant",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class ChatRequest(BaseModel):
    message: str
    conversation: list = []
    model_tier: str = "fast"
    llm_provider: str = "groq"
    ollama_model: str = ""
    gemini_model: str = ""


class LoadOllamaRequest(BaseModel):
    model: str

class RetrieveRequest(BaseModel):
    query: str
    conversation: list = []
    top_k_episodes: int = 3
    top_k_observations: int = 4

@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "service": "JAMES API"
    }

@app.get("/models")
def get_models():
    return list(MODEL_PRESETS.values())


@app.get("/ollama/models")
def get_ollama_models():
    return list_ollama_models()


@app.get("/gemini/models")
def get_gemini_models(refresh: bool = False):
    return list_gemini_models(force_refresh=refresh)


@app.post("/ollama/load")
def load_ollama_model_endpoint(request: LoadOllamaRequest):
    try:
        return load_ollama_model_to_gpu(request.model)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.post("/chat")
def chat(request: ChatRequest):
    if has_sensitive_data(request.message):
        raise HTTPException(
            status_code=400,
            detail="Rejected: message appears to contain sensitive credentials, API keys, or ID/card numbers.",
        )
    provider = (request.llm_provider or "groq").strip().lower()
    if provider == "ollama":
        gpu_ok, info = is_ollama_model_loaded_in_gpu(request.ollama_model)
        if not gpu_ok:
            raise HTTPException(
                status_code=400,
                detail=info.get("error") or "Select and load an Ollama model into GPU first.",
            )
    elif provider == "gemini" and not get_gemini_api_key():
        raise HTTPException(
            status_code=400,
            detail="GEMINI_API_KEY is not set in .env. Add a free Google AI Studio key to use Gemini Flash.",
        )
    result = process_input(
        request.message,
        conversation=request.conversation,
        model_tier=request.model_tier,
        llm_provider=provider,
        ollama_model=request.ollama_model,
        gemini_model=request.gemini_model,
        skip_ollama_gpu_check=(provider == "ollama"),
    )
    try:
        schedule_user_model_consolidation(
            dirty_threshold=4,
            use_llm=True,
            model_tier=request.model_tier,
            llm_provider=provider,
        )
    except Exception:
        pass
    return result

@app.get("/retrieve")
def get_retrieve(q: str):
    return retrieve_context(query_or_message=q, include_history=wants_history_context(q))

@app.post("/retrieve")
def post_retrieve(request: RetrieveRequest):
    return retrieve_context(
        query_or_message=request.query,
        conversation=request.conversation,
        top_k_episodes=request.top_k_episodes,
        top_k_observations=request.top_k_observations,
        include_history=wants_history_context(request.query, conversation=request.conversation),
    )

@app.get("/episodes")
def get_episodes():
    return load_all_episodes()

@app.get("/episodes/{episode_id}")
def get_episode(episode_id: str):
    episodes = load_all_episodes()

    for episode in episodes:
        if episode.get("episode_id") == episode_id:
            return episode

    raise HTTPException(
        status_code=404,
        detail=f"Episode '{episode_id}' not found"
    )

@app.get("/episodes/{episode_id}/observations")
def get_episode_observations(episode_id: str):
    episodes = load_all_episodes()

    episode = next(
        (
            episode
            for episode in episodes
            if episode.get("episode_id") == episode_id
        ),
        None
    )

    if episode is None:
        raise HTTPException(
            status_code=404,
            detail=f"Episode '{episode_id}' not found"
        )

    observation_ids = set(
        episode.get("related_observations", [])
    )
    observations = load_all_observations()
    return [
        observation
        for observation in observations
        if observation.get("id") in observation_ids
    ]

@app.get("/candidates")
def get_candidates():
    return load_all_candidates()


class ConfirmEpisodeRequest(BaseModel):
    obs_id: str
    episode_id: Optional[str] = None
    candidate_id: Optional[str] = None


class MergeEpisodesRequest(BaseModel):
    target_episode_id: str
    source_episode_id: str


class SplitEpisodeRequest(BaseModel):
    episode_id: str
    obs_ids: list[str]
    new_title: str = ""


class MoveObservationRequest(BaseModel):
    obs_id: str
    target_episode_id: str


class PinStableMemoryRequest(BaseModel):
    text: str
    category: str = "fact"
    entities: list[str] = []
    attribute: str = ""
    relation_type: str = ""


class UserModelPatchRequest(BaseModel):
    identity: Optional[dict] = None
    upsert_goals: list[dict] = []
    upsert_interests: list[dict] = []
    upsert_relationships: list[dict] = []
    upsert_rules: list[dict] = []
    delete_ids: list[str] = []
    approve_hypothesis_ids: list[str] = []
    dismiss_hypothesis_ids: list[str] = []


class ConsolidateUserModelRequest(BaseModel):
    use_llm: bool = False
    model_tier: str = "fast"
    llm_provider: str = "groq"
    purge_legacy_project_chatter: bool = True


class RegisterAliasRequest(BaseModel):
    alias: str
    canonical: str


@app.post("/episodes/confirm")
def confirm_episode(request: ConfirmEpisodeRequest):
    try:
        return confirm_ambiguous_match(
            obs_id=request.obs_id,
            target_episode_id=request.episode_id,
            target_candidate_id=request.candidate_id,
        )
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))


@app.post("/episodes/merge")
def merge_episodes_endpoint(request: MergeEpisodesRequest):
    merged = merge_episodes(request.target_episode_id, request.source_episode_id)
    if merged is None:
        raise HTTPException(
            status_code=404,
            detail="One or both episode IDs were not found or were identical"
        )
    return merged


@app.post("/episodes/split")
def split_episode_endpoint(request: SplitEpisodeRequest):
    try:
        return split_episode(request.episode_id, request.obs_ids, new_title=request.new_title)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.post("/episodes/move")
def move_observation_endpoint(request: MoveObservationRequest):
    try:
        return move_observation_to_episode(request.obs_id, request.target_episode_id)
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))


@app.delete("/observations/{obs_id}")
def delete_observation_endpoint(obs_id: str):
    deleted = delete_observation(obs_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Observation '{obs_id}' not found")
    remove_stable_memory_for_obs(obs_id)
    remove_observation_vector(obs_id)
    return {"status": "deleted", "obs_id": obs_id}


@app.get("/graph")
def get_memory_graph_endpoint(
    include_superseded: bool = True,
    include_stable_history: bool = False,
):
    return build_memory_graph(
        include_superseded=include_superseded,
        include_stable_history=include_stable_history,
    )


@app.get("/observations/{obs_id}/impact")
def get_observation_impact_endpoint(obs_id: str):
    return compute_observation_impact(obs_id)


@app.post("/observations/{obs_id}/detach")
def detach_observation_endpoint(obs_id: str):
    try:
        return detach_observation(obs_id)
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))


class MoveObservationGroupRequest(BaseModel):
    obs_id: str
    target_id: str


class MergeGroupsRequest(BaseModel):
    source_id: str
    target_id: str


@app.post("/graph/move-observation")
def move_observation_group_endpoint(request: MoveObservationGroupRequest):
    try:
        return move_observation_to_group(request.obs_id, request.target_id)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.post("/graph/merge-groups")
def merge_groups_endpoint(request: MergeGroupsRequest):
    try:
        return merge_groups(request.source_id, request.target_id)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.post("/candidates/{candidate_id}/promote")
def promote_candidate_endpoint(candidate_id: str):
    try:
        return promote_candidate_by_id(candidate_id)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.delete("/candidates/{candidate_id}")
def delete_candidate_endpoint(candidate_id: str, delete_observations: bool = False):
    try:
        return flush_candidate(candidate_id, delete_observations=delete_observations)
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))


@app.delete("/episodes/{episode_id}")
def delete_episode_endpoint(episode_id: str, delete_observations: bool = False):
    try:
        return flush_episode(episode_id, delete_observations=delete_observations)
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))


@app.get("/stable-memory")
def get_stable_memory_endpoint(include_history: bool = False):
    items = list_stable_memory(include_inactive=include_history)
    return {
        "count": len(items),
        "stats": get_stable_memory_stats(),
        "items": items,
    }


@app.post("/stable-memory/pin")
def pin_stable_memory_endpoint(request: PinStableMemoryRequest):
    try:
        return pin_stable_memory(
            text=request.text,
            category=request.category,
            entities=request.entities,
            attribute=request.attribute,
            relation_type=request.relation_type,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.delete("/stable-memory/{item_id}")
def delete_stable_memory_endpoint(item_id: str):
    if not forget_stable_memory(item_id):
        raise HTTPException(status_code=404, detail=f"Stable memory item '{item_id}' not found")
    return {"status": "deleted", "item_id": item_id}


@app.get("/user-model")
def get_user_model_endpoint():
    return get_user_model()


@app.patch("/user-model")
def patch_user_model_endpoint(request: UserModelPatchRequest):
    try:
        return patch_user_model(request.model_dump(exclude_none=True))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.post("/user-model/consolidate")
def consolidate_user_model_endpoint(request: ConsolidateUserModelRequest = ConsolidateUserModelRequest()):
    return consolidate_user_model(
        use_llm=request.use_llm,
        model_tier=request.model_tier,
        llm_provider=request.llm_provider,
        purge_legacy_project_chatter=request.purge_legacy_project_chatter,
    )


@app.post("/aliases")
def register_alias_endpoint(request: RegisterAliasRequest):
    try:
        return {"aliases": register_alias(request.alias, request.canonical)}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.post("/candidates/prune")
def prune_candidates_endpoint(max_age_days: int = 14):
    removed = prune_stale_candidates(max_age_days=max_age_days)
    return {"removed": removed}


@app.get("/logbook")
def get_decision_logbook(limit: Optional[int] = None, obs_id: Optional[str] = None):
    entries = load_decision_logbook(limit=limit)
    if obs_id:
        entries = [e for e in entries if e.get("obs_id") == obs_id]
    return entries


@app.get("/timings")
def get_query_timings(limit: Optional[int] = 50):
    return load_query_timings(limit=limit)


@app.post("/timings/clear")
def clear_timings_endpoint():
    clear_query_timings()
    return {"status": "cleared", "message": "All query timings reset."}


@app.post("/memory/clear")
def clear_memory_endpoint():
    clear_all_memory()
    reset_in_memory_vectors()
    return {"status": "cleared", "message": "All memory layers and ID counters reset to zero."}

_VOICE_SYSTEM_PROMPT = (
    "You are JAMES, a helpful voice-interactive AI assistant. "
    "Reply in concise, natural spoken sentences suitable for text-to-speech. "
    "Treat Memory context and prior user statements as your only factual evidence; "
    "if memory does not state a requested past value or reason, say so instead of guessing. "
    "Do not use Markdown, code blocks, bullet lists, or emojis."
)


class VoiceSession:
    def __init__(self, websocket: WebSocket, cfg: VoiceConfig):
        self.ws = websocket
        self.cfg = cfg
        self.event_queue: asyncio.Queue = asyncio.Queue()
        self.outbound_queue: asyncio.Queue = asyncio.Queue()
        self.dg_client = DeepgramLiveClient(self.event_queue, cfg)

        self.state: str = "wake_listening"
        self.turn_id: int = 0
        self.conversation_history: list = []
        self.model_tier: str = "fast"
        self.llm_provider: str = "groq"
        self.ollama_model: str = ""
        self.gemini_model: str = ""
        self.current_spoken_text: str = ""

        self._turn_buffer: list[str] = []
        self._last_confidence: float = 1.0
        self._commit_hold_task: asyncio.Task | None = None
        self._wait_timeout_task: asyncio.Task | None = None
        self._llm_task: asyncio.Task | None = None
        self._tts_task: asyncio.Task | None = None
        self._stream_cancel_event: threading.Event | None = None
        self._tts_http_client: httpx.AsyncClient | None = None
        self._sentence_queue: asyncio.Queue = asyncio.Queue(maxsize=3)
        self._closed: bool = False

    def _emit_json(self, payload: dict) -> None:
        if not self._closed:
            self.outbound_queue.put_nowait(("text", json.dumps(payload)))

    def _emit_audio(self, turn_id: int, sentence_idx: int, pcm_bytes: bytes) -> None:
        if not self._closed and pcm_bytes:
            header = struct.pack("<II", turn_id, sentence_idx)
            self.outbound_queue.put_nowait(("bytes", header + pcm_bytes))

    def _set_state(self, new_state: str) -> None:
        if self.state != new_state:
            print(f"[voice] State: {self.state} -> {new_state} (turn={self.turn_id})")
        self.state = new_state
        self._emit_json({"type": "state", "state": new_state, "turn_id": self.turn_id})

    def _cancel_timer(self, task: asyncio.Task | None) -> None:
        if task is not None and not task.done():
            task.cancel()

    async def _cancel_turn_tasks(self) -> None:
        self._cancel_timer(self._commit_hold_task)
        self._commit_hold_task = None
        self._cancel_timer(self._wait_timeout_task)
        self._wait_timeout_task = None

        if self._stream_cancel_event is not None:
            self._stream_cancel_event.set()
            self._stream_cancel_event = None
        for task in (self._llm_task, self._tts_task):
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    pass
        self._llm_task = None
        self._tts_task = None
        self._sentence_queue = asyncio.Queue(maxsize=3)

    def _schedule_wait_timeout(self, delay_s: float) -> None:
        self._cancel_timer(self._wait_timeout_task)
        expected_turn = self.turn_id

        async def _timeout():
            try:
                await asyncio.sleep(delay_s)
                await self.event_queue.put({
                    "type": "wait_timeout",
                    "turn_id": expected_turn,
                })
            except asyncio.CancelledError:
                pass

        self._wait_timeout_task = asyncio.create_task(_timeout())

    def _append_merged_transcript(self, text: str) -> None:
        chunk = (text or "").strip()
        if not chunk:
            return
        if not self._turn_buffer:
            self._turn_buffer.append(chunk)
            return
        prev_words = " ".join(self._turn_buffer).split()
        new_words = chunk.split()
        max_overlap = min(len(prev_words), len(new_words), 6)
        overlap = 0
        for k in range(max_overlap, 0, -1):
            if [w.lower().strip(".,!?") for w in prev_words[-k:]] == [
                w.lower().strip(".,!?") for w in new_words[:k]
            ]:
                overlap = k
                break
        remainder = " ".join(new_words[overlap:]).strip()
        if remainder:
            self._turn_buffer.append(remainder)

    def _schedule_commit_hold(self, text: str, force_extend: bool = False) -> None:
        self._cancel_timer(self._commit_hold_task)
        trimmed = text.rstrip().lower()
        needs_extend = force_extend or (
            trimmed.endswith(",")
            or any(trimmed.endswith(f" {w}") or trimmed == w for w in ("and", "but", "so", "um", "uh"))
        )
        hold_ms = self.cfg.commit_hold_extend_ms if needs_extend else self.cfg.commit_hold_ms
        expected_turn = self.turn_id

        async def _hold():
            try:
                await asyncio.sleep(hold_ms / 1000.0)
                await self.event_queue.put({
                    "type": "commit_hold_expired",
                    "turn_id": expected_turn,
                })
            except asyncio.CancelledError:
                pass

        self._commit_hold_task = asyncio.create_task(_hold())

    async def run(self) -> None:
        await self.dg_client.start()
        self._emit_json({
            "type": "tts_format",
            "encoding": self.cfg.tts_encoding,
            "sample_rate": self.cfg.tts_sample_rate,
            "channels": 1,
        })
        if not os.getenv("DEEPGRAM_API_KEY") and not os.getenv("GROQ_API_KEY"):
            self._emit_json({
                "type": "error",
                "message": "Missing DEEPGRAM_API_KEY and GROQ_API_KEY in .env.",
            })
        self._emit_json({"type": "state", "state": self.state, "turn_id": self.turn_id})

        writer = asyncio.create_task(self._ws_writer())
        receiver = asyncio.create_task(self._ws_receiver())
        manager = asyncio.create_task(self._turn_manager())

        done, pending = await asyncio.wait(
            {writer, receiver, manager},
            return_when=asyncio.FIRST_COMPLETED,
        )
        self._closed = True
        for task in pending:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        await self._cancel_turn_tasks()
        await self.dg_client.stop()
        if self._tts_http_client is not None:
            await self._tts_http_client.aclose()
            self._tts_http_client = None

    async def _ws_writer(self) -> None:
        while True:
            kind, data = await self.outbound_queue.get()
            try:
                if kind == "text":
                    await self.ws.send_text(data)
                else:
                    await self.ws.send_bytes(data)
            except (WebSocketDisconnect, RuntimeError):
                break

    async def _ws_receiver(self) -> None:
        try:
            while True:
                message = await self.ws.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                if message.get("text") is not None:
                    try:
                        data = json.loads(message["text"])
                        await self.event_queue.put(data)
                    except json.JSONDecodeError:
                        continue
                elif message.get("bytes"):
                    self.dg_client.send_pcm(message["bytes"])
        except WebSocketDisconnect:
            pass
        finally:
            await self.event_queue.put({"type": "ws_closed"})

    async def _turn_manager(self) -> None:
        while True:
            ev = await self.event_queue.get()
            ev_type = ev.get("type")

            if ev_type == "ws_closed":
                break

            if ev_type == "dg_error":
                self._emit_json({"type": "error", "message": ev.get("message", "Deepgram error")})
                continue

            if ev_type == "config":
                if isinstance(ev.get("conversation"), list):
                    self.conversation_history = ev["conversation"]
                if isinstance(ev.get("model_tier"), str):
                    self.model_tier = ev["model_tier"]
                if isinstance(ev.get("llm_provider"), str):
                    self.llm_provider = ev["llm_provider"].strip().lower() or "groq"
                if isinstance(ev.get("ollama_model"), str):
                    self.ollama_model = ev["ollama_model"].strip()
                if isinstance(ev.get("gemini_model"), str):
                    self.gemini_model = ev["gemini_model"].strip()
                req_mode = ev.get("mode")
                if req_mode == "active":
                    await self._cancel_turn_tasks()
                    self.turn_id += 1
                    self.current_spoken_text = ""
                    self._turn_buffer.clear()
                    self._emit_json({
                        "type": "tts_format",
                        "encoding": self.cfg.tts_encoding,
                        "sample_rate": self.cfg.tts_sample_rate,
                        "channels": 1,
                    })
                    self._set_state("listening")
                    self._schedule_wait_timeout(self.cfg.followup_wait_s)
                elif req_mode == "wake":
                    await self._cancel_turn_tasks()
                    self.turn_id += 1
                    self.current_spoken_text = ""
                    self._turn_buffer.clear()
                    self._emit_json({
                        "type": "tts_format",
                        "encoding": self.cfg.tts_encoding,
                        "sample_rate": self.cfg.tts_sample_rate,
                        "channels": 1,
                    })
                    self._set_state("wake_listening")
                continue

            if ev_type in ("activate", "start_active"):
                await self._cancel_turn_tasks()
                self.turn_id += 1
                self._turn_buffer.clear()
                self._set_state("listening")
                self._schedule_wait_timeout(self.cfg.followup_wait_s)
                continue

            if ev_type in ("start", "cancel_to_wake", "stop"):
                await self._cancel_turn_tasks()
                self.turn_id += 1
                self.current_spoken_text = ""
                self._turn_buffer.clear()
                self._set_state("wake_listening")
                continue

            if ev_type == "playback_ended":
                if ev.get("turn_id") != self.turn_id:
                    continue
                if self.state == "speaking":
                    self.current_spoken_text = ""
                    self._turn_buffer.clear()
                    self._set_state("listening")
                    self._schedule_wait_timeout(self.cfg.followup_wait_s)
                continue

            if ev_type == "wait_timeout":
                if ev.get("turn_id") != self.turn_id:
                    continue
                if self.state == "listening" and not self._turn_buffer:
                    self._set_state("wake_listening")
                continue

            if ev_type == "dg_interim":
                text = ev.get("text", "")
                if self.state == "speaking":
                    if not is_echo_bleed(text, self.current_spoken_text):
                        await self._trigger_barge_in(seed_final=None)
                        self._emit_json({
                            "type": "partial_transcript",
                            "text": text,
                            "turn_id": self.turn_id,
                        })
                elif self.state in ("wake_listening", "listening"):
                    self._cancel_timer(self._wait_timeout_task)
                    if text.strip():
                        self._cancel_timer(self._commit_hold_task)
                    preview = " ".join(self._turn_buffer + [text]).strip()
                    if preview:
                        self._emit_json({
                            "type": "partial_transcript",
                            "text": preview,
                            "turn_id": self.turn_id,
                        })
                continue

            if ev_type == "dg_final":
                text = ev.get("text", "")
                conf = float(ev.get("confidence", 1.0))
                speech_final = bool(ev.get("speech_final"))

                if self.state == "speaking":
                    if text and not is_echo_bleed(text, self.current_spoken_text):
                        await self._trigger_barge_in(seed_final=text)
                        self._last_confidence = conf
                        if speech_final:
                            self._schedule_commit_hold(" ".join(self._turn_buffer))
                    continue

                if self.state in ("wake_listening", "listening"):
                    self._cancel_timer(self._wait_timeout_task)
                    self._cancel_timer(self._commit_hold_task)
                    if text:
                        self._append_merged_transcript(text)
                        self._last_confidence = conf
                        self._emit_json({
                            "type": "partial_transcript",
                            "text": " ".join(self._turn_buffer),
                            "turn_id": self.turn_id,
                        })

                    if self.state == "wake_listening" and self._turn_buffer:
                        buf_text = " ".join(self._turn_buffer).strip()
                        matched, has_cmd, _ = extract_wake_command(buf_text, confidence=conf)
                        if matched and not has_cmd:
                            print(f'[voice.wake] raw="{buf_text}" conf={conf:.2f} matched=True (early wake -> listening)')
                            self._turn_buffer.clear()
                            self.turn_id += 1
                            self._set_state("listening")
                            self._schedule_wait_timeout(self.cfg.wake_initial_speech_wait_s)
                            continue
                        if speech_final:
                            if not matched:
                                print(f'[voice.wake] raw="{buf_text}" conf={conf:.2f} matched=False (buffer cleared)')
                                self._turn_buffer.clear()
                                continue
                            self._schedule_commit_hold(buf_text)
                            continue

                    if self._turn_buffer:
                        if speech_final:
                            self._schedule_commit_hold(" ".join(self._turn_buffer))
                        else:
                            self._schedule_commit_hold(" ".join(self._turn_buffer), force_extend=True)
                continue

            if ev_type in ("dg_utterance_end", "commit_hold_expired"):
                if ev_type == "commit_hold_expired" and ev.get("turn_id") != self.turn_id:
                    continue
                if self.state in ("wake_listening", "listening") and self._turn_buffer:
                    await self._commit_buffered_utterance()
                continue

    async def _trigger_barge_in(self, seed_final: str | None) -> None:
        print(f"[voice] Barge-in detected on turn={self.turn_id}")
        self._emit_json({"type": "turn_cancelled", "turn_id": self.turn_id})
        await self._cancel_turn_tasks()
        self.turn_id += 1
        self.current_spoken_text = ""
        self._turn_buffer = [seed_final] if seed_final else []
        self._set_state("listening")

    async def _commit_buffered_utterance(self) -> None:
        self._cancel_timer(self._commit_hold_task)
        self._commit_hold_task = None
        full_text = " ".join(self._turn_buffer).strip()
        self._turn_buffer.clear()
        conf = self._last_confidence

        in_followup = self.state == "listening"
        if is_hallucination(full_text, confidence=conf, in_followup=in_followup):
            if in_followup:
                self._schedule_wait_timeout(self.cfg.followup_wait_s)
            return

        if self.state == "wake_listening":
            matched, has_cmd, cmd = extract_wake_command(full_text, confidence=conf)
            print(f'[voice.wake] raw="{full_text}" conf={conf:.2f} matched={matched}')
            if not matched:
                return
            if not has_cmd:
                self.turn_id += 1
                self._set_state("listening")
                self._schedule_wait_timeout(self.cfg.wake_initial_speech_wait_s)
                return
            command = cmd
        else:
            command = full_text

        if len(command) < self.cfg.min_command_chars:
            return

        self.turn_id += 1
        tid = self.turn_id
        self._emit_json({"type": "transcript", "text": command, "turn_id": tid})
        self._set_state("thinking")
        self.current_spoken_text = ""
        self._sentence_queue = asyncio.Queue(maxsize=3)
        self._llm_task = asyncio.create_task(self._run_llm_turn(tid, command))
        self._tts_task = asyncio.create_task(self._run_tts_turn(tid, self._sentence_queue))

    async def _put_sentence(self, tid: int, item: str | None) -> bool:
        """Queue a sentence for TTS without deadlocking if the TTS task exited or barge-in occurred."""
        if tid != self.turn_id or self._closed:
            return False
        if self._tts_task is not None and self._tts_task.done():
            return False
        try:
            await asyncio.wait_for(self._sentence_queue.put(item), timeout=5.0)
            return True
        except asyncio.TimeoutError:
            return False

    async def _run_llm_turn(self, tid: int, command: str) -> None:
        full_reply = ""
        completed = False
        retrieved = None
        history_snapshot = list(self.conversation_history)
        cancel_event = threading.Event()
        self._stream_cancel_event = cancel_event

        if has_sensitive_data(command):
            msg = "I blocked that message because it looks like it contains credentials, keys, or a payment card number."
            self._emit_json({"type": "response", "turn_id": tid, "text": msg, "spoken_text": msg})
            await self._put_sentence(tid, msg)
            await self._put_sentence(tid, None)
            return

        try:
            def _fetch_context():
                pq = prepare_query(command, conversation=history_snapshot)
                history_mode = wants_history_context(command, conversation=history_snapshot)
                ret = retrieve_context(
                    command,
                    conversation=history_snapshot,
                    prepared_query=pq,
                    include_history=history_mode,
                )
                boost_eps = {
                    str(e.get("episode_id"))
                    for e in (ret or [])
                    if e.get("episode_id") and e.get("episode_id") != "standalone"
                }
                boost_obs = {
                    str(o.get("id"))
                    for e in (ret or [])
                    for o in (e.get("observations") or [])
                    if o.get("id")
                }
                stable = retrieve_stable_memory(
                    query_tokens=pq.get("tokens", set()),
                    query_vec=pq.get("vector"),
                    top_k=6,
                    include_history=history_mode,
                    boost_episode_ids=boost_eps,
                    boost_obs_ids=boost_obs,
                )
                return ret, stable, history_mode

            retrieved, stable_matches, history_mode = await asyncio.to_thread(_fetch_context)
            formatted_retrieval = format_retrieved_context_for_prompt(
                retrieved,
                include_history=history_mode,
                stable_items=stable_matches,
                core_dossier=get_core_dossier_text(),
            )
            preset = MODEL_PRESETS.get(self.model_tier, MODEL_PRESETS["fast"])
            model_name = preset["model"]

            context_block = f"Memory context:\n{formatted_retrieval}\n\n" if formatted_retrieval and formatted_retrieval != "None" else ""
            messages = [{"role": "system", "content": _VOICE_SYSTEM_PROMPT}]
            for turn in history_snapshot[-6:]:
                if isinstance(turn, dict) and turn.get("role") in ("user", "assistant"):
                    messages.append({"role": turn["role"], "content": str(turn.get("content", ""))})
            messages.append({"role": "user", "content": f"{context_block}User: {command}"})

            loop = asyncio.get_running_loop()
            token_queue: asyncio.Queue[str | None] = asyncio.Queue()

            def _stream_llm():
                try:
                    if self.llm_provider == "ollama":
                        gpu_ok, info = is_ollama_model_loaded_in_gpu(self.ollama_model)
                        if not gpu_ok:
                            raise RuntimeError(info.get("error") or "Ollama model not loaded in GPU.")
                        with httpx.Client(timeout=120.0) as client:
                            with client.stream(
                                "POST",
                                f"{OLLAMA_HOST}/api/chat",
                                json={
                                    "model": self.ollama_model,
                                    "messages": messages,
                                    "stream": True,
                                    "keep_alive": "15m",
                                    "options": {"temperature": 0.3},
                                },
                            ) as resp:
                                resp.raise_for_status()
                                for line in resp.iter_lines():
                                    if cancel_event.is_set():
                                        break
                                    if not line:
                                        continue
                                    data = json.loads(line)
                                    delta = (data.get("message") or {}).get("content")
                                    if delta:
                                        loop.call_soon_threadsafe(token_queue.put_nowait, delta)
                    elif self.llm_provider == "gemini":
                        api_key = get_gemini_api_key()
                        if not api_key:
                            raise RuntimeError("GEMINI_API_KEY is not set in .env.")
                        g_model = (self.gemini_model or DEFAULT_GEMINI_MODEL).removeprefix("models/").strip()
                        gem_contents = []
                        for m in messages[1:]:
                            role = "model" if m["role"] == "assistant" else "user"
                            gem_contents.append({"role": role, "parts": [{"text": m["content"]}]})
                        gem_body = {
                            "systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
                            "contents": gem_contents,
                            "generationConfig": {"temperature": 0.3},
                        }
                        with httpx.Client(timeout=45.0) as client:
                            with client.stream(
                                "POST",
                                f"{GEMINI_API_BASE}/models/{g_model}:streamGenerateContent",
                                params={"alt": "sse"},
                                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                                json=gem_body,
                            ) as resp:
                                resp.raise_for_status()
                                for line in resp.iter_lines():
                                    if cancel_event.is_set():
                                        break
                                    if not line or not line.startswith("data:"):
                                        continue
                                    payload = line[5:].strip()
                                    if not payload:
                                        continue
                                    chunk = json.loads(payload)
                                    cands = chunk.get("candidates") or []
                                    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                                    for p in parts:
                                        if isinstance(p, dict) and not p.get("thought") and p.get("text"):
                                            loop.call_soon_threadsafe(token_queue.put_nowait, str(p["text"]))
                    else:
                        gclient = get_groq_client()
                        groq_kwargs = {
                            "model": model_name,
                            "messages": messages,
                            "temperature": 0.3,
                            "stream": True,
                        }
                        if preset.get("reasoning_effort") and "gpt-oss" in model_name:
                            groq_kwargs["reasoning_effort"] = preset["reasoning_effort"]
                        stream = gclient.chat.completions.create(**groq_kwargs)
                        for chunk in stream:
                            if cancel_event.is_set():
                                break
                            delta = chunk.choices[0].delta.content if chunk.choices else None
                            if delta:
                                loop.call_soon_threadsafe(token_queue.put_nowait, delta)
                finally:
                    loop.call_soon_threadsafe(token_queue.put_nowait, None)

            groq_future = asyncio.to_thread(_stream_llm)
            stream_task = asyncio.create_task(groq_future)
            chunker = SentenceChunker()

            while True:
                token = await token_queue.get()
                if token is None:
                    break
                full_reply += token
                for sentence in chunker.feed(token):
                    self.current_spoken_text = (self.current_spoken_text + " " + sentence).strip()
                    if self.state == "thinking" and tid == self.turn_id:
                        self._set_state("speaking")
                    if not await self._put_sentence(tid, sentence):
                        cancel_event.set()
                        break
                if cancel_event.is_set():
                    break

            if not cancel_event.is_set():
                remainder = chunker.flush()
                if remainder:
                    self.current_spoken_text = (self.current_spoken_text + " " + remainder).strip()
                    if self.state == "thinking" and tid == self.turn_id:
                        self._set_state("speaking")
                    await self._put_sentence(tid, remainder)

            await stream_task
            await self._put_sentence(tid, None)

            if tid == self.turn_id and not cancel_event.is_set():
                final_text = full_reply.strip() or "I'm ready."
                self.conversation_history = history_snapshot + [
                    {"role": "user", "content": command},
                    {"role": "assistant", "content": final_text},
                ]
                self._emit_json({
                    "type": "response",
                    "turn_id": tid,
                    "text": final_text,
                    "spoken_text": clean_spoken_chunk(final_text),
                })
                completed = True

        except asyncio.CancelledError:
            cancel_event.set()
            raise
        except Exception as exc:
            cancel_event.set()
            print(f"[voice.llm] Error on turn={tid}: {exc}")
            self._emit_json({"type": "error", "message": f"LLM failed: {exc}"})
            await self._put_sentence(tid, None)
        finally:
            if self._stream_cancel_event is cancel_event:
                self._stream_cancel_event = None
            if completed and command:
                async def _ingest_and_emit():
                    try:
                        res = await asyncio.to_thread(
                            process_input,
                            command,
                            conversation=history_snapshot,
                            model_tier=self.model_tier,
                            llm_provider=self.llm_provider,
                            ollama_model=self.ollama_model,
                            gemini_model=self.gemini_model,
                            include_response=False,
                            skip_ollama_gpu_check=(self.llm_provider == "ollama"),
                            pre_retrieved=retrieved,
                        )
                        if res and self.ws:
                            self._emit_json({
                                "type": "memory_result",
                                "turn_id": tid,
                                "result": res,
                            })
                    except Exception as mem_exc:
                        print(f"[voice.memory] Error processing turn={tid}: {mem_exc}")

                asyncio.create_task(_ingest_and_emit())

    async def _run_tts_turn(self, tid: int, queue: asyncio.Queue) -> None:
        sentence_idx = 0
        if self._tts_http_client is None:
            self._tts_http_client = httpx.AsyncClient(timeout=20.0)
        try:
            while True:
                sentence = await queue.get()
                if sentence is None:
                    break
                async for pcm_chunk in stream_deepgram_tts_pcm(sentence, self.cfg, client=self._tts_http_client):
                    if tid != self.turn_id:
                        return
                    self._emit_audio(tid, sentence_idx, pcm_chunk)
                sentence_idx += 1

            if tid == self.turn_id:
                self._emit_json({"type": "tts_done", "turn_id": tid})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[voice.tts] Streaming error on turn={tid}: {exc}")
            if tid == self.turn_id:
                self._emit_json({"type": "tts_done", "turn_id": tid})


@app.websocket("/ws/voice")
async def voice_websocket(websocket: WebSocket):
    await websocket.accept()
    session = VoiceSession(websocket, VoiceConfig())
    try:
        await session.run()
    except WebSocketDisconnect:
        pass
