import asyncio
import logging
import time
from collections import OrderedDict
from html import escape
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Poll
from telegram.error import RetryAfter, TelegramError

logger = logging.getLogger(__name__)

DEFAULT_AUTO_INTERVAL_SECS = 30
ACTIVE_QUIZZES: dict[int, dict] = {}
AUTO_TASKS: dict[int, asyncio.Task] = {}

MAX_POLL_LOOKUP = 2000
POLL_LOOKUP: OrderedDict[str, tuple[int, int, float]] = OrderedDict()


def remember_poll(poll_id: str, chat_id: int, correct_id: int) -> None:
    POLL_LOOKUP[poll_id] = (chat_id, correct_id, time.time())
    POLL_LOOKUP.move_to_end(poll_id)
    while len(POLL_LOOKUP) > MAX_POLL_LOOKUP:
        POLL_LOOKUP.popitem(last=False)


def cancel_auto_task(chat_id: int) -> None:
    task = AUTO_TASKS.pop(chat_id, None)
    if task and not task.done():
        task.cancel()


def start_quiz_session(
    chat_id: int,
    topic: str,
    questions: list[dict],
    auto_interval: int = DEFAULT_AUTO_INTERVAL_SECS,
) -> dict:
    cancel_auto_task(chat_id)
    session = {
        "topic": topic,
        "questions": questions,
        "index": 0,
        "scores": {},
        "answered": {},
        "started_at": time.time(),
        "auto_interval": max(0, int(auto_interval)),
    }
    ACTIVE_QUIZZES[chat_id] = session
    return session


def _stop_keyboard(chat_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🛑 Stop Quiz", callback_data=f"qstop_{chat_id}")
    ]])


async def send_leaderboard_and_finish(bot, chat_id: int, session: dict, stopped: bool = False) -> None:
    cancel_auto_task(chat_id)
    ACTIVE_QUIZZES.pop(chat_id, None)
    qs = session["questions"]
    title = "🛑 <b>Quiz Stopped (Instant)</b>" if stopped else "🏁 <b>Quiz Complete!</b>"
    lines = [f"{title} ({escape(session['topic'])})\n"]
    scores = sorted(session["scores"].values(), key=lambda x: x["score"], reverse=True)
    if scores:
        for rank, item in enumerate(scores[:10], 1):
            lines.append(f"{rank}. <b>{escape(item['name'])}</b> — <code>{item['score']}/{len(qs)}</code>")
    else:
        lines.append("<i>Kisi ne answer submit nahi kiya.</i>")
    await bot.send_message(chat_id, "\n".join(lines), parse_mode="HTML")


async def send_quiz_poll(bot, chat_id: int, session: dict) -> bool:
    idx = session["index"]
    qs = session["questions"]
    if idx >= len(qs):
        await send_leaderboard_and_finish(bot, chat_id, session, stopped=False)
        return False

    q = qs[idx]
    session["answered"] = {}
    q_text = f"[{idx+1}/{len(qs)}] {q['question']}"[:295]
    try:
        msg = await bot.send_poll(
            chat_id=chat_id,
            question=q_text,
            options=q["options"],
            type=Poll.QUIZ,
            correct_option_id=q["correct"],
            explanation=q["explanation"][:200],
            is_anonymous=False,
            reply_markup=_stop_keyboard(chat_id),
        )
    except RetryAfter as exc:
        await asyncio.sleep(min(30.0, float(exc.retry_after) + 1.0))
        msg = await bot.send_poll(
            chat_id=chat_id,
            question=q_text,
            options=q["options"],
            type=Poll.QUIZ,
            correct_option_id=q["correct"],
            explanation=q["explanation"][:200],
            is_anonymous=False,
            reply_markup=_stop_keyboard(chat_id),
        )
    if msg.poll:
        remember_poll(msg.poll.id, chat_id, q["correct"])
    return True


async def _auto_advance_loop(bot, chat_id: int, interval: int) -> None:
    try:
        while True:
            await asyncio.sleep(interval)
            session = ACTIVE_QUIZZES.get(chat_id)
            if not session:
                break
            session["index"] += 1
            if not await send_quiz_poll(bot, chat_id, session):
                break
    except asyncio.CancelledError:
        pass
    except TelegramError as exc:
        logger.warning("quiz_runner auto-advance error (%s): %s", chat_id, exc)
    finally:
        AUTO_TASKS.pop(chat_id, None)


def schedule_auto_advance(bot, chat_id: int, session: dict) -> None:
    cancel_auto_task(chat_id)
    interval = int(session.get("auto_interval") or 0)
    if interval > 0 and len(session["questions"]) > 1:
        AUTO_TASKS[chat_id] = asyncio.create_task(_auto_advance_loop(bot, chat_id, interval))


def record_poll_answer(poll_id: str, user_id: int, user_name: str, option_ids: list[int]) -> None:
    lookup = POLL_LOOKUP.get(poll_id)
    if not lookup:
        return
    POLL_LOOKUP.move_to_end(poll_id)
    chat_id, correct_id, _ = lookup
    session = ACTIVE_QUIZZES.get(chat_id)
    if not session or session["answered"].get(user_id):
        return
    session["answered"][user_id] = True
    rec = session["scores"].setdefault(user_id, {"name": user_name or "Student", "score": 0})
    rec["name"] = user_name or rec["name"]
    if option_ids and option_ids[0] == correct_id:
        rec["score"] += 1
