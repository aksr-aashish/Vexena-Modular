import asyncio
from datetime import timedelta
from html import escape
from telegram import Update, ChatPermissions
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import (
    is_group_admin,
    can_target,
    full_permissions,
    parse_duration,
    ANON_ADMIN_ID,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
)
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.modules.users import resolve_target, send_target_error, display_target

MAX_MUTE_MINUTES = 525600  # 1 year (OverflowError guard)
PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}


def _format_minutes(minutes: int) -> str:
    if minutes % 1440 == 0:
        return f"{minutes // 1440}d"
    if minutes % 60 == 0:
        return f"{minutes // 60}h"
    if minutes > 60:
        return f"{minutes // 60}h {minutes % 60}m"
    return f"{minutes}m"


async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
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

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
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
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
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
    if target_id == chat.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Channel, Anonymous Admin ya Telegram system par action nahi liya ja sakta.")
        return

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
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
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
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

    # Already-banned user ko kick karne se woh unban na ho jaye
    try:
        member = await chat.get_member(target_id)
        if member.status == "kicked":
            await msg.reply_text(
                "⚠️ Yeh user pehle se group se banned hai. Unban karne ke liye <code>/unban</code> use karo.",
                parse_mode="HTML",
            )
            return
        if member.status == "left":
            await msg.reply_text("⚠️ Yeh user abhi group mein nahi hai.")
            return
    except TelegramError:
        pass

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    reason = " ".join(rest_args) if rest_args else "No reason"

    try:
        await chat.ban_member(target_id)
        await chat.unban_member(target_id, only_if_banned=True)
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
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, rest_args, from_reply = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/mute [time] [reason]</code>\n"
        "• <code>/mute @username [time] [reason]</code>\n"
        "• <code>/mute 123456789 2h spam</code> (time: <code>30</code>, <code>30m</code>, <code>2h</code>, <code>1d</code>)"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    target_for_check = target_obj or target_id
    if not await can_target(update, context, target_for_check, from_reply=from_reply):
        return

    minutes = 30
    reason_parts = rest_args
    if rest_args:
        parsed = parse_duration(rest_args[0])
        if parsed is not None:
            minutes = max(1, min(parsed, MAX_MUTE_MINUTES))
            reason_parts = rest_args[1:]

    dur_label = _format_minutes(minutes)
    reason = " ".join(reason_parts) if reason_parts else "No reason"
    log_reason = f"{dur_label} — {reason}" if reason_parts else dur_label
    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0

    try:
        await chat.restrict_member(
            target_id,
            ChatPermissions(can_send_messages=False),
            until_date=timedelta(minutes=minutes),
        )
        asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "mute", log_reason))
        asyncio.create_task(send_log(context.bot, chat, admin, "mute", target_for_check, log_reason))
        text = f"🔇 {display_target(target_id, label)} ko <code>{dur_label}</code> ke liye mute kar diya gaya."
        if reason_parts:
            text += f"\n• <b>Reason:</b> {escape(reason)}"
        await msg.reply_text(text, parse_mode="HTML")
    except TelegramError as e:
        await msg.reply_text(f"Mute nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def unmute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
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
    if target_id == chat.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Channel, Anonymous Admin ya Telegram system par action nahi liya ja sakta.")
        return

    try:
        member = await chat.get_member(target_id)
        if member.status == "kicked":
            await msg.reply_text(
                "⚠️ Yeh user banned hai (muted nahi). Unban karne ke liye <code>/unban</code> use karo.",
                parse_mode="HTML",
            )
            return
    except TelegramError:
        pass

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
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
