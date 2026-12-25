import asyncio
import importlib
import logging
import re
import time
from collections import deque
from html import escape
from telegram import Update
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from vexena.antispam import ai_review
from vexena.db import repo
from vexena.utils.helpers import (
    get_gemini_api_key,
    get_gemini_model,
    is_admin,
    is_anon_admin_message,
    is_bot_staff,
)

logger = logging.getLogger(__name__)

MENTION_RE = re.compile(r"\bvex+[ea]+n+a+\b", re.IGNORECASE)

# Per-group AI lock cache (default False = OFF; 0 API calls until /ai on)
AI_ENABLED_CACHE: dict[int, bool] = {}
MODEL_OVERRIDE: str = ""

BATCH_WINDOW_SECS = 1.5
MAX_BATCH_SIZE = 8
_BATCH_QUEUE: deque[dict] = deque()
_BATCH_WORKER_TASK: asyncio.Task | None = None
_BACKGROUND_TASKS: set[asyncio.Task] = set()

COMMAND_SPECS: dict[str, tuple[str, str]] = {
    "stats": ("basic", "stats_cmd"),
    "admins": ("basic", "admins_cmd"),
    "id": ("basic", "id_cmd"),
    "info": ("basic", "info_cmd"),
    "antispam": ("antispam", "antispam_cmd"),
    "allow": ("antispam", "allow_cmd"),
    "spamwords": ("antispam", "spamwords_cmd"),
    "rmspamword": ("antispam", "rmspamword_cmd"),
    "trust": ("trust", "trust_cmd"),
    "settrust": ("trust", "settrust_cmd"),
    "resettrust": ("trust", "resettrust_cmd"),
    "setglobaltrust": ("trust", "setglobaltrust_cmd"),
    "resetglobaltrust": ("trust", "resetglobaltrust_cmd"),
    "warn": ("warns", "warn_cmd"),
    "warns": ("warns", "warns_cmd"),
    "resetwarns": ("warns", "resetwarns_cmd"),
    "mute": ("bans", "mute_cmd"),
    "unmute": ("bans", "unmute_cmd"),
    "ban": ("bans", "ban_cmd"),
    "unban": ("bans", "unban_cmd"),
    "kick": ("bans", "kick_cmd"),
    "promote": ("admin_tools", "promote_cmd"),
    "demote": ("admin_tools", "demote_cmd"),
    "locks": ("locks", "locks_cmd"),
    "lock": ("locks", "lock_cmd"),
    "unlock": ("locks", "unlock_cmd"),
    "notes": ("notes", "notes_cmd"),
    "filters": ("notes", "filters_cmd"),
}

_COMMAND_MAP_CACHE: dict[str, object] | None = None

GLOBAL_ONLY_COMMANDS = {"rmspamword", "setglobaltrust", "resetglobaltrust"}


def _active_model_name() -> str:
    raw = MODEL_OVERRIDE or get_gemini_model()
    return raw.removeprefix("models/").split(":", 1)[0].strip() or "gemini-2.5-flash"


def _track_task(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _BACKGROUND_TASKS.add(task)

    def _done(t: asyncio.Task):
        _BACKGROUND_TASKS.discard(t)
        if not t.cancelled():
            exc = t.exception()
            if exc:
                logger.warning("owner_ai background task error: %s", exc)

    task.add_done_callback(_done)
    return task


async def load_ai_cache() -> None:
    fetch_fn = getattr(repo, "fetch_all_ai_enabled", None)
    if not callable(fetch_fn):
        return
    try:
        rows = await fetch_fn()
        AI_ENABLED_CACHE.clear()
        for row in rows:
            AI_ENABLED_CACHE[row["chat_id"]] = bool(row["ai_enabled"])
        logger.info("✦ AI Lock Cache Loaded: %d groups.", len(rows))
    except Exception as exc:
        logger.warning("AI Lock Cache load skipped: %s", exc)


def is_ai_enabled(chat_id: int) -> bool:
    return AI_ENABLED_CACHE.get(chat_id, False)


def set_ai_enabled(chat_id: int, enabled: bool) -> None:
    state = bool(enabled)
    AI_ENABLED_CACHE[chat_id] = state
    save_fn = getattr(repo, "save_ai_enabled", None)
    if callable(save_fn):
        _track_task(save_fn(chat_id, state))


def get_command_map() -> dict[str, object]:
    global _COMMAND_MAP_CACHE
    if _COMMAND_MAP_CACHE is not None:
        return _COMMAND_MAP_CACHE

    resolved: dict[str, object] = {}
    for cmd, (mod_name, attr_name) in COMMAND_SPECS.items():
        try:
            mod = importlib.import_module(f"vexena.modules.{mod_name}")
            fn = getattr(mod, attr_name, None)
            if callable(fn):
                resolved[cmd] = fn
            else:
                logger.warning("owner_ai: missing %s.%s", mod_name, attr_name)
        except Exception as exc:
            logger.warning("owner_ai: skip %s (%s)", mod_name, exc)

    _COMMAND_MAP_CACHE = resolved
    return resolved


def _is_mentioned(update: Update, bot_username: str, bot_id: int) -> bool:
    msg = update.effective_message
    if not msg:
        return False
    if (
        msg.reply_to_message
        and msg.reply_to_message.from_user
        and msg.reply_to_message.from_user.id == bot_id
    ):
        return True
    text = msg.text or msg.caption or ""
    if bot_username and f"@{bot_username.lower()}" in text.lower():
        return True
    return bool(MENTION_RE.search(text))


async def _run_real_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    cmd_name: str,
    args: list[str],
) -> bool:
    handler = get_command_map().get(cmd_name)
    if not callable(handler):
        return False
    old_args = context.args
    context.args = args
    try:
        try:
            await handler(update, context)
        except ApplicationHandlerStop:
            pass
        return True
    finally:
        context.args = old_args


async def _batch_call_gemini(items: list[dict]) -> list[dict]:
    api_key = get_gemini_api_key()
    if not api_key:
        return [
            {"mode": "chat", "reply": "GEMINI_API_KEY set nahi hai (.env / config.py check karo)."}
            for _ in items
        ]

    model = _active_model_name()
    host = "generativelanguage.googleapis.com"
    lines = []
    for idx, it in enumerate(items, 1):
        role = "staff" if it["is_staff"] else ("admin" if it["is_admin"] else "user")
        lines.append(f"{idx}. [{role}] {it['text'][:240]}")

    allowed = ", ".join(sorted(COMMAND_SPECS.keys()))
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
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 900,
                "responseMimeType": "application/json",
            },
        }

    try:
        code, body = await ai_review._post_gemini_json(url, api_key, payload)
        raw_text = ai_review._extract_response_text(body) if code == 200 and body else ""
        parsed = ai_review._extract_json_block(raw_text) if raw_text else None
        if code != 200 or not parsed:
            err = ai_review.LAST_GEMINI_ERROR or f"HTTP {code}"
            return [
                {"mode": "chat", "reply": f"AI error ({err[:160]}). Direct cmd: /ai stats"}
                for _ in items
            ]

        raw_items = parsed.get("items") or []
        out = []
        for i in range(len(items)):
            entry = (
                raw_items[i]
                if i < len(raw_items) and isinstance(raw_items[i], dict)
                else {}
            )
            out.append({
                "mode": str(entry.get("mode") or "chat").strip().lower(),
                "cmd": str(entry.get("cmd") or "").strip().lower().lstrip("/"),
                "args": [str(a) for a in (entry.get("args") or []) if str(a).strip()][:6],
                "reply": str(entry.get("reply") or "Haan, bolo!").strip()[:350],
            })
        return out
    except Exception as exc:
        logger.warning("owner_ai batch error: %s", exc)
        return [
            {"mode": "chat", "reply": f"AI call fail: {type(exc).__name__}"}
            for _ in items
        ]


async def _flush_batch_worker():
    global _BATCH_WORKER_TASK
    try:
        await asyncio.sleep(BATCH_WINDOW_SECS)
        batch: list[dict] = []
        while _BATCH_QUEUE and len(batch) < MAX_BATCH_SIZE:
            batch.append(_BATCH_QUEUE.popleft())
        if not batch:
            return

        active_batch = [
            item for item in batch
            if item["update"].effective_chat and is_ai_enabled(item["update"].effective_chat.id)
        ]
        if not active_batch:
            return

        decisions = await _batch_call_gemini(active_batch)
        cmd_map = get_command_map()
        for item, dec in zip(active_batch, decisions):
            update: Update = item["update"]
            context: ContextTypes.DEFAULT_TYPE = item["context"]
            msg = update.effective_message
            if not msg:
                continue

            if dec["mode"] == "cmd" and dec["cmd"] in cmd_map:
                cmd = dec["cmd"]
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


async def shutdown_ai_worker() -> None:
    global _BATCH_WORKER_TASK
    task = _BATCH_WORKER_TASK
    _BATCH_WORKER_TASK = None
    if task and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    _BATCH_QUEUE.clear()
    if _BACKGROUND_TASKS:
        pending = list(_BACKGROUND_TASKS)
        for t in pending:
            t.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


async def group_ai_mention_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global _BATCH_WORKER_TASK
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private":
        return
    if user and user.is_bot:
        return
    if not is_ai_enabled(chat.id):
        return

    bot_username = (context.bot.username or "").strip().lstrip("@")
    if not _is_mentioned(update, bot_username, context.bot.id):
        return

    is_anon = is_anon_admin_message(update)
    staff_ok = bool(user and not is_anon and is_bot_staff(user.id))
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
        "is_staff": staff_ok,
    })
    if _BATCH_WORKER_TASK is None or _BATCH_WORKER_TASK.done():
        _BATCH_WORKER_TASK = asyncio.create_task(_flush_batch_worker())


async def ai_slash_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global MODEL_OVERRIDE
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    is_anon = is_anon_admin_message(update)
    staff_ok = bool(user and not is_anon and is_bot_staff(user.id))
    admin_ok = is_anon or (chat.type != "private" and await is_admin(update))

    args = [a.strip() for a in (context.args or []) if a.strip()]
    if not args:
        state = "ON" if (chat.type != "private" and is_ai_enabled(chat.id)) else "OFF"
        key_ok = "SET ✅" if bool(get_gemini_api_key()) else "MISSING ❌"
        await msg.reply_text(
            f"🤖 <b>Group AI Status:</b> <code>{state}</code> (default OFF)\n"
            f"• <b>Model:</b> <code>{escape(_active_model_name())}</code> · <b>Key:</b> <code>{key_ok}</code>\n"
            "• Unlock / Lock: <code>/ai on</code> | <code>/ai off</code>\n"
            "• Direct cmd: <code>/ai stats</code> | <code>/ai antispam on</code>\n"
            "• Diagnostic: <code>/ai test</code> | <code>/ai model [name]</code>",
            parse_mode="HTML",
        )
        return

    sub = args[0].lower()

    if sub == "model":
        if len(args) == 1:
            await msg.reply_text(f"🤖 Active AI Model: <code>{escape(_active_model_name())}</code>", parse_mode="HTML")
            return
        if not (staff_ok or admin_ok):
            await msg.reply_text("⚠️ Sirf Admins/Staff model change kar sakte hain.", parse_mode="HTML")
            return
        MODEL_OVERRIDE = args[1].removeprefix("models/").strip()
        await msg.reply_text(f"✅ Model updated: <code>{escape(_active_model_name())}</code>", parse_mode="HTML")
        return

    if sub == "test":
        api_key = get_gemini_api_key()
        if not api_key:
            await msg.reply_text("❌ <code>GEMINI_API_KEY</code> set nahi hai.", parse_mode="HTML")
            return
        model = _active_model_name()
        host = "generativelanguage.googleapis.com"
        if api_key.startswith("AQ."):
            url = f"https://{host}/v1beta/interactions"
            payload = {"model": model, "input": "Reply with OK"}
        else:
            url = f"https://{host}/v1beta/models/{model}:generateContent"
            payload = {
                "contents": [{"parts": [{"text": "Reply with OK"}]}],
                "generationConfig": {"temperature": 0, "maxOutputTokens": 20},
            }
        try:
            code, body = await ai_review._post_gemini_json(url, api_key, payload)
            out_txt = ai_review._extract_response_text(body) if code == 200 and body else ""
            if code == 200:
                await msg.reply_text(
                    f"✅ <b>Gemini Test OK</b>\n• Model: <code>{escape(model)}</code>\n• Reply: <code>{escape(out_txt[:120] or 'empty')}</code>",
                    parse_mode="HTML",
                )
            else:
                await msg.reply_text(
                    f"❌ <b>Gemini Test Failed</b> (HTTP <code>{code}</code>)\n• Detail: <code>{escape((ai_review.LAST_GEMINI_ERROR or 'unknown')[:260])}</code>",
                    parse_mode="HTML",
                )
        except Exception as exc:
            await msg.reply_text(f"❌ Gemini exception: <code>{escape(str(exc)[:240])}</code>", parse_mode="HTML")
        return

    if chat.type == "private":
        await msg.reply_text("Group AI toggle/commands ke liye group mein <code>/ai</code> chalayein.", parse_mode="HTML")
        return

    if not (staff_ok or admin_ok):
        await msg.reply_text(
            "⚠️ Sirf <b>Group Admins</b> yeh command use kar sakte hain.",
            parse_mode="HTML",
        )
        return

    if sub in {"on", "off", "status"}:
        if sub == "on":
            set_ai_enabled(chat.id, True)
            await msg.reply_text("🟢 Group AI <b>ON</b> kar diya gaya (API calls active, DB synced).", parse_mode="HTML")
        elif sub == "off":
            set_ai_enabled(chat.id, False)
            await msg.reply_text("🔴 Group AI <b>OFF</b> kar diya gaya (0 API calls, DB synced).", parse_mode="HTML")
        else:
            state = "ON" if is_ai_enabled(chat.id) else "OFF"
            await msg.reply_text(f"🤖 Group AI Status: <code>{state}</code>", parse_mode="HTML")
        return

    # Fast-path: direct allowed command via /ai <cmd> [args]
    cmd_map = get_command_map()
    if sub in cmd_map:
        if sub in GLOBAL_ONLY_COMMANDS and not staff_ok:
            await msg.reply_text(
                "⚠️ Sirf <b>Bot Owner</b> ya <b>Bot Mods</b> yeh command use kar sakte hain.",
                parse_mode="HTML",
            )
            return
        await _run_real_command(update, context, sub, args[1:])
        return

    if not is_ai_enabled(chat.id):
        await msg.reply_text(
            "🔒 Is group mein AI <b>OFF</b> hai (0 API calls).\n"
            "Chalu karne ke liye: <code>/ai on</code>",
            parse_mode="HTML",
        )
        return

    text = " ".join(args).strip()
    decisions = await _batch_call_gemini([{
        "update": update,
        "context": context,
        "text": text,
        "is_admin": admin_ok,
        "is_staff": staff_ok,
    }])
    dec = decisions[0]
    if dec["mode"] == "cmd" and dec["cmd"] in cmd_map:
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
