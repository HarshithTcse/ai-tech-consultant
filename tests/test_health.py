"""Health endpoint tests. These hit a temporary SQLite file, not the live help center."""

from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from knowledge_brain.api.deps import get_db


class _BrokenSession:
    """Minimal SQLAlchemy Session stub that fails connectivity checks."""

    def execute(self, *_args: object, **_kwargs: object) -> None:
        raise SQLAlchemyError("simulated database failure")


def test_health_reports_database_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["environment"] == "test"
    assert body["last_sync_at"] is None


def test_health_reports_degraded_with_503_when_database_unavailable(
    client: TestClient,
) -> None:
    def _override_get_db() -> Generator[_BrokenSession, None, None]:
        yield _BrokenSession()

    client.app.dependency_overrides[get_db] = _override_get_db  # type: ignore[attr-defined]
    try:
        response = client.get("/health")
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"] == "unavailable"
    assert body["environment"] == "test"
    assert body["last_sync_at"] is None
