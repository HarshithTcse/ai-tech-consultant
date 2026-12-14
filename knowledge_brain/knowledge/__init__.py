"""Stage 6 chunking, embeddings, Chroma vector persistence, and retrieval."""

from knowledge_brain.knowledge.chunker import (
    ChunkKind,
    KnowledgeChunk,
    chunk_article,
    compute_article_index_signature,
    split_units_with_overlap,
)
from knowledge_brain.knowledge.embeddings import (
    DEFAULT_OPENAI_EMBEDDING_MODEL,
    DeterministicHashEmbeddingProvider,
    EmbeddingConfigurationError,
    EmbeddingError,
    EmbeddingProvider,
    OpenAIEmbeddingProvider,
)
from knowledge_brain.knowledge.pipeline import (
    ConcurrentIndexError,
    KnowledgeIndexSummary,
    recover_interrupted_index_states,
    recover_stale_index_jobs,
    run_knowledge_indexing_pipeline,
)
from knowledge_brain.knowledge.retriever import (
    KnowledgeRetriever,
    RetrievalResult,
    RetrievedChunk,
)
from knowledge_brain.knowledge.vector_store import (
    ChromaVectorStore,
    VectorSearchHit,
    VectorStore,
    VectorStoreError,
    build_chroma_where,
)

__all__ = [
    "ChromaVectorStore",
    "ChunkKind",
    "ConcurrentIndexError",
    "DEFAULT_OPENAI_EMBEDDING_MODEL",
    "DeterministicHashEmbeddingProvider",
    "EmbeddingConfigurationError",
    "EmbeddingError",
    "EmbeddingProvider",
    "KnowledgeChunk",
    "KnowledgeIndexSummary",
    "KnowledgeRetriever",
    "OpenAIEmbeddingProvider",
    "RetrievalResult",
    "RetrievedChunk",
    "VectorSearchHit",
    "VectorStore",
    "VectorStoreError",
    "build_chroma_where",
    "chunk_article",
    "compute_article_index_signature",
    "recover_interrupted_index_states",
    "recover_stale_index_jobs",
    "run_knowledge_indexing_pipeline",
    "split_units_with_overlap",
]
