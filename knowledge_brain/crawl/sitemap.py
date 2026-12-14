"""XML sitemap parsing, timestamp normalization, and URL classification."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import logging
import re
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

logger = logging.getLogger(__name__)

_CATEGORY_ID_PATTERN = re.compile(r"^\d+(?:-.*)?$")
_ISO_LASTMOD_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}"
    r"(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)


class SitemapParseError(Exception):
    """Raised when sitemap XML is empty, malformed, or structurally invalid."""


class SitemapUrlKind(str, Enum):
    """Classification for URLs found in the Brilliant Directories sitemap."""

    ARTICLE = "article"
    FOLDER = "folder"
    CATEGORY = "category"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class SitemapEntry:
    """Single deduplicated entry extracted from a sitemap XML document."""

    url: str
    kind: SitemapUrlKind
    lastmod: datetime | None = None
    raw_lastmod: str | None = None


@dataclass(frozen=True, slots=True)
class SitemapParseResult:
    """Parsed sitemap entries along with parsing and deduplication statistics."""

    entries: tuple[SitemapEntry, ...]
    total_urls: int
    duplicate_count: int
    missing_timestamp_count: int
    invalid_timestamp_count: int
    skipped_empty_loc_count: int

    def counts_by_kind(self) -> dict[SitemapUrlKind, int]:
        """Return entry counts grouped by URL classification."""
        counts: dict[SitemapUrlKind, int] = {kind: 0 for kind in SitemapUrlKind}
        for entry in self.entries:
            counts[entry.kind] += 1
        return counts

    def entries_by_kind(self, kind: SitemapUrlKind) -> tuple[SitemapEntry, ...]:
        """Return all deduplicated entries matching the requested classification."""
        return tuple(entry for entry in self.entries if entry.kind == kind)


def _local_name(tag: str) -> str:
    """Strip any XML namespace URI prefix from an ElementTree tag name."""
    if tag.startswith("{"):
        _, _, local = tag.partition("}")
        return local
    return tag


def classify_url(url: str) -> SitemapUrlKind:
    """Classify a sitemap URL into article, folder, category, or unknown."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return SitemapUrlKind.UNKNOWN

    segments = [segment for segment in parsed.path.split("/") if segment]
    if len(segments) < 3:
        return SitemapUrlKind.UNKNOWN

    if segments[0].lower() != "support" or segments[1].lower() != "solutions":
        return SitemapUrlKind.UNKNOWN

    if len(segments) == 3:
        if _CATEGORY_ID_PATTERN.fullmatch(segments[2]):
            return SitemapUrlKind.CATEGORY
        return SitemapUrlKind.UNKNOWN

    section = segments[2].lower()
    if section == "articles" and segments[3]:
        return SitemapUrlKind.ARTICLE
    if section == "folders" and segments[3]:
        return SitemapUrlKind.FOLDER
    if section == "categories" and segments[3]:
        return SitemapUrlKind.CATEGORY

    return SitemapUrlKind.UNKNOWN


def parse_lastmod(value: str | None) -> datetime | None:
    """Parse a W3C/ISO-8601 lastmod timestamp into a UTC-aware datetime.

    Returns None for missing or invalid timestamp strings.
    """
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned or not _ISO_LASTMOD_PATTERN.fullmatch(cleaned):
        return None

    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _should_replace_entry(existing: SitemapEntry, candidate: SitemapEntry) -> bool:
    """Prefer duplicate entries that carry a valid or newer lastmod timestamp."""
    if candidate.lastmod is None:
        return False
    if existing.lastmod is None:
        return True
    return candidate.lastmod > existing.lastmod


def _extract_url_fields(url_element: ET.Element) -> tuple[str | None, str | None]:
    """Read <loc> and <lastmod> text from a <url> element ignoring namespaces."""
    loc_text: str | None = None
    lastmod_text: str | None = None

    for child in url_element:
        name = _local_name(child.tag)
        if name == "loc" and loc_text is None:
            loc_text = child.text.strip() if child.text else ""
        elif name == "lastmod" and lastmod_text is None:
            lastmod_text = child.text.strip() if child.text else ""

    return loc_text, lastmod_text


def parse_sitemap_xml(xml_content: str | bytes) -> SitemapParseResult:
    """Parse an XML sitemap payload into classified, deduplicated entries."""
    if isinstance(xml_content, bytes):
        try:
            text = xml_content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise SitemapParseError(f"Sitemap XML is not valid UTF-8: {exc}") from exc
    else:
        text = xml_content.lstrip("\ufeff")

    stripped = text.strip()
    if not stripped:
        raise SitemapParseError("Sitemap XML is empty.")

    try:
        root = ET.fromstring(stripped)
    except ET.ParseError as exc:
        raise SitemapParseError(f"Malformed sitemap XML: {exc}") from exc

    root_name = _local_name(root.tag)
    if root_name != "urlset":
        raise SitemapParseError(
            f"Unsupported sitemap root element '{root_name}'; expected 'urlset'."
        )

    entries_by_url: dict[str, SitemapEntry] = {}
    total_urls = 0
    duplicate_count = 0
    missing_timestamp_count = 0
    invalid_timestamp_count = 0
    skipped_empty_loc_count = 0

    for child in root:
        if _local_name(child.tag) != "url":
            continue

        loc_text, lastmod_text = _extract_url_fields(child)
        if not loc_text:
            skipped_empty_loc_count += 1
            logger.warning("Skipping sitemap <url> element with missing or empty <loc>")
            continue

        total_urls += 1
        raw_lastmod = lastmod_text if lastmod_text else None
        parsed_lastmod: datetime | None = None

        if raw_lastmod is None:
            missing_timestamp_count += 1
        else:
            parsed_lastmod = parse_lastmod(raw_lastmod)
            if parsed_lastmod is None:
                invalid_timestamp_count += 1
                logger.warning(
                    "Invalid <lastmod> timestamp %r for sitemap URL %s",
                    raw_lastmod,
                    loc_text,
                )

        candidate = SitemapEntry(
            url=loc_text,
            kind=classify_url(loc_text),
            lastmod=parsed_lastmod,
            raw_lastmod=raw_lastmod,
        )

        existing = entries_by_url.get(loc_text)
        if existing is not None:
            duplicate_count += 1
            if _should_replace_entry(existing, candidate):
                entries_by_url[loc_text] = candidate
        else:
            entries_by_url[loc_text] = candidate

    return SitemapParseResult(
        entries=tuple(entries_by_url.values()),
        total_urls=total_urls,
        duplicate_count=duplicate_count,
        missing_timestamp_count=missing_timestamp_count,
        invalid_timestamp_count=invalid_timestamp_count,
        skipped_empty_loc_count=skipped_empty_loc_count,
    )
