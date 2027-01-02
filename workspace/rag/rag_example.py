import json

import requests
import dspy
import numpy as np

OLLAMA_HOST = "http://localhost:11434"
EMBED_MODEL = "nomic-embed-text"
CHAT_MODEL = "qwen3:4b-instruct"


async def embed(texts):
    r = requests.post(
        f"{OLLAMA_HOST}/api/embed",
        json={"model": EMBED_MODEL,
              "texts": texts
              }
    )
    return np.array(r.json()["embeddings"])


async def asK_llm(prompt):
    r = requests.post(
        f"{OLLAMA_HOST}/api/chat",
        json={
            "model": CHAT_MODEL,
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": prompt
                }
            ]
        }
    )
    return r.json()["response"]

print(asK_llm("What is the capital of France?"))
