from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str = "postgresql+psycopg2://mdhub:mdhub@localhost:5432/mdhub"
    data_dir: Path = Path("/mnt/data/projects/datappl/data")
    download_delay_min_seconds: float = 0
    download_delay_max_seconds: float = 15
    daily_pipeline_cron: str = "30 18 * * 1-5"


@lru_cache
def get_settings() -> Settings:
    return Settings()
