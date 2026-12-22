import asyncio
import os
import re
import time
import unicodedata
from collections import defaultdict, deque
from datetime import timedelta
from telegram import Update, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)
from vexena.utils.helpers import is_admin
from vexena.db import repo

# In-memory Write-Through Cache (PostgreSQL + MongoDB se synced)
ANTISPAM_ENABLED: dict[int, bool] = {}
WHITELIST: dict[int, set[str]] = defaultdict(set)

# Flood tracker: {(chat_id, user_id): deque([timestamps])}
FLOOD_TRACKER: dict[tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=6))
FLOOD_LIMIT = 5
FLOOD_WINDOW = 5.0

# Duplicate tracker: {(chat_id, user_id): {"text": str, "count": int}}
DUP_TRACKER: dict[tuple[int, int], dict] = {}
DUP_LIMIT = 3
MAX_TRACKER_SIZE = 2000

# Raid Shield
JOIN_TRACKER: dict[int, deque] = defaultdict(lambda: deque(maxlen=8))
RAID_JOIN_LIMIT = 5
RAID_WINDOW = 10.0
RAID_LOCK_UNTIL: dict[int, float] = {}
RAID_COOLDOWN_UNTIL: dict[int, float] = {}
RAID_PROMPT_OPEN: dict[int, bool] = {}
RAID_COOLDOWN_SECS = 300

# Self-Learning: User Trust Score {(chat_id, user_id): score}
USER_TRUST: dict[tuple[int, int], int] = defaultdict(int)
WATCHLIST_THRESHOLD = -6

# Smart Alert Cooldown & Prompt Tracker
WATCHLIST_COOLDOWN: dict[tuple[int, int], float] = {}
WATCHLIST_PROMPT_OPEN: dict[tuple[int, int], bool] = {}
WATCHLIST_COOLDOWN_SECS = 600

# Admin Cache (5 min): {chat_id: (timestamp, admin_id_set, [(uid, name), ...])}
ADMIN_CACHE: dict[int, tuple[float, set[int], list[tuple[int, str]]]] = {}
ADMIN_CACHE_TTL = 300

# Self-Learning: Recent spam fingerprints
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

EMOJI_PATTERN = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF]",
    flags=re.UNICODE,
)

SPAM_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "spam_words.txt"
)

SCAM_KEYWORDS: list[str] = []
KW_PATTERN: re.Pattern | None = None


def compile_kw_pattern(keywords: list[str]) -> re.Pattern | None:
    if not keywords:
        return None
    escaped = [re.escape(k) for k in keywords if k]
    if not escaped:
        return None
    return re.compile("|".join(escaped), re.IGNORECASE)


def normalize_text(text: str) -> str:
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
    global KW_PATTERN
    phrase = phrase.strip().lower()
    if not phrase or phrase in SCAM_KEYWORDS:
        return False
    try:
        with open(SPAM_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n{phrase}")
        SCAM_KEYWORDS.append(phrase)
        KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)
        asyncio.create_task(repo.save_mongo_keyword(phrase))
        return True
    except OSError:
        return False


def extract_words(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z0-9]{4,}", normalize_text(text))
    return {w for w in words if w not in STOPWORDS}


def is_similar_to_learned_spam(clean_text: str) -> bool:
    words = set(re.findall(r"[a-zA-Z0-9]{4,}", clean_text)) - STOPWORDS
    if len(words) < 3:
        return False
    for spam_set in LEARNED_SPAM_SETS:
        if len(spam_set) < 3:
            continue
        overlap = len(words & spam_set) / min(len(words), len(spam_set))
        if overlap >= 0.6:
            return True
    return False


def has_hidden_link(msg) -> bool:
    entities = (msg.entities or ()) + (msg.caption_entities or ())
    for ent in entities:
        if ent.type in ("url", "text_link"):
            return True
    return False



def is_caps_spam(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 15:
        return False
    upper_count = sum(1 for c in letters if c.isupper())
    return (upper_count / len(letters)) >= 0.75


def is_emoji_bomb(text: str) -> bool:
    return len(EMOJI_PATTERN.findall(text)) >= 10


async def load_db_cache():
    """Bot startup par PostgreSQL + MongoDB se sara data ek baar RAM cache mein load karta hai."""
    global SCAM_KEYWORDS, KW_PATTERN
    now = time.time()

    try:
        groups = await repo.fetch_all_groups()
        for row in groups:
            cid = row["chat_id"]
            ANTISPAM_ENABLED[cid] = row["antispam_enabled"]
            if row["whitelist"]:
                WHITELIST[cid] = set(row["whitelist"])
            if row["raid_lock_until"] and row["raid_lock_until"] > now:
                RAID_LOCK_UNTIL[cid] = row["raid_lock_until"]
            if row["raid_cooldown_until"] and row["raid_cooldown_until"] > now:
                RAID_COOLDOWN_UNTIL[cid] = row["raid_cooldown_until"]

        trust_rows = await repo.fetch_all_trust()
        for row in trust_rows:
            key = (row["chat_id"], row["user_id"])
            USER_TRUST[key] = row["trust_score"]
            if row["watchlist_cooldown_until"] and row["watchlist_cooldown_until"] > now:
                WATCHLIST_COOLDOWN[key] = row["watchlist_cooldown_until"]

        # Local + MongoDB keywords merge
        local_kws = set(load_spam_keywords())
        mongo_kws = set(await repo.fetch_mongo_keywords())
        SCAM_KEYWORDS = sorted(local_kws | mongo_kws)
        KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)

        patterns = await repo.fetch_learned_patterns(100)
        for p in reversed(patterns):
            LEARNED_SPAM_SETS.append(p)

        print(
            f"✦ AntiSpam Cache Loaded: {len(groups)} groups, "
            f"{len(trust_rows)} trust records, {len(SCAM_KEYWORDS)} keywords, "
            f"{len(LEARNED_SPAM_SETS)} learned patterns."
        )
    except Exception as e:
        print(f"⚠️ AntiSpam DB Cache load skipped (using RAM): {e}")


async def get_cached_admins(chat) -> tuple[set[int], list[tuple[int, str]]]:
    now = time.monotonic()
    cached = ADMIN_CACHE.get(chat.id)
    if cached and (now - cached[0]) < ADMIN_CACHE_TTL:
        return cached[1], cached[2]
    try:
        raw_admins = await chat.get_administrators()
        admins_list = [
            (m.user.id, m.user.first_name)
            for m in raw_admins
            if not m.user.is_bot
        ]
        admin_ids = {uid for uid, _ in admins_list}
        ADMIN_CACHE[chat.id] = (now, admin_ids, admins_list)
        return admin_ids, admins_list
    except TelegramError:
        return set(), []


async def get_cached_admin_mentions(chat) -> str:
    _, admins = await get_cached_admins(chat)
    if not admins:
        return "Admins"
    return " ".join(f"[{name}](tg://user?id={uid})" for uid, name in admins[:5])


async def notify_admins_watchlist(chat, user, trigger: str):
    key = (chat.id, user.id)
    now = time.time()

    if now < WATCHLIST_COOLDOWN.get(key, 0) or WATCHLIST_PROMPT_OPEN.get(key, False):
        return

    WATCHLIST_PROMPT_OPEN[key] = True
    score = USER_TRUST[key]
    mentions = await get_cached_admin_mentions(chat)

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔇 Mute (30m)", callback_data=f"wl_mute_{user.id}"),
        InlineKeyboardButton("✅ Ignore", callback_data=f"wl_ign_{user.id}"),
    ]])

    try:
        await chat.send_message(
            f"⚠️ *Potential Spammer Alert*\n"
            f"• *User:* {user.first_name} (`{user.id}`)\n"
            f"• *Trust Score:* `{score}` (Watchlist)\n"
            f"• *Trigger:* {trigger}\n\n"
            f"{mentions} — Ise mute karna hai ya ignore?",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
    except TelegramError:
        WATCHLIST_PROMPT_OPEN[key] = False


async def apply_penalty(chat, user, msg, key, penalty: int, reason: str):
    USER_TRUST[key] -= penalty
    asyncio.create_task(repo.save_user_trust(key[0], key[1], USER_TRUST[key]))

    try:
        await msg.delete()
    except TelegramError:
        pass

    if USER_TRUST[key] <= WATCHLIST_THRESHOLD:
        await notify_admins_watchlist(chat, user, reason)
    else:
        try:
            await chat.send_message(
                f"🛡 {user.first_name}, {reason} — message delete kar diya gaya."
            )
        except TelegramError:
            pass


SCAM_KEYWORDS = load_spam_keywords()
KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)


def is_enabled(chat_id: int) -> bool:
    return ANTISPAM_ENABLED.get(chat_id, True)


async def raid_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    chat = update.effective_chat
    if not msg or not chat or not msg.new_chat_members or not is_enabled(chat.id):
        return

    now = time.time()

    for member in msg.new_chat_members:
        if member.is_bot:
            continue
        if USER_TRUST.get((chat.id, member.id), 0) <= WATCHLIST_THRESHOLD:
            await notify_admins_watchlist(chat, member, "Watchlist user rejoined group")

    if (
        now < RAID_COOLDOWN_UNTIL.get(chat.id, 0)
        or now < RAID_LOCK_UNTIL.get(chat.id, 0)
        or RAID_PROMPT_OPEN.get(chat.id, False)
    ):
        return

    joins = JOIN_TRACKER[chat.id]
    for _ in msg.new_chat_members:
        joins.append(now)

    if len(joins) >= RAID_JOIN_LIMIT and (now - joins[0]) <= RAID_WINDOW:
        joins.clear()
        RAID_PROMPT_OPEN[chat.id] = True
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Haan, Lock Karo (5m)", callback_data=f"raid_yes_{chat.id}"),
            InlineKeyboardButton("❌ Nahi, Ignore Karo", callback_data=f"raid_no_{chat.id}"),
        ]])
        try:
            await chat.send_message(
                "🚨 *Possible Raid Detected!*\n"
                "10 second mein *5+ naye users* join hue hain.\n\n"
                "Owner / Admin batao: Kya *Raid Shield (5 min lockdown)* enable karein?",
                parse_mode="Markdown",
                reply_markup=keyboard,
            )
        except TelegramError:
            RAID_PROMPT_OPEN[chat.id] = False


async def raid_permission_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user = query.from_user
    chat = query.message.chat

    try:
        member = await chat.get_member(user.id)
        if member.status not in ("administrator", "creator"):
            await query.answer("Sirf Owner ya Admin yeh button daba sakte hain!", show_alert=True)
            return
    except TelegramError:
        await query.answer("Permission check fail hui.", show_alert=True)
        return

    await query.answer()
    RAID_PROMPT_OPEN[chat.id] = False
    now = time.time()

    if query.data.startswith("raid_yes_"):
        RAID_LOCK_UNTIL[chat.id] = now + 300
        RAID_COOLDOWN_UNTIL[chat.id] = 0
        asyncio.create_task(repo.save_raid_state(chat.id, RAID_LOCK_UNTIL[chat.id], 0))
        await query.edit_message_text(
            f"🛡 *Raid Shield ON* ({user.first_name} ne approve kiya).\n"
            "Group agle *5 minute* ke liye locked hai (sirf admins message kar sakte hain).\n"
            "Pehle kholne ke liye: `/antispam unlock`",
            parse_mode="Markdown",
        )
    elif query.data.startswith("raid_no_"):
        RAID_LOCK_UNTIL[chat.id] = 0
        RAID_COOLDOWN_UNTIL[chat.id] = now + RAID_COOLDOWN_SECS
        JOIN_TRACKER[chat.id].clear()
        asyncio.create_task(repo.save_raid_state(chat.id, 0, RAID_COOLDOWN_UNTIL[chat.id]))
        await query.edit_message_text(
            f"Ignored by *{user.first_name}*.\n"
            "Load kam rakhne ke liye agle *5 minute* tak join-scanning band rahegi.",
            parse_mode="Markdown",
        )


async def watchlist_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    admin_user = query.from_user
    chat = query.message.chat

    try:
        member = await chat.get_member(admin_user.id)
        if member.status not in ("administrator", "creator"):
            await query.answer("Sirf Owner ya Admin yeh action le sakte hain!", show_alert=True)
            return
    except TelegramError:
        await query.answer("Permission check fail hui.", show_alert=True)
        return

    await query.answer()
    parts = query.data.split("_")
    action = parts[1]
    target_id = int(parts[2])
    key = (chat.id, target_id)

    WATCHLIST_PROMPT_OPEN[key] = False
    cooldown_until = time.time() + WATCHLIST_COOLDOWN_SECS
    WATCHLIST_COOLDOWN[key] = cooldown_until
    asyncio.create_task(repo.save_user_trust(chat.id, target_id, USER_TRUST[key], cooldown_until))

    if action == "mute":
        try:
            await chat.restrict_member(
                target_id,
                ChatPermissions(can_send_messages=False),
                until_date=timedelta(minutes=30),
            )
            await query.edit_message_text(
                f"🔇 User `{target_id}` ko *{admin_user.first_name}* ne 30 min ke liye mute kar diya.",
                parse_mode="Markdown",
            )
        except TelegramError as e:
            await query.edit_message_text(f"Mute nahi ho paya: {e.message}")
    elif action == "ign":
        await query.edit_message_text(
            f"✅ Ignored by *{admin_user.first_name}* (agle 10 min is user ka alert nahi aayega).",
            parse_mode="Markdown",
        )


async def antispam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update):
        return

    global SCAM_KEYWORDS, KW_PATTERN
    chat_id = update.effective_chat.id

    if not context.args:
        now = time.time()
        status = "ON" if is_enabled(chat_id) else "OFF"
        if now < RAID_LOCK_UNTIL.get(chat_id, 0):
            raid_active = "LOCKED 🚨"
        elif now < RAID_COOLDOWN_UNTIL.get(chat_id, 0):
            raid_active = "Paused (Cooldown)"
        else:
            raid_active = "Standby"

        await update.message.reply_text(
            f"🛡 *Anti-Spam (Phase 2 — DB Synced):* `{status}`\n"
            f"• *Raid Shield:* `{raid_active}`\n"
            f"• *Keywords Loaded:* `{len(SCAM_KEYWORDS)}`\n"
            f"• *Learned Patterns:* `{len(LEARNED_SPAM_SETS)}`\n"
            f"• *Whitelisted Items:* `{len(WHITELIST[chat_id])}`\n"
            "Commands: `/antispam on` | `off` | `reload` | `unlock` | `/allow <word>` | `/reportspam`",
            parse_mode="Markdown",
        )
        return

    arg = context.args[0].lower()
    if arg == "on":
        ANTISPAM_ENABLED[chat_id] = True
        asyncio.create_task(repo.save_group_setting(chat_id, True))
        await update.message.reply_text("🛡 Anti-Spam *ON* (DB mein saved).", parse_mode="Markdown")
    elif arg == "off":
        ANTISPAM_ENABLED[chat_id] = False
        asyncio.create_task(repo.save_group_setting(chat_id, False))
        await update.message.reply_text("Anti-Spam *OFF* (DB mein saved).", parse_mode="Markdown")
    elif arg == "unlock":
        RAID_LOCK_UNTIL[chat_id] = 0
        asyncio.create_task(repo.save_raid_state(chat_id, 0, RAID_COOLDOWN_UNTIL.get(chat_id, 0)))
        await update.message.reply_text("Raid Shield *unlock* kar diya gaya.", parse_mode="Markdown")
    elif arg == "reload":
        local_kws = set(load_spam_keywords())
        mongo_kws = set(await repo.fetch_mongo_keywords())
        SCAM_KEYWORDS = sorted(local_kws | mongo_kws)
        KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)
        await update.message.reply_text(
            f"🔄 Keywords reloaded from Local + MongoDB (`{len(SCAM_KEYWORDS)}` words).",
            parse_mode="Markdown",
        )
    else:
        await update.message.reply_text(
            "Use: `/antispam on`, `off`, `unlock`, ya `reload`", parse_mode="Markdown"
        )


async def allow_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update):
        return
    chat_id = update.effective_chat.id
    if not context.args:
        wl = WHITELIST[chat_id]
        text = ", ".join(f"`{w}`" for w in sorted(wl)) if wl else "Khali hai"
        await update.message.reply_text(
            f"Whitelist: {text}\nAdd karne ke liye: `/allow youtube.com`",
            parse_mode="Markdown",
        )
        return

    item = " ".join(context.args).strip().lower()
    WHITELIST[chat_id].add(item)
    asyncio.create_task(repo.save_whitelist(chat_id, sorted(WHITELIST[chat_id])))
    await update.message.reply_text(
        f"`{item}` ko whitelist mein add kar diya gaya (DB synced).", parse_mode="Markdown"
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

    words = extract_words(text[:500])
    if words:
        LEARNED_SPAM_SETS.append(words)
        asyncio.create_task(repo.save_learned_pattern(words))

    clean = normalize_text(text[:500])
    phrase = clean[:60].strip() if len(clean) <= 60 else " ".join(sorted(words)[:4])
    saved = save_new_spam_phrase(phrase)

    if target_user:
        key = (chat_id, target_user.id)
        USER_TRUST[key] -= 5
        asyncio.create_task(repo.save_user_trust(chat_id, target_user.id, USER_TRUST[key]))

    try:
        await target_msg.delete()
    except TelegramError:
        pass

    status = "aur MongoDB + `spam_words.txt` mein save kar liya!" if saved else "(pattern MongoDB mein update ho gaya!)"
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

    admin_ids, _ = await get_cached_admins(chat)
    if user.id in admin_ids:
        return

    now = time.time()

    if now < RAID_LOCK_UNTIL.get(chat.id, 0):
        try:
            await msg.delete()
        except TelegramError:
            pass
        return

    text = (msg.text or msg.caption or "").strip()
    key = (chat.id, user.id)

    if len(FLOOD_TRACKER) > MAX_TRACKER_SIZE:
        FLOOD_TRACKER.clear()
    if len(DUP_TRACKER) > MAX_TRACKER_SIZE:
        DUP_TRACKER.clear()

    # 1. Flood Check
    history = FLOOD_TRACKER[key]
    history.append(now)
    if len(history) >= FLOOD_LIMIT and (now - history[0]) <= FLOOD_WINDOW:
        history.clear()
        await apply_penalty(chat, user, msg, key, 3, "flooding")
        return

    if not text:
        return

    sample_text = text[:500]
    clean_text = normalize_text(sample_text)
    compact_text = re.sub(r"\s+", "", clean_text)

    wl = WHITELIST.get(chat.id)
    if wl and any(w in clean_text for w in wl):
        USER_TRUST[key] += 1
        return

    # 2. Hidden Link / Entity Link Check
    if has_hidden_link(msg) or LINK_PATTERN.search(clean_text) or LINK_PATTERN.search(compact_text):
        await apply_penalty(chat, user, msg, key, 2, "unauthorized/hidden link")
        return

    # 3. Duplicate Message Check
    dup = DUP_TRACKER.get(key)
    if dup and dup["text"] == clean_text:
        dup["count"] += 1
        if dup["count"] >= DUP_LIMIT:
            await apply_penalty(chat, user, msg, key, 2, "duplicate spam")
            return
    else:
        DUP_TRACKER[key] = {"text": clean_text, "count": 1}

    # 4. Caps-Lock & Emoji Bomb Check
    if is_caps_spam(sample_text):
        await apply_penalty(chat, user, msg, key, 1, "excessive CAPS spam")
        return

    if is_emoji_bomb(sample_text):
        await apply_penalty(chat, user, msg, key, 1, "emoji bomb spam")
        return

    # 5. Pre-compiled Regex Scam Keywords Check
    if KW_PATTERN and KW_PATTERN.search(clean_text):
        words = extract_words(clean_text)
        LEARNED_SPAM_SETS.append(words)
        asyncio.create_task(repo.save_learned_pattern(words))
        await apply_penalty(chat, user, msg, key, 3, "suspected spam keyword")
        return

    # 6. Self-Learning Similarity Check
    if is_similar_to_learned_spam(clean_text):
        await apply_penalty(chat, user, msg, key, 2, "matched learned spam pattern")
        return

    if USER_TRUST[key] <= WATCHLIST_THRESHOLD:
        await notify_admins_watchlist(chat, user, "Watchlist user sent a message")
        return

    USER_TRUST[key] += 1


def register_handlers(app: Application):
    app.add_handler(CommandHandler("antispam", antispam_cmd))
    app.add_handler(CommandHandler("allow", allow_cmd))
    app.add_handler(CommandHandler("reportspam", reportspam_cmd))
    app.add_handler(CommandHandler("trust", trust_cmd))
    app.add_handler(CallbackQueryHandler(raid_permission_callback, pattern="^raid_"))
    app.add_handler(CallbackQueryHandler(watchlist_callback, pattern="^wl_"))
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & filters.StatusUpdate.NEW_CHAT_MEMBERS,
            raid_watcher,
        ),
        group=2,
    )
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & (filters.ALL & ~filters.COMMAND),
            spam_watcher,
        ),
        group=2,
    )
