from collections import defaultdict
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.utils.helpers import is_admin
from vexena.db import repo

# In-memory Write-Through Cache
RULES_CACHE: dict[int, str] = {}
LOCKS_CACHE: dict[int, set[str]] = defaultdict(set)

VALID_LOCKS = {
    "sticker",
    "gif",
    "photo",
    "video",
    "document",
    "audio",
    "voice",
    "forward",
    "url",
    "media",
    "all",
}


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


async def load_rules_locks_cache():
    """Startup par PostgreSQL se saare group rules aur locks RAM mein load karta hai."""
    try:
        rows = await repo.fetch_all_rules_locks()
        RULES_CACHE.clear()
        LOCKS_CACHE.clear()
        for row in rows:
            cid = row["chat_id"]
            if row["rules"]:
                RULES_CACHE[cid] = row["rules"]
            if row["locks"]:
                LOCKS_CACHE[cid] = set(row["locks"])
        print(
            f"✦ Rules & Locks Cache Loaded: {len(RULES_CACHE)} rules, "
            f"{len(LOCKS_CACHE)} locked groups."
        )
    except Exception as e:
        print(f"⚠️ Rules & Locks Cache load skipped: {e}")


# ---------------- RULES COMMANDS ----------------

async def setrules_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return

    msg = update.effective_message
    text = ""
    if msg and msg.reply_to_message and (msg.reply_to_message.text or msg.reply_to_message.caption):
        text = (msg.reply_to_message.text or msg.reply_to_message.caption).strip()
    elif msg and msg.text:
        parts = msg.text.split(None, 1)
        if len(parts) > 1:
            text = parts[1].strip()

    if not text:
        await update.message.reply_text(
            "Format: <code>/setrules 1. No spam...</code>\n"
            "(Ya kisi message par reply karke <code>/setrules</code> likho)",
            parse_mode="HTML",
        )
        return

    chat_id = update.effective_chat.id
    RULES_CACHE[chat_id] = text
    try:
        await repo.save_rules(chat_id, text)
        await update.message.reply_text("✅ Group rules save ho gaye (DB synced).")
    except Exception as e:
        await update.message.reply_text(
            f"Rules RAM mein saved hain, DB error: {escape(str(e))}", parse_mode="HTML"
        )


async def rules_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or chat.type == "private":
        await update.message.reply_text("Yeh command sirf groups mein kaam karta hai.")
        return

    rules = RULES_CACHE.get(chat.id)
    if not rules:
        await update.message.reply_text("Is group mein abhi koi rules set nahi hain.")
        return

    title = escape(chat.title or "Group")
    await update.message.reply_text(
        f"📜 <b>{title} — Rules:</b>\n\n{escape(rules)}",
        parse_mode="HTML",
    )


async def clearrules_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return

    chat_id = update.effective_chat.id
    RULES_CACHE.pop(chat_id, None)
    await repo.save_rules(chat_id, None)
    await update.message.reply_text("🗑 Group rules clear kar diye gaye.")


# ---------------- LOCKS COMMANDS ----------------

async def lock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return

    if not context.args:
        await update.message.reply_text(
            "Format: <code>/lock sticker</code> (ya <code>/locktypes</code> dekho)",
            parse_mode="HTML",
        )
        return

    chat_id = update.effective_chat.id
    added = []
    invalid = []

    for arg in context.args:
        lock_type = arg.strip().lower().rstrip("s") if arg.lower() not in ("all", "media") else arg.lower()
        if lock_type in VALID_LOCKS:
            LOCKS_CACHE[chat_id].add(lock_type)
            added.append(lock_type)
        else:
            invalid.append(arg)

    if added:
        await repo.save_locks(chat_id, sorted(LOCKS_CACHE[chat_id]))

    reply_parts = []
    if added:
        items = ", ".join(f"<code>{escape(x)}</code>" for x in added)
        reply_parts.append(f"🔒 Locked: {items} (DB synced)")
    if invalid:
        items = ", ".join(f"<code>{escape(x)}</code>" for x in invalid)
        reply_parts.append(f"⚠️ Invalid type: {items}")

    await update.message.reply_text("\n".join(reply_parts), parse_mode="HTML")


async def unlock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return

    if not context.args:
        await update.message.reply_text(
            "Format: <code>/unlock sticker</code> ya <code>/unlock all</code>",
            parse_mode="HTML",
        )
        return

    chat_id = update.effective_chat.id
    current = LOCKS_CACHE.get(chat_id, set())

    if context.args[0].strip().lower() == "all":
        LOCKS_CACHE[chat_id].clear()
        await repo.save_locks(chat_id, [])
        await update.message.reply_text("🔓 Saare locks hata diye gaye (DB synced).")
        return

    removed = []
    not_found = []

    for arg in context.args:
        lock_type = arg.strip().lower().rstrip("s") if arg.lower() != "media" else "media"
        if lock_type in current:
            current.remove(lock_type)
            removed.append(lock_type)
        else:
            not_found.append(arg)

    if removed:
        await repo.save_locks(chat_id, sorted(current))

    reply_parts = []
    if removed:
        items = ", ".join(f"<code>{escape(x)}</code>" for x in removed)
        reply_parts.append(f"🔓 Unlocked: {items}")
    if not_found:
        items = ", ".join(f"<code>{escape(x)}</code>" for x in not_found)
        reply_parts.append(f"ℹ️ Locked nahi tha: {items}")

    await update.message.reply_text("\n".join(reply_parts), parse_mode="HTML")


async def locks_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or chat.type == "private":
        await update.message.reply_text("Yeh command sirf groups mein kaam karta hai.")
        return

    active = sorted(LOCKS_CACHE.get(chat.id, set()))
    if not active:
        await update.message.reply_text("Is group mein abhi koi lock active nahi hai.")
        return

    items = "\n".join(f"• <code>{escape(x)}</code>" for x in active)
    await update.message.reply_text(
        f"🔒 <b>Active Locks ({len(active)}):</b>\n{items}",
        parse_mode="HTML",
    )


async def locktypes_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    items = ", ".join(f"<code>{x}</code>" for x in sorted(VALID_LOCKS))
    await update.message.reply_text(
        f"🔐 <b>Available Lock Types:</b>\n{items}\n\n"
        f"Example: <code>/lock sticker gif</code>",
        parse_mode="HTML",
    )


# ---------------- LOCK WATCHER ----------------

def _is_message_locked(msg, active_locks: set[str]) -> bool:
    if "all" in active_locks:
        return True
    if "sticker" in active_locks and msg.sticker:
        return True
    if "gif" in active_locks and msg.animation:
        return True
    if "photo" in active_locks and msg.photo:
        return True
    if "video" in active_locks and (msg.video or msg.video_note):
        return True
    if "document" in active_locks and msg.document:
        return True
    if "audio" in active_locks and msg.audio:
        return True
    if "voice" in active_locks and msg.voice:
        return True
    if "media" in active_locks and any([
        msg.photo, msg.video, msg.video_note, msg.audio, msg.voice, msg.document, msg.animation, msg.sticker
    ]):
        return True
    if "forward" in active_locks and (getattr(msg, "forward_origin", None) or getattr(msg, "forward_date", None)):
        return True
    if "url" in active_locks:
        entities = (msg.entities or ()) + (msg.caption_entities or ())
        if any(e.type in ("url", "text_link") for e in entities):
            return True
    return False


async def lock_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if not msg or not chat or not user or user.is_bot:
        return

    active_locks = LOCKS_CACHE.get(chat.id)
    if not active_locks:
        return

    # Pehle message type check karo taaki normal text par admin API call na ho
    if not _is_message_locked(msg, active_locks):
        return

    # Anonymous admin / Group admins ko skip karo
    if msg.sender_chat and msg.sender_chat.id == chat.id:
        return
    if await is_admin(update):
        return

    try:
        await msg.delete()
    except TelegramError:
        pass


def register_handlers(app: Application):
    app.add_handler(CommandHandler("setrules", setrules_cmd))
    app.add_handler(CommandHandler("rules", rules_cmd))
    app.add_handler(CommandHandler("clearrules", clearrules_cmd))
    app.add_handler(CommandHandler("lock", lock_cmd))
    app.add_handler(CommandHandler("unlock", unlock_cmd))
    app.add_handler(CommandHandler("locks", locks_cmd))
    app.add_handler(CommandHandler("locktypes", locktypes_cmd))
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & ~filters.COMMAND & ~filters.StatusUpdate.ALL,
            lock_watcher,
        ),
        group=6,
    )
