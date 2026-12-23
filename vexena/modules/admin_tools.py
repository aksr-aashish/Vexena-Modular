import asyncio
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import is_group_admin
from vexena.modules.logs import send_log


async def promote_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    if not msg.reply_to_message:
        await msg.reply_text(
            "Kisi ke message par reply karke <code>/promote [title]</code> likho.",
            parse_mode="HTML",
        )
        return
    if msg.reply_to_message.sender_chat:
        await msg.reply_text("⚠️ Channel ya Anonymous Admin ko promote nahi kar sakte.")
        return

    target = msg.reply_to_message.from_user
    if not target:
        return
    if target.id == context.bot.id:
        await msg.reply_text("😄 Main pehle se Admin hoon!")
        return

    title = " ".join(context.args).strip()[:16] if context.args else ""
    try:
        await chat.promote_member(
            user_id=target.id,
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
                await chat.set_administrator_custom_title(target.id, title)
            except TelegramError:
                pass

        asyncio.create_task(send_log(context.bot, chat, admin, "promote", target, title or "Admin"))
        text = f"⬆️ <b>{escape(target.first_name or 'User')}</b> ko Admin bana diya gaya!"
        if title:
            text += f"\n• <b>Title:</b> <code>{escape(title)}</code>"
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
    if not msg.reply_to_message:
        await msg.reply_text(
            "Kisi ke message par reply karke <code>/demote</code> likho.",
            parse_mode="HTML",
        )
        return
    if msg.reply_to_message.sender_chat:
        await msg.reply_text("⚠️ Channel ya Anonymous Admin ko demote nahi kar sakte.")
        return

    target = msg.reply_to_message.from_user
    if not target:
        return
    if target.id == context.bot.id:
        await msg.reply_text("😄 Main khud ko demote nahi kar sakta!")
        return
    if admin and target.id == admin.id:
        await msg.reply_text("⚠️ Khud ko demote nahi kar sakte.")
        return

    try:
        await chat.promote_member(
            user_id=target.id,
            can_manage_chat=False,
            can_delete_messages=False,
            can_manage_video_chats=False,
            can_restrict_members=False,
            can_promote_members=False,
            can_change_info=False,
            can_invite_users=False,
            can_pin_messages=False,
        )
        asyncio.create_task(send_log(context.bot, chat, admin, "demote", target))
        await msg.reply_text(
            f"⬇️ <b>{escape(target.first_name or 'User')}</b> ko Admin se hata diya gaya.",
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
    try:
        link = await chat.export_invite_link()
        asyncio.create_task(
            send_log(context.bot, chat, admin, "invitelink", None, "Generated group invite link")
        )
        await msg.reply_text(f"🔗 <b>Group Invite Link:</b>\n{escape(link)}", parse_mode="HTML")
    except TelegramError as e:
        await msg.reply_text(f"Link nahi ban paya: {escape(e.message)}", parse_mode="HTML")


async def settitle_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat, admin = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat:
        return
    title = " ".join(context.args).strip()[:128]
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
        if not target.first_name:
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
        deleted_admins = [m.user.id for m in admins if not m.user.first_name]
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
