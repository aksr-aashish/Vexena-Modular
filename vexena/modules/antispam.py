import asyncio
import math
import time
import uuid
from html import escape
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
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
    is_anon_admin_message,
    is_bot_staff,
    get_owner_log_group_id,
    parse_duration,
    ANON_ADMIN_ID,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
)
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.modules.approved import is_approved
from vexena.modules.users import resolve_target, send_target_error, display_target
from vexena.antispam import core, watchers, ai_review
from vexena.antispam.core import (
    load_db_cache,
    is_enabled,
    ANTISPAM_ENABLED,
    WHITELIST,
    RAID_LOCK_UNTIL,
    RAID_COOLDOWN_UNTIL,
)

PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}
SPAMWORDS_PER_PAGE = 25
DEFAULT_OVERRIDE_MINS = 7 * 1440  # 7 days
MAX_OVERRIDE_MINS = 30 * 1440     # 30 days


def _parse_signed_int(raw: str) -> int | None:
    s = raw.strip()
    body = s[1:] if s.startswith(("-", "+")) else s
    if body.isascii() and body.isdigit():
        return int(s)
    return None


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
    """Koi bhi member reply karke report kar sakta hai:
    - Branch A (existing keyword match): turant delete + group admins ko Mute/Ban/Ignore tag.
    - Branch B (new spam): AI review + Owner Log Group mein Approve/Penalty/Deny queue.
    """
    msg, chat, reporter = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    if not msg.reply_to_message:
        await msg.reply_text(
            "Kisi spam message par reply karke <code>/reportspam</code> likho.",
            parse_mode="HTML",
        )
        return

    target_msg = msg.reply_to_message
    if getattr(target_msg, "is_automatic_forward", False) or (
        target_msg.sender_chat and target_msg.sender_chat.id == chat.id
    ):
        await msg.reply_text("⚠️ Anonymous Admin ya linked channel post ko report nahi kar sakte.")
        return

    reporter_is_anon = is_anon_admin_message(update)
    reporter_id = 0 if reporter_is_anon or not reporter else reporter.id
    reporter_name = (
        "Anonymous Admin" if reporter_is_anon or not reporter else (reporter.first_name or str(reporter_id))
    )

    is_channel_sender = bool(target_msg.sender_chat and target_msg.sender_chat.id != chat.id)
    target_user = None if is_channel_sender else target_msg.from_user

    if not is_channel_sender:
        if not target_user or target_user.is_bot or target_user.id == context.bot.id or target_user.id in PROTECTED_IDS:
            await msg.reply_text("⚠️ Bots ya system messages report nahi kar sakte.")
            return
        if reporter_id and target_user.id == reporter_id:
            await msg.reply_text("⚠️ Apne khud ke message ko report nahi kar sakte.")
            return
        if is_approved(chat.id, target_user.id):
            await msg.reply_text("ℹ️ Yeh user is group mein Approved hai.")
            return
        admin_ids, _ = await core.get_cached_admins(chat)
        if target_user.id in admin_ids:
            await msg.reply_text("⚠️ Group Admin/Owner ke message ko report nahi kar sakte.")
            return

    text = (target_msg.text or target_msg.caption or "").strip()
    if not text:
        await msg.reply_text("⚠️ Is message mein text/caption nahi hai.")
        return

    # Per-user cooldown (Bot Owner/Mods & Anon Admin skip)
    now = time.time()
    if reporter_id and not is_bot_staff(reporter_id):
        last_rep = core.REPORT_USER_COOLDOWN.get(reporter_id, 0.0)
        if (now - last_rep) < core.REPORT_COOLDOWN_SECS:
            wait = int(core.REPORT_COOLDOWN_SECS - (now - last_rep)) + 1
            await msg.reply_text(
                f"⏳ Thoda wait karo — agla <code>/reportspam</code> <code>{wait}s</code> baad kar sakte ho.",
                parse_mode="HTML",
            )
            return

    # -------- BRANCH A: Already matched existing spam keyword --------
    matched_kw = core.match_spam_keyword(text)
    if matched_kw:
        pair = (chat.id, target_msg.message_id)
        if pair in core.MATCHED_REPORT_SEEN:
            await msg.reply_text("ℹ️ Yeh spam message pehle hi handle ho raha hai.")
            return
        core.MATCHED_REPORT_SEEN.append(pair)
        if reporter_id:
            core.REPORT_USER_COOLDOWN[reporter_id] = now

        try:
            await target_msg.delete()
        except TelegramError:
            pass

        asyncio.create_task(
            repo.log_action(
                chat.id,
                reporter_id,
                target_user.id if target_user else None,
                "reportspam_match",
                f"Matched: {matched_kw[:60]}",
            )
        )
        asyncio.create_task(
            send_log(
                context.bot,
                chat,
                reporter if not reporter_is_anon else None,
                "reportspam_match",
                target_user,
                f"Deleted matched keyword: {matched_kw[:60]}",
            )
        )
        if is_channel_sender:
            ch_title = target_msg.sender_chat.title or str(target_msg.sender_chat.id)
            await msg.reply_text(
                f"🚨 <b>Known Spam Deleted!</b>\n"
                f"• <b>Channel:</b> {escape(ch_title)}\n"
                f"• <b>Keyword:</b> <code>{escape(matched_kw[:60])}</code>",
                parse_mode="HTML",
            )
        else:
            await core.notify_admins_matched_spam(
                context.bot, chat, target_user, matched_kw, reporter_name
            )
        return

    # -------- BRANCH B: New spam -> AI review + Owner Log Group queue --------
    owner_log_id = get_owner_log_group_id()
    if not owner_log_id:
        await msg.reply_text(
            "⚠️ Global review log group abhi configure nahi hai (<code>OWNER_LOG_GROUP_ID</code>).",
            parse_mode="HTML",
        )
        return

    if await repo.is_message_reported(chat.id, target_msg.message_id):
        await msg.reply_text("ℹ️ Yeh message pehle hi review ke liye bheja ja chuka hai.")
        return

    if reporter_id:
        core.REPORT_USER_COOLDOWN[reporter_id] = now

    report_id = uuid.uuid4().hex[:12]
    target_id = target_msg.sender_chat.id if is_channel_sender else target_user.id
    target_label = (
        f"{target_msg.sender_chat.title or target_id} (Channel)"
        if is_channel_sender
        else (target_user.first_name or str(target_id))
    )

    doc = {
        "report_id": report_id,
        "status": "pending",
        "chat_id": chat.id,
        "chat_title": chat.title or str(chat.id),
        "message_id": target_msg.message_id,
        "reporter_id": reporter_id,
        "reporter_name": reporter_name,
        "target_id": target_id,
        "target_name": target_label,
        "is_channel": is_channel_sender,
        "text": text[:1000],
        "suggested_phrase": "",
        "ai_verdict": "Pending",
        "created_at": now,
    }
    res = await repo.create_spam_report(doc)
    if res == "duplicate":
        await msg.reply_text("ℹ️ Yeh message pehle hi review queue mein hai.")
        return
    if res == "no_db":
        await msg.reply_text("⚠️ MongoDB connected nahi hai — report abhi queue nahi ho sakta.")
        return

    status_msg = await msg.reply_text("🔎 Report AI review aur Owner Log Group mein bhej raha hoon...")

    ai = await ai_review.review_spam_with_gemini(text)
    phrase = ai["phrase"]
    ai_source = "Gemini AI" if ai["source"] == "gemini" else "Local Fallback"

    try:
        from vexena.db import mongo as mongo_mod
        if mongo_mod.mongo_db is not None:
            await mongo_mod.mongo_db.pending_spam_reports.update_one(
                {"report_id": report_id},
                {
                    "$set": {
                        "suggested_phrase": phrase,
                        "ai_verdict": ai["verdict"],
                        "ai_confidence": ai["confidence"],
                        "ai_reason": ai["reason"],
                        "ai_source": ai["source"],
                    }
                },
            )
    except Exception:
        pass

    g_info = (
        "Channel"
        if is_channel_sender
        else f"<code>{core.get_global_score(target_user.id)}</code> ({core.get_trust_badge(core.get_global_score(target_user.id))})"
    )
    phrase_line = f"<code>{escape(phrase)}</code>" if phrase else "<i>None (Normal Chat / review manually)</i>"
    conf_line = f" ({ai['confidence']}%)" if ai["source"] == "gemini" else ""

    review_card = (
        f"📥 <b>New Spam Report — Review Needed</b>\n"
        f"• <b>ID:</b> <code>{report_id}</code>\n"
        f"• <b>Group:</b> {escape(chat.title or str(chat.id))} (<code>{chat.id}</code>)\n"
        f"• <b>Target:</b> {escape(target_label)} (<code>{target_id}</code>) · Global: {g_info}\n"
        f"• <b>Reporter:</b> {escape(reporter_name)} (<code>{reporter_id}</code>)\n\n"
        f"<b>AI Review ({ai_source}):</b> <code>{escape(ai['verdict'])}</code>{conf_line}\n"
        f"• <b>Reason:</b> {escape(ai['reason'])}\n"
        f"• <b>Suggested Phrase:</b> {phrase_line}\n\n"
        f"<b>Message:</b>\n<blockquote>{escape(text[:600])}</blockquote>"
    )

    buttons = []
    if phrase:
        buttons.append([InlineKeyboardButton("✅ Approve Word", callback_data=f"srev_ok_{report_id}")])
        if not is_channel_sender:
            buttons.append([
                InlineKeyboardButton("🚨 Approve + Penalty (-3)", callback_data=f"srev_pen_{report_id}")
            ])
    buttons.append([InlineKeyboardButton("❌ Deny", callback_data=f"srev_no_{report_id}")])

    try:
        await context.bot.send_message(
            owner_log_id,
            review_card,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(buttons),
        )
        try:
            await status_msg.edit_text(
                "✅ <b>Report sent for review!</b>\n"
                f"• <b>Report ID:</b> <code>{report_id}</code>\n"
                "<i>Owner / Bot Mods approve karenge tabhi yeh global spam list mein add hoga.</i>",
                parse_mode="HTML",
            )
        except TelegramError:
            pass
    except TelegramError as e:
        try:
            await status_msg.edit_text(
                f"⚠️ Report DB mein save ho gaya par Owner Log Group mein send nahi hua: {escape(e.message)}",
                parse_mode="HTML",
            )
        except TelegramError:
            pass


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

    asyncio.create_task(repo.log_action(chat.id, staff.id, None, "rmspamword", f"{phrase} ({source_str})"))
    if chat.type != "private":
        asyncio.create_task(send_log(context.bot, chat, staff, "rmspamword", None, f"Removed: {phrase} ({source_str})"))
    await msg.reply_text(
        f"✅ <code>{escape(phrase)}</code> global spam list se hata diya gaya ({escape(source_str)}).\n"
        f"<i>Ab total keywords: <code>{len(core.SCAM_KEYWORDS)}</code>.</i>",
        parse_mode="HTML",
    )


async def trust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat, msg = update.effective_chat, update.effective_message
    if not msg or not chat:
        return

    has_text_mention = bool(msg.entities and any(e.type == "text_mention" and e.user for e in msg.entities))
    if msg.reply_to_message or context.args or has_text_mention:
        target_id, _, label, _, _ = await resolve_target(update, context)
        if await send_target_error(msg, target_id, label, "Format: <code>/trust</code>, reply, <code>@username</code>, ya ID"):
            return
        if target_id in PROTECTED_IDS or target_id == chat.idurn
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
