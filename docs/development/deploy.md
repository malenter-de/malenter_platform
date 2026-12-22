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

Deploys are started manually from `main` (never automatically on push):

```bash
gh workflow run haushalt.yml --ref main \
  -f release="haushalt-data-<label>" \
  -f population="bevoelkerung-data-<label>" \
  -f finance_stats="finanzstatistik-data-<label>"
```

Pass the current `population` and `finance_stats` release tags on every deploy
whenever those views should stay published: leaving either input empty builds
without `BEVOELKERUNG_API_DIR` or `FINANZSTATISTIK_API_DIR`, which omits
per-resident figures or official finance statistics from the built pages. The
workflow:

1. Downloads and checks the release tarballs and runs `pnpm --dir web/haushalt run check`.
2. Builds `web/haushalt` against the frozen answers. The Astro integration
   [web/haushalt/scripts/live-build.mjs](../../web/haushalt/scripts/live-build.mjs)
   generates `dist/.htaccess`, `dist/sitemap.xml`, and `dist/robots.txt`.
3. Copies each dataset's files and frozen `api/` directory into `dist/daten/...`.
4. Verifies the FTP target folder is empty (or holds only `index.htm`) or already
   contains `_astro/`.
5. Mirrors `dist/` over FTPS in the four-step order defined in
   [scripts/haushalt-mirror.lftp](../../scripts/haushalt-mirror.lftp):
   1. release folders under `daten/` (excluding `daten/index.html`, no deletions,
      so earlier releases stay at their addresses);
   2. hashed assets under `_astro/` without deleting;
   3. HTML pages and root files (including `daten/index.html`, `.htaccess`,
      `sitemap.xml`, and `robots.txt`), compared by modification time with no
      deletions;
   4. deletions last, removing retired pages and obsolete `_astro/` assets while
      still excluding `daten/*/` so earlier release folders stay intact.
6. Runs [scripts/check-live.sh](../../scripts/check-live.sh) against the live
   address (unless `smoke=false`).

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
3. Because each workflow run builds `dist/` fresh and mirrors pages by
   modification time, every page (including `/daten/index.html`), `.htaccess`,
   and `sitemap.xml` is overwritten cleanly and verified by the live check.

## 4. What the live check verifies

[scripts/check-live.sh](../../scripts/check-live.sh) runs both as the post-deploy
smoke test and daily at 06:23 UTC via
[.github/workflows/live.yml](../../.github/workflows/live.yml) (GitHub notifies by
email when a scheduled run fails). It sends sequential requests with a timeout,
up to three attempts per request, and an overall time budget (default 480 s,
below the 10-minute workflow timeout) so it always collects failures, prints the
summary, and exits 1 if any check fails:

- `/`, `/en/`, `/daten/`, `/en/data/`, `/methode/`, `/ki-fragen/`, `/en/ask-ai/`,
  and the newest fiscal year's page return HTTP 200 and show one consistent
  release label (matching `--label` when given).
- `/daten/<label>/manifest.json` and `/daten/<label>/api/v1/budget.json` return
  HTTP 200 with the release label, along with the population and
  finance-statistics endpoints when provided or linked from `/daten/`.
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

`public/.htaccess` keeps `ErrorDocument 404 /404.html`. At build time,
`live-build.mjs` appends the following blocks, each wrapped in `<IfModule>`:

| Rule / Header | Purpose |
|---|---|
| `mod_rewrite` 301 | Redirects plain HTTP and non-canonical hosts to the HTTPS host configured in `astro.config.mjs`. |
| `AddDefaultCharset` / `AddCharset` | Announces UTF-8 for text files as well as `.csv`, `.json`, `.txt`, and `.yaml`. |
| `Strict-Transport-Security: max-age=31536000` | Enforces HTTPS for one year on this host without `includeSubDomains` or `preload`. |
| `X-Content-Type-Options: nosniff` | Prevents browsers from MIME-sniffing responses away from their declared type. |
| `Referrer-Policy: strict-origin-when-cross-origin` | Sends only the origin on cross-origin links while keeping full paths on same-origin navigation. |
| `Permissions-Policy` | Disables `camera`, `geolocation`, and `microphone` features the static portal never uses. |
| `Content-Security-Policy` | Restricts scripts to `'self'` plus the exact SHA-256 hashes of the build's final executable inline scripts (excluding JSON-LD data blocks), disables plugins (`object-src 'none'`), and forbids framing (`frame-ancestors 'none'`). |
| `Cache-Control` | Caches `/_astro/*` and immutable release folders (`/daten/<label>/…`, `/daten/bevoelkerung/<label>/…`, `/daten/finanzstatistik/<label>/…`) for one year (`public, max-age=31536000, immutable`); sets `no-cache` on HTML, XML, TXT, and root JSON/YAML files so deploys appear immediately. |
| `Access-Control-Allow-Origin: *` | Allows third-party browser apps to fetch open data files under `/daten/` and machine-readable files (`openapi.yaml`, `*.openapi.yaml`, `glossar.json`, `themen.json`, `llms.txt`, `haushalt-*.txt`, `en/budget-*.txt`), while excluding HTML pages. |
| `mod_deflate` | Compresses HTML, CSS, plain text, CSV, XML, JS, JSON, YAML, and SVG responses. |
