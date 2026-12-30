from __future__ import annotations

from functools import lru_cache
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    BOT_TOKEN: str = Field(..., description="Telegram Bot API token")
    DATABASE_URL: str = Field(..., description="PostgreSQL connection URL")
    WEBHOOK_BASE_URL: str = Field(
        default="",
        description="Public HTTPS base URL. Falls back to RENDER_EXTERNAL_URL if unset.",
    )
    RENDER_EXTERNAL_URL: str = Field(
        default="",
        description="Automatically injected by Render Web Services.",
    )
    WEBHOOK_PATH: str = "/webhook"
    WEBHOOK_SECRET: str = Field(
        default="change-me-webhook-secret",
        description="Secret token verified via X-Telegram-Bot-Api-Secret-Token header.",
    )
    CRON_SECRET: str = Field(
        default="change-me-cron-secret",
        description="Bearer/header secret protecting /cron/reminders.",
    )

    BS_GROUP_ID: int = Field(
        default=0,
        description="Telegram chat id of the BS-Team group to capture posts from (0 = off).",
    )

    ADMIN_IDS: str = Field(
        default="",
        description="Comma-separated Telegram user IDs for bootstrap admins.",
    )

    LOAN_DAYS: int = Field(default=30, ge=1)
    MAX_RENEWALS: int = Field(default=1, ge=0)
    REMINDER_DAYS_BEFORE: int = Field(default=3, ge=0)
    CLUB_NAME: str = "Christian Fellowship Book Club"

    @property
    def admin_id_set(self) -> set[int]:
        ids: set[int] = set()
        for raw in self.ADMIN_IDS.split(","):
            raw = raw.strip()
            if raw.isdigit():
                ids.add(int(raw))
        return ids

    @property
    def resolved_webhook_base_url(self) -> str:
        base = (self.WEBHOOK_BASE_URL or self.RENDER_EXTERNAL_URL or "").strip()
        return base.rstrip("/")

    @property
    def webhook_url(self) -> str:
        base = self.resolved_webhook_base_url
        if not base:
            return ""
        path = self.WEBHOOK_PATH if self.WEBHOOK_PATH.startswith("/") else f"/{self.WEBHOOK_PATH}"
        return f"{base}{path}"

    def build_async_db_config(self) -> tuple[str, dict]:
        """Normalize postgres:// or postgresql:// URL for asyncpg and extract SSL options."""
        url = self.DATABASE_URL.strip()
        if url.startswith("postgres://"):
            url = "postgresql+asyncpg://" + url[len("postgres://") :]
        elif url.startswith("postgresql://"):
            url = "postgresql+asyncpg://" + url[len("postgresql://") :]

        parsed = urlparse(url)
        query = parse_qs(parsed.query, keep_blank_values=True)
        connect_args: dict = {}

        # asyncpg does not accept libpq query params like sslmode or channel_binding in URL
        sslmode_vals = query.pop("sslmode", None)
        query.pop("channel_binding", None)
        if sslmode_vals:
            mode = sslmode_vals[0].lower()
            if mode in {"require", "verify-ca", "verify-full", "prefer"}:
                connect_args["ssl"] = "require"

        # Neon pooler endpoints use PgBouncer transaction pooling, which conflicts with asyncpg prepared statement caching
        if parsed.hostname and "-pooler" in parsed.hostname:
            connect_args["statement_cache_size"] = 0

        new_query = urlencode(query, doseq=True)
        cleaned_url = urlunparse(parsed._replace(query=new_query))
        return cleaned_url, connect_args


@lru_cache
def get_settings() -> Settings:
    return Settings()
