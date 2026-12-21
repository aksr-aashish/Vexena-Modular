from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes


def get_help_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("Moderation", callback_data="help_mod"),
            InlineKeyboardButton("Fun & Utility", callback_data="help_fun"),
        ],
        [
            InlineKeyboardButton("Close", callback_data="help_close"),
        ],
    ])


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user.first_name
    await update.message.reply_text(
        f"Hello {user}! Main *Vexena* hoon — aapka group management bot.\n"
        "Saare commands dekhne ke liye /help dabao.",
        parse_mode="Markdown",
    )


async def id_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    user = update.effective_user
    text = f"• *Chat ID:* `{chat.id}`\n• *Your ID:* `{user.id}`"

    if update.message.reply_to_message:
        replied_user = update.message.reply_to_message.from_user
        text += f"\n• *Replied User ID:* `{replied_user.id}`"

    await update.message.reply_text(text, parse_mode="Markdown")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "✦ *Vexena Help Menu*\nNeeche se category select karo:",
        parse_mode="Markdown",
        reply_markup=get_help_keyboard(),
    )


async def help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "help_mod":
        text = (
            "*Moderation Commands (Admins)*\n"
            "• `/ban` — reply karke ban\n"
            "• `/mute [mins]` — reply karke mute (default 30m)\n"
            "• `/unmute` — reply karke unmute\n"
            "• `/warn` — 3/3 warnings par 1h auto-mute\n"
            "• `/del` — reply wala message delete"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_fun":
        text = (
            "*Fun & Utility*\n"
            "• `/id` — Chat ID aur User ID\n"
            "• `/vibe` — Reply karke kisi ka aaj ka vibe check\n"
            "• `/roast` — Friendly Hinglish roast\n"
            "• `/coin` — Toss (Heads/Tails)"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=get_help_keyboard()
        )
    elif query.data == "help_close":
        await query.message.delete()


def register_handlers(app: Application):
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(help_callback, pattern="^help_"))
    
