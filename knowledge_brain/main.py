"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from knowledge_brain import __version__
from knowledge_brain.api.routes.ask import router as ask_router
from knowledge_brain.api.routes.health import router as health_router
from knowledge_brain.config import get_settings
from knowledge_brain.db.session import create_db_engine, create_session_factory, init_db
from knowledge_brain.knowledge import ChromaVectorStore
from knowledge_brain.logging_config import setup_logging


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    engine = create_db_engine(settings.database_url)
    init_db(engine)
    vector_store = ChromaVectorStore(
        persist_directory=settings.chroma_persist_dir,
        collection_name=settings.chroma_collection_name,
    )
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    app.state.vector_store = vector_store
    try:
        yield
    finally:
        vector_store.close()
        engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        lifespan=lifespan,
    )
    app.include_router(health_router)
    app.include_router(ask_router)
    return app
