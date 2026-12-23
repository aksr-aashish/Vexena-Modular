import logging
from html import escape
from telegram import Update, Bot, Chat, User
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import is_group_admin
from vexena.db import repo

logger = logging.getLogger(__name__)
ANON_ADMIN_ID = 1087968824

# In-memory Write-Through Cache: {group_chat_id: log_channel_id}
LOG_CHANNELS: dict[int, int] = {}


async def load_logs_cache():
    """Startup par PostgreSQL se saare log channels RAM mein load karta hai."""
    try:
        rows = await repo.fetch_all_log_channels()
        LOG_CHANNELS.clear()
        for row in rows:
            if row["log_channel_id"]:
                LOG_CHANNELS[row["chat_id"]] = row["log_channel_id"]
        print(f"✦ Log Channels Cache Loaded: {len(LOG_CHANNELS)} groups.")
    except Exception as e:
        print(f"⚠️ Log Channels Cache load skipped: {e}")


async def send_log(
    bot: Bot,
    chat: Chat | None,
    admin: User | str | None,
    action: str,
    target: User | int | None = None,
    reason: str = "",
):
    """Agar group ka log channel set hai to wahan clean HTML formatted log bhejta hai."""
    if not chat:
        return
    channel_id = LOG_CHANNELS.get(chat.id)
    if not channel_id:
        return

    group_title = escape(chat.title or str(chat.id))

    if isinstance(admin, str):
        admin_str = escape(admin)
    elif admin is None or admin.id == ANON_ADMIN_ID:
        admin_str = "Anonymous Admin"
    else:
        admin_str = (
            f"<a href='tg://user?id={admin.id}'>{escape(admin.first_name or 'Admin')}</a> "
            f"(<code>{admin.id}</code>)"
        )

    lines = [
        f"📋 <b>#{escape(action.upper())}</b>",
        f"• <b>Group:</b> {group_title} (<code>{chat.id}</code>)",
        f"• <b>By:</b> {admin_str}",
    ]

    if isinstance(target, User):
        lines.append(
            f"• <b>User:</b> <a href='tg://user?id={target.id}'>"
            f"{escape(target.first_name or 'User')}</a> (<code>{target.id}</code>)"
        )
    elif isinstance(target, int) and not isinstance(target, bool):
        lines.append(f"• <b>User:</b> <code>{target}</code>")

    if reason:
        lines.append(f"• <b>Details:</b> {escape(reason)}")

    try:
        await bot.send_message(channel_id, "\n".join(lines), parse_mode="HTML")
    except TelegramError as e:
        logger.warning("Log send failed (chat=%s, channel=%s): %s", chat.id, channel_id, e.message)


async def setlog_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return

    msg = update.effective_message
    chat = update.effective_chat
    if not msg or not chat:
        return

    channel_id = None

    # Method 1: Channel se forwarded message par reply
    if msg.reply_to_message:
        fwd = getattr(msg.reply_to_message, "forward_origin", None)
        if fwd and getattr(fwd, "chat", None) and fwd.chat.type == "channel":
            channel_id = fwd.chat.id

    # Method 2: Direct channel ID (/setlog -100...)
    if channel_id is None and context.args:
        raw_id = context.args[0].strip()
        clean_id = raw_id[1:] if raw_id.startswith("-") else raw_id
        if clean_id.isascii() and clean_id.isdigit():
            channel_id = int(raw_id)

    if channel_id is None:
        await msg.reply_text(
            "<b>Log Channel kaise set karein:</b>\n"
            "1. Apne channel mein mujhe Admin (Post Messages) banao.\n"
            "2. Channel se koi bhi message yahan forward karke us par <code>/setlog</code> reply karo\n"
            "<i>(ya seedha <code>/setlog -100xxxxxxxxxx</code> likho)</i>",
            parse_mode="HTML",
        )
        return

    try:
        await context.bot.send_message(
            channel_id,
            f"✅ Yeh channel ab <b>{escape(chat.title or 'Group')}</b> (<code>{chat.id}</code>) "
            f"ke <b>Vexena Log Channel</b> ke roop mein connected hai.",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await msg.reply_text(
            f"⚠️ Channel mein message nahi bhej paya: {escape(e.message)}\n"
            "Check karo ki main us channel mein Admin (Post Messages) hoon.",
            parse_mode="HTML",
        )
        return

    LOG_CHANNELS[chat.id] = channel_id
    await repo.save_log_channel(chat.id, channel_id)
    await msg.reply_text(
        f"✅ Log channel set ho gaya: <code>{channel_id}</code> (DB synced).",
        parse_mode="HTML",
    )


async def unsetlog_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return

    msg = update.effective_message
    chat = update.effective_chat
    if not msg or not chat:
        return

    if chat.id not in LOG_CHANNELS:
        await msg.reply_text("Is group mein koi log channel set nahi hai.")
        return

    LOG_CHANNELS.pop(chat.id, None)
    await repo.save_log_channel(chat.id, None)
    await msg.reply_text("🗑 Log channel disconnect kar diya gaya (DB synced).")


async def logchannel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return

    msg = update.effective_message
    chat = update.effective_chat
    if not msg or not chat:
        return

    channel_id = LOG_CHANNELS.get(chat.id)
    if not channel_id:
        await msg.reply_text(
            "Koi log channel connected nahi hai. Set karne ke liye <code>/setlog</code> use karo.",
            parse_mode="HTML",
        )
        return

    await msg.reply_text(
        f"📋 Connected Log Channel ID: <code>{channel_id}</code>",
        parse_mode="HTML",
    )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("setlog", setlog_cmd))
    app.add_handler(CommandHandler("unsetlog", unsetlog_cmd))
    app.add_handler(CommandHandler("logchannel", logchannel_cmd))
