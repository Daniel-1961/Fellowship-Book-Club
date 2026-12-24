from __future__ import annotations

import math

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import (
    BTN_ADMIN,
    admin_contrib_action_kb,
    admin_edit_book_detail_kb,
    admin_edit_book_list_kb,
    admin_edit_lang_kb,
    admin_loan_action_kb,
    admin_members_kb,
    admin_back_kb,
    admin_panel_kb,
    admin_retire_confirm_kb,
    contrib_language_kb,
)
from app.bot.states import AdminState
from app.bot.utils import (
    format_book_card,
    format_contribution_card,
    format_loan_admin_card,
    h,
    sync_user_commands,
)
from app.config import Settings
from app.db.models import LoanStatus, OwnershipType, User, UserRole
from app.services.catalog_service import (
    EDITABLE_BOOK_FIELDS,
    create_book,
    get_book_with_availability,
    get_inventory_summary,
    list_books,
    retire_book,
    update_book_copies,
    update_book_field,
)
from app.services.contribution_service import (
    approve_contribution,
    decline_contribution,
    list_open_contributions,
    mark_contribution_received,
)
from app.services.export_service import build_catalog_xlsx
from app.services.loan_service import (
    approve_borrow_request,
    decline_borrow_request,
    get_loan_detail,
    list_loans_by_status,
    mark_loan_picked_up,
    mark_loan_returned,
)
from app.services.user_service import get_user_by_telegram_id, list_members, set_user_role

router = Router(name="admin")


async def _require_admin_msg(
    message: Message, session: AsyncSession
) -> User | None:
    if message.from_user is None:
        return None
    user = await get_user_by_telegram_id(session, message.from_user.id)
    if user is None or not user.is_admin:
        await message.answer("⛔ This section is only for book club admins.")
        return None
    return user


async def _require_admin_cb(
    callback: CallbackQuery, session: AsyncSession
) -> User | None:
    user = await get_user_by_telegram_id(session, callback.from_user.id)
    if user is None or not user.is_admin:
        await callback.answer("⛔ Admin access required.", show_alert=True)
        return None
    return user


@router.message(Command("admin"))
@router.message(F.text == BTN_ADMIN)
async def open_admin_panel(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    await state.clear()
    admin = await _require_admin_msg(message, session)
    if admin is None:
        return
    await message.answer(
        "🛠 <b>Admin Control Panel</b>\nChoose an action below:",
        parse_mode="HTML",
        reply_markup=admin_panel_kb(),
    )


@router.callback_query(F.data == "adm:menu")
async def cb_admin_menu(callback: CallbackQuery, session: AsyncSession) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    if callback.message:
        await callback.message.edit_text(
            "🛠 <b>Admin Control Panel</b>\nChoose an action below:",
            parse_mode="HTML",
            reply_markup=admin_panel_kb(),
        )
    await callback.answer()


@router.callback_query(F.data == "adm:pending")
async def cb_pending_loans(callback: CallbackQuery, session: AsyncSession) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    loans = await list_loans_by_status(session, (LoanStatus.PENDING.value,))
    await callback.answer()
    if not loans:
        if callback.message:
            await callback.message.answer("✅ No pending borrow requests right now.", reply_markup=admin_back_kb())
        return
    for ln in loans:
        if callback.message:
            await callback.message.answer(
                format_loan_admin_card(ln),
                parse_mode="HTML",
                reply_markup=admin_loan_action_kb(ln.id, ln.status),
            )


@router.callback_query(F.data == "adm:pickup")
async def cb_ready_pickup(callback: CallbackQuery, session: AsyncSession) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    loans = await list_loans_by_status(session, (LoanStatus.APPROVED.value,))
    await callback.answer()
    if not loans:
        if callback.message:
            await callback.message.answer("📦 No books waiting for physical pickup.", reply_markup=admin_back_kb())
        return
    for ln in loans:
        if callback.message:
            await callback.message.answer(
                format_loan_admin_card(ln),
                parse_mode="HTML",
                reply_markup=admin_loan_action_kb(ln.id, ln.status),
            )


@router.callback_query(F.data == "adm:borrowed")
async def cb_who_has_what(callback: CallbackQuery, session: AsyncSession) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    loans = await list_loans_by_status(session, (LoanStatus.BORROWED.value,))
    await callback.answer()
    if not loans:
        if callback.message:
            await callback.message.answer("📚 All books are currently in the club library (0 borrowed).", reply_markup=admin_back_kb())
        return
    for ln in loans:
        if callback.message:
            await callback.message.answer(
                format_loan_admin_card(ln),
                parse_mode="HTML",
                reply_markup=admin_loan_action_kb(ln.id, ln.status),
            )


@router.callback_query(F.data == "adm:contribs")
async def cb_open_contribs(callback: CallbackQuery, session: AsyncSession) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    contribs = await list_open_contributions(session)
    await callback.answer()
    if not contribs:
        if callback.message:
            await callback.message.answer("🎁 No open book contributions right now.", reply_markup=admin_back_kb())
        return
    for c in contribs:
        if callback.message:
            text = format_contribution_card(c)
            kb = admin_contrib_action_kb(c.id, c.status)
            if c.cover_file_id:
                await callback.message.answer_photo(
                    photo=c.cover_file_id,
                    caption=text[:1024],
                    parse_mode="HTML",
                    reply_markup=kb,
                )
            else:
                await callback.message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "adm:summary")
async def cb_summary(callback: CallbackQuery, session: AsyncSession) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    s = await get_inventory_summary(session)
    text = (
        "📊 <b>Library Inventory Summary</b>\n\n"
        f"📚 Total Unique Books: <b>{s.total_unique_books}</b>\n"
        f"📦 Total Physical Copies: <b>{s.total_physical_copies}</b>\n\n"
        f"🇪🇹 Amharic: <b>{s.amharic_books}</b>\n"
        f"🇬🇧 English: <b>{s.english_books}</b>\n"
        f"🌐 Bilingual: <b>{s.bilingual_books}</b>\n\n"
        f"✅ Available Copies: <b>{s.available_copies}</b>\n"
        f"📖 Currently Borrowed: <b>{s.borrowed_copies}</b>\n"
        f"📦 Reserved (Awaiting Pickup): <b>{s.reserved_copies}</b>\n"
        f"⏳ Pending Requests: <b>{s.pending_requests}</b>"
    )
    if callback.message:
        await callback.message.edit_text(
            text, parse_mode="HTML", reply_markup=admin_panel_kb()
        )
    await callback.answer()


@router.callback_query(F.data == "adm:export")
async def cb_export_excel(callback: CallbackQuery, session: AsyncSession) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    await callback.answer("Generating Excel workbook...")
    xlsx_bytes = await build_catalog_xlsx(session)
    doc = BufferedInputFile(xlsx_bytes, filename="Fellowship_Book_Club_Catalog.xlsx")
    if callback.message:
        await callback.message.answer_document(
            document=doc,
            caption="📥 Here is the latest Master Catalog, Borrowing Log, and Overview.",
        )


# --- Loan Admin Actions ---


@router.callback_query(F.data.startswith("adm:lapp:"))
async def cb_approve_loan(callback: CallbackQuery, session: AsyncSession) -> None:
    admin = await _require_admin_cb(callback, session)
    if admin is None:
        return

    loan_id = int(callback.data.split(":")[2])
    res = await approve_borrow_request(session, loan_id, admin.id)
    if not res.ok or res.loan is None:
        await callback.answer(res.message, show_alert=True)
        return

    ln = res.loan
    await callback.answer("Approved & reserved!")
    if callback.message:
        await callback.message.edit_text(
            format_loan_admin_card(ln)
            + f"\n\n✅ <i>Approved by {h(admin.full_name)}. Tap below once physically handed over:</i>",
            parse_mode="HTML",
            reply_markup=admin_loan_action_kb(ln.id, ln.status),
        )

    try:
        await callback.bot.send_message(
            chat_id=ln.user.telegram_id,
            text=(
                f"🎉 <b>Borrow Request Approved ({h(ln.loan_code)})!</b>\n\n"
                f"📘 <b>[{h(ln.book.book_code)}]</b> {h(ln.book.title_original)}\n\n"
                "Your copy is reserved. Please pick up the physical book from an admin at fellowship!"
            ),
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("adm:ldec:"))
async def cb_decline_loan_prompt(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    loan_id = int(callback.data.split(":")[2])
    await state.set_state(AdminState.decline_loan_reason)
    await state.update_data(decline_loan_id=loan_id)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Type a short reason for declining this borrow request (or send <code>-</code> for no reason):",
            parse_mode="HTML",
        )


@router.message(AdminState.decline_loan_reason)
async def handle_decline_loan_reason(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    admin = await _require_admin_msg(message, session)
    if admin is None:
        await state.clear()
        return

    data = await state.get_data()
    loan_id = data.get("decline_loan_id")
    await state.clear()

    raw = (message.text or "").strip()
    reason = "" if raw == "-" else raw

    res = await decline_borrow_request(session, int(loan_id), admin.id, reason=reason)
    await message.answer(res.message)
    if res.ok and res.loan:
        reason_line = f"\n<b>Reason:</b> {h(reason)}" if reason else ""
        try:
            await message.bot.send_message(
                chat_id=res.loan.user.telegram_id,
                text=(
                    f"❌ <b>Borrow Request Declined ({h(res.loan.loan_code)})</b>\n"
                    f"📘 <b>[{h(res.loan.book.book_code)}]</b> {h(res.loan.book.title_original)}"
                    f"{reason_line}"
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass


@router.callback_query(F.data.startswith("adm:lpick:"))
async def cb_mark_picked_up(
    callback: CallbackQuery, session: AsyncSession, settings: Settings
) -> None:
    admin = await _require_admin_cb(callback, session)
    if admin is None:
        return

    loan_id = int(callback.data.split(":")[2])
    res = await mark_loan_picked_up(
        session, loan_id, admin.id, loan_days=settings.LOAN_DAYS
    )
    if not res.ok or res.loan is None:
        await callback.answer(res.message, show_alert=True)
        return

    ln = res.loan
    await callback.answer("Marked as picked up!")
    if callback.message:
        await callback.message.edit_text(
            format_loan_admin_card(ln),
            parse_mode="HTML",
            reply_markup=admin_loan_action_kb(ln.id, ln.status),
        )

    due_str = ln.due_at.strftime("%Y-%m-%d") if ln.due_at else "N/A"
    try:
        await callback.bot.send_message(
            chat_id=ln.user.telegram_id,
            text=(
                f"📖 <b>Book Checked Out ({h(ln.loan_code)})</b>\n\n"
                f"📘 <b>[{h(ln.book.book_code)}]</b> {h(ln.book.title_original)}\n"
                f"⏰ <b>Due Date ({settings.LOAN_DAYS} days):</b> {due_str}\n\n"
                "Happy reading! Please return it on or before the due date."
            ),
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("adm:lret:"))
async def cb_mark_returned(callback: CallbackQuery, session: AsyncSession) -> None:
    admin = await _require_admin_cb(callback, session)
    if admin is None:
        return

    loan_id = int(callback.data.split(":")[2])
    res = await mark_loan_returned(session, loan_id, admin.id)
    if not res.ok or res.loan is None:
        await callback.answer(res.message, show_alert=True)
        return

    ln = res.loan
    await callback.answer("Marked as returned!")
    if callback.message:
        await callback.message.edit_text(
            format_loan_admin_card(ln)
            + f"\n\n✅ <i>Returned & verified by {h(admin.full_name)}.</i>",
            parse_mode="HTML",
        )

    try:
        await callback.bot.send_message(
            chat_id=ln.user.telegram_id,
            text=(
                f"✅ <b>Book Returned ({h(ln.loan_code)})</b>\n"
                f"Thank you for returning <b>[{h(ln.book.book_code)}]</b> {h(ln.book.title_original)}! "
                "You can now borrow another book anytime."
            ),
            parse_mode="HTML",
        )
    except Exception:
        pass

    # Notify waitlisted members
    for wl_user in res.waitlist_users or []:
        if wl_user.id == ln.user_id:
            continue
        try:
            await callback.bot.send_message(
                chat_id=wl_user.telegram_id,
                text=(
                    f"🔔 <b>Waitlist Alert: Book Now Available!</b>\n\n"
                    f"📘 <b>[{h(ln.book.book_code)}]</b> {h(ln.book.title_original)}\n\n"
                    "Open <b>Browse Books</b> or search for this Book ID to request it."
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass


@router.callback_query(F.data.startswith("adm:lrem:"))
async def cb_send_single_reminder(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return

    loan_id = int(callback.data.split(":")[2])
    ln = await get_loan_detail(session, loan_id)
    if ln is None or ln.status != LoanStatus.BORROWED.value:
        await callback.answer("Loan is not currently active.", show_alert=True)
        return

    due_str = ln.due_at.strftime("%Y-%m-%d") if ln.due_at else "soon"
    try:
        await callback.bot.send_message(
            chat_id=ln.user.telegram_id,
            text=(
                f"⏰ <b>Friendly Reminder from Book Club Admin</b>\n\n"
                f"Book: <b>[{h(ln.book.book_code)}]</b> {h(ln.book.title_original)}\n"
                f"Due Date: <b>{due_str}</b>\n\n"
                "Please let us know when you're ready to return it or renew in <b>My Books</b>."
            ),
            parse_mode="HTML",
        )
        await callback.answer("Reminder sent to borrower!", show_alert=True)
    except Exception:
        await callback.answer("Could not message this user on Telegram.", show_alert=True)


# --- Contribution Admin Actions ---


@router.callback_query(F.data.startswith("adm:capp:"))
async def cb_approve_contrib(callback: CallbackQuery, session: AsyncSession) -> None:
    admin = await _require_admin_cb(callback, session)
    if admin is None:
        return

    cid = int(callback.data.split(":")[2])
    res = await approve_contribution(session, cid, admin.id)
    if not res.ok or res.contribution is None:
        await callback.answer(res.message, show_alert=True)
        return

    c = res.contribution
    await callback.answer("Approved! Tap 'Received & Add' once you have the book.")
    if callback.message:
        txt = format_contribution_card(c)
        kb = admin_contrib_action_kb(c.id, c.status)
        if callback.message.photo:
            await callback.message.edit_caption(caption=txt[:1024], parse_mode="HTML", reply_markup=kb)
        else:
            await callback.message.edit_text(txt, parse_mode="HTML", reply_markup=kb)

    if c.contributor:
        try:
            await callback.bot.send_message(
                chat_id=c.contributor.telegram_id,
                text=(
                    f"🎉 Your book contribution <b>{h(c.title_original)}</b> was approved!\n"
                    "Please hand the physical book to an admin at fellowship so it can be added to the catalog."
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass


@router.callback_query(F.data.startswith("adm:crecv:"))
async def cb_receive_contrib(callback: CallbackQuery, session: AsyncSession) -> None:
    admin = await _require_admin_cb(callback, session)
    if admin is None:
        return

    cid = int(callback.data.split(":")[2])
    res = await mark_contribution_received(session, cid, admin.id)
    if not res.ok or res.contribution is None or res.created_book is None:
        await callback.answer(res.message, show_alert=True)
        return

    c = res.contribution
    book = res.created_book
    await callback.answer(f"Added as {book.book_code}!", show_alert=True)

    done_txt = (
        format_contribution_card(c)
        + f"\n\n✅ <b>Added to catalog as <code>{h(book.book_code)}</code>!</b>\n"
        f"🏷 Please write <b>{h(book.book_code)}</b> on a sticker inside the front cover."
    )
    if callback.message:
        if callback.message.photo:
            await callback.message.edit_caption(caption=done_txt[:1024], parse_mode="HTML")
        else:
            await callback.message.edit_text(done_txt, parse_mode="HTML")

    if c.contributor:
        try:
            await callback.bot.send_message(
                chat_id=c.contributor.telegram_id,
                text=(
                    f"🙏 <b>Thank you for your contribution!</b>\n\n"
                    f"<b>{h(book.title_original)}</b> has been received and added to the club library as "
                    f"<b>{h(book.book_code)}</b>!"
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass


@router.callback_query(F.data.startswith("adm:cdec:"))
async def cb_decline_contrib_prompt(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    cid = int(callback.data.split(":")[2])
    await state.set_state(AdminState.decline_contrib_reason)
    await state.update_data(decline_contrib_id=cid)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Type a reason for declining this contribution (or send <code>-</code>):",
            parse_mode="HTML",
        )


@router.message(AdminState.decline_contrib_reason)
async def handle_decline_contrib_reason(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    admin = await _require_admin_msg(message, session)
    if admin is None:
        await state.clear()
        return

    data = await state.get_data()
    cid = data.get("decline_contrib_id")
    await state.clear()

    raw = (message.text or "").strip()
    reason = "" if raw == "-" else raw
    res = await decline_contribution(session, int(cid), admin.id, reason=reason)
    await message.answer(res.message)
    if res.ok and res.contribution and res.contribution.contributor:
        reason_line = f"\n<b>Reason:</b> {h(reason)}" if reason else ""
        try:
            await message.bot.send_message(
                chat_id=res.contribution.contributor.telegram_id,
                text=(
                    f"ℹ️ Your contribution <b>{h(res.contribution.title_original)}</b> was declined."
                    f"{reason_line}"
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass


# --- Members & Admin Role Management ---


@router.callback_query(F.data.startswith("adm:members:"))
async def cb_members_list(callback: CallbackQuery, session: AsyncSession) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    page = int(callback.data.split(":")[2])
    page_size = 8
    members, total = await list_members(session, offset=page * page_size, limit=page_size)
    total_pages = max(1, math.ceil(total / page_size))

    text = f"👥 <b>Registered Members & Admins</b> ({total} total)\nTap a user to promote/demote:"
    kb = admin_members_kb(members, page, total_pages)
    if callback.message:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("adm:role:"))
async def cb_toggle_role(
    callback: CallbackQuery, session: AsyncSession, settings: Settings
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    parts = callback.data.split(":")
    target_id = int(parts[2])
    target_role = UserRole(parts[3])
    page = int(parts[4])

    ok, msg, updated_user = await set_user_role(
        session=session,
        target_user_id=target_id,
        new_role=target_role,
        bootstrap_admin_ids=settings.admin_id_set,
    )
    if ok and updated_user and callback.bot:
        await sync_user_commands(
            callback.bot,
            updated_user.telegram_id,
            is_admin=(target_role == UserRole.ADMIN),
        )
    await callback.answer(msg, show_alert=not ok)

    members, total = await list_members(session, offset=page * 8, limit=8)
    total_pages = max(1, math.ceil(total / 8))
    if callback.message:
        await callback.message.edit_reply_markup(
            reply_markup=admin_members_kb(members, page, total_pages)
        )


# --- Admin Add Book Directly ---


@router.callback_query(F.data == "adm:addbook")
async def cb_add_book_start(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    await state.clear()
    await state.set_state(AdminState.add_title_original)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "➕ <b>Add Book Directly to Catalog</b>\n\n"
            "<b>Step 1/7:</b> Enter the <b>Original Title</b> (send /cancel to abort):",
            parse_mode="HTML",
        )


@router.callback_query(F.data == "addbook:cancel")
async def cb_add_book_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if callback.message:
        await callback.message.edit_text("❌ Cancelled adding book.")
    await callback.answer()


@router.message(AdminState.add_title_original)
async def add_book_title_orig(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if len(title) < 2:
        await message.answer("Please enter a valid title:")
        return
    await state.update_data(title_original=title)
    await state.set_state(AdminState.add_title_english)
    await message.answer(
        "<b>Step 2/7:</b> Enter <b>English / Transliteration Title</b> (or send <code>-</code> to skip):",
        parse_mode="HTML",
    )


@router.message(AdminState.add_title_english)
async def add_book_title_eng(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    await state.update_data(title_english="" if raw == "-" else raw)
    await state.set_state(AdminState.add_author)
    await message.answer("<b>Step 3/7:</b> Enter <b>Author</b>:", parse_mode="HTML")


@router.message(AdminState.add_author)
async def add_book_author(message: Message, state: FSMContext) -> None:
    await state.update_data(author=(message.text or "").strip() or "Unknown")
    await state.set_state(AdminState.add_language)
    await message.answer(
        "<b>Step 4/7:</b> Select <b>Language</b>:",
        parse_mode="HTML",
        reply_markup=contrib_language_kb(prefix="addbook"),
    )


@router.callback_query(AdminState.add_language, F.data.startswith("addbook:lang:"))
async def add_book_lang(callback: CallbackQuery, state: FSMContext) -> None:
    lang = callback.data.split(":", 2)[2]
    await state.update_data(language=lang)
    await state.set_state(AdminState.add_category)
    if callback.message:
        await callback.message.edit_text(
            f"Language: <b>{h(lang)}</b>\n\n<b>Step 5/7:</b> Enter <b>Category / Genre</b>:",
            parse_mode="HTML",
        )
    await callback.answer()


@router.message(AdminState.add_category)
async def add_book_cat(message: Message, state: FSMContext) -> None:
    await state.update_data(category=(message.text or "").strip() or "General")
    await state.set_state(AdminState.add_edition_notes)
    await message.answer(
        "<b>Step 6/7:</b> Enter <b>Edition / Notes</b> (or <code>-</code> to skip):",
        parse_mode="HTML",
    )


@router.message(AdminState.add_edition_notes)
async def add_book_notes(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    await state.update_data(edition_notes="" if raw == "-" else raw)
    await state.set_state(AdminState.add_copies)
    await message.answer("<b>Step 7/7:</b> How many physical copies? (e.g. <code>1</code>)", parse_mode="HTML")


@router.message(AdminState.add_copies)
async def add_book_copies(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    admin = await _require_admin_msg(message, session)
    if admin is None:
        await state.clear()
        return

    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) < 1:
        await message.answer("Please enter a positive number (e.g. 1):")
        return

    data = await state.get_data()
    book = await create_book(
        session=session,
        title_original=data["title_original"],
        title_english=data.get("title_english", ""),
        author=data["author"],
        language=data["language"],
        category=data["category"],
        edition_notes=data.get("edition_notes", ""),
        total_copies=int(raw),
        ownership_type=OwnershipType.CLUB,
    )
    await state.clear()
    await message.answer(
        f"✅ Added book <b>{h(book.book_code)}</b> — {h(book.title_original)} ({book.total_copies} copy/copies)!\n"
        f"🏷 Please label the front cover with <b>{h(book.book_code)}</b>.",
        parse_mode="HTML",
    )


# --- Admin Edit Existing Book ---


async def _render_edit_book_screen(
    session: AsyncSession, book_id: int, page: int
) -> tuple[str, object] | None:
    avail = await get_book_with_availability(session, book_id)
    if avail is None:
        return None
    text = (
        "✏️ <b>Edit Book</b>\n\n"
        + format_book_card(avail)
        + "\n\nTap any field below to update it:"
    )
    return text, admin_edit_book_detail_kb(book_id, page)


@router.callback_query(F.data.startswith("adm:editlist:"))
async def cb_edit_book_list(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    await state.clear()
    page = int(callback.data.split(":")[2])
    page_size = 8
    items, total = await list_books(session, offset=max(0, page) * page_size, limit=page_size)
    total_pages = max(1, math.ceil(total / page_size))
    page = min(page, total_pages - 1)

    text = f"✏️ <b>Edit Existing Book</b> ({total} books)\nSelect a book or tap Search:"
    kb = admin_edit_book_list_kb(items, page, total_pages)
    if callback.message:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data == "adm:editsrc")
async def cb_edit_book_search_prompt(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    await state.set_state(AdminState.edit_book_search)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "🔍 Enter <b>Book ID</b> (e.g. <code>BK-014</code>), <b>title</b>, or <b>author</b> to edit\n"
            "<i>(Send /cancel to abort)</i>:",
            parse_mode="HTML",
        )


@router.message(AdminState.edit_book_search)
async def handle_edit_book_search(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_msg(message, session) is None:
        await state.clear()
        return
    query = (message.text or "").strip()
    if not query:
        await message.answer("Please type a search term or /cancel:")
        return
    await state.clear()
    items, total = await list_books(session, search=query, offset=0, limit=12)
    if not items:
        await message.answer(
            f"No books matched <code>{h(query)}</code>.",
            parse_mode="HTML",
            reply_markup=admin_edit_book_list_kb([], 0, 1, search_active=True),
        )
        return
    await message.answer(
        f"🔍 <b>Matches for</b> <code>{h(query)}</code> ({total}):",
        parse_mode="HTML",
        reply_markup=admin_edit_book_list_kb(items, 0, 1, search_active=True),
    )


@router.callback_query(F.data.startswith("adm:edit:"))
async def cb_edit_book_detail(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    await state.clear()
    parts = callback.data.split(":")
    book_id = int(parts[2])
    page = int(parts[3])

    rendered = await _render_edit_book_screen(session, book_id, page)
    if rendered is None:
        await callback.answer("Book not found.", show_alert=True)
        return
    text, kb = rendered
    if callback.message:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("adm:ecopy:"))
async def cb_edit_book_copies(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    parts = callback.data.split(":")
    book_id = int(parts[2])
    delta = int(parts[3])
    page = int(parts[4])

    ok, msg, _ = await update_book_copies(session, book_id, delta)
    await callback.answer(msg, show_alert=not ok)
    if ok and callback.message:
        rendered = await _render_edit_book_screen(session, book_id, page)
        if rendered:
            text, kb = rendered
            await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("adm:ef:"))
async def cb_edit_book_field_prompt(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    parts = callback.data.split(":")
    book_id = int(parts[2])
    field_name = parts[3]
    page = int(parts[4])

    avail = await get_book_with_availability(session, book_id)
    if avail is None or field_name not in EDITABLE_BOOK_FIELDS:
        await callback.answer("Book or field not found.", show_alert=True)
        return

    book = avail.book
    if field_name == "language":
        if callback.message:
            await callback.message.edit_text(
                f"🌐 Select new <b>Language</b> for <b>[{h(book.book_code)}]</b> "
                f"(current: <code>{h(book.language)}</code>):",
                parse_mode="HTML",
                reply_markup=admin_edit_lang_kb(book_id, page),
            )
        await callback.answer()
        return

    if field_name == "cover_file_id":
        await state.set_state(AdminState.edit_book_photo)
        await state.update_data(edit_book_id=book_id, edit_page=page)
        await callback.answer()
        if callback.message:
            await callback.message.answer(
                f"🖼 Send the new <b>cover photo</b> for <b>[{h(book.book_code)}] {h(book.title_original)}</b>\n"
                "<i>(Send <code>-</code> to remove the current cover photo, or /cancel to abort)</i>:",
                parse_mode="HTML",
            )
        return

    current_val = getattr(book, field_name, "") or "—"
    label = EDITABLE_BOOK_FIELDS[field_name]
    optional_hint = (
        "\n<i>(Send <code>-</code> to clear this field, or /cancel to abort)</i>"
        if field_name in {"title_english", "edition_notes"}
        else "\n<i>(Send /cancel to abort)</i>"
    )
    await state.set_state(AdminState.edit_book_value)
    await state.update_data(edit_book_id=book_id, edit_field=field_name, edit_page=page)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            f"✏️ Editing <b>{h(label)}</b> for <b>[{h(book.book_code)}]</b>\n"
            f"Current value: <code>{h(current_val)}</code>\n\n"
            f"Enter the new value:{optional_hint}",
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("adm:elang:"))
async def cb_edit_book_language(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    parts = callback.data.split(":")
    book_id = int(parts[2])
    new_lang = parts[3]
    page = int(parts[4])

    ok, msg, _ = await update_book_field(session, book_id, "language", new_lang)
    await callback.answer(msg, show_alert=not ok)
    if ok and callback.message:
        rendered = await _render_edit_book_screen(session, book_id, page)
        if rendered:
            text, kb = rendered
            await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.message(AdminState.edit_book_value)
async def handle_edit_book_value(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_msg(message, session) is None:
        await state.clear()
        return

    data = await state.get_data()
    book_id = int(data["edit_book_id"])
    field_name = str(data["edit_field"])
    page = int(data.get("edit_page", 0))

    raw = (message.text or "").strip()
    value = "" if (raw == "-" and field_name in {"title_english", "edition_notes"}) else raw

    ok, msg, _ = await update_book_field(session, book_id, field_name, value)
    if not ok:
        await message.answer(f"⚠️ {h(msg)} Please try again (or /cancel):", parse_mode="HTML")
        return

    await state.clear()
    rendered = await _render_edit_book_screen(session, book_id, page)
    if rendered:
        text, kb = rendered
        await message.answer(f"✅ {h(msg)}\n\n{text}", parse_mode="HTML", reply_markup=kb)
    else:
        await message.answer(f"✅ {h(msg)}", parse_mode="HTML")


@router.message(AdminState.edit_book_photo, F.photo)
async def handle_edit_book_photo(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_msg(message, session) is None:
        await state.clear()
        return

    data = await state.get_data()
    book_id = int(data["edit_book_id"])
    page = int(data.get("edit_page", 0))
    file_id = message.photo[-1].file_id

    ok, msg, _ = await update_book_field(session, book_id, "cover_file_id", file_id)
    await state.clear()
    rendered = await _render_edit_book_screen(session, book_id, page)
    if ok and rendered:
        text, kb = rendered
        await message.answer(f"✅ {h(msg)}\n\n{text}", parse_mode="HTML", reply_markup=kb)
    else:
        await message.answer(msg)


@router.message(AdminState.edit_book_photo)
async def handle_edit_book_photo_text(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    if await _require_admin_msg(message, session) is None:
        await state.clear()
        return
    if (message.text or "").strip() != "-":
        await message.answer("Please send a photo, <code>-</code> to remove the cover, or /cancel:", parse_mode="HTML")
        return

    data = await state.get_data()
    book_id = int(data["edit_book_id"])
    page = int(data.get("edit_page", 0))
    ok, msg, _ = await update_book_field(session, book_id, "cover_file_id", None)
    await state.clear()
    rendered = await _render_edit_book_screen(session, book_id, page)
    if ok and rendered:
        text, kb = rendered
        await message.answer(f"✅ Cover photo removed.\n\n{text}", parse_mode="HTML", reply_markup=kb)
    else:
        await message.answer(msg)


@router.callback_query(F.data.startswith("adm:eret:"))
async def cb_retire_book_prompt(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    parts = callback.data.split(":")
    book_id = int(parts[2])
    page = int(parts[3])
    avail = await get_book_with_availability(session, book_id)
    if avail is None:
        await callback.answer("Book not found.", show_alert=True)
        return
    if callback.message:
        await callback.message.edit_text(
            f"🗑 Are you sure you want to remove <b>[{h(avail.book.book_code)}] {h(avail.book.title_original)}</b> from the active catalog?",
            parse_mode="HTML",
            reply_markup=admin_retire_confirm_kb(book_id, page),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("adm:eretok:"))
async def cb_retire_book_confirm(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    if await _require_admin_cb(callback, session) is None:
        return
    parts = callback.data.split(":")
    book_id = int(parts[2])
    page = int(parts[3])
    ok, msg = await retire_book(session, book_id)
    await callback.answer(msg, show_alert=True)
    if ok and callback.message:
        items, total = await list_books(session, offset=max(0, page) * 8, limit=8)
        total_pages = max(1, math.ceil(total / 8))
        page = min(page, total_pages - 1)
        await callback.message.edit_text(
            f"✏️ <b>Edit Existing Book</b> ({total} books)\nSelect a book or tap Search:",
            parse_mode="HTML",
            reply_markup=admin_edit_book_list_kb(items, page, total_pages),
        )
