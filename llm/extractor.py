import json
import os
import re
import httpx
from .client import groq_client
from .prompts import build_prompt
from groq import RateLimitError
from groq import APIError

USE_GROQ = 1
OLLAMA_HOST = (os.getenv("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")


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
    """Return (True, model_ps_info) if model_name is currently loaded in GPU VRAM."""
    clean = (model_name or "").strip()
    if not clean:
        return False, {"error": "No Ollama model selected."}
    status = list_ollama_models()
    if not status.get("reachable"):
        return False, {"error": f"Local Ollama is not reachable at {OLLAMA_HOST}."}
    for item in status.get("loaded_models") or []:
        if item.get("name") == clean and item.get("gpu_loaded"):
            return True, item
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
        "description": "Fastest response (20B, low reasoning)",
    },
    "balanced": {
        "tier": "balanced",
        "label": "Balanced",
        "reasoning_level": "Medium",
        "model": "openai/gpt-oss-20b",
        "reasoning_effort": "medium",
        "description": "Balanced speed & extraction depth (20B, medium reasoning)",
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


class Extractor:
    # Initializes the Extractor with default model names for Groq and local Ollama backends.
    def __init__(self, groq_model="openai/gpt-oss-20b", ollama_model="qwen3:8b"):
        self.groq_model = groq_model
        self.ollama_model = ollama_model

    # Resolves a requested tier ("fast", "balanced", "deep") to its model config.
    def resolve_preset(self, model_tier: str = "balanced") -> dict:
        key = (model_tier or "balanced").strip().lower()
        return MODEL_PRESETS.get(key, MODEL_PRESETS["balanced"])

    # Calls Groq chat completions with optional reasoning_effort and JSON mode,
    # returning (content, receipt) captured directly from Groq's server response.
    def _call_groq(self, prompt: str, model_name: str, reasoning_effort: str | None) -> tuple[str, dict]:
        kwargs = {
            "model": model_name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        if reasoning_effort and "gpt-oss" in model_name:
            kwargs["reasoning_effort"] = reasoning_effort

        fallback_used = False
        try:
            response = groq_client.chat.completions.create(**kwargs)
        except APIError:
            # Safe fallback without optional reasoning_effort / response_format
            fallback_used = True
            response = groq_client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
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

    def _call_ollama(self, prompt: str, model_name: str) -> tuple[str, dict]:
        gpu_ok, info = is_ollama_model_loaded_in_gpu(model_name)
        if not gpu_ok:
            raise RuntimeError(info.get("error") or f"Ollama model '{model_name}' is not loaded in GPU.")

        with httpx.Client(timeout=120.0) as client:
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

    # Sends the built prompt to the configured LLM (Groq or local Ollama) to extract topics, entities,
    # remove_entities, intent, summary, takeaway, and response, returning a parsed dict
    # enriched with a verified "model_receipt".
    def extract(
        self,
        message: str,
        conversation=None,
        retrieved_info=None,
        model_tier: str = "balanced",
        llm_provider: str = "groq",
        ollama_model: str = "",
    ):
        prompt = build_prompt(
            message=message,
            conversation=conversation,
            retrieved_info=retrieved_info,
        )
        provider = (llm_provider or "groq").strip().lower()
        preset = self.resolve_preset(model_tier)
        selected_model = (
            (ollama_model or self.ollama_model).strip()
            if provider == "ollama"
            else (preset["model"] if model_tier in MODEL_PRESETS else self.groq_model)
        )
        reasoning_effort = "local" if provider == "ollama" else preset.get("reasoning_effort")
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

        try:
            if provider == "ollama":
                content, receipt = self._call_ollama(prompt, selected_model)
            elif USE_GROQ == 1:
                content, receipt = self._call_groq(prompt, selected_model, reasoning_effort)
            else:
                content = "{}"

            content = (content or "").replace("```json", "").replace("```", "").strip()
            content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
            parsed = json.loads(content)
            parsed["model_receipt"] = receipt
            return parsed
        except json.JSONDecodeError as e:
            print("Invalid JSON")
            receipt["error"] = f"Invalid JSON: {e}"
            return {
                "topics": [],
                "entities": [],
                "remove_entities": [],
                "intent": "",
                "summary": "",
                "response": "",
                "takeaway": "",
                "model_receipt": receipt,
            }
        except RateLimitError as e:
            print("Groq Rate limit reached.")
            receipt["error"] = f"RateLimitError: {e}"
            return {
                "topics": [],
                "entities": [],
                "remove_entities": [],
                "intent": "",
                "summary": "",
                "response": "",
                "takeaway": "",
                "model_receipt": receipt,
            }
        except APIError as e:
            print(e)
            receipt["error"] = f"APIError: {e}"
            return {
                "topics": [],
                "entities": [],
                "remove_entities": [],
                "intent": "",
                "summary": "",
                "response": "",
                "takeaway": "",
                "model_receipt": receipt,
            }
        except Exception as e:
            print(f"Extraction error: {e}")
            receipt["error"] = str(e)
            return {
                "topics": [],
                "entities": [],
                "remove_entities": [],
                "intent": "",
                "summary": "",
                "response": "",
                "takeaway": "",
                "model_receipt": receipt,
            }
