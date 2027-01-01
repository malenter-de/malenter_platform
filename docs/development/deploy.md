# Deploying the budget portal

The budget portal (`web/haushalt/`) is deployed as a static site over FTPS by
[.github/workflows/haushalt.yml](../../.github/workflows/haushalt.yml). The build
reads frozen dataset answers from GitHub releases rather than from the repository.

## 1. Publish a data release

Build and freeze the release folder locally as described in
[budget-pipeline.md](budget-pipeline.md),
[population-pipeline.md](population-pipeline.md), or
[finance-stats-pipeline.md](finance-stats-pipeline.md). Package the contents of
the release folder into the expected tarball and publish a GitHub release:

| Dataset | GitHub release tag | Tarball asset |
|---|---|---|
| Budget | `haushalt-data-<label>` | `haushalt-release.tar.gz` |
| Population (optional) | `bevoelkerung-data-<label>` | `bevoelkerung-release.tar.gz` |
| Finance statistics (optional) | `finanzstatistik-data-<label>` | `finanzstatistik-release.tar.gz` |

```bash
tar -czf haushalt-release.tar.gz -C "<release-dir>" .
gh release create "haushalt-data-<label>" haushalt-release.tar.gz --title "haushalt-data-<label>"
```

## 2. Deploy

**What a visitor can see goes live soon.** A merged package that changes a page
or a figure is deployed when its checks are green. A package that only moves
code or adds a field to an answer needs no deploy of its own and goes out with
the next one. What was merged while an upload ran goes out together after it.
Merging does not wait for a deploy.
**Why:** quick changes live are wanted (Kyell, 2026-12-24); an upload for pages
that differ in nothing but the release label shows nobody anything.

Deploys are started manually from `main` (never automatically on push):

```bash
gh workflow run haushalt.yml --ref main \
  -f release="haushalt-data-<label>" \
  -f population="bevoelkerung-data-<label>" \
  -f finance_stats="finanzstatistik-data-<label>"
```

Pass the current `population` and `finance_stats` release tags on every deploy.
Leaving either input empty stops the workflow before the build with an error
naming the missing input, so a forgotten tag never silently strips per-resident
figures or official finance statistics from the live site. To omit an optional
part on purpose, name it in the `without` input (`population`, `finance_stats`,
or `population,finance_stats`):

```bash
gh workflow run haushalt.yml --ref main \
  -f release="haushalt-data-<label>" \
  -f population="bevoelkerung-data-<label>" \
  -f without="finance_stats"
```

The workflow:

1. Validates the optional dataset inputs against `without`, downloads and checks
   the release tarballs, and runs `pnpm --dir web/haushalt run check`.
2. Builds `web/haushalt` against the frozen answers. The Astro integration
   [web/haushalt/scripts/live-build.mjs](../../web/haushalt/scripts/live-build.mjs)
   generates `dist/.htaccess`, `dist/sitemap.xml`, and `dist/robots.txt`.
3. Copies each dataset's files and frozen `api/` directory into `dist/daten/...`
   and runs
   [web/_shared/scripts/deploy-sync.mjs](../../web/_shared/scripts/deploy-sync.mjs)
   to write a SHA-256 list of every file in `dist/` (`.deploy-manifest.json`,
   stored outside `dist/`).
4. Verifies the FTP target folder is empty (or holds only `index.htm`) or already
   contains `_astro/`.
5. Tries to fetch `.deploy-manifest.json` of the last complete upload directly
   from the webspace (so servers that hide dotfiles from `LIST` still run
   incrementally). If downloading fails or `full=true` was requested, checks
   `set ftp:list-options -a; cls -1a` to tell whether a remote list is present.
   If no remote list exists, fetching fails, the list is unreadable or of
   another format version, or `full=true` was requested, the workflow falls back
   to a full upload (transferring every file unconditionally via
   `lftp mirror --transfer-all` and counting removed files and folders from
   `lftp --verbose` after the run); otherwise it stages only new and changed
   files (also transferred unconditionally via `--transfer-all`) and deletes
   retired files. Both modes log how many files are sent, kept, and deleted and
   keep the same order:
   1. release folders under `daten/` (excluding `daten/index.html`, no deletions,
      so earlier releases stay at their addresses);
   2. hashed assets under `_astro/` without deleting;
   3. remove the remote `.deploy-manifest.json` before the first page goes up —
      or before step 1 in a full upload and whenever an existing release or
      `_astro/` file recorded in the list is being overwritten — using plain `rm` under
      `cmd:fail-exit true` whenever a remote list is present, so an aborted
      upload never leaves a list that claims overwritten files or pages still
      match the previous deploy (unlinked new release or `_astro/` files left
      by an abort before step 3 are harmless and are cleaned up on the next full
      upload);
   4. HTML pages and root files (including `daten/index.html`, `sitemap.xml`,
      and `robots.txt`, excluding `.htaccess`) with no deletions;
   5. `.htaccess` after pages, switching the `/daten/.../aktuell/` internal
      rewrites only once the new release folders and pages are already on the
      webspace so a visitor never hits an address whose folder is missing;
   6. deletions last, removing retired pages and obsolete `_astro/` assets while
      never deleting earlier release folders under `daten/*/`;
   7. write the new `.deploy-manifest.json` last, after all deletions succeed.
6. Runs [scripts/check-live.sh](../../scripts/check-live.sh) against the live
   address (unless `smoke=false`).
7. Always writes a deploy summary to the GitHub Actions run summary stating
   whether the upload was complete, incomplete, or not started, so a red run
   caused by the post-deploy smoke test is clearly distinguished from a failed
   upload.

To force a full upload regardless of the remote file list, pass `-f full=true`:

```bash
gh workflow run haushalt.yml --ref main \
  -f release="haushalt-data-<label>" \
  -f population="bevoelkerung-data-<label>" \
  -f finance_stats="finanzstatistik-data-<label>" \
  -f full=true
```

## 2a. Fixed newest-release addresses and incremental release uploads

Each dataset has a fixed address that always answers from the newest release
folder via an internal Apache `RewriteRule` in the generated `.htaccess` (no
HTTP redirect and no file copy — status 200, identical body, same `Content-Type`
and CORS headers, short `Cache-Control: public, max-age=300`, HTTP 404 when a
file is missing):

| Dataset | Fixed newest-release prefix | Immutable labelled prefix (for citing) |
|---|---|---|
| Budget | `/daten/aktuell/…` | `/daten/<label>/…` |
| Population | `/daten/bevoelkerung/aktuell/…` | `/daten/bevoelkerung/<label>/…` |
| Finance statistics | `/daten/finanzstatistik/aktuell/…` | `/daten/finanzstatistik/<label>/…` |

Labelled addresses stay unchanged on the webspace and never change meaning;
`/daten/`, `/en/data/`, `/llms.txt`, and the OpenAPI documents show both
prefixes and state that the labelled address is the one to cite. The assistant
text briefs name the label in their head and no data address: they have little
room below their 9,000 characters. Ordinary portal pages link the fixed `/aktuell/` addresses and carry no
release label or release date in the footer or print line (`"Quellen und Daten"`
leads to `/daten/`).

Because ordinary pages do not embed the release label, **a new data release
whose figures did not change uploads only**:

- the new release folder(s) under `daten/<label>/` (and `daten/bevoelkerung/<label>/`,
  `daten/finanzstatistik/<label>/` when updated),
- the data pages (`daten/index.html`, `en/data/index.html`),
- the machine-readable files (`llms.txt`, `openapi.yaml`,
  `bevoelkerung.openapi.yaml`, `finanzstatistik.openapi.yaml`, `glossar.json`,
  `themen.json`, `haushalt-*.txt`, `en/budget-*.txt`),
- `sitemap.xml` (release date `lastmod`), and
- `.htaccess` (uploaded last before deletions to switch the `/aktuell/` rewrites).

All other portal HTML pages and `/_astro/` assets stay byte-identical and are
skipped by the SHA-256 diff.

**Transition windows when `.htaccess` changes:**

- **Inline-script CSP hash changes:** `.htaccess` also carries the `script-src`
  SHA-256 hashes of inline scripts. Whenever a code change alters an inline
  script, updated pages briefly run under the previous `.htaccess` CSP until
  step 5 uploads the new `.htaccess`.

## 3. Roll back to an earlier release

Earlier release folders remain on the webspace under `/daten/<label>/`, and
previous GitHub release tags remain available unless deleted:

1. If a code change on `main` caused the defect, revert that commit on `main` first.
2. Re-run `haushalt.yml` on `main` with the earlier budget release tag and the
   current `population` / `finance_stats` tags so those views stay published:
   ```bash
   gh workflow run haushalt.yml --ref main \
     -f release="haushalt-data-<earlier-label>" \
     -f population="bevoelkerung-data-<label>" \
     -f finance_stats="finanzstatistik-data-<label>"
   ```
3. The SHA-256 diff uploads every page (including `/daten/index.html`),
   `.htaccess`, and `sitemap.xml` whose content differs from the live deploy,
   deletes any pages not in the rebuilt `dist/`, and verifies the result with
   the live check. Pass `-f full=true` if the webspace state is ever in doubt.

## 4. What the live check verifies

[scripts/check-live.sh](../../scripts/check-live.sh) runs both as the post-deploy
smoke test and daily at 06:23 UTC via
[.github/workflows/live.yml](../../.github/workflows/live.yml) (GitHub notifies by
email when a scheduled run fails). Both workflows pass `--instance
instances/malente/instance.toml` so the portal address comes from `[portal].site`
in one place rather than a hardcoded literal (a `<base-url>` positional argument
also works for ad-hoc and local runs). It sends sequential requests with a timeout,
up to three attempts per request, and an overall time budget (default 480 s,
below the 10-minute workflow timeout) so it always collects failures, prints the
summary, and exits 1 if any check fails:

- `/`, `/en/`, `/daten/`, `/en/data/`, `/methode/`, `/ki-fragen/`, `/en/ask-ai/`,
  and the newest fiscal year's page return HTTP 200, and `/daten/` and
  `/en/data/` show one consistent release label in `data-release-section`
  (matching `--label` when given).
- `/daten/<label>/manifest.json` and `/daten/<label>/api/v1/budget.json` return
  HTTP 200 with the release label, along with the population and
  finance-statistics endpoints when provided or linked from `/daten/`.
- Each dataset's fixed `/aktuell/` address (`/daten/aktuell/manifest.json`,
  `/daten/aktuell/api/v1/budget.json`,
  `/daten/bevoelkerung/aktuell/api/v1/population.json`,
  `/daten/finanzstatistik/aktuell/api/v1/finance-stats.json`) returns HTTP 200
  (never a redirect) with a body byte-identical to the labelled address, the
  same `Content-Type` (UTF-8), `Access-Control-Allow-Origin: *`, and a short
  `Cache-Control` (1–3600 s, not `immutable`), while a missing file under
  `/daten/aktuell/` returns HTTP 404.
- An unknown path returns HTTP 404 with the portal's own 404 page (`plan-years`).
- Plain HTTP redirects with HTTP 301 to HTTPS.
- Security, charset, cache, CORS, and compression headers match the build rules
  on a page, a `/_astro/` asset (preferring compressible `.css`/`.js`/`.svg`),
  and a release data file, `/glossar.json`, and all plain-text brief files
  (`/haushalt-kompakt.txt`, `/haushalt-schulden.txt`, `/haushalt-steuern.txt`, `/haushalt-aufgaben.txt`,
  `/haushalt-themen.txt`, `/haushalt-einheiten*.txt`,
  `/haushalt-investitionen.txt`, `/haushalt-nachtrag.txt`,
  `/haushalt-begriffe.txt`, and their `/en/budget-*.txt` equivalents) carry
  their cache, charset (`text/plain;
  charset=utf-8` for the briefs), end-of-file marker, and CORS headers, HTML
  pages carry no CORS header, and
  `Content-Security-Policy` `script-src` hashes match the inline scripts of the
  fetched key pages.
- A deterministic sample of 40 entries from `sitemap.xml` all return HTTP 200.
- `robots.txt` declares `Sitemap: <origin>/sitemap.xml`.
- The TLS certificate is valid for at least 14 more days (fetched with timeout
  and retries).
- The footer's `foot-project` group carries links to the project page, legal
  notice, and privacy policy, and every link in `foot-project` returns HTTP 200.
  The current portal layout has no accessibility statement link yet, so the
  script logs `[SKIP]` for accessibility and will verify it automatically once
  a link is added to `foot-project` (or to the footer navigation).

## 5. What the `.htaccess` headers are for

`public/.htaccess` keeps `ErrorDocument 404 /404.html` and denies HTTP access
to `.deploy-manifest.json` via `mod_rewrite` (`RewriteRule ^\.deploy-manifest\.json$ - [F,L]`,
which uses the same `AllowOverride FileInfo` class as the HTTPS redirect rules)
so the deploy file list is only read over FTPS. At build time, `live-build.mjs`
appends the following blocks, each wrapped in `<IfModule>`:

| Rule / Header | Purpose |
|---|---|
| `mod_rewrite` 301 | Redirects plain HTTP and non-canonical hosts to the HTTPS host configured in `astro.config.mjs`. |
| `mod_rewrite` `/aktuell/` | Internally rewrites `/daten/aktuell/…`, `/daten/bevoelkerung/aktuell/…`, and `/daten/finanzstatistik/aktuell/…` to the active build's newest release folder (`[L]`, status 200, no redirect; 404 on missing files). |
| `AddDefaultCharset` / `AddCharset` | Announces UTF-8 for text files as well as `.csv`, `.json`, `.txt`, and `.yaml`. |
| `Strict-Transport-Security: max-age=31536000` | Enforces HTTPS for one year on this host without `includeSubDomains` or `preload`. |
| `X-Content-Type-Options: nosniff` | Prevents browsers from MIME-sniffing responses away from their declared type. |
| `Referrer-Policy: strict-origin-when-cross-origin` | Sends only the origin on cross-origin links while keeping full paths on same-origin navigation. |
| `Permissions-Policy` | Disables `camera`, `geolocation`, and `microphone` features the static portal never uses. |
| `Content-Security-Policy` | Restricts scripts to `'self'` plus the exact SHA-256 hashes of the build's final executable inline scripts (excluding JSON-LD data blocks), disables plugins (`object-src 'none'`), and forbids framing (`frame-ancestors 'none'`). |
| `Cache-Control` | Caches `/_astro/*` and immutable release folders (`/daten/<label>/…`, `/daten/bevoelkerung/<label>/…`, `/daten/finanzstatistik/<label>/…`) for one year (`public, max-age=31536000, immutable`); sets a short cache time (`public, max-age=300`) on `/daten/.../aktuell/` aliases; sets `no-cache` on HTML, XML, TXT, and root JSON/YAML files so deploys appear immediately. |
| `Access-Control-Allow-Origin: *` | Allows third-party browser apps to fetch open data files under `/daten/` and machine-readable files (`openapi.yaml`, `*.openapi.yaml`, `glossar.json`, `themen.json`, `llms.txt`, `haushalt-*.txt`, `en/budget-*.txt`), while excluding HTML pages. |
| `mod_deflate` | Compresses HTML, CSS, plain text, CSV, XML, JS, JSON, YAML, and SVG responses. |

## 6. Deploying the elections portal

The elections portal (`web/wahlen/`) is deployed as a static site over verified
FTPS by [.github/workflows/wahlen.yml](../../.github/workflows/wahlen.yml). Its
origin (`[portals.wahlen].site`), imprint and privacy links, and optional
municipality terminology (`[words]`, documented in
[elections-records.md](elections-records.md#portal-terminology-words-in-instancetoml))
come from `instances/<name>/instance.toml`, and its build reads one published
data release (`wahlen-release.tar.gz`) rather than files checked into the
repository.

### 6.1 Make the data release

Cut a versioned release from the local PostgreSQL database with
`just wahlen-data-release` (producing the open CSV and Parquet files,
`datapackage.json`, `LICENSE.txt`, `manifest.json` and the validated frozen
`api/` answers under `_workspace/releases/wahlen/<YYYY-MM-DD>.<n>/`), then pack
that release folder into a deterministic `wahlen-release.tar.gz` containing
`api/v1/`, `daten/` (all open release files) and `SHA256SUMS`:

```bash
just wahlen-data-release \
  --instance instances/malente \
  --out _workspace/releases \
  --released-by <name>
just wahlen-release _workspace/releases/wahlen/<YYYY-MM-DD>.<n>
```

`just wahlen-release <folder> [out-file]` validates every JSON answer against
`spec/api/wahlen.openapi.yaml`, verifies every open data file against
`manifest.json` (refusing unlisted files), checks release-label consistency,
writes the reproducible archive beside the release folder by default (leaving
the release folder itself untouched, or to the explicit `out-file` outside it),
and prints the release tag `wahlen-data-<YYYY-MM-DD>.<n>` to use. It uploads
nothing. Whenever the shared election catalogue (`packages/wahlen/src/wahlen/data/catalogue/`),
`elections/sources.toml`, `places.toml`, `parties.toml`,
`gaps.toml`, `checks.toml` or publisher `terms` in `sources/wahlen_*.toml` have changed since
the last load, or after a reader or schema upgrade that adds stored reading fields
(migration `0047` backfills the comparability-critical note fields in place, while a
reload refreshes every optional note field too), reload the affected files with
`just wahlen-load` (or run `just pipeline`) before cutting the release.

For an API-only archive without `daten/` (without a database), freeze directly
from the local archives via `just elections-freeze` and pack that folder the
same way:

```bash
just elections-freeze \
  --instance instances/malente \
  --archive bundeswahlleiterin="$HOME/datasets/BUNDESWAHLLEITERIN/WAHLBEZIRKE" \
  --archive statistik_nord="$HOME/datasets/STATISTIK_NORD/WAHLEN_SH" \
  --archive wahlen_sh="$HOME/datasets/WAHLEN_SH/WAHLBEZIRKE" \
  --out _workspace/wahlen-release
just wahlen-release _workspace/wahlen-release
```

`just elections-freeze` derives the default release label from the newest
`retrieved_on` date in `sources.toml` (`<YYYY-MM-DD>.1`) and uses that date as
`--released-at`. When cutting a second or corrected freeze from unchanged
sources, pass an explicit `--release-label` (for example
`--release-label 2026-12-26.2`) so `gh release create` gets a fresh tag, and
pass `--released-at <YYYY-MM-DD>T00:00:00Z` when freezing on a later day so
past coming elections are omitted (see
[elections-records.md](elections-records.md)).

### 6.2 Publish the GitHub release

Upload the archive under the printed tag (for a database release,
`_workspace/releases/wahlen/wahlen-release.tar.gz`):

```bash
gh release create "wahlen-data-<YYYY-MM-DD>.<n>" \
  _workspace/releases/wahlen/wahlen-release.tar.gz \
  --title "wahlen-data-<YYYY-MM-DD>.<n>"
```

### 6.3 Press the button

Deploys run only on `main` via `workflow_dispatch` ("Run workflow" on GitHub,
or via `gh`), never on a push or pull request:

```bash
gh workflow run wahlen.yml --ref main -f release="wahlen-data-<YYYY-MM-DD>.<n>"
```

Optional inputs: `-f full=true` ignores the remote `.deploy-manifest.json` and
transfers every file unconditionally; `-f smoke=false` skips the post-deploy
live check.

The workflow:

1. Rejects any `release` tag that does not match `wahlen-data-<YYYY-MM-DD>.<n>`
   and verifies that `WAHLEN_FTP_HOST`, `WAHLEN_FTP_USER`, and
   `WAHLEN_FTP_PASSWORD` are set before installing dependencies or building.
2. Downloads `wahlen-release.tar.gz`, unpacks it into a fresh empty folder via
   [web/wahlen/scripts/release-archive.mjs](../../web/wahlen/scripts/release-archive.mjs)
   (refusing absolute paths, `..`, links, devices, and unlisted files), verifies
   `SHA256SUMS`, and validates every answer against
   `spec/api/wahlen.openapi.yaml`.
3. Runs `pnpm --dir web/wahlen run check` and builds `web/wahlen` from the
   unpacked release.
   [web/wahlen/scripts/live-build.mjs](../../web/wahlen/scripts/live-build.mjs)
   stages the frozen API answers and any open release files under
   `dist/daten/wahlen/<label>/`, and emits `dist/sitemap.xml` (every German
   and English page with hreflang counterparts), `dist/robots.txt`, and
   `dist/.htaccess` (canonical 301 HTTPS redirect keeping path and query,
   `Options -Indexes`, `ErrorDocument 404`, hidden `.deploy-manifest.json`,
   `text/calendar; charset=utf-8` for `.ics`, `application/yaml; charset=utf-8`
   for `.yaml`, long immutable cache for `/_astro/` and
   `/daten/wahlen/<label>/`, short `no-cache` for pages, `llms.txt`, and
   `openapi.yaml`, `Access-Control-Allow-Origin: *` for release data files,
   `openapi.yaml`, and `llms.txt`, security headers, and a script-hashed
   Content-Security-Policy).
4. Uploads `dist/` via
   [scripts/deploy-upload.sh](../../scripts/deploy-upload.sh), which invokes
   [web/_shared/scripts/deploy-sync.mjs](../../web/_shared/scripts/deploy-sync.mjs)
   directly, requires verified TLS, passes the password only via `LFTP_PASSWORD`,
   refuses any non-empty target folder that does not carry both `_astro/` and
   `.portal-id` matching `wahlen` (preventing a cross-portal overwrite), and on
   an empty or `index.htm`-only folder uploads `.portal-id` first before the
   planned transfer runs so an interrupted initial upload can resume cleanly.
5. Runs [scripts/check-live-portal.mjs](../../scripts/check-live-portal.mjs)
   (read-only, sequential, neutral User-Agent) against `[portals.wahlen].site`
   to verify status, content types, headers, CSP script hashes, HTTP-to-HTTPS
   301 redirect, 404 page, TLS certificate validity (at least 14 days), the
   release label named by both start pages (`/` and `/en/`), every internal
   link on `/`, linked `/llms.txt`, `/en/llms.txt`, and `/openapi.yaml`, and a
   sample of up to three linked `/daten/wahlen/<label>/…` release files
   (`manifest.json`, one frozen JSON answer, and one open CSV or Parquet file).
6. Always writes a deploy summary to the GitHub Actions run summary.

### 6.4 What a red run means

Read the **Deploy summary** at the bottom of the workflow run first:

| Where the run stopped | Live site state | Next step |
|---|---|---|
| Input, secret, archive, checksum, OpenAPI, or package check step | **Unchanged** — upload never started. | Fix the tag, secret, archive, or build error and re-run. |
| Upload guard (host format, DNS, TLS certificate, `.portal-id` download failure, or non-empty foreign folder) | **No files transferred in this run** — stopped before uploading. | Check FTP secrets, host TLS, network errors, and webspace folder contents; re-run once clear. |
| During FTPS transfer (`Upload: incomplete`) | **Partially updated** — the target folder may hold a part of this upload (on an empty folder `.portal-id` is written before any other file; on later uploads `.deploy-manifest.json` is removed before pages go up). | Re-run `wahlen.yml` with the same tag; no manual cleanup is needed. The run is a full upload when `.deploy-manifest.json` is gone; if the transfer broke while new `_astro/` files went up, the list is still there and still true, and the run is incremental (pass `-f full=true` if in doubt). |
| Post-deploy live check (`Upload: complete`, `Live check: failure`) | **This release is live** — all files uploaded and the manifest was written. | Read the `[FAIL]` lines in the live-check log (e.g. `.htaccess` header, 404, `.ics` MIME type, redirect, certificate expiry, or broken link), fix the cause, and re-run. |

## 7. Deploying the calendar portal

The calendar portal (`web/termine/`) is deployed as a static site over verified
FTPS by [.github/workflows/termine.yml](../../.github/workflows/termine.yml).
Unlike the budget and elections portals, its build reads no GitHub release
asset and needs no release secret: it reads `/api/v1/{dates,feeds,sources}.json`
directly from the portal's own public address (`[portals.termine].site` in
`instances/<name>/instance.toml`), which the feeds' upload keeps current.

### 7.1 Two uploads in one folder

The calendar webspace folder is shared by two independent uploads:

| Upload | Owns | Never touches |
|---|---|---|
| Feeds (`python -m termine publish`) | `/abo/*.ics`, `/abo/*.xml`, `/termin/<uuid>.ics`, `/api/v1/{dates,feeds,sources}.json` | HTML pages, `/termin/<uuid>/index.html`, `/_astro/`, `/_data/`, `.htaccess`, `.portal-id`, `.deploy-manifest.json` |
| Page (`.github/workflows/termine.yml` via `scripts/deploy-upload.sh`) | Everything else: HTML pages (including `/termin/<uuid>/index.html` and joined-event redirect pages), `/_astro/`, `/_data/`, `robots.txt`, `sitemap.xml`, `.htaccess`, `.portal-id`, `.deploy-manifest.json` | Any `--foreign` feed path (`^abo/[a-z0-9][a-z0-9-]*\.(ics\|xml)$`, `^api/v1/(dates\|feeds\|sources)\.json$`, `^termin/<uuid>\.ics$`) |

Every mode of `scripts/deploy-upload.sh` (first upload, incremental, forced
full, and recovery after an interrupted run) passes those three `--foreign`
patterns to both the manifest builder and `deploy-sync.mjs`: foreign paths are
never written into `.deploy-manifest.json`, never overwritten, and never
deleted during `mirror --reverse --delete`. The build itself also refuses to
finish if `web/termine/dist/` contains a file at any feed path.

### 7.2 Order of the first start

The feeds always go onto the webspace **before** the page:

1. **Provision the webspace and secrets:** create the calendar webspace folder
   and an FTP user restricted to it, and store `KALENDER_FTP_HOST`,
   `KALENDER_FTP_USER`, and `KALENDER_FTP_PASSWORD` as GitHub repository
   secrets.
2. **Feeds first:** run the feeds' upload so `/api/v1/dates.json`,
   `/api/v1/feeds.json`, `/api/v1/sources.json`, `/abo/*.ics`, `/abo/*.xml`,
   and `/termin/<uuid>.ics` are live at `[portals.termine].site`.
3. **Then the page:** run `.github/workflows/termine.yml` manually from `main`:
   ```bash
   gh workflow run termine.yml --ref main
   ```
   Optional inputs: `-f api_dir=<relative-folder>` reads `dates.json`,
   `feeds.json`, and `sources.json` from a folder in the checkout instead of
   fetching live `/api/v1/` (useful for a first start or when repairing a broken
   `.htaccess` that blocks `/api/v1/`); `-f full=true` forces a full upload
   ignoring the remote manifest; `-f smoke=false` skips the post-deploy live
   check.

Because the feeds arrive first, `scripts/deploy-upload.sh`'s target-folder
guard treats a folder containing only foreign feed paths (plus an optional
host placeholder `index.htm` or `.portal-id` from an interrupted first run) as
empty, while still refusing any unknown file at root or under `abo/`, `api/`,
or `termin/`. Likewise, `fetch-api.mjs` accepts HTTP 403 or 404 on `/` during a
first start when no index page exists yet. On that first start, the upload
writes `.portal-id` (`termine`) before uploading the rest of `dist/`.

For local or first-start builds before `/api/v1/` is live on the webspace, pass
a local folder instead of the portal address:

```bash
just termine-fetch --from-dir <folder> --out _workspace/termine-api
just termine-preview _workspace/termine-api
```

### 7.3 Daily rebuilds and missing secrets

`.github/workflows/termine.yml` also runs once a day on `main` (05:17 UTC) so
that expired dates leave `sitemap.xml`, joined events gain static redirect
pages at `/termin/<id>/`, and dates added since the previous build get static
pages (until then, `/404.html` resolves `/termin/<id>/` and `/en/event/<id>/`
against the live `/api/v1/dates.json` while answering with HTTP 404). GitHub
starts a scheduled run when it has room, not at the minute named: on
2026-12-27 and 2026-12-28 this one began six and a half and nine hours late.
Never promise a time from the schedule; after a release that must show at once,
start the build by hand (`gh workflow run termine.yml --ref main`).

While any of `KALENDER_FTP_HOST`, `KALENDER_FTP_USER`, or
`KALENDER_FTP_PASSWORD` is missing:

- a **scheduled** run ends **green** with a workflow notice naming the missing
  secret(s) and transfers nothing;
- a **manual** run (`workflow_dispatch`) ends **red** naming the missing
  secret(s).

### 7.4 What a red run means

Read the **Deploy summary** at the bottom of the workflow run first:

| Where the run stopped | Live site state | Next step |
|---|---|---|
| Secret check (manual run) | **Unchanged** — upload never started. | Set the missing `KALENDER_FTP_*` repository secret(s) (or fix an invalid host name) and re-run. |
| Live API fetch / OpenAPI check / empty-file guard (`fetch-api.mjs`) | **Unchanged** — upload never started. | Inspect `/api/v1/{dates,feeds,sources}.json` at `[portals.termine].site` and check the feeds' publish job (`termine publish`). The build refuses any missing, broken, schema-invalid, or empty file where the previous build was non-empty; with `api_dir` it does not compare with the previous build and says so in a notice. |
| Package check, Astro build, or foreign-path guard (`web/termine`) | **Unchanged** — upload never started. | Fix the build, contract, or foreign-path error on `main` and re-run. |
| Upload guard (DNS, TLS certificate, `.portal-id` mismatch/download failure, or unknown non-foreign file in target folder) | **No files transferred in this run** — stopped before uploading. | Check FTP secrets, host TLS, and unexpected files in the webspace folder (including under `api/` and `termin/`); re-run once clear. |
| During FTPS transfer (`Upload: incomplete`) | **Partially updated** — the page files may be partly updated; **all feeds stay untouched**. | Re-run `termine.yml`; no manual cleanup is needed (pass `-f full=true` if in doubt). |
| Post-deploy live check (`Upload: complete`, `Live check: failure`) | **This build is live** — all page files uploaded and the manifest was written. | Read the `[FAIL]` lines in the live-check log (page status, `data-written-at`, `.htaccess` headers/CSP, 404 page, HTTP-to-HTTPS 301 redirect, TLS certificate expiry, or any `.ics`/RSS feed named in `feeds.json`), fix the cause, and re-run. |
