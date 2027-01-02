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
import numpy as np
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

_SMALLTALK_PHRASES = {
    "hey", "hi", "hello", "yo", "ok", "okay", "thanks", "thank you", "thx",
    "cool", "got it", "yes", "no", "yep", "nope", "sure", "bye", "goodbye",
}

_HISTORY_TOKENS = {
    "earlier", "previous", "previously", "former", "formerly", "original",
    "originally", "before", "old", "older", "prior", "replaced", "replacement",
    "switched", "changed", "history", "timeline", "superseded", "outdated",
}
_HISTORY_PHRASES = ("used to", "before that", "what was")

_ANAPHORIC_TOKENS = _HISTORY_TOKENS | {
    "it", "its", "they", "them", "their", "theirs", "he", "him", "his",
    "she", "her", "hers", "such", "same", "both", "we", "our", "us", "ours",
    "another", "other", "updated", "again", "reason", "why",
}
_GENERIC_REF_NOUNS = {
    "one", "ones", "system", "project", "setup", "camera", "issue",
    "data", "resolution", "fps", "team", "deadline", "budget",
}
_DEICTIC_WORDS = {"this", "that", "these", "those"}
_STANDALONE_DEICTIC_FOLLOWERS = {
    "is", "was", "were", "are", "has", "had", "have", "can", "could",
    "will", "would", "should", "do", "did", "does", "works", "means",
    "to", "for", "with", "from", "on", "in", "of", "or", "and", "instead",
}

_HISTORY_PROTOTYPES = (
    "what was the previous or original value before it changed",
    "explain the history and earlier replaced version",
)
_META_PROTOTYPES = (
    "check memory notes or search context again",
    "what else did we discuss or decide earlier",
    "sorry I meant my other project instead",
)
_PROTO_CACHE: dict[str, list[np.ndarray]] = {}


def _max_prototype_sim(query_vec: Optional[np.ndarray], proto_key: str, texts: tuple[str, ...]) -> float:
    if query_vec is None:
        return 0.0
    vecs = _PROTO_CACHE.get(proto_key)
    if vecs is None:
        vecs = [v for v in (embed_text(t) for t in texts) if v is not None]
        _PROTO_CACHE[proto_key] = vecs
    return max((dense_vector_similarity(query_vec, v) for v in vecs), default=0.0)


def _is_smalltalk_text(text: str) -> bool:
    words = re.findall(r"[a-z]+", (text or "").lower())
    return bool(words) and len(words) <= 3 and (" ".join(words) in _SMALLTALK_PHRASES)


def _is_meta_recall(text: str, query_vec: Optional[np.ndarray] = None) -> bool:
    clean = (text or "").strip().lower()
    if not clean:
        return False
    words = re.findall(r"[a-z0-9]+", clean)
    if len(words) <= 10:
        joined = " ".join(words)
        if joined.startswith(("i meant", "no i meant", "sorry i meant", "try again", "check again", "tell me again")):
            return True
        if joined in {"what else", "anything else"}:
            return True
        if "again" in words and bool(set(words) & {"check", "search", "look", "read", "scan", "verify", "memory", "notes", "history"}):
            return True
        qv = query_vec if query_vec is not None else embed_text(clean)
        if _max_prototype_sim(qv, "meta", _META_PROTOTYPES) >= 0.62:
            return True
    return False


def wants_history_context(
    query_or_message: str,
    conversation: Optional[List[Dict[str, str]]] = None,
    query_vec: Optional[np.ndarray] = None,
) -> bool:
    """Return True when querying earlier, replaced, or historical states via cues + prototype similarity."""
    text = (query_or_message or "").strip()
    if not text:
        return False
    low = text.lower()
    words = re.findall(r"[a-z0-9]+", low)
    if (set(words) & _HISTORY_TOKENS) or any(p in low for p in _HISTORY_PHRASES):
        return True
    qv = query_vec if query_vec is not None else embed_text(text)
    if _max_prototype_sim(qv, "history", _HISTORY_PROTOTYPES) >= 0.56:
        return True

    if conversation and (len(words) <= 5 or _is_meta_recall(text, query_vec=qv)):
        user_turns = [
            str(t.get("content") or "").strip()
            for t in conversation[-6:]
            if isinstance(t, dict) and t.get("role") == "user" and str(t.get("content") or "").strip()
        ]
        for prev in user_turns[-2:]:
            prev_low = prev.lower()
            if (set(re.findall(r"[a-z0-9]+", prev_low)) & _HISTORY_TOKENS) or any(p in prev_low for p in _HISTORY_PHRASES):
                return True
            if _max_prototype_sim(embed_text(prev), "history", _HISTORY_PROTOTYPES) >= 0.56:
                return True
    return False


def _needs_thread_context(
    query: str,
    query_vec: Optional[np.ndarray] = None,
    prev_anchor_vec: Optional[np.ndarray] = None,
) -> bool:
    """Return True when query relies on surrounding conversation to identify its subject."""
    clean = (query or "").strip()
    if not clean:
        return False
    low = clean.lower()
    raw_words = re.findall(r"[a-zA-Z0-9]+", low)
    word_set = set(raw_words)
    if len(raw_words) <= 5 or (len(raw_words) <= 7 and (word_set & _DEICTIC_WORDS)):
        return True
    if _is_meta_recall(clean, query_vec=query_vec) or (word_set & _ANAPHORIC_TOKENS):
        return True
    if any(p in low for p in ("did i", "didn't i", "didnt i", "didnt u", "didn't u", "did u")):
        return True
    for idx, w in enumerate(raw_words):
        nxt = raw_words[idx + 1] if idx + 1 < len(raw_words) else ""
        if w == "the" and nxt in _GENERIC_REF_NOUNS:
            return True
        if w in _DEICTIC_WORDS:
            if not nxt or nxt in _GENERIC_REF_NOUNS or nxt in _STANDALONE_DEICTIC_FOLLOWERS:
                return True
            if query_vec is not None and prev_anchor_vec is not None:
                if dense_vector_similarity(query_vec, prev_anchor_vec) >= 0.25:
                    return True
    return False


def _extract_thread_anchors(
    conversation: Optional[List[Dict[str, str]]],
    current_query: str = "",
    aliases: Optional[Dict[str, str]] = None,
    max_turns: int = 12,
    max_anchors: int = 3,
) -> List[str]:
    """Walk backwards through user-only turns to recover the active thread subject.

    Prioritizes keeping the founding topic-bearing user turn alongside recent follow-ups
    so chains of 2-3 follow-up questions don't push the project subject out of window.
    Assistant replies are always ignored.
    """
    if not conversation or not isinstance(conversation, list):
        return []
    curr_norm = (current_query or "").strip().lower()
    candidates: List[str] = []
    for turn in reversed(conversation[-max_turns:]):
        if not isinstance(turn, dict) or turn.get("role") != "user":
            continue
        txt = str(turn.get("content") or "").strip()
        if not txt or txt.lower() == curr_norm:
            continue
        if _is_smalltalk_text(txt) or _is_meta_recall(txt):
            continue
        toks = extract_query_content_tokens(txt, aliases=aliases)
        if len(toks) < 2:
            continue
        candidates.append(txt[:280])

    if not candidates:
        return []
    if len(candidates) <= max_anchors:
        candidates.reverse()
        return candidates

    # Keep the (max_anchors - 1) most recent turns PLUS the earliest standalone topic turn
    # (one without unresolved followup cues) in this window so multi-turn follow-ups retain their anchor.
    recent_slice = candidates[: max_anchors - 1]
    older_anchor = next(
        (c for c in candidates[max_anchors - 1 :] if not _needs_thread_context(c)),
        candidates[max_anchors - 1],
    )
    selected = list(recent_slice) + [older_anchor]
    selected.reverse()
    return selected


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


# Conversational meta-words that dilute query keyword recall ("did I tell...", "planning to...")
_QUERY_META_WORDS = {
    "did", "does", "do", "had", "has", "have", "would", "could", "should",
    "tell", "told", "say", "said", "mention", "mentioned", "ask", "asked",
    "planning", "planned", "plan", "check", "remember", "recall", "discussed",
    "discuss", "give", "explain", "know", "think", "mean", "meant", "want",
    "wanted", "need", "needed", "requirement", "requirements", "req", "reqs",
    "able", "going", "actually", "really", "over", "use", "using", "used",
    "make", "made", "still", "yet", "already", "earlier", "eariler", "previous",
    "previously", "old", "before", "why", "reason", "replacement", "replaced",
    "changed", "switched", "updated", "update", "transfer", "weere",
}


# Strips purely conversational meta verbs from query tokens when domain tokens remain
# so specific keywords (e.g. "ethernet", "eyantra", "30fps") aren't drowned out by filler.
def extract_query_content_tokens(text: str, aliases: Optional[Dict[str, str]] = None) -> Set[str]:
    base = tokenize(text, aliases=aliases)
    if not base:
        return base
    content = base - _QUERY_META_WORDS
    return content if content else base


# Computes exact-match + rare-term specificity bonus for lexical hits against a corpus.
def rare_term_match_bonus(
    query_tokens: Set[str],
    target_text: str,
    token_df: Optional[Dict[str, int]] = None,
    corpus_size: int = 0,
    aliases: Optional[Dict[str, str]] = None,
) -> float:
    if not query_tokens or not target_text or not token_df:
        return 0.0
    target_tokens = tokenize(target_text, aliases=aliases)
    shared = query_tokens & target_tokens
    if not shared:
        return 0.0
    rare_cutoff = max(2, corpus_size // 6) if corpus_size >= 6 else 1
    rare_hits = [
        t for t in shared
        if len(t) >= 4
        and t not in _GENERIC_ENTITY_TOKENS
        and t not in _QUERY_META_WORDS
        and 1 <= token_df.get(t, 0) <= rare_cutoff
    ]
    if not rare_hits:
        return 0.0
    return min(0.30, 0.24 + 0.06 * (len(rare_hits) - 1))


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
# Retains the raw direct query alongside thread-resolved context so topic switches are never polluted.
def prepare_query(
    query_or_message: str,
    conversation: Optional[List[Dict[str, str]]] = None,
    aliases: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    direct_text = (query_or_message or "").strip()
    table = aliases if aliases is not None else get_active_aliases()
    direct_vector = embed_text(direct_text) if direct_text else None
    direct_tokens = extract_query_content_tokens(direct_text, aliases=table)

    resolved_text = direct_text
    used_thread = False
    anchors: List[str] = []

    if conversation:
        anchors = _extract_thread_anchors(
            conversation,
            current_query=direct_text,
            aliases=table,
        )
        prev_vec = embed_text(anchors[-1]) if anchors else None
        if anchors and _needs_thread_context(direct_text, query_vec=direct_vector, prev_anchor_vec=prev_vec):
            resolved_text = f"{' '.join(anchors)} {direct_text}".strip()
            used_thread = True
        else:
            anchors = []

    if used_thread:
        resolved_vector = embed_text(resolved_text)
        resolved_tokens = extract_query_content_tokens(resolved_text, aliases=table)
    else:
        resolved_vector = direct_vector
        resolved_tokens = direct_tokens

    return {
        "text": resolved_text,
        "vector": resolved_vector,
        "tokens": resolved_tokens,
        "direct_text": direct_text,
        "direct_vector": direct_vector,
        "direct_tokens": direct_tokens,
        "thread_anchors": anchors,
        "used_thread_context": used_thread,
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
    superseded_penalty: float = 0.45,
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

    # Precompute corpus token doc-freq once so rare domain terms (e.g. "ethernet")
    # aren't diluted by conversational phrasing ("did I not tell...")
    token_df: Dict[str, int] = {}
    obs_texts_and_toks: List[tuple[Dict[str, Any], str, Set[str]]] = []
    active_rare_hits: Set[str] = set()
    for obs in eligible_obs:
        obs_text = str(obs.get("text") or "")
        obs_topics = clean_str_list(obs.get("topics"))
        obs_entities = clean_str_list(obs.get("entities"))
        obs_full_text = f"{obs_text} {' '.join(obs_topics)} {' '.join(obs_entities)}".strip()
        toks = tokenize(obs_full_text, aliases=pq_aliases)
        for t in toks:
            token_df[t] = token_df.get(t, 0) + 1
        obs_meta = obs.get("metadata") or {}
        if not (isinstance(obs_meta, dict) and obs_meta.get("status") == "superseded"):
            active_rare_hits.update(toks & pq_tokens)
        obs_texts_and_toks.append((obs, obs_full_text, toks))

    corpus_size = len(eligible_obs)
    for obs, obs_full_text, toks in obs_texts_and_toks:
        obs_id = obs.get("id")
        rare_bonus = rare_term_match_bonus(
            pq_tokens,
            obs_full_text,
            token_df=token_df,
            corpus_size=corpus_size,
            aliases=pq_aliases,
        )
        obs_text = str(obs.get("text") or "")
        if obs_id and obs_id in dense_map:
            lexical_sim = keyword_overlap_score(pq_tokens, obs_full_text, aliases=pq_aliases)
            score = (0.75 * dense_map[obs_id]) + (0.25 * lexical_sim) + rare_bonus
            obs_meta = obs.get("metadata") or {}
            if isinstance(obs_meta, dict) and obs_meta.get("status") == "superseded":
                # Keep full penalty if an active obs already covers the queried rare term(s),
                # but relax slightly when a superseded bundle holds the ONLY matching rare detail (e.g. ethernet)
                unique_to_superseded = rare_bonus > 0 and bool(
                    {t for t in (toks & pq_tokens) if len(t) >= 4 and t not in _GENERIC_ENTITY_TOKENS} - active_rare_hits
                )
                eff_pen = max(superseded_penalty, 0.80) if unique_to_superseded else superseded_penalty
                score *= eff_pen
            if is_inquiry_intent(obs.get("intent")) and len(obs_text.split()) <= 12:
                score *= 0.55
            score = round(score, 4)
        else:
            score = score_observation(pq, obs, superseded_penalty=superseded_penalty)
            if rare_bonus > 0:
                score = round(score + rare_bonus, 4)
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


def _has_unreplaced_clauses(
    obs: Dict[str, Any],
    obs_by_id: Dict[str, Dict[str, Any]],
    aliases: Optional[Dict[str, str]] = None,
) -> bool:
    """True when a superseded multi-spec note carries >= 3 domain terms not covered by its replacement
    (e.g. a 4-feature bundle where only 4k -> 1080p was overridden, leaving ethernet & IR active)."""
    meta = obs.get("metadata") or {}
    if meta.get("status") != "superseded":
        return False
    sup_by = meta.get("superseded_by")
    repl = obs_by_id.get(sup_by) if sup_by else None
    if not repl:
        return False
    obs_toks = (tokenize(str(obs.get("text") or ""), aliases=aliases) - _GENERIC_ENTITY_TOKENS) - _QUERY_META_WORDS
    repl_toks = tokenize(str(repl.get("text") or ""), aliases=aliases)
    leftover = obs_toks - repl_toks
    return len(leftover) >= 3


def _obs_to_ctx_item(obs: Dict[str, Any], score: float, partial_superseded: bool = False) -> Dict[str, Any]:
    obs_meta = obs.get("metadata") or {}
    return {
        "id": obs.get("id"),
        "text": obs.get("text"),
        "timestamp": obs.get("timestamp"),
        "topics": obs.get("topics", []),
        "entities": obs.get("entities", []),
        "intent": obs.get("intent", ""),
        "status": obs_meta.get("status", "active"),
        "superseded_by": obs_meta.get("superseded_by"),
        "superseded_at": obs_meta.get("superseded_at"),
        "partial_superseded": partial_superseded,
        "score": score,
    }


def _select_active_query_view(
    pq: Dict[str, Any],
    active_observations: List[Dict[str, Any]],
    episodes: List[Dict[str, Any]],
    sup_penalty: float,
    include_ineligible: bool,
) -> Dict[str, Any]:
    """Use direct query when it clearly names a stored topic (preventing thread bleed on topic switch);
    otherwise use the conversation-anchored query view when available."""
    if not pq.get("used_thread_context"):
        return pq
    direct_toks = pq.get("direct_tokens") or set()
    direct_vec = pq.get("direct_vector")
    if len(direct_toks) < 2 or direct_vec is None or _is_meta_recall(pq.get("direct_text") or "", query_vec=direct_vec):
        return pq

    pq_direct = {
        "text": pq.get("direct_text") or pq["text"],
        "vector": direct_vec,
        "tokens": direct_toks,
        "aliases": pq.get("aliases"),
    }
    direct_obs = retrieve_relevant_observations(
        query=pq_direct["text"],
        observations=active_observations,
        top_k=1,
        threshold=0.48,
        prepared_query=pq_direct,
        include_ineligible=include_ineligible,
        superseded_penalty=sup_penalty,
    )
    direct_eps = retrieve_relevant_episodes(
        query=pq_direct["text"],
        episodes=episodes,
        top_k=1,
        threshold=0.48,
        prepared_query=pq_direct,
    )
    if direct_obs or direct_eps:
        return pq_direct
    return pq


# Main retrieval entry point for JAMES:
# 1. Prepares the query once (keeping both direct & conversation-anchored views).
# 2. Probes direct match first on topic switches, falling back to thread context on follow-ups/misses.
# 3. Searches all observations AND all episodes independently (so neither gates the other).
# 4. Expands episode members & superseded chains when include_history=True.
def retrieve_context(
    query_or_message: str,
    conversation: Optional[List[Dict[str, str]]] = None,
    top_k_episodes: int = 2,
    top_k_observations: int = 4,
    include_ineligible: bool = False,
    prepared_query: Optional[Dict[str, Any]] = None,
    episodes: Optional[List[Dict[str, Any]]] = None,
    observations: Optional[List[Dict[str, Any]]] = None,
    include_history: bool = False,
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
    sup_penalty = 0.90 if include_history else 0.45
    active_pq = _select_active_query_view(
        pq=pq,
        active_observations=active_observations,
        episodes=episodes,
        sup_penalty=sup_penalty,
        include_ineligible=include_ineligible,
    )

    # 1. Independent observation search (excludes ineligible/expired by default; Candidates never queried)
    top_obs = retrieve_relevant_observations(
        query=active_pq["text"],
        observations=active_observations,
        top_k=top_k_observations,
        threshold=0.28,
        prepared_query=active_pq,
        include_ineligible=include_ineligible,
        superseded_penalty=sup_penalty,
    )

    # 2. Independent episode search
    top_eps = retrieve_relevant_episodes(
        query=active_pq["text"],
        episodes=episodes,
        top_k=top_k_episodes,
        threshold=0.28,
        prepared_query=active_pq,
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
                    ep_score = score_episode(active_pq, parent_ep)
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

        grouped[group_key]["observations"].append(_obs_to_ctx_item(obs, obs["_relevance_score"]))

    # Add directly matched episodes that were not already represented via top_obs
    max_expanded_members = max(top_k_observations, 10 if include_history else 8)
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
                m_score = obs_score_map.get(oid)
                if m_score is None:
                    m_score = score_observation(active_pq, member, superseded_penalty=sup_penalty)
                    obs_score_map[oid] = m_score
                is_partial = _has_unreplaced_clauses(member, obs_by_id, aliases=pq.get("aliases"))
                ep_obs_list.append(_obs_to_ctx_item(member, m_score, partial_superseded=is_partial))
            if len(ep_obs_list) > max_expanded_members:
                # Prioritize partially superseded siblings and highest-relevance members (no blind index-0 chatter)
                first = ep_obs_list[0]
                ranked_rest = sorted(
                    ep_obs_list[1:],
                    key=lambda o: (1 if o.get("partial_superseded") else 0, o["score"]),
                    reverse=True,
                )
                if first.get("score", 0.0) >= 0.12 or first.get("partial_superseded") or include_history:
                    chosen = [first] + ranked_rest[: max_expanded_members - 1]
                else:
                    chosen = sorted(
                        ep_obs_list,
                        key=lambda o: (1 if o.get("partial_superseded") else 0, o["score"]),
                        reverse=True,
                    )[:max_expanded_members]
                ep_obs_list = chosen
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

    # Also expand unreplaced multi-spec superseded notes & founding obs in every matched episode
    max_expanded_members = max(top_k_observations, 10 if include_history else 8)
    for ep_id, entry in grouped.items():
        if ep_id == "standalone":
            continue
        parent_ep = ep_by_id.get(ep_id)
        if not parent_ep or not parent_ep.get("related_observations"):
            continue
        seen_ids = {o.get("id") for o in entry["observations"]}
        rel_ids = parent_ep["related_observations"]
        # Mark existing items if they are partial-supersession bundles
        for item in entry["observations"]:
            orig = obs_by_id.get(item.get("id"))
            if orig and _has_unreplaced_clauses(orig, obs_by_id, aliases=pq.get("aliases")):
                item["partial_superseded"] = True
        expansion_candidates: list[tuple[int, float, str, dict]] = []
        for oid in rel_ids:
            if oid in seen_ids:
                continue
            member = obs_by_id.get(oid)
            if not member:
                continue
            if not include_ineligible and (not is_observation_eligible(member) or is_observation_expired(member)):
                continue
            is_partial = _has_unreplaced_clauses(member, obs_by_id, aliases=pq.get("aliases"))
            if not include_history and not is_partial and oid != rel_ids[0]:
                # Keep active members of directly matched episode when slots allow
                if (member.get("metadata") or {}).get("status") == "superseded":
                    continue
            m_score = obs_score_map.get(oid)
            if m_score is None:
                m_score = score_observation(active_pq, member, superseded_penalty=sup_penalty)
                obs_score_map[oid] = m_score
            # Skip low-relevance chatter during expansion unless partial-superseded, history-requested, or episode lacks hits
            if not (m_score >= 0.12 or is_partial or include_history or (oid == rel_ids[0] and len(rel_ids) <= max_expanded_members)):
                continue
            expansion_candidates.append(
                (1 if is_partial else 0, m_score, oid, _obs_to_ctx_item(member, m_score, partial_superseded=is_partial))
            )

        expansion_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        for _, _, oid, ctx_item in expansion_candidates:
            if len(entry["observations"]) >= max_expanded_members:
                break
            entry["observations"].append(ctx_item)
            seen_ids.add(oid)

    results = list(grouped.values())
    results.sort(key=lambda x: x["score"], reverse=True)
    return results[: max(1, top_k_episodes + 1)]


# Formats core user dossier, retrieved stable memory, episodes, and observations into a readable text block.
def format_retrieved_context_for_prompt(
    retrieved_context: List[Dict[str, Any]],
    include_history: bool = False,
    stable_items: Optional[List[Dict[str, Any]]] = None,
    core_dossier: str = "",
) -> str:
    dossier_clean = (core_dossier or "").strip()
    if not retrieved_context and not stable_items and not dossier_clean:
        return "None"

    lines = []
    if dossier_clean:
        lines.append("Core User Profile (Always-On Dossier):")
        for dl in dossier_clean.splitlines():
            if dl.strip():
                lines.append(f"  {dl.strip()}")
        lines.append("")

    if stable_items:
        active_stable = [it for it in stable_items if it.get("status", "active") == "active"]
        hist_stable = [it for it in stable_items if it.get("status", "active") != "active"]
        if active_stable:
            lines.append("Relevant User Model Traits, Relationships & Global Preferences:")
            for item in active_stable:
                cat = item.get("category", "fact")
                txt = str(item.get("text") or "").strip()
                sid = item.get("id", "")
                pin_tag = " [pinned]" if item.get("pinned") else ""
                lines.append(f"  - [{sid} | {cat}{pin_tag}] \"{txt}\"")
            lines.append("")
        if include_history and hist_stable:
            lines.append("Historical User Model (superseded / no longer current):")
            for item in hist_stable:
                cat = item.get("category", "fact")
                txt = str(item.get("text") or "").strip()
                sid = item.get("id", "")
                by_sid = item.get("superseded_by")
                st = str(item.get("status") or "superseded").upper()
                rep = f"{st} by {by_sid}" if by_sid else st
                lines.append(f"  - [{sid} | {cat} | {rep}] \"{txt}\"")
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
        obs_lookup = {o.get("id"): o for o in obs_list if o.get("id")}
        active_obs = [o for o in obs_list if o.get("status") != "superseded"]
        partial_sup_obs = [
            o for o in obs_list
            if o.get("status") == "superseded" and o.get("partial_superseded")
        ]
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
            lines.append("  Superseded History (no longer current — historical record only):")
            for obs in superseded_obs:
                obs_id = obs.get("id", "")
                ts = obs.get("timestamp", "")
                ts_str = f" | {ts}" if ts else ""
                text = obs.get("text", "").strip()
                by_id = obs.get("superseded_by")
                sup_flag = f" [SUPERSEDED by {by_id}]" if by_id else " [SUPERSEDED]"
                lines.append(f"    - [{obs_id}{ts_str}]{sup_flag} \"{text}\"")
                if by_id and by_id in obs_lookup:
                    repl = obs_lookup[by_id]
                    r_ts = repl.get("timestamp") or ""
                    r_txt = str(repl.get("text") or "").strip()[:140]
                    lines.append(f"      -> Replaced at {r_ts} by [{by_id}]: \"{r_txt}\"")
        elif partial_sup_obs:
            lines.append("  Earlier Multi-Spec Notes (replaced spec noted; unreplaced specs below remain valid):")
            for obs in partial_sup_obs:
                obs_id = obs.get("id", "")
                by_id = obs.get("superseded_by")
                text = obs.get("text", "").strip()
                sup_tag = f" [partially updated by {by_id}]" if by_id else ""
                lines.append(f"    - [{obs_id}{sup_tag}] \"{text}\"")
        elif superseded_obs:
            lines.append(f"  Superseded History: {len(superseded_obs)} outdated observation(s) hidden (pass include_history=True to view).")
        lines.append("")

    return "\n".join(lines).strip()
