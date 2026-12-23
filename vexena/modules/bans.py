import asyncio
from datetime import timedelta
from html import escape
from telegram import Update, ChatPermissions
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import is_group_admin, can_target, full_permissions
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.modules.users import resolve_target, send_target_error, display_target

MAX_MUTE_MINUTES = 525600  # 1 year (OverflowError guard)


async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg = update.message
    if not msg:
        return

    target_id, target_obj, label, rest_args, from_reply = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/ban [reason]</code>\n"
        "• <code>/ban @username [reason]</code>\n"
        "• <code>/ban 123456789 [reason]</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    target_for_check = target_obj or target_id
    if not await can_target(update, context, target_for_check, from_reply=from_reply):
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    reason = " ".join(rest_args) if rest_args else "No reason"

    try:
        await chat.ban_member(target_id)
        asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "ban", reason))
        asyncio.create_task(send_log(context.bot, chat, admin, "ban", target_for_check, reason))
        await msg.reply_text(
            f"🚫 {display_target(target_id, label)} ko ban kar diya gaya.\n"
            f"• <b>Reason:</b> {escape(reason)}",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await msg.reply_text(f"Ban nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg = update.message
    if not msg:
        return

    target_id, target_obj, label, _, _ = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/unban</code>\n"
        "• <code>/unban @username</code>\n"
        "• <code>/unban 123456789</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    if target_id == context.bot.id:
        await msg.reply_text("Main pehle se yahan hoon, banned nahi hoon!")
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    try:
        await chat.unban_member(target_id, only_if_banned=True)
        asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "unban", "Unbanned by admin"))
        asyncio.create_task(send_log(context.bot, chat, admin, "unban", target_obj or target_id, "Unbanned by admin"))
        await msg.reply_text(
            f"✅ {display_target(target_id, label)} ko unban kar diya gaya.",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await msg.reply_text(f"Unban nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def kick_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg = update.message
    if not msg:
        return

    target_id, target_obj, label, rest_args, from_reply = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/kick [reason]</code>\n"
        "• <code>/kick @username [reason]</code>\n"
        "• <code>/kick 123456789 [reason]</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    target_for_check = target_obj or target_id
    if not await can_target(update, context, target_for_check, from_reply=from_reply):
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    reason = " ".join(rest_args) if rest_args else "No reason"

    try:
        await chat.ban_member(target_id)
        await chat.unban_member(target_id)
        asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "kick", reason))
        asyncio.create_task(send_log(context.bot, chat, admin, "kick", target_for_check, reason))
        await msg.reply_text(
            f"👢 {display_target(target_id, label)} ko group se kick kar diya gaya.\n"
            f"• <b>Reason:</b> {escape(reason)}",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await msg.reply_text(f"Kick nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def mute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg = update.message
    if not msg:
        return

    target_id, target_obj, label, rest_args, from_reply = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/mute [minutes]</code>\n"
        "• <code>/mute @username [minutes]</code>\n"
        "• <code>/mute 123456789 [minutes]</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    target_for_check = target_obj or target_id
    if not await can_target(update, context, target_for_check, from_reply=from_reply):
        return

    minutes = 30
    if rest_args and rest_args[0].isascii() and rest_args[0].isdigit():
        minutes = max(1, min(int(rest_args[0]), MAX_MUTE_MINUTES))

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    try:
        await chat.restrict_member(
            target_id,
            ChatPermissions(can_send_messages=False),
            until_date=timedelta(minutes=minutes),
        )
        asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "mute", f"{minutes}m"))
        asyncio.create_task(send_log(context.bot, chat, admin, "mute", target_for_check, f"{minutes}m"))
        await msg.reply_text(
            f"🔇 {display_target(target_id, label)} ko <code>{minutes}</code> minute ke liye mute kar diya gaya.",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await msg.reply_text(f"Mute nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def unmute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg = update.message
    if not msg:
        return

    target_id, target_obj, label, _, _ = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/unmute</code>\n"
        "• <code>/unmute @username</code>\n"
        "• <code>/unmute 123456789</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    if target_id == context.bot.id:
        await msg.reply_text("Main muted nahi hoon!")
        return

    chat = update.effective_chat
    admin = update.effective_user
    admin_id = admin.id if admin else 0
    try:
        await chat.restrict_member(target_id, full_permissions())
        asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "unmute", "Unmuted by admin"))
        asyncio.create_task(send_log(context.bot, chat, admin, "unmute", target_obj or target_id, "Unmuted by admin"))
        await msg.reply_text(
            f"🔊 {display_target(target_id, label)} ko unmute kar diya gaya.",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await msg.reply_text(f"Unmute nahi ho paya: {escape(e.message)}", parse_mode="HTML")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("ban", ban_cmd))
    app.add_handler(CommandHandler("unban", unban_cmd))
    app.add_handler(CommandHandler("kick", kick_cmd))
    app.add_handler(CommandHandler("mute", mute_cmd))
    app.add_handler(CommandHandler("unmute", unmute_cmd))
