import time
from collections import OrderedDict, defaultdict, deque
from vexena.db import repo
from vexena.antispam.filters import (
    STOPWORDS,
    LINK_PATTERN,
    EMOJI_PATTERN,
    SHORT_DUP_LEN,
    SHORT_DUP_LIMIT,
    MEDIUM_DUP_LIMIT,
    LONG_DUP_LIMIT,
    SPAM_FILE,
    LEARNED_SPAM_SETS,
    SCAM_KEYWORDS,
    KW_PATTERN,
    compile_kw_pattern,
    normalize_text,
    normalize_dup_text,
    match_severe_abuse,
    get_dup_limit,
    is_suspicious_for_ai,
    match_spam_keyword,
    load_spam_keywords,
    reload_keywords,
    save_new_spam_phrase,
    remove_spam_phrase,
    extract_words,
    is_similar_to_learned_spam,
    has_unwhitelisted_link,
    is_caps_spam,
    is_emoji_bomb,
)
from vexena.antispam.trust import (
    IST,
    TRUST_MIN,
    TRUST_MAX,
    WATCHLIST_THRESHOLD,
    RECOVERY_INTERVAL_SECS,
    PENALTY_RECOVERY_PAUSE_SECS,
    MAX_DAILY_PENALTY_PER_GROUP,
    WATCHLIST_COOLDOWN_SECS,
    IGNORE_OVERRIDE_SECS,
    GLOBAL_TRUST,
    TRUST_OVERRIDES,
    WATCHLIST_COOLDOWN,
    WATCHLIST_PROMPT_OPEN,
    _ist_date_str,
    clamp_trust,
    format_time_left,
    get_trust_badge,
    get_trust_badge_emoji,
    get_global_record,
    get_global_score,
    get_trust_override,
    get_effective_trust,
    set_global_score,
    set_temp_override,
    remove_temp_override,
    maybe_recover_global_trust,
    apply_capped_global_penalty,
    flush_dirty_trust,
)
from vexena.antispam.alerts import (
    SYSTEM_ACTOR,
    ADMIN_CACHE,
    ADMIN_CACHE_TTL,
    get_cached_admins,
    get_cached_admin_mentions,
    notify_admins_watchlist,
    notify_admins_matched_spam,
    delete_channel_spam,
    apply_penalty,
)

# Group settings & trackers
ANTISPAM_ENABLED: dict[int, bool] = {}
WHITELIST: dict[int, set[str]] = defaultdict(set)

# Smart flood trackers: stores (timestamp, message_id, dup_text, text_len)
FLOOD_TRACKER: dict[tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=25))
SAME_FLOOD_LIMIT, SAME_FLOOD_WINDOW = 5, 10.0     # Same msg 5+ times in 10s
LONG_FLOOD_LIMIT, LONG_FLOOD_WINDOW = 5, 5.0      # 5+ long msgs (>=40 chars) in 5s
LONG_MSG_MIN_CHARS = 40
BURST_FLOOD_LIMIT, BURST_FLOOD_WINDOW = 7, 4.0    # Any 7+ msgs in 4s (userbot burst)
FLOOD_STRIKE_UNTIL: dict[tuple[int, int], float] = {}
FLOOD_STRIKE_SECS = 10.0

DUP_TRACKER: dict[tuple[int, int], dict] = {}
DUP_LIMIT, MAX_TRACKER_SIZE = 3, 2000

# 24h severe abuse warning tracker: {(chat_id, user_id): expires_at_ts}
ABUSE_WARN_UNTIL: dict[tuple[int, int], float] = {}
ABUSE_WARN_WINDOW_SECS = 24 * 3600

# Anonymous admin identity warning tracker: {chat_id: expires_at_ts}
ANON_WARN_UNTIL: dict[int, float] = {}
ANON_WARN_WINDOW_SECS = 24 * 3600

JOIN_TRACKER: dict[int, deque] = defaultdict(lambda: deque(maxlen=8))
RAID_JOIN_LIMIT, RAID_WINDOW, RAID_COOLDOWN_SECS = 5, 10.0, 300
RAID_LOCK_UNTIL: dict[int, float] = {}
RAID_COOLDOWN_UNTIL: dict[int, float] = {}
RAID_PROMPT_OPEN: dict[int, bool] = {}

REPORT_USER_COOLDOWN: dict[int, float] = {}
REPORT_COOLDOWN_SECS = 60
MATCHED_REPORT_SEEN: OrderedDict[tuple[int, int], float] = OrderedDict()


def is_enabled(chat_id: int) -> bool:
    return ANTISPAM_ENABLED.get(chat_id, True)


async def load_db_cache():
    """Startup par PostgreSQL + MongoDB se saara AntiSpam cache load karta hai."""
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

        global_rows = await repo.fetch_all_global_trust()
        GLOBAL_TRUST.clear()
        for row in global_rows:
            GLOBAL_TRUST[row["user_id"]] = {
                "score": clamp_trust(row["trust_score"]),
                "last_recovery_at": float(row["last_recovery_at"] or 0),
                "recovery_paused_until": float(row["recovery_paused_until"] or 0),
            }

        override_rows = await repo.fetch_all_trust_overrides(now)
        TRUST_OVERRIDES.clear()
        for row in override_rows:
            TRUST_OVERRIDES[(row["chat_id"], row["user_id"])] = (
                clamp_trust(row["override_score"]),
                float(row["expires_at"]),
            )

        legacy_rows = await repo.fetch_all_trust()
        WATCHLIST_COOLDOWN.clear()
        for row in legacy_rows:
            if row["watchlist_cooldown_until"] and row["watchlist_cooldown_until"] > now:
                WATCHLIST_COOLDOWN[(row["chat_id"], row["user_id"])] = float(row["watchlist_cooldown_until"])

        await repo.cleanup_old_daily_penalties(_ist_date_str(now - (7 * 86400)))
        await reload_keywords()

        LEARNED_SPAM_SETS.clear()
        for p in reversed(await repo.fetch_learned_patterns(100)):
            LEARNED_SPAM_SETS.append(p)

        print(
            f"✦ AntiSpam Cache Loaded: {len(groups)} groups, "
            f"{len(GLOBAL_TRUST)} global trust, {len(TRUST_OVERRIDES)} temp overrides, "
            f"{len(SCAM_KEYWORDS)} keywords, {len(LEARNED_SPAM_SETS)} learned patterns."
        )
    except Exception as e:
        print(f"⚠️ AntiSpam DB Cache load skipped (using RAM): {e}")
