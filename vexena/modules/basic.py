from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "✦ **Vexena is Online!**\n\n"
        "Mujhe apne group mein add karo aur admin banao — smart moderation aur management ke liye `/help` likho.",
        parse_mode="Markdown",
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "✦ **VEXENA — Commands**\n\n"
        "**Music (VC Player):**\n"
        "• `/play <song>` — Audio play karein\n"
        "• `/vplay <song>` — Video play karein\n"
        "• `/skip` — Agla song play karein\n"
        "• `/pause` / `/resume` / `/stop` — Playback control\n\n"
        "**Group Management (Admins):**\n"
        "• `/ban` (reply karke) — Member ban karein\n"
        "• `/mute [mins]` (reply karke) — Mute karein\n"
        "• `/unmute` (reply karke) — Unmute karein\n"
        "• `/warn` (reply karke) — 3/3 par auto-mute\n"
        "• `/del` (reply karke) — Message delete karein\n"
        "• `/id` — Chat aur User ID dekhein"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def id_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    await update.message.reply_text(
        f"**Chat ID:** `{chat_id}`\n**Your ID:** `{user_id}`",
        parse_mode="Markdown",
    )


async def welcome_new_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    for member in update.message.new_chat_members:
        await update.message.reply_text(
            f"Namaste {member.first_name}, group mein swagat hai! ✦"
        )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(
        MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, welcome_new_member)
    )
  
