from __future__ import annotations

import asyncio
import math

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import (
    BTN_BS_RESOURCES,
    bs_part_types_kb,
    bs_parts_list_kb,
    bs_resource_detail_kb,
    bs_sections_kb,
    bs_series_list_kb,
)
from app.bot.utils import h, split_text_chunks
from app.db.models import BSResource
from app.services.bs_resource_service import (
    BS_SECTIONS,
    ITEM_TYPE_LABELS,
    MULTI_SERIES_SECTIONS,
    get_item_type_label,
    get_part_items,
    get_resource_by_id,
    get_section_label,
    get_section_part_counts,
    list_parts,
    list_series_in_section,
)
from app.services.user_service import get_user_by_telegram_id

router = Router(name="bs_resources")

PAGE_SIZE = 8


async def _exec(awaitable):
    return await awaitable


async def _edit_or_send(
    target: Message | CallbackQuery,
    text: str,
    reply_markup,
) -> None:
    if isinstance(target, Message):
        await target.answer(text, parse_mode="HTML", reply_markup=reply_markup)
        return

    msg = target.message
    if msg is None:
        return
    try:
        await msg.edit_text(text, parse_mode="HTML", reply_markup=reply_markup)
    except Exception:
        await msg.answer(text, parse_mode="HTML", reply_markup=reply_markup)


async def _deliver_resource(
    cb: CallbackQuery,
    res: BSResource,
    back_cb: str,
    back_label: str,
) -> None:
    sec_label = get_section_label(res.section)
    type_label = get_item_type_label(res.item_type)

    header_parts = [f"<b>{h(sec_label)}</b>"]
    if res.series and res.series != sec_label:
        header_parts.append(h(res.series))
    header_parts.append(h(res.part_key))

    title_line = f"{' — '.join(header_parts)}\n<i>{h(type_label)}</i>"
    if res.source_date:
        title_line += f"  ({h(res.source_date)})"

    raw_chunks = split_text_chunks(res.content_text, max_len=3300)
    footer = ""
    if res.external_url:
        footer = f'\n\n🔗 <a href="{h(res.external_url)}">Open Full Blog Post</a>'

    detail_kb = bs_resource_detail_kb(back_cb=back_cb, back_label=back_label)

    if len(raw_chunks) == 1:
        body_html = f"{title_line}\n\n{h(raw_chunks[0])}{footer}"
        await asyncio.gather(
            _exec(cb.answer()),
            _exec(_edit_or_send(cb, body_html, detail_kb)),
        )
        return

    msg = cb.message
    if msg is None:
        await cb.answer()
        return

    first_html = f"{title_line} <i>(Part 1/{len(raw_chunks)})</i>\n\n{h(raw_chunks[0])}"
    await asyncio.gather(
        _exec(cb.answer()),
        _exec(msg.edit_text(first_html, parse_mode="HTML", reply_markup=None)),
    )
    for idx, chunk in enumerate(raw_chunks[1:], start=2):
        is_last = idx == len(raw_chunks)
        chunk_html = (
            f"<b>{h(res.part_key)}</b> <i>(Part {idx}/{len(raw_chunks)})</i>\n\n"
            f"{h(chunk)}{footer if is_last else ''}"
        )
        await msg.answer(
            chunk_html,
            parse_mode="HTML",
            reply_markup=detail_kb if is_last else None,
        )


@router.message(F.text == BTN_BS_RESOURCES)
async def btn_bs_resources(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    await state.clear()
    if message.from_user is None:
        return
    user = await get_user_by_telegram_id(session, message.from_user.id)
    if user is None:
        await message.answer("Please register first with /start.")
        return

    counts = await get_section_part_counts(session)
    kb = bs_sections_kb(BS_SECTIONS, counts)
    await message.answer(
        "<b>BS-Team Resources</b>\n\n"
        "Select a resource category below:",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(F.data == "bs:home")
async def cb_bs_home(cb: CallbackQuery, session: AsyncSession) -> None:
    counts = await get_section_part_counts(session)
    kb = bs_sections_kb(BS_SECTIONS, counts)
    await asyncio.gather(
        _exec(cb.answer()),
        _exec(
            _edit_or_send(
                cb,
                "<b>BS-Team Resources</b>\n\nSelect a resource category below:",
                kb,
            )
        ),
    )


@router.callback_query(F.data.startswith("bs:sec:"))
async def cb_bs_section(cb: CallbackQuery, session: AsyncSession) -> None:
    parts = (cb.data or "").split(":")
    if len(parts) < 4:
        await cb.answer()
        return

    section = parts[2]
    page = max(0, int(parts[3]))
    sec_label = get_section_label(section)

    if section in MULTI_SERIES_SECTIONS:
        all_series = await list_series_in_section(session, section)
        total = len(all_series)
        total_pages = max(1, math.ceil(total / PAGE_SIZE))
        page = min(page, total_pages - 1)
        sliced = all_series[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
        kb = bs_series_list_kb(sliced, section=section, page=page, total_pages=total_pages)
        text = (
            f"<b>{h(sec_label)}</b>\n\n"
            "Select a book or topic series below:"
            if sliced
            else f"<b>{h(sec_label)}</b>\n\nNo resources available yet."
        )
        await asyncio.gather(_exec(cb.answer()), _exec(_edit_or_send(cb, text, kb)))
        return

    # Direct part-by-part sections (Romans Study, Hebrews Study)
    offset = page * PAGE_SIZE
    part_rows, total = await list_parts(
        session, section=section, series=None, offset=offset, limit=PAGE_SIZE
    )
    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(page, total_pages - 1)
    kb = bs_parts_list_kb(
        part_rows, section=section, ser_rep_id=0, page=page, total_pages=total_pages
    )
    text = (
        f"<b>{h(sec_label)}</b> ({total} parts)\n\n"
        "Select a part below to choose Questions or Summary:"
        if part_rows
        else f"<b>{h(sec_label)}</b>\n\nNo study parts available yet."
    )
    await asyncio.gather(_exec(cb.answer()), _exec(_edit_or_send(cb, text, kb)))


@router.callback_query(F.data.startswith("bs:ser:"))
async def cb_bs_series(cb: CallbackQuery, session: AsyncSession) -> None:
    parts = (cb.data or "").split(":")
    if len(parts) < 4:
        await cb.answer()
        return

    ser_rep_id = int(parts[2])
    page = max(0, int(parts[3]))
    rep = await get_resource_by_id(session, ser_rep_id)
    if rep is None:
        await cb.answer("Series not found.", show_alert=True)
        return

    offset = page * PAGE_SIZE
    part_rows, total = await list_parts(
        session, section=rep.section, series=rep.series, offset=offset, limit=PAGE_SIZE
    )
    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(page, total_pages - 1)
    kb = bs_parts_list_kb(
        part_rows,
        section=rep.section,
        ser_rep_id=ser_rep_id,
        page=page,
        total_pages=total_pages,
    )
    sec_label = get_section_label(rep.section)
    text = (
        f"<b>{h(sec_label)} — {h(rep.series)}</b> ({total} parts)\n\n"
        "Select a part below:"
        if part_rows
        else f"<b>{h(rep.series)}</b>\n\nNo items available yet."
    )
    await asyncio.gather(_exec(cb.answer()), _exec(_edit_or_send(cb, text, kb)))


@router.callback_query(F.data.startswith("bs:p:"))
async def cb_bs_part(cb: CallbackQuery, session: AsyncSession) -> None:
    parts = (cb.data or "").split(":")
    if len(parts) < 5:
        await cb.answer()
        return

    part_rep_id = int(parts[2])
    page = max(0, int(parts[3]))
    ser_rep_id = int(parts[4])

    rep, items = await get_part_items(session, part_rep_id)
    if rep is None or not items:
        await cb.answer("Resource part not found.", show_alert=True)
        return

    # Always show Question / Summary selection for Romans & Hebrews, or when >1 item exists
    if rep.section in ("romans", "hebrews") or len(items) > 1:
        available_names = ", ".join(get_item_type_label(i.item_type) for i in items)
        sec_label = get_section_label(rep.section)
        title_prefix = (
            f"{h(sec_label)} — {h(rep.part_key)}"
            if rep.series == sec_label
            else f"{h(sec_label)} — {h(rep.series)} — {h(rep.part_key)}"
        )
        kb = bs_part_types_kb(
            items=items,
            type_labels=ITEM_TYPE_LABELS,
            section=rep.section,
            ser_rep_id=ser_rep_id,
            page=page,
        )
        text = (
            f"<b>{title_prefix}</b>\n\n"
            f"Available: {h(available_names)}\n"
            "Tap a resource below to read it:"
        )
        await asyncio.gather(_exec(cb.answer()), _exec(_edit_or_send(cb, text, kb)))
        return

    # Single-item Scripture Engagement day or Blog article -> deliver immediately
    back_cb = f"bs:ser:{ser_rep_id}:{page}" if ser_rep_id else f"bs:sec:{rep.section}:{page}"
    await _deliver_resource(cb, items[0], back_cb=back_cb, back_label="Back to List")


@router.callback_query(F.data.startswith("bs:item:"))
async def cb_bs_item(cb: CallbackQuery, session: AsyncSession) -> None:
    parts = (cb.data or "").split(":")
    if len(parts) < 5:
        await cb.answer()
        return

    res_id = int(parts[2])
    page = max(0, int(parts[3]))
    ser_rep_id = int(parts[4])

    res = await get_resource_by_id(session, res_id)
    if res is None:
        await cb.answer("Resource not found.", show_alert=True)
        return

    # Find sibling items in this part so Back navigates logically
    _rep, siblings = await get_part_items(session, res_id)
    part_rep_id = siblings[0].id if siblings else res_id
    if res.section in ("romans", "hebrews") or len(siblings) > 1:
        back_cb = f"bs:p:{part_rep_id}:{page}:{ser_rep_id}"
        back_label = "Back to Part"
    else:
        back_cb = f"bs:ser:{ser_rep_id}:{page}" if ser_rep_id else f"bs:sec:{res.section}:{page}"
        back_label = "Back to List"

    await _deliver_resource(cb, res, back_cb=back_cb, back_label=back_label)
