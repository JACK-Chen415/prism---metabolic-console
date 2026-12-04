#!/usr/bin/env bash
#
# Prism Metabolic Console - stop the local development environment.
# POSIX counterpart of scripts/stop-local.ps1 (which is Windows-only).
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib-local.sh
. "$SCRIPT_DIR/lib-local.sh"

DB_PORT=5433
STOP_DB_ONLY=0
KEEP_DB=0

usage() {
  cat <<'EOF'
Usage: ./scripts/stop-local.sh [options]

Options:
  --db-port <port>   Port of the script-managed PostgreSQL (default: 5433)
  --db-only          Stop only the database
  --keep-db          Leave the PostgreSQL cluster running
  -h, --help         Show this help
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --db-port)  DB_PORT="${2:?--db-port needs a value}"; shift 2 ;;
    --db-only)  STOP_DB_ONLY=1; shift ;;
    --keep-db)  KEEP_DB=1; shift ;;
    -h|--help)  usage; exit 0 ;;
    *) die "Unknown option: $1 (try --help)" ;;
  esac
done

REPO_ROOT="$(prism_repo_root)"
BACKEND_DIR="$REPO_ROOT/backend"
RUNTIME_DIR="$BACKEND_DIR/.runtime"
PID_DIR="$RUNTIME_DIR/pids"
POSTGRES_DATA_DIR="$RUNTIME_DIR/postgres-data"
BACKEND_PIDFILE="$PID_DIR/backend.pid"
FRONTEND_PIDFILE="$PID_DIR/frontend.pid"

if [ "$STOP_DB_ONLY" -eq 0 ]; then
  stop_process_from_pidfile "$FRONTEND_PIDFILE" "frontend"
  stop_process_from_pidfile "$BACKEND_PIDFILE" "backend"
fi

if [ "$KEEP_DB" -eq 0 ] && [ -f "$POSTGRES_DATA_DIR/PG_VERSION" ]; then
  if PG_BIN="$(resolve_postgres_bin "$REPO_ROOT" "")"; then
    PG_CTL="$PG_BIN/pg_ctl"
    PG_ISREADY="$PG_BIN/pg_isready"

    if "$PG_ISREADY" -h localhost -p "$DB_PORT" -U prism >/dev/null 2>&1; then
      write_step "Stopping local PostgreSQL on port $DB_PORT"
      "$PG_CTL" -D "$POSTGRES_DATA_DIR" stop >/dev/null ||
        write_warn "pg_ctl stop reported a problem; the cluster may already be down."
    else
      write_step "Local PostgreSQL is not running on port $DB_PORT"
    fi
  else
    write_warn "PostgreSQL tools were not found; skipping database shutdown."
    write_warn "Set POSTGRES_BIN, or re-run with --download-postgres via start-local.sh."
  fi
fi

write_step "Done"
