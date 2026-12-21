import logging
from telegram import Update
from telegram.ext import Application, ContextTypes
from config import BOT_TOKEN
from vexena.modules import basic, moderation, fun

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


async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Lamba traceback rok kar sirf short aur clear error print karta hai."""
    err = context.error
    cmd = ""
    if isinstance(update, Update) and update.effective_message and update.effective_message.text:
        cmd = f" [{update.effective_message.text.split()[0]}]"
    logger.error(f"Error{cmd}: {type(err).__name__} - {err}")


def main():
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN":
        logger.error("BOT_TOKEN set nahi hai! config.py check karo.")
        return

    app = Application.builder().token(BOT_TOKEN).build()

    # Saare modules register karo
    basic.register_handlers(app)
    moderation.register_handlers(app)
    fun.register_handlers(app)

    # Short error handler lagao
    app.add_error_handler(global_error_handler)

    logger.info("✦ Vexena (Modular) is running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
    
