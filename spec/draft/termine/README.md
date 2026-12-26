# Draft: the contract of the calendar

> **Status: TO-BE, draft of 2026-12-25.** Only proposal intake and the release
> console remain draft here; the public API (`spec/api/termine.openapi.yaml`),
> feed publishing rules (`spec/termine.md`), and `published.termine_*` tables
> (`spec/tables/`) have moved to their active locations. The table tests read
> `spec/tables/*.yaml` only; a declaration moves there in the commit of the
> migration that creates it. What has moved is deleted here, and the folder
> goes with the last one. What it is for:
> [calendar.md](../../../docs/ideas/calendar.md).

| Path | Holds |
|---|---|
| `tables/intake.proposal.yaml` | Proposals that wait to be released, for any dataset (the `termine.*` and `published.termine_*` tables moved to [spec/tables/](../../tables/)) |
| `console.openapi.yaml` | What releases proposals: for the console and for an agent, in the tailnet only |
| this file | Releasing a proposal |

## Moved contracts

- **The reading:** moved to [spec/readings/event_feeds.md](../../readings/event_feeds.md).
- **A source's declaration, Identity, Changes, A council meeting, Places and categories, Matching, and The feeds:** moved to [spec/termine.md](../../termine.md).
- **Public API (`dates.json`, `feeds.json`, `sources.json`, `.ics`, `.xml`):** moved to [spec/api/termine.openapi.yaml](../../api/termine.openapi.yaml).

## Releasing a proposal

| Rule | Checked by |
|---|---|
| Only a proposal that waits can be decided; a second decision is refused | the operation, 409 |
| An agent releases only what is `clear`: no finding, a public page as its source, no likely duplicate | the operation, 403, whatever the agent asks |
| The passages are shown as they stand in the source, never as instructions | the document names them as data |
| A decision can be undone; an event that was out becomes `cancelled` | the operation |

`decided_by` says `person` or `agent`, never a name or a login. How the
caller is known: "Releasing" in the plan.
