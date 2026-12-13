from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import BTN_MY_BOOKS, my_loan_kb
from app.bot.utils import h, notify_admins
from app.config import Settings
from app.db.models import LoanStatus
from app.services.contribution_service import list_user_contributions
from app.services.loan_service import (
    cancel_borrow_request,
    get_user_active_loan,
    get_user_loan_history,
    renew_loan,
)
from app.services.user_service import get_user_by_telegram_id

router = Router(name="my_books")


@router.message(F.text == BTN_MY_BOOKS)
async def show_my_books(
    message: Message, state: FSMContext, session: AsyncSession, settings: Settings
) -> None:
    await state.clear()
    tg_user = message.from_user
    if tg_user is None:
        return
    user = await get_user_by_telegram_id(session, tg_user.id)
    if user is None:
        await message.answer("Please run /start to register first.")
        return

    active = await get_user_active_loan(session, user.id)
    history = await get_user_loan_history(session, user.id, limit=5)
    contribs = await list_user_contributions(session, user.id)

    if active is not None:
        lines = [
            f"📖 <b>Your Current Book ({h(active.loan_code)})</b>",
            f"📘 <b>[{h(active.book.book_code)}]</b> {h(active.book.title_original)}",
            f"📌 <b>Status:</b> <code>{h(active.status.upper())}</code>",
        ]
        if active.status == LoanStatus.PENDING.value:
            lines.append("⏳ Waiting for an admin to approve your request.")
        elif active.status == LoanStatus.APPROVED.value:
            lines.append("📦 Approved! Ready for physical pickup from the fellowship admin.")
        elif active.status == LoanStatus.BORROWED.value:
            if active.borrowed_at:
                lines.append(f"📅 <b>Borrowed:</b> {active.borrowed_at.strftime('%Y-%m-%d')}")
            if active.due_at:
                lines.append(f"⏰ <b>Due Date:</b> {active.due_at.strftime('%Y-%m-%d')}")
            lines.append(f"🔄 <b>Renewals used:</b> {active.renewed_count}/{settings.MAX_RENEWALS}")

        can_renew = (
            active.status == LoanStatus.BORROWED.value
            and active.renewed_count < settings.MAX_RENEWALS
        )
        await message.answer(
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=my_loan_kb(active.id, active.status, can_renew=can_renew),
        )
    else:
        await message.answer(
            "📖 <b>Your Current Book:</b> None\n"
            "You have no active borrows or pending requests. Use <b>📚 Browse Books</b> to pick a book!",
            parse_mode="HTML",
        )

    past = [ln for ln in history if active is None or ln.id != active.id]
    if past:
        hist_lines = ["🕒 <b>Recent Borrow History:</b>"]
        for ln in past:
            hist_lines.append(
                f"• [{h(ln.book.book_code)}] {h(ln.book.title_original)} — <code>{h(ln.status)}</code>"
            )
        await message.answer("\n".join(hist_lines), parse_mode="HTML")

    if contribs:
        c_lines = ["🎁 <b>Your Contributed Books:</b>"]
        for c in contribs[:5]:
            code_part = f"[{h(c.created_book.book_code)}] " if c.created_book else ""
            c_lines.append(f"• {code_part}{h(c.title_original)} — <code>{h(c.status)}</code>")
        await message.answer("\n".join(c_lines), parse_mode="HTML")


@router.callback_query(F.data.startswith("my:cancel:"))
async def handle_cancel_request(
    callback: CallbackQuery, session: AsyncSession
) -> None:
    user = await get_user_by_telegram_id(session, callback.from_user.id)
    if user is None:
        await callback.answer("Please register first.", show_alert=True)
        return

    loan_id = int(callback.data.split(":")[2])
    res = await cancel_borrow_request(session, loan_id, user.id)
    await callback.answer(res.message, show_alert=True)
    if res.ok and callback.message and res.loan:
        await callback.message.edit_text(
            f"❌ Cancelled request <b>{h(res.loan.loan_code)}</b> for "
            f"<b>[{h(res.loan.book.book_code)}]</b> {h(res.loan.book.title_original)}.",
            parse_mode="HTML",
        )
        await notify_admins(
            bot=callback.bot,
            session=session,
            text=(
                f"ℹ️ <b>Borrow Request Cancelled</b>\n"
                f"Loan: {h(res.loan.loan_code)} ([{h(res.loan.book.book_code)}] {h(res.loan.book.title_original)})\n"
                f"By: {h(user.full_name)}"
            ),
        )


@router.callback_query(F.data.startswith("my:renew:"))
async def handle_renew_loan(
    callback: CallbackQuery, session: AsyncSession, settings: Settings
) -> None:
    user = await get_user_by_telegram_id(session, callback.from_user.id)
    if user is None:
        await callback.answer("Please register first.", show_alert=True)
        return

    loan_id = int(callback.data.split(":")[2])
    res = await renew_loan(
        session=session,
        loan_id=loan_id,
        user_id=user.id,
        loan_days=settings.LOAN_DAYS,
        max_renewals=settings.MAX_RENEWALS,
    )
    await callback.answer(res.message, show_alert=True)
    if res.ok and res.loan and callback.message:
        due_str = res.loan.due_at.strftime("%Y-%m-%d") if res.loan.due_at else "N/A"
        await callback.message.edit_text(
            f"🔄 <b>Loan Renewed ({h(res.loan.loan_code)})</b>\n"
            f"📘 <b>[{h(res.loan.book.book_code)}]</b> {h(res.loan.book.title_original)}\n"
            f"⏰ <b>New Due Date:</b> {due_str}",
            parse_mode="HTML",
        )
