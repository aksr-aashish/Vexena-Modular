import asyncio
from datetime import timedelta
from telegram import Update, ChatPermissions
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import is_admin
from vexena.db import repo

WARN_LIMIT = 3


def _get_target_user(update: Update):
    if update.message and update.message.reply_to_message:
        return update.message.reply_to_message.from_user
    return None


async def warn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text("Kisi ke message par reply karke `/warn [reason]` likho.", parse_mode="Markdown")
        return

    chat = update.effective_chat
    admin = update.effective_user
    reason = " ".join(context.args) if context.args else "Rule break"

    count = await repo.add_warn(chat.id, target.id, 1)
    asyncio.create_task(repo.log_action(chat.id, admin.id, target.id, "warn", f"{reason} ({count}/{WARN_LIMIT})"))

    if count >= WARN_LIMIT:
        try:
            await chat.ban_member(target.id)
            await repo.reset_warns(chat.id, target.id)
            asyncio.create_task(repo.log_action(chat.id, admin.id, target.id, "auto_ban", "Max warns reached"))
            await update.message.reply_text(
                f"🚫 *{target.first_name}* ko `{WARN_LIMIT}/{WARN_LIMIT}` warns ke baad *BAN* kar diya gaya.\n"
                f"• *Reason:* {reason}",
                parse_mode="Markdown",
            )
        except TelegramError as e:
            await update.message.reply_text(f"Warn count `{count}/{WARN_LIMIT}` ho gaya, par ban nahi ho paya: {e.message}")
    else:
        await update.message.reply_text(
            f"⚠️ *{target.first_name}* ko warn kiya gaya (`{count}/{WARN_LIMIT}`).\n"
            f"• *Reason:* {reason}",
            parse_mode="Markdown",
        )


async def warns_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    target = _get_target_user(update) or update.effective_user
    count = await repo.get_warns(update.effective_chat.id, target.id)
    await update.message.reply_text(
        f"*{target.first_name}* ke warnings: `{count}/{WARN_LIMIT}`",
        parse_mode="Markdown",
    )


async def resetwarns_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text("Kisi ke message par reply karke `/resetwarns` likho.", parse_mode="Markdown")
        return

    chat = update.effective_chat
    admin = update.effective_user
    await repo.reset_warns(chat.id, target.id)
    asyncio.create_task(repo.log_action(chat.id, admin.id, target.id, "resetwarns", "Cleared by admin"))
    await update.message.reply_text(
        f"✅ *{target.first_name}* ke saare warnings clear kar diye gaye.",
        parse_mode="Markdown",
    )


async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text("Kisi ke message par reply karke `/ban [reason]` likho.", parse_mode="Markdown")
        return

    chat = update.effective_chat
    admin = update.effective_user
    reason = " ".join(context.args) if context.args else "No reason"

    try:
        await chat.ban_member(target.id)
        asyncio.create_task(repo.log_action(chat.id, admin.id, target.id, "ban", reason))
        await update.message.reply_text(
            f"🚫 *{target.first_name}* ko ban kar diya gaya.\n• *Reason:* {reason}",
            parse_mode="Markdown",
        )
    except TelegramError as e:
        await update.message.reply_text(f"Ban nahi ho paya: {e.message}")


async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text("Kisi ke message par reply karke `/unban` likho.", parse_mode="Markdown")
        return

    chat = update.effective_chat
    admin = update.effective_user
    try:
        await chat.unban_member(target.id, only_if_banned=True)
        asyncio.create_task(repo.log_action(chat.id, admin.id, target.id, "unban", "Unbanned by admin"))
        await update.message.reply_text(f"✅ *{target.first_name}* ko unban kar diya gaya.", parse_mode="Markdown")
    except TelegramError as e:
        await update.message.reply_text(f"Unban nahi ho paya: {e.message}")


async def mute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text("Kisi ke message par reply karke `/mute [minutes]` likho.", parse_mode="Markdown")
        return

    minutes = 30
    if context.args and context.args[0].isdigit():
        minutes = max(1, int(context.args[0]))

    chat = update.effective_chat
    admin = update.effective_user
    try:
        await chat.restrict_member(
            target.id,
            ChatPermissions(can_send_messages=False),
            until_date=timedelta(minutes=minutes),
        )
        asyncio.create_task(repo.log_action(chat.id, admin.id, target.id, "mute", f"{minutes}m"))
        await update.message.reply_text(
            f"🔇 *{target.first_name}* ko `{minutes}` minute ke liye mute kar diya gaya.",
            parse_mode="Markdown",
        )
    except TelegramError as e:
        await update.message.reply_text(f"Mute nahi ho paya: {e.message}")


async def unmute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update):
        return
    target = _get_target_user(update)
    if not target:
        await update.message.reply_text("Kisi ke message par reply karke `/unmute` likho.", parse_mode="Markdown")
        return

    chat = update.effective_chat
    admin = update.effective_user
    try:
        await chat.restrict_member(
            target.id,
            ChatPermissions(
                can_send_messages=True,
                can_send_media_messages=True,
                can_send_other_messages=True,
                can_add_web_page_previews=True,
            ),
        )
        asyncio.create_task(repo.log_action(chat.id, admin.id, target.id, "unmute", "Unmuted by admin"))
        await update.message.reply_text(f"🔊 *{target.first_name}* ko unmute kar diya gaya.", parse_mode="Markdown")
    except TelegramError as e:
        await update.message.reply_text(f"Unmute nahi ho paya: {e.message}")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("warn", warn_cmd))
    app.add_handler(CommandHandler("warns", warns_cmd))
    app.add_handler(CommandHandler("resetwarns", resetwarns_cmd))
    app.add_handler(CommandHandler("ban", ban_cmd))
    app.add_handler(CommandHandler("unban", unban_cmd))
    app.add_handler(CommandHandler("mute", mute_cmd))
    app.add_handler(CommandHandler("unmute", unmute_cmd))
