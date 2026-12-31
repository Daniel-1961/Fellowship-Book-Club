from __future__ import annotations

import logging
from urllib.parse import urlsplit

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.states import AdminState
from app.bot.utils import h, notify_admins
from app.config import Settings
from app.db.models import BSPendingPost
from app.services.bs_capture_service import (
    SECTION_SERIES,
    create_pending,
    get_pending,
    list_series_names,
    save_pending,
    study_passage,
)
from app.services.bs_resource_service import (
    BS_SECTIONS,
    get_item_type_label,
    get_resource_by_id,
    get_section_label,
    list_parts,
)
from app.services.user_service import get_user_by_telegram_id

logger = logging.getLogger(__name__)
router = Router(name="bs_capture")

GROUP_TYPES = {"group", "supergroup"}
RESOURCE_TAG = "#bsresource"
ITEM_TYPES_BY_SECTION = {
    "romans": ["questions", "summary"],
    "hebrews": ["questions", "summary"],
    "scripture": ["questions", "summary", "study"],
    "blogs": ["article", "summary", "questions"],
}


async def _is_admin(session: AsyncSession, settings: Settings, tg_id: int) -> bool:
    if tg_id in settings.admin_id_set:
        return True
    user = await get_user_by_telegram_id(session, tg_id)
    return bool(user and user.is_active and user.is_admin)


# --- Group side: capture tagged posts --------------------------------------


@router.message(Command("chatid"), F.chat.type.in_(GROUP_TYPES))
async def group_chat_id(
    message: Message, session: AsyncSession, settings: Settings
) -> None:
    """Admins send /chatid in the BS group to learn the value for BS_GROUP_ID."""
    if message.from_user is None:
        return
    if not await _is_admin(session, settings, message.from_user.id):
        return
    await message.answer(f"Chat ID: <code>{message.chat.id}</code>", parse_mode="HTML")


@router.message(F.chat.type.in_(GROUP_TYPES), F.text | F.caption)
async def capture_group_post(
    message: Message, session: AsyncSession, settings: Settings, bot: Bot
) -> None:
    if message.chat.id != settings.BS_GROUP_ID or message.has_protected_content:
        return
    sender = message.from_user
    if sender is None or sender.is_bot:
        return

    raw_text = message.text or message.caption or ""
    entities = (message.entities if message.text else message.caption_entities) or []
    tags = [
        ent
        for ent in entities
        if ent.type == "hashtag" and ent.extract_from(raw_text).casefold() == RESOURCE_TAG
    ]
    if not tags:
        return

    # Telegram measures entity offsets in UTF-16 code units, including after emoji.
    encoded_text = raw_text.encode("utf-16-le")
    for tag in sorted(tags, key=lambda ent: ent.offset, reverse=True):
        start = tag.offset * 2
        end = start + tag.length * 2
        encoded_text = encoded_text[:start] + encoded_text[end:]
    text = encoded_text.decode("utf-16-le").strip()
    if not text or text.startswith("/"):
        return

    external_url = ""
    for ent in entities:
        if ent.type == "text_link":
            url = ent.url or ""
        elif ent.type == "url":
            url = ent.extract_from(raw_text)
            if url and "://" not in url:
                url = f"https://{url}"
        else:
            continue
        if url and len(url) <= 500:
            try:
                parsed = urlsplit(url)
                if parsed.scheme in {"http", "https"} and parsed.hostname:
                    external_url = url
                    break
            except ValueError:
                continue

    post = await create_pending(
        session,
        chat_id=message.chat.id,
        message_id=message.message_id,
        sender_name=sender.full_name,
        text=text,
        external_url=external_url,
        source_date=message.date.strftime("%d.%m.%Y"),
    )
    if post is None:
        return

    body, kb = await _render(session, post)
    await notify_admins(bot=bot, session=session, text=body, reply_markup=kb)


# --- Admin side: confirm / classify ---------------------------------------


def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


async def _render(
    session: AsyncSession, post: BSPendingPost, passage_page: int | None = None
) -> tuple[str, InlineKeyboardMarkup]:
    pid = post.id
    preview = post.text[:500] + ("…" if len(post.text) > 500 else "")
    lines = [
        f"📥 <b>New BS-Team group post</b> from {h(post.sender_name)} ({h(post.source_date)})",
        "",
        f"<i>{h(preview)}</i>",
        "",
    ]
    if post.external_url:
        lines.append(f"🔗 {h(post.external_url)}")
    # Supergroup message links use the chat ID without its Bot API -100 prefix.
    if post.chat_id < -10**12:
        group_id = -post.chat_id - 10**12
        lines.append(f'🔗 <a href="https://t.me/c/{group_id}/{post.message_id}">Open group post</a>')
    rows: list[list[InlineKeyboardButton]] = []

    if not post.section:
        lines.append("<b>Where does this belong?</b>")
        for key, label in BS_SECTIONS:
            rows.append([_btn(label, f"bsc:sec:{pid}:{key}")])
    elif post.section in ("scripture", "blogs") and not post.series:
        lines.append(f"<b>{h(get_section_label(post.section))}</b> — pick the series:")
        for rep_id, name in await list_series_names(session, post.section):
            rows.append([_btn(name, f"bsc:ser:{pid}:{rep_id}")])
        rows.append([_btn("New series…", f"bsc:in:{pid}:series")])
        rows.append([_btn("Change section", f"bsc:chg:{pid}")])
    elif not post.item_type:
        lines.append("<b>What kind of post is this?</b>")
        row = [
            _btn(get_item_type_label(t), f"bsc:typ:{pid}:{t}")
            for t in ITEM_TYPES_BY_SECTION.get(post.section, ["summary"])
        ]
        rows.append(row)
        rows.append([_btn("Change section", f"bsc:chg:{pid}")])
    elif passage_page is not None and post.section in SECTION_SERIES:
        page_size = 8
        parts, total = await list_parts(
            session, post.section, post.series, offset=passage_page * page_size, limit=page_size
        )
        lines.append(f"<b>{h(get_section_label(post.section))}</b> — choose a passage:")
        for rep_id, name, _, _ in parts:
            rows.append([_btn(name, f"bsc:part:{pid}:{rep_id}")])
        nav = []
        if passage_page > 0:
            nav.append(_btn("Prev", f"bsc:parts:{pid}:{passage_page - 1}"))
        if (passage_page + 1) * page_size < total:
            nav.append(_btn("Next", f"bsc:parts:{pid}:{passage_page + 1}"))
        if nav:
            rows.append(nav)
        rows.append([_btn("Back to review", f"bsc:review:{pid}")])
    else:
        study = post.section in SECTION_SERIES
        part_key = study_passage(post.section, post.part_key) if study else post.part_key
        series_line = (
            f"\n<b>Series:</b> {h(post.series)}"
            if post.section in ("scripture", "blogs")
            else ""
        )
        lines.append(
            f"<b>Section:</b> {h(get_section_label(post.section))}{series_line}\n"
            f"<b>Type:</b> {h(get_item_type_label(post.item_type))}\n"
            f"<b>Part name:</b> {h(part_key or '—')}"
        )
        if part_key:
            rows.append([_btn("Save", f"bsc:ok:{pid}")])
        if study:
            rows.append([_btn("Choose existing passage", f"bsc:parts:{pid}:0")])
        rows.append([_btn("Enter passage" if study else "Rename part", f"bsc:in:{pid}:part")])
        rows.append([_btn("Change type", f"bsc:typ:{pid}")])
        rows.append([_btn("Change section", f"bsc:chg:{pid}")])

    rows.append([_btn("Ignore", f"bsc:ign:{pid}")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def _load_pending(
    callback: CallbackQuery, session: AsyncSession, settings: Settings, pid: int
) -> BSPendingPost | None:
    if not await _is_admin(session, settings, callback.from_user.id):
        await callback.answer("Admin access required.", show_alert=True)
        return None
    post = await get_pending(session, pid)
    if post is None or post.status != "pending":
        await callback.answer("Already handled.", show_alert=True)
        if callback.message:
            try:
                await callback.message.edit_reply_markup(reply_markup=None)
            except Exception:
                pass
        return None
    return post


async def _refresh(
    callback: CallbackQuery,
    session: AsyncSession,
    post: BSPendingPost,
    passage_page: int | None = None,
) -> None:
    body, kb = await _render(session, post, passage_page)
    if callback.message:
        try:
            await callback.message.edit_text(body, parse_mode="HTML", reply_markup=kb)
        except Exception as exc:  # e.g. "message is not modified"
            logger.debug("bs capture refresh: %s", exc)
    await callback.answer()


@router.callback_query(F.message.chat.type == "private", F.data.startswith("bsc:"))
async def bs_capture_action(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
    state: FSMContext,
) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) < 3 or not parts[2].isdigit():
        await callback.answer()
        return
    action, pid = parts[1], int(parts[2])
    arg = parts[3] if len(parts) > 3 else ""

    post = await _load_pending(callback, session, settings, pid)
    if post is None:
        return

    if action == "sec" and arg in dict(BS_SECTIONS):
        post.section = arg
        post.series = SECTION_SERIES.get(arg, "")
        if arg in SECTION_SERIES:
            post.part_key = study_passage(arg, post.part_key) or study_passage(arg, post.text)
        if arg == "blogs" and not post.item_type:
            post.item_type = "article"
        if post.item_type not in ITEM_TYPES_BY_SECTION.get(arg, []):
            post.item_type = ""
        await session.commit()
        await _refresh(callback, session, post)
    elif action == "ser" and arg.isdigit():
        rep = await get_resource_by_id(session, int(arg))
        if rep is None or rep.section != post.section or post.section in SECTION_SERIES:
            await callback.answer("Series not found.", show_alert=True)
            return
        post.series = rep.series
        await session.commit()
        await _refresh(callback, session, post)
    elif action == "typ" and (not arg or arg in ITEM_TYPES_BY_SECTION.get(post.section, [])):
        post.item_type = arg
        await session.commit()
        await _refresh(callback, session, post)
    elif action == "parts" and arg.isdigit() and post.section in SECTION_SERIES:
        await _refresh(callback, session, post, int(arg))
    elif action == "review":
        await _refresh(callback, session, post)
    elif action == "part" and arg.isdigit() and post.section in SECTION_SERIES:
        rep = await get_resource_by_id(session, int(arg))
        if rep is None or rep.section != post.section or rep.series != post.series:
            await callback.answer("Passage not found.", show_alert=True)
            return
        passage = study_passage(post.section, rep.part_key)
        if not passage:
            await callback.answer("Enter a passage for this post.", show_alert=True)
            return
        post.part_key = passage
        await session.commit()
        await _refresh(callback, session, post)
    elif action == "chg":
        post.section = ""
        post.series = ""
        post.item_type = ""
        await session.commit()
        await _refresh(callback, session, post)
    elif action == "in" and arg in ("series", "part"):
        await state.set_state(AdminState.bs_capture_input)
        await state.update_data(bs_pid=pid, bs_field=arg)
        prompt = "series name" if arg == "series" else "passage or part name (e.g. 8:1-4)"
        if callback.message:
            await callback.message.answer(f"Type the {prompt}, or /cancel:")
        await callback.answer()
    elif action == "ok":
        if not (post.section and post.item_type and post.part_key):
            await callback.answer("Please finish the choices first.", show_alert=True)
            return
        if post.section in ("scripture", "blogs") and not post.series:
            await callback.answer("Pick a series first.", show_alert=True)
            return
        if post.section in SECTION_SERIES:
            passage = study_passage(post.section, post.part_key)
            if not passage:
                await callback.answer("Choose an existing passage or enter a passage first.", show_alert=True)
                return
            post.part_key = passage
            post.series = SECTION_SERIES[post.section]
        res, created = await save_pending(session, post)
        verb = "Saved" if created else "Updated existing"
        if callback.message:
            section_label = get_section_label(res.section)
            destination = (
                section_label if res.series == section_label else f"{section_label} — {res.series}"
            )
            await callback.message.edit_text(
                f"✅ {verb}: <b>{h(destination)}</b> — "
                f"{h(res.part_key)} ({h(get_item_type_label(res.item_type))})",
                parse_mode="HTML",
            )
        await callback.answer(f"{verb}!")
    elif action == "ign":
        post.status = "ignored"
        await session.commit()
        if callback.message:
            await callback.message.edit_text("🚫 Ignored.")
        await callback.answer()
    else:
        await callback.answer()


@router.message(AdminState.bs_capture_input, F.chat.type == "private")
async def bs_capture_input(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if message.from_user is None or not await _is_admin(session, settings, message.from_user.id):
        await state.clear()
        return
    value = (message.text or "").strip()
    if not value:
        await message.answer("Please type some text, or /cancel:")
        return
    data = await state.get_data()
    post = await get_pending(session, int(data.get("bs_pid", 0)))
    if post is None or post.status != "pending":
        await state.clear()
        await message.answer("That post was already handled.")
        return
    if data.get("bs_field") == "series":
        post.series = value[:120]
    elif post.section in SECTION_SERIES:
        passage = study_passage(post.section, value)
        if not passage:
            await message.answer("Enter a passage such as 8:1-4, or send /cancel.")
            return
        post.part_key = passage
    else:
        post.part_key = value[:160]
    await session.commit()
    await state.clear()
    body, kb = await _render(session, post)
    await message.answer(body, parse_mode="HTML", reply_markup=kb)
