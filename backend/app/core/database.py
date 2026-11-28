"""SQLAlchemy 2.0 async engine, session factory, and declarative base."""

from collections.abc import AsyncGenerator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Shared SQLAlchemy 2.0 declarative base for all MediLink models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


@lru_cache
def _cached_async_engine(
    database_url: str,
    pool_size: int,
    max_overflow: int,
    use_null_pool: bool,
) -> AsyncEngine:
    """Create and cache an AsyncEngine keyed by connection settings."""
    if use_null_pool:
        return create_async_engine(database_url, poolclass=NullPool)
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
    )


def get_async_engine(settings: Settings | None = None) -> AsyncEngine:
    """Return AsyncEngine for the active Settings."""
    resolved = settings or get_settings()
    return _cached_async_engine(
        resolved.DATABASE_URL,
        resolved.DB_POOL_SIZE,
        resolved.DB_MAX_OVERFLOW,
        resolved.APP_ENV == "test",
    )


def get_session_factory(
    settings: Settings | None = None,
) -> async_sessionmaker[AsyncSession]:
    """Return an async_sessionmaker bound to the configured AsyncEngine."""
    return async_sessionmaker(
        bind=get_async_engine(settings),
        class_=AsyncSession,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )


async def get_db(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AsyncGenerator[AsyncSession, None]:
    """Yield an async SQLAlchemy session per FastAPI request."""
    session_factory = get_session_factory(settings)
    async with session_factory() as session:
        yield session
