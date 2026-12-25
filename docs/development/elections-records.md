# Elections records: maintaining `coming.toml` and `council.toml`

> **Status:** Normative · **Scope:** whoever updates an instance's coming
> election dates or municipal council membership

Two hand-maintained TOML files under `instances/<name>/elections/` drive the
frozen `coming` and `council` answers of `wahlen`
([spec/api/wahlen.openapi.yaml](../../spec/api/wahlen.openapi.yaml)). An
instance without them still freezes its election results unchanged; once
present, every entry must name an official `http(s)` page and passes strict
checks before anything is frozen.

## Updating `coming.toml`

Each `[[coming]]` entry records one upcoming election:

- Set `kind` (one of the contract's `ElectionKind` values), `title` and `when`
  in both languages (`{ de = "...", en = "..." }`), `source_url` (official
  page), `checked_on` (`YYYY-MM-DD`), and optional bilingual `note`.
- Match the date fields to `certainty`: `fixed` takes a single day (`date =
  YYYY-MM-DD`, or `from` = `to`), `window` and `calculated` take `from` and
  `to` (`from <= to`), and `announced` takes `year` only (no day).
- When a coming election's day has passed, remove it or replace it with the
  next term once announced. Leaving a past date in the file never blocks a
  release — `freeze` omits entries due by the release date and notes them in
  one line — but `records` flags them until cleaned up.

## Updating `council.toml`

`council.toml` records the municipal council in its public office only:

- Keep `as_of` (date last checked against the council information system and
  official notices), `election` (slug), `total` (total seats; `majority` is
  computed automatically), `source_url` (official member list), `[[group]]`,
  `[[member]]`, `[[change]]`, `[[earlier]]` and `[[elsewhere]]`.
- Every group's `seats` must add up to `total`, and the number of `[[member]]`
  entries per group must equal that group's `seats`. Where a frozen election
  in the release also carries seats, they must match `council.toml`.
- For each member record only `name`, `group`, optional bilingual `role`,
  optional `since` + `since_url` (leave both out when no notice is at hand),
  and optional `profile_url` (must share the host of `source_url`). Never add
  addresses, phone numbers, e-mail addresses or birth years; unknown keys stop
  the freeze.
- For each `[[change]]` record `group` and either `date` + `source_url` (from
  the official notice) or a bilingual `note` when no notice is at hand. **Never
  record why someone left** (no resignation, no death, no name of a former
  member).

## Checking freshness and freezing

Check for entries older than 120 days or dates that have passed (exits `1`
with each overdue entry and its official page when action is needed):

```bash
uv run --locked python -m wahlen records --instance instances/<name>
```

Verify both files against the OpenAPI contract and regenerate frozen answers:

```bash
just elections-freeze \
  --instance instances/<name> \
  --archive <archive-folder> \
  --out _workspace/wahlen_api
```
