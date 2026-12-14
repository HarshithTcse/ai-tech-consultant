"""Liveness and database connectivity."""

from datetime import datetime

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from knowledge_brain.api.deps import get_app_settings, get_db
from knowledge_brain.api.schemas import HealthResponse
from knowledge_brain.config import Settings
from knowledge_brain.db.models import (
    Article,
    CrawlJob,
    CrawlJobStatus,
    KnowledgeChunkRecord,
    KnowledgeIndexJob,
    KnowledgeIndexJobStatus,
)
from knowledge_brain.db.session import database_status

router = APIRouter(tags=["health"])


def _read_inventory_metrics(session: Session) -> tuple[int, int, datetime | None]:
    try:
        article_count = int(
            session.scalar(select(func.count()).select_from(Article)) or 0
        )
        chunk_count = int(
            session.scalar(select(func.count()).select_from(KnowledgeChunkRecord)) or 0
        )
        last_sync_at = session.scalar(
            select(func.max(KnowledgeIndexJob.completed_at)).where(
                KnowledgeIndexJob.status == KnowledgeIndexJobStatus.COMPLETED.value
            )
        )
        if last_sync_at is None:
            last_sync_at = session.scalar(
                select(func.max(CrawlJob.completed_at)).where(
                    CrawlJob.status == CrawlJobStatus.COMPLETED.value
                )
            )
        return article_count, chunk_count, last_sync_at
    except SQLAlchemyError:
        return 0, 0, None


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
def health(
    response: Response,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> HealthResponse:
    db_state = database_status(session)
    healthy = db_state == "ok"
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        article_count, chunk_count, last_sync_at = 0, 0, None
    else:
        article_count, chunk_count, last_sync_at = _read_inventory_metrics(session)
    return HealthResponse(
        status="ok" if healthy else "degraded",
        database=db_state,
        environment=settings.environment,
        last_sync_at=last_sync_at,
        article_count=article_count,
        chunk_count=chunk_count,
    )
