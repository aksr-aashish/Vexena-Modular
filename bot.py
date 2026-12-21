from telegram.ext import Application
import config
from vexena.modules import basic, moderation, music_ignore


def main():
    app = Application.builder().token(config.BOT_TOKEN).build()

    # Sabhi modules register karna
    basic.register_handlers(app)
    moderation.register_handlers(app)
    music_ignore.register_handlers(app)

    print("✦ Vexena Phase 1 (Modular) is running...")
    app.run_polling()


if __name__ == "__main__":
    main()
    
