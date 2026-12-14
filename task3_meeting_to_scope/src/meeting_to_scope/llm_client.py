"""Controlled Anthropic Claude SDK client with validation and secret redaction."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from meeting_to_scope.config import ConfigurationError, Settings, get_settings, redact_secrets

TModel = TypeVar("TModel", bound=BaseModel)

logger = logging.getLogger(__name__)


class ClaudeClientError(Exception):
    """Base error raised by ClaudeClient."""


class ClaudeAPIError(ClaudeClientError):
    """Raised when the Anthropic API request fails after allowed retries."""


class ClaudeResponseValidationError(ClaudeClientError):
    """Raised when Claude returns empty, non-JSON, or schema-invalid output."""


def _is_transient_api_error(exc: Exception) -> bool:
    if isinstance(
        exc,
        (
            anthropic.APITimeoutError,
            anthropic.APIConnectionError,
            anthropic.RateLimitError,
            anthropic.InternalServerError,
        ),
    ):
        return True
    if isinstance(exc, anthropic.APIStatusError):
        return getattr(exc, "status_code", 0) >= 500 or getattr(exc, "status_code", 0) == 429
    return False


def _strip_json_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _extract_response_text(response: Any) -> str:
    content = getattr(response, "content", None)
    if not isinstance(content, list) or not content:
        raise ClaudeResponseValidationError("Claude returned an empty response payload.")

    text_parts: list[str] = []
    for block in content:
        block_type = getattr(block, "type", None)
        if block_type == "text":
            text_val = getattr(block, "text", None)
            if isinstance(text_val, str) and text_val.strip():
                text_parts.append(text_val)
        elif isinstance(block, dict) and block.get("type") == "text":
            text_val = block.get("text")
            if isinstance(text_val, str) and text_val.strip():
                text_parts.append(text_val)

    combined = "\n".join(text_parts).strip()
    if not combined:
        raise ClaudeResponseValidationError("Claude response contained no text blocks.")
    return combined


class ClaudeClient:
    """Thin wrapper around the Anthropic SDK enforcing Sonnet 4.6, timeouts, retries, and schema checks."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        sdk_client: Any | None = None,
        retry_base_delay_seconds: float = 0.5,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings or get_settings()
        self._sdk_client = sdk_client
        self._retry_base_delay_seconds = max(0.0, retry_base_delay_seconds)
        self._sleep_fn = sleep_fn

    @property
    def default_model(self) -> str:
        return self._settings.claude_reasoning_model

    def _get_sdk_client(self) -> Any:
        # Validate key even if sdk_client is injected? Only when no sdk_client is injected,
        # OR always require key unless a test intentionally passes a fake sdk_client.
        if self._sdk_client is not None:
            return self._sdk_client

        api_key = self._settings.require_anthropic_api_key()
        self._sdk_client = anthropic.Anthropic(
            api_key=api_key,
            timeout=self._settings.claude_timeout_seconds,
            max_retries=0,  # Managed explicitly in create_structured_message.
        )
        return self._sdk_client

    def create_structured_message(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[TModel],
        model: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
    ) -> TModel:
        """Send a prompt to Claude and validate its JSON response against a Pydantic model."""
        # Always enforce key presence when no mock client was provided, before any network call.
        if self._sdk_client is None:
            self._settings.require_anthropic_api_key()

        client = self._get_sdk_client()
        target_model = (model or self._settings.claude_reasoning_model).strip()
        if not target_model:
            raise ConfigurationError("Target Claude model must not be empty.")

        max_attempts = 1 + self._settings.claude_max_retries
        last_exc: Exception | None = None

        for attempt in range(1, max_attempts + 1):
            try:
                response = client.messages.create(
                    model=target_model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    system=system_prompt,
                    messages=[{"role": "user", "content": user_prompt}],
                    timeout=self._settings.claude_timeout_seconds,
                )
                raw_text = _extract_response_text(response)
                json_text = _strip_json_fences(raw_text)
                try:
                    payload = json.loads(json_text)
                except json.JSONDecodeError as exc:
                    raise ClaudeResponseValidationError(
                        f"Claude returned invalid JSON: {exc.msg} at line {exc.lineno} col {exc.colno}."
                    ) from exc

                try:
                    return response_model.model_validate(payload)
                except ValidationError as exc:
                    raise ClaudeResponseValidationError(
                        f"Claude JSON failed schema validation for {response_model.__name__}: {exc}"
                    ) from exc

            except (ClaudeResponseValidationError, ConfigurationError):
                raise
            except Exception as exc:
                safe_msg = redact_secrets(str(exc), self._settings)
                last_exc = exc
                lower_msg = safe_msg.lower()
                if (
                    "credit balance is too low" in lower_msg
                    or "credit_balance_exhausted" in lower_msg
                    or "insufficient_quota" in lower_msg
                ):
                    raise ClaudeAPIError(
                        "Anthropic API credits are unavailable (credit balance too low). "
                        "Paid AI extraction cannot run until credits are added; deterministic PDF "
                        "ingestion, local storage, document listing, and approval workflows work offline."
                    ) from exc
                if attempt < max_attempts and _is_transient_api_error(exc):
                    delay = self._retry_base_delay_seconds * (2 ** (attempt - 1))
                    logger.warning(
                        "Transient Claude API error on attempt %s/%s (%s): %s",
                        attempt,
                        max_attempts,
                        type(exc).__name__,
                        safe_msg,
                    )
                    if delay > 0:
                        self._sleep_fn(delay)
                    continue
                raise ClaudeAPIError(
                    f"Claude API call failed ({type(exc).__name__}): {safe_msg}"
                ) from exc

        safe_last = redact_secrets(str(last_exc), self._settings) if last_exc else "unknown error"
        raise ClaudeAPIError(f"Claude API call exhausted retries: {safe_last}")
