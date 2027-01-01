import asyncio
import time
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import ContextTypes
from vexena.modules.logs import send_log
from vexena.modules.approved import is_approved
from vexena.antispam import core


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
