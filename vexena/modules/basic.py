import asyncio
import os
import platform
import shutil
import time
from datetime import timedelta
from html import escape
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
from vexena.utils.helpers import parse_duration, ANON_ADMIN_ID
from vexena.db import repo
from vexena.modules.users import resolve_target, send_target_error

BOT_START_TIME = time.time()
MAX_REMIND_MINUTES = 10080  # 7 days
ADMIN_PERMS = (
    "delete_messages+restrict_members+pin_messages"
    "+invite_users+manage_chat+promote_members+change_info"
)


def get_bot_ram() -> str:
    try:
        with open("/proc/self/status", "r") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return f"{int(line.split()[1]) / 1024:.1f} MB"
    except Exception:
        pass
    return "N/A"


def get_system_stats() -> str:
    uptime_str = str(timedelta(seconds=int(time.time() - BOT_START_TIME)))
    try:
        load1, _, _ = os.getloadavg()
        cpu_str = f"Load {load1:.2f} ({os.cpu_count() or 1} cores)"
    except Exception:
        cpu_str = f"{os.cpu_count() or 1} cores"

    try:
        total, used, _ = shutil.disk_usage("/")
        pct = (used / total) * 100 if total else 0
        disk_str = f"{used / (1024**3):.2f} GB / {total / (1024**3):.2f} GB ({pct:.1f}%)"
    except Exception:
        disk_str = "N/A"

    return (
        f"✦ <b>Vexena System Stats</b>\n\n"
        f"• <b>Uptime:</b> <code>{escape(uptime_str)}</code>\n"
        f"• <b>Bot RAM:</b> <code>{escape(get_bot_ram())}</code>\n"
        f"• <b>CPU:</b> <code>{escape(cpu_str)}</code>\n"
        f"• <b>Disk:</b> <code>{escape(disk_str)}</code>\n"
        f"• <b>Python:</b> <code>{escape(platform.python_version())}</code>\n"
        f"• <b>OS:</b> <code>{escape(platform.system() + ' ' + platform.machine())}</code>"
    )


def _pm_start_text(user_name: str, bot_name: str) -> str:
    return (
        f"✦ <b>Namaste {escape(user_name)}!</b>\n"
        f"Main <b>{escape(bot_name)}</b> hoon — aapka fast aur smart <b>Group Management Bot</b>.\n\n"
        f"<b>Main Features:</b>\n"
        f"• 🛡 <b>Anti-Spam &amp; Global Trust</b> — Cross-group score (<code>-10..+10</code>), Raid Shield &amp; AI-reviewed spam queue\n"
        f"• 🔨 <b>Moderation</b> — Reply, <code>@username</code> aur User ID se ban, mute, kick, warn\n"
        f"• ✅ <b>Approved Users</b> — Trusted members ko Anti-Spam, Locks &amp; Blacklist bypass\n"
        f"• 👋 <b>Welcome &amp; Rules</b> — Custom greeting, goodbye aur locks\n"
        f"• 📝 <b>Notes, Filters &amp; Blacklist</b> — DB synced auto-replies aur blocked words\n"
        f"• 📋 <b>Logs &amp; History</b> — Live log channel, <code>/history</code> &amp; <code>/recentlogs</code>\n\n"
        f"<i>Shuru karne ke liye neeche se option chunein:</i>"
    )


def _setup_guide_text() -> str:
    return (
        "🚀 <b>Vexena Quick Setup (2 min)</b>\n\n"
        "<b>1.</b> Neeche <b>Add Me to Your Group</b> dabakar group select kijiye.\n"
        "<b>2.</b> Mujhe <b>Admin</b> permissions dijiye (Delete, Restrict, Pin, Add Admins).\n"
        "<b>3.</b> Group mein <code>/setlog</code> se apna log channel connect kijiye.\n"
        "<b>4.</b> Protection chalu kijiye: <code>/antispam on</code> aur <code>/lock url</code>.\n"
        "<b>5.</b> Greeting &amp; rules set kijiye: <code>/setwelcome</code> aur <code>/setrules</code>.\n\n"
        "<i>Saare commands dekhne ke liye Help Menu kholein.</i>"
    )


def get_pm_start_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    rows = []
    if bot_username:
        rows.append([
            InlineKeyboardButton(
                "➕ Add Me to Your Group",
                url=f"[https://t.me/](https://t.me/){bot_username}?startgroup=true&admin={ADMIN_PERMS}",
            )
        ])
    rows.extend([
        [
            InlineKeyboardButton("📚 Commands & Help", callback_data="help_main"),
            InlineKeyboardButton("🚀 Quick Setup", callback_data="start_setup"),
        ],
        [
            InlineKeyboardButton("📊 Bot Status", callback_data="start_stats"),
            InlineKeyboardButton("✖️ Close", callback_data="help_close"),
        ],
    ])
    return InlineKeyboardMarkup(rows)


def get_group_start_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    row = []
    if bot_username:
        row.append(InlineKeyboardButton("💬 Open in PM", url=f"[https://t.me/](https://t.me/){bot_username}?start=help"))
    row.append(InlineKeyboardButton("📚 Commands", callback_data="help_main"))
    return InlineKeyboardMarkup([row])


def get_help_keyboard(is_pm: bool = False) -> InlineKeyboardMarkup:
    bottom = [InlineKeyboardButton("✖️ Close", callback_data="help_close")]
    if is_pm:
        bottom.insert(0, InlineKeyboardButton("🏠 Home", callback_data="start_home"))
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔨 Moderation", callback_data="help_mod"),
            InlineKeyboardButton("🎲 Fun & Utility", callback_data="help_fun"),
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
            InlineKeyboardButton("📋 Logs & History", callback_data="help_logs"),
        ],
        [
            InlineKeyboardButton("🚫 Blacklist", callback_data="help_blacklist"),
            InlineKeyboardButton("✅ Approved Users", callback_data="help_approved"),
        ],
        bottom,
    ])


def get_back_to_help_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("⬅️ Back to Help", callback_data="help_main"),
        InlineKeyboardButton("✖️ Close", callback_data="help_close"),
    ]])


def get_antispam_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📜 Commands", callback_data="help_as_cmds"),
            InlineKeyboardButton("⚙️ Features", callback_data="help_as_feat"),
        ],
        [InlineKeyboardButton("ℹ️ Limits (Kya Nahi)", callback_data="help_as_lim")],
        [InlineKeyboardButton("⬅️ Back to Help", callback_data="help_main")],
    ])


def get_back_to_as_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("⬅️ Back to Anti-Spam", callback_data="help_as_menu"),
    ]])


# ---------------- REMINDERS (DB SYNCED) ----------------

async def _deliver_reminder(
    bot,
    rem_id: int | None,
    chat_id: int,
    message_id: int,
    user_name: str,
    note: str,
    delay: float,
    overdue: bool = False,
):
    if delay > 0:
        await asyncio.sleep(delay)

    prefix = "⏰ <b>Reminder (restart ke baad):</b>" if overdue else "⏰ <b>Reminder:</b>"
    text = f"{prefix} {escape(user_name)}\n• {escape(note)}"
    try:
        await bot.send_message(
            chat_id, text, parse_mode="HTML", reply_to_message_id=message_id
        )
    except TelegramError:
        try:
            await bot.send_message(chat_id, text, parse_mode="HTML")
        except TelegramError:
            pass

    if rem_id is not None:
        try:
            await repo.delete_reminder(rem_id)
        except Exception:
            pass


async def load_pending_reminders(app: Application):
    """Startup par pending reminders ko PostgreSQL se dobara schedule karta hai."""
    try:
        rows = await repo.get_pending_reminders()
        now = time.time()
        for row in rows:
            delay = row["remind_at"] - now
            overdue = delay < -60
            asyncio.create_task(
                _deliver_reminder(
                    app.bot,
                    row["id"],
                    row["chat_id"],
                    row["message_id"],
                    row["user_name"],
                    row["note"],
                    max(2.0, delay),
                    overdue=overdue,
                )
            )
        print(f"✦ Pending Reminders Loaded: {len(rows)}")
    except Exception as e:
        print(f"⚠️ Reminders load skipped: {e}")


# ---------------- COMMANDS ----------------

async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    bot_name = context.bot.first_name or "Vexena"
    bot_username = context.bot.username or ""
    user_name = user.first_name if user and user.first_name else "Dost"

    if chat.type == "private":
        deep = context.args[0].strip().lower() if context.args else ""
        if deep == "help":
            await msg.reply_text(
                "✦ <b>Vexena Help Menu</b>\nNeeche se category select kijiye:",
                parse_mode="HTML",
                reply_markup=get_help_keyboard(is_pm=True),
            )
            return
        if deep == "setup":
            kb = []
            if bot_username:
                kb.append([InlineKeyboardButton(
                    "➕ Add Me to Your Group",
                    url=f"[https://t.me/](https://t.me/){bot_username}?startgroup=true&admin={ADMIN_PERMS}",
                )])
            kb.append([
                InlineKeyboardButton("📚 Help Menu", callback_data="help_main"),
                InlineKeyboardButton("⬅️ Home", callback_data="start_home"),
            ])
            await msg.reply_text(
                _setup_guide_text(), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)
            )
            return

        await msg.reply_text(
            _pm_start_text(user_name, bot_name),
            parse_mode="HTML",
            reply_markup=get_pm_start_keyboard(bot_username),
        )
    else:
        await msg.reply_text(
            f"👋 Hey <b>{escape(user_name)}</b>! Main <b>{escape(bot_name)}</b> hoon aur is group ke liye active hoon.",
            parse_mode="HTML",
            reply_markup=get_group_start_keyboard(bot_username),
        )


async def remind_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Format: /remind 10m paani peena hai (ya 2h / 1d / raw minutes)."""
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    if len(context.args) < 2:
        await msg.reply_text(
            "Format: <code>/remind &lt;time&gt; &lt;message&gt;</code>\n"
            "Example: <code>/remind 10m paani peena hai</code> ya <code>/remind 2h meeting</code>",
            parse_mode="HTML",
        )
        return

    mins = parse_duration(context.args[0])
    if mins is None or mins <= 0 or mins > MAX_REMIND_MINUTES:
        await msg.reply_text(
            "⚠️ Time <code>1m</code> se <code>7d</code> ke beech rakhiye (e.g. <code>10</code>, <code>30m</code>, <code>2h</code>, <code>1d</code>).",
            parse_mode="HTML",
        )
        return

    note = " ".join(context.args[1:]).strip()[:500]
    user_name = user.first_name if user and user.first_name else "User"
    remind_at = time.time() + (mins * 60)

    rem_id = None
    try:
        rem_id = await repo.add_reminder(chat.id, msg.message_id, user_name, note, remind_at)
    except Exception:
        pass

    label = f"{mins // 60}h {mins % 60}m" if mins >= 60 and mins % 60 else (
        f"{mins // 1440}d" if mins >= 1440 and mins % 1440 == 0 else (
            f"{mins // 60}h" if mins >= 60 and mins % 60 == 0 else f"{mins}m"
        )
    )
    sync_note = " (DB synced)" if rem_id is not None else " (RAM mode)"
    await msg.reply_text(
        f"⏰ Reminder set! <code>{escape(label)}</code> baad yaad dila dunga{sync_note}.",
        parse_mode="HTML",
    )
    asyncio.create_task(
        _deliver_reminder(context.bot, rem_id, chat.id, msg.message_id, user_name, note, mins * 60)
    )


async def poll_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Format: /poll Sawal | Option1 | Option2 | Option3"""
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return
    if chat.type == "private":
        await msg.reply_text("Yeh command groups mein poll banane ke liye best hai.")
        return

    raw = " ".join(context.args)
    parts = [p.strip() for p in raw.split("|") if p.strip()]
    if len(parts) < 3:
        await msg.reply_text(
            "Format: <code>/poll Aaj kya khayein | Biryani | Pizza | Momo</code>",
            parse_mode="HTML",
        )
        return

    question = parts[0][:300]
    options = [opt[:100] for opt in parts]
    try:
        await chat.send_poll(question=question, options=options, is_anonymous=False)
    except TelegramError as e:
        await msg.reply_text(f"Poll nahi ban paya: {escape(e.message)}", parse_mode="HTML")


async def admins_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    try:
        admins = await chat.get_administrators()
    except TelegramError as e:
        await msg.reply_text(f"Admins list nahi mil payi: {escape(e.message)}", parse_mode="HTML")
        return

    lines = ["👑 <b>Group Admins:</b>"]
    for member in admins:
        u = member.user
        role = "👑" if member.status == "creator" else ("🤖" if u.is_bot else "•")
        anon = " <i>(Anonymous)</i>" if getattr(member, "is_anonymous", False) else ""
        lines.append(f"{role} {escape(u.first_name or 'User')}{anon}")

    await msg.reply_text("\n".join(lines), parse_mode="HTML")


async def id_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    lines = [f"• <b>Chat ID:</b> <code>{chat.id}</code>"]
    if msg.sender_chat and msg.sender_chat.id == chat.id:
        lines.append(f"• <b>Sender:</b> Anonymous Admin (<code>{chat.id}</code>)")
    elif user:
        lines.append(f"• <b>Your ID:</b> <code>{user.id}</code>")

    has_text_mention = bool(msg.entities and any(e.type == "text_mention" and e.user for e in msg.entities))
    if msg.reply_to_message:
        rep = msg.reply_to_message
        if rep.sender_chat:
            lines.append(
                f"• <b>Replied Channel/Chat:</b> {escape(rep.sender_chat.title or 'Chat')} "
                f"(<code>{rep.sender_chat.id}</code>)"
            )
        elif rep.from_user:
            lines.append(f"• <b>Replied User ID:</b> <code>{rep.from_user.id}</code>")
    elif context.args or has_text_mention:
        target_id, _, label, _, _ = await resolve_target(update, context)
        if await send_target_error(msg, target_id, label, "Format: <code>/id [@username | user_id]</code>"):
            return
        lines.append(f"• <b>Target ({escape(label)}):</b> <code>{target_id}</code>")

    await msg.reply_text("\n".join(lines), parse_mode="HTML")


async def info_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    if msg.reply_to_message and msg.reply_to_message.sender_chat:
        sc = msg.reply_to_message.sender_chat
        uname = f"@{escape(sc.username)}" if sc.username else "None"
        await msg.reply_text(
            f"📢 <b>Channel / Chat Info</b>\n"
            f"• <b>Title:</b> {escape(sc.title or 'Chat')}\n"
            f"• <b>Username:</b> {uname}\n"
            f"• <b>Chat ID:</b> <code>{sc.id}</code>\n"
            f"• <b>Type:</b> <code>{escape(sc.type)}</code>",
            parse_mode="HTML",
        )
        return

    has_text_mention = bool(msg.entities and any(e.type == "text_mention" and e.user for e in msg.entities))
    target_id = None
    target_obj = None

    if msg.reply_to_message or context.args or has_text_mention:
        target_id, target_obj, label, _, _ = await resolve_target(update, context)
        if await send_target_error(msg, target_id, label, "Format: <code>/info</code>, reply, <code>@username</code> ya ID"):
            return
    elif user and user.id != ANON_ADMIN_ID:
        target_id, target_obj = user.id, user
    else:
        await msg.reply_text("Format: reply karke <code>/info</code> ya <code>/info @username</code> likhiye.", parse_mode="HTML")
        return

    status_str = "Unknown"
    if chat.type != "private":
        try:
            member = await chat.get_member(target_id)
            status_str = member.status
            if target_obj is None:
                target_obj = member.user
        except TelegramError:
            status_str = "Not in group"

    if target_obj:
        name = target_obj.first_name or "User"
        uname = f"@{escape(target_obj.username)}" if target_obj.username else "None"
        is_bot = "Yes" if target_obj.is_bot else "No"
    else:
        db_user = await repo.get_user_by_id(target_id)
        if db_user:
            name = db_user["first_name"] or "User"
            uname = f"@{escape(db_user['username'])}" if db_user["username"] else "None"
        else:
            name, uname = "Unknown", "None"
        is_bot = "Unknown"

    await msg.reply_text(
        f"👤 <b>User Info</b>\n"
        f"• <b>Name:</b> {escape(name)}\n"
        f"• <b>Username:</b> {uname}\n"
        f"• <b>User ID:</b> <code>{target_id}</code>\n"
        f"• <b>Status:</b> <code>{escape(status_str)}</code>\n"
        f"• <b>Is Bot:</b> <code>{is_bot}</code>",
        parse_mode="HTML",
    )


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_message:
        await update.effective_message.reply_text(get_system_stats(), parse_mode="HTML")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return
    await msg.reply_text(
        "✦ <b>Vexena Help Menu</b>\nNeeche se category select kijiye:",
        parse_mode="HTML",
        reply_markup=get_help_keyboard(is_pm=(chat.type == "private")),
    )


HELP_PAGES = {
    "help_mod": (
        "🔨 <b>Moderation Commands (Admins)</b>\n"
        "• <code>/ban</code> <code>/unban</code> — Reply, <code>@username</code> ya User ID\n"
        "• <code>/kick</code> — Group se remove (rejoin allowed)\n"
        "• <code>/mute [time]</code> — Default 30m (e.g. <code>10m</code>, <code>2h</code>, <code>1d</code>)\n"
        "• <code>/unmute</code> — Permissions wapas do\n"
        "• <code>/warn</code> — 3/3 par 1h auto-mute + Ban/Unmute buttons\n"
        "• <code>/warns</code> <code>/resetwarns</code> — Warnings dekhein/clear karein\n"
        "• <code>/del</code> <code>/purge</code> — Single ya bulk delete\n"
        "• <code>/pin [silent]</code> <code>/unpin [all]</code> — Pin/Unpin"
    ),
    "help_fun": (
        "🎲 <b>Fun &amp; Utility</b>\n"
        "• <code>/remind &lt;time&gt; &lt;msg&gt;</code> — Persistent reminder (e.g. <code>10m</code>, <code>2h</code>)\n"
        "• <code>/afk [reason]</code> — AFK mode ON/auto-OFF (DB synced)\n"
        "• <code>/poll Q | Opt1 | Opt2</code> — Quick poll\n"
        "• <code>/rps</code> <code>/truth</code> <code>/dare</code> — Party games\n"
        "• <code>/admins</code> <code>/id</code> <code>/info</code> <code>/stats</code>\n"
        "• <code>/vibe</code> <code>/roast</code> <code>/ship</code> <code>/decide</code>\n"
        "• <code>/dice</code> <code>/dart</code> <code>/football</code> <code>/slot</code> <code>/coin</code>"
    ),
    "help_welcome": (
        "👋 <b>Welcome &amp; Goodbye (Admins)</b>\n"
        "• <code>/welcome</code> — Current settings\n"
        "• <code>/welcome on</code> | <code>off</code>\n"
        "• <code>/goodbye on</code> | <code>off</code>\n"
        "• <code>/setwelcome &lt;text&gt;</code> (reply bhi chalega)\n"
        "• <code>/setgoodbye &lt;text&gt;</code> (reply bhi chalega)\n\n"
        "<b>Placeholders:</b> <code>{name}</code>, <code>{mention}</code>, <code>{chat}</code>"
    ),
    "help_notes": (
        "📝 <b>Notes &amp; Filters (DB Synced)</b>\n\n"
        "<b>Notes:</b>\n"
        "• <code>/save &lt;name&gt; &lt;text&gt;</code> — Save (Admin, reply bhi chalega)\n"
        "• <code>/get &lt;name&gt;</code> ya <code>#name</code> — Dekhein\n"
        "• <code>/clear &lt;name&gt;</code> — Delete (Admin)\n"
        "• <code>/notes</code> — Saare notes ki list\n\n"
        "<b>Filters:</b>\n"
        "• <code>/filter &lt;word&gt; &lt;reply&gt;</code> — Auto-reply lagayein (Admin)\n"
        "• <code>/stop &lt;word&gt;</code> — Filter hatayein (Admin)\n"
        "• <code>/filters</code> — Active filters list"
    ),
    "help_locks": (
        "🔒 <b>Rules &amp; Locks (DB Synced)</b>\n\n"
        "<b>Group Rules:</b>\n"
        "• <code>/setrules &lt;text&gt;</code> | <code>/rules</code> | <code>/clearrules</code>\n\n"
        "<b>Locks (Admins):</b>\n"
        "• <code>/lock &lt;type&gt;</code> (e.g. <code>/lock sticker gif</code>)\n"
        "• <code>/unlock &lt;type&gt;</code> | <code>all</code>\n"
        "• <code>/locks</code> | <code>/locktypes</code>\n"
        "<i>Approved users &amp; admins locks se exempt rehte hain.</i>"
    ),
    "help_admin": (
        "👑 <b>Admin Tools (Admins Only)</b>\n"
        "• <code>/promote [title]</code> — Admin banayein (reply, <code>@username</code> ya ID)\n"
        "• <code>/demote</code> — Admin se hatayein\n"
        "• <code>/invitelink [new]</code> — Group invite link\n"
        "• <code>/settitle &lt;name&gt;</code> — Group title badlein\n"
        "• <code>/setdesc &lt;text&gt;</code> — Group description badlein\n"
        "• <code>/zombies</code> — Deleted accounts check/remove"
    ),
    "help_logs": (
        "📋 <b>Logs &amp; Moderation History</b>\n\n"
        "<b>Log Channel (PostgreSQL):</b>\n"
        "• <code>/setlog</code> — Channel post reply ya <code>/setlog -100...</code>\n"
        "• <code>/unsetlog</code> — Disconnect karein\n"
        "• <code>/logchannel</code> — Connected channel ID\n\n"
        "<b>History (MongoDB, Admins Only):</b>\n"
        "• <code>/history [limit]</code> — Reply, <code>@username</code> ya User ID ka record\n"
        "• <code>/recentlogs [action] [limit]</code> — Group ke recent logs (e.g. <code>/recentlogs ban 10</code>)\n\n"
        "<i>Log channel ke liye bot ko Admin (Post Messages) hona chahiye.</i>"
    ),
    "help_blacklist": (
        "🚫 <b>Group Blacklist (DB Synced)</b>\n"
        "• <code>/addblock &lt;word&gt;</code> — Word/phrase blocklist mein add\n"
        "• <code>/rmblock &lt;word&gt;</code> — Remove karein\n"
        "• <code>/blacklist</code> — List dekhein\n"
        "• <code>/clearblacklist</code> — Poori blacklist clear\n"
        "<i>Approved users &amp; admins blacklist se exempt rehte hain.</i>"
    ),
    "help_approved": (
        "✅ <b>Approved Users (DB Synced)</b>\n"
        "Trusted non-admin members ko Anti-Spam, Locks aur Blacklist se chhoot dene ke liye:\n\n"
        "• <code>/approve</code> — Reply, <code>@username</code> ya User ID (Admin)\n"
        "• <code>/unapprove</code> — Approval hatayein (Admin)\n"
        "• <code>/approved</code> — Group ke approved users ki list\n"
        "• <code>/approval</code> — Check karein user approved hai ya nahi\n"
        "• <code>/unapproveall</code> — Sabhi approvals clear karein (Admin)"
    ),
}


async def help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.message or not query.data:
        return
    await query.answer()

    chat = query.message.chat
    is_pm = chat.type == "private"
    bot_username = context.bot.username or ""
    bot_name = context.bot.first_name or "Vexena"
    user_name = query.from_user.first_name if query.from_user else "Dost"

    data = query.data
    try:
        if data == "start_home":
            if is_pm:
                await query.edit_message_text(
                    _pm_start_text(user_name, bot_name),
                    parse_mode="HTML",
                    reply_markup=get_pm_start_keyboard(bot_username),
                )
            else:
                await query.edit_message_text(
                    "✦ <b>Vexena Help Menu</b>\nNeeche se category select kijiye:",
                    parse_mode="HTML",
                    reply_markup=get_help_keyboard(is_pm=False),
                )
        elif data == "start_setup":
            kb = []
            if bot_username:
                kb.append([InlineKeyboardButton(
                    "➕ Add Me to Your Group",
                    url=f"[https://t.me/](https://t.me/){bot_username}?startgroup=true&admin={ADMIN_PERMS}",
                )])
            kb.append([
                InlineKeyboardButton("📚 Help Menu", callback_data="help_main"),
                InlineKeyboardButton("⬅️ Home", callback_data="start_home"),
            ])
            await query.edit_message_text(
                _setup_guide_text(), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)
            )
        elif data == "start_stats":
            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("🔄 Refresh", callback_data="start_stats"),
                InlineKeyboardButton("⬅️ Home", callback_data="start_home"),
            ]])
            await query.edit_message_text(get_system_stats(), parse_mode="HTML", reply_markup=kb)
        elif data == "help_main":
            await query.edit_message_text(
                "✦ <b>Vexena Help Menu</b>\nNeeche se category select kijiye:",
                parse_mode="HTML",
                reply_markup=get_help_keyboard(is_pm=is_pm),
            )
        elif data in HELP_PAGES:
            await query.edit_message_text(
                HELP_PAGES[data], parse_mode="HTML", reply_markup=get_back_to_help_keyboard()
            )
        elif data == "help_as_menu":
            await query.edit_message_text(
                "🛡 <b>Anti-Spam Module</b>\nGlobal Trust (<code>-10..+10</code>), Raid Shield aur AI-reviewed spam queue.\nNeeche se chunein:",
                parse_mode="HTML",
                reply_markup=get_antispam_keyboard(),
            )
        elif data == "help_as_cmds":
            await query.edit_message_text(
                "🛡 <b>Anti-Spam Commands</b>\n\n"
                "• <code>/antispam [on|off|unlock|reload]</code> — Admin\n"
                "• <code>/allow &lt;domain&gt;</code> — Domain whitelist (Admin)\n"
                "• <code>/reportspam</code> — Reply (<b>koi bhi</b>); match = delete+alert, naya = AI+Owner review\n"
                "• <code>/spamwords [page|search]</code> — Global keywords (Admin)\n"
                "• <code>/rmspamword &lt;phrase&gt;</code> — Owner / Bot Mods only\n"
                "• <code>/trust</code> — Global + is group ka temp override dekhein\n"
                "• <code>/settrust &lt;0..10&gt; [time]</code> — Group temp override (default <code>7d</code>)\n"
                "• <code>/resettrust</code> — Group temp override hatayein\n"
                "• <code>/setglobaltrust &lt;-10..10&gt;</code> | <code>/resetglobaltrust</code> — Owner/Mods",
                parse_mode="HTML",
                reply_markup=get_back_to_as_keyboard(),
            )
        elif data == "help_as_feat":
            await query.edit_message_text(
                "⚙️ <b>Anti-Spam Features</b>\n\n"
                "• <b>Flood, Link &amp; Dup Guard:</b> 5s/5+ msgs, hidden links, Hindi/emoji-safe 3x dup\n"
                "• <b>Caps, Emoji &amp; Keywords:</b> 75%+ CAPS, 10+ emoji bombs, Local + MongoDB regex\n"
                "• <b>Global Trust (-10..+10):</b> 1 group/din max <code>-3</code> penalty; clean chat <code>+1</code> every 6h (spam ke baad 24h pause)\n"
                "• <b>Watchlist (&lt;= -6):</b> Join &amp; spam par Mute (30m) / Ban / Ignore (24h local temp 0)\n"
                "• <b>Moderated /reportspam:</b> Known word turant delete+admin tag; naya word Gemini AI review ke saath Owner Log Group mein Approve/Deny",
                parse_mode="HTML",
                reply_markup=get_back_to_as_keyboard(),
            )
        elif data == "help_as_lim":
            await query.edit_message_text(
                "ℹ️ <b>Anti-Spam Limits</b>\n\n"
                "• Group <b>Admins/Owner</b>, admin bots aur <b>Approved Users</b> bypass rehte hain\n"
                "• Photo/Video ke andar likha text (OCR) nahi padhta\n"
                "• Voice/Audio scan nahi karta\n"
                "• Auto permanent ban nahi karta (delete + Mute/Ban/Ignore buttons)\n"
                "• Sirf <b>Groups</b> mein active rehta hai",
                parse_mode="HTML",
                reply_markup=get_back_to_as_keyboard(),
            )
        elif data == "help_close":
            await query.message.delete()
    except TelegramError:
        pass


def register_handlers(app: Application):
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("remind", remind_cmd))
    app.add_handler(CommandHandler("poll", poll_cmd))
    app.add_handler(CommandHandler("admins", admins_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("info", info_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(help_callback, pattern="^(help_|start_)"))
