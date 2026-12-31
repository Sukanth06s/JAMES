from datetime import datetime, timezone
from storage.db import generate_id
from core.attributes import infer_observation_attribute


def _parse_dt(ts: str | None) -> tuple[datetime | None, bool, bool]:
    """Return (naive_dt, is_utc_aware, is_date_only)."""
    if not ts or not isinstance(ts, str):
        return None, False, False
    clean = ts.strip()
    if not clean:
        return None, False, False
    if len(clean) == 10 and clean[4] == "-" and clean[7] == "-":
        try:
            dt = datetime.strptime(clean, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
            return dt, False, True
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(clean.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None), True, False
        return dt, False, False
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(clean, fmt)
            if fmt == "%Y-%m-%d":
                dt = dt.replace(hour=23, minute=59, second=59)
                return dt, False, True
            return dt, False, False
        except ValueError:
            continue
    return None, False, False


def _safe_confidence(val, default: float = 1.0) -> float:
    if val is None:
        return default
    try:
        return max(0.0, min(1.0, float(val)))
    except (TypeError, ValueError):
        return default


def is_observation_eligible(obs: dict | None) -> bool:
    """Return False when an observation was captured only for traceability (eligible=False)."""
    if not isinstance(obs, dict):
        return False
    meta = obs.get("metadata") or {}
    if isinstance(meta, dict) and meta.get("eligible") is False:
        return False
    return True


def is_observation_expired(obs: dict | None, now: datetime | None = None) -> bool:
    """Return True when valid_until is set and already in the past.

    Date-only values (YYYY-MM-DD) remain valid through end of that day (23:59:59 local time).
    Timezone-aware values (ending in Z/+00:00) compare against UTC.
    """
    if not isinstance(obs, dict):
        return False
    meta = obs.get("metadata") or {}
    if not isinstance(meta, dict):
        return False
    until_dt, is_utc, _ = _parse_dt(meta.get("valid_until"))
    if until_dt is None:
        return False
    if now is not None:
        ref = now.astimezone(timezone.utc).replace(tzinfo=None) if (now.tzinfo is not None) else now
    else:
        ref = datetime.now(timezone.utc).replace(tzinfo=None) if is_utc else datetime.now()
    return until_dt < ref


# Builds a structured observation dictionary from the raw user text and LLM-extracted
# fields (topics, entities, intent), assigns a unique ID and timestamp, and validates it.
def create_observation(t, d):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    topics = d.get("topics", [])
    entities = d.get("entities", [])
    intent = d.get("intent", "")
    attr = infer_observation_attribute(
        text=t,
        topics=topics,
        entities=entities,
        explicit_attribute=d.get("attribute", ""),
        intent=intent,
        remove_entities=d.get("remove_entities"),
    )
    rem_ents = [str(r).strip() for r in (d.get("remove_entities") or []) if str(r).strip()]
    meta = {
        "eligible": bool(d.get("eligible", True)),
        "last_confirmed_at": d.get("last_confirmed_at") or now_str,
        "confirmations": max(1, int(d.get("confirmations") or 1)),
        "valid_until": d.get("valid_until") or None,
        "client": str(d.get("client") or d.get("source_model") or "").strip(),
        "surface": str(d.get("surface") or "").strip(),
        "idempotency_key": str(d.get("idempotency_key") or "").strip(),
        "confidence": _safe_confidence(d.get("confidence", 1.0)),
        "attribute": attr,
        "source": str(d.get("source") or "user_stated").strip(),
        "status": str(d.get("status") or "active").strip(),
    }
    if rem_ents and str(intent or "").strip().lower() not in {"question", "inquiring", "inquiry", "ask", "asking"}:
        meta["remove_entities"] = rem_ents
    o = {
        "id": generate_id("obj"),
        "text": t,
        "timestamp": now_str,
        "topics": topics,
        "entities": entities,
        "intent": intent,
        "metadata": meta,
    }

    if not validate_observation(o):
        raise ValueError("Invalid observation")

    return o


# Checks that an observation dictionary contains all required fields and that
# topics, entities (lists) and metadata (dict) have the expected types.
def validate_observation(o):
    r = [
        "id",
        "text",
        "timestamp",
        "topics",
        "entities",
        "intent",
        "metadata"
    ]

    for k in r:
        if k not in o:
            return False

    if not isinstance(o["topics"], list):
        return False

    if not isinstance(o["entities"], list):
        return False

    if not isinstance(o["metadata"], dict):
        return False

    return True
