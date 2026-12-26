import io
import logging
import re

logger = logging.getLogger(__name__)

MAX_DOC_BYTES = 2 * 1024 * 1024
MAX_SOURCE_CHARS = 24000


def clean_extracted_text(text: str) -> str:
    s = re.sub(r"\r\n?", "\n", text or "")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def infer_content_topic(source_text: str, fallback_label: str) -> str:
    lines = [ln.strip() for ln in (source_text or "").splitlines() if ln.strip()]
    for ln in lines[:12]:
        if len(ln) >= 6 and not ln.lower().startswith(("page ", "chapter ", "http")):
            return f"{ln[:70]} ({fallback_label[:30]})"
    return fallback_label[:80] or "Study Material"


def extract_pdf_text(raw_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = []
        for p in reader.pages[:40]:
            txt = (p.extract_text() or "").strip()
            if txt:
                pages.append(txt)
        return clean_extracted_text("\n\n".join(pages))
    except Exception as exc:
        logger.warning("quiz_docs: pypdf extract failed (%s)", exc)
        return ""


def extract_document_text(filename: str, raw_bytes: bytes) -> str:
    low = (filename or "").lower()
    if low.endswith(".pdf"):
        return extract_pdf_text(raw_bytes)
    return clean_extracted_text(raw_bytes.decode("utf-8", errors="ignore"))
