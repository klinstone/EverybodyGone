from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash-1214"
DEFAULT_FALLBACK_MODEL = "deepseek/deepseek-v4.1-flash-1214"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

ReasoningEffort = Literal["low", "minimal", "high"]


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    openrouter_api_key: str = ""
    openrouter_model: str = DEFAULT_MODEL
    openrouter_fallback_model: str = DEFAULT_FALLBACK_MODEL
    openrouter_epilogue_model: str = DEFAULT_FALLBACK_MODEL
    openrouter_reasoning_effort: str = "low"
    openrouter_providers: list[str] = Field(default_factory=list)
    public_base_url: str = ""
    openrouter_url: str = OPENROUTER_URL
    max_tokens: int = 16384
    top_p: float = 0.95


def load_env() -> None:
    """Load .env from project root without overriding existing process env vars."""
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=False)


def _normalize_reasoning_effort(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    # SPEC.md: default "low", NEVER "medium"
    if not value or value == "medium":
        return "low"
    return value


def _parse_providers(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def get_settings() -> Settings:
    """Build settings dynamically from environment variables."""
    load_env()
    fallback_model = (os.getenv("OPENROUTER_FALLBACK_MODEL") or "").strip() or DEFAULT_FALLBACK_MODEL
    model = (os.getenv("OPENROUTER_MODEL") or "").strip() or DEFAULT_MODEL
    epilogue_model = (os.getenv("OPENROUTER_EPILOGUE_MODEL") or "").strip() or fallback_model

    return Settings(
        openrouter_api_key=(os.getenv("OPENROUTER_API_KEY") or "").strip(),
        openrouter_model=model,
        openrouter_fallback_model=fallback_model,
        openrouter_epilogue_model=epilogue_model,
        openrouter_reasoning_effort=_normalize_reasoning_effort(
            os.getenv("OPENROUTER_REASONING_EFFORT")
        ),
        openrouter_providers=_parse_providers(os.getenv("OPENROUTER_PROVIDERS")),
        public_base_url=(os.getenv("PUBLIC_BASE_URL") or "").strip(),
    )
