"""
storage/db.py
-------------
Every read and write goes through this module.
Supports two storage modes automatically:
  1. Cloud / Multi-User Mode (when DATABASE_URL is set):
     Stores all observations, episodes, candidates, logbooks, timings, ID counters,
     and 384-D pgvector embeddings in Supabase PostgreSQL, isolated per `user_id`.
  2. Local Mode (when DATABASE_URL is not set):
     Uses atomic local JSON files + memory/vectors.npz in ./memory/.
"""

from collections import OrderedDict
import copy
import json
import os
import queue
import re
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
import numpy as np
from dotenv import load_dotenv
from config import (
    MEMORY_PATH,
    OBSERVATIONS_FILE,
    CANDIDATES_FILE,
    EPISODES_FILE,
    USER_PROFILE_FILE,
    ID_COUNTERS_FILE,
    VECTORS_FILE,
    DECISION_LOGBOOK_FILE,
    QUERY_TIMINGS_FILE,
    TOOL_CALL_LOGS_FILE,
)

load_dotenv()

_CURRENT_USER_ID: ContextVar[str] = ContextVar("james_user_id", default="default")
_CURRENT_DATABASE_URL: ContextVar[str | None] = ContextVar("james_database_url", default=None)
_LOCK_MAP_MUTEX = threading.Lock()
_TENANT_LOCKS: dict[str, threading.RLock] = {}
_TENANT_REVISIONS: dict[str, int] = {}

_MAX_CACHED_PROFILES = 64
_PROFILE_CACHE_LOCK = threading.Lock()
_PROFILE_CACHE: "OrderedDict[str, tuple[int, dict]]" = OrderedDict()

_PG_POOL_MAX_IDLE = 8
_PG_MAX_DSNS = 32
_PG_IDLE_TTL_SECONDS = 120.0
_PG_POOL_MUTEX = threading.Lock()
_PG_POOLS: "OrderedDict[str, queue.Queue]" = OrderedDict()


def sanitize_user_id(raw_id: str | None) -> str:
    if not raw_id:
        return "default"
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "", str(raw_id).strip())[:64]
    return cleaned or "default"


def set_current_user_id(user_id: str | None):
    return _CURRENT_USER_ID.set(sanitize_user_id(user_id))


def reset_current_user_id(token) -> None:
    _CURRENT_USER_ID.reset(token)


def get_current_user_id() -> str:
    return _CURRENT_USER_ID.get()


def set_current_database_url(db_url: str | None):
    val = None if db_url is None else str(db_url).strip()
    return _CURRENT_DATABASE_URL.set(val)


def reset_current_database_url(token) -> None:
    _CURRENT_DATABASE_URL.reset(token)


def get_vector_cache_key() -> str:
    import hashlib
    uid = get_current_user_id()
    db_url = _get_database_url()
    if not db_url:
        return f"local:{uid}"
    return f"pg:{hashlib.sha256(db_url.encode()).hexdigest()[:12]}:{uid}"


def _get_lock_for_key(key: str) -> threading.RLock:
    with _LOCK_MAP_MUTEX:
        lock = _TENANT_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _TENANT_LOCKS[key] = lock
        return lock


@contextmanager
def tenant_lock():
    """Re-entrant per-tenant lock protecting ID counters, JSON/NPZ updates, and write cycles."""
    lock = _get_lock_for_key(get_vector_cache_key())
    lock.acquire()
    try:
        yield
    finally:
        lock.release()


def get_tenant_revision(cache_key: str | None = None) -> int:
    key = cache_key or get_vector_cache_key()
    with _LOCK_MAP_MUTEX:
        return _TENANT_REVISIONS.get(key, 0)


def bump_tenant_revision(cache_key: str | None = None) -> int:
    key = cache_key or get_vector_cache_key()
    with _LOCK_MAP_MUTEX:
        nxt = _TENANT_REVISIONS.get(key, 0) + 1
        _TENANT_REVISIONS[key] = nxt
        return nxt


def _get_database_url() -> str:
    override = _CURRENT_DATABASE_URL.get()
    if override is not None:
        return override
    return (os.getenv("DATABASE_URL") or "").strip()


def is_postgres_enabled() -> bool:
    return bool(_get_database_url())


def _close_quietly(conn) -> None:
    try:
        conn.close()
    except Exception:
        pass


def _get_pg_pool(dsn: str) -> "queue.Queue":
    with _PG_POOL_MUTEX:
        pool = _PG_POOLS.get(dsn)
        if pool is not None:
            _PG_POOLS.move_to_end(dsn)
            return pool
        pool = queue.Queue(maxsize=_PG_POOL_MAX_IDLE)
        _PG_POOLS[dsn] = pool
        _PG_POOLS.move_to_end(dsn)
        while len(_PG_POOLS) > _PG_MAX_DSNS:
            _, evicted_pool = _PG_POOLS.popitem(last=False)
            while True:
                try:
                    evicted_conn, _ = evicted_pool.get_nowait()
                    _close_quietly(evicted_conn)
                except queue.Empty:
                    break
        return pool


def _open_pg_conn(dsn: str):
    import psycopg
    # prepare_threshold=None disables prepared statements for Supabase Transaction Pooler (PgBouncer/Supavisor)
    return psycopg.connect(
        dsn,
        prepare_threshold=None,
        autocommit=True,
        connect_timeout=8,
        keepalives=1,
        keepalives_idle=30,
        keepalives_interval=10,
        keepalives_count=3,
    )


@contextmanager
def _get_pg_conn():
    """Borrow a live pooled PostgreSQL connection with idle TTL eviction and DSN LRU cap."""
    dsn = _get_database_url()
    pool = _get_pg_pool(dsn)
    now = time.monotonic()
    conn = None
    while True:
        try:
            item = pool.get_nowait()
        except queue.Empty:
            break
        candidate, last_used = item if isinstance(item, tuple) else (item, now)
        is_stale = (now - last_used) > _PG_IDLE_TTL_SECONDS
        if is_stale or getattr(candidate, "closed", True) or getattr(candidate, "broken", False):
            _close_quietly(candidate)
            continue
        conn = candidate
        break

    if conn is None:
        conn = _open_pg_conn(dsn)

    failed = False
    try:
        yield conn
    except Exception:
        failed = True
        _close_quietly(conn)
        raise
    finally:
        if not failed:
            if getattr(conn, "closed", True) or getattr(conn, "broken", False):
                _close_quietly(conn)
            else:
                try:
                    pool.put_nowait((conn, time.monotonic()))
                except queue.Full:
                    _close_quietly(conn)


def _sanitize_db_error(err: Exception) -> str:
    msg = str(err).strip()
    url = _get_database_url()
    if url:
        # Strip any password/userinfo from error strings before returning to API/UI
        msg = re.sub(r"://([^:@/\s]+):([^@/\s]+)@", r"://\1:***@", msg)
    return msg or err.__class__.__name__


def ensure_pg_schema() -> tuple[bool, str | None]:
    """Ensure required tables exist in PostgreSQL when DATABASE_URL is configured."""
    if not is_postgres_enabled():
        return True, None
    try:
        with _get_pg_conn() as conn:
            conn.execute("create extension if not exists vector;")
            conn.execute(
                """
                create table if not exists observations (
                    user_id text not null default 'default',
                    id text not null,
                    text text not null default '',
                    timestamp text not null default '',
                    topics jsonb not null default '[]'::jsonb,
                    entities jsonb not null default '[]'::jsonb,
                    intent text not null default '',
                    metadata jsonb not null default '{}'::jsonb,
                    embedding vector(384),
                    primary key (user_id, id)
                );
                """
            )
            conn.execute("create index if not exists idx_observations_user_ts on observations (user_id, timestamp);")
            conn.execute(
                """
                create table if not exists episodes (
                    user_id text not null default 'default',
                    episode_id text not null,
                    title text not null default '',
                    status text not null default 'active',
                    topics jsonb not null default '[]'::jsonb,
                    participants jsonb not null default '[]'::jsonb,
                    related_observations jsonb not null default '[]'::jsonb,
                    created_at text not null default '',
                    last_updated text not null default '',
                    metadata jsonb not null default '{}'::jsonb,
                    primary key (user_id, episode_id)
                );
                """
            )
            conn.execute("create index if not exists idx_episodes_user_updated on episodes (user_id, last_updated);")
            conn.execute(
                """
                create table if not exists candidates (
                    user_id text not null default 'default',
                    candidate_id text not null,
                    title text not null default '',
                    status text not null default 'candidate',
                    topics jsonb not null default '[]'::jsonb,
                    participants jsonb not null default '[]'::jsonb,
                    summary text not null default '',
                    related_observations jsonb not null default '[]'::jsonb,
                    created_at text not null default '',
                    last_updated text not null default '',
                    primary key (user_id, candidate_id)
                );
                """
            )
            conn.execute("create index if not exists idx_candidates_user on candidates (user_id, last_updated);")
            conn.execute(
                """
                create table if not exists decision_logbook (
                    user_id text not null default 'default',
                    log_id text not null,
                    timestamp text not null default '',
                    obs_id text,
                    obs_text text not null default '',
                    obs_topics jsonb not null default '[]'::jsonb,
                    obs_entities jsonb not null default '[]'::jsonb,
                    obs_intent text not null default '',
                    decision text not null default '',
                    target_id text,
                    target_title text,
                    final_score double precision,
                    thresholds jsonb not null default '{}'::jsonb,
                    reason text not null default '',
                    episodes_evaluated jsonb not null default '[]'::jsonb,
                    primary key (user_id, log_id)
                );
                """
            )
            conn.execute("create index if not exists idx_decision_logbook_user_ts on decision_logbook (user_id, timestamp desc);")
            conn.execute(
                """
                create table if not exists user_profiles (
                    user_id text primary key,
                    name text not null default '',
                    interests jsonb not null default '[]'::jsonb,
                    goals jsonb not null default '[]'::jsonb,
                    preferences jsonb not null default '[]'::jsonb,
                    important_people jsonb not null default '[]'::jsonb,
                    facts jsonb not null default '[]'::jsonb,
                    aliases jsonb not null default '{}'::jsonb
                );
                """
            )
            conn.execute("alter table user_profiles add column if not exists facts jsonb not null default '[]'::jsonb;")
            conn.execute("alter table user_profiles add column if not exists aliases jsonb not null default '{}'::jsonb;")
            conn.execute(
                """
                create table if not exists id_counters (
                    user_id text not null default 'default',
                    prefix text not null,
                    count integer not null default 0,
                    primary key (user_id, prefix)
                );
                """
            )
            conn.execute(
                """
                create table if not exists query_timings (
                    user_id text not null default 'default',
                    timing_id text not null,
                    timestamp text not null default '',
                    query text not null default '',
                    obs_id text,
                    status text not null default '',
                    model_tier text not null default 'balanced',
                    model_id text not null default '',
                    model_info jsonb not null default '{}'::jsonb,
                    total_ms double precision not null default 0,
                    breakdown jsonb not null default '{}'::jsonb,
                    primary key (user_id, timing_id)
                );
                """
            )
            conn.execute("create index if not exists idx_query_timings_user_ts on query_timings (user_id, timestamp desc);")
            _ensure_tool_call_logs_table(conn)
            conn.execute("create index if not exists idx_tool_call_logs_user_ts on tool_call_logs (user_id, timestamp desc);")
        return True, None
    except Exception as e:
        return False, _sanitize_db_error(e)


def check_db_health() -> tuple[bool, str | None]:
    """Run a lightweight connectivity check against PostgreSQL."""
    if not is_postgres_enabled():
        return True, None
    try:
        with _get_pg_conn() as conn:
            conn.execute("SELECT 1").fetchone()
        return True, None
    except Exception as e:
        return False, _sanitize_db_error(e)


def _vec_to_pg(vec: np.ndarray) -> str:
    arr = np.asarray(vec, dtype=np.float32).ravel()
    return "[" + ",".join(f"{float(x):.7g}" for x in arr) + "]"


def _pg_to_vec(val) -> np.ndarray | None:
    if val is None:
        return None
    if isinstance(val, np.ndarray):
        return val.astype(np.float32)
    if isinstance(val, (list, tuple)):
        return np.array(val, dtype=np.float32)
    s = str(val).strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    if not s:
        return None
    return np.fromstring(s, sep=",", dtype=np.float32)


def _json_param(val) -> str:
    return json.dumps(val)


# ── ensure_memory_dir ────────────────────────────────────────────────────────

def _user_local_path(path: str) -> str:
    uid = get_current_user_id()
    if uid == "default":
        return path
    if os.path.abspath(os.path.dirname(path)) == os.path.abspath(MEMORY_PATH):
        return os.path.join(MEMORY_PATH, "users", uid, os.path.basename(path))
    return path


def ensure_memory_dir():
    """
    Create ./memory/ (and per-user subfolder if active) when in local mode.
    """
    os.makedirs(MEMORY_PATH, exist_ok=True)
    uid = get_current_user_id()
    if uid != "default":
        os.makedirs(os.path.join(MEMORY_PATH, "users", uid), exist_ok=True)


# ── Local JSON helpers ───────────────────────────────────────────────────────

def load_json(path: str, default):
    resolved = _user_local_path(path)
    if not os.path.exists(resolved):
        return default
    try:
        with open(resolved, "r", encoding="utf-8") as f:
            content = f.read().strip()
        if not content:
            return default
        return json.loads(content)
    except json.JSONDecodeError:
        print(f"[db] WARNING: could not parse {resolved} - using default.")
        return default


def save_json(path: str, data):
    with tenant_lock():
        resolved = _user_local_path(path)
        os.makedirs(os.path.dirname(os.path.abspath(resolved)), exist_ok=True)
        tmp_path = resolved + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, separators=(",", ":"))
            os.replace(tmp_path, resolved)
        except Exception as e:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise e
        if os.path.abspath(path) == os.path.abspath(USER_PROFILE_FILE):
            bump_tenant_revision()


def append_json(path: str, item: dict):
    with tenant_lock():
        existing = load_json(path, default=[])
        if isinstance(existing, dict):
            existing = [existing]
        existing.append(item)
        save_json(path, existing)


# ── User profile helpers ─────────────────────────────────────────────────────

def load_user_profile() -> dict:
    default_profile = {
        "name": "",
        "interests": [],
        "goals": [],
        "preferences": [],
        "important_people": [],
        "facts": [],
        "aliases": {},
    }
    key = get_vector_cache_key()
    rev = get_tenant_revision(key)
    with _PROFILE_CACHE_LOCK:
        cached = _PROFILE_CACHE.get(key)
        if cached is not None and cached[0] == rev:
            _PROFILE_CACHE.move_to_end(key)
            return copy.deepcopy(cached[1])

    fresh_rev = get_tenant_revision(key)
    if not is_postgres_enabled():
        data = load_json(USER_PROFILE_FILE, default=default_profile)
        if isinstance(data, dict):
            for k, v in default_profile.items():
                data.setdefault(k, list(v) if isinstance(v, list) else (dict(v) if isinstance(v, dict) else v))
            profile = data
        else:
            profile = default_profile
    else:
        uid = get_current_user_id()
        with _get_pg_conn() as conn:
            row = conn.execute(
                "SELECT name, interests, goals, preferences, important_people, facts, aliases "
                "FROM user_profiles WHERE user_id = %s",
                (uid,),
            ).fetchone()
            if not row:
                profile = default_profile
            else:
                profile = {
                    "name": row[0] or "",
                    "interests": row[1] or [],
                    "goals": row[2] or [],
                    "preferences": row[3] or [],
                    "important_people": row[4] or [],
                    "facts": row[5] or [],
                    "aliases": row[6] or {},
                }

    with _PROFILE_CACHE_LOCK:
        _PROFILE_CACHE[key] = (fresh_rev, copy.deepcopy(profile))
        _PROFILE_CACHE.move_to_end(key)
        while len(_PROFILE_CACHE) > _MAX_CACHED_PROFILES:
            _PROFILE_CACHE.popitem(last=False)
    return profile


def save_user_profile(profile: dict):
    if not is_postgres_enabled():
        save_json(USER_PROFILE_FILE, profile)
        return

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        conn.execute(
            """
            INSERT INTO user_profiles (user_id, name, interests, goals, preferences, important_people, facts, aliases)
            VALUES (%s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb)
            ON CONFLICT (user_id) DO UPDATE SET
                name = EXCLUDED.name,
                interests = EXCLUDED.interests,
                goals = EXCLUDED.goals,
                preferences = EXCLUDED.preferences,
                important_people = EXCLUDED.important_people,
                facts = EXCLUDED.facts,
                aliases = EXCLUDED.aliases
            """,
            (
                uid,
                profile.get("name", ""),
                _json_param(profile.get("interests", [])),
                _json_param(profile.get("goals", [])),
                _json_param(profile.get("preferences", [])),
                _json_param(profile.get("important_people", [])),
                _json_param(profile.get("facts", [])),
                _json_param(profile.get("aliases", {})),
            ),
        )
    bump_tenant_revision()


# ── ID generator ─────────────────────────────────────────────────────────────

def generate_id(prefix: str) -> str:
    if not is_postgres_enabled():
        with tenant_lock():
            counters = load_json(ID_COUNTERS_FILE, default={})
            current = counters.get(prefix, 0)
            new_count = current + 1
            counters[prefix] = new_count
            save_json(ID_COUNTERS_FILE, counters)
            return f"{prefix}_{str(new_count).zfill(3)}"

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        row = conn.execute(
            """
            INSERT INTO id_counters (user_id, prefix, count)
            VALUES (%s, %s, 1)
            ON CONFLICT (user_id, prefix)
            DO UPDATE SET count = id_counters.count + 1
            RETURNING count
            """,
            (uid, prefix),
        ).fetchone()
        new_count = int(row[0]) if row else 1
        return f"{prefix}_{str(new_count).zfill(3)}"


# ── Observation helpers ───────────────────────────────────────────────────────

def append_observation(observation: dict):
    if not is_postgres_enabled():
        append_json(OBSERVATIONS_FILE, observation)
        return

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        conn.execute(
            """
            INSERT INTO observations (user_id, id, text, timestamp, topics, entities, intent, metadata)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s::jsonb)
            ON CONFLICT (user_id, id) DO UPDATE SET
                text = EXCLUDED.text,
                timestamp = EXCLUDED.timestamp,
                topics = EXCLUDED.topics,
                entities = EXCLUDED.entities,
                intent = EXCLUDED.intent,
                metadata = EXCLUDED.metadata
            """,
            (
                uid,
                observation["id"],
                observation.get("text", ""),
                observation.get("timestamp", ""),
                _json_param(observation.get("topics", [])),
                _json_param(observation.get("entities", [])),
                observation.get("intent", ""),
                _json_param(observation.get("metadata", {})),
            ),
        )


def load_all_observations() -> list:
    if not is_postgres_enabled():
        result = load_json(OBSERVATIONS_FILE, default=[])
        if isinstance(result, dict):
            return [result]
        return result if isinstance(result, list) else []

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        rows = conn.execute(
            "SELECT id, text, timestamp, topics, entities, intent, metadata "
            "FROM observations WHERE user_id = %s ORDER BY timestamp ASC, id ASC",
            (uid,),
        ).fetchall()
        return [
            {
                "id": r[0],
                "text": r[1],
                "timestamp": r[2],
                "topics": r[3] or [],
                "entities": r[4] or [],
                "intent": r[5] or "",
                "metadata": r[6] or {},
            }
            for r in rows
        ]


def update_observation(updated_observation: dict):
    if not is_postgres_enabled():
        observations = load_all_observations()
        for i, obs in enumerate(observations):
            if obs.get("id") == updated_observation.get("id"):
                observations[i] = updated_observation
                save_json(OBSERVATIONS_FILE, observations)
                return
        observations.append(updated_observation)
        save_json(OBSERVATIONS_FILE, observations)
        return

    append_observation(updated_observation)


# ── Episode helpers ───────────────────────────────────────────────────────────

def append_episode(episode: dict):
    if not is_postgres_enabled():
        append_json(EPISODES_FILE, episode)
        return

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        conn.execute(
            """
            INSERT INTO episodes (
                user_id, episode_id, title, status, topics, participants,
                related_observations, created_at, last_updated, metadata
            )
            VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s, %s::jsonb)
            ON CONFLICT (user_id, episode_id) DO UPDATE SET
                title = EXCLUDED.title,
                status = EXCLUDED.status,
                topics = EXCLUDED.topics,
                participants = EXCLUDED.participants,
                related_observations = EXCLUDED.related_observations,
                last_updated = EXCLUDED.last_updated,
                metadata = EXCLUDED.metadata
            """,
            (
                uid,
                episode["episode_id"],
                episode.get("title", ""),
                episode.get("status", "active"),
                _json_param(episode.get("topics", [])),
                _json_param(episode.get("participants", [])),
                _json_param(episode.get("related_observations", [])),
                episode.get("created_at", ""),
                episode.get("last_updated", ""),
                _json_param(episode.get("metadata", {})),
            ),
        )


def load_all_episodes() -> list:
    if not is_postgres_enabled():
        result = load_json(EPISODES_FILE, default=[])
        if isinstance(result, dict):
            return [result]
        return result if isinstance(result, list) else []

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        rows = conn.execute(
            "SELECT episode_id, title, status, topics, participants, related_observations, "
            "created_at, last_updated, metadata FROM episodes WHERE user_id = %s "
            "ORDER BY created_at ASC, episode_id ASC",
            (uid,),
        ).fetchall()
        return [
            {
                "episode_id": r[0],
                "title": r[1],
                "status": r[2],
                "topics": r[3] or [],
                "participants": r[4] or [],
                "related_observations": r[5] or [],
                "created_at": r[6],
                "last_updated": r[7],
                "metadata": r[8] or {},
            }
            for r in rows
        ]


def update_episode(updated_episode: dict):
    if not is_postgres_enabled():
        episodes = load_all_episodes()
        for i, ep in enumerate(episodes):
            if ep.get("episode_id") == updated_episode.get("episode_id"):
                episodes[i] = updated_episode
                save_json(EPISODES_FILE, episodes)
                return
        print(f"[db]WARNING: episode {updated_episode.get('episode_id')} not found - appending instead")
        episodes.append(updated_episode)
        save_json(EPISODES_FILE, episodes)
        return

    append_episode(updated_episode)


def delete_episode(episode_id: str):
    if not is_postgres_enabled():
        episodes = load_all_episodes()
        episodes = [ep for ep in episodes if ep.get("episode_id") != episode_id]
        save_json(EPISODES_FILE, episodes)
        return

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        conn.execute(
            "DELETE FROM episodes WHERE user_id = %s AND episode_id = %s",
            (uid, episode_id),
        )


# ── Candidate helpers ─────────────────────────────────────────────────────────

def load_all_candidates():
    if not is_postgres_enabled():
        result = load_json(CANDIDATES_FILE, default=[])
        if isinstance(result, dict):
            return [result]
        return result if isinstance(result, list) else []

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        rows = conn.execute(
            "SELECT candidate_id, title, status, topics, participants, summary, "
            "related_observations, created_at, last_updated FROM candidates WHERE user_id = %s "
            "ORDER BY created_at ASC, candidate_id ASC",
            (uid,),
        ).fetchall()
        return [
            {
                "candidate_id": r[0],
                "title": r[1],
                "status": r[2],
                "topics": r[3] or [],
                "participants": r[4] or [],
                "summary": r[5] or "",
                "related_observations": r[6] or [],
                "created_at": r[7],
                "last_updated": r[8],
            }
            for r in rows
        ]


def append_candidate(candidate):
    if not is_postgres_enabled():
        append_json(CANDIDATES_FILE, candidate)
        return

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        conn.execute(
            """
            INSERT INTO candidates (
                user_id, candidate_id, title, status, topics, participants,
                summary, related_observations, created_at, last_updated
            )
            VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s::jsonb, %s, %s)
            ON CONFLICT (user_id, candidate_id) DO UPDATE SET
                title = EXCLUDED.title,
                status = EXCLUDED.status,
                topics = EXCLUDED.topics,
                participants = EXCLUDED.participants,
                summary = EXCLUDED.summary,
                related_observations = EXCLUDED.related_observations,
                last_updated = EXCLUDED.last_updated
            """,
            (
                uid,
                candidate["candidate_id"],
                candidate.get("title", ""),
                candidate.get("status", "candidate"),
                _json_param(candidate.get("topics", [])),
                _json_param(candidate.get("participants", [])),
                candidate.get("summary", ""),
                _json_param(candidate.get("related_observations", [])),
                candidate.get("created_at", ""),
                candidate.get("last_updated", ""),
            ),
        )


def update_candidate(updated_candidate):
    if not is_postgres_enabled():
        candidates = load_all_candidates()
        for i, candidate in enumerate(candidates):
            if candidate.get("candidate_id") == updated_candidate.get("candidate_id"):
                candidates[i] = updated_candidate
                save_json(CANDIDATES_FILE, candidates)
                return
        print(
            f"[db] WARNING: candidate "
            f"{updated_candidate.get('candidate_id')} not found - appending instead"
        )
        candidates.append(updated_candidate)
        save_json(CANDIDATES_FILE, candidates)
        return

    append_candidate(updated_candidate)


def delete_candidate(candidate_id):
    if not is_postgres_enabled():
        candidates = load_all_candidates()
        candidates = [
            candidate
            for candidate in candidates
            if candidate.get("candidate_id") != candidate_id
        ]
        save_json(CANDIDATES_FILE, candidates)
        return

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        conn.execute(
            "DELETE FROM candidates WHERE user_id = %s AND candidate_id = %s",
            (uid, candidate_id),
        )


# ── Dense Vector Sidecar / pgvector storage ──────────────────────────────────

def load_all_vectors() -> dict:
    if not is_postgres_enabled():
        vec_path = _user_local_path(VECTORS_FILE)
        if not os.path.exists(vec_path):
            return {}
        try:
            data = np.load(vec_path)
            return {key: data[key] for key in data.files}
        except Exception as e:
            print(f"[db] WARNING: could not load vectors from {vec_path}: {e}")
            return {}

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        rows = conn.execute(
            "SELECT id, embedding::text FROM observations "
            "WHERE user_id = %s AND embedding IS NOT NULL",
            (uid,),
        ).fetchall()
        vectors = {}
        for obs_id, vec_str in rows:
            vec = _pg_to_vec(vec_str)
            if vec is not None:
                vectors[obs_id] = vec
        return vectors


def save_all_vectors(vectors_dict: dict):
    if not vectors_dict:
        return

    with tenant_lock():
        if not is_postgres_enabled():
            vec_path = _user_local_path(VECTORS_FILE)
            os.makedirs(os.path.dirname(os.path.abspath(vec_path)), exist_ok=True)
            tmp_path = vec_path + ".tmp.npz"
            try:
                np.savez(tmp_path, **vectors_dict)
                os.replace(tmp_path, vec_path)
                bump_tenant_revision()
            except Exception as e:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
                print(f"[db] ERROR: failed to save vectors: {e}")
            return

        uid = get_current_user_id()
        params = [(_vec_to_pg(vec), uid, obs_id) for obs_id, vec in vectors_dict.items()]
        with _get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    "UPDATE observations SET embedding = %s::vector "
                    "WHERE user_id = %s AND id = %s",
                    params,
                )
        bump_tenant_revision()


def append_vector(obs_id: str, vector: np.ndarray):
    with tenant_lock():
        if not is_postgres_enabled():
            vectors = load_all_vectors()
            vectors[obs_id] = vector
            save_all_vectors(vectors)
            return

        uid = get_current_user_id()
        with _get_pg_conn() as conn:
            conn.execute(
                "UPDATE observations SET embedding = %s::vector "
                "WHERE user_id = %s AND id = %s",
                (_vec_to_pg(vector), uid, obs_id),
            )
        bump_tenant_revision()


def delete_observation(obs_id: str) -> bool:
    """Delete an observation, its vector, and any references inside episodes/candidates."""
    if not obs_id:
        return False

    with tenant_lock():
        if not is_postgres_enabled():
            observations = load_all_observations()
            new_obs = [o for o in observations if o.get("id") != obs_id]
            existed = len(new_obs) != len(observations)
            if existed:
                save_json(OBSERVATIONS_FILE, new_obs)

            episodes = load_all_episodes()
            ep_changed = False
            for ep in episodes:
                rel = ep.get("related_observations") or []
                if obs_id in rel:
                    ep["related_observations"] = [oid for oid in rel if oid != obs_id]
                    ep_changed = True
            if ep_changed:
                save_json(EPISODES_FILE, episodes)

            candidates = load_all_candidates()
            cand_changed = False
            for c in candidates:
                rel = c.get("related_observations") or []
                if obs_id in rel:
                    c["related_observations"] = [oid for oid in rel if oid != obs_id]
                    cand_changed = True
            if cand_changed:
                save_json(CANDIDATES_FILE, candidates)

            vectors = load_all_vectors()
            if obs_id in vectors:
                vectors.pop(obs_id, None)
                vec_path = _user_local_path(VECTORS_FILE)
                if vectors:
                    save_all_vectors(vectors)
                elif os.path.exists(vec_path):
                    os.remove(vec_path)
            bump_tenant_revision()
            return existed

        uid = get_current_user_id()
        with _get_pg_conn() as conn:
            with conn.transaction():
                cur = conn.execute(
                    "DELETE FROM observations WHERE user_id = %s AND id = %s",
                    (uid, obs_id),
                )
                existed = (cur.rowcount or 0) > 0
                if existed:
                    ep_rows = conn.execute(
                        "SELECT episode_id, related_observations FROM episodes WHERE user_id = %s",
                        (uid,),
                    ).fetchall()
                    for ep_id, rel in ep_rows:
                        rel_list = rel or []
                        if obs_id in rel_list:
                            new_rel = [oid for oid in rel_list if oid != obs_id]
                            conn.execute(
                                "UPDATE episodes SET related_observations = %s::jsonb "
                                "WHERE user_id = %s AND episode_id = %s",
                                (_json_param(new_rel), uid, ep_id),
                            )
                    cand_rows = conn.execute(
                        "SELECT candidate_id, related_observations FROM candidates WHERE user_id = %s",
                        (uid,),
                    ).fetchall()
                    for cand_id, rel in cand_rows:
                        rel_list = rel or []
                        if obs_id in rel_list:
                            new_rel = [oid for oid in rel_list if oid != obs_id]
                            conn.execute(
                                "UPDATE candidates SET related_observations = %s::jsonb "
                                "WHERE user_id = %s AND candidate_id = %s",
                                (_json_param(new_rel), uid, cand_id),
                            )
        if existed:
            bump_tenant_revision()
        return existed


# ── Permanent Decision Logbook ───────────────────────────────────────────────

def append_decision_log(entry: dict):
    if not is_postgres_enabled():
        append_json(DECISION_LOGBOOK_FILE, entry)
        return

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        conn.execute(
            """
            INSERT INTO decision_logbook (
                user_id, log_id, timestamp, obs_id, obs_text, obs_topics, obs_entities,
                obs_intent, decision, target_id, target_title, final_score,
                thresholds, reason, episodes_evaluated
            )
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb)
            ON CONFLICT (user_id, log_id) DO NOTHING
            """,
            (
                uid,
                entry["log_id"],
                entry.get("timestamp", ""),
                entry.get("obs_id"),
                entry.get("obs_text", ""),
                _json_param(entry.get("obs_topics", [])),
                _json_param(entry.get("obs_entities", [])),
                entry.get("obs_intent", ""),
                entry.get("decision", ""),
                entry.get("target_id"),
                entry.get("target_title"),
                entry.get("final_score"),
                _json_param(entry.get("thresholds", {})),
                entry.get("reason", ""),
                _json_param(entry.get("episodes_evaluated", [])),
            ),
        )


def load_decision_logbook(limit: int = None) -> list:
    if not is_postgres_enabled():
        result = load_json(DECISION_LOGBOOK_FILE, default=[])
        if isinstance(result, dict):
            result = [result]
        if not isinstance(result, list):
            return []
        if limit is not None and limit > 0:
            return result[-limit:]
        return result

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        if limit is not None and limit > 0:
            rows = conn.execute(
                "SELECT log_id, timestamp, obs_id, obs_text, obs_topics, obs_entities, "
                "obs_intent, decision, target_id, target_title, final_score, thresholds, "
                "reason, episodes_evaluated FROM decision_logbook WHERE user_id = %s "
                "ORDER BY timestamp DESC, log_id DESC LIMIT %s",
                (uid, int(limit)),
            ).fetchall()
            rows = list(reversed(rows))
        else:
            rows = conn.execute(
                "SELECT log_id, timestamp, obs_id, obs_text, obs_topics, obs_entities, "
                "obs_intent, decision, target_id, target_title, final_score, thresholds, "
                "reason, episodes_evaluated FROM decision_logbook WHERE user_id = %s "
                "ORDER BY timestamp ASC, log_id ASC",
                (uid,),
            ).fetchall()
        return [
            {
                "log_id": r[0],
                "timestamp": r[1],
                "obs_id": r[2],
                "obs_text": r[3],
                "obs_topics": r[4] or [],
                "obs_entities": r[5] or [],
                "obs_intent": r[6],
                "decision": r[7],
                "target_id": r[8],
                "target_title": r[9],
                "final_score": r[10],
                "thresholds": r[11] or {},
                "reason": r[12],
                "episodes_evaluated": r[13] or [],
            }
            for r in rows
        ]


# ── Query Timings ────────────────────────────────────────────────────────────

def append_query_timing(entry: dict):
    if not is_postgres_enabled():
        append_json(QUERY_TIMINGS_FILE, entry)
        return

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        conn.execute(
            """
            INSERT INTO query_timings (
                user_id, timing_id, timestamp, query, obs_id, status,
                model_tier, model_id, model_info, total_ms, breakdown
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb)
            ON CONFLICT (user_id, timing_id) DO NOTHING
            """,
            (
                uid,
                entry["timing_id"],
                entry.get("timestamp", ""),
                entry.get("query", ""),
                entry.get("obs_id"),
                entry.get("status", ""),
                entry.get("model_tier", "balanced"),
                entry.get("model_id", ""),
                _json_param(entry.get("model_info", {})),
                entry.get("total_ms", 0.0),
                _json_param(entry.get("breakdown", {})),
            ),
        )


def load_query_timings(limit: int = None) -> list:
    if not is_postgres_enabled():
        result = load_json(QUERY_TIMINGS_FILE, default=[])
        if isinstance(result, dict):
            result = [result]
        if not isinstance(result, list):
            return []
        if limit is not None and limit > 0:
            return result[-limit:]
        return result

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        if limit is not None and limit > 0:
            rows = conn.execute(
                "SELECT timing_id, timestamp, query, obs_id, status, model_tier, "
                "model_id, model_info, total_ms, breakdown FROM query_timings "
                "WHERE user_id = %s ORDER BY timestamp DESC, timing_id DESC LIMIT %s",
                (uid, int(limit)),
            ).fetchall()
            rows = list(reversed(rows))
        else:
            rows = conn.execute(
                "SELECT timing_id, timestamp, query, obs_id, status, model_tier, "
                "model_id, model_info, total_ms, breakdown FROM query_timings "
                "WHERE user_id = %s ORDER BY timestamp ASC, timing_id ASC",
                (uid,),
            ).fetchall()
        return [
            {
                "timing_id": r[0],
                "timestamp": r[1],
                "query": r[2],
                "obs_id": r[3],
                "status": r[4],
                "model_tier": r[5],
                "model_id": r[6],
                "model_info": r[7] or {},
                "total_ms": r[8],
                "breakdown": r[9] or {},
            }
            for r in rows
        ]


def _ensure_tool_call_logs_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tool_call_logs (
            user_id text NOT NULL DEFAULT 'default',
            call_id text NOT NULL,
            timestamp text NOT NULL DEFAULT '',
            tool_name text NOT NULL DEFAULT '',
            main_idea text NOT NULL DEFAULT '',
            purpose text NOT NULL DEFAULT '',
            status text NOT NULL DEFAULT '',
            PRIMARY KEY (user_id, call_id)
        );
        """
    )


def append_tool_call_log(entry: dict):
    if not is_postgres_enabled():
        append_json(TOOL_CALL_LOGS_FILE, entry)
        return

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        _ensure_tool_call_logs_table(conn)
        conn.execute(
            """
            INSERT INTO tool_call_logs (
                user_id, call_id, timestamp, tool_name, main_idea, purpose, status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, call_id) DO NOTHING
            """,
            (
                uid,
                entry["call_id"],
                entry.get("timestamp", ""),
                entry.get("tool_name", ""),
                entry.get("main_idea", ""),
                entry.get("purpose", ""),
                entry.get("status", ""),
            ),
        )


def load_tool_call_logs(limit: int = None) -> list:
    if not is_postgres_enabled():
        result = load_json(TOOL_CALL_LOGS_FILE, default=[])
        if isinstance(result, dict):
            result = [result]
        if not isinstance(result, list):
            return []
        if limit is not None and limit > 0:
            return result[-limit:]
        return result

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        _ensure_tool_call_logs_table(conn)
        rows = conn.execute(
            "SELECT call_id, timestamp, tool_name, main_idea, purpose, status "
            "FROM tool_call_logs WHERE user_id = %s ORDER BY timestamp ASC, call_id ASC",
            (uid,),
        ).fetchall()
        entries = [
            {
                "call_id": r[0],
                "timestamp": r[1],
                "tool_name": r[2],
                "main_idea": r[3],
                "purpose": r[4],
                "status": r[5],
            }
            for r in rows
        ]
        if limit is not None and limit > 0:
            return entries[-limit:]
        return entries


# ── Reset / Clear Helpers ────────────────────────────────────────────────────

def clear_query_timings():
    if not is_postgres_enabled():
        save_json(QUERY_TIMINGS_FILE, [])
        counters = load_json(ID_COUNTERS_FILE, default={})
        if isinstance(counters, dict):
            counters["time"] = 0
            save_json(ID_COUNTERS_FILE, counters)
        return

    uid = get_current_user_id()
    with _get_pg_conn() as conn:
        conn.execute("DELETE FROM query_timings WHERE user_id = %s", (uid,))
        conn.execute(
            "DELETE FROM id_counters WHERE user_id = %s AND prefix = 'time'",
            (uid,),
        )


def clear_all_memory():
    with tenant_lock():
        if not is_postgres_enabled():
            ensure_memory_dir()
            save_json(OBSERVATIONS_FILE, [])
            save_json(CANDIDATES_FILE, [])
            save_json(EPISODES_FILE, [])
            save_json(DECISION_LOGBOOK_FILE, [])
            save_json(TOOL_CALL_LOGS_FILE, [])
            save_json(USER_PROFILE_FILE, {
                "name": "",
                "interests": [],
                "goals": [],
                "preferences": [],
                "important_people": [],
                "facts": [],
                "aliases": {},
            })
            vec_path = _user_local_path(VECTORS_FILE)
            if os.path.exists(vec_path):
                os.remove(vec_path)
            save_json(ID_COUNTERS_FILE, {"obj": 0, "ep": 0, "cand": 0, "log": 0, "time": 0})
            bump_tenant_revision()
            return

        uid = get_current_user_id()
        with _get_pg_conn() as conn:
            _ensure_tool_call_logs_table(conn)
            with conn.transaction():
                for table in ("observations", "candidates", "episodes", "decision_logbook", "user_profiles", "tool_call_logs"):
                    conn.execute(f"DELETE FROM {table} WHERE user_id = %s", (uid,))
                conn.execute(
                    "DELETE FROM id_counters WHERE user_id = %s AND prefix <> 'time'",
                    (uid,),
                )
        bump_tenant_revision()
