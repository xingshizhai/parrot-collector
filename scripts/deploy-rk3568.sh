#!/usr/bin/env bash
# deploy-rk3568.sh — 一键：同步源码、在板子上编译、安装到 /opt、配置 WebSocket、重启 systemd
#
# 典型痛点：build.sh 只编译；还要手动 ssh、sudo cp、改 ExecStart 端口、journalctl。
# 本脚本把这些串成一条命令。
#
# 用法:
#   ./scripts/deploy-rk3568.sh
#   ./scripts/deploy-rk3568.sh --target ido@192.168.1.222
#   ./scripts/deploy-rk3568.sh --ws-host 192.168.1.123 --ws-port 8100
#   ./scripts/deploy-rk3568.sh --no-build   # 仅安装/重启（远程已有 build/rk3568/rk_collector）
#   RK3568_SSH_PASSWORD=xxx RK3568_SUDO_PASSWORD=xxx ./scripts/deploy-rk3568.sh
#
# 环境变量（可选）:
#   RK3568_SSH_PASSWORD / RK3568_SUDO_PASSWORD — SSH 与设备上 sudo（默认与 SSH 相同，再退回 123456）
#   SSHPASS — 与 scripts/build.sh 一致，供 sshpass -e 使用
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
BUILD_SH="$SCRIPT_DIR/build.sh"
SERVICE_TEMPLATE="$PROJECT_DIR/deploy/systemd/rk-collector.service"

TARGET="ido@192.168.1.222"
WS_HOST=""
WS_PORT="8100"
DO_BUILD=1
JOBS="$(nproc 2>/dev/null || echo 4)"
JOURNAL_LINES=25

usage() {
    sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
    exit 0
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --target)       TARGET="$2"; shift 2 ;;
        --ws-host)      WS_HOST="$2"; shift 2 ;;
        --ws-port)      WS_PORT="$2"; shift 2 ;;
        --no-build)     DO_BUILD=0; shift ;;
        -j)             JOBS="$2"; shift 2 ;;
        -j*)            JOBS="${1#-j}"; shift ;;
        -h|--help)      usage ;;
        *)              echo "未知参数: $1" >&2; usage ;;
    esac
done

if [[ -z "$WS_HOST" ]]; then
    WS_HOST="$(hostname -I 2>/dev/null | awk '{print $1}')"
    [[ -z "$WS_HOST" || "$WS_HOST" == "127.0.0.1" ]] && WS_HOST="192.168.1.123"
fi

SSH_PW="${RK3568_SSH_PASSWORD:-${SSHPASS:-123456}}"
SUDO_PW="${RK3568_SUDO_PASSWORD:-$SSH_PW}"
export SSHPASS="$SSH_PW"

info()  { echo "[deploy-rk3568] $*"; }
err()   { echo "[deploy-rk3568] ✗ $*" >&2; exit 1; }

if [[ ! -f "$BUILD_SH" ]]; then
    err "找不到 $BUILD_SH"
fi
if [[ ! -f "$SERVICE_TEMPLATE" ]]; then
    err "找不到 unit 模板: $SERVICE_TEMPLATE"
fi

# 与 build.sh 相同的 SSH 探测逻辑
if ssh -o ConnectTimeout=5 -o BatchMode=yes -o StrictHostKeyChecking=no \
       "$TARGET" true 2>/dev/null; then
    SSH_CMD=(ssh -o StrictHostKeyChecking=no)
elif command -v sshpass &>/dev/null; then
    SSH_CMD=(sshpass -e ssh -o StrictHostKeyChecking=no -o PreferredAuthentications=password)
else
    err "无法 SSH 到 $TARGET：请配置密钥，或安装 sshpass 并设置 RK3568_SSH_PASSWORD / SSHPASS"
fi

REMOTE_USER="${TARGET%%@*}"
REMOTE_DIR="/home/$REMOTE_USER/parrot-collector"
REMOTE_BIN="$REMOTE_DIR/build/rk3568/rk_collector"

UNIT_BODY=$(sed "s|--ws-host 192.168.1.101 --ws-port 8765|--ws-host $WS_HOST --ws-port $WS_PORT|" "$SERVICE_TEMPLATE")
if command -v base64 >/dev/null 2>&1; then
    UNIT_B64=$(printf '%s' "$UNIT_BODY" | base64 -w0 2>/dev/null || printf '%s' "$UNIT_BODY" | base64)
else
    err "需要 base64 命令"
fi

info "目标板: $TARGET"
info "WebSocket: $WS_HOST:$WS_PORT（PC 上应已跑 collector 监听此端口）"
info "远程工程: $REMOTE_DIR"

if [[ "$DO_BUILD" -eq 1 ]]; then
    info "[1/3] 同步并远程编译（调用 build.sh rk3568）..."
    "$BUILD_SH" rk3568 "$TARGET" -j"$JOBS"
else
    info "[1/3] 跳过编译（--no-build）"
fi

info "[2/3] 安装二进制、更新 systemd、启动服务..."

REMOTE_INSTALL=$(cat <<EOS
set -euo pipefail
SUDOPW=$(printf '%q' "$SUDO_PW")
REMOTE_BIN=$(printf '%q' "$REMOTE_BIN")
WS_HOST=$(printf '%q' "$WS_HOST")
WS_PORT=$(printf '%q' "$WS_PORT")
UNIT_B64=$(printf '%q' "$UNIT_B64")

sudo_cmd() { printf '%s\n' "\$SUDOPW" | sudo -S -p '' "\$@"; }
sudo_cmd mkdir -p /opt/rk-collector
sudo_cmd systemctl stop rk-collector 2>/dev/null || true
if [[ ! -f \$REMOTE_BIN ]]; then
  echo "远程不存在: \$REMOTE_BIN（去掉 --no-build 先编译）" >&2
  exit 1
fi
sudo_cmd cp "\$REMOTE_BIN" /opt/rk-collector/rk_collector
sudo_cmd chmod +x /opt/rk-collector/rk_collector

UNIT_PATH=/etc/systemd/system/rk-collector.service
if [[ -f \$UNIT_PATH ]]; then
  sudo_cmd sed -i "s/--ws-host [^ ]*/--ws-host \$WS_HOST/; s/--ws-port [0-9]*/--ws-port \$WS_PORT/" "\$UNIT_PATH"
else
  printf '%s' "\$UNIT_B64" | base64 -d | sudo_cmd tee "\$UNIT_PATH" > /dev/null
fi

sudo_cmd systemctl daemon-reload
sudo_cmd systemctl enable rk-collector 2>/dev/null || true
sudo_cmd systemctl start rk-collector
sleep 2
systemctl is-active --quiet rk-collector && echo "rk-collector: active" || { echo "rk-collector: NOT active" >&2; exit 1; }
EOS
)

printf '%s\n' "$REMOTE_INSTALL" | "${SSH_CMD[@]}" -T "$TARGET" bash -s

info "[3/3] 最近 journal（rk-collector）:"
"${SSH_CMD[@]}" -T "$TARGET" "journalctl -u rk-collector -n $JOURNAL_LINES --no-pager"

info "完成。本机可检查: curl -s http://127.0.0.1:$WS_PORT/status | head -c 400"
