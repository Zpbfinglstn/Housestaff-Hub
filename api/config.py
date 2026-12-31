"""Process configuration: environment variables (or an optional .env) only.

Nothing here is editable through the API. What a chief may change lives in the
database; see ``crud/settings.py`` and ``services/ai_config.py``.
"""

import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings

_API_DIR = os.path.dirname(os.path.abspath(__file__))


class Settings(BaseSettings):
    # "development" exposes the OpenAPI docs; anything else is production.
    APP_ENV: str = "production"

    # The program's time zone, an IANA name such as America/New_York. Decides
    # what "today" is (services/clock.py). The zone chosen in the app (first-run
    # setup or Settings) is stored in the database and replaces this.
    TZ: str = "UTC"

    # Storage: everything lives under DATA_DIR (env override; default api/data).
    DATA_DIR: str = os.path.join(_API_DIR, "data")
    # DATABASE_URL may override the derived SQLite location.
    DATABASE_URL: str = Field("", repr=False)
    UPLOAD_DIR: str = ""
    # Built frontend to serve; empty means API only.
    STATIC_DIR: str = ""

    # First start only; afterwards the stored (hashed) credentials win.
    CHIEF_PASSWORD: str = Field("", repr=False)
    FELLOW_PASSWORD: str = Field("", repr=False)
    # Signs session cookies. Empty: generated once into DATA_DIR/secret_key.
    SECRET_KEY: str = Field("", repr=False)
    # Unset: cookies are HTTPS-only exactly when the request came over HTTPS.
    COOKIE_SECURE: bool | None = None
    # Largest file, and all uploads together. Only until a chief saves the limits
    # in Settings; ask services/upload_limits.py, never these.
    MAX_UPLOAD_MB: int = Field(25, ge=1)
    MAX_STORAGE_MB: int = Field(5000, ge=1)
    # Below this much free disk, uploads and fellows' changes are refused.
    MIN_FREE_DISK_MB: int = Field(500, ge=0)

    EMBEDDING_MODEL: str = "BAAI/bge-small-en-v1.5"
    EMBEDDING_CHUNK_SIZE: int = 500
    SEMANTIC_SEARCH: bool = True

    # The older way to set up AI Assist. Used until a chief saves one in Settings.
    OPENROUTER_API_KEY: str = Field("", repr=False)
    OPENROUTER_MODEL: str = "openrouter/free"
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1/chat/completions"
    OPENROUTER_TEMPERATURE: float = 0.0
    # Many free models think before they answer, and that counts too.
    OPENROUTER_MAX_TOKENS: int = 2000
    OPENROUTER_TIMEOUT: int = 60
    OPENROUTER_MIN_INTERVAL: float = 4.0

    PDF_MAX_PAGES: int = 10
    PDF_MAX_ABSTRACT_WORDS: int = 500

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        # Compose passes unset variables as "", which must mean "use the default".
        "env_ignore_empty": True,
        "extra": "ignore",
    }

    @field_validator("TZ")
    @classmethod
    def _known_time_zone(cls, value: str) -> str:
        """A typo must stop the start: the C library would silently use UTC."""
        try:
            ZoneInfo(value)
        except (ValueError, OSError, ZoneInfoNotFoundError):
            raise ValueError(
                "TZ must be a time zone name such as America/New_York or UTC") from None
        return value

    @model_validator(mode="after")
    def _derive_paths(self) -> "Settings":
        if not self.DATABASE_URL:
            self.DATABASE_URL = f"sqlite:///{os.path.join(self.DATA_DIR, 'app.db')}"
        if not self.UPLOAD_DIR:
            self.UPLOAD_DIR = os.path.join(self.DATA_DIR, "uploads")
        return self


settings = Settings()
