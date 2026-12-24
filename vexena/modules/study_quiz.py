import io
import logging
import re
import time
from collections import OrderedDict
from html import escape
from telegram import Poll, Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    PollAnswerHandler,
    filters,
)
from vexena.antispam import ai_review
from vexena.utils.helpers import (
    get_gemini_api_key,
    get_gemini_model,
    is_group_admin,
)

logger = logging.getLogger(__name__)

# Active study quizzes per chat:
ACTIVE_QUIZZES: dict[int, dict] = {}
# Bounded LRU poll lookup: poll_id -> (chat_id, correct_option_id, created_at)
MAX_POLL_LOOKUP = 2000
POLL_LOOKUP: OrderedDict[str, tuple[int, int, float]] = OrderedDict()
# Manual builder drafts per (chat_id, user_id)
MANUAL_DRAFTS: dict[tuple[int, int], dict] = {}
# Pending file quiz count per (chat_id, user_id)
PENDING_FILE_COUNTS: dict[tuple[int, int], int] = {}

MAX_DOC_BYTES = 2 * 1024 * 1024  # 2 MB Termux RAM-safe cap
MAX_SOURCE_CHARS = 12000


def _remember_poll(poll_id: str, chat_id: int, correct_id: int) -> None:
    POLL_LOOKUP[poll_id] = (chat_id, correct_id, time.time())
    POLL_LOOKUP.move_to_end(poll_id)
    while len(POLL_LOOKUP) > MAX_POLL_LOOKUP:
        POLL_LOOKUP.popitem(last=False)


def _fallback_questions(topic: str, count: int) -> list[dict]:
    safe_topic = (topic or "General Study").strip()[:60]
    bank = [
        {
            "question": f"{safe_topic} mein sabse accurate approach kaunsi hai?",
            "options": [
                "Core concept samajh kar practice karna",
                "Sirf random guess lagana",
                "Formula ignore karna",
                "Notes bina revise kiye exam dena",
            ],
            "correct": 0,
            "explanation": "Concept clarity + active recall sabse reliable method hai.",
        },
        {
            "question": f"Revision ke dauran {safe_topic} ka best step kya hota hai?",
            "options": [
                "Key points skip karna",
                "PYQ aur MCQ solve karna",
                "Sirf headings padhna",
                "Doubts pending chhodna",
            ],
            "correct": 1,
            "explanation": "MCQs aur PYQs weak areas jaldi pakadte hain.",
        },
    ]
    out = []
    for i in range(count):
        base = dict(bank[i % len(bank)])
        if i >= len(bank):
            base["question"] = f"Q{i+1} ({safe_topic}): Kaunsa statement sahi hai?"
        out.append(base)
    return out


def _normalize_quiz_items(raw_items: list, topic: str, count: int) -> list[dict]:
    cleaned: list[dict] = []
    for entry in raw_items or []:
        if not isinstance(entry, dict):
            continue
        q = re.sub(r"\s+", " ", str(entry.get("question") or "")).strip()[:280]
        opts = [
            re.sub(r"\s+", " ", str(o or "")).strip()[:95]
            for o in (entry.get("options") or [])
            if str(o or "").strip()
        ]
        if not q or len(opts) < 4:
            continue
        opts = opts[:4]
        try:
            correct = int(entry.get("correct", 0))
        except (TypeError, ValueError):
            correct = 0
        if correct < 0 or correct >= 4:
            correct = 0
        exp = re.sub(r"\s+", " ", str(entry.get("explanation") or "")).strip()[:180]
        cleaned.append({
            "question": q,
            "options": opts,
            "correct": correct,
            "explanation": exp or "Option verify kar lein.",
        })
        if len(cleaned) >= count:
            break

    if len(cleaned) < count:
        for fb in _fallback_questions(topic, count):
            if len(cleaned) >= count:
                break
            cleaned.append(fb)
    return cleaned


def _extract_pdf_text(raw_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = [(p.extract_text() or "") for p in reader.pages[:25]]
        text = "\n".join(pages).strip()
        if text:
            return text
    except Exception:
        pass

    chunks = re.findall(rb"[A-Za-z0-9 ,.;:()\-+/]{6,}", raw_bytes)
    return " ".join(c.decode("latin-1", errors="ignore") for c in chunks[:400]).strip()


def _extract_document_text(filename: str, raw_bytes: bytes) -> str:
    low = (filename or "").lower()
    if low.endswith(".pdf"):
        return _extract_pdf_text(raw_bytes)
    return raw_bytes.decode("utf-8", errors="ignore").strip()


async def _generate_mcqs_with_gemini(
    topic: str,
    count: int,
    source_text: str = "",
) -> tuple[list[dict], str]:
    api_key = get_gemini_api_key()
    if not api_key:
        return _fallback_questions(topic, count), "fallback"

    model = (
        get_gemini_model().removeprefix("models/").split(":", 1)[0].strip()
        or "gemini-2.5-flash"
    )
    host = "generativelanguage.googleapis.com"
    context_block = ""
    if source_text:
        context_block = (
            "\nBase ALL questions strictly on this study material:\n"
            f"\"\"\"{source_text[:MAX_SOURCE_CHARS]}\"\"\"\n"
        )

    prompt = (
        f"Create {count} study multiple-choice questions (MCQs) in Hinglish/English on topic: '{topic}'.\n"
        "Each question MUST have exactly 4 short options (<=90 chars each), 1 correct index (0-3), and a brief explanation.\n"
        f"{context_block}"
        'Return ONLY JSON: {"questions":[{"question":"...","options":["A","B","C","D"],"correct":0,"explanation":"..."}]}'
    )

    if api_key.startswith("AQ."):
        url = f"https://{host}/v1beta/interactions"
        payload = {"model": model, "input": prompt}
    else:
        url = f"https://{host}/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.4,
                "maxOutputTokens": 1200,
                "responseMimeType": "application/json",
            },
        }

    try:
        code, body = await ai_review._post_gemini_json(url, api_key, payload)
        parsed = (
            ai_review._extract_json_block(ai_review._extract_response_text(body))
            if code == 200 and body
            else None
        )
        raw_qs = (parsed or {}).get("questions") or []
        if not raw_qs:
            return _fallback_questions(topic, count), "fallback"
        return _normalize_quiz_items(raw_qs, topic, count), "gemini"
    except Exception as exc:
        logger.warning("study_quiz: gemini failed (%s)", exc)
        return _fallback_questions(topic, count), "fallback"


def _start_quiz_session(chat_id: int, topic: str, questions: list[dict]) -> dict:
    session = {
        "topic": topic,
        "questions": questions,
        "index": 0,
        "scores": {},
        "answered": {},
        "started_at": time.time(),
    }
    ACTIVE_QUIZZES[chat_id] = session
    return session


async def _send_quiz_poll(bot, chat_id: int, session: dict) -> None:
    idx = session["index"]
    qs = session["questions"]
    if idx >= len(qs):
        lines = [f"🏁 <b>Quiz Complete!</b> ({escape(session['topic'])})\n"]
        scores = sorted(session["scores"].values(), key=lambda x: x["score"], reverse=True)
        if scores:
            for rank, item in enumerate(scores[:10], 1):
                lines.append(f"{rank}. <b>{escape(item['name'])}</b> — <code>{item['score']}/{len(qs)}</code>")
        else:
            lines.append("<i>Kisi ne answer submit nahi kiya.</i>")
        ACTIVE_QUIZZES.pop(chat_id, None)
        await bot.send_message(chat_id, "\n".join(lines), parse_mode="HTML")
        return

    q = qs[idx]
    session["answered"] = {}
    q_text = f"[{idx+1}/{len(qs)}] {q['question']}"[:295]
    msg = await bot.send_poll(
        chat_id=chat_id,
        question=q_text,
        options=q["options"],
        type=Poll.QUIZ,
        correct_option_id=q["correct"],
        explanation=q["explanation"][:200],
        is_anonymous=False,
    )
    if msg.poll:
        _remember_poll(msg.poll.id, chat_id, q["correct"])


async def quiz_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type == "private":
        if msg:
            await msg.reply_text("Yeh command sirf <b>Groups</b> mein kaam karta hai.", parse_mode="HTML")
        return

    args = list(context.args or [])
    if not args:
        await msg.reply_text(
            "📚 <b>AI Study Poll Quiz</b>\n"
            "• <code>/quiz &lt;topic&gt; [1-5]</code> — Topic se 4-option quiz poll\n"
            "• <code>/quizfile [1-5]</code> — Phir <code>.pdf</code> ya <code>.txt</code> bhejein\n"
            "• <code>/addq &lt;Q&gt; | &lt;Opt1&gt; | &lt;Opt2&gt; | &lt;Opt3&gt; | &lt;Opt4&gt; | &lt;1-4&gt;</code> — Khud se 1-1 question jodein\n"
            "• <code>/startquiz</code> — Manual questions se quiz start\n"
            "• <code>/quiznext</code> | <code>/quizstop</code> — Next / Stop + Leaderboard",
            parse_mode="HTML",
        )
        return

    count = 3
    if len(args) > 1 and args[-1].isdigit():
        count = max(1, min(5, int(args[-1])))
        args = args[:-1]
    topic = " ".join(args).strip()[:100] or "General Study"

    status = await msg.reply_text(
        f"🧠 <b>{escape(topic)}</b> ke liye <code>{count}</code> MCQ polls bana raha hoon...",
        parse_mode="HTML",
    )
    questions, source = await _generate_mcqs_with_gemini(topic, count)
    session = _start_quiz_session(chat.id, topic, questions)
    label = "Gemini AI" if source == "gemini" else "Local Fallback"
    await status.edit_text(
        f"✅ Study Quiz ready ({label} · <code>{len(questions)}</code> questions). Pehla poll aa raha hai!",
        parse_mode="HTML",
    )
    await _send_quiz_poll(context.bot, chat.id, session)


async def quizfile_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private" or not user:
        return
    count = 3
    if context.args and context.args[0].isdigit():
        count = max(1, min(5, int(context.args[0])))
    PENDING_FILE_COUNTS[(chat.id, user.id)] = count
    await msg.reply_text(
        f"📄 Ab apni <b>.pdf</b> ya <b>.txt</b> file is group mein bhejein (<code>{count}</code> questions banenge).",
        parse_mode="HTML",
    )


async def document_quiz_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private" or not user or not msg.document:
        return
    key = (chat.id, user.id)
    if key not in PENDING_FILE_COUNTS:
        return

    doc = msg.document
    fname = doc.file_name or "notes.txt"
    low = fname.lower()
    if not (low.endswith(".pdf") or low.endswith(".txt")):
        await msg.reply_text("⚠️ Sirf <b>.pdf</b> ya <b>.txt</b> file support hoti hai.", parse_mode="HTML")
        return
    if doc.file_size and doc.file_size > MAX_DOC_BYTES:
        await msg.reply_text("⚠️ File 2 MB se chhoti honi chahiye.", parse_mode="HTML")
        return

    count = PENDING_FILE_COUNTS.pop(key)
    status = await msg.reply_text(f"📖 <code>{escape(fname)}</code> padh kar MCQs bana raha hoon...", parse_mode="HTML")

    try:
        tg_file = await context.bot.get_file(doc.file_id)
        raw_bytes = bytes(await tg_file.download_as_bytearray())
        source_text = await asyncio.to_thread(_extract_document_text, fname, raw_bytes)
    except Exception as exc:
        logger.warning("study_quiz: doc read failed (%s)", exc)
        await status.edit_text("⚠️ File read nahi ho payi.", parse_mode="HTML")
        return

    if not source_text:
        await status.edit_text("⚠️ File se text nahi nikal paya (scanned PDF ho sakti hai).", parse_mode="HTML")
        return

    questions, source = await _generate_mcqs_with_gemini(fname, count, source_text=source_text)
    session = _start_quiz_session(chat.id, fname, questions)
    label = "Gemini AI" if source == "gemini" else "Local Fallback"
    await status.edit_text(
        f"✅ File quiz ready ({label} · <code>{len(questions)}</code> questions). Pehla poll aa raha hai!",
        parse_mode="HTML",
    )
    await _send_quiz_poll(context.bot, chat.id, session)


async def addq_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Format: /addq Question | Opt1 | Opt2 | Opt3 | Opt4 | correct(1-4) [| explanation]"""
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private" or not user:
        return

    raw = " ".join(context.args or "").strip()
    parts = [p.strip() for p in raw.split("|")]
    if len(parts) < 6:
        await msg.reply_text(
            "Format:\n<code>/addq Question | Opt1 | Opt2 | Opt3 | Opt4 | 1-4 | optional note</code>\n"
            "Phir <code>/startquiz</code> chalayein.",
            parse_mode="HTML",
        )
        return

    q_text = parts[0][:280]
    opts = [p[:95] for p in parts[1:5]]
    if any(not o for o in opts):
        await msg.reply_text("⚠️ Sabhi 4 options bharna zaroori hai.", parse_mode="HTML")
        return
    try:
        ans_num = int(parts[5])
        correct = max(0, min(3, ans_num - 1))
    except ValueError:
        correct = 0
    explanation = parts[6][:180] if len(parts) > 6 and parts[6] else "Manual answer key."

    key = (chat.id, user.id)
    draft = MANUAL_DRAFTS.setdefault(key, {"topic": "Custom Study Quiz", "questions": []})
    draft["questions"].append({
        "question": q_text,
        "options": opts,
        "correct": correct,
        "explanation": explanation,
    })
    q_count = len(draft["questions"])
    await msg.reply_text(
        f"✅ Question <code>#{q_count}</code> add ho gaya! Aur jodne ke liye <code>/addq</code> ya shuru karne ke liye <code>/startquiz</code>.",
        parse_mode="HTML",
    )


async def startquiz_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private" or not user:
        return
    key = (chat.id, user.id)
    draft = MANUAL_DRAFTS.pop(key, None)
    if not draft or not draft["questions"]:
        await msg.reply_text("Pehle <code>/addq</code> se kam se kam 1 question add karo.", parse_mode="HTML")
        return
    topic = " ".join(context.args or []).strip()[:80] or draft["topic"]
    session = _start_quiz_session(chat.id, topic, draft["questions"])
    await msg.reply_text(
        f"🎯 Manual Quiz start: <b>{escape(topic)}</b> (<code>{len(draft['questions'])}</code> questions).",
        parse_mode="HTML",
    )
    await _send_quiz_poll(context.bot, chat.id, session)


async def quiznext_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return
    session = ACTIVE_QUIZZES.get(chat.id)
    if not session:
        await msg.reply_text("Is group mein koi active quiz nahi hai.", parse_mode="HTML")
        return
    session["index"] += 1
    await _send_quiz_poll(context.bot, chat.id, session)


async def quizstop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return
    session = ACTIVE_QUIZZES.pop(chat.id, None)
    if not session:
        await msg.reply_text("Koi active quiz nahi chal raha.")
        return
    total = len(session["questions"])
    scores = sorted(session["scores"].values(), key=lambda x: x["score"], reverse=True)
    lines = [f"🛑 <b>Quiz Stopped</b> ({escape(session['topic'])})\n"]
    if scores:
        for rank, item in enumerate(scores[:10], 1):
            lines.append(f"{rank}. <b>{escape(item['name'])}</b> — <code>{item['score']}/{total}</code>")
    else:
        lines.append("<i>Koi score record nahi hua.</i>")
    await msg.reply_text("\n".join(lines), parse_mode="HTML")


async def poll_answer_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ans = update.poll_answer
    if not ans or not ans.user:
        return
    lookup = POLL_LOOKUP.get(ans.poll_id)
    if not lookup:
        return
    chat_id, correct_id, _ = lookup
    session = ACTIVE_QUIZZES.get(chat_id)
    if not session:
        return
    uid = ans.user.id
    if session["answered"].get(uid):
        return
    session["answered"][uid] = True
    rec = session["scores"].setdefault(uid, {"name": ans.user.first_name or "Student", "score": 0})
    rec["name"] = ans.user.first_name or rec["name"]
    if ans.option_ids and ans.option_ids[0] == correct_id:
        rec["score"] += 1


def register_handlers(app: Application):
    app.add_handler(CommandHandler("quiz", quiz_cmd))
    app.add_handler(CommandHandler("quizfile", quizfile_cmd))
    app.add_handler(CommandHandler("addq", addq_cmd))
    app.add_handler(CommandHandler("startquiz", startquiz_cmd))
    app.add_handler(CommandHandler("quiznext", quiznext_cmd))
    app.add_handler(CommandHandler("quizstop", quizstop_cmd))
    app.add_handler(PollAnswerHandler(poll_answer_watcher))
    app.add_handler(
        MessageHandler(filters.ChatType.GROUPS & filters.Document.ALL, document_quiz_watcher),
        group=11,
    )
