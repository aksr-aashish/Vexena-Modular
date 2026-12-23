import asyncio
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import is_group_admin, auto_delete

MAX_PURGE = 500


async def del_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg = update.effective_message
    if not msg:
        return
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
    if not await is_group_admin(update):
        return
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return

    if not msg.reply_to_message:
        await msg.reply_text(
            "Jahan se messages delete karne hain, us par reply karke <code>/purge</code> likho.",
            parse_mode="HTML",
        )
        return

    start_id = msg.reply_to_message.message_id
    end_id = msg.message_id
    if start_id > end_id:
        start_id, end_id = end_id, start_id

    total_range = end_id - start_id + 1
    if total_range > MAX_PURGE:
        await msg.reply_text(
            f"⚠️ Ek baar mein max <code>{MAX_PURGE}</code> messages purge ho sakte hain "
            f"(selected: <code>{total_range}</code>).",
            parse_mode="HTML",
        )
        return

    msg_ids = list(range(start_id, end_id + 1))
    deleted = 0
    for i in range(0, len(msg_ids), 100):
        chunk = msg_ids[i : i + 100]
        try:
            await chat.delete_messages(chunk)
            deleted += len(chunk)
        except TelegramError:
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
    asyncio.create_task(auto_delete(done_msg, 3.0))


async def pin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg = update.effective_message
    if not msg:
        return
    if not msg.reply_to_message:
        await msg.reply_text(
            "Jis message ko pin karna hai us par reply karke <code>/pin [silent]</code> likho.",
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
    if not await is_group_admin(update):
        return
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return
    try:
        if context.args and context.args[0].lower() == "all":
            await chat.unpin_all_messages()
            await msg.reply_text("📌 Saare pinned messages unpin kar diye gaye.")
        elif msg.reply_to_message:
            await chat.unpin_message(message_id=msg.reply_to_message.message_id)
            await msg.reply_text("Message unpin kar diya gaya.")
        else:
            await chat.unpin_message()
            await msg.reply_text("Message unpin kar diya gaya.")
    except TelegramError as e:
        await msg.reply_text(f"Unpin nahi ho paya: {escape(e.message)}", parse_mode="HTML")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("del", del_cmd))
    app.add_handler(CommandHandler("purge", purge_cmd))
    app.add_handler(CommandHandler("pin", pin_cmd))
    app.add_handler(CommandHandler("unpin", unpin_cmd))
