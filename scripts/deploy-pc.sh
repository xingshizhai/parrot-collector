#!/usr/bin/env bash
# deploy-pc.sh — 本机一键：Python 微服务依赖 + 构建 Web（web/dist）
#
# 与 RK 的 deploy-rk3568.sh 对称；适合开发机或补充 install-pc 未覆盖的手动流程。
# systemd 重启需要 sudo；若无免密 sudo，脚本末尾会提示自行 restart。
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$SCRIPT_DIR")"
cd "$ROOT"

echo "[deploy-pc] 项目: $ROOT"

echo "[deploy-pc] pip install（collector / processor / web-backend）..."
pip install -q \
  -r services/collector/requirements.txt \
  -r services/processor/requirements.txt \
  -r services/web_backend/requirements.txt

"$SCRIPT_DIR/build-web.sh"

if sudo -n true 2>/dev/null; then
    echo "[deploy-pc] 重启 systemd 单元..."
    sudo systemctl daemon-reload 2>/dev/null || true
    for u in parrot-collector parrot-processor parrot-web-backend; do
        sudo systemctl restart "$u" 2>/dev/null && echo "  $u: restarted" || echo "  $u: skip（未安装）"
    done
else
    echo "[deploy-pc] 无免密 sudo，请自行执行:"
    echo "    sudo systemctl restart parrot-collector parrot-processor parrot-web-backend"
    echo "  或手动重启本机 uvicorn（见 logs/）"
fi

echo "[deploy-pc] 健康检查:"
for p in 8100 8101 8000; do
    printf "  :%s " "$p"
    curl -s -o /dev/null -w "%{http_code}\n" "http://127.0.0.1:$p/health" || echo "fail"
done
echo "[deploy-pc] 完成"
