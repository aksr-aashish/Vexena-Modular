import asyncio
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import (
    is_group_admin,
    invalidate_admin_cache,
    ANON_ADMIN_ID,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
)
from vexena.modules.logs import send_log
from vexena.modules.users import resolve_target, send_target_error, display_target
from vexena.antispam.core import ADMIN_CACHE

PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}


async def promote_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, rest_args, _ = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/promote [title]</code>\n"
        "• <code>/promote @username [title]</code>\n"
        "• <code>/promote 123456789 [title]</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    if target_id == context.bot.id:
        await msg.reply_text("😄 Main pehle se Admin hoon!")
        return
    if target_id == chat.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Channel, Anonymous Admin ya Telegram system ko promote nahi kar sakte.")
        return

    title = " ".join(rest_args).strip()[:16] if rest_args else ""
    title_failed = False
    try:
        await chat.promote_member(
            user_id=target_id,
            can_manage_chat=True,
            can_delete_messages=True,
            can_manage_video_chats=True,
            can_restrict_members=True,
            can_promote_members=False,
            can_change_info=True,
            can_invite_users=True,
            can_pin_messages=True,
        )
        if title:
            try:
                await chat.set_administrator_custom_title(target_id, title)
            except TelegramError:
                title_failed = True

        # AntiSpam + helpers admin caches turant refresh karo
        ADMIN_CACHE.pop(chat.id, None)
        invalidate_admin_cache(chat.id, target_id)

        asyncio.create_task(
            send_log(context.bot, chat, admin, "promote", target_obj or target_id, title or "Admin")
        )
        text = f"⬆️ {display_target(target_id, label)} ko Admin bana diya gaya!"
        if title and not title_failed:
            text += f"\n• <b>Title:</b> <code>{escape(title)}</code>"
        elif title_failed:
            text += "\n<i>(Title set nahi ho paya — user shayad custom title support nahi karta)</i>"
        await msg.reply_text(text, parse_mode="HTML")
    except TelegramError as e:
        await msg.reply_text(
            f"Promote nahi ho paya: {escape(e.message)}\n"
            "<i>(Check karo ki mere paas 'Add New Admins' permission hai)</i>",
            parse_mode="HTML",
        )


async def demote_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    target_id, target_obj, label, _, _ = await resolve_target(update, context)
    usage = (
        "Format:\n"
        "• Reply karke <code>/demote</code>\n"
        "• <code>/demote @username</code>\n"
        "• <code>/demote 123456789</code>"
    )
    if await send_target_error(msg, target_id, label, usage):
        return

    if target_id == context.bot.id:
        await msg.reply_text("😄 Main khud ko demote nahi kar sakta!")
        return
    if admin and target_id == admin.id:
        await msg.reply_text("⚠️ Khud ko demote nahi kar sakte.")
        return
    if target_id == chat.id or target_id in PROTECTED_IDS:
        await msg.reply_text("⚠️ Channel ya Anonymous Admin ko demote nahi kar sakte.")
        return

    try:
        await chat.promote_member(
            user_id=target_id,
            can_manage_chat=False,
            can_delete_messages=False,
            can_manage_video_chats=False,
            can_restrict_members=False,
            can_promote_members=False,
            can_change_info=False,
            can_invite_users=False,
            can_pin_messages=False,
        )
        # AntiSpam + helpers admin caches turant refresh karo
        ADMIN_CACHE.pop(chat.id, None)
        invalidate_admin_cache(chat.id, target_id)

        asyncio.create_task(send_log(context.bot, chat, admin, "demote", target_obj or target_id))
        await msg.reply_text(
            f"⬇️ {display_target(target_id, label)} ko Admin se hata diya gaya.",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await msg.reply_text(f"Demote nahi ho paya: {escape(e.message)}", parse_mode="HTML")


async def invitelink_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    force_new = bool(context.args and context.args[0].lower() in ("new", "revoke", "reset"))
    try:
        link = None
        regenerated = False
        if not force_new:
            full_chat = await context.bot.get_chat(chat.id)
            link = full_chat.invite_link
        if not link:
            link = await chat.export_invite_link()
            regenerated = True

        note = "Generated new invite link (old revoked)" if regenerated else "Viewed existing invite link"
        asyncio.create_task(send_log(context.bot, chat, admin, "invitelink", None, note))

        suffix = "\n<i>(Naya link bana — purana revoke ho gaya)</i>" if (regenerated and force_new) else (
            "\n<i>(Naya link banane ke liye: <code>/invitelink new</code>)</i>"
        )
        await msg.reply_text(
            f"🔗 <b>Group Invite Link:</b>\n{escape(link)}{suffix}",
            parse_mode="HTML",
        )
    except TelegramError as e:
        await msg.reply_text(f"Link nahi mil paya: {escape(e.message)}", parse_mode="HTML")


async def settitle_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    parts = (msg.text or "").split(None, 1)
    title = parts[1].strip()[:128] if len(parts) > 1 else ""
    if not title:
        await msg.reply_text("Format: <code>/settitle Naya Group Name</code>", parse_mode="HTML")
        return
    try:
        await chat.set_title(title)
        asyncio.create_task(send_log(context.bot, chat, admin, "settitle", None, title))
        await msg.reply_text(f"✅ Group title change ho gaya: <b>{escape(title)}</b>", parse_mode="HTML")
    except TelegramError as e:
        await msg.reply_text(f"Title change nahi hua: {escape(e.message)}", parse_mode="HTML")


async def setdesc_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    parts = (msg.text or "").split(None, 1)
    desc = parts[1].strip()[:255] if len(parts) > 1 else ""
    if not desc:
        await msg.reply_text("Format: <code>/setdesc Naya Description</code>", parse_mode="HTML")
        return
    try:
        await chat.set_description(desc)
        preview = desc[:80] + ("..." if len(desc) > 80 else "")
        asyncio.create_task(send_log(context.bot, chat, admin, "setdesc", None, preview))
        await msg.reply_text("✅ Group description update ho gaya.")
    except TelegramError as e:
        await msg.reply_text(f"Description change nahi hua: {escape(e.message)}", parse_mode="HTML")


async def zombies_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return

    if msg.reply_to_message:
        if msg.reply_to_message.sender_chat:
            await msg.reply_text("⚠️ Channel ya Anonymous Admin deleted account nahi hai.")
            return
        target = msg.reply_to_message.from_user
        if not target:
            return
        if not target.first_name and not target.username:
            try:
                await chat.ban_member(target.id)
                await chat.unban_member(target.id)
                asyncio.create_task(
                    send_log(context.bot, chat, admin, "zombie_kick", target, "Deleted account removed")
                )
                await msg.reply_text("🧟 Deleted account (zombie) remove kar diya gaya!")
            except TelegramError as e:
                await msg.reply_text(f"Remove nahi ho paya: {escape(e.message)}", parse_mode="HTML")
            return
        await msg.reply_text("Yeh account active hai (deleted nahi hai).")
        return

    try:
        admins = await chat.get_administrators()
        deleted_admins = [m.user.id for m in admins if not m.user.first_name and not m.user.username]
    except TelegramError as e:
        await msg.reply_text(f"Check fail hua: {escape(e.message)}", parse_mode="HTML")
        return

    await msg.reply_text(
        f"🧟 <b>Zombie Check (Admins):</b> <code>{len(deleted_admins)}</code> deleted admin(s) mile.\n\n"
        "<i>Note: Telegram Bot API bots ko poori member list scan karne ki permission nahi deta. "
        "Kisi deleted user ke message par reply karke <code>/zombies</code> chalaoge to main use hata dunga.</i>",
        parse_mode="HTML",
    )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("promote", promote_cmd))
    app.add_handler(CommandHandler("demote", demote_cmd))
    app.add_handler(CommandHandler("invitelink", invitelink_cmd))
    app.add_handler(CommandHandler("settitle", settitle_cmd))
    app.add_handler(CommandHandler("setdesc", setdesc_cmd))
    app.add_handler(CommandHandler("zombies", zombies_cmd))
