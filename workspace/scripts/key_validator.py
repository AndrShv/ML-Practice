import os
from pathlib import Path

from dotenv import load_dotenv


def check_key() -> str:
    base_dir = Path(__file__).resolve().parent.parent
    env_path = base_dir / "proprts.env"
    if not env_path.exists():
        env_path = base_dir.parent / "proprts.env"
    load_dotenv(dotenv_path=env_path)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError(f"GEMINI_API_KEY не найден в {env_path} и в окружении")
    return api_key
