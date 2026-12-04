#!/usr/bin/env bash
# Prism Metabolic Console - shared helpers for the POSIX (macOS / Linux) local scripts.
# Sourced by start-local.sh and stop-local.sh. Not meant to be executed directly.

set -euo pipefail

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

# Diagnostics always go to stderr so that functions returning a value on
# stdout (resolve_python, ensure_venv, ...) can be captured with $(...).
if [ -t 2 ] && [ -z "${NO_COLOR:-}" ]; then
  _C_RESET=$'\033[0m'
  _C_CYAN=$'\033[36m'
  _C_YELLOW=$'\033[33m'
  _C_RED=$'\033[31m'
else
  _C_RESET=""
  _C_CYAN=""
  _C_YELLOW=""
  _C_RED=""
fi

write_step() {
  printf '%s[prism-local] %s%s\n' "$_C_CYAN" "$1" "$_C_RESET" >&2
}

write_warn() {
  printf '%s[prism-local] %s%s\n' "$_C_YELLOW" "$1" "$_C_RESET" >&2
}

write_error() {
  printf '%s[prism-local] %s%s\n' "$_C_RED" "$1" "$_C_RESET" >&2
}

die() {
  write_error "$1"
  exit 1
}

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

# Repo root = parent of the directory holding this file.
prism_repo_root() {
  local lib_dir
  lib_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  (cd "$lib_dir/.." && pwd)
}

# ---------------------------------------------------------------------------
# Platform
# ---------------------------------------------------------------------------

prism_is_macos() {
  [ "$(uname -s)" = "Darwin" ]
}

# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------

# Read KEY=VALUE from a dotenv file, stripping quotes. Prints $2 when absent.
read_dotenv_value() {
  local file="$1" key="$2" default_value="${3:-}"
  if [ ! -f "$file" ]; then
    printf '%s' "$default_value"
    return 0
  fi
  local line
  line="$(grep -E "^[[:space:]]*${key}[[:space:]]*=" "$file" | head -n 1 || true)"
  if [ -z "$line" ]; then
    printf '%s' "$default_value"
    return 0
  fi
  local value="${line#*=}"
  value="$(printf '%s' "$value" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
  value="${value%\"}"; value="${value#\"}"
  value="${value%\'}"; value="${value#\'}"
  printf '%s' "$value"
}

# True when something is listening on the TCP port.
port_in_use() {
  local port="$1"
  if command -v lsof >/dev/null 2>&1; then
    [ -n "$(lsof -nP -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null || true)" ]
  else
    # Fallback for minimal Linux images without lsof.
    command -v ss >/dev/null 2>&1 && ss -H -ltn 2>/dev/null | awk '{print $4}' | grep -qE "[:.]${port}\$"
  fi
}

port_listener_pids() {
  local port="$1"
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null | sort -u || true
  else
    command -v ss >/dev/null 2>&1 && ss -H -ltnp 2>/dev/null |
      awk -v port="$port" '$4 ~ (":" port "$")' |
      grep -o 'pid=[0-9]\+' | awk -F= '{print $2}' | sort -u || true
  fi
}

# Command line of a pid, for safety checks before killing. Empty output means
# "could not determine", which callers must treat as untrusted.
process_args() {
  ps -p "$1" -o args= 2>/dev/null || ps -p "$1" -o command= 2>/dev/null || true
}

# Working directory of a pid when the OS exposes it (macOS lsof). This is the
# fallback identity check for sandboxes where `ps` is restricted.
process_cwd() {
  command -v lsof >/dev/null 2>&1 || return 0
  lsof -a -p "$1" -d cwd -Fn 2>/dev/null | awk '/^n/ {sub(/^n/, ""); print; exit}' || true
}

# True when a listener can be positively identified as belonging to this
# project: its command line mentions uvicorn/vite/the repo path, or its working
# directory is inside the repo. Anything unidentifiable returns false so the
# caller fails closed instead of killing a stranger.
is_project_listener() {
  local pid="$1" repo_root="$2" args cwd
  args="$(process_args "$pid")"

  case "$args" in
    *uvicorn*|*vite*|*"$repo_root"*) return 0 ;;
  esac

  cwd="$(process_cwd "$pid")"
  case "$cwd" in
    "$repo_root"|"$repo_root"/*) return 0 ;;
  esac

  return 1
}

# Human-readable identity for error messages.
describe_listener() {
  local pid="$1" args cwd
  args="$(process_args "$pid")"
  if [ -n "$args" ]; then
    printf '%s' "$args"
    return 0
  fi
  cwd="$(process_cwd "$pid")"
  if [ -n "$cwd" ]; then
    printf 'cwd=%s' "$cwd"
    return 0
  fi
  printf 'identity unavailable'
}

# Poll an HTTP endpoint until it answers with a non-5xx status.
wait_http() {
  local url="$1" timeout_seconds="${2:-30}"
  local deadline=$(( $(date +%s) + timeout_seconds ))
  while [ "$(date +%s)" -lt "$deadline" ]; do
    local code
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url" 2>/dev/null || true)"
    case "$code" in
      2*|3*|4*) return 0 ;;
    esac
    sleep 1
  done
  return 1
}

# Poll a TCP port until it accepts connections.
wait_tcp() {
  local host="$1" port="$2" timeout_seconds="${3:-30}"
  local deadline=$(( $(date +%s) + timeout_seconds ))
  while [ "$(date +%s)" -lt "$deadline" ]; do
    if command -v nc >/dev/null 2>&1; then
      nc -z "$host" "$port" >/dev/null 2>&1 && return 0
    else
      (exec 3<>"/dev/tcp/$host/$port") >/dev/null 2>&1 && return 0
    fi
    sleep 1
  done
  return 1
}

# Graceful SIGTERM, escalating to SIGKILL. Returns 1 if it refused to die.
terminate_pid() {
  local pid="$1" label="$2"
  if ! kill -0 "$pid" 2>/dev/null; then
    return 0
  fi

  write_step "Stopping $label (pid $pid)"
  kill "$pid" 2>/dev/null || true

  local _i
  for _i in $(seq 1 20); do
    kill -0 "$pid" 2>/dev/null || return 0
    sleep 0.2
  done

  write_warn "$label (pid $pid) ignored SIGTERM; sending SIGKILL"
  kill -KILL "$pid" 2>/dev/null || true

  for _i in $(seq 1 10); do
    kill -0 "$pid" 2>/dev/null || return 0
    sleep 0.2
  done

  return 1
}

# Stop whatever a pid file points at, then remove the pid file.
stop_process_from_pidfile() {
  local pidfile="$1" label="$2"
  if [ ! -f "$pidfile" ]; then
    return 0
  fi

  local pid
  pid="$(awk 'NR == 1 {print $1}' "$pidfile" 2>/dev/null || true)"
  if [ -n "$pid" ] && [ "$pid" -eq "$pid" ] 2>/dev/null; then
    terminate_pid "$pid" "$label" || true
  fi
  rm -f "$pidfile"
}

# ---------------------------------------------------------------------------
# Python interpreter / virtualenv resolution
# ---------------------------------------------------------------------------

# Print the first interpreter from candidates that satisfies the version floor.
# The backend runs on 3.9+ (macOS ships 3.9), but newer interpreters are
# preferred when present.
resolve_python() {
  local explicit="${1:-}"
  local candidates=()

  [ -n "$explicit" ] && candidates+=("$explicit")
  [ -n "${PRISM_PYTHON:-}" ] && candidates+=("$PRISM_PYTHON")

  # Newest first so a modern interpreter wins over the system 3.9.
  local name
  for name in python3.13 python3.12 python3.11 python3.10 python3.9 python3; do
    local resolved
    resolved="$(command -v "$name" 2>/dev/null || true)"
    [ -n "$resolved" ] && candidates+=("$resolved")
  done

  # Homebrew / python.org locations that may not be on PATH.
  local path
  for path in \
    /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 /opt/homebrew/bin/python3.10 /opt/homebrew/bin/python3.9 \
    /usr/local/bin/python3.13 /usr/local/bin/python3.12 /usr/local/bin/python3.11 /usr/local/bin/python3.10 /usr/local/bin/python3.9 \
    /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/3.10/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/3.9/bin/python3; do
    [ -x "$path" ] && candidates+=("$path")
  done

  local candidate
  for candidate in "${candidates[@]}"; do
    [ -n "$candidate" ] || continue
    [ -x "$candidate" ] || command -v "$candidate" >/dev/null 2>&1 || continue
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
      printf '%s' "$candidate"
      return 0
    fi
  done

  return 1
}

# Locate the venv python for the backend (POSIX layout).
resolve_venv_python() {
  local backend_dir="$1"
  local candidate
  for candidate in "$backend_dir/.venv/bin/python" "$backend_dir/venv/bin/python"; do
    if [ -x "$candidate" ]; then
      printf '%s' "$candidate"
      return 0
    fi
  done
  return 1
}

# ---------------------------------------------------------------------------
# PostgreSQL client tool resolution
# ---------------------------------------------------------------------------

PG_REQUIRED_TOOLS="initdb pg_ctl pg_isready createdb psql"

# Validate that a directory holds a full PostgreSQL tool set.
is_postgres_bin() {
  local dir="$1"
  [ -n "$dir" ] && [ -d "$dir" ] || return 1
  local tool
  for tool in $PG_REQUIRED_TOOLS; do
    [ -x "$dir/$tool" ] || return 1
  done
  return 0
}

# Search order: explicit flag/env, PATH, a previously downloaded bundle,
# Homebrew, Postgres.app, then EnterpriseDB. Prints the bin directory.
resolve_postgres_bin() {
  local repo_root="$1" explicit="${2:-}"
  local candidates=()

  [ -n "$explicit" ] && candidates+=("$explicit")
  [ -n "${POSTGRES_BIN:-}" ] && candidates+=("$POSTGRES_BIN")

  local on_path
  on_path="$(command -v pg_ctl 2>/dev/null || true)"
  [ -n "$on_path" ] && candidates+=("$(dirname "$on_path")")

  # Bundle previously fetched by --download-postgres.
  local bundled
  for bundled in "$repo_root"/backend/.runtime/pgsql*/bin; do
    [ -d "$bundled" ] && candidates+=("$bundled")
  done

  # Homebrew (Apple Silicon then Intel).
  local brew_dir
  for brew_dir in \
    /opt/homebrew/opt/postgresql@16/bin /opt/homebrew/opt/postgresql@17/bin \
    /usr/local/opt/postgresql@16/bin /usr/local/opt/postgresql@17/bin \
    /opt/homebrew/bin /usr/local/bin; do
    candidates+=("$brew_dir")
  done

  # Postgres.app ships every major version side by side.
  local app_version
  for app_version in /Applications/Postgres.app/Contents/Versions/*/bin; do
    [ -d "$app_version" ] && candidates+=("$app_version")
  done

  # EnterpriseDB installer locations.
  local edb
  for edb in /Library/PostgreSQL/*/bin /Applications/PostgreSQL/*/bin; do
    [ -d "$edb" ] && candidates+=("$edb")
  done

  local candidate
  for candidate in "${candidates[@]}"; do
    if is_postgres_bin "$candidate"; then
      printf '%s' "$candidate"
      return 0
    fi
  done

  return 1
}

postgres_missing_help() {
  cat >&2 <<'EOF'
PostgreSQL command-line tools were not found.

Fix options (pick one):
  1. Homebrew:
       brew install postgresql@16
     Then re-run this script (Homebrew's bin is detected automatically).

  2. Download a self-contained PostgreSQL bundle into the project runtime
     directory (no admin rights, nothing installed system-wide):
       ./scripts/start-local.sh --download-postgres

  3. Point at an existing installation:
       ./scripts/start-local.sh --postgres-bin /path/to/postgresql/bin
     or export POSTGRES_BIN=/path/to/postgresql/bin

  4. Use an existing database instead of a script-managed one:
       ./scripts/start-local.sh --database-url "postgresql+asyncpg://user:pass@host:5432/db"

  5. Legacy Docker database (migration/recovery only):
       ./scripts/start-local.sh --use-docker-db
EOF
}

# ---------------------------------------------------------------------------
# Environment file bootstrap
# ---------------------------------------------------------------------------

# Copy a template to its target when the target does not exist yet.
bootstrap_env_file() {
  local template="$1" target="$2" label="$3"
  if [ -f "$target" ]; then
    return 0
  fi
  if [ ! -f "$template" ]; then
    return 0
  fi
  cp "$template" "$target"
  write_step "Created $label from template ($(basename "$target"))"
}
