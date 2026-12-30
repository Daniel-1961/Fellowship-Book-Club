from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import JSON


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class UserRole(StrEnum):
    MEMBER = "member"
    ADMIN = "admin"


class LoanStatus(StrEnum):
    PENDING = "pending"       # Member requested, awaiting admin approval
    APPROVED = "approved"     # Admin approved/reserved, awaiting physical pickup
    BORROWED = "borrowed"     # Physically handed over; 30-day clock running
    RETURNED = "returned"     # Physically returned to club
    DECLINED = "declined"     # Admin declined request
    CANCELLED = "cancelled"   # Member cancelled before pickup


ACTIVE_LOAN_STATUSES = (
    LoanStatus.PENDING.value,
    LoanStatus.APPROVED.value,
    LoanStatus.BORROWED.value,
)

RESERVED_OR_BORROWED_STATUSES = (
    LoanStatus.APPROVED.value,
    LoanStatus.BORROWED.value,
)


class ContributionStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    RECEIVED = "received"
    DECLINED = "declined"


class OwnershipType(StrEnum):
    CLUB = "club"
    DONATED = "donated"
    LENT = "lent"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    username: Mapped[str | None] = mapped_column(String(100), nullable=True)
    phone: Mapped[str] = mapped_column(String(50), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default=UserRole.MEMBER.value)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), default=utcnow
    )

    loans: Mapped[list["Loan"]] = relationship(
        "Loan", back_populates="user", foreign_keys="Loan.user_id"
    )
    contributions: Mapped[list["Contribution"]] = relationship(
        "Contribution", back_populates="contributor", foreign_keys="Contribution.contributor_id"
    )

    @property
    def is_admin(self) -> bool:
        return self.role == UserRole.ADMIN.value

    @property
    def display_contact(self) -> str:
        handle = f"@{self.username}" if self.username else "no username"
        return f"{self.full_name} ({self.phone}, {handle})"


class Book(Base):
    __tablename__ = "books"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    title_original: Mapped[str] = mapped_column(String(400), nullable=False)
    title_english: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    author: Mapped[str] = mapped_column(String(300), nullable=False, default="Unknown")
    language: Mapped[str] = mapped_column(String(60), nullable=False, default="Amharic")
    category: Mapped[str] = mapped_column(String(200), nullable=False, default="General")
    edition_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    total_copies: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cover_file_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    donor_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    ownership_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default=OwnershipType.CLUB.value
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), default=utcnow
    )

    loans: Mapped[list["Loan"]] = relationship("Loan", back_populates="book")
    waitlist_entries: Mapped[list["Waitlist"]] = relationship("Waitlist", back_populates="book")

    @property
    def display_title(self) -> str:
        if self.title_english and self.title_english.strip().lower() != self.title_original.strip().lower():
            return f"{self.title_original} — {self.title_english}"
        return self.title_original


class Loan(Base):
    __tablename__ = "loans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    loan_code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    book_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=LoanStatus.PENDING.value, index=True
    )

    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), default=utcnow
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    borrowed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    renewed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    upcoming_reminder_sent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_overdue_reminder_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    condition_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    admin_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    handled_by_admin_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    book: Mapped["Book"] = relationship("Book", back_populates="loans")
    user: Mapped["User"] = relationship(
        "User", back_populates="loans", foreign_keys=[user_id]
    )
    handled_by: Mapped["User | None"] = relationship(
        "User", foreign_keys=[handled_by_admin_id]
    )


class Contribution(Base):
    __tablename__ = "contributions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    contributor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title_original: Mapped[str] = mapped_column(String(400), nullable=False)
    title_english: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    author: Mapped[str] = mapped_column(String(300), nullable=False)
    language: Mapped[str] = mapped_column(String(60), nullable=False)
    category: Mapped[str] = mapped_column(String(200), nullable=False, default="General")
    edition_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ownership_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default=OwnershipType.DONATED.value
    )
    condition: Mapped[str] = mapped_column(String(60), nullable=False, default="Good")
    cover_file_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ContributionStatus.PENDING.value, index=True
    )
    created_book_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="SET NULL"), nullable=True
    )
    handled_by_admin_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    admin_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        default=utcnow,
        onupdate=utcnow,
    )

    contributor: Mapped["User"] = relationship(
        "User", back_populates="contributions", foreign_keys=[contributor_id]
    )
    created_book: Mapped["Book | None"] = relationship("Book", foreign_keys=[created_book_id])


class Waitlist(Base):
    __tablename__ = "waitlist"
    __table_args__ = (UniqueConstraint("book_id", "user_id", name="uq_waitlist_book_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), default=utcnow
    )
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    book: Mapped["Book"] = relationship("Book", back_populates="waitlist_entries")
    user: Mapped["User"] = relationship("User")


class BotFSMState(Base):
    __tablename__ = "bot_fsm_states"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    state: Mapped[str | None] = mapped_column(String(255), nullable=True)
    data: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        default=utcnow,
        onupdate=utcnow,
    )


class BSResource(Base):
    __tablename__ = "bs_resources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resource_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    section: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    series: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    part_key: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    part_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    item_type: Mapped[str] = mapped_column(String(40), nullable=False, default="summary")
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    content_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    external_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    source_date: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), default=utcnow
    )


class BSPendingPost(Base):
    """A BS-Team group post captured by the bot, waiting for an admin to classify it."""

    __tablename__ = "bs_pending_posts"
    __table_args__ = (UniqueConstraint("chat_id", "message_id", name="uq_bs_pending_msg"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sender_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    external_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    source_date: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    # Admin choices (filled step by step; seeded with a keyword guess)
    section: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    series: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    item_type: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    part_key: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), default=utcnow
    )
