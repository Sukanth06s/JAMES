from storage.db import generate_id
from core.observation import validate_observation
from core.utils import get_current_time
from core.retrieval import semantic_set_similarity, phrase_semantic_similarity


def create_episode(observation: dict) -> dict:
    """
    Create a new episode from a single observation.

    Called when no existing episode matches.
    """
    title = " / ".join(observation.get("topics", []))
    if not title:
        title = "General Context"
    episode = {
        "episode_id": generate_id("ep"),
        "title": title,
        "status": "active",
        "topics": observation.get("topics", []).copy(),
        "participants": observation.get("entities", []).copy(),
        "related_observations": [
            observation["id"]
        ],
        "created_at": get_current_time(),
        "last_updated": get_current_time(),
        "metadata": {}
    }

    if not validate_episode(episode):
        raise ValueError("Invalid episode")

    return episode

def validate_episode(episode):
    fields = ["episode_id", "title", "status", "topics", "participants", "related_observations", "created_at", "last_updated", "metadata"]
    for f in fields:
        if f not in episode:
            return False
    if not isinstance(episode["related_observations"], list):
        return False
    if not isinstance(episode["metadata"], dict):
        return False
    if not isinstance(episode["topics"], list):
        return False
    if not isinstance(episode["participants"], list):
        return False
    return True

def update_episode_with_observation(
    episode: dict,
    observation: dict
) -> dict:
    
    if not validate_episode(episode):
        raise ValueError("Invalid episode")
    if not validate_observation(observation):
        raise ValueError("Invalid observation")

    for i in observation["topics"]:
        if i not in episode["topics"]:
            episode["topics"].append(i)
            
    for p in observation["entities"]:
        if p not in episode["participants"]:
            episode["participants"].append(p)
    
    episode["related_observations"].append(observation["id"])
    episode["last_updated"] = get_current_time()
    return episode

def find_matching_episode(
    observation: dict,
    episodes: list,
    match_threshold: float = 0.35
) -> dict | None:
    """
    Return best matching episode using semantic matching (meaning of words).
    Returns:
        episode dict OR None
    """
    best_episode = None
    best_score = 0.0

    obs_topics = observation.get("topics", [])
    obs_entities = observation.get("entities", [])
    obs_text = observation.get("text", "")

    for episode in episodes:
        ep_topics = episode.get("topics", [])
        ep_participants = episode.get("participants", [])
        ep_title = episode.get("title", "")

        # 1. Semantic match on topics (against episode topics and title)
        title_and_topics = list(ep_topics) + ([ep_title] if ep_title else [])
        topic_sim = semantic_set_similarity(obs_topics, title_and_topics) if obs_topics else 0.0

        # Exact keyword overlap bonus
        exact_topic_overlap = len(
            set(t.lower() for t in obs_topics).intersection(set(t.lower() for t in ep_topics))
        ) if obs_topics else 0

        # 2. Participant / Entity semantic similarity
        participant_sim = semantic_set_similarity(obs_entities, ep_participants) if (obs_entities and ep_participants) else 0.0
        exact_participant_overlap = len(
            set(e.lower() for e in obs_entities).intersection(set(p.lower() for p in ep_participants))
        ) if (obs_entities and ep_participants) else 0

        # 3. Observation text vs Episode Title semantic match
        title_sim = phrase_semantic_similarity(obs_text, ep_title) if (obs_text and ep_title) else 0.0

        # Weighted semantic score (0.0 to 1.0+)
        semantic_score = (
            (0.50 * topic_sim) +
            (0.30 * participant_sim) +
            (0.20 * title_sim)
        )

        # Exact match boosts
        if exact_topic_overlap > 0:
            semantic_score += 0.20 * exact_topic_overlap
        if exact_participant_overlap > 0:
            semantic_score += 0.15 * exact_participant_overlap

        if semantic_score > best_score:
            best_score = semantic_score
            best_episode = episode

    if best_episode is not None and best_score >= match_threshold:
        return best_episode

    return None
