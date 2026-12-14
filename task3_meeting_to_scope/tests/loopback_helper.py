"""Test-only helper running Task 1 FastAPI over real local TCP HTTP without altering Task 1 code or DB."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import socket
import threading
import time
from typing import Iterator

import uvicorn

from knowledge_brain.answer.models import (
    AnswerConfidence,
    AnswerResult,
    Citation,
    RetrievalRelevance,
)
from knowledge_brain.api.deps import get_answer_service
from knowledge_brain.config import get_settings as get_kb_settings
from knowledge_brain.main import create_app


class _DeterministicLoopbackAnswerService:
    """In-test AnswerService returning deterministic KB citations or abstentions over real Task 1 HTTP routes."""

    def answer_question(
        self,
        question: str,
        *,
        top_k: int | None = None,
        category: str | None = None,
        folder: str | None = None,
        include_images: bool = True,
        max_distance: float | None = None,
    ) -> AnswerResult:
        _ = (top_k, category, folder, include_images, max_distance)
        lower_q = question.lower()
        if "whatsapp" in lower_q or "unindexed" in lower_q:
            return AnswerResult(
                question=question,
                answer="Insufficient verified documentation in the Knowledge Brain to answer reliably.",
                abstained=True,
                abstention_reason="No matching KB chunks within distance threshold.",
                answer_confidence=AnswerConfidence.NONE,
                retrieval_relevance=RetrievalRelevance(
                    best_distance=None,
                    retrieved_chunks=0,
                    retrieval_ms=5.0,
                    embedding_model="text-embedding-3-small",
                ),
                citations=(),
                model_name="claude-haiku-4-5",
                generation_ms=12.0,
            )

        if "15-day" in lower_q or "split" in lower_q or "offline" in lower_q:
            return AnswerResult(
                question=question,
                answer=(
                    "Brilliant Directories supports partial billing rules via webhooks and custom "
                    "configuration extensions rather than native field-level rules."
                ),
                abstained=False,
                abstention_reason=None,
                answer_confidence=AnswerConfidence.MEDIUM,
                retrieval_relevance=RetrievalRelevance(
                    best_distance=0.34,
                    retrieved_chunks=2,
                    retrieval_ms=8.0,
                    embedding_model="text-embedding-3-small",
                ),
                citations=(
                    Citation(
                        article_id="kb-custom-02",
                        title="Webhooks and Custom Workflows",
                        section_heading="Automation",
                        source_url="https://bootstrap.brilliantdirectories.com/support/webhooks",
                        chunk_kind="guide",
                        distance=0.34,
                    ),
                ),
                model_name="claude-haiku-4-5",
                generation_ms=25.0,
            )

        return AnswerResult(
            question=question,
            answer="Brilliant Directories natively includes the Featured Members homepage widget.",
            abstained=False,
            abstention_reason=None,
            answer_confidence=AnswerConfidence.HIGH,
            retrieval_relevance=RetrievalRelevance(
                best_distance=0.19,
                retrieved_chunks=2,
                retrieval_ms=6.5,
                embedding_model="text-embedding-3-small",
            ),
            citations=(
                Citation(
                    article_id="kb-feat-01",
                    title="Featured Members Homepage Widget",
                    section_heading="Design Settings",
                    source_url="https://bootstrap.brilliantdirectories.com/support/featured-members",
                    chunk_kind="guide",
                    distance=0.19,
                ),
            ),
            model_name="claude-haiku-4-5",
            generation_ms=22.0,
        )


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def run_isolated_task1_loopback(tmp_path: Path) -> Iterator[str]:
    """Start Task 1 FastAPI over real localhost TCP using isolated temp SQLite/Chroma paths."""
    prev_db = os.environ.get("KB_DATABASE_URL")
    prev_chroma = os.environ.get("KB_CHROMA_PERSIST_DIR")
    os.environ["KB_DATABASE_URL"] = f"sqlite:///{(tmp_path / 'loopback_kb.db').as_posix()}"
    os.environ["KB_CHROMA_PERSIST_DIR"] = str(tmp_path / "loopback_chroma")
    get_kb_settings.cache_clear()

    app = create_app()
    app.dependency_overrides[get_answer_service] = lambda: _DeterministicLoopbackAnswerService()

    port = _find_free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.monotonic() + 10.0
    while not server.started:
        if time.monotonic() > deadline:
            server.should_exit = True
            raise RuntimeError("Timed out starting Task 1 loopback server.")
        time.sleep(0.05)

    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
        app.dependency_overrides.clear()
        if prev_db is None:
            os.environ.pop("KB_DATABASE_URL", None)
        else:
            os.environ["KB_DATABASE_URL"] = prev_db
        if prev_chroma is None:
            os.environ.pop("KB_CHROMA_PERSIST_DIR", None)
        else:
            os.environ["KB_CHROMA_PERSIST_DIR"] = prev_chroma
        get_kb_settings.cache_clear()
