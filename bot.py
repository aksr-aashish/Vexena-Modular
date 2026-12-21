import logging
from telegram.ext import Application
from config import BOT_TOKEN
from vexena.modules import basic, moderation, fun

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def main():
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN":
        logger.error("BOT_TOKEN set nahi hai! config.py ya Environment Variable check karo.")
        return

    app = Application.builder().token(BOT_TOKEN).build()

    # Saare modules register karo
    basic.register_handlers(app)
    moderation.register_handlers(app)
    fun.register_handlers(app)

    logger.info("✦ Vexena (Modular) is running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
    
