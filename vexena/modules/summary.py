import time
from html import escape
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from vexena.utils.helpers import is_group_admin, is_anon_admin_message
from vexena.summaries import cache, generator

SUMMARY_COOLDOWN_SECS = 20
_USER_COOLDOWN: dict[int, float] = {}


async def summary_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private" or getattr(msg, "is_automatic_forward", False):
        return
    if user and user.is_bot:
        return
    text = (msg.text or msg.caption or "").strip()
    if not text or text.startswith("/"):
        return
    sender = "Admin" if (is_anon_admin_message(update) or not user) else (user.first_name or "User")
    cache.record_message(chat.id, sender, text)


async def summary_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    args = [a.lower() for a in (context.args or [])]
    force_refresh = False
    limit = cache.DEFAULT_MSG_LIMIT

    if args and args[0] == "stats":
        buf_count = len(cache.CHAT_BUFFERS.get(chat.id, ()))
        active = sum(
            1 for k, v in cache.SUMMARY_CACHE.items()
            if k[0] == chat.id and (time.time() - v["ts"]) < cache.SUMMARY_CACHE_TTL
        )
        await msg.reply_text(
            f"📊 <b>Summary Cache</b>\n• <b>Buffered:</b> <code>{buf_count}/{cache.BUFFER_MAX_PER_CHAT}</code>\n"
            f"• <b>Active 10m Cache:</b> <code>{active}</code>",
            parse_mode="HTML",
        )
        return

    if args and args[0] in {"refresh", "clear"}:
        if not await is_group_admin(update):
            return
        removed = cache.clear_chat_cache(chat.id)
        if args[0] == "clear":
            await msg.reply_text(f"🧹 Summary cache clear (<code>{removed}</code> entries).", parse_mode="HTML")
            return
        force_refresh = True
        args = args[1:]

    if args and args[0].isdigit():
        limit = max(cache.MIN_MSG_LIMIT, min(cache.MAX_MSG_LIMIT, int(args[0])))

    now = time.time()
    if user and not force_refresh:
        last = _USER_COOLDOWN.get(user.id, 0.0)
        if (now - last) < SUMMARY_COOLDOWN_SECS:
            wait = int(SUMMARY_COOLDOWN_SECS - (now - last)) + 1
            await msg.reply_text(f"⏳ <code>{wait}s</code> baad try karo.", parse_mode="HTML")
            return
        _USER_COOLDOWN[user.id] = now

    messages = cache.get_recent_messages(chat.id, limit=limit)
    if len(messages) < 5:
        await msg.reply_text("ℹ️ Summary ke liye kam se kam <b>5 recent messages</b> chahiye.", parse_mode="HTML")
        return

    cached = None if force_refresh else cache.get_cached_summary(chat.id, messages, now)
    if cached is not None:
        left = max(1, int((cache.SUMMARY_CACHE_TTL - (now - cached["ts"])) // 60))
        rendered = cached["text"] if "<b>" in cached["text"] else escape(cached["text"])
        await msg.reply_text(
            f"📝 <b>Chat Summary</b> (Cached · TTL <code>{left}m</code> left · <code>{cached['count']}</code> msgs)\n\n{rendered}",
            parse_mode="HTML",
        )
        return

    status = await msg.reply_text(f"🧠 <code>{len(messages)}</code> messages summarize kar raha hoon...", parse_mode="HTML")
    body, source = await generator.generate_summary(chat.title or "Group", messages)
    cache.set_cached_summary(chat.id, messages, body, now)
    label = "Gemini AI" if source == "gemini" else "Local Fallback"
    rendered = body if source == "fallback" else escape(body)
    await status.edit_text(
        f"📝 <b>Chat Summary</b> ({label} · 10m cached · <code>{len(messages)}</code> msgs)\n\n{rendered}",
        parse_mode="HTML",
    )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("summary", summary_cmd))
    app.add_handler(
        MessageHandler(filters.ChatType.GROUPS & ~filters.COMMAND & ~filters.StatusUpdate.ALL, summary_watcher),
        group=9,
    )
