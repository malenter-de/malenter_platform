# Running a calendar round (`termine-round`)

> **Status:** Operational guide · **Scope:** operators running the calendar
> pipeline from any host with access to the platform database

One command runs the full calendar round — fetch eligible sources, read through
safe intake and the sandbox, load into `termine`, match places and events,
release into `published.termine_*`, build and independently verify all feeds
and JSON answers, and sync changed files over explicit FTPS:

```bash
just termine-round
```

Equivalent direct invocation (for any instance):

```bash
uv run --locked python -m termine round --instance instances/<name>
```

## Common options

| Option | Effect |
|---|---|
| `--dry-run [--out <dir>]` | Runs every step except the portal readiness check and FTPS upload, writing verified feeds and JSON files into `<dir>` (default `<state-dir>/dry-run`). Tracked per target folder so pointing `--out` at a new folder populates it even when no new release was created. Passing `--out` without `--dry-run` fails with exit `1` before opening the database or lock. |
| `--first-upload` | Allowed until one live upload has completed (`last_uploaded_release_id` recorded in `round-state.json`): skips the portal `http://` -> `301 https://` and `text/calendar` readiness check for initial bootstrap before the portal page exists, and records that the check was skipped. Dry runs and failed upload attempts do not consume `--first-upload`, so a broken first upload can be retried. Once one live upload has completed, `--first-upload` is refused and the next changed round runs the portal readiness check; if the portal page is not yet live by then, that round stops with exit `16` (leaving previously uploaded files untouched) until the portal answers `301` and `text/calendar`. |
| `--readings <dir>` | Loads pre-built `event_feeds` JSON readings alongside fetched sources (validated under the same size, codec, declared-address, and +5-minute future grace rules, using `load_reading`'s comparison against the last applied reading so a manual reading still applies after a failed fetch; any missing, damaged, oversized, foreign, or future file holds only its own source while every other source proceeds and the round exits `0`). |
| `--state-dir <dir>` | Directory holding lock and persistent JSON state files (required via `--state-dir` or `TERMINE_STATE_DIR`; keep it outside the repository and `_workspace/`; the program does not check this). |
| `--originals-dir <dir>` | Directory archiving timestamped fetched payloads and metadata (required via `--originals-dir` or `TERMINE_ORIGINALS_DIR`; keep it outside the repository and `_workspace/`; the program does not check this). |
| `--released-by <actor>` | Sets the release actor identifier recorded in `published.release` (default `termine-round`). |

Standalone steps are also available without opening a database or reading FTPS
settings:

```bash
uv run --locked python -m termine fetch --instance instances/<name> --out <dir> --state <fetch-state.json>
uv run --locked python -m termine fetch --collected-only --instance instances/<name> --out <dir> --state <fetch-state.json>
uv run --locked python -m termine read --instance instances/<name> --fetched <dir> --out <readings-dir>
```

Passing `--collected-only` selects only released, non-`page` sources with
`original.public = true` (leaving every other source out). The scheduled
workflow `.github/workflows/termine-sources.yml` asks the sources by day only
(a scheduled run that starts outside 04–20 UTC ends at once) and runs
`python -m termine.collect_job read` (with `contents: read`, `bwrap` sandbox,
handing only validated readings and cleaned `fetch-state.json` via a 1-day
artifact so no original leaves the runner) and `python -m termine.collect_job
store` (the only job with `contents: write`, storing `ok`/`empty` readings and
always `fetch-state.json` on pre-release `termine-readings`).

## Settings

Settings are read from the process environment by name; passwords are never
passed as command-line arguments and never printed to logs or error output.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `MALENTER_DATABASE_URL` | yes | — | PostgreSQL connection URL for the platform database |
| `TERMINE_FTPS_HOST` | live upload | — | FTPS server hostname (verified against server certificate) |
| `TERMINE_FTPS_USER` | live upload | — | FTPS user name |
| `TERMINE_FTPS_PASSWORD` | live upload, or the next one | — | FTPS password |
| `TERMINE_FTPS_PASSWORD_FILE` | instead of `TERMINE_FTPS_PASSWORD` | — | File whose first line is the password; `-` reads that line from standard input. Setting both is an error |
| `TERMINE_FTPS_PORT` | no | `21` | FTPS control port |
| `TERMINE_FTPS_DIR` | no | `.` | Remote base directory on the FTPS target |
| `TERMINE_FTPS_CA_FILE` | no | system trust store | Optional PEM CA bundle for FTPS certificate verification |
| `TERMINE_INSTANCE` | no | resolved in order: shell `TERMINE_INSTANCE`, shell `INSTANCE`, `TERMINE_INSTANCE` in `MALENTER_ENV_FILE` (container script), then the sole `instances/*/instance.toml` | Instance directory |
| `TERMINE_STATE_DIR` | yes (or `--state-dir`) | — | Persistent directory outside the repository and `_workspace/` holding lock and JSON state files |
| `TERMINE_ORIGINALS_DIR` | yes (or `--originals-dir`) | — | Persistent directory outside the repository and `_workspace/` archiving fetched payloads and `.fetch.json` metadata |
| `TERMINE_READINGS_DIR` | no | — | Optional directory of pre-built `event_feeds` JSON readings |
| `TERMINE_RELEASED_BY` | no | `termine-round` | Actor identifier written to `published.release` |

Per-instance fetch settings (`user_agent`, `timeout_seconds`, `max_bytes`,
`delay_seconds`, `max_redirects`, `initial_backoff_seconds`,
`max_backoff_seconds`, and optional `readings_address`) live in
`instances/<name>/calendar/fetch.toml`.
When `readings_address` is set (an `https://` folder URL ending with `/`), the
round's `fetch` step requests `<readings_address><source_id>.json` for every
released, non-`page` source with `original.public = true`, at most once per
`every`, with the same user agent, time and size limits, following `https://`
redirects across hosts up to `max_redirects`. Without `readings_address`, these
sources stay `left_out`. A collected or `--readings` file is loaded only if the
strict `event_feeds` codec accepts it (without NUL bytes, lone surrogates, or
overflowing timestamps), its `address` matches the source's declared `address`,
and its `fetched_at` is not more than 5 minutes in the future. A collected
reading must also be strictly newer than the last `ok` or `empty` reading
loaded for that source (older or equal is reported as `not_newer` and changes
nothing). A missing, damaged,
oversized, foreign, or future reading holds only that source and is reported
with its source id and kind while every other source proceeds and the round
exits `0`. What the round itself has read of that source is still loaded beside
a bad `--readings` file, and a file there that is no `.json` holds nothing.
Each source's `every` cadence allows a small timer-jitter grace window (up to
60 seconds, capped at 10% of `every`, by default; a run of the collection job's
schedule passes `--grace-seconds 1800`, capped at 25% of `every`, so GitHub runner
start drift does not skip the next three-hour slot; a run by hand passes none and
asks nobody before the time is over). The grace covers minutes, not the hours by
which GitHub has started scheduled runs late ([deploy.md](deploy.md), 7.3): a slot
that is late by that much is simply a later reading.

## In a container

The same round runs in a container of its own beside its own database, so that it
moves to another host as it is ([ARCHITECTURE.md](../../ARCHITECTURE.md), "Where
it runs"). A host needs Podman with a Compose provider and a checkout of this
repository, no Python and no `uv`.

1. Copy [deploy/calendar/.env.example](../../deploy/calendar/.env.example) to
   `deploy/calendar/.env` (gitignored) and fill it in.
2. Build the image from the checkout's last commit, then start the database, bring
   it to the newest migration and register the instance's datasets. Repeat both
   after every update of the checkout:

   ```sh
   just termine-container build
   just termine-container setup
   ```

3. Run one round. It takes the options of `termine-round`, and its exit codes:

   ```sh
   just termine-container round --dry-run
   just termine-container round --first-upload
   just termine-container round
   ```

- **Instance choice:** Both `setup` and `round` pick the instance in one order:
  `TERMINE_INSTANCE` from the shell, then `INSTANCE` from the shell, then
  `TERMINE_INSTANCE` from `MALENTER_ENV_FILE` (read as data, never sourced),
  then the sole folder under `instances/`. Calling `podman compose` directly
  without setting `TERMINE_INSTANCE` passes it empty so `termine round` stops
  and names `TERMINE_INSTANCE`.
- **The host's timer calls `round`.** A round that finds
  nothing due and nothing changed uploads nothing, so an hourly call is fine; how
  often a source is asked is its `every`.
- **The password** is asked of `secret-session` (the key is in
  [scripts/calendar-container.sh](../../scripts/calendar-container.sh)); on a host
  with a secret store, `TERMINE_FTPS_PASSWORD_FILE` names the file instead. It
  reaches the container through a pipe. Without a password the round does not start
  and no source is asked.
- **State** lies in three volumes of the Compose project `malenter-calendar`:
  `db_data`, `calendar_state` and `calendar_originals`. Moving is `podman volume
  export` and `import` of these three. `podman compose down -v` would delete
  originals that cannot be fetched again.
- **Rights:** no capability, a read-only image, no published port, an ordinary user.
  `/proc` is not masked and the SELinux type is `container_engine_t`, because the
  reader's sandbox (`bwrap`) makes namespaces of its own in there.

## Where state and originals lie

Both `<state-dir>` and `<originals-dir>` are required and have no default under
`_workspace/` (which `just nuke` removes). Keep both on persistent storage:
deleting `<originals-dir>` destroys archived source payloads that cannot be
fetched again; deleting `<state-dir>` loses per-host refusal pauses (causing
refused hosts to be contacted immediately), stale-file tracking
(`upload-state.json`), and live-upload / portal-verification history
(`round-state.json`).

| Path | Holds |
|---|---|
| `<state-dir>/round.lock` | Exclusive non-blocking `flock` preventing overlapping local rounds (paired with a PostgreSQL advisory lock per municipality `ars`) |
| `<state-dir>/fetch-state.json` | Per-source `address`, ASCII `ETag`/`Last-Modified`, cached payload path, last attempt time (`every`), and per-host refusal backoff pauses (up to one day) |
| `<state-dir>/upload-state.json` | Relative paths written to the live upload target by this program (used for stale-file deletion) |
| `<state-dir>/dry-run-upload-state-<hash>.json` | Per-folder relative paths written by `--dry-run --out <dir>` (keyed by target directory) |
| `<state-dir>/collected/` | Latest downloaded collected reading JSON files (`<source_id>.json`) fetched from `readings_address` |
| `<state-dir>/round-state.json` | Last completed live upload release id, per-folder dry-run release ids, portal verification state, unloaded fetch and collected recovery markers, pending release marker, last released configuration fingerprint, and event-update watermark |
| `<originals-dir>/<YYYYMMDDTHHMMSSZ>/` | Per-round fetched payloads (`<id>.ics`, `<id>.rss`, `<id>.json`, `<id>.html`) and metadata (`<id>.fetch.json`) |

## Exit codes

A failed step stops the round immediately, prints the failing step name to
`stderr`, and runs no later step; the last good files on the target remain in
place.

| Code | Meaning |
|---|---|
| `0` | Round completed cleanly (including no-change rounds) |
| `1` | Configuration (including missing `TERMINE_STATE_DIR`, `TERMINE_ORIGINALS_DIR`, or `TERMINE_FTPS_*` checked before any step runs), command-line argument (including `--out` without `--dry-run`), or unreachable database error (database host/port omitted from message) |
| `2` | Unknown or malformed command-line option |
| `3` | Another round already holds `<state-dir>/round.lock` or the database advisory lock |
| `10` | Step `fetch` failed |
| `11` | Step `read` failed (for example, `bwrap` unavailable) |
| `12` | Step `load` failed |
| `13` | Step `match` failed |
| `14` | Step `release` failed |
| `15` | Step `publish` failed (build, OpenAPI validation, or independent `.ics` verification) |
| `16` | Step `upload` failed (first-upload portal check refusal or FTPS error) |

## End-of-round report

On success, `stdout` prints one line per dropped pending record (naming only
the source id if a previously pending source was removed or became left out),
one line per held bad reading (`bad reading <id>: kind=<kind>`), one line per
declared source (state, coming-date count, last good reading timestamp, and
either `via=fetched` / `via=collected` or `left_out=<reason>`), one `release:`
line, and one `upload:` line. Event titles, person names, addresses and
credentials are never logged.
