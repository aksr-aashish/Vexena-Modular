import asyncio
import re
from collections import defaultdict
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, ApplicationHandlerStop, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.utils.helpers import (
    is_admin,
    is_group_admin,
    is_anon_admin_message,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
)
from vexena.db import repo
from vexena.modules.logs import send_log

# In-memory Write-Through Cache: {chat_id: set[str]}
BLACKLIST_CACHE: dict[int, set[str]] = defaultdict(set)


async def load_blacklist_cache():
    """Startup par PostgreSQL se saare group blacklists RAM mein load karta hai."""
    try:
        rows = await repo.fetch_all_blacklists()
        BLACKLIST_CACHE.clear()
        total_words = 0
        for row in rows:
            if row["blacklist"]:
                BLACKLIST_CACHE[row["chat_id"]] = set(row["blacklist"])
                total_words += len(row["blacklist"])
        print(
            f"✦ Blacklist Cache Loaded: {total_words} words across "
            f"{len(BLACKLIST_CACHE)} groups."
        )
    except Exception as e:
        print(f"⚠️ Blacklist Cache load skipped: {e}")


async def addblock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    if not context.args:
        await msg.reply_text(
            "Format: <code>/addblock &lt;word ya phrase&gt;</code>", parse_mode="HTML"
        )
        return

    phrase = " ".join(context.args).strip().lower()
    BLACKLIST_CACHE[chat.id].add(phrase)
    await repo.save_blacklist(chat.id, sorted(BLACKLIST_CACHE[chat.id]))
    asyncio.create_task(
        send_log(context.bot, chat, admin, "blacklist_add", None, f"Added: {phrase}")
    )
    await msg.reply_text(
        f"🚫 Blacklist mein add ho gaya: <code>{escape(phrase)}</code> (DB synced).",
        parse_mode="HTML",
    )


async def rmblock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    if not context.args:
        await msg.reply_text(
            "Format: <code>/rmblock &lt;word ya phrase&gt;</code>", parse_mode="HTML"
        )
        return

    phrase = " ".join(context.args).strip().lower()
    current = BLACKLIST_CACHE.get(chat.id, set())
    if phrase not in current:
        await msg.reply_text(
            f"<code>{escape(phrase)}</code> blacklist mein nahi mila.", parse_mode="HTML"
        )
        return

    current.remove(phrase)
    await repo.save_blacklist(chat.id, sorted(current))
    asyncio.create_task(
        send_log(context.bot, chat, admin, "blacklist_remove", None, f"Removed: {phrase}")
    )
    await msg.reply_text(
        f"✅ Blacklist se hata diya gaya: <code>{escape(phrase)}</code>.",
        parse_mode="HTML",
    )


async def blacklist_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf groups mein kaam karta hai.")
        return

    words = sorted(BLACKLIST_CACHE.get(chat.id, set()))
    if not words:
        await msg.reply_text("Is group mein abhi koi word blacklisted nahi hai.")
        return

    items = "\n".join(f"• <code>{escape(w)}</code>" for w in words)
    await msg.reply_text(
        f"🚫 <b>Blacklisted Words ({len(words)}):</b>\n{items}",
        parse_mode="HTML",
    )


async def clearblacklist_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    BLACKLIST_CACHE[chat.id].clear()
    await repo.save_blacklist(chat.id, [])
    asyncio.create_task(
        send_log(context.bot, chat, admin, "blacklist_clear", None, "Cleared all blacklisted words")
    )
    await msg.reply_text("🗑 Group ki poori blacklist clear kar di gayi.")


async def blacklist_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    # Normal bots skip, par Channel_Bot (136817688) ko check karo
    if user and user.is_bot and user.id != CHANNEL_BOT_ID:
        return

    words = BLACKLIST_CACHE.get(chat.id)
    if not words:
        return

    content = (msg.text or msg.caption or "").lower()
    if not content:
        return

    # Hindi aur symbol-prefixed words ke liye (?<!\w)...(?!\w) boundary
    matched_word = next(
        (phrase for phrase in words if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", content)),
        None,
    )
    if not matched_word:
        return

    if is_anon_admin_message(update) or getattr(msg, "is_automatic_forward", False):
        return
    if user and user.id == TELEGRAM_SERVICE_ID:
        return

    is_channel_sender = bool(msg.sender_chat and msg.sender_chat.id != chat.id)
    if not is_channel_sender and user and await is_admin(update):
        return

    try:
        await msg.delete()
    except TelegramError:
        return

    if is_channel_sender:
        ch = msg.sender_chat
        details = f"Matched: {matched_word} (Channel: {ch.title or ch.id})"
        asyncio.create_task(send_log(context.bot, chat, "Blacklist System", "blacklist_delete", None, details))
    else:
        asyncio.create_task(
            send_log(
                context.bot,
                chat,
                "Blacklist System",
                "blacklist_delete",
                user,
                f"Matched: {matched_word}",
            )
        )
    raise ApplicationHandlerStop


def register_handlers(app: Application):
    app.add_handler(CommandHandler("addblock", addblock_cmd))
    app.add_handler(CommandHandler("rmblock", rmblock_cmd))
    app.add_handler(CommandHandler("blacklist", blacklist_cmd))
    app.add_handler(CommandHandler("clearblacklist", clearblacklist_cmd))
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & (filters.TEXT | filters.CAPTION) & ~filters.COMMAND,
            blacklist_watcher,
        ),
        group=5,
    )
