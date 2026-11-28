#!/usr/bin/env bash
# Fails when the backend and ai_service images ship a different engine package.
set -euo pipefail
backend_image="${1:?backend image}"
ai_image="${2:?ai_service image}"
probe='import hashlib, pathlib, pydantic, engine
root = pathlib.Path(engine.__file__).parent
digest = hashlib.sha256()
for path in sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
    digest.update(path.relative_to(root).as_posix().encode())
    digest.update(path.read_bytes())
print(engine.ENGINE_VERSION, pydantic.VERSION, digest.hexdigest())'
a=$(docker run --rm "$backend_image" python -c "$probe")
b=$(docker run --rm "$ai_image" python -c "$probe")
echo "backend:    $a"
echo "ai_service: $b"
[ "$a" = "$b" ] || { echo "engine differs between images" >&2; exit 1; }
