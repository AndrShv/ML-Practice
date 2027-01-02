import asyncio
from functools import wraps
from pathlib import Path

import httpx
import numpy as np

OLLAMA_HOST = "https://knox-exopoditic-azalea.ngrok-free.dev"
EMBED_MODEL = "nomic-embed-text"
CHAT_MODEL = "qwen3:4b-instruct"
HEADERS = {
    "ngrok-skip-browser-warning": "true",
}
WORKSPACE_PATH = Path(__file__).parent.parent
DOCS_PATH = WORKSPACE_PATH / "rag" /"docs"
handbook_path = DOCS_PATH / "handbook.md"


def log_timer(func):
    @wraps(func)
    async def wrapper(*args, **kwargs):
        import time
        start_time = time.time()
        result = await func(*args, **kwargs)
        end_time = time.time()
        print(f"{func.__name__} took {end_time - start_time:.2f} seconds")
        return result
    return wrapper


@log_timer
async def embed(texts: list[str]) -> np.ndarray:
    async with httpx.AsyncClient(timeout=60.0, headers=HEADERS) as client:
        r = await client.post(
            f"{OLLAMA_HOST}/api/embed",
            json={
                "model": EMBED_MODEL,
                "input": texts
            }
        )
        r.raise_for_status()
        return np.array(r.json()["embeddings"], dtype=np.float32)


@log_timer
async def ask_llm(prompt: str) -> str:
    async with httpx.AsyncClient(timeout=120.0, headers=HEADERS) as client:
        r = await client.post(
            f"{OLLAMA_HOST}/api/chat",
            json={
                "model": CHAT_MODEL,
                "stream": False,
                "messages": [
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
            },
        )
        r.raise_for_status()
        data = r.json()
        return data["message"]["content"]


async def main():
    chunks = []
    for file in DOCS_PATH.glob("*.md"):
        chunks += [p.strip() for p in file.read_text(encoding="utf-8").split("\n\n") if p.strip()]

    chunk_vectors = await embed(chunks)
    print(f"Chunk embeddings shape & len: {chunk_vectors.shape}, {len(chunks)}")

asyncio.run(main())
