from telegram import Update


async def is_admin(update: Update) -> bool:
    """Check karta hai ki user group admin ya owner hai ya nahi."""
    if not update.effective_chat or not update.effective_user:
        return False
    member = await update.effective_chat.get_member(update.effective_user.id)
    return member.status in ("administrator", "creator")


async def is_owner(update: Update) -> bool:
    """Check karta hai ki user group ka owner (creator) hai ya nahi."""
    if not update.effective_chat or not update.effective_user:
        return False
    member = await update.effective_chat.get_member(update.effective_user.id)
    return member.status == "creator"
  
