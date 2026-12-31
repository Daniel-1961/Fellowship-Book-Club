from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import Update
from fastapi import FastAPI, Header, HTTPException, Request, status

from app.bot.dispatcher import create_dispatcher
from app.bot.utils import MEMBER_COMMANDS, sync_user_commands
from app.config import get_settings
from app.db.seed import seed_bs_resources, seed_initial_catalog
from app.db.session import create_engine_and_sessionmaker, init_db
from app.services.bs_capture_service import repair_study_passages
from app.services.reminder_service import process_due_reminders
from app.services.user_service import get_all_admins, sync_bootstrap_admins

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

settings = get_settings()
engine, session_factory = create_engine_and_sessionmaker()
bot = Bot(
    token=settings.BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = create_dispatcher(session_factory=session_factory, settings=settings)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("Initializing PostgreSQL tables...")
    await init_db(engine)

    async with session_factory() as session:
        seeded = await seed_initial_catalog(session)
        if seeded:
            logger.info("Seeded %d books from initial_catalog.csv.", seeded)
        bs_seeded = await seed_bs_resources(session)
        if bs_seeded:
            logger.info("Seeded %d BS-Team resources from bs_resources.json.", bs_seeded)
        repaired = await repair_study_passages(session)
        if repaired:
            logger.info("Grouped %d previously captured BS-Team posts by passage.", repaired)
        await sync_bootstrap_admins(session, settings.admin_id_set)
        admins = await get_all_admins(session)

    await bot.set_my_commands(MEMBER_COMMANDS)
    admin_tg_ids = settings.admin_id_set | {a.telegram_id for a in admins}
    for admin_tg_id in admin_tg_ids:
        await sync_user_commands(bot, admin_tg_id, is_admin=True)

    if settings.webhook_url:
        await bot.set_webhook(
            url=settings.webhook_url,
            secret_token=settings.WEBHOOK_SECRET,
            allowed_updates=dp.resolve_used_update_types(),
            drop_pending_updates=False,
        )
        logger.info("Registered Telegram webhook at %s", settings.webhook_url)
    else:
        logger.warning(
            "WEBHOOK_BASE_URL / RENDER_EXTERNAL_URL not set; skipping automatic set_webhook."
        )

    yield

    logger.info("Shutting down bot and database engine...")
    await bot.session.close()
    await engine.dispose()


app = FastAPI(
    title="Fellowship Book Club Telegram Bot",
    version="1.0.0",
    lifespan=lifespan,
)


@app.api_route("/", methods=["GET", "HEAD"])
@app.api_route("/health", methods=["GET", "HEAD"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(settings.WEBHOOK_PATH)
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
        x_telegram_bot_api_secret_token, settings.WEBHOOK_SECRET
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook secret token",
        )

    payload = await request.json()
    update = Update.model_validate(payload)
    await dp.feed_update(bot=bot, update=update)
    return {"ok": True}


@app.post("/cron/reminders")
async def run_daily_reminders(
    x_cron_secret: str | None = Header(default=None),
) -> dict:
    if not x_cron_secret or not hmac.compare_digest(x_cron_secret, settings.CRON_SECRET):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid cron secret",
        )

    async with session_factory() as session:
        stats = await process_due_reminders(
            bot=bot,
            session=session,
            reminder_days_before=settings.REMINDER_DAYS_BEFORE,
        )
    return {"ok": True, **stats}
