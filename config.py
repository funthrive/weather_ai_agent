"""Secrets and the database path are configurable without editing source."""
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

db_path = Path(os.getenv("WEATHER_DB_PATH", "").strip() or "weather_ai.db").expanduser()
DATA_FILE = PROJECT_ROOT / db_path


class DeepSeekConfig:
    API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
    API_URL = "https://api.deepseek.com"
    MODEL = os.getenv("DEEPSEEK_MODEL", "").strip() or "deepseek-flash"


class WeatherConfig:
    API_KEY = os.getenv("OWM_API_KEY", "").strip()
    API_URL = "https://api.openweathermap.org/data/3.0/onecall"
    UNITS = "metric"
