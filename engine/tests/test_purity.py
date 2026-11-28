"""engine/src may import only the standard library, pydantic and itself, and never read a clock."""

import ast
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "engine"
DENIED = {
    "os", "socket", "ssl", "urllib", "http", "subprocess", "random", "uuid", "time", "sqlite3",
    "asyncio", "threading", "multiprocessing", "secrets",
}  # fmt: skip
ALLOWED = (set(sys.stdlib_module_names) - DENIED) | {"pydantic", "engine"}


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


CLOCK = re.compile(r"\.now\(|today\(|time\.|utcnow|monotonic|perf_counter|uuid")


def clock_users(root: Path) -> list[str]:
    return [p.name for p in root.rglob("*.py") if CLOCK.search(p.read_text(encoding="utf-8"))]


def test_no_clock_calls() -> None:
    assert clock_users(SRC) == []


def test_clock_scan_catches_a_clock_call(tmp_path: Path) -> None:
    (tmp_path / "leak.py").write_text("import datetime\nx = datetime.datetime.now()\n")
    assert clock_users(tmp_path) == ["leak.py"]
