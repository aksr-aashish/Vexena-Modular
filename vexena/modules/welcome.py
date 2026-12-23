import asyncio
from html import escape
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    ChatMemberHandler,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)
from vexena.utils.helpers import is_group_admin
from vexena.db import repo
from vexena.modules.logs import send_log

DEFAULT_WELCOME = "👋 Welcome {mention} to <b>{chat}</b>! Rules follow karein aur enjoy karein."
DEFAULT_GOODBYE = "👋 <b>{name}</b> ne group chhod diya. Alvida!"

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
    safe_name = escape(user.first_name or "User")
    safe_chat = escape(chat.title or "Group")
    mention = f'<a href="tg://user?id={user.id}">{safe_name}</a>'
    return (
        template.replace("{name}", safe_name)
        .replace("{mention}", mention)
        .replace("{chat}", safe_chat)
    )


def _format_plain_text(template: str, user, chat) -> str:
    name = user.first_name or "User"
    chat_title = chat.title or "Group"
    return (
        template.replace("{name}", name)
        .replace("{mention}", name)
        .replace("{chat}", chat_title)
    )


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


async def _save_to_db(chat_id: int, cfg: dict) -> str:
    try:
        await repo.save_welcome_settings(
            chat_id,
            cfg["welcome_enabled"],
            cfg["welcome_text"],
            cfg["goodbye_enabled"],
            cfg["goodbye_text"],
        )
        return "DB synced ✅"
    except Exception as e:
        return f"RAM mein saved (DB error: {e})"


def _extract_command_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> str:
    """Command ke baad wala text (multiline included) ya replied message ka text nikalta hai."""
    msg = update.effective_message
    if msg and msg.reply_to_message and (msg.reply_to_message.text or msg.reply_to_message.caption):
        return (msg.reply_to_message.text or msg.reply_to_message.caption).strip()

    if msg and msg.text:
        parts = msg.text.split(None, 1)
        if len(parts) > 1:
            return parts[1].strip()

    return " ".join(context.args).strip()


async def welcome_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    cfg = _get_settings(chat.id)

    if not context.args:
        w_status = "ON" if cfg["welcome_enabled"] else "OFF"
        g_status = "ON" if cfg["goodbye_enabled"] else "OFF"
        await msg.reply_text(
            f"👋 <b>Welcome/Goodbye Settings</b>\n"
            f"• <b>Welcome:</b> <code>{w_status}</code>\n"
            f"• <b>Goodbye:</b> <code>{g_status}</code>\n\n"
            f"<b>Commands:</b>\n"
            f"• <code>/welcome on</code> | <code>off</code>\n"
            f"• <code>/goodbye on</code> | <code>off</code>\n"
            f"• <code>/setwelcome &lt;text&gt;</code> (ya reply karke)\n"
            f"• <code>/setgoodbye &lt;text&gt;</code> (ya reply karke)\n"
            f"<b>Placeholders:</b> <code>{{name}}</code>, <code>{{mention}}</code>, <code>{{chat}}</code>",
            parse_mode="HTML",
        )
        return

    arg = context.args[0].lower()
    if arg == "on":
        cfg["welcome_enabled"] = True
        status = await _save_to_db(chat.id, cfg)
        asyncio.create_task(send_log(context.bot, chat, admin, "welcome_on", None, "Welcome messages enabled"))
        await msg.reply_text(f"✅ Welcome messages <b>ON</b> ({escape(status)})", parse_mode="HTML")
    elif arg == "off":
        cfg["welcome_enabled"] = False
        status = await _save_to_db(chat.id, cfg)
        asyncio.create_task(send_log(context.bot, chat, admin, "welcome_off", None, "Welcome messages disabled"))
        await msg.reply_text(f"Welcome messages <b>OFF</b> ({escape(status)})", parse_mode="HTML")
    else:
        await msg.reply_text("Use: <code>/welcome on</code> ya <code>/welcome off</code>", parse_mode="HTML")


async def goodbye_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    cfg = _get_settings(chat.id)

    if not context.args:
        st = "ON" if cfg["goodbye_enabled"] else "OFF"
        await msg.reply_text(
            f"Goodbye messages: <code>{st}</code>\nUse: <code>/goodbye on</code> ya <code>/goodbye off</code>",
            parse_mode="HTML",
        )
        return

    arg = context.args[0].lower()
    if arg == "on":
        cfg["goodbye_enabled"] = True
        status = await _save_to_db(chat.id, cfg)
        asyncio.create_task(send_log(context.bot, chat, admin, "goodbye_on", None, "Goodbye messages enabled"))
        await msg.reply_text(f"✅ Goodbye messages <b>ON</b> ({escape(status)})", parse_mode="HTML")
    elif arg == "off":
        cfg["goodbye_enabled"] = False
        status = await _save_to_db(chat.id, cfg)
        asyncio.create_task(send_log(context.bot, chat, admin, "goodbye_off", None, "Goodbye messages disabled"))
        await msg.reply_text(f"Goodbye messages <b>OFF</b> ({escape(status)})", parse_mode="HTML")
    else:
        await msg.reply_text("Use: <code>/goodbye on</code> ya <code>/goodbye off</code>", parse_mode="HTML")


async def setwelcome_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    text = _extract_command_text(update, context)
    if not text:
        await msg.reply_text(
            "Format: <code>/setwelcome Hello {mention}, welcome to {chat}!</code>\n"
            "(Ya kisi message par reply karke <code>/setwelcome</code> likho)",
            parse_mode="HTML",
        )
        return

    cfg = _get_settings(chat.id)
    cfg["welcome_text"] = text
    cfg["welcome_enabled"] = True
    status = await _save_to_db(chat.id, cfg)
    asyncio.create_task(send_log(context.bot, chat, admin, "setwelcome", None, "Custom welcome text updated"))
    preview_user = admin or context.bot
    preview = _format_text(text, preview_user, chat)
    try:
        await msg.reply_text(
            f"✅ Custom <b>Welcome message</b> save ho gaya ({escape(status)})!\n\n"
            f"<b>Preview:</b>\n{preview}",
            parse_mode="HTML",
        )
    except TelegramError:
        await msg.reply_text(
            f"✅ Custom Welcome message save ho gaya ({status})!\n\n"
            f"Preview:\n{_format_plain_text(text, preview_user, chat)}"
        )


async def setgoodbye_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    text = _extract_command_text(update, context)
    if not text:
        await msg.reply_text(
            "Format: <code>/setgoodbye Bye {name}, milte hain!</code>\n"
            "(Ya kisi message par reply karke <code>/setgoodbye</code> likho)",
            parse_mode="HTML",
        )
        return

    cfg = _get_settings(chat.id)
    cfg["goodbye_text"] = text
    cfg["goodbye_enabled"] = True
    status = await _save_to_db(chat.id, cfg)
    asyncio.create_task(send_log(context.bot, chat, admin, "setgoodbye", None, "Custom goodbye text updated"))
    preview_user = admin or context.bot
    preview = _format_text(text, preview_user, chat)
    try:
        await msg.reply_text(
            f"✅ Custom <b>Goodbye message</b> save ho gaya ({escape(status)})!\n\n"
            f"<b>Preview:</b>\n{preview}",
            parse_mode="HTML",
        )
    except TelegramError:
        await msg.reply_text(
            f"✅ Custom Goodbye message save ho gaya ({status})!\n\n"
            f"Preview:\n{_format_plain_text(text, preview_user, chat)}"
        )


async def greet_new_members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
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
            await chat.send_message(text, parse_mode="HTML")
        except TelegramError:
            try:
                await chat.send_message(_format_plain_text(cfg["welcome_text"], member, chat))
            except TelegramError:
                pass


async def say_goodbye(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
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
        await chat.send_message(text, parse_mode="HTML")
    except TelegramError:
        try:
            await chat.send_message(_format_plain_text(cfg["goodbye_text"], member, chat))
        except TelegramError:
            pass


async def on_bot_added(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Jab bot kisi naye Group ya Channel mein add ho, ek warm thank-you message bhejta hai."""
    cmu = update.my_chat_member
    if not cmu:
        return

    old_status = cmu.old_chat_member.status
    new_status = cmu.new_chat_member.status
    # Sirf naya add hone par trigger ho (dubara promote hone par spam na ho)
    if old_status not in ("left", "kicked") or new_status not in ("member", "administrator"):
        return

    chat = cmu.chat
    bot_username = context.bot.username or ""
    bot_name = escape(context.bot.first_name or "Vexena")
    chat_title = escape(chat.title or "this chat")

    try:
        if chat.type in ("group", "supergroup"):
            kb = (
                InlineKeyboardMarkup([[
                    InlineKeyboardButton(
                        "🚀 Setup Guide (PM)",
                        url=f"[https://t.me/](https://t.me/){bot_username}?start=setup",
                    ),
                    InlineKeyboardButton(
                        "📚 Help",
                        url=f"[https://t.me/](https://t.me/){bot_username}?start=help",
                    ),
                ]])
                if bot_username
                else None
            )
            await context.bot.send_message(
                chat.id,
                f"🙏 <b>Thank you for adding {bot_name} to {chat_title}!</b>\n\n"
                "Mujhe <b>Admin</b> permissions (Delete, Restrict, Pin) de dijiye taaki main "
                "aapke group ko safely aur smartly manage kar sakoon.\n"
                "<i>Quick start ke liye neeche buttons use karein.</i>",
                parse_mode="HTML",
                reply_markup=kb,
            )
        elif chat.type == "channel":
            await context.bot.send_message(
                chat.id,
                f"🙏 <b>Thank you for adding {bot_name} to {chat_title}!</b>\n"
                f"<i>Is channel ka ID: <code>{chat.id}</code> — Log Channel connect karne ke liye group mein <code>/setlog {chat.id}</code> use karein.</i>",
                parse_mode="HTML",
            )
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
        group=6,
    )
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & filters.StatusUpdate.LEFT_CHAT_MEMBER,
            say_goodbye,
        ),
        group=6,
    )
    app.add_handler(ChatMemberHandler(on_bot_added, ChatMemberHandler.MY_CHAT_MEMBER))
