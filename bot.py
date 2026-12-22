import importlib
import logging
import pkgutil
from telegram import Update
from telegram.error import NetworkError, TimedOut
from telegram.ext import Application, ContextTypes

from config import BOT_TOKEN
from vexena.db import init_databases, close_databases
from vexena.modules.antispam import load_db_cache
from vexena.modules.afk import load_afk_cache
from vexena.modules.welcome import load_welcome_cache
import vexena.modules

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)


async def post_init(app: Application):
    """Bot start hote hi databases connect karta hai aur saara RAM cache load karta hai."""
    await init_databases()
    await load_db_cache()
    await load_afk_cache()
    await load_welcome_cache()
    logger.info("✦ Vexena online hai (Databases + Cache synced)!")


async def post_shutdown(app: Application):
    """Bot band hone par DB connections cleanly close karta hai."""
    await close_databases()
    logger.info("✦ Vexena shutdown complete.")


async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Short network drops aur timeouts ko quietly handle karta hai."""
    if isinstance(context.error, (NetworkError, TimedOut)):
        logger.warning(f"Network blip: {context.error}")
        return
    logger.error("Unhandled exception:", exc_info=context.error)


def load_all_modules(app: Application):
    """vexena/modules/ ke andar saare modules ko auto-register karta hai."""
    loaded = []
    for _, module_name, is_pkg in pkgutil.iter_modules(vexena.modules.__path__):
        if is_pkg or module_name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"vexena.modules.{module_name}")
            if hasattr(mod, "register_handlers"):
                mod.register_handlers(app)
                loaded.append(module_name)
        except Exception as e:
            logger.error(f"Module '{module_name}' load karne mein error: {e}")

    print(f"✦ Loaded modules ({len(loaded)}): {', '.join(loaded)}")


def main():
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .concurrent_updates(True)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    load_all_modules(app)
    app.add_error_handler(global_error_handler)

    print("✦ Starting Vexena (Phase 2 — Full DB Mode)...")
    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=True,
    )


if __name__ == "__main__":
    main()
