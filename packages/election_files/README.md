# election_files

Pure format readers for official German election files. Each reader parses one
source file into the neutral reading declared in
[`spec/readings/election_files.md`](../../spec/readings/election_files.md),
knowing neither a database, nor the core package, nor any municipality.

## Running it

```bash
uv run election-files read <archive.zip> --key <official-key>
```

Without `--key`, every municipality in the file is returned as JSON on stdout.
Pass `--max-member-bytes` to cap decompressed ZIP member size in memory.

## Design rules

- **Columns by printed heading, never by position.** Unknown structural
  headings fail immediately with the heading name.
- **Null is not zero; no sums are computed.** Missing fields stay `null`, empty
  vote cells are omitted rather than zeroed, and nothing is aggregated.
- **District numbers are not assumed unique.** Duplicate numbers (across
  `ballot_box` and `postal`, or repeated within the same kind) stay separate
  with their file line reference and emit a reading note.
- **Safe-intake ready.** Archive members are read strictly in memory by name up
  to a caller-supplied byte limit without extraction, network, environment
  variables, write access, or `pickle`.

## Tests

```bash
just test packages/election_files
ELECTION_FILES_FEDERAL_ARCHIVE=~/datasets/BUNDESWAHLLEITERIN/WAHLBEZIRKE \
  just test-system packages/election_files
```
