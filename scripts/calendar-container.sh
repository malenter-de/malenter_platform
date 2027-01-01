#!/usr/bin/env bash
# The calendar's round in a container, the same on every host with Podman
# (docs/development/calendar-round.md, "In a container").
#
# Usage:
#   scripts/calendar-container.sh build              image from the committed HEAD
#   scripts/calendar-container.sh setup              database, migrations, dataset
#   scripts/calendar-container.sh round [options]    one round; options as `termine round`
#
# Settings:
#   MALENTER_ENV_FILE            settings of the compose file (default: deploy/calendar/.env)
#   MALENTER_COMPOSE_PROJECT     names containers and volumes (default: malenter-calendar)
#   TERMINE_FTPS_PASSWORD_FILE   file with the FTPS password, for a host with a secret store;
#                                without it the password is asked of `secret-session`
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
ENV_FILE="${MALENTER_ENV_FILE:-deploy/calendar/.env}"
PROJECT="${MALENTER_COMPOSE_PROJECT:-malenter-calendar}"
SECRET_KEY="malenter_platform/kalender-feeds-ftp-password"

compose() {
    PODMAN_COMPOSE_WARNING_LOGS=false podman compose --project-name "$PROJECT" --env-file "$ENV_FILE" \
        -f deploy/compose.yml --profile calendar "$@"
}

require_env_file() {
    if [ ! -f "$ENV_FILE" ]; then
        echo "No $ENV_FILE: copy deploy/calendar/.env.example and fill it in." >&2
        exit 1
    fi
}

read_env_file_instance() {
    local line raw value=""
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"
        line="${line#"${line%%[![:space:]]*}"}"
        case "$line" in
            ""|\#*) continue ;;
        esac
        if [[ "$line" == export[[:space:]]* ]]; then
            line="${line#export}"
            line="${line#"${line%%[![:space:]]*}"}"
        fi
        if [[ "$line" =~ ^TERMINE_INSTANCE[[:space:]]*=(.*)$ ]]; then
            raw="${BASH_REMATCH[1]}"
            raw="${raw#"${raw%%[![:space:]]*}"}"
            if [[ "$raw" == \"*\"* ]]; then
                raw="${raw#\"}"
                raw="${raw%%\"*}"
                value="$raw"
            elif [[ "$raw" == \'*\'* ]]; then
                raw="${raw#\'}"
                raw="${raw%%\'*}"
                value="$raw"
            else
                raw="${raw%%[[:space:]]#*}"
                raw="${raw%"${raw##*[![:space:]]}"}"
                value="$raw"
            fi
        fi
    done < "$ENV_FILE"
    printf '%s\n' "$value"
}

resolve_instance() {
    if [ -n "${TERMINE_INSTANCE:-}" ]; then
        export TERMINE_INSTANCE
        return
    fi
    if [ -n "${INSTANCE:-}" ]; then
        TERMINE_INSTANCE="$(bash scripts/resolve-instance.sh)"
        export TERMINE_INSTANCE
        return
    fi
    local from_env_file
    from_env_file="$(read_env_file_instance)"
    if [ -n "$from_env_file" ]; then
        TERMINE_INSTANCE="$from_env_file"
        export TERMINE_INSTANCE
        return
    fi
    TERMINE_INSTANCE="$(INSTANCE="" bash scripts/resolve-instance.sh)"
    export TERMINE_INSTANCE
}

password() {
    if [ -n "${TERMINE_FTPS_PASSWORD_FILE:-}" ]; then
        head -n 1 -- "$TERMINE_FTPS_PASSWORD_FILE"
    else
        secret-session get "$SECRET_KEY"
    fi
}

step="${1:-}"
[ $# -eq 0 ] || shift
case "$step" in
    build)
        commit="$(git rev-parse --short=12 HEAD)"
        context="$(mktemp -d "${TMPDIR:-/var/tmp}/malenter-image.XXXXXX")"
        trap 'rm -rf -- "$context"' EXIT
        git archive HEAD deploy instances packages pyproject.toml spec uv.lock | tar -x -C "$context"
        # A host that has uv lends the build its cache; the overlay takes back whatever is written.
        cache="${UV_CACHE_DIR:-$HOME/.cache/uv}"
        options=()
        if [ -d "$cache" ]; then
            options=(--security-opt label=disable --volume "$cache:/root/.cache/uv:O")
        fi
        podman build --quiet --label "org.opencontainers.image.revision=$commit" "${options[@]}" \
            -f "$context/deploy/Containerfile" \
            -t "localhost/malenter-platform:$commit" -t localhost/malenter-platform:latest "$context"
        ;;
    setup)
        require_env_file
        resolve_instance
        compose up -d --wait db
        compose run --rm -T calendar malenter db upgrade </dev/null
        compose run --rm -T calendar malenter.register --instance "$TERMINE_INSTANCE" </dev/null
        ;;
    round)
        require_env_file
        resolve_instance
        dry_run=0
        for arg in "$@"; do
            [ "$arg" != "--dry-run" ] || dry_run=1
        done
        if [ "$dry_run" -eq 1 ]; then
            compose run --rm -T calendar termine round "$@" </dev/null
        else
            # Asked before the container starts: without a password nothing is fetched either.
            if ! secret="$(password)" || [ -z "$secret" ]; then
                echo "No FTPS password: none held by secret-session, none in TERMINE_FTPS_PASSWORD_FILE." >&2
                exit 1
            fi
            compose run --rm -T calendar termine round "$@" <<<"$secret"
        fi
        ;;
    *)
        sed -n '2,/^set /{/^set /d;s/^# \{0,1\}//;p}' "${BASH_SOURCE[0]}" >&2
        exit 2
        ;;
esac
