import asyncio
import os
import platform
import shutil
import time
from datetime import timedelta
from html import escape
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import parse_duration, ANON_ADMIN_ID
from vexena.db import repo
from vexena.modules.users import resolve_target, send_target_error
from vexena.modules.help_menu import (
    ADMIN_PERMS,
    get_deck_keyboard,
    get_group_start_keyboard,
    get_pm_start_keyboard,
    send_pm_deck_photo,
)
from vexena.modules.help_texts import deck_header_text, pm_start_text, setup_guide_text

BOT_START_TIME = time.time()
MAX_REMIND_MINUTES = 10080  # 7 days
_REMINDER_TASKS: set[asyncio.Task] = set()


def _schedule_reminder(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _REMINDER_TASKS.add(task)
    task.add_done_callback(_REMINDER_TASKS.discard)
    return task


def cancel_pending_reminders() -> None:
    for task in list(_REMINDER_TASKS):
        if not task.done():
            task.cancel()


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
        await bot.send_message(chat_id, text, parse_mode="HTML", reply_to_message_id=message_id)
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
            _schedule_reminder(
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
            deck_text = deck_header_text("main")
            deck_kb = get_deck_keyboard("main", is_pm=True)
            if not await send_pm_deck_photo(msg, deck_text, deck_kb):
                await msg.reply_text(deck_text, parse_mode="HTML", reply_markup=deck_kb)
            return
        if deep == "setup":
            kb = []
            if bot_username:
                kb.append([InlineKeyboardButton(
                    "➕ Add Me to Your Group",
                    url=f"https://t.me/{bot_username}?startgroup=true&admin={ADMIN_PERMS}",
                )])
            kb.append([
                InlineKeyboardButton("⚡ Decks", callback_data="deck_core"),
                InlineKeyboardButton("🏠 Home", callback_data="start_home"),
            ])
            await msg.reply_text(
                setup_guide_text(), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)
            )
            return

        home_text = pm_start_text(user_name, bot_name)
        home_kb = get_pm_start_keyboard(bot_username)
        if not await send_pm_deck_photo(msg, home_text, home_kb):
            await msg.reply_text(home_text, parse_mode="HTML", reply_markup=home_kb)
    else:
        await msg.reply_text(
            f"👋 Hey <b>{escape(user_name)}</b>! Main <b>{escape(bot_name)}</b> hoon aur is group ke liye active hoon.",
            parse_mode="HTML",
            reply_markup=get_group_start_keyboard(bot_username),
        )


async def remind_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
    _schedule_reminder(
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
    options = [opt[:100] for opt in parts[1:11]]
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


def register_handlers(app: Application):
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("remind", remind_cmd))
    app.add_handler(CommandHandler("poll", poll_cmd))
    app.add_handler(CommandHandler("admins", admins_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("info", info_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
