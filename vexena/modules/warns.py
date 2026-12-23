import asyncio
from datetime import timedelta
from html import escape
from telegram import Update, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
from vexena.utils.helpers import (
    is_group_admin,
    can_target,
    full_permissions,
    ANON_ADMIN_ID,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
)
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.modules.users import resolve_target, send_target_error, display_target

WARN_LIMIT = 3
WARN_MUTE_MINUTES = 60
PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}


async def warn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, rest_args, from_reply = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/warn [reason]</code>\n"
        "• <code>/warn @username [reason]</code>\n"
        "• <code>/warn 123456789 [reason]</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    target_for_check = target_obj or target_id
    if not await can_target(update, context, target_for_check, from_reply=from_reply):
        return

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    reason = " ".join(rest_args) if rest_args else "Rule break"
    safe_reason = escape(reason)
    who = display_target(target_id, label)

    count = await repo.add_warn(chat.id, target_id, 1)
    asyncio.create_task(
        repo.log_action(chat.id, admin_id, target_id, "warn", f"{reason} ({count}/{WARN_LIMIT})")
    )
    asyncio.create_task(
        send_log(context.bot, chat, admin, "warn", target_for_check, f"{reason} ({count}/{WARN_LIMIT})")
    )

    if count >= WARN_LIMIT:
        await repo.reset_warns(chat.id, target_id)
        try:
            await chat.restrict_member(
                target_id,
                ChatPermissions(can_send_messages=False),
                until_date=timedelta(minutes=WARN_MUTE_MINUTES),
            )
            auto_reason = f"Max warns ({WARN_LIMIT}/{WARN_LIMIT}) - {WARN_MUTE_MINUTES}m"
            asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "auto_mute", auto_reason))
            asyncio.create_task(send_log(context.bot, chat, admin, "auto_mute", target_for_check, auto_reason))

            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton("🔨 Ban Karo", callback_data=f"warnact_ban_{target_id}"),
                InlineKeyboardButton("🔊 Unmute (Allow)", callback_data=f"warnact_unmute_{target_id}"),
            ]])
            await msg.reply_text(
                f"🔇 {who} ko <code>{WARN_LIMIT}/{WARN_LIMIT}</code> warns ke baad "
                f"<b>{WARN_MUTE_MINUTES} min ke liye AUTO-MUTE</b> kar diya gaya.\n"
                f"• <b>Reason:</b> {safe_reason}\n\n"
                f"<i>Admin / Owner action choose karein:</i>",
                parse_mode="HTML",
                reply_markup=keyboard,
            )
        except TelegramError as e:
            await msg.reply_text(
                f"Warn count <code>{WARN_LIMIT}/{WARN_LIMIT}</code> ho gaya, "
                f"par auto-mute nahi ho paya: {escape(e.message)}",
                parse_mode="HTML",
            )
    else:
        await msg.reply_text(
            f"⚠️ {who} ko warn kiya gaya (<code>{count}/{WARN_LIMIT}</code>).\n"
            f"• <b>Reason:</b> {safe_reason}",
            parse_mode="HTML",
        )


async def warn_action_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.message or not query.data:
        return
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
    if len(parts) != 3 or not (parts[2].isascii() and parts[2].isdigit()):
        await query.answer("Invalid action.", show_alert=True)
        return

    action = parts[1]
    target_id = int(parts[2])
    safe_admin = escape(admin_user.first_name or "Admin")

    if target_id in {context.bot.id, admin_user.id, chat.id} | PROTECTED_IDS:
        await query.answer("Is user par action nahi le sakte.", show_alert=True)
        return

    if action == "ban":
        try:
            t_member = await chat.get_member(target_id)
            if t_member.status in ("administrator", "creator"):
                await query.answer("Target ab Group Admin/Owner hai, ban nahi kar sakte!", show_alert=True)
                return
        except TelegramError:
            pass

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
            await chat.restrict_member(target_id, full_permissions())
            asyncio.create_task(repo.log_action(chat.id, admin_user.id, target_id, "unmute", "Unmuted after 3/3 warns"))
            asyncio.create_task(send_log(context.bot, chat, admin_user, "unmute", target_id, "Unmuted after 3/3 warns"))
            await query.edit_message_text(
                f"🔊 User <code>{target_id}</code> ko <b>{safe_admin}</b> ne <b>UNMUTE</b> (allow) kar diya.",
                parse_mode="HTML",
            )
        except TelegramError as e:
            await query.edit_message_text(f"Unmute nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def warns_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    msg = update.effective_message
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    has_text_mention = bool(msg.entities and any(e.type == "text_mention" and e.user for e in msg.entities))
    if msg.reply_to_message or context.args or has_text_mention:
        target_id, _, label, _, _ = await resolve_target(update, context)
        usage = "Format: <code>/warns</code>, reply, <code>/warns @username</code>, ya <code>/warns user_id</code>"
        if await send_target_error(msg, target_id, label, usage):
            return
        who = display_target(target_id, label)
    else:
        user = update.effective_user
        if not user or user.id in PROTECTED_IDS:
            await msg.reply_text(
                "Format: reply karke <code>/warns</code>, <code>/warns @username</code>, ya <code>/warns user_id</code>",
                parse_mode="HTML",
            )
            return
        target_id = user.id
        who = f"<b>{escape(user.first_name or 'User')}</b>"

    count = await repo.get_warns(chat.id, target_id)
    await msg.reply_text(f"{who} ke warnings: <code>{count}/{WARN_LIMIT}</code>", parse_mode="HTML")


async def resetwarns_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, _, _ = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/resetwarns</code>\n"
        "• <code>/resetwarns @username</code>\n"
        "• <code>/resetwarns 123456789</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return
    if target_id == chat.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Channel ya Anonymous Admin par warnings nahi hote.")
        return

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    await repo.reset_warns(chat.id, target_id)
    asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "resetwarns", "Cleared by admin"))
    asyncio.create_task(send_log(context.bot, chat, admin, "resetwarns", target_obj or target_id, "Cleared by admin"))
    await msg.reply_text(
        f"✅ {display_target(target_id, label)} ke saare warnings clear kar diye gaye.",
        parse_mode="HTML",
    )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("warn", warn_cmd))
    app.add_handler(CommandHandler("warns", warns_cmd))
    app.add_handler(CommandHandler("resetwarns", resetwarns_cmd))
    app.add_handler(CallbackQueryHandler(warn_action_callback, pattern="^warnact_"))
