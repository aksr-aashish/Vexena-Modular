import os
import platform
import shutil
import time
from datetime import timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

BOT_START_TIME = time.time()


def get_ram_info() -> str:
    """Android/Termux aur Linux par /proc/meminfo se RAM read karta hai."""
    try:
        meminfo = {}
        with open("/proc/meminfo", "r") as f:
            for line in f:
                parts = line.split(":")
                if len(parts) == 2:
                    meminfo[parts[0].strip()] = int(parts[1].strip().split()[0])
        total_kb = meminfo.get("MemTotal", 0)
        avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
        used_kb = total_kb - avail_kb
        if total_kb > 0:
            used_gb = used_kb / (1024 ** 2)
            total_gb = total_kb / (1024 ** 2)
            pct = (used_kb / total_kb) * 100
            return f"{used_gb:.2f} GB / {total_gb:.2f} GB ({pct:.1f}%)"
    except Exception:
        pass
    return "N/A"


def get_system_stats() -> str:
    """System stats (Uptime, CPU Load, RAM, Disk, Python) return karta hai."""
    uptime_secs = int(time.time() - BOT_START_TIME)
    uptime_str = str(timedelta(seconds=uptime_secs))

    # CPU load average (Android/Linux par safe hai)
    try:
        load1, _, _ = os.getloadavg()
        cpu_str = f"Load {load1:.2f} ({os.cpu_count() or 1} cores)"
    except Exception:
        cpu_str = f"{os.cpu_count() or 1} cores"

    # Disk usage
    try:
        total, used, _ = shutil.disk_usage("/")
        disk_used = used / (1024 ** 3)
        disk_total = total / (1024 ** 3)
        disk_pct = (used / total) * 100 if total else 0
        disk_str = f"{disk_used:.2f} GB / {disk_total:.2f} GB ({disk_pct:.1f}%)"
    except Exception:
        disk_str = "N/A"

    ram_str = get_ram_info()

    return (
        f"✦ *Vexena System Stats*\n"
        f"• *Uptime:* `{uptime_str}`\n"
        f"• *CPU:* `{cpu_str}`\n"
        f"• *RAM:* `{ram_str}`\n"
        f"• *Disk:* `{disk_str}`\n"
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
