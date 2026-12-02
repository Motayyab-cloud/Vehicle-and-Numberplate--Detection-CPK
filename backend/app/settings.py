"""Runtime settings, read from the environment and the project's .env file.

Import this module before anything from `kst`: kst.device reads KST_DEVICE from the
environment when it is first imported, so the value from .env is exported here first.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]          # project root (holds kst/, data/, .env)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8",
                                      extra="ignore")

    database_url: str = "postgresql+psycopg://kst:kst@127.0.0.1:5432/kst"
    # Streamer API on Laptop S, e.g. http://192.168.1.60:8000 (empty = no Streamer)
    streamer_api: str = ""
    # "" / auto = GPU if usable, "cpu" = force CPU, "cuda:N" = that GPU (see kst/device.py)
    kst_device: str = ""
    # Load the models in the background at startup (off in tests)
    load_models: bool = True
    # Extra CORS origins (comma separated). Dev uses the Vite proxy, so none are needed.
    cors_origins: str = ""
    # Built React app served at / (npm run build)
    frontend_dist: Path = ROOT / "frontend" / "dist"
    max_upload_mb: int = 2048


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
if settings.kst_device and "KST_DEVICE" not in os.environ:
    os.environ["KST_DEVICE"] = settings.kst_device
