"""Offline tests for Stage 6 chunking, embeddings, Chroma indexing, and retrieval."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import threading
from types import SimpleNamespace
from typing import Any

import chromadb
import httpx2
import openai
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from knowledge_brain.config import Settings
from knowledge_brain.db import (
    Article,
    ArticleImageRecord,
    ArticleIndexState,
    ImageAnalysis,
    ImageProcessingStatus,
    IndexStatus,
    KnowledgeChunkRecord,
    KnowledgeIndexJob,
    KnowledgeIndexJobStatus,
    create_db_engine,
    create_session_factory,
    init_db,
)
from knowledge_brain.knowledge import (
    ChromaVectorStore,
    ChunkKind,
    ConcurrentIndexError,
    DeterministicHashEmbeddingProvider,
    EmbeddingConfigurationError,
    KnowledgeRetriever,
    OpenAIEmbeddingProvider,
    chunk_article,
    run_knowledge_indexing_pipeline,
)

ARTICLE_1_URL = (
    "https://support.brilliantdirectories.com/support/solutions/articles/"
    "5000558401-how-to-import-categories-via-csv-file"
)
ARTICLE_2_URL = (
    "https://support.brilliantdirectories.com/support/solutions/articles/"
    "5000558357-can-i-send-a-mass-email-campaign-using-brilliant-directories-"
)


def _make_session_factory(
    tmp_path: Path, name: str = "stage6.db"
) -> sessionmaker[Session]:
    db_path = tmp_path / name
    engine = create_db_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    return create_session_factory(engine)


class _CountingEmbedder:
    """Wraps DeterministicHashEmbeddingProvider and records calls/texts."""

    def __init__(self, model_name: str = "text-embedding-3-small") -> None:
        self._inner = DeterministicHashEmbeddingProvider(
            model_name=model_name, dimensions=128
        )
        self.model_name = model_name
        self.dimensions: int | None = 128
        self.calls: list[list[str]] = []

    def embed_texts(self, texts: list[str] | tuple[str, ...]) -> list[list[float]]:
        batch = list(texts)
        self.calls.append(batch)
        return self._inner.embed_texts(batch)


class _FakeOpenAIEmbeddingsClient:
    """Offline mock for openai.OpenAI().embeddings.create."""

    def __init__(self, handler: Any) -> None:
        self.calls: list[dict[str, Any]] = []
        self._handler = handler
        self.embeddings = self

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._handler(kwargs)


def test_chunking_preserves_sections_overlap_and_citations(tmp_path: Path) -> None:
    session_factory = _make_session_factory(tmp_path)
    long_para_1 = " ".join(f"alpha{i}" for i in range(45))
    long_para_2 = " ".join(f"beta{i}" for i in range(45))

    with session_factory() as session:
        article = Article(
            article_id="5000558401",
            url=ARTICLE_1_URL,
            canonical_url=ARTICLE_1_URL,
            title="How To Import Categories Via CSV File",
            category="Section: My Members",
            folder="Member Categories",
            breadcrumbs_json=[
                {"label": "Solution home"},
                {"label": "Section: My Members"},
                {"label": "Member Categories"},
            ],
            sections_json=[
                {
                    "heading": "Step 1: Prepare CSV",
                    "blocks": [
                        {"kind": "paragraph", "text": long_para_1},
                        {"kind": "paragraph", "text": long_para_2},
                    ],
                },
                {
                    "heading": "Step 2: Upload CSV",
                    "blocks": [
                        {
                            "kind": "list",
                            "ordered": True,
                            "items": ["Open Members", "Click Import Categories"],
                        }
                    ],
                },
            ],
            content_hash="hash-v1",
        )
        session.add(article)
        session.commit()
        session.refresh(article)

        chunks = chunk_article(
            article,
            max_chunk_chars=360,
            chunk_overlap_chars=60,
            chunker_version="v1",
        )

    step1_chunks = [c for c in chunks if c.section_heading == "Step 1: Prepare CSV"]
    step2_chunks = [c for c in chunks if c.section_heading == "Step 2: Upload CSV"]

    assert len(step1_chunks) >= 2
    assert len(step2_chunks) == 1
    assert "1. Open Members" in step2_chunks[0].raw_text

    # Overlap check: trailing words of chunk 0 appear at start of chunk 1 raw_text
    tail_token = step1_chunks[0].raw_text.split()[-1]
    assert step1_chunks[1].raw_text.startswith(tail_token) or tail_token in step1_chunks[1].raw_text[:80]

    # Deterministic IDs and full citation metadata
    for idx, chunk in enumerate(chunks):
        assert chunk.chunk_index == idx
        assert chunk.chroma_id == f"art:1:v:v1:text:{idx:04d}"
        meta = chunk.to_chroma_metadata()
        assert meta["article_id"] == "5000558401"
        assert meta["canonical_url"] == ARTICLE_1_URL
        assert meta["category"] == "Section: My Members"
        assert meta["folder"] == "Member Categories"
        assert meta["breadcrumbs_text"] == "Solution home > Section: My Members > Member Categories"


def test_chunking_includes_completed_image_analyses(tmp_path: Path) -> None:
    session_factory = _make_session_factory(tmp_path)
    with session_factory() as session:
        analysis = ImageAnalysis(
            image_sha256="sha-1",
            media_type="image/png",
            byte_size=123,
            description="Admin panel showing the Export Members CSV button.",
            extracted_instructions_json=["Navigate to My Members", "Click Export Members CSV"],
            ui_elements_json=["Export Members CSV button", "Filter dropdown"],
            visible_text="Export Members CSV",
            model_name="claude-haiku-4-5",
            prompt_version="v1",
        )
        session.add(analysis)
        session.flush()

        article = Article(
            article_id="5000558401",
            url=ARTICLE_1_URL,
            canonical_url=ARTICLE_1_URL,
            title="Import Categories",
            category="Section: My Members",
            folder="Member Categories",
            sections_json=[
                {
                    "heading": "Step 1",
                    "blocks": [{"kind": "paragraph", "text": "Open the admin panel."}],
                }
            ],
            content_hash="hash-img",
        )
        article.images.append(
            ArticleImageRecord(
                article_id="5000558401",
                article_url=ARTICLE_1_URL,
                src="https://cdn.example.com/export.png",
                alt="Export modal",
                position=0,
                section_heading="Step 1",
                status=ImageProcessingStatus.COMPLETED.value,
                analysis_id=analysis.id,
            )
        )
        article.images.append(
            ArticleImageRecord(
                article_id="5000558401",
                article_url=ARTICLE_1_URL,
                src="https://cdn.example.com/pending.png",
                position=1,
                section_heading="Step 1",
                status=ImageProcessingStatus.PENDING.value,
            )
        )
        session.add(article)
        session.commit()
        session.refresh(article)

        chunks = chunk_article(article)

    text_chunks = [c for c in chunks if c.chunk_kind == ChunkKind.TEXT]
    image_chunks = [c for c in chunks if c.chunk_kind == ChunkKind.IMAGE]
    assert len(text_chunks) == 1
    assert len(image_chunks) == 1

    img_chunk = image_chunks[0]
    assert "Export Members CSV button" in img_chunk.text
    assert "Click Export Members CSV" in img_chunk.text
    assert img_chunk.image_analysis_id == analysis.id
    assert img_chunk.image_src == "https://cdn.example.com/export.png"
    assert img_chunk.section_heading == "Step 1"


def test_openai_embedding_provider_batches_retries_and_masks_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(openai_api_key="sk-openai-secret-9999")  # type: ignore[arg-type]
    assert "sk-openai-secret-9999" not in repr(settings)
    assert "sk-openai-secret-9999" not in str(settings)

    monkeypatch.delenv("KB_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    unconfigured = OpenAIEmbeddingProvider()
    with pytest.raises(EmbeddingConfigurationError):
        unconfigured.embed_texts(["hello"])

    sleeps: list[float] = []
    call_count = {"n": 0}

    def fake_create(kwargs: dict[str, Any]) -> Any:
        call_count["n"] += 1
        if call_count["n"] == 1:
            req = httpx2.Request("POST", "https://api.openai.com/v1/embeddings")
            resp = httpx2.Response(429, request=req, headers={"retry-after": "2"})
            raise openai.RateLimitError(
                "rate limit",
                response=resp,  # type: ignore[arg-type]
                body=None,
            )
        batch = kwargs["input"]
        # Return items out of order to verify index-based ordering
        return SimpleNamespace(
            data=[
                SimpleNamespace(index=i, embedding=[float(i + 1), 0.5])
                for i in reversed(range(len(batch)))
            ]
        )

    fake_client = _FakeOpenAIEmbeddingsClient(fake_create)
    provider = OpenAIEmbeddingProvider(
        model_name="text-embedding-3-small",
        dimensions=2,
        batch_size=2,
        max_attempts=3,
        client=fake_client,
        sleep_fn=sleeps.append,
    )
    vectors = provider.embed_texts(["one", "two", "three"])

    assert sleeps == [2.0]
    assert len(vectors) == 3
    assert vectors == [[1.0, 0.5], [2.0, 0.5], [1.0, 0.5]]
    assert fake_client.calls[0]["model"] == "text-embedding-3-small"
    assert fake_client.calls[0]["dimensions"] == 2


def test_incremental_indexing_reindexes_on_content_image_model_or_chunker_change(
    tmp_path: Path,
) -> None:
    session_factory = _make_session_factory(tmp_path)
    with session_factory() as session:
        a1 = Article(
            article_id="1001",
            url=ARTICLE_1_URL,
            canonical_url=ARTICLE_1_URL,
            title="Article One",
            category="Cat A",
            folder="Fold A",
            sections_json=[
                {"heading": "Part 1", "blocks": [{"kind": "paragraph", "text": "Alpha " * 80}]},
                {"heading": "Part 2", "blocks": [{"kind": "paragraph", "text": "Beta " * 80}]},
            ],
            content_hash="a1-hash-1",
        )
        a2 = Article(
            article_id="1002",
            url=ARTICLE_2_URL,
            canonical_url=ARTICLE_2_URL,
            title="Article Two",
            category="Cat B",
            folder="Fold B",
            sections_json=[
                {"heading": "Overview", "blocks": [{"kind": "paragraph", "text": "Mass email overview."}]},
            ],
            content_hash="a2-hash-1",
        )
        a2.images.append(
            ArticleImageRecord(
                article_id="1002",
                article_url=ARTICLE_2_URL,
                src="https://cdn.example.com/email.png",
                position=0,
                section_heading="Overview",
                status=ImageProcessingStatus.PENDING.value,
            )
        )
        session.add_all([a1, a2])
        session.commit()

    embedder = _CountingEmbedder("text-embedding-3-small")
    chroma_client = chromadb.EphemeralClient()
    with ChromaVectorStore(client=chroma_client, collection_name="test_inc") as store:
        # Run 1: indexes both
        s1 = run_knowledge_indexing_pipeline(
            session_factory,
            embedding_provider=embedder,
            vector_store=store,
            max_chunk_chars=300,
            chunk_overlap_chars=40,
            chunker_version="v1",
        )
        assert s1.completed_count == 2
        assert s1.skipped_unchanged_count == 0
        initial_count = store.count()
        assert initial_count >= 3

        # Run 2: unchanged -> skips both with 0 embedding calls
        embedder.calls.clear()
        s2 = run_knowledge_indexing_pipeline(
            session_factory,
            embedding_provider=embedder,
            vector_store=store,
            max_chunk_chars=300,
            chunk_overlap_chars=40,
            chunker_version="v1",
        )
        assert s2.skipped_unchanged_count == 2
        assert s2.completed_count == 0
        assert embedder.calls == []

        # Shrink Article 1 so old chunks must be deleted from Chroma
        with session_factory() as session:
            art1 = session.scalar(select(Article).where(Article.article_id == "1001"))
            assert art1 is not None
            art1.sections_json = [
                {"heading": "Short", "blocks": [{"kind": "paragraph", "text": "Short updated text."}]}
            ]
            art1.content_hash = "a1-hash-2"
            session.commit()

        s3 = run_knowledge_indexing_pipeline(
            session_factory,
            embedding_provider=embedder,
            vector_store=store,
            max_chunk_chars=300,
            chunk_overlap_chars=40,
            chunker_version="v1",
        )
        assert s3.completed_count == 1
        assert s3.skipped_unchanged_count == 1
        assert s3.chunks_deleted_count >= 1
        assert store.get_ids_for_article(1) == ["art:1:v:v1:text:0000"]

        # Complete image analysis on Article 2 -> triggers re-index of Article 2 only
        with session_factory() as session:
            analysis = ImageAnalysis(
                image_sha256="sha-email",
                media_type="image/png",
                byte_size=50,
                description="Email campaign dashboard screenshot",
                extracted_instructions_json=["Open Emails"],
                ui_elements_json=["Send Newsletter button"],
                visible_text="Send Newsletter",
                model_name="claude-haiku-4-5",
                prompt_version="v1",
            )
            session.add(analysis)
            session.flush()
            img_rec = session.scalar(
                select(ArticleImageRecord).where(ArticleImageRecord.article_id == "1002")
            )
            assert img_rec is not None
            img_rec.status = ImageProcessingStatus.COMPLETED.value
            img_rec.analysis_id = analysis.id
            session.commit()

        s4 = run_knowledge_indexing_pipeline(
            session_factory,
            embedding_provider=embedder,
            vector_store=store,
            max_chunk_chars=300,
            chunk_overlap_chars=40,
            chunker_version="v1",
        )
        assert s4.completed_count == 1
        assert s4.skipped_unchanged_count == 1
        assert len(store.get_ids_for_article(2)) == 2

        # Changing embedding model or chunker version triggers full re-index and cleans old vectors
        new_embedder = _CountingEmbedder("text-embedding-3-large")
        s5 = run_knowledge_indexing_pipeline(
            session_factory,
            embedding_provider=new_embedder,
            vector_store=store,
            max_chunk_chars=300,
            chunk_overlap_chars=40,
            chunker_version="v2",
        )
        assert s5.completed_count == 2
        assert s5.chunks_deleted_count == 3
        assert store.get_ids_for_article(1) == ["art:1:v:v2:text:0000"]


def test_crash_recovery_prevents_duplicate_or_orphaned_vectors_and_guards_concurrency(
    tmp_path: Path,
) -> None:
    session_factory = _make_session_factory(tmp_path)
    with session_factory() as session:
        a1 = Article(
            article_id="1001",
            url=ARTICLE_1_URL,
            canonical_url=ARTICLE_1_URL,
            title="Article One",
            sections_json=[
                {"heading": "H1", "blocks": [{"kind": "paragraph", "text": "Content one."}]}
            ],
            content_hash="h1",
        )
        a2 = Article(
            article_id="1002",
            url=ARTICLE_2_URL,
            canonical_url=ARTICLE_2_URL,
            title="Article Two",
            sections_json=[
                {"heading": "H2", "blocks": [{"kind": "paragraph", "text": "Content two."}]}
            ],
            content_hash="h2",
        )
        session.add_all([a1, a2])
        session.commit()

    embedder = _CountingEmbedder()
    chroma_client = chromadb.EphemeralClient()
    with ChromaVectorStore(client=chroma_client, collection_name="test_crash") as store:
        # Simulate crash between Chroma write and SQLite commit on Article 1:
        # 1) Orphaned vector exists in Chroma for article_db_id=1
        # 2) ArticleIndexState for article_db_id=1 is left in 'processing'
        # 3) Stale KnowledgeIndexJob is left in 'running'
        store._collection.upsert(
            ids=["art:1:v:v1:text:9999"],
            embeddings=embedder.embed_texts(["stale orphaned text"]),
            documents=["stale orphaned text"],
            metadatas=[{"article_db_id": 1, "chunk_index": 9999}],
        )
        with session_factory() as session:
            stale_time = datetime.now(timezone.utc) - timedelta(hours=1)
            session.add(
                KnowledgeIndexJob(
                    status=KnowledgeIndexJobStatus.RUNNING.value,
                    embedding_model=embedder.model_name,
                    chunker_version="v1",
                    started_at=stale_time,
                    updated_at=stale_time,
                )
            )
            session.add(
                ArticleIndexState(
                    article_db_id=1,
                    article_id="1001",
                    index_signature_hash="outdated",
                    embedding_model=embedder.model_name,
                    chunker_version="v1",
                    status=IndexStatus.PROCESSING.value,
                )
            )
            session.commit()

        # max_articles=1 processes recovered article 1 only
        s1 = run_knowledge_indexing_pipeline(
            session_factory,
            embedding_provider=embedder,
            vector_store=store,
            max_articles=1,
            stale_job_timeout_seconds=300.0,
        )
        assert s1.recovered_jobs_count == 1
        assert s1.recovered_states_count == 1
        assert s1.processed_count == 1
        assert s1.completed_count == 1
        assert store.get_ids_for_article(1) == ["art:1:v:v1:text:0000"]

        # Process remaining article 2
        s2 = run_knowledge_indexing_pipeline(
            session_factory,
            embedding_provider=embedder,
            vector_store=store,
            max_articles=10,
        )
        assert s2.completed_count == 1
        assert s2.skipped_unchanged_count == 1
        assert store.count() == 2

        with session_factory() as session:
            sqlite_chunks = session.scalars(select(KnowledgeChunkRecord)).all()
            assert {c.chroma_id for c in sqlite_chunks} == {
                "art:1:v:v1:text:0000",
                "art:2:v:v1:text:0000",
            }

        # Fresh running KnowledgeIndexJob blocks concurrent run
        with session_factory() as session:
            now = datetime.now(timezone.utc)
            session.add(
                KnowledgeIndexJob(
                    status=KnowledgeIndexJobStatus.RUNNING.value,
                    embedding_model=embedder.model_name,
                    chunker_version="v1",
                    started_at=now,
                    updated_at=now,
                )
            )
            session.commit()

        with pytest.raises(ConcurrentIndexError, match="already running"):
            run_knowledge_indexing_pipeline(
                session_factory,
                embedding_provider=embedder,
                vector_store=store,
                stale_job_timeout_seconds=900.0,
            )


def test_retriever_ranks_filters_and_preserves_citations(tmp_path: Path) -> None:
    session_factory = _make_session_factory(tmp_path)
    with session_factory() as session:
        analysis = ImageAnalysis(
            image_sha256="sha-export",
            media_type="image/png",
            byte_size=100,
            description="Members directory screen showing Export Members CSV button.",
            extracted_instructions_json=["Click Export Members CSV button"],
            ui_elements_json=["Export Members CSV button"],
            visible_text="Export Members CSV",
            model_name="claude-haiku-4-5",
            prompt_version="v1",
        )
        session.add(analysis)
        session.flush()

        a1 = Article(
            article_id="5000558401",
            url=ARTICLE_1_URL,
            canonical_url=ARTICLE_1_URL,
            title="Import and Export Member Categories CSV",
            category="Section: My Members",
            folder="Member Categories",
            breadcrumbs_json=[
                {"label": "Solution home"},
                {"label": "Section: My Members"},
                {"label": "Member Categories"},
            ],
            sections_json=[
                {
                    "heading": "CSV Import Steps",
                    "blocks": [
                        {
                            "kind": "paragraph",
                            "text": "Prepare your member categories CSV template with top-level and sub-level columns.",
                        }
                    ],
                }
            ],
            content_hash="h-csv",
        )
        a1.images.append(
            ArticleImageRecord(
                article_id="5000558401",
                article_url=ARTICLE_1_URL,
                src="https://cdn.example.com/export-btn.png",
                alt="Export CSV screen",
                position=0,
                section_heading="CSV Import Steps",
                status=ImageProcessingStatus.COMPLETED.value,
                analysis_id=analysis.id,
            )
        )
        a2 = Article(
            article_id="5000558357",
            url=ARTICLE_2_URL,
            canonical_url=ARTICLE_2_URL,
            title="Can I Send A Mass Email Campaign?",
            category="Section: Emails",
            folder="Email FAQ",
            breadcrumbs_json=[
                {"label": "Solution home"},
                {"label": "Section: Emails"},
                {"label": "Email FAQ"},
            ],
            sections_json=[
                {
                    "heading": "Newsletter Deliverability",
                    "blocks": [
                        {
                            "kind": "paragraph",
                            "text": "Send monthly newsletters only to opted-in active members to avoid spam blacklisting.",
                        }
                    ],
                }
            ],
            content_hash="h-email",
        )
        session.add_all([a1, a2])
        session.commit()

    embedder = DeterministicHashEmbeddingProvider()
    chroma_dir = tmp_path / "chroma_db"
    with ChromaVectorStore(
        persist_directory=chroma_dir,
        collection_name="test_retrieval",
    ) as store:
        run_knowledge_indexing_pipeline(
            session_factory,
            embedding_provider=embedder,
            vector_store=store,
        )
        retriever = KnowledgeRetriever(embedding_provider=embedder, vector_store=store)

        email_res = retriever.retrieve("newsletter spam blacklisting opted-in members", top_k=3)
        assert email_res.retrieval_ms >= 0.0
        assert len(email_res.hits) >= 1
        top_hit = email_res.hits[0]
        assert top_hit.article_id == "5000558357"
        assert top_hit.canonical_url == ARTICLE_2_URL
        assert top_hit.section_heading == "Newsletter Deliverability"
        assert top_hit.category == "Section: Emails"

        # Image knowledge retrieval
        img_res = retriever.retrieve("Export Members CSV button", top_k=3)
        assert any(
            h.chunk_kind == ChunkKind.IMAGE.value
            and h.image_analysis_id is not None
            and h.image_src == "https://cdn.example.com/export-btn.png"
            for h in img_res.hits
        )

        # Metadata filtering
        filtered = retriever.retrieve(
            "newsletter",
            top_k=5,
            category="Section: My Members",
            include_images=False,
        )
        assert all(h.category == "Section: My Members" for h in filtered.hits)
        assert all(h.chunk_kind == ChunkKind.TEXT.value for h in filtered.hits)

        # Distance cutoff enables abstention on unrelated queries
        strict = retriever.retrieve("unrelated quantum rocket fuel", top_k=3, max_distance=0.05)
        assert strict.hits == ()
