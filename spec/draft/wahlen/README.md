# Draft: the contract of the elections portal

> **Status: partial draft (updated 2026-12-25).** The neutral reading
> ([`spec/readings/election_files.md`](../../readings/election_files.md),
> implemented by `packages/election_files`) and the read API
> ([`spec/api/wahlen.openapi.yaml`](../../api/wahlen.openapi.yaml),
> implemented by `packages/wahlen`) have moved out of draft; the table and
> release drafts below remain TO-BE for `wa-load` and `wa-release`. The table
> tests read `spec/tables/*.yaml` only; each remaining file moves out in the
> commit that implements it, and this folder goes with the last one. What it
> is for: [wahlen-portal.md](../../../docs/ideas/wahlen-portal.md).

| Path | Holds |
|---|---|
| `tables/core.*.yaml` | What the core gains: levels, relations, areas without a regional key. `core.area.yaml` is the whole table as it would be, not a difference |
| `tables/wahlen.*.yaml` | The internal schema |
| this file | Places, the checks, the files of a release (the neutral reading moved to [`spec/readings/election_files.md`](../../readings/election_files.md); the read API moved to [`spec/api/wahlen.openapi.yaml`](../../api/wahlen.openapi.yaml)) |

## Units and places

`unit.kind` and `unit.postal_mode` are defined in
[`spec/readings/election_files.md`](../../readings/election_files.md). A place
is made of units, per election, in the instance's `places.toml`:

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

# Optional single-election override (mutually exclusive with `elections`):
# [[place.units]]
# election = "bundestagswahl-2021"
# numbers = ["7", "8"]
# evidence = "..."
# comparable_with_next = false     # required unless numbers match periods; else `break_reason` is required
# break_reason = { de = "...", en = "..." }

[[unresolved]]                   # units released without a place
election = "bundestagswahl-1990"
reason = { de = "...", en = "..." }
```

The loader refuses an election in which a unit belongs to no place or to
two, a duplicate ballot-box number, a declared district number absent from the
file, an election not listed as unresolved, or a break or gap between periods
(or on a single-election override) that no `break_reason` explains.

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
