#!/usr/bin/env bash
# build-web.sh — 生成 web/dist（web-backend 从该目录提供 React SPA）
#
# 根因：web/dist 在 .gitignore 中，git pull 不会更新；若只重启 Python 而不构建，
# 浏览器会一直拿到旧 bundle（例如缺少「采集」等后来加入的路由）。
#
# 用法：在项目根执行  ./scripts/build-web.sh
# 跳过：SKIP_WEB_BUILD=1 ./scripts/build-web.sh
#
set -euo pipefail

if [[ "${SKIP_WEB_BUILD:-0}" == "1" ]]; then
    echo "[build-web] SKIP_WEB_BUILD=1，跳过前端构建"
    exit 0
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WEB_DIR="$SCRIPT_DIR/../web"

if ! command -v npm &>/dev/null; then
    echo "[build-web] ✗ 未找到 npm。请安装 Node.js LTS: https://nodejs.org/" >&2
    exit 1
fi

cd "$WEB_DIR"
echo "[build-web] 目录: $WEB_DIR"
if [[ -f package-lock.json ]]; then
    npm ci
else
    npm install
fi
npm run build
echo "[build-web] ✓ 完成 → $WEB_DIR/dist"
