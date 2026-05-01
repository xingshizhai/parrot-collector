#!/bin/bash
# Parrot Collector RK3568 — Deploy & Install Script
#
# Usage: ./install.sh [--ws-host HOST] [--ws-port PORT]
#
# This script builds, installs, and enables the rk_collector as a
# systemd service on an RK3568 board running Debian/Ubuntu Linux.

set -euo pipefail

# Defaults
WS_HOST="192.168.1.101"
WS_PORT=8765

# Parse arguments
while [[ $# -gt 0 ]]; do
    case "$1" in
        --ws-host) WS_HOST="$2"; shift 2 ;;
        --ws-port) WS_PORT="$2"; shift 2 ;;
        --help)
            echo "Usage: $0 [--ws-host HOST] [--ws-port PORT]"
            exit 0
            ;;
        *) echo "Unknown option: $1"; exit 1 ;;
    esac
done

INSTALL_DIR="/opt/parrot-collector"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo "=========================================="
echo " Parrot Collector RK3568 Installer"
echo "=========================================="
echo "  WS Host:   $WS_HOST"
echo "  WS Port:   $WS_PORT"
echo "  Install:   $INSTALL_DIR"
echo "=========================================="

# Step 1: Install system dependencies
echo ""
echo "[1/5] Installing system dependencies..."
apt-get update -qq
apt-get install -y -qq \
    build-essential cmake pkg-config \
    libwebsockets-dev \
    libasound2-dev \
    librockchip-mpp-dev \
    > /dev/null 2>&1
echo "  Dependencies installed."

# Step 2: Build
echo ""
echo "[2/5] Building rk_collector..."
mkdir -p "$PROJECT_DIR/build"
cd "$PROJECT_DIR/build"
cmake .. > /dev/null 2>&1
make -j$(nproc) > /dev/null 2>&1
echo "  Build successful."

# Step 3: Install binary
echo ""
echo "[3/5] Installing to $INSTALL_DIR..."
mkdir -p "$INSTALL_DIR"
cp "$PROJECT_DIR/build/rk_collector" "$INSTALL_DIR/"
chmod +x "$INSTALL_DIR/rk_collector"
echo "  Binary installed."

# Step 4: Update systemd service with correct WS URL
echo ""
echo "[4/5] Installing systemd service..."
SERVICE_FILE="$SCRIPT_DIR/systemd/rk-collector.service"
if [ -f "$SERVICE_FILE" ]; then
    sed "s|--ws-host 192.168.1.101 --ws-port 8765|--ws-host $WS_HOST --ws-port $WS_PORT|" \
        "$SERVICE_FILE" > /etc/systemd/system/rk-collector.service
    systemctl daemon-reload
    echo "  Service file installed and configured."
else
    echo "  WARNING: Service file not found at $SERVICE_FILE"
    echo "  Skipping systemd service installation."
fi

# Step 5: Enable and start
echo ""
echo "[5/5] Enabling and starting service..."
systemctl enable rk-collector
systemctl start rk-collector
sleep 2

# Verify
if systemctl is-active --quiet rk-collector; then
    echo ""
    echo "=========================================="
    echo " Installation complete!"
    echo " Service is running."
    echo ""
    echo " View logs:  journalctl -u rk-collector -f"
    echo " Stop:       systemctl stop rk-collector"
    echo " Restart:    systemctl restart rk-collector"
    echo "=========================================="
else
    echo ""
    echo "=========================================="
    echo " Installation complete but service may not be running."
    echo " Check logs: journalctl -u rk-collector -n 50 --no-pager"
    echo "=========================================="
fi
