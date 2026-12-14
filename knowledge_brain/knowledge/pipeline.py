"""Checkpointed incremental indexing pipeline syncing SQLite articles to Chroma."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import threading

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from knowledge_brain.db.models import (
    Article,
    ArticleImageRecord,
    ArticleIndexState,
    IndexStatus,
    KnowledgeChunkRecord,
    KnowledgeIndexJob,
    KnowledgeIndexJobStatus,
    utc_now,
)
from knowledge_brain.knowledge.chunker import (
    chunk_article,
    compute_article_index_signature,
)
from knowledge_brain.knowledge.embeddings import EmbeddingError, EmbeddingProvider
from knowledge_brain.knowledge.vector_store import VectorStore, VectorStoreError

logger = logging.getLogger(__name__)

_INDEX_LOCKS_GUARD = threading.Lock()
_INDEX_LOCKS: dict[str, threading.Lock] = {}


class ConcurrentIndexError(Exception):
    """Raised when a second non-stale indexing job is already running."""


@dataclass(frozen=True, slots=True)
class KnowledgeIndexSummary:
    """Summary metrics produced by an incremental indexing run."""

    job_id: int
    status: str
    recovered_jobs_count: int
    recovered_states_count: int
    total_articles: int
    eligible_articles: int
    processed_count: int
    completed_count: int
    skipped_unchanged_count: int
    failed_count: int
    chunks_upserted_count: int
    chunks_deleted_count: int


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _get_index_lock(session_factory: sessionmaker[Session]) -> threading.Lock:
    bind = session_factory.kw.get("bind")
    key = str(getattr(bind, "url", id(session_factory)))
    with _INDEX_LOCKS_GUARD:
        lock = _INDEX_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _INDEX_LOCKS[key] = lock
        return lock


def recover_stale_index_jobs(
    session: Session,
    *,
    stale_after_seconds: float,
    now: datetime | None = None,
) -> int:
    """Mark stale 'running' KnowledgeIndexJob rows as 'failed' after shutdown."""
    running_jobs = session.scalars(
        select(KnowledgeIndexJob).where(
            KnowledgeIndexJob.status == KnowledgeIndexJobStatus.RUNNING.value
        )
    ).all()
    if not running_jobs:
        return 0

    reference = _as_utc(now) or utc_now()
    recovered = 0
    for job in running_jobs:
        last_activity = _as_utc(job.updated_at) or _as_utc(job.started_at) or reference
        age = (reference - last_activity).total_seconds()
        if stale_after_seconds <= 0 or age >= stale_after_seconds:
            job.status = KnowledgeIndexJobStatus.FAILED.value
            job.last_error = (
                "Recovered stale running knowledge index job after unexpected shutdown"
            )
            job.completed_at = reference
            job.updated_at = reference
            recovered += 1

    if recovered:
        session.commit()
        logger.warning("Recovered %d stale KnowledgeIndexJob record(s)", recovered)
    return recovered


def recover_interrupted_index_states(session: Session) -> int:
    """Reset any ArticleIndexState rows stuck in 'processing' back to 'pending'."""
    stuck_rows = session.scalars(
        select(ArticleIndexState).where(
            ArticleIndexState.status == IndexStatus.PROCESSING.value
        )
    ).all()
    if not stuck_rows:
        return 0

    now = utc_now()
    for row in stuck_rows:
        row.status = IndexStatus.PENDING.value
        row.updated_at = now

    session.commit()
    logger.warning(
        "Recovered %d interrupted article index state(s) from 'processing' to 'pending'",
        len(stuck_rows),
    )
    return len(stuck_rows)


def _load_article_with_analyses(session: Session, article_db_id: int) -> Article | None:
    stmt = (
        select(Article)
        .where(Article.id == article_db_id)
        .options(
            selectinload(Article.images).selectinload(ArticleImageRecord.analysis)
        )
    )
    return session.scalar(stmt)


def run_knowledge_indexing_pipeline(
    session_factory: sessionmaker[Session],
    *,
    embedding_provider: EmbeddingProvider,
    vector_store: VectorStore,
    max_chunk_chars: int = 1200,
    chunk_overlap_chars: int = 180,
    chunker_version: str = "v1",
    max_articles: int | None = 50,
    stale_job_timeout_seconds: float = 900.0,
) -> KnowledgeIndexSummary:
    """Incrementally chunk, embed, and upsert changed SQLite articles into Chroma."""
    if max_articles is not None and max_articles < 0:
        raise ValueError("max_articles must be non-negative")

    lock = _get_index_lock(session_factory)
    if not lock.acquire(blocking=False):
        raise ConcurrentIndexError("Another knowledge indexing job is already running.")

    embedding_model = embedding_provider.model_name

    try:
        with session_factory() as session:
            recovered_jobs_count = recover_stale_index_jobs(
                session,
                stale_after_seconds=stale_job_timeout_seconds,
            )
            active_job = session.scalar(
                select(KnowledgeIndexJob).where(
                    KnowledgeIndexJob.status == KnowledgeIndexJobStatus.RUNNING.value
                )
            )
            if active_job is not None:
                raise ConcurrentIndexError(
                    f"Knowledge index job {active_job.id} is already running."
                )

            job = KnowledgeIndexJob(
                status=KnowledgeIndexJobStatus.RUNNING.value,
                embedding_model=embedding_model,
                chunker_version=chunker_version,
                started_at=utc_now(),
                updated_at=utc_now(),
            )
            session.add(job)
            session.commit()
            job_id = job.id

        try:
            with session_factory() as session:
                recovered_states_count = recover_interrupted_index_states(session)
                articles = session.scalars(
                    select(Article)
                    .options(
                        selectinload(Article.images).selectinload(
                            ArticleImageRecord.analysis
                        )
                    )
                    .order_by(Article.id.asc())
                ).all()

                existing_states = {
                    state.article_db_id: state
                    for state in session.scalars(select(ArticleIndexState)).all()
                }

                eligible_ids: list[int] = []
                skipped_unchanged_count = 0

                for article in articles:
                    signature = compute_article_index_signature(
                        article,
                        embedding_model=embedding_model,
                        chunker_version=chunker_version,
                        max_chunk_chars=max_chunk_chars,
                        chunk_overlap_chars=chunk_overlap_chars,
                    )
                    state = existing_states.get(article.id)
                    if (
                        state is not None
                        and state.status == IndexStatus.COMPLETED.value
                        and state.index_signature_hash == signature
                    ):
                        skipped_unchanged_count += 1
                        continue

                    eligible_ids.append(article.id)

                if max_articles is not None:
                    target_ids = eligible_ids[:max_articles]
                else:
                    target_ids = eligible_ids

                job_row = session.get(KnowledgeIndexJob, job_id)
                assert job_row is not None
                job_row.total_queued = len(target_ids)
                job_row.skipped_unchanged_count = skipped_unchanged_count
                job_row.updated_at = utc_now()
                session.commit()

                total_articles = len(articles)

            processed_count = 0
            completed_count = 0
            failed_count = 0
            chunks_upserted_count = 0
            chunks_deleted_count = 0

            for article_db_id in target_ids:
                with session_factory() as session:
                    article = _load_article_with_analyses(session, article_db_id)
                    if article is None:
                        continue

                    signature = compute_article_index_signature(
                        article,
                        embedding_model=embedding_model,
                        chunker_version=chunker_version,
                        max_chunk_chars=max_chunk_chars,
                        chunk_overlap_chars=chunk_overlap_chars,
                    )
                    now = utc_now()
                    state = session.scalar(
                        select(ArticleIndexState).where(
                            ArticleIndexState.article_db_id == article_db_id
                        )
                    )
                    if state is None:
                        state = ArticleIndexState(
                            article_db_id=article_db_id,
                            article_id=article.article_id,
                            index_signature_hash=signature,
                            embedding_model=embedding_model,
                            chunker_version=chunker_version,
                            status=IndexStatus.PROCESSING.value,
                            created_at=now,
                            updated_at=now,
                        )
                        session.add(state)
                    else:
                        state.article_id = article.article_id
                        state.index_signature_hash = signature
                        state.embedding_model = embedding_model
                        state.chunker_version = chunker_version
                        state.status = IndexStatus.PROCESSING.value
                        state.last_error = None
                        state.updated_at = now
                    session.commit()

                    chunks = chunk_article(
                        article,
                        max_chunk_chars=max_chunk_chars,
                        chunk_overlap_chars=chunk_overlap_chars,
                        chunker_version=chunker_version,
                    )
                    previous_sqlite_ids = set(
                        session.scalars(
                            select(KnowledgeChunkRecord.chroma_id).where(
                                KnowledgeChunkRecord.article_db_id == article_db_id
                            )
                        ).all()
                    )

                try:
                    embeddings = (
                        embedding_provider.embed_texts([c.text for c in chunks])
                        if chunks
                        else []
                    )

                    # Idempotent upsert first, then remove stale/orphaned vector IDs
                    if chunks:
                        vector_store.upsert_chunks(chunks, embeddings)

                    new_ids = {c.chroma_id for c in chunks}
                    existing_chroma_ids = set(
                        vector_store.get_ids_for_article(article_db_id)
                    )
                    stale_ids = sorted(
                        (previous_sqlite_ids | existing_chroma_ids) - new_ids
                    )
                    if stale_ids:
                        vector_store.delete_ids(stale_ids)

                    with session_factory() as session:
                        session.execute(
                            delete(KnowledgeChunkRecord).where(
                                KnowledgeChunkRecord.article_db_id == article_db_id
                            )
                        )
                        now = utc_now()
                        for chunk in chunks:
                            session.add(
                                KnowledgeChunkRecord(
                                    chroma_id=chunk.chroma_id,
                                    article_db_id=chunk.article_db_id,
                                    article_id=chunk.article_id,
                                    chunk_index=chunk.chunk_index,
                                    chunk_kind=chunk.chunk_kind.value,
                                    section_heading=chunk.section_heading,
                                    chunk_text=chunk.text,
                                    chunk_hash=chunk.chunk_hash,
                                    embedding_model=embedding_model,
                                    chunker_version=chunker_version,
                                    image_analysis_id=chunk.image_analysis_id,
                                    created_at=now,
                                )
                            )

                        state = session.scalar(
                            select(ArticleIndexState).where(
                                ArticleIndexState.article_db_id == article_db_id
                            )
                        )
                        assert state is not None
                        state.status = IndexStatus.COMPLETED.value
                        state.chunk_count = len(chunks)
                        state.last_error = None
                        state.indexed_at = now
                        state.updated_at = now

                        processed_count += 1
                        completed_count += 1
                        chunks_upserted_count += len(chunks)
                        chunks_deleted_count += len(stale_ids)

                        job_row = session.get(KnowledgeIndexJob, job_id)
                        assert job_row is not None
                        job_row.processed_count = processed_count
                        job_row.completed_count = completed_count
                        job_row.chunks_upserted_count = chunks_upserted_count
                        job_row.chunks_deleted_count = chunks_deleted_count
                        job_row.updated_at = now
                        session.commit()

                except (EmbeddingError, VectorStoreError) as exc:
                    with session_factory() as session:
                        now = utc_now()
                        state = session.scalar(
                            select(ArticleIndexState).where(
                                ArticleIndexState.article_db_id == article_db_id
                            )
                        )
                        if state is not None:
                            state.status = IndexStatus.FAILED.value
                            state.last_error = str(exc)
                            state.updated_at = now

                        processed_count += 1
                        failed_count += 1

                        job_row = session.get(KnowledgeIndexJob, job_id)
                        assert job_row is not None
                        job_row.processed_count = processed_count
                        job_row.failed_count = failed_count
                        job_row.last_error = str(exc)
                        job_row.updated_at = now
                        session.commit()

            with session_factory() as session:
                job_row = session.get(KnowledgeIndexJob, job_id)
                assert job_row is not None
                now = utc_now()
                job_row.status = KnowledgeIndexJobStatus.COMPLETED.value
                job_row.completed_at = now
                job_row.updated_at = now
                session.commit()

            return KnowledgeIndexSummary(
                job_id=job_id,
                status=KnowledgeIndexJobStatus.COMPLETED.value,
                recovered_jobs_count=recovered_jobs_count,
                recovered_states_count=recovered_states_count,
                total_articles=total_articles,
                eligible_articles=len(eligible_ids),
                processed_count=processed_count,
                completed_count=completed_count,
                skipped_unchanged_count=skipped_unchanged_count,
                failed_count=failed_count,
                chunks_upserted_count=chunks_upserted_count,
                chunks_deleted_count=chunks_deleted_count,
            )

        except BaseException as exc:
            with session_factory() as session:
                job_row = session.get(KnowledgeIndexJob, job_id)
                if job_row is not None:
                    now = utc_now()
                    job_row.status = KnowledgeIndexJobStatus.FAILED.value
                    job_row.last_error = str(exc)
                    job_row.completed_at = now
                    job_row.updated_at = now
                    session.commit()
            raise
    finally:
        lock.release()
