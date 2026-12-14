"""Offline tests for Stage 4 checkpointed article scraping pipeline."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import threading
import time

import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from knowledge_brain.crawl import (
    ArticleFetchError,
    ConcurrentCrawlError,
    PoliteHttpFetcher,
    SitemapEntry,
    SitemapUrlKind,
    compute_article_content_hash,
    enqueue_sitemap_articles,
    parse_article_html,
    recover_interrupted_queue_items,
    run_scraping_pipeline,
)
from knowledge_brain.db import (
    Article,
    ArticleImageRecord,
    CrawlJob,
    CrawlJobStatus,
    CrawlQueueItem,
    CrawlQueueStatus,
    create_db_engine,
    create_session_factory,
    init_db,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

ARTICLE_1_URL = (
    "https://support.brilliantdirectories.com/support/solutions/articles/"
    "5000558401-how-to-import-categories-via-csv-file"
)
ARTICLE_2_URL = (
    "https://support.brilliantdirectories.com/support/solutions/articles/"
    "5000558357-can-i-send-a-mass-email-campaign-using-brilliant-directories-"
)
ARTICLE_3_URL = (
    "https://support.brilliantdirectories.com/support/solutions/articles/"
    "12000077777-minimal-article"
)


def _read_fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


def _make_session_factory(tmp_path: Path, name: str = "stage4.db") -> sessionmaker[Session]:
    db_path = tmp_path / name
    engine = create_db_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    return create_session_factory(engine)


def _build_sitemap_xml(entries: list[tuple[str, str]]) -> str:
    url_blocks = "\n".join(
        f"  <url><loc>{url}</loc><lastmod>{lastmod}</lastmod></url>"
        for url, lastmod in entries
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{url_blocks}\n"
        "</urlset>\n"
    )


def test_queue_creation_and_duplicate_prevention(tmp_path: Path) -> None:
    session_factory = _make_session_factory(tmp_path)
    entries = [
        SitemapEntry(
            url="https://support.brilliantdirectories.com/support/solutions/12000001516",
            kind=SitemapUrlKind.CATEGORY,
        ),
        SitemapEntry(
            url="https://support.brilliantdirectories.com/support/solutions/folders/12000011547",
            kind=SitemapUrlKind.FOLDER,
        ),
        SitemapEntry(
            url=ARTICLE_1_URL,
            kind=SitemapUrlKind.ARTICLE,
            lastmod=datetime(2026, 12, 6, 8, 0, 0, tzinfo=timezone.utc),
        ),
        SitemapEntry(
            url=ARTICLE_1_URL,
            kind=SitemapUrlKind.ARTICLE,
            lastmod=datetime(2026, 12, 6, 8, 0, 0, tzinfo=timezone.utc),
        ),
    ]

    with session_factory() as session:
        added_first = enqueue_sitemap_articles(session, entries)
        added_second = enqueue_sitemap_articles(session, entries)
        rows = session.scalars(select(CrawlQueueItem)).all()

    assert added_first == 1
    assert added_second == 0
    assert len(rows) == 1
    assert rows[0].url == ARTICLE_1_URL
    assert rows[0].article_id == "5000558401"
    assert rows[0].status == CrawlQueueStatus.PENDING.value

    # Database unique constraint also rejects raw duplicate inserts
    with session_factory() as session:
        session.add(CrawlQueueItem(url=ARTICLE_1_URL, status=CrawlQueueStatus.PENDING.value))
        with pytest.raises(IntegrityError):
            session.commit()


def test_pipeline_processes_and_persists_articles_offline(tmp_path: Path) -> None:
    db_path = tmp_path / "persisted.db"
    engine = create_db_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    sitemap_xml = _build_sitemap_xml(
        [
            (
                "https://support.brilliantdirectories.com/support/solutions/folders/5000264973",
                "2026-12-06T08:01:04+00:00",
            ),
            (ARTICLE_1_URL, "2026-12-06T08:01:04+00:00"),
            (ARTICLE_2_URL, "2026-12-05T10:00:00Z"),
        ]
    )
    html_by_url = {
        ARTICLE_1_URL: _read_fixture("article_normal_with_screenshots.html"),
        ARTICLE_2_URL: _read_fixture("article_no_screenshots.html"),
    }

    def handler(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url == "https://support.brilliantdirectories.com/support/sitemap.xml":
            return httpx2.Response(200, text=sitemap_xml)
        if url in html_by_url:
            return httpx2.Response(200, text=html_by_url[url])
        return httpx2.Response(404, text="Not found")

    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    fetcher = PoliteHttpFetcher(
        client=client,
        request_delay_seconds=0.0,
        base_backoff_seconds=0.0,
    )

    try:
        summary = run_scraping_pipeline(
            session_factory,
            sitemap_url="https://support.brilliantdirectories.com/support/sitemap.xml",
            fetcher=fetcher,
        )
    finally:
        client.close()

    assert summary.status == CrawlJobStatus.COMPLETED.value
    assert summary.sitemap_total_urls == 3
    assert summary.sitemap_article_urls == 2
    assert summary.enqueued_count == 2
    assert summary.processed_count == 2
    assert summary.completed_count == 2
    assert summary.failed_count == 0
    assert summary.skipped_unchanged_count == 0

    # Open a brand-new engine/session to verify full SQLite persistence
    engine.dispose()
    reopened_engine = create_db_engine(f"sqlite:///{db_path.as_posix()}")
    reopened_factory = create_session_factory(reopened_engine)
    try:
        with reopened_factory() as session:
            articles = session.scalars(select(Article).order_by(Article.id.asc())).all()
            images = session.scalars(
                select(ArticleImageRecord).order_by(ArticleImageRecord.position.asc())
            ).all()
            queue_items = session.scalars(select(CrawlQueueItem)).all()

            assert len(articles) == 2
            assert articles[0].article_id == "5000558401"
            assert articles[0].category == "Section: My Members"
            assert articles[0].folder == "Member Categories"
            assert len(articles[0].breadcrumbs_json) == 4
            assert len(articles[0].headings_json) == 3
            assert len(articles[0].paragraphs_json) == 3
            assert len(articles[0].lists_json) == 2
            assert len(articles[0].sections_json) == 4
            assert len(articles[0].content_hash) == 64
            assert len(images) == 3
            assert all(item.status == CrawlQueueStatus.COMPLETED.value for item in queue_items)
            assert all(item.completed_at is not None for item in queue_items)
    finally:
        reopened_engine.dispose()


def test_polite_fetcher_retries_exponential_backoff_and_respects_retry_after() -> None:
    sleeps: list[float] = []
    attempts = {"500": 0, "429": 0, "503_date": 0, "404": 0}
    fixed_now = datetime(2026, 12, 11, 10, 0, 0, tzinfo=timezone.utc)

    def handler(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url.endswith("/retry-500"):
            attempts["500"] += 1
            if attempts["500"] < 3:
                return httpx2.Response(500, text="server error")
            return httpx2.Response(200, text="<html><body>ok</body></html>")

        if url.endswith("/rate-limit-429"):
            attempts["429"] += 1
            if attempts["429"] == 1:
                return httpx2.Response(429, headers={"Retry-After": "4"})
            return httpx2.Response(200, text="<html><body>recovered</body></html>")

        if url.endswith("/unavailable-503-date"):
            attempts["503_date"] += 1
            if attempts["503_date"] == 1:
                return httpx2.Response(
                    503,
                    headers={"Retry-After": "Fri, 11 Dec 2026 10:00:07 GMT"},
                )
            return httpx2.Response(200, text="<html><body>back</body></html>")

        if url.endswith("/missing-404"):
            attempts["404"] += 1
            return httpx2.Response(404, text="not found")

        return httpx2.Response(503, text="still down")

    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    fetcher = PoliteHttpFetcher(
        client=client,
        request_delay_seconds=0.0,
        max_attempts=3,
        base_backoff_seconds=1.5,
        sleep_fn=sleeps.append,
        now_fn=lambda: fixed_now,
    )

    try:
        res_500 = fetcher.fetch_html("https://example.com/retry-500")
        assert res_500.attempts == 3
        assert sleeps[:2] == [1.5, 3.0]

        sleeps.clear()
        res_429 = fetcher.fetch_html("https://example.com/rate-limit-429")
        assert res_429.attempts == 2
        assert sleeps == [4.0]

        sleeps.clear()
        res_503_date = fetcher.fetch_html("https://example.com/unavailable-503-date")
        assert res_503_date.attempts == 2
        assert sleeps == [7.0]

        with pytest.raises(ArticleFetchError) as exc_404:
            fetcher.fetch_html("https://example.com/missing-404")
        assert exc_404.value.attempts == 1
        assert exc_404.value.status_code == 404

        with pytest.raises(ArticleFetchError) as exc_503:
            fetcher.fetch_html("https://example.com/always-503")
        assert exc_503.value.attempts == 3
        assert exc_503.value.status_code == 503
    finally:
        client.close()


def test_polite_fetcher_serializes_concurrent_requests_and_enforces_delay() -> None:
    active_requests = 0
    max_concurrent = 0
    lock = threading.Lock()
    sleeps: list[float] = []
    fake_clock = {"t": 100.0}

    def monotonic_fn() -> float:
        return fake_clock["t"]

    def sleep_fn(seconds: float) -> None:
        sleeps.append(seconds)
        fake_clock["t"] += seconds

    def handler(_request: httpx2.Request) -> httpx2.Response:
        nonlocal active_requests, max_concurrent
        with lock:
            active_requests += 1
            max_concurrent = max(max_concurrent, active_requests)
        time.sleep(0.01)
        with lock:
            active_requests -= 1
        return httpx2.Response(200, text="ok")

    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    fetcher = PoliteHttpFetcher(
        client=client,
        request_delay_seconds=0.5,
        sleep_fn=sleep_fn,
        monotonic_fn=monotonic_fn,
    )

    try:
        threads = [
            threading.Thread(target=fetcher.fetch_html, args=(f"https://example.com/{i}",))
            for i in range(3)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        client.close()

    assert max_concurrent == 1
    assert sleeps == [0.5, 0.5]


def test_pipeline_records_http_failures_and_continues(tmp_path: Path) -> None:
    session_factory = _make_session_factory(tmp_path)
    sitemap_xml = _build_sitemap_xml(
        [
            (ARTICLE_1_URL, "2026-12-06T08:01:04+00:00"),
            (ARTICLE_2_URL, "2026-12-06T08:01:04+00:00"),
        ]
    )
    article2_html = _read_fixture("article_no_screenshots.html")

    def handler(request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == ARTICLE_1_URL:
            return httpx2.Response(503, text="temporarily unavailable")
        return httpx2.Response(200, text=article2_html)

    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    fetcher = PoliteHttpFetcher(
        client=client,
        request_delay_seconds=0.0,
        max_attempts=2,
        base_backoff_seconds=0.0,
    )

    try:
        summary = run_scraping_pipeline(
            session_factory,
            sitemap_xml=sitemap_xml,
            fetcher=fetcher,
        )
    finally:
        client.close()

    assert summary.completed_count == 1
    assert summary.failed_count == 1

    with session_factory() as session:
        item1 = session.scalar(
            select(CrawlQueueItem).where(CrawlQueueItem.url == ARTICLE_1_URL)
        )
        item2 = session.scalar(
            select(CrawlQueueItem).where(CrawlQueueItem.url == ARTICLE_2_URL)
        )
        assert item1 is not None and item2 is not None
        assert item1.status == CrawlQueueStatus.FAILED.value
        assert item1.attempt_count == 2
        assert item1.last_error is not None and "503" in item1.last_error
        assert item2.status == CrawlQueueStatus.COMPLETED.value


def test_checkpoint_resume_and_recovery_of_processing_records(tmp_path: Path) -> None:
    session_factory = _make_session_factory(tmp_path)
    sitemap_xml = _build_sitemap_xml(
        [
            (ARTICLE_1_URL, "2026-12-06T08:01:04+00:00"),
            (ARTICLE_2_URL, "2026-12-06T08:01:04+00:00"),
            (ARTICLE_3_URL, "2026-12-06T08:01:04+00:00"),
        ]
    )
    html_by_url = {
        ARTICLE_1_URL: _read_fixture("article_normal_with_screenshots.html"),
        ARTICLE_2_URL: _read_fixture("article_no_screenshots.html"),
        ARTICLE_3_URL: _read_fixture("article_missing_breadcrumbs_and_title.html"),
    }

    fetched_urls_run1: list[str] = []

    def crash_on_second_handler(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        fetched_urls_run1.append(url)
        if url == ARTICLE_2_URL:
            raise RuntimeError("simulated process crash")
        return httpx2.Response(200, text=html_by_url[url])

    client1 = httpx2.Client(transport=httpx2.MockTransport(crash_on_second_handler))
    fetcher1 = PoliteHttpFetcher(
        client=client1,
        request_delay_seconds=0.0,
        base_backoff_seconds=0.0,
    )

    try:
        with pytest.raises(RuntimeError, match="simulated process crash"):
            run_scraping_pipeline(
                session_factory,
                sitemap_xml=sitemap_xml,
                fetcher=fetcher1,
            )
    finally:
        client1.close()

    assert fetched_urls_run1 == [ARTICLE_1_URL, ARTICLE_2_URL]

    # Verify checkpoint state in SQLite immediately after crash
    with session_factory() as session:
        items = {
            row.url: row
            for row in session.scalars(select(CrawlQueueItem)).all()
        }
        assert items[ARTICLE_1_URL].status == CrawlQueueStatus.COMPLETED.value
        assert items[ARTICLE_2_URL].status == CrawlQueueStatus.PROCESSING.value
        assert items[ARTICLE_3_URL].status == CrawlQueueStatus.PENDING.value
        assert session.scalars(select(Article)).all() != []

    # Resume pipeline after restart; completed article 1 must not be re-fetched
    fetched_urls_run2: list[str] = []

    def resume_handler(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        fetched_urls_run2.append(url)
        return httpx2.Response(200, text=html_by_url[url])

    client2 = httpx2.Client(transport=httpx2.MockTransport(resume_handler))
    fetcher2 = PoliteHttpFetcher(
        client=client2,
        request_delay_seconds=0.0,
        base_backoff_seconds=0.0,
    )

    try:
        resumed_summary = run_scraping_pipeline(
            session_factory,
            sitemap_xml=sitemap_xml,
            fetcher=fetcher2,
        )
    finally:
        client2.close()

    assert fetched_urls_run2 == [ARTICLE_2_URL, ARTICLE_3_URL]
    assert resumed_summary.recovered_count == 1
    assert resumed_summary.enqueued_count == 0
    assert resumed_summary.completed_count == 2

    with session_factory() as session:
        statuses = {
            row.url: row.status
            for row in session.scalars(select(CrawlQueueItem)).all()
        }
        assert statuses == {
            ARTICLE_1_URL: CrawlQueueStatus.COMPLETED.value,
            ARTICLE_2_URL: CrawlQueueStatus.COMPLETED.value,
            ARTICLE_3_URL: CrawlQueueStatus.COMPLETED.value,
        }
        assert len(session.scalars(select(Article)).all()) == 3


def test_recover_interrupted_queue_items_resets_processing_rows(tmp_path: Path) -> None:
    session_factory = _make_session_factory(tmp_path)
    with session_factory() as session:
        session.add(
            CrawlQueueItem(url=ARTICLE_1_URL, status=CrawlQueueStatus.PROCESSING.value)
        )
        session.add(
            CrawlQueueItem(url=ARTICLE_2_URL, status=CrawlQueueStatus.COMPLETED.value)
        )
        session.commit()

        recovered = recover_interrupted_queue_items(session)
        item1 = session.scalar(
            select(CrawlQueueItem).where(CrawlQueueItem.url == ARTICLE_1_URL)
        )
        item2 = session.scalar(
            select(CrawlQueueItem).where(CrawlQueueItem.url == ARTICLE_2_URL)
        )

    assert recovered == 1
    assert item1 is not None and item1.status == CrawlQueueStatus.PENDING.value
    assert item2 is not None and item2.status == CrawlQueueStatus.COMPLETED.value


def test_content_hash_stability_and_unchanged_article_detection(tmp_path: Path) -> None:
    html = _read_fixture("article_normal_with_screenshots.html")
    parsed_a = parse_article_html(html, source_url=ARTICLE_1_URL)
    parsed_b = parse_article_html(html, source_url=ARTICLE_1_URL)
    assert compute_article_content_hash(parsed_a) == compute_article_content_hash(
        parsed_b
    )

    modified_html = html.replace(
        "Upload the completed CSV inside the Admin dashboard.",
        "Upload the updated CSV inside the Admin dashboard.",
    )
    parsed_changed = parse_article_html(modified_html, source_url=ARTICLE_1_URL)
    assert compute_article_content_hash(parsed_a) != compute_article_content_hash(
        parsed_changed
    )

    session_factory = _make_session_factory(tmp_path)
    sitemap_v1 = _build_sitemap_xml([(ARTICLE_1_URL, "2026-12-06T08:00:00+00:00")])
    sitemap_v2 = _build_sitemap_xml([(ARTICLE_1_URL, "2026-12-07T08:00:00+00:00")])

    client = httpx2.Client(
        transport=httpx2.MockTransport(
            lambda _req: httpx2.Response(200, text=html)
        )
    )
    fetcher = PoliteHttpFetcher(
        client=client,
        request_delay_seconds=0.0,
        base_backoff_seconds=0.0,
    )

    try:
        run1 = run_scraping_pipeline(
            session_factory,
            sitemap_xml=sitemap_v1,
            fetcher=fetcher,
        )
        with session_factory() as session:
            article_after_run1 = session.scalar(
                select(Article).where(Article.url == ARTICLE_1_URL)
            )
            assert article_after_run1 is not None
            original_updated_at = article_after_run1.updated_at
            original_image_ids = [img.id for img in article_after_run1.images]

        # Newer sitemap lastmod triggers re-fetch, but identical HTML keeps content untouched
        run2 = run_scraping_pipeline(
            session_factory,
            sitemap_xml=sitemap_v2,
            fetcher=fetcher,
        )
    finally:
        client.close()

    assert run1.skipped_unchanged_count == 0
    assert run2.enqueued_count == 1
    assert run2.completed_count == 1
    assert run2.skipped_unchanged_count == 1

    with session_factory() as session:
        article_after_run2 = session.scalar(
            select(Article).where(Article.url == ARTICLE_1_URL)
        )
        assert article_after_run2 is not None
        assert article_after_run2.updated_at == original_updated_at
        assert [img.id for img in article_after_run2.images] == original_image_ids


def test_prevents_concurrent_scraping_jobs_and_respects_max_articles(
    tmp_path: Path,
) -> None:
    session_factory = _make_session_factory(tmp_path)
    sitemap_xml = _build_sitemap_xml(
        [
            (ARTICLE_1_URL, "2026-12-06T08:01:04+00:00"),
            (ARTICLE_2_URL, "2026-12-06T08:01:04+00:00"),
        ]
    )
    entered_fetch = threading.Event()
    allow_finish = threading.Event()
    html = _read_fixture("article_no_screenshots.html")

    def blocking_handler(_request: httpx2.Request) -> httpx2.Response:
        entered_fetch.set()
        allow_finish.wait(timeout=5.0)
        return httpx2.Response(200, text=html)

    client1 = httpx2.Client(transport=httpx2.MockTransport(blocking_handler))
    fetcher1 = PoliteHttpFetcher(
        client=client1,
        request_delay_seconds=0.0,
        base_backoff_seconds=0.0,
    )
    client2 = httpx2.Client(
        transport=httpx2.MockTransport(lambda _req: httpx2.Response(200, text=html))
    )
    fetcher2 = PoliteHttpFetcher(
        client=client2,
        request_delay_seconds=0.0,
        base_backoff_seconds=0.0,
    )

    results: list[object] = []

    def run_first() -> None:
        results.append(
            run_scraping_pipeline(
                session_factory,
                sitemap_xml=sitemap_xml,
                fetcher=fetcher1,
                max_articles=1,
            )
        )

    thread = threading.Thread(target=run_first)
    thread.start()
    try:
        assert entered_fetch.wait(timeout=5.0)
        with pytest.raises(ConcurrentCrawlError):
            run_scraping_pipeline(
                session_factory,
                sitemap_xml=sitemap_xml,
                fetcher=fetcher2,
            )
    finally:
        allow_finish.set()
        thread.join(timeout=5.0)
        client1.close()
        client2.close()

    assert len(results) == 1
    first_summary = results[0]
    assert first_summary.processed_count == 1  # type: ignore[attr-defined]

    # Also verify DB-level running job guard across processes
    with session_factory() as session:
        session.add(CrawlJob(status=CrawlJobStatus.RUNNING.value))
        session.commit()

    client3 = httpx2.Client(
        transport=httpx2.MockTransport(lambda _req: httpx2.Response(200, text=html))
    )
    fetcher3 = PoliteHttpFetcher(client=client3, request_delay_seconds=0.0)
    try:
        with pytest.raises(ConcurrentCrawlError, match="already running"):
            run_scraping_pipeline(
                session_factory,
                sitemap_xml=sitemap_xml,
                fetcher=fetcher3,
            )
    finally:
        client3.close()
