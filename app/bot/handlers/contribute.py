from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import (
    BTN_CONTRIBUTE,
    admin_contrib_action_kb,
    contrib_confirm_kb,
    contrib_ownership_kb,
    main_menu_kb,
    skip_inline_kb,
)
from app.bot.states import ContributeState
from app.bot.utils import format_contribution_card, h, notify_admins
from app.db.models import OwnershipType
from app.services.contribution_service import create_contribution
from app.services.user_service import get_user_by_telegram_id

router = Router(name="contribute")

_STEP4 = (
    "<b>Step 4/4:</b> Send a <b>photo of the book cover</b> (optional), or tap Skip:"
)


def _guess_language(title: str) -> str:
    """Amharic if the title has Ethiopic (Ge'ez) letters, otherwise English."""
    return "Amharic" if any("\u1200" <= ch <= "\u139f" for ch in title) else "English"


@router.message(F.text == BTN_CONTRIBUTE)
async def start_contribute(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    tg_user = message.from_user
    if tg_user is None:
        return
    user = await get_user_by_telegram_id(session, tg_user.id)
    if user is None:
        await message.answer("Please run /start to register first.")
        return

    await state.clear()
    await state.set_state(ContributeState.title_original)
    await message.answer(
        "🎁 <b>Contribute a Physical Book to the Fellowship</b>\n\n"
        "<b>Step 1/4:</b> Enter the <b>Book Title</b> (in its original language, Amharic or English):\n"
        "<i>(Send /cancel anytime to abort)</i>",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "contrib:cancel")
async def cancel_contribute(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    await state.clear()
    user = await get_user_by_telegram_id(session, callback.from_user.id)
    if callback.message:
        await callback.message.edit_text("❌ Book contribution cancelled.")
        await callback.message.answer(
            "Back to menu.",
            reply_markup=main_menu_kb(is_admin=bool(user and user.is_admin)),
        )
    await callback.answer()


@router.message(ContributeState.title_original)
async def contrib_title_orig(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if len(title) < 2:
        await message.answer("Please enter a valid book title:")
        return
    await state.update_data(title_original=title)
    await state.set_state(ContributeState.author)
    await message.answer(
        "<b>Step 2/4:</b> Enter the <b>Author's Name</b> (or 'Unknown'):",
        parse_mode="HTML",
    )


@router.message(ContributeState.author)
async def contrib_author(message: Message, state: FSMContext) -> None:
    author = (message.text or "").strip()
    if len(author) < 2:
        await message.answer("Please enter the author's name (or 'Unknown'):")
        return
    await state.update_data(author=author)
    await state.set_state(ContributeState.ownership_type)
    await message.answer(
        "<b>Step 3/4:</b> Are you <b>donating</b> this book permanently or <b>lending</b> it temporarily?",
        parse_mode="HTML",
        reply_markup=contrib_ownership_kb(),
    )


@router.callback_query(ContributeState.ownership_type, F.data.startswith("contrib:own:"))
async def contrib_ownership(callback: CallbackQuery, state: FSMContext) -> None:
    own = callback.data.split(":")[2]
    await state.update_data(ownership_type=own)
    await state.set_state(ContributeState.cover_photo)
    if callback.message:
        await callback.message.edit_text(
            _STEP4,
            parse_mode="HTML",
            reply_markup=skip_inline_kb("photo"),
        )
    await callback.answer()


@router.callback_query(ContributeState.cover_photo, F.data == "contrib:skip:photo")
async def skip_photo(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(cover_file_id=None)
    await state.set_state(ContributeState.confirm)
    data = await state.get_data()
    if callback.message:
        await callback.message.delete()
        await _show_contrib_preview(callback.message, data)
    await callback.answer()


@router.message(ContributeState.cover_photo, F.photo)
async def contrib_photo(message: Message, state: FSMContext) -> None:
    await state.update_data(cover_file_id=message.photo[-1].file_id)
    await state.set_state(ContributeState.confirm)
    data = await state.get_data()
    await _show_contrib_preview(message, data)


@router.message(ContributeState.cover_photo)
async def contrib_photo_invalid(message: Message) -> None:
    await message.answer(
        "Please send a photo of the book cover or tap Skip:",
        reply_markup=skip_inline_kb("photo"),
    )


async def _show_contrib_preview(target: Message, data: dict) -> None:
    summary = (
        "📋 <b>Review Your Contribution</b>\n\n"
        f"📘 <b>Title:</b> {h(data.get('title_original'))}\n"
        f"✍️ <b>Author:</b> {h(data.get('author'))}\n"
        f"📦 <b>Type:</b> {h(str(data.get('ownership_type', '')).title())}"
    )
    if data.get("cover_file_id"):
        await target.answer_photo(
            photo=data["cover_file_id"],
            caption=summary[:1024],
            parse_mode="HTML",
            reply_markup=contrib_confirm_kb(),
        )
    else:
        await target.answer(
            summary,
            parse_mode="HTML",
            reply_markup=contrib_confirm_kb(),
        )


@router.callback_query(ContributeState.confirm, F.data == "contrib:submit")
async def submit_contribution(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    user = await get_user_by_telegram_id(session, callback.from_user.id)
    if user is None:
        await callback.answer("Please run /start first.", show_alert=True)
        return

    data = await state.get_data()
    contrib = await create_contribution(
        session=session,
        contributor_id=user.id,
        title_original=data["title_original"],
        title_english="",
        author=data["author"],
        language=_guess_language(data["title_original"]),
        category="General",
        ownership_type=OwnershipType(data["ownership_type"]),
        condition="Good",
        cover_file_id=data.get("cover_file_id"),
        note="",
    )
    await state.clear()
    await callback.answer("Contribution submitted!", show_alert=False)

    if callback.message:
        msg = (
            f"✅ <b>Thank you, {h(user.full_name)}!</b>\n\n"
            f"Your contribution request (<b>#{contrib.id}</b>) for <b>{h(contrib.title_original)}</b> "
            "has been sent to the admins. Once they receive the physical book, it will be added to the club catalog!"
        )
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(msg, parse_mode="HTML")
        else:
            await callback.message.edit_text(msg, parse_mode="HTML")

    admin_text = "🎁 <b>New Book Contribution!</b>\n\n" + format_contribution_card(contrib)
    await notify_admins(
        bot=callback.bot,
        session=session,
        text=admin_text,
        reply_markup=admin_contrib_action_kb(contrib.id, contrib.status),
        photo_file_id=contrib.cover_file_id,
    )
