"""Application settings loaded from the environment."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def default_database_url() -> str:
    """SQLite file under the project data directory, independent of the working directory."""
    database_path = (PROJECT_ROOT / "data" / "knowledge_brain.db").resolve()
    return f"sqlite:///{database_path.as_posix()}"


def default_chroma_dir() -> Path:
    """Persistent Chroma directory under the project data directory."""
    return (PROJECT_ROOT / "data" / "chroma").resolve()


class Settings(BaseSettings):
    """Runtime configuration. Environment variables use the KB_ prefix."""

    model_config = SettingsConfigDict(
        env_prefix="KB_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Knowledge Brain"
    environment: str = "local"
    log_level: str = "INFO"
    database_url: str = Field(default_factory=default_database_url)
    sitemap_url: str = "https://support.brilliantdirectories.com/support/sitemap.xml"
    http_timeout_seconds: float = 30.0
    crawl_request_delay_seconds: float = 1.0
    crawl_max_attempts: int = 3
    crawl_backoff_seconds: float = 1.0
    crawl_max_articles: int | None = None

    # Stage 5: image download and Claude Vision analysis settings
    anthropic_api_key: SecretStr | None = None
    claude_vision_model: str = "claude-haiku-4-5"
    image_request_delay_seconds: float = 1.0
    image_max_bytes: int | None = None
    image_allowed_media_types: tuple[str, ...] | None = None
    image_max_attempts: int = 3
    image_backoff_seconds: float = 1.0
    image_max_count: int | None = 10
    image_prompt_version: str = "v1"
    image_stale_job_timeout_seconds: float = 900.0

    # Stage 6: knowledge chunking, embeddings, and Chroma retrieval settings
    openai_api_key: SecretStr | None = None
    openai_embedding_model: str = "text-embedding-3-small"
    openai_embedding_dimensions: int | None = None
    embedding_batch_size: int = 32
    embedding_max_attempts: int = 3
    embedding_backoff_seconds: float = 1.0
    chroma_persist_dir: Path = Field(default_factory=default_chroma_dir)
    chroma_collection_name: str = "knowledge_brain"
    chunk_max_chars: int = 1200
    chunk_overlap_chars: int = 180
    chunker_version: str = "v1"
    index_max_articles: int | None = 50
    index_stale_job_timeout_seconds: float = 900.0

    # Stage 7: Claude answer generation and retrieval-grounded QA settings
    claude_answer_model: str = "claude-sonnet-4-6"
    answer_max_tokens: int = 1000
    answer_max_attempts: int = 3
    answer_backoff_seconds: float = 1.0
    answer_top_k: int = 5
    answer_max_distance: float | None = 0.75


@lru_cache
def get_settings() -> Settings:
    return Settings()
