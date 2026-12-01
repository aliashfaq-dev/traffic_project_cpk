#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$ROOT_DIR/.env.docker"
EXAMPLE_FILE="$ROOT_DIR/.env.docker.example"
ACTION="${1:-init}"

case "$ACTION" in
  init|update) ;;
  *)
    printf 'Usage: %s [init|update]\n' "$0" >&2
    exit 2
    ;;
esac

if [[ ! -f "$ENV_FILE" ]]; then
  cp "$EXAMPLE_FILE" "$ENV_FILE"
fi

if ! command -v openssl >/dev/null 2>&1; then
  printf 'openssl is required to generate local secrets.\n' >&2
  exit 1
fi

get_value() {
  local key="$1"
  ENV_KEY="$key" awk -F= '$1 == ENVIRON["ENV_KEY"] { sub(/^[^=]*=/, ""); print; exit }' "$ENV_FILE"
}

set_value() {
  local key="$1"
  local value="$2"
  local temporary_file="${ENV_FILE}.tmp"

  ENV_KEY="$key" ENV_VALUE="$value" awk '
    BEGIN {
      FS = "="
      key = ENVIRON["ENV_KEY"]
      value = ENVIRON["ENV_VALUE"]
      found = 0
    }
    $1 == key {
      print key "=" value
      found = 1
      next
    }
    { print }
    END {
      if (!found) print key "=" value
    }
  ' "$ENV_FILE" > "$temporary_file"
  mv "$temporary_file" "$ENV_FILE"
}

fill_if_empty() {
  local key="$1"
  local value="$2"
  if [[ -z "$(get_value "$key")" ]]; then
    set_value "$key" "$value"
  fi
}

fill_secret() {
  local key="$1"
  if [[ -z "$(get_value "$key")" ]]; then
    set_value "$key" "$(openssl rand -hex 32)"
  fi
}

fill_if_empty POSTGRES_USER cpk
fill_if_empty POSTGRES_DB cpk
fill_if_empty ADMIN_BOOTSTRAP_EMAIL admin@admin.com
fill_secret POSTGRES_PASSWORD
fill_secret SESSION_SECRET
fill_secret SERVICE_TOKEN

if [[ -z "$(get_value ADMIN_BOOTSTRAP_PASSWORD)" ]]; then
  read -r -s -p "Initial admin password (minimum 8 characters): " admin_password
  printf '\n'
  if [[ "${#admin_password}" -lt 8 ]]; then
    printf 'Admin password must contain at least 8 characters.\n' >&2
    exit 1
  fi
  set_value ADMIN_BOOTSTRAP_PASSWORD "$admin_password"
  unset admin_password
fi

set_value PIPELINE_TOKEN "$(get_value SERVICE_TOKEN)"
set_value DATABASE_URL "postgresql://$(get_value POSTGRES_USER):$(get_value POSTGRES_PASSWORD)@db:5432/$(get_value POSTGRES_DB)"
set_value DATABASE_URL_DIRECT "$(get_value DATABASE_URL)"
set_value DATABASE_URL_UNPOOLED "$(get_value DATABASE_URL)"

set_value PUID "$(id -u)"
set_value PGID "$(id -g)"
fill_if_empty LOGIN_RATE_LIMIT_ENABLED false
fill_if_empty SESSION_COOKIE_SECURE false
fill_if_empty VIDEO_DIR /app/videos
fill_if_empty PIPELINE_SNAPSHOT_ROOT /app/output/snapshots
fill_if_empty CACHE_DIR /app/.cache/images
fill_if_empty SERVICE_STREAMS_FILE /app/output/streams.json

mkdir -p "$ROOT_DIR/docker-output" "$ROOT_DIR/videos"
chmod 600 "$ENV_FILE"

printf 'Docker environment is ready in .env.docker; generated secrets were not displayed.\n'
