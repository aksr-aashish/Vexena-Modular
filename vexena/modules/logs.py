import logging
from datetime import datetime, timezone, timedelta
from html import escape
from telegram import Update, Bot, Chat, User
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import is_group_admin, ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID
from vexena.db import repo
from vexena.modules.users import resolve_target, send_target_error, display_target

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}

# In-memory Write-Through Cache: {group_chat_id: log_channel_id}
LOG_CHANNELS: dict[int, int] = {}


def _fmt_ist(ts: float | None) -> str:
    if not ts:
        return "N/A"
    return datetime.fromtimestamp(ts, tz=IST).strftime("%d %b %I:%M %p")


def _fmt_user_ref(uid: int | None, users_map: dict[int, dict], zero_label: str = "System / Anon") -> str:
    if uid is None:
        return "N/A"
    if uid == 0:
        return zero_label
    info = users_map.get(uid)
    if info and info.get("first_name"):
        return f"{escape(info['first_name'])} (<code>{uid}</code>)"
    if info and info.get("username"):
        return f"@{escape(info['username'])} (<code>{uid}</code>)"
    return f"<code>{uid}</code>"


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

    if msg.reply_to_message:
        fwd = getattr(msg.reply_to_message, "forward_origin", None)
        if fwd and getattr(fwd, "chat", None) and fwd.chat.type == "channel":
            channel_id = fwd.chat.id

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


async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return

    target_id, _, label, rest_args, _ = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/history [limit]</code>\n"
        "• <code>/history @username [limit]</code>\n"
        "• <code>/history 123456789 [limit]</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return
    if target_id == chat.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Channel ya Anonymous Admin ka history record nahi hota.")
        return

    limit = 10
    if rest_args and rest_args[0].isascii() and rest_args[0].isdigit():
        limit = max(1, min(int(rest_args[0]), 25))

    rows = await repo.fetch_user_history(chat.id, target_id, limit)
    if rows is None:
        await msg.reply_text("⚠️ MongoDB connected nahi hai — moderation history abhi unavailable hai.")
        return
    if not rows:
        await msg.reply_text(
            f"📜 {display_target(target_id, label)} ka is group mein koi moderation record nahi mila.",
            parse_mode="HTML",
        )
        return

    admin_ids = [r["admin_id"] for r in rows if r.get("admin_id")]
    users_map = await repo.get_users_by_ids(admin_ids)

    lines = [f"📜 <b>History — {display_target(target_id, label)}</b> (last {len(rows)}):\n"]
    total_len = len(lines[0])
    for i, r in enumerate(rows, 1):
        action = escape(str(r.get("action") or "action").upper())
        ts = _fmt_ist(r.get("timestamp"))
        by = _fmt_user_ref(r.get("admin_id"), users_map)
        raw_reason = str(r.get("reason") or "").strip()
        if len(raw_reason) > 90:
            raw_reason = raw_reason[:90] + "..."
        reason_part = f" — {escape(raw_reason)}" if raw_reason else ""
        entry = f"<b>{i}.</b> <code>#{action}</code> · <i>{ts}</i>\n    By: {by}{reason_part}"
        if total_len + len(entry) + 1 > 3900:
            lines.append("<i>...(baaki entries length limit ki wajah se skip ki gayi)</i>")
            break
        lines.append(entry)
        total_len += len(entry) + 1

    await msg.reply_text("\n".join(lines), parse_mode="HTML")


async def recentlogs_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return

    limit = 15
    action_filter = None
    if context.args:
        first = context.args[0].strip()
        if first.isascii() and first.isdigit():
            limit = max(1, min(int(first), 25))
        else:
            action_filter = first.lstrip("#").lower()
            if len(context.args) > 1 and context.args[1].isascii() and context.args[1].isdigit():
                limit = max(1, min(int(context.args[1]), 25))

    rows = await repo.fetch_recent_logs(chat.id, limit, action_filter)
    if rows is None:
        await msg.reply_text("⚠️ MongoDB connected nahi hai — recent logs abhi unavailable hai.")
        return
    if not rows:
        extra = f" (filter: <code>{escape(action_filter)}</code>)" if action_filter else ""
        await msg.reply_text(
            f"📋 Is group mein abhi koi moderation log nahi mila{extra}.",
            parse_mode="HTML",
        )
        return

    lookup_ids = []
    for r in rows:
        if r.get("admin_id"):
            lookup_ids.append(r["admin_id"])
        if r.get("target_id"):
            lookup_ids.append(r["target_id"])
    users_map = await repo.get_users_by_ids(lookup_ids)

    header = f"📋 <b>Recent Logs</b> (last {len(rows)}"
    if action_filter:
        header += f", filter: <code>#{escape(action_filter.upper())}</code>"
    header += "):\n"
    lines = [header]
    total_len = len(header)

    for i, r in enumerate(rows, 1):
        action = escape(str(r.get("action") or "action").upper())
        ts = _fmt_ist(r.get("timestamp"))
        by = _fmt_user_ref(r.get("admin_id"), users_map)
        target = _fmt_user_ref(r.get("target_id"), users_map)
        raw_reason = str(r.get("reason") or "").strip()
        if len(raw_reason) > 70:
            raw_reason = raw_reason[:70] + "..."
        reason_part = f"\n    Note: {escape(raw_reason)}" if raw_reason else ""
        entry = (
            f"<b>{i}.</b> <code>#{action}</code> · <i>{ts}</i>\n"
            f"    User: {target} | By: {by}{reason_part}"
        )
        if total_len + len(entry) + 1 > 3900:
            lines.append("<i>...(baaki entries length limit ki wajah se skip ki gayi)</i>")
            break
        lines.append(entry)
        total_len += len(entry) + 1

    await msg.reply_text("\n".join(lines), parse_mode="HTML")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("setlog", setlog_cmd))
    app.add_handler(CommandHandler("unsetlog", unsetlog_cmd))
    app.add_handler(CommandHandler("logchannel", logchannel_cmd))
    app.add_handler(CommandHandler("history", history_cmd))
    app.add_handler(CommandHandler("recentlogs", recentlogs_cmd))
