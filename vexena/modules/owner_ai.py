import json
from html import escape
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from vexena.antispam import ai_review, core
from vexena.modules.basic import get_system_stats
from vexena.utils.helpers import (
    get_gemini_api_key,
    get_gemini_model,
    is_anon_admin_message,
    is_bot_owner,
)


async def _run_tool(name: str, args: dict) -> str:
    if name == "get_trust":
        uid = int(args.get("user_id", 0))
        score = core.get_global_score(uid)
        return f"User {uid} ka Global Trust: {score} ({core.get_trust_badge(score)})"
    if name == "set_global_trust":
        uid = int(args.get("user_id", 0))
        score = int(args.get("score", 0))
        clamped = await core.set_global_score(uid, score, clear_pause=(score > core.WATCHLIST_THRESHOLD))
        return f"User {uid} ka Global Trust set ho gaya: {clamped}"
    if name == "add_spamword":
        phrase = str(args.get("phrase", "")).strip().lower()
        added = core.save_new_spam_phrase(phrase)
        return f"'{phrase}' {'add ho gaya' if added else 'pehle se present tha'}."
    if name == "rm_spamword":
        phrase = str(args.get("phrase", "")).strip().lower()
        ram, fl, mg = await core.remove_spam_phrase(phrase)
        return f"Removed '{phrase}' (RAM={ram}, File={fl}, Mongo={mg})."
    if name == "bot_stats":
        return get_system_stats()
    return f"Unknown action: {name}"


async def owner_ai_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user = update.effective_message, update.effective_user
    if not msg or is_anon_admin_message(update) or not user or not is_bot_owner(user.id):
        if msg:
            await msg.reply_text("⚠️ Yeh AI control sirf <b>Bot Owner</b> ke liye hai.", parse_mode="HTML")
        return

    query = " ".join(context.args or []).strip()
    if not query:
        await msg.reply_text(
            "Use: <code>/ai 123456789 ka trust -3 kar do</code> ya <code>/ai bot stats batao</code>",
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
        "You are Vexena's Owner-Only Hinglish Assistant. Decide which ONE tool to call for the owner's request.\n"
        "Respond ONLY with valid JSON: "
        '{"tool": "get_trust|set_global_trust|add_spamword|rm_spamword|bot_stats|chat", '
        '"args": {}, "reply": "short Hinglish reply if tool=chat"}\n'
        "Tools:\n"
        "- get_trust: {\"user_id\": int}\n"
        "- set_global_trust: {\"user_id\": int, \"score\": int (-10..10)}\n"
        "- add_spamword: {\"phrase\": str}\n"
        "- rm_spamword: {\"phrase\": str}\n"
        "- bot_stats: {}\n\n"
        f"Owner said: {query}"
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
        result = await _run_tool(tool, parsed.get("args") or {})
        await status.edit_text(
            result if tool == "bot_stats" else f"✦ <b>Done ({escape(tool)}):</b>\n{escape(result)}",
            parse_mode="HTML",
        )
    except Exception as e:
        await status.edit_text(f"⚠️ Error: {escape(type(e).__name__)}", parse_mode="HTML")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("ai", owner_ai_cmd))
