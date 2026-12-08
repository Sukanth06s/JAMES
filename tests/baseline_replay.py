"""
Wave 1b Baseline Replay Harness
-------------------------------
Replays a deterministic synthetic corpus of 12 user statements & 4 recall queries
through JAMES and reports baseline routing, supersession, recall, and latency metrics.
Used as the reference baseline before any Wave 2 scoring/threshold adjustments.
"""

import json
import os
import shutil
import statistics
import sys
import tempfile
import time

TMP_MEM = tempfile.mkdtemp(prefix="james_wave1b_replay_")
os.environ["JAMES_MEMORY_PATH"] = TMP_MEM
os.environ["GROQ_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""
os.environ["JAMES_USER_ID"] = "wave1b_baseline"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mcp_server  # noqa: E402
from storage.db import (  # noqa: E402
    load_all_candidates,
    load_all_episodes,
    load_all_observations,
)

CORPUS = [
    # Episode A: IndiGo college project (3 obs -> promoted, then budget + deadline update)
    {
        "text": "Starting IndiGo NSE stock tracker project with Pawan and Suraj.",
        "topics": ["indigo", "stock-tracking", "college"],
        "entities": ["IndiGo", "Pawan", "Suraj"],
        "intent": "goal",
    },
    {
        "text": "IndiGo stock tracker uses FastAPI backend and Postgres.",
        "topics": ["indigo", "stock-tracking", "backend"],
        "entities": ["IndiGo", "FastAPI", "Postgres"],
        "intent": "statement",
    },
    {
        "text": "IndiGo budget is capped at 2500 INR for cloud hosting.",
        "topics": ["indigo", "stock-tracking"],
        "entities": ["IndiGo"],
        "intent": "fact",
    },
    {
        "text": "Suraj left IndiGo project and Vijay joined as teammate.",
        "topics": ["indigo", "stock-tracking"],
        "entities": ["IndiGo", "Pawan", "Vijay"],
        "remove_entities": ["Suraj"],
        "intent": "update",
    },
    {
        "text": "IndiGo project deadline moved to Feb 10.",
        "topics": ["indigo", "stock-tracking"],
        "entities": ["IndiGo"],
        "intent": "update",
    },
    # Episode B: Separate Robotics project sharing Vijay (should NOT mis-merge into IndiGo)
    {
        "text": "Building a 6-DOF robotics arm kinematics controller with Vijay.",
        "topics": ["robotics", "kinematics"],
        "entities": ["RoboticsArm", "Vijay"],
        "intent": "goal",
    },
    {
        "text": "Testing inverse kinematics PID gains on the robotics arm with Vijay.",
        "topics": ["robotics", "kinematics"],
        "entities": ["RoboticsArm", "Vijay"],
        "intent": "statement",
    },
    # Filler & borderline statements (Hybrid skipped-message check)
    {"text": "ok thanks!", "topics": [], "entities": [], "intent": "none"},
    {
        "text": "Maybe I might buy a Raspberry Pi 5 someday, not sure.",
        "topics": ["hardware", "raspberry-pi"],
        "entities": ["Raspberry Pi 5"],
        "intent": "statement",
    },
]

RECALL_CHECKS = [
    {"query": "Who is on IndiGo now and what happened to Suraj?", "expect_any": ["Vijay", "SUPERSEDED"]},
    {"query": "What is the IndiGo cloud hosting budget?", "expect_any": ["2500"]},
    {"query": "What are we building with RoboticsArm?", "expect_any": ["kinematics"]},
]


def run_baseline_replay() -> dict:
    latencies_ms = []
    status_counts: dict[str, int] = {}
    superseded_events = 0

    for item in CORPUS:
        t0 = time.perf_counter()
        res = mcp_server.james_remember(**item)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        st = res.get("status", "unknown")
        status_counts[st] = status_counts.get(st, 0) + 1
        if res.get("supersedes"):
            superseded_events += len(res["supersedes"])

    recall_hits = 0
    for chk in RECALL_CHECKS:
        rec = mcp_server.james_recall(query=chk["query"])
        ctx = rec.get("context", "")
        if any(tok in ctx for tok in chk["expect_any"]):
            recall_hits += 1

    obs_all = load_all_observations()
    eps_all = load_all_episodes()
    cands_all = load_all_candidates()
    superseded_obs = [o for o in obs_all if (o.get("metadata") or {}).get("status") == "superseded"]
    ineligible_obs = [o for o in obs_all if (o.get("metadata") or {}).get("eligible") is False]

    report = {
        "corpus_size": len(CORPUS),
        "status_counts": status_counts,
        "observations_stored": len(obs_all),
        "ineligible_observations": len(ineligible_obs),
        "superseded_observations": len(superseded_obs),
        "candidates_remaining": len(cands_all),
        "episodes_created": len(eps_all),
        "recall_hit_rate": round(recall_hits / len(RECALL_CHECKS), 4),
        "p50_ms": round(statistics.median(latencies_ms), 2),
        "max_ms": round(max(latencies_ms), 2),
    }
    print("WAVE1B_BASELINE:", json.dumps(report))
    assert report["episodes_created"] >= 1
    assert report["recall_hit_rate"] == 1.0, report
    assert report["ineligible_observations"] == 1, report
    return report


if __name__ == "__main__":
    try:
        run_baseline_replay()
    finally:
        shutil.rmtree(TMP_MEM, ignore_errors=True)
