# Christian Fellowship Book Club — Telegram Bot

A FastAPI + Webhook Telegram bot (`aiogram` v3 + PostgreSQL) built for managing a **physical (hard-copy) fellowship book club**, ready for free deployment on **Render** + **Neon/Supabase PostgreSQL**.

## Key Features
- **Instant Member Registration:** `/start` collects Full Name and Phone Number (`+251...`) with immediate access (no admin approval bottleneck).
- **Bilingual Catalog & Search:** Pre-seeded with all **37 books (`BK-001`–`BK-037`)** from `data/initial_catalog.csv`. Supports Amharic, English, transliterated titles, authors, and `BK-xxx` ID search.
- **Strict 1-Book-Per-Member Limit:** Members cannot request or hold more than 1 active book (`pending`, `approved`, or `borrowed`) at a time.
- **30-Day Lending & 1-Time Renewal:** Loan clock starts when the admin confirms physical handoff (`Mark Picked Up`). Renewable once (+30 days) if no one is on the waitlist.
- **Multi-Admin Sync:** Multiple admins receive notifications and can approve/decline borrow requests, mark physical pickups/returns, add books, receive contributed books, export `.xlsx`, and promote/demote other admins.
- **Waitlist Notifications:** Members can tap *Notify Me When Available* on checked-out books and get notified automatically when returned.
- **BS-Team Resources:** Admins can save selected Telegram group posts to the Romans Study, Hebrews Study, Scripture Engagement, and Blogs sections.
- **Persistent FSM Forms:** Multi-step forms (like contributing a book) store state in PostgreSQL so Render sleeps/restarts never drop in-progress submissions.

## Architecture
- `app/main.py` — FastAPI server (`/webhook`, `/health`, `/cron/reminders`) + startup DB init, CSV seeding, and Telegram webhook registration.
- `app/bot/` — `aiogram` v3 routers, inline keyboards, PostgreSQL-backed FSM storage.
- `app/services/` — Business rules (1-book limit, 30-day due dates, renewals, reminders, Excel export).
- `app/db/` — Async SQLAlchemy 2.0 models, session setup, and idempotent CSV seeder.

## Connect the BS-Team Telegram group

1. In `@BotFather`, use `/setprivacy` and disable Group Privacy for this bot. Add it to the BS-Team group as a regular member. If the bot is already in the group, remove and re-add it so Telegram applies the change. [Telegram's privacy mode documentation](https://core.telegram.org/bots/features#privacy-mode)
2. From a book-club admin account, send `/chatid@YourBotUsername` in the group. Copy the returned ID, including the minus sign, into `BS_GROUP_ID` in Render and redeploy. `BS_GROUP_ID=0` disables capture.
3. Each reviewing admin should open a private chat with the bot, send `/start`, and complete registration so the bot can send review cards.
4. Post `Romans 8:1–11 summary #bsresource` in the group and check a registered admin's private chat. The bot requires `#bsresource` in the post text or caption for everyone, including admins. Telegram still delivers ordinary group messages when Group Privacy is disabled. The bot skips untagged posts before saving them or notifying reviewers.
5. Review the post, pick its section and type, and tap **Save** to publish it in **BS-Team Resources**. Use **Ignore** to dismiss it. Saved entries include the post text or caption and its first web link when available. Supergroup review cards link to the original Telegram message.

Romans and Hebrews entries share a passage across discussion questions and summaries. A heading such as `የመወያያ ጥያቄዎች ሮም 8:1-4` is suggested as **Romans Study → Romans 8:1-4 → Discussion Questions**. In the review card, use **Choose existing passage** to attach a post to an existing part or **Enter passage** to type a reference.

## Free Deployment Guide (Render + Neon + GitHub Actions)

1. **Create a Free PostgreSQL Database** on [Neon](https://neon.tech) or [Supabase](https://supabase.com) and copy the connection URL (`postgresql://...`).
2. **Create a Telegram Bot** via `@BotFather` and get `BOT_TOKEN`. Find your Telegram numeric ID via `@userinfobot`.
3. **Deploy to Render (Free Web Service):**
   - Push this repo to GitHub and connect it on Render (or use `render.yaml`).
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Set environment variables:
     - `BOT_TOKEN`
     - `DATABASE_URL`
     - `ADMIN_IDS` (comma-separated Telegram IDs, e.g. `123456789,987654321`)
     - `WEBHOOK_SECRET` (random secret string)
     - `CRON_SECRET` (random secret string)
     - `LOAN_DAYS=30`
   - Render sets `RENDER_EXTERNAL_URL` automatically; on boot, the app calls `set_webhook` for `https://<your-app>.onrender.com/webhook`.
4. **Enable Daily 30-Day Reminders (Free):**
   - In your GitHub repo **Settings → Secrets and variables → Actions**, add:
     - `BOT_BASE_URL` = `https://<your-app>.onrender.com`
     - `CRON_SECRET` = same value as Render's `CRON_SECRET`
   - `.github/workflows/daily_reminders.yml` will call `POST /cron/reminders` every morning at 09:00 AM EAT.
