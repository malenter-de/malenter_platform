# Binary `.xls` test fixture

`invented_headerless.xls` is a minimal, synthetic Excel 97–2003 BIFF8 (OLE2
Compound Binary File) workbook containing four invented polling-district rows
without a heading row:

- Independent city **Seestadt** (`01000001`, state prefix `990`, AGS `99001000`)
- Invented municipality **Neuburg am See** (`77042001`, `77042002`, AGS `99077042`)
- Twin-ending municipality **Altdorf-West** in another county (`78042001`, AGS `99078042`)

## How it was made

Generated deterministically with zero external writer libraries by
[`make_xls_fixture.py`](make_xls_fixture.py):

```bash
uv run python packages/election_files/tests/fixtures/make_xls_fixture.py
```

The script packs a 512-byte OLE2 header, a single FAT sector, a directory
sector pointing to a `Workbook` stream, and standard BIFF8 records (`BOF`,
`CODEPAGE`, `BOUNDSHEET`, `EOF`, worksheet `BOF`, `LABEL` `0x0204`, `NUMBER`
`0x0203`, `EOF`). No real election file or real municipality was used.
