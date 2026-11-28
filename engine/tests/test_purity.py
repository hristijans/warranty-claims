"""engine/src may import only the standard library, pydantic and itself, and never read a clock."""

import ast
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "engine"
ALLOWED = set(sys.stdlib_module_names) | {"pydantic", "engine"}


def test_imports_are_stdlib_or_pydantic() -> None:
    bad = []
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            bad += [f"{path.name}: {n}" for n in names if n.split(".")[0] not in ALLOWED]
    assert bad == []


def test_no_clock_calls() -> None:
    pattern = re.compile(r"datetime\.now|date\.today|time\.time|utcnow")
    assert [p.name for p in SRC.rglob("*.py") if pattern.search(p.read_text())] == []
