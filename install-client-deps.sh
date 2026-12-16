#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$ROOT"
"${PYTHON:-python3}" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
printf '%s\n' '依赖安装完成，运行 ./start-client.sh 启动客户端。'
