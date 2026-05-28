#!/usr/bin/env bash
# Build script for rk_collector
#
# Usage:
#   ./scripts/build.sh                        # auto: native on aarch64, else show help
#   ./scripts/build.sh native                 # native build (current platform)
#   ./scripts/build.sh cross                  # cross-compile Ubuntu x86_64 → aarch64
#   ./scripts/build.sh rk3568 [user@host]     # remote build on RK3568 via SSH
#
# Options (all targets):
#   -j N        parallel jobs (default: nproc)
#   -o DIR      output directory (default: build/<target>)
#   -v          verbose make output
#
# Cross-compile prerequisites (run once):
#   sudo dpkg --add-architecture arm64
#   sudo apt update
#   sudo apt install gcc-aarch64-linux-gnu crossbuild-essential-arm64 \
#                    libwebsockets-dev:arm64 libasound2-dev:arm64
#
# RK3568 remote prerequisites:
#   sudo apt install libwebsockets-dev libasound2-dev  (on the device)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

# ── defaults ──────────────────────────────────────────────────────────────────
JOBS=$(nproc 2>/dev/null || echo 4)
VERBOSE=0
OUTPUT_DIR=""

# ── helpers ───────────────────────────────────────────────────────────────────
info()  { echo "[build] $*"; }
ok()    { echo "[build] ✓ $*"; }
err()   { echo "[build] ✗ $*" >&2; exit 1; }

usage() {
    sed -n '/^# Usage:/,/^[^#]/{ s/^# \{0,2\}//; /^[^#]/d; p }' "$0"
    exit 0
}

parse_common_opts() {
    while [[ $# -gt 0 ]]; do
        case "$1" in
            -j)  JOBS="$2";      shift 2 ;;
            -j*) JOBS="${1#-j}"; shift   ;;
            -o)  OUTPUT_DIR="$2"; shift 2 ;;
            -v)  VERBOSE=1;      shift   ;;
            -h|--help) usage ;;
            *) break ;;
        esac
    done
}

cmake_build() {
    local build_dir="$1"; shift
    local cmake_extra=("$@")

    mkdir -p "$build_dir"
    cmake_args=(
        -S "$PROJECT_DIR"
        -B "$build_dir"
        "${cmake_extra[@]}"
    )
    info "CMake configure: ${cmake_args[*]}"
    cmake "${cmake_args[@]}"

    make_args=(-C "$build_dir" -j"$JOBS")
    [[ $VERBOSE -eq 1 ]] && make_args+=(VERBOSE=1)
    info "Building with make -j$JOBS ..."
    make "${make_args[@]}"

    binary="$build_dir/rk_collector"
    if [[ -f "$binary" ]]; then
        size=$(du -sh "$binary" | cut -f1)
        ok "rk_collector ($size) → $binary"
    else
        err "Binary not found after build"
    fi
}

# ── target: native ────────────────────────────────────────────────────────────
cmd_native() {
    parse_common_opts "$@"
    local build_dir="${OUTPUT_DIR:-$PROJECT_DIR/build/native}"
    local arch
    arch=$(uname -m)

    info "Native build on $arch"

    cmake_extra=(-DCMAKE_BUILD_TYPE=Release)
    if [[ "$arch" != "aarch64" ]]; then
        info "x86_64 host: MPP disabled (hardware encoder not available)"
        cmake_extra+=(-DHAVE_MPP=OFF)
    fi

    cmake_build "$build_dir" "${cmake_extra[@]}"
}

# ── target: cross ─────────────────────────────────────────────────────────────
cmd_cross() {
    parse_common_opts "$@"
    local build_dir="${OUTPUT_DIR:-$PROJECT_DIR/build/cross-aarch64}"
    local toolchain="$PROJECT_DIR/cmake/toolchain-aarch64.cmake"

    info "Cross-compile: Ubuntu x86_64 → aarch64"

    # Check toolchain
    if ! which aarch64-linux-gnu-gcc &>/dev/null; then
        err "Cross-compiler not found. Install with:
  sudo dpkg --add-architecture arm64
  sudo apt install gcc-aarch64-linux-gnu crossbuild-essential-arm64 \\
                   libwebsockets-dev:arm64 libasound2-dev:arm64"
    fi

    # Check arm64 libraries
    local missing=()
    for lib in libwebsockets-dev:arm64 libasound2-dev:arm64; do
        dpkg -l "${lib%%:*}:arm64" &>/dev/null || missing+=("$lib")
    done
    if [[ ${#missing[@]} -gt 0 ]]; then
        err "Missing arm64 libraries: ${missing[*]}
  sudo dpkg --add-architecture arm64
  sudo apt install ${missing[*]}"
    fi

    cmake_build "$build_dir" \
        -DCMAKE_TOOLCHAIN_FILE="$toolchain" \
        -DCMAKE_BUILD_TYPE=Release

    info "Binary is for aarch64 — copy to RK3568 with:"
    info "  scp $build_dir/rk_collector ido@<RK3568_IP>:/opt/rk-collector/"
}

# ── target: rk3568 ────────────────────────────────────────────────────────────
cmd_rk3568() {
    # First positional arg (if any, not starting with -) is user@host
    local target="ido@192.168.1.222"
    if [[ $# -gt 0 && "${1:0:1}" != "-" ]]; then
        target="$1"; shift
    fi
    parse_common_opts "$@"

    local remote_dir="/home/${target##*@}/parrot-collector"
    # If target has explicit user, extract it
    if [[ "$target" == *@* ]]; then
        local user="${target%%@*}"
        local host="${target##*@}"
        remote_dir="/home/$user/parrot-collector"
    fi

    info "Remote build on $target → $remote_dir"

    # Detect SSH method: key-based preferred, fall back to sshpass
    local SSH_E REMOTE_SH
    if ssh -o ConnectTimeout=5 -o BatchMode=yes -o StrictHostKeyChecking=no \
           "$target" true 2>/dev/null; then
        SSH_E="ssh -o StrictHostKeyChecking=no"
    elif command -v sshpass &>/dev/null; then
        # 密码：环境变量 SSHPASS（未设置时默认 123456，与实验室 handoff 一致）
        export SSHPASS="${SSHPASS:-123456}"
        SSH_E="sshpass -e ssh -o StrictHostKeyChecking=no -o PreferredAuthentications=password"
    else
        err "Cannot SSH to $target. Add your SSH key or install sshpass."
    fi
    REMOTE_SH() { $SSH_E "$target" bash -s; }

    # Sync source
    info "Syncing source to $target:$remote_dir ..."
    rsync -a --delete \
        --exclude='.git' --exclude='build' --exclude='venv' \
        --exclude='recordings' --exclude='__pycache__' \
        -e "$SSH_E" \
        "$PROJECT_DIR/" "$target:$remote_dir/"

    # Install dependencies if needed, then build
    local build_dir="$remote_dir/build/rk3568"
    REMOTE_SH <<REMOTE
set -e
echo '[remote] Checking build dependencies...'
MISSING=()
dpkg -l libwebsockets-dev >/dev/null 2>&1 || MISSING+=("libwebsockets-dev")
dpkg -l libasound2-dev    >/dev/null 2>&1 || MISSING+=("libasound2-dev")
if [ \${#MISSING[@]} -gt 0 ]; then
    echo "[remote] Installing: \${MISSING[*]}"
    sudo apt-get install -y "\${MISSING[@]}" > /dev/null
fi

echo '[remote] Configuring...'
mkdir -p "$build_dir"
cmake -S "$remote_dir" -B "$build_dir" -DCMAKE_BUILD_TYPE=Release > /dev/null 2>&1

echo '[remote] Building with -j$JOBS ...'
make -C "$build_dir" -j$JOBS

SIZE=\$(du -sh "$build_dir/rk_collector" | cut -f1)
echo "[remote] ✓ rk_collector (\$SIZE) → $build_dir/rk_collector"
REMOTE

    # Copy back to local output dir if requested
    if [[ -n "$OUTPUT_DIR" ]]; then
        info "Fetching binary to $OUTPUT_DIR ..."
        mkdir -p "$OUTPUT_DIR"
        $SSH_E -T "$target" "cat $build_dir/rk_collector" > "$OUTPUT_DIR/rk_collector"
        chmod +x "$OUTPUT_DIR/rk_collector"
        ok "Binary saved to $OUTPUT_DIR/rk_collector"
    else
        info "Binary is on $target at $build_dir/rk_collector"
        info "Deploy systemd service (run on device): ./deploy/install.sh --ws-host <PC_IP>"
        info "Or quick deploy: $SSH_E $target sudo cp $build_dir/rk_collector /opt/rk-collector/"
    fi
}

# ── dispatch ──────────────────────────────────────────────────────────────────
TARGET="${1:-}"
shift 2>/dev/null || true

case "$TARGET" in
    native)  cmd_native  "$@" ;;
    cross)   cmd_cross   "$@" ;;
    rk3568)  cmd_rk3568  "$@" ;;
    ""|-h|--help) usage ;;
    *)
        # Auto-detect: if on aarch64 and no args given, do native
        if [[ "$(uname -m)" == "aarch64" && -z "$TARGET" ]]; then
            cmd_native "$TARGET" "$@"
        else
            err "Unknown target: '$TARGET'. Use: native | cross | rk3568 [user@host]"
        fi
        ;;
esac
