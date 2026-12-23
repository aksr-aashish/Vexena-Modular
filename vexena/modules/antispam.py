import asyncio
import math
import re
import time
from html import escape
from telegram import Update
from telegram.error import TelegramError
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
    ANON_ADMIN_ID,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
)
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.modules.users import resolve_target, send_target_error, display_target
from vexena.antispam import core, watchers
from vexena.antispam.core import (
    load_db_cache,
    is_enabled,
    ANTISPAM_ENABLED,
    WHITELIST,
    USER_TRUST,
    RAID_LOCK_UNTIL,
    RAID_COOLDOWN_UNTIL,
)

PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}
MIN_TRUST_SCORE = -100
MAX_TRUST_SCORE = 1000
SPAMWORDS_PER_PAGE = 25


def _parse_signed_int(raw: str) -> int | None:
    s = raw.strip()
    body = s[1:] if s.startswith(("-", "+")) else s
    if body.isascii() and body.isdigit():
        return int(s)
    return None


def _trust_badge_emoji(score: int) -> str:
    label = core.get_trust_badge(score)
    if label == "Trusted":
        return "🟢 Trusted"
    if label == "Neutral":
        return "🟡 Neutral"
    if label == "Low Trust":
        return "🟠 Low Trust"
    return "🔴 Watchlist"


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
            f"🛡 <b>Anti-Spam (DB Synced):</b> <code>{status}</code>\n"
            f"• <b>Raid Shield:</b> <code>{raid_active}</code>\n"
            f"• <b>Keywords Loaded:</b> <code>{len(core.SCAM_KEYWORDS)}</code>\n"
            f"• <b>Learned Patterns:</b> <code>{len(core.LEARNED_SPAM_SETS)}</code>\n"
            f"• <b>Whitelisted Items:</b> <code>{len(core.WHITELIST[chat.id])}</code>\n"
            "Commands: <code>/antispam on</code> | <code>off</code> | <code>reload</code> | "
            "<code>unlock</code> | <code>/allow</code> | <code>/reportspam</code> | "
            "<code>/spamwords</code> | <code>/rmspamword</code>",
            parse_mode="HTML",
        )
        return

    arg = context.args[0].lower()
    if arg == "on":
        core.ANTISPAM_ENABLED[chat.id] = True
        asyncio.create_task(repo.save_group_setting(chat.id, True))
        asyncio.create_task(send_log(context.bot, chat, admin, "antispam_on", None, "Anti-Spam enabled"))
        await msg.reply_text("🛡 Anti-Spam <b>ON</b> (DB mein saved).", parse_mode="HTML")
    elif arg == "off":
        core.ANTISPAM_ENABLED[chat.id] = False
        asyncio.create_task(repo.save_group_setting(chat.id, False))
        asyncio.create_task(send_log(context.bot, chat, admin, "antispam_off", None, "Anti-Spam disabled"))
        await msg.reply_text("Anti-Spam <b>OFF</b> (DB mein saved).", parse_mode="HTML")
    elif arg == "unlock":
        core.RAID_LOCK_UNTIL[chat.id] = 0
        asyncio.create_task(repo.save_raid_state(chat.id, 0, core.RAID_COOLDOWN_UNTIL.get(chat.id, 0)))
        asyncio.create_task(send_log(context.bot, chat, admin, "raid_unlock", None, "Raid Shield unlocked early"))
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
    core.WHITELIST[chat.id].add(item)
    asyncio.create_task(repo.save_whitelist(chat.id, sorted(core.WHITELIST[chat.id])))
    asyncio.create_task(send_log(context.bot, chat, admin, "whitelist_add", None, f"Allowed: {item}"))
    await msg.reply_text(
        f"<code>{escape(item)}</code> ko whitelist mein add kar diya gaya (DB synced).",
        parse_mode="HTML",
    )


async def reportspam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    if not msg.reply_to_message:
        await msg.reply_text(
            "Kisi spam message par reply karke <code>/reportspam</code> likho.",
            parse_mode="HTML",
        )
        return

    target_msg = msg.reply_to_message
    if target_msg.sender_chat and target_msg.sender_chat.id == chat.id:
        await msg.reply_text("⚠️ Anonymous Admin ke message ko spam report nahi kar sakte.")
        return

    text = (target_msg.text or target_msg.caption or "").strip()
    if not text:
        await msg.reply_text("Is message mein text nahi hai jo seekh sakoon.")
        return

    words = core.extract_words(text[:500])
    if words:
        core.LEARNED_SPAM_SETS.append(words)
        asyncio.create_task(repo.save_learned_pattern(words))

    clean = core.normalize_text(text[:500])
    if clean:
        phrase = clean[:60].strip() if len(clean) <= 60 else " ".join(sorted(words)[:4])
    else:
        phrase = re.sub(r"\s+", " ", text[:60].lower()).strip()

    saved = core.save_new_spam_phrase(phrase) if phrase else False

    target_user = target_msg.from_user
    log_target = None
    if (
        target_user
        and not target_user.is_bot
        and target_user.id not in PROTECTED_IDS
        and not target_msg.sender_chat
    ):
        key = (chat.id, target_user.id)
        core.USER_TRUST[key] -= 5
        core.clear_trust_dirty(key)
        asyncio.create_task(repo.save_user_trust(chat.id, target_user.id, core.USER_TRUST[key]))
        log_target = target_user

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    asyncio.create_task(
        repo.log_action(chat.id, admin_id, log_target.id if log_target else None, "reportspam", phrase)
    )
    asyncio.create_task(send_log(context.bot, chat, admin, "reportspam", log_target, f"Learned: {phrase}"))

    try:
        await target_msg.delete()
    except TelegramError:
        pass

    status = "aur MongoDB + <code>spam_words.txt</code> mein save kar liya!" if saved else "(pattern already known / updated!)"
    await msg.reply_text(f"🧠 <b>Learned New Spam!</b> Message delete kar diya {status}", parse_mode="HTML")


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
            + "\n\n<i>Hatane ke liye: <code>/rmspamword &lt;exact phrase&gt;</code></i>",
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
        + "Delete: <code>/rmspamword &lt;word&gt;</code></i>",
        parse_mode="HTML",
    )


async def rmspamword_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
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
            f"⚠️ <code>{escape(phrase)}</code> spam keywords list mein nahi mila.\n"
            "<i>Search karne ke liye <code>/spamwords</code> use karo.</i>",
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

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    asyncio.create_task(repo.log_action(chat.id, admin_id, None, "rmspamword", f"{phrase} ({source_str})"))
    asyncio.create_task(send_log(context.bot, chat, admin, "rmspamword", None, f"Removed: {phrase} ({source_str})"))
    await msg.reply_text(
        f"✅ <code>{escape(phrase)}</code> spam list se hata diya gaya ({escape(source_str)}).\n"
        f"<i>Ab total keywords: <code>{len(core.SCAM_KEYWORDS)}</code> (global list).</i>",
        parse_mode="HTML",
    )


async def trust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat, msg = update.effective_chat, update.effective_message
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    has_text_mention = bool(msg.entities and any(e.type == "text_mention" and e.user for e in msg.entities))
    if msg.reply_to_message or context.args or has_text_mention:
        target_id, _, label, _, _ = await resolve_target(update, context)
        if await send_target_error(msg, target_id, label, "Format: <code>/trust</code>, reply, <code>@username</code>, ya ID"):
            return
        if target_id in PROTECTED_IDS or target_id == chat.id:
            await msg.reply_text("⚠️ Channel ya Anonymous Admin ka trust score nahi hota.")
            return
        who = display_target(target_id, label)
    else:
        user = update.effective_user
        if not user or user.id in PROTECTED_IDS:
            await msg.reply_text("Format: reply karke <code>/trust</code> ya <code>/trust @username</code>", parse_mode="HTML")
            return
        target_id = user.id
        who = f"<b>{escape(user.first_name or 'User')}</b>"

    score = core.USER_TRUST[(chat.id, target_id)]
    badge = _trust_badge_emoji(score)
    await msg.reply_text(f"{who} ka Trust Score: <code>{score}</code> ({badge})", parse_mode="HTML")


async def settrust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, rest_args, _ = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/settrust &lt;score&gt;</code>\n"
        "• <code>/settrust @username &lt;score&gt;</code>\n"
        "• <code>/settrust 123456789 &lt;score&gt;</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return
    if target_id == chat.id or target_id == context.bot.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Bot, Channel ya Anonymous Admin ka trust score set nahi ho sakta.")
        return
    if target_obj and target_obj.is_bot:
        await msg.reply_text("⚠️ Bots ka trust score set nahi hota.")
        return
    try:
        member = await chat.get_member(target_id)
        if member.user.is_bot:
            await msg.reply_text("⚠️ Bots ka trust score set nahi hota.")
            return
    except TelegramError:
        pass

    if not rest_args:
        await msg.reply_text(usage, parse_mode="HTML")
        return

    new_score = _parse_signed_int(rest_args[0])
    if new_score is None or new_score < MIN_TRUST_SCORE or new_score > MAX_TRUST_SCORE:
        await msg.reply_text(
            f"⚠️ Score ek valid number hona chahiye (<code>{MIN_TRUST_SCORE}</code> se <code>{MAX_TRUST_SCORE}</code> ke beech).",
            parse_mode="HTML",
        )
        return

    key = (chat.id, target_id)
    old_score = core.USER_TRUST[key]
    core.USER_TRUST[key] = new_score
    core.clear_trust_dirty(key)

    clear_wl = new_score > core.WATCHLIST_THRESHOLD
    if clear_wl:
        core.WATCHLIST_PROMPT_OPEN[key] = False
        core.WATCHLIST_COOLDOWN[key] = 0
    await repo.save_user_trust(chat.id, target_id, new_score, 0 if clear_wl else None)

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    detail = f"{old_score} -> {new_score}"
    asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "settrust", detail))
    asyncio.create_task(send_log(context.bot, chat, admin, "settrust", target_obj or target_id, detail))

    badge = _trust_badge_emoji(new_score)
    await msg.reply_text(
        f"✅ {display_target(target_id, label)} ka Trust Score update ho gaya: "
        f"<code>{old_score}</code> → <code>{new_score}</code> ({badge}, DB synced).",
        parse_mode="HTML",
    )


async def resettrust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, _, _ = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/resettrust</code>\n"
        "• <code>/resettrust @username</code>\n"
        "• <code>/resettrust 123456789</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return
    if target_id == chat.id or target_id == context.bot.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Bot, Channel ya Anonymous Admin ka trust score reset nahi ho sakta.")
        return

    key = (chat.id, target_id)
    old_score = core.USER_TRUST[key]
    core.USER_TRUST[key] = 0
    core.clear_trust_dirty(key)
    core.WATCHLIST_PROMPT_OPEN[key] = False
    core.WATCHLIST_COOLDOWN[key] = 0
    await repo.save_user_trust(chat.id, target_id, 0, 0)

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    detail = f"{old_score} -> 0"
    asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "resettrust", detail))
    asyncio.create_task(send_log(context.bot, chat, admin, "resettrust", target_obj or target_id, detail))

    await msg.reply_text(
        f"✅ {display_target(target_id, label)} ka Trust Score reset ho gaya: "
        f"<code>{old_score}</code> → <code>0</code> (🟡 Neutral, DB synced).",
        parse_mode="HTML",
    )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("antispam", antispam_cmd))
    app.add_handler(CommandHandler("allow", allow_cmd))
    app.add_handler(CommandHandler("reportspam", reportspam_cmd))
    app.add_handler(CommandHandler("spamwords", spamwords_cmd))
    app.add_handler(CommandHandler("rmspamword", rmspamword_cmd))
    app.add_handler(CommandHandler("trust", trust_cmd))
    app.add_handler(CommandHandler("settrust", settrust_cmd))
    app.add_handler(CommandHandler("resettrust", resettrust_cmd))
    app.add_handler(CallbackQueryHandler(watchers.raid_permission_callback, pattern="^raid_"))
    app.add_handler(CallbackQueryHandler(watchers.watchlist_callback, pattern="^wl_"))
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
