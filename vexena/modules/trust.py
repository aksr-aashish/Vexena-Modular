import asyncio
import time
from html import escape
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import (
    is_group_admin,
    is_anon_admin_message,
    is_bot_staff,
    parse_duration,
    ANON_ADMIN_ID,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
)
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.modules.users import resolve_target, send_target_error, display_target
from vexena.antispam import core

PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}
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


async def trust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat, msg = update.effective_chat, update.effective_message
    if not msg or not chat:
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

    g_score = core.get_global_score(target_id)
    lines = [f"🛡 {who}", f"• <b>Global Trust:</b> <code>{g_score}</code> ({core.get_trust_badge_emoji(g_score)})"]

    if chat.type != "private":
        ovr = core.get_trust_override(chat.id, target_id)
        if ovr is not None:
            o_score, expires_at = ovr
            left = core.format_time_left(expires_at - time.time())
            lines.append(
                f"• <b>Is Group Mein Temp:</b> <code>{o_score}</code> "
                f"({core.get_trust_badge_emoji(o_score)}, <code>{left}</code> baaki)"
            )

    await msg.reply_text("\n".join(lines), parse_mode="HTML")


async def settrust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Group admin sirf APNE group ke liye temp override (0..10) set karta hai; global score untouched rehta hai."""
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, rest_args, _ = await resolve_target(update, context)
    usage = (
        "Format (sirf is group ke liye Temp Override):\n"
        "• Reply karke <code>/settrust &lt;0..10&gt; [time]</code>\n"
        "• <code>/settrust @username &lt;0..10&gt; [time]</code>\n"
        "Example: <code>/settrust @user 5 7d</code> (default <code>7d</code>, max <code>30d</code>)\n"
        "<i>Global score untouched rehta hai!</i>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return
    if target_id == chat.id or target_id == context.bot.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Bot, Channel ya Anonymous Admin ka trust score set nahi ho sakta.")
        return
    if target_obj and target_obj.is_bot:
        await msg.reply_text("⚠️ Bots ka trust score set nahi hota.")
        return
    if not rest_args:
        await msg.reply_text(usage, parse_mode="HTML")
        return

    score = _parse_signed_int(rest_args[0])
    if score is None or score < 0 or score > core.TRUST_MAX:
        await msg.reply_text(
            f"⚠️ Group temp override sirf <code>0</code> se <code>{core.TRUST_MAX}</code> ke beech set ho sakta hai "
            "(global score girane ke liye allowed nahi).",
            parse_mode="HTML",
        )
        return

    mins = DEFAULT_OVERRIDE_MINS
    if len(rest_args) > 1:
        parsed = parse_duration(rest_args[1])
        if parsed is None or parsed < 60 or parsed > MAX_OVERRIDE_MINS:
            await msg.reply_text(
                "⚠️ Duration <code>1h</code> se <code>30d</code> ke beech rakho (e.g. <code>12h</code>, <code>3d</code>, <code>7d</code>).",
                parse_mode="HTML",
            )
            return
        mins = parsed

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    await core.set_temp_override(chat.id, target_id, score, mins * 60, admin_id)
    dur_label = core.format_time_left(mins * 60)
    g_score = core.get_global_score(target_id)

    detail = f"Temp override {score} for {dur_label} (global: {g_score})"
    asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "settrust_temp", detail))
    asyncio.create_task(send_log(context.bot, chat, admin, "settrust_temp", target_obj or target_id, detail))

    await msg.reply_text(
        f"✅ {display_target(target_id, label)} par is group ke liye <b>Temp Override</b> set ho gaya:\n"
        f"• <b>Temp Score:</b> <code>{score}</code> ({core.get_trust_badge_emoji(score)}) — <code>{dur_label}</code>\n"
        f"• <b>Global Score (unchanged):</b> <code>{g_score}</code> ({core.get_trust_badge_emoji(g_score)})",
        parse_mode="HTML",
    )


async def resettrust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Group admin sirf is group ka temp override hatata hai (global untouched rehta hai)."""
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, _, _ = await resolve_target(update, context)
    usage = (
        "Format (is group ka temp override hatayein):\n"
        "• Reply karke <code>/resettrust</code>\n"
        "• <code>/resettrust @username</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return
    if target_id == chat.id or target_id == context.bot.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Channel ya Anonymous Admin par override nahi hota.")
        return

    removed = await core.remove_temp_override(chat.id, target_id)
    key = (chat.id, target_id)
    core.WATCHLIST_PROMPT_OPEN[key] = False
    core.WATCHLIST_COOLDOWN[key] = 0.0
    g_score = core.get_global_score(target_id)

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    if removed:
        asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "resettrust_temp", f"Cleared override (global: {g_score})"))
        asyncio.create_task(send_log(context.bot, chat, admin, "resettrust_temp", target_obj or target_id, f"Cleared override (global: {g_score})"))
        await msg.reply_text(
            f"✅ {display_target(target_id, label)} ka temp override hata diya gaya.\n"
            f"Ab yeh group <b>Global Trust</b> follow karega: <code>{g_score}</code> ({core.get_trust_badge_emoji(g_score)}).",
            parse_mode="HTML",
        )
    else:
        await msg.reply_text(
            f"ℹ️ {display_target(target_id, label)} par koi active temp override nahi hai.\n"
            f"Global Trust: <code>{g_score}</code> ({core.get_trust_badge_emoji(g_score)}).",
            parse_mode="HTML",
        )


async def setglobaltrust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Bot Owner / Bot Mods only: user ka asli Global Trust (-10..+10) set karta hai."""
    if not await _require_bot_staff(update):
        return
    msg, chat, staff = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, rest_args, _ = await resolve_target(update, context)
    usage = (
        "Format (Bot Owner / Mods):\n"
        "• Reply karke <code>/setglobaltrust &lt;-10..10&gt;</code>\n"
        "• <code>/setglobaltrust @username &lt;-10..10&gt;</code>\n"
        "• <code>/setglobaltrust 123456789 &lt;-10..10&gt;</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return
    if target_id == context.bot.id or target_id in PROTECTED_IDS or target_id == chat.id:
        await msg.reply_text("⚠️ Bot, Channel ya Anonymous Admin ka global trust set nahi ho sakta.")
        return
    if not rest_args:
        await msg.reply_text(usage, parse_mode="HTML")
        return

    new_score = _parse_signed_int(rest_args[0])
    if new_score is None or new_score < core.TRUST_MIN or new_score > core.TRUST_MAX:
        await msg.reply_text(
            f"⚠️ Global score <code>{core.TRUST_MIN}</code> se <code>{core.TRUST_MAX}</code> ke beech hona chahiye.",
            parse_mode="HTML",
        )
        return

    old_score = core.get_global_score(target_id)
    clamped = await core.set_global_score(
        target_id, new_score, clear_pause=(new_score > core.WATCHLIST_THRESHOLD)
    )
    detail = f"Global {old_score} -> {clamped}"
    asyncio.create_task(repo.log_action(chat.id, staff.id, target_id, "setglobaltrust", detail))
    if chat.type != "private":
        asyncio.create_task(send_log(context.bot, chat, staff, "setglobaltrust", target_obj or target_id, detail))

    await msg.reply_text(
        f"🌐 {display_target(target_id, label)} ka <b>Global Trust</b> update ho gaya:\n"
        f"<code>{old_score}</code> → <code>{clamped}</code> ({core.get_trust_badge_emoji(clamped)}, DB synced).",
        parse_mode="HTML",
    )


async def resetglobaltrust_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Bot Owner / Bot Mods only: Global Trust ko 0 par reset karta hai."""
    if not await _require_bot_staff(update):
        return
    msg, chat, staff = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, _, _ = await resolve_target(update, context)
    usage = (
        "Format (Bot Owner / Mods):\n"
        "• Reply karke <code>/resetglobaltrust</code>\n"
        "• <code>/resetglobaltrust @username</code>\n"
        "• <code>/resetglobaltrust 123456789</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return
    if target_id == context.bot.id or target_id in PROTECTED_IDS or target_id == chat.id:
        await msg.reply_text("⚠️ Bot, Channel ya Anonymous Admin par nahi chalega.")
        return

    old_score = core.get_global_score(target_id)
    await core.set_global_score(target_id, 0, clear_pause=True)
    detail = f"Global {old_score} -> 0"
    asyncio.create_task(repo.log_action(chat.id, staff.id, target_id, "resetglobaltrust", detail))
    if chat.type != "private":
        asyncio.create_task(send_log(context.bot, chat, staff, "resetglobaltrust", target_obj or target_id, detail))

    await msg.reply_text(
        f"🌐 {display_target(target_id, label)} ka <b>Global Trust</b> reset ho gaya: "
        f"<code>{old_score}</code> → <code>0</code> (🟡 Neutral, DB synced).",
        parse_mode="HTML",
    )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("trust", trust_cmd))
    app.add_handler(CommandHandler("settrust", settrust_cmd))
    app.add_handler(CommandHandler("resettrust", resettrust_cmd))
    app.add_handler(CommandHandler("setglobaltrust", setglobaltrust_cmd))
    app.add_handler(CommandHandler("resetglobaltrust", resetglobaltrust_cmd))
