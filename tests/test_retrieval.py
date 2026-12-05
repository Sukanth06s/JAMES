"""
tests/test_retrieval.py
-----------------------
Unit and integration tests for JAMES Retrieval V2 (logic-based dense + exact lexical retrieval).
"""

from core.retrieval import (
    tokenize,
    jaccard_similarity,
    prepare_query,
    score_observation,
    retrieve_relevant_observations,
    retrieve_context,
    format_retrieved_context_for_prompt,
)
from core.embeddings import embed_text, dense_cosine_similarity
from core.episode import find_matching_episode


def test_dense_vector_embeddings():
    v1 = embed_text("Robotic arm servo actuators and motor wiring")
    v2 = embed_text("Manipulator joint actuator control")

    assert v1 is not None and len(v1) == 384, f"Expected 384-dim dense vector, got {len(v1)}"
    assert v2 is not None and len(v2) == 384

    sim_related = dense_cosine_similarity(
        "Robotic arm servo actuators and motor wiring",
        "Manipulator joint actuator control"
    )
    sim_unrelated = dense_cosine_similarity(
        "Robotic arm servo actuators and motor wiring",
        "Italian tomato pasta recipe"
    )

    print(f"Dense vector sim (Robot vs Manipulator): {sim_related:.4f}")
    print(f"Dense vector sim (Robot vs Pasta): {sim_unrelated:.4f}")

    assert sim_related > 0.65, f"Expected high dense similarity, got {sim_related}"
    assert sim_related > sim_unrelated, "Related concepts must score higher than unrelated ones"
    print("[PASS] test_dense_vector_embeddings")


def test_no_self_comparison_bug():
    # Unrelated observation must NOT score high against a cooking query
    robotics_obs = {
        "id": "obs_test_rob",
        "text": "I am debugging servo motors on my robotic arm",
        "topics": ["robotics", "motor control", "ESP32"],
        "entities": ["ESP32", "Jason"],
    }
    pq = prepare_query("How do I make homemade tomato pasta?")
    score = score_observation(pq, robotics_obs)
    assert score < 0.25, f"Unrelated observation should score low, got {score}"
    print(f"[PASS] test_no_self_comparison_bug (score={score:.4f})")


def test_delivery_agent_vs_chair_sale_agent_separation():
    # Exact reproduction of the screenshot bug:
    # Delivery agent episode must NOT swallow a completely different "chair sale agent" observation.
    delivery_episode = {
        "episode_id": "ep_002",
        "title": "agent development / smart home automation / package tracking / computer vision / notification systems",
        "status": "active",
        "topics": [
            "agent development",
            "smart home automation",
            "package tracking",
            "computer vision",
            "notification systems",
        ],
        "participants": ["Amazon", "smart house camera system"],
        "related_observations": ["obj_010"],
    }

    chair_sale_obs = {
        "id": "obj_012",
        "text": "lets create an agent, where the agent is going to perform operation as chair sale agent",
        "topics": ["agent development", "sales automation"],
        "entities": ["chair sale agent"],
        "intent": "building",
    }

    same_project_obs = {
        "id": "obj_011",
        "text": "the smart house delivery camera is not working as it was supposed to",
        "topics": ["smart home automation", "package tracking", "troubleshooting"],
        "entities": ["smart house delivery camera", "smart house camera system"],
        "intent": "debugging",
    }

    matched_chair = find_matching_episode(chair_sale_obs, [delivery_episode])
    assert matched_chair is None, "Chair sale agent MUST NOT merge into the delivery camera episode!"

    matched_delivery = find_matching_episode(same_project_obs, [delivery_episode])
    assert matched_delivery is not None and matched_delivery["episode_id"] == "ep_002", (
        "Smart house delivery camera issue SHOULD match the delivery camera episode!"
    )
    print("[PASS] test_delivery_agent_vs_chair_sale_agent_separation")


def test_semantic_episode_linking():
    existing_episode = {
        "episode_id": "ep_test_01",
        "title": "Robotic Arm Development",
        "status": "active",
        "topics": ["robotics", "motor control"],
        "participants": ["Jason"],
        "related_observations": ["obs_test_001"],
    }

    related_observation = {
        "id": "obs_test_002",
        "text": "I am troubleshooting actuator wiring for our robotic arm with Jason",
        "topics": ["robotics", "actuators", "troubleshooting"],
        "entities": ["Jason"],
        "intent": "debugging",
    }

    unrelated_observation = {
        "id": "obs_test_003",
        "text": "I made homemade pizza for dinner",
        "topics": ["cooking", "pizza"],
        "entities": [],
        "intent": "personal",
    }

    matched = find_matching_episode(related_observation, [existing_episode])
    assert matched is not None and matched["episode_id"] == "ep_test_01"

    unmatched = find_matching_episode(unrelated_observation, [existing_episode])
    assert unmatched is None
    print("[PASS] test_semantic_episode_linking")


def test_smart_parking_episode_continuity():
    # Exact reproduction of the smart parking split bug (ep_004 vs ep_005):
    # Follow-up requirement with phrasing drift ("smart parking agent" -> "smart parking system")
    # must link to the existing smart parking episode.
    ep_parking = {
        "episode_id": "ep_004",
        "title": "smart parking system / agent development / notification systems / location tracking",
        "status": "active",
        "topics": [
            "smart parking system",
            "agent development",
            "notification systems",
            "location tracking",
        ],
        "participants": ["smart parking agent", "mall"],
        "related_observations": ["obj_016"],
        "last_updated": "2026-12-01 11:14:06",
    }

    follow_up_obs = {
        "id": "obj_017",
        "text": "I want to make sure that the current system atleast tracks about 200 cars at the same time. so we need quite the compute for the parking system",
        "timestamp": "2026-12-01 11:15:13",
        "topics": [
            "smart parking system",
            "system requirements",
            "compute resources",
            "location tracking",
        ],
        "entities": ["smart parking system"],
        "intent": "planning",
    }

    matched = find_matching_episode(follow_up_obs, [ep_parking])
    assert matched is not None and matched["episode_id"] == "ep_004", (
        "Follow-up smart parking compute requirement should link to ep_004!"
    )
    print("[PASS] test_smart_parking_episode_continuity")


def test_retrieve_context():
    query = "troubleshoot my actuator joint torque"
    context = retrieve_context(query, top_k_episodes=2, top_k_observations=3)

    assert isinstance(context, list)
    prompt_str = format_retrieved_context_for_prompt(context)
    assert isinstance(prompt_str, str)
    print(f"[PASS] test_retrieve_context (Retrieved {len(context)} memory units)")


if __name__ == "__main__":
    test_dense_vector_embeddings()
    test_no_self_comparison_bug()
    test_delivery_agent_vs_chair_sale_agent_separation()
    test_semantic_episode_linking()
    test_smart_parking_episode_continuity()
    test_retrieve_context()
    print("\nALL RETRIEVAL V2 TESTS PASSED SUCCESSFULLY!")
