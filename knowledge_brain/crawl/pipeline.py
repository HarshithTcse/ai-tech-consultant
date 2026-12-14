"""Checkpointed Stage 4 scraping pipeline integrating sitemap, fetcher, parser, and SQLite."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import re
import threading
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from knowledge_brain.crawl.fetcher import (
    ArticleFetchError,
    PoliteHttpFetcher,
    fetch_and_parse_sitemap,
)
from knowledge_brain.crawl.parser import ParsedArticle, parse_article_html
from knowledge_brain.crawl.sitemap import (
    SitemapEntry,
    SitemapUrlKind,
    parse_sitemap_xml,
)
from knowledge_brain.db.models import (
    Article,
    ArticleImageRecord,
    CrawlJob,
    CrawlJobStatus,
    CrawlQueueItem,
    CrawlQueueStatus,
    ImageProcessingStatus,
    utc_now,
)

logger = logging.getLogger(__name__)

_ARTICLE_ID_PATH_RE = re.compile(r"/support/solutions/articles/(\d+)(?:-|/|$)")
_PIPELINE_LOCKS_GUARD = threading.Lock()
_PIPELINE_LOCKS: dict[str, threading.Lock] = {}


class ConcurrentCrawlError(Exception):
    """Raised when a second scraping job tries to run concurrently."""


@dataclass(frozen=True, slots=True)
class CrawlRunSummary:
    """Summary metrics produced by a scraping pipeline run."""

    job_id: int
    status: str
    sitemap_total_urls: int
    sitemap_article_urls: int
    enqueued_count: int
    recovered_count: int
    processed_count: int
    completed_count: int
    skipped_unchanged_count: int
    failed_count: int


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _extract_article_id_hint(url: str) -> str | None:
    match = _ARTICLE_ID_PATH_RE.search(url)
    return match.group(1) if match else None


def _get_pipeline_lock(session_factory: sessionmaker[Session]) -> threading.Lock:
    bind = session_factory.kw.get("bind")
    key = str(getattr(bind, "url", id(session_factory)))
    with _PIPELINE_LOCKS_GUARD:
        lock = _PIPELINE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _PIPELINE_LOCKS[key] = lock
        return lock


def compute_article_content_hash(article: ParsedArticle) -> str:
    """Compute a deterministic SHA-256 hash of parsed article content and metadata."""
    payload: dict[str, Any] = {
        "article_id": article.article_id,
        "title": article.title,
        "canonical_url": article.canonical_url,
        "category": article.category,
        "folder": article.folder,
        "breadcrumbs": [
            {
                "label": item.label,
                "url": item.url,
                "kind": item.kind.value if item.kind else None,
            }
            for item in article.breadcrumbs
        ],
        "main_text": article.main_text,
        "headings": [
            {"level": h.level, "text": h.text} for h in article.headings
        ],
        "paragraphs": list(article.paragraphs),
        "lists": [
            {"ordered": lst.ordered, "items": list(lst.items)}
            for lst in article.lists
        ],
        "sections": [
            {
                "heading": sec.heading,
                "heading_level": sec.heading_level,
                "paragraphs": list(sec.paragraphs),
                "lists": [
                    {"ordered": lst.ordered, "items": list(lst.items)}
                    for lst in sec.lists
                ],
                "blocks": [
                    {
                        "kind": blk.kind,
                        "text": blk.text,
                        "items": list(blk.items),
                        "ordered": blk.ordered,
                    }
                    for blk in sec.blocks
                ],
            }
            for sec in article.sections
        ],
        "images": [
            {
                "src": img.src,
                "alt": img.alt,
                "data_id": img.data_id,
                "position": img.position,
                "section_heading": img.section_heading,
            }
            for img in article.images
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _serialize_breadcrumbs(article: ParsedArticle) -> list[dict[str, Any]]:
    return [
        {
            "label": item.label,
            "url": item.url,
            "kind": item.kind.value if item.kind else None,
        }
        for item in article.breadcrumbs
    ]


def _serialize_headings(article: ParsedArticle) -> list[dict[str, Any]]:
    return [{"level": h.level, "text": h.text} for h in article.headings]


def _serialize_lists(article: ParsedArticle) -> list[dict[str, Any]]:
    return [{"ordered": lst.ordered, "items": list(lst.items)} for lst in article.lists]


def _serialize_sections(article: ParsedArticle) -> list[dict[str, Any]]:
    return [
        {
            "heading": sec.heading,
            "heading_level": sec.heading_level,
            "paragraphs": list(sec.paragraphs),
            "lists": [
                {"ordered": lst.ordered, "items": list(lst.items)}
                for lst in sec.lists
            ],
            "images": [
                {
                    "src": img.src,
                    "alt": img.alt,
                    "data_id": img.data_id,
                    "position": img.position,
                    "section_heading": img.section_heading,
                }
                for img in sec.images
            ],
            "blocks": [
                {
                    "kind": blk.kind,
                    "text": blk.text,
                    "items": list(blk.items),
                    "ordered": blk.ordered,
                }
                for blk in sec.blocks
            ],
        }
        for sec in article.sections
    ]


def enqueue_sitemap_articles(
    session: Session,
    entries: Sequence[SitemapEntry],
    *,
    retry_failed: bool = False,
) -> int:
    """Add eligible article URLs to crawl_queue without duplicating existing items."""
    article_entries: dict[str, SitemapEntry] = {}
    for entry in entries:
        if entry.kind != SitemapUrlKind.ARTICLE:
            continue
        if entry.url not in article_entries:
            article_entries[entry.url] = entry

    if not article_entries:
        return 0

    existing_rows = session.scalars(
        select(CrawlQueueItem).where(CrawlQueueItem.url.in_(article_entries.keys()))
    ).all()
    existing_by_url = {row.url: row for row in existing_rows}

    enqueued = 0
    now = utc_now()

    for url, entry in article_entries.items():
        existing = existing_by_url.get(url)
        incoming_lastmod = _as_utc(entry.lastmod)

        if existing is None:
            session.add(
                CrawlQueueItem(
                    url=url,
                    article_id=_extract_article_id_hint(url),
                    sitemap_lastmod=incoming_lastmod,
                    status=CrawlQueueStatus.PENDING.value,
                    attempt_count=0,
                    created_at=now,
                    updated_at=now,
                )
            )
            enqueued += 1
            continue

        stored_lastmod = _as_utc(existing.sitemap_lastmod)
        has_newer_lastmod = (
            incoming_lastmod is not None
            and (stored_lastmod is None or incoming_lastmod > stored_lastmod)
        )

        if existing.status == CrawlQueueStatus.COMPLETED.value and has_newer_lastmod:
            existing.status = CrawlQueueStatus.PENDING.value
            existing.sitemap_lastmod = incoming_lastmod
            existing.last_error = None
            existing.completed_at = None
            existing.updated_at = now
            enqueued += 1
        elif existing.status == CrawlQueueStatus.FAILED.value and (
            retry_failed or has_newer_lastmod
        ):
            existing.status = CrawlQueueStatus.PENDING.value
            existing.sitemap_lastmod = incoming_lastmod or existing.sitemap_lastmod
            existing.last_error = None
            existing.updated_at = now
            enqueued += 1

    session.commit()
    return enqueued


def recover_interrupted_queue_items(session: Session) -> int:
    """Reset any crawl_queue rows stuck in 'processing' back to 'pending'."""
    processing_items = session.scalars(
        select(CrawlQueueItem).where(
            CrawlQueueItem.status == CrawlQueueStatus.PROCESSING.value
        )
    ).all()

    if not processing_items:
        return 0

    now = utc_now()
    for item in processing_items:
        item.status = CrawlQueueStatus.PENDING.value
        item.updated_at = now

    session.commit()
    logger.warning(
        "Recovered %d interrupted queue item(s) from 'processing' back to 'pending'",
        len(processing_items),
    )
    return len(processing_items)


def _reconcile_article_images(
    existing: Article,
    parsed: ParsedArticle,
    *,
    source_url: str,
    now: datetime,
) -> None:
    """Preserve existing ArticleImageRecord rows and their analyses across article edits.

    Matches existing rows within the article relationship by stable identity
    ((src, data_id) first, then src) rather than position alone.
    """
    existing_pool = list(existing.images)
    used_indices: set[int] = set()

    def _claim_match(src: str, data_id: str | None) -> ArticleImageRecord | None:
        if data_id:
            for idx, rec in enumerate(existing_pool):
                if (
                    idx not in used_indices
                    and rec.src == src
                    and rec.data_id == data_id
                ):
                    used_indices.add(idx)
                    return rec
        for idx, rec in enumerate(existing_pool):
            if idx not in used_indices and rec.src == src:
                used_indices.add(idx)
                return rec
        return None

    reconciled: list[ArticleImageRecord] = []
    for img in parsed.images:
        article_id_val = img.article_id or parsed.article_id
        article_url_val = img.article_url or parsed.canonical_url or source_url
        matched = _claim_match(img.src, img.data_id)
        if matched is not None:
            matched.article_id = article_id_val
            matched.article_url = article_url_val
            matched.alt = img.alt
            matched.data_id = img.data_id
            matched.position = img.position
            matched.section_heading = img.section_heading
            matched.updated_at = now
            reconciled.append(matched)
        else:
            reconciled.append(
                ArticleImageRecord(
                    article_id=article_id_val,
                    article_url=article_url_val,
                    src=img.src,
                    alt=img.alt,
                    data_id=img.data_id,
                    position=img.position,
                    section_heading=img.section_heading,
                    status=ImageProcessingStatus.PENDING.value,
                    created_at=now,
                    updated_at=now,
                )
            )

    existing.images[:] = reconciled


def upsert_parsed_article(
    session: Session,
    parsed: ParsedArticle,
    *,
    source_url: str,
    sitemap_lastmod: datetime | None,
) -> tuple[Article, bool]:
    """Store or update a parsed article unless its content hash is unchanged.

    Returns (article_record, changed) where changed is False when content_hash matches.
    """
    content_hash = compute_article_content_hash(parsed)
    normalized_lastmod = _as_utc(sitemap_lastmod)
    now = utc_now()

    existing = session.scalar(select(Article).where(Article.url == source_url))
    if existing is None and parsed.article_id:
        existing = session.scalar(
            select(Article).where(Article.article_id == parsed.article_id)
        )

    if existing is not None and existing.content_hash == content_hash:
        if _as_utc(existing.sitemap_lastmod) != normalized_lastmod:
            existing.sitemap_lastmod = normalized_lastmod
        existing.last_scraped_at = now
        return existing, False

    if existing is None:
        record = Article(
            article_id=parsed.article_id,
            url=source_url,
            canonical_url=parsed.canonical_url,
            title=parsed.title,
            category=parsed.category,
            folder=parsed.folder,
            breadcrumbs_json=_serialize_breadcrumbs(parsed),
            main_text=parsed.main_text,
            headings_json=_serialize_headings(parsed),
            paragraphs_json=list(parsed.paragraphs),
            lists_json=_serialize_lists(parsed),
            sections_json=_serialize_sections(parsed),
            content_hash=content_hash,
            sitemap_lastmod=normalized_lastmod,
            last_scraped_at=now,
            created_at=now,
            updated_at=now,
        )
        for img in parsed.images:
            record.images.append(
                ArticleImageRecord(
                    article_id=img.article_id or parsed.article_id,
                    article_url=img.article_url or parsed.canonical_url or source_url,
                    src=img.src,
                    alt=img.alt,
                    data_id=img.data_id,
                    position=img.position,
                    section_heading=img.section_heading,
                    created_at=now,
                )
            )
        session.add(record)
        return record, True

    existing.article_id = parsed.article_id
    existing.url = source_url
    existing.canonical_url = parsed.canonical_url
    existing.title = parsed.title
    existing.category = parsed.category
    existing.folder = parsed.folder
    existing.breadcrumbs_json = _serialize_breadcrumbs(parsed)
    existing.main_text = parsed.main_text
    existing.headings_json = _serialize_headings(parsed)
    existing.paragraphs_json = list(parsed.paragraphs)
    existing.lists_json = _serialize_lists(parsed)
    existing.sections_json = _serialize_sections(parsed)
    existing.content_hash = content_hash
    existing.sitemap_lastmod = normalized_lastmod
    existing.last_scraped_at = now
    existing.updated_at = now

    _reconcile_article_images(
        existing,
        parsed,
        source_url=source_url,
        now=now,
    )

    return existing, True


def run_scraping_pipeline(
    session_factory: sessionmaker[Session],
    *,
    sitemap_url: str | None = None,
    sitemap_xml: str | None = None,
    fetcher: PoliteHttpFetcher | None = None,
    max_articles: int | None = None,
    retry_failed: bool = False,
) -> CrawlRunSummary:
    """Execute one checkpointed sitemap-to-SQLite article scraping run."""
    if max_articles is not None and max_articles < 0:
        raise ValueError("max_articles must be non-negative")

    lock = _get_pipeline_lock(session_factory)
    if not lock.acquire(blocking=False):
        raise ConcurrentCrawlError("Another scraping job is already running.")

    owns_fetcher = fetcher is None
    active_fetcher = fetcher or PoliteHttpFetcher()

    try:
        with session_factory() as session:
            active_job = session.scalar(
                select(CrawlJob).where(CrawlJob.status == CrawlJobStatus.RUNNING.value)
            )
            if active_job is not None:
                raise ConcurrentCrawlError(
                    f"Scraping job {active_job.id} is already running."
                )

            job = CrawlJob(status=CrawlJobStatus.RUNNING.value, started_at=utc_now())
            session.add(job)
            session.commit()
            job_id = job.id

        try:
            if sitemap_xml is not None:
                sitemap_result = parse_sitemap_xml(sitemap_xml)
            elif sitemap_url is not None:
                sitemap_result = fetch_and_parse_sitemap(
                    sitemap_url,
                    timeout=active_fetcher.timeout,
                    client=active_fetcher.client,
                )
            else:
                raise ValueError("Either sitemap_url or sitemap_xml must be provided.")

            article_entries = sitemap_result.entries_by_kind(SitemapUrlKind.ARTICLE)

            with session_factory() as session:
                recovered_count = recover_interrupted_queue_items(session)
                enqueued_count = enqueue_sitemap_articles(
                    session,
                    article_entries,
                    retry_failed=retry_failed,
                )

                pending_stmt = (
                    select(CrawlQueueItem.id)
                    .where(CrawlQueueItem.status == CrawlQueueStatus.PENDING.value)
                    .order_by(CrawlQueueItem.id.asc())
                )
                if max_articles is not None:
                    pending_stmt = pending_stmt.limit(max_articles)
                pending_ids = list(session.scalars(pending_stmt).all())

                job_row = session.get(CrawlJob, job_id)
                assert job_row is not None
                job_row.total_queued = len(pending_ids)
                job_row.updated_at = utc_now()
                session.commit()

            processed_count = 0
            completed_count = 0
            skipped_unchanged_count = 0
            failed_count = 0

            for queue_item_id in pending_ids:
                with session_factory() as session:
                    item = session.get(CrawlQueueItem, queue_item_id)
                    if item is None or item.status != CrawlQueueStatus.PENDING.value:
                        continue
                    item.status = CrawlQueueStatus.PROCESSING.value
                    item.updated_at = utc_now()
                    item_url = item.url
                    item_lastmod = _as_utc(item.sitemap_lastmod)
                    session.commit()

                try:
                    fetch_result = active_fetcher.fetch_html(item_url)
                    parsed = parse_article_html(
                        fetch_result.text,
                        source_url=item_url,
                        sitemap_entry=SitemapEntry(
                            url=item_url,
                            kind=SitemapUrlKind.ARTICLE,
                            lastmod=item_lastmod,
                        ),
                    )

                    with session_factory() as session:
                        item = session.get(CrawlQueueItem, queue_item_id)
                        job_row = session.get(CrawlJob, job_id)
                        assert item is not None and job_row is not None

                        _, changed = upsert_parsed_article(
                            session,
                            parsed,
                            source_url=item_url,
                            sitemap_lastmod=item_lastmod,
                        )
                        now = utc_now()
                        item.article_id = parsed.article_id or item.article_id
                        item.attempt_count += fetch_result.attempts
                        item.status = CrawlQueueStatus.COMPLETED.value
                        item.last_error = None
                        item.completed_at = now
                        item.updated_at = now

                        processed_count += 1
                        completed_count += 1
                        if not changed:
                            skipped_unchanged_count += 1

                        job_row.processed_count = processed_count
                        job_row.completed_count = completed_count
                        job_row.skipped_unchanged_count = skipped_unchanged_count
                        job_row.updated_at = now
                        session.commit()

                except ArticleFetchError as exc:
                    with session_factory() as session:
                        item = session.get(CrawlQueueItem, queue_item_id)
                        job_row = session.get(CrawlJob, job_id)
                        assert item is not None and job_row is not None

                        now = utc_now()
                        item.attempt_count += exc.attempts
                        item.status = CrawlQueueStatus.FAILED.value
                        item.last_error = str(exc)
                        item.updated_at = now

                        processed_count += 1
                        failed_count += 1

                        job_row.processed_count = processed_count
                        job_row.failed_count = failed_count
                        job_row.last_error = str(exc)
                        job_row.updated_at = now
                        session.commit()

            with session_factory() as session:
                job_row = session.get(CrawlJob, job_id)
                assert job_row is not None
                now = utc_now()
                job_row.status = CrawlJobStatus.COMPLETED.value
                job_row.completed_at = now
                job_row.updated_at = now
                session.commit()

            return CrawlRunSummary(
                job_id=job_id,
                status=CrawlJobStatus.COMPLETED.value,
                sitemap_total_urls=sitemap_result.total_urls,
                sitemap_article_urls=len(article_entries),
                enqueued_count=enqueued_count,
                recovered_count=recovered_count,
                processed_count=processed_count,
                completed_count=completed_count,
                skipped_unchanged_count=skipped_unchanged_count,
                failed_count=failed_count,
            )

        except BaseException as exc:
            with session_factory() as session:
                job_row = session.get(CrawlJob, job_id)
                if job_row is not None:
                    now = utc_now()
                    job_row.status = CrawlJobStatus.FAILED.value
                    job_row.last_error = str(exc)
                    job_row.updated_at = now
                    job_row.completed_at = now
                    session.commit()
            raise
    finally:
        if owns_fetcher:
            active_fetcher.close()
        lock.release()
