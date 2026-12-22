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
FLOOD_LIMIT = 5
FLOOD_WINDOW = 5.0

# Duplicate tracker: {(chat_id, user_id): {"text": str, "count": int}}
DUP_TRACKER: dict[tuple[int, int], dict] = {}
DUP_LIMIT = 3

# Self-Learning: User Trust Score {(chat_id, user_id): score}
# Normal messages -> score badhta hai | Spam -> score girta hai
USER_TRUST: dict[tuple[int, int], int] = defaultdict(int)

# Self-Learning: Recent spam fingerprints (words sets) for similarity check
LEARNED_SPAM_SETS: deque[set[str]] = deque(maxlen=100)

# Stopwords jo auto-learn karte waqt ignore honge
STOPWORDS = {
    "the", "and", "for", "you", "this", "that", "with", "from", "have", "your",
    "hai", "ko", "ke", "ka", "ki", "se", "me", "mein", "par", "aur", "nahi",
    "kya", "ho", "raha", "karo", "bhai", "are", "was", "will", "not", "but",
}

# Link regex (normal + space-bypassed like "t . me/")
LINK_PATTERN = re.compile(
    r"(https?://\S+|t\.me/\S+|telegram\.me/\S+|bit\.ly/\S+|chat\.whatsapp\.com/\S+)",
    re.IGNORECASE,
)

# Root folder (requirements.txt ke paas) wali spam_words.txt ka path
SPAM_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "spam_words.txt"
)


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


def save_new_spam_phrase(phrase: str):
    """Naya learned spam phrase spam_words.txt mein append karta hai."""
    phrase = phrase.strip().lower()
    if not phrase or phrase in SCAM_KEYWORDS:
        return False
    try:
        with open(SPAM_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n{phrase}")
        SCAM_KEYWORDS.append(phrase)
        return True
    except OSError:
        return False


def extract_words(text: str) -> set[str]:
    """Message se meaningful words nikalta hai (similarity check ke liye)."""
    words = re.findall(r"[a-zA-Z0-9]{4,}", text.lower())
    return {w for w in words if w not in STOPWORDS}


def is_similar_to_learned_spam(text: str) -> bool:
    """Agar 60%+ words kisi pehle se learned spam se match karein -> SPAM."""
    words = extract_words(text)
    if len(words) < 3:
        return False
    for spam_set in LEARNED_SPAM_SETS:
        if len(spam_set) < 3:
            continue
        overlap = len(words & spam_set) / min(len(words), len(spam_set))
        if overlap >= 0.6:
            return True
    return False


SCAM_KEYWORDS = load_spam_keywords()


def is_enabled(chat_id: int) -> bool:
    return ANTISPAM_ENABLED.get(chat_id, True)


async def antispam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admins toggle/manage kar sakte hain: /antispam on | off | reload | stats"""
    if not await is_admin(update):
        return

    global SCAM_KEYWORDS
    chat_id = update.effective_chat.id

    if not context.args:
        status = "ON" if is_enabled(chat_id) else "OFF"
        await update.message.reply_text(
            f"🛡 *Anti-Spam (Self-Learning Layer 1.5):* `{status}`\n"
            f"• *Keywords Loaded:* `{len(SCAM_KEYWORDS)}`\n"
            f"• *Learned Patterns:* `{len(LEARNED_SPAM_SETS)}`\n"
            "Commands: `/antispam on` | `off` | `reload` | `/reportspam`",
            parse_mode="Markdown",
        )
        return

    arg = context.args[0].lower()
    if arg == "on":
        ANTISPAM_ENABLED[chat_id] = True
        await update.message.reply_text("🛡 Anti-Spam *ON* kar diya gaya.", parse_mode="Markdown")
    elif arg == "off":
        ANTISPAM_ENABLED[chat_id] = False
        await update.message.reply_text("Anti-Spam *OFF* kar diya gaya.", parse_mode="Markdown")
    elif arg == "reload":
        SCAM_KEYWORDS = load_spam_keywords()
        await update.message.reply_text(
            f"🔄 `spam_words.txt` reload ho gayi (`{len(SCAM_KEYWORDS)}` words).",
            parse_mode="Markdown",
        )
    else:
        await update.message.reply_text("Use: `/antispam on`, `off`, ya `reload`", parse_mode="Markdown")


async def reportspam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin kisi message par reply karke /reportspam likhega -> bot khud seekh lega!"""
    if not await is_admin(update) or not update.message.reply_to_message:
        return

    target_msg = update.message.reply_to_message
    target_user = target_msg.from_user
    chat_id = update.effective_chat.id
    text = (target_msg.text or target_msg.caption or "").strip()

    if not text:
        await update.message.reply_text("Is message mein text nahi hai jo seekh sakoon.")
        return

    # 1. Fingerprint memory mein save karo
    words = extract_words(text)
    if words:
        LEARNED_SPAM_SETS.append(words)

    # 2. Chhota exact phrase (ya top words) spam_words.txt mein add karo
    phrase = text[:60].strip().lower() if len(text) <= 60 else " ".join(sorted(words)[:4])
    saved = save_new_spam_phrase(phrase)

    # 3. User ka Trust Score girao
    if target_user:
        USER_TRUST[(chat_id, target_user.id)] -= 5

    try:
        await target_msg.delete()
    except TelegramError:
        pass

    status = "aur `spam_words.txt` mein save kar liya!" if saved else "(pattern memory mein update ho gaya!)"
    await update.message.reply_text(
        f"🧠 *Learned New Spam!* Message delete kar diya {status}",
        parse_mode="Markdown",
    )


async def trust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Kisi bhi user ka current Trust Score dekho: /trust (ya reply karke)."""
    target = (
        update.message.reply_to_message.from_user
        if update.message.reply_to_message
        else update.effective_user
    )
    score = USER_TRUST[(update.effective_chat.id, target.id)]
    if score >= 20:
        badge = "🟢 Trusted"
    elif score >= 0:
        badge = "🟡 Neutral"
    else:
        badge = "🔴 Watchlist"

    await update.message.reply_text(
        f"*{target.first_name} ka Trust Score:* `{score}` ({badge})",
        parse_mode="Markdown",
    )


async def spam_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Self-learning Layer 1.5 spam filter."""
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

    # 1. Flood Check (5 msgs in 5 sec -> delete + 5 min mute + trust penalty)
    history = FLOOD_TRACKER[key]
    history.append(now)
    if len(history) >= FLOOD_LIMIT and (now - history[0]) <= FLOOD_WINDOW:
        history.clear()
        USER_TRUST[key] -= 3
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

    clean_text = text.lower()
    # Space-bypassed links pakadne ke liye normalized text (e.g. "t . me/xyz")
    compact_text = re.sub(r"\s+", "", clean_text)

    # 2. Duplicate Message Check (3 same msgs in a row)
    dup = DUP_TRACKER.get(key)
    if dup and dup["text"] == clean_text:
        dup["count"] += 1
        if dup["count"] >= DUP_LIMIT:
            USER_TRUST[key] -= 2
            try:
                await msg.delete()
                await chat.send_message(
                    f"🛡 {user.first_name}, bar-bar same message spam mat karo."
                )
            except TelegramError:
                pass
            return
    else:
        DUP_TRACKER[key] = {"text": clean_text, "count": 1}

    # 3. Link Filter (normal + space-bypass)
    if LINK_PATTERN.search(clean_text) or LINK_PATTERN.search(compact_text):
        USER_TRUST[key] -= 2
        try:
            await msg.delete()
            await chat.send_message(
                f"🛡 {user.first_name}, links allow nahi hain — message delete kar diya."
            )
        except TelegramError:
            pass
        return

    # 4. Scam Keywords Check (from spam_words.txt)
    if any(kw in clean_text for kw in SCAM_KEYWORDS):
        USER_TRUST[key] -= 3
        LEARNED_SPAM_SETS.append(extract_words(clean_text))
        try:
            await msg.delete()
            await chat.send_message(
                f"🛡 {user.first_name}, suspected spam message delete kar diya gaya."
            )
        except TelegramError:
            pass
        return

    # 5. Self-Learning Similarity Check (pehle report kiye gaye spam se 60%+ match)
    if is_similar_to_learned_spam(clean_text):
        USER_TRUST[key] -= 2
        try:
            await msg.delete()
            await chat.send_message(
                f"🧠 {user.first_name}, yeh message pehle ke spam se match karta hai — delete kar diya."
            )
        except TelegramError:
            pass
        return

    # Agar saare checks pass ho gaye -> Trust Score +1
    USER_TRUST[key] += 1


def register_handlers(app: Application):
    app.add_handler(CommandHandler("antispam", antispam_cmd))
    app.add_handler(CommandHandler("reportspam", reportspam_cmd))
    app.add_handler(CommandHandler("trust", trust_cmd))
    app.add_handler(
        MessageHandler((filters.ALL & ~filters.COMMAND), spam_watcher),
        group=2,
    )
