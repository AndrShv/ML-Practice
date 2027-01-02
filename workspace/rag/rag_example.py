import asyncio

import httpx
import numpy as np

OLLAMA_HOST = "https://your-tunnel.ngrok-free.app"  # или http://localhost:11434
EMBED_MODEL = "nomic-embed-text"
CHAT_MODEL = "qwen3:4b-instruct"
HEADERS = {
    "ngrok-skip-browser-warning": "true",
}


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
    vecs = await embed(["Bite Bistro opening hours", "Dog policy"])
    print("Embeddings shape:", vecs.shape)
    answer = await ask_llm("What is the capital of France?")
    print("Answer:", answer)


asyncio.run(main())
