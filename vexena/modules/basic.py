import asyncio
import os
import platform
import shutil
import time
from datetime import timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

BOT_START_TIME = time.time()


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


def get_help_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("Moderation", callback_data="help_mod"),
            InlineKeyboardButton("Fun & Utility", callback_data="help_fun"),
        ],
        [
            InlineKeyboardButton("🛡 Anti-Spam", callback_data="help_as_menu"),
            InlineKeyboardButton("👋 Welcome", callback_data="help_welcome"),
        ],
        [
            InlineKeyboardButton("📝 Notes & Filters", callback_data="help_notes"),
            InlineKeyboardButton("🔒 Rules & Locks", callback_data="help_locks"),
        ],
        [
            InlineKeyboardButton("👑 Admin Tools", callback_data="help_admin"),
            InlineKeyboardButton("📋 Log Channel", callback_data="help_logs"),
        ],
        [
            InlineKeyboardButton("🚫 Blacklist", callback_data="help_blacklist"),
        ],
        [
            InlineKeyboardButton("Close", callback_data="help_close"),
        ],
    ])


def get_antispam_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📜 Commands", callback_data="help_as_cmds"),
            InlineKeyboardButton("⚙️ Features", callback_data="help_as_feat"),
        ],
        [
            InlineKeyboardButton("ℹ️ Limits (Kya Nahi)", callback_data="help_as_lim"),
        ],
        [
            InlineKeyboardButton("⬅️ Back to Help", callback_data="help_main"),
        ],
    ])


def get_back_to_as_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Back to Anti-Spam", callback_data="help_as_menu")],
    ])


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user.first_name
    await update.message.reply_text(
        f"Hello {user}! Main *Vexena* hoon — aapka group management bot.\n"
        "Saare commands dekhne ke liye /help dabao.",
        parse_mode="Markdown",
        reply_markup=get_help_keyboard(),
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

    if query.data == "help_main":
        await query.edit_message_text(
            "✦ *Vexena Help Menu*\nNeeche se category select karo:",
            parse_mode="Markdown",
            reply_markup=get_help_keyboard(),
        )
    elif query.data == "help_mod":
        text = (
            "*Moderation Commands (Admins)*\n"
            "• `/ban` `/unban` — reply karke ban ya unban\n"
            "• `/kick` — reply karke group se kick\n"
            "• `/mute [mins]` — reply karke mute (default 30m)\n"
            "• `/unmute` — reply karke unmute\n"
            "• `/warn` — 3/3 par 1h auto-mute + Ban/Unmute buttons\n"
            "• `/warns` `/resetwarns` — warnings dekho ya clear karo\n"
            "• `/del` — reply wala message delete\n"
            "• `/purge` — reply se neeche tak bulk delete\n"
            "• `/pin` `/unpin` — message pin ya unpin"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_fun":
        text = (
            "*Fun & Utility*\n"
            "• `/remind <mins> <msg>` — Quick reminder\n"
            "• `/afk [reason]` — AFK mode ON/auto-OFF (DB synced)\n"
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
    elif query.data == "help_welcome":
        text = (
            "👋 *Welcome & Goodbye (Admins)*\n"
            "• `/welcome` — Current settings dekho\n"
            "• `/welcome on` | `off` — Welcome ON/OFF karo\n"
            "• `/goodbye on` | `off` — Goodbye ON/OFF karo\n"
            "• `/setwelcome <text>` — Custom welcome set karo (ya reply karke)\n"
            "• `/setgoodbye <text>` — Custom goodbye set karo (ya reply karke)\n\n"
            "*Placeholders:* `{name}`, `{mention}`, `{chat}`"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_notes":
        text = (
            "📝 *Notes & Filters (DB Synced)*\n\n"
            "*Notes:*\n"
            "• `/save <name> <text>` — Note save karo (Admin, reply bhi chalega)\n"
            "• `/get <name>` ya `#name` — Saved note dekho\n"
            "• `/clear <name>` — Note delete karo (Admin)\n"
            "• `/notes` — Saare saved notes ki list\n\n"
            "*Filters (Auto-Reply):*\n"
            "• `/filter <word> <reply>` — Filter lagao (Admin, reply bhi chalega)\n"
            "• `/stop <word>` — Filter hatao (Admin)\n"
            "• `/filters` — Active filters ki list"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_locks":
        text = (
            "🔒 *Rules & Locks (DB Synced)*\n\n"
            "*Group Rules:*\n"
            "• `/setrules <text>` — Rules set karo (Admin, reply bhi chalega)\n"
            "• `/rules` — Group rules dekho\n"
            "• `/clearrules` — Rules delete karo (Admin)\n\n"
            "*Locks (Admins Only):*\n"
            "• `/lock <type>` — Block karo (e.g. `/lock sticker gif`)\n"
            "• `/unlock <type>` | `all` — Lock hatao\n"
            "• `/locks` — Active locks ki list\n"
            "• `/locktypes` — Available lock types dekho"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_admin":
        text = (
            "👑 *Admin Tools (Admins Only)*\n"
            "• `/promote [title]` — Reply karke admin banao (optional custom title)\n"
            "• `/demote` — Reply karke admin se hatao\n"
            "• `/invitelink` — Group ka invite link nikalo\n"
            "• `/settitle <name>` — Group ka naam badlo\n"
            "• `/setdesc <text>` — Group ka description badlo\n"
            "• `/zombies` — Deleted accounts check/remove karo (reply par)"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_logs":
        text = (
            "📋 *Admin Log Channel (DB Synced)*\n"
            "Group ke ban, kick, mute, warn, promote aur demote actions live channel mein bhejne ke liye.\n\n"
            "• `/setlog` — Channel ke forwarded message par reply karo (ya `/setlog -100...`)\n"
            "• `/unsetlog` — Log channel disconnect karo\n"
            "• `/logchannel` — Connected channel ID dekho\n\n"
            "_Note: Bot ko channel mein Admin (Post Messages) hona chahiye._"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_blacklist":
        text = (
            "🚫 *Group Blacklist (DB Synced)*\n"
            "Is group ke liye custom banned words/phrases (admins par apply nahi hota).\n\n"
            "• `/addblock <word>` — Word ya phrase blocklist mein add karo\n"
            "• `/rmblock <word>` — Word ya phrase hatao\n"
            "• `/blacklist` — Saare blacklisted words dekho\n"
            "• `/clearblacklist` — Poori blacklist clear karo"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_as_menu":
        text = (
            "🛡 *Anti-Spam Module*\n\n"
            "Apne group ko flood, links, scam keywords, aur raids se bachane ke liye.\n"
            "Neeche se select karo:"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_antispam_keyboard()
        )
    elif query.data == "help_as_cmds":
        text = (
            "🛡 *Anti-Spam Commands (Admin Only)*\n\n"
            "• `/antispam` — Status, Raid Shield & DB stats\n"
            "• `/antispam on` — Anti-Spam chalu karo\n"
            "• `/antispam off` — Anti-Spam band karo\n"
            "• `/antispam unlock` — Raid lockdown hatao\n"
            "• `/antispam reload` — Keywords reload karo (Local + MongoDB)\n"
            "• `/allow <word>` — Word/domain whitelist karo\n"
            "• `/reportspam` — Reply karke spam sikhao + delete karo\n"
            "• `/trust` — User ka Trust Score & Watchlist status dekho"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_back_to_as_keyboard()
        )
    elif query.data == "help_as_feat":
        text = (
            "⚙️ *Anti-Spam Kya Kar Sakta Hai*\n\n"
            "• *Flood Guard:* 5s mein 5+ messages delete karta hai\n"
            "• *Duplicate Filter:* 3x same message delete karta hai\n"
            "• *Link Blocker:* Normal + hidden links block karta hai\n"
            "• *Caps & Emoji Shield:* 75%+ CAPS aur 10+ emoji bombs rokta hai\n"
            "• *Scam Keywords:* `spam_words.txt` + MongoDB regex filter\n"
            "• *Self-Learning:* `/reportspam` se seekhe patterns (60%+ match) rokta hai\n"
            "• *Raid Shield:* 10s mein 5+ joins par admin alert (5m lock)\n"
            "• *Trust & Watchlist:* Score `-6` hone par admin Mute/Ignore alert\n"
            "• *DB Sync:* Restart ke baad bhi settings aur trust safe rehta hai"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_back_to_as_keyboard()
        )
    elif query.data == "help_as_lim":
        text = (
            "ℹ️ *Anti-Spam Ki Limits (Kya Nahi Karta)*\n\n"
            "• Group *Admins/Owner* par action nahi leta\n"
            "• Photo/Video ke *andar likha text (OCR)* nahi padhta (sirf caption)\n"
            "• Voice/Audio ka content scan nahi karta\n"
            "• Auto *permanent ban* nahi karta (sirf delete + 30m mute alert)\n"
            "• Sirf *Groups* mein kaam karta hai, DM mein nahi"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_back_to_as_keyboard()
        )
    elif query.data == "help_close":
        await query.message.delete()


def register_handlers(app: Application):
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("remind", remind_cmd))
    app.add_handler(CommandHandler("poll", poll_cmd))
    app.add_handler(CommandHandler("admins", admins_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("info", info_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(help_callback, pattern="^help_"))
