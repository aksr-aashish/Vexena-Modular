import time
import uuid
from html import escape
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.utils.helpers import (
    is_anon_admin_message,
    is_bot_staff,
    get_owner_log_group_id,
    ANON_ADMIN_ID,
    CHANNEL_BOT_ID,
    TELEGRAM_SERVICE_ID,
)
from vexena.db import repo
from vexena.modules.logs import send_log
from vexena.modules.approved import is_approved
from vexena.antispam import core, ai_review

PROTECTED_IDS = {ANON_ADMIN_ID, CHANNEL_BOT_ID, TELEGRAM_SERVICE_ID}


async def reportspam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Koi bhi member reply karke report kar sakta hai:
    - Branch A (existing keyword match): turant delete + group admins ko Mute/Ban/Ignore tag.
    - Branch B (new spam): AI review + Owner Log Group mein Approve/Penalty/Deny queue.
    """
    msg, chat, reporter = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    if not msg.reply_to_message:
        await msg.reply_text(
            "Kisi spam message par reply karke <code>/reportspam</code> likho.",
            parse_mode="HTML",
        )
        return

    target_msg = msg.reply_to_message
    if getattr(target_msg, "is_automatic_forward", False) or (
        target_msg.sender_chat and target_msg.sender_chat.id == chat.id
    ):
        await msg.reply_text("⚠️ Anonymous Admin ya linked channel post ko report nahi kar sakte.")
        return

    reporter_is_anon = is_anon_admin_message(update)
    reporter_id = 0 if reporter_is_anon or not reporter else reporter.id
    reporter_name = (
        "Anonymous Admin" if reporter_is_anon or not reporter else (reporter.first_name or str(reporter_id))
    )

    is_channel_sender = bool(target_msg.sender_chat and target_msg.sender_chat.id != chat.id)
    target_user = None if is_channel_sender else target_msg.from_user

    if not is_channel_sender:
        if not target_user or target_user.is_bot or target_user.id == context.bot.id or target_user.id in PROTECTED_IDS:
            await msg.reply_text("⚠️ Bots ya system messages report nahi kar sakte.")
            return
        if reporter_id and target_user.id == reporter_id:
            await msg.reply_text("⚠️ Apne khud ke message ko report nahi kar sakte.")
            return
        if is_approved(chat.id, target_user.id):
            await msg.reply_text("ℹ️ Yeh user is group mein Approved hai.")
            return
        admin_ids, _ = await core.get_cached_admins(chat)
        if target_user.id in admin_ids:
            await msg.reply_text("⚠️ Group Admin/Owner ke message ko report nahi kar sakte.")
            return

    text = (target_msg.text or target_msg.caption or "").strip()
    if not text:
        await msg.reply_text("⚠️ Is message mein text/caption nahi hai.")
        return

    now = time.time()
    if reporter_id and not is_bot_staff(reporter_id):
        last_rep = core.REPORT_USER_COOLDOWN.get(reporter_id, 0.0)
        if (now - last_rep) < core.REPORT_COOLDOWN_SECS:
            wait = int(core.REPORT_COOLDOWN_SECS - (now - last_rep)) + 1
            await msg.reply_text(
                f"⏳ Thoda wait karo — agla <code>/reportspam</code> <code>{wait}s</code> baad kar sakte ho.",
                parse_mode="HTML",
            )
            return

    # -------- BRANCH A: Already matched existing spam keyword --------
    matched_kw = core.match_spam_keyword(text)
    if matched_kw:
        pair = (chat.id, target_msg.message_id)
        if pair in core.MATCHED_REPORT_SEEN:
            await msg.reply_text("ℹ️ Yeh spam message pehle hi handle ho raha hai.")
            return

        try:
            await target_msg.delete()
        except TelegramError:
            pass

        try:
            await repo.log_action(
                chat.id,
                reporter_id,
                target_user.id if target_user else None,
                "reportspam_match",
                f"Matched: {matched_kw[:60]}",
            )
            await send_log(
                context.bot,
                chat,
                reporter if not reporter_is_anon else None,
                "reportspam_match",
                target_user,
                f"Deleted matched keyword: {matched_kw[:60]}",
            )
            if is_channel_sender:
                ch_title = target_msg.sender_chat.title or str(target_msg.sender_chat.id)
                await msg.reply_text(
                    f"🚨 <b>Known Spam Deleted!</b>\n"
                    f"• <b>Channel:</b> {escape(ch_title)}\n"
                    f"• <b>Keyword:</b> <code>{escape(matched_kw[:60])}</code>",
                    parse_mode="HTML",
                )
            else:
                await core.notify_admins_matched_spam(
                    context.bot, chat, target_user, matched_kw, reporter_name
                )
            # Mark as seen & apply cooldown ONLY after success
            core.MATCHED_REPORT_SEEN[pair] = now
            while len(core.MATCHED_REPORT_SEEN) > 2000:
                core.MATCHED_REPORT_SEEN.popitem(last=False)
            if reporter_id:
                core.REPORT_USER_COOLDOWN[reporter_id] = now
        except Exception as e:
            await msg.reply_text(
                f"⚠️ Log/alert send karne mein error aaya ({escape(str(e)[:120])}). "
                "Aap is message ko dubara <code>/reportspam</code> kar sakte hain.",
                parse_mode="HTML",
            )
        return

    # -------- BRANCH B: New spam -> AI review + Owner Log Group queue --------
    owner_log_id = get_owner_log_group_id()
    if not owner_log_id:
        await msg.reply_text(
            "⚠️ Global review log group abhi configure nahi hai (<code>OWNER_LOG_GROUP_ID</code>).",
            parse_mode="HTML",
        )
        return

    if await repo.is_message_reported(chat.id, target_msg.message_id):
        await msg.reply_text("ℹ️ Yeh message pehle hi review ke liye bheja ja chuka hai.")
        return

    report_id = uuid.uuid4().hex[:12]
    target_id = target_msg.sender_chat.id if is_channel_sender else target_user.id
    target_label = (
        f"{target_msg.sender_chat.title or target_id} (Channel)"
        if is_channel_sender
        else (target_user.first_name or str(target_id))
    )

    doc = {
        "report_id": report_id,
        "status": "pending",
        "chat_id": chat.id,
        "chat_title": chat.title or str(chat.id),
        "message_id": target_msg.message_id,
        "reporter_id": reporter_id,
        "reporter_name": reporter_name,
        "target_id": target_id,
        "target_name": target_label,
        "is_channel": is_channel_sender,
        "text": text[:1000],
        "suggested_phrase": "",
        "ai_verdict": "Pending",
        "created_at": now,
    }
    res = await repo.create_spam_report(doc)
    if res == "duplicate":
        await msg.reply_text("ℹ️ Yeh message pehle hi review queue mein hai.")
        return
    if res == "no_db":
        await msg.reply_text("⚠️ MongoDB connected nahi hai — report abhi queue nahi ho sakta.")
        return

    status_msg = await msg.reply_text("🔎 Report AI review aur Owner Log Group mein bhej raha hoon...")

    ai = await ai_review.review_spam_with_gemini(text)
    phrase = (ai.get("phrase") or "").strip().lower()
    if not phrase and ai.get("verdict") != "Normal Chat":
        compact = " ".join(text.lower().split())[:32].strip()
        phrase = compact if len(compact) >= 3 else ""
    ai_source = "Gemini AI" if ai["source"] == "gemini" else "Local Fallback"

    try:
        await repo.update_spam_report_review(
            report_id,
            {
                "suggested_phrase": phrase,
                "ai_verdict": ai["verdict"],
                "ai_confidence": ai["confidence"],
                "ai_reason": ai["reason"],
                "ai_source": ai["source"],
            },
        )
    except Exception:
        pass

    g_info = (
        "Channel"
        if is_channel_sender
        else f"<code>{core.get_global_score(target_user.id)}</code> ({core.get_trust_badge(core.get_global_score(target_user.id))})"
    )
    phrase_line = f"<code>{escape(phrase)}</code>" if phrase else "<i>None (Normal Chat / review manually)</i>"
    conf_line = f" ({ai['confidence']}%)" if ai["source"] == "gemini" else ""

    review_card = (
        f"📥 <b>New Spam Report — Review Needed</b>\n"
        f"• <b>ID:</b> <code>{report_id}</code>\n"
        f"• <b>Group:</b> {escape(chat.title or str(chat.id))} (<code>{chat.id}</code>)\n"
        f"• <b>Target:</b> {escape(target_label)} (<code>{target_id}</code>) · Global: {g_info}\n"
        f"• <b>Reporter:</b> {escape(reporter_name)} (<code>{reporter_id}</code>)\n\n"
        f"<b>AI Review ({ai_source}):</b> <code>{escape(ai['verdict'])}</code>{conf_line}\n"
        f"• <b>Reason:</b> {escape(ai['reason'])}\n"
        f"• <b>Suggested Phrase:</b> {phrase_line}\n\n"
        f"<b>Message:</b>\n<blockquote>{escape(text[:600])}</blockquote>"
    )

    buttons = []
    if phrase:
        buttons.append([InlineKeyboardButton("✅ Approve Word", callback_data=f"srev_ok_{report_id}")])
        if not is_channel_sender:
            buttons.append([
                InlineKeyboardButton("🚨 Approve + Penalty (-3)", callback_data=f"srev_pen_{report_id}")
            ])
    buttons.append([InlineKeyboardButton("❌ Deny", callback_data=f"srev_no_{report_id}")])

    try:
        await context.bot.send_message(
            owner_log_id,
            review_card,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(buttons),
        )
        # Apply cooldown ONLY after log group send succeeds
        if reporter_id:
            core.REPORT_USER_COOLDOWN[reporter_id] = now
        try:
            await status_msg.edit_text(
                "✅ <b>Report sent for review!</b>\n"
                f"• <b>Report ID:</b> <code>{report_id}</code>\n"
                "<i>Owner / Bot Mods approve karenge tabhi yeh global spam list mein add hoga.</i>",
                parse_mode="HTML",
            )
        except TelegramError:
            pass
    except TelegramError as e:
        # Rollback DB entry so user can report this message again
        await repo.delete_spam_report(report_id)
        try:
            await status_msg.edit_text(
                f"⚠️ Owner Log Group mein send nahi hua: {escape(e.message)}\n"
                "<i>Report lock nahi hua — aap dubara <code>/reportspam</code> kar sakte hain.</i>",
                parse_mode="HTML",
            )
        except TelegramError:
            pass


def register_handlers(app: Application):
    app.add_handler(CommandHandler("reportspam", reportspam_cmd))
