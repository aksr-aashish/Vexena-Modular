import asyncio
import re
from collections import defaultdict
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.utils.helpers import is_group_admin
from vexena.db import repo
from vexena.modules.logs import send_log

# In-memory Write-Through Cache
NOTES_CACHE: dict[int, dict[str, str]] = defaultdict(dict)
FILTERS_CACHE: dict[int, dict[str, str]] = defaultdict(dict)

HASH_NOTE_RE = re.compile(r"^#([a-zA-Z0-9_-]+)(?!\w)")
NOTE_NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")


def _extract_name_and_content(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Command ke baad key aur value (ya replied message ka text) nikalta hai."""
    msg = update.effective_message
    if not context.args:
        return None, None

    key = context.args[0].lstrip("#").strip().lower()
    if not key:
        return None, None

    if msg and msg.reply_to_message and (msg.reply_to_message.text or msg.reply_to_message.caption):
        return key, (msg.reply_to_message.text or msg.reply_to_message.caption).strip()

    if msg and msg.text:
        parts = msg.text.split(None, 2)
        if len(parts) > 2:
            return key, parts[2].strip()

    return key, None


async def load_notes_filters_cache():
    """Startup par PostgreSQL se saare notes aur filters RAM mein load karta hai."""
    try:
        notes = await repo.fetch_all_notes()
        NOTES_CACHE.clear()
        for row in notes:
            NOTES_CACHE[row["chat_id"]][row["note_name"]] = row["content"]

        flts = await repo.fetch_all_filters()
        FILTERS_CACHE.clear()
        for row in flts:
            FILTERS_CACHE[row["chat_id"]][row["keyword"]] = row["reply_text"]

        print(f"✦ Notes & Filters Cache Loaded: {len(notes)} notes, {len(flts)} filters.")
    except Exception as e:
        print(f"⚠️ Notes & Filters Cache load skipped: {e}")


# ---------------- NOTES COMMANDS ----------------

async def save_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    name, content = _extract_name_and_content(update, context)
    if not name or not content:
        await msg.reply_text(
            "Format: <code>/save rules No spam allowed!</code>\n"
            "(Ya kisi message par reply karke <code>/save rules</code> likho)",
            parse_mode="HTML",
        )
        return
    if not NOTE_NAME_RE.match(name):
        await msg.reply_text(
            "⚠️ Note name mein sirf <code>a-z</code>, <code>0-9</code>, <code>_</code>, <code>-</code> rakho (max 32 chars).",
            parse_mode="HTML",
        )
        return

    NOTES_CACHE[chat.id][name] = content
    try:
        await repo.save_note(chat.id, name, content)
        asyncio.create_task(send_log(context.bot, chat, admin, "note_save", None, f"Saved #{name}"))
        await msg.reply_text(
            f"✅ Note <code>#{escape(name)}</code> save ho gaya (DB synced).",
            parse_mode="HTML",
        )
    except Exception as e:
        await msg.reply_text(
            f"Note RAM mein saved hai, DB error: {escape(str(e))}", parse_mode="HTML"
        )


async def get_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return
    if not context.args:
        await msg.reply_text("Format: <code>/get &lt;note_name&gt;</code>", parse_mode="HTML")
        return

    name = context.args[0].lstrip("#").strip().lower()
    content = NOTES_CACHE.get(chat.id, {}).get(name)
    if not content:
        await msg.reply_text(f"Note <code>#{escape(name)}</code> nahi mila.", parse_mode="HTML")
        return

    await msg.reply_text(content)


async def clear_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    if not context.args:
        await msg.reply_text("Format: <code>/clear &lt;note_name&gt;</code>", parse_mode="HTML")
        return

    name = context.args[0].lstrip("#").strip().lower()
    if name not in NOTES_CACHE.get(chat.id, {}):
        await msg.reply_text(f"Note <code>#{escape(name)}</code> exist nahi karta.", parse_mode="HTML")
        return

    del NOTES_CACHE[chat.id][name]
    await repo.delete_note(chat.id, name)
    asyncio.create_task(send_log(context.bot, chat, admin, "note_clear", None, f"Deleted #{name}"))
    await msg.reply_text(f"🗑 Note <code>#{escape(name)}</code> delete kar diya gaya.", parse_mode="HTML")


async def notes_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    chat_notes = sorted(NOTES_CACHE.get(chat.id, {}).keys())
    if not chat_notes:
        await msg.reply_text("Is group mein abhi koi note saved nahi hai.")
        return

    items = "\n".join(f"• <code>#{escape(n)}</code>" for n in chat_notes)
    await msg.reply_text(
        f"📝 <b>Saved Notes ({len(chat_notes)}):</b>\n{items}\n\n"
        f"<i>Use <code>#naam</code> ya <code>/get naam</code></i>",
        parse_mode="HTML",
    )


# ---------------- FILTERS COMMANDS ----------------

async def filter_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    keyword, reply_text = _extract_name_and_content(update, context)
    if not keyword or not reply_text:
        await msg.reply_text(
            "Format: <code>/filter hi Hello! Kaise ho?</code>\n"
            "(Ya kisi message par reply karke <code>/filter hi</code> likho)",
            parse_mode="HTML",
        )
        return

    FILTERS_CACHE[chat.id][keyword] = reply_text
    try:
        await repo.save_filter(chat.id, keyword, reply_text)
        asyncio.create_task(send_log(context.bot, chat, admin, "filter_save", None, f"Keyword: {keyword}"))
        await msg.reply_text(
            f"✅ Filter <code>{escape(keyword)}</code> save ho gaya (DB synced).",
            parse_mode="HTML",
        )
    except Exception as e:
        await msg.reply_text(
            f"Filter RAM mein saved hai, DB error: {escape(str(e))}", parse_mode="HTML"
        )


async def stop_filter_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    if not context.args:
        await msg.reply_text("Format: <code>/stop &lt;keyword&gt;</code>", parse_mode="HTML")
        return

    keyword = context.args[0].strip().lower()
    if keyword not in FILTERS_CACHE.get(chat.id, {}):
        await msg.reply_text(f"Filter <code>{escape(keyword)}</code> nahi mila.", parse_mode="HTML")
        return

    del FILTERS_CACHE[chat.id][keyword]
    await repo.delete_filter(chat.id, keyword)
    asyncio.create_task(send_log(context.bot, chat, admin, "filter_stop", None, f"Removed: {keyword}"))
    await msg.reply_text(f"🗑 Filter <code>{escape(keyword)}</code> hata diya gaya.", parse_mode="HTML")


async def filters_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    chat_filters = sorted(FILTERS_CACHE.get(chat.id, {}).keys())
    if not chat_filters:
        await msg.reply_text("Is group mein abhi koi filter active nahi hai.")
        return

    items = "\n".join(f"• <code>{escape(k)}</code>" for k in chat_filters)
    await msg.reply_text(
        f"⚡ <b>Active Filters ({len(chat_filters)}):</b>\n{items}",
        parse_mode="HTML",
    )


# ---------------- WATCHER (#note & auto-filter) ----------------

async def notes_filters_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if not msg or not chat or not msg.text or (user and user.is_bot):
        return

    text = msg.text.strip()

    # 1. #note trigger (Anonymous Admin ke liye bhi kaam karega)
    match = HASH_NOTE_RE.match(text)
    if match:
        note_name = match.group(1).lower()
        content = NOTES_CACHE.get(chat.id, {}).get(note_name)
        if content:
            try:
                await msg.reply_text(content)
            except TelegramError:
                pass
            return

    # Linked channel auto-forwards par auto-filter na chale
    if getattr(msg, "is_automatic_forward", False):
        return

    # 2. Active filters (Hindi + symbol-safe word boundary match)
    chat_filters = FILTERS_CACHE.get(chat.id)
    if not chat_filters:
        return

    lower_text = text.lower()
    for keyword, reply_text in chat_filters.items():
        if re.search(rf"(?<!\w){re.escape(keyword)}(?!\w)", lower_text):
            try:
                await msg.reply_text(reply_text)
            except TelegramError:
                pass
            break


def register_handlers(app: Application):
    app.add_handler(CommandHandler("save", save_cmd))
    app.add_handler(CommandHandler("get", get_cmd))
    app.add_handler(CommandHandler("clear", clear_cmd))
    app.add_handler(CommandHandler("notes", notes_cmd))
    app.add_handler(CommandHandler("filter", filter_cmd))
    app.add_handler(CommandHandler("stop", stop_filter_cmd))
    app.add_handler(CommandHandler("filters", filters_cmd))
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & filters.TEXT & ~filters.COMMAND,
            notes_filters_watcher,
        ),
        group=8,
    )
