import asyncio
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
    is_bot_staff,
)

PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}


async def raid_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or not msg.new_chat_members or not core.is_enabled(chat.id):
        return

    now = time.time()
    for member in msg.new_chat_members:
        if member.is_bot or is_approved(chat.id, member.id):
            continue
        eff_score, _, _ = core.get_effective_trust(chat.id, member.id, now)
        if eff_score <= core.WATCHLIST_THRESHOLD:
            await core.notify_admins_watchlist(context.bot, chat, member, "Watchlist user joined group")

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


async def _handle_group_mod_callback(update: Update, context: ContextTypes.DEFAULT_TYPE, is_watchlist: bool):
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
    if action in ("mute", "ban") and target_id in {chat.id, context.bot.id, admin_user.id} | PROTECTED_IDS:
        await query.answer("Is account par yeh action nahi le sakte.", show_alert=True)
        return

    if action in ("mute", "ban"):
        try:
            t_member = await chat.get_member(target_id)
            if t_member.status in ("administrator", "creator"):
                await query.answer("Target ab Admin/Owner hai, action nahi le sakte!", show_alert=True)
                return
        except TelegramError:
            pass

    await query.answer()
    key = (chat.id, target_id)
    safe_admin = escape(admin_user.first_name or "Admin")
    tag = "Watchlist" if is_watchlist else "ReportSpam"

    if is_watchlist:
        core.WATCHLIST_PROMPT_OPEN[key] = False
        cooldown_until = time.time() + core.WATCHLIST_COOLDOWN_SECS
        core.WATCHLIST_COOLDOWN[key] = cooldown_until
        asyncio.create_task(repo.save_watchlist_cooldown(chat.id, target_id, cooldown_until))

    if action == "mute":
        try:
            await chat.restrict_member(
                target_id, ChatPermissions(can_send_messages=False), until_date=timedelta(minutes=30)
            )
            asyncio.create_task(repo.log_action(chat.id, admin_user.id, target_id, "mute", f"{tag} mute 30m"))
            asyncio.create_task(send_log(context.bot, chat, admin_user, "mute", target_id, f"{tag} mute (30m)"))
            await query.edit_message_text(
                f"🔇 User <code>{target_id}</code> ko <b>{safe_admin}</b> ne 30 min ke liye mute kar diya.",
                parse_mode="HTML",
            )
        except TelegramError as e:
            await query.edit_message_text(f"Mute nahi ho paya: {escape(e.message)}", parse_mode="HTML")
    elif action == "ban":
        try:
            await chat.ban_member(target_id)
            asyncio.create_task(repo.log_action(chat.id, admin_user.id, target_id, "ban", f"{tag} ban"))
            asyncio.create_task(send_log(context.bot, chat, admin_user, "ban", target_id, f"{tag} ban"))
            await query.edit_message_text(
                f"🔨 User <code>{target_id}</code> ko <b>{safe_admin}</b> ne ban kar diya.",
                parse_mode="HTML",
            )
        except TelegramError as e:
            await query.edit_message_text(f"Ban nahi ho paya: {escape(e.message)}", parse_mode="HTML")
    elif action == "ign":
        if is_watchlist:
            g_score = core.get_global_score(target_id)
            await core.set_temp_override(chat.id, target_id, 0, core.IGNORE_OVERRIDE_SECS, admin_user.id)
            note = f"Ignored; 24h local temp override 0 (global unchanged: {g_score})"
            asyncio.create_task(repo.log_action(chat.id, admin_user.id, target_id, "watchlist_ignore", note))
            asyncio.create_task(send_log(context.bot, chat, admin_user, "watchlist_ignore", target_id, note))
            await query.edit_message_text(
                f"✅ Ignored by <b>{safe_admin}</b>\n"
                f"• Is group mein <b>24h temp score <code>0</code></b> laga diya gaya.\n"
                f"• Global Trust unchanged: <code>{g_score}</code> (baaki groups par wahi lagu rahega).",
                parse_mode="HTML",
            )
        else:
            asyncio.create_task(
                repo.log_action(chat.id, admin_user.id, target_id, "reportspam_ignore", "Known spam alert ignored")
            )
            asyncio.create_task(
                send_log(context.bot, chat, admin_user, "reportspam_ignore", target_id, "Known spam alert ignored")
            )
            await query.edit_message_text(
                f"✅ Alert ignored by <b>{safe_admin}</b> (global score &amp; keywords unchanged).",
                parse_mode="HTML",
            )


async def watchlist_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _handle_group_mod_callback(update, context, is_watchlist=True)


async def reportspam_group_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _handle_group_mod_callback(update, context, is_watchlist=False)


async def spam_review_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """OWNER_LOG_GROUP_ID mein /reportspam ke Approve / Approve+Penalty / Deny buttons."""
    query = update.callback_query
    if not query or not query.message or not query.data:
        return

    staff = query.from_user
    if not staff or not is_bot_staff(staff.id):
        await query.answer("Sirf Bot Owner ya Bot Mods yeh button daba sakte hain!", show_alert=True)
        return

    parts = query.data.split("_", 2)
    if len(parts) != 3:
        await query.answer("Invalid report action.", show_alert=True)
        return

    action, report_id = parts[1], parts[2]
    if action not in ("ok", "pen", "no"):
        await query.answer("Invalid action.", show_alert=True)
        return

    existing = await repo.get_spam_report(report_id)
    if not existing:
        await query.answer("Report record DB mein nahi mila.", show_alert=True)
        return
    if existing.get("status") != "pending":
        await query.answer(f"Yeh report pehle hi '{existing.get('status')}' ho chuka hai.", show_alert=True)
        return

    phrase = str(existing.get("suggested_phrase") or "").strip().lower()
    new_status = "denied" if action == "no" else ("approved_penalty" if action == "pen" else "approved")
    resolved = await repo.resolve_spam_report(report_id, new_status, staff.id, phrase if action != "no" else "")
    if not resolved:
        await query.answer("Kisi aur mod ne abhi-abhi decide kar diya.", show_alert=True)
        return

    await query.answer()
    staff_name = escape(staff.first_name or str(staff.id))
    src_chat_id = int(resolved.get("chat_id") or 0)
    target_id = resolved.get("target_id")
    is_channel = bool(resolved.get("is_channel"))
    preview = escape(str(resolved.get("text") or "")[:300])

    try:
        if action == "no":
            asyncio.create_task(
                repo.log_action(src_chat_id, staff.id, target_id, "reportspam_deny", f"Report {report_id}")
            )
            await query.edit_message_text(
                f"❌ <b>Spam Report DENIED</b>\n"
                f"• <b>Report ID:</b> <code>{escape(report_id)}</code>\n"
                f"• <b>By:</b> {staff_name} (<code>{staff.id}</code>)\n"
                f"• <b>Message:</b> <blockquote>{preview}</blockquote>\n"
                "<i>Global keyword list aur trust score untouched rahe.</i>",
                parse_mode="HTML",
            )
            return

        # Approve / Approve + Penalty
        kw_added = core.save_new_spam_phrase(phrase) if phrase else False
        words = core.extract_words(str(resolved.get("text") or "")[:500])
        if words:
            core.LEARNED_SPAM_SETS.append(words)
            asyncio.create_task(repo.save_learned_pattern(words))

        kw_line = (
            f"<code>{escape(phrase)}</code> (added globally ✅)"
            if kw_added
            else (f"<code>{escape(phrase)}</code> (already present)" if phrase else "<i>None</i>")
        )

        penalty_line = ""
        if action == "pen":
            if target_id and not is_channel and target_id not in PROTECTED_IDS:
                old_g = core.get_global_score(int(target_id))
                new_g = await core.set_global_score(
                    int(target_id), old_g - 3, pause_for_secs=core.PENALTY_RECOVERY_PAUSE_SECS
                )
                penalty_line = (
                    f"\n• <b>Global Penalty:</b> <code>{old_g}</code> → <code>{new_g}</code> "
                    f"({core.get_trust_badge(new_g)}, 24h recovery pause)"
                )
            else:
                penalty_line = "\n• <b>Global Penalty:</b> Skipped (channel / protected sender)"

        asyncio.create_task(
            repo.log_action(
                src_chat_id,
                staff.id,
                target_id if not is_channel else None,
                "reportspam_approve" if action == "ok" else "reportspam_approve_pen",
                f"{phrase} (report {report_id})",
            )
        )
        title = "🚨 <b>Approved + Global Penalty (-3)</b>" if action == "pen" else "✅ <b>Spam Word Approved</b>"
        await query.edit_message_text(
            f"{title}\n"
            f"• <b>Report ID:</b> <code>{escape(report_id)}</code>\n"
            f"• <b>Keyword:</b> {kw_line}{penalty_line}\n"
            f"• <b>By:</b> {staff_name} (<code>{staff.id}</code>)\n"
            f"• <b>Message:</b> <blockquote>{preview}</blockquote>",
            parse_mode="HTML",
        )
    except TelegramError:
        pass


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
    kw_text = text[:2000]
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

    # 5. Scam Keywords (up to 2000 chars)
    if core.match_spam_keyword(kw_text):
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

    # Effective score check (override active ho to local ignore/score obey hoga)
    eff_score, is_ovr, _ = core.get_effective_trust(chat.id, user.id, now)
    if eff_score <= core.WATCHLIST_THRESHOLD:
        if now >= core.WATCHLIST_COOLDOWN.get(key, 0):
            await core.notify_admins_watchlist(context.bot, chat, user, "Watchlist user sent a message")
        return

    # Global slow recovery (sirf jab temp override active na ho; 6h mein max +1, spam ke baad 24h pause)
    if not is_ovr:
        await core.maybe_recover_global_trust(user.id, now)
