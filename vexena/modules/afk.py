import asyncio
import time
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.db import repo

# In-memory Write-Through Cache: {user_id: {"name": str, "reason": str, "since": float}}
AFK_CACHE: dict[int, dict] = {}


def format_duration(seconds: float) -> str:
    seconds = int(max(0, seconds))
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days}d {hours}h {mins}m"
    if hours:
        return f"{hours}h {mins}m"
    if mins:
        return f"{mins}m {secs}s"
    return f"{secs}s"


async def load_afk_cache():
    """Startup par PostgreSQL se saare active AFK users ko RAM mein load karta hai."""
    try:
        rows = await repo.get_all_afk()
        AFK_CACHE.clear()
        for row in rows:
            AFK_CACHE[row["user_id"]] = {
                "name": row["name"],
                "reason": row["reason"],
                "since": row["afk_since"],
            }
        print(f"✦ AFK Cache Loaded: {len(AFK_CACHE)} users.")
    except Exception as e:
        print(f"⚠️ AFK Cache load skipped: {e}")


async def afk_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user:
        return
    reason = " ".join(context.args).strip() or "Busy hoon"
    now = time.time()

    AFK_CACHE[user.id] = {
        "name": user.first_name,
        "reason": reason,
        "since": now,
    }
    asyncio.create_task(repo.set_afk(user.id, user.first_name, reason))

    await update.message.reply_text(
        f"💤 *{user.first_name}* ab AFK hain.\n• *Reason:* {reason}",
        parse_mode="Markdown",
    )


async def afk_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    user = update.effective_user
    if not msg or not user or user.is_bot:
        return

    now = time.time()

    # 1. Agar AFK user khud wapas message kare to AFK hata do
    if user.id in AFK_CACHE:
        info = AFK_CACHE.pop(user.id)
        asyncio.create_task(repo.remove_afk(user.id))
        duration = format_duration(now - info["since"])
        await msg.reply_text(
            f"👋 Welcome back *{user.first_name}*! Aap `{duration}` tak AFK the.",
            parse_mode="Markdown",
        )
        return

    # 2. Agar koi AFK user ko reply kare
    if msg.reply_to_message and msg.reply_to_message.from_user:
        replied_user = msg.reply_to_message.from_user
        if replied_user.id in AFK_CACHE:
            info = AFK_CACHE[replied_user.id]
            duration = format_duration(now - info["since"])
            await msg.reply_text(
                f"💤 *{info['name']}* abhi AFK hain (`{duration}` se).\n"
                f"• *Reason:* {info['reason']}",
                parse_mode="Markdown",
            )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("afk", afk_cmd))
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & ~filters.COMMAND,
            afk_watcher,
        ),
        group=3,
    )
