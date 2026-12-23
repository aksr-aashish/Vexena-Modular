import asyncio
import json
import logging
import re
import unicodedata
import httpx
from vexena.utils.helpers import get_gemini_api_key, get_gemini_model

logger = logging.getLogger(__name__)

_STOPWORDS = {
    "the", "and", "for", "you", "this", "that", "with", "from", "have", "your",
    "hai", "ko", "ke", "ka", "ki", "se", "me", "mein", "par", "aur", "nahi",
    "kya", "ho", "raha", "karo", "bhai", "are", "was", "will", "not", "but",
    "free", "link", "click", "here", "please", "pls", "bro", "sir", "mam",
    "hello", "hii", "hey", "ok", "okay", "yes", "msg", "message", "group",
}

_ALLOWED_VERDICTS = {"Likely Scam", "Likely Spam", "Uncertain", "Normal Chat"}


def _clean_phrase(raw: str) -> str:
    if not raw:
        return ""
    s = re.sub(r"[\r\n\t]+", " ", str(raw)).strip().lower()
    s = s.strip("`'\".,;:!?()[]{}<>-_/\\")
    s = re.sub(r"\s+", " ", s)[:60].strip()
    if len(s) < 3:
        return ""
    parts = [p for p in s.split() if p]
    if len(parts) == 1 and parts[0] in _STOPWORDS:
        return ""
    return s


def _trim_word_boundary(text: str, max_len: int = 45) -> str:
    """Words ko beech se kate bina max_len tak trim karta hai (Hindi/Unicode safe)."""
    s = re.sub(r"\s+", " ", (text or "")).strip()
    if len(s) <= max_len:
        return s
    cut = s[:max_len]
    last_space = cut.rfind(" ")
    return cut[:last_space].strip() if last_space > 0 else cut.strip()


def local_extract_phrase(text: str) -> str:
    """AI unavailable hone par message se clean 2-4 word fallback phrase nikalta hai."""
    sample = (text or "")[:500].strip()
    if not sample:
        return ""
    ascii_norm = (
        unicodedata.normalize("NFKD", sample)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    if ascii_norm.strip():
        words = [
            w
            for w in re.findall(r"[a-z0-9]{4,}", ascii_norm)
            if w not in _STOPWORDS and not w.isdigit()
        ]
        unique = list(dict.fromkeys(words))
        if unique:
            return _clean_phrase(" ".join(unique[:4]))
        return _clean_phrase(_trim_word_boundary(ascii_norm, 45))
    return _clean_phrase(_trim_word_boundary(sample, 45))


def _extract_json_block(raw_text: str) -> dict | None:
    s = (raw_text or "").strip()
    if not s:
        return None
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s).strip()
    try:
        data = json.loads(s)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", s, flags=re.DOTALL)
        if not match:
            return None
        try:
            data = json.loads(match.group(0))
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None


def _extract_response_text(body: dict) -> str:
    """Interactions API (steps/outputs) aur generateContent API dono se text nikalta hai."""
    # 1. Interactions API v1beta: {"steps": [{"type": "model_output", "content": [{"text": "..."}]}]}
    steps = body.get("steps")
    if isinstance(steps, list):
        chunks = []
        for step in steps:
            if not isinstance(step, dict):
                continue
            if step.get("type") == "thought":
                continue
            content = step.get("content")
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        chunks.append(part["text"])
            elif isinstance(content, str):
                chunks.append(content)
        if chunks:
            return "".join(chunks).strip()

    # 2. Interactions API alternate: {"outputs": [{"type": "text", "text": "..."}]}
    outputs = body.get("outputs")
    if isinstance(outputs, list):
        chunks = []
        for item in outputs:
            if isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    chunks.append(item["text"])
                elif isinstance(item.get("content"), str):
                    chunks.append(item["content"])
        if chunks:
            return "".join(chunks).strip()

    # 3. Standard generateContent API: {"candidates": [...]}
    candidates = body.get("candidates") or []
    parts = (((candidates[0] if candidates else {}).get("content") or {}).get("parts")) or []
    raw_out = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
    if raw_out:
        return raw_out

    # 4. Direct fallback
    for key in ("text", "output"):
        if isinstance(body.get(key), str):
            return body[key].strip()
    return ""


async def _post_gemini_json(url: str, api_key: str, payload: dict) -> tuple[int, dict | None]:
    """Pehle httpx try karta hai; Termux DNS/ConnectError aane par curl fallback use karta hai."""
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            return resp.status_code, (resp.json() if resp.status_code == 200 else None)
    except httpx.HTTPError:
        proc = await asyncio.create_subprocess_exec(
            "curl", "-sS", "-m
