"""
core/processor.py
-----------------

The pipeline orchestrator - connects every module:

    User message
         ↓
    Context Retrieval (Semantic matching across episodes & observations)
         ↓
    Extractor.extract(user_message, retrieved_info)
         ↓
    create_observation()
         ↓
    db.append_observation() + store_observation_vector() (Option B: sidecar storage)
         ↓
    Semantic Episode Matching & Lifecycle
         ↓
    returns summary dict with observation, episode, extracted, and retrieved context
"""

from core.observation import create_observation
from core.episode import find_matching_episode, update_episode_with_observation, create_episode
from core.retrieval import retrieve_context, format_retrieved_context_for_prompt
from core.embeddings import store_observation_vector
from core.candidate import process_observation
from storage.db import append_observation, update_episode, load_all_episodes, append_episode
from llm.extractor import Extractor

# ── Module-level extractor instance ──────────────────────────────────────────
# Created once so we don't reload the model on every message.
_extractor = Extractor()

# ── process_input ─────────────────────────────────────────────────────────────

def process_input(user_message: str, conversation: list = None) -> dict:
    """
    Main pipeline entry point - called once per user message.
    Steps:
        0. Retrieve semantic context (relevant episodes & observations)
        1. Extract structured signals and response from message (with retrieved context)
        2. Build observation object
        3. Persist observation to disk (JSON) and dense vector to sidecar (NPZ)
        4. Match and link observation to an existing episode or create a new one
        5. Return a summary dict with retrieved context, observation, and episode
    """
    # ── Step 0: Context Retrieval ─────────────────────────────────────────
    print("[processor] Retrieving contextual memory for message...")
    retrieved_context = retrieve_context(user_message, conversation=conversation)
    formatted_retrieval = format_retrieved_context_for_prompt(retrieved_context)

    # ── Step 1: Extract ───────────────────────────────────────────────────
    print("[processor] Extracting signals from message with retrieved context...")
    extracted = _extractor.extract(
        message=user_message,
        conversation=conversation,
        retrieved_info=formatted_retrieval
    )
    print(f"[processor] Extracted : {extracted}")

    # ── Step 2: Check if observation worthy and build if needed ───────────
    if (not extracted.get("topics") and not extracted.get("entities")) and (extracted.get("intent") == "none" or extracted.get("intent") == ""):
        print("[processor] No meaningful memory extracted")
        return {
            "observation": None,
            "episode": None,
            "extracted": extracted,
            "status": "skipped",
            "retrieved": retrieved_context
        }

    # Build observation object
    observation = create_observation(user_message, extracted)
    print(f"[processor] Built observation: {observation['id']}")

    # ── Step 3: Persist observation ───────────────────────────────────────
    append_observation(observation)
    print(f"[processor] Saved observation {observation['id']} to disk")

    # Persist dense vector in binary sidecar file (Option B)
    store_observation_vector(
        obs_id=observation["id"],
        text=observation["text"],
        topics=observation.get("topics", []),
        entities=observation.get("entities", [])
    )
    print(f"[processor] Saved dense vector for {observation['id']} to vectors.npz")

    # ── Step 4 & 5: Semantic Episode Matching and Lifecycle ───────────────
    matched_or_new_episode = None
    status = "error"

    try:
        episodes = load_all_episodes()
        matched = find_matching_episode(observation, episodes)

        if matched is not None:
            # Link observation to the existing matched episode
            matched = update_episode_with_observation(matched, observation)
            update_episode(matched)
            matched_or_new_episode = matched
            status = "matched"
            print(f"[processor] Observation semantically linked to existing episode : {matched['episode_id']}")
        else:
            # Create a new episode if no semantic match is found
            new_episode = create_episode(observation)                  
            append_episode(new_episode)
            matched_or_new_episode = new_episode
            status = "created"
            print(f"[processor] Created new episode: {new_episode['episode_id']}")
    except ValueError as ve:
        # Propagate schema validation failures immediately
        raise ve
    except Exception as e:
        status = "error"
        print(f"\n[processor] !!! ERROR: failed during episode stage: {e}!!!\n")

    # ── Step 6: Return summary ────────────────────────────────────
    return {
        "observation": observation,
        "episode": matched_or_new_episode,
        "extracted": extracted,
        "status": status,
        "retrieved": retrieved_context
    }
