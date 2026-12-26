# Idea: the council's meetings, decisions and bylaws as data

> **Status: TO-BE, a first plan of 2026-12-25.** Nothing is built. The
> pages named here were opened that day; how many there are is being
> counted. What is proposed beyond [ARCHITECTURE.md](../../ARCHITECTURE.md)
> stands in "What Kyell decides" and holds only once he has.

## What it is for

A resident finds what the council decided on a subject, how clearly, what
it cost and what became of it. The data comes first; the page about it is
a later decision. It serves three parts at once: the budget (which
decision stands behind an amount), the elections (who sits there, in which
term), the calendar (what is on the next agenda).

## What there is

| Source | Holds | Form |
|---|---|---|
| Meeting, `to010?SILFDNR=<n>` | committee, date, place, agenda, the kind of each decision, notice and public minutes | HTML, PDF |
| Agenda item, `to020?TOLFDNR=<n>&SILFDNR=<n>` | **debate, decision and result of the vote as sections of their own,** the paper, attachments | HTML, PDF |
| Paper, `vo020?VOLFDNR=<n>` | number, subject, department, text, proposed decision, the committees it went through | HTML, PDF |
| Committee, `gr020?GRLFDNR=<n>` | members, function, group | HTML |
| Bylaws, `malente.de`, "Ortsrecht" | 61 in force and 42 repealed, by subject | PDF |

- **A meeting is named by its system and its number** (`SILFDNR`), never by
  the number alone: the district council runs the same software and counts
  from one as well. The calendar uses the same pair.
- The council's system is ALLRIS; its public pages carry stable numbers and
  open without a session. Meetings reach back to 2013 at least.
- Minutes are text, not scans: who was present, the wording of each
  decision, votes for, against and abstained.
- **Bylaws are PDFs, and 16 of the 98 archived ones are scans** without
  text, the bylaw on second homes of 2024 among them. They need OCR, and a
  figure read that way is checked against the page.
- **Votes are counted, not named.** Who voted how is not in the minutes,
  save where a member asked for it. No figure may suggest otherwise.
- What the system marks as not available is not public. It answers so with
  an ordinary page and no error code, so the reader looks for that page and
  notes a number without content. It asks again only for a meeting the
  calendar lists: an agenda is published some days ahead, and until then its
  number looks the same as one that stays closed.

## How it is read

One request at a time, seconds apart, under the neutral agent of every
source; it stops at the first refusal. **The system limits how much one
network may read:** on 2026-12-26 it refused after about a hundred pages in
27 minutes, with an ordinary page and code 200 that says "Zugriff temporär
gesperrt". So the whole archive cannot be collected page by page in good
order; the first full copy has to come from the municipality, as an export
or with a pace it agrees to. What a reader may do without that is small and
bounded: a few pages a day, only meetings the calendar lists, and nothing
more that day once the limit answers. Pages are parsed from the archive, never live, so
a changed parser needs no second visit.

**It will break.** The pages are made for people and change with the
vendor's next version. Each page kind has one reader with a check of its
own: a heading that is missing stops the run and changes nothing. OParl,
should it ever be served, replaces the readers and nothing behind them.

## The data

The tables follow OParl, because ARCHITECTURE.md promises to serve it, and
add what OParl lacks: votes, bylaws and links to the other parts.

```mermaid
erDiagram
  organization ||--o{ membership : has
  person ||--o{ membership : holds
  organization ||--o{ meeting : holds
  meeting ||--o{ agenda_item : lists
  paper ||--o{ agenda_item : "is treated in"
  agenda_item ||--o| decision : "ends in"
  decision ||--o| vote : "counted as"
  decision ||--o{ bylaw_version : enacts
  bylaw ||--o{ bylaw_version : "has versions"
  decision ||--o{ link : "points to"
  paper ||--o{ file : has
  meeting ||--o{ file : has
```

| Table | One row is | Beyond OParl |
|---|---|---|
| `organization`, `person`, `membership` | a committee or group; a member; a function from one day to another | the term, taken from the election |
| `meeting`, `agenda_item`, `paper`, `file` | as in OParl | the page each was read from, with SHA-256 |
| `decision`, `vote` | the wording and its kind; for, against, abstained, as printed | all of it |
| `bylaw`, `bylaw_version` | a bylaw; its state from one day to another, with the amendment that made it | all of it |
| `link` | a decision's tie to a product of the budget, an amount, a place, another decision | how it was found, and who confirmed it |

Three layers, never mixed: **what was served** (the archive), **what was
read** by rule, and **what was inferred** by a model. An inferred row
carries the passage it rests on and the model's name, and is published
only after a person has confirmed it.
For now only the first two are built ([ROADMAP.md](../../ROADMAP.md), "Without
a model for now").

## What can be learned from it

| Question | How | Holds up? |
|---|---|---|
| How often is a decision unanimous, by committee and term? | counted from `vote` | yes, as far as votes are printed; the share without a count stands beside it |
| How long from the first paper to the decision? | dates | yes |
| Which subjects take the council's time? | the department and committee each paper names; finer subjects by a written list of words, by a model only as an extra | the first yes; the finer ones with their error rate stated |
| Which decision stands behind this amount in the budget? | product number or amount in the paper, then a person | yes, for those found; most will name none |
| What does this bylaw say today, and since when? | versions chained by the amendments | yes, once each chain is checked |
| How did fees and tax rates move, and who decided it? | bylaw, decision and budget together | yes, the best first use |
| Does a result at the polls change what is decided? | terms side by side | description only: four or five terms prove no cause |
| How did one member vote? | | no: not recorded |

## Persons

Members appear by name with their office, as in
[wahlen-portal.md](wahlen-portal.md). Address, telephone and mail are not
even read into a table; the member's page in the council's information
system is linked instead. The minutes also name residents who
asked a question, applicants, guests and staff. Those names stay in the
archive: no table, no search and no text on a page carries them. A page
quotes the decision and links to the official minutes; it does not
republish them.

## Order of work

| Step | Done when |
|---|---|
| 1. Count | every public meeting is listed, with the number of papers and files and their size |
| 2. Archive | meetings, items, papers and files are one dataset of the catalogue, verified; the bylaws are another. **Waits for the municipality** ("How it is read") |
| 3. Read | the readers turn the archive into `organization` to `vote`; attendance, seats and vote totals agree with a sample read by hand |
| 4. First use | tax rates and fees: bylaw, decision and budget line on one timeline |
| 5. Infer, if wanted | subjects and links proposed by rules, or by a model as an extra, measured against a sample a person has labelled |

It waits for `core-areas`, `core-datasets` and `core-release`
([ROADMAP.md](../../ROADMAP.md), "The elections portal"), which every new
dataset needs.

## What Kyell decides

| | Question | Proposal | Because |
|---|---|---|---|
| 1 | How far does the archive go? | Everything public, once | files disappear, and a second visit costs more than space |
| 2 | Which analysis first? | Tax rates and fees | the figures are few, checkable and concern everyone |
| 3 | A portal of its own? | Later; first the links from budget and elections | the data has to prove itself |
| 4 | Decisions of the district council too? | Not yet | the same system, so the readers will fit |
