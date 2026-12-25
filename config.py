import os
import re
from pathlib import Path

# Local .env file auto-load (bina kisi extra library ke)
_ENV_PATH = Path(__file__).resolve().parent / ".env"
if _ENV_PATH.exists():
    for _line in _ENV_PATH.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

_INT_RE = re.compile(r"^-?\d+$")


def _get_int(key: str, default: int = 0) -> int:
    raw = os.getenv(key, "").strip()
    if not raw or not _INT_RE.match(raw):
        return default
    return int(raw)


def _get_int_list(key: str) -> list[int]:
    raw = os.getenv(key, "").strip()
    if not raw:
        return []
    out: list[int] = []
    for item in raw.split(","):
        token = item.strip()
        if token and _INT_RE.match(token):
            out.append(int(token))
    return out


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
POSTGRES_URL = os.getenv("POSTGRES_URL", "postgres://avnadmin:AVNS_rny804UXhX1Fs5bucTX@pg-42b0fff-workforaksr.l.aivencloud.com:24487/defaultdb?sslmode=require").strip()
MONGO_URI = os.getenv("MONGO_URI", "mongodb+srv://aashish:aashish@jdmv.yrs1w.mongodb.net/?retryWrites=true&w=majority").strip()

BOT_OWNER_ID = _get_int("BOT_OWNER_ID", 0)
BOT_MOD_IDS = _get_int_list("BOT_MOD_IDS")
OWNER_LOG_GROUP_ID = _get_int("OWNER_LOG_GROUP_ID", 0)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip() or "gemini-2.5-flash"
