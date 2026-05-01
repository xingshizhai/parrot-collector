#!/usr/bin/env bash
# install-gpu.sh — 在 GPU 工作站 (192.168.1.88) 安装 parrot-collector GPU 服务
set -euo pipefail

PC_IP="192.168.1.123"
PROJECT_DIR="/home/aladdin/parrot-collector"

echo "=== Parrot Collector GPU 工作站安装 ==="
echo "    PC:  $PC_IP"
echo "    目标: $PROJECT_DIR"

echo ""
echo "[1/5] 同步代码从 PC..."
rsync -av --delete \
    --exclude='.git' --exclude='recordings' --exclude='web/node_modules' \
    --exclude='web/dist' --exclude='__pycache__' --exclude='*.pyc' \
    "${PC_IP}:/data/Work/parrot-collector/" "${PROJECT_DIR}/"

cd "$PROJECT_DIR"

echo "[2/5] 配置 NFS 挂载..."
bash deploy/nfs-setup.sh client

echo "[3/5] 安装 Python 依赖..."
pip install fastapi "uvicorn[standard]" httpx sqlalchemy \
            numpy scikit-learn librosa soundfile pynvml -q
# TensorFlow 可选（训练服务使用）
pip install tensorflow -q 2>/dev/null || echo "  TensorFlow 安装失败，跳过（可手动安装）"

echo "[4/5] 安装 systemd 服务..."
for svc in training llm; do
    sudo cp "$PROJECT_DIR/deploy/systemd/${svc}.service" \
             "/etc/systemd/system/parrot-${svc}.service"
    echo "  Installed parrot-${svc}.service"
done
sudo systemctl daemon-reload
for svc in training llm; do
    sudo systemctl enable "parrot-${svc}"
    sudo systemctl restart "parrot-${svc}" || true
done

echo "[5/5] 验证服务状态..."
sleep 3
for port in 8200 8201; do
    if curl -sf "http://localhost:${port}/health" > /dev/null 2>&1; then
        echo "  :${port} ✓ 运行正常"
    else
        echo "  :${port} ✗ 未响应（查看日志: journalctl -u parrot-training -n 20）"
    fi
done

echo ""
echo "=== GPU 工作站安装完成 ==="
echo "  training: http://localhost:8200/health"
echo "  llm:      http://localhost:8201/health"
echo "  Ollama:   http://localhost:11434/api/tags"
