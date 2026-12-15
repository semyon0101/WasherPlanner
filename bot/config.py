
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")

TOKEN = os.getenv("BOT_TOKEN")

API_BASE_URL = os.getenv(
    "API_BASE_URL",
    "http://127.0.0.1:8000/api/v1"
).rstrip("/")

API_TIMEOUT = 10.0

BOT_API_SECRET = os.getenv("BOT_API_SECRET", "")

if not TOKEN:
    raise ValueError("Не найден токен в файле .env")

USE_BACKEND = os.getenv("USE_BACKEND", "false").lower() == "true"