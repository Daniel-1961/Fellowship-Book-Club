from __future__ import annotations

import asyncio
import html
import logging
from typing import Any

from aiogram import Bot
from aiogram.types import BotCommand, BotCommandScopeChat, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Book, Contribution, Loan, User
from app.services.catalog_service import BookAvailability
from app.services.user_service import get_all_admins

logger = logging.getLogger(__name__)

MEMBER_COMMANDS = [
    BotCommand(command="start", description="Start / Register"),
    BotCommand(command="menu", description="Open main menu"),
    BotCommand(command="cancel", description="Cancel current form"),
]

ADMIN_COMMANDS = [
    BotCommand(command="start", description="Start / Register"),
    BotCommand(command="menu", description="Open main menu"),
    BotCommand(command="admin", description="Open admin panel"),
    BotCommand(command="cancel", description="Cancel current form"),
]


async def sync_user_commands(bot: Bot, telegram_id: int, is_admin: bool) -> None:
    """Show /admin only in admins' chat command menu; ordinary users get MEMBER_COMMANDS."""
    scope = BotCommandScopeChat(chat_id=telegram_id)
    try:
        if is_admin:
            await bot.set_my_commands(ADMIN_COMMANDS, scope=scope)
        else:
            await bot.delete_my_commands(scope=scope)
    except Exception as exc:
        logger.debug("Could not sync commands for %s: %s", telegram_id, exc)


def h(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def split_text_chunks(text: str, max_len: int = 3400) -> list[str]:
    """Split plain text cleanly at paragraph or line boundaries for Telegram limits."""
    text = (text or "").strip()
    if len(text) <= max_len:
        return [text] if text else [""]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_len:
        split_at = remaining.rfind("\n\n", 0, max_len)
        if split_at < max_len // 3:
            split_at = remaining.rfind("\n", 0, max_len)
        if split_at < max_len // 3:
            split_at = remaining.rfind(" ", 0, max_len)
        if split_at <= 0:
            split_at = max_len
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


def format_book_card(avail: BookAvailability) -> str:
    book: Book = avail.book
    status_icon = "✅" if avail.is_available else "⏳"
    status_text = (
        f"Available ({avail.available_copies}/{book.total_copies} copies)"
        if avail.is_available
        else f"Currently Out (0/{book.total_copies} available)"
    )

    lines = [
        f"📘 <b>[{h(book.book_code)}] {h(book.title_original)}</b>",
    ]
    if book.title_english and book.title_english.strip().lower() != book.title_original.strip().lower():
        lines.append(f"🔤 <i>{h(book.title_english)}</i>")

    lines.extend([
        f"✍️ <b>Author:</b> {h(book.author)}",
        f"🌐 <b>Language:</b> {h(book.language)}",
        f"🏷 <b>Category:</b> {h(book.category)}",
    ])
    if book.edition_notes:
        lines.append(f"📝 <b>Notes:</b> {h(book.edition_notes)}")
    lines.append(f"{status_icon} <b>Status:</b> {status_text}")
    return "\n".join(lines)


def format_loan_admin_card(loan: Loan) -> str:
    user: User = loan.user
    book: Book = loan.book
    handle = f"@{user.username}" if user.username else "no username"

    lines = [
        f"📋 <b>Loan {h(loan.loan_code)}</b> — <code>{h(loan.status.upper())}</code>",
        f"📘 <b>[{h(book.book_code)}]</b> {h(book.title_original)}",
        f"👤 <b>Member:</b> {h(user.full_name)} ({h(handle)})",
        f"📞 <b>Phone:</b> {h(user.phone)}",
    ]
    if loan.borrowed_at:
        lines.append(f"📅 <b>Borrowed:</b> {loan.borrowed_at.strftime('%Y-%m-%d')}")
    if loan.due_at:
        lines.append(f"⏰ <b>Due Date:</b> {loan.due_at.strftime('%Y-%m-%d')}")
    if loan.renewed_count:
        lines.append(f"🔄 <b>Renewed:</b> {loan.renewed_count}x")
    if loan.condition_notes:
        lines.append(f"📝 <b>Notes:</b> {h(loan.condition_notes)}")
    return "\n".join(lines)


def format_contribution_card(contrib: Contribution) -> str:
    user = contrib.contributor
    handle = f"@{user.username}" if user and user.username else "no username"
    lines = [
        f"🎁 <b>Book Contribution #{contrib.id}</b> — <code>{h(contrib.status.upper())}</code>",
        f"📘 <b>Title:</b> {h(contrib.title_original)}",
    ]
    if contrib.title_english:
        lines.append(f"🔤 <b>English/Translit:</b> {h(contrib.title_english)}")
    lines.extend([
        f"✍️ <b>Author:</b> {h(contrib.author)}",
        f"🌐 <b>Language:</b> {h(contrib.language)}",
        f"🏷 <b>Category:</b> {h(contrib.category)}",
        f"📦 <b>Type:</b> {h(contrib.ownership_type.title())} | <b>Condition:</b> {h(contrib.condition)}",
    ])
    if contrib.note:
        lines.append(f"📝 <b>Note:</b> {h(contrib.note)}")
    if user:
        lines.append(f"👤 <b>From:</b> {h(user.full_name)} ({h(user.phone)}, {h(handle)})")
    return "\n".join(lines)


async def notify_admins(
    bot: Bot,
    session: AsyncSession,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    photo_file_id: str | None = None,
) -> None:
    admins = await get_all_admins(session)
    if not admins:
        return

    async def _send(admin_tg_id: int) -> None:
        try:
            if photo_file_id:
                await bot.send_photo(
                    chat_id=admin_tg_id,
                    photo=photo_file_id,
                    caption=text[:1024],
                    parse_mode="HTML",
                    reply_markup=reply_markup,
                )
            else:
                await bot.send_message(
                    chat_id=admin_tg_id,
                    text=text,
                    parse_mode="HTML",
                    reply_markup=reply_markup,
                )
        except Exception as exc:
            logger.warning("Could not notify admin %s: %s", admin_tg_id, exc)

    await asyncio.gather(*(_send(admin.telegram_id) for admin in admins))
