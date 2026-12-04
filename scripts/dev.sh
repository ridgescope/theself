#!/bin/bash

# Development services management script
# Usage: ./scripts/dev.sh [start|stop|status|restart]

# Not -e: asking whether a process is alive, or a port answers, fails as a matter of course
set -uo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND_HEALTH=http://localhost:20001/api/v1/health
PID_DIR="$PROJECT_DIR/.pids"
LOG_DIR="$PROJECT_DIR/.logs"

mkdir -p "$PID_DIR" "$LOG_DIR"

# Docker Compose: the standalone `docker-compose`, or the `docker compose` plugin of newer Docker
compose() {
    if command -v docker-compose >/dev/null 2>&1; then docker-compose "$@"; else docker compose "$@"; fi
}

start_db() {
    if docker ps --format '{{.Names}}' | grep -qx theself-mysql; then
        echo "Database already running"
        return
    fi
    echo "Starting database..."
    compose -f "$PROJECT_DIR/infra/docker-compose.yml" up -d
    echo "Waiting for MySQL to be ready..."
    for _ in {1..30}; do
        if docker exec theself-mysql mysqladmin ping -h localhost -u theself -ptheself123 --silent 2>/dev/null; then
            echo "MySQL is ready"
            return
        fi
        sleep 1
    done
    echo "Warning: MySQL may not be ready"
}

stop_db() {
    echo "Stopping database..."
    compose -f "$PROJECT_DIR/infra/docker-compose.yml" down
}

start_backend() {
    if [ -f "$PID_DIR/backend.pid" ] && kill -0 "$(cat "$PID_DIR/backend.pid")" 2>/dev/null; then
        echo "Backend already running (PID: $(cat "$PID_DIR/backend.pid"))"
        return
    fi
    echo "Starting backend on port 20001..."
    cd "$PROJECT_DIR/apps/web/backend" || return
    # A reload must not wait for clients that keep a connection open (an MCP client does, for as
    # long as its session lives): without the limit the old process waits for ever and nothing answers.
    nohup uv run python -m uvicorn theself.main:app --host 0.0.0.0 --port 20001 --reload --timeout-graceful-shutdown 3 > "$LOG_DIR/backend.log" 2>&1 &
    echo $! > "$PID_DIR/backend.pid"
    sleep 2
    if curl -fs -m 3 -o /dev/null "$BACKEND_HEALTH"; then
        echo "Backend started (PID: $!)"
    else
        echo "Backend may have failed to start. Check $LOG_DIR/backend.log"
    fi
}

start_frontend() {
    if [ -f "$PID_DIR/frontend.pid" ] && kill -0 "$(cat "$PID_DIR/frontend.pid")" 2>/dev/null; then
        echo "Frontend already running (PID: $(cat "$PID_DIR/frontend.pid"))"
        return
    fi
    echo "Starting frontend on port 20000..."
    cd "$PROJECT_DIR/apps/web/frontend" || return
    nohup npm run dev > "$LOG_DIR/frontend.log" 2>&1 &
    echo $! > "$PID_DIR/frontend.pid"
    sleep 3
    if curl -s -m 5 -o /dev/null -w "%{http_code}" http://localhost:20000 2>/dev/null | grep -q "200\|304"; then
        echo "Frontend started (PID: $!)"
    else
        echo "Frontend starting... Check $LOG_DIR/frontend.log"
    fi
}

# The PID file holds the wrapper that was started (uv, npm); the server itself is a child of
# it, or a child of that. All of them are stopped: a server left behind keeps the port.
tree_of() {
    local child
    for child in $(pgrep -P "$1"); do
        tree_of "$child"
    done
    echo "$1"
}

any_alive() {
    local pid
    for pid in "$@"; do
        kill -0 "$pid" 2>/dev/null && return 0
    done
    return 1
}

# stop_service <name of the PID file> <what to call it>
stop_service() {
    local pid_file="$PID_DIR/$1.pid" label=$2 pid pids
    if [ ! -f "$pid_file" ]; then
        echo "$label not managed by this script (no PID file)"
        return
    fi
    pid=$(cat "$pid_file")
    if kill -0 "$pid" 2>/dev/null; then
        echo "Stopping ${label} (PID: $pid)..."
        pids=$(tree_of "$pid")
        # shellcheck disable=SC2086  # a list of process ids
        kill $pids 2>/dev/null
        for _ in 1 2 3 4 5; do
            # shellcheck disable=SC2086
            any_alive $pids || break
            sleep 1
        done
        # shellcheck disable=SC2086
        any_alive $pids && kill -9 $pids 2>/dev/null
    fi
    rm -f "$pid_file"
    echo "$label stopped"
}

stop_backend() { stop_service backend Backend; }
stop_frontend() { stop_service frontend Frontend; }

status() {
    echo "=== Service Status ==="
    echo ""

    # Database
    if docker ps --format '{{.Names}}' | grep -qx theself-mysql; then
        echo "Database (MySQL):    ✅ Running on port 20002"
    else
        echo "Database (MySQL):    ❌ Stopped"
    fi

    # Backend
    if curl -fs -m 3 -o /dev/null "$BACKEND_HEALTH"; then
        echo "Backend (FastAPI):   ✅ Running on port 20001"
    else
        echo "Backend (FastAPI):   ❌ Stopped"
    fi

    # Frontend
    if lsof -i :20000 > /dev/null 2>&1; then
        echo "Frontend (Next.js):  ✅ Running on port 20000"
    else
        echo "Frontend (Next.js):  ❌ Stopped"
    fi

    echo ""
    echo "=== URLs ==="
    echo "Frontend:  http://localhost:20000"
    echo "Backend:   http://localhost:20001"
    echo "API Docs:  http://localhost:20001/docs"
}

case "${1:-}" in
    start)
        start_db
        start_backend
        start_frontend
        echo ""
        status
        ;;
    stop)
        stop_frontend
        stop_backend
        stop_db
        echo "All services stopped"
        ;;
    restart)
        stop_frontend
        stop_backend
        sleep 1
        start_db
        start_backend
        start_frontend
        echo ""
        status
        ;;
    status)
        status
        ;;
    *)
        echo "Usage: $0 {start|stop|restart|status}"
        echo ""
        echo "Commands:"
        echo "  start   - Start all services (db, backend, frontend)"
        echo "  stop    - Stop all services"
        echo "  restart - Restart all services"
        echo "  status  - Show service status"
        exit 1
        ;;
esac
