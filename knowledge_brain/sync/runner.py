"""End-to-end Knowledge Brain sync runner combining crawl, vision, and indexing."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from knowledge_brain.config import Settings, get_settings
from knowledge_brain.crawl.fetcher import PoliteHttpFetcher
from knowledge_brain.crawl.pipeline import CrawlRunSummary, run_scraping_pipeline
from knowledge_brain.db.models import Article, KnowledgeChunkRecord
from knowledge_brain.db.session import create_db_engine, create_session_factory, init_db
from knowledge_brain.images.downloader import (
    DEFAULT_ALLOWED_IMAGE_MEDIA_TYPES,
    DEFAULT_MAX_IMAGE_BYTES,
    ImageDownloader,
)
from knowledge_brain.images.pipeline import (
    ImageProcessingSummary,
    run_image_processing_pipeline,
)
from knowledge_brain.images.vision import ClaudeVisionAnalyzer, VisionAnalyzer
from knowledge_brain.knowledge.embeddings import (
    EmbeddingConfigurationError,
    EmbeddingProvider,
    OpenAIEmbeddingProvider,
)
from knowledge_brain.knowledge.pipeline import (
    KnowledgeIndexSummary,
    run_knowledge_indexing_pipeline,
)
from knowledge_brain.knowledge.vector_store import ChromaVectorStore, VectorStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class KnowledgeSyncSummary:
    """Consolidated report from crawling, image processing, and indexing."""

    sitemap_url: str
    crawl: CrawlRunSummary
    images: ImageProcessingSummary | None
    indexing: KnowledgeIndexSummary
    total_articles_in_db: int
    total_chunks_in_db: int
    vector_store_count: int


def run_knowledge_sync(
    *,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    fetcher: PoliteHttpFetcher | None = None,
    downloader: ImageDownloader | None = None,
    analyzer: VisionAnalyzer | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    vector_store: VectorStore | None = None,
    sitemap_url: str | None = None,
    sitemap_xml: str | None = None,
    max_articles: int | None = None,
    max_images: int | None = None,
    skip_images: bool = False,
    retry_failed: bool = False,
) -> KnowledgeSyncSummary:
    """Run polite sitemap crawl -> optional screenshot analysis -> vector indexing."""
    active_settings = settings or get_settings()
    resolved_sitemap_url = sitemap_url or active_settings.sitemap_url
    effective_crawl_limit = (
        max_articles if max_articles is not None else active_settings.crawl_max_articles
    )
    effective_image_limit = (
        max_images if max_images is not None else active_settings.image_max_count
    )
    if effective_crawl_limit is not None and effective_crawl_limit < 0:
        raise ValueError("max_articles must be non-negative")

    owns_embedder = embedding_provider is None
    if owns_embedder:
        if active_settings.openai_api_key is None or not active_settings.openai_api_key.get_secret_value().strip():
            raise EmbeddingConfigurationError(
                "KB_OPENAI_API_KEY is required before indexing knowledge chunks."
            )
        active_embedder: EmbeddingProvider = OpenAIEmbeddingProvider(
            api_key=active_settings.openai_api_key,
            model_name=active_settings.openai_embedding_model,
            dimensions=active_settings.openai_embedding_dimensions,
            batch_size=active_settings.embedding_batch_size,
            max_attempts=active_settings.embedding_max_attempts,
            base_backoff_seconds=active_settings.embedding_backoff_seconds,
        )
    else:
        assert embedding_provider is not None
        active_embedder = embedding_provider

    owns_engine = session_factory is None
    engine = create_db_engine(active_settings.database_url) if owns_engine else None
    if engine is not None:
        init_db(engine)
    active_session_factory = session_factory or create_session_factory(engine)  # type: ignore[arg-type]

    owns_vector_store = vector_store is None
    active_vector_store: VectorStore = (
        ChromaVectorStore(
            persist_directory=active_settings.chroma_persist_dir,
            collection_name=active_settings.chroma_collection_name,
        )
        if owns_vector_store
        else vector_store  # type: ignore[assignment]
    )

    owns_fetcher = fetcher is None
    active_fetcher = fetcher or PoliteHttpFetcher(
        timeout=active_settings.http_timeout_seconds,
        request_delay_seconds=active_settings.crawl_request_delay_seconds,
        max_attempts=active_settings.crawl_max_attempts,
        base_backoff_seconds=active_settings.crawl_backoff_seconds,
    )

    owns_downloader = downloader is None and not skip_images
    owns_analyzer = analyzer is None and not skip_images
    active_analyzer: VisionAnalyzer | None = analyzer
    active_downloader: ImageDownloader | None = downloader

    try:
        logger.info(
            "Starting Knowledge Brain sync (sitemap=%s, max_articles=%s, skip_images=%s)",
            resolved_sitemap_url,
            effective_crawl_limit,
            skip_images,
        )
        crawl_summary = run_scraping_pipeline(
            active_session_factory,
            sitemap_url=None if sitemap_xml is not None else resolved_sitemap_url,
            sitemap_xml=sitemap_xml,
            fetcher=active_fetcher,
            max_articles=effective_crawl_limit,
            retry_failed=retry_failed,
        )
        logger.info(
            "Crawl complete: sitemap_articles=%d enqueued=%d processed=%d completed=%d skipped_unchanged=%d failed=%d",
            crawl_summary.sitemap_article_urls,
            crawl_summary.enqueued_count,
            crawl_summary.processed_count,
            crawl_summary.completed_count,
            crawl_summary.skipped_unchanged_count,
            crawl_summary.failed_count,
        )

        image_summary: ImageProcessingSummary | None = None
        if not skip_images and (effective_image_limit is None or effective_image_limit > 0):
            if active_analyzer is None:
                active_analyzer = ClaudeVisionAnalyzer(
                    api_key=active_settings.anthropic_api_key,
                    model_name=active_settings.claude_vision_model,
                    prompt_version=active_settings.image_prompt_version,
                    max_attempts=active_settings.image_max_attempts,
                    base_backoff_seconds=active_settings.image_backoff_seconds,
                    max_bytes_override=active_settings.image_max_bytes,
                    allowed_media_types_override=active_settings.image_allowed_media_types,
                )
            if active_downloader is None:
                active_downloader = ImageDownloader(
                    timeout=active_settings.http_timeout_seconds,
                    request_delay_seconds=active_settings.image_request_delay_seconds,
                    max_attempts=active_settings.image_max_attempts,
                    base_backoff_seconds=active_settings.image_backoff_seconds,
                    max_bytes=(
                        active_settings.image_max_bytes
                        if active_settings.image_max_bytes is not None
                        else DEFAULT_MAX_IMAGE_BYTES
                    ),
                    allowed_media_types=(
                        active_settings.image_allowed_media_types
                        if active_settings.image_allowed_media_types is not None
                        else DEFAULT_ALLOWED_IMAGE_MEDIA_TYPES
                    ),
                )

            image_summary = run_image_processing_pipeline(
                active_session_factory,
                downloader=active_downloader,
                analyzer=active_analyzer,
                max_images=effective_image_limit,
                retry_failed=retry_failed,
                stale_job_timeout_seconds=active_settings.image_stale_job_timeout_seconds,
            )
            logger.info(
                "Images complete: queued=%d completed=%d cached=%d skipped=%d failed=%d",
                image_summary.total_queued,
                image_summary.completed_count,
                image_summary.reused_cached_count,
                image_summary.skipped_count,
                image_summary.failed_count,
            )

        index_limit = (
            max_articles if max_articles is not None else active_settings.index_max_articles
        )
        index_summary = run_knowledge_indexing_pipeline(
            active_session_factory,
            embedding_provider=active_embedder,
            vector_store=active_vector_store,
            max_chunk_chars=active_settings.chunk_max_chars,
            chunk_overlap_chars=active_settings.chunk_overlap_chars,
            chunker_version=active_settings.chunker_version,
            max_articles=index_limit,
            stale_job_timeout_seconds=active_settings.index_stale_job_timeout_seconds,
        )
        logger.info(
            "Indexing complete: total_articles=%d processed=%d completed=%d skipped_unchanged=%d chunks_upserted=%d failed=%d",
            index_summary.total_articles,
            index_summary.processed_count,
            index_summary.completed_count,
            index_summary.skipped_unchanged_count,
            index_summary.chunks_upserted_count,
            index_summary.failed_count,
        )

        with active_session_factory() as session:
            total_articles_in_db = int(
                session.scalar(select(func.count()).select_from(Article)) or 0
            )
            total_chunks_in_db = int(
                session.scalar(select(func.count()).select_from(KnowledgeChunkRecord)) or 0
            )

        vector_store_count = int(active_vector_store.count())

        return KnowledgeSyncSummary(
            sitemap_url=resolved_sitemap_url,
            crawl=crawl_summary,
            images=image_summary,
            indexing=index_summary,
            total_articles_in_db=total_articles_in_db,
            total_chunks_in_db=total_chunks_in_db,
            vector_store_count=vector_store_count,
        )
    finally:
        if owns_fetcher:
            active_fetcher.close()
        if owns_downloader and active_downloader is not None:
            active_downloader.close()
        if owns_vector_store and isinstance(active_vector_store, ChromaVectorStore):
            active_vector_store.close()
        if engine is not None:
            engine.dispose()
