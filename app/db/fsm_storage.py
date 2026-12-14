from __future__ import annotations

from typing import Any

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import BotFSMState


class PostgresFSMStorage(BaseStorage):
    """Write-through cached FSM storage backed by PostgreSQL.

    Reads hit RAM after the first lookup per user; idle state clears skip DB writes.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._cache: dict[str, tuple[str | None, dict[str, Any]]] = {}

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

    async def _load(self, str_key: str) -> tuple[str | None, dict[str, Any]]:
        cached = self._cache.get(str_key)
        if cached is not None:
            return cached[0], dict(cached[1])

        async with self._session_factory() as session:
            row = await session.execute(
                select(BotFSMState.state, BotFSMState.data).where(BotFSMState.key == str_key)
            )
            found = row.first()
            if found is None:
                entry: tuple[str | None, dict[str, Any]] = (None, {})
            else:
                entry = (found[0], dict(found[1]) if found[1] else {})
        self._cache[str_key] = entry
        return entry[0], dict(entry[1])

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        str_key = self._build_key(key)
        state_str = self._normalize_state(state)
        cur_state, cur_data = await self._load(str_key)
        if cur_state == state_str:
            return

        self._cache[str_key] = (state_str, cur_data)
        async with self._session_factory() as session:
            row = await session.get(BotFSMState, str_key)
            if row is None:
                if state_str is None:
                    return
                session.add(BotFSMState(key=str_key, state=state_str, data=cur_data))
            else:
                row.state = state_str
                if row.state is None and not row.data:
                    await session.delete(row)
            await session.commit()

    async def get_state(self, key: StorageKey) -> str | None:
        state_str, _ = await self._load(self._build_key(key))
        return state_str

    async def set_data(self, key: StorageKey, data: dict[str, Any]) -> None:
        str_key = self._build_key(key)
        clean_data = dict(data) if data else {}
        cur_state, cur_data = await self._load(str_key)
        if cur_data == clean_data:
            return

        self._cache[str_key] = (cur_state, clean_data)
        async with self._session_factory() as session:
            row = await session.get(BotFSMState, str_key)
            if row is None:
                if not clean_data:
                    return
                session.add(BotFSMState(key=str_key, state=cur_state, data=clean_data))
            else:
                row.data = clean_data
                if row.state is None and not row.data:
                    await session.delete(row)
            await session.commit()

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        _, data = await self._load(self._build_key(key))
        return data

    async def close(self) -> None:
        self._cache.clear()
