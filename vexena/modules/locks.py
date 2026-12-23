import asyncio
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
from vexena.modules.approved import is_approved

# In-memory Write-Through Cache
RULES_CACHE: dict[int, str] = {}
LOCKS_CACHE: dict[int, set[str]] = defaultdict(set)

VALID_LOCKS = {
    "sticker", "gif", "photo", "video", "document",
    "audio", "voice", "forward", "url", "media", "all",
}


def _normalize_lock(arg: str) -> str:
    low = arg.strip().lower()
    return low if low in ("all", "media") else low.rstrip("s")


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
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    text = ""
    if msg.reply_to_message and (msg.reply_to_message.text or msg.reply_to_message.caption):
        text = (msg.reply_to_message.text or msg.reply_to_message.caption).strip()
    elif msg.text:
        parts = msg.text.split(None, 1)
        if len(parts) > 1:
            text = parts[1].strip()

    if not text:
        await msg.reply_text(
            "Format: <code>/setrules 1. No spam...</code>\n"
            "(Ya kisi message par reply karke <code>/setrules</code> likho)",
            parse_mode="HTML",
        )
        return

    RULES_CACHE[chat.id] = text
    try:
        await repo.save_rules(chat.id, text)
        asyncio.create_task(send_log(context.bot, chat, admin, "setrules", None, "Group rules updated"))
        await msg.reply_text("✅ Group rules save ho gaye (DB synced).")
    except Exception as e:
        await msg.reply_text(
            f"Rules RAM mein saved hain, DB error: {escape(str(e))}", parse_mode="HTML"
        )


async def rules_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf groups mein kaam karta hai.")
        return

    rules = RULES_CACHE.get(chat.id)
    if not rules:
        await msg.reply_text("Is group mein abhi koi rules set nahi hain.")
        return

    await msg.reply_text(
        f"📜 <b>{escape(chat.title or 'Group')} — Rules:</b>\n\n{escape(rules)}",
        parse_mode="HTML",
    )


async def clearrules_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    RULES_CACHE.pop(chat.id, None)
    await repo.save_rules(chat.id, None)
    asyncio.create_task(send_log(context.bot, chat, admin, "clearrules", None, "Group rules cleared"))
    await msg.reply_text("🗑 Group rules clear kar diye gaye.")


# ---------------- LOCKS COMMANDS ----------------

async def lock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    if not context.args:
        await msg.reply_text(
            "Format: <code>/lock sticker</code> (ya <code>/locktypes</code> dekho)",
            parse_mode="HTML",
        )
        return

    added, invalid = [], []
    for arg in context.args:
        lock_type = _normalize_lock(arg)
        if lock_type in VALID_LOCKS:
            LOCKS_CACHE[chat.id].add(lock_type)
            added.append(lock_type)
        else:
            invalid.append(arg)

    if added:
        await repo.save_locks(chat.id, sorted(LOCKS_CACHE[chat.id]))
        asyncio.create_task(
            send_log(context.bot, chat, admin, "lock", None, f"Locked: {', '.join(added)}")
        )

    reply_parts = []
    if added:
        reply_parts.append(f"🔒 Locked: {', '.join(f'<code>{escape(x)}</code>' for x in added)} (DB synced)")
    if invalid:
        reply_parts.append(f"⚠️ Invalid type: {', '.join(f'<code>{escape(x)}</code>' for x in invalid)}")
    await msg.reply_text("\n".join(reply_parts), parse_mode="HTML")


async def unlock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    if not context.args:
        await msg.reply_text(
            "Format: <code>/unlock sticker</code> ya <code>/unlock all</code>",
            parse_mode="HTML",
        )
        return

    current = LOCKS_CACHE.get(chat.id, set())
    if context.args[0].strip().lower() == "all":
        LOCKS_CACHE[chat.id].clear()
        await repo.save_locks(chat.id, [])
        asyncio.create_task(send_log(context.bot, chat, admin, "unlock", None, "Unlocked all"))
        await msg.reply_text("🔓 Saare locks hata diye gaye (DB synced).")
        return

    removed, not_found = [], []
    for arg in context.args:
        lock_type = _normalize_lock(arg)
        if lock_type in current:
            current.remove(lock_type)
            removed.append(lock_type)
        else:
            not_found.append(arg)

    if removed:
        await repo.save_locks(chat.id, sorted(current))
        asyncio.create_task(
            send_log(context.bot, chat, admin, "unlock", None, f"Unlocked: {', '.join(removed)}")
        )

    reply_parts = []
    if removed:
        reply_parts.append(f"🔓 Unlocked: {', '.join(f'<code>{escape(x)}</code>' for x in removed)}")
    if not_found:
        reply_parts.append(f"ℹ️ Locked nahi tha: {', '.join(f'<code>{escape(x)}</code>' for x in not_found)}")
    await msg.reply_text("\n".join(reply_parts), parse_mode="HTML")


async def locks_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf groups mein kaam karta hai.")
        return

    active = sorted(LOCKS_CACHE.get(chat.id, set()))
    if not active:
        await msg.reply_text("Is group mein abhi koi lock active nahi hai.")
        return

    items = "\n".join(f"• <code>{escape(x)}</code>" for x in active)
    await msg.reply_text(f"🔒 <b>Active Locks ({len(active)}):</b>\n{items}", parse_mode="HTML")


async def locktypes_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg:
        return
    items = ", ".join(f"<code>{x}</code>" for x in sorted(VALID_LOCKS))
    await msg.reply_text(
        f"🔐 <b>Available Lock Types:</b>\n{items}\n\n"
        f"Example: <code>/lock sticker gif</code>",
        parse_mode="HTML",
    )


# ---------------- LOCK WATCHER ----------------

def _get_locked_type(msg, active_locks: set[str]) -> str | None:
    if "all" in active_locks:
        return "all"
    if "sticker" in active_locks and msg.sticker:
        return "sticker"
    if "gif" in active_locks and msg.animation:
        return "gif"
    if "photo" in active_locks and msg.photo:
        return "photo"
    if "video" in active_locks and (msg.video or msg.video_note):
        return "video"
    if "document" in active_locks and msg.document:
        return "document"
    if "audio" in active_locks and msg.audio:
        return "audio"
    if "voice" in active_locks and msg.voice:
        return "voice"
    if "media" in active_locks and any([
        msg.photo, msg.video, msg.video_note, msg.audio,
        msg.voice, msg.document, msg.animation, msg.sticker,
    ]):
        return "media"
    if "forward" in active_locks and (
        getattr(msg, "forward_origin", None) or getattr(msg, "forward_date", None)
    ):
        return "forward"
    if "url" in active_locks:
        entities = (msg.entities or ()) + (msg.caption_entities or ())
        if any(e.type in ("url", "text_link") for e in entities):
            return "url"
    return None


async def lock_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    if user and user.is_bot and user.id != CHANNEL_BOT_ID:
        return

    active_locks = LOCKS_CACHE.get(chat.id)
    if not active_locks:
        return

    matched = _get_locked_type(msg, active_locks)
    if not matched:
        return

    if is_anon_admin_message(update) or getattr(msg, "is_automatic_forward", False):
        return
    if user and user.id == TELEGRAM_SERVICE_ID:
        return

    is_channel_sender = bool(msg.sender_chat and msg.sender_chat.id != chat.id)
    if not is_channel_sender and user:
        if is_approved(chat.id, user.id) or await is_admin(update):
            return

    try:
        await msg.delete()
    except TelegramError:
        return

    if is_channel_sender:
        ch = msg.sender_chat
        details = f"Locked type: {matched} (Channel: {ch.title or ch.id})"
        asyncio.create_task(send_log(context.bot, chat, "Lock System", "lock_delete", None, details))
    else:
        asyncio.create_task(
            send_log(context.bot, chat, "Lock System", "lock_delete", user, f"Locked type: {matched}")
        )
    raise ApplicationHandlerStop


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
        group=4,
    )
