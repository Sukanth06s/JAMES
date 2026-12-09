from datetime import datetime, timezone
from storage.db import generate_id
from core.attributes import infer_observation_attribute


def _parse_dt(ts: str | None) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    clean = ts.strip()
    if not clean:
        return None
    try:
        dt = datetime.fromisoformat(clean.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(clean, fmt)
        except ValueError:
            continue
    return None


def is_observation_eligible(obs: dict | None) -> bool:
    """Return False when an observation was captured only for traceability (eligible=False)."""
    if not isinstance(obs, dict):
        return False
    meta = obs.get("metadata") or {}
    if isinstance(meta, dict) and meta.get("eligible") is False:
        return False
    return True


def is_observation_expired(obs: dict | None, now: datetime | None = None) -> bool:
    """Return True when valid_until is set and already in the past (UTC/naive safe)."""
    if not isinstance(obs, dict):
        return False
    meta = obs.get("metadata") or {}
    if not isinstance(meta, dict):
        return False
    until_dt = _parse_dt(meta.get("valid_until"))
    if until_dt is None:
        return False
    ref = now or datetime.utcnow()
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
    meta = {
        "eligible": bool(d.get("eligible", True)),
        "last_confirmed_at": d.get("last_confirmed_at") or now_str,
        "confirmations": max(1, int(d.get("confirmations") or 1)),
        "valid_until": d.get("valid_until") or None,
        "client": str(d.get("client") or d.get("source_model") or "").strip(),
        "surface": str(d.get("surface") or "").strip(),
        "idempotency_key": str(d.get("idempotency_key") or "").strip(),
        "confidence": float(d.get("confidence", 1.0)),
        "attribute": attr,
        "source": str(d.get("source") or "user_stated").strip(),
        "status": str(d.get("status") or "active").strip(),
    }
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
