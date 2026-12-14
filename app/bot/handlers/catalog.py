from __future__ import annotations

import math

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import (
    BTN_BROWSE,
    BTN_BROWSE_AUTHOR,
    BTN_BROWSE_CAT,
    BTN_SEARCH,
    admin_loan_action_kb,
    author_books_kb,
    author_language_picker_kb,
    author_list_kb,
    book_detail_kb,
    catalog_list_kb,
    category_picker_kb,
    language_picker_kb,
    main_menu_kb,
)
from app.bot.states import SearchState
from app.bot.utils import format_book_card, format_loan_admin_card, h, notify_admins
from app.config import Settings
from app.services.catalog_service import (
    get_author_language_counts,
    get_book_with_availability,
    get_category_counts,
    get_category_label,
    get_language_counts,
    list_authors_by_language,
    list_books,
    list_books_by_author_key,
)
from app.services.loan_service import (
    create_borrow_request,
    get_user_active_loan,
    is_user_on_waitlist,
    toggle_waitlist,
)
from app.services.user_service import get_user_by_telegram_id

router = Router(name="catalog")

PAGE_SIZE = 8


async def _render_catalog_page(
    session: AsyncSession,
    lang_filter: str,
    avail_only: bool,
    cat_filter: str,
    page: int,
    search: str | None = None,
):
    offset = max(0, page) * PAGE_SIZE
    items, total = await list_books(
        session=session,
        language_filter=None if lang_filter == "All" else lang_filter,
        available_only=avail_only,
        category_filter=cat_filter,
        search=search,
        offset=offset,
        limit=PAGE_SIZE,
    )
    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(page, total_pages - 1)

    if search:
        header = f"🔍 <b>Search results for:</b> <code>{h(search)}</code> ({total} found)"
    else:
        tags = [h(lang_filter)]
        if cat_filter != "all":
            tags.append(h(get_category_label(cat_filter)))
        if avail_only:
            tags.append("Available Only")
        header = f"📚 <b>Book Catalog</b> ({' • '.join(tags)} — {total} books)"

    if not items:
        text = f"{header}\n\nNo matching books found."
    else:
        text = f"{header}\nTap a book below to view details or request to borrow:"

    kb = catalog_list_kb(
        items=items,
        lang_filter=lang_filter,
        avail_only=avail_only,
        cat_filter=cat_filter,
        page=page,
        total_pages=total_pages,
        search_active=bool(search),
    )
    return text, kb


@router.message(F.text == BTN_BROWSE)
async def browse_books(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    await state.clear()
    tg_user = message.from_user
    if tg_user is None:
        return
    user = await get_user_by_telegram_id(session, tg_user.id)
    if user is None:
        await message.answer("Please run /start to register first.")
        return

    counts = await get_language_counts(session)
    await message.answer(
        "📚 <b>Browse Books</b>\nChoose a language to view books:",
        parse_mode="HTML",
        reply_markup=language_picker_kb(counts),
    )


@router.callback_query(F.data == "cat:langs")
async def open_language_picker(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    counts = await get_language_counts(session)
    text = "📚 <b>Browse Books</b>\nChoose a language to view books:"
    kb = language_picker_kb(counts)
    if callback.message:
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(text, parse_mode="HTML", reply_markup=kb)
        else:
            await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


@router.message(F.text == BTN_BROWSE_CAT)
async def browse_by_category(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    await state.clear()
    tg_user = message.from_user
    if tg_user is None:
        return
    user = await get_user_by_telegram_id(session, tg_user.id)
    if user is None:
        await message.answer("Please run /start to register first.")
        return

    categories = await get_category_counts(session)
    await message.answer(
        "🗂 <b>Browse by Category</b>\nChoose a category below:",
        parse_mode="HTML",
        reply_markup=category_picker_kb(categories, "All", False),
    )


@router.message(F.text == BTN_BROWSE_AUTHOR)
async def browse_by_author(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    await state.clear()
    tg_user = message.from_user
    if tg_user is None:
        return
    user = await get_user_by_telegram_id(session, tg_user.id)
    if user is None:
        await message.answer("Please run /start to register first.")
        return

    counts = await get_author_language_counts(session)
    await message.answer(
        "✍️ <b>Browse by Author</b>\nChoose an author language:",
        parse_mode="HTML",
        reply_markup=author_language_picker_kb(counts),
    )


@router.callback_query(F.data == "auth:langs")
async def open_author_language_picker(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    counts = await get_author_language_counts(session)
    text = "✍️ <b>Browse by Author</b>\nChoose an author language:"
    kb = author_language_picker_kb(counts)
    if callback.message:
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(text, parse_mode="HTML", reply_markup=kb)
        else:
            await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("auth:list:"))
async def list_authors_page(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    parts = callback.data.split(":")
    lang = parts[2]
    page = int(parts[3])

    authors, total = await list_authors_by_language(
        session, lang=lang, offset=max(0, page) * PAGE_SIZE, limit=PAGE_SIZE
    )
    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(page, total_pages - 1)

    text = f"✍️ <b>{h(lang)} Authors</b> ({total})\nSelect an author to view their books:"
    kb = author_list_kb(authors, lang, page, total_pages)
    if callback.message:
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(text, parse_mode="HTML", reply_markup=kb)
        else:
            await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("auth:sel:"))
async def list_author_books_page(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    parts = callback.data.split(":")
    lang = parts[2]
    author_key = parts[3]
    page = int(parts[4])

    author_name, items, total = await list_books_by_author_key(
        session, lang=lang, author_key=author_key, offset=max(0, page) * PAGE_SIZE, limit=PAGE_SIZE
    )
    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(page, total_pages - 1)

    if not items:
        text = "✍️ No books found for this author."
    else:
        text = (
            f"✍️ <b>{h(author_name)}</b> ({total} book(s))\n"
            "Tap a book below to view details or request to borrow:"
        )
    kb = author_books_kb(items, lang, author_key, page, total_pages)
    if callback.message:
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(text, parse_mode="HTML", reply_markup=kb)
        else:
            await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


@router.message(F.text == BTN_SEARCH)
async def start_search(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    tg_user = message.from_user
    if tg_user is None:
        return
    user = await get_user_by_telegram_id(session, tg_user.id)
    if user is None:
        await message.answer("Please run /start to register first.")
        return

    await state.set_state(SearchState.query)
    await message.answer(
        "🔍 Enter a <b>Book ID</b> (e.g. <code>BK-001</code>), <b>title</b> (Amharic or English), "
        "<b>author</b>, or <b>category</b>:\n"
        "<i>(Send /cancel to go back)</i>",
        parse_mode="HTML",
    )


@router.message(SearchState.query)
async def handle_search_query(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    query = (message.text or "").strip()
    if not query:
        await message.answer("Please type a search term, or /cancel to exit search.")
        return

    await state.update_data(search_query=query)
    await state.set_state(None)
    text, kb = await _render_catalog_page(session, "All", False, "all", 0, search=query)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "noop")
async def noop_callback(callback: CallbackQuery) -> None:
    await callback.answer()


@router.callback_query(F.data.startswith("cat:cats:"))
async def open_category_picker(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    parts = callback.data.split(":")
    lang_filter = parts[2]
    avail_only = bool(int(parts[3]))
    categories = await get_category_counts(session)
    if callback.message:
        await callback.message.edit_text(
            "🗂 <b>Browse by Category</b>\nChoose a category below:",
            parse_mode="HTML",
            reply_markup=category_picker_kb(categories, lang_filter, avail_only),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("cat:list:"))
async def paginate_catalog(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    parts = callback.data.split(":")
    lang_filter = parts[2]
    avail_only = bool(int(parts[3]))
    cat_filter = parts[4]
    page = int(parts[5])

    text, kb = await _render_catalog_page(session, lang_filter, avail_only, cat_filter, page)
    if callback.message:
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(text, parse_mode="HTML", reply_markup=kb)
        else:
            await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("cat:spage:"))
async def paginate_search(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    page = int(callback.data.split(":")[2])
    data = await state.get_data()
    query = data.get("search_query", "")
    text, kb = await _render_catalog_page(session, "All", False, "all", page, search=query)
    if callback.message:
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(text, parse_mode="HTML", reply_markup=kb)
        else:
            await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


async def _send_book_detail(
    callback: CallbackQuery,
    session: AsyncSession,
    book_id: int,
    back_cb: str,
) -> None:
    user = await get_user_by_telegram_id(session, callback.from_user.id)
    if user is None:
        await callback.answer("Please run /start to register first.", show_alert=True)
        return

    avail = await get_book_with_availability(session, book_id)
    if avail is None:
        await callback.answer("Book not found.", show_alert=True)
        return

    active_loan = await get_user_active_loan(session, user.id)
    on_wl = await is_user_on_waitlist(session, book_id, user.id)

    card_text = format_book_card(avail)
    if active_loan is not None and avail.is_available:
        card_text += (
            f"\n\n⚠️ <i>You already have an active book/request "
            f"({h(active_loan.book.book_code)} — {h(active_loan.status)}). "
            f"Only 1 book is allowed at a time.</i>"
        )

    kb = book_detail_kb(
        book_id=book_id,
        is_available=avail.is_available,
        has_active_loan=active_loan is not None,
        on_waitlist=on_wl,
        back_callback=back_cb,
    )

    if callback.message:
        if avail.book.cover_file_id:
            await callback.message.delete()
            await callback.message.answer_photo(
                photo=avail.book.cover_file_id,
                caption=card_text[:1024],
                parse_mode="HTML",
                reply_markup=kb,
            )
        else:
            await callback.message.edit_text(
                card_text, parse_mode="HTML", reply_markup=kb
            )
    await callback.answer()


@router.callback_query(F.data.startswith("cat:view:"))
async def view_book_detail(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    parts = callback.data.split(":")
    book_id = int(parts[2])
    lang_filter = parts[3]
    avail_only = parts[4]
    cat_filter = parts[5]
    page = parts[6]
    from_search = parts[7] if len(parts) > 7 else "0"

    back_cb = (
        f"cat:spage:{page}"
        if from_search == "1"
        else f"cat:list:{lang_filter}:{avail_only}:{cat_filter}:{page}"
    )
    await _send_book_detail(callback, session, book_id, back_cb)


@router.callback_query(F.data.startswith("auth:view:"))
async def view_author_book_detail(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    parts = callback.data.split(":")
    book_id = int(parts[2])
    lang = parts[3]
    author_key = parts[4]
    page = parts[5]
    await _send_book_detail(
        callback, session, book_id, f"auth:sel:{lang}:{author_key}:{page}"
    )


@router.callback_query(F.data.startswith("loan:req:"))
async def request_borrow(
    callback: CallbackQuery, session: AsyncSession, settings: Settings
) -> None:
    tg_user = callback.from_user
    user = await get_user_by_telegram_id(session, tg_user.id)
    if user is None:
        await callback.answer("Please run /start to register first.", show_alert=True)
        return

    book_id = int(callback.data.split(":")[2])
    res = await create_borrow_request(session, user.id, book_id)
    if not res.ok or res.loan is None:
        await callback.answer(res.message[:190], show_alert=True)
        return

    loan = res.loan
    await callback.answer("Request sent to admins!", show_alert=False)

    confirm_text = (
        f"✅ <b>Borrow Request Submitted ({h(loan.loan_code)})</b>\n\n"
        f"📘 <b>[{h(loan.book.book_code)}]</b> {h(loan.book.title_original)}\n"
        f"⏳ Status: <b>Pending Admin Approval</b>\n\n"
        f"An admin will review your request soon. Standard lending period is {settings.LOAN_DAYS} days from pickup."
    )
    if callback.message:
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(confirm_text, parse_mode="HTML")
        else:
            await callback.message.edit_text(confirm_text, parse_mode="HTML")

    admin_text = "📥 <b>New Borrow Request!</b>\n\n" + format_loan_admin_card(loan)
    await notify_admins(
        bot=callback.bot,
        session=session,
        text=admin_text,
        reply_markup=admin_loan_action_kb(loan.id, loan.status),
    )


@router.callback_query(F.data.startswith("loan:wl:"))
async def handle_waitlist(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    user = await get_user_by_telegram_id(session, callback.from_user.id)
    if user is None:
        await callback.answer("Please run /start first.", show_alert=True)
        return

    book_id = int(callback.data.split(":")[2])
    added, msg = await toggle_waitlist(session, book_id, user.id)
    await callback.answer(msg, show_alert=True)

    avail = await get_book_with_availability(session, book_id)
    if avail and callback.message:
        active_loan = await get_user_active_loan(session, user.id)
        kb = book_detail_kb(
            book_id=book_id,
            is_available=avail.is_available,
            has_active_loan=active_loan is not None,
            on_waitlist=added,
            back_callback="cat:list:All:0:all:0",
        )
        await callback.message.edit_reply_markup(reply_markup=kb)
