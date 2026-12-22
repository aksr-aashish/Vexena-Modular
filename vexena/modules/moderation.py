from datetime import timedelta
from telegram import Update, ChatPermissions
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import is_admin

# Phase 1: Temporary RAM warns (Phase 2 mein PostgreSQL se jodenge)
warns: dict[tuple[int, int], int] = {}


async def is_target_protected(update: Update, target_id: int) -> bool:
    """Check karta hai ki target user Group Owner ya Admin hai ya nahi."""
    member = await update.effective_chat.get_member(target_id)
    return member.status in ("administrator", "creator")


async def del_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    try:
        await update.message.reply_to_message.delete()
        await update.message.delete()
    except TelegramError:
        await update.message.reply_text("Yeh message delete nahi kar sakta.")


async def purge_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Reply kiye gaye message se current message tak bulk delete karta hai."""
    if not await is_admin(update) or not update.message.reply_to_message:
        return

    chat_id = update.effective_chat.id
    start_id = update.message.reply_to_message.message_id
    end_id = update.message.message_id

    msg_ids = list(range(start_id, end_id + 1))
    deleted = 0
    for i in range(0, len(msg_ids), 100):
        chunk = msg_ids[i:i + 100]
        try:
            await context.bot.delete_messages(chat_id=chat_id, message_ids=chunk)
            deleted += len(chunk)
        except TelegramError:
            pass

    note = await context.bot.send_message(
        chat_id=chat_id,
        text=f"Purge complete ({deleted} messages cleaned).",
    )
    try:
        await note.delete()
    except TelegramError:
        pass


async def pin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    try:
        await update.effective_chat.pin_message(
            update.message.reply_to_message.message_id
        )
        await update.message.reply_text("Message pin kar diya gaya.")
    except TelegramError as e:
        await update.message.reply_text(f"Pin nahi ho paya: {e.message}")


async def unpin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update):
        return
    try:
        if update.message.reply_to_message:
            await update.effective_chat.unpin_message(
                update.message.reply_to_message.message_id
            )
            await update.message.reply_text("Message unpin kar diya gaya.")
        else:
            await update.effective_chat.unpin_message()
            await update.message.reply_text("Latest pinned message unpin kar diya gaya.")
    except TelegramError as e:
        await update.message.reply_text(f"Unpin nahi ho paya: {e.message}")


async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    target = update.message.reply_to_message.from_user
    if await is_target_protected(update, target.id):
        await update.message.reply_text("Admin ya Group Owner ko ban nahi kar sakte.")
        return

    try:
        await update.effective_chat.ban_member(target.id)
        await update.message.reply_text(f"{target.first_name} ko ban kar diya gaya.")
    except TelegramError as e:
        await update.message.reply_text(f"Ban nahi ho paya: {e.message}")


async def mute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    target = update.message.reply_to_message.from_user
    if await is_target_protected(update, target.id):
        await update.message.reply_text("Admin ya Group Owner ko mute nahi kar sakte.")
        return

    mins = int(context.args[0]) if context.args and context.args[0].isdigit() else 30
    try:
        await update.effective_chat.restrict_member(
            target.id,
            ChatPermissions(can_send_messages=False),
            until_date=timedelta(minutes=mins),
        )
        await update.message.reply_text(
            f"{target.first_name} ko {mins} min ke liye mute kar diya."
        )
    except TelegramError as e:
        await update.message.reply_text(f"Mute nahi ho paya: {e.message}")


async def unmute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    target = update.message.reply_to_message.from_user
    if await is_target_protected(update, target.id):
        await update.message.reply_text("Admin ya Group Owner pehle se unmuted hote hain.")
        return

    try:
        await update.effective_chat.restrict_member(
            target.id,
            ChatPermissions(can_send_messages=True),
        )
        await update.message.reply_text(f"{target.first_name} ko unmute kar diya gaya.")
    except TelegramError as e:
        await update.message.reply_text(f"Unmute nahi ho paya: {e.message}")


async def warn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return
    target = update.message.reply_to_message.from_user
    if await is_target_protected(update, target.id):
        await update.message.reply_text("Admin ya Group Owner ko warn nahi kar sakte.")
        return

    chat_id = update.effective_chat.id
    key = (chat_id, target.id)
    count = warns.get(key, 0) + 1
    warns[key] = count

    if count >= 3:
        try:
            await update.effective_chat.restrict_member(
                target.id,
                ChatPermissions(can_send_messages=False),
                until_date=timedelta(hours=1),
            )
            warns[key] = 0
            await update.message.reply_text(
                f"{target.first_name} ko 3/3 warnings mil gayin — 1 ghante ke liye mute!"
            )
        except TelegramError as e:
            await update.message.reply_text(f"Auto-mute nahi ho paya: {e.message}")
    else:
        await update.message.reply_text(
            f"{target.first_name} ko warning mili ({count}/3)."
        )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("del", del_cmd))
    app.add_handler(CommandHandler("purge", purge_cmd))
    app.add_handler(CommandHandler("pin", pin_cmd))
    app.add_handler(CommandHandler("unpin", unpin_cmd))
    app.add_handler(CommandHandler("ban", ban_cmd))
    app.add_handler(CommandHandler("mute", mute_cmd))
    app.add_handler(CommandHandler("unmute", unmute_cmd))
    app.add_handler(CommandHandler("warn", warn_cmd))
    
