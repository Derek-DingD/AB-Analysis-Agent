#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

case "${1:-local}" in
  docker)
    exec docker compose up --build
    ;;
  backend)
    python_bin="${PYTHON_BIN:-.venv/bin/python}"
    env_args=()
    if [[ -f .env ]]; then env_args=(--env-file .env); fi
    exec "$python_bin" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 ${env_args[@]+"${env_args[@]}"}
    ;;
  frontend)
    node_bin="${NODE_BIN:-}"
    if [[ -z "$node_bin" ]]; then
      node_bin="$(command -v node || true)"
      bundled_node="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
      if [[ -x "$bundled_node" && ( -z "$node_bin" || "$node_bin" == */ChatGPT.app/Contents/Resources/node ) ]]; then
        node_bin="$bundled_node"
      fi
    fi
    if [[ -z "$node_bin" ]] || ! command -v "$node_bin" >/dev/null 2>&1; then
      echo "未找到 Node.js。请安装 Node.js 22.12 或更高版本，或用 NODE_BIN 指定可执行文件。" >&2
      exit 1
    fi
    cd frontend
    if [[ ! -f ./node_modules/vite/bin/vite.js ]]; then
      echo "缺少前端依赖，请在 frontend 目录运行 npm ci。" >&2
      exit 1
    fi
    exec "$node_bin" ./node_modules/vite/bin/vite.js --host 127.0.0.1
    ;;
  local)
    "$0" backend &
    backend_pid=$!
    trap 'kill "$backend_pid" 2>/dev/null || true' EXIT
    "$0" frontend
    ;;
  *)
    echo "Usage: $0 [local|backend|frontend|docker]" >&2
    exit 2
    ;;
esac
