"""Embedding provider protocol, OpenAI implementation, and deterministic test embedder."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timezone
import hashlib
import logging
import math
import os
import re
import time
from typing import Any, Protocol

import openai
from pydantic import SecretStr

from knowledge_brain.crawl.fetcher import parse_retry_after_header

logger = logging.getLogger(__name__)

DEFAULT_OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"
_TOKEN_RE = re.compile(r"[a-z0-9]+")


class EmbeddingConfigurationError(Exception):
    """Raised when required embedding API credentials are missing."""


class EmbeddingError(Exception):
    """Raised when generating embeddings fails after exhausting retries."""

    def __init__(
        self,
        message: str,
        *,
        attempts: int,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.retryable = retryable


class EmbeddingProvider(Protocol):
    """Pluggable interface for text embedding providers."""

    model_name: str
    dimensions: int | None

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a sequence of texts into float vectors preserving input order."""


class OpenAIEmbeddingProvider:
    """OpenAI embedding client defaulting to text-embedding-3-small."""

    def __init__(
        self,
        *,
        api_key: SecretStr | str | None = None,
        model_name: str = DEFAULT_OPENAI_EMBEDDING_MODEL,
        dimensions: int | None = None,
        batch_size: int = 32,
        timeout: float = 30.0,
        max_attempts: int = 3,
        base_backoff_seconds: float = 1.0,
        client: Any | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if base_backoff_seconds < 0:
            raise ValueError("base_backoff_seconds must be non-negative")

        self.model_name = model_name
        self.dimensions = dimensions
        self.batch_size = batch_size
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.base_backoff_seconds = base_backoff_seconds
        self._api_key = api_key
        self._client = client
        self._sleep = sleep_fn
        self._now = now_fn or (lambda: datetime.now(timezone.utc))

    def _resolve_api_key(self) -> str:
        if isinstance(self._api_key, SecretStr):
            secret = self._api_key.get_secret_value().strip()
        elif isinstance(self._api_key, str):
            secret = self._api_key.strip()
        else:
            secret = (
                os.environ.get("KB_OPENAI_API_KEY")
                or os.environ.get("OPENAI_API_KEY")
                or ""
            ).strip()

        if not secret:
            raise EmbeddingConfigurationError(
                "OpenAI API key is not configured. Set KB_OPENAI_API_KEY or OPENAI_API_KEY."
            )
        return secret

    def _get_client(self) -> Any:
        if self._client is None:
            api_key = self._resolve_api_key()
            self._client = openai.OpenAI(
                api_key=api_key,
                timeout=self.timeout,
                max_retries=0,
            )
        return self._client

    def _is_retryable(self, exc: Exception) -> bool:
        if isinstance(
            exc,
            (
                openai.RateLimitError,
                openai.APIConnectionError,
                openai.APITimeoutError,
                openai.InternalServerError,
            ),
        ):
            return True
        status_code = getattr(exc, "status_code", None)
        return isinstance(status_code, int) and status_code in {408, 429, 500, 502, 503, 504}

    def _compute_retry_delay(self, attempt: int, exc: Exception) -> float:
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", None)
        if headers is not None:
            retry_after = parse_retry_after_header(
                headers.get("retry-after") or headers.get("Retry-After"),
                now=self._now(),
            )
            if retry_after is not None:
                return retry_after
        return float(self.base_backoff_seconds * (2 ** (attempt - 1)))

    def _embed_batch(self, batch: Sequence[str]) -> list[list[float]]:
        client = self._get_client()
        kwargs: dict[str, Any] = {
            "model": self.model_name,
            "input": list(batch),
        }
        if self.dimensions is not None:
            kwargs["dimensions"] = self.dimensions

        for attempt in range(1, self.max_attempts + 1):
            try:
                response = client.embeddings.create(**kwargs)
            except openai.APIError as exc:
                retryable = self._is_retryable(exc)
                if not retryable or attempt >= self.max_attempts:
                    raise EmbeddingError(
                        f"OpenAI embedding request failed after {attempt} attempt(s): {exc.__class__.__name__}",
                        attempts=attempt,
                        retryable=retryable,
                    ) from exc

                delay = self._compute_retry_delay(attempt, exc)
                logger.warning(
                    "Retryable OpenAI embedding error (%s) on attempt %d/%d; retrying in %.2fs",
                    exc.__class__.__name__,
                    attempt,
                    self.max_attempts,
                    delay,
                )
                if delay > 0:
                    self._sleep(delay)
                continue

            ordered = sorted(response.data, key=lambda item: item.index)
            return [list(item.embedding) for item in ordered]

        raise EmbeddingError(
            f"OpenAI embedding request failed after {self.max_attempts} attempt(s)",
            attempts=self.max_attempts,
            retryable=True,
        )

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed texts in configured batches, preserving input order."""
        if not texts:
            return []

        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            vectors.extend(self._embed_batch(batch))
        return vectors


class DeterministicHashEmbeddingProvider:
    """Offline deterministic unit-normalized embedder for automated tests."""

    def __init__(
        self,
        *,
        model_name: str = "test-hash-embedding",
        dimensions: int = 128,
    ) -> None:
        if dimensions < 8:
            raise ValueError("dimensions must be at least 8")
        self.model_name = model_name
        self.dimensions: int | None = dimensions

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        dim = self.dimensions or 128
        results: list[list[float]] = []
        for text in texts:
            vec = [0.0] * dim
            tokens = _TOKEN_RE.findall(text.lower())
            if not tokens:
                vec[0] = 1.0
                results.append(vec)
                continue

            features = list(tokens) + [
                f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)
            ]
            for feature in features:
                digest = hashlib.sha256(feature.encode("utf-8")).digest()
                bucket = int.from_bytes(digest[:4], "big") % dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[bucket] += sign

            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0:
                vec = [v / norm for v in vec]
            else:
                vec[0] = 1.0
            results.append(vec)
        return results
