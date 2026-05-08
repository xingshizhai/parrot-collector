#!/usr/bin/env bash
# start-pc.sh — 手动启动 Parrot Collector PC 端服务
# 用法: ./start-pc.sh [stop|restart|status]

set -euo pipefail
cd "$(dirname "$0")"
PROJECT_DIR="$(pwd)"

COLLECTOR_LOG="$PROJECT_DIR/logs/collector.log"
PROCESSOR_LOG="$PROJECT_DIR/logs/processor.log"
WEB_BACKEND_LOG="$PROJECT_DIR/logs/web_backend.log"

mkdir -p "$PROJECT_DIR/logs"

_is_running() {
    pgrep -fa "uvicorn services.$1" 2>/dev/null | awk '$2=="python" || $2=="/usr/bin/python3"' | grep -q .
}

_pid() {
    pgrep -fa "uvicorn services.$1" 2>/dev/null | awk '($2=="python" || $2=="/usr/bin/python3") {print $1; exit}'
}

stop_services() {
    echo "停止服务..."
    # SIGTERM first so uvicorn sends a clean WebSocket close frame to connected
    # devices, allowing RK3568 to immediately reconnect without needing a reboot.
    pkill -f "uvicorn services.collector"   2>/dev/null && echo "  collector    已停止" || echo "  collector    未运行"
    pkill -f "uvicorn services.processor"   2>/dev/null && echo "  processor    已停止" || echo "  processor    未运行"
    pkill -f "uvicorn services.web_backend" 2>/dev/null && echo "  web-backend  已停止" || echo "  web-backend  未运行"
    # Wait up to 5 s for graceful shutdown; force-kill any survivors
    for i in 1 2 3 4 5; do
        sleep 1
        pgrep -f "uvicorn services\." >/dev/null 2>&1 || break
    done
    pkill -9 -f "uvicorn services\." 2>/dev/null || true
}

start_services() {
    echo "启动服务（工作目录: $PROJECT_DIR）"

    if _is_running "collector.main"; then
        echo "  collector    已在运行 (PID $(_pid collector.main))"
    else
        bash -c "cd '$PROJECT_DIR' && python -m uvicorn services.collector.main:app \
            --host 0.0.0.0 --port 8100 --log-level warning \
            >> '$COLLECTOR_LOG' 2>&1" &
        echo "  collector    已启动 → :8100  (日志: logs/collector.log)"
    fi

    if _is_running "processor.main"; then
        echo "  processor    已在运行 (PID $(_pid processor.main))"
    else
        bash -c "cd '$PROJECT_DIR' && python -m uvicorn services.processor.main:app \
            --host 0.0.0.0 --port 8101 --log-level warning \
            >> '$PROCESSOR_LOG' 2>&1" &
        echo "  processor    已启动 → :8101  (日志: logs/processor.log)"
    fi

    if _is_running "web_backend.main"; then
        echo "  web-backend  已在运行 (PID $(_pid web_backend.main))"
    else
        bash -c "cd '$PROJECT_DIR' && python -m uvicorn services.web_backend.main:app \
            --host 0.0.0.0 --port 8000 --log-level warning \
            >> '$WEB_BACKEND_LOG' 2>&1" &
        echo "  web-backend  已启动 → :8000  (日志: logs/web_backend.log)"
    fi

    sleep 2
    echo ""
    echo "健康检查:"
    for svc in "collector:8100" "processor:8101" "web-backend:8000"; do
        name="${svc%%:*}"
        port="${svc##*:}"
        result=$(curl -s --max-time 3 "http://localhost:$port/health" 2>/dev/null || echo '{"ok":false}')
        ok=$(echo "$result" | python3 -c "import sys,json; d=json.load(sys.stdin); print('✓' if d.get('ok') else '✗')" 2>/dev/null || echo "✗")
        printf "  %-12s http://localhost:%s/health  %s\n" "$name" "$port" "$ok"
    done
    echo ""
    echo "  Web UI: http://localhost:8000"
}

status_services() {
    echo "服务状态:"
    for svc in "collector.main:8100" "processor.main:8101" "web_backend.main:8000"; do
        mod="${svc%%:*}"
        port="${svc##*:}"
        name="${mod%%.*}"
        if _is_running "$mod"; then
            printf "  %-12s ● 运行中 (PID %s)  :%-4s\n" "$name" "$(_pid "$mod")" "$port"
        else
            printf "  %-12s ○ 已停止                 :%-4s\n" "$name" "$port"
        fi
    done
}

case "${1:-start}" in
    stop)    stop_services ;;
    restart) stop_services; start_services ;;
    status)  status_services ;;
    start)   start_services ;;
    *)
        echo "用法: $0 [start|stop|restart|status]"
        exit 1
        ;;
esac
