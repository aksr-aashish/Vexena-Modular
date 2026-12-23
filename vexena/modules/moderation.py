import asyncio
from datetime import timedelta
from html import escape
from telegram import Update, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, ContextTypes, filters
from vexena.utils.helpers import is_admin
from vexena.db import repo
from vexena.modules.logs import send_log

WARN_LIMIT = 3
WARN_MUTE_MINUTES = 60
MAX_MUTE_MINUTES = 525600  # 1 year (OverflowError se bachne ke liye)

SEEN_USERS: dict[int, str] = {}


def _get_target_user(update: Update):
    if update.message and update.message.reply_to_message:
        return update.message.reply_to_message.from_user
    return None


def _full_permissions() -> ChatPermissions:
    return ChatPermissions(
        can_send_messages=True,
        can_send_audios=True,
        can_send_documents=True,
        can_send_photos=True,
        can_send_videos=True,
        can_send_video_notes=True,
        can_send_voice_notes=True,
        can_send_polls=True,
        can_send_other_messages=True,
        can_add_web_page_previews=True,
    )


async def _is_group_admin(update: Update) -> bool:
    if not update.effective_chat or update.effective_chat.type == "private":
        await update.message.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return False

    if update.effective_message and update.effective_message.sender_chat:
        if update.effective_message.sender_chat.id == update.effective_chat.id:
            return True

    if not await is_admin(update):
        await update.message.reply_text("⚠️ Sirf <b>Group Admins</b> yeh command use kar sakte hain.", parse_mode="HTML")
        return False
    return True


async def _can_target(update: Update, context: ContextTypes.DEFAULT_TYPE, target) -> bool:
    """Check karta hai ki target khud bot, command chalane wala, channel/anon admin, ya koi admin na ho."""
    reply_msg = update.message.reply_to_message if update.message else None
    if reply_msg and reply_msg.sender_chat:
        await update.message.reply_text("⚠️ Channel ya Anonymous Admin par action nahi liya ja sakta.")
        return False

    if target.id == context.bot.id:
        await update.message.reply_text("😄 Main khud par action nahi le sakta!")
        return False

    if update.effective_user and target.id == update.effective_user.id:
        await update.message.reply_text("Khud ko warn, mute ya ban nahi kar sakte!")
        return False

    try:
        member = await update.effective_chat.get_member(target.id)
        if member.status in ("administrator", "creator"):
            await update.message.reply_text("⚠️ Kisi Group Admin ya Owner par action nahi liya ja sakta.")
            return False
    except TelegramError:
        pass

    return True


async def _auto_delete(msg, delay: float = 3.0):
    await asyncio.sleep(delay)
    try:
        await msg.delete()
    except TelegramError:
        pass


# ---------------- USER TRACKER & RESOLVER ----------------

async def track_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Group mein aane wale users ka username silently DB mein save karta hai."""
    user = update.effective_user
    if not user or user.is_bot:
        return
    uname = (user.username or "").lower()
    if SEEN_USERS.get(user.id) == uname:
        return
    SEEN_USERS[user.id] = uname
    asyncio.create_task(repo.upsert_user(user.id, uname, user.first_name or ""))


async def _resolve_target_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> tuple[int | None, str | None]:
    """Reply, text_mention, User ID, ya @username (DB se) -> (user_id, label) return karta hai."""
    msg = update.message
    if not msg:
        return None, None

    if msg.reply_to_message and msg.reply_to_message.from_user:
        u = msg.reply_to_message.from_user
        return u.id, u.first_name or str(u.id)

    if msg.entities:
        for ent in msg.entities:
            if ent.type == "text_mention" and ent.user:
                return ent.user.id, ent.user.first_name or str(ent.user.id)

    if not context.args:
        return None, None

    arg = context.args[0].strip()

    if arg.isdigit():
        return int(arg), arg

    if arg.startswith("@") and len(arg) > 1:
        uid = await repo.get_user_id_by_username(arg)
        if uid:
            return uid, arg
        return -1, arg  # DB mein nahi mila

    return None, None


# ---------------- WARNS ----------------

async def warn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text(
            "Kisi ke message par reply karke <code>/warn [reason]</code> likho.",
            parse_mode="HTML",
        )
        return
    if not await _can_target(update, context, target):
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    reason = " ".join(context.args) if context.args else "Rule break"
    safe_name = escape(target.first_name or "User")
    safe_reason = escape(reason)

    count = await repo.add_warn(chat.id, target.id, 1)
    asyncio.create_task(
        repo.log_action(chat.id, admin_id, target.id, "warn", f"{reason} ({count}/{WARN_LIMIT})")
    )
    asyncio.create_task(
        send_log(context.bot, chat, admin, "warn", target, f"{reason} ({count}/{WARN_LIMIT})")
    )

    if count >= WARN_LIMIT:
        await repo.reset_warns(chat.id, target.id)
        try:
            await chat.restrict_member(
                target.id,
                ChatPermissions(can_send_messages=False),
                until_date=timedelta(minutes=WARN_MUTE_MINUTES),
            )
            auto_reason = f"Max warns ({WARN_LIMIT}/{WARN_LIMIT}) - {WARN_MUTE_MINUTES}m"
            asyncio.create_task(repo.log_action(chat.id, admin_id, target.id, "auto_mute", auto_reason))
            asyncio.create_task(send_log(context.bot, chat, admin, "auto_mute", target, auto_reason))

            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton("🔨 Ban Karo", callback_data=f"warnact_ban_{target.id}"),
                InlineKeyboardButton("🔊 Unmute (Allow)", callback_data=f"warnact_unmute_{target.id}"),
            ]])
            await update.message.reply_text(
                f"🔇 <b>{safe_name}</b> ko <code>{WARN_LIMIT}/{WARN_LIMIT}</code> warns ke baad "
                f"<b>{WARN_MUTE_MINUTES} min ke liye AUTO-MUTE</b> kar diya gaya.\n"
                f"• <b>Reason:</b> {safe_reason}\n\n"
                f"<i>Admin / Owner action choose karein:</i>",
                parse_mode="HTML",
                reply_markup=keyboard,
            )
        except TelegramError as e:
            await update.message.reply_text(
                f"Warn count <code>{WARN_LIMIT}/{WARN_LIMIT}</code> ho gaya, "
                f"par auto-mute nahi ho paya: {escape(e.message)}",
                parse_mode="HTML",
            )
    else:
        await update.message.reply_text(
            f"⚠️ <b>{safe_name}</b> ko warn kiya gaya (<code>{count}/{WARN_LIMIT}</code>).\n"
            f"• <b>Reason:</b> {safe_reason}",
            parse_mode="HTML",
        )


async def warn_action_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    admin_user = query.from_user
    chat = query.message.chat

    try:
        member = await chat.get_member(admin_user.id)
        if member.status not in ("administrator", "creator"):
            await query.answer("Sirf Owner ya Admin yeh button daba sakte hain!", show_alert=True)
            return
    except TelegramError:
        await query.answer("Permission check fail hui.", show_alert=True)
        return

    parts = query.data.split("_")
    if len(parts) != 3 or not parts[2].isdigit():
        await query.answer("Invalid action.", show_alert=True)
        return

    action = parts[1]
    target_id = int(parts[2])
    safe_admin = escape(admin_user.first_name or "Admin")

    if target_id == context.bot.id or target_id == admin_user.id:
        await query.answer("Is user par action nahi le sakte.", show_alert=True)
        return

    await query.answer()

    if action == "ban":
        try:
            await chat.ban_member(target_id)
            asyncio.create_task(repo.log_action(chat.id, admin_user.id, target_id, "ban", "Banned after 3/3 warns"))
            asyncio.create_task(send_log(context.bot, chat, admin_user, "ban", target_id, "Banned after 3/3 warns"))
            await query.edit_message_text(
                f"🚫 User <code>{target_id}</code> ko <b>{safe_admin}</b> ne <b>BAN</b> kar diya.",
                parse_mode="HTML",
            )
        except TelegramError as e:
            await query.edit_message_text(f"Ban nahi ho paya: {escape(e.message)}", parse_mode="HTML")

    elif action == "unmute":
        try:
            await chat.restrict_member(target_id, _full_permissions())
            asyncio.create_task(repo.log_action(chat.id, admin_user.id, target_id, "unmute", "Unmuted after 3/3 warns"))
            asyncio.create_task(send_log(context.bot, chat, admin_user, "unmute", target_id, "Unmuted after 3/3 warns"))
            await query.edit_message_text(
                f"🔊 User <code>{target_id}</code> ko <b>{safe_admin}</b> ne <b>UNMUTE</b> (allow) kar diya.",
                parse_mode="HTML",
            )
        except TelegramError as e:
            await query.edit_message_text(f"Unmute nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def warns_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == "private":
        await update.message.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    target = _get_target_user(update) or update.effective_user
    if not target:
        return
    count = await repo.get_warns(update.effective_chat.id, target.id)
    await update.message.reply_text(
        f"<b>{escape(target.first_name or 'User')}</b> ke warnings: <code>{count}/{WARN_LIMIT}</code>",
        parse_mode="HTML",
    )


async def resetwarns_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text(
            "Kisi ke message par reply karke <code>/resetwarns</code> likho.",
            parse_mode="HTML",
        )
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    await repo.reset_warns(chat.id, target.id)
    asyncio.create_task(repo.log_action(chat.id, admin_id, target.id, "resetwarns", "Cleared by admin"))
    asyncio.create_task(send_log(context.bot, chat, admin, "resetwarns", target, "Cleared by admin"))
    await update.message.reply_text(
        f"✅ <b>{escape(target.first_name or 'User')}</b> ke saare warnings clear kar diye gaye.",
        parse_mode="HTML",
    )


# ---------------- BAN / KICK / MUTE ----------------

async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text(
            "Kisi ke message par reply karke <code>/ban [reason]</code> likho.",
            parse_mode="HTML",
        )
        return
    if not await _can_target(update, context, target):
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    reason = " ".join(context.args) if context.args else "No reason"

    try:
        await chat.ban_member(target.id)
        asyncio.create_task(repo.log_action(chat.id, admin_id, target.id, "ban", reason))
        asyncio.create_task(send_log(context.bot, chat, admin, "ban", target, reason))
        await update.message.reply_text(
            f"🚫 <b>{escape(target.first_name or 'User')}</b> ko ban kar diya gaya.\n"
            f"• <b>Reason:</b> {escape(reason)}",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await update.message.reply_text(f"Ban nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return

    target_id, target_label = await _resolve_target_id(update, context)

    if target_id == -1:
        await update.message.reply_text(
            f"⚠️ <code>{escape(target_label)}</code> database mein nahi mila.\n"
            "<i>Bot sirf unhi usernames ko yaad rakhta hai jinhone is update ke baad group mein koi message ya join kiya ho. "
            "Purane users ko <b>User ID</b> se unban karo: <code>/unban 123456789</code></i>",
            parse_mode="HTML",
        )
        return

    if not target_id:
        await update.message.reply_text(
            "Format:\n"
            "• Reply karke <code>/unban</code>\n"
            "• User ID se <code>/unban 123456789</code>\n"
            "• Username se <code>/unban @username</code>",
            parse_mode="HTML",
        )
        return

    if target_id == context.bot.id:
        await update.message.reply_text("Main pehle se yahan hoon, banned nahi hoon!")
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    try:
        await chat.unban_member(target_id, only_if_banned=True)
        asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "unban", "Unbanned by admin"))
        asyncio.create_task(send_log(context.bot, chat, admin, "unban", target_id, "Unbanned by admin"))
        await update.message.reply_text(
            f"✅ <b>{escape(target_label or str(target_id))}</b> (<code>{target_id}</code>) ko unban kar diya gaya.",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await update.message.reply_text(f"Unban nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def kick_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text(
            "Kisi ke message par reply karke <code>/kick [reason]</code> likho.",
            parse_mode="HTML",
        )
        return
    if not await _can_target(update, context, target):
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    reason = " ".join(context.args) if context.args else "No reason"

    try:
        await chat.ban_member(target.id)
        await chat.unban_member(target.id)
        asyncio.create_task(repo.log_action(chat.id, admin_id, target.id, "kick", reason))
        asyncio.create_task(send_log(context.bot, chat, admin, "kick", target, reason))
        await update.message.reply_text(
            f"👢 <b>{escape(target.first_name or 'User')}</b> ko group se kick kar diya gaya.\n"
            f"• <b>Reason:</b> {escape(reason)}",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await update.message.reply_text(f"Kick nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def mute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text(
            "Kisi ke message par reply karke <code>/mute [minutes]</code> likho.",
            parse_mode="HTML",
        )
        return
    if not await _can_target(update, context, target):
        return

    minutes = 30
    if context.args and context.args[0].isdigit():
        minutes = max(1, min(int(context.args[0]), MAX_MUTE_MINUTES))

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    try:
        await chat.restrict_member(
            target.id,
            ChatPermissions(can_send_messages=False),
            until_date=timedelta(minutes=minutes),
        )
        asyncio.create_task(repo.log_action(chat.id, admin_id, target.id, "mute", f"{minutes}m"))
        asyncio.create_task(send_log(context.bot, chat, admin, "mute", target, f"{minutes}m"))
        await update.message.reply_text(
            f"🔇 <b>{escape(target.first_name or 'User')}</b> ko <code>{minutes}</code> minute ke liye mute kar diya gaya.",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await update.message.reply_text(f"Mute nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def unmute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text(
            "Kisi ke message par reply karke <code>/unmute</code> likho.",
            parse_mode="HTML",
        )
        return
    if target.id == context.bot.id:
        await update.message.reply_text("Main muted nahi hoon!")
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    try:
        await chat.restrict_member(target.id, _full_permissions())
        asyncio.create_task(repo.log_action(chat.id, admin_id, target.id, "unmute", "Unmuted by admin"))
        asyncio.create_task(send_log(context.bot, chat, admin, "unmute", target, "Unmuted by admin"))
        await update.message.reply_text(
            f"🔊 <b>{escape(target.first_name or 'User')}</b> ko unmute kar diya gaya.",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await update.message.reply_text(f"Unmute nahi ho paya: {escape(e.message)}", parse_mode="HTML")


# ---------------- DELETE / PURGE / PIN ----------------

async def del_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    msg = update.message
    if not msg.reply_to_message:
        await msg.reply_text(
            "Jis message ko delete karna hai us par reply karke <code>/del</code> likho.",
            parse_mode="HTML",
        )
        return

    try:
        await msg.reply_to_message.delete()
    except TelegramError as e:
        await msg.reply_text(f"Delete nahi ho paya: {escape(e.message)}", parse_mode="HTML")
        return

    try:
        await msg.delete()
    except TelegramError:
        pass


async def purge_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    msg = update.message
    chat = update.effective_chat

    if not msg.reply_to_message:
        await msg.reply_text(
            "Jahan se messages delete karne hain, us par reply karke <code>/purge</code> likho.",
            parse_mode="HTML",
        )
        return

    start_id = msg.reply_to_message.message_id
    end_id = msg.message_id
    msg_ids = list(range(start_id, end_id + 1))

    deleted = 0
    for i in range(0, len(msg_ids), 100):
        chunk = msg_ids[i : i + 100]
        try:
            await chat.delete_messages(chunk)
            deleted += len(chunk)
        except Exception:
            for mid in chunk:
                try:
                    await chat.delete_message(mid)
                    deleted += 1
                except TelegramError:
                    pass

    done_msg = await chat.send_message(
        f"🧹 Purge complete! (<code>{deleted}</code> messages delete hue)",
        parse_mode="HTML",
    )
    asyncio.create_task(_auto_delete(done_msg, 3.0))


async def pin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    msg = update.message
    if not msg.reply_to_message:
        await msg.reply_text(
            "Jis message ko pin karna hai us par reply karke <code>/pin</code> likho.",
            parse_mode="HTML",
        )
        return

    silent = bool(context.args and context.args[0].lower() in ("silent", "quiet"))
    try:
        await msg.reply_to_message.pin(disable_notification=silent)
        await msg.reply_text("📌 Message pin kar diya gaya.")
    except TelegramError as e:
        await msg.reply_text(f"Pin nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def unpin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _is_group_admin(update):
        return
    msg = update.message
    chat = update.effective_chat
    try:
        if msg.reply_to_message:
            await chat.unpin_message(message_id=msg.reply_to_message.message_id)
        else:
            await chat.unpin_message()
        await msg.reply_text("Message unpin kar diya gaya.")
    except TelegramError as e:
        await msg.reply_text(f"Unpin nahi ho paya: {escape(e.message)}", parse_mode="HTML")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("warn", warn_cmd))
    app.add_handler(CommandHandler("warns", warns_cmd))
    app.add_handler(CommandHandler("resetwarns", resetwarns_cmd))
    app.add_handler(CommandHandler("ban", ban_cmd))
    app.add_handler(CommandHandler("unban", unban_cmd))
    app.add_handler(CommandHandler("kick", kick_cmd))
    app.add_handler(CommandHandler("mute", mute_cmd))
    app.add_handler(CommandHandler("unmute", unmute_cmd))
    app.add_handler(CommandHandler("del", del_cmd))
    app.add_handler(CommandHandler("purge", purge_cmd))
    app.add_handler(CommandHandler("pin", pin_cmd))
    app.add_handler(CommandHandler("unpin", unpin_cmd))
    app.add_handler(CallbackQueryHandler(warn_action_callback, pattern="^warnact_"))
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.ALL, track_users), group=10)
