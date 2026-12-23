import re
from collections import defaultdict
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.utils.helpers import is_admin
from vexena.db import repo

# In-memory Write-Through Cache
NOTES_CACHE: dict[int, dict[str, str]] = defaultdict(dict)
FILTERS_CACHE: dict[int, dict[str, str]] = defaultdict(dict)

HASH_NOTE_RE = re.compile(r"^#([a-zA-Z0-9_]+)\b")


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
    if not await _is_group_admin(update):
        return
    name, content = _extract_name_and_content(update, context)
    if not name or not content:
        await update.message.reply_text(
            "Format: <code>/save rules No spam allowed!</code>\n"
            "(Ya kisi message par reply karke <code>/save rules</code> likho)",
            parse_mode="HTML",
        )
        return

    chat_id = update.effective_chat.id
    NOTES_CACHE[chat_id][name] = content
    try:
        await repo.save_note(chat_id, name, content)
        await update.message.reply_text(
            f"✅ Note <code>#{escape(name)}</code> save ho gaya (DB synced).",
            parse_mode="HTML",
        )
    except Exception as e:
        await update.message.reply_text(
            f"Note RAM mein saved hai, DB error: {escape(str(e))}", parse_mode="HTML"
        )


async def get_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Format: <code>/get &lt;note_name&gt;</code>", parse_mode="HTML")
        return

    name = context.args[0].lstrip("#").strip().lower()
    content = NOTES_CACHE.get(update.effective_chat.id, {}).get(name)
    if not content:
        await update.message.reply_text(
            f"Note <code>#{escape(name)}</code> nahi mila.", parse_mode="HTML"
        )
        return

    await update.message.reply_text(content)


async def clear_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    if not context.args:
        await update.message.reply_text("Format: <code>/clear &lt;note_name&gt;</code>", parse_mode="HTML")
        return

    chat_id = update.effective_chat.id
    name = context.args[0].lstrip("#").strip().lower()
    if name not in NOTES_CACHE.get(chat_id, {}):
        await update.message.reply_text(
            f"Note <code>#{escape(name)}</code> exist nahi karta.", parse_mode="HTML"
        )
        return

    del NOTES_CACHE[chat_id][name]
    await repo.delete_note(chat_id, name)
    await update.message.reply_text(
        f"🗑 Note <code>#{escape(name)}</code> delete kar diya gaya.", parse_mode="HTML"
    )


async def notes_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_notes = sorted(NOTES_CACHE.get(update.effective_chat.id, {}).keys())
    if not chat_notes:
        await update.message.reply_text("Is group mein abhi koi note saved nahi hai.")
        return

    items = "\n".join(f"• <code>#{escape(n)}</code>" for n in chat_notes)
    await update.message.reply_text(
        f"📝 <b>Saved Notes ({len(chat_notes)}):</b>\n{items}\n\n"
        f"<i>Use <code>#naam</code> ya <code>/get naam</code></i>",
        parse_mode="HTML",
    )


# ---------------- FILTERS COMMANDS ----------------

async def filter_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    keyword, reply_text = _extract_name_and_content(update, context)
    if not keyword or not reply_text:
        await update.message.reply_text(
            "Format: <code>/filter hi Hello! Kaise ho?</code>\n"
            "(Ya kisi message par reply karke <code>/filter hi</code> likho)",
            parse_mode="HTML",
        )
        return

    chat_id = update.effective_chat.id
    FILTERS_CACHE[chat_id][keyword] = reply_text
    try:
        await repo.save_filter(chat_id, keyword, reply_text)
        await update.message.reply_text(
            f"✅ Filter <code>{escape(keyword)}</code> save ho gaya (DB synced).",
            parse_mode="HTML",
        )
    except Exception as e:
        await update.message.reply_text(
            f"Filter RAM mein saved hai, DB error: {escape(str(e))}", parse_mode="HTML"
        )


async def stop_filter_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    if not context.args:
        await update.message.reply_text("Format: <code>/stop &lt;keyword&gt;</code>", parse_mode="HTML")
        return

    chat_id = update.effective_chat.id
    keyword = context.args[0].strip().lower()
    if keyword not in FILTERS_CACHE.get(chat_id, {}):
        await update.message.reply_text(
            f"Filter <code>{escape(keyword)}</code> nahi mila.", parse_mode="HTML"
        )
        return

    del FILTERS_CACHE[chat_id][keyword]
    await repo.delete_filter(chat_id, keyword)
    await update.message.reply_text(
        f"🗑 Filter <code>{escape(keyword)}</code> hata diya gaya.", parse_mode="HTML"
    )


async def filters_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_filters = sorted(FILTERS_CACHE.get(update.effective_chat.id, {}).keys())
    if not chat_filters:
        await update.message.reply_text("Is group mein abhi koi filter active nahi hai.")
        return

    items = "\n".join(f"• <code>{escape(k)}</code>" for k in chat_filters)
    await update.message.reply_text(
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

    # 1. Check #note trigger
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

    # 2. Check active filters (exact word match, case-insensitive)
    chat_filters = FILTERS_CACHE.get(chat.id)
    if not chat_filters:
        return

    lower_text = text.lower()
    for keyword, reply_text in chat_filters.items():
        if re.search(rf"\b{re.escape(keyword)}\b", lower_text):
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
        group=5,
    )
