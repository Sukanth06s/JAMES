"""
core/retrieval.py
-----------------
Dense Vector & Semantic Retrieval Engine for JAMES.

This module provides context retrieval across episodes and observations using
dense vector embeddings (BAAI/bge-small-en-v1.5) with binary sidecar storage (Option B)
combined with symbolic semantic matching (domain concept clusters, stems, and soft set alignment).

Key Capabilities:
1. Dense Vector Embeddings (384-dimensional unit-normalized dense vectors).
2. Binary Sidecar Vector Storage (memory/vectors.npz for fast O(1) lookups).
3. Word Meaning & Concept Matching (thesaurus of domain concepts, synonyms, stems).
4. Soft Semantic Set Alignment (for comparing topic lists and entity lists).
5. Hybrid Observation & Episode Scoring (dense cosine similarity + symbolic concepts).
6. Context Reconstruction (builds structured working context for LLM prompt injection).
"""

import re
import difflib
from typing import List, Dict, Any, Optional, Tuple, Set
from storage.db import load_all_episodes, load_all_observations
from core.embeddings import (
    dense_cosine_similarity, embed_text, get_observation_vector,
    dense_vector_similarity, sync_all_observation_vectors
)


# ── Domain Semantic Concept Clusters ──────────────────────────────────────────
# Words in the same cluster represent closely related or synonymous meanings.
SEMANTIC_CLUSTERS = [
    # Robotics & Actuation
    {
        "robotics", "robot", "robots", "robotic", "manipulator", "arm", "kinematics",
        "forward kinematics", "inverse kinematics", "end effector", "gripper",
        "articulated", "dof", "degrees of freedom", "joint", "joints", "link", "links",
        "humanoid", "bipedal", "mobile robot", "slam", "ros", "ros2"
    },
    # Motors & Actuators
    {
        "motor", "motors", "servo", "servos", "actuator", "actuators", "stepper",
        "steppers", "dc motor", "bldc", "brushless", "solenoid", "drive", "drives",
        "driver", "mg995", "dynamixel", "motor control"
    },
    # Mechanics, Torque & Forces
    {
        "torque", "force", "forces", "load", "payload", "moment", "stress", "strain",
        "mechanical", "gear", "gears", "gearbox", "transmission", "pulley", "bearing",
        "linkage", "mechanism", "mechanisms", "rigidity", "payload capacity"
    },
    # Troubleshooting, Debugging & Errors
    {
        "debug", "debugging", "debugger", "troubleshoot", "troubleshooting", "fix",
        "fixing", "fixes", "fixed", "repair", "repairing", "resolve", "resolving",
        "resolution", "error", "errors", "bug", "bugs", "issue", "issues", "fault",
        "exception", "crash", "failing", "failed", "failure", "broken", "malfunction",
        "overfitting", "underfitting"
    },
    # Wiring & Electronics
    {
        "wire", "wiring", "wired", "circuit", "circuitry", "electrical", "electronic",
        "pin", "pins", "connection", "connections", "voltage", "current", "ground",
        "gnd", "vcc", "pwm", "gpio", "schematic", "pcb", "breadboard", "soldering",
        "power supply", "battery"
    },
    # Calculation & Computation
    {
        "calculate", "calculating", "calculation", "calculations", "compute",
        "computing", "computation", "computations", "evaluate", "evaluating",
        "evaluation", "estimating", "estimation", "formula", "equation", "math",
        "algorithm", "mathematical", "matrix", "matrices", "derivative"
    },
    # Rocket Science & Propulsion
    {
        "rocket", "rockets", "rocketry", "rocket science", "propulsion", "propellant",
        "propellants", "propulsion system", "engine", "engines", "thruster", "thrusters",
        "cryogenic", "cryogenic engine", "liquid propulsion", "solid propulsion",
        "combustion", "nozzle", "chamber", "thrust", "specific impulse", "isp",
        "launch", "spacecraft", "aerospace", "spacex", "orbit", "orbital"
    },
    # Learning, Study & Research
    {
        "learn", "learning", "study", "studying", "student", "explore", "exploring",
        "exploration", "understand", "understanding", "grasp", "tutorial", "tutorials",
        "course", "courses", "lecture", "textbook", "reading", "read", "practice",
        "practicing", "research", "researching"
    },
    # Building, Development & Engineering
    {
        "build", "building", "develop", "developing", "development", "developer",
        "create", "creating", "creation", "implement", "implementing", "implementation",
        "construct", "constructing", "construction", "code", "coding", "program",
        "programming", "craft", "design", "designing", "project", "projects", "architecture"
    },
    # APIs & Web Services
    {
        "api", "apis", "rest", "restful", "endpoint", "endpoints", "route", "routes",
        "routing", "request", "requests", "response", "responses", "http", "https",
        "fastapi", "flask", "express", "django", "postman", "fetch", "axios"
    },
    # Backend & Servers
    {
        "backend", "back-end", "server", "servers", "microservice", "microservices",
        "architecture", "service", "services", "worker", "handler", "controller",
        "middleware", "node", "nodejs", "bun"
    },
    # Databases & Storage
    {
        "database", "databases", "db", "sql", "sqlite", "postgres", "postgresql",
        "mysql", "mongodb", "redis", "query", "queries", "orm", "sqlalchemy",
        "schema", "migration", "table", "tables", "storage", "persist", "persistence"
    },
    # Frontend & UI
    {
        "frontend", "front-end", "ui", "user interface", "gui", "client", "web",
        "react", "nextjs", "vue", "svelte", "css", "html", "component", "components",
        "screen", "page", "dashboard", "layout", "view", "render", "rendering", "styling"
    },
    # AI, ML & Data Science
    {
        "ai", "artificial intelligence", "machine learning", "ml", "deep learning", "dl",
        "neural network", "neural networks", "cnn", "rnn", "transformer", "transformers",
        "llm", "large language model", "embeddings", "embedding", "model", "models",
        "weights", "training", "inference", "gradient descent", "backpropagation", "rag"
    },
    # Testing & Verification
    {
        "test", "testing", "tests", "unit test", "benchmark", "benchmarking", "evaluate",
        "evaluation", "validation", "validate", "verifying", "verify", "assert", "assertion"
    },
    # Hardware & Embedded
    {
        "hardware", "microcontroller", "microcontrollers", "embedded", "arduino", "esp32",
        "raspberry pi", "rpi", "stm32", "sensor", "sensors", "imu", "gyro",
        "accelerometer", "lidar", "ultrasonic", "encoder", "encoders"
    },
    # Automation & Commercial Applications
    {
        "cashier", "supermarket", "supermarket automation", "store", "checkout", "retail",
        "automation", "autonomous", "autonomous robotics", "warehouse", "kiosk"
    },
    # Personal Development & Hobbies
    {
        "karate", "martial arts", "exercise", "exercising", "gym", "workout", "fitness",
        "running", "marathon", "sports", "football", "soccer", "guitar", "music",
        "drawing", "art", "photography", "language", "spanish"
    }
]

# Inverted index: word -> set of cluster indices
_WORD_TO_CLUSTER: Dict[str, Set[int]] = {}
for _c_idx, _c_words in enumerate(SEMANTIC_CLUSTERS):
    for _w in _c_words:
        _w_norm = _w.lower().strip()
        if _w_norm not in _WORD_TO_CLUSTER:
            _WORD_TO_CLUSTER[_w_norm] = set()
        _WORD_TO_CLUSTER[_w_norm].add(_c_idx)


# ── Morphological Normalizer (Stemmer) ────────────────────────────────────────
_COMMON_SUFFIXES = [
    "abilities", "ability", "ational", "ization", "isation",
    "atively", "iveness", "fulness", "ousness", "bilities",
    "tional", "lessly", "ations", "ation", "ities", "istic",
    "ening", "ement", "ments", "fully", "eness", "ative",
    "izing", "ising", "ized", "ised", "ings", "ible", "able",
    "ment", "ence", "ance", "ness", "ions", "tion", "sion",
    "ting", "ring", "king", "ling", "ping", "ding", "sing",
    "zing", "xing", "ying", "ies", "ing", "ied", "ier", "est",
    "ely", "ers", "ors", "ity", "ive", "ous", "ful", "ant",
    "ent", "ism", "ist", "ize", "ise", "ary", "ory", "ed",
    "es", "er", "or", "ly", "al", "ic", "s"
]

def stem_word(word: str) -> str:
    """
    Lightweight, deterministic stemmer for English word roots.
    """
    w = word.lower().strip()
    if len(w) <= 3:
        return w
    for suff in _COMMON_SUFFIXES:
        if len(w) > len(suff) + 2 and w.endswith(suff):
            return w[:-len(suff)]
    return w


def tokenize(text: str) -> List[str]:
    """
    Extract alphanumeric tokens from text, preserving compound acronyms.
    """
    if not text:
        return []
    raw_tokens = re.findall(r"[a-zA-Z0-9]+(?:[-_][a-zA-Z0-9]+)*", text.lower())
    clean = []
    for token in raw_tokens:
        token = token.replace("_", " ").replace("-", " ")
        for sub in token.split():
            sub = sub.strip()
            if len(sub) > 1 and not sub.isdigit():
                clean.append(sub)
    return clean


# ── Semantic Word Similarity ──────────────────────────────────────────────────

def word_semantic_similarity(w1: str, w2: str) -> float:
    """
    Calculates semantic similarity between two single words (0.0 to 1.0)
    using exact matching, morphological stems, conceptual clusters,
    dense vector cosine similarity, and string edit distance.
    """
    w1, w2 = w1.lower().strip(), w2.lower().strip()
    if not w1 or not w2:
        return 0.0

    # 1. Exact match
    if w1 == w2:
        return 1.0

    # 2. Check semantic concept cluster overlap (meaning of words)
    c1 = _WORD_TO_CLUSTER.get(w1)
    c2 = _WORD_TO_CLUSTER.get(w2)
    if c1 and c2 and (c1 & c2):
        return 0.88

    # 3. Stem equivalence
    s1, s2 = stem_word(w1), stem_word(w2)
    if s1 == s2:
        return 0.92

    # Stem-level cluster overlap
    sc1 = _WORD_TO_CLUSTER.get(s1)
    sc2 = _WORD_TO_CLUSTER.get(s2)
    if sc1 and sc2 and (sc1 & sc2):
        return 0.85

    # 4. Dense vector embedding similarity
    dense_sim = dense_cosine_similarity(w1, w2)
    if dense_sim >= 0.70:
        return dense_sim

    # 5. Substring containment for compound terms (e.g., 'robot' in 'robotic')
    if len(w1) >= 4 and len(w2) >= 4:
        if w1 in w2 or w2 in w1:
            ratio = min(len(w1), len(w2)) / max(len(w1), len(w2))
            return 0.75 + (ratio * 0.15)

    # 6. Fuzzy edit similarity
    seq_ratio = difflib.SequenceMatcher(None, w1, w2).ratio()
    if seq_ratio >= 0.82:
        return seq_ratio * 0.85

    return 0.0


# ── Semantic Phrase & Set Similarity ──────────────────────────────────────────

def phrase_semantic_similarity(p1: str, p2: str) -> float:
    """
    Calculates semantic similarity between two short phrases or terms
    using dense vector embeddings and soft token alignment.
    """
    p1_clean = p1.lower().strip()
    p2_clean = p2.lower().strip()

    if not p1_clean or not p2_clean:
        return 0.0
    if p1_clean == p2_clean:
        return 1.0

    # 1. Dense vector cosine similarity
    dense_sim = dense_cosine_similarity(p1_clean, p2_clean)

    # 2. Check direct phrase in semantic clusters
    c1 = _WORD_TO_CLUSTER.get(p1_clean)
    c2 = _WORD_TO_CLUSTER.get(p2_clean)
    cluster_score = 0.90 if (c1 and c2 and (c1 & c2)) else 0.0

    tokens1 = tokenize(p1_clean)
    tokens2 = tokenize(p2_clean)

    if not tokens1 or not tokens2:
        return max(dense_sim, cluster_score)

    # Bidirectional soft word alignment
    align_1_to_2 = sum(
        max((word_semantic_similarity(t1, t2) for t2 in tokens2), default=0.0)
        for t1 in tokens1
    ) / len(tokens1)

    align_2_to_1 = sum(
        max((word_semantic_similarity(t2, t1) for t1 in tokens1), default=0.0)
        for t2 in tokens2
    ) / len(tokens2)

    soft_score = (align_1_to_2 + align_2_to_1) / 2.0
    return max(dense_sim, cluster_score, soft_score)


def semantic_set_similarity(list_a: List[str], list_b: List[str]) -> float:
    """
    Dense vector soft alignment between two lists of topics or entities.
    Combines dense phrase representations with optimal component alignment.
    """
    if not list_a or not list_b:
        return 0.0

    items_a = [str(x).strip() for x in list_a if str(x).strip()]
    items_b = [str(x).strip() for x in list_b if str(x).strip()]

    if not items_a or not items_b:
        return 0.0

    # Whole-set dense similarity
    dense_set_sim = dense_cosine_similarity(" ".join(items_a), " ".join(items_b))

    # Alignment A -> B
    score_a = sum(
        max((phrase_semantic_similarity(a, b) for b in items_b), default=0.0)
        for a in items_a
    ) / len(items_a)

    # Alignment B -> A
    score_b = sum(
        max((phrase_semantic_similarity(b, a) for a in items_a), default=0.0)
        for b in items_b
    ) / len(items_b)

    soft_jaccard = (score_a + score_b) / 2.0
    return max(dense_set_sim, soft_jaccard)


def semantic_text_similarity(text1: str, text2: str) -> float:
    """
    Calculates semantic similarity between two longer text passages
    combining dense vector embeddings (65%) with token-level alignment (35%).
    """
    if not text1 or not text2:
        return 0.0
    if text1.strip().lower() == text2.strip().lower():
        return 1.0

    # 1. Dense vector embedding cosine similarity
    dense_sim = dense_cosine_similarity(text1, text2)

    toks1 = tokenize(text1)
    toks2 = tokenize(text2)

    if not toks1 or not toks2:
        return dense_sim

    stop_words = {
        "the", "a", "an", "is", "are", "am", "was", "were", "in", "on", "at",
        "to", "for", "with", "by", "about", "like", "through", "over", "before",
        "between", "after", "since", "without", "under", "within", "along",
        "and", "or", "but", "so", "if", "because", "as", "what", "which",
        "who", "when", "where", "why", "how", "all", "any", "both", "each",
        "few", "more", "most", "other", "some", "such", "no", "nor", "not",
        "only", "own", "same", "than", "too", "very", "can", "will", "just",
        "should", "now", "i", "me", "my", "myself", "we", "our", "you", "your"
    }

    sig1 = [t for t in toks1 if t not in stop_words] or toks1
    sig2 = [t for t in toks2 if t not in stop_words] or toks2

    align_1 = sum(
        max((word_semantic_similarity(t1, t2) for t2 in sig2), default=0.0)
        for t1 in sig1
    ) / len(sig1)

    align_2 = sum(
        max((word_semantic_similarity(t2, t1) for t1 in sig1), default=0.0)
        for t2 in sig2
    ) / len(sig2)

    soft_score = (align_1 + align_2) / 2.0
    char_sim = difflib.SequenceMatcher(None, " ".join(sig1), " ".join(sig2)).ratio()
    lexical_score = (0.75 * soft_score) + (0.25 * char_sim)

    if dense_sim > 0.0:
        return (0.65 * dense_sim) + (0.35 * lexical_score)
    return lexical_score


# ── Observation Scoring & Retrieval ───────────────────────────────────────────

def score_observation_relevance(
    query_text: str,
    query_topics: List[str],
    query_entities: List[str],
    observation: Dict[str, Any]
) -> float:
    """
    Computes a match score (0.0 to 1.0) between a user query / signals
    and a stored observation using dense vector embeddings + topics/entities.
    Uses pre-computed vectors from memory/vectors.npz (Option B) for O(1) performance.
    """
    obs_id = observation.get("id")
    obs_text = observation.get("text", "")
    obs_topics = observation.get("topics", [])
    obs_entities = observation.get("entities", [])

    # 1. Text similarity (Dense embeddings + Lexical alignment)
    text_sim = semantic_text_similarity(query_text, obs_text)

    # 2. Topic similarity
    topic_sim = 0.0
    if query_topics and obs_topics:
        topic_sim = semantic_set_similarity(query_topics, obs_topics)
    elif query_topics and not obs_topics:
        topic_sim = semantic_set_similarity(query_topics, tokenize(obs_text))
    elif not query_topics and obs_topics:
        topic_sim = semantic_set_similarity(obs_topics, tokenize(query_text))

    # 3. Entity similarity
    entity_sim = 0.0
    if query_entities and obs_entities:
        entity_sim = semantic_set_similarity(query_entities, obs_entities)
    elif query_entities:
        entity_sim = semantic_set_similarity(query_entities, tokenize(obs_text))

    # 4. Dense representation from sidecar store or computed on the fly
    obs_vec = get_observation_vector(obs_id) if obs_id else None
    query_vec = embed_text(query_text)
    if obs_vec is not None and query_vec is not None:
        dense_overall = dense_vector_similarity(query_vec, obs_vec)
    else:
        obs_dense_repr = f"{obs_text} {' '.join(obs_topics)} {' '.join(obs_entities)}"
        dense_overall = dense_cosine_similarity(query_text, obs_dense_repr)

    # Weighted composite score
    total_score = (
        (0.40 * text_sim) +
        (0.25 * topic_sim) +
        (0.10 * entity_sim) +
        (0.25 * dense_overall)
    )
    return round(total_score, 4)


def retrieve_relevant_observations(
    query: str,
    observations: Optional[List[Dict[str, Any]]] = None,
    episode_ids: Optional[List[str]] = None,
    top_k: int = 5,
    threshold: float = 0.25
) -> List[Dict[str, Any]]:
    """
    Retrieves the top-k most semantically relevant observations for a query.
    """
    if observations is None:
        observations = load_all_observations()

    query_tokens = tokenize(query)
    scored = []
    for obs in observations:
        score = score_observation_relevance(
            query_text=query,
            query_topics=obs.get("topics", []),
            query_entities=obs.get("entities", []),
            observation=obs
        )
        direct_text_sim = semantic_text_similarity(query, obs.get("text", ""))
        final_score = max(score, direct_text_sim)

        if final_score >= threshold:
            scored.append({
                **obs,
                "_relevance_score": final_score
            })

    scored.sort(key=lambda x: x["_relevance_score"], reverse=True)
    return scored[:top_k]


# ── Episode Scoring & Retrieval ───────────────────────────────────────────────

def score_episode_relevance(
    query: str,
    episode: Dict[str, Any],
    observations_by_id: Dict[str, Dict[str, Any]],
    query_topics: Optional[List[str]] = None,
    query_entities: Optional[List[str]] = None
) -> Tuple[float, List[Dict[str, Any]]]:
    """
    Scores how relevant an episode is to a query using dense vector embeddings
    and episodic observation links.
    """
    ep_topics = episode.get("topics", [])
    ep_participants = episode.get("participants", [])
    ep_title = episode.get("title", "")
    related_obs_ids = episode.get("related_observations", [])

    if query_topics is None:
        query_topics = tokenize(query)
    if query_entities is None:
        query_entities = []

    # 1. Dense vector similarity against episode whole representation
    ep_dense_repr = f"{ep_title} {' '.join(ep_topics)} {' '.join(ep_participants)}"
    direct_dense_sim = dense_cosine_similarity(query, ep_dense_repr)

    # 2. Semantic match against episode title and topics
    title_topics = list(ep_topics) + [ep_title]
    topic_sim = semantic_set_similarity(query_topics, title_topics)

    # 3. Participant similarity
    participant_sim = 0.0
    if query_entities and ep_participants:
        participant_sim = semantic_set_similarity(query_entities, ep_participants)
    elif ep_participants:
        participant_sim = semantic_set_similarity(ep_participants, tokenize(query))

    # 4. Match against the episode's underlying observations
    member_scores = []
    for obs_id in related_obs_ids:
        obs = observations_by_id.get(obs_id)
        if obs:
            obs_score = score_observation_relevance(
                query_text=query,
                query_topics=query_topics,
                query_entities=query_entities,
                observation=obs
            )
            member_scores.append((obs_score, obs))

    member_scores.sort(key=lambda x: x[0], reverse=True)
    best_obs_score = member_scores[0][0] if member_scores else 0.0
    avg_top_obs_score = (
        sum(s for s, _ in member_scores[:2]) / min(2, len(member_scores))
        if member_scores else 0.0
    )

    # Composite episode score
    composite = (
        (0.35 * direct_dense_sim) +
        (0.25 * topic_sim) +
        (0.10 * participant_sim) +
        (0.20 * best_obs_score) +
        (0.10 * avg_top_obs_score)
    )

    relevant_members = [
        {**obs, "_relevance_score": s}
        for s, obs in member_scores
        if s >= 0.20
    ]

    return round(composite, 4), relevant_members


def retrieve_relevant_episodes(
    query: str,
    episodes: Optional[List[Dict[str, Any]]] = None,
    observations: Optional[List[Dict[str, Any]]] = None,
    query_topics: Optional[List[str]] = None,
    query_entities: Optional[List[str]] = None,
    top_k: int = 3,
    threshold: float = 0.30
) -> List[Dict[str, Any]]:
    """
    Retrieves the top-k most semantically relevant episodes for a query using dense embeddings.
    """
    if episodes is None:
        episodes = load_all_episodes()
    if observations is None:
        observations = load_all_observations()

    obs_map = {o["id"]: o for o in observations if "id" in o}

    scored_episodes = []
    for ep in episodes:
        score, members = score_episode_relevance(
            query=query,
            episode=ep,
            observations_by_id=obs_map,
            query_topics=query_topics,
            query_entities=query_entities
        )
        if score >= threshold:
            scored_episodes.append({
                **ep,
                "_relevance_score": score,
                "_relevant_observations": members[:3]
            })

    scored_episodes.sort(key=lambda x: x["_relevance_score"], reverse=True)
    return scored_episodes[:top_k]


# ── High-Level Working Context Retrieval ──────────────────────────────────────

def retrieve_context(
    query_or_message: str,
    conversation: Optional[List[Dict[str, str]]] = None,
    top_k_episodes: int = 2,
    top_k_observations: int = 4
) -> List[Dict[str, Any]]:
    """
    Main retrieval entry point for JAMES.

    Reconstructs working memory context for the incoming message:
    1. Finds semantically matching episodes using dense vector embeddings.
    2. Identifies specific relevant observations within those episodes.
    3. Returns a clean, structured working context ready for LLM prompt injection.
    """
    episodes = load_all_episodes()
    observations = load_all_observations()

    query = query_or_message.strip()
    if conversation:
        recent_user_turns = [
            turn.get("content", "")
            for turn in conversation[-2:]
            if turn.get("role") == "user"
        ]
        if recent_user_turns:
            query = f"{query} {' '.join(recent_user_turns)}"

    matched_episodes = retrieve_relevant_episodes(
        query=query,
        episodes=episodes,
        observations=observations,
        top_k=top_k_episodes,
        threshold=0.30
    )

    retrieved_context = []
    seen_obs_ids = set()

    for ep in matched_episodes:
        ep_entry = {
            "episode_id": ep.get("episode_id"),
            "title": ep.get("title"),
            "status": ep.get("status"),
            "topics": ep.get("topics", []),
            "participants": ep.get("participants", []),
            "score": ep.get("_relevance_score"),
            "observations": []
        }

        for member_obs in ep.get("_relevant_observations", []):
            obs_id = member_obs.get("id")
            if obs_id and obs_id not in seen_obs_ids:
                seen_obs_ids.add(obs_id)
                ep_entry["observations"].append({
                    "id": obs_id,
                    "text": member_obs.get("text"),
                    "timestamp": member_obs.get("timestamp"),
                    "topics": member_obs.get("topics", []),
                    "entities": member_obs.get("entities", []),
                    "intent": member_obs.get("intent", ""),
                    "score": member_obs.get("_relevance_score")
                })

        retrieved_context.append(ep_entry)

    if len(seen_obs_ids) < top_k_observations:
        standalone_top = retrieve_relevant_observations(
            query=query,
            observations=observations,
            top_k=top_k_observations - len(seen_obs_ids),
            threshold=0.35
        )
        for s_obs in standalone_top:
            if s_obs["id"] not in seen_obs_ids:
                seen_obs_ids.add(s_obs["id"])
                retrieved_context.append({
                    "episode_id": "standalone",
                    "title": "Related Observations",
                    "status": "active",
                    "topics": s_obs.get("topics", []),
                    "participants": s_obs.get("entities", []),
                    "score": s_obs.get("_relevance_score"),
                    "observations": [{
                        "id": s_obs["id"],
                        "text": s_obs.get("text"),
                        "timestamp": s_obs.get("timestamp"),
                        "topics": s_obs.get("topics", []),
                        "entities": s_obs.get("entities", []),
                        "intent": s_obs.get("intent", ""),
                        "score": s_obs.get("_relevance_score")
                    }]
                })

    return retrieved_context


def format_retrieved_context_for_prompt(retrieved_context: List[Dict[str, Any]]) -> str:
    """
    Formats the retrieved context list into a compact, readable string
    specifically matching the expected schema for llm/prompts.py:
    RETRIEVED INFORMATION:
    {retrieved_info}
    """
    if not retrieved_context:
        return "None"

    lines = []
    for ep in retrieved_context:
        title = ep.get("title", "Untitled Context")
        ep_id = ep.get("episode_id", "")
        topics = ", ".join(ep.get("topics", [])) or "None"
        participants = ", ".join(ep.get("participants", []))
        score = ep.get("score", 0.0)

        lines.append(f"Episode: [{ep_id}] \"{title}\" (Relevance: {score:.2f})")
        lines.append(f"  Topics: {topics}")
        if participants:
            lines.append(f"  Participants/Entities: {participants}")

        obs_list = ep.get("observations", [])
        if obs_list:
            lines.append("  Related Observations:")
            for obs in obs_list:
                obs_id = obs.get("id", "")
                text = obs.get("text", "").strip()
                intent = obs.get("intent", "")
                intent_str = f" [intent: {intent}]" if intent else ""
                lines.append(f"    - [{obs_id}]{intent_str} \"{text}\"")
        lines.append("")

    return "\n".join(lines).strip()
