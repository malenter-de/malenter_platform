# The project's own recipes. The template renders this file once and never
# touches it again, so everything a project invents lives here and the justfile
# stays byte-identical to the template's -- an update never has to merge around
# it. A recipe the justfile also defines cannot be overridden from here: just
# takes the importing file's definition. Pick a new name instead.

# === Data Pipeline ===
alias ana := analyze

# Project-specific: your analysis entry point
[group('data')]
analyze:
    @printf "\033[1m\033[93m⚠️  'analyze' target not implemented yet. Add it to local.just.\033[0m\n"

alias plt := plot

# Project-specific: regenerate figures
[group('data')]
plot:
    @printf "\033[1m\033[93m⚠️  'plot' target not implemented yet. Add it to local.just.\033[0m\n"

alias pip := pipeline

# Rebuild database, releases, proof and frozen API answers from archived originals (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
pipeline *args:
    uv run --locked python -m malenter pipeline "$@"

# Set archive variables from the instance's default folders and run every real-archive test (missing archive fails)
[group('data')]
[positional-arguments]
test-archive *args:
    uv run --locked python -m malenter test-archive "$@"

# List installed datasets discovered via malenter.datasets entry points
[group('data')]
[positional-arguments]
datasets *args:
    uv run --locked python -m malenter datasets "$@"

# Run a dataset's registered command (register, load, release, freeze, proof) from its dataset.toml
[group('data')]
[positional-arguments]
dataset *args:
    uv run --locked python -m malenter dataset "$@"

# Register or update every [datasets.<id>] entry from an instance's instance.toml (reads MALENTER_DATABASE_URL as the database owner)
[group('data')]
[positional-arguments]
dataset-register *args:
    uv run --locked python -m malenter.register "$@"

# === Sources ===

# Ask every source for new, changed or withdrawn documents; writes nothing
[group('data')]
sources:
    bash scripts/watch-sources.sh check

# === Budget ===

# Read budget PDFs inside the safe-intake sandbox and check every printed total; CSV files go to _workspace/budget_pdf
[group('data')]
budget-pdf +pdfs:
    uv run --locked python -m haushalt read {{pdfs}} --out _workspace/budget_pdf

# Read a budget PDF and load it into the database (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
budget-load *args:
    uv run --locked python -m malenter dataset haushalt load "$@"

# Register or update a dataset's entry in core.dataset from the instance's instance.toml (reads MALENTER_DATABASE_URL as the database owner)
[group('data')]
[positional-arguments]
budget-register *args:
    uv run --locked python -m malenter dataset haushalt register "$@"

# Release checked budget plans into published and write the dataset files (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
budget-release *args:
    uv run --locked python -m malenter dataset haushalt release "$@"

# Compare every total of a release folder with the archived documents; exit 1 on an unexplained difference
[group('data')]
[positional-arguments]
budget-proof *args:
    uv run --locked python -m malenter dataset haushalt proof "$@"

# Write frozen read-API answers for a budget release as JSON files (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
budget-freeze *args:
    uv run --locked python -m malenter dataset haushalt freeze "$@"

# Write the glyph maps budget_pdf repairs fonts with, from the fonts installed here
[group('data')]
glyph-maps:
    uv run --locked python scripts/glyph_maps.py

# === Population ===

# Read official population workbooks or time-series CSVs and load them into the database (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
population-load *args:
    uv run --locked python -m malenter dataset bevoelkerung load "$@"

# Release loaded population figures into published and write the dataset files (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
population-release *args:
    uv run --locked python -m malenter dataset bevoelkerung release "$@"

# Write frozen read-API answers for a population release as JSON files (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
population-freeze *args:
    uv run --locked python -m malenter dataset bevoelkerung freeze "$@"

# === Official Finance Statistics ===

# Read official finance-statistics files (debt PDF/XLSX, Realsteuer XLSX/CSV, budget bylaw PDF/CSV, Wegweiser CSV) and load them into the database (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
finance-stats-load *args:
    uv run --locked python -m malenter dataset finanzstatistik load "$@"

# Release loaded official finance-statistics figures into published and write the dataset files (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
finance-stats-release *args:
    uv run --locked python -m malenter dataset finanzstatistik release "$@"

# Write frozen read-API answers for a finance-statistics release as JSON files (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
finance-stats-freeze *args:
    uv run --locked python -m malenter dataset finanzstatistik freeze "$@"

# Compare overlapping cross-source indicators in a finance-statistics release (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
finance-stats-compare *args:
    uv run --locked python -m finanzstatistik compare "$@"

# === Elections ===

# Read archived election files and load them into the database (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
wahlen-load *args:
    uv run --locked python -m malenter dataset wahlen load "$@"

# Release checked loaded elections into published.wahlen_*, open files and frozen API answers (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
wahlen-data-release *args:
    uv run --locked python -m malenter dataset wahlen release "$@"

# Read archived election files and write frozen read-API answers as JSON files
[group('data')]
[positional-arguments]
elections-freeze *args:
    uv run --locked python -m wahlen freeze "$@"

# === Calendar ===

# Release cleared calendar sources into published.termine_* and dataset files (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
termine-release *args:
    uv run --locked python -m malenter dataset termine release "$@"

# Write OpenAPI-validated frozen JSON answers for a calendar release (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
termine-freeze *args:
    uv run --locked python -m malenter dataset termine freeze "$@"

# Build, verify and sync published calendar .ics, .xml and .json files to a target folder
[group('data')]
[positional-arguments]
termine-publish *args:
    uv run --locked python -m termine publish "$@"

# Run one locked calendar round: fetch, read, load, match, release, publish and upload (reads MALENTER_DATABASE_URL, TERMINE_STATE_DIR, TERMINE_ORIGINALS_DIR and TERMINE_FTPS_*)
[group('data')]
[positional-arguments]
termine-round *args:
    #!/usr/bin/env bash
    set -euo pipefail
    has_instance=0
    for arg in "$@"; do
        if [[ "$arg" == "--instance" || "$arg" == --instance=* ]]; then
            has_instance=1
        fi
    done
    if [ "$has_instance" -eq 0 ] && [ -z "${TERMINE_INSTANCE:-}" ]; then
        instance_dir="$(bash scripts/resolve-instance.sh)"
        exec uv run --locked python -m termine round --instance "$instance_dir" "$@"
    fi
    exec uv run --locked python -m termine round "$@"

# The same round in a container, on any host with Podman: build, setup or round (reads deploy/calendar/.env)
[group('data')]
[positional-arguments]
termine-container *args:
    scripts/calendar-container.sh "$@"

# Build the calendar portal from frozen answers in <folder> and serve it on this machine only
[group('data')]
termine-preview folder:
    node web/termine/scripts/preview.mjs "{{folder}}"

# Fetch (or read from --from-dir) and OpenAPI-validate /api/v1/{dates,feeds,sources}.json for a calendar portal build
[group('data')]
[positional-arguments]
termine-fetch *args:
    node web/termine/scripts/fetch-api.mjs "$@"

# Check the live calendar portal and all feeds listed in /api/v1/feeds.json (read-only)
[group('web')]
[positional-arguments]
termine-check-live *args:
    node scripts/check-live-portal.mjs --portal termine --check-feeds "$@"

# === Organisations and Holdings ===

# Read statutory holdings overviews inside the sandbox and load them into the database (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
holdings-load *args:
    uv run --locked python -m malenter dataset beteiligungen load "$@"

# Release organisations, holding relations, yearly facts and checks into published and dataset files (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
holdings-release *args:
    uv run --locked python -m malenter dataset beteiligungen release "$@"

# Write OpenAPI-validated frozen JSON answers for an organisations and holdings release (reads MALENTER_DATABASE_URL)
[group('data')]
[positional-arguments]
holdings-freeze *args:
    uv run --locked python -m malenter dataset beteiligungen freeze "$@"

# === Database ===

# Start the local Postgres + PostGIS container (reads deploy/.env)
[group('data')]
db-up:
    podman compose --project-name malenter --env-file deploy/.env -f deploy/compose.yml up -d --wait

# Stop the local Postgres + PostGIS container (keeps the data volume)
[group('data')]
db-down:
    podman compose --project-name malenter --env-file deploy/.env -f deploy/compose.yml down

# Apply database migrations to MALENTER_DATABASE_URL
[group('data')]
db-migrate:
    uv run --locked python -m malenter db upgrade

# Run the database system tests against a throwaway PostGIS container
[group('data')]
test-db:
    #!/usr/bin/env bash
    set -euo pipefail
    cid=""
    cleanup() {
        if [ -n "$cid" ]; then
            podman rm -f -v "$cid" >/dev/null 2>&1 || true
        fi
    }
    trap cleanup EXIT
    pw=$(uv run --locked python -c 'import secrets; print(secrets.token_hex(16))')
    cid=$(podman run -d \
        -p 127.0.0.1::5432 \
        -e POSTGRES_USER=postgres \
        -e POSTGRES_DB=postgres \
        -e "POSTGRES_PASSWORD=$pw" \
        docker.io/postgis/postgis:17-3.5)
    port=$(podman port "$cid" 5432/tcp | head -n 1 | awk -F: '{print $NF}')
    if [ -z "$port" ]; then
        echo "Could not determine published host port for container $cid" >&2
        exit 1
    fi
    url="postgresql://postgres:${pw}@127.0.0.1:${port}/postgres"
    ready=0
    for _ in $(seq 1 120); do
        if uv run --locked python -c 'import sys, psycopg; conn = psycopg.connect(sys.argv[1], connect_timeout=2); conn.execute("SELECT 1"); conn.close()' "$url" >/dev/null 2>&1; then
            ready=1
            break
        fi
        if ! podman ps -q --filter "id=$cid" | grep -q .; then
            break
        fi
        sleep 0.5
    done
    if [ "$ready" -ne 1 ]; then
        echo "PostGIS test container did not accept connections in time" >&2
        podman logs "$cid" >&2 || true
        exit 1
    fi
    raw_pkgs=$(uv run --locked python -m malenter datasets --packages)
    if [ -z "$raw_pkgs" ]; then
        echo "No dataset packages discovered by python -m malenter datasets --packages" >&2
        exit 1
    fi
    mapfile -t dataset_pkgs <<< "$raw_pkgs"
    # A package can bring database tests before it registers as a dataset.
    for dir in packages/*/tests/system; do
        pkg="${dir%/tests/system}"
        grep -rq MALENTER_TEST_DATABASE_URL "$dir" || continue
        case " packages/malenter ${dataset_pkgs[*]} " in
            *" $pkg "*) ;;
            *) dataset_pkgs+=("$pkg") ;;
        esac
    done
    MALENTER_TEST_DATABASE_URL="$url" just test-system packages/malenter "${dataset_pkgs[@]}"

# --- The login service (docs/development/login-service.md) ---------------------------------------

# Run the login service: up, admin, link, status, down, backup, restore (`just login-service --help`)
[group('login')]
[positional-arguments]
login-service *args:
    #!/usr/bin/env bash
    set -euo pipefail
    instance_dir="$(bash scripts/resolve-instance.sh)"
    exec uv run --locked python -m login_service --instance "$instance_dir" "$@"

# Its security tests, each file against a throwaway service of its own (Podman, about a minute)
[group('login')]
login-service-test:
    MALENTER_TEST_LOGIN=1 uv run --locked pytest -n 2 --dist loadfile --timeout=120 packages/login_service/tests/system

# Verify host prerequisites not managed by uv/pnpm (checked at the end of `just setup`).
[private]
setup-local:
    #!/usr/bin/env bash
    set -euo pipefail
    if command -v bwrap >/dev/null 2>&1; then
        echo "✅ bwrap → $(command -v bwrap)"
    else
        echo "⚠️  'bwrap' (bubblewrap) not found on PATH — required to read or load downloaded files."
        echo "   Install with 'sudo dnf install bubblewrap' (Fedora) or 'sudo apt install bubblewrap' (Debian/Ubuntu)."
    fi

# The web tests that build the site or open a browser: the integration tier's own step.
# They take minutes, so CI runs them in its second job, not in the fast one.
[private]
test-int-local:
    #!/usr/bin/env bash
    set -euo pipefail
    # The log of a GitHub run needs a login, its annotations do not: every
    # `node --test` names its failed tests there too (Python's: conftest.py).
    if [ -n "${GITHUB_ACTIONS:-}" ]; then
      NODE_OPTIONS="--test-reporter=spec --test-reporter-destination=stdout"
      NODE_OPTIONS+=" --test-reporter=$PWD/web/ci-annotations.mjs --test-reporter-destination=stdout"
      export NODE_OPTIONS
    fi
    pnpm --dir web run test:built

# === Elections Portal ===

# Build the elections portal from a folder of frozen API answers and preview it locally
[group('web')]
[positional-arguments]
wahlen-preview folder *args:
    node web/wahlen/scripts/preview.mjs "$@"

# Pack frozen election answers into a deterministic wahlen-release.tar.gz and print the release tag (uploads nothing)
[group('data')]
[positional-arguments]
wahlen-release folder *args:
    node web/wahlen/scripts/release-archive.mjs pack "$@"
