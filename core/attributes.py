"""
core/attributes.py
------------------
Structured attribute resolution + BAAI/bge-small semantic prototype fallback.
"""

import re
from typing import Iterable
import numpy as np
from core.embeddings import dense_vector_similarity, embed_text, embed_texts_batch

_ABSENCE_CUES = (
    "out of station", "out of town", "not in town", "away for", "on leave",
    "on vacation", "traveling", "travelling", "temporarily", "unavailable",
    "won't be available",
)
_PERMANENT_REMOVAL_WORDS = {"remove", "removed", "kicked", "dropped", "quit", "resigned", "replaced"}
_RETURN_CUES = (
    "is back", "are back", "was back", "came back", "got back",
    "back in town", "back from", "has returned", "available again",
    "free again", "rejoined", "ready to help",
)
_AVAIL_QUERY_TERMS = ("back", "returned", "out of station", "out of town", "available")
_QUESTION_STARTERS = {"is", "are", "was", "has", "have", "did", "when", "where", "why", "how"}
_MONTH_CUES = (
    "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec",
    "next week", "tomorrow", "monday", "tuesday", "wednesday", "thursday", "friday",
)
_UNCERTAIN_CUES = (
    "maybe", "might", "possibly", "not sure", "unsure", "i guess",
    "probably", "tentatively", "idk", "wonder if",
)

_ATTR_KEYWORDS: list[tuple[str, set[str], tuple[str, ...]]] = [
    ("deadline", {"deadline", "eta"}, ("due date", "due by", "launch date", "delivery date", "milestone date")),
    ("budget", {"budget", "cost", "price", "pricing", "spend", "funding", "salary", "compensation", "fee"}, ("hourly rate", "day rate")),
    ("availability", {"unavailable", "rejoined"}, _ABSENCE_CUES + _RETURN_CUES),
    ("team", {"team", "teammate", "teammates", "member", "members", "participant", "participants", "removed", "joined", "left", "replaced", "owner", "manager", "assignee", "partner"}, ("team lead", "tech lead", "project lead")),
    ("stack", {"stack", "framework", "database", "backend", "frontend", "hosted", "hosting", "deploy", "deployment", "library", "postgres", "supabase", "sqlite", "react", "fastapi", "caddy", "docker"}, ()),
    ("role", {"role", "responsibilities", "job"}, ("job title", "job position", "my position", "works as", "working as")),
    ("location", {"location", "city", "office", "timezone", "relocated", "relocating"}, ("based in", "lives in", "living in")),
    ("status", {"status", "paused", "cancelled", "canceled", "completed", "finished", "shipped", "launched", "abandoned", "archived", "blocked"}, ("in progress",)),
    ("schedule", {"schedule", "meeting", "standup", "cadence", "weekly", "daily", "monthly"}, ("time window", "maintenance window")),
]

_ATTR_PROTOTYPES = {
    "deadline": "project deadline due date milestone timeline schedule extension",
    "budget": "project budget cost price funding currency spend limit",
    "availability": "person away out of station on leave unavailable or returned back available",
    "team": "team members collaborators teammates joined or removed from project",
    "stack": "software framework database backend frontend hosting tech stack",
    "role": "job title occupation role position responsibilities",
    "location": "city country office location timezone living based in",
    "status": "project status completed paused cancelled blocked launched",
    "schedule": "recurring meeting standup cadence maintenance window schedule",
}
_ATTR_PROTO_VECS: dict[str, np.ndarray] | None = None


def _has_cue(low: str, words: set[str], exact_words: set[str], phrases: tuple[str, ...]) -> bool:
    return bool(words & exact_words) or any(p in low for p in phrases)


def _get_attr_proto_vecs() -> dict[str, np.ndarray]:
    global _ATTR_PROTO_VECS
    if _ATTR_PROTO_VECS is None:
        keys = list(_ATTR_PROTOTYPES)
        vecs = embed_texts_batch([_ATTR_PROTOTYPES[k] for k in keys])
        _ATTR_PROTO_VECS = {k: v for k, v in zip(keys, vecs) if v is not None}
    return _ATTR_PROTO_VECS


def is_temporary_absence(text: str | None, entity_event: str = "") -> bool:
    ev = (entity_event or "").strip().lower()
    if ev == "temporary_away":
        return True
    if ev in {"permanent_remove", "returned"}:
        return False
    low = (text or "").strip().lower()
    if not low:
        return False
    words = set(re.findall(r"[a-z0-9']+", low))
    if (words & _PERMANENT_REMOVAL_WORDS) or "left the team" in low or "no longer on the team" in low:
        return False
    return any(p in low for p in _ABSENCE_CUES)


def is_availability_return(text: str | None, entity_event: str = "") -> bool:
    ev = (entity_event or "").strip().lower()
    if ev == "returned":
        return True
    if ev in {"temporary_away", "permanent_remove"}:
        return False
    low = (text or "").strip().lower()
    if not low:
        return False
    words = re.findall(r"[a-z0-9']+", low)
    if words and words[0] in _QUESTION_STARTERS and any(t in low for t in _AVAIL_QUERY_TERMS):
        return False
    return any(p in low for p in _RETURN_CUES)


def has_availability_state_change(text: str | None, entity_event: str = "") -> bool:
    return is_temporary_absence(text, entity_event=entity_event) or is_availability_return(
        text, entity_event=entity_event
    )


def infer_observation_attribute(
    text: str | None = "",
    topics: Iterable[str] | None = None,
    entities: Iterable[str] | None = None,
    explicit_attribute: str | None = "",
    intent: str | None = "",
    remove_entities: Iterable[str] | None = None,
    entity_event: str = "",
) -> str:
    """Return explicit attribute if set, otherwise classify via concise cues + bge-small prototypes."""
    explicit = (explicit_attribute or "").strip().lower()
    if is_temporary_absence(text, entity_event=entity_event) and explicit in {"", "team"}:
        return "availability"
    if is_availability_return(text, entity_event=entity_event) and explicit in {"", "team", "tasks"}:
        return "availability"
    if explicit:
        return explicit
    if remove_entities and any(str(r).strip() for r in remove_entities):
        return "team"

    joined = " ".join([str(text or ""), " ".join(str(t) for t in (topics or []))]).strip()
    if not joined:
        return ""
    low = joined.lower()
    words = set(re.findall(r"[a-z0-9']+", low))

    if "by" in words and any(m in low for m in _MONTH_CUES):
        return "deadline"
    if any(ch in joined for ch in ("$", "€", "₹", "£")) and any(c.isdigit() for c in joined):
        return "budget"
    for attr_name, wset, phrases in _ATTR_KEYWORDS:
        if _has_cue(low, words, wset, phrases):
            return attr_name

    q_vec = embed_text(joined)
    if q_vec is not None:
        best_attr, best_sim = "", 0.0
        for attr_name, p_vec in _get_attr_proto_vecs().items():
            sim = dense_vector_similarity(q_vec, p_vec)
            if sim > best_sim:
                best_attr, best_sim = attr_name, sim
        if best_sim >= 0.56:
            return best_attr

    norm_intent = (intent or "").strip().lower()
    return norm_intent if norm_intent in {"preference", "goal", "decision"} else ""


def is_uncertain_borderline_statement(
    text: str | None,
    intent: str | None = "",
    confidence: float = 1.0,
) -> bool:
    clean = (text or "").strip()
    if not clean:
        return False
    if confidence < 0.55:
        return True
    norm_intent = (intent or "").strip().lower()
    if norm_intent in {"uncertain", "tentative", "speculation"}:
        return True
    low = clean.lower()
    return norm_intent not in {"decision", "update"} and any(c in low for c in _UNCERTAIN_CUES)
