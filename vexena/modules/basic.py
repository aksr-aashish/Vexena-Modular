import asyncio
import os
import platform
import shutil
import time
from datetime import timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

BOT_START_TIME = time.time()

# In-memory AFK tracker: {user_id: {"name": str, "reason": str, "since": float}}
AFK_USERS: dict[int, dict] = {}


def get_bot_ram() -> str:
    """Sirf Vexena Python process ka exact RAM usage (MB) return karta hai."""
    try:
        with open("/proc/self/status", "r") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    kb = int(line.split()[1])
                    return f"{kb / 1024:.1f} MB"
    except Exception:
        pass
    return "N/A"


def get_system_stats() -> str:
    """System stats (Uptime, Bot RAM, CPU Load, Disk, Python) return karta hai."""
    uptime_secs = int(time.time() - BOT_START_TIME)
    uptime_str = str(timedelta(seconds=uptime_secs))

    try:
        load1, _, _ = os.getloadavg()
        cpu_str = f"Load {load1:.2f} ({os.cpu_count() or 1} cores)"
    except Exception:
        cpu_str = f"{os.cpu_count() or 1} cores"

    try:
        total, used, _ = shutil.disk_usage("/")
        disk_used = used / (1024 ** 3)
        disk_total = total / (1024 ** 3)
        disk_pct = (used / total) * 100 if total else 0
        disk_str = f"{disk_used:.2f} GB / {disk_total:.2f} GB ({disk_pct:.1f}%)"
    except Exception:
        disk_str = "N/A"

    return (
        f"✦ *Vexena System Stats*\n"
        f"• *Uptime:* `{uptime_str}`\n"
        f"• *Bot RAM:* `{get_bot_ram()}`\n"
        f"• *CPU:* `{cpu_str}`\n"
        f"• *Disk:* `{disk_str}`\n"
        f"• *Python:* `{platform.python_version()}`\n"
        f"• *OS:* `{platform.system()} {platform.machine()}`"
    )


def _format_duration(seconds: float) -> str:
    secs = int(seconds)
    if secs < 60:
        return f"{secs}s"
    mins, secs = divmod(secs, 60)
    if mins < 60:
        return f"{mins}m {secs}s"
    hrs, mins = divmod(mins, 60)
    return f"{hrs}h {mins}m"


def get_help_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("Moderation", callback_data="help_mod"),
            InlineKeyboardButton("Fun & Utility", callback_data="help_fun"),
        ],
        [
            InlineKeyboardButton("Close", callback_data="help_close"),
        ],
    ])


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user.first_name
    await update.message.reply_text(
        f"Hello {user}! Main *Vexena* hoon — aapka group management bot.\n"
        "Saare commands dekhne ke liye /help dabao.",
        parse_mode="Markdown",
    )


async def remind_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Format: /remind 10 paani peena hai"""
    if len(context.args) < 2 or not context.args[0].isdigit():
        await update.message.reply_text(
            "Format: `/remind <minutes> <message>`\nExample: `/remind 10 paani peena hai`",
            parse_mode="Markdown",
        )
        return

    mins = int(context.args[0])
    if mins <= 0 or mins > 1440:
        await update.message.reply_text("Time 1 se 1440 minutes (24h) ke beech rakho.")
        return

    note = " ".join(context.args[1:])
    msg = update.message
    user_name = update.effective_user.first_name

    await msg.reply_text(
        f"Reminder set! `{mins} min` baad yaad dila dunga.",
        parse_mode="Markdown",
    )

    async def send_reminder():
        await asyncio.sleep(mins * 60)
        await msg.reply_text(
            f"⏰ *Reminder ({user_name}):* {note}",
            parse_mode="Markdown",
        )

    asyncio.create_task(send_reminder())


async def afk_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    reason = " ".join(context.args) if context.args else "Busy hoon"
    AFK_USERS[user.id] = {
        "name": user.first_name,
        "reason": reason,
        "since": time.time(),
    }
    await update.message.reply_text(
        f"*{user.first_name}* ab AFK hai!\n• *Reason:* {reason}",
        parse_mode="Markdown",
    )


async def afk_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Agar AFK user message kare to AFK hata deta hai; reply pe batata hai."""
    msg = update.effective_message
    user = update.effective_user
    if not msg or not user:
        return

    if user.id in AFK_USERS:
        data = AFK_USERS.pop(user.id)
        away = _format_duration(time.time() - data["since"])
        await msg.reply_text(
            f"Welcome back *{user.first_name}*! Aap `{away}` baad wapas aaye.",
            parse_mode="Markdown",
        )

    if msg.reply_to_message and msg.reply_to_message.from_user:
        replied_id = msg.reply_to_message.from_user.id
        if replied_id in AFK_USERS:
            data = AFK_USERS[replied_id]
            away = _format_duration(time.time() - data["since"])
            await msg.reply_text(
                f"*{data['name']}* abhi AFK hai (`{away}` se).\n• *Reason:* {data['reason']}",
                parse_mode="Markdown",
            )


async def poll_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Format: /poll Sawal | Option1 | Option2 | Option3"""
    raw = " ".join(context.args)
    parts = [p.strip() for p in raw.split("|") if p.strip()]
    if len(parts) < 3:
        await update.message.reply_text(
            "Format: `/poll Aaj kya khayein | Biryani | Pizza | Momo`",
            parse_mode="Markdown",
        )
        return

    question = parts[0]
    options = parts[1:10]
    await update.effective_chat.send_poll(
        question=question,
        options=options,
        is_anonymous=False,
    )


async def admins_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if chat.type == "private":
        await update.message.reply_text("Yeh command sirf groups mein kaam karta hai.")
        return

    admins = await chat.get_administrators()
    lines = ["*Group Admins:*"]
    for member in admins:
        role = "👑" if member.status == "creator" else "•"
        lines.append(f"{role} {member.user.first_name}")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def id_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    user = update.effective_user
    text = f"• *Chat ID:* `{chat.id}`\n• *Your ID:* `{user.id}`"

    if update.message.reply_to_message:
        replied_user = update.message.reply_to_message.from_user
        text += f"\n• *Replied User ID:* `{replied_user.id}`"

    await update.message.reply_text(text, parse_mode="Markdown")


async def info_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    target = (
        update.message.reply_to_message.from_user
        if update.message.reply_to_message
        else update.effective_user
    )
    username = f"@{target.username}" if target.username else "None"
    member = await update.effective_chat.get_member(target.id)

    text = (
        f"*User Info*\n"
        f"• *Name:* {target.first_name}\n"
        f"• *Username:* {username}\n"
        f"• *User ID:* `{target.id}`\n"
        f"• *Status:* `{member.status}`\n"
        f"• *Is Bot:* `{'Yes' if target.is_bot else 'No'}`"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(get_system_stats(), parse_mode="Markdown")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "✦ *Vexena Help Menu*\nNeeche se category select karo:",
        parse_mode="Markdown",
        reply_markup=get_help_keyboard(),
    )


async def help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "help_mod":
        text = (
            "*Moderation Commands (Admins)*\n"
            "• `/ban` — reply karke ban\n"
            "• `/mute [mins]` — reply karke mute (default 30m)\n"
            "• `/unmute` — reply karke unmute\n"
            "• `/warn` — 3/3 warnings par 1h auto-mute\n"
            "• `/del` — reply wala message delete\n"
            "• `/purge` — reply se neeche tak bulk delete\n"
            "• `/pin` — reply wala message pin\n"
            "• `/unpin` — message unpin"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_fun":
        text = (
            "*Fun & Utility*\n"
            "• `/remind <mins> <msg>` — Quick reminder\n"
            "• `/afk [reason]` — AFK mode ON/auto-OFF\n"
            "• `/poll Q | Opt1 | Opt2` — Quick poll\n"
            "• `/rps` — Rock Paper Scissors (buttons)\n"
            "• `/truth` `/dare` — Party game\n"
            "• `/admins` — Group admins list\n"
            "• `/id` — Chat ID aur User ID\n"
            "• `/info` — User ki poori profile info\n"
            "• `/stats` — Bot aur system stats\n"
            "• `/vibe` `/roast` `/ship` `/decide`\n"
            "• `/dice` `/dart` `/football` `/slot` `/coin`"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_close":
        await query.message.delete()


def register_handlers(app: Application):
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("remind", remind_cmd))
    app.add_handler(CommandHandler("afk", afk_cmd))
    app.add_handler(CommandHandler("poll", poll_cmd))
    app.add_handler(CommandHandler("admins", admins_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("info", info_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(help_callback, pattern="^help_"))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, afk_watcher), group=1)
data == "help_close":
        await query.message.delete()


def register_handlers(app: Application):
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("remind", remind_cmd))
    app.add_handler(CommandHandler("afk", afk_cmd))
    app.add_handler(CommandHandler("poll", poll_cmd))
    app.add_handler(CommandHandler("admins", admins_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("info", info_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(help_callback, pattern="^help_"))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, afk_watcher), group=1)
    
