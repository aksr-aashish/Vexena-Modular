import hashlib
import logging
import re
import time
from collections import OrderedDict
from vexena.antispam import ai_review
from vexena.modules.quiz_docs import MAX_SOURCE_CHARS
from vexena.utils.helpers import get_gemini_api_key, get_gemini_model

logger = logging.getLogger(__name__)

MAX_QUIZ_QUESTIONS = 50
MAX_GEMINI_CALLS = 2

QUIZ_CACHE: OrderedDict[str, tuple[str, list[dict], float]] = OrderedDict()
MAX_QUIZ_CACHE = 40
QUIZ_CACHE_TTL = 3600.0


def cache_get(digest: str) -> tuple[str, list[dict]] | None:
    entry = QUIZ_CACHE.get(digest)
    if not entry:
        return None
    topic, qs, ts = entry
    if (time.time() - ts) > QUIZ_CACHE_TTL:
        QUIZ_CACHE.pop(digest, None)
        return None
    QUIZ_CACHE.move_to_end(digest)
    return topic, [dict(q) for q in qs]


def cache_set(digest: str, topic: str, qs: list[dict]) -> None:
    QUIZ_CACHE[digest] = (topic, [dict(q) for q in qs], time.time())
    QUIZ_CACHE.move_to_end(digest)
    while len(QUIZ_CACHE) > MAX_QUIZ_CACHE:
        QUIZ_CACHE.popitem(last=False)


def local_context_questions(topic: str, count: int, source_text: str = "") -> list[dict]:
    safe_topic = (topic or "General Study").strip()[:60]
    sentences = []
    if source_text:
        for p in re.split(r"(?<=[.!?।])\s+|\n+", source_text):
            s = re.sub(r"\s+", " ", p).strip()
            if 35 <= len(s) <= 220 and not s.lower().startswith(("http", "page ")):
                sentences.append(s)

    out: list[dict] = []
    seen_q: set[str] = set()

    for s in sentences:
        if len(out) >= count:
            break
        key = re.sub(r"\W+", "", s.lower())[:60]
        if key in seen_q:
            continue
        seen_q.add(key)
        correct_opt = s[:90]
        opts = [
            correct_opt,
            f"{safe_topic} ka unrelated statement",
            "Notes mein aisa koi rule nahi diya gaya",
            "Opposite/incorrect concept",
        ]
        rot = len(out) % 4
        opts = opts[rot:] + opts[:rot]
        out.append({
            "question": f"Context check ({safe_topic}): Kaunsa statement notes ke mutabik sahi hai?",
            "options": opts,
            "correct": rot,
            "explanation": f"Source excerpt: {correct_opt[:140]}",
        })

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

    idx = 0
    while len(out) < count:
        base = dict(bank[idx % len(bank)])
        if idx >= len(bank):
            base["question"] = f"Q{len(out)+1} ({safe_topic}): Kaunsa statement sahi hai?"
        out.append(base)
        idx += 1
    return out[:count]


def _normalize_quiz_items(raw_items: list, count: int) -> list[dict]:
    cleaned: list[dict] = []
    for entry in raw_items or []:
        if not isinstance(entry, dict):
            continue
        q_raw = entry.get("q") if "q" in entry else entry.get("question")
        o_raw = entry.get("o") if "o" in entry else entry.get("options")
        a_raw = entry.get("a") if "a" in entry else entry.get("correct")
        e_raw = entry.get("e") if "e" in entry else entry.get("explanation")

        q = re.sub(r"\s+", " ", str(q_raw or "")).strip()[:280]
        opts = [
            re.sub(r"\s+", " ", str(o or "")).strip()[:95]
            for o in (o_raw or [])
            if str(o or "").strip()
        ]
        if not q or len(opts) < 4:
            continue
        opts = opts[:4]
        try:
            correct = int(a_raw if a_raw is not None else 0)
        except (TypeError, ValueError):
            correct = 0
        if correct < 0 or correct >= 4:
            correct = 0
        exp = re.sub(r"\s+", " ", str(e_raw or "")).strip()[:180]
        cleaned.append({
            "question": q,
            "options": opts,
            "correct": correct,
            "explanation": exp or "Option verify kar lein.",
        })
        if len(cleaned) >= count:
            break
    return cleaned


async def _generate_batch_with_gemini(
    topic: str,
    need_count: int,
    source_text: str = "",
    avoid_questions: list[str] | None = None,
) -> tuple[list[dict], bool]:
    api_key = get_gemini_api_key()
    if not api_key:
        return [], False

    model = (
        get_gemini_model().removeprefix("models/").split(":", 1)[0].strip()
        or "gemini-2.5-flash"
    )
    host = "generativelanguage.googleapis.com"
    context_block = ""
    if source_text:
        context_block = (
            "\nStudy Material Context:\n"
            f"\"\"\"{source_text[:MAX_SOURCE_CHARS]}\"\"\"\n"
            "RULES: Ask ONLY subject/content MCQs from facts/concepts inside the text. "
            "NEVER ask what type of PDF/file this is.\n"
        )

    avoid_block = ""
    if avoid_questions:
        sample = ", ".join(q[:60] for q in avoid_questions[-25:])
        avoid_block = f"\nAvoid repeating: {sample}\n"

    prompt = (
        f"Generate {need_count} unique 4-option MCQs in Hinglish/English on '{topic}'. "
        "Keep options <=85 chars, a=0..3, e=short note.\n"
        f"{context_block}{avoid_block}"
        'Return ONLY compact JSON: {"qs":[{"q":"...","o":["A","B","C","D"],"a":0,"e":"..."}]}'
    )

    if api_key.startswith("AQ."):
        url = f"https://{host}/v1beta/interactions"
        payload = {"model": model, "input": prompt}
    else:
        url = f"https://{host}/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.45,
                "maxOutputTokens": 6500,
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
        raw_qs = (parsed or {}).get("qs") or (parsed or {}).get("questions") or []
        if not raw_qs:
            return [], False
        return _normalize_quiz_items(raw_qs, need_count), True
    except Exception as exc:
        logger.warning("quiz_gen batch failed (%s)", exc)
        return [], False


async def generate_mcqs(
    topic: str,
    count: int,
    source_text: str = "",
    cache_digest: str | None = None,
) -> tuple[list[dict], str]:
    target = max(1, min(MAX_QUIZ_QUESTIONS, count))
    digest = cache_digest or hashlib.sha256(
        f"{topic.lower()}|{target}|{source_text[:4000]}".encode("utf-8", errors="ignore")
    ).hexdigest()

    cached = cache_get(digest)
    if cached and len(cached[1]) >= target:
        return cached[1][:target], "cache"

    if not get_gemini_api_key():
        return local_context_questions(topic, target, source_text=source_text), "fallback"

    collected: list[dict] = []
    seen_norm: set[str] = set()
    used_gemini = False

    for call_idx in range(MAX_GEMINI_CALLS):
        if len(collected) >= target:
            break
        remaining = target - len(collected)
        ask_count = min(remaining, 30 if call_idx == 0 else remaining)
        avoid = [q["question"] for q in collected]
        batch, ok = await _generate_batch_with_gemini(
            topic=topic,
            need_count=ask_count,
            source_text=source_text,
            avoid_questions=avoid if avoid else None,
        )
        if not ok or not batch:
            break
        used_gemini = True
        for item in batch:
            key = re.sub(r"\W+", "", item["question"].lower())
            if key not in seen_norm:
                seen_norm.add(key)
                collected.append(item)
                if len(collected) >= target:
                    break

    if len(collected) < target:
        for fb in local_context_questions(topic, target * 2, source_text=source_text):
            key = re.sub(r"\W+", "", fb["question"].lower())
            if key not in seen_norm:
                seen_norm.add(key)
                collected.append(fb)
                if len(collected) >= target:
                    break

    final_qs = collected[:target]
    if used_gemini:
        cache_set(digest, topic, final_qs)
        return final_qs, "gemini"
    return final_qs, "fallback"
