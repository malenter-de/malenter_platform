#!/usr/bin/env bash
# Runs once, on an empty volume: the service's own role, which owns its database and
# nothing else. The superuser `postgres` is reached from inside the container only.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres \
    -v password="$(cat /secrets/db_password)" <<'SQL'
CREATE ROLE pocketid LOGIN PASSWORD :'password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE DATABASE pocketid OWNER pocketid;
REVOKE ALL ON DATABASE pocketid FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
SQL
