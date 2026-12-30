from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Dispatcher, F
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.types import TelegramObject, Update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.handlers import (
    admin,
    bs_capture,
    bs_resources,
    catalog,
    contribute,
    my_books,
    start,
)
from app.bot.keyboards import (
    BTN_ADMIN,
    BTN_BROWSE,
    BTN_BROWSE_AUTHOR,
    BTN_BROWSE_CAT,
    BTN_BS_RESOURCES,
    BTN_CONTRIBUTE,
    BTN_MY_BOOKS,
    BTN_RULES,
    BTN_SEARCH,
)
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


logger = logging.getLogger(__name__)

_MENU_TEXTS = {
    BTN_ADMIN,
    BTN_BROWSE,
    BTN_BROWSE_AUTHOR,
    BTN_BROWSE_CAT,
    BTN_BS_RESOURCES,
    BTN_CONTRIBUTE,
    BTN_MY_BOOKS,
    BTN_RULES,
    BTN_SEARCH,
}
_CLEANUP_COMMANDS = {"/menu", "/admin", "/cancel"}


class CleanupMiddleware(BaseMiddleware):
    """Deletes the user's own menu-button taps and menu commands after they are handled.

    Free-text input (search terms, form answers) and /start are never deleted.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        result = await handler(event, data)
        message = event.message if isinstance(event, Update) else None
        if (
            message is None
            or result is UNHANDLED
            or not message.text
            or message.chat.type != "private"
        ):
            return result
        text = message.text.strip()
        command = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
        if text in _MENU_TEXTS or command in _CLEANUP_COMMANDS:
            try:
                await message.delete()
            except Exception as exc:  # too old, no rights, already deleted
                logger.debug("Could not delete user message: %s", exc)
        return result


def create_dispatcher(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> Dispatcher:
    storage = PostgresFSMStorage(session_factory=session_factory)
    dp = Dispatcher(storage=storage)

    dep_mw = DependencyMiddleware(session_factory=session_factory, settings=settings)
    dp.update.outer_middleware(dep_mw)
    dp.update.outer_middleware(CleanupMiddleware())

    for router in (
        start.router,
        admin.router,
        bs_resources.router,
        contribute.router,
        my_books.router,
        catalog.router,
    ):
        router.message.filter(F.chat.type == "private")
        router.callback_query.filter(F.message.chat.type == "private")
        dp.include_router(router)
    dp.include_router(bs_capture.router)
    return dp
