#!/usr/bin/env bash
# install-pc.sh — 在 Ubuntu PC 上安装 parrot-collector 后端服务
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

echo "=== Parrot Collector PC 端安装 ==="
echo "    项目目录: $PROJECT_DIR"

echo ""
echo "[1/5] 安装 Python 依赖..."
pip install fastapi "uvicorn[standard]" httpx sqlalchemy aiofiles \
            librosa numpy scipy soundfile respx pytest pytest-asyncio -q

echo ""
echo "[2/5] 构建 Web 前端（web/dist）..."
echo "    （web-backend 只从 web/dist 提供 UI；跳过: SKIP_WEB_BUILD=1）"
chmod +x "$PROJECT_DIR/scripts/build-web.sh" 2>/dev/null || true
"$PROJECT_DIR/scripts/build-web.sh"

echo ""
echo "[3/5] 初始化数据库..."
python3 -c "
import sys; sys.path.insert(0, '.')
from shared.db import get_session_factory
get_session_factory('recordings/parrot.db')
print('  DB initialized at recordings/parrot.db')
"

echo ""
echo "[4/5] 安装 systemd 服务..."
for svc in collector processor web-backend; do
    sudo cp "$PROJECT_DIR/deploy/systemd/${svc}.service" \
             "/etc/systemd/system/parrot-${svc}.service"
    echo "  Installed parrot-${svc}.service"
done
sudo systemctl daemon-reload
for svc in collector processor web-backend; do
    sudo systemctl enable "parrot-${svc}"
    sudo systemctl restart "parrot-${svc}" || true
done

echo ""
echo "[5/5] 更新 rk-collector WebSocket 端口 8765 → 8100..."
if [ -f /etc/systemd/system/rk-collector.service ]; then
    sudo sed -i 's/--ws-port 8765/--ws-port 8100/g' \
        /etc/systemd/system/rk-collector.service
    sudo systemctl daemon-reload
    sudo systemctl restart rk-collector 2>/dev/null || true
    echo "  rk-collector.service updated"
else
    echo "  rk-collector.service not found, skipping"
fi

echo ""
echo "=== 安装完成 ==="
echo "  collector:   http://localhost:8100/health"
echo "  processor:   http://localhost:8101/health"
echo "  web-backend: http://localhost:8000/health"
echo "  Web UI:      http://localhost:8000"
echo ""
echo "  查看日志: journalctl -u parrot-collector -f"
