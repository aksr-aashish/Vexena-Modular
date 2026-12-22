import asyncio
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.utils.helpers import is_admin
from vexena.db import repo

DEFAULT_WELCOME = "👋 Welcome {mention} to *{chat}*! Rules follow karein aur enjoy karein."
DEFAULT_GOODBYE = "👋 *{name}* ne group chhod diya. Alvida!"

# In-memory Write-Through Cache:
# {chat_id: {"welcome_enabled": bool, "welcome_text": str, "goodbye_enabled": bool, "goodbye_text": str}}
WELCOME_CACHE: dict[int, dict] = {}


def _get_settings(chat_id: int) -> dict:
    if chat_id not in WELCOME_CACHE:
        WELCOME_CACHE[chat_id] = {
            "welcome_enabled": True,
            "welcome_text": DEFAULT_WELCOME,
            "goodbye_enabled": False,
            "goodbye_text": DEFAULT_GOODBYE,
        }
    return WELCOME_CACHE[chat_id]


def _format_text(template: str, user, chat) -> str:
    mention = f"[{user.first_name}](tg://user?id={user.id})"
    return (
        template.replace("{name}", user.first_name)
        .replace("{mention}", mention)
        .replace("{chat}", chat.title or "Group")
    )


async def _check_admin(update: Update) -> bool:
    """Admin check karta hai aur fail hone par silent rehne ke bajay reply deta hai."""
    if update.effective_chat.type == "private":
        await update.message.reply_text("Yeh command sirf *Groups* mein kaam karta hai.", parse_mode="Markdown")
        return False

    # Anonymous admin (sender_chat == current chat) ko bhi allow karo
    if update.effective_message and update.effective_message.sender_chat:
        if update.effective_message.sender_chat.id == update.effective_chat.id:
            return True

    if not await is_admin(update):
        await update.message.reply_text("⚠️ Sirf *Group Admins* yeh command use kar sakte hain.", parse_mode="Markdown")
        return False
    return True


async def load_welcome_cache():
    """Startup par PostgreSQL se saari welcome/goodbye settings RAM mein load karta hai."""
    try:
        rows = await repo.fetch_all_welcomes()
        for row in rows:
            WELCOME_CACHE[row["chat_id"]] = {
                "welcome_enabled": True if row["welcome_enabled"] is None else row["welcome_enabled"],
                "welcome_text": row["welcome_text"] or DEFAULT_WELCOME,
                "goodbye_enabled": False if row["goodbye_enabled"] is None else row["goodbye_enabled"],
                "goodbye_text": row["goodbye_text"] or DEFAULT_GOODBYE,
            }
        print(f"✦ Welcome Cache Loaded: {len(rows)} groups.")
    except Exception as e:
        print(f"⚠️ Welcome Cache load skipped: {e}")


def _save_async(chat_id: int, cfg: dict):
    asyncio.create_task(
        repo.save_welcome_settings(
            chat_id,
            cfg["welcome_enabled"],
            cfg["welcome_text"],
            cfg["goodbye_enabled"],
            cfg["goodbye_text"],
        )
    )


async def welcome_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_admin(update):
        return
    chat_id = update.effective_chat.id
    cfg = _get_settings(chat_id)

    if not context.args:
        w_status = "ON" if cfg["welcome_enabled"] else "OFF"
        g_status = "ON" if cfg["goodbye_enabled"] else "OFF"
        await update.message.reply_text(
            f"👋 *Welcome/Goodbye Settings*\n"
            f"• *Welcome:* `{w_status}`\n"
            f"• *Goodbye:* `{g_status}`\n\n"
            f"*Commands:*\n"
            f"• `/welcome on` | `off`\n"
            f"• `/goodbye on` | `off`\n"
            f"• `/setwelcome <text>`\n"
            f"• `/setgoodbye <text>`\n"
            f"*Placeholders:* `{{name}}`, `{{mention}}`, `{{chat}}`",
            parse_mode="Markdown",
        )
        return

    arg = context.args[0].lower()
    if arg == "on":
        cfg["welcome_enabled"] = True
        _save_async(chat_id, cfg)
        await update.message.reply_text("✅ Welcome messages *ON* (DB mein saved).", parse_mode="Markdown")
    elif arg == "off":
        cfg["welcome_enabled"] = False
        _save_async(chat_id, cfg)
        await update.message.reply_text("Welcome messages *OFF* (DB mein saved).", parse_mode="Markdown")
    else:
        await update.message.reply_text("Use: `/welcome on` ya `/welcome off`", parse_mode="Markdown")


async def goodbye_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_admin(update):
        return
    chat_id = update.effective_chat.id
    cfg = _get_settings(chat_id)

    if not context.args:
        status = "ON" if cfg["goodbye_enabled"] else "OFF"
        await update.message.reply_text(
            f"Goodbye messages: `{status}`\nUse: `/goodbye on` ya `/goodbye off`",
            parse_mode="Markdown",
        )
        return

    arg = context.args[0].lower()
    if arg == "on":
        cfg["goodbye_enabled"] = True
        _save_async(chat_id, cfg)
        await update.message.reply_text("✅ Goodbye messages *ON* (DB mein saved).", parse_mode="Markdown")
    elif arg == "off":
        cfg["goodbye_enabled"] = False
        _save_async(chat_id, cfg)
        await update.message.reply_text("Goodbye messages *OFF* (DB mein saved).", parse_mode="Markdown")
    else:
        await update.message.reply_text("Use: `/goodbye on` ya `/goodbye off`", parse_mode="Markdown")


async def setwelcome_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_admin(update):
        return
    chat_id = update.effective_chat.id
    text = " ".join(context.args).strip()
    if not text:
        await update.message.reply_text(
            "Format: `/setwelcome Hello {mention}, welcome to {chat}!`",
            parse_mode="Markdown",
        )
        return

    cfg = _get_settings(chat_id)
    cfg["welcome_text"] = text
    cfg["welcome_enabled"] = True
    _save_async(chat_id, cfg)
    preview = _format_text(text, update.effective_user, update.effective_chat)
    await update.message.reply_text(
        f"✅ Custom *Welcome message* save ho gaya (DB synced)!\n\n*Preview:*\n{preview}",
        parse_mode="Markdown",
    )


async def setgoodbye_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_admin(update):
        return
    chat_id = update.effective_chat.id
    text = " ".join(context.args).strip()
    if not text:
        await update.message.reply_text(
            "Format: `/setgoodbye Bye {name}, milte hain!`",
            parse_mode="Markdown",
        )
        return

    cfg = _get_settings(chat_id)
    cfg["goodbye_text"] = text
    cfg["goodbye_enabled"] = True
    _save_async(chat_id, cfg)
    preview = _format_text(text, update.effective_user, update.effective_chat)
    await update.message.reply_text(
        f"✅ Custom *Goodbye message* save ho gaya (DB synced)!\n\n*Preview:*\n{preview}",
        parse_mode="Markdown",
    )


async def greet_new_members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    chat = update.effective_chat
    if not msg or not chat or not msg.new_chat_members:
        return

    cfg = _get_settings(chat.id)
    if not cfg["welcome_enabled"]:
        return

    for member in msg.new_chat_members:
        if member.is_bot:
            continue
        text = _format_text(cfg["welcome_text"], member, chat)
        try:
            await chat.send_message(text, parse_mode="Markdown")
        except TelegramError:
            pass


async def say_goodbye(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    chat = update.effective_chat
    if not msg or not chat or not msg.left_chat_member:
        return

    member = msg.left_chat_member
    if member.is_bot:
        return

    cfg = _get_settings(chat.id)
    if not cfg["goodbye_enabled"]:
        return

    text = _format_text(cfg["goodbye_text"], member, chat)
    try:
        await chat.send_message(text, parse_mode="Markdown")
    except TelegramError:
        pass


def register_handlers(app: Application):
    app.add_handler(CommandHandler("welcome", welcome_cmd))
    app.add_handler(CommandHandler("goodbye", goodbye_cmd))
    app.add_handler(CommandHandler("setwelcome", setwelcome_cmd))
    app.add_handler(CommandHandler("setgoodbye", setgoodbye_cmd))
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & filters.StatusUpdate.NEW_CHAT_MEMBERS,
            greet_new_members,
        ),
        group=4,
    )
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & filters.StatusUpdate.LEFT_CHAT_MEMBER,
            say_goodbye,
        ),
        group=4,
    )
