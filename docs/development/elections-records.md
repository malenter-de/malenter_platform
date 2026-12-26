# Elections records: maintaining `coming.toml` and `council.toml`

> **Status:** Normative · **Scope:** whoever updates an instance's coming
> election dates or municipal council membership

Two optional TOML files under `instances/<name>/elections/` drive the frozen
`coming` and `council` answers ([spec/api/wahlen.openapi.yaml](../../spec/api/wahlen.openapi.yaml)).
Every link must be an absolute `http(s)` address; unknown keys stop the freeze.

## `coming.toml`

Each `[[coming]]` entry holds `kind`, bilingual `title` and `when` (`{ de, en }`),
official `source_url`, `checked_on` (`YYYY-MM-DD`), optional bilingual `note`,
and timing matching `certainty`: `fixed` (`date` or equal `from`/`to`),
`window` / `calculated` (`from` and `to`, `from <= to`), or `announced` (`year`
only). Entries due on or before the release date are omitted from `coming.json`
with a one-line notice on `stderr` and never block a release; remove or replace
them once the election has passed.

## `council.toml`

Keep `as_of`, `election`, `total` (groups' `seats` must sum to `total`;
`majority` is computed automatically), `source_url` (member list), optional
`election_notice_url`, `[[group]]`, `[[member]]`, `[[change]]`, `[[earlier]]`
and `[[elsewhere]]`. Member counts per group must equal each group's `seats`,
and where a frozen election carries seats they must match `council.toml`.

- **`[[member]]`:** public office only (`name`, `group`, optional bilingual
  `role`, optional paired `since` + `since_url`, optional `profile_url` on the
  same host as `source_url`). Omit `since`/`since_url` or `profile_url` where
  no notice or page exists; never add contact data or birth years.
- **`[[change]]`:** `group` plus either paired `date` + `source_url` or a
  bilingual `note` when no notice is at hand. **Never record why someone left**
  (no resignation, death, or former member's name).

## Checking freshness and freezing

List entries older than 120 days, dates in the future, or past election days
(exits `1` with each entry's page when action is needed):

```bash
uv run --locked python -m wahlen records --instance instances/<name>
```

Freeze derives the default release date from `sources.toml` retrieval dates,
not the wall clock; pass `--released-at` when freezing on a later day with
unchanged sources so due coming elections are dropped:

```bash
just elections-freeze --instance instances/<name> --archive <archive> \
  --out _workspace/wahlen_api --released-at 2027-05-01T00:00:00Z
```
