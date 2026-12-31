#!/usr/bin/env bash
# --- L9_META ---
# l9_schema: 1
# origin: engine-specific
# engine: graph
# layer: [docker]
# tags: [docker, prod, postgres, l9-deploy]
# owner: platform
# status: active
# --- /L9_META ---
#
# Start command of the PacketStore's PostgreSQL container that l9-deploy runs
# (.l9/deployment.yaml). Argument: the container's own name.
#
# Every start applies packet_store.sql and 02_ceg_app_role.sh, both safe to
# repeat, on a server that listens on its socket only, and then serves. The
# schema belongs to the server's superuser, whose password is random and kept
# nowhere; CEG gets ceg_app, a member of l9_product that owns nothing.
#
# l9-deploy writes the release's PACKET_STORE_DSN into $settings once this
# container runs, so the first start waits for it, and restarts the container
# when the value changes. ceg_app gets the password in that DSN.
set -Eeuo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
settings=/run/l9/settings/environment
export POSTGRES_USER=postgres POSTGRES_DB=packet_store CEG_APP_DB_USER=ceg_app
. /usr/local/bin/docker-entrypoint.sh # the image's own functions; sourced, it runs nothing

if [[ "${2:-}" = prepare ]]; then # as the user postgres
  docker_setup_env
  docker_create_db_directories
  if [[ -z "$DATABASE_ALREADY_EXISTS" ]]; then
    docker_init_database_dir
    pg_setup_hba_conf postgres
  fi
  docker_temp_server_start postgres
  trap 'docker_temp_server_stop' EXIT
  docker_setup_db
  # A refused statement must not repeat the password in the server's log.
  export PGOPTIONS='-c client_min_messages=warning -c log_statement=none -c log_min_error_statement=panic'
  psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f "$here/packet_store.sql"
  sh "$here/02_ceg_app_role.sh"
  exit 0
fi

pause() {
  sleep "$1" &
  wait "$!"
}

# CEG runs without this database, so a fault here must not block a CEG release:
# the container stays reachable for a minute, then Docker starts it again.
give_up() {
  echo "L9_PACKET_STORE_FAIL $1" >&2
  pause 60
  exit 1
}

trap 'exit 0' INT TERM
until [[ -r "$settings" ]]; do pause 1; done
. "$settings"
head="postgresql://$CEG_APP_DB_USER:"
tail="@$1:5432/$POSTGRES_DB"
password="${PACKET_STORE_DSN#"$head"}"
password="${password%"$tail"}"
[[ "$PACKET_STORE_DSN" = "$head$password$tail" ]] || give_up "PACKET_STORE_DSN must be $head<password>$tail"
[[ "$password" =~ ^[A-Za-z0-9_-]{32,128}$ ]] || give_up "the password must be 32 to 128 letters, digits, _ or -"
unset PACKET_STORE_DSN

POSTGRES_PASSWORD="$(head -c 32 /dev/urandom | base64)"
export POSTGRES_PASSWORD
docker_setup_env
docker_create_db_directories
CEG_APP_DB_PASSWORD="$password" gosu postgres bash "$here/start_packet_store.sh" "$1" prepare || give_up "the schema or the role was not applied"
unset POSTGRES_PASSWORD password
echo L9_PACKET_STORE_READY
exec gosu postgres postgres
