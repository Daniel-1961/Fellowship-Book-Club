from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    RESERVED_OR_BORROWED_STATUSES,
    Book,
    Loan,
    LoanStatus,
    OwnershipType,
)


@dataclass(slots=True)
class BookAvailability:
    book: Book
    occupied_copies: int

    @property
    def available_copies(self) -> int:
        return max(0, self.book.total_copies - self.occupied_copies)

    @property
    def is_available(self) -> bool:
        return self.available_copies > 0


@dataclass(slots=True)
class InventorySummary:
    total_unique_books: int
    total_physical_copies: int
    amharic_books: int
    english_books: int
    bilingual_books: int
    available_copies: int
    borrowed_copies: int
    reserved_copies: int
    pending_requests: int


async def generate_next_book_code(session: AsyncSession) -> str:
    result = await session.execute(select(Book.book_code))
    max_num = 0
    for code in result.scalars():
        if code and code.upper().startswith("BK-"):
            suffix = code[3:].strip()
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
    return f"BK-{max_num + 1:03d}"


async def list_books(
    session: AsyncSession,
    language_filter: str | None = None,
    available_only: bool = False,
    search: str | None = None,
    offset: int = 0,
    limit: int = 8,
) -> tuple[list[BookAvailability], int]:
    occupied_subq = (
        select(
            Loan.book_id,
            func.count(Loan.id).label("occupied"),
        )
        .where(Loan.status.in_(RESERVED_OR_BORROWED_STATUSES))
        .group_by(Loan.book_id)
        .subquery()
    )

    occupied_col = func.coalesce(occupied_subq.c.occupied, 0)
    stmt = (
        select(Book, occupied_col.label("occupied"))
        .outerjoin(occupied_subq, Book.id == occupied_subq.c.book_id)
        .where(Book.is_active.is_(True))
    )

    if language_filter == "Amharic":
        stmt = stmt.where(Book.language == "Amharic")
    elif language_filter == "English":
        stmt = stmt.where(Book.language == "English")
    elif language_filter == "Bilingual":
        stmt = stmt.where(Book.language.ilike("%/%"))

    if available_only:
        stmt = stmt.where(Book.total_copies > occupied_col)

    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Book.book_code.ilike(term),
                Book.title_original.ilike(term),
                Book.title_english.ilike(term),
                Book.author.ilike(term),
                Book.category.ilike(term),
            )
        )

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int(await session.scalar(count_stmt) or 0)

    rows = await session.execute(
        stmt.order_by(Book.book_code.asc()).offset(offset).limit(limit)
    )
    items = [BookAvailability(book=row[0], occupied_copies=int(row[1])) for row in rows.all()]
    return items, total


async def get_book_with_availability(
    session: AsyncSession, book_id: int
) -> BookAvailability | None:
    book = await session.get(Book, book_id)
    if book is None or not book.is_active:
        return None
    occupied = (
        await session.scalar(
            select(func.count(Loan.id)).where(
                Loan.book_id == book_id,
                Loan.status.in_(RESERVED_OR_BORROWED_STATUSES),
            )
        )
        or 0
    )
    return BookAvailability(book=book, occupied_copies=int(occupied))


async def get_inventory_summary(session: AsyncSession) -> InventorySummary:
    books_result = await session.execute(select(Book).where(Book.is_active.is_(True)))
    books = list(books_result.scalars().all())

    total_unique = len(books)
    total_copies = sum(b.total_copies for b in books)
    amharic = sum(1 for b in books if b.language.strip().lower() == "amharic")
    english = sum(1 for b in books if b.language.strip().lower() == "english")
    bilingual = sum(1 for b in books if "/" in b.language)

    borrowed = (
        await session.scalar(
            select(func.count(Loan.id)).where(Loan.status == LoanStatus.BORROWED.value)
        )
        or 0
    )
    reserved = (
        await session.scalar(
            select(func.count(Loan.id)).where(Loan.status == LoanStatus.APPROVED.value)
        )
        or 0
    )
    pending = (
        await session.scalar(
            select(func.count(Loan.id)).where(Loan.status == LoanStatus.PENDING.value)
        )
        or 0
    )
    available = max(0, total_copies - int(borrowed) - int(reserved))

    return InventorySummary(
        total_unique_books=total_unique,
        total_physical_copies=total_copies,
        amharic_books=amharic,
        english_books=english,
        bilingual_books=bilingual,
        available_copies=available,
        borrowed_copies=int(borrowed),
        reserved_copies=int(reserved),
        pending_requests=int(pending),
    )


async def create_book(
    session: AsyncSession,
    title_original: str,
    title_english: str,
    author: str,
    language: str,
    category: str,
    edition_notes: str = "",
    total_copies: int = 1,
    cover_file_id: str | None = None,
    donor_user_id: int | None = None,
    ownership_type: OwnershipType = OwnershipType.CLUB,
) -> Book:
    book_code = await generate_next_book_code(session)
    book = Book(
        book_code=book_code,
        title_original=title_original.strip(),
        title_english=title_english.strip(),
        author=author.strip(),
        language=language.strip(),
        category=category.strip(),
        edition_notes=edition_notes.strip(),
        total_copies=max(1, total_copies),
        cover_file_id=cover_file_id,
        donor_user_id=donor_user_id,
        ownership_type=ownership_type.value,
        is_active=True,
    )
    session.add(book)
    await session.commit()
    await session.refresh(book)
    return book


async def update_book_copies(
    session: AsyncSession, book_id: int, delta: int
) -> tuple[bool, str, Book | None]:
    book = await session.get(Book, book_id)
    if book is None:
        return False, "Book not found.", None

    occupied = (
        await session.scalar(
            select(func.count(Loan.id)).where(
                Loan.book_id == book_id,
                Loan.status.in_(RESERVED_OR_BORROWED_STATUSES),
            )
        )
        or 0
    )
    new_total = book.total_copies + delta
    if new_total < 1:
        return False, "A book must have at least 1 copy (or retire it).", book
    if new_total < int(occupied):
        return False, f"Cannot reduce copies below currently checked-out/reserved count ({occupied}).", book

    book.total_copies = new_total
    await session.commit()
    await session.refresh(book)
    return True, f"Updated {book.book_code} copies to {book.total_copies}.", book
