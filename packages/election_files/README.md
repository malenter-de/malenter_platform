# election_files

Pure format readers for official German election files. Each reader parses one
source file into the neutral reading declared in
[`spec/readings/election_files.md`](../../spec/readings/election_files.md),
knowing neither a database, nor the core package, nor any municipality.

## Running it

`election_files` is a pure library with no standalone CLI so every election
file passes `malenter.intake` and `malenter.sandbox`. All supported formats are
declared once in `election_files.registry` (`FormatSpec`, `all_formats`,
`get_format`). Invoke it through `wahlen`:

```bash
uv run --locked python -m wahlen read <file> [--format <name>] --key <official-key> [--companion <field-names.xlsx>]
```

Supported input formats via `python -m wahlen read`:

- `.zip`: Bundeswahlleiterin polling-district archives (Bundestag and Europe).
- `.xls` / `.xlsx`: statistical-office district workbooks (headed with letter
  codes `A1`, `B2a`, `D1`, … or uncoded option columns after `D`, and
  SHA-256-registered historical headerless files), municipality-per-row
  municipal election tables with seat allocations, and grouped
  municipality-per-row county/municipal summary tables (dashes as `null`,
  text-formatted integers, optional SHA-256-pinned heading corrections).
- `.csv`: `wahlen-sh.de` coded-column CSV downloads, paired with their
  `--companion` field-name `.xlsx` workbook.

Additional local formats supported by `election_files.read_election_file`
(not yet reachable through `wahlen read` — `.js`, `.html`, and `.htm` require
`malenter.intake` support for those endings, `.pdf` is already admitted by
`malenter.intake` but lacks a dispatch branch in `wahlen/reader.py`, and
multi-municipality pages require an `--area-name` option in `wahlen read`;
those changes live outside `election_files` and are tracked separately):

- Local result pages and tables (dispatched strictly by content, never by
  filename, year or municipality; caller supplies `key`, recorded as
  `area_key_source = "supplied"`, plus `area_name` on multi-municipality pages):
  - PC-Wahl JavaScript data files (`var beznamen = new Array(...)`, etc.) and
    PC-Wahl embedded-HTML pages, parsed by a non-executing literal/array
    tokenizer.
  - Spreadsheet-exported HTML election result tables (stdlib `html.parser`
    only; hidden or non-allowlisted HTML/CSS content refused by rule name
    except the empty Excel spacer row; shares recomputed; column sums checked).
  - Position-based PDF election result tables (`pdfminer.six`; gridded and
    ungridded layouts; cells between or straddling columns refused; side
    summary boxes ignored as rows and noted; remarks preserved as notes).

Without `--key`, every municipality in the file is returned as JSON on stdout.
For whole-area or prefix-filtered reference totals, `election_files.total_federal_zip`,
`election_files.total_state_workbook`, and `election_files.total_wahlen_sh_csv`
stream the archive, workbook, or coded CSV once into an `AreaTotals` structure
(`area_totals_to_json` / `area_totals_from_json`) sharing one accumulator core
(`_totals_acc.py`), with per-contest, per-basis (`all`, `ballot_box`, `postal`)
turnout and option sums without holding every district row in memory, verifying
per-row option sums, `expected_totals`, and `all == ballot_box + postal`
independently before returning (and omitting `ballot_box`/`postal` when a state
file mixes or includes postal votes, or omitting all totals with
`sub_state_coverage_only` when a state-reader file covers only one county or
municipality).
Pass `--max-member-bytes` to cap decompressed ZIP/XLSX member size in memory
(defaults: 64 MiB for federal `.zip` archives, 128 MiB for `.xlsx` spreadsheets
and companions; member count capped at 1,000).

## Design rules

- **Columns by printed heading, never by position.** Unknown structural
  headings fail immediately with the heading name. Historical headerless files
  are accepted only by a declared SHA-256 layout verified against printed valid
  votes (a structural mismatch or non-option column stops the reading; isolated
  source-row misprints produce a `votes_sum_mismatch` note).
- **Coded columns resolved strictly by code.** Companion workbooks map codes
  (`D1`, `F1`, …) per constituency, county, or municipality; a code with votes
  (including `0`) and no name fails, an empty column is omitted with a note
  (`empty_option_column` when named, `unmapped_empty_code_column` when unnamed),
  and empty cells stay distinct from `0`. For independent cities
  (`kreisfreie Städte`) inside county CSV exports, pass the municipal companion
  file (`--companion`), since county companions list counties only.
- **Null is not zero; no sums are computed.** Missing fields stay `null`, empty
  vote cells are omitted rather than zeroed, printed seats (`women`, `men`) are
  never summed, and `postal_mode` follows strictly from the file's columns.
- **Mixed files stay honest.** County files that hold municipal elections in
  independent cities (`kreisfreie Städte`) set `unit.election_kind` per unit
  and leave `election.kind = null` whenever both kinds appear.
- **District numbers are not assumed unique.** Duplicate numbers (across
  `ballot_box` and `postal`, or repeated within the same kind) stay separate
  with their file line reference and emit a reading note.
- **Safe-intake ready.** Archive members and spreadsheets are read without
  extraction, network, environment variables, write access, formula execution,
  or `pickle`.

## Tests

```bash
just test packages/election_files
ELECTION_FILES_FEDERAL_ARCHIVE=~/datasets/BUNDESWAHLLEITERIN/WAHLBEZIRKE \
  ELECTION_FILES_STATISTIK_NORD_ARCHIVE=~/datasets/STATISTIK_NORD/WAHLEN_SH \
  ELECTION_FILES_GERDA_ARCHIVE=~/datasets/GERDA/WAHLDATEIEN_SH \
  ELECTION_FILES_WAHLEN_SH_ARCHIVE=~/datasets/WAHLEN_SH/WAHLBEZIRKE \
  ELECTION_FILES_KREIS_PLOEN_ARCHIVE=~/datasets/KREIS_PLOEN/LANDTAGSWAHL \
  ELECTION_FILES_KREIS_OH_ARCHIVE=~/datasets/KREIS_OH/WAHLEN \
  ELECTION_FILES_MALENTE_ARCHIVE=~/datasets/MALENTE_DE/WAHLEN \
  just test-system packages/election_files
```
