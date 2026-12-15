from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Dispatcher
from aiogram.types import TelegramObject
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.handlers import admin, bs_resources, catalog, contribute, my_books, start
from app.config import Settings
from app.db.fsm_storage import PostgresFSMStorage


class DependencyMiddleware(BaseMiddleware):
    """Injects an async SQLAlchemy session and Settings into every handler call."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        data["settings"] = self._settings
        async with self._session_factory() as session:
            data["session"] = session
            return await handler(event, data)


def create_dispatcher(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> Dispatcher:
    storage = PostgresFSMStorage(session_factory=session_factory)
    dp = Dispatcher(storage=storage)

    dep_mw = DependencyMiddleware(session_factory=session_factory, settings=settings)
    dp.update.outer_middleware(dep_mw)

    dp.include_router(start.router)
    dp.include_router(admin.router)
    dp.include_router(bs_resources.router)
    dp.include_router(contribute.router)
    dp.include_router(my_books.router)
    dp.include_router(catalog.router)
    return dp
