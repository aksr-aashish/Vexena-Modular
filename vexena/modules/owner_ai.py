import asyncio
import re
import time
from collections import deque
from html import escape
from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from vexena.antispam import ai_review
from vexena.modules import admin_tools, antispam, bans, basic, locks, notes, trust, warns
from vexena.utils.helpers import (
    get_gemini_api_key,
    get_gemini_model,
    is_admin,
    is_anon_admin_message,
    is_bot_staff,
)

MENTION_RE = re.compile(r"\bvex+[ea]+n+a+\b", re.IGNORECASE)

BATCH_WINDOW_SECS = 2.0
MAX_BATCH_SIZE = 8
_BATCH_QUEUE: deque[dict] = deque()
_BATCH_WORKER_TASK: asyncio.Task | None = None

# Natural Hinglish intent -> real command handler (keeps real checks intact)
COMMAND_MAP = {
    "stats": basic.stats_cmd,
    "admins": basic.admins_cmd,
    "id": basic.id_cmd,
    "info": basic.info_cmd,
    "antispam": antispam.antispam_cmd,
    "allow": antispam.allow_cmd,
    "spamwords": antispam.spamwords_cmd,
    "rmspamword": antispam.rmspamword_cmd,
    "trust": trust.trust_cmd,
    "settrust": trust.settrust_cmd,
    "resettrust": trust.resettrust_cmd,
    "setglobaltrust": trust.setglobaltrust_cmd,
    "resetglobaltrust": trust.resetglobaltrust_cmd,
    "warn": warns.warn_cmd,
    "warns": warns.warns_cmd,
    "resetwarns": warns.resetwarns_cmd,
    "mute": bans.mute_cmd,
    "unmute": bans.unmute_cmd,
    "ban": bans.ban_cmd,
    "unban": bans.unban_cmd,
    "kick": bans.kick_cmd,
    "promote": admin_tools.promote_cmd,
    "demote": admin_tools.demote_cmd,
    "locks": locks.locks_cmd,
    "lock": locks.lock_cmd,
    "unlock": locks.unlock_cmd,
    "notes": notes.notes_cmd,
    "filters": notes.filters_cmd,
}

GLOBAL_ONLY_COMMANDS = {"rmspamword", "setglobaltrust", "resetglobaltrust"}


def _is_mentioned(update: Update, bot_username: str, bot_id: int) -> bool:
    msg = update.effective_message
    if not msg:
        return False
    if msg.reply_to_message and msg.reply_to_message.from_user and msg.reply_to_message.from_user.id == bot_id:
        return True
    text = msg.text or msg.caption or ""
    if bot_username and f"@{bot_username.lower()}" in text.lower():
        return True
    return bool(MENTION_RE.search(text))


async def _run_real_command(update: Update, context: ContextTypes.DEFAULT_TYPE, cmd_name: str, args: list[str]) -> bool:
    handler = COMMAND_MAP.get(cmd_name)
    if not handler:
        return False
    old_args = context.args
    context.args = args
    try:
        await handler(update, context)
        return True
    finally:
        context.args = old_args


async def _batch_call_gemini(items: list[dict]) -> list[dict]:
    api_key = get_gemini_api_key()
    if not api_key:
        return [{"mode": "chat", "reply": "Haan bhai, bolo!"} for _ in items]

    model = get_gemini_model().removeprefix("models/").split(":", 1)[0].strip() or "gemini-2.5-flash"
    host = "generativelanguage.googleapis.com"
    lines = []
    for idx, it in enumerate(items, 1):
        role = "staff" if it["is_staff"] else ("admin" if it["is_admin"] else "user")
        lines.append(f"{idx}. [{role}] {it['text'][:240]}")

    allowed = ", ".join(sorted(COMMAND_MAP.keys()))
    prompt = (
        "You are Vexena in a Telegram group. For each numbered message, decide if it asks to run a command "
        f"from [{allowed}] or just friendly Hinglish chat.\n"
        'Return ONLY JSON: {"items":[{"i":1,"mode":"cmd|chat","cmd":"name","args":["..."],"reply":"short hinglish"}]}\n\n'
        + "\n".join(lines)
    )

    if api_key.startswith("AQ."):
        url = f"https://{host}/v1beta/interactions"
        payload = {"model": model, "input": prompt}
    else:
        url = f"https://{host}/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 450, "responseMimeType": "application/json"},
        }

    try:
        code, body = await ai_review._post_gemini_json(url, api_key, payload)
        parsed = ai_review._extract_json_block(ai_review._extract_response_text(body)) if code == 200 and body else None
        raw_items = (parsed or {}).get("items") or []
        out = []
        for i in range(len(items)):
            entry = raw_items[i] if i < len(raw_items) and isinstance(raw_items[i], dict) else {}
            out.append({
                "mode": str(entry.get("mode") or "chat").strip().lower(),
                "cmd": str(entry.get("cmd") or "").strip().lower().lstrip("/"),
                "args": [str(a) for a in (entry.get("args") or []) if str(a).strip()][:6],
                "reply": str(entry.get("reply") or "Haan, bolo!").strip()[:300],
            })
        return out
    except Exception:
        return [{"mode": "chat", "reply": "Thoda network issue hai, baad mein try karo."} for _ in items]


async def _flush_batch_worker():
    global _BATCH_WORKER_TASK
    try:
        await asyncio.sleep(BATCH_WINDOW_SECS)
        batch: list[dict] = []
        while _BATCH_QUEUE and len(batch) < MAX_BATCH_SIZE:
            batch.append(_BATCH_QUEUE.popleft())
        if not batch:
            return

        decisions = await _batch_call_gemini(batch)
        for item, dec in zip(batch, decisions):
            update: Update = item["update"]
            context: ContextTypes.DEFAULT_TYPE = item["context"]
            msg = update.effective_message
            if not msg:
                continue

            if dec["mode"] == "cmd" and dec["cmd"] in COMMAND_MAP:
                cmd = dec["cmd"]
                # Global staff commands stay untouched by group-admin rule
                if cmd in GLOBAL_ONLY_COMMANDS and not item["is_staff"]:
                    await msg.reply_text(
                        "⚠️ Sirf <b>Bot Owner</b> ya <b>Bot Mods</b> yeh command use kar sakte hain.",
                        parse_mode="HTML",
                    )
                    continue
                if not (item["is_admin"] or item["is_staff"]):
                    await msg.reply_text(
                        "⚠️ Sirf <b>Group Admins</b> yeh command use kar sakte hain.",
                        parse_mode="HTML",
                    )
                    continue
                await _run_real_command(update, context, cmd, dec["args"])
            else:
                await msg.reply_text(escape(dec["reply"]), parse_mode="HTML")
    finally:
        _BATCH_WORKER_TASK = None
        if _BATCH_QUEUE:
            _BATCH_WORKER_TASK = asyncio.create_task(_flush_batch_worker())


async def group_ai_mention_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global _BATCH_WORKER_TASK
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private":
        return
    if user and user.is_bot:
        return

    bot_username = (context.bot.username or "").strip().lstrip("@")
    if not _is_mentioned(update, bot_username, context.bot.id):
        return

    is_anon = is_anon_admin_message(update)
    staff_ok = bool(user and not is_anon and is_bot_staff(user.id))

    # Global staff ke liye group mention AI rule bypass (ignore)
    if staff_ok:
        return

    admin_ok = is_anon or await is_admin(update)
    text = (msg.text or msg.caption or "").strip()
    if not text:
        return

    _BATCH_QUEUE.append({
        "ts": time.time(),
        "update": update,
        "context": context,
        "text": text,
        "is_admin": admin_ok,
        "is_staff": False,
    })
    if _BATCH_WORKER_TASK is None or _BATCH_WORKER_TASK.done():
        _BATCH_WORKER_TASK = asyncio.create_task(_flush_batch_worker())


async def ai_slash_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private":
        return
    is_anon = is_anon_admin_message(update)
    staff_ok = bool(user and not is_anon and is_bot_staff(user.id))
    admin_ok = is_anon or await is_admin(update)
    if not (staff_ok or admin_ok):
        await msg.reply_text(
            "⚠️ Sirf <b>Group Admins</b> yeh command use kar sakte hain.",
            parse_mode="HTML",
        )
        return

    text = " ".join(context.args or []).strip()
    if not text:
        await msg.reply_text("Use: <code>/ai stats</code> ya group mein <code>Vexena kya haal hai?</code>", parse_mode="HTML")
        return

    decisions = await _batch_call_gemini([{
        "update": update,
        "context": context,
        "text": text,
        "is_admin": admin_ok,
        "is_staff": staff_ok,
    }])
    dec = decisions[0]
    if dec["mode"] == "cmd" and dec["cmd"] in COMMAND_MAP:
        cmd = dec["cmd"]
        if cmd in GLOBAL_ONLY_COMMANDS and not staff_ok:
            await msg.reply_text(
                "⚠️ Sirf <b>Bot Owner</b> ya <b>Bot Mods</b> yeh command use kar sakte hain.",
                parse_mode="HTML",
            )
            return
        await _run_real_command(update, context, cmd, dec["args"])
    else:
        await msg.reply_text(escape(dec["reply"]), parse_mode="HTML")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("ai", ai_slash_cmd))
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & ~filters.COMMAND & ~filters.StatusUpdate.ALL,
            group_ai_mention_watcher,
        ),
        group=10,
    )
