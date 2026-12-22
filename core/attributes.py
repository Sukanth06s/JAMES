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
