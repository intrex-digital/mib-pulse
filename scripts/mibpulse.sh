#!/usr/bin/env bash
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
COMPOSE_FILE="$ROOT/deploy/compose.yaml"
ENV_FILE="$ROOT/.env"
SECRETS_DIR="$ROOT/secrets"
STATE_DIR="$ROOT/.mibpulse"
STATE_FILE="$STATE_DIR/deployment-state"
LOCK_DIR="$STATE_DIR/operation.lock"
BACKUP_DIR="${MIBPULSE_BACKUP_DIR:-$ROOT/backups}"
DATA_VOLUME_LABELS=(
  "com.docker.compose.volume=postgres_data"
  "com.docker.compose.volume=redis_durable_data"
)

STATE_CURRENT=""
STATE_PREVIOUS=""
STATE_BRANCH=""
BACKUP_PATH=""
BACKUP_STAGE=""
LOCK_HELD=0

usage() {
  cat <<'USAGE'
Usage: scripts/mibpulse.sh <setup|backup|update|rollback|status>

  setup     Create missing local configuration/secrets, start Compose, migrate
  backup    Save PostgreSQL and durable Redis data to a protected backup
  update    Back up, fast-forward to the configured branch, migrate, and check
  rollback  Deploy the previously recorded application revision (data is kept)
  status    Show deployment revision, Compose health, and readiness

Configuration:
  MIBPULSE_BRANCH             Update branch (defaults to the saved/current branch)
  MIBPULSE_BACKUP_DIR         Backup directory (defaults to ./backups)
  MIBPULSE_HEALTH_TIMEOUT     Seconds to wait for services (default: 180)
  MIBPULSE_BACKUP_TIMEOUT     Seconds to wait for Redis RDB (default: 180)
  COMPOSE_PROFILES            Optional Compose profiles, e.g. telegram

Backups do not include .env or secrets/. Back up secrets separately using
protected storage. Rollback never restores data or reverses migrations.
USAGE
}

fail() {
  printf 'mibpulse: %s\n' "$*" >&2
  exit 1
}

cleanup() {
  if [[ -n "$BACKUP_STAGE" && -d "$BACKUP_STAGE" ]]; then
    rm -rf -- "$BACKUP_STAGE"
  fi
  if (( LOCK_HELD )); then
    rm -f -- "$LOCK_DIR/pid"
    rmdir -- "$LOCK_DIR"
  fi
}
trap cleanup EXIT

require_command() {
  command -v "$1" >/dev/null 2>&1 || fail "Required command not found: $1"
}

compose() {
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "$@"
}

check_prerequisites() {
  require_command docker
  require_command git
  require_command openssl
  require_command python3
  require_command sha256sum
  require_command curl
  require_command install
  docker compose version >/dev/null 2>&1 ||
    fail "Docker Compose v2 is required."
  [[ -f "$COMPOSE_FILE" ]] || fail "Compose file not found: $COMPOSE_FILE"
  git -C "$ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1 ||
    fail "Run this command from a MibPulse Git working tree."
}

read_env_value() {
  local key="$1"
  awk -F= -v key="$key" '
    $1 == key {
      count++
      value = substr($0, length(key) + 2)
      sub(/\r$/, "", value)
    }
    END {
      if (count != 1) {
        exit 1
      }
      print value
    }
  ' "$ENV_FILE"
}

current_branch() {
  git -C "$ROOT" symbolic-ref --quiet --short HEAD || true
}

is_git_ref() {
  [[ "$1" =~ ^[0-9a-fA-F]{40,64}$ ]]
}

load_state() {
  [[ -f "$STATE_FILE" ]] || fail "Deployment state is missing; run setup first."
  local key value version="" saw_current=0 saw_previous=0 saw_branch=0
  while IFS='=' read -r key value; do
    value="${value%$'\r'}"
    case "$key" in
      version) version="$value" ;;
      current)
        (( saw_current == 0 )) || fail "Deployment state repeats the current revision."
        STATE_CURRENT="$value"
        saw_current=1
        ;;
      previous)
        (( saw_previous == 0 )) || fail "Deployment state repeats the previous revision."
        STATE_PREVIOUS="$value"
        saw_previous=1
        ;;
      branch)
        (( saw_branch == 0 )) || fail "Deployment state repeats the update branch."
        STATE_BRANCH="$value"
        saw_branch=1
        ;;
      *) fail "Deployment state contains an unknown field." ;;
    esac
  done < "$STATE_FILE"
  [[ "$version" == "1" && "$saw_current" == "1" && "$saw_previous" == "1" &&
    "$saw_branch" == "1" ]] || fail "Unsupported or invalid deployment state."
  is_git_ref "$STATE_CURRENT" || fail "Deployment state has an invalid current revision."
  if [[ -n "$STATE_PREVIOUS" ]]; then
    is_git_ref "$STATE_PREVIOUS" ||
      fail "Deployment state has an invalid previous revision."
  fi
  [[ -n "$STATE_BRANCH" ]] || fail "Deployment state has no update branch."
  git -C "$ROOT" check-ref-format --branch "$STATE_BRANCH" >/dev/null 2>&1 ||
    fail "Deployment state has an invalid update branch."
}

write_state() {
  local current="$1" previous="$2" branch="$3"
  is_git_ref "$current" || fail "Refusing to save an invalid current revision."
  if [[ -n "$previous" ]]; then
    is_git_ref "$previous" || fail "Refusing to save an invalid previous revision."
  fi
  git -C "$ROOT" check-ref-format --branch "$branch" >/dev/null 2>&1 ||
    fail "Refusing to save an invalid update branch."
  mkdir -p "$STATE_DIR"
  chmod 700 "$STATE_DIR"
  local state_tmp
  state_tmp="$(mktemp "$STATE_DIR/.deployment-state.XXXXXX")"
  {
    printf 'version=1\n'
    printf 'current=%s\n' "$current"
    printf 'previous=%s\n' "$previous"
    printf 'branch=%s\n' "$branch"
  } > "$state_tmp"
  chmod 600 "$state_tmp"
  mv -f -- "$state_tmp" "$STATE_FILE"
}

ensure_secret_file() {
  local name="$1" value="$2" destination temporary
  destination="$SECRETS_DIR/$name"
  [[ -e "$destination" ]] && return 0
  temporary="$(mktemp "$SECRETS_DIR/.${name}.XXXXXX")"
  printf '%s' "$value" > "$temporary"
  chmod 600 "$temporary"
  mv -- "$temporary" "$destination"
}

redis_password_from_config() {
  local config="$1"
  awk '$1 == "requirepass" && NF == 2 { value = $2; count++ }
    END { if (count != 1) exit 1; print value }' "$config"
}

ensure_redis_secrets() {
  local service="$1" config_name="$2" password_name="$3"
  local config="$SECRETS_DIR/$config_name"
  local password_file="$SECRETS_DIR/$password_name"
  local password=""

  if [[ -f "$password_file" ]]; then
    password="$(<"$password_file")"
  elif [[ -f "$config" ]]; then
    password="$(redis_password_from_config "$config")" ||
      fail "$config_name must contain one requirepass directive."
    ensure_secret_file "$password_name" "$password"
  else
    password="$(openssl rand -hex 32)"
    ensure_secret_file "$password_name" "$password"
  fi
  [[ "$password" =~ ^[A-Za-z0-9_-]{32,}$ ]] ||
    fail "$password_name must contain a generated-compatible Redis password."

  if [[ -f "$config" ]]; then
    local configured_password
    configured_password="$(redis_password_from_config "$config")" ||
      fail "$config_name must contain one requirepass directive."
    [[ "$configured_password" == "$password" ]] ||
      fail "$config_name and $password_name do not match; refusing to rotate Redis credentials."
  else
    local temporary
    temporary="$(mktemp "$SECRETS_DIR/.${config_name}.XXXXXX")"
    {
      printf 'requirepass %s\n' "$password"
      if [[ "$service" == "cache" ]]; then
        printf 'maxmemory 256mb\nmaxmemory-policy allkeys-lru\nsave ""\nappendonly no\n'
      else
        printf 'maxmemory 1gb\nmaxmemory-policy noeviction\nappendonly yes\nappendfsync everysec\n'
      fi
    } > "$temporary"
    chmod 600 "$temporary"
    mv -- "$temporary" "$config"
  fi
}

data_volume_exists() {
  local label volumes
  for label in "${DATA_VOLUME_LABELS[@]}"; do
    volumes="$(docker volume ls --quiet --filter "label=$label")" ||
      fail "Could not inspect Docker volumes before secret setup."
    [[ -n "$volumes" ]] && return 0
  done
  return 1
}

generate_missing_secrets() {
  local db_app_user missing=0 secret
  db_app_user="$(read_env_value DB_APP_USER)" ||
    fail ".env must contain exactly one DB_APP_USER entry."
  [[ "$db_app_user" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] ||
    fail "DB_APP_USER must be a lowercase PostgreSQL role name."

  local required_files=(
    postgres_password db_app_password django_secret_key pgbouncer_userlist
    totp_encryption_key device_credential_encryption_key
    email_host_password telegram_bot_token
  )
  for secret in "${required_files[@]}"; do
    [[ -f "$SECRETS_DIR/$secret" ]] || missing=1
  done
  [[ -f "$SECRETS_DIR/redis_cache.conf" && -f "$SECRETS_DIR/redis_cache_password" ]] ||
    missing=1
  [[ -f "$SECRETS_DIR/redis_durable.conf" && -f "$SECRETS_DIR/redis_durable_password" ]] ||
    missing=1

  if (( missing )) && data_volume_exists; then
    fail "Required secrets are missing but an application data volume exists. Restore the original secrets; setup will not generate replacement credentials."
  fi

  ensure_secret_file postgres_password "$(openssl rand -hex 32)"
  ensure_secret_file db_app_password "$(openssl rand -hex 32)"
  ensure_secret_file django_secret_key \
    "$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')"
  ensure_secret_file totp_encryption_key \
    "$(python3 -c 'import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())')"
  ensure_secret_file device_credential_encryption_key \
    "$(python3 -c 'import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())')"
  [[ -f "$SECRETS_DIR/email_host_password" ]] ||
    install -m 600 /dev/null "$SECRETS_DIR/email_host_password"
  [[ -f "$SECRETS_DIR/telegram_bot_token" ]] ||
    install -m 600 /dev/null "$SECRETS_DIR/telegram_bot_token"

  ensure_redis_secrets cache redis_cache.conf redis_cache_password
  ensure_redis_secrets durable redis_durable.conf redis_durable_password

  local db_password expected_userlist actual_userlist
  db_password="$(<"$SECRETS_DIR/db_app_password")"
  expected_userlist="\"$db_app_user\" \"$db_password\""
  if [[ -f "$SECRETS_DIR/pgbouncer_userlist" ]]; then
    actual_userlist="$(tr -d '\r\n' < "$SECRETS_DIR/pgbouncer_userlist")"
    [[ "$actual_userlist" == "$expected_userlist" ]] ||
      fail "pgbouncer_userlist does not match DB_APP_USER and db_app_password."
  else
    ensure_secret_file pgbouncer_userlist "$expected_userlist"
  fi

  for secret in "${required_files[@]}" redis_cache.conf redis_cache_password \
    redis_durable.conf redis_durable_password; do
    [[ -f "$SECRETS_DIR/$secret" ]] || fail "Secret setup did not create $secret."
    chmod 600 "$SECRETS_DIR/$secret"
  done
}

validate_runtime_secrets() {
  local required_files=(
    postgres_password db_app_password django_secret_key pgbouncer_userlist
    redis_cache.conf redis_cache_password redis_durable.conf redis_durable_password
    totp_encryption_key device_credential_encryption_key email_host_password
    telegram_bot_token
  )
  local secret
  for secret in "${required_files[@]}"; do
    [[ -f "$SECRETS_DIR/$secret" ]] ||
      fail "Required secret is missing: secrets/$secret (restore the original; do not regenerate it for an initialized deployment)."
  done
}

ensure_env_file() {
  if [[ ! -f "$ENV_FILE" ]]; then
    [[ -f "$ROOT/.env.example" ]] || fail ".env and .env.example are both missing."
    cp -- "$ROOT/.env.example" "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    printf 'Created .env from .env.example; review deployment settings before continuing.\n'
  fi
}

ensure_clean_worktree() {
  local changes
  changes="$(git -C "$ROOT" status --porcelain --untracked-files=all)"
  [[ -z "$changes" ]] ||
    fail "Git working tree is not clean. Commit or safely stash changes before deploying."
}

ensure_backup_directory() {
  mkdir -p "$BACKUP_DIR"
  chmod 700 "$BACKUP_DIR"
  [[ -d "$BACKUP_DIR" && -w "$BACKUP_DIR" ]] ||
    fail "Backup directory is not writable: $BACKUP_DIR"
}

redis_cli() {
  compose exec -T redis-durable sh -ec '
    export REDISCLI_AUTH="$(sed -n "s/^requirepass //p" /run/secrets/redis_durable_config)"
    exec redis-cli --no-auth-warning --raw "$@"
  ' sh "$@"
}

redis_snapshot() {
  local timeout="$MIBPULSE_BACKUP_TIMEOUT" info started=0 remaining
  info="$(redis_cli INFO persistence)" || fail "Could not query durable Redis persistence."
  if grep -q '^rdb_bgsave_in_progress:1' <<< "$info"; then
    remaining="$timeout"
    while grep -q '^rdb_bgsave_in_progress:1' <<< "$info"; do
      (( remaining > 0 )) || fail "Timed out waiting for the existing Redis snapshot."
      sleep 1
      remaining=$((remaining - 1))
      info="$(redis_cli INFO persistence)" ||
        fail "Could not query durable Redis persistence."
    done
  fi

  local result
  result="$(redis_cli BGSAVE)" || fail "Could not start a durable Redis snapshot."
  [[ "$result" == *"Background saving started"* ||
    "$result" == *"Background saving scheduled"* ]] ||
    fail "Redis did not confirm that its background snapshot started."
  started=1

  remaining="$timeout"
  while (( started )); do
    (( remaining > 0 )) || fail "Timed out waiting for the durable Redis snapshot."
    sleep 1
    remaining=$((remaining - 1))
    info="$(redis_cli INFO persistence)" ||
      fail "Could not query durable Redis persistence."
    if ! grep -q '^rdb_bgsave_in_progress:1' <<< "$info"; then
      grep -q '^rdb_last_bgsave_status:ok' <<< "$info" ||
        fail "Durable Redis reported that its snapshot failed."
      started=0
    fi
  done
}

create_backup() {
  local destination revision branch date_stamp
  validate_runtime_secrets
  ensure_backup_directory
  revision="$(git -C "$ROOT" rev-parse HEAD)" ||
    fail "Could not determine the current Git revision."
  branch="$(current_branch)"
  date_stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  BACKUP_STAGE="$(mktemp -d "$BACKUP_DIR/.mibpulse-backup.XXXXXX")"
  chmod 700 "$BACKUP_STAGE"
  destination="$BACKUP_DIR/mibpulse-$date_stamp-${revision:0:12}"
  while [[ -e "$destination" ]]; do
    destination="$BACKUP_DIR/mibpulse-$date_stamp-${revision:0:12}-$(openssl rand -hex 4)"
  done

  printf 'Creating PostgreSQL backup...\n'
  if ! compose exec -T postgres sh -ec '
    export PGPASSWORD="$(cat /run/secrets/postgres_password)"
    exec pg_dump -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc
  ' > "$BACKUP_STAGE/postgres.dump"; then
    fail "PostgreSQL backup failed."
  fi
  [[ -s "$BACKUP_STAGE/postgres.dump" ]] || {
    fail "PostgreSQL produced an empty backup."
  }
  if ! compose exec -T postgres pg_restore --list - < "$BACKUP_STAGE/postgres.dump" >/dev/null; then
    fail "PostgreSQL backup verification failed."
  fi

  printf 'Creating durable Redis backup...\n'
  if ! redis_snapshot ||
    ! compose exec -T redis-durable cat /data/dump.rdb > "$BACKUP_STAGE/redis-durable.rdb"; then
    fail "Durable Redis backup failed."
  fi
  [[ -s "$BACKUP_STAGE/redis-durable.rdb" ]] || {
    fail "Durable Redis produced an empty backup."
  }

  chmod 600 "$BACKUP_STAGE/postgres.dump" "$BACKUP_STAGE/redis-durable.rdb"
  (
    cd "$BACKUP_STAGE"
    sha256sum postgres.dump redis-durable.rdb > SHA256SUMS
  )
  chmod 600 "$BACKUP_STAGE/SHA256SUMS"
  {
    printf 'format=1\n'
    printf 'created_at_utc=%s\n' "$date_stamp"
    printf 'application_revision=%s\n' "$revision"
    printf 'application_branch=%s\n' "${branch:-detached}"
    printf 'contents=postgres.dump,redis-durable.rdb\n'
    printf 'secrets_included=false\n'
    printf 'cross_service_atomic=false\n'
  } > "$BACKUP_STAGE/manifest"
  chmod 600 "$BACKUP_STAGE/manifest"
  mv -- "$BACKUP_STAGE" "$destination"
  BACKUP_STAGE=""
  BACKUP_PATH="$destination"
  printf 'Backup verified: %s\n' "$BACKUP_PATH"
}

health_timeout() {
  MIBPULSE_HEALTH_TIMEOUT="${MIBPULSE_HEALTH_TIMEOUT:-180}"
  [[ "$MIBPULSE_HEALTH_TIMEOUT" =~ ^[1-9][0-9]*$ ]] &&
    (( MIBPULSE_HEALTH_TIMEOUT <= 900 )) ||
    fail "MIBPULSE_HEALTH_TIMEOUT must be an integer from 1 to 900."
}

backup_timeout() {
  MIBPULSE_BACKUP_TIMEOUT="${MIBPULSE_BACKUP_TIMEOUT:-180}"
  [[ "$MIBPULSE_BACKUP_TIMEOUT" =~ ^[1-9][0-9]*$ ]] &&
    (( MIBPULSE_BACKUP_TIMEOUT <= 1800 )) ||
    fail "MIBPULSE_BACKUP_TIMEOUT must be an integer from 1 to 1800."
}

stack_healthy() {
  local rows service state health
  local required=(
    backend proxy postgres pgbouncer redis-cache redis-durable poller
    metric-writer trap-receiver email-worker
  )
  local found
  rows="$(compose ps --all --format '{{.Service}}|{{.State}}|{{.Health}}')" ||
    return 1
  for service in "${required[@]}"; do
    found=0
    while IFS='|' read -r service_name state health; do
      [[ "$service_name" == "$service" ]] || continue
      found=1
      [[ "$state" == "running" && "$health" == "healthy" ]] || return 1
    done <<< "$rows"
    (( found )) || return 1
  done
  while IFS='|' read -r service state health; do
    [[ -n "$service" ]] || continue
    [[ "$state" == "running" ]] || return 1
    [[ -z "$health" || "$health" == "healthy" ]] || return 1
  done <<< "$rows"
  return 0
}

ready_endpoint() {
  local port
  port="$(read_env_value HTTP_PORT 2>/dev/null || printf '8080')"
  [[ "$port" =~ ^[0-9]{1,5}$ ]] && (( port >= 1 && port <= 65535 )) ||
    fail "HTTP_PORT in .env must be between 1 and 65535."
  curl --silent --show-error --fail --max-time 5 \
    "http://127.0.0.1:$port/health/ready/" >/dev/null
}

wait_for_healthy() {
  local remaining="$MIBPULSE_HEALTH_TIMEOUT"
  while (( remaining > 0 )); do
    if stack_healthy && ready_endpoint; then
      printf 'Compose services and readiness endpoint are healthy.\n'
      return 0
    fi
    sleep 3
    remaining=$((remaining - 3))
  done
  return 1
}

rollback_to_revision() {
  local revision="$1"
  git -C "$ROOT" checkout --quiet --detach "$revision" || return 1
  compose up --build --detach || return 1
  wait_for_healthy || return 1
}

acquire_lock() {
  mkdir -p "$STATE_DIR"
  chmod 700 "$STATE_DIR"
  if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    fail "Another operation may be running. Confirm no operation is active before removing stale lock $LOCK_DIR."
  fi
  LOCK_HELD=1
  printf '%s\n' "$$" > "$LOCK_DIR/pid"
  chmod 600 "$LOCK_DIR/pid"
}

setup_command() {
  ensure_env_file
  ensure_clean_worktree
  mkdir -p "$SECRETS_DIR"
  chmod 700 "$SECRETS_DIR"
  generate_missing_secrets
  validate_runtime_secrets
  local branch revision
  branch="$(current_branch)"
  [[ -n "$branch" ]] || fail "Run setup from a named Git branch."
  revision="$(git -C "$ROOT" rev-parse HEAD)"
  if [[ -f "$STATE_FILE" ]]; then
    load_state
    [[ "$STATE_CURRENT" == "$revision" ]] ||
      fail "Existing deployment state points to another revision; use update or rollback instead."
  fi
  health_timeout
  printf 'Starting Compose services...\n'
  compose up --build --detach
  compose run --rm backend python manage.py migrate --noinput
  wait_for_healthy || fail "Compose services did not become healthy."
  if [[ ! -f "$STATE_FILE" ]]; then
    write_state "$revision" "" "$branch"
  fi
  printf 'Setup complete.\n'
}

update_command() {
  validate_runtime_secrets
  ensure_clean_worktree
  load_state
  local current_head target branch requested_branch
  current_head="$(git -C "$ROOT" rev-parse HEAD)"
  [[ "$current_head" == "$STATE_CURRENT" ]] ||
    fail "HEAD differs from the recorded deployed revision; use status and resolve the deployment state first."
  branch="${MIBPULSE_BRANCH:-$STATE_BRANCH}"
  git -C "$ROOT" check-ref-format --branch "$branch" >/dev/null 2>&1 ||
    fail "MIBPULSE_BRANCH is not a valid Git branch."
  requested_branch="$branch"
  printf 'Fetching origin/%s...\n' "$requested_branch"
  git -C "$ROOT" fetch --quiet origin "$requested_branch" ||
    fail "Could not fetch origin/$requested_branch."
  target="$(git -C "$ROOT" rev-parse --verify FETCH_HEAD^{commit})" ||
    fail "The fetched branch did not resolve to a commit."
  if [[ "$target" == "$STATE_CURRENT" ]]; then
    printf 'Already at the latest revision of %s.\n' "$requested_branch"
    return 0
  fi
  git -C "$ROOT" merge-base --is-ancestor "$STATE_CURRENT" "$target" ||
    fail "Update is not a fast-forward from the deployed revision; refusing to rewrite history."

  health_timeout
  backup_timeout
  create_backup
  current_head="$STATE_CURRENT"
  printf 'Updating to %s...\n' "$target"
  if ! git -C "$ROOT" checkout --quiet --detach "$target"; then
    fail "Could not check out the update revision; existing deployment was left unchanged."
  fi
  if ! compose build ||
    ! compose run --rm backend python manage.py migrate --noinput ||
    ! compose up --detach ||
    ! wait_for_healthy; then
    printf 'Update failed; attempting code-only rollback to %s.\n' "$current_head" >&2
    if rollback_to_revision "$current_head"; then
      fail "Update failed. Prior application code was restored; database state and migrations were not rolled back."
    fi
    fail "Update and automatic code rollback failed. Data was not restored or deleted; inspect the deployment before retrying."
  fi
  write_state "$target" "$current_head" "$requested_branch"
  printf 'Update complete. Backup: %s\n' "$BACKUP_PATH"
}

rollback_command() {
  validate_runtime_secrets
  ensure_clean_worktree
  load_state
  [[ -n "$STATE_PREVIOUS" ]] || fail "No previous application revision is recorded."
  local current_head
  current_head="$(git -C "$ROOT" rev-parse HEAD)"
  [[ "$current_head" == "$STATE_CURRENT" ]] ||
    fail "HEAD differs from the recorded deployed revision; refusing rollback."
  health_timeout
  printf 'Deploying prior application revision %s; database state will be preserved.\n' \
    "$STATE_PREVIOUS"
  rollback_to_revision "$STATE_PREVIOUS" ||
    fail "Rollback failed. Database state was not restored; inspect the deployment."
  write_state "$STATE_PREVIOUS" "$STATE_CURRENT" "$STATE_BRANCH"
  printf 'Rollback complete. Migrations and data were left unchanged.\n'
}

status_command() {
  local head branch
  head="$(git -C "$ROOT" rev-parse HEAD)"
  branch="$(current_branch)"
  printf 'Repository: %s\n' "$ROOT"
  printf 'Branch: %s\n' "${branch:-detached}"
  printf 'HEAD: %s\n' "$head"
  if [[ -f "$STATE_FILE" ]]; then
    load_state
    printf 'Deployed revision: %s\n' "$STATE_CURRENT"
    printf 'Previous revision: %s\n' "${STATE_PREVIOUS:-none}"
    printf 'Update branch: %s\n' "$STATE_BRANCH"
    [[ "$head" == "$STATE_CURRENT" ]] ||
      printf 'Warning: Git HEAD differs from the recorded deployed revision.\n' >&2
  else
    printf 'Deployment state: not initialized (run setup).\n'
  fi
  printf '\nCompose services:\n'
  compose ps --all
  printf '\nReadiness: '
  if ready_endpoint; then
    printf 'healthy\n'
  else
    printf 'unavailable\n'
    return 1
  fi
  if ! stack_healthy; then
    printf 'One or more Compose services are stopped or unhealthy.\n' >&2
    return 1
  fi
}

main() {
  local command="${1:-}"
  if [[ $# -gt 1 || "$command" == "-h" || "$command" == "--help" ]]; then
    usage
    [[ $# -le 1 ]] || fail "Only one command may be specified."
    return 0
  fi
  case "$command" in
    setup|backup|update|rollback|status) ;;
    *) usage >&2; fail "Choose one of: setup, backup, update, rollback, status." ;;
  esac
  check_prerequisites
  case "$command" in
    setup|backup|update|rollback) acquire_lock ;;
  esac
  case "$command" in
    setup) setup_command ;;
    backup) backup_timeout; create_backup ;;
    update) update_command ;;
    rollback) rollback_command ;;
    status) status_command ;;
  esac
}

main "$@"
