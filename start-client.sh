#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$ROOT"
if [ -n "${PYTHON:-}" ]; then
    :
elif [ -x "$ROOT/.venv/bin/python" ]; then
    PYTHON="$ROOT/.venv/bin/python"
else
    PYTHON=python3
fi
if ! "$PYTHON" -c 'import PyQt6, yaml' >/dev/null 2>&1; then
    printf '%s\n' '缺少客户端 Python 依赖，请先运行 ./install-client-deps.sh' >&2
    exit 1
fi
exec "$PYTHON" "$ROOT/ui/main.py" client
