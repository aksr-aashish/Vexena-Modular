import re
from telegram import Update
from telegram.ext import Application, MessageHandler, ContextTypes, filters

MUSIC_CMD_RE = re.compile(r"^/(play|vplay|skip|pause|resume|stop)\b", re.IGNORECASE)


async def ignore_music_cmds(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Music commands yahan silently ignore honge (Repo 2 handle karega)
    if update.message and update.message.text and MUSIC_CMD_RE.match(update.message.text):
        return


def register_handlers(app: Application):
    app.add_handler(
        MessageHandler(filters.TEXT & filters.ChatType.GROUPS, ignore_music_cmds)
    )
    
