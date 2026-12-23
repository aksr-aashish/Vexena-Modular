import asyncio
import os
import re
import time
import unicodedata
from collections import defaultdict, deque
from datetime import timedelta
from html import escape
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
from vexena.utils.helpers import is_group_admin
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


async def load_db_cache():
    """Bot startup par PostgreSQL + MongoDB se sara data RAM cache mein load karta hai."""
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

        SCAM_KEYWORDS = sorted(set(load_spam_keywords()) | set(await repo.fetch_mongo_keywords()))
        KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)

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


async def raid_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or not msg.new_chat_members or not is_enabled(chat.id):
        return

    now = time.time()
    for member in msg.new_chat_members:
        if not member.is_bot and USER_TRUST.get((chat.id, member.id), 0) <= WATCHLIST_THRESHOLD:
            await notify_admins_watchlist(context.bot, chat, member, "Watchlist user rejoined group")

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
        asyncio.create_task(
            send_log(
                context.bot,
                chat,
                SYSTEM_ACTOR,
                "raid_alert",
                None,
                f"{RAID_JOIN_LIMIT}+ joins in {int(RAID_WINDOW)}s — awaiting admin decision",
            )
        )
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Haan, Lock Karo (5m)", callback_data=f"raid_yes_{chat.id}"),
            InlineKeyboardButton("❌ Nahi, Ignore Karo", callback_data=f"raid_no_{chat.id}"),
        ]])
        try:
            await chat.send_message(
                "🚨 <b>Possible Raid Detected!</b>\n"
                "10 second mein <b>5+ naye users</b> join hue hain.\n\n"
                "Owner / Admin batao: Kya <b>Raid Shield (5 min lockdown)</b> enable karein?",
                parse_mode="HTML",
                reply_markup=keyboard,
            )
        except TelegramError:
            RAID_PROMPT_OPEN[chat.id] = False


async def raid_permission_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.message or not query.data:
        return
    user, chat = query.from_user, query.message.chat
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
    safe_name = escape(user.first_name or "Admin")

    if query.data.startswith("raid_yes_"):
        RAID_LOCK_UNTIL[chat.id] = now + 300
        RAID_COOLDOWN_UNTIL[chat.id] = 0
        asyncio.create_task(repo.save_raid_state(chat.id, RAID_LOCK_UNTIL[chat.id], 0))
        asyncio.create_task(repo.log_action(chat.id, user.id, None, "raid_lock", "Enabled 5m"))
        asyncio.create_task(send_log(context.bot, chat, user, "raid_lock", None, "Raid Shield enabled (5m)"))
        await query.edit_message_text(
            f"🛡 <b>Raid Shield ON</b> ({safe_name} ne approve kiya).\n"
            "Group agle <b>5 minute</b> ke liye locked hai (sirf admins message kar sakte hain).\n"
            "Pehle kholne ke liye: <code>/antispam unlock</code>",
            parse_mode="HTML",
        )
    elif query.data.startswith("raid_no_"):
        RAID_LOCK_UNTIL[chat.id] = 0
        RAID_COOLDOWN_UNTIL[chat.id] = now + RAID_COOLDOWN_SECS
        JOIN_TRACKER[chat.id].clear()
        asyncio.create_task(repo.save_raid_state(chat.id, 0, RAID_COOLDOWN_UNTIL[chat.id]))
        asyncio.create_task(repo.log_action(chat.id, user.id, None, "raid_ignore", "Cooldown 5m"))
        asyncio.create_task(send_log(context.bot, chat, user, "raid_ignore", None, "Ignored (5m cooldown)"))
        await query.edit_message_text(
            f"Ignored by <b>{safe_name}</b>.\n"
            "Load kam rakhne ke liye agle <b>5 minute</b> tak join-scanning band rahegi.",
            parse_mode="HTML",
        )


async def watchlist_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.message or not query.data:
        return
    admin_user, chat = query.from_user, query.message.chat
    try:
        member = await chat.get_member(admin_user.id)
        if member.status not in ("administrator", "creator"):
            await query.answer("Sirf Owner ya Admin yeh action le sakte hain!", show_alert=True)
            return
    except TelegramError:
        await query.answer("Permission check fail hui.", show_alert=True)
        return

    parts = query.data.split("_")
    if len(parts) != 3 or not (parts[2].isascii() and parts[2].isdigit()):
        await query.answer("Invalid action.", show_alert=True)
        return

    await query.answer()
    action, target_id = parts[1], int(parts[2])
    key = (chat.id, target_id)
    WATCHLIST_PROMPT_OPEN[key] = False
    cooldown_until = time.time() + WATCHLIST_COOLDOWN_SECS
    WATCHLIST_COOLDOWN[key] = cooldown_until
    asyncio.create_task(repo.save_user_trust(chat.id, target_id, USER_TRUST[key], cooldown_until))
    safe_admin = escape(admin_user.first_name or "Admin")

    if action == "mute":
        try:
            await chat.restrict_member(
                target_id, ChatPermissions(can_send_messages=False), until_date=timedelta(minutes=30)
            )
            asyncio.create_task(repo.log_action(chat.id, admin_user.id, target_id, "mute", "Watchlist mute 30m"))
            asyncio.create_task(send_log(context.bot, chat, admin_user, "mute", target_id, "Watchlist mute (30m)"))
            await query.edit_message_text(
                f"🔇 User <code>{target_id}</code> ko <b>{safe_admin}</b> ne 30 min ke liye mute kar diya.",
                parse_mode="HTML",
            )
        except TelegramError as e:
            await query.edit_message_text(f"Mute nahi ho paya: {escape(e.message)}", parse_mode="HTML")
    elif action == "ign":
        asyncio.create_task(
            send_log(context.bot, chat, admin_user, "watchlist_ignore", target_id, "Ignored (10m alert cooldown)")
        )
        await query.edit_message_text(
            f"✅ Ignored by <b>{safe_admin}</b> (agle 10 min is user ka alert nahi aayega).",
            parse_mode="HTML",
        )


async def antispam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    global SCAM_KEYWORDS, KW_PATTERN
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    if not context.args:
        now = time.time()
        status = "ON" if is_enabled(chat.id) else "OFF"
        if now < RAID_LOCK_UNTIL.get(chat.id, 0):
            raid_active = "LOCKED 🚨"
        elif now < RAID_COOLDOWN_UNTIL.get(chat.id, 0):
            raid_active = "Paused (Cooldown)"
        else:
            raid_active = "Standby"
        await msg.reply_text(
            f"🛡 <b>Anti-Spam (DB Synced):</b> <code>{status}</code>\n"
            f"• <b>Raid Shield:</b> <code>{raid_active}</code>\n"
            f"• <b>Keywords Loaded:</b> <code>{len(SCAM_KEYWORDS)}</code>\n"
            f"• <b>Learned Patterns:</b> <code>{len(LEARNED_SPAM_SETS)}</code>\n"
            f"• <b>Whitelisted Items:</b> <code>{len(WHITELIST[chat.id])}</code>\n"
            "Commands: <code>/antispam on</code> | <code>off</code> | <code>reload</code> | "
            "<code>unlock</code> | <code>/allow &lt;word&gt;</code> | <code>/reportspam</code>",
            parse_mode="HTML",
        )
        return

    arg = context.args[0].lower()
    if arg == "on":
        ANTISPAM_ENABLED[chat.id] = True
        asyncio.create_task(repo.save_group_setting(chat.id, True))
        asyncio.create_task(send_log(context.bot, chat, admin, "antispam_on", None, "Anti-Spam enabled"))
        await msg.reply_text("🛡 Anti-Spam <b>ON</b> (DB mein saved).", parse_mode="HTML")
    elif arg == "off":
        ANTISPAM_ENABLED[chat.id] = False
        asyncio.create_task(repo.save_group_setting(chat.id, False))
        asyncio.create_task(send_log(context.bot, chat, admin, "antispam_off", None, "Anti-Spam disabled"))
        await msg.reply_text("Anti-Spam <b>OFF</b> (DB mein saved).", parse_mode="HTML")
    elif arg == "unlock":
        RAID_LOCK_UNTIL[chat.id] = 0
        asyncio.create_task(repo.save_raid_state(chat.id, 0, RAID_COOLDOWN_UNTIL.get(chat.id, 0)))
        asyncio.create_task(send_log(context.bot, chat, admin, "raid_unlock", None, "Raid Shield unlocked early"))
        await msg.reply_text("Raid Shield <b>unlock</b> kar diya gaya.", parse_mode="HTML")
    elif arg == "reload":
        SCAM_KEYWORDS = sorted(set(load_spam_keywords()) | set(await repo.fetch_mongo_keywords()))
        KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)
        await msg.reply_text(
            f"🔄 Keywords reloaded from Local + MongoDB (<code>{len(SCAM_KEYWORDS)}</code> words).",
            parse_mode="HTML",
        )
    else:
        await msg.reply_text(
            "Use: <code>/antispam on</code>, <code>off</code>, <code>unlock</code>, ya <code>reload</code>",
            parse_mode="HTML",
        )


async def allow_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    if not context.args:
        wl = WHITELIST[chat.id]
        text = ", ".join(f"<code>{escape(w)}</code>" for w in sorted(wl)) if wl else "Khali hai"
        await msg.reply_text(
            f"Whitelist: {text}\nAdd karne ke liye: <code>/allow youtube.com</code>",
            parse_mode="HTML",
        )
        return

    item = " ".join(context.args).strip().lower()
    WHITELIST[chat.id].add(item)
    asyncio.create_task(repo.save_whitelist(chat.id, sorted(WHITELIST[chat.id])))
    asyncio.create_task(send_log(context.bot, chat, admin, "whitelist_add", None, f"Allowed: {item}"))
    await msg.reply_text(
        f"<code>{escape(item)}</code> ko whitelist mein add kar diya gaya (DB synced).",
        parse_mode="HTML",
    )


async def reportspam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    if not msg.reply_to_message:
        await msg.reply_text(
            "Kisi spam message par reply karke <code>/reportspam</code> likho.",
            parse_mode="HTML",
        )
        return

    target_msg = msg.reply_to_message
    if target_msg.sender_chat and target_msg.sender_chat.id == chat.id:
        await msg.reply_text("⚠️ Anonymous Admin ke message ko spam report nahi kar sakte.")
        return

    text = (target_msg.text or target_msg.caption or "").strip()
    if not text:
        await msg.reply_text("Is message mein text nahi hai jo seekh sakoon.")
        return

    words = extract_words(text[:500])
    if words:
        LEARNED_SPAM_SETS.append(words)
        asyncio.create_task(repo.save_learned_pattern(words))

    clean = normalize_text(text[:500])
    phrase = clean[:60].strip() if len(clean) <= 60 else " ".join(sorted(words)[:4])
    saved = save_new_spam_phrase(phrase)

    target_user = target_msg.from_user
    log_target = None
    if target_user and not target_user.is_bot and target_user.id != ANON_ADMIN_ID and not target_msg.sender_chat:
        key = (chat.id, target_user.id)
        USER_TRUST[key] -= 5
        asyncio.create_task(repo.save_user_trust(chat.id, target_user.id, USER_TRUST[key]))
        log_target = target_user

    admin_id = admin.id if admin else 0
    asyncio.create_task(repo.log_action(chat.id, admin_id, log_target.id if log_target else None, "reportspam", phrase))
    asyncio.create_task(send_log(context.bot, chat, admin, "reportspam", log_target, f"Learned: {phrase}"))

    try:
        await target_msg.delete()
    except TelegramError:
        pass

    status = "aur MongoDB + <code>spam_words.txt</code> mein save kar liya!" if saved else "(pattern MongoDB mein update ho gaya!)"
    await msg.reply_text(f"🧠 <b>Learned New Spam!</b> Message delete kar diya {status}", parse_mode="HTML")


async def trust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat, msg = update.effective_chat, update.effective_message
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    if msg.reply_to_message:
        if msg.reply_to_message.sender_chat:
            await msg.reply_text("⚠️ Channel ya Anonymous Admin ka trust score nahi hota.")
            return
        target = msg.reply_to_message.from_user
    else:
        target = update.effective_user

    if not target:
        return
    score = USER_TRUST[(chat.id, target.id)]
    badge = "🟢 Trusted" if score >= 20 else ("🟡 Neutral" if score >= 0 else "🔴 Watchlist")
    await msg.reply_text(
        f"<b>{escape(target.first_name or 'User')} ka Trust Score:</b> <code>{score}</code> ({badge})",
        parse_mode="HTML",
    )


async def spam_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if not msg or not user or not chat or chat.type == "private" or not is_enabled(chat.id):
        return

    # Anonymous Admin & linked channel auto-forwards bypass
    if msg.sender_chat and (msg.sender_chat.id == chat.id or getattr(msg, "is_automatic_forward", False)):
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

    history = FLOOD_TRACKER[key]
    history.append(now)
    if len(history) >= FLOOD_LIMIT and (now - history[0]) <= FLOOD_WINDOW:
        history.clear()
        await apply_penalty(context.bot, chat, user, msg, key, 3, "flooding")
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

    if has_hidden_link(msg) or LINK_PATTERN.search(clean_text) or LINK_PATTERN.search(compact_text):
        await apply_penalty(context.bot, chat, user, msg, key, 2, "unauthorized/hidden link")
        return

    dup = DUP_TRACKER.get(key)
    if dup and dup["text"] == clean_text:
        dup["count"] += 1
        if dup["count"] >= DUP_LIMIT:
            await apply_penalty(context.bot, chat, user, msg, key, 2, "duplicate spam")
            return
    else:
        DUP_TRACKER[key] = {"text": clean_text, "count": 1}

    if is_caps_spam(sample_text):
        await apply_penalty(context.bot, chat, user, msg, key, 1, "excessive CAPS spam")
        return

    if is_emoji_bomb(sample_text):
        await apply_penalty(context.bot, chat, user, msg, key, 1, "emoji bomb spam")
        return

    if KW_PATTERN and KW_PATTERN.search(clean_text):
        words = extract_words(clean_text)
        LEARNED_SPAM_SETS.append(words)
        asyncio.create_task(repo.save_learned_pattern(words))
        await apply_penalty(context.bot, chat, user, msg, key, 3, "suspected spam keyword")
        return

    if is_similar_to_learned_spam(clean_text):
        await apply_penalty(context.bot, chat, user, msg, key, 2, "matched learned spam pattern")
        return

    if USER_TRUST[key] <= WATCHLIST_THRESHOLD:
        await notify_admins_watchlist(context.bot, chat, user, "Watchlist user sent a message")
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
        MessageHandler(filters.ChatType.GROUPS & filters.StatusUpdate.NEW_CHAT_MEMBERS, raid_watcher),
        group=2,
    )
    app.add_handler(
        MessageHandler(filters.ChatType.GROUPS & (filters.ALL & ~filters.COMMAND), spam_watcher),
        group=2,
    )
