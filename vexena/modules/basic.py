import platform
import time
from datetime import timedelta
import psutil
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

BOT_START_TIME = time.time()


def get_system_stats() -> str:
    """System stats (Uptime, CPU, RAM, Disk, Python) return karta hai."""
    uptime_secs = int(time.time() - BOT_START_TIME)
    uptime_str = str(timedelta(seconds=uptime_secs))

    cpu = psutil.cpu_percent(interval=0.5)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")

    ram_used = mem.used / (1024 ** 3)
    ram_total = mem.total / (1024 ** 3)
    disk_used = disk.used / (1024 ** 3)
    disk_total = disk.total / (1024 ** 3)

    return (
        f"✦ *Vexena System Stats*\n"
        f"• *Uptime:* `{uptime_str}`\n"
        f"• *CPU:* `{cpu}%`\n"
        f"• *RAM:* `{ram_used:.2f} GB / {ram_total:.2f} GB ({mem.percent}%)`\n"
        f"• *Disk:* `{disk_used:.2f} GB / {disk_total:.2f} GB ({disk.percent}%)`\n"
        f"• *Python:* `{platform.python_version()}`\n"
        f"• *OS:* `{platform.system()} {platform.machine()}`"
    )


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
            "• `/pin` — reply wala message pin\n"
            "• `/unpin` — message unpin"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_fun":
        text = (
            "*Fun & Utility*\n"
            "• `/id` — Chat ID aur User ID\n"
            "• `/info` — User ki poori profile info\n"
            "• `/stats` — Bot aur system stats\n"
            "• `/vibe` — Reply karke kisi ka aaj ka vibe check\n"
            "• `/roast` — Friendly Hinglish roast\n"
            "• `/ship` — Fun compatibility check\n"
            "• `/coin` — Toss (Heads/Tails)"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_close":
        await query.message.delete()


def register_handlers(app: Application):
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("info", info_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(help_callback, pattern="^help_"))
