import asyncio
import re
import time
from datetime import timedelta
from html import escape
from telegram import Update, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import ContextTypes, ApplicationHandlerStop
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.modules.approved import is_approved
from vexena.antispam import core
from vexena.utils.helpers import (
    ANON_ADMIN_ID,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
    is_anon_admin_message,
)

PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}


async def raid_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or not msg.new_chat_members or not core.is_enabled(chat.id):
        return

    now = time.time()
    for member in msg.new_chat_members:
        if (
            not member.is_bot
            and not is_approved(chat.id, member.id)
            and core.USER_TRUST.get((chat.id, member.id), 0) <= core.WATCHLIST_THRESHOLD
        ):
            await core.notify_admins_watchlist(context.bot, chat, member, "Watchlist user rejoined group")

    if (
        now < core.RAID_COOLDOWN_UNTIL.get(chat.id, 0)
        or now < core.RAID_LOCK_UNTIL.get(chat.id, 0)
        or core.RAID_PROMPT_OPEN.get(chat.id, False)
    ):
        return

    if len(core.JOIN_TRACKER) > 500:
        core.JOIN_TRACKER.clear()

    joins = core.JOIN_TRACKER[chat.id]
    for _ in msg.new_chat_members:
        joins.append(now)

    if len(joins) >= core.RAID_JOIN_LIMIT and (now - joins[0]) <= core.RAID_WINDOW:
        joins.clear()
        core.RAID_PROMPT_OPEN[chat.id] = True
        asyncio.create_task(
            send_log(
                context.bot,
                chat,
                core.SYSTEM_ACTOR,
                "raid_alert",
                None,
                f"{core.RAID_JOIN_LIMIT}+ joins in {int(core.RAID_WINDOW)}s — awaiting admin decision",
            )
        )
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Haan, Lock Karo (5m)", callback_data=f"raid_yes_{chat.id}"),
            InlineKeyboardButton("❌ Nahi, Ignore Karo", callback_data=f"raid_no_{chat.id}"),
        ]])
        try:
            await chat.send_message(
                "🚨 <b>Possible Raid Detected!</b>\n"
                "10 second mein <b>5+ naye users</b> join hue hain.\n\n"
                "Owner / Admin batao: Kya <b>Raid Shield (5 min lockdown)</b> enable karein?",
                parse_mode="HTML",
                reply_markup=keyboard,
            )
        except TelegramError:
            core.RAID_PROMPT_OPEN[chat.id] = False


async def raid_permission_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.message or not query.data:
        return
    user, chat = query.from_user, query.message.chat
    try:
        member = await chat.get_member(user.id)
        if member.status not in ("administrator", "creator"):
            await query.answer("Sirf Owner ya Admin yeh button daba sakte hain!", show_alert=True)
            return
    except TelegramError:
        await query.answer("Permission check fail hui.", show_alert=True)
        return

    await query.answer()
    core.RAID_PROMPT_OPEN[chat.id] = False
    now = time.time()
    safe_name = escape(user.first_name or "Admin")

    if query.data.startswith("raid_yes_"):
        core.RAID_LOCK_UNTIL[chat.id] = now + 300
        core.RAID_COOLDOWN_UNTIL[chat.id] = 0
        asyncio.create_task(repo.save_raid_state(chat.id, core.RAID_LOCK_UNTIL[chat.id], 0))
        asyncio.create_task(repo.log_action(chat.id, user.id, None, "raid_lock", "Enabled 5m"))
        asyncio.create_task(send_log(context.bot, chat, user, "raid_lock", None, "Raid Shield enabled (5m)"))
        await query.edit_message_text(
            f"🛡 <b>Raid Shield ON</b> ({safe_name} ne approve kiya).\n"
            "Group agle <b>5 minute</b> ke liye locked hai (sirf admins message kar sakte hain).\n"
            "Pehle kholne ke liye: <code>/antispam unlock</code>",
            parse_mode="HTML",
        )
    elif query.data.startswith("raid_no_"):
        core.RAID_LOCK_UNTIL[chat.id] = 0
        core.RAID_COOLDOWN_UNTIL[chat.id] = now + core.RAID_COOLDOWN_SECS
        core.JOIN_TRACKER[chat.id].clear()
        asyncio.create_task(repo.save_raid_state(chat.id, 0, core.RAID_COOLDOWN_UNTIL[chat.id]))
        asyncio.create_task(repo.log_action(chat.id, user.id, None, "raid_ignore", "Cooldown 5m"))
        asyncio.create_task(send_log(context.bot, chat, user, "raid_ignore", None, "Ignored (5m cooldown)"))
        await query.edit_message_text(
            f"Ignored by <b>{safe_name}</b>.\n"
            "Load kam rakhne ke liye agle <b>5 minute</b> tak join-scanning band rahegi.",
            parse_mode="HTML",
        )


async def watchlist_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.message or not query.data:
        return
    admin_user, chat = query.from_user, query.message.chat
    try:
        member = await chat.get_member(admin_user.id)
        if member.status not in ("administrator", "creator"):
            await query.answer("Sirf Owner ya Admin yeh action le sakte hain!", show_alert=True)
            return
    except TelegramError:
        await query.answer("Permission check fail hui.", show_alert=True)
        return

    parts = query.data.split("_")
    if len(parts) != 3 or not (parts[2].isascii() and parts[2].isdigit()):
        await query.answer("Invalid action.", show_alert=True)
        return

    action, target_id = parts[1], int(parts[2])
    if action == "mute" and target_id in {chat.id, context.bot.id} | PROTECTED_IDS:
        await query.answer("Is account ko mute nahi kar sakte.", show_alert=True)
        return

    if action == "mute":
        try:
            t_member = await chat.get_member(target_id)
            if t_member.status in ("administrator", "creator"):
                await query.answer("Target ab Admin/Owner hai, mute nahi kar sakte!", show_alert=True)
                return
        except TelegramError:
            pass

    await query.answer()
    key = (chat.id, target_id)
    core.WATCHLIST_PROMPT_OPEN[key] = False
    cooldown_until = time.time() + core.WATCHLIST_COOLDOWN_SECS
    core.WATCHLIST_COOLDOWN[key] = cooldown_until
    core.clear_trust_dirty(key)
    safe_admin = escape(admin_user.first_name or "Admin")

    if action == "mute":
        asyncio.create_task(repo.save_user_trust(chat.id, target_id, core.USER_TRUST[key], cooldown_until))
        try:
            await chat.restrict_member(
                target_id, ChatPermissions(can_send_messages=False), until_date=timedelta(minutes=30)
            )
            asyncio.create_task(repo.log_action(chat.id, admin_user.id, target_id, "mute", "Watchlist mute 30m"))
            asyncio.create_task(send_log(context.bot, chat, admin_user, "mute", target_id, "Watchlist mute (30m)"))
            await query.edit_message_text(
                f"🔇 User <code>{target_id}</code> ko <b>{safe_admin}</b> ne 30 min ke liye mute kar diya.",
                parse_mode="HTML",
            )
        except TelegramError as e:
            await query.edit_message_text(f"Mute nahi ho paya: {escape(e.message)}", parse_mode="HTML")
    elif action == "ign":
        old_score = core.USER_TRUST[key]
        if old_score < 0:
            core.USER_TRUST[key] = 0
        new_score = core.USER_TRUST[key]
        asyncio.create_task(repo.save_user_trust(chat.id, target_id, new_score, cooldown_until))
        note = f"Ignored; trust {old_score} -> {new_score}"
        asyncio.create_task(repo.log_action(chat.id, admin_user.id, target_id, "watchlist_ignore", note))
        asyncio.create_task(
            send_log(context.bot, chat, admin_user, "watchlist_ignore", target_id, f"{note} (10m alert cooldown)")
        )
        reset_line = (
            f"\n• Trust Score reset: <code>{old_score}</code> → <code>0</code> (Neutral)"
            if old_score < 0
            else ""
        )
        await query.edit_message_text(
            f"✅ Ignored by <b>{safe_admin}</b>{reset_line}\n"
            "Ab clean messages par trust score normally badhega (agle 10 min repeat alert nahi aayega).",
            parse_mode="HTML",
        )


async def spam_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if not msg or not chat or chat.type == "private" or not core.is_enabled(chat.id):
        return
    if not user and not msg.sender_chat:
        return

    # Anonymous Admin, linked channel auto-forwards, aur Telegram system bypass
    if is_anon_admin_message(update) or getattr(msg, "is_automatic_forward", False):
        return
    if user and (user.id == context.bot.id or user.id == TELEGRAM_SERVICE_ID):
        return

    is_channel_sender = bool(msg.sender_chat and msg.sender_chat.id != chat.id)
    if not is_channel_sender and user:
        if is_approved(chat.id, user.id):
            return
        admin_ids, _ = await core.get_cached_admins(chat)
        if user.id in admin_ids:
            return

    now = time.time()
    if now < core.RAID_LOCK_UNTIL.get(chat.id, 0):
        try:
            await msg.delete()
            raise ApplicationHandlerStop
        except TelegramError:
            return

    actor_id = msg.sender_chat.id if is_channel_sender else user.id
    key = (chat.id, actor_id)

    if len(core.FLOOD_TRACKER) > core.MAX_TRACKER_SIZE:
        core.FLOOD_TRACKER.clear()
    if len(core.DUP_TRACKER) > core.MAX_TRACKER_SIZE:
        core.DUP_TRACKER.clear()

    async def _penalize(penalty: int, reason: str):
        if is_channel_sender:
            await core.delete_channel_spam(context.bot, chat, msg, reason)
        else:
            await core.apply_penalty(context.bot, chat, user, msg, key, penalty, reason)
        raise ApplicationHandlerStop

    # 1. Flood Check
    history = core.FLOOD_TRACKER[key]
    history.append(now)
    if len(history) >= core.FLOOD_LIMIT and (now - history[0]) <= core.FLOOD_WINDOW:
        history.clear()
        await _penalize(3, "flooding")

    text = (msg.text or msg.caption or "").strip()
    if not text:
        return

    sample_text = text[:500]
    lower_text = sample_text.lower()
    clean_text = core.normalize_text(sample_text)
    dup_text = core.normalize_dup_text(sample_text)
    wl = core.WHITELIST.get(chat.id)

    # 2. Link Check
    if core.has_unwhitelisted_link(msg, clean_text, wl):
        await _penalize(2, "unauthorized/hidden link")

    # 3. Unicode-Safe Duplicate Check
    if dup_text:
        dup = core.DUP_TRACKER.get(key)
        if dup and dup["text"] == dup_text:
            dup["count"] += 1
            if dup["count"] >= core.DUP_LIMIT:
                await _penalize(2, "duplicate spam")
        else:
            core.DUP_TRACKER[key] = {"text": dup_text, "count": 1}

    # 4. Caps & Emoji Bomb Check
    if core.is_caps_spam(sample_text):
        await _penalize(1, "excessive CAPS spam")

    if core.is_emoji_bomb(sample_text):
        await _penalize(1, "emoji bomb spam")

    # 5. Scam Keywords
    if core.KW_PATTERN and (
        core.KW_PATTERN.search(clean_text)
        or (lower_text != clean_text and core.KW_PATTERN.search(lower_text))
    ):
        words = core.extract_words(clean_text)
        if words:
            core.LEARNED_SPAM_SETS.append(words)
            asyncio.create_task(repo.save_learned_pattern(words))
        await _penalize(3, "suspected spam keyword")

    # 6. Self-Learning Similarity Check
    if core.is_similar_to_learned_spam(clean_text):
        await _penalize(2, "matched learned spam pattern")

    if is_channel_sender:
        return

    if core.USER_TRUST[key] <= core.WATCHLIST_THRESHOLD:
        if now < core.WATCHLIST_COOLDOWN.get(key, 0):
            core.increment_trust(chat.id, user.id, 1)
            return
        await core.notify_admins_watchlist(context.bot, chat, user, "Watchlist user sent a message")
        return

    core.increment_trust(chat.id, user.id, 1)
