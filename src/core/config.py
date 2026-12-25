"""Settings and singleton LLM clients for CraftiPy.

NVIDIA Nemotron is the primary LLM provider; Groq is the automatic fallback
when NVIDIA is unavailable or misconfigured.
"""

import os
from functools import lru_cache
from typing import Optional, Tuple, Union

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_groq import ChatGroq
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

try:
    from langchain_nvidia_ai_endpoints import ChatNVIDIA

    _NVIDIA_AVAILABLE = True
except ImportError:  # pragma: no cover
    _NVIDIA_AVAILABLE = False
    ChatNVIDIA = None  # type: ignore[assignment,misc]


class Settings(BaseSettings):
    """Application settings loaded from .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # At least one of these is required
    GROQ_API_KEY: Optional[str] = None
    NVIDIA_API_KEY: Optional[str] = None

    # Optional
    NEON_DATABASE_URL: Optional[str] = None
    LANGCHAIN_API_KEY: Optional[str] = None
    LANGCHAIN_PROJECT: str = "craftipy"
    LANGCHAIN_ENDPOINT: str = "https://api.smith.langchain.com"
    LANGCHAIN_TRACING_V2: str = "true"
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    NVIDIA_MODEL: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    DAILY_GENERATION_LIMIT: int = 20
    MAX_UPLOAD_BYTES: int = 256000

    @model_validator(mode="after")
    def _at_least_one_llm_api_key(self) -> "Settings":
        if not self.GROQ_API_KEY and not self.NVIDIA_API_KEY:
            raise ValueError(
                "At least one of GROQ_API_KEY or NVIDIA_API_KEY must be set"
            )
        return self

    @field_validator("GROQ_API_KEY", "NVIDIA_API_KEY", mode="before")
    @classmethod
    def _empty_to_none(cls, value: Optional[str]) -> Optional[str]:
        if value is None or str(value).strip() == "":
            return None
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings singleton. Fails fast if required keys are missing."""
    return Settings()


def _build_nvidia_client() -> Optional[BaseChatModel]:
    """Build a ChatNVIDIA client, or None if not available/configured."""
    if not _NVIDIA_AVAILABLE:
        return None
    settings = get_settings()
    if not settings.NVIDIA_API_KEY:
        return None
    try:
        # NOTE: ChatNVIDIA has no `streaming` field — passing it forwards
        # `streaming` to the API as a parameter, which NVIDIA rejects with
        # HTTP 400 "Unsupported parameter(s): streaming". Streaming is used
        # automatically when calling `.astream()`.
        return ChatNVIDIA(
            base_url="https://integrate.api.nvidia.com/v1",
            model=settings.NVIDIA_MODEL,
            api_key=settings.NVIDIA_API_KEY,
            temperature=1,
            top_p=0.95,
            max_completion_tokens=16384,
            seed=42,
        )
    except Exception:
        return None


GROQ_FALLBACK_MODEL = "openai/gpt-oss-20b"


def _build_groq_client(model: Optional[str] = None) -> Optional[BaseChatModel]:
    """Build a ChatGroq client, or None if not configured."""
    settings = get_settings()
    if not settings.GROQ_API_KEY:
        return None
    try:
        return ChatGroq(
            streaming=True,
            temperature=0.2,
            model=model or settings.GROQ_MODEL,
            api_key=settings.GROQ_API_KEY,
        )
    except Exception:
        return None


def get_alternate_groq_client(
    exclude_model: str = "",
) -> Optional[Tuple[BaseChatModel, str]]:
    """Build a second Groq client with a different model.

    Some Groq projects block ``openai/gpt-oss-120b`` at the project level
    (HTTP 403). If the configured model fails, retry with
    ``openai/gpt-oss-20b`` before giving up.
    """
    settings = get_settings()
    if not settings.GROQ_API_KEY:
        return None
    if exclude_model in (GROQ_FALLBACK_MODEL,) or settings.GROQ_MODEL == GROQ_FALLBACK_MODEL:
        return None
    client = _build_groq_client(model=GROQ_FALLBACK_MODEL)
    if client is None:
        return None
    return client, "groq"


@lru_cache(maxsize=1)
def get_llm_client() -> Tuple[BaseChatModel, str]:
    """Cached LLM client singleton.

    Returns ``(client, provider_name)``. Tries NVIDIA Nemotron first;
    falls back to Groq if NVIDIA is unavailable or misconfigured.
    The provider name is one of ``"nvidia"`` or ``"groq"``.
    """
    nvidia = _build_nvidia_client()
    if nvidia is not None:
        return nvidia, "nvidia"

    groq = _build_groq_client()
    if groq is not None:
        return groq, "groq"

    raise ValueError(
        "No LLM client could be configured. Set NVIDIA_API_KEY and/or "
        "GROQ_API_KEY in .env."
    )


def get_llm_client_fresh() -> Tuple[BaseChatModel, str]:
    """Build a fresh (uncached) LLM client, trying NVIDIA first then Groq.

    Used for runtime fallback when the cached primary client fails mid-stream.
    """
    nvidia = _build_nvidia_client()
    if nvidia is not None:
        return nvidia, "nvidia"

    groq = _build_groq_client()
    if groq is not None:
        return groq, "groq"

    raise ValueError("No LLM client could be configured")


def get_fallback_client(exclude_provider: str) -> Optional[Tuple[BaseChatModel, str]]:
    """Build a fresh client for a provider other than ``exclude_provider``.

    Returns ``(client, provider_name)`` or ``None`` when no other provider is
    configured. Used for runtime fallback from NVIDIA to Groq.
    """
    if exclude_provider != "groq":
        groq = _build_groq_client()
        if groq is not None:
            return groq, "groq"
    if exclude_provider != "nvidia":
        nvidia = _build_nvidia_client()
        if nvidia is not None:
            return nvidia, "nvidia"
    return None


def get_primary_provider() -> str:
    """Return the name of the primary provider ('nvidia' or 'groq')."""
    settings = get_settings()
    if settings.NVIDIA_API_KEY and _NVIDIA_AVAILABLE:
        return "nvidia"
    return "groq"
