import asyncio
from datetime import timedelta
from html import escape
from telegram import Update, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
from vexena.utils.helpers import is_admin
from vexena.db import repo
from vexena.modules.logs import send_log

WARN_LIMIT = 3
WARN_MUTE_MINUTES = 60
MAX_MUTE_MINUTES = 525600  # 1 year (OverflowError se bachne ke liye)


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
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text(
            "Kisi ke message par reply karke <code>/unban</code> likho.",
            parse_mode="HTML",
        )
        return
    if target.id == context.bot.id:
        await update.message.reply_text("Main pehle se yahan hoon, banned nahi hoon!")
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    try:
        await chat.unban_member(target.id, only_if_banned=True)
        asyncio.create_task(repo.log_action(chat.id, admin_id, target.id, "unban", "Unbanned by admin"))
        asyncio.create_task(send_log(context.bot, chat, admin, "unban", target, "Unbanned by admin"))
        await update.message.reply_text(
            f"✅ <b>{escape(target.first_name or 'User')}</b> ko unban kar diya gaya.",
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
