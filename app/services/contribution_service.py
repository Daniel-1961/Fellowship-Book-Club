from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Book, Contribution, ContributionStatus, OwnershipType, utcnow
from app.services.catalog_service import generate_next_book_code


@dataclass(slots=True)
class ContributionResult:
    ok: bool
    message: str
    contribution: Contribution | None = None
    created_book: Book | None = None


async def get_contribution_detail(
    session: AsyncSession, contribution_id: int
) -> Contribution | None:
    result = await session.execute(
        select(Contribution)
        .options(
            selectinload(Contribution.contributor),
            selectinload(Contribution.created_book),
        )
        .where(Contribution.id == contribution_id)
    )
    return result.scalar_one_or_none()


async def create_contribution(
    session: AsyncSession,
    contributor_id: int,
    title_original: str,
    title_english: str,
    author: str,
    language: str,
    category: str,
    ownership_type: OwnershipType,
    condition: str,
    cover_file_id: str | None = None,
    note: str = "",
) -> Contribution:
    contribution = Contribution(
        contributor_id=contributor_id,
        title_original=title_original.strip(),
        title_english=title_english.strip(),
        author=author.strip(),
        language=language.strip(),
        category=category.strip(),
        ownership_type=ownership_type.value,
        condition=condition.strip(),
        cover_file_id=cover_file_id,
        note=note.strip(),
        status=ContributionStatus.PENDING.value,
    )
    session.add(contribution)
    await session.commit()
    loaded = await get_contribution_detail(session, contribution.id)
    return loaded or contribution


async def approve_contribution(
    session: AsyncSession, contribution_id: int, admin_id: int
) -> ContributionResult:
    contrib = (
        await session.execute(
            select(Contribution).where(Contribution.id == contribution_id).with_for_update()
        )
    ).scalar_one_or_none()
    if contrib is None:
        return ContributionResult(ok=False, message="Contribution not found.")
    if contrib.status != ContributionStatus.PENDING.value:
        loaded = await get_contribution_detail(session, contrib.id)
        return ContributionResult(
            ok=False,
            message=f"Contribution is already '{contrib.status}'.",
            contribution=loaded,
        )

    contrib.status = ContributionStatus.APPROVED.value
    contrib.handled_by_admin_id = admin_id
    contrib.updated_at = utcnow()
    await session.commit()
    loaded = await get_contribution_detail(session, contrib.id)
    return ContributionResult(
        ok=True,
        message="Contribution approved! Waiting for physical handover.",
        contribution=loaded,
    )


async def mark_contribution_received(
    session: AsyncSession, contribution_id: int, admin_id: int
) -> ContributionResult:
    contrib = (
        await session.execute(
            select(Contribution).where(Contribution.id == contribution_id).with_for_update()
        )
    ).scalar_one_or_none()
    if contrib is None:
        return ContributionResult(ok=False, message="Contribution not found.")
    if contrib.status not in (
        ContributionStatus.PENDING.value,
        ContributionStatus.APPROVED.value,
    ):
        loaded = await get_contribution_detail(session, contrib.id)
        return ContributionResult(
            ok=False,
            message=f"Contribution is already '{contrib.status}'.",
            contribution=loaded,
            created_book=loaded.created_book if loaded else None,
        )

    book_code = await generate_next_book_code(session)
    book = Book(
        book_code=book_code,
        title_original=contrib.title_original,
        title_english=contrib.title_english,
        author=contrib.author,
        language=contrib.language,
        category=contrib.category,
        edition_notes=f"Condition: {contrib.condition}" + (f" | {contrib.note}" if contrib.note else ""),
        total_copies=1,
        cover_file_id=contrib.cover_file_id,
        donor_user_id=contrib.contributor_id,
        ownership_type=contrib.ownership_type,
        is_active=True,
    )
    session.add(book)
    await session.flush()

    contrib.status = ContributionStatus.RECEIVED.value
    contrib.created_book_id = book.id
    contrib.handled_by_admin_id = admin_id
    contrib.updated_at = utcnow()

    await session.commit()
    loaded = await get_contribution_detail(session, contrib.id)
    return ContributionResult(
        ok=True,
        message=f"Book received and added to catalog as {book.book_code}!",
        contribution=loaded,
        created_book=book,
    )


async def decline_contribution(
    session: AsyncSession, contribution_id: int, admin_id: int, reason: str = ""
) -> ContributionResult:
    contrib = (
        await session.execute(
            select(Contribution).where(Contribution.id == contribution_id).with_for_update()
        )
    ).scalar_one_or_none()
    if contrib is None:
        return ContributionResult(ok=False, message="Contribution not found.")
    if contrib.status not in (
        ContributionStatus.PENDING.value,
        ContributionStatus.APPROVED.value,
    ):
        loaded = await get_contribution_detail(session, contrib.id)
        return ContributionResult(
            ok=False,
            message=f"Contribution is already '{contrib.status}'.",
            contribution=loaded,
        )

    contrib.status = ContributionStatus.DECLINED.value
    contrib.handled_by_admin_id = admin_id
    contrib.admin_note = reason.strip()
    contrib.updated_at = utcnow()
    await session.commit()
    loaded = await get_contribution_detail(session, contrib.id)
    return ContributionResult(ok=True, message="Contribution declined.", contribution=loaded)


async def list_open_contributions(session: AsyncSession) -> list[Contribution]:
    result = await session.execute(
        select(Contribution)
        .options(selectinload(Contribution.contributor))
        .where(
            Contribution.status.in_(
                (ContributionStatus.PENDING.value, ContributionStatus.APPROVED.value)
            )
        )
        .order_by(Contribution.created_at.asc())
    )
    return list(result.scalars().all())


async def list_user_contributions(
    session: AsyncSession, user_id: int
) -> list[Contribution]:
    result = await session.execute(
        select(Contribution)
        .options(selectinload(Contribution.created_book))
        .where(Contribution.contributor_id == user_id)
        .order_by(Contribution.created_at.desc())
    )
    return list(result.scalars().all())
