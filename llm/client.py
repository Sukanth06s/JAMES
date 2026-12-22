import os
import threading
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

_GROQ_LOCK = threading.Lock()
_GROQ_INSTANCE = None


def get_groq_client() -> Groq:
    """Lazily initialize Groq client with explicit timeout and retry limit."""
    global _GROQ_INSTANCE
    if _GROQ_INSTANCE is None:
        with _GROQ_LOCK:
            if _GROQ_INSTANCE is None:
                api_key = os.getenv("GROQ_API_KEY")
                if not api_key:
                    raise RuntimeError("GROQ_API_KEY is not set in environment.")
                _GROQ_INSTANCE = Groq(
                    api_key=api_key,
                    timeout=25.0,
                    max_retries=1,
                )
    return _GROQ_INSTANCE


# Backward-compatible eager handle (None instead of crashing import when running Ollama-only)
try:
    groq_client = get_groq_client() if os.getenv("GROQ_API_KEY") else None
except Exception:
    groq_client = None