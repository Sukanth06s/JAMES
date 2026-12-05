"""
tests/benchmark_retrieval.py
----------------------------
Labeled evaluation benchmark for JAMES Retrieval V2 & 3-Zone Episode Matching.
Measures:
1. Observation retrieval Precision@1 and MRR across a fixed labeled dataset.
2. Episode matching accuracy (auto-match, ambiguous gray-zone, and separate/candidate).
3. Temporal chronological ordering in prompt context formatting.
"""

from core.retrieval import (
    prepare_query,
    score_observation,
    format_retrieved_context_for_prompt,
)
from core.episode import evaluate_episode_match


LABELED_OBSERVATIONS = [
    {
        "id": "bench_obs_1",
        "text": "The robotic arm servo MG995 burnt out during elbow testing",
        "timestamp": "2026-10-01 10:00:00",
        "topics": ["robotics", "servo motors", "hardware troubleshooting"],
        "entities": ["MG995", "robotic arm"],
    },
    {
        "id": "bench_obs_2",
        "text": "Building a smart parking agent for a mall to track empty spots",
        "timestamp": "2026-10-02 11:00:00",
        "topics": ["smart parking system", "location tracking"],
        "entities": ["smart parking agent", "mall"],
    },
    {
        "id": "bench_obs_3",
        "text": "Switched the backend language from Python to Rust for lower latency",
        "timestamp": "2026-10-05 14:00:00",
        "topics": ["backend", "programming language"],
        "entities": ["Rust", "Python"],
    },
    {
        "id": "bench_obs_4",
        "text": "Build an Amazon delivery tracking agent connected to my front door camera",
        "timestamp": "2026-10-06 09:00:00",
        "topics": ["smart home automation", "package tracking"],
        "entities": ["Amazon", "front door camera"],
    },
]

RETRIEVAL_QUERIES = [
    ("Which servo motor burnt out on my robotic arm?", "bench_obs_1"),
    ("How am I tracking empty spots in the mall parking lot?", "bench_obs_2"),
    ("What language did I switch my backend to?", "bench_obs_3"),
    ("What camera setup am I using for Amazon packages?", "bench_obs_4"),
]


def run_retrieval_benchmark():
    p_at_1 = 0
    mrr_sum = 0.0

    for query, expected_id in RETRIEVAL_QUERIES:
        pq = prepare_query(query)
        ranked = sorted(
            ((score_observation(pq, obs), obs["id"]) for obs in LABELED_OBSERVATIONS),
            reverse=True,
        )
        top_id = ranked[0][1]
        if top_id == expected_id:
            p_at_1 += 1
        rank = next(i + 1 for i, (_, oid) in enumerate(ranked) if oid == expected_id)
        mrr_sum += 1.0 / rank

    n = len(RETRIEVAL_QUERIES)
    precision_at_1 = p_at_1 / n
    mrr = mrr_sum / n
    print(f"[BENCHMARK] Observation Retrieval -> Precision@1: {precision_at_1:.2f} ({p_at_1}/{n}), MRR: {mrr:.2f}")
    assert precision_at_1 == 1.0, f"Expected Precision@1 == 1.0, got {precision_at_1}"


def run_episode_3zone_benchmark():
    ep_robotics = {
        "episode_id": "ep_b1",
        "title": "robotics / servo motors",
        "topics": ["robotics", "servo motors", "hardware maintenance"],
        "participants": ["MG995", "robotic arm", "servo motors"],
        "related_observations": ["bench_obs_1"],
        "last_updated": "2026-10-01 10:00:00",
    }
    ep_delivery = {
        "episode_id": "ep_b2",
        "title": "smart home automation / package tracking / agent development",
        "topics": ["smart home automation", "package tracking", "agent development"],
        "participants": ["Amazon", "front door camera"],
        "related_observations": ["bench_obs_4"],
        "last_updated": "2026-10-06 09:00:00",
    }

    # 1. Clear match -> "matched"
    clear_obs = {
        "id": "obs_clear",
        "text": "Testing replacement MG995 servo motors on the robotic arm",
        "timestamp": "2026-10-01 10:05:00",
        "topics": ["robotics", "servo motors"],
        "entities": ["MG995", "robotic arm"],
    }
    res_clear = evaluate_episode_match(clear_obs, [ep_robotics, ep_delivery])
    assert res_clear["decision"] == "matched" and res_clear["episode"]["episode_id"] == "ep_b1", res_clear

    # 2. Ambiguous / elliptical follow-up -> "ambiguous" or "matched" (never silently dropped if retrieved)
    elliptical_obs = {
        "id": "obs_ellip",
        "text": "I got the servo!!!!",
        "timestamp": "2026-10-08 15:00:00",
        "topics": ["robotics", "hardware acquisition", "project status"],
        "entities": ["servo"],
    }
    res_ellip = evaluate_episode_match(
        elliptical_obs,
        [ep_robotics, ep_delivery],
        retrieved_context=[{"episode_id": "ep_b1"}],
    )
    assert res_ellip["decision"] in ("ambiguous", "matched"), res_ellip

    # 3. Unrelated project sharing generic "agent development" -> "unmatched"
    chair_obs = {
        "id": "obs_chair",
        "text": "Lets create a chair sale agent for furniture retail",
        "timestamp": "2026-10-06 09:03:00",
        "topics": ["agent development", "sales automation"],
        "entities": ["chair sale agent"],
    }
    res_chair = evaluate_episode_match(chair_obs, [ep_robotics, ep_delivery])
    assert res_chair["decision"] == "unmatched", res_chair

    print(
        f"[BENCHMARK] 3-Zone Episode Matching -> "
        f"clear={res_clear['decision']} ({res_clear['score']}), "
        f"elliptical={res_ellip['decision']} ({res_ellip['score']}), "
        f"unrelated={res_chair['decision']} ({res_chair['score']})"
    )


def run_temporal_prompt_benchmark():
    mock_ctx = [
        {
            "episode_id": "ep_lang",
            "title": "backend",
            "topics": ["backend"],
            "participants": ["Python", "Rust"],
            "score": 0.85,
            "observations": [
                {"id": "obs_new", "text": "Switched to Rust", "timestamp": "2026-10-05 14:00:00", "intent": "planning"},
                {"id": "obs_old", "text": "Using Python", "timestamp": "2026-01-10 09:00:00", "intent": "building"},
            ],
        }
    ]
    formatted = format_retrieved_context_for_prompt(mock_ctx)
    # Chronological order: obs_old must appear before obs_new, with timestamps visible
    assert formatted.index("obs_old") < formatted.index("obs_new")
    assert "2026-01-10 09:00:00" in formatted and "2026-10-05 14:00:00" in formatted
    print("[BENCHMARK] Temporal Prompt Ordering -> PASS")


if __name__ == "__main__":
    run_retrieval_benchmark()
    run_episode_3zone_benchmark()
    run_temporal_prompt_benchmark()
    print("\nALL BENCHMARK CHECKS PASSED!")
