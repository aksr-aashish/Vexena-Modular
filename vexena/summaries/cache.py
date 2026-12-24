import time
from collections import defaultdict, deque

SUMMARY_CACHE_TTL = 600        # 10 minutes
BUFFER_MAX_PER_CHAT = 250      # Termux RAM-safe cap
DEFAULT_MSG_LIMIT = 80
MIN_MSG_LIMIT = 15
MAX_MSG_LIMIT = 200

CHAT_BUFFERS: dict[int, deque] = defaultdict(lambda: deque(maxlen=BUFFER_MAX_PER_CHAT))
SUMMARY_CACHE: dict[tuple[int, int, str], dict] = {}


def record_message(chat_id: int, sender: str, text: str, ts: float | None = None) -> None:
    cleaned = " ".join((text or "").split()).strip()
    if not cleaned:
        return
    CHAT_BUFFERS[chat_id].append({
        "ts": time.time() if ts is None else ts,
        "sender": (sender or "User")[:40],
        "text": cleaned[:400],
    })


def get_recent_messages(chat_id: int, limit: int = DEFAULT_MSG_LIMIT, max_age_secs: int = 86400) -> list[dict]:
    buf = CHAT_BUFFERS.get(chat_id)
    if not buf:
        return []
    cutoff = time.time() - max_age_secs
    return [m for m in buf if m["ts"] >= cutoff][-limit:]


def _fingerprint(messages: list[dict]) -> str:
    if not messages:
        return "empty"
    return f"{len(messages)}:{int(messages[0]['ts'])}:{int(messages[-1]['ts'])}:{hash(messages[-1]['text']) & 0xFFFF}"


def get_cached_summary(chat_id: int, messages: list[dict], now: float | None = None) -> dict | None:
    key = (chat_id, len(messages), _fingerprint(messages))
    entry = SUMMARY_CACHE.get(key)
    if not entry:
        return None
    ts = time.time() if now is None else now
    if (ts - entry["ts"]) >= SUMMARY_CACHE_TTL:
        SUMMARY_CACHE.pop(key, None)
        return None
    return entry


def set_cached_summary(chat_id: int, messages: list[dict], summary_text: str, now: float | None = None) -> dict:
    key = (chat_id, len(messages), _fingerprint(messages))
    entry = {"ts": time.time() if now is None else now, "text": summary_text, "count": len(messages)}
    SUMMARY_CACHE[key] = entry
    return entry


def clear_chat_cache(chat_id: int) -> int:
    keys = [k for k in SUMMARY_CACHE if k[0] == chat_id]
    for k in keys:
        SUMMARY_CACHE.pop(k, None)
    return len(keys)
