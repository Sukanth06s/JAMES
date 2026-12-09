import os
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
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from core.processor import process_input, confirm_ambiguous_match
from core.episode import merge_episodes
from core.candidate import prune_stale_candidates
from core.retrieval import retrieve_context, retrieve_relevant_episodes, retrieve_relevant_observations
from core.embeddings import get_embedding_model, _ensure_vector_store_loaded, reset_in_memory_vectors
from core.security import has_sensitive_data
from llm.extractor import MODEL_PRESETS
from storage.db import (
    load_all_episodes,
    load_all_observations,
    load_all_candidates,
    load_decision_logbook,
    load_query_timings,
    clear_all_memory,
    clear_query_timings,
    is_postgres_enabled,
    ensure_pg_schema,
    check_db_health,
    set_current_user_id,
    reset_current_user_id,
)
from storage.auth import (
    AuthError,
    is_public_signup_enabled,
    is_supabase_auth_enabled,
    register_user,
    login_user,
    send_login_otp,
    verify_login_otp,
    verify_access_token,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Pre-warm dense embedding model & local vector store at startup
    get_embedding_model()
    if is_postgres_enabled():
        ok, err = ensure_pg_schema()
        if not ok:
            print(f"[startup] WARNING: PostgreSQL schema/connection check failed: {err}")
    else:
        _ensure_vector_store_loaded()
    yield


app=FastAPI(
    title="JAMES API",
    description="API for the JAMES Persistent Adaptive Assistant",
    version="1.0.0",
    lifespan=lifespan,
)

_raw_cors = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:7860,http://127.0.0.1:7860",
)
_cors_origins = [o.strip() for o in _raw_cors.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def bind_user_context(request: Request, call_next):
    # Prefer verified Bearer token user_id; fall back to X-User-Id (or "default")
    auth_header = request.headers.get("Authorization") or ""
    verified = None
    if auth_header.lower().startswith("bearer "):
        verified = verify_access_token(auth_header[7:].strip())
    uid = verified["user_id"] if verified else request.headers.get("X-User-Id")
    token = set_current_user_id(uid)
    try:
        return await call_next(request)
    finally:
        reset_current_user_id(token)

class AuthRequest(BaseModel):
    email: Optional[str] = None
    username: Optional[str] = None
    password: str


class OtpSendRequest(BaseModel):
    email: str
    redirect_to: Optional[str] = None


class OtpVerifyRequest(BaseModel):
    email: str
    code: str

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
    db_ok, db_error = check_db_health()
    return {
        "status": "ok" if db_ok else "degraded",
        "service": "JAMES API",
        "storage": "supabase_pgvector" if is_postgres_enabled() else "local_json",
        "db_ok": db_ok,
        "db_error": db_error,
        "groq_configured": bool((os.getenv("GROQ_API_KEY") or "").strip()),
        "auth_mode": "supabase" if is_supabase_auth_enabled() else "local",
        "supabase_auth_configured": is_supabase_auth_enabled(),
        "public_signup_enabled": is_public_signup_enabled(),
    }


@app.post("/auth/register")
def auth_register(request: AuthRequest):
    try:
        return register_user(request.email or request.username or "", request.password)
    except AuthError as ae:
        raise HTTPException(status_code=ae.status_code, detail=str(ae))


@app.post("/auth/login")
def auth_login(request: AuthRequest):
    try:
        return login_user(request.email or request.username or "", request.password)
    except AuthError as ae:
        raise HTTPException(status_code=ae.status_code, detail=str(ae))


@app.post("/auth/otp")
def auth_send_otp(request: OtpSendRequest):
    try:
        return send_login_otp(request.email, redirect_to=request.redirect_to)
    except AuthError as ae:
        raise HTTPException(status_code=ae.status_code, detail=str(ae))


@app.post("/auth/otp/verify")
def auth_verify_otp(request: OtpVerifyRequest):
    try:
        return verify_login_otp(request.email, request.code)
    except AuthError as ae:
        raise HTTPException(status_code=ae.status_code, detail=str(ae))


@app.get("/auth/me")
def auth_me(request: Request):
    auth_header = request.headers.get("Authorization") or ""
    if not auth_header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = verify_access_token(auth_header[7:].strip())
    if not user:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return {"user": user}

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


# ── Serve compiled React frontend (./static inside Docker) ──────────────────
_STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
_ASSETS_DIR = os.path.join(_STATIC_DIR, "assets")
if os.path.isdir(_ASSETS_DIR):
    app.mount("/assets", StaticFiles(directory=_ASSETS_DIR), name="assets")

if os.path.isdir(_STATIC_DIR):
    @app.get("/")
    def serve_spa_root():
        return FileResponse(os.path.join(_STATIC_DIR, "index.html"))
