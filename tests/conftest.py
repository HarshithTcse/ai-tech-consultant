"""Test fixtures for the Stage 1 API."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from knowledge_brain.config import get_settings


@pytest.fixture(autouse=True)
def clear_settings_cache() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    database_path = tmp_path / "health.db"
    chroma_path = tmp_path / "chroma"
    monkeypatch.setenv("KB_DATABASE_URL", f"sqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("KB_CHROMA_PERSIST_DIR", chroma_path.as_posix())
    monkeypatch.setenv("KB_ENVIRONMENT", "test")
    monkeypatch.setenv("KB_LOG_LEVEL", "WARNING")
    get_settings.cache_clear()

    from knowledge_brain.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
