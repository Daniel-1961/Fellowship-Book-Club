from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User, UserRole


async def get_user_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    return result.scalar_one_or_none()


async def register_or_update_user(
    session: AsyncSession,
    telegram_id: int,
    full_name: str,
    username: str | None,
    phone: str,
    bootstrap_admin_ids: set[int],
) -> User:
    """Register a member immediately (no admin approval required)."""
    user = await get_user_by_telegram_id(session, telegram_id)
    is_bootstrap_admin = telegram_id in bootstrap_admin_ids

    if user is None:
        role = UserRole.ADMIN.value if is_bootstrap_admin else UserRole.MEMBER.value
        user = User(
            telegram_id=telegram_id,
            full_name=full_name.strip(),
            username=username,
            phone=phone.strip(),
            role=role,
            is_active=True,
        )
        session.add(user)
    else:
        user.full_name = full_name.strip()
        user.username = username
        user.phone = phone.strip()
        user.is_active = True
        if is_bootstrap_admin:
            user.role = UserRole.ADMIN.value

    await session.commit()
    await session.refresh(user)
    return user


async def sync_bootstrap_admins(session: AsyncSession, bootstrap_admin_ids: set[int]) -> None:
    if not bootstrap_admin_ids:
        return
    result = await session.execute(
        select(User).where(User.telegram_id.in_(bootstrap_admin_ids))
    )
    changed = False
    for user in result.scalars():
        if user.role != UserRole.ADMIN.value:
            user.role = UserRole.ADMIN.value
            changed = True
    if changed:
        await session.commit()


async def get_all_admins(session: AsyncSession) -> list[User]:
    result = await session.execute(
        select(User)
        .where(User.role == UserRole.ADMIN.value, User.is_active.is_(True))
        .order_by(User.id.asc())
    )
    return list(result.scalars().all())


async def list_members(
    session: AsyncSession, offset: int = 0, limit: int = 10
) -> tuple[list[User], int]:
    total = await session.scalar(select(func.count(User.id)).where(User.is_active.is_(True))) or 0
    result = await session.execute(
        select(User)
        .where(User.is_active.is_(True))
        .order_by(User.role.asc(), User.full_name.asc())
        .offset(offset)
        .limit(limit)
    )
    return list(result.scalars().all()), int(total)


async def set_user_role(
    session: AsyncSession,
    target_user_id: int,
    new_role: UserRole,
    bootstrap_admin_ids: set[int],
) -> tuple[bool, str, User | None]:
    user = await session.get(User, target_user_id)
    if user is None:
        return False, "Member not found.", None

    if new_role == UserRole.MEMBER:
        if user.telegram_id in bootstrap_admin_ids:
            return False, "Cannot demote a primary admin configured in ADMIN_IDS.", user
        admin_count = (
            await session.scalar(
                select(func.count(User.id)).where(
                    User.role == UserRole.ADMIN.value, User.is_active.is_(True)
                )
            )
            or 0
        )
        if user.role == UserRole.ADMIN.value and admin_count <= 1:
            return False, "Cannot remove the last remaining admin.", user

    user.role = new_role.value
    await session.commit()
    await session.refresh(user)
    return True, f"Updated {user.full_name} to {new_role.value}.", user
