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
    NEON_DATABASE_URL: Optional[str] = None
    NVIDIA_API_KEY: Optional[str] = None
    LANGCHAIN_API_KEY: Optional[str] = None
    LANGCHAIN_PROJECT: str = "craftipy"
    LANGCHAIN_ENDPOINT: str = "https://api.smith.langchain.com"
    LANGCHAIN_TRACING_V2: str = "true"
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    NVIDIA_MODEL: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"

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
        model=settings.GROQ_MODEL,
        api_key=settings.GROQ_API_KEY,
    )
