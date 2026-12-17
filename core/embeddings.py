"""
core/embeddings.py
------------------
Dense Vector Embeddings Module for JAMES (Option B: Binary Sidecar Storage).

Uses BAAI/bge-small-en-v1.5 dense 384-dimensional vector embeddings via fastembed (ONNX runtime).
Features:
1. Thread-safe singleton model loading.
2. In-memory text vector cache for fast repeated queries.
3. Persistent binary sidecar storage (memory/vectors.npz) mapping obs_id -> vector array.
4. O(1) instant vector retrieval for stored observations.
"""

from collections import OrderedDict
import os
import threading
from typing import List, Optional, Dict, Tuple
import numpy as np
from storage.db import (
    load_all_vectors,
    save_all_vectors,
    append_vector,
    load_all_observations,
    get_vector_cache_key,
    get_tenant_revision,
    tenant_lock,
)

MAX_CACHED_TENANTS = 64
MAX_TEXT_CACHE_ENTRIES = 2048

_EMBED_MODEL = None
_EMBED_INIT_FAILED = False
_MODEL_LOCK = threading.Lock()
_CACHE_LOCK = threading.RLock()
_TEXT_VECTOR_CACHE: "OrderedDict[str, np.ndarray]" = OrderedDict()
_OBS_VECTOR_STORES: "OrderedDict[str, Tuple[int, Dict[str, np.ndarray]]]" = OrderedDict()


def _get_embed_cache_dir() -> str:
    """
    Returns a persistent local directory for caching fastembed ONNX models.
    Respects FASTEMBED_CACHE_PATH or JAMES_EMBED_CACHE_DIR if set; otherwise
    uses <repo_root>/.cache/fastembed.
    """
    env_dir = os.getenv("FASTEMBED_CACHE_PATH") or os.getenv("JAMES_EMBED_CACHE_DIR")
    if env_dir:
        cache_path = os.path.abspath(env_dir)
    else:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cache_path = os.path.join(repo_root, ".cache", "fastembed")
    os.makedirs(cache_path, exist_ok=True)
    return cache_path


# Lazily loads and caches the fastembed BAAI/bge-small-en-v1.5 embedding model singleton.
def get_embedding_model():
    """
    Returns the singleton TextEmbedding instance.
    Loads once on startup (thread-safe), preferring offline local cache first
    so restarts do not re-check or re-download from Hugging Face Hub.
    """
    global _EMBED_MODEL, _EMBED_INIT_FAILED
    if _EMBED_MODEL is None and not _EMBED_INIT_FAILED:
        with _MODEL_LOCK:
            if _EMBED_MODEL is None and not _EMBED_INIT_FAILED:
                try:
                    from fastembed import TextEmbedding
                    cache_dir = _get_embed_cache_dir()
                    try:
                        _EMBED_MODEL = TextEmbedding(
                            model_name="BAAI/bge-small-en-v1.5",
                            cache_dir=cache_dir,
                            local_files_only=True,
                        )
                    except Exception:
                        _EMBED_MODEL = TextEmbedding(
                            model_name="BAAI/bge-small-en-v1.5",
                            cache_dir=cache_dir,
                        )
                except Exception as e:
                    print(f"[embeddings] Warning: Could not initialize fastembed: {e}")
                    _EMBED_MODEL = None
                    _EMBED_INIT_FAILED = True
    return _EMBED_MODEL


# Ensures the persisted observation vector dictionary for the active user is loaded once,
# bounded by an LRU cap and kept fresh via the per-tenant revision counter.
def _ensure_vector_store_loaded() -> Dict[str, np.ndarray]:
    """
    Loads persisted observation vectors for the active user/storage scope into memory.
    """
    key = get_vector_cache_key()
    rev = get_tenant_revision(key)
    with _CACHE_LOCK:
        cached = _OBS_VECTOR_STORES.get(key)
        if cached is not None and cached[0] == rev:
            _OBS_VECTOR_STORES.move_to_end(key)
            return cached[1]

    fresh_rev = get_tenant_revision(key)
    loaded = load_all_vectors()
    with _CACHE_LOCK:
        _OBS_VECTOR_STORES[key] = (fresh_rev, loaded)
        _OBS_VECTOR_STORES.move_to_end(key)
        while len(_OBS_VECTOR_STORES) > MAX_CACHED_TENANTS:
            _OBS_VECTOR_STORES.popitem(last=False)
        return loaded


# Converts a text string into a unit-normalized 384-D dense float32 vector (with in-memory caching).
def embed_text(text: str) -> Optional[np.ndarray]:
    """
    Generates a normalized 384-dimensional dense vector for a single string.
    Uses bounded LRU in-memory cache to guarantee sub-millisecond repeated queries.
    """
    if not text or not str(text).strip():
        return None

    clean_text = str(text).strip()
    with _CACHE_LOCK:
        if clean_text in _TEXT_VECTOR_CACHE:
            _TEXT_VECTOR_CACHE.move_to_end(clean_text)
            return _TEXT_VECTOR_CACHE[clean_text]

    model = get_embedding_model()
    if model is None:
        return None

    try:
        vectors = list(model.embed([clean_text]))
        if vectors:
            vec = np.array(vectors[0], dtype=np.float32)
            norm = np.linalg.norm(vec)
            if norm > 0:
                vec = vec / norm
            with _CACHE_LOCK:
                _TEXT_VECTOR_CACHE[clean_text] = vec
                _TEXT_VECTOR_CACHE.move_to_end(clean_text)
                while len(_TEXT_VECTOR_CACHE) > MAX_TEXT_CACHE_ENTRIES:
                    _TEXT_VECTOR_CACHE.popitem(last=False)
            return vec
    except Exception as e:
        print(f"[embeddings] Error embedding text '{clean_text[:30]}': {e}")

    return None


# Looks up the pre-computed dense vector for a given observation ID in O(1) time.
def get_observation_vector(obs_id: str) -> Optional[np.ndarray]:
    """
    Retrieves the precomputed dense vector for an observation by ID.
    O(1) time complexity.
    """
    store = _ensure_vector_store_loaded()
    return store.get(obs_id)


# Clears the in-memory observation vector cache for the active user (or all if global reset).
def reset_in_memory_vectors():
    key = get_vector_cache_key()
    with _CACHE_LOCK:
        _OBS_VECTOR_STORES.pop(key, None)


def remove_observation_vector(obs_id: str):
    key = get_vector_cache_key()
    with _CACHE_LOCK:
        entry = _OBS_VECTOR_STORES.get(key)
        if entry is not None:
            entry[1].pop(obs_id, None)
            _OBS_VECTOR_STORES[key] = (get_tenant_revision(key), entry[1])


# Embeds an observation (text + topics + entities) and saves its vector to storage.
def store_observation_vector(
    obs_id: str,
    text: str,
    topics: Optional[List[str]] = None,
    entities: Optional[List[str]] = None
) -> Optional[np.ndarray]:
    """
    Embeds an observation's full representation and persists it to the
    configured vector store (Supabase pgvector or memory/vectors.npz).
    """
    topics_str = " ".join(topics or [])
    entities_str = " ".join(entities or [])
    rep_text = f"{text} {topics_str} {entities_str}".strip()

    vec = embed_text(rep_text)
    if vec is not None:
        key = get_vector_cache_key()
        with tenant_lock():
            store = _ensure_vector_store_loaded()
            append_vector(obs_id, vec)
            store[obs_id] = vec
            with _CACHE_LOCK:
                _OBS_VECTOR_STORES[key] = (get_tenant_revision(key), store)
                _OBS_VECTOR_STORES.move_to_end(key)
    return vec


# Backfills dense vectors into storage for any stored observations missing an embedding.
def sync_all_observation_vectors() -> int:
    """
    Indexes and saves dense vectors for all existing observations that do not yet
    have a persisted vector. Returns the count of newly embedded observations.
    """
    store = _ensure_vector_store_loaded()
    observations = load_all_observations()
    missing = [obs for obs in observations if obs.get("id") and obs["id"] not in store]

    if not missing:
        return 0

    print(f"[embeddings] Indexing {len(missing)} observations into vector store...")
    new_vectors = {}
    for obs in missing:
        obs_id = obs["id"]
        topics_str = " ".join(obs.get("topics", []))
        entities_str = " ".join(obs.get("entities", []))
        rep_text = f"{obs.get('text', '')} {topics_str} {entities_str}".strip()
        vec = embed_text(rep_text)
        if vec is not None:
            new_vectors[obs_id] = vec
            store[obs_id] = vec

    if new_vectors:
        save_all_vectors(store)
        print(f"[embeddings] Successfully saved {len(new_vectors)} vectors")

    return len(new_vectors)


# Computes cosine similarity between two text strings, optionally calibrated to remove ~0.50 ambient noise.
def dense_cosine_similarity(text1: str, text2: str, calibrated: bool = True) -> float:
    """
    Computes cosine similarity (0.0 to 1.0) between the dense vector embeddings
    of two strings.
    If calibrated=True, shifts the baseline from ambient embedding space (~0.50)
    to a calibrated [0.0, 1.0] scale so unrelated sentences score ~0.0.
    """
    if not text1 or not text2:
        return 0.0
    if text1.strip().lower() == text2.strip().lower():
        return 1.0

    v1 = embed_text(text1)
    v2 = embed_text(text2)

    if v1 is None or v2 is None:
        return 0.0

    raw_sim = float(np.dot(v1, v2))
    if not calibrated:
        return max(0.0, min(1.0, raw_sim))

    # Baseline ambient shift: BGE embeddings have ~0.50 average similarity for unrelated text
    baseline = 0.50
    calibrated_sim = (raw_sim - baseline) / (1.0 - baseline)
    return max(0.0, min(1.0, calibrated_sim))


# Computes cosine similarity directly between two pre-computed unit vectors (with optional calibration).
def dense_vector_similarity(vec1: np.ndarray, vec2: np.ndarray, calibrated: bool = True) -> float:
    """
    Computes cosine similarity directly between two pre-computed unit vectors.
    """
    if vec1 is None or vec2 is None:
        return 0.0
    raw_sim = float(np.dot(vec1, vec2))
    if not calibrated:
        return max(0.0, min(1.0, raw_sim))
    baseline = 0.50
    calibrated_sim = (raw_sim - baseline) / (1.0 - baseline)
    return max(0.0, min(1.0, calibrated_sim))
