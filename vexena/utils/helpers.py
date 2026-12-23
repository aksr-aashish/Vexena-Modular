import asyncio
from telegram import Update, User, ChatPermissions
from telegram.error import TelegramError
from telegram.ext import ContextTypes


async def is_admin(update: Update) -> bool:
    """Check karta hai ki user group admin ya owner hai ya nahi."""
    if not update.effective_chat or not update.effective_user:
        return False
    try:
        member = await update.effective_chat.get_member(update.effective_user.id)
        return member.status in ("administrator", "creator")
    except TelegramError:
        return False


async def is_owner(update: Update) -> bool:
    """Check karta hai ki user group ka owner (creator) hai ya nahi."""
    if not update.effective_chat or not update.effective_user:
        return False
    try:
        member = await update.effective_chat.get_member(update.effective_user.id)
        return member.status == "creator"
    except TelegramError:
        return False


async def is_group_admin(update: Update) -> bool:
    """Check karta hai ki chat Group hai aur command bhejne wala Admin/Owner (ya Anonymous Admin) hai."""
    chat = update.effective_chat
    msg = update.effective_message
    if not chat or chat.type == "private":
        if msg:
            await msg.reply_text(
                "Yeh command sirf <b>Groups</b> mein kaam karta hai.",
                parse_mode="HTML",
            )
        return False

    if msg and msg.sender_chat and msg.sender_chat.id == chat.id:
        return True

    if not await is_admin(update):
        if msg:
            await msg.reply_text(
                "⚠️ Sirf <b>Group Admins</b> yeh command use kar sakte hain.",
                parse_mode="HTML",
            )
        return False
    return True


async def can_target(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    target: User | int,
    from_reply: bool = False,
) -> bool:
    """Check karta hai ki target bot, khud user, group, channel/anon admin, ya koi admin na ho.
    User object aur raw User ID (int) dono support karta hai.
    """
    chat = update.effective_chat
    msg = update.effective_message
    if not chat or not msg:
        return False

    if from_reply and msg.reply_to_message and msg.reply_to_message.sender_chat:
        await msg.reply_text("⚠️ Channel ya Anonymous Admin par action nahi liya ja sakta.")
        return False

    target_id = target.id if isinstance(target, User) else int(target)

    if target_id == context.bot.id:
        await msg.reply_text("😄 Main khud par action nahi le sakta!")
        return False

    if target_id == chat.id:
        await msg.reply_text("⚠️ Group ya Anonymous Admin par action nahi liya ja sakta.")
        return False

    if update.effective_user and target_id == update.effective_user.id:
        await msg.reply_text("Khud ko warn, mute, kick ya ban nahi kar sakte!")
        return False

    try:
        member = await chat.get_member(target_id)
        if member.status in ("administrator", "creator"):
            await msg.reply_text("⚠️ Kisi Group Admin ya Owner par action nahi liya ja sakta.")
            return False
    except TelegramError:
        pass

    return True


def full_permissions() -> ChatPermissions:
    """Unmute karne ke liye normal member permissions return karta hai."""
    return ChatPermissions(
        can_send_messages=True,
        can_send_audios=True,
        can_send_documents=True,
        can_send_photos=True,
        can_send_videos=True,
        can_send_video_notes=True,
        can_send_voice_notes=True,
        can_send_polls=True,
        can_send_other_messages=True,
        can_add_web_page_previews=True,
    )


async def auto_delete(msg, delay: float = 3.0):
    """Kisi bhi status message ko delay ke baad quietly delete karta hai."""
    await asyncio.sleep(delay)
    try:
        await msg.delete()
    except TelegramError:
        pass
