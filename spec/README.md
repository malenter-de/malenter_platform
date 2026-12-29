# Specifications

What two parts of the platform agree on, written once and checked on
both sides. Why it is built this way:
[ARCHITECTURE.md](../ARCHITECTURE.md), "Release".

| Path | Holds | Who must follow it |
|---|---|---|
| `tables/<schema>.<table>.yaml` | One declaration per database table: every column with type, description, unit, allowed codes and what it refers to | The migrations (a test compares the migrated database with the declarations), later the OpenAPI document, the Parquet field metadata and the data dictionary |
| `api/<application>.openapi.yaml` | The read API of an application: every address, parameter and answer. Written before the code; operations marked `x-frozen` are also written out as files by a release | The API (a test compares the document its code produces with this one) and every client: the portal's types are generated from it |
| `release/<dataset>/` | The files a release of a dataset writes, and their layout | The release that writes them and everyone who reads them |
| `readings/<name>.md` | The neutral reading a format reader returns and writes as JSON (`budget_reading.md` for the core budget/statement format, `election_files.md`, `event_feeds.md`) | Every reader package (`packages/budget_pdf`, `packages/election_files`, `packages/event_feeds`, ...) and every loader that consumes it |
| `termine.md` | Calendar source declarations, event identity, change rules and council-meeting keys | `packages/termine`, instance source declarations under `instances/<instance>/calendar/sources/`, and downstream calendar packages |
| `login/` | Signing in: how an application is declared, what the login service tells it about a person, and what it must do with that | `packages/login_service` and every application that takes contributions |
| `dataset.schema.json` | The `dataset.toml` manifest beside each application package's modules: id, order, commands, repeat recipes, source requirements, comparison files and test-archive declarations | Every application package registering a `malenter.datasets` entry point and the core pipeline (`packages/malenter`) |
| `draft/<dataset>/` | A contract before its first code: proposed tables, API and release | Nobody yet; each part moves to its place above in the commit that builds it |

## A table declaration

```yaml
table: haushalt.amount          # schema.table
description: One sentence saying what a row is.
primary_key: [line_id, column_no]
unique: [[a, b]]                # optional, further unique keys
columns:
  - name: amount_eur
    type: bigint                # a Postgres type
    nullable: false             # default false
    description: What the value means, for a reader of the data.
    unit: EUR                   # optional
    codes: [result, plan]       # optional, the allowed values
    references: haushalt.line.id  # optional
```

A column that is written by the database itself says so in its
description (`serial`, `default now()`).
