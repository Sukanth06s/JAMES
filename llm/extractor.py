import json
import os
import re
import threading
import time
import httpx
from pydantic import BaseModel, Field, ValidationError
from .client import get_groq_client
from .prompts import build_prompt
from groq import RateLimitError
from groq import APIError

USE_GROQ = 1
OLLAMA_HOST = (os.getenv("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
_GEMINI_CACHE_LOCK = threading.Lock()
_GEMINI_MODELS_CACHE: dict = {"ts": 0.0, "key_tag": "", "data": None}
_GEMINI_CACHE_TTL_S = 300.0
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"


def get_gemini_api_key() -> str:
    """Return configured Google AI Studio API key from environment (never logged)."""
    return (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()


def _sanitize_gemini_error(msg: str, api_key: str) -> str:
    cleaned = str(msg or "")
    if api_key:
        cleaned = cleaned.replace(api_key, "[REDACTED]")
    return re.sub(r"([?&]key=)[^&\s]+", r"\1[REDACTED]", cleaned)


def _gemini_sort_key(model_id: str) -> tuple:
    nums = tuple(int(n) for n in re.findall(r"\d+", model_id)[:3])
    is_lite = "lite" in model_id
    is_preview = "preview" in model_id or "exp" in model_id
    return (nums, not is_preview, not is_lite, model_id)


def list_gemini_models(force_refresh: bool = False) -> dict:
    """Query Google AI Studio for live generateContent-capable Gemini Flash models."""
    api_key = get_gemini_api_key()
    if not api_key:
        return {
            "configured": False,
            "models": [],
            "default_model": DEFAULT_GEMINI_MODEL,
            "error": "GEMINI_API_KEY is not set in .env.",
        }

    key_tag = f"{len(api_key)}:{api_key[-4:]}" if len(api_key) >= 4 else str(len(api_key))
    now = time.time()
    if not force_refresh:
        with _GEMINI_CACHE_LOCK:
            cached = _GEMINI_MODELS_CACHE.get("data")
            if (
                cached is not None
                and _GEMINI_MODELS_CACHE.get("key_tag") == key_tag
                and (now - float(_GEMINI_MODELS_CACHE.get("ts") or 0.0)) < _GEMINI_CACHE_TTL_S
            ):
                return cached

    try:
        with httpx.Client(timeout=8.0) as client:
            res = client.get(
                f"{GEMINI_API_BASE}/models",
                headers={"x-goog-api-key": api_key},
                params={"pageSize": 100},
            )
            res.raise_for_status()
            raw_models = res.json().get("models") or []
    except Exception as exc:
        return {
            "configured": True,
            "models": [
                {"name": DEFAULT_GEMINI_MODEL, "display_name": "Gemini 3.5 Flash", "is_lite": False},
                {"name": "gemini-3.5-flash-lite", "display_name": "Gemini 3.5 Flash-Lite", "is_lite": True},
            ],
            "default_model": DEFAULT_GEMINI_MODEL,
            "error": _sanitize_gemini_error(str(exc), api_key),
        }

    flash_models = []
    for item in raw_models:
        raw_name = str(item.get("name") or "")
        model_id = raw_name.removeprefix("models/").strip()
        methods = item.get("supportedGenerationMethods") or []
        lower_id = model_id.lower()
        if "generateContent" not in methods:
            continue
        if not lower_id.startswith("gemini-") or "flash" not in lower_id:
            continue
        if any(skip in lower_id for skip in ("image", "audio", "tts", "thinking", "embedding", "live")):
            continue
        # Hide shut-down legacy 1.x / 2.0 endpoints if newer Flash models are listed
        if re.match(r"^gemini-(1\.|2\.0-)", lower_id):
            continue
        flash_models.append({
            "name": model_id,
            "display_name": str(item.get("displayName") or model_id),
            "is_lite": "lite" in lower_id,
            "description": str(item.get("description") or "")[:160],
        })

    flash_models.sort(key=lambda m: _gemini_sort_key(m["name"]), reverse=True)
    default_model = flash_models[0]["name"] if flash_models else DEFAULT_GEMINI_MODEL
    data = {
        "configured": True,
        "models": flash_models,
        "default_model": default_model,
        "error": None if flash_models else "No active Gemini Flash models returned for this API key.",
    }
    with _GEMINI_CACHE_LOCK:
        _GEMINI_MODELS_CACHE["ts"] = now
        _GEMINI_MODELS_CACHE["key_tag"] = key_tag
        _GEMINI_MODELS_CACHE["data"] = data
    return data


def list_ollama_models() -> dict:
    """Query local Ollama for installed models (/api/tags) and GPU-loaded models (/api/ps)."""
    try:
        with httpx.Client(timeout=3.0) as client:
            tags_res = client.get(f"{OLLAMA_HOST}/api/tags")
            tags_res.raise_for_status()
            ps_res = client.get(f"{OLLAMA_HOST}/api/ps")
            ps_res.raise_for_status()
    except Exception as exc:
        return {
            "reachable": False,
            "host": OLLAMA_HOST,
            "models": [],
            "loaded_models": [],
            "error": str(exc),
        }

    ps_map = {}
    loaded_models = []
    for item in (ps_res.json().get("models") or []):
        name = item.get("name") or item.get("model") or ""
        size_vram = int(item.get("size_vram") or 0)
        size = int(item.get("size") or 0)
        if name:
            entry = {
                "name": name,
                "size": size,
                "size_vram": size_vram,
                "gpu_loaded": size_vram > 0,
            }
            ps_map[name] = entry
            loaded_models.append(entry)

    models = []
    for item in (tags_res.json().get("models") or []):
        name = item.get("name") or item.get("model") or ""
        if not name:
            continue
        details = item.get("details") or {}
        ps_info = ps_map.get(name) or {}
        models.append({
            "name": name,
            "size": int(item.get("size") or 0),
            "parameter_size": details.get("parameter_size") or "",
            "quantization": details.get("quantization_level") or "",
            "loaded": bool(ps_info),
            "gpu_loaded": bool(ps_info.get("gpu_loaded")),
            "size_vram": int(ps_info.get("size_vram") or 0),
        })

    return {
        "reachable": True,
        "host": OLLAMA_HOST,
        "models": models,
        "loaded_models": loaded_models,
        "error": None,
    }


def is_ollama_model_loaded_in_gpu(model_name: str) -> tuple[bool, dict]:
    """Return (True, model_ps_info) if model_name is currently loaded in GPU VRAM (single /api/ps call)."""
    clean = (model_name or "").strip()
    if not clean:
        return False, {"error": "No Ollama model selected."}
    try:
        with httpx.Client(timeout=3.0) as client:
            ps_res = client.get(f"{OLLAMA_HOST}/api/ps")
            ps_res.raise_for_status()
            models = ps_res.json().get("models") or []
    except Exception:
        return False, {"error": f"Local Ollama is not reachable at {OLLAMA_HOST}."}
    for item in models:
        name = item.get("name") or item.get("model") or ""
        size_vram = int(item.get("size_vram") or 0)
        if name == clean and size_vram > 0:
            return True, {
                "name": name,
                "size": int(item.get("size") or 0),
                "size_vram": size_vram,
                "gpu_loaded": True,
            }
    return False, {"error": f"Ollama model '{clean}' is not loaded into GPU VRAM yet."}


def load_ollama_model_to_gpu(model_name: str, keep_alive: str = "15m") -> dict:
    """Load an installed Ollama model into memory and verify GPU VRAM residency."""
    clean = (model_name or "").strip()
    if not clean:
        raise ValueError("Model name is required.")
    status = list_ollama_models()
    if not status.get("reachable"):
        raise RuntimeError(f"Local Ollama is not reachable at {OLLAMA_HOST}.")
    installed = {m["name"] for m in status.get("models") or []}
    if clean not in installed:
        raise ValueError(f"Model '{clean}' is not installed in local Ollama.")

    with httpx.Client(timeout=120.0) as client:
        res = client.post(
            f"{OLLAMA_HOST}/api/generate",
            json={
                "model": clean,
                "prompt": "",
                "stream": False,
                "keep_alive": keep_alive,
            },
        )
        res.raise_for_status()

    gpu_ok, info = is_ollama_model_loaded_in_gpu(clean)
    if not gpu_ok:
        raise RuntimeError(
            f"Model '{clean}' loaded in Ollama, but GPU VRAM residency was not detected (size_vram=0)."
        )
    return {
        "status": "loaded",
        "model": clean,
        "gpu_loaded": True,
        "size_vram": info.get("size_vram", 0),
        "size": info.get("size", 0),
    }

# 3 reasoning/speed model tiers (all <= 27B Groq free-tier models; avoids heavy 120B latency)
MODEL_PRESETS = {
    "fast": {
        "tier": "fast",
        "label": "Fast",
        "reasoning_level": "Low",
        "model": "openai/gpt-oss-20b",
        "reasoning_effort": "low",
        "description": "Fastest response (20B GPT-OSS, low reasoning)",
    },
    "balanced": {
        "tier": "balanced",
        "label": "Qwen",
        "reasoning_level": "Medium",
        "model": "qwen/qwen3.8-27b",
        "reasoning_effort": "medium",
        "description": "Fresher 2025 knowledge & extraction (27B Qwen3.8)",
    },
    "deep": {
        "tier": "deep",
        "label": "Deep",
        "reasoning_level": "High",
        "model": "qwen/qwen3.8-27b",
        "reasoning_effort": "high",
        "description": "Deepest synthesis (27B Qwen3.8, high depth)",
    },
}


def _parse_json_object(raw_content: str) -> dict:
    """Parse a JSON object from LLM output, stripping think tags, fences, prose, and trailing commas."""
    text = (raw_content or "").strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"\s*```$", "", text).strip()

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = text[start : end + 1]
        for attempt in (candidate, re.sub(r",\s*([}\]])", r"\1", candidate)):
            try:
                parsed = json.loads(attempt)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue

    raise json.JSONDecodeError("Could not parse a valid JSON object from LLM output", text, 0)


_VALID_SIGNAL_DIMENSIONS = {"identity", "goal", "interest", "relationship", "global_rule"}
_VALID_ENTITY_EVENTS = {"none", "permanent_remove", "temporary_away", "returned"}
_VALID_ATTRIBUTE_KEYS = {
    "", "resolution", "fps", "framerate", "camera", "transfer", "sensor",
    "deadline", "budget", "team", "availability", "stack", "role", "location",
    "status", "schedule", "preference", "goal", "decision", "hardware",
    "architecture", "tasks",
}


class UserSignalPayload(BaseModel):
    dimension: str
    action: str = "add"
    scope: str = "global"
    target: str = ""
    relation_type: str = ""
    value: str = ""
    replaces: str = ""
    explicit: bool = True


class ExtractionPayload(BaseModel):
    topics: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    remove_entities: list[str] = Field(default_factory=list)
    entity_event: str = "none"
    intent: str = ""
    attribute: str = ""
    valid_until: str | None = None
    eligible: bool | None = True
    contains_new_fact: bool = False
    is_clarification: bool = False
    stable_fact: str = ""
    stable_action: str = "none"
    user_signals: list[dict] = Field(default_factory=list)
    summary: str = ""
    takeaway: str = ""
    response: str = ""
    confidence: float | None = None


def _build_extraction_json_schema(include_response: bool = True) -> dict:
    """Flat, $ref-free JSON schema accepted by Gemini responseJsonSchema and Ollama format."""
    props: dict = {
        "topics": {"type": "array", "items": {"type": "string"}},
        "entities": {"type": "array", "items": {"type": "string"}},
        "remove_entities": {"type": "array", "items": {"type": "string"}},
        "entity_event": {
            "type": "string",
            "enum": ["none", "permanent_remove", "temporary_away", "returned"],
        },
        "intent": {"type": "string"},
        "attribute": {"type": "string"},
        "valid_until": {"type": "string", "nullable": True},
        "eligible": {"type": "boolean"},
        "contains_new_fact": {"type": "boolean"},
        "is_clarification": {"type": "boolean"},
        "stable_fact": {"type": "string"},
        "stable_action": {"type": "string", "enum": ["add", "update", "delete", "none"]},
        "user_signals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "dimension": {
                        "type": "string",
                        "enum": ["identity", "goal", "interest", "relationship", "global_rule"],
                    },
                    "action": {"type": "string", "enum": ["add", "update", "delete"]},
                    "scope": {"type": "string", "enum": ["global", "project"]},
                    "target": {"type": "string"},
                    "relation_type": {"type": "string"},
                    "value": {"type": "string"},
                    "replaces": {"type": "string"},
                    "explicit": {"type": "boolean"},
                },
                "required": ["dimension", "action", "value"],
            },
        },
        "summary": {"type": "string"},
        "takeaway": {"type": "string"},
    }
    req = [
        "topics", "entities", "remove_entities", "entity_event", "intent",
        "attribute", "eligible", "contains_new_fact", "is_clarification",
        "stable_fact", "stable_action", "user_signals", "summary", "takeaway",
    ]
    if include_response:
        props["response"] = {"type": "string"}
        req.append("response")
    return {"type": "object", "properties": props, "required": req}


def _clean_user_signals(raw_signals) -> list[dict]:
    if not isinstance(raw_signals, list):
        return []
    out: list[dict] = []
    for item in raw_signals[:4]:
        if not isinstance(item, dict):
            continue
        dim = str(item.get("dimension") or "").strip().lower()
        if dim not in _VALID_SIGNAL_DIMENSIONS:
            continue
        act = str(item.get("action") or "add").strip().lower()
        if act not in {"add", "update", "delete"}:
            act = "add"
        scope = str(item.get("scope") or "global").strip().lower()
        if scope not in {"global", "project"}:
            scope = "global"
        val = str(item.get("value") or "").strip()
        target = str(item.get("target") or "").strip()
        if not val and not target:
            continue
        out.append({
            "dimension": dim,
            "action": act,
            "scope": scope,
            "target": target,
            "relation_type": str(item.get("relation_type") or "").strip().lower(),
            "value": val or target,
            "replaces": str(item.get("replaces") or "").strip(),
            "explicit": bool(item.get("explicit", True)),
        })
    return out


def _normalize_extracted(parsed: dict, include_response: bool = True) -> dict:
    """Validate and normalize LLM extraction fields to match core/processor.py contracts."""
    try:
        model_obj = ExtractionPayload.model_validate({
            k: v for k, v in (parsed or {}).items()
            if v is not None or k in {"valid_until", "eligible", "confidence"}
        })
        parsed_dict = model_obj.model_dump()
    except ValidationError:
        parsed_dict = dict(parsed or {})

    def _clean_list(val, lowercase: bool = False, limit: int | None = None) -> list[str]:
        if not isinstance(val, list):
            return []
        seen = set()
        out = []
        for item in val:
            s = str(item or "").strip()
            if lowercase:
                s = s.lower()
            key = s.lower()
            if s and key not in seen:
                seen.add(key)
                out.append(s)
                if limit and len(out) >= limit:
                    break
        return out

    intent_raw = str(parsed_dict.get("intent") or "").strip().lower()
    if "/" in intent_raw:
        intent_raw = intent_raw.split("/", 1)[0].strip()

    eligible_raw = parsed_dict.get("eligible")
    eligible = eligible_raw if isinstance(eligible_raw, bool) else None

    valid_until_raw = parsed_dict.get("valid_until")
    valid_until = str(valid_until_raw).strip() if valid_until_raw else None

    entity_event_raw = str(parsed_dict.get("entity_event") or "none").strip().lower()
    entity_event = entity_event_raw if entity_event_raw in _VALID_ENTITY_EVENTS else "none"

    attr_raw = str(parsed_dict.get("attribute") or "").strip().lower()
    if attr_raw == "framerate":
        attr_raw = "fps"
    is_clarif = bool(parsed_dict.get("is_clarification", False))

    stable_action_raw = str(parsed_dict.get("stable_action") or "none").strip().lower()
    if stable_action_raw not in {"add", "update", "delete", "none", "noop"}:
        stable_action_raw = "none"
    if is_clarif:
        stable_action_raw = "none"

    cleaned_signals = [] if is_clarif else _clean_user_signals(parsed_dict.get("user_signals"))
    rem_ents = _clean_list(parsed_dict.get("remove_entities"), lowercase=False)
    if entity_event == "temporary_away":
        rem_ents = []
        if attr_raw in {"", "team"}:
            attr_raw = "availability"
    elif entity_event == "returned" and attr_raw in {"", "team", "tasks"}:
        attr_raw = "availability"

    normalized = {
        "topics": _clean_list(parsed_dict.get("topics"), lowercase=True, limit=5),
        "entities": _clean_list(parsed_dict.get("entities"), lowercase=False),
        "remove_entities": rem_ents,
        "entity_event": entity_event,
        "intent": intent_raw,
        "attribute": attr_raw,
        "valid_until": valid_until,
        "eligible": eligible,
        "contains_new_fact": bool(parsed_dict.get("contains_new_fact", False)) or (entity_event in {"temporary_away", "returned"}),
        "is_clarification": is_clarif,
        "stable_fact": "" if is_clarif else str(parsed_dict.get("stable_fact") or "").strip(),
        "stable_action": "none" if stable_action_raw == "noop" else stable_action_raw,
        "user_signals": cleaned_signals,
        "summary": str(parsed_dict.get("summary") or "").strip(),
        "takeaway": str(parsed_dict.get("takeaway") or "").strip(),
        "response": str(parsed_dict.get("response") or "").strip() if include_response else "",
        "extraction_source": "llm",
    }
    if parsed_dict.get("confidence") is not None:
        try:
            normalized["confidence"] = max(0.0, min(1.0, float(parsed_dict["confidence"])))
        except (TypeError, ValueError):
            pass
    return normalized


class Extractor:
    # Initializes the Extractor with default model names for Groq, Gemini, and local Ollama backends.
    def __init__(self, groq_model="openai/gpt-oss-20b", ollama_model="qwen3:8b", gemini_model=DEFAULT_GEMINI_MODEL):
        self.groq_model = groq_model
        self.ollama_model = ollama_model
        self.gemini_model = gemini_model

    # Resolves a requested tier ("fast", "balanced", "deep") to its model config.
    def resolve_preset(self, model_tier: str = "balanced") -> dict:
        key = (model_tier or "balanced").strip().lower()
        return MODEL_PRESETS.get(key, MODEL_PRESETS["balanced"])

    # Calls Groq chat completions with optional reasoning_effort and JSON mode,
    # returning (content, receipt) captured directly from Groq's server response.
    def _call_groq(
        self,
        prompt: str,
        model_name: str,
        reasoning_effort: str | None,
        max_tokens: int = 1024,
    ) -> tuple[str, dict]:
        client = get_groq_client()
        kwargs = {
            "model": model_name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        if reasoning_effort and "gpt-oss" in model_name:
            kwargs["reasoning_effort"] = reasoning_effort

        fallback_used = False
        try:
            response = client.chat.completions.create(**kwargs)
        except APIError:
            # Safe fallback without optional reasoning_effort / response_format
            fallback_used = True
            response = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=max_tokens,
            )

        usage = getattr(response, "usage", None)
        completion_id = getattr(response, "id", None)
        served_model = getattr(response, "model", None) or model_name
        receipt = {
            "requested_model": model_name,
            "served_model": served_model,
            "completion_id": completion_id,
            "system_fingerprint": getattr(response, "system_fingerprint", None),
            "reasoning_effort": (
                "default" if fallback_used else (kwargs.get("reasoning_effort") or reasoning_effort or "default")
            ),
            "fallback_used": fallback_used,
            "prompt_tokens": getattr(usage, "prompt_tokens", None) if usage else None,
            "completion_tokens": getattr(usage, "completion_tokens", None) if usage else None,
            "total_tokens": getattr(usage, "total_tokens", None) if usage else None,
            "verified": bool(completion_id and served_model),
            "error": None,
        }
        return response.choices[0].message.content, receipt

    def _call_ollama(
        self,
        prompt: str,
        model_name: str,
        skip_gpu_check: bool = False,
        include_response: bool = True,
    ) -> tuple[str, dict]:
        if not skip_gpu_check:
            gpu_ok, info = is_ollama_model_loaded_in_gpu(model_name)
            if not gpu_ok:
                raise RuntimeError(info.get("error") or f"Ollama model '{model_name}' is not loaded in GPU.")

        schema_fmt = _build_extraction_json_schema(include_response=include_response)
        with httpx.Client(timeout=120.0) as client:
            res = client.post(
                f"{OLLAMA_HOST}/api/chat",
                json={
                    "model": model_name,
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                    "format": schema_fmt,
                    "keep_alive": "15m",
                    "options": {"temperature": 0},
                },
            )
            if res.status_code == 400:
                res = client.post(
                    f"{OLLAMA_HOST}/api/chat",
                    json={
                        "model": model_name,
                        "messages": [{"role": "user", "content": prompt}],
                        "stream": False,
                        "format": "json",
                        "keep_alive": "15m",
                        "options": {"temperature": 0},
                    },
                )
            res.raise_for_status()
            data = res.json()

        content = ((data.get("message") or {}).get("content")) or ""
        prompt_tokens = data.get("prompt_eval_count")
        completion_tokens = data.get("eval_count")
        total_tokens = (
            (prompt_tokens or 0) + (completion_tokens or 0)
            if (prompt_tokens is not None or completion_tokens is not None)
            else None
        )
        receipt = {
            "provider": "ollama",
            "requested_model": model_name,
            "served_model": data.get("model") or model_name,
            "completion_id": data.get("created_at"),
            "system_fingerprint": "ollama-local-gpu",
            "reasoning_effort": "local",
            "fallback_used": False,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "verified": True,
            "error": None,
        }
        return content, receipt

    def _call_gemini(
        self,
        prompt: str,
        model_name: str,
        max_tokens: int = 1024,
        include_response: bool = True,
    ) -> tuple[str, dict]:
        api_key = get_gemini_api_key()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set in .env.")

        model_id = (model_name or self.gemini_model or DEFAULT_GEMINI_MODEL).removeprefix("models/").strip()
        url = f"{GEMINI_API_BASE}/models/{model_id}:generateContent"
        headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0,
                "maxOutputTokens": max_tokens,
                "responseMimeType": "application/json",
                "responseJsonSchema": _build_extraction_json_schema(include_response=include_response),
            },
        }
        fallback_used = False
        try:
            with httpx.Client(timeout=45.0) as client:
                res = client.post(url, headers=headers, json=body)
                if res.status_code == 400:
                    # Fallback 1: plain JSON mime type without schema
                    fallback_used = True
                    body_json = {
                        "contents": body["contents"],
                        "generationConfig": {
                            "temperature": 0,
                            "maxOutputTokens": max_tokens,
                            "responseMimeType": "application/json",
                        },
                    }
                    res = client.post(url, headers=headers, json=body_json)
                if res.status_code == 400:
                    # Fallback 2: plain text output for models rejecting JSON mime type
                    body_fb = {
                        "contents": body["contents"],
                        "generationConfig": {
                            "temperature": 0,
                            "maxOutputTokens": max_tokens,
                        },
                    }
                    res = client.post(url, headers=headers, json=body_fb)
                if res.status_code == 429:
                    raise RuntimeError("Gemini rate limit reached (free tier quota).")
                res.raise_for_status()
                data = res.json()
        except httpx.HTTPError as exc:
            raise RuntimeError(_sanitize_gemini_error(str(exc), api_key)) from exc

        candidates = data.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        content = "".join(
            str(p.get("text") or "") for p in parts if isinstance(p, dict) and not p.get("thought")
        )
        usage = data.get("usageMetadata") or {}
        prompt_tokens = usage.get("promptTokenCount")
        completion_tokens = usage.get("candidatesTokenCount")
        total_tokens = usage.get("totalTokenCount")
        served_model = data.get("modelVersion") or model_id
        receipt = {
            "provider": "gemini",
            "requested_model": model_id,
            "served_model": served_model,
            "completion_id": data.get("responseId"),
            "system_fingerprint": "google-ai-studio",
            "reasoning_effort": "flash-lite" if "lite" in model_id.lower() else "flash",
            "fallback_used": fallback_used,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "verified": bool(served_model),
            "error": None,
        }
        return content, receipt

    # Sends the built prompt to the configured LLM (Groq, Gemini, or local Ollama) to extract topics, entities,
    # remove_entities, intent, attribute, valid_until, eligible, contains_new_fact, summary, takeaway,
    # and optional response, with JSON repair + single retry on malformed output.
    def extract(
        self,
        message: str,
        conversation=None,
        retrieved_info=None,
        model_tier: str = "balanced",
        llm_provider: str = "groq",
        ollama_model: str = "",
        gemini_model: str = "",
        include_response: bool = True,
        skip_gpu_check: bool = False,
    ):
        prompt = build_prompt(
            message=message,
            conversation=conversation,
            retrieved_info=retrieved_info,
            include_response=include_response,
        )
        provider = (llm_provider or "groq").strip().lower()
        preset = self.resolve_preset(model_tier)
        if provider == "ollama":
            selected_model = (ollama_model or self.ollama_model).strip()
            reasoning_effort = "local"
        elif provider == "gemini":
            selected_model = (gemini_model or self.gemini_model or DEFAULT_GEMINI_MODEL).strip()
            reasoning_effort = "flash-lite" if "lite" in selected_model.lower() else "flash"
        else:
            selected_model = preset["model"] if model_tier in MODEL_PRESETS else self.groq_model
            reasoning_effort = preset.get("reasoning_effort")
        receipt = {
            "provider": provider,
            "requested_model": selected_model,
            "served_model": selected_model,
            "completion_id": None,
            "system_fingerprint": None,
            "reasoning_effort": reasoning_effort or "default",
            "fallback_used": False,
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "verified": False,
            "error": None,
        }

        def _invoke(p: str) -> tuple[str, dict]:
            if provider == "ollama":
                return self._call_ollama(p, selected_model, skip_gpu_check=skip_gpu_check, include_response=include_response)
            if provider == "gemini":
                return self._call_gemini(
                    p,
                    selected_model,
                    max_tokens=1024 if include_response else 512,
                    include_response=include_response,
                )
            if USE_GROQ == 1:
                return self._call_groq(
                    p,
                    selected_model,
                    reasoning_effort,
                    max_tokens=1024 if include_response else 512,
                )
            return "{}", receipt

        def _error_payload(err_msg: str, fallback_text: str = "") -> dict:
            receipt["error"] = err_msg
            return {
                "topics": [],
                "entities": [],
                "remove_entities": [],
                "entity_event": "none",
                "intent": "",
                "attribute": "",
                "valid_until": None,
                "eligible": None,
                "contains_new_fact": False,
                "is_clarification": False,
                "stable_fact": "",
                "stable_action": "none",
                "user_signals": [],
                "summary": "",
                "takeaway": "",
                "response": (
                    fallback_text
                    if (include_response and fallback_text)
                    else (f"Sorry, JAMES hit an LLM error: {err_msg}" if include_response else "")
                ),
                "extraction_failed": True,
                "extraction_source": "llm",
                "model_receipt": receipt,
            }

        raw_content = ""
        try:
            raw_content, receipt = _invoke(prompt)
            try:
                parsed = _parse_json_object(raw_content)
            except json.JSONDecodeError:
                # Single targeted repair retry for malformed JSON
                repair_prompt = (
                    prompt
                    + "\n\nIMPORTANT: Your previous response was not valid JSON. "
                    "Return ONLY a single strictly valid JSON object matching the schema above."
                )
                raw_content, receipt = _invoke(repair_prompt)
                parsed = _parse_json_object(raw_content)

            normalized = _normalize_extracted(parsed, include_response=include_response)
            normalized["model_receipt"] = receipt
            return normalized
        except json.JSONDecodeError as e:
            print(f"[extractor] Invalid JSON after retry: {e}")
            cleaned_fallback = re.sub(r"<think>.*?</think>", "", (raw_content or ""), flags=re.DOTALL).strip()
            if cleaned_fallback.startswith("{"):
                cleaned_fallback = ""
            return _error_payload(f"Invalid JSON: {e}", fallback_text=cleaned_fallback)
        except RateLimitError as e:
            print("Groq Rate limit reached.")
            return _error_payload(f"RateLimitError: {e}")
        except APIError as e:
            print(e)
            return _error_payload(f"APIError: {e}")
        except Exception as e:
            print(f"Extraction error: {e}")
            return _error_payload(str(e))
