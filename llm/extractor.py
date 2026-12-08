import json
import re
from .client import groq_client
from .prompts import build_prompt
from groq import RateLimitError
from groq import APIError

USE_GROQ = 1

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
        if groq_client is None:
            raise RuntimeError("GROQ_API_KEY is not configured.")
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

    # Sends the built prompt to the configured LLM (Groq) to extract topics, entities,
    # remove_entities, intent, summary, takeaway, and response, returning a parsed dict
    # enriched with a verified "model_receipt" from Groq's API response.
    def extract(self, message: str, conversation=None, retrieved_info=None, model_tier: str = "balanced"):
        prompt = build_prompt(
            message=message,
            conversation=conversation,
            retrieved_info=retrieved_info,
        )
        preset = self.resolve_preset(model_tier)
        selected_model = preset["model"] if model_tier in MODEL_PRESETS else self.groq_model
        reasoning_effort = preset.get("reasoning_effort")
        receipt = {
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
            if USE_GROQ == 1:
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
