from groq import Groq
from dotenv import load_dotenv
# from ollama import Client

import os

load_dotenv()

_groq_api_key = (os.getenv("GROQ_API_KEY") or "").strip()
groq_client = Groq(api_key=_groq_api_key) if _groq_api_key else None

#ollama_client=Client(
#    host="http://localhost:11434"
#)