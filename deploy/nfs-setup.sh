#!/usr/bin/env bash
# nfs-setup.sh — 配置 PC↔GPU 工作站 NFS 文件共享
#
# 用法：
#   ./deploy/nfs-setup.sh server   # 在 PC (192.168.1.123) 运行
#   ./deploy/nfs-setup.sh client   # 在 GPU 工作站 (192.168.1.88) 运行

set -euo pipefail

PC_IP="192.168.1.123"
GPU_IP="192.168.1.88"
DATA_DIR="/data/Work/parrot-collector"

MODE="${1:-}"

if [[ "$MODE" == "server" ]]; then
    echo "=== 配置 NFS Server (PC: $PC_IP) ==="
    sudo apt-get install -y nfs-kernel-server -q

    # 创建导出目录
    mkdir -p "$DATA_DIR/recordings" "$DATA_DIR/models"

    # 添加导出条目（幂等：先删旧的再加）
    sudo sed -i "\|$DATA_DIR/recordings|d" /etc/exports
    sudo sed -i "\|$DATA_DIR/models|d"     /etc/exports
    echo "$DATA_DIR/recordings $GPU_IP(rw,sync,no_subtree_check,no_root_squash)" \
        | sudo tee -a /etc/exports
    echo "$DATA_DIR/models $GPU_IP(rw,sync,no_subtree_check,no_root_squash)" \
        | sudo tee -a /etc/exports

    sudo exportfs -ra
    sudo systemctl enable --now nfs-kernel-server
    echo "NFS server configured. Exports:"
    sudo exportfs -v

elif [[ "$MODE" == "client" ]]; then
    echo "=== 配置 NFS Client (GPU 工作站: $GPU_IP) ==="
    sudo apt-get install -y nfs-common -q
    sudo mkdir -p /mnt/parrot-recordings /mnt/parrot-models

    # 添加 fstab 条目（幂等）
    sudo sed -i "\|parrot-recordings|d" /etc/fstab
    sudo sed -i "\|parrot-models|d"     /etc/fstab
    echo "$PC_IP:$DATA_DIR/recordings /mnt/parrot-recordings nfs defaults,_netdev 0 0" \
        | sudo tee -a /etc/fstab
    echo "$PC_IP:$DATA_DIR/models /mnt/parrot-models nfs defaults,_netdev 0 0" \
        | sudo tee -a /etc/fstab

    sudo mount -a
    echo "NFS client configured. Mounts:"
    df -h | grep parrot || echo "  (no parrot mounts yet, check NFS server)"

else
    echo "Usage: $0 server|client"
    echo "  server  — run on PC ($PC_IP) to export recordings/ and models/"
    echo "  client  — run on GPU workstation ($GPU_IP) to mount them"
    exit 1
fi
