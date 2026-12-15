from __future__ import annotations

import csv
import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BSResource, Book, OwnershipType

DEFAULT_CSV_PATH = Path(__file__).resolve().parents[2] / "data" / "initial_catalog.csv"
DEFAULT_BS_JSON_PATH = Path(__file__).resolve().parents[2] / "data" / "bs_resources.json"


async def seed_initial_catalog(
    session: AsyncSession, csv_path: Path = DEFAULT_CSV_PATH
) -> int:
    """Seed BK-001..BK-037 idempotently if the books table is empty."""
    existing_count = await session.scalar(select(func.count(Book.id)))
    if existing_count and existing_count > 0:
        return 0

    if not csv_path.exists():
        return 0

    inserted = 0
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            book_code = (row.get("Book ID") or "").strip()
            title_original = (row.get("Title (Original)") or "").strip()
            if not book_code or not title_original:
                continue

            copies_raw = (row.get("Copies") or "1").strip()
            total_copies = int(copies_raw) if copies_raw.isdigit() and int(copies_raw) > 0 else 1

            book = Book(
                book_code=book_code,
                title_original=title_original,
                title_english=(row.get("Title (English / Transliteration)") or "").strip(),
                author=(row.get("Author") or "Unknown").strip(),
                language=(row.get("Language") or "Amharic").strip(),
                category=(row.get("Category / Genre") or "General").strip(),
                edition_notes=(row.get("Edition / Year / Notes") or "").strip(),
                total_copies=total_copies,
                ownership_type=OwnershipType.CLUB.value,
                is_active=True,
            )
            session.add(book)
            inserted += 1

    await session.commit()
    return inserted


async def seed_bs_resources(
    session: AsyncSession, json_path: Path = DEFAULT_BS_JSON_PATH
) -> int:
    """Seed BS-Team resources idempotently by resource_code."""
    if not json_path.exists():
        return 0

    raw_items = json.loads(json_path.read_text(encoding="utf-8"))
    existing_codes = set(
        (await session.scalars(select(BSResource.resource_code))).all()
    )

    inserted = 0
    for row in raw_items:
        code = (row.get("resource_code") or "").strip()
        if not code or code in existing_codes:
            continue
        session.add(
            BSResource(
                resource_code=code,
                section=(row.get("section") or "").strip(),
                series=(row.get("series") or "").strip(),
                part_key=(row.get("part_key") or "").strip(),
                part_order=int(row.get("part_order") or 0),
                item_type=(row.get("item_type") or "summary").strip(),
                title=(row.get("title") or "").strip(),
                content_text=row.get("content_text") or "",
                external_url=(row.get("external_url") or "").strip(),
                source_date=(row.get("source_date") or "").strip(),
                is_active=True,
            )
        )
        existing_codes.add(code)
        inserted += 1

    if inserted:
        await session.commit()
    return inserted
