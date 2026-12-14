"""Safe, polite, single-concurrency image downloader with format and size validation."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import logging
import threading
import time
from urllib.parse import urlparse

import httpx2

from knowledge_brain.crawl.fetcher import (
    DEFAULT_USER_AGENT,
    RETRYABLE_STATUS_CODES,
    RETRY_AFTER_STATUS_CODES,
    parse_retry_after_header,
)

logger = logging.getLogger(__name__)

DEFAULT_ALLOWED_IMAGE_MEDIA_TYPES: tuple[str, ...] = (
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
)
DEFAULT_MAX_IMAGE_BYTES = 5 * 1024 * 1024


class ImageDownloadError(Exception):
    """Raised when downloading an image fails due to HTTP/transport errors."""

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


class UnsupportedImageError(Exception):
    """Raised when an image fails scheme, size, or media-type validation."""

    def __init__(self, message: str, *, url: str, attempts: int = 1) -> None:
        super().__init__(message)
        self.url = url
        self.attempts = attempts


@dataclass(frozen=True, slots=True)
class DownloadedImage:
    """Validated binary image payload and metadata produced by ImageDownloader."""

    url: str
    final_url: str
    content: bytes
    media_type: str
    byte_size: int
    sha256: str
    attempts: int


def detect_image_media_type(
    data: bytes,
    *,
    content_type_header: str | None = None,
) -> str | None:
    """Infer image media type from magic bytes first, then Content-Type header."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"

    leading = data[:512].lstrip().lower()
    if leading.startswith(b"<svg") or (leading.startswith(b"<?xml") and b"<svg" in leading):
        return "image/svg+xml"

    if content_type_header:
        mime = content_type_header.split(";", 1)[0].strip().lower()
        if mime == "image/jpg":
            return "image/jpeg"
        if mime:
            return mime

    return None


class ImageDownloader:
    """Single-concurrency polite image downloader with size and format safety guards."""

    def __init__(
        self,
        *,
        client: httpx2.Client | None = None,
        timeout: float = 30.0,
        request_delay_seconds: float = 1.0,
        max_attempts: int = 3,
        base_backoff_seconds: float = 1.0,
        max_bytes: int = DEFAULT_MAX_IMAGE_BYTES,
        allowed_media_types: Sequence[str] = DEFAULT_ALLOWED_IMAGE_MEDIA_TYPES,
        user_agent: str = DEFAULT_USER_AGENT,
        sleep_fn: Callable[[float], None] = time.sleep,
        monotonic_fn: Callable[[], float] = time.monotonic,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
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
        self.max_bytes = max_bytes
        self.allowed_media_types = frozenset(
            mt.strip().lower() for mt in allowed_media_types if mt.strip()
        )
        self.user_agent = user_agent
        self._sleep = sleep_fn
        self._monotonic = monotonic_fn
        self._now = now_fn or (lambda: datetime.now(timezone.utc))
        self._request_lock = threading.Lock()
        self._last_request_at: float | None = None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> ImageDownloader:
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

    def _read_bounded_bytes(
        self,
        response: httpx2.Response,
        *,
        url: str,
        attempt: int,
    ) -> bytes:
        raw_content_length = response.headers.get("Content-Length")
        if raw_content_length is not None:
            try:
                declared_size = int(raw_content_length.strip())
            except ValueError:
                declared_size = None
            if declared_size is not None and declared_size > self.max_bytes:
                raise UnsupportedImageError(
                    f"Image {url} exceeds max_bytes limit ({declared_size} > {self.max_bytes})",
                    url=url,
                    attempts=attempt,
                )

        chunks: list[bytes] = []
        total_read = 0
        for chunk in response.iter_bytes():
            if not chunk:
                continue
            total_read += len(chunk)
            if total_read > self.max_bytes:
                raise UnsupportedImageError(
                    f"Image {url} exceeds max_bytes limit (>{self.max_bytes} bytes)",
                    url=url,
                    attempts=attempt,
                )
            chunks.append(chunk)

        content = b"".join(chunks)
        if not content:
            raise UnsupportedImageError(
                f"Downloaded image from {url} is empty",
                url=url,
                attempts=attempt,
            )
        return content

    def download(self, url: str) -> DownloadedImage:
        """Download and validate an image URL, respecting politeness and size/type limits."""
        parsed_url = urlparse(url.strip())
        if parsed_url.scheme.lower() not in {"http", "https"} or not parsed_url.netloc:
            raise UnsupportedImageError(
                f"Unsupported image URL scheme: {url}",
                url=url,
                attempts=0,
            )

        headers = {"User-Agent": self.user_agent}
        with self._request_lock:
            for attempt in range(1, self.max_attempts + 1):
                self._wait_for_politeness_window()
                try:
                    with self._client.stream(
                        "GET",
                        url,
                        timeout=self.timeout,
                        follow_redirects=True,
                        headers=headers,
                    ) as response:
                        self._last_request_at = self._monotonic()

                        if 200 <= response.status_code < 300:
                            content = self._read_bounded_bytes(
                                response,
                                url=url,
                                attempt=attempt,
                            )
                            content_type = response.headers.get("Content-Type")
                            media_type = detect_image_media_type(
                                content,
                                content_type_header=content_type,
                            )
                            if (
                                media_type is None
                                or media_type not in self.allowed_media_types
                            ):
                                raise UnsupportedImageError(
                                    f"Unsupported image media type '{media_type}' for {url}",
                                    url=url,
                                    attempts=attempt,
                                )

                            return DownloadedImage(
                                url=url,
                                final_url=str(response.url),
                                content=content,
                                media_type=media_type,
                                byte_size=len(content),
                                sha256=hashlib.sha256(content).hexdigest(),
                                attempts=attempt,
                            )

                        if (
                            response.status_code not in RETRYABLE_STATUS_CODES
                            or attempt >= self.max_attempts
                        ):
                            raise ImageDownloadError(
                                f"Failed to download image {url}: HTTP {response.status_code} after {attempt} attempt(s)",
                                url=url,
                                attempts=attempt,
                                status_code=response.status_code,
                            )

                        delay = self._compute_retry_delay(attempt, response=response)
                        logger.warning(
                            "Retryable HTTP %d downloading image %s (attempt %d/%d); retrying in %.2fs",
                            response.status_code,
                            url,
                            attempt,
                            self.max_attempts,
                            delay,
                        )
                        if delay > 0:
                            self._sleep(delay)

                except httpx2.HTTPError as exc:
                    self._last_request_at = self._monotonic()
                    if attempt >= self.max_attempts:
                        raise ImageDownloadError(
                            f"Failed to download image {url} after {attempt} attempt(s): {exc}",
                            url=url,
                            attempts=attempt,
                        ) from exc
                    delay = self._compute_retry_delay(attempt)
                    logger.warning(
                        "HTTP error downloading image %s (attempt %d/%d): %s; retrying in %.2fs",
                        url,
                        attempt,
                        self.max_attempts,
                        exc,
                        delay,
                    )
                    if delay > 0:
                        self._sleep(delay)

            raise ImageDownloadError(
                f"Failed to download image {url} after {self.max_attempts} attempt(s)",
                url=url,
                attempts=self.max_attempts,
            )
