#!/usr/bin/env bash
#
# Prism Metabolic Console - local development launcher for macOS and Linux.
# POSIX counterpart of scripts/start-local.ps1 (which is Windows-only).
#
# Starts an isolated PostgreSQL cluster, runs Alembic migrations and the
# knowledge seed, then launches the FastAPI backend and the Vite frontend.
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib-local.sh
. "$SCRIPT_DIR/lib-local.sh"

# ---------------------------------------------------------------------------
# Defaults (kept in sync with start-local.ps1)
# ---------------------------------------------------------------------------

DB_PORT=5433
BACKEND_PORT=8000
FRONTEND_PORT=5173
DATASET="core_v1"
POSTGRES_BIN_ARG=""
DATABASE_URL_ARG=""
USE_DOCKER_DB=0
SKIP_SEED=0
SKIP_BACKEND=0
SKIP_FRONTEND=0
DOWNLOAD_POSTGRES=0
RECREATE_VENV=0

usage() {
  cat <<'EOF'
Usage: ./scripts/start-local.sh [options]

Options:
  --db-port <port>         Port for the script-managed PostgreSQL (default: 5433)
  --backend-port <port>    FastAPI port (default: 8000)
  --frontend-port <port>   Vite dev server port (default: 5173)
  --dataset <name>         Knowledge dataset to seed (default: core_v1)
  --postgres-bin <dir>     Directory holding initdb/pg_ctl/pg_isready/createdb/psql
  --database-url <url>     Use an existing database instead of a managed cluster
  --use-docker-db          Use the legacy docker-compose database (migration only)
  --download-postgres      Fetch a self-contained PostgreSQL into backend/.runtime
  --recreate-venv          Rebuild backend/.venv from scratch
  --skip-seed              Do not run the knowledge seed
  --skip-backend           Do not start the backend
  --skip-frontend          Do not start the frontend
  -h, --help               Show this help

Environment:
  POSTGRES_BIN             Same as --postgres-bin
  PRISM_PYTHON             Interpreter used to build backend/.venv
  DATABASE_URL             Same as --database-url
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --db-port)         DB_PORT="${2:?--db-port needs a value}"; shift 2 ;;
    --backend-port)    BACKEND_PORT="${2:?--backend-port needs a value}"; shift 2 ;;
    --frontend-port)   FRONTEND_PORT="${2:?--frontend-port needs a value}"; shift 2 ;;
    --dataset)         DATASET="${2:?--dataset needs a value}"; shift 2 ;;
    --postgres-bin)    POSTGRES_BIN_ARG="${2:?--postgres-bin needs a value}"; shift 2 ;;
    --database-url)    DATABASE_URL_ARG="${2:?--database-url needs a value}"; shift 2 ;;
    --use-docker-db)   USE_DOCKER_DB=1; shift ;;
    --download-postgres) DOWNLOAD_POSTGRES=1; shift ;;
    --recreate-venv)   RECREATE_VENV=1; shift ;;
    --skip-seed)       SKIP_SEED=1; shift ;;
    --skip-backend)    SKIP_BACKEND=1; shift ;;
    --skip-frontend)   SKIP_FRONTEND=1; shift ;;
    -h|--help)         usage; exit 0 ;;
    *) die "Unknown option: $1 (try --help)" ;;
  esac
done

# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

REPO_ROOT="$(prism_repo_root)"
BACKEND_DIR="$REPO_ROOT/backend"
RUNTIME_DIR="$BACKEND_DIR/.runtime"
PID_DIR="$RUNTIME_DIR/pids"
POSTGRES_DATA_DIR="$RUNTIME_DIR/postgres-data"
POSTGRES_LOG="$RUNTIME_DIR/postgres.log"
BACKEND_LOG="$RUNTIME_DIR/backend.dev.log"
FRONTEND_LOG="$RUNTIME_DIR/frontend.dev.log"
BACKEND_PIDFILE="$PID_DIR/backend.pid"
FRONTEND_PIDFILE="$PID_DIR/frontend.pid"

mkdir -p "$RUNTIME_DIR" "$PID_DIR"

# ---------------------------------------------------------------------------
# Optional: fetch a self-contained PostgreSQL bundle
# ---------------------------------------------------------------------------

download_postgres_bundle() {
  local arch url dest zip extracted
  case "$(uname -m)" in
    arm64|aarch64) arch="arm64" ;;
    x86_64)        arch="x64" ;;
    *) die "Unsupported CPU architecture for the PostgreSQL bundle: $(uname -m)" ;;
  esac

  # EnterpriseDB publishes universal macOS binaries (x86_64 + arm64).
  url="https://get.enterprisedb.com/postgresql/postgresql-16.9-1-osx-binaries.zip"
  dest="$RUNTIME_DIR/postgres-download"
  zip="$dest/postgresql.zip"

  if is_postgres_bin "$RUNTIME_DIR/pgsql16/bin"; then
    write_step "PostgreSQL bundle already present at $RUNTIME_DIR/pgsql16/bin"
    return 0
  fi

  command -v curl >/dev/null 2>&1 || die "curl is required to download PostgreSQL."
  command -v unzip >/dev/null 2>&1 || die "unzip is required to extract the PostgreSQL bundle."

  mkdir -p "$dest"
  write_step "Downloading PostgreSQL 16.9 binaries (~300 MB) into $dest"
  if ! curl -fL --progress-bar -o "$zip" "$url"; then
    die "PostgreSQL download failed. Check your network, or use --postgres-bin / --database-url."
  fi

  write_step "Extracting PostgreSQL bundle"
  rm -rf "$dest/pgsql"
  if ! unzip -q -o "$zip" -d "$dest"; then
    die "Failed to extract $zip"
  fi
  rm -f "$zip"

  extracted="$(find "$dest" -maxdepth 2 -type d -name bin -print -quit 2>/dev/null || true)"
  if [ -z "$extracted" ]; then
    die "Extracted bundle does not contain a bin directory."
  fi

  # Keep the tools where resolve_postgres_bin() looks for them.
  rm -rf "$RUNTIME_DIR/pgsql16"
  mv "$(dirname "$extracted")" "$RUNTIME_DIR/pgsql16"
  chmod +x "$RUNTIME_DIR/pgsql16/bin"/* 2>/dev/null || true
  rm -rf "$dest"
  write_step "PostgreSQL bundle ready at $RUNTIME_DIR/pgsql16/bin"
}

if [ "$DOWNLOAD_POSTGRES" -eq 1 ]; then
  download_postgres_bundle
fi

# ---------------------------------------------------------------------------
# Node / npm
# ---------------------------------------------------------------------------

resolve_npm() {
  local candidate
  if command -v npm >/dev/null 2>&1; then
    command -v npm
    return 0
  fi
  # Common install locations that may be missing from a non-login shell PATH.
  for candidate in \
    /opt/homebrew/bin/npm /usr/local/bin/npm "$HOME/.local/bin/npm" \
    "$HOME"/.nvm/versions/node/*/bin/npm; do
    [ -x "$candidate" ] && { printf '%s' "$candidate"; return 0; }
  done
  return 1
}

if [ "$SKIP_FRONTEND" -eq 0 ]; then
  NPM_CMD="$(resolve_npm || true)"
  [ -n "$NPM_CMD" ] || die "npm was not found. Install Node.js 18+ (https://nodejs.org or 'brew install node')."
else
  NPM_CMD=""
fi

# ---------------------------------------------------------------------------
# Python virtualenv
# ---------------------------------------------------------------------------

ensure_venv() {
  if [ "$RECREATE_VENV" -eq 1 ] && [ -d "$BACKEND_DIR/.venv" ]; then
    write_step "Removing existing backend/.venv"
    rm -rf "$BACKEND_DIR/.venv"
  fi

  local venv_python
  if venv_python="$(resolve_venv_python "$BACKEND_DIR")"; then
    local major_minor
    major_minor="$("$venv_python" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || echo unknown)"
    write_step "Using existing virtualenv (Python $major_minor)"
    printf '%s' "$venv_python"
    return 0
  fi

  local base_python
  if ! base_python="$(resolve_python "")"; then
    die "No suitable Python interpreter found (Python 3.9+ required).
Install one with Homebrew ('brew install python@3.12') or from https://www.python.org/downloads/,
then re-run this script. You can also point at a specific interpreter with PRISM_PYTHON=/path/to/python3."
  fi

  write_step "Creating backend virtualenv with $base_python"
  "$base_python" -m venv "$BACKEND_DIR/.venv" || die "Failed to create the virtualenv at $BACKEND_DIR/.venv"

  venv_python="$(resolve_venv_python "$BACKEND_DIR")" || die "Virtualenv was created but python is missing."
  printf '%s' "$venv_python"
}

VENV_PYTHON="$(ensure_venv)"

install_backend_deps() {
  # Re-install only when the marker is older than requirements.txt.
  local marker="$BACKEND_DIR/.venv/.requirements.sha256"
  local current
  current="$( (shasum -a 256 "$BACKEND_DIR/requirements.txt" 2>/dev/null || sha256sum "$BACKEND_DIR/requirements.txt") | awk '{print $1}')"

  if [ -f "$marker" ] && [ "$(cat "$marker")" = "$current" ]; then
    write_step "Backend dependencies already up to date"
    return 0
  fi

  write_step "Installing backend dependencies (this may take a few minutes)"
  "$VENV_PYTHON" -m pip install --upgrade pip --quiet
  "$VENV_PYTHON" -m pip install -r "$BACKEND_DIR/requirements.txt" --quiet ||
    die "pip install failed. Re-run with --recreate-venv if the virtualenv looks corrupted."
  printf '%s' "$current" > "$marker"
}

install_backend_deps

# ---------------------------------------------------------------------------
# Environment files
# ---------------------------------------------------------------------------

bootstrap_env_file "$REPO_ROOT/.env.example" "$REPO_ROOT/.env.local" "frontend environment"
bootstrap_env_file "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env" "backend environment"

# ---------------------------------------------------------------------------
# Port safety
# ---------------------------------------------------------------------------

# Free a port, but never kill an unrelated process. A listener is only
# terminated when it is the process recorded in our pid file, or when its
# command line clearly identifies a backend/frontend of this project.
prepare_port() {
  local port="$1" pidfile="$2" label="$3" pidfile_pid="" pid args

  if [ -f "$pidfile" ]; then
    pidfile_pid="$(awk 'NR == 1 {print $1}' "$pidfile" 2>/dev/null || true)"
  fi

  if ! port_in_use "$port"; then
    # Nothing is listening: drop a stale pid file whose process is gone.
    if [ -n "$pidfile_pid" ] && ! kill -0 "$pidfile_pid" 2>/dev/null; then
      rm -f "$pidfile"
    fi
    return 0
  fi

  for pid in $(port_listener_pids "$port"); do
    # Our own recorded process, still holding the port.
    if [ -n "$pidfile_pid" ] && [ "$pid" = "$pidfile_pid" ]; then
      terminate_pid "$pid" "stale $label from pid file" || true
      continue
    fi

    if is_project_listener "$pid" "$REPO_ROOT"; then
      write_warn "Stopping $label process holding port $port (pid $pid)"
      terminate_pid "$pid" "$label listener" || true
    else
      write_error "Port $port is held by a process that is not part of this project (pid $pid): $(describe_listener "$pid")"
      die "Stop that process, or re-run with a different port."
    fi
  done

  rm -f "$pidfile"
  port_in_use "$port" && die "Port $port is still in use; $label was not started."
  return 0
}

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

DATABASE_URL="${DATABASE_URL_ARG:-${DATABASE_URL:-}}"
DATABASE_DISPLAY=""

PG_BIN=""
PG_CTL=""
PG_ISREADY=""
PSQL=""
CREATEDB=""

setup_managed_postgres() {
  if ! PG_BIN="$(resolve_postgres_bin "$REPO_ROOT" "$POSTGRES_BIN_ARG")"; then
    postgres_missing_help
    exit 1
  fi
  PG_CTL="$PG_BIN/pg_ctl"
  PG_ISREADY="$PG_BIN/pg_isready"
  PSQL="$PG_BIN/psql"
  CREATEDB="$PG_BIN/createdb"

  write_step "Using PostgreSQL tools at $PG_BIN"

  # initdb refuses to run as root on Linux; catch it early with a clear message.
  if [ "$(id -u)" -eq 0 ]; then
    die "PostgreSQL refuses to run as root. Re-run as a normal user."
  fi

  if [ ! -f "$POSTGRES_DATA_DIR/PG_VERSION" ]; then
    write_step "Initializing local PostgreSQL cluster in $POSTGRES_DATA_DIR"
    mkdir -p "$POSTGRES_DATA_DIR"
    "$PG_BIN/initdb" -D "$POSTGRES_DATA_DIR" -U prism \
      --auth-local=trust --auth-host=trust -E UTF8 --locale=C >/dev/null ||
      die "initdb failed. See the output above."
  fi

  if ! "$PG_ISREADY" -h localhost -p "$DB_PORT" -U prism >/dev/null 2>&1; then
    write_step "Starting local PostgreSQL on port $DB_PORT"
    "$PG_CTL" -D "$POSTGRES_DATA_DIR" -l "$POSTGRES_LOG" -o "-p $DB_PORT" start >/dev/null ||
      die "pg_ctl failed to start PostgreSQL. Check $POSTGRES_LOG"
    sleep 2
    "$PG_ISREADY" -h localhost -p "$DB_PORT" -U prism >/dev/null 2>&1 ||
      die "PostgreSQL did not become ready on port $DB_PORT. Check $POSTGRES_LOG"
  else
    write_step "Local PostgreSQL already running on port $DB_PORT"
  fi

  local db_exists
  db_exists="$("$PSQL" -h localhost -p "$DB_PORT" -U prism -d postgres -tAc \
    "select 1 from pg_database where datname = 'prism_metabolic';" 2>/dev/null | tr -d '[:space:]')"
  if [ "$db_exists" != "1" ]; then
    write_step "Creating local database prism_metabolic"
    "$CREATEDB" -h localhost -p "$DB_PORT" -U prism prism_metabolic >/dev/null ||
      die "createdb failed."
  fi

  DATABASE_URL="postgresql+asyncpg://prism:prism123@localhost:$DB_PORT/prism_metabolic"
  DATABASE_DISPLAY="postgresql://prism@localhost:$DB_PORT/prism_metabolic"
}

if [ "$USE_DOCKER_DB" -eq 1 ]; then
  command -v docker >/dev/null 2>&1 ||
    die "docker was not found. Install Docker Desktop, or use --database-url / --postgres-bin instead."

  write_step "Starting legacy docker-compose PostgreSQL service"
  docker compose --profile legacy-db up -d db ||
    die "docker compose up -d db failed. Ensure Docker Desktop is running."

  wait_tcp 127.0.0.1 5432 45 ||
    die "Docker PostgreSQL did not open localhost:5432 in time. Check 'docker compose logs db'."

  DB_PASSWORD="$(read_dotenv_value "$REPO_ROOT/.env" "DB_PASSWORD" "prism_secure_password")"
  DATABASE_URL="postgresql+asyncpg://postgres:$DB_PASSWORD@localhost:5432/prism_db"
  DATABASE_DISPLAY="postgresql://postgres@localhost:5432/prism_db"
elif [ -n "$DATABASE_URL" ]; then
  write_step "Using DATABASE_URL from environment/parameter"
  DATABASE_DISPLAY="$DATABASE_URL"
else
  setup_managed_postgres
fi

# ---------------------------------------------------------------------------
# Migrations + seed
# ---------------------------------------------------------------------------

EFFECTIVE_DB_URL="${DATABASE_URL:-$(read_dotenv_value "$BACKEND_DIR/.env" "DATABASE_URL" "")}"
ALEMBIC_CONFIG="alembic.ini"
case "$EFFECTIVE_DB_URL" in
  mysql+*) ALEMBIC_CONFIG="alembic.mysql.ini" ;;
esac

write_step "Running Alembic migrations ($ALEMBIC_CONFIG)"
(
  cd "$BACKEND_DIR"
  DATABASE_URL="$DATABASE_URL" "$VENV_PYTHON" -m alembic -c "$ALEMBIC_CONFIG" upgrade head
) || die "Alembic migration failed. Verify DATABASE_URL and database connectivity."

if [ "$SKIP_SEED" -eq 0 ]; then
  write_step "Seeding knowledge dataset '$DATASET'"
  (
    cd "$BACKEND_DIR"
    DATABASE_URL="$DATABASE_URL" "$VENV_PYTHON" -m app.seed.knowledge_seed --dataset "$DATASET"
  ) || die "Knowledge seed failed. Check the output above."
else
  write_step "Skipping knowledge seed"
fi

# ---------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------

if [ "$SKIP_BACKEND" -eq 0 ]; then
  prepare_port "$BACKEND_PORT" "$BACKEND_PIDFILE" "backend"

  write_step "Starting backend on http://localhost:$BACKEND_PORT"
  (
    cd "$BACKEND_DIR"
    DATABASE_URL="$DATABASE_URL" nohup "$VENV_PYTHON" -m uvicorn app.main:app \
      --host 0.0.0.0 --port "$BACKEND_PORT" >>"$BACKEND_LOG" 2>&1 &
    echo $! > "$BACKEND_PIDFILE"
  )

  wait_http "http://localhost:$BACKEND_PORT/api/health" 30 ||
    die "Backend failed to become healthy on port $BACKEND_PORT. Check $BACKEND_LOG"
else
  write_step "Skipping backend"
fi

if [ "$SKIP_FRONTEND" -eq 0 ]; then
  prepare_port "$FRONTEND_PORT" "$FRONTEND_PIDFILE" "frontend"

  if [ ! -d "$REPO_ROOT/node_modules" ]; then
    write_step "Installing frontend dependencies"
    (cd "$REPO_ROOT" && "$NPM_CMD" install) || die "npm install failed."
  fi

  write_step "Starting frontend on http://localhost:$FRONTEND_PORT"
  (
    cd "$REPO_ROOT"
    nohup "$NPM_CMD" run dev -- --host 0.0.0.0 --port "$FRONTEND_PORT" >>"$FRONTEND_LOG" 2>&1 &
    echo $! > "$FRONTEND_PIDFILE"
  )

  wait_http "http://localhost:$FRONTEND_PORT" 60 ||
    die "Frontend failed to become ready on port $FRONTEND_PORT. Check $FRONTEND_LOG"
else
  write_step "Skipping frontend"
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

write_step "Done"
if [ "$SKIP_FRONTEND" -eq 0 ]; then
  echo "Frontend: http://localhost:$FRONTEND_PORT"
else
  echo "Frontend: (skipped)"
fi
if [ "$SKIP_BACKEND" -eq 0 ]; then
  echo "Backend:  http://localhost:$BACKEND_PORT"
  echo "Docs:     http://localhost:$BACKEND_PORT/api/docs"
else
  echo "Backend:  (skipped)"
fi
echo "DB:       $DATABASE_DISPLAY"
echo
echo "Logs:     $RUNTIME_DIR"
if [ "$SKIP_BACKEND" -eq 0 ] || [ "$SKIP_FRONTEND" -eq 0 ]; then
  echo "Stop:     ./scripts/stop-local.sh --db-port $DB_PORT"
else
  echo "Stop DB:  ./scripts/stop-local.sh --db-port $DB_PORT --db-only"
fi
