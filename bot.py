import logging
from telegram import Update
from telegram.error import NetworkError, TimedOut, TelegramError
from telegram.ext import Application, ContextTypes
from config import BOT_TOKEN
from vexena.modules import basic, moderation, fun, antispam

LOG_GROUP_ID = -1005988117446

# Clean log format
logging.basicConfig(
    format="%(levelname)s: %(message)s",
    level=logging.INFO,
)

# HTTP Request / polling spam band karne ke liye
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("telegram.ext").setLevel(logging.WARNING)

logger = logging.getLogger("Vexena")


async def on_startup(app: Application):
    """Bot start/restart hote hi log group mein system stats bhejta hai."""
    msg = f"⚡ *Vexena Restarted & Live!*\n\n{basic.get_system_stats()}"
    try:
        await app.bot.send_message(
            chat_id=LOG_GROUP_ID,
            text=msg,
            parse_mode="Markdown",
        )
        logger.info("✦ Startup stats sent to log group.")
    except TelegramError as e:
        logger.error(f"Log group mein message nahi gaya: {e.message}")


async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Short, clear error handler — network drop par panic nahi karega."""
    err = context.error

    if isinstance(err, (NetworkError, TimedOut)):
        logger.warning("Network issue: Internet/DNS drop hua, auto-reconnect ho raha hai...")
        return

    cmd = ""
    if isinstance(update, Update) and update.effective_message and update.effective_message.text:
        cmd = f" [{update.effective_message.text.split()[0]}]"
    logger.error(f"Error{cmd}: {type(err).__name__} - {err}")


def main():
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN":
        logger.error("BOT_TOKEN set nahi hai! config.py check karo.")
        return

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .connect_timeout(20)
        .read_timeout(20)
        .write_timeout(20)
        .concurrent_updates(True)
        .post_init(on_startup)
        .build()
    )

    # Saare modules register karo
    basic.register_handlers(app)
    moderation.register_handlers(app)
    fun.register_handlers(app)
    antispam.register_handlers(app)

    # Short error handler lagao
    app.add_error_handler(global_error_handler)

    logger.info("✦ Vexena (Modular) is running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
    
