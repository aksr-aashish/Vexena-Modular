import asyncio
import logging
import time
from html import escape
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.antispam import trust

logger = logging.getLogger(__name__)
SYSTEM_ACTOR = "AntiSpam System"
ADMIN_CACHE: dict[int, tuple[float, set[int], list[tuple[int, str]]]] = {}
ADMIN_CACHE_TTL = 300


async def get_cached_admins(chat) -> tuple[set[int], list[tuple[int, str]]]:
    now = time.monotonic()
    cached = ADMIN_CACHE.get(chat.id)
    if cached and (now - cached[0]) < ADMIN_CACHE_TTL:
        return cached[1], cached[2]
    try:
        raw_admins = await chat.get_administrators()
        admin_ids = {m.user.id for m in raw_admins}
        admins_list = [(m.user.id, m.user.first_name or "Admin") for m in raw_admins if not m.user.is_bot]
        ADMIN_CACHE[chat.id] = (now, admin_ids, admins_list)
        return admin_ids, admins_list
    except TelegramError:
        return set(), []


async def get_cached_admin_mentions(chat) -> str:
    _, admins = await get_cached_admins(chat)
    if not admins:
        return "Admins"
    return " ".join(f"<a href='tg://user?id={uid}'>{escape(name)}</a>" for uid, name in admins[:5])


async def notify_admins_watchlist(bot, chat, user, trigger: str):
    key = (chat.id, user.id)
    now = time.time()
    eff_score, is_ovr, _ = trust.get_effective_trust(chat.id, user.id, now)
    if is_ovr and eff_score > trust.WATCHLIST_THRESHOLD:
        return
    if now < trust.WATCHLIST_COOLDOWN.get(key, 0) or trust.WATCHLIST_PROMPT_OPEN.get(key, False):
        return

    trust.WATCHLIST_PROMPT_OPEN[key] = True
    g_score = trust.get_global_score(user.id)
    badge = trust.get_trust_badge(g_score)
    mentions = await get_cached_admin_mentions(chat)
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔇 Mute (30m)", callback_data=f"wl_mute_{user.id}"),
            InlineKeyboardButton("🔨 Ban", callback_data=f"wl_ban_{user.id}"),
        ],
        [InlineKeyboardButton("✅ Ignore (24h local)", callback_data=f"wl_ign_{user.id}")],
    ])

    asyncio.create_task(
        send_log(bot, chat, SYSTEM_ACTOR, "watchlist_alert", user, f"{trigger} (Global Trust: {g_score})")
    )
    try:
        await chat.send_message(
            f"⚠️ <b>Watchlist Alert</b>\n"
            f"• <b>User:</b> {escape(user.first_name or 'User')} (<code>{user.id}</code>)\n"
            f"• <b>Global Trust:</b> <code>{g_score}</code> ({badge})\n"
            f"• <b>Trigger:</b> {escape(trigger)}\n\n"
            f"{mentions} — Mute (30m), Ban ya is group mein 24h Ignore karein?",
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    except TelegramError:
        trust.WATCHLIST_PROMPT_OPEN[key] = False


async def notify_admins_matched_spam(bot, chat, user, matched_kw: str, reporter_name: str):
    mentions = await get_cached_admin_mentions(chat)
    g_score = trust.get_global_score(user.id)
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔇 Mute (30m)", callback_data=f"srgrp_mute_{user.id}"),
            InlineKeyboardButton("🔨 Ban", callback_data=f"srgrp_ban_{user.id}"),
        ],
        [InlineKeyboardButton("✅ Ignore", callback_data=f"srgrp_ign_{user.id}")],
    ])
    try:
        await chat.send_message(
            f"🚨 <b>Known Spam Deleted (via /reportspam)</b>\n"
            f"• <b>User:</b> {escape(user.first_name or 'User')} (<code>{user.id}</code>)\n"
            f"• <b>Matched Keyword:</b> <code>{escape(matched_kw[:60])}</code>\n"
            f"• <b>Global Trust:</b> <code>{g_score}</code> ({trust.get_trust_badge(g_score)})\n"
            f"• <b>Reported By:</b> {escape(reporter_name)}\n\n"
            f"{mentions} — Action choose karein:",
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    except TelegramError:
        pass


async def delete_channel_spam(bot, chat, msg, reason: str):
    ch = msg.sender_chat
    ch_label = f"{ch.title or ch.id} ({ch.id})" if ch else "External Channel"
    try:
        await msg.delete()
    except TelegramError:
        pass
    asyncio.create_task(repo.log_action(chat.id, 0, None, "antispam", f"{reason} (Channel: {ch_label})"))
    asyncio.create_task(send_log(bot, chat, SYSTEM_ACTOR, "antispam", None, f"{reason} (Channel: {ch_label})"))


async def apply_penalty(bot, chat, user, msg, key, penalty: int, reason: str):
    # 1. Message DELETE sabse pehle (DB/DNS glitch se rukega nahi)
    try:
        await msg.delete()
    except TelegramError:
        pass

    # 2. Trust penalty safely lagao (DB fail ho to RAM fallback)
    try:
        g_score, applied = await trust.apply_capped_global_penalty(chat.id, user.id, penalty)
    except Exception as e:
        logger.warning("apply_capped_global_penalty DB failed, using RAM fallback: %s", e)
        rec = trust.get_global_record(user.id)
        now = time.time()
        rec["recovery_paused_until"] = max(rec["recovery_paused_until"], now + trust.PENALTY_RECOVERY_PAUSE_SECS)
        applied = min(penalty, trust.MAX_DAILY_PENALTY_PER_GROUP)
        rec["score"] = trust.clamp_trust(rec["score"] - applied)
        g_score = rec["score"]

    cap_note = "" if applied >= penalty else " (daily group cap hit)"

    asyncio.create_task(
        repo.log_action(chat.id, 0, user.id, "antispam", f"{reason} (global: {g_score}, -{applied}{cap_note})")
    )
    asyncio.create_task(
        send_log(bot, chat, SYSTEM_ACTOR, "antispam", user, f"{reason} (Global Trust: {g_score}, -{applied}{cap_note})")
    )

    eff_score, is_ovr, _ = trust.get_effective_trust(chat.id, user.id)
    if eff_score <= trust.WATCHLIST_THRESHOLD:
        await notify_admins_watchlist(bot, chat, user, reason)
    else:
        ovr_note = " · Temp override active" if is_ovr else ""
        try:
            await chat.send_message(
                f"🛡 {escape(user.first_name or 'User')}, {escape(reason)} — message delete kar diya gaya "
                f"(Global Trust: <code>{g_score}</code>{ovr_note}).",
                parse_mode="HTML",
            )
        except TelegramError:
            pass
