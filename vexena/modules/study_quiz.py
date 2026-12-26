import asyncio
import hashlib
import logging
from html import escape
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    PollAnswerHandler,
    filters,
)
from vexena.modules.quiz_docs import (
    MAX_DOC_BYTES,
    extract_document_text,
    infer_content_topic,
)
from vexena.modules.quiz_gen import MAX_QUIZ_QUESTIONS, generate_mcqs
from vexena.modules.quiz_runner import (
    ACTIVE_QUIZZES,
    DEFAULT_AUTO_INTERVAL_SECS,
    cancel_auto_task,
    record_poll_answer,
    schedule_auto_advance,
    send_leaderboard_and_finish,
    send_quiz_poll,
    start_quiz_session,
)
from vexena.utils.helpers import is_group_admin

logger = logging.getLogger(__name__)

MANUAL_DRAFTS: dict[tuple[int, int], dict] = {}
PENDING_FILE_COUNTS: dict[tuple[int, int], int] = {}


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
            f"• <code>/quiz &lt;topic&gt; [1-{MAX_QUIZ_QUESTIONS}]</code> — Auto-next <code>{DEFAULT_AUTO_INTERVAL_SECS}s</code> (max 2 calls)\n"
            f"• <code>/quiz manual &lt;topic&gt; 50</code> — Sirf <code>/quiznext</code>\n"
            f"• <code>/quizfile [1-{MAX_QUIZ_QUESTIONS}]</code> — <code>.pdf</code> ya <code>.txt</code>\n"
            "• <code>/addq Q | O1 | O2 | O3 | O4 | 1-4</code> | <code>/startquiz</code> | <code>/quiznext</code> | <code>/quizstop</code>",
            parse_mode="HTML",
        )
        return

    auto_interval = DEFAULT_AUTO_INTERVAL_SECS
    if args[0].lower() == "manual":
        auto_interval = 0
        args = args[1:]

    count = 5
    if len(args) > 1 and args[-1].isdigit():
        count = max(1, min(MAX_QUIZ_QUESTIONS, int(args[-1])))
        args = args[:-1]
    topic = " ".join(args).strip()[:100] or "General Study"

    status = await msg.reply_text(
        f"🧠 <b>{escape(topic)}</b> ke liye <code>{count}</code> MCQs taiyar kar raha hoon...",
        parse_mode="HTML",
    )
    questions, source = await generate_mcqs(topic, count)
    session = start_quiz_session(chat.id, topic, questions, auto_interval=auto_interval)
    mode_note = f"Har <code>{auto_interval}s</code> mein auto-next." if auto_interval > 0 else "Manual: <code>/quiznext</code>."
    await status.edit_text(
        f"✅ Quiz ready (<code>{source}</code> · <code>{len(questions)}</code> Qs). {mode_note}",
        parse_mode="HTML",
    )
    if await send_quiz_poll(context.bot, chat.id, session):
        schedule_auto_advance(context.bot, chat.id, session)


async def quizfile_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private" or not user:
        return
    count = 5
    if context.args and context.args[0].isdigit():
        count = max(1, min(MAX_QUIZ_QUESTIONS, int(context.args[0])))
    PENDING_FILE_COUNTS[(chat.id, user.id)] = count
    await msg.reply_text(
        f"📄 Ab apni <b>.pdf</b> ya <b>.txt</b> file bhejein (<code>{count}</code> questions banenge).",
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
    status = await msg.reply_text(
        f"📖 <code>{escape(fname)}</code> ka content padh kar <code>{count}</code> MCQs bana raha hoon...",
        parse_mode="HTML",
    )

    try:
        tg_file = await context.bot.get_file(doc.file_id)
        raw_bytes = bytes(await tg_file.download_as_bytearray())
        source_text = await asyncio.to_thread(extract_document_text, fname, raw_bytes)
    except Exception as exc:
        logger.warning("study_quiz: doc read failed (%s)", exc)
        await status.edit_text("⚠️ File read nahi ho payi.", parse_mode="HTML")
        return

    if not source_text:
        await status.edit_text("⚠️ File se readable text nahi nikal paya.", parse_mode="HTML")
        return

    digest = hashlib.sha256(raw_bytes + f"|{count}".encode("utf-8")).hexdigest()
    topic_label = infer_content_topic(source_text, fname)
    questions, source = await generate_mcqs(topic_label, count, source_text=source_text, cache_digest=digest)
    session = start_quiz_session(chat.id, topic_label, questions, auto_interval=DEFAULT_AUTO_INTERVAL_SECS)
    await status.edit_text(
        f"✅ Content Quiz ready (<code>{source}</code> · <code>{len(questions)}</code> Qs). Har <code>{DEFAULT_AUTO_INTERVAL_SECS}s</code> mein auto-next.",
        parse_mode="HTML",
    )
    if await send_quiz_poll(context.bot, chat.id, session):
        schedule_auto_advance(context.bot, chat.id, session)


async def addq_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private" or not user:
        return
    parts = [p.strip() for p in " ".join(context.args or "").strip().split("|")]
    if len(parts) < 6:
        await msg.reply_text("Format: <code>/addq Q | Opt1 | Opt2 | Opt3 | Opt4 | 1-4 | note</code>", parse_mode="HTML")
        return
    opts = [p[:95] for p in parts[1:5]]
    if any(not o for o in opts):
        await msg.reply_text("⚠️ Sabhi 4 options bharna zaroori hai.", parse_mode="HTML")
        return
    try:
        correct = max(0, min(3, int(parts[5]) - 1))
    except ValueError:
        correct = 0
    draft = MANUAL_DRAFTS.setdefault((chat.id, user.id), {"topic": "Custom Study Quiz", "questions": []})
    draft["questions"].append({
        "question": parts[0][:280],
        "options": opts,
        "correct": correct,
        "explanation": parts[6][:180] if len(parts) > 6 and parts[6] else "Manual answer key.",
    })
    await msg.reply_text(f"✅ Question <code>#{len(draft['questions'])}</code> add ho gaya!", parse_mode="HTML")


async def startquiz_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or chat.type == "private" or not user:
        return
    draft = MANUAL_DRAFTS.pop((chat.id, user.id), None)
    if not draft or not draft["questions"]:
        await msg.reply_text("Pehle <code>/addq</code> se question add karo.", parse_mode="HTML")
        return
    topic = " ".join(context.args or []).strip()[:80] or draft["topic"]
    session = start_quiz_session(chat.id, topic, draft["questions"], auto_interval=DEFAULT_AUTO_INTERVAL_SECS)
    await msg.reply_text(f"🎯 Manual Quiz start: <b>{escape(topic)}</b> (<code>{len(draft['questions'])}</code> Qs).", parse_mode="HTML")
    if await send_quiz_poll(context.bot, chat.id, session):
        schedule_auto_advance(context.bot, chat.id, session)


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
    if await send_quiz_poll(context.bot, chat.id, session):
        schedule_auto_advance(context.bot, chat.id, session)


async def quizstop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update):
        return
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return
    session = ACTIVE_QUIZZES.get(chat.id)
    if not session:
        cancel_auto_task(chat.id)
        await msg.reply_text("Koi active quiz nahi chal raha.")
        return
    await send_leaderboard_and_finish(context.bot, chat.id, session, stopped=True)


async def quizstop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.message or not query.data:
        return
    if not await is_group_admin(update):
        await query.answer("Sirf Admin/Owner quiz stop kar sakte hain!", show_alert=True)
        return
    chat_id = query.message.chat.id
    cancel_auto_task(chat_id)
    session = ACTIVE_QUIZZES.pop(chat_id, None)
    await query.answer("Quiz stopped!")
    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except TelegramError:
        pass
    if session:
        await send_leaderboard_and_finish(context.bot, chat_id, session, stopped=True)


async def poll_answer_watcher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ans = update.poll_answer
    if not ans or not ans.user:
        return
    record_poll_answer(ans.poll_id, ans.user.id, ans.user.first_name or "Student", list(ans.option_ids or []))


def register_handlers(app: Application):
    app.add_handler(CommandHandler("quiz", quiz_cmd))
    app.add_handler(CommandHandler("quizfile", quizfile_cmd))
    app.add_handler(CommandHandler("addq", addq_cmd))
    app.add_handler(CommandHandler("startquiz", startquiz_cmd))
    app.add_handler(CommandHandler("quiznext", quiznext_cmd))
    app.add_handler(CommandHandler("quizstop", quizstop_cmd))
    app.add_handler(CallbackQueryHandler(quizstop_callback, pattern="^qstop_"))
    app.add_handler(PollAnswerHandler(poll_answer_watcher))
    app.add_handler(
        MessageHandler(filters.ChatType.GROUPS & filters.Document.ALL, document_quiz_watcher),
        group=11,
    )
