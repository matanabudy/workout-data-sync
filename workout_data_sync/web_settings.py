from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = ROOT / "templates"
DEFAULT_EXERCISE_MAP_PATH = ROOT / "config" / "exercise_map.csv"
DEFAULT_START_TIME = "12:00:00"
DEFAULT_PAGE_SIZE = 10
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
DEFAULT_HEVY_BASE_URL = "https://api.hevyapp.com"


@lru_cache(maxsize=1)
def _load_env() -> None:
    load_dotenv()


def env_value(name: str, default: str = "") -> str:
    _load_env()
    return os.environ.get(name, default)


def default_hevy_api_key() -> str:
    return env_value("HEVY_API_KEY")


def hevy_base_url() -> str:
    return env_value("HEVY_BASE_URL", DEFAULT_HEVY_BASE_URL).rstrip("/")
