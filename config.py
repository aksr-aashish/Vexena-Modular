# Vexena Bot Configuration (Direct Mode — Abhi ke liye)
# Global Trust, Owner Review & Gemini AI
#BOT_OWNER_ID =  (9255298995)                 # Apna Telegram User ID (int)
#BOT_MOD_IDS = []                    # Extra bot mod User IDs, e.g. [123456789]
#OWNER_LOG_GROUP_ID =  (-1005707044086 )           # Private Owner/Mod review group ID (-100xxxxxxxxxx)
#GEMINI_API_KEY = "AQ.Ab8RN6L1dnvuTPYZx0SHT-FbeiCYcIylnWjT02mfKKvg-qRtLA"                 # Google AI Studio se API key
#GEMINI_MODEL = "gemini-2.5-flash"   # AI Studio mein jo active Flash model ID ho woh rakh sakte ho


#BOT_TOKEN = "9070902138:AAFK4tsdRQSp0HMIvtuiN07O2Ei-U05f6lM"

# Aiven PostgreSQL
#POSTGRES_URL = (
#    "postgres://avnadmin:AVNS_rny804UXhX1Fs5bucTX@pg-42b0fff-workforaksr.l.aivencloud.com:24487/defaultdb?sslmode=require"
#)

# MongoDB Atlas
#MONGO_URI = (
#    "mongodb+srv://aashish:aashish"
 #   "@jdmv.yrs1w.mongodb.net/?retryWrites=true&w=majority"
)
import os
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


def _get_int(key: str, default: int = 0) -> int:
    try:
        return int(os.getenv(key, str(default)).strip())
    except ValueError:
        return default


def _get_int_list(key: str) -> list[int]:
    raw = os.getenv(key, "").strip()
    if not raw:
        return []
    out = []
    for item in raw.split(","):
        item = item.strip()
        if item.lstrip("-").isdigit():
            out.append(int(item))
    return out


BOT_TOKEN = os.getenv("BOT_TOKEN", "9070902138:AAFK4tsdRQSp0HMIvtuiN07O2Ei-U05f6lM").strip()
POSTGRES_URL = os.getenv("POSTGRES_URL", "postgres://avnadmin:AVNS_rny804UXhX1Fs5bucTX@pg-42b0fff-workforaksr.l.aivencloud.com:24487/defaultdb?sslmode=require").strip()
MONGO_URI = os.getenv("MONGO_URI", "mongodb+srv://aashish:aashish"
    "@jdmv.yrs1w.mongodb.net/?retryWrites=true&w=majority").strip()

BOT_OWNER_ID = _get_int("BOT_OWNER_ID", 0)
BOT_MOD_IDS = _get_int_list("BOT_MOD_IDS")
OWNER_LOG_GROUP_ID = _get_int("OWNER_LOG_GROUP_ID", 0)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
