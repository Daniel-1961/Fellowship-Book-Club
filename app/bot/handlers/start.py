from __future__ import annotations

import asyncio

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, ReplyKeyboardRemove
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import BTN_RULES, main_menu_kb, phone_request_kb
from app.bot.states import RegistrationState
from app.bot.utils import h, sync_user_commands
from app.config import Settings
from app.services.user_service import get_user_by_telegram_id, register_or_update_user

router = Router(name="start")


async def _exec(awaitable):
    return await awaitable


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    await state.clear()
    tg_user = message.from_user
    if tg_user is None:
        return

    existing = await get_user_by_telegram_id(session, tg_user.id)
    if existing is not None:
        # Keep admin role synced if added to ADMIN_IDS
        if tg_user.id in settings.admin_id_set and not existing.is_admin:
            existing = await register_or_update_user(
                session=session,
                telegram_id=tg_user.id,
                full_name=existing.full_name,
                username=tg_user.username,
                phone=existing.phone,
                bootstrap_admin_ids=settings.admin_id_set,
            )
        reply_coro = message.answer(
            f"Welcome back, <b>{h(existing.full_name)}</b>!\n"
            f"Use the menu below to browse books, check your loans, or contribute a book.",
            parse_mode="HTML",
            reply_markup=main_menu_kb(is_admin=existing.is_admin),
        )
        if existing.is_admin and message.bot:
            await asyncio.gather(
                _exec(reply_coro),
                sync_user_commands(message.bot, tg_user.id, is_admin=True),
            )
        else:
            await reply_coro
        return

    await state.set_state(RegistrationState.full_name)
    await message.answer(
        f"Welcome to the <b>{h(settings.CLUB_NAME)}</b> 📚\n\n"
        "Let's complete a quick 2-step registration so admins know who borrows each physical book.\n\n"
        "<b>Step 1/2:</b> Please type your <b>Full Name</b>:",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(RegistrationState.full_name)
async def process_full_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 2 or len(name) > 150:
        await message.answer("Please enter a valid full name (2–150 characters):")
        return

    await state.update_data(full_name=name)
    await state.set_state(RegistrationState.phone)
    await message.answer(
        "<b>Step 2/2:</b> Please share your <b>Phone Number</b> using the button below "
        "(or type it, e.g. <code>+251911223344</code>):",
        parse_mode="HTML",
        reply_markup=phone_request_kb(),
    )


@router.message(RegistrationState.phone)
async def process_phone(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    tg_user = message.from_user
    if tg_user is None:
        return

    if message.contact and message.contact.phone_number:
        phone = message.contact.phone_number.strip()
    else:
        phone = (message.text or "").strip()

    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) < 7 or len(phone) > 40:
        await message.answer(
            "Please tap <b>Share My Phone Number</b> or type a valid phone number:",
            parse_mode="HTML",
            reply_markup=phone_request_kb(),
        )
        return

    data = await state.get_data()
    full_name = data.get("full_name") or tg_user.full_name or "Member"

    user = await register_or_update_user(
        session=session,
        telegram_id=tg_user.id,
        full_name=full_name,
        username=tg_user.username,
        phone=phone,
        bootstrap_admin_ids=settings.admin_id_set,
    )
    await state.clear()

    reply_coro = message.answer(
        f"✅ Registration complete, <b>{h(user.full_name)}</b>!\n"
        "You can now browse available books, request to borrow, or contribute books right away.",
        parse_mode="HTML",
        reply_markup=main_menu_kb(is_admin=user.is_admin),
    )
    if user.is_admin and message.bot:
        await asyncio.gather(
            _exec(reply_coro),
            sync_user_commands(message.bot, tg_user.id, is_admin=True),
        )
    else:
        await reply_coro


@router.message(Command("menu"))
async def cmd_menu(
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
    await message.answer(
        "Main menu:",
        reply_markup=main_menu_kb(is_admin=user.is_admin),
    )


@router.message(Command("cancel"))
async def cmd_cancel(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    await state.clear()
    tg_user = message.from_user
    user = await get_user_by_telegram_id(session, tg_user.id) if tg_user else None
    await message.answer(
        "Action cancelled.",
        reply_markup=main_menu_kb(is_admin=bool(user and user.is_admin)),
    )


@router.message(F.text == BTN_RULES)
async def show_rules(message: Message, settings: Settings) -> None:
    await message.answer(
        f"📖 <b>{h(settings.CLUB_NAME)} — Sharing Rules</b>\n\n"
        "1. <b>Physical Books Only:</b> All catalog books are hard-copy books labeled with a "
        "Book ID sticker (e.g., <code>BK-001</code>) inside the front cover.\n"
        "2. <b>One Book at a Time:</b> A member may request or hold <b>only 1 book</b> at a time.\n"
        f"3. <b>Lending Period:</b> Standard loan duration is <b>{settings.LOAN_DAYS} days</b>, "
        f"renewable <b>{settings.MAX_RENEWALS} time</b> if no other member is on the waitlist.\n"
        "4. <b>Pickup & Return:</b> Borrowing requests are approved by an admin. The 30-day timer starts "
        "when the admin hands over the physical book.\n"
        "5. <b>Care & Respect:</b> Please keep books clean and return them on time so other fellowship members can enjoy them!",
        parse_mode="HTML",
    )
