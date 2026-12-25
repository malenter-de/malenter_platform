# Draft: the contract of the elections portal

> **Status: TO-BE, draft of 2026-12-25.** No code follows it and no test
> reads it. The table tests read `spec/tables/*.yaml` only; a declaration
> moves there in the commit of the migration that creates it, the OpenAPI
> document to `spec/api/` with the first answer, this file to
> `spec/release/wahlen/` with the first release. What has moved is deleted
> here, and the folder goes with the last one. What it is for:
> [wahlen-portal.md](../../../docs/ideas/wahlen-portal.md).

| Path | Holds |
|---|---|
| `tables/core.*.yaml` | What the core gains: levels, relations, areas without a regional key. `core.area.yaml` is the whole table as it would be, not a difference |
| `tables/wahlen.*.yaml` | The internal schema |
| [`spec/api/wahlen.openapi.yaml`](../../api/wahlen.openapi.yaml) | The read API (moved out of draft) |
| this file | The reading a reader hands over, the checks, the files of a release |

## The reading

What `election_files` returns for one file. Every reader fills the same
form; it is plain data and can be written as JSON.

| Field | Meaning |
|---|---|
| `document` | SHA-256, file name, publisher's address |
| `election` | kind, date, round, as far as the file says so; the source's declaration fills the rest, and a contradiction is an error |
| `result_status` | `preliminary`, `final`, `corrected`, `unstated`, as the file prints it |
| `contests[]` | `kind`, `options[]` with position, printed name, short name, and the column it was read from |
| `units[]` | key and number as printed, name as printed, `kind`, `postal_mode`, the areas the file names above it, `turnout`, `votes` per option |
| `printed_totals[]` | the same form, for the rows the file prints as sums |
| `notes[]` | what the reader saw and could not place, with line or page |

- **A reader reads and adds up nothing.** Sums are for checking.
- **Null is not zero.** A field the file lacks is null; an option that did
  not stand in a unit is missing, not 0.
- **It knows no municipality:** it takes the key it is to look for, or
  returns everything.
- **It never runs what it reads.** Result pages with JavaScript are read as
  text.
- A scan has no reader. It is transcribed twice into a CSV with page and
  line; a reader compares the two and refuses a difference.

## Units and places

`unit.kind` and `unit.postal_mode` together say what a figure counts:

| `kind` | `postal_mode` | Means |
|---|---|---|
| `ballot_box` | `included` | a polling district with its postal votes |
| `ballot_box` | `separate` | a polling district, ballot box only; the postal votes are in units of kind `postal` |
| `postal` | null | a postal district; no one is entitled in it |
| `total` | `included` | the municipality, everything |
| `total` | `excluded` | the municipality without postal votes |

A place is made of units, per election, in the instance's `places.toml`:

```toml
[[place]]
slug = "timmdorf"
name = "Timmdorf"

[[place.units]]
elections = { from = 1983-03-06, to = 2009-09-27 }
numbers = ["8"]
evidence = "..."                 # why this unit is this place
comparable_with_next = true      # else `break_reason` is required

[[place.units]]
elections = { from = 2012-05-06 }
numbers = ["7"]
evidence = "..."

[[unresolved]]                   # units released without a place
election = "bundestagswahl-1990"
reason = { de = "...", en = "..." }
```

The loader refuses an election in which a unit belongs to no place or to
two and which is not listed as unresolved, and a gap between two periods that no `break_reason` explains.

## Checks

Each writes its result to `published.wahlen_check`; a red one stops the
release unless the instance names it with a reason.

| Check | Rule |
|---|---|
| `votes_equal_valid` | the options' votes add up to the valid votes, per unit and contest; where a voter has several votes, to the valid votes, not the ballots |
| `ballots_equal_voters` | valid and invalid ballots add up to the voters |
| `voters_within_entitled` | voters do not exceed the entitled, except in postal units |
| `units_equal_total` | units add up to the printed total |
| `second_source` | the second official source says the same |
| `places_complete` | every unit is in one place or pooled, or its election is listed as unresolved |
| `options_mapped` | every option names a party or says that it has none |
| `transcribed_twice` | both transcriptions agree |

## Files of a release

A folder per release, `releases/wahlen/<label>/`, laid out like the
[population's](../../release/bevoelkerung/README.md). `published.wahlen_*`
carries the columns of these files, with `release_id` in front and natural
keys in place of the internal ones.

| File | One row per |
|---|---|
| `elections.csv` | election, with coverage and status |
| `options.csv` | option of a contest, with its party |
| `units.csv` | unit of an election, with its place |
| `turnout.csv` | unit and contest |
| `votes.csv` | unit, contest and option |
| `seats.csv` | election and option |
| `places.csv` | place |
| `gaps.csv` | what is missing, with the reason and who was asked |
| `dates.csv` | coming election |
| `council.csv` | seat of today's council |
| `sources.csv` | file read: publisher, address, SHA-256, retrieved, licence, channel |
| `checks.csv` | check |
| `api/` | frozen answers |
| `datapackage.json`, `manifest.json`, `LICENSE.txt` | as for the other datasets; votes and turnout also as Parquet |
