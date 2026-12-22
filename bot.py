import logging
from telegram import Update
from telegram.error import NetworkError, TimedOut
from telegram.ext import Application, ContextTypes

from config import BOT_TOKEN
from vexena.modules import basic, antispam

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Short network drops aur timeouts ko quietly handle karta hai."""
    if isinstance(context.error, (NetworkError, TimedOut)):
        logger.warning(f"Network blip: {context.error}")
        return
    logger.error("Unhandled exception:", exc_info=context.error)


def main():
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .concurrent_updates(True)  # PM aur Groups parallel chalenge (Fast PM)
        .build()
    )

    # Modules register karo
    basic.register_handlers(app)
    antispam.register_handlers(app)

    app.add_error_handler(global_error_handler)

    print("✦ Starting Vexena (Fast PM Mode)...")
    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=True,
    )


if __name__ == "__main__":
    main()
