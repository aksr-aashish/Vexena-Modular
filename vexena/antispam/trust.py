import asyncio
import time
from datetime import datetime, timedelta, timezone
from vexena.db import repo

IST = timezone(timedelta(hours=5, minutes=30))

TRUST_MIN = -10
TRUST_MAX = 10
WATCHLIST_THRESHOLD = -6
RECOVERY_INTERVAL_SECS = 6 * 3600        # Har 6h mein max +1 clean message par
PENALTY_RECOVERY_PAUSE_SECS = 24 * 3600  # Spam penalty ke baad 24h recovery pause
MAX_DAILY_PENALTY_PER_GROUP = 3          # Ek group 1 din (IST) mein max -3 gira sakta hai
WATCHLIST_COOLDOWN_SECS = 600            # Repeat alert cooldown (10m)
IGNORE_OVERRIDE_SECS = 24 * 3600         # Watchlist Ignore -> sirf us group mein 24h temp 0

GLOBAL_TRUST: dict[int, dict] = {}
TRUST_OVERRIDES: dict[tuple[int, int], tuple[int, float]] = {}
WATCHLIST_COOLDOWN: dict[tuple[int, int], float] = {}
WATCHLIST_PROMPT_OPEN: dict[tuple[int, int], bool] = {}


def _ist_date_str(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), tz=IST).strftime("%Y-%m-%d")


def clamp_trust(score: int) -> int:
    return max(TRUST_MIN, min(TRUST_MAX, int(score)))


def format_time_left(seconds: float) -> str:
    secs = max(0, int(seconds))
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days:
        return f"{days}d {hours}h" if hours else f"{days}d"
    if hours:
        return f"{hours}h {mins}m" if mins else f"{hours}h"
    return f"{max(1, mins)}m"


def get_trust_badge(score: int) -> str:
    if score <= WATCHLIST_THRESHOLD:
        return "Watchlist"
    if score < 0:
        return "Low Trust"
    if score >= 6:
        return "Trusted"
    return "Neutral"


def get_trust_badge_emoji(score: int) -> str:
    label = get_trust_badge(score)
    if label == "Trusted":
        return "🟢 Trusted"
    if label == "Neutral":
        return "🟡 Neutral"
    if label == "Low Trust":
        return "🟠 Low Trust"
    return "🔴 Watchlist"


def get_global_record(user_id: int) -> dict:
    rec = GLOBAL_TRUST.get(user_id)
    if rec is None:
        rec = {"score": 0, "last_recovery_at": 0.0, "recovery_paused_until": 0.0}
        GLOBAL_TRUST[user_id] = rec
    return rec


def get_global_score(user_id: int) -> int:
    return get_global_record(user_id)["score"]


def get_trust_override(chat_id: int, user_id: int, now: float | None = None) -> tuple[int, float] | None:
    key = (chat_id, user_id)
    entry = TRUST_OVERRIDES.get(key)
    if not entry:
        return None
    now_ts = time.time() if now is None else now
    score, expires_at = entry
    if expires_at <= now_ts:
        TRUST_OVERRIDES.pop(key, None)
        asyncio.create_task(repo.delete_trust_override(chat_id, user_id))
        return None
    return score, expires_at


def get_effective_trust(chat_id: int, user_id: int, now: float | None = None) -> tuple[int, bool, float | None]:
    ovr = get_trust_override(chat_id, user_id, now)
    if ovr is not None:
        return ovr[0], True, ovr[1]
    return get_global_score(user_id), False, None


async def set_global_score(
    user_id: int,
    new_score: int,
    clear_pause: bool = False,
    pause_for_secs: float = 0.0,
) -> int:
    clamped = clamp_trust(new_score)
    rec = get_global_record(user_id)
    rec["score"] = clamped
    now = time.time()
    if clear_pause:
        rec["recovery_paused_until"] = 0.0
    elif pause_for_secs > 0:
        rec["recovery_paused_until"] = max(rec["recovery_paused_until"], now + pause_for_secs)
    await repo.save_global_trust(
        user_id, rec["score"], rec["last_recovery_at"], rec["recovery_paused_until"]
    )
    return clamped


async def set_temp_override(chat_id: int, user_id: int, score: int, duration_secs: float, set_by: int = 0) -> float:
    clamped = clamp_trust(score)
    expires_at = time.time() + duration_secs
    key = (chat_id, user_id)
    TRUST_OVERRIDES[key] = (clamped, expires_at)
    if clamped > WATCHLIST_THRESHOLD:
        WATCHLIST_PROMPT_OPEN[key] = False
        WATCHLIST_COOLDOWN[key] = 0.0
    await repo.save_trust_override(chat_id, user_id, clamped, expires_at, set_by)
    return expires_at


async def remove_temp_override(chat_id: int, user_id: int) -> bool:
    key = (chat_id, user_id)
    existed = key in TRUST_OVERRIDES
    TRUST_OVERRIDES.pop(key, None)
    await repo.delete_trust_override(chat_id, user_id)
    return existed


async def maybe_recover_global_trust(user_id: int, now: float | None = None) -> bool:
    rec = get_global_record(user_id)
    if rec["score"] >= TRUST_MAX:
        return False
    now_ts = time.time() if now is None else now
    if now_ts < rec["recovery_paused_until"]:
        return False
    if rec["last_recovery_at"] and (now_ts - rec["last_recovery_at"]) < RECOVERY_INTERVAL_SECS:
        return False

    rec["score"] = clamp_trust(rec["score"] + 1)
    rec["last_recovery_at"] = now_ts
    asyncio.create_task(
        repo.save_global_trust(
            user_id, rec["score"], rec["last_recovery_at"], rec["recovery_paused_until"]
        )
    )
    return True


async def apply_capped_global_penalty(chat_id: int, user_id: int, requested: int) -> tuple[int, int]:
    today = _ist_date_str()
    allowed = await repo.consume_daily_penalty_cap(
        chat_id, user_id, today, max(0, requested), MAX_DAILY_PENALTY_PER_GROUP
    )
    rec = get_global_record(user_id)
    now = time.time()
    rec["recovery_paused_until"] = max(rec["recovery_paused_until"], now + PENALTY_RECOVERY_PAUSE_SECS)
    if allowed > 0:
        rec["score"] = clamp_trust(rec["score"] - allowed)
    await repo.save_global_trust(
        user_id, rec["score"], rec["last_recovery_at"], rec["recovery_paused_until"]
    )
    return rec["score"], allowed


async def flush_dirty_trust():
    return None
