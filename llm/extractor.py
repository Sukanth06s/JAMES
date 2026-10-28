import json
from .client import groq_client
from .prompts import build_prompt
from groq import RateLimitError
from groq import APIError

USE_GROQ=1

class Extractor:
    def __init__(self,groq_model='qwen/qwen3.8-27b',ollama_model="qwen3:8b"):
        self.groq_model=groq_model
        self.ollama_model=ollama_model

    def extract(self, message: str, conversation=None, retrieved_info=None):
        prompt = build_prompt(
            message=message,
            conversation=conversation,
            retrieved_info=retrieved_info
        )
        try:
            if USE_GROQ==1:
                response=groq_client.chat.completions.create(
                    model=self.groq_model,
                    messages=[
                        {
                            "role": "user",
                            "content": prompt
                        }
                    ],
                    temperature=0
                )
                content=response.choices[0].message.content
            else:
     #           response=ollama_client.chat(
     #               model=self.ollama_model,
     #               messages=[
     #                   {
     #                       "role": "user",
     #                       "content": prompt
     #                   }
     #               ]
     #           )
#                content=response["message"]["content"]
                print("")
            content = content.replace("```json", "")
            content = content.replace("```", "")
            content = content.strip()
            return json.loads(content)
        except json.JSONDecodeError:
            print("Invalid JSON")
            return {
                "topics": [],
                "entities": [],
                "intent": "",
                "summary": "",
                "response": "",
                "takeaway": ""
            }
        except RateLimitError:
            print("Groq Rate limit reached.")
            return{
                "topics": [],
                "entities": [],
                "intent": "",
                "summary": "",
                "response": "",
                "takeaway": ""
            }
        except APIError as e:
            print(e)
            return{
                "topics": [],
                "entities": [],
                "intent": "",
                "summary": "",
                "response": "",
                "takeaway": ""
            }
        except Exception as e:
            print(f"Extraction error: {e}")
            return {
                "topics": [],
                "entities": [],
                "intent": "",
                "summary": "",
                "response": "",
                "takeaway": ""
            }
