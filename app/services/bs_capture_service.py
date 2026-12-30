from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BSPendingPost, BSResource
from app.services.bs_resource_service import get_item_type_label, list_series_in_section

MIN_POST_LENGTH = 200

SECTION_PREFIX = {"romans": "ROM", "hebrews": "HEB", "scripture": "SE", "blogs": "BL"}
SECTION_SERIES = {"romans": "Romans Study", "hebrews": "Hebrews Study"}
TYPE_SUFFIX = {"questions": "Q", "summary": "S", "study": "T", "article": "A"}

RESOURCE_TAG = re.compile(r"(?<!\w)#bsresource\b", re.I)
_ROMANS = re.compile(r"\bromans\b|ሮሜ", re.I)
_HEBREWS = re.compile(r"\bhebrews\b|ዕብራውያን|ዕብራዊያን|ዕብራይስጥ", re.I)
_BLOG = re.compile(r"\bblogs?\b|ብሎግ", re.I)
_SCRIPTURE = re.compile(r"\bscripture engagement\b", re.I)
_QUESTIONS = re.compile(r"ጥያቄ|questions?", re.I)
_SUMMARY = re.compile(r"ማጠቃለያ|ማጠቃለል|summary", re.I)
_PASSAGE = re.compile(r"(\d{1,3})\s*[:፡]\s*(\d{1,3})(?:\s*[-–]\s*(\d{1,3}))?")


def is_candidate(text: str, has_url: bool) -> bool:
    """Recognize short topic updates as well as longer or linked posts."""
    section, _, _ = guess_classification(text)
    return bool(section or has_url or len(text.strip()) >= MIN_POST_LENGTH)


def guess_classification(text: str) -> tuple[str, str, str]:
    """Best-effort (section, item_type, part_key) from the post text; '' when unsure."""
    head = text[:300]
    section = ""
    book = ""
    if _ROMANS.search(head):
        section, book = "romans", "Romans"
    elif _HEBREWS.search(head):
        section, book = "hebrews", "Hebrews"
    elif _BLOG.search(head):
        section = "blogs"
    elif _SCRIPTURE.search(head):
        section = "scripture"

    item_type = ""
    if _QUESTIONS.search(head):
        item_type = "questions"
    elif _SUMMARY.search(head):
        item_type = "summary"
    elif section == "blogs":
        item_type = "article"

    part_key = ""
    if book:
        m = _PASSAGE.search(head)
        if m:
            chapter, v1, v2 = m.group(1), m.group(2), m.group(3)
            part_key = f"{book} {chapter}:{v1}" + (f"-{v2}" if v2 else "")
    if not part_key:
        first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        part_key = first[:80]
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


async def save_pending(
    session: AsyncSession, post: BSPendingPost
) -> tuple[BSResource, bool]:
    """Turn a classified pending post into a BSResource. Returns (resource, created)."""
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
        select(BSResource.part_order).where(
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
