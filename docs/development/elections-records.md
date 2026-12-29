# Elections records: maintaining `coming.toml`, `council.toml` and `votes.toml`

> **Status:** Normative · **Scope:** whoever updates an instance's coming
> election dates, municipal council membership, or direct votes records

Three optional TOML files under `instances/<name>/elections/` drive the frozen
`coming`, `council` and `direct-votes` answers
([spec/api/wahlen.openapi.yaml](../../spec/api/wahlen.openapi.yaml)).
Every link must be an absolute `http(s)` address; unknown keys stop the freeze.
An instance without a file freezes without that answer.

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
`election_notice_url`, `[[group]]`, optional `[[election_group]]`, `[[member]]`,
`[[change]]`, `[[earlier]]` and `[[elsewhere]]`. Member counts per group must
equal each group's `seats` in `[[group]]`, and where a frozen election carries
seats in its own result file they must match `council.toml`.

- **`[[group]]` and `[[election_group]]`:** `[[group]]` holds today's seat
  distribution as of `as_of`. Where an omitted `party` key matches a party or
  local voter group in the registry (`municipal_council`), it is resolved
  automatically; residual sum labels such as `"Wählergruppen"` stay without a
  `party` key. When the municipal election's own result file carries no seat
  table, `council.toml` supplies `ElectionDetail.seats` (citing
  `election_notice_url` when set, otherwise `source_url`) and the matching rows
  of `seats.csv` (`[[earlier]]` entries do the same for earlier municipal
  elections). Whenever `[[change]]` is non-empty, `[[election_group]]` is
  required so election-day seats never come from a `[[group]]` table that may
  have changed since the election; loading stops with a message naming
  `election_group` if it is missing. Without any `[[change]]`, `[[group]]`
  counts as the unchanged election-day distribution. Every group written into
  `seats.csv` must match an active ballot option by `party` key or printed name
  (otherwise release stops and names the unmatched group).
- **`[[member]]`:** public office only (`name`, `group`, optional bilingual
  `role`, optional paired `since` + `since_url`, optional `profile_url` on the
  same host as `source_url`). Omit `since`/`since_url` or `profile_url` where
  no notice or page exists; never add contact data or birth years.
- **`[[change]]`:** `group` plus either paired `date` + `source_url` or a
  bilingual `note` when no notice is at hand. **Never record why someone left**
  (no resignation, death, or former member's name).

## `votes.toml`

Holds municipal and state referendums (`[[vote]]`), inadmissible petitions with
an official source (`[[petition]]`), and how referendums come about
(`[[rule]]`). All dates in `votes.toml` must lie on or before today; future
dates stop the freeze.

- **`[[vote]]`:** `kind` (`municipal_referendum` or `state_referendum`), `date`
  (unique together with `kind`), bilingual `title` and `question_note` (one
  sentence), `scope` (`municipality` for `municipal_referendum`, `state` for
  `state_referendum`), `outcome` (`accepted`, `rejected`, `quorum_missed`,
  `unknown`), optional bilingual `note`, `checked_on`, and paired `source_url`
  + bilingual `source_title`. A vote without an official source omits
  `source_url`/`source_title` and `[[vote.result]]`, must have
  `outcome = "unknown"` with a bilingual `note`, and must have a matching entry
  of the same `kind` and `date` in `gaps.toml` (referendum gaps stay in
  `gaps.toml` and are not repeated in `direct-votes.json`).
- **`[[vote.option]]`:** bilingual `name` and `text`, declared once per vote in
  ballot order; a vote with `[[vote.result]]` must declare at least two options.
- **`[[vote.result]]`:** one per counted area: bilingual `area_name`,
  `area_level` (`municipality`, `county`, `state`), optional printed integer
  counts (`entitled`, `voters`, `invalid`, `valid`, and `votes` in the order of
  `[[vote.option]]`), and its own `source_url`, bilingual `source_title` and
  `source_ref` (page or table). Never write shares by hand: `turnout_percent`,
  `share_percent` and `of_entitled_percent` are computed during freeze (null
  where a count is missing, never zero). County or state figures are never
  treated as municipality figures. Every pair of counts that is present
  (`votes`, `valid`, `invalid`, `voters`, `entitled`) is checked for
  consistency, and vote counts for non-existent options stop the freeze.
- **`[[petition]]`:** a petition held inadmissible with an official source:
  `date` or `year` (or matching pair), bilingual `title` and `note`,
  `source_url`, bilingual `source_title`, and optional `checked_on`. Omit
  petitions that lack an official source.
- **`[[rule]]`:** `level` (`municipality` or `state`), bilingual `title`,
  bilingual `steps` (non-empty list of `{ de, en }` sentences, kept in file
  order), `source_url`, bilingual `source_title`, `as_of` (the date the source
  itself gives), and `checked_on`.

## Checking freshness and freezing

List entries in `coming.toml`, `council.toml` or `votes.toml` whose
`checked_on` (or council `as_of`) is older than 120 days, any date in the
future, or past coming election days (exits `1` with each entry's page when
action is needed):

```bash
uv run --locked python -m wahlen records --instance instances/<name>
```

Freeze derives the default release date from `sources.toml` retrieval dates,
not the wall clock; pass `--released-at` when freezing on a later day with
unchanged sources so due coming elections are dropped:

```bash
just elections-freeze --instance instances/<name> \
  --archive bundeswahlleiterin=<archive> \
  --archive statistik_nord=<archive> \
  --archive wahlen_sh=<archive> \
  --out _workspace/wahlen_api --released-at 2027-05-01T00:00:00Z
```

Instances whose `sources.toml` declares no `archive = "<name>"` pass a single
unnamed `--archive <folder>` instead.
