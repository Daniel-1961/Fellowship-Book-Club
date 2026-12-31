from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BSPendingPost, BSResource
from app.services.bs_resource_service import get_item_type_label, list_series_in_section

SECTION_PREFIX = {"romans": "ROM", "hebrews": "HEB", "scripture": "SE", "blogs": "BL"}
SECTION_SERIES = {"romans": "Romans Study", "hebrews": "Hebrews Study"}
TYPE_SUFFIX = {"questions": "Q", "summary": "S", "study": "T", "article": "A"}

_STUDY_BOOK = {
    "romans": ("Romans", r"\bromans\b|ሮ[ሜሚም]"),
    "hebrews": ("Hebrews", r"\bhebrews\b|ዕብ(?:ራውያን|ራዊያን|ራይስጥ)?"),
}
_BLOG = re.compile(r"\bblogs?\b|ብሎግ", re.I)
_SCRIPTURE = re.compile(r"\bscripture engagement\b", re.I)
_QUESTIONS = re.compile(r"ጥያቄ|questions?", re.I)
_SUMMARY = re.compile(r"ማጠቃለያ|ማጠቃለል|summary", re.I)
_VERSE_RANGE = r"\d{1,3}[ \t]*[:፡፥：][ \t]*\d{1,3}(?:[ \t]*[-–—−][ \t]*\d{1,3})?"
_REFERENCE = rf"{_VERSE_RANGE}(?:[ \t]*&[ \t]*{_VERSE_RANGE})?"
_CAPTURED_STUDY_CODE = re.compile(r"BS-(?:ROM|HEB)-N\d+-[QS]")


def study_passage(section: str, text: str) -> str:
    """Return the catalog passage key for a study heading or a typed reference."""
    book, aliases = _STUDY_BOOK[section]
    text = text.strip()
    match = re.fullmatch(rf"(?:(?:{aliases})[ \t]*)?({_REFERENCE}|\d{{1,3}})", text, re.I)
    if match is None:
        match = re.search(
            rf"(?:{aliases})(?:[ \t]+(?:ሰዎች|መልእክት|መልዕክት|ምዕራፍ|chapter))*[ \t]*({_REFERENCE})",
            text[:300], re.I,
        )
    if match is None:
        return ""
    reference = re.sub(r"\s+", "", match[1])
    reference = reference.translate(str.maketrans("፡፥：–—−", ":::---"))
    return f"{book} {reference.replace('&', ' & ')}"


def guess_classification(text: str) -> tuple[str, str, str]:
    """Best-effort (section, item_type, part_key) from the post text; '' when unsure."""
    head = text[:300]
    section = ""
    for key, (_, aliases) in _STUDY_BOOK.items():
        if re.search(aliases, head, re.I):
            section = key
            break
    if not section and _BLOG.search(head):
        section = "blogs"
    elif not section and _SCRIPTURE.search(head):
        section = "scripture"

    item_type = "article" if section == "blogs" else ""
    for line in head.splitlines():
        if _QUESTIONS.search(line):
            item_type = "questions"
            break
        if _SUMMARY.search(line):
            item_type = "summary"
            break

    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    part_key = study_passage(section, first) if section in _STUDY_BOOK else first[:80]
    if section in _STUDY_BOOK and not part_key:
        part_key = study_passage(section, head)
    return section, item_type, part_key


async def create_pending(
    session: AsyncSession,
    *,
    chat_id: int,
    message_id: int,
    sender_name: str,
    text: str,
    external_url: str,
    source_date: str,
) -> BSPendingPost | None:
    """Store a captured post. Returns None if this message was already captured."""
    section, item_type, part_key = guess_classification(text)
    stmt = insert(BSPendingPost).values(
        chat_id=chat_id,
        message_id=message_id,
        sender_name=sender_name[:200],
        text=text,
        external_url=external_url[:500],
        source_date=source_date,
        section=section,
        series=SECTION_SERIES.get(section, ""),
        item_type=item_type,
        part_key=part_key[:160],
    )
    post = await session.scalar(
        stmt.on_conflict_do_nothing(constraint="uq_bs_pending_msg").returning(BSPendingPost)
    )
    await session.commit()
    return post


async def get_pending(session: AsyncSession, pending_id: int) -> BSPendingPost | None:
    return await session.get(BSPendingPost, pending_id, with_for_update=True)


async def list_series_names(session: AsyncSession, section: str) -> list[tuple[int, str]]:
    """(representative resource id, series name) for the section's existing series."""
    return [(rid, name) for rid, name, _ in await list_series_in_section(session, section)]


async def _lock_series(session: AsyncSession, section: str, series: str) -> None:
    # Different posts can be approved concurrently into the same study passage.
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtext(f"bs-resources:{section}:{series}")))
    )


async def repair_study_passages(session: AsyncSession) -> int:
    """Move previously captured study posts with recognizable headings into their passages."""
    repaired = 0
    for section, series in SECTION_SERIES.items():
        await _lock_series(session, section, series)
        resources = (
            await session.scalars(
                select(BSResource)
                .where(BSResource.section == section, BSResource.series == series)
                .order_by(BSResource.part_order, BSResource.id)
            )
        ).all()
        occupied = {(row.part_key, row.item_type) for row in resources}
        orders: dict[str, int] = {}
        for row in resources:
            orders.setdefault(row.part_key, row.part_order)
        for row in resources:
            if not row.is_active or not _CAPTURED_STUDY_CODE.fullmatch(row.resource_code):
                continue
            passage = study_passage(section, row.part_key)
            if not passage or passage == row.part_key or (passage, row.item_type) in occupied:
                continue
            occupied.discard((row.part_key, row.item_type))
            occupied.add((passage, row.item_type))
            row.part_key = passage
            row.part_order = orders.setdefault(passage, row.part_order)
            row.title = f"{passage} - {get_item_type_label(row.item_type)}"
            repaired += 1
    await session.commit()
    return repaired


async def save_pending(
    session: AsyncSession, post: BSPendingPost
) -> tuple[BSResource, bool]:
    """Turn a classified pending post into a BSResource. Returns (resource, created)."""
    await _lock_series(session, post.section, post.series)
    existing = await session.scalar(
        select(BSResource).where(
            BSResource.section == post.section,
            BSResource.series == post.series,
            BSResource.part_key == post.part_key,
            BSResource.item_type == post.item_type,
        )
    )
    if existing is not None:
        existing.content_text = post.text
        existing.external_url = post.external_url
        existing.source_date = post.source_date
        existing.is_active = True
        post.status = "saved"
        await session.commit()
        return existing, False

    same_part_order = await session.scalar(
        select(func.min(BSResource.part_order)).where(
            BSResource.section == post.section,
            BSResource.series == post.series,
            BSResource.part_key == post.part_key,
        )
    )
    if same_part_order is not None:
        order = int(same_part_order)
    else:
        max_order = await session.scalar(
            select(func.max(BSResource.part_order)).where(
                BSResource.section == post.section, BSResource.series == post.series
            )
        )
        order = int(max_order or 0) + 1

    prefix = SECTION_PREFIX.get(post.section, "X")
    suffix = TYPE_SUFFIX.get(post.item_type, "X")
    label = get_item_type_label(post.item_type)
    title = (
        post.part_key
        if post.item_type == "article"
        else f"{post.part_key} - {label}"
    )
    res = BSResource(
        resource_code=f"BS-{prefix}-N{post.id:04d}-{suffix}",
        section=post.section,
        series=post.series,
        part_key=post.part_key,
        part_order=order,
        item_type=post.item_type,
        title=title[:300],
        content_text=post.text,
        external_url=post.external_url,
        source_date=post.source_date,
        is_active=True,
    )
    session.add(res)
    post.status = "saved"
    await session.commit()
    return res, True
