import asyncio
import logging
import os
import re
import unicodedata
from collections import deque
from urllib.parse import urlparse
from vexena.db import repo

logger = logging.getLogger(__name__)

_URL_TRAIL = ".,;:!?)]'\""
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
_PLAIN_WORD_RE = re.compile(r"^[a-z0-9 ]+$")
_WORD_4_RE = re.compile(r"[a-zA-Z0-9]{4,}")
_ASCII_WORD_4_RE = re.compile(r"[a-z0-9]{4,}")

SPAM_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "spam_words.txt"
)

LEARNED_SPAM_SETS: deque[set[str]] = deque(maxlen=100)
SCAM_KEYWORDS: list[str] = []
KW_PATTERN: re.Pattern | None = None

_LITERAL_KEYWORDS: tuple[str, ...] = ()
_REGEX_PATTERN: re.Pattern | None = None
_BG_TASKS: set[asyncio.Task] = set()


def _track_task(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _BG_TASKS.add(task)

    def _done(t: asyncio.Task):
        _BG_TASKS.discard(t)
        if not t.cancelled():
            exc = t.exception()
            if exc:
                logger.warning("filters bg task error: %s", exc)

    task.add_done_callback(_done)
    return task


def compile_kw_pattern(keywords: list[str]) -> re.Pattern | None:
    """Backward-compatible compiled pattern + fast literal/regex split rebuild."""
    global _LITERAL_KEYWORDS, _REGEX_PATTERN
    cleaned = sorted({k.strip().lower() for k in keywords if k and k.strip()}, key=len, reverse=True)
    if not cleaned:
        _LITERAL_KEYWORDS = ()
        _REGEX_PATTERN = None
        return None

    literals: list[str] = []
    regex_parts: list[str] = []
    for kw in cleaned:
        if _PLAIN_WORD_RE.match(kw):
            literals.append(kw)
        else:
            regex_parts.append(re.escape(kw))

    _LITERAL_KEYWORDS = tuple(literals)
    _REGEX_PATTERN = re.compile("|".join(regex_parts), re.IGNORECASE) if regex_parts else None

    escaped = [re.escape(k) for k in cleaned]
    return re.compile("|".join(escaped), re.IGNORECASE)


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()


def normalize_dup_text(text: str) -> str:
    """Unicode-safe duplicate key (Hindi/emoji messages ko empty string nahi banata)."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).lower()).strip()


def _match_in_haystack(haystack: str) -> str | None:
    if not haystack:
        return None
    for lit in _LITERAL_KEYWORDS:
        if lit in haystack:
            return lit
    if _REGEX_PATTERN:
        m = _REGEX_PATTERN.search(haystack)
        if m:
            return m.group(0)
    return None


def match_spam_keyword(text: str) -> str | None:
    """Normalized ASCII + raw Unicode/Hindi par fast keyword check karta hai."""
    if not text or (not KW_PATTERN and not _LITERAL_KEYWORDS and not _REGEX_PATTERN):
        return None
    lower_text = text.lower()
    clean_text = normalize_text(text)
    hit = _match_in_haystack(clean_text)
    if not hit and lower_text != clean_text:
        hit = _match_in_haystack(lower_text)
    return hit


def load_spam_keywords() -> list[str]:
    if not os.path.exists(SPAM_FILE):
        return []
    with open(SPAM_FILE, "r", encoding="utf-8") as f:
        return [line.strip().lower() for line in f if line.strip() and not line.strip().startswith("#")]


async def reload_keywords() -> int:
    global SCAM_KEYWORDS, KW_PATTERN
    merged = sorted(set(load_spam_keywords()) | set(await repo.fetch_mongo_keywords()))
    SCAM_KEYWORDS[:] = merged
    KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)
    return len(SCAM_KEYWORDS)


def save_new_spam_phrase(phrase: str) -> bool:
    """RAM + MongoDB update karta hai; file write failure par bhi learn rukta nahi."""
    global KW_PATTERN
    cleaned = phrase.strip().lower()
    if not cleaned or cleaned in SCAM_KEYWORDS:
        return False

    SCAM_KEYWORDS.append(cleaned)
    SCAM_KEYWORDS.sort()
    KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)
    _track_task(repo.save_mongo_keyword(cleaned))

    try:
        with open(SPAM_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n{cleaned}")
    except OSError:
        pass
    return True


async def remove_spam_phrase(phrase: str) -> tuple[bool, bool, bool]:
    """RAM, spam_words.txt aur MongoDB se keyword hatata hai."""
    global KW_PATTERN
    target = phrase.strip().lower()
    if not target:
        return False, False, False

    before_len = len(SCAM_KEYWORDS)
    kept_kw = [k for k in SCAM_KEYWORDS if k != target]
    ram_removed = len(kept_kw) < before_len
    if ram_removed:
        SCAM_KEYWORDS[:] = kept_kw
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
    return {w for w in _WORD_4_RE.findall(normalize_text(text)) if w not in STOPWORDS}


def is_similar_to_learned_spam(clean_text: str) -> bool:
    words = set(_ASCII_WORD_4_RE.findall(clean_text)) - STOPWORDS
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
            item.strip().lower()
            .removeprefix("http://").removeprefix("https://").removeprefix("www.").strip("/")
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
    return bool(LINK_PATTERN.search(re.sub(r"\s+", "", rem)))


def is_caps_spam(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 15 and (sum(1 for c in letters if c.isupper()) / len(letters)) >= 0.75


def is_emoji_bomb(text: str) -> bool:
    return len(EMOJI_PATTERN.findall(text)) >= 10


SCAM_KEYWORDS[:] = sorted(set(load_spam_keywords()))
KW_PATTERN = compile_kw_pattern(SCAM_KEYWORDS)
