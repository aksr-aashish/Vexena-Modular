import asyncio
import logging
from collections import OrderedDict
from html import escape
from telegram import Update, User
from telegram.ext import Application, MessageHandler, ContextTypes, filters
from vexena.db import repo
from vexena.utils.helpers import ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID

logger = logging.getLogger(__name__)

IGNORED_USER_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}
MAX_SEEN_USERS = 5000

# {user_id: (username_lower, first_name)}
SEEN_USERS: OrderedDict[int, tuple[str, str]] = OrderedDict()
_USER_TASKS: set[asyncio.Task] = set()


def _track_user_task(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _USER_TASKS.add(task)

    def _on_done(t: asyncio.Task):
        _USER_TASKS.discard(t)
        if not t.cancelled():
            exc = t.exception()
            if exc:
                logger.warning("users bg task failed: %s", exc)

    task.add_done_callback(_on_done)
    return task


def _save_user(user: User):
    if user.is_bot or user.id in IGNORED_USER_IDS:
        return
    uname = (user.username or "").lower()
    fname = user.first_name or ""
    state = (uname, fname)

    if SEEN_USERS.get(user.id) == state:
        SEEN_USERS.move_to_end(user.id)
        return

    SEEN_USERS[user.id] = state
    SEEN_USERS.move_to_end(user.id)
    while len(SEEN_USERS) > MAX_SEEN_USERS:
        SEEN_USERS.popitem(last=False)

    _track_user_task(repo.upsert_user(user.id, uname, fname))


async def track_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Group aur PM users ka username + naam silently DB mein save karta hai."""
    chat = update.effective_chat
    if not chat:
        return

    msg = update.effective_message
    txt = (msg.text or "") if msg else ""
    if txt.startswith(("/start", "/help")):
        return

    if update.effective_user:
        if not (msg and msg.sender_chat and msg.sender_chat.id == chat.id):
            _save_user(update.effective_user)

    if msg and msg.new_chat_members:
        for member in msg.new_chat_members:
            _save_user(member)


async def resolve_target(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> tuple[int | None, User | None, str, list[str], bool]:
    """Return karta hai: (target_id, target_user_obj, label, rest_args, from_reply).
    Special target_id values:
      -1 -> @username DB mein nahi mila
      -2 -> Reply kisi channel / anonymous admin ke message par tha
      None -> Valid target nahi diya gaya
    """
    msg = update.effective_message
    args = list(context.args or [])
    if not msg:
        return None, None, "", args, False

    if msg.reply_to_message:
        rep = msg.reply_to_message
        if rep.sender_chat or (rep.from_user and rep.from_user.id in (ANON_ADMIN_ID, CHANNEL_BOT_ID)):
            return -2, None, "", args, True
        if rep.from_user:
            u = rep.from_user
            return u.id, u, u.first_name or str(u.id), args, True

    if msg.entities:
        text = msg.text or ""
        utf16 = text.encode("utf-16-le")
        for ent in msg.entities:
            if ent.type == "text_mention" and ent.user:
                end_byte = (ent.offset + ent.length) * 2
                after = utf16[end_byte:].decode("utf-16-le", errors="ignore").strip()
                rest = after.split() if after else []
                label = ent.user.first_name or str(ent.user.id)
                return ent.user.id, ent.user, label, rest, False

    if not args:
        return None, None, "", [], False

    first = args[0].strip()

    if first.isascii() and first.isdigit():
        return int(first), None, first, args[1:], False

    if first.startswith("@") and len(first) > 1:
        uid = await repo.get_user_id_by_username(first)
        if uid:
            return uid, None, first, args[1:], False
        return -1, None, first, args[1:], False

    return None, None, "", args, False


async def send_target_error(msg, target_id: int | None, label: str, usage: str) -> bool:
    """Agar target invalid/missing ho to reply bhej kar True return karta hai."""
    if target_id == -2:
        await msg.reply_text("⚠️ Channel ya Anonymous Admin par action nahi liya ja sakta.")
        return True

    if target_id == -1:
        await msg.reply_text(
            f"⚠️ <code>{escape(label)}</code> database mein nahi mila.\n"
            "<i>Bot sirf unhi usernames ko yaad rakhta hai jinhone is update ke baad "
            "koi message ya join kiya ho. Purane users par <b>User ID</b> use karo.</i>",
            parse_mode="HTML",
        )
        return True

    if not target_id:
        await msg.reply_text(usage, parse_mode="HTML")
        return True

    return False


def display_target(target_id: int, label: str) -> str:
    """Reply messages mein user ka clean HTML label banata hai."""
    if label and label != str(target_id):
        return f"<b>{escape(label)}</b> (<code>{target_id}</code>)"
    return f"User <code>{target_id}</code>"


def register_handlers(app: Application):
    app.add_handler(
        MessageHandler(
            (filters.ChatType.GROUPS | filters.ChatType.PRIVATE) & ~filters.COMMAND,
            track_users,
        ),
        group=-1,
    )
