"""
core/processor.py
-----------------

The pipeline orchestrator - connects every module:

    User message
         ↓
    Context Retrieval (Independent dense + lexical search across observations)
         ↓
    Extractor.extract(user_message, retrieved_info)
         ↓
    create_observation()
         ↓
    db.append_observation() + store_observation_vector() (Option B: sidecar storage)
         ↓
    3-Zone Episode Matching (Matched -> Link | Ambiguous -> Ask User | Unmatched -> Candidate Layer)
         ↓
    returns summary dict with observation, episode, candidate, pending_episode, extracted, and retrieved context
"""

import re
import sys
import time
from datetime import datetime

# Safe Windows console helper so non-cp1252 chars (e.g. σ, →, emojis) never crash POST /chat
def _log(msg: str) -> None:
    try:
        print(msg)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(msg.encode(enc, errors="replace").decode(enc, errors="replace"))
from core.observation import create_observation
from core.attributes import (
    has_availability_state_change,
    infer_observation_attribute,
    is_availability_return,
    is_temporary_absence,
    is_uncertain_borderline_statement,
)
from core.security import has_sensitive_data, redact_sensitive_text
from core.stable_memory import (
    derive_stable_memory_from_observation,
    get_core_dossier_text,
    is_pure_user_model_statement,
    retrieve_stable_memory,
    sync_stable_memory_on_supersede,
)
from core.user_consolidator import schedule_user_model_consolidation
from core.episode import evaluate_episode_match, update_episode_with_observation
from core.retrieval import (
    format_retrieved_context_for_prompt,
    is_inquiry_intent,
    prepare_query,
    retrieve_context,
    tokenize,
    wants_history_context,
)
from core.embeddings import store_observation_vector
from core.candidate import (
    process_observation,
    evaluate_candidate_match,
    evaluate_fast_promotion_shadow,
    update_candidate_with_observation,
    promote_candidate,
    MIN_OBSERVATIONS_FOR_EPISODE,
    SIMILARITY_THRESHOLD,
    CANDIDATE_LOW_THRESHOLD,
)
from storage.db import (
    append_observation,
    update_observation,
    update_episode,
    load_all_episodes,
    load_all_observations,
    load_all_candidates,
    append_decision_log,
    append_query_timing,
    generate_id,
    tenant_lock,
)
from core.utils import get_current_time
from llm.extractor import Extractor

# ── Module-level extractor instance ──────────────────────────────────────────
# Created once so we don't reload the model on every message.
_extractor = Extractor()

_GREETING_PHRASES = {
    "hey", "hi", "hello", "yo", "hiya", "good morning",
    "good afternoon", "good evening", "hey there", "hi there",
}
_ACK_PHRASES = {
    "thanks", "thank you", "thx", "ok", "okay", "cool",
    "got it", "sounds good", "great", "nice", "bye", "goodbye",
}


def _strip_smalltalk_phrase(text: str) -> str:
    words = re.findall(r"[a-z]+", (text or "").lower())
    if words and words[-1] == "james":
        words = words[:-1]
    return " ".join(words)


def _quick_smalltalk_reply(user_message: str, has_conversation: bool = False) -> str | None:
    """Zero-LLM fast-path for pure standalone greetings (and standalone acks only outside active chats)."""
    text = (user_message or "").strip()
    if not text or len(text) > 40:
        return None
    phrase = _strip_smalltalk_phrase(text)
    if phrase in _GREETING_PHRASES:
        return "Hey! What are we working on?"
    if not has_conversation and phrase in _ACK_PHRASES:
        if phrase in {"thanks", "thank you", "thx"}:
            return "Anytime! Let me know if you need anything else."
        if phrase in {"bye", "goodbye"}:
            return "Catch you later!"
        return "Got it."
    return None


def _find_idempotent_match(
    user_message: str,
    intent_norm: str,
    idempotency_key: str,
    observations: list[dict],
) -> dict | None:
    """Detect exact idempotency_key matches or tight-window identical retries."""
    if idempotency_key:
        for obs in reversed(observations):
            meta = obs.get("metadata") or {}
            if isinstance(meta, dict) and meta.get("idempotency_key") == idempotency_key:
                return obs

    clean_text = (user_message or "").strip()
    now_dt = datetime.now()
    for obs in reversed(observations[-25:]):
        if (obs.get("text") or "").strip() == clean_text and (obs.get("intent") or "").strip().lower() == intent_norm:
            ts = obs.get("timestamp") or ""
            try:
                obs_dt = datetime.strptime(ts.strip(), "%Y-%m-%d %H:%M:%S")
                if abs((now_dt - obs_dt).total_seconds()) <= 60:
                    return obs
            except ValueError:
                continue
    return None


_SPEC_DIFF_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(k|p|hz|khz|mhz|ghz|fps|ms|s|sec|min|hr|hrs|h|m|cm|mm|km|kb|mb|gb|tb|usd|eur|inr|rs|v|a|w|mah|%|x)?\b",
    re.IGNORECASE,
)
_CLARIFICATION_PREFIXES = ("i meant", "i mean", "sorry i meant", "no i meant", "yes for", "for my")
_WH_QUESTION_STARTERS = {"what", "which", "who", "whom", "whose", "when", "where", "why", "how"}
_AUX_QUESTION_STARTERS = {"is", "are", "was", "were", "do", "does", "did", "can", "could", "would", "will", "should", "have", "has"}
_META_REQUEST_STARTERS = ("please ", "tell me ", "check ", "list ", "remind ", "let me know", "help me ", "i forgot", "dont remember", "don't remember")
_STATE_CHANGE_WORDS = {"changed", "moved", "switched", "updated", "replaced", "remove", "removed", "actually"}
_GENERIC_SUP_ATTRS = {"", "preference", "goal", "decision", "fact", "statement"}


def _has_declarative_clause(text: str) -> bool:
    """True when mixed text contains a substantive declarative sentence alongside a trailing question."""
    clean = (text or "").strip()
    if not clean:
        return False
    segments = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    for seg in segments:
        if seg.endswith("?"):
            continue
        low = seg.lower()
        words = re.findall(r"[a-z0-9']+", low)
        if len(words) < 4:
            continue
        if words[0] in (_WH_QUESTION_STARTERS | _AUX_QUESTION_STARTERS):
            continue
        if any(low.startswith(p) for p in _META_REQUEST_STARTERS):
            continue
        return True
    return False


def _looks_like_question(text: str) -> bool:
    clean = (text or "").strip()
    if not clean:
        return False
    if _has_declarative_clause(clean):
        return False
    if clean.endswith("?"):
        return True
    words = re.findall(r"[a-z]+", clean.lower())
    if not words:
        return False
    first = words[1] if (words[0] in {"hey", "so", "also", "btw"} and len(words) > 1) else words[0]
    if first in _WH_QUESTION_STARTERS:
        return True
    joined = " ".join(words[:3])
    return joined.startswith(("tell me ", "list my ", "list our ", "list all "))


def _has_state_change_cue(text: str) -> bool:
    low = (text or "").strip().lower()
    return ("set to" in low or "make it" in low) or bool(set(re.findall(r"[a-z]+", low)) & _STATE_CHANGE_WORDS)


def _is_conversational_clarification(user_message: str, extracted: dict) -> bool:
    """Detect short thread-routing clarifications via schema flag or lightweight prefix fallback."""
    if _SPEC_DIFF_RE.search(user_message or ""):
        return False
    if extracted.get("remove_entities") or extracted.get("valid_until"):
        return False
    attr = (extracted.get("attribute") or "").strip().lower()
    if attr in {"deadline", "budget", "availability", "team", "stack", "role", "location", "status", "preference", "goal", "decision"}:
        return False
    if extracted.get("is_clarification"):
        return True
    clean = (user_message or "").strip()
    if not clean or len(clean.split()) > 12:
        return False
    intent = (extracted.get("intent") or "").strip().lower()
    if intent in {"preference", "goal", "decision", "update"}:
        return False
    phrase = " ".join(re.findall(r"[a-z]+", clean.lower()))
    return any(phrase == p or phrase.startswith(p + " ") for p in _CLARIFICATION_PREFIXES)


_MEASURED_SPEC_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(k|p|hz|khz|mhz|ghz|fps|ms|s|sec|min|hr|hrs|h|m|cm|mm|km|kb|mb|gb|tb|usd|eur|inr|rs|v|a|w|mah|%|x)\b",
    re.IGNORECASE,
)


def _spec_tokens(text: str) -> set[str]:
    clean = re.sub(r"^\[[^\]]+\]\s*", "", text or "").strip()
    return {f"{n}{u.lower()}" for n, u in _MEASURED_SPEC_RE.findall(clean) if u}


def _extract_negated_terms(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9_-]+", (text or "").lower())
    terms: list[str] = []
    for idx, w in enumerate(words):
        if w == "not" and idx + 1 < len(words) and len(words[idx + 1]) >= 2:
            terms.append(words[idx + 1])
        elif w in {"instead", "rather"} and idx + 2 < len(words) and words[idx + 1] == "of" and len(words[idx + 2]) >= 2:
            terms.append(words[idx + 2])
        elif w == "from" and idx + 3 < len(words) and words[idx + 2] == "to" and len(words[idx + 1]) >= 2:
            terms.append(words[idx + 1])
    return terms


def _has_spec_replacement(obs_text: str, new_text: str) -> bool:
    """True when an update explicitly negates/replaces a spec value or token from obs_text."""
    obs_words = set(re.findall(r"[a-z0-9_-]+", (obs_text or "").lower()))
    for term in _extract_negated_terms(new_text):
        if term in obs_words:
            return True
    old_specs = _spec_tokens(obs_text)
    new_specs = _spec_tokens(new_text)
    if old_specs and new_specs and old_specs != new_specs:
        shared_subject = tokenize(obs_text) & tokenize(new_text)
        if shared_subject:
            return True
    return False


def _same_person_overlap(ents_a: set[str], ents_b: set[str]) -> bool:
    """Match exact entities OR clear short-name prefixes (len >= 3, e.g. 'sid' <-> 'sidhdharth')."""
    if ents_a & ents_b:
        return True
    for a in ents_a:
        if len(a) < 3:
            continue
        for b in ents_b:
            if len(b) < 3:
                continue
            if a.startswith(b) or b.startswith(a):
                return True
    return False


# Marks earlier active observations in an episode or candidate as superseded when an update
# replaces the same inferred/explicit attribute or explicitly removes entities.
def _supersede_conflicting_observations(
    container: dict | None,
    new_obs: dict,
    remove_entities: list | None = None,
    attribute: str = "",
    intent: str = "",
    all_obs: list[dict] | None = None,
) -> list[str]:
    if not container:
        return []
    rel_ids = set(container.get("related_observations", [])) - {new_obs.get("id")}
    if not rel_ids:
        return []

    new_text = new_obs.get("text") or ""
    new_ev = str((new_obs.get("metadata") or {}).get("entity_event") or "")
    if is_temporary_absence(new_text, entity_event=new_ev):
        remove_entities = []

    remove_lower = {
        str(r).strip().lower()
        for r in (remove_entities or [])
        if r is not None and str(r).strip()
    }
    intent_norm = (intent or new_obs.get("intent") or "").strip().lower()
    is_avail_return = is_availability_return(new_text, entity_event=new_ev)
    if is_inquiry_intent(intent_norm) and not is_avail_return:
        return []
    is_update = intent_norm in {"update", "updating", "correction", "reversal"}
    new_attr = infer_observation_attribute(
        text=new_text,
        topics=new_obs.get("topics"),
        entities=new_obs.get("entities"),
        explicit_attribute=attribute or (new_obs.get("metadata") or {}).get("attribute"),
        intent=intent_norm,
        remove_entities=remove_entities,
        entity_event=new_ev,
    )
    has_avail_task_reversal = (new_attr in {"availability", "tasks"} or intent_norm in {"building", "planning", "update"})
    if not remove_lower and not is_update and not is_avail_return and not has_avail_task_reversal:
        return []
    if not remove_lower and not is_update and not is_avail_return and not new_attr:
        return []

    new_topics = {str(t).strip().lower() for t in (new_obs.get("topics") or []) if str(t).strip()}
    new_ents = {str(e).strip().lower() for e in (new_obs.get("entities") or []) if str(e).strip()}

    if all_obs is None:
        all_obs = load_all_observations()
    superseded_ids: list[str] = []
    for obs in all_obs:
        oid = obs.get("id")
        if oid not in rel_ids:
            continue
        meta = obs.setdefault("metadata", {})
        if meta.get("status") == "superseded":
            continue

        obs_ents = {str(e).strip().lower() for e in (obs.get("entities") or []) if str(e).strip()}
        obs_topics = {str(t).strip().lower() for t in (obs.get("topics") or []) if str(t).strip()}
        obs_text = obs.get("text") or ""
        obs_attr = infer_observation_attribute(
            text=obs_text,
            topics=obs.get("topics"),
            entities=obs.get("entities"),
            explicit_attribute=meta.get("attribute"),
            intent=obs.get("intent"),
            remove_entities=meta.get("remove_entities"),
            entity_event=str(meta.get("entity_event") or ""),
        )

        should_supersede = False
        has_topic_or_ent = _same_person_overlap(obs_ents, new_ents) or bool(obs_topics & new_topics)
        attrs_conflict_distinct = (
            bool(new_attr)
            and bool(obs_attr)
            and new_attr != obs_attr
            and new_attr not in _GENERIC_SUP_ATTRS
            and obs_attr not in _GENERIC_SUP_ATTRS
        )
        # Reversing a temporary unavailability when the teammate returns OR gets assigned active tasks
        if obs_attr == "availability" and is_temporary_absence(obs_text, entity_event=str(meta.get("entity_event") or "")) and _same_person_overlap(obs_ents, new_ents):
            if is_avail_return or new_attr in {"availability", "tasks"} or intent_norm in {"building", "planning", "update"}:
                should_supersede = True
        # remove_entities must ONLY supersede team-membership observations (never unrelated
        # technical/stack/deadline/budget facts that merely happen to mention the departed person).
        elif remove_lower and (obs_ents & remove_lower):
            obs_intent_norm = (obs.get("intent") or "").strip().lower()
            if obs_attr == "team" or (not obs_attr and obs_intent_norm in {"update", "statement", "updating"}):
                should_supersede = True
        elif (is_update or remove_lower) and new_attr and obs_attr and new_attr == obs_attr and has_topic_or_ent:
            should_supersede = True
        elif is_update and not attrs_conflict_distinct and has_topic_or_ent and _has_spec_replacement(obs_text, new_text):
            should_supersede = True
        elif intent_norm in {"update", "updating"} and not new_attr and not obs_attr and (obs_ents & new_ents):
            should_supersede = True

        if should_supersede:
            meta["status"] = "superseded"
            meta["superseded_by"] = new_obs.get("id")
            meta["superseded_at"] = get_current_time()
            update_observation(obs)
            superseded_ids.append(oid)

    return superseded_ids


# Builds the verified model execution metadata returned to the frontend & stored in timings.
def _build_model_info(preset: dict, receipt: dict) -> dict:
    served_model = receipt.get("served_model") or preset["model"]
    return {
        "tier": preset["tier"],
        "label": preset["label"],
        "reasoning_level": preset["reasoning_level"],
        "requested_model": preset["model"],
        "served_model": served_model,
        "completion_id": receipt.get("completion_id"),
        "system_fingerprint": receipt.get("system_fingerprint"),
        "reasoning_effort": receipt.get("reasoning_effort") or preset.get("reasoning_effort"),
        "prompt_tokens": receipt.get("prompt_tokens"),
        "completion_tokens": receipt.get("completion_tokens"),
        "total_tokens": receipt.get("total_tokens"),
        "verified": bool(receipt.get("verified")),
        "fallback_used": bool(receipt.get("fallback_used")),
        "error": receipt.get("error"),
    }


# Builds a query_timings.json record with stage breakdown and verified model receipt.
def _build_timing_entry(
    user_message: str,
    obs_id: str | None,
    status: str,
    model_info: dict,
    total_ms: float,
    retrieval_ms: float,
    llm_extraction_ms: float,
    observation_storage_ms: float = 0.0,
    episode_matching_ms: float = 0.0,
) -> dict:
    return {
        "timing_id": generate_id("time"),
        "timestamp": get_current_time(),
        "query": redact_sensitive_text(user_message, max_len=160),
        "obs_id": obs_id,
        "status": status,
        "model_tier": model_info["tier"],
        "model_id": model_info["served_model"],
        "model_info": model_info,
        "total_ms": round(total_ms, 1),
        "breakdown": {
            "retrieval_ms": round(retrieval_ms, 1),
            "llm_extraction_ms": round(llm_extraction_ms, 1),
            "observation_storage_ms": round(observation_storage_ms, 1),
            "episode_matching_ms": round(episode_matching_ms, 1),
        },
    }


# ── process_input ─────────────────────────────────────────────────────────────
# Orchestrates the end-to-end pipeline for a single user message:
# retrieves past context, extracts structured signals & generates a reply via LLM,
# saves the observation and its dense vector, and routes to episode / ambiguity / candidate layer.
def process_input(
    user_message: str,
    conversation: list = None,
    model_tier: str = "balanced",
    pre_extracted: dict | None = None,
    llm_provider: str = "groq",
    ollama_model: str = "",
    gemini_model: str = "",
    include_response: bool = True,
    skip_ollama_gpu_check: bool = False,
    pre_retrieved: list | None = None,
) -> dict:
    t_total_start = time.perf_counter()

    if has_sensitive_data(user_message):
        return {
            "observation": None,
            "episode": None,
            "candidate": None,
            "pending_episode": None,
            "pending_candidate": None,
            "match_score": 0.0,
            "decision_log": None,
            "timings": None,
            "model_info": None,
            "extracted": None,
            "status": "rejected",
            "supersedes": [],
            "match_reasons": {},
            "retrieved": [],
            "warnings": ["Rejected: input appears to contain sensitive credentials, API keys, or ID/card numbers."],
        }

    # Zero-LLM fast-path for pure standalone greetings/acks (avoids ~600-900ms LLM round-trip)
    if pre_extracted is None:
        fast_reply = _quick_smalltalk_reply(user_message, has_conversation=bool(conversation))
        if fast_reply is not None:
            total_ms = (time.perf_counter() - t_total_start) * 1000.0
            fast_model_info = {
                "tier": "fast_path",
                "label": "Fast Path",
                "reasoning_level": "None",
                "requested_model": "local-smalltalk-filter",
                "served_model": "local-smalltalk-filter",
                "completion_id": None,
                "system_fingerprint": None,
                "reasoning_effort": "none",
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "verified": True,
                "fallback_used": False,
                "error": None,
                "provider": "local",
            }
            timing_entry = _build_timing_entry(
                user_message=user_message,
                obs_id=None,
                status="skipped",
                model_info=fast_model_info,
                total_ms=total_ms,
                retrieval_ms=0.0,
                llm_extraction_ms=0.0,
            )
            append_query_timing(timing_entry)
            return {
                "observation": None,
                "episode": None,
                "candidate": None,
                "pending_episode": None,
                "pending_candidate": None,
                "match_score": 0.0,
                "decision_log": None,
                "timings": timing_entry,
                "model_info": fast_model_info,
                "extracted": {
                    "topics": [],
                    "entities": [],
                    "remove_entities": [],
                    "intent": "",
                    "attribute": "",
                    "valid_until": None,
                    "eligible": None,
                    "contains_new_fact": False,
                    "summary": "",
                    "takeaway": "",
                    "response": fast_reply if include_response else "",
                },
                "status": "skipped",
                "supersedes": [],
                "match_reasons": {},
                "retrieved": [],
            }

    # ── Step 0: Context Retrieval (Episodes + Observations + Stable User Memory) ──
    t0 = time.perf_counter()
    pq = prepare_query(user_message, conversation=conversation)
    history_mode = wants_history_context(user_message, conversation=conversation)
    if pre_retrieved is not None:
        retrieved_context = pre_retrieved
    else:
        print("[processor] Retrieving contextual memory for message...")
        retrieved_context = retrieve_context(
            user_message,
            conversation=conversation,
            prepared_query=pq,
            include_history=history_mode,
        )
    boost_eps = {
        str(e.get("episode_id"))
        for e in (retrieved_context or [])
        if e.get("episode_id") and e.get("episode_id") != "standalone"
    }
    boost_obs = {
        str(o.get("id"))
        for e in (retrieved_context or [])
        for o in (e.get("observations") or [])
        if o.get("id")
    }
    retrieved_stable = retrieve_stable_memory(
        query_tokens=pq.get("tokens", set()),
        query_vec=pq.get("vector"),
        top_k=6,
        include_history=history_mode,
        boost_episode_ids=boost_eps,
        boost_obs_ids=boost_obs,
    )
    core_dossier = get_core_dossier_text()
    formatted_retrieval = format_retrieved_context_for_prompt(
        retrieved_context,
        include_history=history_mode,
        stable_items=retrieved_stable,
        core_dossier=core_dossier,
    )
    retrieval_ms = 0.0 if pre_retrieved is not None else (time.perf_counter() - t0) * 1000.0

    # ── Step 1: Extract (or use host-LLM supplied signals) ────────────────
    if pre_extracted is not None:
        extracted = {
            "topics": list(pre_extracted.get("topics") or []),
            "entities": list(pre_extracted.get("entities") or []),
            "remove_entities": list(pre_extracted.get("remove_entities") or []),
            "entity_event": str(pre_extracted.get("entity_event") or "none").strip().lower(),
            "intent": str(pre_extracted.get("intent") or "statement"),
            "summary": str(pre_extracted.get("summary") or ""),
            "response": str(pre_extracted.get("response") or ""),
            "takeaway": str(pre_extracted.get("takeaway") or ""),
            "attribute": str(pre_extracted.get("attribute") or ""),
            "source": str(pre_extracted.get("source") or "user_stated"),
            "entity_types": pre_extracted.get("entity_types") or {},
            "eligible": pre_extracted.get("eligible"),
            "valid_until": pre_extracted.get("valid_until"),
            "contains_new_fact": bool(pre_extracted.get("contains_new_fact", False)),
            "is_clarification": bool(pre_extracted.get("is_clarification", False)),
            "stable_fact": str(pre_extracted.get("stable_fact") or ""),
            "stable_action": str(pre_extracted.get("stable_action") or "none"),
            "user_signals": list(pre_extracted.get("user_signals") or []),
            "extraction_failed": bool(pre_extracted.get("extraction_failed", False)),
            "extraction_source": "host_llm",
            "client": str(pre_extracted.get("client") or pre_extracted.get("source_model") or ""),
            "surface": str(pre_extracted.get("surface") or ""),
            "idempotency_key": str(pre_extracted.get("idempotency_key") or ""),
            "confidence": float(pre_extracted.get("confidence", 1.0)),
        }
        llm_extraction_ms = 0.0
        host_name = str(pre_extracted.get("source_model") or "host-llm")
        model_info = {
            "tier": "external",
            "label": "Host LLM",
            "reasoning_level": "External",
            "requested_model": host_name,
            "served_model": host_name,
            "completion_id": None,
            "system_fingerprint": None,
            "reasoning_effort": "external",
            "fallback_used": False,
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "verified": not bool(pre_extracted.get("extraction_failed", False)),
            "error": pre_extracted.get("error"),
        }
        _log(f"[processor] Using host-LLM extracted signals ({host_name}): {extracted}")
    else:
        preset = _extractor.resolve_preset(model_tier)
        provider_clean = (llm_provider or "groq").strip().lower()
        if provider_clean == "ollama":
            display_model = ollama_model or _extractor.ollama_model
        elif provider_clean == "gemini":
            display_model = gemini_model or _extractor.gemini_model
        else:
            display_model = preset["model"]
        _log(f"[processor] Extracting signals with {provider_clean} ({display_model})...")
        t1 = time.perf_counter()
        extracted = _extractor.extract(
            message=user_message,
            conversation=conversation,
            retrieved_info=formatted_retrieval,
            model_tier=preset["tier"],
            llm_provider=provider_clean,
            ollama_model=ollama_model,
            gemini_model=gemini_model,
            include_response=include_response,
            skip_gpu_check=skip_ollama_gpu_check,
        )
        llm_extraction_ms = (time.perf_counter() - t1) * 1000.0
        receipt = extracted.pop("model_receipt", None) or {}
        model_info = _build_model_info(preset, receipt)
        model_info["provider"] = provider_clean
        if provider_clean == "gemini":
            model_info["label"] = "Gemini"
            model_info["reasoning_level"] = "Flash-Lite" if "lite" in str(model_info["served_model"]).lower() else "Flash"
            model_info["requested_model"] = receipt.get("requested_model") or display_model
        elif provider_clean == "ollama":
            model_info["label"] = "Ollama"
            model_info["reasoning_level"] = "Local"
            model_info["requested_model"] = receipt.get("requested_model") or display_model
        _log(
            f"[processor] {provider_clean.capitalize()} receipt -> tier={model_info['tier']} | "
            f"served={model_info['served_model']} | id={model_info['completion_id']} | "
            f"tokens={model_info['total_tokens']} | verified={model_info['verified']}"
        )
        _log(f"[processor] Extracted : {extracted}")

    # ── Step 2: Check if observation worthy & lock write path per tenant ──
    if extracted.get("extraction_failed"):
        print(f"[processor] LLM extraction failed: {model_info.get('error')}")
        total_ms = (time.perf_counter() - t_total_start) * 1000.0
        timing_entry = _build_timing_entry(
            user_message=user_message,
            obs_id=None,
            status="llm_error",
            model_info=model_info,
            total_ms=total_ms,
            retrieval_ms=retrieval_ms,
            llm_extraction_ms=llm_extraction_ms,
        )
        append_query_timing(timing_entry)
        return {
            "observation": None,
            "episode": None,
            "candidate": None,
            "pending_episode": None,
            "pending_candidate": None,
            "match_score": 0.0,
            "decision_log": None,
            "timings": timing_entry,
            "model_info": model_info,
            "extracted": extracted,
            "status": "error",
            "supersedes": [],
            "match_reasons": {},
            "retrieved": retrieved_context,
            "warnings": [f"LLM extraction failed: {model_info.get('error') or 'unknown error'}"],
        }

    intent_norm = (extracted.get("intent") or "").strip().lower()
    entity_event = (extracted.get("entity_event") or "none").strip().lower()
    # Guard temporary absence from falsely triggering permanent team removal (e.g. "out of station")
    if is_temporary_absence(user_message, entity_event=entity_event):
        if extracted.get("remove_entities"):
            extracted["remove_entities"] = []
        if (extracted.get("attribute") or "").strip().lower() in {"", "team"}:
            extracted["attribute"] = "availability"
        if intent_norm in {"none", ""}:
            intent_norm = "update"
            extracted["intent"] = "update"

    is_inquiry = is_inquiry_intent(intent_norm)
    has_decl = _has_declarative_clause(user_message)
    if (
        is_inquiry
        and has_decl
        and not _is_conversational_clarification(user_message, extracted)
    ):
        # Preserve mixed declarative + question turns (e.g. stating a plan, then asking a follow-up)
        is_inquiry = False
        intent_norm = "statement"
        extracted["intent"] = "statement"
        extracted["contains_new_fact"] = True
    avail_state_change = has_availability_state_change(user_message, entity_event=entity_event)
    if (
        pre_extracted is None
        and not is_inquiry
        and _looks_like_question(user_message)
        and not extracted.get("contains_new_fact")
        and not avail_state_change
        and not extracted.get("remove_entities")
        and not extracted.get("valid_until")
        and not extracted.get("user_signals")
        and not _has_state_change_cue(user_message)
        and intent_norm in {"", "none", "fact", "statement"}
    ):
        is_inquiry = True
        intent_norm = "inquiring"
        extracted["intent"] = "inquiring"
    if is_availability_return(user_message, entity_event=entity_event) and (extracted.get("attribute") or "").strip().lower() in {"", "team", "tasks"}:
        extracted["attribute"] = "availability"
    # Never let read-only questions trigger supersession or bypass skipping just because
    # an attribute keyword (e.g. "team", "deadline") appeared in the question.
    # Mixed state-change + question turns (e.g. "Sid is back in town, can you help assign tasks?")
    # MUST be preserved as durable observations.
    has_durable_payload = bool(
        extracted.get("contains_new_fact")
        or avail_state_change
        or (not is_inquiry and (extracted.get("remove_entities") or extracted.get("attribute") or extracted.get("valid_until")))
    )
    is_read_only_query = is_inquiry and not has_durable_payload
    is_empty_extraction = (
        (not extracted.get("topics") and not extracted.get("entities"))
        and intent_norm in {"none", ""}
    )

    if is_empty_extraction or is_read_only_query:
        skip_reason = "read_only" if is_read_only_query else "skipped"
        print(f"[processor] Skipping observation storage ({skip_reason})")
        total_ms = (time.perf_counter() - t_total_start) * 1000.0
        timing_entry = _build_timing_entry(
            user_message=user_message,
            obs_id=None,
            status=skip_reason,
            model_info=model_info,
            total_ms=total_ms,
            retrieval_ms=retrieval_ms,
            llm_extraction_ms=llm_extraction_ms,
        )
        append_query_timing(timing_entry)
        print(
            f"[processor] Timings -> total={timing_entry['total_ms']}ms "
            f"(retrieval={timing_entry['breakdown']['retrieval_ms']}ms, "
            f"llm={timing_entry['breakdown']['llm_extraction_ms']}ms)"
        )
        return {
            "observation": None,
            "episode": None,
            "candidate": None,
            "pending_episode": None,
            "pending_candidate": None,
            "match_score": 0.0,
            "decision_log": None,
            "timings": timing_entry,
            "model_info": model_info,
            "extracted": extracted,
            "status": "skipped",
            "supersedes": [],
            "match_reasons": {},
            "retrieved": retrieved_context,
            "retrieved_stable_memory": retrieved_stable,
        }

    with tenant_lock():
        existing_observations = load_all_observations()
        idem_key = str(extracted.get("idempotency_key") or "").strip()
        dup_obs = _find_idempotent_match(user_message, intent_norm, idem_key, existing_observations)
        if dup_obs is not None:
            d_meta = dup_obs.setdefault("metadata", {})
            d_meta["confirmations"] = int(d_meta.get("confirmations") or 1) + 1
            d_meta["last_confirmed_at"] = get_current_time()
            update_observation(dup_obs)
            if d_meta["confirmations"] >= 2:
                derive_stable_memory_from_observation(dup_obs, routing_status="matched")
            return {
                "observation": dup_obs,
                "episode": None,
                "candidate": None,
                "pending_episode": None,
                "pending_candidate": None,
                "match_score": 1.0,
                "decision_log": None,
                "timings": None,
                "model_info": model_info,
                "extracted": extracted,
                "status": "idempotent_duplicate",
                "idempotent": True,
                "supersedes": [],
                "match_reasons": {},
                "retrieved": retrieved_context,
            }

        explicit_eligible = extracted.get("eligible")
        conf = float(extracted.get("confidence", 1.0))
        borderline = (explicit_eligible is False) or is_uncertain_borderline_statement(
            user_message,
            intent=intent_norm,
            confidence=conf,
        )
        obs_input = {
            **extracted,
            "eligible": False if borderline else True,
            "confidence": conf,
        }

        # Build & Persist observation + dense vector
        t2 = time.perf_counter()
        observation = create_observation(user_message, obs_input)
        if extracted.get("summary"):
            observation["metadata"]["summary"] = extracted["summary"]
        if extracted.get("remove_entities") and not is_inquiry:
            observation["metadata"]["remove_entities"] = extracted["remove_entities"]
        if extracted.get("entity_types"):
            observation["metadata"]["entity_types"] = extracted["entity_types"]
        if extracted.get("stable_fact"):
            observation["metadata"]["stable_fact"] = extracted["stable_fact"]
        if extracted.get("stable_action") and extracted.get("stable_action") != "none":
            observation["metadata"]["stable_action"] = extracted["stable_action"]
        if extracted.get("entity_event") and extracted.get("entity_event") != "none":
            observation["metadata"]["entity_event"] = extracted["entity_event"]
        if extracted.get("extraction_source"):
            observation["metadata"]["extraction_source"] = extracted["extraction_source"]
        if extracted.get("is_clarification"):
            observation["metadata"]["is_clarification"] = True
        if extracted.get("user_signals"):
            observation["metadata"]["user_signals"] = extracted["user_signals"]
        if (
            not (extracted.get("stable_fact") and extracted.get("stable_action") in {"add", "update", "delete"})
            and _is_conversational_clarification(user_message, extracted)
        ):
            observation["metadata"]["conversational_only"] = True
            observation["metadata"].pop("stable_fact", None)
            observation["metadata"].pop("stable_action", None)
        print(f"[processor] Built observation: {observation['id']} (eligible={observation['metadata'].get('eligible')})")

        # ── Step 3: Persist observation ───────────────────────────────────
        append_observation(observation)
        print(f"[processor] Saved observation {observation['id']} to disk")

        # Hybrid Skipped-Message Rule: store uncertain/borderline statements as eligible=False
        # without indexing into vectors or polluting Candidates/Episodes.
        if borderline:
            observation_storage_ms = (time.perf_counter() - t2) * 1000.0
            total_ms = (time.perf_counter() - t_total_start) * 1000.0
            timing_entry = _build_timing_entry(
                user_message=user_message,
                obs_id=observation["id"],
                status="recorded_ineligible",
                model_info=model_info,
                total_ms=total_ms,
                retrieval_ms=retrieval_ms,
                llm_extraction_ms=llm_extraction_ms,
                observation_storage_ms=observation_storage_ms,
            )
            append_query_timing(timing_entry)
            return {
                "observation": observation,
                "episode": None,
                "candidate": None,
                "pending_episode": None,
                "pending_candidate": None,
                "match_score": 0.0,
                "decision_log": None,
                "timings": timing_entry,
                "model_info": model_info,
                "extracted": extracted,
                "status": "recorded_ineligible",
                "supersedes": [],
                "match_reasons": {},
                "retrieved": retrieved_context,
            }

        # Persist dense vector in binary sidecar file (Option B)
        store_observation_vector(
            obs_id=observation["id"],
            text=observation["text"],
            topics=observation.get("topics", []),
            entities=observation.get("entities", [])
        )
        observation_storage_ms = (time.perf_counter() - t2) * 1000.0
        print(f"[processor] Saved dense vector for {observation['id']} to vectors.npz")

        # Pure User-Model identity statements update user_profile directly without creating a stray Waiting Group
        extra_topics = {t.lower() for t in (observation.get("topics") or []) if t.lower() not in {"identity", "personal", "profile"}}
        if is_pure_user_model_statement(user_message, extracted.get("user_signals")) and not extra_topics and len(observation.get("entities") or []) <= 1:
            observation["metadata"]["user_model_only"] = True
            update_observation(observation)
            stable_item = derive_stable_memory_from_observation(
                observation,
                routing_status="user_model",
                episode=None,
            )
            total_ms = (time.perf_counter() - t_total_start) * 1000.0
            timing_entry = _build_timing_entry(
                user_message=user_message,
                obs_id=observation["id"],
                status="user_model_updated",
                model_info=model_info,
                total_ms=total_ms,
                retrieval_ms=retrieval_ms,
                llm_extraction_ms=llm_extraction_ms,
                observation_storage_ms=observation_storage_ms,
            )
            append_query_timing(timing_entry)
            return {
                "observation": observation,
                "episode": None,
                "candidate": None,
                "pending_episode": None,
                "pending_candidate": None,
                "match_score": 0.0,
                "decision_log": None,
                "stable_memory": stable_item,
                "timings": timing_entry,
                "model_info": model_info,
                "extracted": extracted,
                "status": "user_model_updated",
                "supersedes": [],
                "match_reasons": {},
                "retrieved": retrieved_context,
                "retrieved_stable_memory": retrieved_stable,
            }

        all_obs_with_new = list(existing_observations) + [observation]

        # ── Step 4 & 5: 3-Zone Episode Matching & Candidate Layer ─────────
        t3 = time.perf_counter()
        matched_or_new_episode = None
        candidate_obj = None
        pending_episode = None
        pending_candidate = None
        match_score = 0.0
        decision_log = None
        status = "error"
        superseded_ids: list[str] = []
        match_reasons: dict = {}

        try:
            episodes = load_all_episodes()
            match_eval = evaluate_episode_match(
                observation=observation,
                episodes=episodes,
                retrieved_context=retrieved_context,
            )
            decision = match_eval["decision"]
            match_score = match_eval["score"]
            if match_eval.get("evaluations"):
                match_reasons = match_eval["evaluations"][0].get("match_reasons") or {}

            if decision == "matched":
                matched = update_episode_with_observation(
                    match_eval["episode"],
                    observation,
                    extracted=extracted,
                )
                update_episode(matched)
                superseded_ids = _supersede_conflicting_observations(
                    matched,
                    observation,
                    remove_entities=extracted.get("remove_entities"),
                    attribute=extracted.get("attribute", ""),
                    intent=intent_norm,
                    all_obs=all_obs_with_new,
                )
                matched_or_new_episode = matched
                status = "matched"
                top_metrics = (match_eval["evaluations"][0]["metrics"] if match_eval.get("evaluations") else {})
                reason = (
                    f"Matched {matched['episode_id']} (score={match_score:.4f} >= 0.50): "
                    f"dense_sim={top_metrics.get('dense_sim', 0):.4f}, "
                    f"entity_j={top_metrics.get('entity_jaccard', 0):.4f}, "
                    f"topic_j={top_metrics.get('topic_jaccard', 0):.4f}, "
                    f"cohesion={top_metrics.get('cohesion_bonus', 0):.4f}, "
                    f"prior={top_metrics.get('retrieval_prior', 0):.4f}, "
                    f"recency={top_metrics.get('recency_bonus', 0):.4f}."
                )
                print(f"[processor] Observation linked to existing episode: {matched['episode_id']} (score={match_score})")

            elif decision == "ambiguous":
                pending_episode = match_eval["episode"]
                status = "ambiguous"
                top_metrics = (match_eval["evaluations"][0]["metrics"] if match_eval.get("evaluations") else {})
                ambig_why = match_eval.get("ambiguous_reason") or "gray_zone_confidence"
                band_desc = (
                    f"close_competition within < 0.08 (score={match_score:.4f})"
                    if ambig_why == "close_competition"
                    else f"0.35 <= score={match_score:.4f} < 0.50"
                )
                ep_anchors = match_reasons.get("shared_anchors") or []
                anchor_note = f", anchors={','.join(ep_anchors)}" if ep_anchors else ""
                reason = (
                    f"Held as ambiguous against {pending_episode['episode_id']} ({band_desc}): "
                    f"dense_sim={top_metrics.get('dense_sim', 0):.4f}, "
                    f"entity_j={top_metrics.get('entity_jaccard', 0):.4f}, "
                    f"topic_j={top_metrics.get('topic_jaccard', 0):.4f}{anchor_note}. Awaiting user confirmation."
                )
                print(
                    f"[processor] Ambiguous match to {pending_episode['episode_id']} "
                    f"(score={match_score}, reason={ambig_why}) - awaiting user confirmation"
                )

            else:
                # Check Candidate Layer with 3-zone ambiguity & disjoint-entity guard
                candidates = load_all_candidates()
                cand_eval = evaluate_candidate_match(observation, candidates)
                best_ep_id = match_eval.get("best_episode_id") or "none"
                ep_match_score = match_score
                anchor_tokens = cand_eval.get("anchor_tokens") or []

                if cand_eval["decision"] == "ambiguous":
                    pending_candidate = cand_eval["candidate"]
                    match_score = cand_eval["score"]
                    status = "ambiguous"
                    if anchor_tokens:
                        match_reasons = {**match_reasons, "shared_anchors": anchor_tokens}
                    anchor_note = (
                        f" Shared project anchor(s): {', '.join(anchor_tokens)}."
                        if anchor_tokens else ""
                    )
                    reason = (
                        f"Similar topic/anchor to candidate {pending_candidate['candidate_id']} "
                        f"(score={match_score:.4f}) but entities/context differ;{anchor_note} "
                        f"awaiting user confirmation whether this is the same project."
                    )
                    print(
                        f"[processor] Ambiguous candidate match to {pending_candidate['candidate_id']} "
                        f"(score={match_score}) - awaiting user confirmation"
                    )
                else:
                    cand_result = process_observation(
                        observation,
                        candidates=candidates,
                        pre_evaluated=cand_eval,
                        observations=all_obs_with_new,
                    )
                    status = cand_result["status"]  # "candidate" or "promoted"
                    candidate_obj = cand_result.get("candidate")
                    matched_or_new_episode = cand_result.get("episode")
                    if cand_eval.get("decision") == "matched":
                        match_score = cand_eval["score"]
                    superseded_ids = _supersede_conflicting_observations(
                        matched_or_new_episode or candidate_obj,
                        observation,
                        remove_entities=extracted.get("remove_entities"),
                        attribute=extracted.get("attribute", ""),
                        intent=intent_norm,
                        all_obs=all_obs_with_new,
                    )
                    if status == "promoted" and matched_or_new_episode is not None:
                        reason = (
                            f"Best episode {best_ep_id} scored {ep_match_score:.4f} (< 0.35); "
                            f"routed to candidate layer (cand_score={match_score:.4f}) and promoted to new episode {matched_or_new_episode['episode_id']}."
                        )
                        print(f"[processor] Candidate promoted to episode: {matched_or_new_episode['episode_id']}")
                    else:
                        status = "candidate"
                        cand_id = candidate_obj["candidate_id"] if candidate_obj else "unknown"
                        cand_count = len(candidate_obj.get("related_observations", [])) if candidate_obj else 0
                        cand_detail = (
                            f"matched candidate {cand_id} (cand_score={cand_eval['score']:.4f}, {cand_count}/3 obs)"
                            if cand_eval.get("decision") == "matched"
                            else f"stored in candidate {cand_id} ({cand_count}/3 obs)"
                        )
                        reason = (
                            f"Best episode {best_ep_id} scored {ep_match_score:.4f} (< 0.35); "
                            f"{cand_detail}."
                        )
                        print(f"[processor] Stored in candidate memory: {cand_id}")

            shadow_fast = evaluate_fast_promotion_shadow(observation)
            if superseded_ids:
                sync_stable_memory_on_supersede(superseded_ids)
            stable_item = derive_stable_memory_from_observation(
                observation,
                routing_status=status,
                episode=matched_or_new_episode,
            )
            if pre_extracted is None:
                schedule_user_model_consolidation(dirty_threshold=4, use_llm=False)
            target_obj = matched_or_new_episode or pending_episode or pending_candidate or candidate_obj
            decision_log = {
                "log_id": generate_id("log"),
                "timestamp": get_current_time(),
                "obs_id": observation["id"],
                "obs_text": redact_sensitive_text(observation.get("text", ""), max_len=160),
                "obs_topics": observation.get("topics", []),
                "obs_entities": observation.get("entities", []),
                "obs_intent": observation.get("intent", ""),
                "decision": status,
                "target_id": (
                    target_obj.get("episode_id") or target_obj.get("candidate_id")
                    if target_obj else None
                ),
                "target_title": target_obj.get("title") if target_obj else None,
                "final_score": match_score,
                "thresholds": {"high": 0.50, "low": 0.35},
                "reason": reason,
                "shadow_fast_promotion": shadow_fast,
                "episodes_evaluated": match_eval.get("evaluations", []),
            }
            append_decision_log(decision_log)

        except ValueError as ve:
            raise ve
        except Exception as e:
            status = "error"
            print(f"\n[processor] !!! ERROR: failed during episode/candidate stage: {e}!!!\n")
            try:
                decision_log = {
                    "log_id": generate_id("log"),
                    "timestamp": get_current_time(),
                    "obs_id": observation["id"],
                    "obs_text": redact_sensitive_text(observation.get("text", ""), max_len=160),
                    "obs_topics": observation.get("topics", []),
                    "obs_entities": observation.get("entities", []),
                    "obs_intent": observation.get("intent", ""),
                    "decision": "error",
                    "target_id": None,
                    "target_title": None,
                    "final_score": match_score,
                    "thresholds": {"high": 0.50, "low": 0.35},
                    "reason": f"Episode/candidate stage error: {e}",
                    "episodes_evaluated": [],
                }
                append_decision_log(decision_log)
            except Exception:
                pass

        # ── Step 6: Record timings & return summary ───────────────────────
        episode_matching_ms = (time.perf_counter() - t3) * 1000.0
        total_ms = (time.perf_counter() - t_total_start) * 1000.0

        timing_entry = _build_timing_entry(
            user_message=user_message,
            obs_id=observation["id"],
            status=status,
            model_info=model_info,
            total_ms=total_ms,
            retrieval_ms=retrieval_ms,
            llm_extraction_ms=llm_extraction_ms,
            observation_storage_ms=observation_storage_ms,
            episode_matching_ms=episode_matching_ms,
        )
        append_query_timing(timing_entry)
        print(
            f"[processor] Timings -> total={timing_entry['total_ms']}ms "
            f"(retrieval={timing_entry['breakdown']['retrieval_ms']}ms, "
            f"llm={timing_entry['breakdown']['llm_extraction_ms']}ms, "
            f"obs_save={timing_entry['breakdown']['observation_storage_ms']}ms, "
            f"ep_match={timing_entry['breakdown']['episode_matching_ms']}ms)"
        )

        return {
            "observation": observation,
            "episode": matched_or_new_episode,
            "candidate": candidate_obj,
            "pending_episode": pending_episode,
            "pending_candidate": pending_candidate,
            "match_score": match_score,
            "decision_log": decision_log,
            "stable_memory": locals().get("stable_item"),
            "timings": timing_entry,
            "model_info": model_info,
            "extracted": extracted,
            "status": status,
            "supersedes": superseded_ids,
            "match_reasons": match_reasons,
            "retrieved": retrieved_context,
            "retrieved_stable_memory": retrieved_stable,
        }


# Resolves an ambiguous observation match based on user confirmation:
# - If target_episode_id is provided, links the observation to that episode.
# - If target_candidate_id is provided, attaches the observation to that candidate (and promotes if ready).
# - Otherwise, creates a brand new separate candidate (force_new=True).
def confirm_ambiguous_match(
    obs_id: str,
    target_episode_id: str | None = None,
    target_candidate_id: str | None = None,
) -> dict:
    with tenant_lock():
        observations = load_all_observations()
        obs = next((o for o in observations if o.get("id") == obs_id), None)
        if obs is None:
            raise ValueError(f"Observation '{obs_id}' not found")

        safe_obs_text = redact_sensitive_text(obs.get("text", ""), max_len=160)

        if target_episode_id:
            episodes = load_all_episodes()
            ep = next((e for e in episodes if e.get("episode_id") == target_episode_id), None)
            if ep is None:
                raise ValueError(f"Episode '{target_episode_id}' not found")
            if obs_id in (ep.get("related_observations") or []):
                return {"status": "matched", "episode": ep, "candidate": None, "decision_log": None, "idempotent": True}
            updated = update_episode_with_observation(ep, obs)
            update_episode(updated)
            sup_ids = _supersede_conflicting_observations(
                updated,
                obs,
                remove_entities=(obs.get("metadata") or {}).get("remove_entities"),
                attribute=(obs.get("metadata") or {}).get("attribute", ""),
                intent=obs.get("intent", ""),
            )
            if sup_ids:
                sync_stable_memory_on_supersede(sup_ids)
            derive_stable_memory_from_observation(obs, routing_status="matched", episode=updated)
            log_entry = {
                "log_id": generate_id("log"),
                "timestamp": get_current_time(),
                "obs_id": obs["id"],
                "obs_text": safe_obs_text,
                "obs_topics": obs.get("topics", []),
                "obs_entities": obs.get("entities", []),
                "obs_intent": obs.get("intent", ""),
                "decision": "user_confirmed_link",
                "target_id": updated["episode_id"],
                "target_title": updated.get("title"),
                "final_score": None,
                "thresholds": {"high": 0.50, "low": 0.35},
                "reason": f"User manually confirmed linking {obs['id']} to {updated['episode_id']}.",
                "episodes_evaluated": [],
            }
            append_decision_log(log_entry)
            return {"status": "matched", "episode": updated, "candidate": None, "decision_log": log_entry}

        if target_candidate_id:
            candidates = load_all_candidates()
            cand = next((c for c in candidates if c.get("candidate_id") == target_candidate_id), None)
            if cand is None:
                raise ValueError(f"Candidate '{target_candidate_id}' not found")
            if obs_id in (cand.get("related_observations") or []):
                return {"status": "candidate", "episode": None, "candidate": cand, "decision_log": None, "idempotent": True}
            updated_cand = update_candidate_with_observation(cand, obs)
            if len(updated_cand["related_observations"]) >= MIN_OBSERVATIONS_FOR_EPISODE:
                promoted_ep = promote_candidate(updated_cand)
                if promoted_ep is not None:
                    res_status = "promoted"
                    final_cand = None
                else:
                    res_status = "candidate"
                    final_cand = updated_cand
            else:
                promoted_ep = None
                res_status = "candidate"
                final_cand = updated_cand
            derive_stable_memory_from_observation(obs, routing_status=res_status, episode=promoted_ep)
            target_obj = promoted_ep or final_cand
            log_entry = {
                "log_id": generate_id("log"),
                "timestamp": get_current_time(),
                "obs_id": obs["id"],
                "obs_text": safe_obs_text,
                "obs_topics": obs.get("topics", []),
                "obs_entities": obs.get("entities", []),
                "obs_intent": obs.get("intent", ""),
                "decision": "user_confirmed_candidate_link",
                "target_id": (target_obj.get("episode_id") or target_obj.get("candidate_id")) if target_obj else None,
                "target_title": target_obj.get("title") if target_obj else None,
                "final_score": None,
                "thresholds": {"high": SIMILARITY_THRESHOLD, "low": CANDIDATE_LOW_THRESHOLD},
                "reason": f"User confirmed linking {obs['id']} to candidate {target_candidate_id} ({res_status}).",
                "episodes_evaluated": [],
            }
            append_decision_log(log_entry)
            return {"status": res_status, "episode": promoted_ep, "candidate": final_cand, "decision_log": log_entry}

        cand_result = process_observation(obs, force_new=True)
        derive_stable_memory_from_observation(obs, routing_status=cand_result["status"], episode=cand_result.get("episode"))
        target_obj = cand_result.get("episode") or cand_result.get("candidate")
        log_entry = {
            "log_id": generate_id("log"),
            "timestamp": get_current_time(),
            "obs_id": obs["id"],
            "obs_text": safe_obs_text,
            "obs_topics": obs.get("topics", []),
            "obs_entities": obs.get("entities", []),
            "obs_intent": obs.get("intent", ""),
            "decision": f"user_rejected_to_{cand_result['status']}",
            "target_id": (target_obj.get("episode_id") or target_obj.get("candidate_id")) if target_obj else None,
            "target_title": target_obj.get("title") if target_obj else None,
            "final_score": None,
            "thresholds": {"high": 0.50, "low": 0.35},
            "reason": f"User rejected ambiguous episode link; routed {obs['id']} to candidate layer ({cand_result['status']}).",
            "episodes_evaluated": [],
        }
        append_decision_log(log_entry)
        return {
            "status": cand_result["status"],
            "episode": cand_result.get("episode"),
            "candidate": cand_result.get("candidate"),
            "decision_log": log_entry,
        }


def ingest_observation(
    text: str,
    topics: list[str] | None = None,
    entities: list[str] | None = None,
    intent: str = "statement",
    remove_entities: list[str] | None = None,
    summary: str = "",
    takeaway: str = "",
    conversation: list | None = None,
    source_model: str = "mcp-host",
    attribute: str = "",
    source: str = "user_stated",
    entity_types: dict | None = None,
    eligible: bool | None = None,
    valid_until: str | None = None,
    client: str = "",
    surface: str = "",
    idempotency_key: str = "",
    confidence: float = 1.0,
    stable_fact: str = "",
    stable_action: str = "none",
) -> dict:
    """Ingest pre-extracted signals from a host LLM (Claude/Gemini/ChatGPT) through JAMES."""
    pre_extracted = {
        "topics": topics or [],
        "entities": entities or [],
        "remove_entities": remove_entities or [],
        "intent": intent or "statement",
        "summary": summary or "",
        "response": "",
        "takeaway": takeaway or "",
        "source_model": source_model,
        "attribute": attribute or "",
        "source": source or "user_stated",
        "entity_types": entity_types or {},
        "eligible": eligible,
        "valid_until": valid_until,
        "client": client or source_model,
        "surface": surface,
        "idempotency_key": idempotency_key,
        "confidence": confidence,
        "stable_fact": stable_fact or "",
        "stable_action": stable_action or "none",
    }
    return process_input(
        user_message=text,
        conversation=conversation,
        pre_extracted=pre_extracted,
    )
