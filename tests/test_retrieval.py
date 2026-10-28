"""
tests/test_retrieval.py
-----------------------
Unit and integration tests for JAMES dense vector semantic retrieval engine.
"""

from core.retrieval import (
    word_semantic_similarity,
    phrase_semantic_similarity,
    semantic_set_similarity,
    semantic_text_similarity,
    score_observation_relevance,
    retrieve_context,
    format_retrieved_context_for_prompt
)
from core.embeddings import embed_text, dense_cosine_similarity
from core.episode import find_matching_episode, create_episode, update_episode_with_observation
from core.observation import create_observation


def test_dense_vector_embeddings():
    v1 = embed_text("Robotic arm servo actuators and motor wiring")
    v2 = embed_text("Manipulator joint actuator control")
    v3 = embed_text("Italian tomato pasta recipe")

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


def test_word_semantic_matching():
    # 1. Exact match
    assert word_semantic_similarity("robot", "robot") == 1.0

    # 2. Morphological stem matching
    assert word_semantic_similarity("debugging", "debug") >= 0.85
    assert word_semantic_similarity("actuators", "actuator") >= 0.85
    assert word_semantic_similarity("calculation", "calculating") >= 0.85

    # 3. Semantic synonyms (meaning of words)
    assert word_semantic_similarity("troubleshooting", "debugging") >= 0.80
    assert word_semantic_similarity("actuator", "motor") >= 0.80
    assert word_semantic_similarity("torque", "force") >= 0.80
    assert word_semantic_similarity("rocket", "propulsion") >= 0.80
    assert word_semantic_similarity("learning", "studying") >= 0.80
    assert word_semantic_similarity("fastapi", "rest") >= 0.80

    # 4. Unrelated concepts
    assert word_semantic_similarity("robotics", "cooking") <= 0.15
    assert word_semantic_similarity("rocket", "pasta") <= 0.15
    print("[PASS] test_word_semantic_matching")


def test_phrase_and_set_similarity():
    # Similar engineering topics with different wording
    set_a = ["robotics", "motor control", "torque calculation"]
    set_b = ["robotic arm", "actuators", "computing joint forces"]

    sim = semantic_set_similarity(set_a, set_b)
    assert sim >= 0.70, f"Expected high similarity, got {sim}"

    # Completely different domain
    set_c = ["cooking", "italian recipes", "baking"]
    unrelated_sim = semantic_set_similarity(set_a, set_c)
    assert unrelated_sim < 0.35, f"Expected low similarity, got {unrelated_sim}"
    print("[PASS] test_phrase_and_set_similarity")


def test_semantic_episode_linking():
    # Create an existing episode
    existing_episode = {
        "episode_id": "ep_test_01",
        "title": "Robotic Arm Development",
        "status": "active",
        "topics": ["robotics", "motor control"],
        "participants": ["Jason"],
        "related_observations": ["obs_test_001"],
        "created_at": "2026-10-01 10:00:00",
        "last_updated": "2026-10-01 10:00:00",
        "metadata": {}
    }

    # Observation that uses synonyms ("actuators", "troubleshooting", "manipulator")
    synonym_observation = {
        "id": "obs_test_002",
        "text": "I am troubleshooting actuator wiring for our manipulator with Jason",
        "timestamp": "2026-10-02 11:00:00",
        "topics": ["actuators", "troubleshooting"],
        "entities": ["Jason"],
        "intent": "debugging",
        "metadata": {}
    }

    # Unrelated observation
    unrelated_observation = {
        "id": "obs_test_003",
        "text": "I made homemade pizza for dinner",
        "timestamp": "2026-10-02 12:00:00",
        "topics": ["cooking", "pizza"],
        "entities": [],
        "intent": "personal",
        "metadata": {}
    }

    episodes_list = [existing_episode]

    matched = find_matching_episode(synonym_observation, episodes_list)
    assert matched is not None, "Synonym observation should semantically match existing episode!"
    assert matched["episode_id"] == "ep_test_01"

    unmatched = find_matching_episode(unrelated_observation, episodes_list)
    assert unmatched is None, "Unrelated observation should NOT match existing episode!"
    print("[PASS] test_semantic_episode_linking")


def test_retrieve_context():
    query = "troubleshoot my actuator joint torque"
    context = retrieve_context(query, top_k_episodes=2, top_k_observations=3)

    assert isinstance(context, list)
    prompt_str = format_retrieved_context_for_prompt(context)
    assert isinstance(prompt_str, str)
    print(f"[PASS] test_retrieve_context (Retrieved {len(context)} memory units)")


if __name__ == "__main__":
    test_dense_vector_embeddings()
    test_word_semantic_matching()
    test_phrase_and_set_similarity()
    test_semantic_episode_linking()
    test_retrieve_context()
    print("\nALL RETRIEVAL TESTS (INCLUDING DENSE VECTORS) PASSED SUCCESSFULLY!")
