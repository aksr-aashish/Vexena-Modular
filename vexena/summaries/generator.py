import logging
from vexena.antispam import ai_review
from vexena.utils.helpers import get_gemini_api_key, get_gemini_model

logger = logging.getLogger(__name__)


def _build_transcript(messages: list[dict]) -> str:
    return "\n".join(f"- {m['sender']}: {m['text']}" for m in messages[-120:])


def _fallback_summary(messages: list[dict], reason: str = "") -> str:
    senders = list(dict.fromkeys(m["sender"] for m in messages))[:6]
    bullets = "\n".join(f"• {m['text'][:90]}" for m in messages[-4:])
    note = f" ({reason[:90]})" if reason else ""
    return (
        f"• <b>Active:</b> {', '.join(senders) or 'Members'}\n"
        f"• <b>Recent Highlights:</b>\n{bullets}\n"
        f"<i>(Local fallback{note})</i>"
    )


async def generate_summary(chat_title: str, messages: list[dict]) -> tuple[str, str]:
    api_key = get_gemini_api_key()
    if not api_key:
        return _fallback_summary(messages, "GEMINI_API_KEY missing"), "fallback"

    model = get_gemini_model().removeprefix("models/").split(":", 1)[0].strip() or "gemini-2.5-flash"
    host = "generativelanguage.googleapis.com"
    prompt = (
        f"Summarize this Telegram group chat ('{chat_title}') in short, crisp Hinglish bullet points.\n"
        "Include: main topics, decisions/questions, and pending action items.\n\n"
        f"{_build_transcript(messages)}"
    )

    if api_key.startswith("AQ."):
        url = f"https://{host}/v1beta/interactions"
        payload = {"model": model, "input": prompt}
    else:
        url = f"https://{host}/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 700},
        }

    try:
        code, body = await ai_review._post_gemini_json(url, api_key, payload)
        if code != 200 or not isinstance(body, dict):
            return _fallback_summary(messages, ai_review.LAST_GEMINI_ERROR or f"HTTP {code}"), "fallback"
        text = ai_review._extract_response_text(body)
        if not text:
            return _fallback_summary(messages, "empty AI response"), "fallback"
        return text[:1800], "gemini"
    except Exception as exc:
        logger.warning("summary generator failed: %s", exc)
        return _fallback_summary(messages, type(exc).__name__), "fallback"
