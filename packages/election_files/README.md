# election_files

Pure format readers for official German election files. Each reader parses one
source file into the neutral reading declared in
[`spec/readings/election_files.md`](../../spec/readings/election_files.md),
knowing neither a database, nor the core package, nor any municipality.

## Running it

```bash
uv run election-files read <file> --key <official-key> [--companion <field-names.xlsx>]
```

Supported input formats:

- `.zip`: Bundeswahlleiterin polling-district archives (Bundestag and Europe).
- `.xls` / `.xlsx`: statistical-office district workbooks (headed with letter
  codes `A1`, `B2a`, `D1`, … or SHA-256-registered historical headerless files)
  and municipality-per-row municipal election tables with seat allocations.
- `.csv`: `wahlen-sh.de` coded-column CSV downloads, paired with their
  `--companion` field-name `.xlsx` workbook.

Without `--key`, every municipality in the file is returned as JSON on stdout.
Pass `--max-member-bytes` to cap decompressed ZIP member size in memory.

## Design rules

- **Columns by printed heading, never by position.** Unknown structural
  headings fail immediately with the heading name. Historical headerless files
  are accepted only by a declared SHA-256 layout verified against every row's
  printed valid votes.
- **Coded columns resolved strictly by code.** Companion workbooks map codes
  (`D1`, `F1`, …) per constituency, county, or municipality; a code with votes
  and no name fails, an empty unnamed code is omitted with a note, and empty
  cells stay distinct from `0`.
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
  ELECTION_FILES_WAHLEN_SH_ARCHIVE=~/datasets/WAHLEN_SH/WAHLBEZIRKE \
  just test-system packages/election_files
```
