import asyncio
import os
import re
import time
import unicodedata
from collections import defaultdict, deque
from html import escape
from urllib.parse import urlparse
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.utils.helpers import ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID

SYSTEM_ACTOR = "AntiSpam System"
_URL_TRAIL = ".,;:!?)]'\""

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
TRUST_DIRTY_COUNT: dict[tuple[int, int], int] = defaultdict(int)
TRUST_SYNC_EVERY = 5
WATCHLIST_THRESHOLD = -6
WATCHLIST_COOLDOWN: dict[tuple[int, int], float] = {}
WATCHLIST_PROMPT_OPEN: dict[tuple[int, int], bool] = {}
WATCHLIST_COOLDOWN_SECS = 600

# Admin Cache (5 min): {chat_id: (ts, all_admin_ids_incl_bots, [(uid, name), ...])}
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


def normalize_dup_text(text: str) -> str:
    """Unicode-safe duplicate key (Hindi/emoji messages ko empty string nahi banata)."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).lower()).strip()


def get_trust_badge(score: int) -> str:
    if score <= WATCHLIST_THRESHOLD:
        return "Watchlist"
    if score < 0:
        return "Low Trust"
    if score >= 20:
        return "Trusted"
    return "Neutral"


def clear_trust_dirty(key: tuple[int, int]):
    TRUST_DIRTY_COUNT.pop(key, None)


def increment_trust(chat_id: int, user_id: int, amount: int = 1) -> int:
    """Clean chat +1 badhata hai aur har TRUST_SYNC_EVERY (5) points par PostgreSQL mein sync karta hai."""
    key = (chat_id, user_id)
    USER_TRUST[key] += amount
    score = USER_TRUST[key]
    TRUST_DIRTY_COUNT[key] += amount
    if TRUST_DIRTY_COUNT[key] >= TRUST_SYNC_EVERY:
        TRUST_DIRTY_COUNT.pop(key, None)
        asyncio.create_task(repo.save_user_trust(chat_id, user_id, score))
    return score


async def flush_dirty_trust():
    """Graceful shutdown par RAM mein bache hue unsynced trust scores DB mein save karta hai."""
    pending = list(TRUST_DIRTY_COUNT.keys())
    TRUST_DIRTY_COUNT.clear()
    saved = 0
    for key in pending:
        try:
            await repo.save_user_trust(key[0], key[1], USER_TRUST[key])
            saved += 1
        except Exception:
            pass
    if saved:
        print(f"✦ Flushed {saved} pending trust scores to DB.")


def load_spam_keywords() -> list[str]:
    if not os.path.exists(SPAM_FILE):
        return []
    with open(SPAM_FILE, "r", encoding="utf-8") as f:
        return [l.strip().lower() for l in f if l.strip() and not l.strip().startswith("#")]


def save_new_spam_phrase(phrase: str) -> bool:
    """RAM + MongoDB hamesha update karta hai; file write failure par bhi learn rukta nahi."""
    global KW_PATTERN
    phrase = phrase.strip().lower()
    if not phrase or phrase in SCAM_KEYWORDS:
        return False

    SCAM_KEYWORDS.append(phrase)
    SCAM_KEYWORDS.sort()
    KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)
    asyncio.create_task(repo.save_mongo_keyword(phrase))

    try:
        with open(SPAM_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n{phrase}")
    except OSError:
        pass
    return True


async def remove_spam_phrase(phrase: str) -> tuple[bool, bool, bool]:
    """RAM, spam_words.txt aur MongoDB se keyword hatata hai: (ram_removed, file_removed, mongo_removed)."""
    global SCAM_KEYWORDS, KW_PATTERN
    target = phrase.strip().lower()
    if not target:
        return False, False, False

    before_len = len(SCAM_KEYWORDS)
    SCAM_KEYWORDS = [k for k in SCAM_KEYWORDS if k != target]
    ram_removed = len(SCAM_KEYWORDS) < before_len
    if ram_removed:
        KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)

    file_removed = False
    if os.path.exists(SPAM_FILE):
        try:
            with open(SPAM_FILE, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()
            kept = []
            for raw in lines:
                stripped = raw.strip()
                if stripped and not stripped.startswith("#") and stripped.lower() == target:
                    file_removed = True
                    continue
                kept.append(raw)
            if file_removed:
                with open(SPAM_FILE, "w", encoding="utf-8") as f:
                    f.write("\n".join(kept) + ("\n" if kept else ""))
        except OSError:
            pass

    mongo_removed = await repo.delete_mongo_keyword(target)
    return ram_removed, file_removed, mongo_removed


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


def _extract_urls_from_entities(text: str | None, entities) -> list[str]:
    if not entities:
        return []
    urls: list[str] = []
    utf16 = (text or "").encode("utf-16-le")
    for ent in entities:
        if ent.type == "text_link" and ent.url:
            urls.append(ent.url)
        elif ent.type == "url" and text:
            start = ent.offset * 2
            end = (ent.offset + ent.length) * 2
            snippet = utf16[start:end].decode("utf-16-le", errors="ignore").strip()
            if snippet:
                urls.append(snippet)
    return urls


def _is_url_whitelisted(raw_url: str, wl: set[str]) -> bool:
    if not wl:
        return False
    cleaned = raw_url.strip().rstrip(_URL_TRAIL)
    try:
        parsed = urlparse(cleaned if "://" in cleaned else f"http://{cleaned}")
        host = (parsed.hostname or "").lower().removeprefix("www.")
    except ValueError:
        return False
    if not host:
        return False
    full = f"{host}{parsed.path}".lower().rstrip("/")
    for item in wl:
        clean_w = (
            item.strip()
            .lower()
            .removeprefix("http://")
            .removeprefix("https://")
            .removeprefix("www.")
            .strip("/")
        )
        if not clean_w:
            continue
        if "/" in clean_w:
            if full == clean_w or full.startswith(clean_w + "/"):
                return True
        elif host == clean_w or host.endswith("." + clean_w):
            return True
    return False


def has_unwhitelisted_link(msg, clean_text: str, wl: set[str] | None) -> bool:
    """Entities + plain text + spaced obfuscation check; spoofed whitelist links block hote hain."""
    allowed = wl or set()
    urls = (
        _extract_urls_from_entities(msg.text, msg.entities)
        + _extract_urls_from_entities(msg.caption, msg.caption_entities)
        + [m.rstrip(_URL_TRAIL) for m in LINK_PATTERN.findall(clean_text)]
    )
    unique_urls = list(dict.fromkeys(u for u in urls if u))

    for u in unique_urls:
        if not _is_url_whitelisted(u, allowed):
            return True

    rem = clean_text
    for u in unique_urls:
        rem = rem.replace(normalize_text(u), " ")
    if LINK_PATTERN.search(re.sub(r"\s+", "", rem)):
        return True
    return False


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
        admin_ids = {m.user.id for m in raw_admins}
        admins_list = [(m.user.id, m.user.first_name or "Admin") for m in raw_admins if not m.user.is_bot]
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
    badge = get_trust_badge(score)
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
            f"• <b>Trust Score:</b> <code>{score}</code> ({badge})\n"
            f"• <b>Trigger:</b> {escape(trigger)}\n\n"
            f"{mentions} — Ise 30 min ke liye mute karna hai ya ignore?",
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    except TelegramError:
        WATCHLIST_PROMPT_OPEN[key] = False


async def delete_channel_spam(bot, chat, msg, reason: str):
    """External channel se bheje gaye spam ko delete aur log karta hai (136817688 restrict nahi karta)."""
    ch = msg.sender_chat
    ch_label = f"{ch.title or ch.id} ({ch.id})" if ch else "External Channel"
    asyncio.create_task(repo.log_action(chat.id, 0, None, "antispam", f"{reason} (Channel: {ch_label})"))
    asyncio.create_task(send_log(bot, chat, SYSTEM_ACTOR, "antispam", None, f"{reason} (Channel: {ch_label})"))
    try:
        await msg.delete()
    except TelegramError:
        pass


async def apply_penalty(bot, chat, user, msg, key, penalty: int, reason: str):
    USER_TRUST[key] -= penalty
    score = USER_TRUST[key]
    clear_trust_dirty(key)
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
                f"🛡 {escape(user.first_name or 'User')}, {escape(reason)} — message delete kar diya gaya "
                f"(Trust: <code>{score}</code>).",
                parse_mode="HTML",
            )
        except TelegramError:
            pass


SCAM_KEYWORDS = load_spam_keywords()
KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)
