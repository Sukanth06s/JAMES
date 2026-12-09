import sys
from contextlib import asynccontextmanager
from typing import Optional

# Ensure Windows consoles running under cp1252 never crash on Unicode LLM output
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from core.processor import process_input, confirm_ambiguous_match
from core.episode import merge_episodes, move_observation_to_episode, split_episode
from core.candidate import prune_stale_candidates
from core.registry import register_alias
from core.retrieval import retrieve_context, retrieve_relevant_episodes, retrieve_relevant_observations
from core.security import has_sensitive_data
from core.stable_memory import (
    forget_stable_memory,
    list_stable_memory,
    pin_stable_memory,
    remove_stable_memory_for_obs,
)
from core.embeddings import (
    get_embedding_model,
    _ensure_vector_store_loaded,
    remove_observation_vector,
    reset_in_memory_vectors,
)
from llm.extractor import MODEL_PRESETS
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
    model_tier: str = "balanced"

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


@app.post("/chat")
def chat(request: ChatRequest):
    if has_sensitive_data(request.message):
        raise HTTPException(
            status_code=400,
            detail="Rejected: message appears to contain sensitive credentials, API keys, or ID/card numbers.",
        )
    result = process_input(
        request.message,
        conversation=request.conversation,
        model_tier=request.model_tier,
    )
    return result

@app.get("/retrieve")
def get_retrieve(q: str):
    return retrieve_context(query_or_message=q)

@app.post("/retrieve")
def post_retrieve(request: RetrieveRequest):
    return retrieve_context(
        query_or_message=request.query,
        conversation=request.conversation,
        top_k_episodes=request.top_k_episodes,
        top_k_observations=request.top_k_observations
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
    remove_stable_memory_for_obs(obs_id)
    if deleted:
        remove_observation_vector(obs_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Observation '{obs_id}' not found")
    return {"status": "deleted", "obs_id": obs_id}


@app.get("/stable-memory")
def get_stable_memory_endpoint():
    items = list_stable_memory(include_inactive=False)
    return {"count": len(items), "items": items}


@app.post("/stable-memory/pin")
def pin_stable_memory_endpoint(request: PinStableMemoryRequest):
    try:
        return pin_stable_memory(
            text=request.text,
            category=request.category,
            entities=request.entities,
            attribute=request.attribute,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.delete("/stable-memory/{item_id}")
def delete_stable_memory_endpoint(item_id: str):
    if not forget_stable_memory(item_id):
        raise HTTPException(status_code=404, detail=f"Stable memory item '{item_id}' not found")
    return {"status": "deleted", "item_id": item_id}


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
