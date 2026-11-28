"""Negative tests: a forbidden import must make import-linter fail."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / ".importlinter"


def _lint(cwd: Path, extra_path: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if extra_path is not None:
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = os.pathsep.join([str(extra_path), *([existing] if existing else [])])
    return subprocess.run(
        [str(Path(sys.executable).parent / "lint-imports"), "--config", str(CONFIG)],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_repo_contracts_pass() -> None:
    result = _lint(ROOT)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("violation", "content"),
    [
        ("engine/leak.py", "import config\n"),
        ("engine/leak.py", "import django\n"),
        ("health/leak.py", "import engine.internal\n"),
        ("engine/leak.py", "import celery\n"),
        ("engine/leak.py", "import ai_service\n"),
        ("engine/leak.py", "import redis\n"),
        ("engine/leak.py", "import fastapi\n"),
        ("ai_service/leak.py", "import django\n"),
        ("config/leak.py", "import ai_service\n"),
        ("ai_service/leak.py", "import config\n"),
        ("ai_service/leak.py", "import engine.internal\n"),
    ],
)
def test_forbidden_import_fails(tmp_path: Path, violation: str, content: str) -> None:
    for name in ("engine", "config", "health", "ai_service"):
        pkg = tmp_path / name
        pkg.mkdir()
        (pkg / "__init__.py").write_text("")
    (tmp_path / "engine" / "internal.py").write_text("")
    (tmp_path / violation).write_text(content)
    result = _lint(tmp_path, extra_path=tmp_path)
    assert result.returncode != 0, result.stdout
    assert "BROKEN" in result.stdout
