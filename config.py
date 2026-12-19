"""
config.py
-------
Central place for every settings the rest of the system needs.
By keeping paths and the models here, you only ever change
one file when moving to a different  machine or upgrading the model
"""

# config.py
 
# ── LLM ──────────────────────────────────────────────────
MODEL_NAME="qwen3:8b"
# This must match the model string used in extractor.py
# model is defaulted here
# change here ->change everywhere

import os

# ── Memory file paths ────────────────────────────────────
MEMORY_PATH = os.getenv("JAMES_MEMORY_PATH") or "./memory/"
# Root folder that holds all json memory files
OBSERVATIONS_FILE = os.path.join(MEMORY_PATH, "observations.json")
# every raw observations from user input is appended here
# format : json array [{...},{...}]
CANDIDATES_FILE = os.path.join(MEMORY_PATH, "candidates.json")
#temporary memories built b4 becoming into episode
#format: json array [{...},{...}]
EPISODES_FILE = os.path.join(MEMORY_PATH, "episodes.json")
# grouped structured context built from candidate
#format : json array 
USER_PROFILE_FILE = os.path.join(MEMORY_PATH, "user_profile.json")
# long term stable user facts
#format: json object {...}

# ── Dense Vector Sidecar File ────────────────────────────
VECTORS_FILE = os.path.join(MEMORY_PATH, "vectors.npz")
# stores dense 384-dimensional vector embeddings for observations
# format: compressed numpy archive mapping obs_id -> vector array

# ── Permanent Decision Logbook ───────────────────────────
DECISION_LOGBOOK_FILE = os.path.join(MEMORY_PATH, "decision_logbook.json")
# permanent audit log explaining why each observation was matched, held as ambiguous,
# routed to candidates, or promoted, along with all per-episode scoring metrics

# ── Query Timings Store ──────────────────────────────────
QUERY_TIMINGS_FILE = os.path.join(MEMORY_PATH, "query_timings.json")
# stores per-query execution time breakdowns across pipeline stages

# ── MCP Tool Call Log ────────────────────────────────────
TOOL_CALL_LOGS_FILE = os.path.join(MEMORY_PATH, "tool_call_logs.json")
# records every LLM MCP tool call: tool name, query main idea, LLM purpose, and timestamp

# ── ID counters file ─────────────────────────────────────
ID_COUNTERS_FILE = os.path.join(MEMORY_PATH, "id_counters.json")
# tracks the last numeric suffix of obj_xx and epi_xx ids
#format : {"obj":0, "epi":0}
