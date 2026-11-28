"""Clause splitting and links. Pure functions over text and a stored Rule Set dict."""

import bisect
import re
from dataclasses import dataclass
from typing import Any

_BLANK_LINE = re.compile(r"\r?\n[ \t\f\v\r]*\r?\n")


@dataclass(frozen=True)
class Span:
    start: int
    end: int  # exclusive


def trimmed(text: str, start: int, end: int) -> Span | None:
    """The span with surrounding whitespace removed, or None when nothing is left."""
    chunk = text[start:end]
    stripped = chunk.strip()
    if not stripped:
        return None
    lead = len(chunk) - len(chunk.lstrip())
    return Span(start + lead, start + lead + len(stripped))


def initial_spans(text: str) -> list[Span]:
    """Split at blank lines into non-empty, trimmed, non-overlapping spans covering all text."""
    spans: list[Span] = []
    position = 0
    for match in _BLANK_LINE.finditer(text):
        span = trimmed(text, position, match.start())
        if span:
            spans.append(span)
        position = match.end()
    last = trimmed(text, position, len(text))
    if last:
        spans.append(last)
    return spans


def page_of(page_offsets: list[int], char_start: int) -> int:
    """1-based page holding the character at char_start."""
    return max(1, bisect.bisect_right(page_offsets, char_start))


@dataclass(frozen=True)
class Link:
    kind: str  # "rule", "question" or "guidance"
    id: str
    char_start: int
    char_end: int


def links_in(rule_set: dict[str, Any], document_id: int) -> list[Link]:
    """Rules and Questions of a stored Rule Set that cite this document."""
    found: list[Link] = []
    for kind, key in (("rule", "rules"), ("question", "questions")):
        for item in rule_set.get(key) or []:
            ref = item.get("source_clause") if isinstance(item, dict) else None
            if not isinstance(ref, dict) or str(ref.get("document_id")) != str(document_id):
                continue
            start, end = ref.get("char_start"), ref.get("char_end")
            if (
                isinstance(start, int)
                and isinstance(end, int)
                and not isinstance(start, bool)
                and not isinstance(end, bool)
                and 0 <= start <= end
            ):
                found.append(Link(kind, str(item.get("id", "")), start, end))
    return found


def links_to(links: list[Link], span_start: int, span_end: int) -> list[Link]:
    """Links whose cited span touches the clause span (a straddling link counts for both)."""
    return [
        x
        for x in links
        if (x.char_start < span_end and x.char_end > span_start)
        or (x.char_start == x.char_end and span_start <= x.char_start <= span_end)
    ]


def things(links: list[Link]) -> str:
    """Plural nouns of the kinds linked, for "In use by {count} {things}"."""
    names = [
        n
        for n, kind in (("rules", "rule"), ("questions", "question"), ("guidance", "guidance"))
        if any(x.kind == kind for x in links)
    ]
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 2 else names)
