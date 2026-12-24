import asyncio
from html import escape
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.antispam import ai_review, core
from vexena.db import repo
from vexena.modules.basic import get_system_stats
from vexena.modules.logs import send_log
from vexena.utils.helpers import (
    get_gemini_api_key,
    get_gemini_model,
    is_admin,
    is_anon_admin_message,
    is_bot_staff,
)


async def _run_tool(
    name: str,
    args: dict,
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    staff_ok: bool,
) -> str:
    chat = update.effective_chat
    actor = update.effective_user
    actor_id = actor.id if actor else 0

    if name == "get_trust":
        uid = int(args.get("user_id", 0))
        score = core.get_global_score(uid)
        return f"User {uid} ka Global Trust: {score} ({core.get_trust_badge(score)})"
    if name == "bot_stats":
        return get_system_stats()

    # Global write tools -> sirf Bot Owner / Bot Mods
    if not staff_ok:
        return "Yeh global action sirf Bot Owner ya Bot Mods kar sakte hain."

    if name == "set_global_trust":
        uid = int(args.get("user_id", 0))
        score = int(args.get("score", 0))
        clamped = await core.set_global_score(uid, score, clear_pause=(score > core.WATCHLIST_THRESHOLD))
        asyncio.create_task(repo.log_action(chat.id, actor_id, uid, "ai_setglobaltrust", f"-> {clamped}"))
        asyncio.create_task(send_log(context.bot, chat, actor, "ai_setglobaltrust", uid, f"-> {clamped}"))
        return f"User {uid} ka Global Trust set ho gaya: {clamped}"
    if name == "add_spamword":
        phrase = str(args.get("phrase", "")).strip().lower()
        added = core.save_new_spam_phrase(phrase)
        asyncio.create_task(repo.log_action(chat.id, actor_id, None, "ai_addspamword", phrase))
        asyncio.create_task(send_log(context.bot, chat, actor, "ai_addspamword", None, phrase))
        return f"'{phrase}' {'add ho gaya' if added else 'pehle se present tha'}."
    if name == "rm_spamword":
        phrase = str(args.get("phrase", "")).strip().lower()
        ram, fl, mg = await core.remove_spam_phrase(phrase)
        asyncio.create_task(repo.log_action(chat.id, actor_id, None, "ai_rmspamword", phrase))
        asyncio.create_task(send_log(context.bot, chat, actor, "ai_rmspamword", None, phrase))
        return f"Removed '{phrase}' (RAM={ram}, File={fl}, Mongo={mg})."
    return f"Unknown action: {name}"


async def owner_ai_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh AI command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    staff_ok = bool(user and not is_anon_admin_message(update) and is_bot_staff(user.id))
    group_admin_ok = is_anon_admin_message(update) or await is_admin(update)
    if not (staff_ok or group_admin_ok):
        await msg.reply_text(
            "⚠️ <code>/ai</code> sirf <b>Group Owner/Admins</b>, <b>Bot Owner</b>, ya <b>Bot Mods</b> ke liye hai.",
            parse_mode="HTML",
        )
        return

    query = " ".join(context.args or []).strip()
    if not query:
        await msg.reply_text(
            "Use: <code>/ai bot stats batao</code> ya <code>/ai 123456789 ka trust -3 kar do</code>",
            parse_mode="HTML",
        )
        return

    api_key = get_gemini_api_key()
    if not api_key:
        await msg.reply_text("⚠️ GEMINI_API_KEY set nahi hai.")
        return

    model = get_gemini_model().removeprefix("models/").split(":", 1)[0].strip() or "gemini-2.5-flash"
    host = "generativelanguage.googleapis.com"
    prompt = (
        "You are Vexena's Hinglish Assistant. Decide which ONE tool to call for the request.\n"
        "Respond ONLY with valid JSON: "
        '{"tool": "get_trust|set_global_trust|add_spamword|rm_spamword|bot_stats|chat", '
        '"args": {}, "reply": "short Hinglish reply if tool=chat"}\n'
        "Tools:\n"
        '- get_trust: {"user_id": int}\n'
        '- set_global_trust: {"user_id": int, "score": int (-10..10)}\n'
        '- add_spamword: {"phrase": str}\n'
        '- rm_spamword: {"phrase": str}\n'
        "- bot_stats: {}\n\n"
        f"User said: {query}"
    )

    if api_key.startswith("AQ."):
        url = f"https://{host}/v1beta/interactions"
        payload = {"model": model, "input": prompt}
    else:
        url = f"https://{host}/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 200, "responseMimeType": "application/json"},
        }

    status = await msg.reply_text("🧠 Samajh raha hoon...")
    try:
        code, body = await ai_review._post_gemini_json(url, api_key, payload)
        if code != 200 or not isinstance(body, dict):
            await status.edit_text(f"⚠️ Gemini HTTP {code}")
            return
        parsed = ai_review._extract_json_block(ai_review._extract_response_text(body))
        if not parsed:
            await status.edit_text("⚠️ AI response samajh nahi aaya.")
            return
        tool = str(parsed.get("tool") or "chat")
        if tool == "chat":
            await status.edit_text(escape(str(parsed.get("reply") or "Haan bhai, bolo!")), parse_mode="HTML")
            return
        result = await _run_tool(tool, parsed.get("args") or {}, update, context, staff_ok)
        await status.edit_text(
            result if tool == "bot_stats" else f"✦ <b>Done ({escape(tool)}):</b>\n{escape(result)}",
            parse_mode="HTML",
        )
    except Exception as e:
        await status.edit_text(f"⚠️ Error: {escape(type(e).__name__)}", parse_mode="HTML")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("ai", owner_ai_cmd))
