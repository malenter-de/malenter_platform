# Idea: the elections portal at wahlen.malenter.de

> **Status: PARTIALLY BUILT (updated 2026-12-31).** Built are the federal,
> state, county and local readers (`packages/election_files`, against
> [`spec/readings/election_files.md`](../../spec/readings/election_files.md)),
> the internal `wahlen` database, places, checks, answers, release and freeze
> (`packages/wahlen`, against
> [`spec/api/wahlen.openapi.yaml`](../../spec/api/wahlen.openapi.yaml) v0.3.5,
> including the glance-view answer fields: `SeriesBasis` per series finding
> and leader plus `Basis` per snapshot, required `Comparison.previous_share_percent`,
> `PlacesContestFindings` shared-basis comparability and ranked `places` /
> `missing_places` with `ranking_municipality`, `ranking_municipality_reason`,
> `ranking_references`, and `ranking_references_reason` per unfolded party, `ContestFindings.basis` and
> `change_reason`, three-state `PartySeries.latest_presence` (`stood`,
> `ended_or_absent`, `unknown`), line-interruption `break_code`, answer-level
> bilingual `code_texts` (`line_breaks` and `latest_presence`) on `History`,
> `PlaceDetail`, and `TurnoutHistory`, and required `turnout_of_100` beside
> `turnout_percent` on every `Turnout`, `TurnoutSeries.points[]`, and
> `DirectVoteResult`),
> 61 official elections for Malente (Bundestag back to 1972 — 1972/1976 from
> printed reports, 1980–2025 with Germany beside them, eight villages from
> 1983 except 1990; state elections back to 1954 — 1954 and 1979–1992 from
> printed reports with Schleswig-Holstein beside them, 1958–1975 named as a
> gap, 1996–2022 per district with Schleswig-Holstein beside them on the same
> counting basis and single-vote 1954–1996 continuing into the two-vote
> second-vote line; European elections 1984–2004 from the statistical
> reports with Amt postal split and 2009–2024 per district; county
> elections back to 1974 — 1974–1990 from printed reports, 1994/1998/2003
> from 2024 Excel transcriptions kept by GERDA (`channel = "transcribed"`),
> 2008–2023 per district with 2013 and state 1996/2000/2012 from kept office
> files (`channel = "mirror"`); municipal council seats back to 1974 from
> printed reports plus 2003/2013 and votes for 2008/2018/2023),
> the independent recount (`wa-proof`), and `web/wahlen` covering Start,
> All elections (`/wahlen/`), One election (`/wahl/<slug>/`), Places (`/orte/`),
> One place (`/ort/<key>/`), Over the years (`/verlauf/<kind>/`), Turnout
> (`/verlauf/wahlbeteiligung/`, with `/wahlbeteiligung/` redirecting), Municipal council
> (`/gemeindevertretung/`), Coming elections with the `.ics` calendar
> (`/termine/`), Direct votes (`/abstimmungen/`), Data (`/daten/`), Ask AI (`/ki-fragen/`), self-contained
> plain-text AI briefs (`/wahlen-kompakt.txt`, `/wahlen-<part>.txt` and
> English `/en/elections-*.txt` twins, at most 9,000 characters each),
> `/aktuell.json` (fixed discovery address of the current release),
> `/daten/wahlen/aktuell/...` (internal `.htaccess` rewrite serving the active
> release without redirect), Method
> (`/methode/`), Glossary (`/glossar/`), `/llms.txt`, `/en/llms.txt`, and
> `/openapi.yaml` (offering only paths that answer on this site) — including `wa-ux-clear` (UX redesign package P1: five-item
> header menu in the same order on desktop and in an in-place phone `<details>`
> menu with exact `aria-current`, compact 3-column footer with sister-portal
> links from `instance.toml`, `.htaccess` redirects for `/verlauf/` and retired
> `/wahlen/<kind>/` routes, silent normal counting basis with one exception
> per page quoting this municipality's strongest-party pair and zero
> "gleich gezählt"/"gemischt" jargon, one compact source line and fold per
> page, `/wahlen/` kind cards with year buttons and folded gaps, streamlined
> Start with in-card place picker and proportional council bar, single-list
> Places and Dates, postal-share history and unresolved elections on Method,
> and Municipal council with seats told once via half circle plus legend
> changes, replacements merged into members, and earlier-only strips with one
> shared legend), `wa-ux-glance` (UX redesign package P2: four glanceable
> fact tiles on Start, Election and Place replacing finding paragraphs,
> `PartyRows` with one chosen comparison in a native zero-JS `:has(:checked)`
> radio group — municipality first on Place, pure CSS share bars with clean
> rounded ends and one vertical tick, Start in concept order with prominent
> phone first-screen place picker and `82 von 100` turnout bars per kind,
> single-line `.yearnav` election-to-election navigation, printed-report
> provenance notes moved into the source fold, and no empty "In den Orten"
> card when place results are absent), and
> `wa-ux-years` (UX redesign package P3, "one picture of the years": unified `YearsPicture` component
> powering Over the years, One place, Turnout at `/verlauf/wahlbeteiligung/` and
> `/en/history/turnout/`, and the compact Start picture without a reading panel;
> interactive party chips with dashed buttons for ended parties; tap, horizontal
> drag with touch vertical-scroll preservation, 44 px `‹ ›` buttons, arrow keys
> and `Home`/`End`; URL hash `#<party>-<year>` keeping party across kinds on
> History and Place; honest breaks and hatched shortened gaps above twelve years
> with one "Warum hat die Linie Lücken?" fold from API `code_texts`;
> collision-free end labels and counted reference labels such as `CDU/CSU`;
> pure-CSS `:has()` party/year choice without script plus full table parity;
> single-election and candidate-only result views without a line chart; and
> `.htaccess` 301 redirects for the retired 128 single-year pages and
> `/wahlbeteiligung/` / `/en/turnout/`), and
> `wa-ux-places` (UX redesign package P4, `web/wahlen` only: `PlacesByParty`
> replacing dot strips on election pages with a native zero-JS `:has(:checked)`
> party radio group, strongest-down named bars with wrapping links,
> municipality and larger reference area on the same counting basis, honest
> `missing_places` reasons, mixed-basis refusal, URL hash `#<party>`, and the
> folded full table; `"Anderer Ort"` / `"Another place"` `<select>` comparison
> in `PartyRows` on place pages for same-basis places side by side without
> client arithmetic, pure-CSS `:has(option:checked)` switching, `< 60 KB`
> compressed at 30 places, and coordinated `#<party>-<year>-<place>` hash
> keeping old `#<party>-<year>` links working; `PlaceView.astro` split into
> focused sub-components each well below 600 lines; and block-flow print
> pagination). Still to come: shared web package extraction (`web-shared`). What is decided already stands in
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
| How far back? | **Per polling district to 1983 for the Bundestag, to 2005 for the Landtag, to 2008 for the Kreistag, to 2009 for Europe; for the municipality as a whole to 1954.** The municipal election is the thin part: votes for 2008, 2018 and 2023 only, for the others at most seats |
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
   one line per kind. Where an election kind changed from a single vote to
   a two-vote ballot (as Schleswig-Holstein's state election did between
   1996 and 2000; `B VII 2 - 5/05 S`, Erläuterungen 2.7 p. 5 and Table 1.2
   p. 7 place both first and second votes beside 1996's single vote), a
   state-scoped continuation rule (`election_kinds.toml`, `states = ["01"]`
   for Schleswig-Holstein, or an instance's own `elections/election_kinds.toml`
   for its state) continues the single vote into the seat-determining
   party-vote (`second_vote`) line as the project's choice. Each remapped
   series point carries `source_contest: "single"`, and a bilingual reader
   note naming both transition years from the data appears on every
   single-vote election, on the first two-vote election, and in the history
   and place answers and pages; the first vote keeps its own series from
   the first two-vote election on. Unifying earlier single-vote state
   elections into `second_vote` retires the separate `ergebnis`/`result`
   contest tab addresses (`/verlauf/landtag/ergebnis/...`,
   `/ort/<slug>/landtag/ergebnis/`, and their English equivalents — 32 pages
   for Malente, bringing the built site from 429 to 397 pages) with no
   redirects declared. Where a state has no matching continuation rule (or a
   municipality changed its state and the two sides' rules do not agree),
   nothing is joined silently and nothing is dropped: the earlier single
   vote and the later two-vote series stay separate and carry a bilingual
   reader note and non-comparison reason saying what changed and that the
   two are not compared.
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
    and at every result the link to the authority that published it. Every page
    shows one compact source line (`Quelle: <publishers>`) with one closed
    `<details>` fold for files, checks, and licence (open in print); external
    arrows and hostnames replace repeated leaving-portal boilerplate.
11. **On election night it points elsewhere.** The page links to the live
    results of the returning officers; its own figures come with the final
    result. A preliminary one may be shown before, marked at the figure.
12. **Comparisons with a larger area keep the same basis and combine CDU/CSU
    at the country level only.** Where a larger area held the same ballot
    (Germany in federal and European elections; the municipality's federal
    state in state elections, e.g. Schleswig-Holstein for Malente), a
    municipality total (`all`) is compared with that area's total (`all`),
    whereas a place whose postal votes are pooled (`ballot_box`) is compared
    only with that area's ballot-box districts (`ballot_box`), never with its
    total — in the 2025 Bundestag election, for example, AfD took 20.8 % of
    all valid second votes nationwide but 25.3 % at the ballot box, so
    mixing bases would fabricate a gap. Where a state file mixes polling
    districts that include postal votes with separate postal districts (as in
    Schleswig-Holstein 2017 and 2022) or counts postal votes inside all
    polling districts (1996–2012), only the statewide `all` total is emitted
    and any `ballot_box` comparison is refused with the stated reason.
    Where a municipality's official source omits postal votes
    (`without_postal`) beside a larger area's `all`-votes total, the
    larger area's official party or alliance share is shown beside the
    reason so the reader still sees how the larger area voted, while no
    percentage-point difference is calculated (`points: null`).
    Because CDU and CSU never stand in the same federal state (2025
    nationwide: CDU alone 22.6 %, CDU/CSU together 28.5 %), voters outside
    Bavaria can vote for CDU only; the `country`-level alliance rule sums
    CDU and CSU once as `CDU/CSU` nationwide while leaving the municipality's
    own result untouched as `CDU` — and on `state`-level references no
    country alliance applies, so `CDU` stands beside `CDU`. One limit of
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
| Over the years | `/verlauf/bundestag/` | One kind of election across decades (interactive years picture; single-year URLs redirect to `#alle-<year>`) |
| Turnout | `/verlauf/wahlbeteiligung/` | Every kind of election side by side (`/wahlbeteiligung/` redirects here) |
| Council | `/gemeindevertretung/` | Seats today, changes since the election, earlier councils; official pages for Kreis, Land, Bund and Europe |
| Direct votes | `/abstimmungen/` | Bürgerentscheid and Volksentscheid, and how one comes about |
| Dates | `/termine/` | Coming elections, as a list and as a calendar to subscribe to |
| Data | `/daten/` | Files, interface, licence, version |
| Ask AI | `/ki-fragen/` | How to ask ChatGPT, Gemini or Claude using the short plain-text briefs |
| Method, glossary | `/methode/`, `/glossar/` | How places are formed, what postal votes do to a figure |

Everything exists in English under `/en/`. Five entries in the header in the
same order on desktop and in an in-place phone `<details>` menu (absent when an
instance lacks data for an entry): Wahlen, Orte, Über die Jahre (`/verlauf/`
redirects to the latest election's kind; turnout belongs to this entry),
Gemeindevertretung, Termine. Secondary pages, sister portals from
`instance.toml`, and legal links stand in a compact 3-column footer.

### Start

```text
┌────────────────────────────────────────────────────────────────────────┐
│ Malenter · Wahlen   Wahlen  Orte  Über die Jahre  Gemeindevertretung … │
├────────────────────────────────────────────────────────────────────────┤
│ Wie hat Malente gewählt?                                               │
│ Amtliche Ergebnisse. Keine Prognosen, kein Kommentar.                  │
│                                                                        │
│ ▏Nächste Wahl: Landtagswahl, Sonntag, 18. April 2027          Termine ›│
│                                                                        │
│ ┌ Zuletzt: Bundestagswahl 2025  [Dein Ort ▾] ┐ ┌ Die letzten anderen ┐ │
│ │ Die meisten Stimmen: CDU mit …             │ │ Europawahl 2024     │ │
│ │ 82 von 100 … haben gewählt.                │ │ Kreistagswahl 2023  │ │
│ │ CDU   ████████ 30,7 %  +5,0 ▌              │ │ Alle Wahlen ›       │ │
│ │   2.243 · ▽ Deutschland CDU/CSU            │ └─────────────────────┘ │
│ │ Übrige: 7 weitere (8,0 %)               ▾  │ ┌ Wie viele gehen … ─┐ │
│ │ Ganzes Ergebnis mit allen Orten ›          │ │ [0–100 %-Zeilen]    │ │
│ └────────────────────────────────────────────┘ └─────────────────────┘ │
│                                                                        │
│ ┌ Bundestagswahl seit 1972 (kompaktes Jahresbild ohne Ablese) ───────┐ │
│ │ Die meisten Stimmen: CDU bei … von … Wahlen.                       │ │
│ │ [Linienbild mit Endbeschriftungen, ohne Steuerung]                 │ │
│ │ Jedes Jahr ansehen ›  Landtag  Europa  Kreistag  Gemeinde          │ │
│ └────────────────────────────────────────────────────────────────────┘ │
│                                                                        │
│ ┌ Wer sitzt in der Gemeindevertretung?     Mitglieder und frühere … ›┐ │
│ │ Satz + proportionaler Sitzbalken mit Mehrheitsmarke + Legende      │ │
│ └────────────────────────────────────────────────────────────────────┘ │
└────────────────────────────────────────────────────────────────────────┘
```

On a phone the order is: title, slim next-election strip, latest election
(with the in-card `Dein Ort` place picker, headline sentences, and unified
party rows with change and larger-area reference marks), latest election of
every other kind, turnout, the compact years picture of the latest kind
without controls or reading panel, council seat bar (with headline sentence),
and one compact source line + fold. On desktop (from 60 rem) the latest
election stands on the left beside other elections and turnout on the right,
followed by the full-width compact years picture and council bar below.

### One election

```text
 Start › Wahlen › Bundestagswahl 2025
 So hat Malente gewählt · 23. Februar 2025
 Bundestagswahl 2025
 Die meisten Stimmen: CDU mit 30,7 %. Größter Zuwachs seit 2021: …
 82 von 100 Wahlberechtigten haben gewählt.
 [ Zweitstimme | Erststimme ]
 ──────────────────────────────────────────────────────────────
 Ergebnis und Veränderung seit 2021
 Partei · Anteil · Balken (0–50/75/100 %) mit ▽ Referenz |
   Veränderung in Prozentpunkten (Balken um 0) | Verlauf (ab 60 rem)
 Weggefallene Parteien ab 5 % · Übrige (Anzahl + Anteil) ▾
 Was sind Prozentpunkte? ▾
 Gewählt haben · Bei der Wahl davor · Mit Wahlschein · Ungültig
 ‹ 2021 · Verlauf seit 2002 · Alle Wahlen
 ──────────────────────────────────────────────────────────────
 So haben die Orte gewählt
 Nur Stimmen aus dem Wahllokal. Warum? ▾
 Die meisten Stimmen: CDU in 8 von 9 Orten, AfD in Benz.
 Partei: [ CDU ] [ AfD ] [ SPD ] [ GRÜNE ] [ Die Linke ] [ FDP ]
 Ganz Malente · Deutschland (CDU/CSU) (schraffiert)
 Orte vom stärksten abwärts als benannte Balken-Links + | Gemeinde-Strich
 Alle Orte und Wahlbezirke als Tabelle (Gemeinde + Referenz + Orte) ▾
 ──────────────────────────────────────────────────────────────
 Quelle: Bundeswahlleiterin · Dateien, Prüfungen und Lizenz ▾
```

- **One party, one row.** Share, votes, change against the previous election,
  and larger-area reference marks share one row on a single scale per card
  (0–50, 0–75 or 0–100 %), so no result card lists the same parties twice.
- **Counting basis silent when normal, stated once on exceptions.** When all
  votes (polling station and post) are counted, no counting-basis box appears.
  Where an exception holds (polling-station votes only, without postal votes,
  unclear, or mixed), one folded box (`Nur Stimmen aus dem Wahllokal. Warum?`
  / `Ohne Briefwahl gezählt. Warum?` / `Briefwahl unklar. Warum?`) stands above
  the first finding or figure it governs and explains the difference — using
  the municipality's strongest party's polling-station vs. total share where
  they differ — and carries any combined-alliance note such as CDU/CSU.
- **The table of places is folded** inside the places card and carries a row
  for the municipality and one for each larger reference area on the same
  counting basis, followed by every place (expandable to districts), pooled
  postal districts, and the CSV download.
- A municipal election adds the seats, and says that voters of a ward elect
  persons whose votes count for their list.

### One place

```text
 Timmdorf                                      Ort wechseln ▾
 392 Wahlberechtigte (2025) · Wahlbezirk 7
 [ Bundestag | Landtag | Europa | Kreistag | Gemeinde ]
 ──────────────────────────────────────────────────────────────
 Nur Stimmen aus dem Wahllokal. Warum? ▾
 Bundestagswahl 2025, die meisten Stimmen: CDU mit 30,5 %.
 In ganz Malente: CDU 28,8 %.
 Größter Zuwachs seit 2021: … Verglichen mit …
 ──────────────────────────────────────────────────────────────
 Bundestagswahl 2025
 Vergleichen mit: [ Malente ] [ Deutschland ] [ Wahl 2021 ] [ Anderer Ort ]
   [ anderer Ort auf derselben Grundlage ▾ ]
 Partei · Balken mit | Vergleichsstrich | Vergleichswert
 63,3 % im Wahllokal · Wahlschein · Bei < 1.000 Stimmen zählt jede Stimme
 Alle Orte bei dieser Wahl ›
 ──────────────────────────────────────────────────────────────
 Timmdorf seit 1983 (ein Bild der Jahre; bei 1 Wahl Ergebnis + Satz)
 [ Alle ] [ CDU ] [ SPD ] … [ -- frühere -- ]
 Linienbild (Ort durchgezogen, Gemeinde gestrichelt, Referenz gepunktet)
 Ablese für das gewählte Jahr (‹ 2025 ›) mit Link zum ganzen Ergebnis
 Warum hat die Linie Lücken? ▾ · Alle Zahlen als Tabelle (CSV) ▾
 ──────────────────────────────────────────────────────────────
 Alle Wahlen dieser Art im Ort ▾ · Woraus dieser Ort besteht ▾
 Quelle: … · Dateien, Prüfungen und Lizenz ▾
```

Malente has **nine places**: Nüchel, Benz, Malkwitz und Söhren, Krummsee,
Sieversdorf, Neukirchen, Timmdorf, Kreuzfeld, and Bad
Malente-Gremsmühlen with Neversfelde as one. The single districts of the
last open below it and are compared from 2012 on only. The villages' lines
reach back to 1983 for the Bundestag, on the evidence of order and size;
the page says so, and leaves 1990 open, when the districts were numbered
in another order ([the evidence](../research/elections-2026-12.md)).

### Council

Opens with a headline sentence answering whether one party can decide alone.
Below it stand the twenty-five seats as a half circle using each party's
unified marker shape (so neutral local voter groups are told apart by shape as
well as text, with the majority marked at thirteen) above a compact legend
naming each group's seats and its seat change against the previous council
where available (plus a "Nicht mehr vertreten" line for groups that held seats
in the previous council and hold none today, skipping combined residual rows
such as "Wählergruppen").

Members are grouped by seat group in one compact line each — name, functions,
and inline entry date and official notice where a member took over after
election day (with any unattributed seat replacements appended to their
group). Address, telephone and mail are not shown; each name links to the
member's page in the council's information system. Next follow earlier
councils as proportional seat strips whose width reflects the seat count with
a majority notch, one shared legend above the strips, and older councils
folded once more than eight exist — followed by four official links to
Kreistag, Landtag, Bundestag and European Parliament. Nothing is copied from
those.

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
  - **Unified party rows (`PartyRows`)** — one component across Start, One
    election, and One place showing each party once with its share, vote count,
    bar on a shared 0–50 / 0–75 / 0–100 % scale printed at the axis, diverging
    change bar around 0 in percentage points (or votes) with vote change beside
    it, black vertical tick for the municipality on place pages, hollow
    triangle (and diamond if a second larger area exists) above the bar for
    larger reference areas, optional desktop sparkline from 60 rem when three
    or more elections exist, vanished parties of 5 % or more below the list,
    uncompared reasons in full below, and small parties folded under "Übrige"
    with their combined count and share. On a place page the reader can also
    set any other place counted on the same basis beside it (`Anderer Ort`):
    both shares, no difference, since the answer carries none.
  - **Counting basis (`CountingBasis`)** — silent when all votes are counted;
    surfaces at most once per governed section above the first finding or
    figure whenever an exception holds (`Nur Stimmen aus dem Wahllokal. Warum?`,
    `Ohne Briefwahl gezählt. Warum?`, `Briefwahl unklar. Warum?`, or mixed
    across places/elections), with a native `<details>` explanation giving the
    municipality's strongest-party polling-station vs. total share where they
    differ (stating when larger reference areas are also polling-station only,
    and carrying any combined-alliance explanation such as CDU/CSU where that
    name appears).
  - **Places by party (`PlacesByParty`, "So haben die Orte gewählt")** — on One
    election, opening with the headline leader sentence and counting basis: the
    reader chooses a party and sees every place by name with its bar, from the
    strongest down in the order of the answer, below the whole municipality
    (also a vertical tick on every bar) and the larger reference areas
    (hatched) on the same counting basis. A place without a comparable figure
    stands below with its reason, never as 0 %; places on different bases are
    not ranked together. The full table of places (carrying the
    municipality row, reference area row(s), places with expandable districts,
    pooled postal districts, and CSV download) sits folded inside the same card.
  - **One picture of the years (`YearsPicture`)** — one shared interactive
    component across Over the years (`/verlauf/<kind>/`), One place
    (`/ort/<slug>/`), Turnout (`/verlauf/wahlbeteiligung/` and
    `/en/history/turnout/`), and in compact form without chips or reading
    panel on Start. One shared-axis SVG chart draws every party that reached
    5 % at least once (plus ended parties behind dashed buttons, separated by
    `latest_presence`) with collision-free names at the line ends at
    320, 390 and 1280 px. With large text on a narrow screen the names move
    into a list below, and each line then carries its party's release-wide
    marker shape at both ends, so colour never carries meaning alone. Choosing a party chip brings its line forward together with
    the municipality (dashed on place pages) and the larger reference area
    (dotted grey, named as counted such as `CDU/CSU`) on the same basis while
    the other lines step back. No line crosses a change of counting basis or
    a missing election; one folded explanation ("Warum hat die Linie Lücken?")
    explains every break from the API's `code_texts`, and gaps longer than
    twelve years are visually shortened and hatched with a note in words.
    Tap, horizontal drag (preserving vertical page scroll on touch), 44 px
    `‹ ›` step buttons and arrow keys move through the years and keep the
    chosen party and year in the URL hash (`#cdu-1983`), carrying the party
    over when switching election kinds; the reading panel beside or below the
    picture names the election, turnout, every party's share, election-to-election
    change and reference value, with a link to the full result. Pure-CSS
    `:has()` rules keep party and year selection working without script,
    alongside a folded full data table (with CSV download) holding the exact
    same figures. When an election kind has only one election, no line is
    drawn; instead the component shows that election's result and the
    single-election sentence.
  - **Turnout over the years (reusing `YearsPicture`)** — served at
    `/verlauf/wahlbeteiligung/` and `/en/history/turnout/` (with `/wahlbeteiligung/`
    and `/en/turnout/` redirecting by 301). Headline sentences for the latest
    election of each kind open the page, followed by `YearsPicture` on a
    0–100 % scale showing one neutral line per election kind (distinguished by
    marker shape and end label) with each kind's matching larger-area dotted
    reference line (Germany for federal/European, the state for state
    elections) when focused, and a folded complete table with CSV (carrying
    polling-card / postal shares too, alongside the municipality postal-share
    history on `/methode/`). Kinds whose source states only polling-station
    shares are worded as "haben im Wahllokal gewählt", never "Wahlbeteiligung",
    and never plotted beside full turnout.
  - **The half circle of seats, council strips, and election seat bar** — on
    Council, a headline sentence answers whether one party can decide alone,
    followed by the half circle with unified party marker shapes and majority
    mark above a compact seat legend showing each group's seat change against
    the previous council (plus a "Nicht mehr vertreten" line for vanished
    single groups), grouped compact member lines with inline replacement dates
    and notices, proportional seat strips for earlier councils whose width
    equals the seat count (with majority notch, unified marker shapes, one
    shared legend, and source-grouped labels such as "Wählergruppen" preserved
    verbatim), and official links to county, state, federal and European
    bodies. On Start, a single proportional seat bar with majority mark,
    unified party marker shapes, seat counts, and legend links to Council. On
    Election pages with seats, one proportional seat bar with majority notch
    and unified marker shapes stands above seats in words and a folded semantic
    table with CSV.
  - **Direct-vote bars** — the yes/no shares and vote counts for a referendum
    or recall vote on Direct votes, with neutral patterns and the quorum shown
    beside the result.
  - **Compact turnout rows** — on Start, one row per election kind in one
    neutral civic colour with the kind's name, a small 0–100 % sparkline over
    the common years (with Germany's dotted line where available), the last
    value and year, and Germany's value beside it where available; it links
    to Turnout for the full panels, table and CSV.
  Over the years, One place and Turnout have a folded table and a CSV beside
  their pictures; the direct votes print every figure in the bars themselves.
- **Choosing a party, year or place:** on History, Place and Turnout,
  `YearsPicture` lets readers pick a party via chips (dashed buttons for ended
  parties) and move through the years by tap, horizontal drag, 44 px `‹ ›`
  step buttons or arrow keys, syncing `#<party>-<year>` to the URL and keeping
  the chosen party when switching kinds; without script, pure-CSS `:has()`
  radios keep party and year selection working alongside the full table. On
  One election's places strip, tapping a dot or using "Dein Ort" highlights
  that place across every party.
- **The server draws, the script only shows and hides.** Every state a reader
  can choose (party focus, chosen year and reading panel, highlighted place)
  is built into the static HTML as finished SVG and markup. One bundled
  self-hosted module (below 4 KB compressed, no inline script, no library)
  only syncs radio/URL state, `hidden`, `disabled`, `aria-*`, `tabindex`, CSS
  classes, and the polite live-region announcement text copied from
  server-rendered attributes — it never formats a number, computes a figure,
  or fetches data. Without script the page is complete and interactive through
  native radios and CSS `:has()` with no dead controls; print outputs the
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
| 1 | Which history goes online first? | **Decided 2026-12-25: elections from 2000 on. Widened 2026-12-27: as far back as official figures reach.** Built 2026-12-29: federal files 1980–1998 (`wa-history-federal`, villages from 1983, 1990 unresolved), kept copies of SH state/county files 1994–2013 (`wa-history-mirrors`, state from 1996, county from 1994), and Schleswig-Holstein statewide references beside all state elections 1996–2022 with single-to-two-vote series continuation (`wa-reference-state`); next: remaining printed reports from 1972 (`wa-history-reports`) | first the years people remember, in one style of file; then the long view. What is missing: [the gaps](../research/elections-2026-12.md) |
| 2 | Nine places, the centre as one? | **As proposed (Kyell, 2026-12-25):** yes | the only cut that carries a series; single districts open below it |
| 3 | An estimate of transitions? | **As proposed (Kyell, 2026-12-25):** not in the first version; a study later | see above |
| 4 | Members of the council by name? | **Decided 2026-12-25: yes, with what public documents say of the office:** name, group, functions, committees, term, each change with its notice. **Address, telephone and mail stay out;** whoever needs them follows the link to the member's page in the council's information system | it is a public office and the question residents ask; published is not the same as free to republish, and a private address answers no question about the council. (The rule "no person" of 2026-12-25 is about the bodies of enterprises) |
| 5 | Preliminary results? | **As proposed (Kyell, 2026-12-25):** only from the day after an election, marked, until the final one | the night belongs to the returning officers |
| 6 | Mirrored files (state 1996, 2000, 2012; county 1994, 1998, 2003, 2013)? | **Built (2026-12-29, `wa-history-mirrors`):** state 1996, 2000, 2012 and county 2013 loaded from GERDA kept copies of the office's files (`channel = "mirror"`); county 1994, 1998, 2003 loaded from 2024 Excel transcriptions of printed reports B VII 3/5 kept by GERDA (`channel = "transcribed"`, commit `5d042a48`), each carrying a bilingual provenance sentence in both API answers and portal pages (never called official originals), until the office serves its own files again | Malente's totals agree with the printed reports or official county pages (state 1996, 2000 and county 2003 also agree statewide; 1994/1998 have transcription errors in other municipalities, documented in the research note) |
| 7 | When? | **As proposed (Kyell, 2026-12-25):** online as a prototype before the state election on 18 April 2027 | that is when people look, and the first test of adding an election |
| 8 | Beside the budget or after it? | **Decided 2026-12-25: beside it.** Reader and data now, since they touch nothing of the budget; shared parts between two budget packages | the budget's lanes keep their way |
| 9 | Who writes to the municipality, the statistical office and the counties? | **As proposed (Kyell, 2026-12-25):** Kyell, from drafts | permission and missing years come from them alone |

## Later, not now

A map; meetings and decisions beside the council's seats
([council-data.md](council-data.md)); results of neighbouring municipalities beside Malente's; how a village
differs from the whole as one figure; a running API and the MCP server,
which come with the platform's.
