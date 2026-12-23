import asyncio
import re
import time
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.db import repo
from vexena.utils.helpers import (
    ANON_ADMIN_ID,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
    is_anon_admin_message,
)

IGNORED_USER_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}
MENTION_RE = re.compile(r"@([a-zA-Z0-9_]{4,32})")
MAX_MENTION_LOOKUPS = 3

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
    msg = update.effective_message
    user = update.effective_user
    if not msg or not user:
        return
    if is_anon_admin_message(update) or user.id in IGNORED_USER_IDS:
        await msg.reply_text("⚠️ Anonymous Admin ya Channel ke liye <code>/afk</code> use nahi ho sakta.", parse_mode="HTML")
        return

    reason = " ".join(context.args).strip()[:200] or "Busy hoon"
    name = user.first_name or "User"
    now = time.time()

    AFK_CACHE[user.id] = {"name": name, "reason": reason, "since": now}
    asyncio.create_task(repo.set_afk(user.id, name, reason))

    await msg.reply_text(
        f"💤 <b>{escape(name)}</b> ab AFK hain.\n• <b>Reason:</b> {escape(reason)}",
        parse_mode="HTML",
    )


async def afk_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    user = update.effective_user
    if not msg or not user or user.is_bot:
        return
    if (
        is_anon_admin_message(update)
        or getattr(msg, "is_automatic_forward", False)
        or user.id in IGNORED_USER_IDS
    ):
        return

    now = time.time()

    # 1. AFK user khud wapas aaya -> AFK off
    if user.id in AFK_CACHE:
        info = AFK_CACHE.pop(user.id)
        asyncio.create_task(repo.remove_afk(user.id))
        duration = format_duration(now - info["since"])
        try:
            await msg.reply_text(
                f"👋 Welcome back <b>{escape(user.first_name or 'User')}</b>! "
                f"Aap <code>{duration}</code> tak AFK the.",
                parse_mode="HTML",
            )
        except TelegramError:
            pass
        return

    if not AFK_CACHE:
        return

    # 2. Reply, text_mention, ya @username se AFK user ko check karo
    target_ids: list[int] = []
    seen: set[int] = set()

    def _add_if_afk(uid: int):
        if uid in AFK_CACHE and uid not in seen:
            seen.add(uid)
            target_ids.append(uid)

    if msg.reply_to_message and not msg.reply_to_message.sender_chat and msg.reply_to_message.from_user:
        if not msg.reply_to_message.from_user.is_bot:
            _add_if_afk(msg.reply_to_message.from_user.id)

    entities = (msg.entities or ()) + (msg.caption_entities or ())
    for ent in entities:
        if ent.type == "text_mention" and ent.user and not ent.user.is_bot:
            _add_if_afk(ent.user.id)

    content = msg.text or msg.caption or ""
    if "@" in content:
        usernames = list(dict.fromkeys(m.lower() for m in MENTION_RE.findall(content)))[:MAX_MENTION_LOOKUPS]
        for uname in usernames:
            uid = await repo.get_user_id_by_username(uname)
            if uid:
                _add_if_afk(uid)

    for uid in target_ids:
        info = AFK_CACHE.get(uid)
        if not info:
            continue
        duration = format_duration(now - info["since"])
        try:
            await msg.reply_text(
                f"💤 <b>{escape(info['name'])}</b> abhi AFK hain (<code>{duration}</code> se).\n"
                f"• <b>Reason:</b> {escape(info['reason'])}",
                parse_mode="HTML",
            )
        except TelegramError:
            pass


def register_handlers(app: Application):
    app.add_handler(CommandHandler("afk", afk_cmd))
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & ~filters.COMMAND & ~filters.StatusUpdate.ALL,
            afk_watcher,
        ),
        group=7,
    )
