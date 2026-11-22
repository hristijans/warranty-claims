"""The engine is vocabulary-free: catalog words never appear in its source."""

import re
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
EXEMPT_DIRS = {"fixtures"}
EXEMPT_FILES = {"vocabulary.txt", "test_vocabulary.py"}
SKIP_DIRS = {"__pycache__", ".venv", "node_modules", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


def _words() -> list[str]:
    path = Path(__file__).with_name("vocabulary.txt")
    return [w.strip().lower() for w in path.read_text().splitlines() if w.strip()]


def _source_files() -> list[Path]:
    found = []
    for path in sorted(ENGINE.rglob("*")):
        relative = path.relative_to(ENGINE).parts
        if not path.is_file() or path.name in EXEMPT_FILES:
            continue
        if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in relative):
            continue
        if "tests" in relative and EXEMPT_DIRS & set(relative):
            continue
        found.append(path)
    return found


def test_vocabulary_list_names_the_three_words() -> None:
    assert _words() == ["battery", "brand", "category"]


def test_scan_covers_engine_source() -> None:
    names = {p.name for p in _source_files()}
    assert "__init__.py" in names
    assert "test_vocabulary.py" not in names


def test_engine_source_has_no_catalog_vocabulary() -> None:
    pattern = re.compile("|".join(re.escape(w) for w in _words()), re.IGNORECASE)
    hits = []
    for path in _source_files():
        text = path.read_text(errors="ignore")
        rel = path.relative_to(ENGINE)
        hits += [f"{rel}: {m.group(0)}" for m in pattern.finditer(text)]
        hits += [f"{rel} (name): {m.group(0)}" for m in pattern.finditer(path.name)]
    assert hits == []
