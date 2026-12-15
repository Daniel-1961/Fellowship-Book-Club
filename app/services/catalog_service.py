from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ACTIVE_LOAN_STATUSES,
    RESERVED_OR_BORROWED_STATUSES,
    Book,
    Loan,
    LoanStatus,
    OwnershipType,
)

CATEGORY_BUCKETS: list[tuple[str, str, tuple[str, ...]]] = [
    ("biblical", "Biblical & Doctrine", ("biblical", "christology", "apologetics", "theology", "doctrine")),
    ("christian", "Christian Growth & Worship", ("christian growth", "discipleship", "christian living", "christian reflection", "worship", "prayer")),
    ("leadership", "Leadership & Growth", ("leadership", "personal development", "personal growth", "strategy", "authority")),
    ("psychology", "Psychology & Philosophy", ("psychology", "philosophy")),
    ("history", "History & Social", ("history", "social commentary")),
    ("literature", "Literature & Poetry", ("literature", "fiction", "poetry", "drama")),
]
CATEGORY_MAP: dict[str, tuple[str, tuple[str, ...]]] = {
    key: (label, kws) for key, label, kws in CATEGORY_BUCKETS
}


def get_category_label(cat_key: str) -> str:
    if cat_key == "all":
        return "All Categories"
    if cat_key == "other":
        return "Other"
    entry = CATEGORY_MAP.get(cat_key)
    return entry[0] if entry else cat_key


def classify_category(category_text: str) -> str:
    lower = (category_text or "").lower()
    for key, _, kws in CATEGORY_BUCKETS:
        if any(kw in lower for kw in kws):
            return key
    return "other"


def _category_clause(category_filter: str):
    if category_filter == "other":
        all_kws = [kw for _, _, kws in CATEGORY_BUCKETS for kw in kws]
        return and_(*[~Book.category.ilike(f"%{kw}%") for kw in all_kws])

    prior_kws: list[str] = []
    for key, _, kws in CATEGORY_BUCKETS:
        if key == category_filter:
            include = or_(*[Book.category.ilike(f"%{kw}%") for kw in kws])
            if not prior_kws:
                return include
            exclude = and_(*[~Book.category.ilike(f"%{kw}%") for kw in prior_kws])
            return and_(include, exclude)
        prior_kws.extend(kws)
    return None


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
    category_filter: str | None = None,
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
    total_col = func.count().over().label("total_count")
    stmt = (
        select(Book, occupied_col.label("occupied"), total_col)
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

    if category_filter and category_filter != "all":
        clause = _category_clause(category_filter)
        if clause is not None:
            stmt = stmt.where(clause)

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

    rows = (
        await session.execute(
            stmt.order_by(Book.book_code.asc()).offset(offset).limit(limit)
        )
    ).all()
    if rows:
        total = int(rows[0][2])
    elif offset > 0:
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = int(await session.scalar(count_stmt) or 0)
    else:
        total = 0
    items = [BookAvailability(book=row[0], occupied_copies=int(row[1])) for row in rows]
    return items, total


async def get_category_counts(session: AsyncSession) -> list[tuple[str, str, int]]:
    """Return (cat_key, label, count) for each non-empty category bucket."""
    result = await session.execute(
        select(Book.category).where(Book.is_active.is_(True))
    )
    counts: dict[str, int] = {key: 0 for key, _, _ in CATEGORY_BUCKETS}
    counts["other"] = 0
    for cat_text in result.scalars():
        bucket = classify_category(cat_text)
        counts[bucket] = counts.get(bucket, 0) + 1

    output = [(key, label, counts[key]) for key, label, _ in CATEGORY_BUCKETS if counts[key] > 0]
    if counts["other"] > 0:
        output.append(("other", "Other", counts["other"]))
    return output


async def get_language_counts(session: AsyncSession) -> dict[str, int]:
    """Return book counts per language filter option."""
    result = await session.execute(
        select(Book.language).where(Book.is_active.is_(True))
    )
    counts = {"All": 0, "Amharic": 0, "English": 0, "Bilingual": 0}
    for lang in result.scalars():
        counts["All"] += 1
        lower = (lang or "").strip().lower()
        if lower == "amharic":
            counts["Amharic"] += 1
        elif lower == "english":
            counts["English"] += 1
        elif "/" in lower:
            counts["Bilingual"] += 1
    return counts


def format_author_name(raw_author: str, lang: str) -> str:
    """Extract clean Amharic or English display name for an author."""
    s = (raw_author or "").strip()
    if not s or s.lower() == "not listed on cover":
        return "Author Not Listed"

    # Drop translator suffix like ' — ትርጉም፦ ...'
    main = s.split("—")[0].strip()
    # Drop inline Amharic translator note like '(ትርጉም፦ ...)'
    main = re.sub(r"\s*\(ትርጉም[^)]*\)", "", main).strip()

    match = re.match(r"^(.+?)\s*\(([^)]+)\)\s*$", main)
    if lang == "Amharic":
        if match and re.search(r"[\u1200-\u137F]", match.group(1)):
            return match.group(1).strip()
        return main

    # English
    if match and not re.search(r"[\u1200-\u137F]", match.group(2)):
        return match.group(2).strip()
    return main


def author_key_hash(display_name: str) -> str:
    return hashlib.blake2b(display_name.encode("utf-8"), digest_size=6).hexdigest()


def _lang_matches_author_filter(book_language: str, lang: str) -> bool:
    lower = (book_language or "").strip().lower()
    if lang == "Amharic":
        return "amharic" in lower
    if lang == "English":
        return "english" in lower
    return False


async def _grouped_authors(
    session: AsyncSession, lang: str
) -> list[tuple[str, str, list[Book]]]:
    result = await session.execute(
        select(Book).where(Book.is_active.is_(True)).order_by(Book.book_code.asc())
    )
    groups: dict[str, list[Book]] = {}
    for book in result.scalars():
        if not _lang_matches_author_filter(book.language, lang):
            continue
        display = format_author_name(book.author, lang)
        groups.setdefault(display, []).append(book)

    sorted_names = sorted(
        groups.keys(),
        key=lambda name: (name == "Author Not Listed", name.lower()),
    )
    return [(author_key_hash(name), name, groups[name]) for name in sorted_names]


async def get_author_language_counts(session: AsyncSession) -> dict[str, int]:
    """Compute Amharic and English unique author counts in a single DB query."""
    result = await session.execute(
        select(Book.language, Book.author).where(Book.is_active.is_(True))
    )
    amh_authors: set[str] = set()
    eng_authors: set[str] = set()
    for lang, raw_author in result.all():
        if _lang_matches_author_filter(lang, "Amharic"):
            amh_authors.add(format_author_name(raw_author, "Amharic"))
        if _lang_matches_author_filter(lang, "English"):
            eng_authors.add(format_author_name(raw_author, "English"))
    return {"Amharic": len(amh_authors), "English": len(eng_authors)}


async def list_authors_by_language(
    session: AsyncSession, lang: str, offset: int = 0, limit: int = 8
) -> tuple[list[tuple[str, str, int]], int]:
    groups = await _grouped_authors(session, lang)
    total = len(groups)
    sliced = groups[offset : offset + limit]
    return [(key, name, len(books)) for key, name, books in sliced], total


async def list_books_by_author_key(
    session: AsyncSession,
    lang: str,
    author_key: str,
    offset: int = 0,
    limit: int = 8,
) -> tuple[str, list[BookAvailability], int]:
    groups = await _grouped_authors(session, lang)
    target_name = ""
    matched_books: list[Book] = []
    for key, name, books in groups:
        if key == author_key:
            target_name = name
            matched_books = books
            break

    if not matched_books:
        return target_name, [], 0

    book_ids = [b.id for b in matched_books]
    occ_rows = await session.execute(
        select(Loan.book_id, func.count(Loan.id))
        .where(
            Loan.book_id.in_(book_ids),
            Loan.status.in_(RESERVED_OR_BORROWED_STATUSES),
        )
        .group_by(Loan.book_id)
    )
    occ_map = {row[0]: int(row[1]) for row in occ_rows.all()}

    total = len(matched_books)
    page_books = matched_books[offset : offset + limit]
    items = [
        BookAvailability(book=b, occupied_copies=occ_map.get(b.id, 0))
        for b in page_books
    ]
    return target_name, items, total


async def get_book_with_availability(
    session: AsyncSession, book_id: int
) -> BookAvailability | None:
    occ_subq = (
        select(func.count(Loan.id))
        .where(
            Loan.book_id == book_id,
            Loan.status.in_(RESERVED_OR_BORROWED_STATUSES),
        )
        .scalar_subquery()
    )
    row = (
        await session.execute(
            select(Book, occ_subq.label("occupied")).where(
                Book.id == book_id, Book.is_active.is_(True)
            )
        )
    ).first()
    if row is None:
        return None
    return BookAvailability(book=row[0], occupied_copies=int(row[1] or 0))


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


EDITABLE_BOOK_FIELDS: dict[str, str] = {
    "title_original": "Title (Original)",
    "title_english": "Title (English / Transliteration)",
    "author": "Author",
    "category": "Category / Genre",
    "language": "Language",
    "edition_notes": "Edition / Notes",
    "cover_file_id": "Cover Photo",
}


async def update_book_field(
    session: AsyncSession, book_id: int, field_name: str, value: str | None
) -> tuple[bool, str, Book | None]:
    if field_name not in EDITABLE_BOOK_FIELDS:
        return False, "Unsupported field.", None

    book = await session.get(Book, book_id)
    if book is None or not book.is_active:
        return False, "Book not found.", None

    if field_name == "cover_file_id":
        book.cover_file_id = value
    else:
        cleaned = (value or "").strip()
        if field_name in {"title_original", "author", "category", "language"} and not cleaned:
            return False, f"{EDITABLE_BOOK_FIELDS[field_name]} cannot be empty.", book
        setattr(book, field_name, cleaned)

    await session.commit()
    await session.refresh(book)
    return True, f"Updated {EDITABLE_BOOK_FIELDS[field_name]} for {book.book_code}.", book


async def retire_book(session: AsyncSession, book_id: int) -> tuple[bool, str]:
    book = await session.get(Book, book_id)
    if book is None or not book.is_active:
        return False, "Book not found."

    active_count = (
        await session.scalar(
            select(func.count(Loan.id)).where(
                Loan.book_id == book_id,
                Loan.status.in_(ACTIVE_LOAN_STATUSES),
            )
        )
        or 0
    )
    if active_count > 0:
        return False, "Cannot remove a book that has pending, approved, or borrowed loans."

    book.is_active = False
    await session.commit()
    return True, f"Removed {book.book_code} ({book.title_original}) from the catalog."
