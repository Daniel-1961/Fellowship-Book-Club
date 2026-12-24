from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from app.db.models import LoanStatus, OwnershipType, User, UserRole
from app.services.catalog_service import BookAvailability

BTN_BROWSE = "Browse Books"
BTN_BROWSE_CAT = "Browse by Category"
BTN_BROWSE_AUTHOR = "Browse by Author"
BTN_SEARCH = "Search Books"
BTN_MY_BOOKS = "My Books"
BTN_CONTRIBUTE = "Contribute a Book"
BTN_BS_RESOURCES = "BS-Team Resources"
BTN_RULES = "Club Rules"
BTN_ADMIN = "Admin Panel"


def main_menu_kb(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=BTN_BROWSE), KeyboardButton(text=BTN_BROWSE_CAT)],
        [KeyboardButton(text=BTN_BROWSE_AUTHOR), KeyboardButton(text=BTN_SEARCH)],
        [KeyboardButton(text=BTN_MY_BOOKS), KeyboardButton(text=BTN_CONTRIBUTE)],
        [KeyboardButton(text=BTN_BS_RESOURCES), KeyboardButton(text=BTN_RULES)],
    ]
    if is_admin:
        rows.append([KeyboardButton(text=BTN_ADMIN)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def phone_request_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Share My Phone Number", request_contact=True)],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def language_picker_kb(counts: dict[str, int]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="🌐 All Books",
                callback_data="cat:list:All:0:all:0",
            )
        ],
        [
            InlineKeyboardButton(
                text="🇪🇹 Amharic",
                callback_data="cat:list:Amharic:0:all:0",
            ),
            InlineKeyboardButton(
                text="🇬🇧 English",
                callback_data="cat:list:English:0:all:0",
            ),
        ],
    ]
    if counts.get("Bilingual", 0) > 0:
        rows.append([
            InlineKeyboardButton(
                text="🔀 Bilingual",
                callback_data="cat:list:Bilingual:0:all:0",
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def catalog_list_kb(
    items: list[BookAvailability],
    lang_filter: str,
    avail_only: bool,
    cat_filter: str,
    page: int,
    total_pages: int,
    search_active: bool = False,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    for item in items:
        b = item.book
        short_title = b.title_original[:48] + ("…" if len(b.title_original) > 48 else "")
        rows.append([
            InlineKeyboardButton(
                text=short_title,
                callback_data=(
                    f"cat:view:{b.id}:{lang_filter}:{int(avail_only)}:"
                    f"{cat_filter}:{page}:{int(search_active)}"
                ),
            )
        ])

    nav_row: list[InlineKeyboardButton] = []
    prefix = (
        "cat:spage"
        if search_active
        else f"cat:list:{lang_filter}:{int(avail_only)}:{cat_filter}"
    )
    if page > 0:
        nav_row.append(
            InlineKeyboardButton(text="Prev", callback_data=f"{prefix}:{page - 1}")
        )
    if total_pages > 1:
        nav_row.append(
            InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop")
        )
    if page + 1 < total_pages:
        nav_row.append(
            InlineKeyboardButton(text="Next", callback_data=f"{prefix}:{page + 1}")
        )
    if nav_row:
        rows.append(nav_row)

    if not search_active:
        avail_lbl = "Available Only: ON" if avail_only else "Available Only"
        switch_btn = (
            InlineKeyboardButton(text="Change Language", callback_data="cat:langs")
            if cat_filter == "all"
            else InlineKeyboardButton(
                text="Change Category",
                callback_data=f"cat:cats:{lang_filter}:{int(avail_only)}",
            )
        )
        rows.append([
            InlineKeyboardButton(
                text=avail_lbl,
                callback_data=f"cat:list:{lang_filter}:{int(not avail_only)}:{cat_filter}:0",
            ),
            switch_btn,
        ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


def category_picker_kb(
    categories: list[tuple[str, str, int]],
    lang_filter: str,
    avail_only: bool,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="All Categories",
                callback_data=f"cat:list:{lang_filter}:{int(avail_only)}:all:0",
            )
        ]
    ]
    for cat_key, label, _count in categories:
        rows.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"cat:list:{lang_filter}:{int(avail_only)}:{cat_key}:0",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="Back to Books",
            callback_data=f"cat:list:{lang_filter}:{int(avail_only)}:all:0",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def author_language_picker_kb(counts: dict[str, int]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🇪🇹 Amharic",
                    callback_data="auth:list:Amharic:0",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🇬🇧 English",
                    callback_data="auth:list:English:0",
                ),
            ],
        ]
    )


def author_list_kb(
    authors: list[tuple[str, str, int]],
    lang: str,
    page: int,
    total_pages: int,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for author_key, name, _count in authors:
        short_name = name[:42] + ("…" if len(name) > 42 else "")
        rows.append([
            InlineKeyboardButton(
                text=short_name,
                callback_data=f"auth:sel:{lang}:{author_key}:0",
            )
        ])

    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(
            InlineKeyboardButton(text="Prev", callback_data=f"auth:list:{lang}:{page - 1}")
        )
    if total_pages > 1:
        nav_row.append(
            InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop")
        )
    if page + 1 < total_pages:
        nav_row.append(
            InlineKeyboardButton(text="Next", callback_data=f"auth:list:{lang}:{page + 1}")
        )
    if nav_row:
        rows.append(nav_row)

    rows.append([
        InlineKeyboardButton(text="Change Language", callback_data="auth:langs")
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def author_books_kb(
    items: list[BookAvailability],
    lang: str,
    author_key: str,
    page: int,
    total_pages: int,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in items:
        b = item.book
        short_title = b.title_original[:48] + ("…" if len(b.title_original) > 48 else "")
        rows.append([
            InlineKeyboardButton(
                text=short_title,
                callback_data=f"auth:view:{b.id}:{lang}:{author_key}:{page}",
            )
        ])

    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(
            InlineKeyboardButton(
                text="Prev", callback_data=f"auth:sel:{lang}:{author_key}:{page - 1}"
            )
        )
    if total_pages > 1:
        nav_row.append(
            InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop")
        )
    if page + 1 < total_pages:
        nav_row.append(
            InlineKeyboardButton(
                text="Next", callback_data=f"auth:sel:{lang}:{author_key}:{page + 1}"
            )
        )
    if nav_row:
        rows.append(nav_row)

    rows.append([
        InlineKeyboardButton(text="All Authors", callback_data=f"auth:list:{lang}:0"),
        InlineKeyboardButton(text="Change Language", callback_data="auth:langs"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def book_detail_kb(
    book_id: int,
    is_available: bool,
    has_active_loan: bool,
    on_waitlist: bool,
    back_callback: str,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if is_available:
        if not has_active_loan:
            rows.append([
                InlineKeyboardButton(
                    text="Request to Borrow",
                    callback_data=f"loan:req:{book_id}",
                )
            ])
    else:
        wl_text = "Leave Waitlist" if on_waitlist else "Notify Me When Available"
        rows.append([
            InlineKeyboardButton(text=wl_text, callback_data=f"loan:wl:{book_id}")
        ])

    rows.append([InlineKeyboardButton(text="Back to Catalog", callback_data=back_callback)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def my_loan_kb(loan_id: int, status: str, can_renew: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if status in (LoanStatus.PENDING.value, LoanStatus.APPROVED.value):
        rows.append([
            InlineKeyboardButton(
                text="Cancel Request",
                callback_data=f"my:cancel:{loan_id}",
            )
        ])
    elif status == LoanStatus.BORROWED.value and can_renew:
        rows.append([
            InlineKeyboardButton(
                text="Renew (+30 Days)",
                callback_data=f"my:renew:{loan_id}",
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def skip_inline_kb(field: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Skip", callback_data=f"contrib:skip:{field}")],
            [InlineKeyboardButton(text="Cancel", callback_data="contrib:cancel")],
        ]
    )


def contrib_language_kb(prefix: str = "contrib") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Amharic", callback_data=f"{prefix}:lang:Amharic"),
                InlineKeyboardButton(text="English", callback_data=f"{prefix}:lang:English"),
            ],
            [
                InlineKeyboardButton(
                    text="Amharic / English", callback_data=f"{prefix}:lang:Amharic / English"
                )
            ],
            [InlineKeyboardButton(text="Cancel", callback_data=f"{prefix}:cancel")],
        ]
    )


def contrib_ownership_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Donate Permanently",
                    callback_data=f"contrib:own:{OwnershipType.DONATED.value}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="Lend to Club Temporarily",
                    callback_data=f"contrib:own:{OwnershipType.LENT.value}",
                )
            ],
            [InlineKeyboardButton(text="Cancel", callback_data="contrib:cancel")],
        ]
    )


def contrib_condition_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="New", callback_data="contrib:cond:New"),
                InlineKeyboardButton(text="Good", callback_data="contrib:cond:Good"),
                InlineKeyboardButton(text="Fair", callback_data="contrib:cond:Fair"),
            ],
            [InlineKeyboardButton(text="Cancel", callback_data="contrib:cancel")],
        ]
    )


def contrib_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Submit Contribution", callback_data="contrib:submit"),
                InlineKeyboardButton(text="Cancel", callback_data="contrib:cancel"),
            ]
        ]
    )


def admin_panel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Pending Requests", callback_data="adm:pending"),
                InlineKeyboardButton(text="Ready for Pickup", callback_data="adm:pickup"),
            ],
            [
                InlineKeyboardButton(text="Who Has What?", callback_data="adm:borrowed"),
                InlineKeyboardButton(text="Contributions", callback_data="adm:contribs"),
            ],
            [
                InlineKeyboardButton(text="Library Summary", callback_data="adm:summary"),
                InlineKeyboardButton(text="Export Excel", callback_data="adm:export"),
            ],
            [
                InlineKeyboardButton(text="Add Book", callback_data="adm:addbook"),
                InlineKeyboardButton(text="Edit Book", callback_data="adm:editlist:0"),
            ],
            [
                InlineKeyboardButton(text="Members & Admins", callback_data="adm:members:0"),
            ],
        ]
    )


def admin_back_kb() -> InlineKeyboardMarkup:
    """Single 'Admin Menu' button for admin screens that would otherwise be dead ends."""
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Admin Menu", callback_data="adm:menu")]]
    )


def admin_edit_book_list_kb(
    items: list[BookAvailability],
    page: int,
    total_pages: int,
    search_active: bool = False,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="Search Book to Edit", callback_data="adm:editsrc")]
    ]
    for item in items:
        b = item.book
        short = b.title_original[:34] + ("…" if len(b.title_original) > 34 else "")
        rows.append([
            InlineKeyboardButton(
                text=f"[{b.book_code}] {short}",
                callback_data=f"adm:edit:{b.id}:{page}",
            )
        ])

    if not search_active:
        nav: list[InlineKeyboardButton] = []
        if page > 0:
            nav.append(
                InlineKeyboardButton(text="Prev", callback_data=f"adm:editlist:{page - 1}")
            )
        if total_pages > 1:
            nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop"))
        if page + 1 < total_pages:
            nav.append(
                InlineKeyboardButton(text="Next", callback_data=f"adm:editlist:{page + 1}")
            )
        if nav:
            rows.append(nav)
    else:
        rows.append([
            InlineKeyboardButton(text="Show All Books", callback_data="adm:editlist:0")
        ])

    rows.append([InlineKeyboardButton(text="Admin Menu", callback_data="adm:menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_edit_book_detail_kb(book_id: int, page: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Edit Author",
                    callback_data=f"adm:ef:{book_id}:author:{page}",
                ),
                InlineKeyboardButton(
                    text="Edit Category",
                    callback_data=f"adm:ef:{book_id}:category:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Title (Original)",
                    callback_data=f"adm:ef:{book_id}:title_original:{page}",
                ),
                InlineKeyboardButton(
                    text="Title (English)",
                    callback_data=f"adm:ef:{book_id}:title_english:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Language",
                    callback_data=f"adm:ef:{book_id}:language:{page}",
                ),
                InlineKeyboardButton(
                    text="Edition / Notes",
                    callback_data=f"adm:ef:{book_id}:edition_notes:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Copy (-1)",
                    callback_data=f"adm:ecopy:{book_id}:-1:{page}",
                ),
                InlineKeyboardButton(
                    text="Copy (+1)",
                    callback_data=f"adm:ecopy:{book_id}:1:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Cover Photo",
                    callback_data=f"adm:ef:{book_id}:cover_file_id:{page}",
                ),
                InlineKeyboardButton(
                    text="Remove Book",
                    callback_data=f"adm:eret:{book_id}:{page}",
                ),
            ],
            [
                InlineKeyboardButton(text="Book List", callback_data=f"adm:editlist:{page}"),
                InlineKeyboardButton(text="Admin Menu", callback_data="adm:menu"),
            ],
        ]
    )


def admin_edit_lang_kb(book_id: int, page: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Amharic", callback_data=f"adm:elang:{book_id}:Amharic:{page}"
                ),
                InlineKeyboardButton(
                    text="English", callback_data=f"adm:elang:{book_id}:English:{page}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Amharic / English",
                    callback_data=f"adm:elang:{book_id}:Amharic / English:{page}",
                )
            ],
            [InlineKeyboardButton(text="Back", callback_data=f"adm:edit:{book_id}:{page}")],
        ]
    )


def admin_retire_confirm_kb(book_id: int, page: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Yes, Remove Book",
                    callback_data=f"adm:eretok:{book_id}:{page}",
                ),
                InlineKeyboardButton(
                    text="Cancel",
                    callback_data=f"adm:edit:{book_id}:{page}",
                ),
            ]
        ]
    )


def admin_loan_action_kb(loan_id: int, status: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if status == LoanStatus.PENDING.value:
        rows.append([
            InlineKeyboardButton(text="Approve", callback_data=f"adm:lapp:{loan_id}"),
            InlineKeyboardButton(text="Decline", callback_data=f"adm:ldec:{loan_id}"),
        ])
    elif status == LoanStatus.APPROVED.value:
        rows.append([
            InlineKeyboardButton(text="Mark Picked Up", callback_data=f"adm:lpick:{loan_id}"),
        ])
    elif status == LoanStatus.BORROWED.value:
        rows.append([
            InlineKeyboardButton(text="Mark Returned", callback_data=f"adm:lret:{loan_id}"),
            InlineKeyboardButton(text="Send Reminder", callback_data=f"adm:lrem:{loan_id}"),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_contrib_action_kb(contrib_id: int, status: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if status == "pending":
        rows.append([
            InlineKeyboardButton(text="Approve", callback_data=f"adm:capp:{contrib_id}"),
            InlineKeyboardButton(
                text="Received & Add", callback_data=f"adm:crecv:{contrib_id}"
            ),
        ])
        rows.append([
            InlineKeyboardButton(text="Decline", callback_data=f"adm:cdec:{contrib_id}"),
        ])
    elif status == "approved":
        rows.append([
            InlineKeyboardButton(
                text="Mark Physically Received & Add to Catalog",
                callback_data=f"adm:crecv:{contrib_id}",
            )
        ])
        rows.append([
            InlineKeyboardButton(text="Decline", callback_data=f"adm:cdec:{contrib_id}"),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_members_kb(
    members: list[User], page: int, total_pages: int
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for member in members:
        if member.role == UserRole.ADMIN.value:
            btn_text = f"{member.full_name} (Admin -> Demote)"
            target_role = UserRole.MEMBER.value
        else:
            btn_text = f"{member.full_name} (Member -> Make Admin)"
            target_role = UserRole.ADMIN.value
        rows.append([
            InlineKeyboardButton(
                text=btn_text,
                callback_data=f"adm:role:{member.id}:{target_role}:{page}",
            )
        ])

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="Prev", callback_data=f"adm:members:{page - 1}"))
    if page + 1 < total_pages:
        nav.append(InlineKeyboardButton(text="Next", callback_data=f"adm:members:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(text="Admin Menu", callback_data="adm:menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- BS-Team Resources Keyboards (emoji-free buttons) ---


def bs_sections_kb(
    sections: list[tuple[str, str]],
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=label, callback_data=f"bs:sec:{sec_key}:0")]
        for sec_key, label in sections
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def bs_series_list_kb(
    series_items: list[tuple[int, str, int]],
    section: str,
    page: int,
    total_pages: int,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for rep_id, series_name, _part_cnt in series_items:
        short = series_name[:44] + ("…" if len(series_name) > 44 else "")
        rows.append([
            InlineKeyboardButton(
                text=short,
                callback_data=f"bs:ser:{rep_id}:0",
            )
        ])

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="Prev", callback_data=f"bs:sec:{section}:{page - 1}"))
    if total_pages > 1:
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop"))
    if page + 1 < total_pages:
        nav.append(InlineKeyboardButton(text="Next", callback_data=f"bs:sec:{section}:{page + 1}"))
    if nav:
        rows.append(nav)

    rows.append([InlineKeyboardButton(text="Back to BS Resources", callback_data="bs:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def bs_parts_list_kb(
    parts: list[tuple[int, str, int, list[str]]],
    section: str,
    ser_rep_id: int,
    page: int,
    total_pages: int,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for rep_id, part_key, _order, _types in parts:
        short = part_key[:44] + ("…" if len(part_key) > 44 else "")
        rows.append([
            InlineKeyboardButton(
                text=short,
                callback_data=f"bs:p:{rep_id}:{page}:{ser_rep_id}",
            )
        ])

    nav: list[InlineKeyboardButton] = []
    page_prefix = f"bs:ser:{ser_rep_id}" if ser_rep_id else f"bs:sec:{section}"
    if page > 0:
        nav.append(InlineKeyboardButton(text="Prev", callback_data=f"{page_prefix}:{page - 1}"))
    if total_pages > 1:
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop"))
    if page + 1 < total_pages:
        nav.append(InlineKeyboardButton(text="Next", callback_data=f"{page_prefix}:{page + 1}"))
    if nav:
        rows.append(nav)

    back_cb = f"bs:sec:{section}:0" if ser_rep_id else "bs:home"
    back_lbl = "Back to Topics" if ser_rep_id else "Back to BS Resources"
    rows.append([InlineKeyboardButton(text=back_lbl, callback_data=back_cb)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def bs_part_types_kb(
    items: list,
    type_labels: dict[str, str],
    section: str,
    ser_rep_id: int,
    page: int,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for res in items:
        label = type_labels.get(res.item_type, res.item_type.title())
        rows.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"bs:item:{res.id}:{page}:{ser_rep_id}",
            )
        ])
    back_cb = f"bs:ser:{ser_rep_id}:{page}" if ser_rep_id else f"bs:sec:{section}:{page}"
    rows.append([InlineKeyboardButton(text="Back to Parts", callback_data=back_cb)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def bs_resource_detail_kb(
    back_cb: str,
    home_cb: str = "bs:home",
    back_label: str = "Back",
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=back_label, callback_data=back_cb),
                InlineKeyboardButton(text="BS Resources", callback_data=home_cb),
            ]
        ]
    )
