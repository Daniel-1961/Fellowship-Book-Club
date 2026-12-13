from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    ACTIVE_LOAN_STATUSES,
    RESERVED_OR_BORROWED_STATUSES,
    Book,
    Loan,
    LoanStatus,
    User,
    Waitlist,
    utcnow,
)


@dataclass(slots=True)
class ActionResult:
    ok: bool
    message: str
    loan: Loan | None = None
    waitlist_users: list[User] | None = None


async def generate_next_loan_code(session: AsyncSession) -> str:
    result = await session.execute(select(Loan.loan_code))
    max_num = 0
    for code in result.scalars():
        if code and code.upper().startswith("LN-"):
            suffix = code[3:].strip()
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
    return f"LN-{max_num + 1:03d}"


async def get_user_active_loan(session: AsyncSession, user_id: int) -> Loan | None:
    result = await session.execute(
        select(Loan)
        .options(selectinload(Loan.book))
        .where(
            Loan.user_id == user_id,
            Loan.status.in_(ACTIVE_LOAN_STATUSES),
        )
        .order_by(Loan.requested_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_loan_detail(session: AsyncSession, loan_id: int) -> Loan | None:
    result = await session.execute(
        select(Loan)
        .options(selectinload(Loan.book), selectinload(Loan.user), selectinload(Loan.handled_by))
        .where(Loan.id == loan_id)
    )
    return result.scalar_one_or_none()


async def create_borrow_request(
    session: AsyncSession, user_id: int, book_id: int
) -> ActionResult:
    """Create a pending borrow request while enforcing the strict 1-book-per-user limit."""
    user = (
        await session.execute(select(User).where(User.id == user_id).with_for_update())
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        return ActionResult(ok=False, message="Your member profile is not active.")

    existing = await get_user_active_loan(session, user_id)
    if existing is not None:
        return ActionResult(
            ok=False,
            message=(
                f"You already have an active book entry ({existing.book.book_code}: "
                f"{existing.book.title_original}, status: {existing.status}).\n"
                "Members may only request or hold 1 book at a time."
            ),
            loan=existing,
        )

    book = (
        await session.execute(
            select(Book).where(Book.id == book_id, Book.is_active.is_(True)).with_for_update()
        )
    ).scalar_one_or_none()
    if book is None:
        return ActionResult(ok=False, message="Book not found.")

    occupied = (
        await session.scalar(
            select(func.count(Loan.id)).where(
                Loan.book_id == book_id,
                Loan.status.in_(RESERVED_OR_BORROWED_STATUSES),
            )
        )
        or 0
    )
    if book.total_copies - int(occupied) <= 0:
        return ActionResult(
            ok=False,
            message="All copies of this book are currently borrowed or reserved. You can join the waitlist instead.",
        )

    loan_code = await generate_next_loan_code(session)
    loan = Loan(
        loan_code=loan_code,
        book_id=book_id,
        user_id=user_id,
        status=LoanStatus.PENDING.value,
        requested_at=utcnow(),
    )
    session.add(loan)
    await session.commit()
    loaded = await get_loan_detail(session, loan.id)
    return ActionResult(ok=True, message="Borrow request submitted.", loan=loaded)


async def cancel_borrow_request(
    session: AsyncSession, loan_id: int, user_id: int
) -> ActionResult:
    loan = (
        await session.execute(select(Loan).where(Loan.id == loan_id).with_for_update())
    ).scalar_one_or_none()
    if loan is None or loan.user_id != user_id:
        return ActionResult(ok=False, message="Borrow request not found.")

    if loan.status not in (LoanStatus.PENDING.value, LoanStatus.APPROVED.value):
        return ActionResult(
            ok=False,
            message=f"Cannot cancel a loan in '{loan.status}' status.",
        )

    loan.status = LoanStatus.CANCELLED.value
    await session.commit()
    loaded = await get_loan_detail(session, loan.id)
    return ActionResult(ok=True, message="Your borrow request has been cancelled.", loan=loaded)


async def approve_borrow_request(
    session: AsyncSession, loan_id: int, admin_id: int
) -> ActionResult:
    loan = (
        await session.execute(select(Loan).where(Loan.id == loan_id).with_for_update())
    ).scalar_one_or_none()
    if loan is None:
        return ActionResult(ok=False, message="Borrow request not found.")
    if loan.status != LoanStatus.PENDING.value:
        loaded = await get_loan_detail(session, loan.id)
        handler = loaded.handled_by.full_name if loaded and loaded.handled_by else "another admin"
        return ActionResult(
            ok=False,
            message=f"Already {loan.status} (handled by {handler}).",
            loan=loaded,
        )

    book = (
        await session.execute(select(Book).where(Book.id == loan.book_id).with_for_update())
    ).scalar_one()
    occupied = (
        await session.scalar(
            select(func.count(Loan.id)).where(
                Loan.book_id == book.id,
                Loan.status.in_(RESERVED_OR_BORROWED_STATUSES),
            )
        )
        or 0
    )
    if book.total_copies - int(occupied) <= 0:
        return ActionResult(
            ok=False,
            message="No available copies left to approve this request.",
        )

    loan.status = LoanStatus.APPROVED.value
    loan.approved_at = utcnow()
    loan.handled_by_admin_id = admin_id
    await session.commit()
    loaded = await get_loan_detail(session, loan.id)
    return ActionResult(ok=True, message="Request approved and book reserved for pickup.", loan=loaded)


async def decline_borrow_request(
    session: AsyncSession, loan_id: int, admin_id: int, reason: str = ""
) -> ActionResult:
    loan = (
        await session.execute(select(Loan).where(Loan.id == loan_id).with_for_update())
    ).scalar_one_or_none()
    if loan is None:
        return ActionResult(ok=False, message="Borrow request not found.")
    if loan.status != LoanStatus.PENDING.value:
        loaded = await get_loan_detail(session, loan.id)
        return ActionResult(ok=False, message=f"Request is already {loan.status}.", loan=loaded)

    loan.status = LoanStatus.DECLINED.value
    loan.admin_note = reason.strip()
    loan.handled_by_admin_id = admin_id
    await session.commit()
    loaded = await get_loan_detail(session, loan.id)
    return ActionResult(ok=True, message="Borrow request declined.", loan=loaded)


async def mark_loan_picked_up(
    session: AsyncSession,
    loan_id: int,
    admin_id: int,
    loan_days: int = 30,
    condition_notes: str = "",
) -> ActionResult:
    loan = (
        await session.execute(select(Loan).where(Loan.id == loan_id).with_for_update())
    ).scalar_one_or_none()
    if loan is None:
        return ActionResult(ok=False, message="Loan record not found.")
    if loan.status != LoanStatus.APPROVED.value:
        loaded = await get_loan_detail(session, loan.id)
        return ActionResult(
            ok=False,
            message=f"Loan is in '{loan.status}' status and cannot be marked picked up.",
            loan=loaded,
        )

    now = utcnow()
    loan.status = LoanStatus.BORROWED.value
    loan.borrowed_at = now
    loan.due_at = now + timedelta(days=loan_days)
    loan.handled_by_admin_id = admin_id
    if condition_notes.strip():
        loan.condition_notes = condition_notes.strip()

    await session.commit()
    loaded = await get_loan_detail(session, loan.id)
    return ActionResult(ok=True, message="Book marked as picked up.", loan=loaded)


async def mark_loan_returned(
    session: AsyncSession,
    loan_id: int,
    admin_id: int,
    condition_notes: str = "",
) -> ActionResult:
    loan = (
        await session.execute(select(Loan).where(Loan.id == loan_id).with_for_update())
    ).scalar_one_or_none()
    if loan is None:
        return ActionResult(ok=False, message="Loan record not found.")
    if loan.status != LoanStatus.BORROWED.value:
        loaded = await get_loan_detail(session, loan.id)
        return ActionResult(
            ok=False,
            message=f"Loan is in '{loan.status}' status and cannot be marked returned.",
            loan=loaded,
        )

    now = utcnow()
    loan.status = LoanStatus.RETURNED.value
    loan.returned_at = now
    loan.handled_by_admin_id = admin_id
    if condition_notes.strip():
        existing = loan.condition_notes.strip()
        loan.condition_notes = (
            f"{existing} | Return: {condition_notes.strip()}" if existing else condition_notes.strip()
        )

    # Fetch un-notified waitlist users for this book
    wl_result = await session.execute(
        select(Waitlist)
        .options(selectinload(Waitlist.user))
        .where(Waitlist.book_id == loan.book_id, Waitlist.notified_at.is_(None))
        .order_by(Waitlist.created_at.asc())
    )
    waitlist_entries = list(wl_result.scalars().all())
    waitlist_users: list[User] = []
    for entry in waitlist_entries:
        entry.notified_at = now
        if entry.user and entry.user.is_active:
            waitlist_users.append(entry.user)

    await session.commit()
    loaded = await get_loan_detail(session, loan.id)
    return ActionResult(
        ok=True,
        message="Book marked as returned and is now available.",
        loan=loaded,
        waitlist_users=waitlist_users,
    )


async def renew_loan(
    session: AsyncSession,
    loan_id: int,
    user_id: int,
    loan_days: int = 30,
    max_renewals: int = 1,
) -> ActionResult:
    loan = (
        await session.execute(select(Loan).where(Loan.id == loan_id).with_for_update())
    ).scalar_one_or_none()
    if loan is None or loan.user_id != user_id:
        return ActionResult(ok=False, message="Loan not found.")
    if loan.status != LoanStatus.BORROWED.value:
        return ActionResult(ok=False, message="Only currently borrowed books can be renewed.")
    if loan.renewed_count >= max_renewals:
        return ActionResult(
            ok=False,
            message=f"This loan has already reached the maximum renewal limit ({max_renewals}).",
        )

    waiting_count = (
        await session.scalar(
            select(func.count(Waitlist.id)).where(
                Waitlist.book_id == loan.book_id,
                Waitlist.user_id != user_id,
                Waitlist.notified_at.is_(None),
            )
        )
        or 0
    )
    if waiting_count > 0:
        return ActionResult(
            ok=False,
            message="Another member is currently waiting for this book, so it cannot be renewed.",
        )

    base_due = loan.due_at or utcnow()
    loan.due_at = base_due + timedelta(days=loan_days)
    loan.renewed_count += 1
    loan.upcoming_reminder_sent = False
    await session.commit()
    loaded = await get_loan_detail(session, loan.id)
    return ActionResult(
        ok=True,
        message=f"Loan renewed for another {loan_days} days!",
        loan=loaded,
    )


async def toggle_waitlist(
    session: AsyncSession, book_id: int, user_id: int
) -> tuple[bool, str]:
    existing = (
        await session.execute(
            select(Waitlist).where(Waitlist.book_id == book_id, Waitlist.user_id == user_id)
        )
    ).scalar_one_or_none()

    if existing is not None:
        if existing.notified_at is None:
            await session.delete(existing)
            await session.commit()
            return False, "Removed from the waitlist for this book."
        existing.notified_at = None
        await session.commit()
        return True, "Re-added to the waitlist. We'll notify you when a copy is returned."

    session.add(Waitlist(book_id=book_id, user_id=user_id))
    await session.commit()
    return True, "Added to the waitlist! You will be notified as soon as a copy returns."


async def is_user_on_waitlist(session: AsyncSession, book_id: int, user_id: int) -> bool:
    entry = (
        await session.execute(
            select(Waitlist.id).where(
                Waitlist.book_id == book_id,
                Waitlist.user_id == user_id,
                Waitlist.notified_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    return entry is not None


async def list_loans_by_status(
    session: AsyncSession, statuses: tuple[str, ...]
) -> list[Loan]:
    result = await session.execute(
        select(Loan)
        .options(selectinload(Loan.book), selectinload(Loan.user))
        .where(Loan.status.in_(statuses))
        .order_by(Loan.due_at.asc().nulls_last(), Loan.requested_at.asc())
    )
    return list(result.scalars().all())


async def get_user_loan_history(
    session: AsyncSession, user_id: int, limit: int = 10
) -> list[Loan]:
    result = await session.execute(
        select(Loan)
        .options(selectinload(Loan.book))
        .where(Loan.user_id == user_id)
        .order_by(Loan.requested_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())
