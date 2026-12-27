"""
core/retrieval.py
-----------------
Clean, logic-based Retrieval Engine (V2) for JAMES.

Design principles:
1. Two orthogonal signals only:
   - Dense vector cosine similarity (BAAI/bge-small-en-v1.5 via core/embeddings.py)
   - Exact normalized keyword/set Jaccard overlap
2. Query features (embedding + tokens) are computed ONCE per request — never inside
   the candidate loop, and never derived from candidate observation metadata.
3. Observation discovery is independent of episode membership: all observations are
   searched directly so an episode can never hide a relevant memory.
4. No manual thesaurus clusters, no custom stemmer, no recursive word similarity,
   and no many-to-one soft-Jaccard inflation.
"""

import re
from typing import List, Dict, Any, Optional, Set, Iterable
from storage.db import load_all_episodes, load_all_observations
from core.embeddings import embed_text, get_observation_vector, dense_vector_similarity
from core.registry import canonicalize_term, get_active_aliases


_STOP_WORDS = {
    "the", "a", "an", "is", "are", "am", "was", "were", "be", "been", "being",
    "in", "on", "at", "to", "for", "with", "by", "about", "from", "into", "of",
    "and", "or", "but", "so", "if", "as", "what", "which", "who", "when",
    "where", "why", "how", "all", "any", "both", "each", "few", "more", "most",
    "other", "some", "no", "nor", "not", "only", "own", "same", "than", "too",
    "very", "can", "will", "just", "should", "now", "i", "me", "my", "myself",
    "we", "our", "you", "your", "it", "its", "this", "that", "these", "those",
}

_AMBIGUOUS_REFS = {"it", "that", "this", "they", "them", "those", "continue"}
_PURE_PRONOUNS = {"it", "they", "them", "those", "continue"}


# Safely converts any iterable into a list of stripped non-empty strings (ignoring None).
def clean_str_list(items: Optional[Iterable[Any]]) -> List[str]:
    cleaned: List[str] = []
    for item in (items or []):
        if item is None:
            continue
        s = str(item).strip()
        if s:
            cleaned.append(s)
    return cleaned


# Appends items into target in-place without case-insensitive duplicates or blank entries.
def append_unique_ci(target: List[str], items: Optional[Iterable[Any]]) -> None:
    seen = {str(x).strip().lower() for x in target if x is not None and str(x).strip()}
    for item in clean_str_list(items):
        key = item.lower()
        if key not in seen:
            seen.add(key)
            target.append(item)


# Splits text into lowercase alphanumeric tokens, removing stopwords and 1-char/numeric tokens,
# and normalizing common canonical aliases (e.g. k8s -> kubernetes, pg -> postgres).
def tokenize(text: str, aliases: Optional[Dict[str, str]] = None) -> Set[str]:
    if not text:
        return set()
    table = aliases if aliases is not None else get_active_aliases()
    raw = re.findall(r"[a-zA-Z0-9]+", text.lower())
    return {
        canonicalize_term(t, table)
        for t in raw
        if len(t) > 1 and not t.isdigit() and t not in _STOP_WORDS
    }


# Computes exact Jaccard similarity |A ∩ B| / |A ∪ B| on two collections of strings (case-insensitive).
def jaccard_similarity(items_a: Iterable[str], items_b: Iterable[str]) -> float:
    set_a = {str(x).lower().strip() for x in (items_a or []) if str(x).strip()}
    set_b = {str(x).lower().strip() for x in (items_b or []) if str(x).strip()}
    if not set_a or not set_b:
        return 0.0
    union = set_a | set_b
    return len(set_a & set_b) / len(union)


_GENERIC_ENTITY_TOKENS = {
    "smart", "system", "systems", "agent", "project", "app", "application",
    "tool", "bot", "device", "module", "platform", "service", "unit", "new",
    "teammate", "partner", "friend", "user", "client", "team",
}


# Returns True when an LLM-extracted intent represents a read-only question/lookup
# (handles phrasing variations like "inquiry", "inquiring", "inquiry/recalling", "asking").
def is_inquiry_intent(intent: str | None) -> bool:
    norm = (intent or "").strip().lower()
    if not norm:
        return False
    if norm in {"inquiring", "recalling", "reviewing", "querying", "asking", "inquiry"}:
        return True
    return any(tok in norm for tok in ("inquir", "recall", "query", "asking"))


# Computes token-level Jaccard similarity across two collections of phrases/entities
# so phrasing variations (e.g., "smart parking agent" vs "smart parking system") still match.
# When ignore_generic_entities=True, strips generic descriptor words ("smart", "agent", "system")
# so two unrelated projects ("smart fridge" vs "smart house") cannot match on adjectives alone.
def token_jaccard_similarity(
    items_a: Iterable[str],
    items_b: Iterable[str],
    ignore_generic_entities: bool = False,
    aliases: Optional[Dict[str, str]] = None,
) -> float:
    table = aliases if aliases is not None else get_active_aliases()
    tokens_a: Set[str] = set()
    for item in (items_a or []):
        tokens_a.update(tokenize(str(item), aliases=table))
    tokens_b: Set[str] = set()
    for item in (items_b or []):
        tokens_b.update(tokenize(str(item), aliases=table))

    if ignore_generic_entities:
        filtered_a = tokens_a - _GENERIC_ENTITY_TOKENS
        filtered_b = tokens_b - _GENERIC_ENTITY_TOKENS
        if not filtered_a or not filtered_b:
            return 0.0
        tokens_a, tokens_b = filtered_a, filtered_b

    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


# Detects conflicting named entities between an observation and an episode/candidate:
# True if zero specific tokens overlap OR if <=1 token overlaps (e.g. shared owner name)
# while >=2 brand-new entities clash against >=2 missing target entities.
def has_conflicting_entities(
    items_a: Optional[Iterable[Any]],
    items_b: Optional[Iterable[Any]],
    ignore_generic_entities: bool = True,
    aliases: Optional[Dict[str, str]] = None,
) -> bool:
    table = aliases if aliases is not None else get_active_aliases()
    tokens_a: Set[str] = set()
    for item in clean_str_list(items_a):
        tokens_a.update(tokenize(item, aliases=table))
    tokens_b: Set[str] = set()
    for item in clean_str_list(items_b):
        tokens_b.update(tokenize(item, aliases=table))

    if ignore_generic_entities:
        fa = tokens_a - _GENERIC_ENTITY_TOKENS
        fb = tokens_b - _GENERIC_ENTITY_TOKENS
        if fa and fb:
            tokens_a, tokens_b = fa, fb

    if not tokens_a or not tokens_b:
        return False

    shared = tokens_a & tokens_b
    if not shared:
        return True

    novel_a = tokens_a - tokens_b
    unseen_b = tokens_b - tokens_a
    if len(shared) <= 1 and len(novel_a) >= 2 and len(unseen_b) >= 2:
        return True
    return False


# Tokenizes a collection of strings into non-generic lowercase canonical tokens.
# When include_folded=True, also adds space/hyphen-folded forms for multi-word
# phrases (len >= 6) so "Sri Charan" matches "Sricharan".
def _specific_tokens(
    items: Optional[Iterable[Any]],
    aliases: Optional[Dict[str, str]] = None,
    include_folded: bool = False,
) -> Set[str]:
    table = aliases if aliases is not None else get_active_aliases()
    out: Set[str] = set()
    for item in clean_str_list(items):
        out.update(tokenize(item, aliases=table))
        if include_folded:
            parts = [p for p in re.findall(r"[a-zA-Z0-9]+", item.lower()) if len(p) > 1 and not p.isdigit()]
            if len(parts) >= 2:
                folded = "".join(parts)
                if len(folded) >= 6:
                    out.add(canonicalize_term(folded, table))
    return out - _GENERIC_ENTITY_TOKENS


# Returns True when two strings are within Damerau-Levenshtein distance 1
# (single insertion, deletion, substitution, or adjacent transposition).
# Restricted strictly to tokens of length >= 6 with the same starting character
# so short names/acronyms (e.g. ROS/RAM, Sid/Sri) and common rhymes never false-match.
def _is_fuzzy_anchor_match(a: str, b: str) -> bool:
    if a == b:
        return True
    la, lb = len(a), len(b)
    if la < 6 or lb < 6 or abs(la - lb) > 1 or a[0] != b[0]:
        return False
    # Equal length: 1 substitution OR 1 adjacent transposition
    if la == lb:
        diffs = [i for i in range(la) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        if len(diffs) == 2 and diffs[1] == diffs[0] + 1:
            i, j = diffs
            return a[i] == b[j] and a[j] == b[i]
        return False
    # Length differs by 1: 1 insertion/deletion
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    i = j = 0
    skipped = False
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
        elif not skipped:
            skipped = True
            j += 1
        else:
            return False
    return True


# Returns canonical target tokens from `tgt` that match any token in `src`
# exactly or via conservative typo tolerance (_is_fuzzy_anchor_match).
def _anchor_overlap(src: Set[str], tgt: Set[str]) -> Set[str]:
    exact = src & tgt
    if not src or not tgt:
        return exact
    matched = set(exact)
    rem_src = src - exact
    rem_tgt = tgt - exact
    for s in rem_src:
        if len(s) < 6:
            continue
        for t in rem_tgt:
            if _is_fuzzy_anchor_match(s, t):
                matched.add(t)
    return matched


# Counts in how many distinct candidates/episodes each specific token appears
# across topics and participants, so rare project names stand out from broad domains.
def compute_token_doc_freq(
    records: Optional[Iterable[Dict[str, Any]]],
    aliases: Optional[Dict[str, str]] = None,
) -> Dict[str, int]:
    table = aliases if aliases is not None else get_active_aliases()
    freq: Dict[str, int] = {}
    for rec in (records or []):
        toks = _specific_tokens(rec.get("topics"), aliases=table) | _specific_tokens(
            rec.get("participants"), aliases=table
        )
        for tok in toks:
            freq[tok] = freq.get(tok, 0) + 1
    return freq


# Finds specific (non-generic) tokens shared across topics and entities/participants.
# Highlights cross-field matches where a project name lands in `topics` on one side
# and `entities`/`participants` on the other (e.g. "eyantra" or "drone"), and tolerates
# multi-word name spacing ("Sri Charan" <-> "Sricharan") and 1-edit/transposition typos
# on longer tokens (len >= 6, e.g. "eynatra" <-> "eyantra").
def find_shared_anchor_tokens(
    obs_topics: Optional[Iterable[Any]],
    obs_entities: Optional[Iterable[Any]],
    target_topics: Optional[Iterable[Any]],
    target_entities: Optional[Iterable[Any]],
    aliases: Optional[Dict[str, str]] = None,
) -> Dict[str, List[str]]:
    table = aliases if aliases is not None else get_active_aliases()
    obs_t = _specific_tokens(obs_topics, aliases=table, include_folded=True)
    obs_e = _specific_tokens(obs_entities, aliases=table, include_folded=True)
    tgt_t = _specific_tokens(target_topics, aliases=table, include_folded=True)
    tgt_e = _specific_tokens(target_entities, aliases=table, include_folded=True)

    cross = _anchor_overlap(obs_t, tgt_e) | _anchor_overlap(obs_e, tgt_t)
    shared_topics = _anchor_overlap(obs_t, tgt_t)
    shared_entities = _anchor_overlap(obs_e, tgt_e)
    union_shared = _anchor_overlap(obs_t | obs_e, tgt_t | tgt_e)

    return {
        "cross": sorted(cross),
        "shared_topics": sorted(shared_topics),
        "shared_entities": sorted(shared_entities),
        "union": sorted(union_shared),
    }


# Computes the fraction of query tokens that appear in the target text.
def keyword_overlap_score(
    query_tokens: Set[str],
    target_text: str,
    aliases: Optional[Dict[str, str]] = None,
) -> float:
    if not query_tokens or not target_text:
        return 0.0
    target_tokens = tokenize(target_text, aliases=aliases)
    if not target_tokens:
        return 0.0
    return len(query_tokens & target_tokens) / len(query_tokens)


# Builds an immutable query representation (resolved text, dense vector, tokens) ONCE per request.
def prepare_query(
    query_or_message: str,
    conversation: Optional[List[Dict[str, str]]] = None,
    aliases: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    query = (query_or_message or "").strip()
    raw_words = re.findall(r"[a-zA-Z0-9]+", query.lower())

    # Only stitch previous user turn for very short queries or genuine unresolved pronouns
    # (prevents standalone sentences like "That restaurant on Main St was great" from bleeding).
    starts_with_demo = bool(raw_words and raw_words[0] in {"that", "this", "it", "they", "those"})
    needs_context = (
        len(raw_words) <= 4
        or (len(raw_words) <= 6 and (starts_with_demo or any(w in _PURE_PRONOUNS for w in raw_words)))
        or (len(raw_words) <= 10 and any(w in _PURE_PRONOUNS for w in raw_words))
    )
    if conversation and needs_context:
        prev_user_turns = [
            turn.get("content", "").strip()
            for turn in conversation[-2:]
            if turn.get("role") == "user" and turn.get("content", "").strip()
        ]
        if prev_user_turns:
            query = f"{prev_user_turns[-1]} {query}".strip()

    table = aliases if aliases is not None else get_active_aliases()
    return {
        "text": query,
        "vector": embed_text(query),
        "tokens": tokenize(query, aliases=table),
        "aliases": table,
    }


# Scores a single observation against a pre-computed query using dense vector similarity (75%)
# and exact keyword overlap (25%). Never derives query features from the candidate observation.
def score_observation(
    prepared_query: Dict[str, Any],
    observation: Dict[str, Any],
    w_dense: float = 0.75,
    w_lexical: float = 0.25,
    superseded_penalty: float = 0.45,
    question_penalty: float = 0.55,
) -> float:
    obs_id = observation.get("id")
    obs_text = str(observation.get("text") or "")
    obs_topics = clean_str_list(observation.get("topics"))
    obs_entities = clean_str_list(observation.get("entities"))

    obs_full_text = f"{obs_text} {' '.join(obs_topics)} {' '.join(obs_entities)}".strip()

    # 1. Dense cosine similarity (using pre-computed sidecar vector in vectors.npz when available)
    query_vec = prepared_query.get("vector")
    obs_vec = get_observation_vector(obs_id) if obs_id else None
    if obs_vec is None and obs_full_text:
        obs_vec = embed_text(obs_full_text)

    dense_sim = dense_vector_similarity(query_vec, obs_vec) if (query_vec is not None and obs_vec is not None) else 0.0

    # 2. Exact keyword recall of query terms
    lexical_sim = keyword_overlap_score(
        prepared_query.get("tokens", set()),
        obs_full_text,
        aliases=prepared_query.get("aliases"),
    )

    score = (w_dense * dense_sim) + (w_lexical * lexical_sim)

    # Anti-pollution guards:
    # 1. Down-weight superseded/outdated observations so current facts rank higher
    obs_meta = observation.get("metadata") or {}
    if isinstance(obs_meta, dict) and obs_meta.get("status") == "superseded":
        score *= superseded_penalty

    # 2. Down-weight short user questions ("inquiring"/"recalling"/"inquiry") so past questions
    #    do not crowd out actual fact-bearing observations
    if is_inquiry_intent(observation.get("intent")) and len(obs_text.split()) <= 12:
        score *= question_penalty

    return round(score, 4)


# Scores an episode against a pre-computed query using dense similarity (75%) and keyword overlap (25%).
# Embeds metadata["summary"] separately from the topic/entity bag to avoid vector dilution.
def score_episode(prepared_query: Dict[str, Any], episode: Dict[str, Any]) -> float:
    ep_title = str(episode.get("title") or "")
    ep_topics = clean_str_list(episode.get("topics"))
    ep_participants = clean_str_list(episode.get("participants"))
    ep_summary = str((episode.get("metadata") or {}).get("summary") or "")

    joined_topics = " / ".join(ep_topics)
    title_part = "" if ep_title == joined_topics else ep_title
    ep_repr = f"{title_part} {' '.join(ep_topics)} {' '.join(ep_participants)}".strip()

    if not ep_repr and not ep_summary:
        return 0.0

    query_vec = prepared_query.get("vector")
    meta_dense_sim = 0.0
    if ep_repr and query_vec is not None:
        ep_vec = embed_text(ep_repr)
        if ep_vec is not None:
            meta_dense_sim = dense_vector_similarity(query_vec, ep_vec)

    summary_dense_sim = 0.0
    if ep_summary and query_vec is not None:
        sum_vec = embed_text(ep_summary)
        if sum_vec is not None:
            summary_dense_sim = dense_vector_similarity(query_vec, sum_vec)

    dense_sim = max(meta_dense_sim, summary_dense_sim)
    lexical_sim = keyword_overlap_score(
        prepared_query.get("tokens", set()),
        f"{ep_repr} {ep_summary}".strip(),
        aliases=prepared_query.get("aliases"),
    )

    score = (0.75 * dense_sim) + (0.25 * lexical_sim)
    return round(score, 4)


# Searches all observations independently and returns the top-k matches above threshold.
def retrieve_relevant_observations(
    query: str,
    observations: Optional[List[Dict[str, Any]]] = None,
    top_k: int = 5,
    threshold: float = 0.25,
    prepared_query: Optional[Dict[str, Any]] = None,
    include_ineligible: bool = False,
) -> List[Dict[str, Any]]:
    from core.observation import is_observation_eligible, is_observation_expired

    if observations is None:
        observations = load_all_observations()

    pq = prepared_query or prepare_query(query)
    scored = []
    eligible_obs = [
        obs for obs in observations
        if include_ineligible or (is_observation_eligible(obs) and not is_observation_expired(obs))
    ]
    if not eligible_obs:
        return []

    # Vectorized single-BLAS matrix similarity across all eligible observations when available
    from core.embeddings import score_observation_vectors_batch
    dense_map = score_observation_vectors_batch(
        pq.get("vector"),
        [str(o.get("id")) for o in eligible_obs if o.get("id")],
    )
    pq_tokens = pq.get("tokens", set())
    pq_aliases = pq.get("aliases")

    for obs in eligible_obs:
        obs_id = obs.get("id")
        if obs_id and obs_id in dense_map:
            obs_text = str(obs.get("text") or "")
            obs_topics = clean_str_list(obs.get("topics"))
            obs_entities = clean_str_list(obs.get("entities"))
            obs_full_text = f"{obs_text} {' '.join(obs_topics)} {' '.join(obs_entities)}".strip()
            lexical_sim = keyword_overlap_score(pq_tokens, obs_full_text, aliases=pq_aliases)
            score = (0.75 * dense_map[obs_id]) + (0.25 * lexical_sim)
            obs_meta = obs.get("metadata") or {}
            if isinstance(obs_meta, dict) and obs_meta.get("status") == "superseded":
                score *= 0.45
            if is_inquiry_intent(obs.get("intent")) and len(obs_text.split()) <= 12:
                score *= 0.55
            score = round(score, 4)
        else:
            score = score_observation(pq, obs)
        if score >= threshold:
            scored.append({**obs, "_relevance_score": score})

    scored.sort(key=lambda x: x["_relevance_score"], reverse=True)
    return scored[:top_k]


# Searches all episodes and returns the top-k episodes above threshold.
def retrieve_relevant_episodes(
    query: str,
    episodes: Optional[List[Dict[str, Any]]] = None,
    top_k: int = 3,
    threshold: float = 0.25,
    prepared_query: Optional[Dict[str, Any]] = None
) -> List[Dict[str, Any]]:
    if episodes is None:
        episodes = load_all_episodes()

    pq = prepared_query or prepare_query(query)
    scored = []
    for ep in episodes:
        score = score_episode(pq, ep)
        if score >= threshold:
            scored.append({**ep, "_relevance_score": score})

    scored.sort(key=lambda x: x["_relevance_score"], reverse=True)
    return scored[:top_k]


# Main retrieval entry point for JAMES:
# 1. Prepares the query once.
# 2. Searches all observations AND all episodes independently (so neither gates the other).
# 3. Merges matched observations with their parent episodes, plus any directly matched episodes
#    (preserving episode-level knowledge even if member observations are missing).
def retrieve_context(
    query_or_message: str,
    conversation: Optional[List[Dict[str, str]]] = None,
    top_k_episodes: int = 2,
    top_k_observations: int = 4,
    include_ineligible: bool = False,
    prepared_query: Optional[Dict[str, Any]] = None,
    episodes: Optional[List[Dict[str, Any]]] = None,
    observations: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    from core.observation import is_observation_eligible, is_observation_expired

    if episodes is None:
        episodes = load_all_episodes()
    if observations is None:
        observations = load_all_observations()
    active_observations = (
        observations
        if include_ineligible
        else [o for o in observations if is_observation_eligible(o) and not is_observation_expired(o)]
    )

    pq = prepared_query if prepared_query is not None else prepare_query(query_or_message, conversation=conversation)

    # 1. Independent observation search (excludes ineligible/expired by default; Candidates never queried)
    top_obs = retrieve_relevant_observations(
        query=pq["text"],
        observations=active_observations,
        top_k=top_k_observations,
        threshold=0.28,
        prepared_query=pq,
        include_ineligible=include_ineligible,
    )

    # 2. Independent episode search
    top_eps = retrieve_relevant_episodes(
        query=pq["text"],
        episodes=episodes,
        top_k=top_k_episodes,
        threshold=0.28,
        prepared_query=pq
    )

    if not top_obs and not top_eps:
        return []

    # Lookup maps (O(1) lookups; reuse already-computed scores)
    obs_by_id: Dict[str, Dict[str, Any]] = {
        o["id"]: o for o in observations if o.get("id")
    }
    ep_by_id: Dict[str, Dict[str, Any]] = {
        e["episode_id"]: e for e in episodes if e.get("episode_id")
    }
    ep_score_map: Dict[str, float] = {
        e["episode_id"]: float(e.get("_relevance_score", 0.0))
        for e in top_eps if e.get("episode_id")
    }
    obs_score_map: Dict[str, float] = {
        o["id"]: float(o.get("_relevance_score", 0.0))
        for o in top_obs if o.get("id")
    }
    obs_to_episode: Dict[str, Dict[str, Any]] = {}
    for ep in episodes:
        for oid in ep.get("related_observations", []):
            obs_to_episode[oid] = ep

    grouped: Dict[str, Dict[str, Any]] = {}

    # Add matched observations, enriched with their parent episode
    for obs in top_obs:
        obs_id = obs.get("id")
        parent_ep = obs_to_episode.get(obs_id)
        group_key = parent_ep.get("episode_id") if parent_ep else "standalone"

        if group_key not in grouped:
            if parent_ep:
                ep_id_val = parent_ep.get("episode_id")
                if ep_id_val in ep_score_map:
                    ep_score = ep_score_map[ep_id_val]
                else:
                    ep_score = score_episode(pq, parent_ep)
                    ep_score_map[ep_id_val] = ep_score
                ep_meta = parent_ep.get("metadata") or {}
                grouped[group_key] = {
                    "episode_id": ep_id_val,
                    "title": parent_ep.get("title"),
                    "status": parent_ep.get("status"),
                    "summary": ep_meta.get("summary", ""),
                    "past_participants": ep_meta.get("past_participants", []),
                    "topics": parent_ep.get("topics", []),
                    "participants": parent_ep.get("participants", []),
                    "score": max(ep_score, obs["_relevance_score"]),
                    "observations": [],
                }
            else:
                grouped[group_key] = {
                    "episode_id": "standalone",
                    "title": "Related Observations",
                    "status": "active",
                    "topics": obs.get("topics", []),
                    "participants": obs.get("entities", []),
                    "score": obs["_relevance_score"],
                    "observations": [],
                }

        obs_meta = obs.get("metadata") or {}
        grouped[group_key]["observations"].append({
            "id": obs_id,
            "text": obs.get("text"),
            "timestamp": obs.get("timestamp"),
            "topics": obs.get("topics", []),
            "entities": obs.get("entities", []),
            "intent": obs.get("intent", ""),
            "status": obs_meta.get("status", "active"),
            "superseded_by": obs_meta.get("superseded_by"),
            "score": obs["_relevance_score"],
        })

    # Add directly matched episodes that were not already represented via top_obs
    max_expanded_members = max(top_k_observations, 6)
    for ep in top_eps:
        ep_id = ep.get("episode_id")
        if ep_id and ep_id not in grouped:
            ep_obs_list = []
            for oid in ep.get("related_observations", []):
                member = obs_by_id.get(oid)
                if not member:
                    continue
                if not include_ineligible and (not is_observation_eligible(member) or is_observation_expired(member)):
                    continue
                m_meta = member.get("metadata") or {}
                m_score = obs_score_map.get(oid)
                if m_score is None:
                    m_score = score_observation(pq, member)
                    obs_score_map[oid] = m_score
                ep_obs_list.append({
                    "id": oid,
                    "text": member.get("text"),
                    "timestamp": member.get("timestamp"),
                    "topics": member.get("topics", []),
                    "entities": member.get("entities", []),
                    "intent": member.get("intent", ""),
                    "status": m_meta.get("status", "active"),
                    "superseded_by": m_meta.get("superseded_by"),
                    "score": m_score,
                })
            if len(ep_obs_list) > max_expanded_members:
                # Preserve founding obs + highest-scoring remaining observations
                first = ep_obs_list[0]
                rest = sorted(ep_obs_list[1:], key=lambda o: o["score"], reverse=True)[: max_expanded_members - 1]
                ep_obs_list = [first] + rest
            ep_meta = ep.get("metadata") or {}
            grouped[ep_id] = {
                "episode_id": ep_id,
                "title": ep.get("title"),
                "status": ep.get("status"),
                "summary": ep_meta.get("summary", ""),
                "past_participants": ep_meta.get("past_participants", []),
                "topics": ep.get("topics", []),
                "participants": ep.get("participants", []),
                "score": ep.get("_relevance_score", 0.0),
                "observations": ep_obs_list,
            }

    # Guarantee each matched episode retains its founding observation (if eligible & unexpired)
    for ep_id, entry in grouped.items():
        if ep_id == "standalone":
            continue
        parent_ep = ep_by_id.get(ep_id)
        if not parent_ep or not parent_ep.get("related_observations"):
            continue
        seen_ids = {o.get("id") for o in entry["observations"]}
        origin_id = parent_ep["related_observations"][0]
        if origin_id not in seen_ids and origin_id in obs_by_id:
            origin_obs = obs_by_id[origin_id]
            if not include_ineligible and (not is_observation_eligible(origin_obs) or is_observation_expired(origin_obs)):
                continue
            o_meta = origin_obs.get("metadata") or {}
            o_score = obs_score_map.get(origin_id)
            if o_score is None:
                o_score = score_observation(pq, origin_obs)
            entry["observations"].append({
                "id": origin_id,
                "text": origin_obs.get("text"),
                "timestamp": origin_obs.get("timestamp"),
                "topics": origin_obs.get("topics", []),
                "entities": origin_obs.get("entities", []),
                "intent": origin_obs.get("intent", ""),
                "status": o_meta.get("status", "active"),
                "superseded_by": o_meta.get("superseded_by"),
                "score": o_score,
            })

    results = list(grouped.values())
    results.sort(key=lambda x: x["score"], reverse=True)
    return results[: max(1, top_k_episodes + 1)]


# Formats retrieved stable memory, episodes, and observations into a readable text block.
def format_retrieved_context_for_prompt(
    retrieved_context: List[Dict[str, Any]],
    include_history: bool = False,
    stable_items: Optional[List[Dict[str, Any]]] = None,
) -> str:
    if not retrieved_context and not stable_items:
        return "None"

    lines = []
    if stable_items:
        lines.append("Stable User Memory (durable facts & preferences):")
        for item in stable_items:
            cat = item.get("category", "fact")
            txt = str(item.get("text") or "").strip()
            sid = item.get("id", "")
            pin_tag = " [pinned]" if item.get("pinned") else ""
            lines.append(f"  - [{sid} | {cat}{pin_tag}] \"{txt}\"")
        lines.append("")

    for ep in (retrieved_context or []):
        title = ep.get("title", "Untitled Context")
        ep_id = ep.get("episode_id", "")
        topics = ", ".join(ep.get("topics", [])) or "None"
        participants = ", ".join(ep.get("participants", []))
        score = ep.get("score", 0.0)

        lines.append(f"Episode: [{ep_id}] \"{title}\" (Relevance: {score:.2f})")
        if ep.get("summary"):
            lines.append(f"  Summary (so far): {ep['summary']}")
        lines.append(f"  Topics: {topics}")
        if participants:
            lines.append(f"  Active Participants/Entities: {participants}")
        if ep.get("past_participants"):
            lines.append(f"  Past Participants/Entities (replaced): {', '.join(ep['past_participants'])}")

        obs_list = sorted(
            ep.get("observations", []),
            key=lambda o: o.get("timestamp") or ""
        )
        active_obs = [o for o in obs_list if o.get("status") != "superseded"]
        superseded_obs = [o for o in obs_list if o.get("status") == "superseded"]

        if active_obs:
            lines.append("  Current Observations (chronological):")
            for obs in active_obs:
                obs_id = obs.get("id", "")
                ts = obs.get("timestamp", "")
                ts_str = f" | {ts}" if ts else ""
                text = obs.get("text", "").strip()
                intent = obs.get("intent", "")
                intent_str = f" [intent: {intent}]" if intent else ""
                lines.append(f"    - [{obs_id}{ts_str}]{intent_str} \"{text}\"")

        if include_history and superseded_obs:
            lines.append("  Superseded History (outdated):")
            for obs in superseded_obs:
                obs_id = obs.get("id", "")
                ts = obs.get("timestamp", "")
                ts_str = f" | {ts}" if ts else ""
                text = obs.get("text", "").strip()
                by_id = obs.get("superseded_by")
                sup_flag = f" [SUPERSEDED by {by_id}]" if by_id else " [SUPERSEDED]"
                lines.append(f"    - [{obs_id}{ts_str}]{sup_flag} \"{text}\"")
        elif superseded_obs:
            lines.append(f"  Superseded History: {len(superseded_obs)} outdated observation(s) hidden (pass include_history=True to view).")
        lines.append("")

    return "\n".join(lines).strip()
