from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from core.processor import process_input
from core.retrieval import retrieve_context, retrieve_relevant_episodes, retrieve_relevant_observations
from storage.db import load_all_episodes, load_all_observations, load_all_candidates

app=FastAPI(
    title="JAMES API",
    description="API for the JAMES Persistent Adaptive Assistant",
    version="1.0.0",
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

@app.post("/chat")
def chat(request: ChatRequest):
    result = process_input(request.message, conversation=request.conversation)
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
