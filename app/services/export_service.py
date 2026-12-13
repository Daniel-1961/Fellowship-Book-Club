from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import RESERVED_OR_BORROWED_STATUSES, Book, Loan, LoanStatus
from app.services.catalog_service import get_inventory_summary


async def build_catalog_xlsx(session: AsyncSession) -> bytes:
    """Export Book Catalog, Borrowing Log, and Overview matching the club's Excel structure."""
    wb = Workbook()

    # Sheet 1: Book Catalog
    ws_cat = wb.active
    ws_cat.title = "Book Catalog"
    cat_headers = [
        "Book ID",
        "Title (Original)",
        "Title (English / Transliteration)",
        "Author",
        "Language",
        "Category / Genre",
        "Edition / Year / Notes",
        "Copies",
        "Status",
        "Current Borrower",
        "Date Borrowed",
        "Due Date",
    ]
    ws_cat.append(cat_headers)
    for cell in ws_cat[1]:
        cell.font = Font(bold=True)

    books_res = await session.execute(
        select(Book).where(Book.is_active.is_(True)).order_by(Book.book_code.asc())
    )
    books = list(books_res.scalars().all())

    active_loans_res = await session.execute(
        select(Loan)
        .options(selectinload(Loan.user))
        .where(Loan.status.in_(RESERVED_OR_BORROWED_STATUSES))
    )
    loans_by_book: dict[int, list[Loan]] = {}
    for ln in active_loans_res.scalars().all():
        loans_by_book.setdefault(ln.book_id, []).append(ln)

    for book in books:
        active = loans_by_book.get(book.id, [])
        available_count = max(0, book.total_copies - len(active))
        status_label = "Available" if available_count > 0 else "Borrowed"
        borrowers = ", ".join(
            f"{ln.user.full_name} ({ln.user.phone})" for ln in active if ln.user
        )
        borrowed_dates = ", ".join(
            ln.borrowed_at.strftime("%Y-%m-%d") for ln in active if ln.borrowed_at
        )
        due_dates = ", ".join(
            ln.due_at.strftime("%Y-%m-%d") for ln in active if ln.due_at
        )
        ws_cat.append([
            book.book_code,
            book.title_original,
            book.title_english,
            book.author,
            book.language,
            book.category,
            book.edition_notes,
            book.total_copies,
            status_label,
            borrowers,
            borrowed_dates,
            due_dates,
        ])

    # Sheet 2: Borrowing Log
    ws_log = wb.create_sheet("Borrowing Log")
    log_headers = [
        "Loan ID",
        "Book ID",
        "Book Title",
        "Member Name",
        "Phone / Telegram",
        "Date Borrowed",
        "Due Date (30 Days)",
        "Date Returned",
        "Loan Status",
        "Condition / Notes",
    ]
    ws_log.append(log_headers)
    for cell in ws_log[1]:
        cell.font = Font(bold=True)

    all_loans_res = await session.execute(
        select(Loan)
        .options(selectinload(Loan.book), selectinload(Loan.user))
        .order_by(Loan.id.asc())
    )
    for ln in all_loans_res.scalars().all():
        contact = ""
        if ln.user:
            handle = f"@{ln.user.username}" if ln.user.username else ""
            contact = f"{ln.user.phone} {handle}".strip()
        ws_log.append([
            ln.loan_code,
            ln.book.book_code if ln.book else "",
            ln.book.title_original if ln.book else "",
            ln.user.full_name if ln.user else "",
            contact,
            ln.borrowed_at.strftime("%Y-%m-%d") if ln.borrowed_at else "",
            ln.due_at.strftime("%Y-%m-%d") if ln.due_at else "",
            ln.returned_at.strftime("%Y-%m-%d") if ln.returned_at else "",
            ln.status,
            ln.condition_notes or ln.admin_note,
        ])

    # Sheet 3: Library Overview
    ws_sum = wb.create_sheet("Library Overview")
    summary = await get_inventory_summary(session)
    ws_sum.append(["Metric", "Value"])
    for cell in ws_sum[1]:
        cell.font = Font(bold=True)
    ws_sum.append(["Total Unique Books", summary.total_unique_books])
    ws_sum.append(["Total Physical Copies", summary.total_physical_copies])
    ws_sum.append(["Amharic Books", summary.amharic_books])
    ws_sum.append(["English Books", summary.english_books])
    ws_sum.append(["Bilingual Books", summary.bilingual_books])
    ws_sum.append(["Currently Available Copies", summary.available_copies])
    ws_sum.append(["Currently Borrowed Copies", summary.borrowed_copies])
    ws_sum.append(["Reserved (Awaiting Pickup)", summary.reserved_copies])
    ws_sum.append(["Pending Borrow Requests", summary.pending_requests])

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
