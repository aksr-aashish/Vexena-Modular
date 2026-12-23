import re
from collections import defaultdict
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.utils.helpers import is_admin
from vexena.db import repo

# In-memory Write-Through Cache: {chat_id: set[str]}
BLACKLIST_CACHE: dict[int, set[str]] = defaultdict(set)


async def _is_group_admin(update: Update) -> bool:
    if not update.effective_chat or update.effective_chat.type == "private":
        await update.message.reply_text(
            "Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML"
        )
        return False

    if update.effective_message and update.effective_message.sender_chat:
        if update.effective_message.sender_chat.id == update.effective_chat.id:
            return True

    if not await is_admin(update):
        await update.message.reply_text(
            "⚠️ Sirf <b>Group Admins</b> yeh command use kar sakte hain.", parse_mode="HTML"
        )
        return False
    return True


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
    if not await _is_group_admin(update):
        return
    if not context.args:
        await update.message.reply_text(
            "Format: <code>/addblock &lt;word ya phrase&gt;</code>", parse_mode="HTML"
        )
        return

    phrase = " ".join(context.args).strip().lower()
    chat_id = update.effective_chat.id

    BLACKLIST_CACHE[chat_id].add(phrase)
    await repo.save_blacklist(chat_id, sorted(BLACKLIST_CACHE[chat_id]))
    await update.message.reply_text(
        f"🚫 Blacklist mein add ho gaya: <code>{escape(phrase)}</code> (DB synced).",
        parse_mode="HTML",
    )


async def rmblock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    if not context.args:
        await update.message.reply_text(
            "Format: <code>/rmblock &lt;word ya phrase&gt;</code>", parse_mode="HTML"
        )
        return

    phrase = " ".join(context.args).strip().lower()
    chat_id = update.effective_chat.id
    current = BLACKLIST_CACHE.get(chat_id, set())

    if phrase not in current:
        await update.message.reply_text(
            f"<code>{escape(phrase)}</code> blacklist mein nahi mila.", parse_mode="HTML"
        )
        return

    current.remove(phrase)
    await repo.save_blacklist(chat_id, sorted(current))
    await update.message.reply_text(
        f"✅ Blacklist se hata diya gaya: <code>{escape(phrase)}</code>.",
        parse_mode="HTML",
    )


async def blacklist_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or chat.type == "private":
        await update.message.reply_text("Yeh command sirf groups mein kaam karta hai.")
        return

    words = sorted(BLACKLIST_CACHE.get(chat.id, set()))
    if not words:
        await update.message.reply_text("Is group mein abhi koi word blacklisted nahi hai.")
        return

    items = "\n".join(f"• <code>{escape(w)}</code>" for w in words)
    await update.message.reply_text(
        f"🚫 <b>Blacklisted Words ({len(words)}):</b>\n{items}",
        parse_mode="HTML",
    )


async def clearblacklist_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return

    chat_id = update.effective_chat.id
    BLACKLIST_CACHE[chat_id].clear()
    await repo.save_blacklist(chat_id, [])
    await update.message.reply_text("🗑 Group ki poori blacklist clear kar di gayi.")


async def blacklist_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if not msg or not chat or not user or user.is_bot:
        return

    words = BLACKLIST_CACHE.get(chat.id)
    if not words:
        return

    content = (msg.text or msg.caption or "").lower()
    if not content:
        return

    matched = False
    for phrase in words:
        if re.search(rf"\b{re.escape(phrase)}\b", content):
            matched = True
            break

    if not matched:
        return

    # Sirf match hone par admin check karo (API calls bachane ke liye)
    if msg.sender_chat and msg.sender_chat.id == chat.id:
        return
    if await is_admin(update):
        return

    try:
        await msg.delete()
    except TelegramError:
        pass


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
        group=7,
    )
