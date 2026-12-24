from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings
from app.db.models import Base


def create_engine_and_sessionmaker() -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    settings = get_settings()
    db_url, connect_args = settings.build_async_db_config()
    # Fail fast instead of hanging forever on a dead/suspended connection.
    connect_args.setdefault("timeout", 10)  # connect timeout (seconds)
    connect_args.setdefault("command_timeout", 30)  # per-query timeout (seconds)
    engine = create_async_engine(
        db_url,
        echo=False,
        pool_pre_ping=True,
        pool_recycle=300,  # replace connections older than 5 minutes
        pool_timeout=30,  # max wait for a free pooled connection
        connect_args=connect_args,
    )
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    return engine, session_factory


async def init_db(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
