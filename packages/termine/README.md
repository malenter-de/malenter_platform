# `termine`

Transactional calendar storage, comparison, unfolding, checks, place/category
assignment, cross-source matching, per-source plain description texts (with
`-ND` licence checks), corrections, source-status reporting,
`published.termine_*` releases, OpenAPI-validated frozen answers, independently
verified `.ics`/RSS feeds and contract-scoped atomic uploads.

## Boundaries

- Starts strictly from validated JSON readings (`event_feeds.reading_from_json`).
  Never opens raw downloaded calendar files and never calls `read_file` or
  `read_bytes`.
- Knows no municipality, club or feed URL in code; all sources, places,
  categories and feeds live under `instances/<instance>/calendar/`.
- Depends only on `malenter` and `event_feeds`, never on another application
  package.
- Releases run under `malenter_release` via `malenter.release`; frozen answers
  (`malenter.freeze`) and feed publishing read exclusively from `published.*`
  under `malenter_api` rights and never touch `termine.*`.

## Commands

```bash
# Load a folder of reading JSON files (one transaction per reading), then match
python -m termine load --instance instances/<name> --readings <dir> [--no-match]
# most dates of one source are really gone, and a person has looked:
python -m termine load --instance instances/<name> --readings <dir> --source <id> --accept-missing

# Sync places/categories and match events across sources in one transaction
python -m termine match --instance instances/<name> [--dry-run] [--as-of <iso>]

# Show the status of all declared calendar sources, shown/joined events and unmatched places
python -m termine status --instance instances/<name> [--json]

# Release cleared sources (carrying [release]) into published.termine_* and dataset files
python -m termine release --instance instances/<name> --released-by <actor> [--out <dir>]

# Write OpenAPI-validated frozen JSON answers (api/v1/{dates,feeds,sources}.json)
python -m termine freeze --out <dir> [--release latest]

# Build, verify (.ics read-back) and atomically sync /abo/*, /termin/*.ics and /api/v1/*.json
python -m termine publish --out <dir> [--state <state.json>] [--release latest]

# Standalone fetch (no DB, no upload login) and sandboxed read
python -m termine fetch --instance instances/<name> --out <dir> --state <fetch-state.json>
python -m termine read --instance instances/<name> --fetched <dir> --out <readings-dir>

# Full locked round (fetch, read, load, match, release, publish, upload)
python -m termine round --instance instances/<name> --state-dir <dir> --originals-dir <dir> [--dry-run --out <dir>] [--first-upload] [--readings <dir>]
```
