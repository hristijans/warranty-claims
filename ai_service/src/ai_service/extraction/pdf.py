"""Text extraction from a policy PDF. Pure: bytes in, text and page offsets out."""

import io
import unicodedata
from dataclasses import dataclass

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException

MIN_NON_WHITESPACE = 100  # keep equal to the backend's MIN_TEXT_CHARACTERS
MAX_PAGES = 500


class Unreadable(Exception):
    """The file is corrupt, encrypted or not a PDF."""


class Empty(Exception):
    """The file has too little text to be a policy (for example a scan)."""


@dataclass(frozen=True)
class Extracted:
    text: str
    page_offsets: list[int]  # start offset of each page in text


def _clean(page_text: str) -> str:
    page_text = page_text.encode("utf-8", "ignore").decode("utf-8")  # drop lone surrogates
    return unicodedata.normalize("NFC", page_text).replace("\r\n", "\n").replace("\r", "\n")


def extract(data: bytes) -> Extracted:
    pages: list[str] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > MAX_PAGES:
                raise Unreadable("too many pages")
            for page in pdf.pages:
                pages.append(_clean(page.extract_text() or ""))
    except (PdfminerException, ValueError, KeyError, TypeError, OSError, RecursionError) as exc:
        raise Unreadable(str(exc)) from exc
    except Exception as exc:  # pdfminer raises many types for malformed or encrypted files
        raise Unreadable(type(exc).__name__) from exc
    offsets: list[int] = []
    position = 0
    for page_text in pages:
        offsets.append(position)
        position += len(page_text) + 1  # pages are joined by one newline
    text = "\n".join(pages)
    if len("".join(text.split())) < MIN_NON_WHITESPACE:
        raise Empty
    return Extracted(text=text, page_offsets=offsets)
