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
   [web/haushalt/scripts/deploy-sync.mjs](../../web/haushalt/scripts/deploy-sync.mjs)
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

- **First deploy introducing `/aktuell/`:** because pages go up before
  `.htaccess`, on the one-time upgrade from a live `.htaccess` that does not
  yet carry the `/aktuell/` rewrite rules, newly uploaded pages link
  `/daten/aktuell/…` until step 5 uploads `.htaccess` (up to 40–50 minutes on a
  full page upload). Trigger that first deploy promptly after merging to `main`
  so the scheduled daily `live.yml` check does not run against the pre-upgrade
  site in between. Every later release keeps the live `/aktuell/` rules working
  throughout the upload.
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
  (`/haushalt-kompakt.txt`, `/haushalt-steuern.txt`, `/haushalt-aufgaben.txt`,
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
