from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings, read from environment variables (or a local .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://ultrak:ultrak@localhost:5432/ultrak"
    cors_origins: list[str] = ["http://localhost:5173"]
    # How often the background job moves overdue cards into Risk. 0 turns it off; the
    # board still runs the check each time it loads.
    overdue_check_minutes: float = 15


@lru_cache
def get_settings() -> Settings:
    return Settings()
