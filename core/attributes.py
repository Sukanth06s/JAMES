"""
core/attributes.py
------------------
Deterministic attribute inference and epistemic/uncertainty detection for Wave 1:
1. Prevents narrowing supersession from flooding false disputes by inferring
   which attribute an observation is about (e.g. deadline, budget, team, stack).
2. Supports Reviewer A's hybrid skipped-message rule: pure filler is dropped,
   while hedged/uncertain statements are captured with eligible=False.
"""

import re
from typing import Iterable

_TEMPORARY_ABSENCE_RE = re.compile(
    r"\b(out of station|out of town|not in town|away for|on leave|on vacation|traveling|travelling|temporarily|for a while|for now|as of now|unavailable|won'?t be available|can'?t (really )?help.*(as of now|for now|right now|this week|for a while))\b",
    re.IGNORECASE,
)

_PERMANENT_REMOVAL_RE = re.compile(
    r"\b(removed?|kick(?:ed)? out|dropped?|quit|resigned|left the team|no longer (?:on|part of) the team|replaced)\b",
    re.IGNORECASE,
)

_AVAILABILITY_RETURN_RE = re.compile(
    r"\b(?:is|are|was|came|got)\s+back\b|\bback in town\b|\bback from\b|\bhas returned\b|\bavailable again\b|\bfree again\b|\brejoined\b|\bready to help\b",
    re.IGNORECASE,
)

# Short-question guard so "is sid back?" doesn't get misclassified as declarative return
_QUESTION_AVAIL_RE = re.compile(
    r"^\s*(?:is|are|was|has|have|did|when|where|why|how)\b.*\b(?:back|returned|out of station|out of town|available)\b",
    re.IGNORECASE,
)

_ATTRIBUTE_PATTERNS: list[tuple[str, re.Pattern]] = [
    (
        "deadline",
        re.compile(
            r"\b(deadline|due date|due by|eta|launch date|delivery date|milestone date|by (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|next week|tomorrow|monday|tuesday|wednesday|thursday|friday))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "budget",
        re.compile(
            r"\b(budget|cost|price|pricing|spend|funding|salary|compensation|fee|hourly rate|day rate|billing rate|pay rate)\b|[$€₹£]\s?\d+",
            re.IGNORECASE,
        ),
    ),
    (
        "availability",
        re.compile(
            r"\b(out of station|out of town|not in town|on leave|on vacation|unavailable|available again|back in town|came back|is back|has returned|rejoined)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "team",
        re.compile(
            r"\b(team|teammate|teammates|member|members|participant|participants|removed|joined|left|replaced|team lead|tech lead|project lead|owner|manager|assignee|partner)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "stack",
        re.compile(
            r"\b(stack|framework|database|backend|frontend|hosted|hosting|deploy|deployment|library|postgres|supabase|sqlite|react|fastapi|caddy|docker)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role",
        re.compile(
            r"\b(role|job title|job position|my position|their position|responsibilities|works as|working as|job)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "location",
        re.compile(
            r"\b(location|based in|lives in|living in|city|office|timezone|relocated|relocating)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "status",
        re.compile(
            r"\b(status|paused|cancelled|canceled|completed|finished|shipped|launched|abandoned|archived|blocked|in progress)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "schedule",
        re.compile(
            r"\b(schedule|meeting|standup|cadence|weekly|daily|monthly|time window|maintenance window)\b",
            re.IGNORECASE,
        ),
    ),
]

_UNCERTAIN_CUE_RE = re.compile(
    r"\b(maybe|might|possibly|not sure|unsure|i guess|thinking about|considering|probably|tentatively|idk|no idea|wonder if)\b",
    re.IGNORECASE,
)


def is_temporary_absence(text: str | None) -> bool:
    """Return True when text describes temporary unavailability rather than permanent removal."""
    clean = (text or "").strip()
    if not clean:
        return False
    return bool(_TEMPORARY_ABSENCE_RE.search(clean) and not _PERMANENT_REMOVAL_RE.search(clean))


def is_availability_return(text: str | None) -> bool:
    """Return True when text declaratively states someone is back / available again."""
    clean = (text or "").strip()
    if not clean or _QUESTION_AVAIL_RE.search(clean):
        return False
    return bool(_AVAILABILITY_RETURN_RE.search(clean))


def has_availability_state_change(text: str | None) -> bool:
    """Return True for declarative absence or return updates embedded in mixed messages."""
    return is_temporary_absence(text) or is_availability_return(text)


def infer_observation_attribute(
    text: str | None = "",
    topics: Iterable[str] | None = None,
    entities: Iterable[str] | None = None,
    explicit_attribute: str | None = "",
    intent: str | None = "",
    remove_entities: Iterable[str] | None = None,
) -> str:
    """Return explicit attribute if set, otherwise infer a normalized attribute key."""
    explicit = (explicit_attribute or "").strip().lower()
    if is_temporary_absence(text) and explicit in {"", "team"}:
        return "availability"
    if is_availability_return(text) and explicit in {"", "team", "tasks"}:
        return "availability"
    if explicit:
        return explicit

    if remove_entities and any(str(r).strip() for r in remove_entities):
        return "team"

    joined = " ".join(
        [
            str(text or ""),
            " ".join(str(t) for t in (topics or [])),
        ]
    ).strip()
    if not joined:
        return ""

    for attr_name, pattern in _ATTRIBUTE_PATTERNS:
        if pattern.search(joined):
            return attr_name

    norm_intent = (intent or "").strip().lower()
    if norm_intent in {"preference", "goal", "decision"}:
        return norm_intent
    return ""


def is_uncertain_borderline_statement(
    text: str | None,
    intent: str | None = "",
    confidence: float = 1.0,
) -> bool:
    """Return True when a statement is hedged/low-confidence and should be stored with eligible=False."""
    clean = (text or "").strip()
    if not clean:
        return False
    if confidence < 0.55:
        return True
    norm_intent = (intent or "").strip().lower()
    if norm_intent in {"uncertain", "tentative", "speculation"}:
        return True
    # Only mark hedged non-decisions/non-facts if an explicit uncertainty phrase appears
    if norm_intent not in {"decision", "update"} and _UNCERTAIN_CUE_RE.search(clean):
        return True
    return False
