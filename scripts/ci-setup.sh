#!/usr/bin/env bash
# The project's runner setup, called by .github/workflows/ci.yml in both jobs.
#
# The accessibility tests skip without axe-core. It is a dev dependency of the
# portal, so on the runner a missing one is an error in both jobs, not a skip.
#
# The full job runs the system tier, whose tests need a PostGIS server and skip
# without one: a red database test would then pass GitHub unnoticed. So this
# starts the throwaway container `just test-db` starts on the workstation and
# hands its address to the steps after it. The fast job runs no database test.
set -euo pipefail

echo "REQUIRE_AXE=1" >>"$GITHUB_ENV"

# The log of a run needs a login, its annotations do not: every `node --test`
# also names its failed tests there (the Python tests do so in conftest.py).
reporters="--test-reporter=spec --test-reporter-destination=stdout"
reporters+=" --test-reporter=$PWD/web/ci-annotations.mjs --test-reporter-destination=stdout"
echo "NODE_OPTIONS=$reporters" >>"$GITHUB_ENV"

# The readers run in bwrap, and the proof reads the documents with pdftotext.
if ! command -v bwrap >/dev/null 2>&1 || ! command -v pdftotext >/dev/null 2>&1; then
    sudo apt-get update -qq
    sudo apt-get install -y --no-install-recommends bubblewrap poppler-utils
fi

# Ubuntu refuses a user namespace to a program without an AppArmor profile, and
# the tests of the sandbox skip where none can be had. The runner is thrown away
# after the job, so it allows them; the trial run turns a silent skip red.
if [ "$(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || echo 0)" = 1 ]; then
    sudo sysctl -q -w kernel.apparmor_restrict_unprivileged_userns=0
fi
if ! bwrap --unshare-all --ro-bind / / true; then
    echo "::error::bwrap cannot create a sandbox on this runner" >&2
    exit 1
fi

[ "${GITHUB_JOB:-}" = full ] || exit 0

password=$(openssl rand -hex 16)
echo "::add-mask::$password"
container=$(docker run -d \
    -p 127.0.0.1::5432 \
    -e POSTGRES_USER=postgres \
    -e POSTGRES_DB=postgres \
    -e "POSTGRES_PASSWORD=$password" \
    docker.io/postgis/postgis:17-3.5)
port=$(docker port "$container" 5432/tcp | head -n 1 | awk -F: '{print $NF}')

# The image restarts the server once while it sets itself up and listens on a
# socket only until then, so an answer over TCP means it is ready.
for _ in $(seq 1 120); do
    if docker exec "$container" pg_isready -q -h 127.0.0.1 -U postgres; then
        echo "MALENTER_TEST_DATABASE_URL=postgresql://postgres:${password}@127.0.0.1:${port}/postgres" >>"$GITHUB_ENV"
        echo "PostGIS answers on port $port"
        exit 0
    fi
    sleep 1
done
echo "::error::PostGIS did not answer within two minutes" >&2
docker logs "$container" >&2
exit 1
