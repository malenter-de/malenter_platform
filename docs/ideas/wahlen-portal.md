# Idea: the elections portal at wahlen.malenter.de

> **Status: PARTIALLY BUILT (updated 2026-12-29).** Built are the federal,
> state, county and local readers (`packages/election_files`, against
> [`spec/readings/election_files.md`](../../spec/readings/election_files.md)),
> the internal `wahlen` database, places, checks, answers, release and freeze
> (`packages/wahlen`, against
> [`spec/api/wahlen.openapi.yaml`](../../spec/api/wahlen.openapi.yaml)),
> 31 official elections for Malente (Bundestag back to 1980 with Germany
> comparisons and eight villages from 1983 except 1990 unresolved; European,
> state, county, municipal and mayoral elections from 2005/2008/2009 onward),
> the independent recount (`wa-proof`), and `web/wahlen` with Start (next
> election, places, latest election, turnout and council), All elections, One
> election (with calm ranked bars, single-election gains and losses, places
> dot strip above the places table, reader-facing notes, summed valid-vote
> markings, and year-linked history navigation), Places (`/orte/`), One place
> (`/ort/<key>/`, with the places dot strip for the latest election
> pre-selected to that place), Over the years (`/verlauf/<kind>/` and per-year
> addresses `/verlauf/<kind>/<year>/`, with interactive line charts,
> election-to-election gains and losses, and a folded changes table), Turnout
> (`/wahlbeteiligung/`, with year selection on the line charts), Municipal
> council, Coming elections with the `.ics` calendar, Direct votes
> (`/abstimmungen/`), Data (`/daten/`), Method (`/methode/`), Glossary
> (`/glossar/`), `/llms.txt`, `/en/llms.txt`, and `/openapi.yaml`. Still to
> come: shared web package extraction (`web-shared`), mirrored copies
> (`wa-history-mirrors`) and printed reports back to 1972
> (`wa-history-reports`). What is decided already stands in
> [ARCHITECTURE.md](../../ARCHITECTURE.md); the nine questions below are
> answered. The sources and how far they reach:
> [elections-2026-12.md](../research/elections-2026-12.md). The order of
> work: [ROADMAP.md](../../ROADMAP.md), "The elections portal". The release
> contract: [spec/release/wahlen/README.md](../../spec/release/wahlen/README.md).

## What it is for

A resident sees in a minute how Malente voted, how many went, what comes
next and who sits in the council; and can follow any figure over decades,
down to their own village and to the official file it was read from.

It holds **official results only.** No forecast, no exit poll, no comment.

## The questions first asked, answered

| Question | Answer |
|---|---|
| In the budget page or on its own? | **On its own, at `wahlen.malenter.de`,** linked from `malenter.de`. Decided in the architecture already, and right: another subject, another rhythm, other rules of neutrality; each part can go without touching the other. What both need (header, footer, tokens, charts) becomes a shared package, so they look like one house |
| The same stack? | **Yes.** Python reader and loader, Postgres, a release that writes frozen answers, a static Astro site. Results change a few times a year; nothing here needs a server |
| Readers apart? | **Yes, further than for the budget:** a package of its own that turns files into one neutral form and knows neither the database nor a municipality |
| Other municipalities? | **By configuration.** The files of the Bundeswahlleiterin cover the whole country, those of the statistical office the whole state. A second municipality is its key, its places, its local voter groups and its dates; only its own tables and its county's pages may need a reader more |
| Are there direct votes here? | **A few:** one Bürgerentscheid (2014) and two state referendums (1997, 1998). They get a page that also says what is missing |
| How far back? | **Per polling district to 1983 for the Bundestag, to 2005 for the Landtag, to 2008 for the Kreistag, to 2009 for Europe; for the municipality as a whole to 1972.** The municipal election is the thin part: votes for 2008, 2018 and 2023 only, for the others at most seats |
| Voter transitions? | **Gains and losses yes, exactly. Transitions between parties no,** not for Malente: sixteen districts cannot carry an estimate ("Voter transitions" below) |

## Rules of the presentation

The budget portal's rules hold here too where they fit
([haushalt-portal.md](haushalt-portal.md)): simple on top and complete
below, one address per content, words before colour, every number with its
source, terms explained in place, light and dark, German and English,
usable without script and at 320 px. What elections add:

1. **A share never stands without its votes.** "30,7 % · 2.243 Stimmen". In
   a village one household is a percentage point. Zero means none: where a
   printed share rounds to `0.0` while votes are above zero, the page displays
   `< 0,1 %` (`< 0.1 %`); the CSV keeps the raw figure from the answer.
2. **One line, one kind of election.** A Bundestag result is never joined
   to a municipal one by a line. Turnout of all kinds may share a picture,
   one line per kind.
3. **Every figure says what was counted.** At the ballot box, by post, or
   both. Where postal votes are pooled, a village shows its ballot-box
   result, says so, and is compared with the municipality's ballot-box
   result, never with its total. **Why:** in 2025 one party had 20.9 % at
   Malente's ballot boxes and 10.5 % by post; a village set against the
   total would show a difference that is none.
4. **Turnout per village only where it exists.** Where postal votes are
   pooled the page gives the two figures there are: how many voted at the
   ballot box, and how many had a postal ballot. The municipality's share
   of postal votes stands below every village's line. **Why:** it rose from
   11 % (1983) to 32 % (2021) and 27 % (2025), so the ballot-box line also
   moves because other people go there, not only because they vote
   otherwise.
5. **A break is drawn, not smoothed.** New borders, another way of counting,
   a missing election: the line stops, a mark says why.
6. **A gap has a name.** "1978 bis 1994: nur Sitze, keine Stimmen. Angefragt
   bei der Gemeinde." Never an empty chart.
7. **Neutral by construction.** Order by votes in that election, the same
   for everyone; small parties fold into "Übrige" by one rule and open with
   one tap; no page about a single party; no adjective on a result; no
   colour that means good or bad on gains and losses.
8. **The name on the ballot stays.** A party renamed since keeps the name
   it stood under; the line over the years is joined by an identity that is
   written down and can be read.
9. **Persons only in their public office.** Candidates and elected members
   as the official notice names them; nothing about where they live.
10. **It must not look official.** The same notice as on the budget portal,
    and at every result the link to the authority that published it. Pages with
    up to two sources keep them open; pages with more than two fold them into
    one closed `<details>` naming count and publishers (open in print).
11. **On election night it points elsewhere.** The page links to the live
    results of the returning officers; its own figures come with the final
    result. A preliminary one may be shown before, marked at the figure.
12. **Comparisons with a larger area keep the same basis and combine CDU/CSU
    in the reference only.** Where a larger area held the same ballot
    (Germany in federal and European elections), a municipality total (`all`)
    is compared with the country's total (`all`), whereas a place whose
    postal votes are pooled (`ballot_box`) is compared only with the
    country's ballot-box districts (`ballot_box`), never with the country's
    total — in the 2025 Bundestag election, for example, AfD took 20.8 % of
    all valid second votes nationwide but 25.3 % at the ballot box, so
    mixing bases would fabricate a gap. Because CDU and CSU never stand in
    the same federal state (2025 nationwide: CDU alone 22.6 %, CDU/CSU
    together 28.5 %), voters outside Bavaria can vote for CDU only; the
    national reference therefore sums CDU and CSU once as `CDU/CSU` while
    leaving the municipality's own result untouched as `CDU`. One limit of
    the nationwide ballot-box reference is that ballot-box district rows
    (`Bezirksart` 0, 6 and 8) include voters who voted in person with a
    polling card (*Wähler mit Wahlschein*, `B1`): across the eleven archived
    elections, that share stayed between 0.12 % and 0.53 % of ballot-box
    voters — Bundestag 2002: 52,478 of 39,816,999 (0.13 %); 2005: 47,174 of
    39,074,779 (0.12 %); 2009: 46,242 of 34,584,169 (0.13 %); 2013: 59,953
    of 33,551,248 (0.18 %); 2017: 78,874 of 33,545,873 (0.24 %); 2021:
    130,321 of 24,632,301 (0.53 %); 2025: 167,125 of 31,430,857 (0.53 %);
    European election 2009: 38,881 of 21,970,475 (0.18 %); 2014: 49,475 of
    22,302,379 (0.22 %); 2019: 70,345 of 27,083,229 (0.26 %); 2024: 125,122
    of 24,980,417 (0.50 %).

## The views

| View | Address (German) | Answers |
|---|---|---|
| Start | `/` | What comes next, what came last, how did my village vote, who sits in the council |
| All elections | `/wahlen/` | Every election by year and kind, how fine it is, what is missing |
| One election | `/wahl/bundestagswahl-2025/` | The result, the change, turnout, the places, the seats, the source |
| Places | `/orte/` | The places, and what each consists of |
| One place | `/ort/timmdorf/` | The same place over all elections |
| Over the years | `/verlauf/bundestagswahl/` | One kind of election across decades |
| Turnout | `/wahlbeteiligung/` | Every kind of election side by side |
| Council | `/gemeindevertretung/` | Seats today, changes since the election, earlier councils; official pages for Kreis, Land, Bund and Europe |
| Direct votes | `/abstimmungen/` | Bürgerentscheid and Volksentscheid, and how one comes about |
| Dates | `/termine/` | Coming elections, as a list and as a calendar to subscribe to |
| Data | `/daten/` | Files, interface, licence, version |
| Method, glossary | `/methode/`, `/glossar/` | How places are formed, what postal votes do to a figure |

Everything exists in English under `/en/`. Three entries in the header:
Wahlen, Orte, Gemeindevertretung; the rest stands in the footer in the same
three groups as on the budget portal.

### Start

```text
┌──────────────────────────────────────────────────────────────┐
│ Malenter · Wahlen          Wahlen  Orte  Gemeindevertretung  │
├──────────────────────────────────────────────────────────────┤
│ Wie hat Malente gewählt?                                     │
│                                                              │
│ ┌ Nächste Wahl ─────────────┐ ┌ Wie hat dein Ort gewählt? ─┐ │
│ │ Landtagswahl              │ │ [ Timmdorf              ▾] │ │
│ │ Sonntag, 18. April 2027   │ │ Nüchel · Benz · Malkwitz … │ │
│ │ In den Kalender · Termine │ │                            │ │
│ └───────────────────────────┘ └────────────────────────────┘ │
│                                                              │
│ Zuletzt: Bundestagswahl, 23. Februar 2025                    │
│ CDU    ████████████████████████  30,7 %  2.243               │
│ AfD    ██████████████            18,1 %  1.318               │
│ SPD    █████████████             17,4 %  1.272               │
│ GRÜNE  ██████████                13,7 %    999               │
│ Übrige ████████████████          20,1 %  1.467   aufklappen  │
│ 81,7 % haben gewählt: 7.341 von 8.990                        │
│ Ganzes Ergebnis ›                                            │
│                                                              │
│ Wahlbeteiligung seit 1983      Gemeindevertretung            │
│ [eine Linie je Wahlart]        [25 Sitze nach Fraktion]      │
└──────────────────────────────────────────────────────────────┘
```

On a phone the order is: next election, my place, last result, turnout,
council. The place chosen is kept in the address, not in a cookie.

### One election

```text
 Bundestagswahl 2025                           ‹ 2021   alle ›
 So hat Malente gewählt                     Endgültiges Ergebnis
 [ Zweitstimme | Erststimme ]
 ──────────────────────────────────────────────────────────────
 Balken je Partei: Anteil · Stimmen · Veränderung zu 2021
 Übrige: aufklappen, dann jede einzelne
 ──────────────────────────────────────────────────────────────
 Gewählt haben 81,7 %   davon per Brief 27,3 %   ungültig 0,6 %
 ──────────────────────────────────────────────────────────────
 In den Orten                              an der Urne gezählt
 Ort            CDU    AfD    SPD    GRÜNE   Urne   Wahlschein
 Gemeinde, Urne 28,8   20,9   17,5   11,9    59,3 %   23,7 %
 Nüchel         …
 Bad Malente …  …                       › Wahlbezirke 9 bis 16
 Briefwahl      35,9   10,5   17,3   18,4
 ──────────────────────────────────────────────────────────────
 Wie wird gezählt?  ·  Quelle: Bundeswahlleiterin  ·  CSV
```

- **Bars, not a ring.** A ring cannot be compared across fifteen parties and
  suggests a majority that seats, not votes, decide.
- The table of places is a table on every screen; on a phone one party is
  chosen and every place gets one row.
- A municipal election adds the seats, and says that voters of a ward elect
  persons whose votes count for their list.

### One place

```text
 Timmdorf                                      Ort wechseln ▾
 392 Wahlberechtigte (2025) · Wahlbezirk 7
 [ Bundestag | Landtag | Europa | Kreistag | Gemeinde ]
 ──────────────────────────────────────────────────────────────
 Linien je Partei 1983 … 2025, am Ende beschriftet
   ¦ 1990: keine Angabe, Zuordnung ungeklärt
 Timmdorf neben der ganzen Gemeinde (beides an der Urne)
 ──────────────────────────────────────────────────────────────
 Jede Wahl als Zeile: Jahr · Gewählt · stärkste drei · öffnen ›
 Woraus dieser Ort besteht, Jahr für Jahr · Belege
```

Malente has **nine places**: Nüchel, Benz, Malkwitz und Söhren, Krummsee,
Sieversdorf, Neukirchen, Timmdorf, Kreuzfeld, and Bad
Malente-Gremsmühlen with Neversfelde as one. The single districts of the
last open below it and are compared from 2012 on only. The villages' lines
reach back to 1983 for the Bundestag, on the evidence of order and size;
the page says so, and leaves 1990 open, when the districts were numbered
in another order ([the evidence](../research/elections-2026-12.md)).

### Council

Twenty-five seats as a half circle of labelled groups with its table,
the majority marked at thirteen; below it what changed since the election,
each change with its official notice. Then four cards that lead to the
official pages of Kreistag, Landtag, Bundestag and European Parliament.
Nothing is copied from those.

The table names every member with group, functions and term. Address,
telephone and mail are not shown; each name links to the member's page in
the council's information system ("Kontakt im Ratsinformationssystem").

## How it looks

- The same design as the budget portal: `arbo_design` tokens, the same
  header, footer, type and spacing, from one shared package. An accent of
  its own tells the two apart.
- **Party colours** follow convention, adjusted per theme until every mark
  reaches 3:1 against the ground. Colour never carries the meaning alone:
  each bar and each line bears its name. Local voter groups get a neutral
  colour from the instance's configuration, never one that resembles a
  party.
- **The pictures the portal uses:**
  - **Ranked bars** — one election's shares and votes per party (without a
    frame around the empty track, share as the largest figure, fitting all
    unfolded parties on one 390 px screen), small parties folded into
    "Übrige".
  - **Gains and losses of one election** — horizontal diverging bars from a
    middle zero line right below the result on One election, losses to the
    left and gains to the right in result order, each showing percentage
    points and votes; uncompared options stay unplotted with their word and
    full official reason below, folded options open under "Übrige", and an
    election without any comparison prints one sentence with the official
    reason.
  - **Places dot strip ("How differently the places voted")** — above the
    table of places on One election and for the latest election across all
    kinds on One place (with that place chosen, plus an expandable table of
    all places for no-script and print completeness): one row per party, one
    dot per place (stacked vertically without a slot cap where values coincide
    so every dot stays countable), and a stroke for the whole municipality on
    the same counting basis as the places; choosing a place from the list or
    by tapping its dot rings its dots and shows its values in every row.
  - **Lines over elections** — shares or votes across the years on Over the
    years and One place, and turnout and postal-ballot share by election kind
    on Turnout; choosing a year highlights it on the lines and shows that
    election's figures beside the chart (below on a phone), and choosing a
    party fades the others. Lines are drawn solid with distinct marker shapes;
    dashes stay only for the municipality reference line beside a place.
  - **Gains and losses from election to election** — one small diverging-bar
    field per party below the lines on Over the years and One place, all
    fields on one shared symmetric scale, switchable between percentage points
    and votes, with uncompared elections kept as labelled slots and their
    official reason stated below.
  - **The table of places** — every place side by side for one election (on a
    phone, one chosen party across all places).
  - **The half circle of seats** — the municipal council's seat distribution by
    group, with the majority marked.
  - **Direct-vote bars** — the yes/no shares and vote counts for a referendum
    or recall vote on Direct votes, with the quorum shown beside the result.
  - **Compact turnout line preview** — the small, plain turnout overview on
    the start page without controls; it links to Turnout for the full table
    and CSV.
  Over the years, One place and Turnout have a table and a CSV beside their
  pictures (the first two also for election-to-election changes); the direct
  votes print every figure in the bars themselves.
- **Choosing a year by tap or pointer:** a tap or pointer chooses the nearest
  election across the whole plot height. Targets are at least 24 px wide
  wherever neighbours stand 24 px or more apart (including histories of up to
  eight elections at 320 px); only where two elections stand closer than 24 px
  do their bands share the gap while the two 44 px step buttons reach every
  election.
- **The server draws, the script only shows and hides.** Every state a reader
  can choose (year, share or votes, party focus, percentage points or votes)
  is built into the static HTML as finished SVG and markup. One bundled
  self-hosted module (below 4 KB compressed, no inline script, no library)
  only toggles `hidden`, `disabled`, `aria-*`, `tabindex`, `inert`, `open` on
  the phone extra-parties fold, CSS classes, and the polite live-region
  announcement text copied from server-rendered attributes — it never formats
  a number, computes a figure, or fetches data. Without script the page is
  complete at the last election with no dead controls; print outputs the
  current state on screen with folded tables open.
- **No map in the first version.** There is no official outline of a
  polling district; a map drawn by us would claim a precision nobody has.
  It comes when the municipality delivers one.
- A clickable draft of start, election and place, with real figures, comes
  before the first portal package. Kyell judges that, not this text.

## Architecture

```mermaid
flowchart LR
  F[Official files] --> R[election_files<br/>one module per format]
  R -->|one neutral reading| L[wahlen: loader]
  I[instances/malente/elections/] --> L
  L --> DB[(schema wahlen)]
  DB --> C[checks]
  C --> P[(published)]
  P --> A[read API, frozen]
  A --> W[web/wahlen, Astro]
  S[web/_shared] --> W
  S --> H[web/haushalt]
```

| Part | Holds | Never |
|---|---|---|
| `packages/election_files` | One module per format: the federal CSV, `wahlen-sh.de`, the statistical office's sheets, the counties' result pages, a municipality's table, a checked transcription. Each returns the same reading | the database, a municipality's name, a guess |
| `packages/wahlen` | Loader, places, checks, release, answers | reading a file format; another application |
| `instances/malente/elections/` | `places.toml`, `parties.toml` (local groups only), `coming.toml`, `council.toml`, `votes.toml`, `gaps.toml` | a result that a reader can take from a file; only the few direct votes stand here with their printed figures |
| `web/_shared` | Tokens, theme, header, footer, languages, terms, source notice, download, client for frozen answers, test tools | anything about budgets or elections |
| `web/wahlen` | Pages and pictures | arithmetic: no share, no change, no comparison is computed there |

### Cleaner than the budget, from the first day

What the budget portal taught, turned into rules a tool can check:

1. **A dataset registers itself.** Today the pipeline names every dataset in
   branches of its own, and one unknown source stops all of them. One
   table of datasets replaces that. The municipality's enterprises
   (`beteiligungen`) need the same.
2. **A release has as many tables as it needs,** declared, not programmed.
3. **All arithmetic is in the answers.** Share, change, what may be compared
   with what, and why not: fields of the API with their reason.
4. **One list of pages.** The German and the English address of a page come
   from one entry; no page file exists twice.
5. **No file above 600 lines,** in the packages that begin here; the gate
   says so.
6. **An invented municipality runs along** in every test: another state,
   other keys, two postal districts, a merged district, a run-off. What
   works only for Malente turns red.
7. **A page changes only when its figures do.** No version label in pages
   that do not need it, so that an upload carries what changed.

### The data in one paragraph

An **election** has one or more **contests** (first vote, second vote, one
question of a referendum) with **options** (a list, a candidate, yes, no).
A file yields **units**: a polling district, a postal district, a printed
total, each with its kind and with how postal votes were counted. A unit
has turnout and votes. A **place** is what readers know, and says for each
election which units it consists of, on what evidence, and whether it may
be compared with the time before. **Seats** stand beside the votes and can
exist without them. Every row names its document. A correction is a new
load, never an overwritten one.

The core gains what the architecture has promised since the first day:
levels of areas and relations between them, and an area whose key need not
be a municipality's.

### What is checked before a release

| Check | If it fails |
|---|---|
| Valid and invalid votes add up to the voters; votes of all options to the valid votes | not released |
| All units add up to the printed total | not released, or the reason stands in the instance |
| Every unit belongs to one place or is a pooled postal district | not released |
| A second official source agrees where there is one | not released |
| A line over the years joins only what is comparable | drawn as a break |
| A figure from a scan was transcribed twice, independently | not released |

## Voter transitions

Three steps, each honest about what it is:

1. **Gains and losses** (first version). The difference of two official
   results, in votes and points, per party, non-voters included, for the
   municipality and every place. The page says what it does not say: who
   went where.
2. **Links to the published analyses** for state and federation, from the
   first version.
3. **An estimate of our own,** only after a study, only for a larger area
   such as Ostholstein, as a dataset of its own with its uncertainty, named
   "Schätzung, nicht amtlich". The study must first reproduce a table that
   is known: the official split of first and second votes. Fails it that,
   there is no estimate.

**Recommendation:** 1 and 2 now, 3 not before the rest stands. A diagram of
streams looks precise and would, for Malente, be made up to a good part.

## What Kyell decides

| | Question | Proposal | Because |
|---|---|---|---|
| 1 | Which history goes online first? | **Decided 2026-12-25: elections from 2000 on. Widened 2026-12-27: as far back as official figures reach.** Built 2026-12-29: federal files 1980–1998 (`wa-history-federal`, villages from 1983, 1990 unresolved); next: mirrors (`wa-history-mirrors`) and printed reports from 1972 (`wa-history-reports`) | first the years people remember, in one style of file; then the long view. What is missing: [the gaps](../research/elections-2026-12.md) |
| 2 | Nine places, the centre as one? | **As proposed (Kyell, 2026-12-25):** yes | the only cut that carries a series; single districts open below it |
| 3 | An estimate of transitions? | **As proposed (Kyell, 2026-12-25):** not in the first version; a study later | see above |
| 4 | Members of the council by name? | **Decided 2026-12-25: yes, with what public documents say of the office:** name, group, functions, committees, term, each change with its notice. **Address, telephone and mail stay out;** whoever needs them follows the link to the member's page in the council's information system | it is a public office and the question residents ask; published is not the same as free to republish, and a private address answers no question about the council. (The rule "no person" of 2026-12-25 is about the bodies of enterprises) |
| 5 | Preliminary results? | **As proposed (Kyell, 2026-12-25):** only from the day after an election, marked, until the final one | the night belongs to the returning officers |
| 6 | Mirrored files (state 2000, county 2013)? | **As proposed (Kyell, 2026-12-25):** use them, marked as such, until the office sends its own | the totals agree with official ones |
| 7 | When? | **As proposed (Kyell, 2026-12-25):** online as a prototype before the state election on 18 April 2027 | that is when people look, and the first test of adding an election |
| 8 | Beside the budget or after it? | **Decided 2026-12-25: beside it.** Reader and data now, since they touch nothing of the budget; shared parts between two budget packages | the budget's lanes keep their way |
| 9 | Who writes to the municipality, the statistical office and the counties? | **As proposed (Kyell, 2026-12-25):** Kyell, from drafts | permission and missing years come from them alone |

## Later, not now

A map; meetings and decisions beside the council's seats
([council-data.md](council-data.md)); results of neighbouring municipalities beside Malente's; how a village
differs from the whole as one figure; a running API and the MCP server,
which come with the platform's.
