from html import escape
from telegram import Update, Bot, Chat, User
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import is_admin
from vexena.db import repo

# In-memory Write-Through Cache: {group_chat_id: log_channel_id}
LOG_CHANNELS: dict[int, int] = {}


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
    chat: Chat,
    admin: User | None,
    action: str,
    target: User | int | None = None,
    reason: str = "",
):
    """Agar group ka log channel set hai to wahan clean formatted log bhejta hai."""
    channel_id = LOG_CHANNELS.get(chat.id)
    if not channel_id:
        return

    group_title = escape(chat.title or str(chat.id))
    admin_str = (
        f"<a href='tg://user?id={admin.id}'>{escape(admin.first_name or 'Admin')}</a> (<code>{admin.id}</code>)"
        if admin
        else "Anonymous Admin"
    )

    if isinstance(target, User):
        target_str = (
            f"<a href='tg://user?id={target.id}'>{escape(target.first_name or 'User')}</a> (<code>{target.id}</code>)"
        )
    elif isinstance(target, int):
        target_str = f"<code>{target}</code>"
    else:
        target_str = "N/A"

    text = (
        f"📋 <b>#{escape(action.upper())}</b>\n"
        f"• <b>Group:</b> {group_title} (<code>{chat.id}</code>)\n"
        f"• <b>Admin:</b> {admin_str}\n"
        f"• <b>User:</b> {target_str}"
    )
    if reason:
        text += f"\n• <b>Reason:</b> {escape(reason)}"

    try:
        await bot.send_message(channel_id, text, parse_mode="HTML")
    except TelegramError:
        pass


async def setlog_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return

    msg = update.effective_message
    channel_id = None

    # Method 1: Channel se forwarded message par reply
    if msg and msg.reply_to_message:
        fwd = getattr(msg.reply_to_message, "forward_origin", None)
        if fwd and getattr(fwd, "chat", None) and fwd.chat.type == "channel":
            channel_id = fwd.chat.id

    # Method 2: Direct channel ID (/setlog -100...)
    if channel_id is None and context.args:
        raw_id = context.args[0].strip()
        if raw_id.lstrip("-").isdigit():
            channel_id = int(raw_id)

    if channel_id is None:
        await update.message.reply_text(
            "<b>Log Channel kaise set karein:</b>\n"
            "1. Apne channel mein mujhe Admin (Post Messages) banao.\n"
            "2. Channel se koi bhi message yahan forward karke us par <code>/setlog</code> reply karo\n"
            "<i>(ya seedha <code>/setlog -100xxxxxxxxxx</code> likho)</i>",
            parse_mode="HTML",
        )
        return

    chat = update.effective_chat
    try:
        await context.bot.send_message(
            channel_id,
            f"✅ Yeh channel ab <b>{escape(chat.title or 'Group')}</b> (<code>{chat.id}</code>) "
            f"ke <b>Vexena Log Channel</b> ke roop mein connected hai.",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await update.message.reply_text(
            f"⚠️ Channel mein message nahi bhej paya: {escape(e.message)}\n"
            "Check karo ki main us channel mein Admin (Post Messages) hoon.",
            parse_mode="HTML",
        )
        return

    LOG_CHANNELS[chat.id] = channel_id
    await repo.save_log_channel(chat.id, channel_id)
    await update.message.reply_text(
        f"✅ Log channel set ho gaya: <code>{channel_id}</code> (DB synced).",
        parse_mode="HTML",
    )


async def unsetlog_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return

    chat_id = update.effective_chat.id
    if chat_id not in LOG_CHANNELS:
        await update.message.reply_text("Is group mein koi log channel set nahi hai.")
        return

    LOG_CHANNELS.pop(chat_id, None)
    await repo.save_log_channel(chat_id, None)
    await update.message.reply_text("🗑 Log channel disconnect kar diya gaya (DB synced).")


async def logchannel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return

    channel_id = LOG_CHANNELS.get(update.effective_chat.id)
    if not channel_id:
        await update.message.reply_text("Koi log channel connected nahi hai. Set karne ke liye <code>/setlog</code> use karo.", parse_mode="HTML")
        return

    await update.message.reply_text(
        f"📋 Connected Log Channel ID: <code>{channel_id}</code>",
        parse_mode="HTML",
    )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("setlog", setlog_cmd))
    app.add_handler(CommandHandler("unsetlog", unsetlog_cmd))
    app.add_handler(CommandHandler("logchannel", logchannel_cmd))
