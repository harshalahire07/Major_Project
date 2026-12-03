from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.health import router as health_router
from app.api.v1.documents import router as documents_router
from app.api.v1.queries import router as queries_router
from app.api.v1.evaluation import router as evaluation_router
from app.core.config import settings
from app.core.logging import setup_logging
from app.core.model_registry import ModelRegistry

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan manager.
    Pre-warms models in background during startup and safely cleans up on shutdown.
    """
    import asyncio
    logger.info("Application starting up: scheduling background model pre-warming...")
    asyncio.create_task(asyncio.to_thread(ModelRegistry.initialize))
    
    # Ensure database schema is initialized (auto-creates tables for SQLite or PG)
    try:
        from app.core.database import get_engine, Base
        import app.models.document  # noqa: F401
        import app.models.query  # noqa: F401
        engine = get_engine()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("Database schema verified and ready.")
    except Exception as e:
        logger.warning("Could not auto-create database schema: %s", e)
    
    yield
    
    logger.info("Application shutting down: cleaning up resources...")
    try:
        ModelRegistry.shutdown()
    except Exception as e:
        logger.error("Error during model registry shutdown: %s", e)


def create_app() -> FastAPI:
    setup_logging()

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/docs" if settings.app_debug else None,
        redoc_url="/redoc" if settings.app_debug else None,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router, prefix="/api")
    application.include_router(health_router, prefix="/api/v1")
    application.include_router(documents_router, prefix="/api/v1")
    application.include_router(queries_router, prefix="/api/v1/queries", tags=["Queries"])
    application.include_router(evaluation_router, prefix="/api/v1")

    return application


app = create_app()
