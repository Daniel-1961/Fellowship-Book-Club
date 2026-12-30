from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class RegistrationState(StatesGroup):
    full_name = State()
    phone = State()


class SearchState(StatesGroup):
    query = State()


class ContributeState(StatesGroup):
    title_original = State()
    author = State()
    ownership_type = State()
    cover_photo = State()
    confirm = State()


class AdminState(StatesGroup):
    decline_loan_reason = State()
    decline_contrib_reason = State()
    add_title_original = State()
    add_title_english = State()
    add_author = State()
    add_language = State()
    add_category = State()
    add_edition_notes = State()
    add_copies = State()
    edit_book_search = State()
    edit_book_value = State()
    edit_book_photo = State()
    bs_capture_input = State()
