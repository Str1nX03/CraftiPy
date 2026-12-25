"""Settings and singleton clients for CraftiPy."""

from functools import lru_cache
from typing import Optional

from langchain_groq import ChatGroq
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Required
    GROQ_API_KEY: str

    # Optional
    LANGSMITH_API_KEY: Optional[str] = None
    LANGSMITH_PROJECT: str = "craftipy"
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    DAILY_GENERATION_LIMIT: int = 20
    MAX_UPLOAD_BYTES: int = 256_000

    @field_validator("GROQ_API_KEY")
    @classmethod
    def _groq_api_key_must_not_be_empty(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("GROQ_API_KEY must not be empty")
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings singleton. Fails fast if required keys are missing."""
    return Settings()


@lru_cache(maxsize=1)
def get_groq_client() -> ChatGroq:
    """Cached Groq chat client singleton."""
    settings = get_settings()
    return ChatGroq(
        streaming=True,
        temperature=0.2,
        api_key=settings.GROQ_API_KEY,
    )
