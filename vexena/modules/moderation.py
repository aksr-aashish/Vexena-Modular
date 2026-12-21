from datetime import timedelta
from telegram import Update, ChatPermissions
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import is_admin

# Phase 1: Temporary RAM warns (Phase 2 mein PostgreSQL se jodenge)
warns: dict[tuple[int, int], int] = {}


async def del_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    await update.message.reply_to_message.delete()
    await update.message.delete()


async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    target = update.message.reply_to_message.from_user
    await update.effective_chat.ban_member(target.id)
    await update.message.reply_text(f"{target.first_name} ko ban kar diya gaya.")


async def mute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    mins = int(context.args[0]) if context.args and context.args[0].isdigit() else 30
    target = update.message.reply_to_message.from_user
    await update.effective_chat.restrict_member(
        target.id,
        ChatPermissions(can_send_messages=False),
        until_date=timedelta(minutes=mins),
    )
    await update.message.reply_text(
        f"{target.first_name} ko {mins} min ke liye mute kar diya."
    )


async def unmute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    target = update.message.reply_to_message.from_user
    await update.effective_chat.restrict_member(
        target.id,
        ChatPermissions(can_send_messages=True),
    )
    await update.message.reply_text(f"{target.first_name} ko unmute kar diya gaya.")


async def warn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    chat_id = update.effective_chat.id
    target = update.message.reply_to_message.from_user
    key = (chat_id, target.id)
    count = warns.get(key, 0) + 1
    warns[key] = count

    if count >= 3:
        await update.effective_chat.restrict_member(
            target.id,
            ChatPermissions(can_send_messages=False),
            until_date=timedelta(hours=1),
        )
        warns[key] = 0
        await update.message.reply_text(
            f"{target.first_name} ko 3/3 warnings mil gayin — 1 ghante ke liye mute!"
        )
    else:
        await update.message.reply_text(
            f"{target.first_name} ko warning mili ({count}/3)."
        )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("del", del_cmd))
    app.add_handler(CommandHandler("ban", ban_cmd))
    app.add_handler(CommandHandler("mute", mute_cmd))
    app.add_handler(CommandHandler("unmute", unmute_cmd))
    app.add_handler(CommandHandler("warn", warn_cmd))
    
