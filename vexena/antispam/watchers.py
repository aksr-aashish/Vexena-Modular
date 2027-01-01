import asyncio
import time
from html import escape
from telegram import Update, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import ContextTypes, ApplicationHandlerStop
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.modules.approved import is_approved
from vexena.antispam import ai_review, core
from vexena.antispam.raid import raid_watcher
from vexena.antispam.callbacks import (
    raid_permission_callback,
    anon_verify_callback,
    flood_action_callback,
    watchlist_callback,
    reportspam_group_callback,
    spam_review_callback,
)
from vexena.utils.helpers import (
    TELEGRAM_SERVICE_ID,
    is_anon_admin_message,
    is_bot_staff,
)


async def _handle_flood_mute_and_alert(bot, chat, user, reason: str, deleted_count: int):
    """Flooder ko turant mute karta hai aur admins ko UNMUTE / BAN buttons bhejta hai."""
    muted = False
    try:
        await chat.restrict_member(user.id, ChatPermissions(can_send_messages=False))
        muted = True
    except TelegramError:
        pass

    mentions = await core.get_cached_admin_mentions(chat)
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔊 UNMUTE", callback_data=f"flact_unmute_{user.id}"),
        InlineKeyboardButton("🔨 BAN", callback_data=f"flact_ban_{user.id}"),
    ]])
    status_line = "🔇 <b>Status:</b> Auto-Muted" if muted else "⚠️ <b>Status:</b> Mute failed (check bot rights)"
    try:
        await chat.send_message(
            f"🚨 <b>Flood / Userbot Spam Detected!</b>\n"
            f"• <b>User:</b> {escape(user.first_name or 'User')} (<code>{user.id}</code>)\n"
            f"• <b>Reason:</b> {escape(reason)}\n"
            f"• <b>Deleted:</b> <code>{deleted_count}</code> message(s) (1st kept)\n"
            f"• {status_line}\n\n"
            f"{mentions} — Action choose karein:",
            parse_mode="HTML",
            reply_markup=kb,
        )
    except TelegramError:
        pass


async def spam_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if not msg or not chat or chat.type == "private" or not core.is_enabled(chat.id):
        return
    if not user and not msg.sender_chat:
        return

    if getattr(msg, "is_automatic_forward", False):
        return
    if user and (user.id == context.bot.id or user.id == TELEGRAM_SERVICE_ID):
        return

    is_anon = is_anon_admin_message(update)
    is_channel_sender = bool(msg.sender_chat and msg.sender_chat.id != chat.id)

    if not is_anon and not is_channel_sender and user:
        if is_bot_staff(user.id) or is_approved(chat.id, user.id):
            return
        admin_ids, _ = await core.get_cached_admins(chat)
        if user.id in admin_ids:
            return

    now = time.time()
    if not is_anon and now < core.RAID_LOCK_UNTIL.get(chat.id, 0):
        try:
            await msg.delete()
            raise ApplicationHandlerStop
        except TelegramError:
            return

    actor_id = chat.id if is_anon else (msg.sender_chat.id if is_channel_sender else user.id)
    key = (chat.id, actor_id)

    if len(core.FLOOD_TRACKER) > core.MAX_TRACKER_SIZE:
        core.FLOOD_TRACKER.clear()
    if len(core.DUP_TRACKER) > core.MAX_TRACKER_SIZE:
        core.DUP_TRACKER.clear()

    # Active flood strike: userbot beech mein word change bhi kare to turant delete
    if now < core.FLOOD_STRIKE_UNTIL.get(key, 0.0):
        try:
            await msg.delete()
        except TelegramError:
            pass
        raise ApplicationHandlerStop

    async def _handle_anon_violation(reason: str):
        warned_until = core.ANON_WARN_UNTIL.get(chat.id, 0.0)
        if warned_until > now:
            try:
                await msg.delete()
            except TelegramError:
                pass
            asyncio.create_task(
                send_log(context.bot, chat, core.SYSTEM_ACTOR, "antispam_anon_delete", None, reason)
            )
        else:
            core.ANON_WARN_UNTIL[chat.id] = now + core.ANON_WARN_WINDOW_SECS
            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Confirm Identity", callback_data=f"anonver_{chat.id}")
            ]])
            try:
                await msg.reply_text(
                    f"⚠️ <b>Anonymous Admin Warning</b>\n"
                    f"Reason: <i>{escape(reason)}</i>\n\n"
                    "Kripya neeche button daba kar apni identity confirm karein. "
                    "Bina identity bataye agla violation wala message seedha delete kar diya jaayega.",
                    parse_mode="HTML",
                    reply_markup=kb,
                )
            except TelegramError:
                pass
        raise ApplicationHandlerStop

    async def _penalize_spam(penalty: int, reason: str):
        if is_anon:
            await _handle_anon_violation(reason)
        if is_channel_sender:
            await core.delete_channel_spam(context.bot, chat, msg, reason)
        else:
            await core.apply_penalty(context.bot, chat, user, msg, key, penalty, reason)
        raise ApplicationHandlerStop

    async def _handle_abuse(reason: str):
        if is_anon:
            await _handle_anon_violation(reason)
        if is_channel_sender:
            await core.delete_channel_spam(context.bot, chat, msg, reason)
            raise ApplicationHandlerStop

        warn_until = core.ABUSE_WARN_UNTIL.get(key, 0.0)
        if warn_until > now:
            await core.apply_penalty(context.bot, chat, user, msg, key, 1, f"{reason} (repeat)")
        else:
            core.ABUSE_WARN_UNTIL[key] = now + core.ABUSE_WARN_WINDOW_SECS
            try:
                await msg.delete()
            except TelegramError:
                pass
            asyncio.create_task(
                send_log(context.bot, chat, core.SYSTEM_ACTOR, "abuse_warn", user, f"{reason} (1st warn, 24h)")
            )
            try:
                await chat.send_message(
                    f"⚠️ {escape(user.first_name or 'User')}, <b>severe abuse</b> allowed nahi hai — "
                    "message delete kar diya gaya (1st warning). Agle <b>24h</b> mein dobara hua to "
                    "Global Trust <code>-1</code> katega.",
                    parse_mode="HTML",
                )
            except TelegramError:
                pass
        raise ApplicationHandlerStop

    text = (msg.text or msg.caption or "").strip()
    sample_text = text[:500] if text else ""
    dup_text = core.normalize_dup_text(sample_text) if sample_text else ""

    # 1. Smart Userbot Flood Check (1st message kept, all others deleted + mute + admin buttons)
    history = core.FLOOD_TRACKER[key]
    history.append((now, msg.message_id, dup_text, len(sample_text)))

    same_recent = [h for h in history if dup_text and h[2] == dup_text and (now - h[0]) <= core.SAME_FLOOD_WINDOW]
    long_recent = [h for h in history if h[3] >= core.LONG_MSG_MIN_CHARS and (now - h[0]) <= core.LONG_FLOOD_WINDOW]
    burst_recent = [h for h in history if (now - h[0]) <= core.BURST_FLOOD_WINDOW]

    flood_reason = None
    relevant_msgs = []
    if len(same_recent) >= core.SAME_FLOOD_LIMIT:
        flood_reason = f"same-message flood ({len(same_recent)}x in {int(core.SAME_FLOOD_WINDOW)}s)"
        relevant_msgs = [h for h in history if (now - h[0]) <= core.SAME_FLOOD_WINDOW]
    elif len(long_recent) >= core.LONG_FLOOD_LIMIT:
        flood_reason = f"long-message flood ({len(long_recent)}x in {int(core.LONG_FLOOD_WINDOW)}s)"
        relevant_msgs = [h for h in history if (now - h[0]) <= core.LONG_FLOOD_WINDOW]
    elif len(burst_recent) >= core.BURST_FLOOD_LIMIT:
        flood_reason = f"userbot burst flood ({len(burst_recent)}x in {int(core.BURST_FLOOD_WINDOW)}s)"
        relevant_msgs = burst_recent

    if flood_reason:
        core.FLOOD_STRIKE_UNTIL[key] = now + core.FLOOD_STRIKE_SECS
        # Keep ONLY the 1st message; delete all subsequent messages (even if words changed)
        to_delete = [mid for _, mid, _, _ in relevant_msgs[1:]]
        history.clear()
        deleted_count = 0
        for mid in to_delete:
            try:
                await context.bot.delete_message(chat_id=chat.id, message_id=mid)
                deleted_count += 1
            except TelegramError:
                pass
        if is_anon:
            await _handle_anon_violation(flood_reason)
        if is_channel_sender:
            await core.delete_channel_spam(context.bot, chat, msg, flood_reason)
            raise ApplicationHandlerStop

        await core.apply_penalty(context.bot, chat, user, msg, key, 3, flood_reason)
        await _handle_flood_mute_and_alert(context.bot, chat, user, flood_reason, deleted_count)
        raise ApplicationHandlerStop

    if not text:
        return

    kw_text = text[:2000]
    clean_text = core.normalize_text(sample_text)
    wl = core.WHITELIST.get(chat.id)

    # 2. Severe Abuse Check (separate from spam)
    if core.match_severe_abuse(sample_text):
        await _handle_abuse("severe abuse")

    # 3. Link Check
    has_link = core.has_unwhitelisted_link(msg, clean_text, wl)
    if has_link:
        await _penalize_spam(2, "unauthorized/hidden link")

    # 4. Smart Duplicate Check (hi/ok -> 10x, medium -> 5x, long para/link -> 3x)
    if dup_text:
        limit = core.get_dup_limit(dup_text, has_link=has_link)
        dup = core.DUP_TRACKER.get(key)
        if dup and dup["text"] == dup_text:
            dup["count"] += 1
            if dup["count"] >= limit:
                await _penalize_spam(2, f"duplicate spam ({limit}x)")
        else:
            core.DUP_TRACKER[key] = {"text": dup_text, "count": 1}

    # 5. Caps & Emoji Bomb Check
    if core.is_caps_spam(sample_text):
        await _penalize_spam(1, "excessive CAPS spam")

    if core.is_emoji_bomb(sample_text):
        await _penalize_spam(1, "emoji bomb spam")

    # 6. Scam Keywords & Learned Pattern Check
    if core.match_spam_keyword(kw_text):
        words = core.extract_words(clean_text)
        if words:
            core.LEARNED_SPAM_SETS.append(words)
            asyncio.create_task(repo.save_learned_pattern(words))
        await _penalize_spam(3, "suspected spam keyword")

    if core.is_similar_to_learned_spam(clean_text):
        await _penalize_spam(2, "matched learned spam pattern")

    # 7. AI Fallback Verdict (sirf suspicious messages par)
    if core.is_suspicious_for_ai(sample_text):
        ai_res = await ai_review.review_spam_with_gemini(sample_text)
        verdict = ai_res.get("verdict")
        if verdict == "Severe Abuse":
            await _handle_abuse("AI detected severe abuse")
        elif verdict in ("Likely Scam", "Likely Spam"):
            await _penalize_spam(2, f"AI detected {verdict.lower()}")

    if is_anon or is_channel_sender:
        return

    eff_score, is_ovr, _ = core.get_effective_trust(chat.id, user.id, now)
    if eff_score <= core.WATCHLIST_THRESHOLD:
        if now >= core.WATCHLIST_COOLDOWN.get(key, 0):
            await core.notify_admins_watchlist(context.bot, chat, user, "Watchlist user sent a message")
        return

    if not is_ovr:
        await core.maybe_recover_global_trust(user.id, now)


__all__ = [
    "raid_watcher",
    "raid_permission_callback",
    "anon_verify_callback",
    "flood_action_callback",
    "watchlist_callback",
    "reportspam_group_callback",
    "spam_review_callback",
    "spam_watcher",
]
