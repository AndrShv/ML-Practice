import os
from pathlib import Path

from google import genai
from dotenv import load_dotenv
env_path = Path(__file__).resolve().parent / "proprts.env"
load_dotenv(dotenv_path=env_path)

api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    raise ValueError("Не задан GEMINI_API_KEY в .env или окружении")

client = genai.Client(api_key=api_key)
for model in client.models.list():
    print(f"Имя модели: {model.name}")
    if hasattr(model, 'supported_generation_methods'):
        print(f"Поддерживаемые методы: {model.supported_generation_methods}")
    print("-" * 40)