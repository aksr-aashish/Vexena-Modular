import os
import re
import time
from collections import defaultdict, deque
from datetime import timedelta
from telegram import Update, ChatPermissions
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.utils.helpers import is_admin

# Per-group toggle (Phase 2 mein PostgreSQL mein save hoga)
ANTISPAM_ENABLED: dict[int, bool] = {}

# Flood tracker: {(chat_id, user_id): deque([timestamps])}
FLOOD_TRACKER: dict[tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=6))
FLOOD_LIMIT = 5       # Max messages
FLOOD_WINDOW = 5.0    # Seconds

# Duplicate tracker: {(chat_id, user_id): {"text": str, "count": int}}
DUP_TRACKER: dict[tuple[int, int], dict] = {}
DUP_LIMIT = 3

# Common regex patterns (Zero-AI Layer 1)
LINK_PATTERN = re.compile(
    r"(https?://\S+|t\.me/\S+|telegram\.me/\S+|bit\.ly/\S+|chat\.whatsapp\.com/\S+)",
    re.IGNORECASE,
)

# Root folder (requirements.txt ke paas) wali spam_words.txt ka path
SPAM_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "spam_words.txt")


def load_spam_keywords() -> list[str]:
    """spam_words.txt se spam keywords load karta hai."""
    if not os.path.exists(SPAM_FILE):
        return []
    with open(SPAM_FILE, "r", encoding="utf-8") as f:
        return [
            line.strip().lower()
            for line in f
            if line.strip() and not line.strip().startswith("#")
        ]


SCAM_KEYWORDS = load_spam_keywords()


def is_enabled(chat_id: int) -> bool:
    return ANTISPAM_ENABLED.get(chat_id, True)  # By default ON


async def antispam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admins toggle kar sakte hain: /antispam on | off | reload"""
    if not await is_admin(update):
        return

    global SCAM_KEYWORDS
    chat_id = update.effective_chat.id

    if not context.args:
        status = "ON" if is_enabled(chat_id) else "OFF"
        await update.message.reply_text(
            f"🛡 *Anti-Spam Layer 1:* `{status}`\n"
            f"• *Loaded Keywords:* `{len(SCAM_KEYWORDS)}`\n"
            "Toggle: `/antispam on` | `/antispam off` | `/antispam reload`",
            parse_mode="Markdown",
        )
        return

    arg = context.args[0].lower()
    if arg == "on":
        ANTISPAM_ENABLED[chat_id] = True
        await update.message.reply_text("🛡 Anti-Spam Layer 1 *ON* kar diya gaya.", parse_mode="Markdown")
    elif arg == "off":
        ANTISPAM_ENABLED[chat_id] = False
        await update.message.reply_text("Anti-Spam Layer 1 *OFF* kar diya gaya.", parse_mode="Markdown")
    elif arg == "reload":
        SCAM_KEYWORDS = load_spam_keywords()
        await update.message.reply_text(
            f"🔄 `spam_words.txt` reload ho gayi (`{len(SCAM_KEYWORDS)}` words).",
            parse_mode="Markdown",
        )
    else:
        await update.message.reply_text("Use: `/antispam on`, `off`, ya `reload`", parse_mode="Markdown")


async def spam_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """First-layer zero-AI spam filter."""
    msg = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not msg or not user or not chat or chat.type == "private":
        return

    if not is_enabled(chat.id):
        return

    # Admins & Owner ko chhod do
    try:
        member = await chat.get_member(user.id)
        if member.status in ("administrator", "creator"):
            return
    except TelegramError:
        return

    text = (msg.text or msg.caption or "").strip()
    key = (chat.id, user.id)
    now = time.monotonic()

    # 1. Flood Check (5 msgs in 5 sec -> delete + 5 min mute)
    history = FLOOD_TRACKER[key]
    history.append(now)
    if len(history) >= FLOOD_LIMIT and (now - history[0]) <= FLOOD_WINDOW:
        history.clear()
        try:
            await msg.delete()
            await chat.restrict_member(
                user.id,
                ChatPermissions(can_send_messages=False),
                until_date=timedelta(minutes=5),
            )
            await chat.send_message(
                f"🛡 {user.first_name} ko *flooding* ke liye 5 min mute kar diya gaya.",
                parse_mode="Markdown",
            )
        except TelegramError:
            pass
        return

    if not text:
        return

    # 2. Duplicate Message Check (3 same msgs in a row)
    clean_text = text.lower()
    dup = DUP_TRACKER.get(key)
    if dup and dup["text"] == clean_text:
        dup["count"] += 1
        if dup["count"] >= DUP_LIMIT:
            try:
                await msg.delete()
                await chat.send_message(
                    f"🛡 {user.first_name}, bar-bar same message spam mat karo.",
                )
            except TelegramError:
                pass
            return
    else:
        DUP_TRACKER[key] = {"text": clean_text, "count": 1}

    # 3. Link Filter
    if LINK_PATTERN.search(clean_text):
        try:
            await msg.delete()
            await chat.send_message(
                f"🛡 {user.first_name}, links allow nahi hain — message delete kar diya.",
            )
        except TelegramError:
            pass
        return

    # 4. Scam Keywords Check (from spam_words.txt)
    if any(kw in clean_text for kw in SCAM_KEYWORDS):
        try:
            await msg.delete()
            await chat.send_message(
                f"🛡 {user.first_name}, suspected spam message delete kar diya gaya.",
            )
        except TelegramError:
            pass
        return


def register_handlers(app: Application):
    app.add_handler(CommandHandler("antispam", antispam_cmd))
    # group=2 rakha hai taaki AFK watcher (group=1) ke saath clash na ho
    app.add_handler(
        MessageHandler((filters.ALL & ~filters.COMMAND), spam_watcher),
        group=2,
    )
