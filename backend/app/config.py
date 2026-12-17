from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings, read from environment variables (or a local .env file)."""

    # .env in the working directory, or beside the app (for Passenger and cron).
    model_config = SettingsConfigDict(
        env_file=(Path(__file__).resolve().parent.parent / ".env", ".env"), extra="ignore"
    )

    database_url: str = "postgresql+psycopg://ultrak:ultrak@localhost:5432/ultrak"
    cors_origins: list[str] = ["http://localhost:5173"]
    # How often the background job moves overdue cards into Risk. 0 turns it off; the
    # board still runs the check each time it loads.
    overdue_check_minutes: float = 15

    # ---- Access (Phase 4) ----
    # "on" (the default, and what a deployed board uses): every /api call except health
    # and sign-in needs either a signed-in browser session or an API token, and /mcp needs
    # an API token. "off" is for local development and tests only.
    auth: Literal["on", "off"] = "on"
    # The shared password for the web app, until users arrive in Phase 5. Empty means
    # nobody can sign in to the web app; API tokens still work.
    board_password: str = ""
    # Signs browser session cookies. Set it to a long random string in production; when
    # it is empty the server makes one at start, so restarts sign everyone out.
    secret_key: str = ""
    session_days: int = 30
    # Send the session cookie only over HTTPS. Turn off only for local http testing.
    cookie_secure: bool = True

    # Folder with the built web app (frontend/dist). When it exists, the API serves it,
    # so one container runs the whole board. Empty or missing: API only.
    static_dir: str = ""
    # Serve the board under a sub-path, such as /ultrak for
    # https://www.enochmgmt.com/ultrak/. Works whether or not the proxy in front strips it.
    base_path: str = ""
    # The board's public address, such as https://ultrak.onrender.com. Shown in the MCP
    # setup instructions; optional.
    public_url: str = ""

    @field_validator("database_url")
    @classmethod
    def use_psycopg(cls, value: str) -> str:
        """Hosts hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the driver."""
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @field_validator("base_path")
    @classmethod
    def clean_base_path(cls, value: str) -> str:
        value = value.strip().strip("/")
        return f"/{value}" if value else ""

    @property
    def auth_on(self) -> bool:
        return self.auth == "on"


@lru_cache
def get_settings() -> Settings:
    return Settings()
