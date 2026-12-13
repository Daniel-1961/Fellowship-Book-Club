from __future__ import annotations

import logging
from datetime import timedelta

from aiogram import Bot
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Loan, LoanStatus, utcnow
from app.services.user_service import get_all_admins

logger = logging.getLogger(__name__)


async def process_due_reminders(
    bot: Bot,
    session: AsyncSession,
    reminder_days_before: int = 3,
) -> dict[str, int]:
    """Send 30-day due reminders (upcoming + overdue) to borrowers and an overdue digest to admins."""
    now = utcnow()
    upcoming_cutoff = now + timedelta(days=reminder_days_before)

    result = await session.execute(
        select(Loan)
        .options(selectinload(Loan.book), selectinload(Loan.user))
        .where(Loan.status == LoanStatus.BORROWED.value, Loan.due_at.is_not(None))
    )
    loans = list(result.scalars().all())

    upcoming_sent = 0
    overdue_sent = 0
    overdue_lines: list[str] = []

    for loan in loans:
        if loan.due_at is None or loan.user is None or loan.book is None:
            continue

        # 1. Overdue loans
        if loan.due_at <= now:
            days_overdue = max(1, (now - loan.due_at).days)
            overdue_lines.append(
                f"• <b>{loan.book.book_code}</b> — {loan.book.title_original}\n"
                f"  Borrower: {loan.user.full_name} ({loan.user.phone}) • <b>{days_overdue}d overdue</b>"
            )
            should_ping_borrower = (
                loan.last_overdue_reminder_at is None
                or (now - loan.last_overdue_reminder_at) >= timedelta(hours=23)
            )
            if should_ping_borrower:
                try:
                    await bot.send_message(
                        chat_id=loan.user.telegram_id,
                        text=(
                            f"⏰ <b>Book Return Reminder (Overdue)</b>\n\n"
                            f"Book: <b>{loan.book.book_code}</b> — {loan.book.title_original}\n"
                            f"Due Date: <b>{loan.due_at.strftime('%Y-%m-%d')}</b> ({days_overdue} day(s) ago)\n\n"
                            "Please return the book at your earliest convenience or check <b>My Books</b> to see if a renewal is available."
                        ),
                        parse_mode="HTML",
                    )
                    loan.last_overdue_reminder_at = now
                    overdue_sent += 1
                except Exception as exc:
                    logger.warning("Failed overdue reminder to %s: %s", loan.user.telegram_id, exc)

        # 2. Upcoming due reminders (e.g. within 3 days before the 30-day due date)
        elif loan.due_at <= upcoming_cutoff and not loan.upcoming_reminder_sent:
            days_left = max(1, (loan.due_at - now).days + 1)
            try:
                await bot.send_message(
                    chat_id=loan.user.telegram_id,
                    text=(
                        f"📅 <b>Book Due Soon ({days_left} day(s) left)</b>\n\n"
                        f"Book: <b>{loan.book.book_code}</b> — {loan.book.title_original}\n"
                        f"Due Date: <b>{loan.due_at.strftime('%Y-%m-%d')}</b>\n\n"
                        "Please prepare to return it to the fellowship, or tap <b>My Books</b> to renew if eligible."
                    ),
                    parse_mode="HTML",
                )
                loan.upcoming_reminder_sent = True
                upcoming_sent += 1
            except Exception as exc:
                logger.warning("Failed upcoming reminder to %s: %s", loan.user.telegram_id, exc)

    admin_notified = 0
    if overdue_lines:
        admins = await get_all_admins(session)
        digest = (
            "📋 <b>Daily Overdue Books Summary</b>\n\n"
            + "\n".join(overdue_lines)
        )
        for admin in admins:
            try:
                await bot.send_message(
                    chat_id=admin.telegram_id,
                    text=digest[:4000],
                    parse_mode="HTML",
                )
                admin_notified += 1
            except Exception as exc:
                logger.warning("Failed overdue digest to admin %s: %s", admin.telegram_id, exc)

    await session.commit()
    return {
        "upcoming_sent": upcoming_sent,
        "overdue_sent": overdue_sent,
        "admin_notified": admin_notified,
    }
