import os
import re
import time
import unicodedata
from collections import defaultdict, deque
from datetime import timedelta
from telegram import Update, ChatPermissions
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.utils.helpers import is_admin

# Per-group toggle (Phase 2 mein PostgreSQL mein save hoga)
ANTISPAM_ENABLED: dict[int, bool] = {}

# Per-group whitelist (allowed words/domains)
WHITELIST: dict[int, set[str]] = defaultdict(set)

# Flood tracker: {(chat_id, user_id): deque([timestamps])}
FLOOD_TRACKER: dict[tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=6))
FLOOD_LIMIT = 5
FLOOD_WINDOW = 5.0

# Duplicate tracker: {(chat_id, user_id): {"text": str, "count": int}}
DUP_TRACKER: dict[tuple[int, int], dict] = {}
DUP_LIMIT = 3

# Self-Learning: User Trust Score {(chat_id, user_id): score}
USER_TRUST: dict[tuple[int, int], int] = defaultdict(int)
WATCHLIST_MUTE_THRESHOLD = -6

# Self-Learning: Recent spam fingerprints (words sets) for similarity check
LEARNED_SPAM_SETS: deque[set[str]] = deque(maxlen=100)

STOPWORDS = {
    "the", "and", "for", "you", "this", "that", "with", "from", "have", "your",
    "hai", "ko", "ke", "ka", "ki", "se", "me", "mein", "par", "aur", "nahi",
    "kya", "ho", "raha", "karo", "bhai", "are", "was", "will", "not", "but",
}

LINK_PATTERN = re.compile(
    r"(https?://\S+|t\.me/\S+|telegram\.me/\S+|bit\.ly/\S+|chat\.whatsapp\.com/\S+)",
    re.IGNORECASE,
)

SPAM_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "spam_words.txt"
)


def normalize_text(text: str) -> str:
    """Fancy Unicode fonts (e.g. 𝐟𝐫𝐞𝐞) ko normal ASCII lowercase mein badalta hai."""
    normalized = unicodedata.normalize("NFKD", text)
    return normalized.encode("ascii", "ignore").decode("ascii").lower()


def load_spam_keywords() -> list[str]:
    if not os.path.exists(SPAM_FILE):
        return []
    with open(SPAM_FILE, "r", encoding="utf-8") as f:
        return [
            line.strip().lower()
            for line in f
            if line.strip() and not line.strip().startswith("#")
        ]


def save_new_spam_phrase(phrase: str) -> bool:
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
    words = re.findall(r"[a-zA-Z0-9]{4,}", normalize_text(text))
    return {w for w in words if w not in STOPWORDS}


def is_similar_to_learned_spam(text: str) -> bool:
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


async def apply_penalty(chat, user, msg, key, penalty: int, reason: str):
    """Message delete karta hai, trust score girata hai, aur -6 ya kam hone par 15m auto-mute."""
    USER_TRUST[key] -= penalty
    try:
        await msg.delete()
    except TelegramError:
        pass

    if USER_TRUST[key] <= WATCHLIST_MUTE_THRESHOLD:
        try:
            await chat.restrict_member(
                user.id,
                ChatPermissions(can_send_messages=False),
                until_date=timedelta(minutes=15),
            )
            USER_TRUST[key] = -2  # Mute ke baad thoda reset taaki loop na bane
            await chat.send_message(
                f"🛡 {user.first_name} ko baar-baar spam ({reason}) ke liye *15 min mute* kar diya gaya.",
                parse_mode="Markdown",
            )
        except TelegramError:
            pass
    else:
        try:
            await chat.send_message(
                f"🛡 {user.first_name}, {reason} — message delete kar diya gaya."
            )
        except TelegramError:
            pass


SCAM_KEYWORDS = load_spam_keywords()


def is_enabled(chat_id: int) -> bool:
    return ANTISPAM_ENABLED.get(chat_id, True)


async def antispam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update):
        return

    global SCAM_KEYWORDS
    chat_id = update.effective_chat.id

    if not context.args:
        status = "ON" if is_enabled(chat_id) else "OFF"
        wl_count = len(WHITELIST[chat_id])
        await update.message.reply_text(
            f"🛡 *Anti-Spam (Self-Learning Layer 1.5):* `{status}`\n"
            f"• *Keywords Loaded:* `{len(SCAM_KEYWORDS)}`\n"
            f"• *Learned Patterns:* `{len(LEARNED_SPAM_SETS)}`\n"
            f"• *Whitelisted Items:* `{wl_count}`\n"
            "Commands: `/antispam on` | `off` | `reload` | `/allow <word>` | `/reportspam`",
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


async def allow_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin kisi trusted domain ya word ko whitelist kar sakta hai: /allow youtube.com"""
    if not await is_admin(update):
        return
    if not context.args:
        wl = WHITELIST[update.effective_chat.id]
        text = ", ".join(f"`{w}`" for w in sorted(wl)) if wl else "Khali hai"
        await update.message.reply_text(
            f"Whitelist: {text}\nAdd karne ke liye: `/allow youtube.com`",
            parse_mode="Markdown",
        )
        return

    item = " ".join(context.args).strip().lower()
    WHITELIST[update.effective_chat.id].add(item)
    await update.message.reply_text(
        f"`{item}` ko whitelist mein add kar diya gaya.", parse_mode="Markdown"
    )


async def reportspam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update) or not update.message.reply_to_message:
        return

    target_msg = update.message.reply_to_message
    target_user = target_msg.from_user
    chat_id = update.effective_chat.id
    text = (target_msg.text or target_msg.caption or "").strip()

    if not text:
        await update.message.reply_text("Is message mein text nahi hai jo seekh sakoon.")
        return

    words = extract_words(text)
    if words:
        LEARNED_SPAM_SETS.append(words)

    clean = normalize_text(text)
    phrase = clean[:60].strip() if len(clean) <= 60 else " ".join(sorted(words)[:4])
    saved = save_new_spam_phrase(phrase)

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
    msg = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not msg or not user or not chat or chat.type == "private":
        return

    if not is_enabled(chat.id):
        return

    try:
        member = await chat.get_member(user.id)
        if member.status in ("administrator", "creator"):
            return
    except TelegramError:
        return

    text = (msg.text or msg.caption or "").strip()
    key = (chat.id, user.id)
    now = time.monotonic()

    # 1. Flood Check
    history = FLOOD_TRACKER[key]
    history.append(now)
    if len(history) >= FLOOD_LIMIT and (now - history[0]) <= FLOOD_WINDOW:
        history.clear()
        await apply_penalty(chat, user, msg, key, 3, "flooding")
        return

    if not text:
        return

    clean_text = normalize_text(text)
    compact_text = re.sub(r"\s+", "", clean_text)

    # Whitelisted item check
    if any(w in clean_text for w in WHITELIST[chat.id]):
        USER_TRUST[key] += 1
        return

    # 2. Duplicate Message Check
    dup = DUP_TRACKER.get(key)
    if dup and dup["text"] == clean_text:
        dup["count"] += 1
        if dup["count"] >= DUP_LIMIT:
            await apply_penalty(chat, user, msg, key, 2, "duplicate spam")
            return
    else:
        DUP_TRACKER[key] = {"text": clean_text, "count": 1}

    # 3. Link Filter (normal + space-bypass + fancy font)
    if LINK_PATTERN.search(clean_text) or LINK_PATTERN.search(compact_text):
        await apply_penalty(chat, user, msg, key, 2, "unauthorized link")
        return

    # 4. Scam Keywords Check (from spam_words.txt)
    if any(kw in clean_text for kw in SCAM_KEYWORDS):
        LEARNED_SPAM_SETS.append(extract_words(clean_text))
        await apply_penalty(chat, user, msg, key, 3, "suspected spam keyword")
        return

    # 5. Self-Learning Similarity Check
    if is_similar_to_learned_spam(clean_text):
        await apply_penalty(chat, user, msg, key, 2, "matched learned spam pattern")
        return

    USER_TRUST[key] += 1


def register_handlers(app: Application):
    app.add_handler(CommandHandler("antispam", antispam_cmd))
    app.add_handler(CommandHandler("allow", allow_cmd))
    app.add_handler(CommandHandler("reportspam", reportspam_cmd))
    app.add_handler(CommandHandler("trust", trust_cmd))
    app.add_handler(
        MessageHandler((filters.ALL & ~filters.COMMAND), spam_watcher),
        group=2,
    )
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
