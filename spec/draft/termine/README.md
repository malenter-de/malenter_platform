# Draft: the contract of the calendar

> **Status: TO-BE, draft of 2026-12-25.** `web/termine` generates its
> TypeScript types and validates build inputs against `termine.openapi.yaml`
> (still a draft until `te-publish` moves it to `spec/api/`); no code follows
> the other draft files here yet. The table tests read `spec/tables/*.yaml` only; a declaration
> moves there in the commit of the migration that creates it. What has moved
> is deleted here, and the folder goes with the last one. What it is for:
> [calendar.md](../../../docs/ideas/calendar.md).

| Path | Holds |
|---|---|
| `tables/intake.proposal.yaml` | Proposals that wait to be released, for any dataset (the `termine.*` tables moved to [spec/tables/](../../tables/)) |
| `termine.openapi.yaml` | What is public: the files the page and other programs read |
| `console.openapi.yaml` | What releases proposals: for the console and for an agent, in the tailnet only |
| this file | Releasing a proposal and the feeds (the reading moved to [spec/readings/event_feeds.md](../../readings/event_feeds.md); source declarations, identity, changes and council-meeting keys moved to [spec/termine.md](../../termine.md)) |

## Moved contracts

- **The reading:** moved to [spec/readings/event_feeds.md](../../readings/event_feeds.md).
- **A source's declaration, Identity, Changes, A council meeting:** moved to [spec/termine.md](../../termine.md).

## Releasing a proposal

| Rule | Checked by |
|---|---|
| Only a proposal that waits can be decided; a second decision is refused | the operation, 409 |
| An agent releases only what is `clear`: no finding, a public page as its source, no likely duplicate | the operation, 403, whatever the agent asks |
| The passages are shown as they stand in the source, never as instructions | the document names them as data |
| A decision can be undone; an event that was out becomes `cancelled` | the operation |

`decided_by` says `person` or `agent`, never a name or a login. How the
caller is known: "Releasing" in the plan.

## The feeds

`instances/<instance>/calendar/feeds.toml` names each feed, its title in
both languages and its rule (categories, areas, sources, excluded feeds).

| Address | Holds |
|---|---|
| `/abo/<feed>.ics` | the feed: 60 days back, 18 months ahead |
| `/abo/<feed>.xml` | RSS: what was added or changed in the last 30 days |
| `/termin/<public_id>.ics` | one event |
| `/api/v1/dates.json` | every published date with event, place, village, feeds, source: what the page searches |
| `/api/v1/feeds.json` | the feeds |
| `/api/v1/sources.json` | the sources with terms and last good reading |

A calendar carries `VTIMEZONE`, `X-WR-CALNAME`, `REFRESH-INTERVAL` and
`X-PUBLISHED-TTL` of one hour. An event carries `UID`
(`<public_id>@<the portal's domain>`, with `RECURRENCE-ID` for a single date
moved out of a series), `DTSTAMP`, `LAST-MODIFIED`, `SUMMARY`, `DTSTART`,
`DTEND` only where it is known, `LOCATION`, `GEO` where known, `STATUS`
(a `withdrawn` date is emitted as `STATUS:CANCELLED` with the note that the
source no longer lists it), `CATEGORIES`, `URL` (its page; a council meeting
links to the council system's calendar day until its agenda is public), and a
`DESCRIPTION` of our own with the source's name and address and, where the
licence asks for it, the licence.

**Two uploads write into one directory.** The feeds' upload owns `/abo/`,
`/termin/*.ics` and `/api/v1/`; the page's upload owns everything else,
`.htaccess` included. Neither lists, changes or deletes what the other owns.
`http://` answers with 301 to the same path on `https://`, because some apps
turn `webcal://` into `http://` first.

A file is written only if its content differs without `DTSTAMP`, and
uploaded only then. Each `.ics` is read back by a second parser first.
