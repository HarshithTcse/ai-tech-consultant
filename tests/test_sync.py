"""Offline tests for the Stage 2 Knowledge Brain synchronization runner and health inventory metrics."""

from __future__ import annotations

from pathlib import Path

import chromadb
from fastapi.testclient import TestClient
import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from knowledge_brain.api.deps import get_app_settings
from knowledge_brain.config import Settings, get_settings
from knowledge_brain.crawl import PoliteHttpFetcher
from knowledge_brain.db import (
    Article,
    CrawlJob,
    KnowledgeChunkRecord,
    KnowledgeIndexJob,
    create_db_engine,
    create_session_factory,
    init_db,
)
from knowledge_brain.knowledge import (
    ChromaVectorStore,
    DeterministicHashEmbeddingProvider,
    EmbeddingConfigurationError,
)
from knowledge_brain.main import create_app
from knowledge_brain.sync import run_knowledge_sync

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
ARTICLE_1_URL = (
    "https://support.brilliantdirectories.com/support/solutions/articles/"
    "5000558401-how-to-import-categories-via-csv-file"
)
ARTICLE_2_URL = (
    "https://support.brilliantdirectories.com/support/solutions/articles/"
    "5000558357-can-i-send-a-mass-email-campaign-using-brilliant-directories-"
)
SITEMAP_URL = "https://support.brilliantdirectories.com/support/sitemap.xml"


def _read_fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


def _build_sitemap_xml(urls: list[tuple[str, str]]) -> str:
    blocks = "\n".join(
        f"  <url><loc>{url}</loc><lastmod>{lastmod}</lastmod></url>"
        for url, lastmod in urls
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{blocks}\n"
        "</urlset>\n"
    )


def test_sync_runner_fails_fast_when_openai_key_missing(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{(tmp_path / 'kb.db').as_posix()}",
        chroma_persist_dir=tmp_path / "chroma",
        openai_api_key=None,
    )
    with pytest.raises(EmbeddingConfigurationError):
        run_knowledge_sync(settings=settings, skip_images=True, max_articles=2)


def test_sync_runner_crawls_and_indexes_idempotently_offline(tmp_path: Path) -> None:
    db_path = tmp_path / "sync.db"
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        chroma_persist_dir=tmp_path / "chroma",
        sitemap_url=SITEMAP_URL,
        crawl_request_delay_seconds=0.0,
        crawl_backoff_seconds=0.0,
        index_max_articles=10,
    )
    engine = create_db_engine(settings.database_url)
    init_db(engine)
    session_factory: sessionmaker[Session] = create_session_factory(engine)
    vector_store = ChromaVectorStore(client=chromadb.EphemeralClient())
    embedder = DeterministicHashEmbeddingProvider(model_name="text-embedding-3-small", dimensions=128)

    sitemap_xml = _build_sitemap_xml(
        [
            (ARTICLE_1_URL, "2026-12-06T08:01:04+00:00"),
            (ARTICLE_2_URL, "2026-12-05T10:00:00+00:00"),
        ]
    )
    html_by_url = {
        ARTICLE_1_URL: _read_fixture("article_normal_with_screenshots.html"),
        ARTICLE_2_URL: _read_fixture("article_no_screenshots.html"),
    }

    def handler(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url == SITEMAP_URL:
            return httpx2.Response(200, text=sitemap_xml)
        if url in html_by_url:
            return httpx2.Response(200, text=html_by_url[url])
        return httpx2.Response(404, text="Not found")

    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    fetcher = PoliteHttpFetcher(client=client, request_delay_seconds=0.0, base_backoff_seconds=0.0)

    try:
        first = run_knowledge_sync(
            settings=settings,
            session_factory=session_factory,
            fetcher=fetcher,
            embedding_provider=embedder,
            vector_store=vector_store,
            skip_images=True,
            max_articles=10,
        )
        assert first.crawl.completed_count == 2
        assert first.indexing.completed_count == 2
        assert first.total_articles_in_db == 2
        assert first.total_chunks_in_db > 0
        assert first.vector_store_count == first.total_chunks_in_db

        # Second sync skips unchanged articles without duplicating chunks or rows
        second = run_knowledge_sync(
            settings=settings,
            session_factory=session_factory,
            fetcher=fetcher,
            embedding_provider=embedder,
            vector_store=vector_store,
            skip_images=True,
            max_articles=10,
        )
        assert second.crawl.enqueued_count == 0
        assert second.indexing.processed_count == 0
        assert second.indexing.skipped_unchanged_count == 2
        assert second.total_articles_in_db == 2
        assert second.total_chunks_in_db == first.total_chunks_in_db

        with session_factory() as session:
            assert len(session.scalars(select(Article)).all()) == 2
            assert len(session.scalars(select(KnowledgeChunkRecord)).all()) == first.total_chunks_in_db
            assert len(session.scalars(select(CrawlJob)).all()) == 2
            assert len(session.scalars(select(KnowledgeIndexJob)).all()) == 2
    finally:
        client.close()
        vector_store.close()
        engine.dispose()


def test_health_reports_article_chunk_counts_and_last_sync_after_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "health_inventory.db"
    chroma_dir = tmp_path / "chroma_health"
    monkeypatch.setenv("KB_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("KB_CHROMA_PERSIST_DIR", (tmp_path / "chroma_api").as_posix())
    monkeypatch.setenv("KB_ENVIRONMENT", "test")
    get_settings.cache_clear()

    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        chroma_persist_dir=chroma_dir,
        sitemap_url=SITEMAP_URL,
        crawl_request_delay_seconds=0.0,
        crawl_backoff_seconds=0.0,
    )
    engine = create_db_engine(settings.database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)
    vector_store = ChromaVectorStore(client=chromadb.EphemeralClient())
    embedder = DeterministicHashEmbeddingProvider(model_name="text-embedding-3-small", dimensions=128)
    sitemap_xml = _build_sitemap_xml([(ARTICLE_2_URL, "2026-12-05T10:00:00+00:00")])
    html = _read_fixture("article_no_screenshots.html")
    client = httpx2.Client(
        transport=httpx2.MockTransport(
            lambda req: httpx2.Response(
                200,
                text=sitemap_xml if str(req.url) == SITEMAP_URL else html,
            )
        )
    )
    fetcher = PoliteHttpFetcher(client=client, request_delay_seconds=0.0, base_backoff_seconds=0.0)
    try:
        summary = run_knowledge_sync(
            settings=settings,
            session_factory=session_factory,
            fetcher=fetcher,
            embedding_provider=embedder,
            vector_store=vector_store,
            skip_images=True,
            max_articles=5,
        )
    finally:
        client.close()
        vector_store.close()
        engine.dispose()

    app = create_app()
    with TestClient(app) as api_client:
        resp = api_client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["article_count"] == 1
        assert body["chunk_count"] == summary.total_chunks_in_db
        assert body["last_sync_at"] is not None
