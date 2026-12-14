"""Validated runtime configuration for Task 3 (Meeting-to-Scope)."""

from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

TASK3_ROOT = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = TASK3_ROOT.parent

_SECRET_PATTERN = re.compile(r"(sk-ant-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]{8,})")


class ConfigurationError(Exception):
    """Raised when required runtime configuration is missing or invalid."""


def default_db_path() -> Path:
    """Isolated SQLite database inside task3_meeting_to_scope/data/."""
    return (TASK3_ROOT / "data" / "meeting_to_scope.db").resolve()


def default_output_dir() -> Path:
    """Generated documents directory inside task3_meeting_to_scope/outputs/."""
    return (TASK3_ROOT / "outputs").resolve()


class Settings(BaseSettings):
    """Task 3 settings loaded safely from environment variables (M2S_ prefix)."""

    model_config = SettingsConfigDict(
        env_prefix="M2S_",
        env_file=(TASK3_ROOT / ".env", REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Claude settings (central model; never hardcode or log secrets)
    anthropic_api_key: SecretStr | None = None
    claude_reasoning_model: str = "claude-sonnet-4-6"
    claude_fast_model: str = "claude-haiku-4-5"
    claude_timeout_seconds: float = Field(default=60.0, gt=0.0, le=300.0)
    claude_max_retries: int = Field(default=2, ge=0, le=5)

    # Task 1 Knowledge Brain HTTP API (HTTP integration only)
    kb_api_base_url: str = "http://127.0.0.1:8000"
    kb_timeout_seconds: float = Field(default=15.0, gt=0.0, le=120.0)
    kb_max_retries: int = Field(default=2, ge=0, le=5)

    # Isolated Task 3 SQLite database & document output locations
    db_path: Path = Field(default_factory=default_db_path)
    output_dir: Path = Field(default_factory=default_output_dir)

    @field_validator("kb_api_base_url")
    @classmethod
    def _validate_kb_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValueError("kb_api_base_url must start with http:// or https://")
        return cleaned

    @field_validator("claude_reasoning_model", "claude_fast_model")
    @classmethod
    def _validate_non_blank_model(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Claude model name must not be blank")
        return cleaned

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        class _SharedRootKeyFallbackSource(PydanticBaseSettingsSource):
            """Resolve shared ANTHROPIC_API_KEY / KB_ANTHROPIC_API_KEY from loaded .env files cleanly."""

            def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:
                return None, field_name, False

            def __call__(self) -> dict[str, Any]:
                dotenv_vars = getattr(dotenv_settings, "env_vars", None) or {}
                if not dotenv_vars:
                    return {}
                for candidate_key in (
                    "m2s_anthropic_api_key",
                    "anthropic_api_key",
                    "kb_anthropic_api_key",
                ):
                    raw_val = dotenv_vars.get(candidate_key)
                    if isinstance(raw_val, str) and raw_val.strip():
                        return {"anthropic_api_key": raw_val.strip()}
                return {}

        return (
            init_settings,
            env_settings,
            dotenv_settings,
            _SharedRootKeyFallbackSource(settings_cls),
            file_secret_settings,
        )

    @model_validator(mode="after")
    def _fallback_standard_anthropic_env(self) -> Settings:
        # Allow explicit ANTHROPIC_API_KEY or shared KB_ANTHROPIC_API_KEY from environment
        if (
            self.anthropic_api_key is None
            and "anthropic_api_key" not in self.model_fields_set
        ):
            fallback = (
                os.environ.get("ANTHROPIC_API_KEY", "").strip()
                or os.environ.get("KB_ANTHROPIC_API_KEY", "").strip()
            )
            if fallback:
                self.anthropic_api_key = SecretStr(fallback)
        elif (
            self.anthropic_api_key is not None
            and not self.anthropic_api_key.get_secret_value().strip()
        ):
            self.anthropic_api_key = None

        # Ensure Task 3 never points at Task 1's SQLite database
        if self.db_path.name.lower() == "knowledge_brain.db":
            raise ValueError("Task 3 db_path must never point to Task 1 knowledge_brain.db")

        return self

    def require_anthropic_api_key(self) -> str:
        """Return the Anthropic API key or fail explicitly when live LLM calls require it."""
        if self.anthropic_api_key is None:
            raise ConfigurationError(
                "Anthropic API key is not configured. Set M2S_ANTHROPIC_API_KEY or ANTHROPIC_API_KEY."
            )
        secret = self.anthropic_api_key.get_secret_value().strip()
        if not secret:
            raise ConfigurationError("Anthropic API key is blank.")
        return secret


def redact_secrets(text: str, settings: Settings | None = None) -> str:
    """Mask API keys or bearer tokens before writing logs or error messages."""
    output = _SECRET_PATTERN.sub("[REDACTED]", text)
    if settings and settings.anthropic_api_key is not None:
        raw = settings.anthropic_api_key.get_secret_value().strip()
        if len(raw) >= 6:
            output = output.replace(raw, "[REDACTED]")
    return output


@lru_cache
def get_settings() -> Settings:
    return Settings()
