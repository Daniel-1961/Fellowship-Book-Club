from __future__ import annotations

from collections import OrderedDict

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BSResource

BS_SECTIONS: list[tuple[str, str]] = [
    ("romans", "Romans Study"),
    ("hebrews", "Hebrews Study"),
    ("scripture", "Scripture Engagement"),
    ("blogs", "Blogs"),
]

SECTION_LABELS: dict[str, str] = dict(BS_SECTIONS)

# Sections that have multiple series/books before listing parts
MULTI_SERIES_SECTIONS = {"scripture", "blogs"}

ITEM_TYPE_LABELS: dict[str, str] = {
    "questions": "Discussion Questions",
    "summary": "Summary",
    "study": "Study Note",
    "article": "Article",
}

ITEM_TYPE_ORDER: dict[str, int] = {
    "questions": 0,
    "summary": 1,
    "study": 2,
    "article": 3,
}

# Explicit display order for Scripture Engagement and Blogs collections
SERIES_ORDER: dict[str, list[str]] = {
    "scripture": [
        "1 Peter",
        "Galatians",
        "2 Peter",
        "Joel",
        "Colossians",
        "Philippians (Joy Series)",
        "Ruth",
        "Christmas Devotional (2023)",
        "Easter 16-Day Series (2024)",
        "Outreach Devotionals (2024-25)",
    ],
    "blogs": [
        "Fellowship Blogs",
        "Doctrine & Apologetics",
        "Foundational Teachings",
    ],
}


def get_section_label(section: str) -> str:
    return SECTION_LABELS.get(section, section.title())


def get_item_type_label(item_type: str) -> str:
    return ITEM_TYPE_LABELS.get(item_type, item_type.title())


async def get_section_part_counts(session: AsyncSession) -> dict[str, int]:
    """Return number of distinct parts per BS-Team resource section."""
    rows = (
        await session.execute(
            select(BSResource.section, BSResource.series, BSResource.part_key)
            .where(BSResource.is_active.is_(True))
            .distinct()
        )
    ).all()
    counts: dict[str, int] = {sec: 0 for sec, _ in BS_SECTIONS}
    for sec, _ser, _part in rows:
        counts[sec] = counts.get(sec, 0) + 1
    return counts


async def list_series_in_section(
    session: AsyncSession, section: str
) -> list[tuple[int, str, int]]:
    """Return (rep_id, series_name, distinct_part_count) for a section."""
    rows = (
        await session.execute(
            select(
                func.min(BSResource.id).label("rep_id"),
                BSResource.series,
                func.count(func.distinct(BSResource.part_key)).label("part_cnt"),
            )
            .where(BSResource.is_active.is_(True), BSResource.section == section)
            .group_by(BSResource.series)
        )
    ).all()

    preferred = SERIES_ORDER.get(section, [])
    rank_map = {name: idx for idx, name in enumerate(preferred)}
    sorted_rows = sorted(
        [(int(r.rep_id), r.series, int(r.part_cnt)) for r in rows],
        key=lambda item: (rank_map.get(item[1], 999), item[1]),
    )
    return sorted_rows


async def list_parts(
    session: AsyncSession,
    section: str,
    series: str | None = None,
    offset: int = 0,
    limit: int = 8,
) -> tuple[list[tuple[int, str, int, list[str]]], int]:
    """Return paginated distinct parts: (rep_id, part_key, part_order, item_types)."""
    stmt = (
        select(
            BSResource.id,
            BSResource.part_key,
            BSResource.part_order,
            BSResource.item_type,
        )
        .where(BSResource.is_active.is_(True), BSResource.section == section)
    )
    if series is not None:
        stmt = stmt.where(BSResource.series == series)
    stmt = stmt.order_by(BSResource.part_order.asc(), BSResource.id.asc())

    rows = (await session.execute(stmt)).all()
    grouped: OrderedDict[str, dict] = OrderedDict()
    for rid, part_key, part_order, item_type in rows:
        entry = grouped.get(part_key)
        if entry is None:
            grouped[part_key] = {
                "rep_id": int(rid),
                "part_key": part_key,
                "part_order": int(part_order),
                "types": [item_type],
            }
        else:
            if item_type not in entry["types"]:
                entry["types"].append(item_type)

    all_parts = [
        (
            v["rep_id"],
            v["part_key"],
            v["part_order"],
            sorted(v["types"], key=lambda t: ITEM_TYPE_ORDER.get(t, 99)),
        )
        for v in grouped.values()
    ]
    total = len(all_parts)
    sliced = all_parts[max(0, offset) : max(0, offset) + limit]
    return sliced, total


async def get_resource_by_id(
    session: AsyncSession, resource_id: int
) -> BSResource | None:
    return await session.scalar(
        select(BSResource).where(
            BSResource.id == resource_id, BSResource.is_active.is_(True)
        )
    )


async def get_part_items(
    session: AsyncSession, part_rep_id: int
) -> tuple[BSResource | None, list[BSResource]]:
    """Fetch the representative row and all items belonging to the same part."""
    rep = await get_resource_by_id(session, part_rep_id)
    if rep is None:
        return None, []

    rows = (
        await session.scalars(
            select(BSResource)
            .where(
                BSResource.is_active.is_(True),
                BSResource.section == rep.section,
                BSResource.series == rep.series,
                BSResource.part_key == rep.part_key,
            )
            .order_by(BSResource.id.asc())
        )
    ).all()
    ordered = sorted(rows, key=lambda r: (ITEM_TYPE_ORDER.get(r.item_type, 99), r.id))
    return rep, ordered
