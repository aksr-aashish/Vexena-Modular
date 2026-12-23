import asyncio
from collections import defaultdict
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import (
    is_group_admin,
    ANON_ADMIN_ID,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
)
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.modules.users import resolve_target, send_target_error, display_target

PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}

# In-memory Write-Through Cache: {chat_id: set[user_id]}
APPROVED_CACHE: dict[int, set[int]] = defaultdict(set)


def is_approved(chat_id: int, user_id: int | None) -> bool:
    """Check karta hai ki non-admin member is group mein approved hai ya nahi."""
    if not user_id:
        return False
    return user_id in APPROVED_CACHE.get(chat_id, ())


async def load_approved_cache():
    """Startup par PostgreSQL se saare group approved users RAM mein load karta hai."""
    try:
        rows = await repo.fetch_all_approved()
        APPROVED_CACHE.clear()
        total = 0
        for row in rows:
            if row["approved_users"]:
                APPROVED_CACHE[row["chat_id"]] = set(row["approved_users"])
                total += len(row["approved_users"])
        print(
            f"✦ Approved Users Cache Loaded: {total} users across "
            f"{len(APPROVED_CACHE)} groups."
        )
    except Exception as e:
        print(f"⚠️ Approved Users Cache load skipped: {e}")


async def approve_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, _, _ = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/approve</code>\n"
        "• <code>/approve @username</code>\n"
        "• <code>/approve 123456789</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    if target_id == context.bot.id or target_id == chat.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Bot, Channel ya Anonymous Admin ko approve nahi kar sakte.")
        return

    if target_obj and target_obj.is_bot:
        await msg.reply_text("⚠️ Normal bots ko approve nahi kiya ja sakta.")
        return

    try:
        member = await chat.get_member(target_id)
        if member.user.is_bot:
            await msg.reply_text("⚠️ Normal bots ko approve nahi kiya ja sakta.")
            return
        if member.status in ("administrator", "creator"):
            await msg.reply_text(
                "ℹ️ Yeh user pehle se <b>Group Admin/Owner</b> hai — inpar Anti-Spam, Locks aur Blacklist waise bhi nahi lagte.",
                parse_mode="HTML",
            )
            return
    except TelegramError:
        pass

    if target_id in APPROVED_CACHE[chat.id]:
        await msg.reply_text(
            f"ℹ️ {display_target(target_id, label)} pehle se approved hai.",
            parse_mode="HTML",
        )
        return

    APPROVED_CACHE[chat.id].add(target_id)
    await repo.save_approved_users(chat.id, sorted(APPROVED_CACHE[chat.id]))

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    asyncio.create_task(
        repo.log_action(chat.id, admin_id, target_id, "approve", "Bypass: AntiSpam, Locks, Blacklist")
    )
    asyncio.create_task(
        send_log(context.bot, chat, admin, "approve", target_obj or target_id, "Anti-Spam, Locks & Blacklist bypass enabled")
    )
    await msg.reply_text(
        f"✅ {display_target(target_id, label)} ko <b>Approve</b> kar diya gaya (DB synced).\n"
        "<i>Ab inpar is group mein Anti-Spam, Locks aur Blacklist apply nahi honge.</i>",
        parse_mode="HTML",
    )


async def unapprove_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, _, _ = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/unapprove</code>\n"
        "• <code>/unapprove @username</code>\n"
        "• <code>/unapprove 123456789</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    current = APPROVED_CACHE.get(chat.id, set())
    if target_id not in current:
        await msg.reply_text(
            f"ℹ️ {display_target(target_id, label)} approved list mein nahi hai.",
            parse_mode="HTML",
        )
        return

    current.remove(target_id)
    await repo.save_approved_users(chat.id, sorted(current))

    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    asyncio.create_task(repo.log_action(chat.id, admin_id, target_id, "unapprove", "Approval removed"))
    asyncio.create_task(send_log(context.bot, chat, admin, "unapprove", target_obj or target_id, "Approval removed"))
    await msg.reply_text(
        f"🗑 {display_target(target_id, label)} ka approval hata diya gaya (DB synced).",
        parse_mode="HTML",
    )


async def approved_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    ids = sorted(APPROVED_CACHE.get(chat.id, set()))
    if not ids:
        await msg.reply_text("Is group mein abhi koi approved user nahi hai.")
        return

    display_ids = ids[:50]
    info_map = await repo.get_users_by_ids(display_ids)
    lines = []
    for uid in display_ids:
        u = info_map.get(uid)
        if u and u.get("first_name"):
            uname = f" (@{escape(u['username'])})" if u.get("username") else ""
            lines.append(f"• <b>{escape(u['first_name'])}</b>{uname} — <code>{uid}</code>")
        elif u and u.get("username"):
            lines.append(f"• @{escape(u['username'])} — <code>{uid}</code>")
        else:
            lines.append(f"• User <code>{uid}</code>")

    extra = f"\n\n<i>...aur {len(ids) - len(display_ids)} more users.</i>" if len(ids) > len(display_ids) else ""
    await msg.reply_text(
        f"✅ <b>Approved Users ({len(ids)}):</b>\n" + "\n".join(lines) + extra,
        parse_mode="HTML",
    )


async def approval_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    has_text_mention = bool(msg.entities and any(e.type == "text_mention" and e.user for e in msg.entities))
    if msg.reply_to_message or context.args or has_text_mention:
        target_id, _, label, _, _ = await resolve_target(update, context)
        usage = "Format: <code>/approval</code>, reply, <code>/approval @username</code>, ya ID"
        if await send_target_error(msg, target_id, label, usage):
            return
        who = display_target(target_id, label)
    else:
        user = update.effective_user
        if not user or user.id in PROTECTED_IDS:
            await msg.reply_text("Format: reply karke <code>/approval</code> ya <code>/approval @username</code>", parse_mode="HTML")
            return
        target_id = user.id
        who = f"<b>{escape(user.first_name or 'User')}</b>"

    if is_approved(chat.id, target_id):
        await msg.reply_text(f"✅ {who} is group mein <b>Approved</b> hai.", parse_mode="HTML")
    else:
        await msg.reply_text(f"ℹ️ {who} approved list mein <b>nahi</b> hai.", parse_mode="HTML")


async def unapproveall_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    count = len(APPROVED_CACHE.get(chat.id, set()))
    if not count:
        await msg.reply_text("Approved list pehle se khali hai.")
        return

    APPROVED_CACHE[chat.id].clear()
    await repo.save_approved_users(chat.id, [])
    admin_id = admin.id if admin and admin.id != ANON_ADMIN_ID else 0
    asyncio.create_task(repo.log_action(chat.id, admin_id, None, "unapproveall", f"Cleared {count} users"))
    asyncio.create_task(send_log(context.bot, chat, admin, "unapproveall", None, f"Cleared {count} approved users"))
    await msg.reply_text(f"🗑 Saare <code>{count}</code> approved users hata diye gaye (DB synced).", parse_mode="HTML")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("approve", approve_cmd))
    app.add_handler(CommandHandler("unapprove", unapprove_cmd))
    app.add_handler(CommandHandler("approved", approved_cmd))
    app.add_handler(CommandHandler("approval", approval_cmd))
    app.add_handler(CommandHandler("unapproveall", unapproveall_cmd))
