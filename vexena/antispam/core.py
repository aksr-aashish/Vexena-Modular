import asyncio
import os
import re
import time
import unicodedata
from collections import defaultdict, deque
from html import escape
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from vexena.db import repo
from vexena.modules.logs import send_log

ANON_ADMIN_ID = 1087968824
SYSTEM_ACTOR = "AntiSpam System"

# In-memory Write-Through Cache (PostgreSQL + MongoDB se synced)
ANTISPAM_ENABLED: dict[int, bool] = {}
WHITELIST: dict[int, set[str]] = defaultdict(set)

# Flood & Duplicate trackers
FLOOD_TRACKER: dict[tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=6))
FLOOD_LIMIT, FLOOD_WINDOW = 5, 5.0
DUP_TRACKER: dict[tuple[int, int], dict] = {}
DUP_LIMIT, MAX_TRACKER_SIZE = 3, 2000

# Raid Shield
JOIN_TRACKER: dict[int, deque] = defaultdict(lambda: deque(maxlen=8))
RAID_JOIN_LIMIT, RAID_WINDOW, RAID_COOLDOWN_SECS = 5, 10.0, 300
RAID_LOCK_UNTIL: dict[int, float] = {}
RAID_COOLDOWN_UNTIL: dict[int, float] = {}
RAID_PROMPT_OPEN: dict[int, bool] = {}

# Self-Learning: User Trust & Smart Alert Cooldown
USER_TRUST: dict[tuple[int, int], int] = defaultdict(int)
WATCHLIST_THRESHOLD = -6
WATCHLIST_COOLDOWN: dict[tuple[int, int], float] = {}
WATCHLIST_PROMPT_OPEN: dict[tuple[int, int], bool] = {}
WATCHLIST_COOLDOWN_SECS = 600

# Admin Cache (5 min)
ADMIN_CACHE: dict[int, tuple[float, set[int], list[tuple[int, str]]]] = {}
ADMIN_CACHE_TTL = 300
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
EMOJI_PATTERN = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF]", flags=re.UNICODE)
SPAM_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "spam_words.txt"
)

SCAM_KEYWORDS: list[str] = []
KW_PATTERN: re.Pattern | None = None


def compile_kw_pattern(keywords: list[str]) -> re.Pattern | None:
    escaped = [re.escape(k) for k in keywords if k]
    return re.compile("|".join(escaped), re.IGNORECASE) if escaped else None


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()


def load_spam_keywords() -> list[str]:
    if not os.path.exists(SPAM_FILE):
        return []
    with open(SPAM_FILE, "r", encoding="utf-8") as f:
        return [l.strip().lower() for l in f if l.strip() and not l.strip().startswith("#")]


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
    return {w for w in re.findall(r"[a-zA-Z0-9]{4,}", normalize_text(text)) if w not in STOPWORDS}


def is_similar_to_learned_spam(clean_text: str) -> bool:
    words = set(re.findall(r"[a-zA-Z0-9]{4,}", clean_text)) - STOPWORDS
    if len(words) < 3:
        return False
    for spam_set in LEARNED_SPAM_SETS:
        if len(spam_set) >= 3 and len(words & spam_set) / min(len(words), len(spam_set)) >= 0.6:
            return True
    return False


def has_hidden_link(msg) -> bool:
    return any(e.type in ("url", "text_link") for e in (msg.entities or ()) + (msg.caption_entities or ()))


def is_caps_spam(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 15 and (sum(1 for c in letters if c.isupper()) / len(letters)) >= 0.75


def is_emoji_bomb(text: str) -> bool:
    return len(EMOJI_PATTERN.findall(text)) >= 10


def is_enabled(chat_id: int) -> bool:
    return ANTISPAM_ENABLED.get(chat_id, True)


async def reload_keywords() -> int:
    global SCAM_KEYWORDS, KW_PATTERN
    SCAM_KEYWORDS = sorted(set(load_spam_keywords()) | set(await repo.fetch_mongo_keywords()))
    KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)
    return len(SCAM_KEYWORDS)


async def load_db_cache():
    """Bot startup par PostgreSQL + MongoDB se sara data RAM cache mein load karta hai."""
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

        await reload_keywords()

        for p in reversed(await repo.fetch_learned_patterns(100)):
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
        admins_list = [(m.user.id, m.user.first_name or "Admin") for m in raw_admins if not m.user.is_bot]
        admin_ids = {uid for uid, _ in admins_list}
        ADMIN_CACHE[chat.id] = (now, admin_ids, admins_list)
        return admin_ids, admins_list
    except TelegramError:
        return set(), []


async def get_cached_admin_mentions(chat) -> str:
    _, admins = await get_cached_admins(chat)
    if not admins:
        return "Admins"
    return " ".join(f"<a href='tg://user?id={uid}'>{escape(name)}</a>" for uid, name in admins[:5])


async def notify_admins_watchlist(bot, chat, user, trigger: str):
    key = (chat.id, user.id)
    if time.time() < WATCHLIST_COOLDOWN.get(key, 0) or WATCHLIST_PROMPT_OPEN.get(key, False):
        return

    WATCHLIST_PROMPT_OPEN[key] = True
    score = USER_TRUST[key]
    mentions = await get_cached_admin_mentions(chat)
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔇 Mute (30m)", callback_data=f"wl_mute_{user.id}"),
        InlineKeyboardButton("✅ Ignore", callback_data=f"wl_ign_{user.id}"),
    ]])

    asyncio.create_task(
        send_log(bot, chat, SYSTEM_ACTOR, "watchlist_alert", user, f"{trigger} (Trust: {score})")
    )
    try:
        await chat.send_message(
            f"⚠️ <b>Potential Spammer Alert</b>\n"
            f"• <b>User:</b> {escape(user.first_name or 'User')} (<code>{user.id}</code>)\n"
            f"• <b>Trust Score:</b> <code>{score}</code> (Watchlist)\n"
            f"• <b>Trigger:</b> {escape(trigger)}\n\n"
            f"{mentions} — Ise mute karna hai ya ignore?",
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    except TelegramError:
        WATCHLIST_PROMPT_OPEN[key] = False


async def apply_penalty(bot, chat, user, msg, key, penalty: int, reason: str):
    USER_TRUST[key] -= penalty
    score = USER_TRUST[key]
    asyncio.create_task(repo.save_user_trust(key[0], key[1], score))
    asyncio.create_task(repo.log_action(chat.id, 0, user.id, "antispam", f"{reason} (trust: {score})"))
    asyncio.create_task(send_log(bot, chat, SYSTEM_ACTOR, "antispam", user, f"{reason} (Trust: {score})"))

    try:
        await msg.delete()
    except TelegramError:
        pass

    if score <= WATCHLIST_THRESHOLD:
        await notify_admins_watchlist(bot, chat, user, reason)
    else:
        try:
            await chat.send_message(
                f"🛡 {user.first_name or 'User'}, {reason} — message delete kar diya gaya."
            )
        except TelegramError:
            pass


SCAM_KEYWORDS = load_spam_keywords()
KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)
