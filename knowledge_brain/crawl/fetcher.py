"""HTTP retrieval for sitemap XML and polite single-concurrency article fetching."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
import threading
import time

import httpx2

from knowledge_brain.crawl.sitemap import SitemapParseResult, parse_sitemap_xml

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = "KnowledgeBrain/0.1 (+https://github.com/ai-tech-consultant)"
RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})
RETRY_AFTER_STATUS_CODES = frozenset({429, 503})


class SitemapFetchError(Exception):
    """Raised when downloading the sitemap XML fails over HTTP."""


class ArticleFetchError(Exception):
    """Raised when downloading an article fails after exhausting retry policy."""

    def __init__(
        self,
        message: str,
        *,
        url: str,
        attempts: int,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.url = url
        self.attempts = attempts
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class FetchResult:
    """HTTP response payload and attempt metadata for a fetched URL."""

    url: str
    final_url: str
    status_code: int
    text: str
    attempts: int


def parse_retry_after_header(
    header_value: str | None,
    *,
    now: datetime | None = None,
) -> float | None:
    """Parse an HTTP Retry-After header (seconds or HTTP-date) into delay seconds."""
    if header_value is None:
        return None
    cleaned = header_value.strip()
    if not cleaned:
        return None

    try:
        seconds = float(cleaned)
    except ValueError:
        seconds = None

    if seconds is not None:
        return max(0.0, seconds)

    try:
        target_dt = parsedate_to_datetime(cleaned)
    except (TypeError, ValueError, IndexError):
        return None

    if target_dt.tzinfo is None:
        target_dt = target_dt.replace(tzinfo=timezone.utc)

    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)

    return max(0.0, (target_dt - reference).total_seconds())


class PoliteHttpFetcher:
    """Single-concurrency polite HTTP client with delay, backoff, and Retry-After."""

    def __init__(
        self,
        *,
        client: httpx2.Client | None = None,
        timeout: float = 30.0,
        request_delay_seconds: float = 1.0,
        max_attempts: int = 3,
        base_backoff_seconds: float = 1.0,
        user_agent: str = DEFAULT_USER_AGENT,
        sleep_fn: Callable[[float], None] = time.sleep,
        monotonic_fn: Callable[[], float] = time.monotonic,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if request_delay_seconds < 0:
            raise ValueError("request_delay_seconds must be non-negative")
        if base_backoff_seconds < 0:
            raise ValueError("base_backoff_seconds must be non-negative")

        self._owns_client = client is None
        self._client = client or httpx2.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": user_agent},
        )
        self.timeout = timeout
        self.request_delay_seconds = request_delay_seconds
        self.max_attempts = max_attempts
        self.base_backoff_seconds = base_backoff_seconds
        self.user_agent = user_agent
        self._sleep = sleep_fn
        self._monotonic = monotonic_fn
        self._now = now_fn or (lambda: datetime.now(timezone.utc))
        self._request_lock = threading.Lock()
        self._last_request_at: float | None = None

    @property
    def client(self) -> httpx2.Client:
        """Expose underlying httpx2 client for shared sitemap/article requests."""
        return self._client

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> PoliteHttpFetcher:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _wait_for_politeness_window(self) -> None:
        if self.request_delay_seconds <= 0 or self._last_request_at is None:
            return
        elapsed = self._monotonic() - self._last_request_at
        remaining = self.request_delay_seconds - elapsed
        if remaining > 0:
            self._sleep(remaining)

    def _compute_retry_delay(
        self,
        attempt: int,
        response: httpx2.Response | None = None,
    ) -> float:
        if response is not None and response.status_code in RETRY_AFTER_STATUS_CODES:
            retry_after = parse_retry_after_header(
                response.headers.get("Retry-After"),
                now=self._now(),
            )
            if retry_after is not None:
                return retry_after
        return float(self.base_backoff_seconds * (2 ** (attempt - 1)))

    def fetch_html(self, url: str) -> FetchResult:
        """Fetch an article URL politely, one request at a time, with retries."""
        headers = {"User-Agent": self.user_agent}
        with self._request_lock:
            last_status: int | None = None
            last_error_message = "Unknown HTTP error"

            for attempt in range(1, self.max_attempts + 1):
                self._wait_for_politeness_window()
                try:
                    response = self._client.get(
                        url,
                        timeout=self.timeout,
                        follow_redirects=True,
                        headers=headers,
                    )
                except httpx2.HTTPError as exc:
                    self._last_request_at = self._monotonic()
                    last_error_message = str(exc)
                    if attempt >= self.max_attempts:
                        raise ArticleFetchError(
                            f"Failed to fetch {url} after {attempt} attempt(s): {exc}",
                            url=url,
                            attempts=attempt,
                        ) from exc
                    delay = self._compute_retry_delay(attempt)
                    logger.warning(
                        "HTTP error fetching %s (attempt %d/%d): %s; retrying in %.2fs",
                        url,
                        attempt,
                        self.max_attempts,
                        exc,
                        delay,
                    )
                    if delay > 0:
                        self._sleep(delay)
                    continue

                self._last_request_at = self._monotonic()
                last_status = response.status_code

                if 200 <= response.status_code < 300:
                    return FetchResult(
                        url=url,
                        final_url=str(response.url),
                        status_code=response.status_code,
                        text=response.text,
                        attempts=attempt,
                    )

                last_error_message = f"HTTP {response.status_code}"
                if (
                    response.status_code not in RETRYABLE_STATUS_CODES
                    or attempt >= self.max_attempts
                ):
                    raise ArticleFetchError(
                        f"Failed to fetch {url}: HTTP {response.status_code} after {attempt} attempt(s)",
                        url=url,
                        attempts=attempt,
                        status_code=response.status_code,
                    )

                delay = self._compute_retry_delay(attempt, response=response)
                logger.warning(
                    "Retryable HTTP %d for %s (attempt %d/%d); retrying in %.2fs",
                    response.status_code,
                    url,
                    attempt,
                    self.max_attempts,
                    delay,
                )
                if delay > 0:
                    self._sleep(delay)

            raise ArticleFetchError(
                f"Failed to fetch {url}: {last_error_message}",
                url=url,
                attempts=self.max_attempts,
                status_code=last_status,
            )


def fetch_sitemap_xml(
    url: str,
    *,
    timeout: float = 30.0,
    client: httpx2.Client | None = None,
) -> str:
    """Download raw sitemap XML from the given URL using httpx2."""
    headers = {"User-Agent": DEFAULT_USER_AGENT}

    try:
        if client is None:
            with httpx2.Client(
                timeout=timeout,
                follow_redirects=True,
                headers=headers,
            ) as owned_client:
                response = owned_client.get(url)
                response.raise_for_status()
                xml_text = response.text
        else:
            response = client.get(url, follow_redirects=True, headers=headers)
            response.raise_for_status()
            xml_text = response.text
    except httpx2.HTTPError as exc:
        raise SitemapFetchError(f"Failed to fetch sitemap from {url}: {exc}") from exc

    logger.info("Fetched sitemap XML from %s (%d bytes)", url, len(xml_text))
    return xml_text


def fetch_and_parse_sitemap(
    url: str,
    *,
    timeout: float = 30.0,
    client: httpx2.Client | None = None,
) -> SitemapParseResult:
    """Convenience helper that retrieves sitemap XML and parses it."""
    xml_text = fetch_sitemap_xml(url, timeout=timeout, client=client)
    return parse_sitemap_xml(xml_text)
