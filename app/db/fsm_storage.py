from __future__ import annotations

from typing import Any

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import BotFSMState


class PostgresFSMStorage(BaseStorage):
    """Persists aiogram FSM state & form data in PostgreSQL across Render restarts."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    @staticmethod
    def _build_key(key: StorageKey) -> str:
        return (
            f"{key.bot_id}:{key.chat_id}:{key.user_id}:"
            f"{key.thread_id or 0}:{key.business_connection_id or ''}:{key.destiny}"
        )

    @staticmethod
    def _normalize_state(state: StateType) -> str | None:
        if state is None:
            return None
        if isinstance(state, State):
            return state.state
        return str(state)

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        str_key = self._build_key(key)
        state_str = self._normalize_state(state)
        async with self._session_factory() as session:
            row = await session.get(BotFSMState, str_key)
            if row is None:
                if state_str is None:
                    return
                row = BotFSMState(key=str_key, state=state_str, data={})
                session.add(row)
            else:
                row.state = state_str
                if row.state is None and not row.data:
                    await session.delete(row)
            await session.commit()

    async def get_state(self, key: StorageKey) -> str | None:
        str_key = self._build_key(key)
        async with self._session_factory() as session:
            result = await session.execute(
                select(BotFSMState.state).where(BotFSMState.key == str_key)
            )
            return result.scalar_one_or_none()

    async def set_data(self, key: StorageKey, data: dict[str, Any]) -> None:
        str_key = self._build_key(key)
        clean_data = dict(data) if data else {}
        async with self._session_factory() as session:
            row = await session.get(BotFSMState, str_key)
            if row is None:
                if not clean_data:
                    return
                row = BotFSMState(key=str_key, state=None, data=clean_data)
                session.add(row)
            else:
                row.data = clean_data
                if row.state is None and not row.data:
                    await session.delete(row)
            await session.commit()

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        str_key = self._build_key(key)
        async with self._session_factory() as session:
            result = await session.execute(
                select(BotFSMState.data).where(BotFSMState.key == str_key)
            )
            data = result.scalar_one_or_none()
            return dict(data) if data else {}

    async def close(self) -> None:
        return None
