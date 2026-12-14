"""Database persistence, caching, and checkpoint/stale-job recovery for Stage 5 images."""

from __future__ import annotations

from datetime import datetime, timezone
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from knowledge_brain.db.models import (
    Article,
    ArticleImageRecord,
    ImageAnalysis,
    ImageJob,
    ImageJobStatus,
    ImageProcessingStatus,
    utc_now,
)
from knowledge_brain.images.downloader import DownloadedImage
from knowledge_brain.images.vision import ImageContext, VisionAnalysisResult

logger = logging.getLogger(__name__)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def recover_stale_image_jobs(
    session: Session,
    *,
    stale_after_seconds: float,
    now: datetime | None = None,
) -> int:
    """Mark stale 'running' ImageJob rows as 'failed' so crashes do not lock future runs."""
    running_jobs = session.scalars(
        select(ImageJob).where(ImageJob.status == ImageJobStatus.RUNNING.value)
    ).all()
    if not running_jobs:
        return 0

    reference = _as_utc(now) or utc_now()
    recovered = 0

    for job in running_jobs:
        last_activity = _as_utc(job.updated_at) or _as_utc(job.started_at) or reference
        age_seconds = (reference - last_activity).total_seconds()
        if stale_after_seconds <= 0 or age_seconds >= stale_after_seconds:
            job.status = ImageJobStatus.FAILED.value
            job.last_error = (
                "Recovered stale running image job after unexpected shutdown"
            )
            job.completed_at = reference
            job.updated_at = reference
            recovered += 1

    if recovered:
        session.commit()
        logger.warning("Recovered %d stale running ImageJob record(s)", recovered)

    return recovered


def get_active_image_job(session: Session) -> ImageJob | None:
    """Return any ImageJob currently in 'running' status."""
    return session.scalar(
        select(ImageJob).where(ImageJob.status == ImageJobStatus.RUNNING.value)
    )


def recover_interrupted_image_records(session: Session) -> int:
    """Reset any ArticleImageRecord rows left in 'processing' back to 'pending'."""
    stuck_rows = session.scalars(
        select(ArticleImageRecord).where(
            ArticleImageRecord.status == ImageProcessingStatus.PROCESSING.value
        )
    ).all()
    if not stuck_rows:
        return 0

    now = utc_now()
    for row in stuck_rows:
        row.status = ImageProcessingStatus.PENDING.value
        row.updated_at = now

    session.commit()
    logger.warning(
        "Recovered %d interrupted image record(s) from 'processing' back to 'pending'",
        len(stuck_rows),
    )
    return len(stuck_rows)


def list_pending_image_ids(
    session: Session,
    *,
    limit: int | None = None,
    article_id: str | None = None,
    retry_failed: bool = False,
) -> list[int]:
    """Select ArticleImageRecord IDs eligible for processing."""
    eligible_statuses = [ImageProcessingStatus.PENDING.value]
    if retry_failed:
        eligible_statuses.append(ImageProcessingStatus.FAILED.value)

    stmt = (
        select(ArticleImageRecord.id)
        .where(ArticleImageRecord.status.in_(eligible_statuses))
        .order_by(ArticleImageRecord.id.asc())
    )
    if article_id is not None:
        stmt = stmt.where(ArticleImageRecord.article_id == article_id)
    if limit is not None:
        stmt = stmt.limit(limit)

    return list(session.scalars(stmt).all())


def claim_image_for_processing(
    session: Session,
    image_record_id: int,
    *,
    retry_failed: bool = False,
) -> tuple[ArticleImageRecord, ImageContext] | None:
    """Mark one eligible image record as 'processing' and load its article context."""
    record = session.get(ArticleImageRecord, image_record_id)
    if record is None:
        return None

    allowed = {ImageProcessingStatus.PENDING.value}
    if retry_failed:
        allowed.add(ImageProcessingStatus.FAILED.value)
    if record.status not in allowed:
        return None

    article = session.get(Article, record.article_db_id)
    record.status = ImageProcessingStatus.PROCESSING.value
    record.updated_at = utc_now()
    session.commit()

    context = ImageContext(
        article_id=record.article_id or (article.article_id if article else None),
        article_title=article.title if article else None,
        article_url=record.article_url or (article.canonical_url if article else None),
        section_heading=record.section_heading,
        alt_text=record.alt,
    )
    return record, context


def find_cached_analysis(
    session: Session,
    *,
    image_sha256: str,
    model_name: str,
    prompt_version: str,
) -> ImageAnalysis | None:
    """Find an existing ImageAnalysis matching bytes hash, model, and prompt version."""
    return session.scalar(
        select(ImageAnalysis).where(
            ImageAnalysis.image_sha256 == image_sha256,
            ImageAnalysis.model_name == model_name,
            ImageAnalysis.prompt_version == prompt_version,
        )
    )


def get_or_create_image_analysis(
    session: Session,
    *,
    downloaded: DownloadedImage,
    vision_result: VisionAnalysisResult,
) -> ImageAnalysis:
    """Persist a VisionAnalysisResult in image_analyses or return existing match."""
    existing = find_cached_analysis(
        session,
        image_sha256=downloaded.sha256,
        model_name=vision_result.model_name,
        prompt_version=vision_result.prompt_version,
    )
    if existing is not None:
        return existing

    analysis = ImageAnalysis(
        image_sha256=downloaded.sha256,
        media_type=downloaded.media_type,
        byte_size=downloaded.byte_size,
        description=vision_result.description,
        extracted_instructions_json=list(vision_result.extracted_instructions),
        ui_elements_json=list(vision_result.ui_elements),
        visible_text=vision_result.visible_text,
        model_name=vision_result.model_name,
        prompt_version=vision_result.prompt_version,
        input_tokens=vision_result.input_tokens,
        output_tokens=vision_result.output_tokens,
        created_at=utc_now(),
    )
    session.add(analysis)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        existing = find_cached_analysis(
            session,
            image_sha256=downloaded.sha256,
            model_name=vision_result.model_name,
            prompt_version=vision_result.prompt_version,
        )
        if existing is None:
            raise
        return existing
    return analysis


def mark_image_completed(
    session: Session,
    *,
    image_record_id: int,
    downloaded: DownloadedImage,
    analysis_id: int,
    attempts_added: int,
) -> None:
    """Link an ArticleImageRecord to its ImageAnalysis and mark it completed."""
    record = session.get(ArticleImageRecord, image_record_id)
    if record is None:
        return
    now = utc_now()
    record.analysis_id = analysis_id
    record.status = ImageProcessingStatus.COMPLETED.value
    record.attempt_count += attempts_added
    record.last_error = None
    record.image_sha256 = downloaded.sha256
    record.media_type = downloaded.media_type
    record.byte_size = downloaded.byte_size
    record.processed_at = now
    record.updated_at = now


def mark_image_skipped(
    session: Session,
    *,
    image_record_id: int,
    reason: str,
    attempts_added: int,
) -> None:
    """Mark an unsupported or invalid image record as skipped."""
    record = session.get(ArticleImageRecord, image_record_id)
    if record is None:
        return
    now = utc_now()
    record.status = ImageProcessingStatus.SKIPPED.value
    record.attempt_count += attempts_added
    record.last_error = reason
    record.processed_at = now
    record.updated_at = now


def mark_image_failed(
    session: Session,
    *,
    image_record_id: int,
    error_message: str,
    attempts_added: int,
    downloaded: DownloadedImage | None = None,
) -> None:
    """Record a download or Vision failure on an ArticleImageRecord."""
    record = session.get(ArticleImageRecord, image_record_id)
    if record is None:
        return
    now = utc_now()
    record.status = ImageProcessingStatus.FAILED.value
    record.attempt_count += attempts_added
    record.last_error = error_message
    if downloaded is not None:
        record.image_sha256 = downloaded.sha256
        record.media_type = downloaded.media_type
        record.byte_size = downloaded.byte_size
    record.updated_at = now
