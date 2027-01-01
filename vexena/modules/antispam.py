import asyncio
import logging
import math
import time
from html import escape
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)
from vexena.utils.helpers import (
    is_group_admin,
    is_anon_admin_message,
    is_bot_staff,
)
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.antispam import core, watchers
from vexena.antispam.core import (
    load_db_cache,
    is_enabled,
    ANTISPAM_ENABLED,
    WHITELIST,
    RAID_LOCK_UNTIL,
    RAID_COOLDOWN_UNTIL,
)

logger = logging.getLogger(__name__)
SPAMWORDS_PER_PAGE = 25
_BG_TASKS: set[asyncio.Task] = set()


def _track_task(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _BG_TASKS.add(task)

    def _on_done(t: asyncio.Task):
        _BG_TASKS.discard(t)
        if not t.cancelled():
            exc = t.exception()
            if exc:
                logger.warning("antispam bg task failed: %s", exc)

    task.add_done_callback(_on_done)
    return task


async def shutdown_antispam_tasks() -> None:
    if not _BG_TASKS:
        return
    pending = list(_BG_TASKS)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)


async def _require_bot_staff(update: Update) -> bool:
    msg = update.effective_message
    user = update.effective_user
    if is_anon_admin_message(update):
        if msg:
            await msg.reply_text(
                "⚠️ Yeh global command Anonymous Admin se nahi chal sakta. Apni real Owner/Mod ID se use karo."
            )
        return False
    if not user or not is_bot_staff(user.id):
        if msg:
            await msg.reply_text(
                "⚠️ Sirf <b>Bot Owner</b> ya <b>Bot Mods</b> yeh command use kar sakte hain.",
                parse_mode="HTML",
            )
        return False
    return True


async def antispam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    if not context.args:
        now = time.time()
        status = "ON" if core.is_enabled(chat.id) else "OFF"
        if now < core.RAID_LOCK_UNTIL.get(chat.id, 0):
            raid_active = "LOCKED 🚨"
        elif now < core.RAID_COOLDOWN_UNTIL.get(chat.id, 0):
            raid_active = "Paused (Cooldown)"
        else:
            raid_active = "Standby"
        await msg.reply_text(
            f"🛡 <b>Anti-Spam (Global Trust Mode):</b> <code>{status}</code>\n"
            f"• <b>Raid Shield:</b> <code>{raid_active}</code>\n"
            f"• <b>Global Range:</b> <code>-10</code> se <code>+10</code> (Alert: <code>&lt;= -6</code>)\n"
            f"• <b>Keywords Loaded:</b> <code>{len(core.SCAM_KEYWORDS)}</code>\n"
            f"• <b>Learned Patterns:</b> <code>{len(core.LEARNED_SPAM_SETS)}</code>\n"
            f"• <b>Whitelisted Items:</b> <code>{len(core.WHITELIST[chat.id])}</code>\n"
            "Commands: <code>/antispam on</code> | <code>off</code> | <code>unlock</code> | <code>reload</code>\n"
            "<code>/allow</code> | <code>/reportspam</code> | <code>/spamwords</code> | <code>/trust</code>",
            parse_mode="HTML",
        )
        return

    arg = context.args[0].lower()
    if arg == "on":
        core.ANTISPAM_ENABLED[chat.id] = True
        _track_task(repo.save_group_setting(chat.id, True))
        _track_task(send_log(context.bot, chat, admin, "antispam_on", None, "Anti-Spam enabled"))
        await msg.reply_text("🛡 Anti-Spam <b>ON</b> (DB mein saved).", parse_mode="HTML")
    elif arg == "off":
        core.ANTISPAM_ENABLED[chat.id] = False
        _track_task(repo.save_group_setting(chat.id, False))
        _track_task(send_log(context.bot, chat, admin, "antispam_off", None, "Anti-Spam disabled"))
        await msg.reply_text("Anti-Spam <b>OFF</b> (DB mein saved).", parse_mode="HTML")
    elif arg == "unlock":
        core.RAID_LOCK_UNTIL[chat.id] = 0
        _track_task(repo.save_raid_state(chat.id, 0, core.RAID_COOLDOWN_UNTIL.get(chat.id, 0)))
        _track_task(send_log(context.bot, chat, admin, "raid_unlock", None, "Raid Shield unlocked early"))
        await msg.reply_text("Raid Shield <b>unlock</b> kar diya gaya.", parse_mode="HTML")
    elif arg == "reload":
        count = await core.reload_keywords()
        await msg.reply_text(
            f"🔄 Keywords reloaded from Local + MongoDB (<code>{count}</code> words).",
            parse_mode="HTML",
        )
    else:
        await msg.reply_text(
            "Use: <code>/antispam on</code>, <code>off</code>, <code>unlock</code>, ya <code>reload</code>",
            parse_mode="HTML",
        )


async def allow_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    if not context.args:
        wl = core.WHITELIST[chat.id]
        text = ", ".join(f"<code>{escape(w)}</code>" for w in sorted(wl)) if wl else "Khali hai"
        await msg.reply_text(
            f"Whitelist: {text}\nAdd karne ke liye: <code>/allow youtube.com</code>",
            parse_mode="HTML",
        )
        return

    item = " ".join(context.args).strip().lower()
    if not item:
        await msg.reply_text("Format: <code>/allow youtube.com</code>", parse_mode="HTML")
        return

    core.WHITELIST[chat.id].add(item)
    _track_task(repo.save_whitelist(chat.id, sorted(core.WHITELIST[chat.id])))
    _track_task(send_log(context.bot, chat, admin, "whitelist_add", None, f"Allowed: {item}"))
    await msg.reply_text(
        f"<code>{escape(item)}</code> ko whitelist mein add kar diya gaya (DB synced).",
        parse_mode="HTML",
    )


async def spamwords_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg = update.effective_message
    if not msg:
        return

    keywords = core.SCAM_KEYWORDS
    if not keywords:
        await msg.reply_text("Abhi koi spam keyword loaded nahi hai.")
        return

    page = 1
    query = ""
    if context.args:
        first = context.args[0].strip()
        if first.isascii() and first.isdigit():
            page = max(1, int(first))
        else:
            query = " ".join(context.args).strip().lower()

    if query:
        matched = [k for k in keywords if query in k]
        if not matched:
            await msg.reply_text(
                f"🔍 <code>{escape(query)}</code> se matching koi spam keyword nahi mila.",
                parse_mode="HTML",
            )
            return
        shown = matched[:SPAMWORDS_PER_PAGE]
        lines = [f"• <code>{escape(k)}</code>" for k in shown]
        extra = f"\n<i>...aur {len(matched) - len(shown)} more matches.</i>" if len(matched) > len(shown) else ""
        await msg.reply_text(
            f"🔍 <b>Spam Keywords Match ({len(matched)}):</b>\n"
            + "\n".join(lines)
            + extra
            + "\n\n<i>Hatane ke liye (Owner/Mods): <code>/rmspamword &lt;exact phrase&gt;</code></i>",
            parse_mode="HTML",
        )
        return

    total = len(keywords)
    total_pages = max(1, math.ceil(total / SPAMWORDS_PER_PAGE))
    page = min(page, total_pages)
    start = (page - 1) * SPAMWORDS_PER_PAGE
    chunk = keywords[start : start + SPAMWORDS_PER_PAGE]
    lines = [f"• <code>{escape(k)}</code>" for k in chunk]

    await msg.reply_text(
        f"🧾 <b>Global Spam Keywords ({total})</b> — Page <code>{page}/{total_pages}</code>:\n"
        + "\n".join(lines)
        + "\n\n<i>Page badlo: <code>/spamwords 2</code> | Search: <code>/spamwords &lt;word&gt;</code>\n"
        + "Delete (Owner/Mods only): <code>/rmspamword &lt;word&gt;</code></i>",
        parse_mode="HTML",
    )


async def rmspamword_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Global spam keyword deletion — sirf Bot Owner aur Bot Mods ke liye."""
    if not await _require_bot_staff(update):
        return
    msg, chat, staff = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    if not context.args:
        await msg.reply_text(
            "Format: <code>/rmspamword &lt;word ya phrase&gt;</code>\n"
            "<i>Exact spelling dekhne ke liye: <code>/spamwords &lt;search&gt;</code></i>",
            parse_mode="HTML",
        )
        return

    phrase = " ".join(context.args).strip().lower()
    ram_rm, file_rm, mongo_rm = await core.remove_spam_phrase(phrase)
    if not (ram_rm or file_rm or mongo_rm):
        await msg.reply_text(
            f"⚠️ <code>{escape(phrase)}</code> spam keywords list mein nahi mila.",
            parse_mode="HTML",
        )
        return

    sources = []
    if ram_rm:
        sources.append("RAM")
    if file_rm:
        sources.append("spam_words.txt")
    if mongo_rm:
        sources.append("MongoDB")
    source_str = " + ".join(sources)

    _track_task(repo.log_action(chat.id, staff.id, None, "rmspamword", f"{phrase} ({source_str})"))
    if chat.type != "private":
        _track_task(send_log(context.bot, chat, staff, "rmspamword", None, f"Removed: {phrase} ({source_str})"))
    await msg.reply_text(
        f"✅ <code>{escape(phrase)}</code> global spam list se hata diya gaya ({escape(source_str)}).\n"
        f"<i>Ab total keywords: <code>{len(core.SCAM_KEYWORDS)}</code>.</i>",
        parse_mode="HTML",
    )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("antispam", antispam_cmd))
    app.add_handler(CommandHandler("allow", allow_cmd))
    app.add_handler(CommandHandler("spamwords", spamwords_cmd))
    app.add_handler(CommandHandler("rmspamword", rmspamword_cmd))
    app.add_handler(CallbackQueryHandler(watchers.raid_permission_callback, pattern="^raid_"))
    app.add_handler(CallbackQueryHandler(watchers.anon_verify_callback, pattern="^anonver_"))
    app.add_handler(CallbackQueryHandler(watchers.flood_action_callback, pattern="^flact_"))
    app.add_handler(CallbackQueryHandler(watchers.watchlist_callback, pattern="^wl_"))
    app.add_handler(CallbackQueryHandler(watchers.reportspam_group_callback, pattern="^srgrp_"))
    app.add_handler(CallbackQueryHandler(watchers.spam_review_callback, pattern="^srev_"))
    app.add_handler(
        MessageHandler(filters.ChatType.GROUPS & filters.StatusUpdate.NEW_CHAT_MEMBERS, watchers.raid_watcher),
        group=2,
    )
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & ~filters.COMMAND & ~filters.StatusUpdate.ALL,
            watchers.spam_watcher,
        ),
        group=3,
    )
