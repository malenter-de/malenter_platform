# `termine`

Transactional calendar storage, comparison, unfolding, checks, place/category
assignment, cross-source matching, corrections and source-status reporting for
the `termine` PostgreSQL schema.

## Boundaries

- Starts strictly from validated JSON readings (`event_feeds.reading_from_json`).
  Never opens raw downloaded calendar files and never calls `read_file` or
  `read_bytes`.
- Knows no municipality, club or feed URL in code; all sources, places and
  categories live under `instances/<instance>/calendar/`.
- Depends only on `malenter` and `event_feeds`, never on another application
  package.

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
```
