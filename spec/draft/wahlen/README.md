# Draft: the remaining contract of the elections portal

> **Status: partial draft (updated 2026-12-26).** Moved out of draft and built:
> the neutral reading
> ([`spec/readings/election_files.md`](../../readings/election_files.md)), the
> read API ([`spec/api/wahlen.openapi.yaml`](../../api/wahlen.openapi.yaml)),
> and the internal election-result tables (`spec/tables/wahlen.*.yaml` for
> `election`, `party`, `load`, `note`, `contest`, `option`, `unit`, `turnout`,
> `vote`, `seat`, `place`, `place_unit` and `check`). Remaining TO-BE below:
> the three records tables (`coming`, `council_seat`, `gap`) and the release
> files for `wa-release`. The table tests read `spec/tables/*.yaml` only; each
> remaining file moves out in the commit that implements it, and this folder
> goes with the last one. What it is for:
> [wahlen-portal.md](../../../docs/ideas/wahlen-portal.md).

| Path | Holds |
|---|---|
| `tables/wahlen.coming.yaml`, `tables/wahlen.council_seat.yaml`, `tables/wahlen.gap.yaml` | Remaining internal tables (coming elections, council seats, gaps) |
| this file | The files of a release (`wa-release`) |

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
