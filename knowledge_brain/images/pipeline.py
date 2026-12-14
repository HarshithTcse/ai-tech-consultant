"""Checkpointed Stage 5 pipeline orchestrating image download, Vision, and storage."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import threading

from sqlalchemy.orm import Session, sessionmaker

from knowledge_brain.db.models import ImageJob, ImageJobStatus, utc_now
from knowledge_brain.images.downloader import (
    ImageDownloader,
    ImageDownloadError,
    UnsupportedImageError,
)
from knowledge_brain.images.repository import (
    claim_image_for_processing,
    find_cached_analysis,
    get_active_image_job,
    get_or_create_image_analysis,
    list_pending_image_ids,
    mark_image_completed,
    mark_image_failed,
    mark_image_skipped,
    recover_interrupted_image_records,
    recover_stale_image_jobs,
)
from knowledge_brain.images.vision import (
    ClaudeVisionAnalyzer,
    VisionAnalysisError,
    VisionAnalyzer,
    VisionConfigurationError,
)

logger = logging.getLogger(__name__)

_IMAGE_LOCKS_GUARD = threading.Lock()
_IMAGE_LOCKS: dict[str, threading.Lock] = {}


class ConcurrentImageProcessingError(Exception):
    """Raised when a second non-stale image-processing job is already active."""


@dataclass(frozen=True, slots=True)
class ImageProcessingSummary:
    """Summary metrics produced by an image-processing pipeline run."""

    job_id: int
    status: str
    recovered_jobs_count: int
    recovered_images_count: int
    total_queued: int
    processed_count: int
    completed_count: int
    reused_cached_count: int
    skipped_count: int
    failed_count: int


def _get_image_lock(session_factory: sessionmaker[Session]) -> threading.Lock:
    bind = session_factory.kw.get("bind")
    key = str(getattr(bind, "url", id(session_factory)))
    with _IMAGE_LOCKS_GUARD:
        lock = _IMAGE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _IMAGE_LOCKS[key] = lock
        return lock


def run_image_processing_pipeline(
    session_factory: sessionmaker[Session],
    *,
    downloader: ImageDownloader | None = None,
    analyzer: VisionAnalyzer | None = None,
    max_images: int | None = 10,
    article_id: str | None = None,
    retry_failed: bool = False,
    stale_job_timeout_seconds: float = 900.0,
) -> ImageProcessingSummary:
    """Download and analyze queued article screenshots with per-image checkpoints."""
    if max_images is not None and max_images < 0:
        raise ValueError("max_images must be non-negative")

    lock = _get_image_lock(session_factory)
    if not lock.acquire(blocking=False):
        raise ConcurrentImageProcessingError(
            "Another image-processing job is already running."
        )

    owns_analyzer = analyzer is None
    active_analyzer: VisionAnalyzer = analyzer or ClaudeVisionAnalyzer()

    owns_downloader = downloader is None
    active_downloader = downloader or ImageDownloader(
        max_bytes=active_analyzer.limits.max_bytes,
        allowed_media_types=active_analyzer.limits.supported_media_types,
    )

    try:
        with session_factory() as session:
            recovered_jobs_count = recover_stale_image_jobs(
                session,
                stale_after_seconds=stale_job_timeout_seconds,
            )
            active_job = get_active_image_job(session)
            if active_job is not None:
                raise ConcurrentImageProcessingError(
                    f"Image job {active_job.id} is already running."
                )

            job = ImageJob(
                status=ImageJobStatus.RUNNING.value,
                model_name=active_analyzer.model_name,
                prompt_version=active_analyzer.prompt_version,
                started_at=utc_now(),
                updated_at=utc_now(),
            )
            session.add(job)
            session.commit()
            job_id = job.id

        try:
            with session_factory() as session:
                recovered_images_count = recover_interrupted_image_records(session)
                pending_ids = list_pending_image_ids(
                    session,
                    limit=max_images,
                    article_id=article_id,
                    retry_failed=retry_failed,
                )
                job_row = session.get(ImageJob, job_id)
                assert job_row is not None
                job_row.total_queued = len(pending_ids)
                job_row.updated_at = utc_now()
                session.commit()

            processed_count = 0
            completed_count = 0
            reused_cached_count = 0
            skipped_count = 0
            failed_count = 0

            for image_record_id in pending_ids:
                with session_factory() as session:
                    claimed = claim_image_for_processing(
                        session,
                        image_record_id,
                        retry_failed=retry_failed,
                    )
                    if claimed is None:
                        continue
                    record, context = claimed
                    image_url = record.src

                downloaded = None
                try:
                    downloaded = active_downloader.download(image_url)

                    with session_factory() as session:
                        cached = find_cached_analysis(
                            session,
                            image_sha256=downloaded.sha256,
                            model_name=active_analyzer.model_name,
                            prompt_version=active_analyzer.prompt_version,
                        )

                    if cached is not None:
                        with session_factory() as session:
                            mark_image_completed(
                                session,
                                image_record_id=image_record_id,
                                downloaded=downloaded,
                                analysis_id=cached.id,
                                attempts_added=downloaded.attempts,
                            )
                            processed_count += 1
                            completed_count += 1
                            reused_cached_count += 1

                            job_row = session.get(ImageJob, job_id)
                            assert job_row is not None
                            now = utc_now()
                            job_row.processed_count = processed_count
                            job_row.completed_count = completed_count
                            job_row.reused_cached_count = reused_cached_count
                            job_row.updated_at = now
                            session.commit()
                        continue

                    vision_result = active_analyzer.analyze(downloaded, context)

                    with session_factory() as session:
                        analysis = get_or_create_image_analysis(
                            session,
                            downloaded=downloaded,
                            vision_result=vision_result,
                        )
                        mark_image_completed(
                            session,
                            image_record_id=image_record_id,
                            downloaded=downloaded,
                            analysis_id=analysis.id,
                            attempts_added=downloaded.attempts + vision_result.attempts,
                        )
                        processed_count += 1
                        completed_count += 1

                        job_row = session.get(ImageJob, job_id)
                        assert job_row is not None
                        now = utc_now()
                        job_row.processed_count = processed_count
                        job_row.completed_count = completed_count
                        job_row.updated_at = now
                        session.commit()

                except UnsupportedImageError as exc:
                    with session_factory() as session:
                        mark_image_skipped(
                            session,
                            image_record_id=image_record_id,
                            reason=str(exc),
                            attempts_added=exc.attempts,
                        )
                        processed_count += 1
                        skipped_count += 1

                        job_row = session.get(ImageJob, job_id)
                        assert job_row is not None
                        now = utc_now()
                        job_row.processed_count = processed_count
                        job_row.skipped_count = skipped_count
                        job_row.updated_at = now
                        session.commit()

                except (ImageDownloadError, VisionAnalysisError) as exc:
                    attempts_added = (
                        (downloaded.attempts if downloaded is not None else 0)
                        + exc.attempts
                    )
                    with session_factory() as session:
                        mark_image_failed(
                            session,
                            image_record_id=image_record_id,
                            error_message=str(exc),
                            attempts_added=attempts_added,
                            downloaded=downloaded,
                        )
                        processed_count += 1
                        failed_count += 1

                        job_row = session.get(ImageJob, job_id)
                        assert job_row is not None
                        now = utc_now()
                        job_row.processed_count = processed_count
                        job_row.failed_count = failed_count
                        job_row.last_error = str(exc)
                        job_row.updated_at = now
                        session.commit()

                except VisionConfigurationError:
                    with session_factory() as session:
                        recover_interrupted_image_records(session)
                    raise

            with session_factory() as session:
                job_row = session.get(ImageJob, job_id)
                assert job_row is not None
                now = utc_now()
                job_row.status = ImageJobStatus.COMPLETED.value
                job_row.completed_at = now
                job_row.updated_at = now
                session.commit()

            return ImageProcessingSummary(
                job_id=job_id,
                status=ImageJobStatus.COMPLETED.value,
                recovered_jobs_count=recovered_jobs_count,
                recovered_images_count=recovered_images_count,
                total_queued=len(pending_ids),
                processed_count=processed_count,
                completed_count=completed_count,
                reused_cached_count=reused_cached_count,
                skipped_count=skipped_count,
                failed_count=failed_count,
            )

        except BaseException as exc:
            with session_factory() as session:
                job_row = session.get(ImageJob, job_id)
                if job_row is not None:
                    now = utc_now()
                    job_row.status = ImageJobStatus.FAILED.value
                    job_row.last_error = str(exc)
                    job_row.completed_at = now
                    job_row.updated_at = now
                    session.commit()
            raise
    finally:
        if owns_downloader:
            active_downloader.close()
        if owns_analyzer:
            pass
        lock.release()
