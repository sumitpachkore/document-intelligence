"""Turns an uploaded file into text.

- PDFs with a text layer are read directly with pdfplumber: no AI, exact text.
- Scans, photos and image-only PDFs are transcribed by the model. That text is marked as AI-read so the reviewer knows to
  compare it with the image.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import pdfplumber

from app import llm

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 5

OCR_SYSTEM = """You transcribe documents. Copy all text exactly as printed, top to bottom, line by line.
Keep each table row on one line, with cells separated by two spaces. Keep numbers, punctuation and spelling exactly as shown,
even if they look wrong. Do not summarise, translate, correct or add anything. Output plain text only."""


class ReadProblem(ValueError):
    """Shown to the user as-is."""


@dataclass
class ReadResult:
    text: str
    source: str  # "pdf-text", "ai-ocr" or "none"
    mime: str
    pages: int
    note: str | None = None


def sniff(raw: bytes) -> str:
    if raw.startswith(b"%PDF"):
        return "application/pdf"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    raise ReadProblem("Only PDF, PNG, JPG and WEBP files are supported.")


def read(raw: bytes) -> ReadResult:
    if not raw:
        raise ReadProblem("The file is empty.")
    if len(raw) > MAX_BYTES:
        raise ReadProblem("The file is larger than 10 MB.")
    mime = sniff(raw)
    pages = 1
    if mime == "application/pdf":
        try:
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                pages = len(pdf.pages)
                if pages > MAX_PAGES:
                    raise ReadProblem(f"The PDF has {pages} pages; up to {MAX_PAGES} are supported.")
                text = "\n".join((p.extract_text() or "") for p in pdf.pages).strip()
        except ReadProblem:
            raise
        except Exception:
            raise ReadProblem("The PDF could not be opened. It may be damaged or password-protected.") from None
        if len(text) >= 40:
            return ReadResult(text, "pdf-text", mime, pages)
        note = "This PDF has no text layer (it is a scan)."
    else:
        note = "This is an image."

    if llm.provider() is None:
        return ReadResult("", "none", mime, pages, note + " Reading scans and photos needs the AI key, so fill in the fields by hand.")
    try:
        text = llm.call(OCR_SYSTEM, "Transcribe this document.", file=(raw, mime)).strip()
    except Exception as e:
        return ReadResult("", "none", mime, pages, note + f" The AI could not read it ({llm.describe_error(e)}). Fill in the fields by hand.")
    return ReadResult(text, "ai-ocr", mime, pages, note + " Its text was read by AI: compare the fields with the image.")
