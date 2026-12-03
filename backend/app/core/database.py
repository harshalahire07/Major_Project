import logging
import socket
from pathlib import Path
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

logger = logging.getLogger(__name__)

# Lazy initialization — engine is created on first use, not at import time.
# If PostgreSQL is not reachable, gracefully falls back to local SQLite so
# the application functions out-of-the-box without requiring a running PostgreSQL service.
_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _is_pg_reachable(host: str, port: int) -> bool:
    """Quick probe to test if PostgreSQL server is actively listening."""
    try:
        sock = socket.create_connection((host, port), timeout=0.6)
        sock.close()
        return True
    except OSError:
        return False


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        db_url = settings.database_url
        if db_url.startswith("postgresql"):
            if not _is_pg_reachable(settings.database_host, settings.database_port):
                data_dir = Path("data")
                data_dir.mkdir(parents=True, exist_ok=True)
                sqlite_path = (data_dir / "veridoc.db").resolve()
                sqlite_url = f"sqlite+aiosqlite:///{sqlite_path.as_posix()}"
                logger.warning(
                    "PostgreSQL is not reachable at %s:%s. Gracefully falling back to local SQLite: %s",
                    settings.database_host, settings.database_port, sqlite_path
                )
                _engine = create_async_engine(
                    sqlite_url,
                    echo=settings.app_debug,
                )
                return _engine

        _engine = create_async_engine(
            db_url,
            echo=settings.app_debug,
            pool_pre_ping=True,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _session_factory


class Base(DeclarativeBase):
    pass


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
