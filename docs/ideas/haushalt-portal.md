# Idea: the budget portal at haushalt.malenter.de

> **Status: AS-IS / TO-BE (2026-12-24).** Built and live as a prototype
> at [`haushalt.malenter.de`](https://haushalt.malenter.de) in
> [`web/haushalt/`](../../web/haushalt/) (budget plans, applied
> supplementary budgets (*Nachtragshaushalte*) with figures in force and
> before/after views, annual accounts,
> figures per resident from the standalone `bevoelkerung` release, and
> official finance statistics back to 2006 from the standalone
> `finanzstatistik` release; German and English; "Ask with ChatGPT,
> Gemini or Claude" (`/ki-fragen/`, `/en/ask-ai/`) with topic-split
> plain-text briefs `/haushalt-kompakt.txt`, `/haushalt-schulden.txt`, `/haushalt-steuern.txt`,
> `/haushalt-aufgaben.txt`, `/haushalt-themen.txt`,
> `/haushalt-einheiten.txt` (or `/haushalt-einheiten-<n>.txt`),
> `/haushalt-investitionen.txt`, `/haushalt-nachtrag.txt`,
> `/haushalt-begriffe.txt` and their English equivalents under
> `/en/budget-*.txt`;
> dataset downloads, frozen API answers including
> `x-frozen: when-supplemented` original snapshots, `/openapi.yaml`,
> `/bevoelkerung.openapi.yaml`, `/finanzstatistik.openapi.yaml`,
> `/glossar.json`, `/themen.json` and `/llms.txt`). Still the plan:
> overall plans, and a running API and MCP server. Its order of
> work is in
> [ROADMAP.md](../../ROADMAP.md), "The open budget"; its place in the
> platform in [ARCHITECTURE.md](../../ARCHITECTURE.md), "Components and
> their contracts"; the portals it learned from in
> [budget-portals-2026-12.md](../research/budget-portals-2026-12.md),
> the choice of its charts in
> [chart-libraries-2026-12.md](../research/chart-libraries-2026-12.md).

## What it is for

A resident who has never read a budget should understand in a minute
how much the municipality plans to take in and to spend, and on what;
and should be able to follow any number down to the line of the official
document it was read from. Neither end is given up for the other: the
first screen is simple, and nothing is hidden behind it.

## Rules of the presentation

1. **The three totals first on year, level and unit pages, then their parts**
   (updated Kyell, 2026-12-24). Headlines are
   questions ("Welche Aufgaben kosten … wie viel?", "Welcher Sachbereich
   verantwortet {year} wie viel?"). Directly below the H1 of every level
   and unit page sits the shared totals strip (*Einnahmen*, *Ausgaben*,
   *Ergebnis* with its word *Überschuss* / *Fehlbetrag* /
   *ausgeglichen*), naming the year and planned/actual basis, each with
   its short amount, the exact amount in `title`, and the per-resident
   figure via the shared `PerResidentAmount` component wherever it is at
   least 1 € per resident and a population figure exists (aligned on one
   baseline across cards via CSS Grid subgrid on desktop), plus on area,
   group and unit pages one quiet
   bridging line below the result whenever `income − expenses` differs
   from the printed result (*"dazu interne Verrechnungen (und Zinsen): …"*,
   naming only parts printed as non-zero, falling back to *"weitere Posten"*
   when neither is printed, and suppressing `±4 €` rounding dust without printed
   non-ordinary parts); it replaces the lead sentence and the
   separate "Kennzahlen" section. Every card, strip and unit chart uses
   plain *Einnahmen* and *Ausgaben* with the technical word at most once
   in brackets. On year, level and unit pages the totals strip and control
   bar stay compact enough that the ring begins no later than before
   (within 600 px at 1 280 px on unsupplemented pages, shifting down by any
   correction or supplement notice height above it). On supplemented plan
   years, the totals strip already carries *"ursprünglich …"* beside each
   figure so it gets no separate notice of its own; instead one compact
   entry notice stands above the picture (`≤ 120 px` high at 1 280 px /
   `≤ 200 px` at 375 px, folding the original figures and document links
   into a closed `<details>`).
2. **Simple at the top, complete below.** Every aggregate opens: task
   area, product group, product, the rows of its plan, the printed line
   with its page. A simplification is a level one can leave, never a
   number that replaces the real one.
3. **A large centered ring above a bar-free list, switchable to bars**
   (Kyell, 2026-12-17, 2026-12-18; updated Kyell, 2026-12-24). Every page
   with a ring places it centered at a fixed size that never shrinks with
   name length or part count — roughly 400 px across at 1 280 px and
   290 px at 375 px, with a visibly thicker band (hole roughly two-thirds
   of the outer diameter). Directly above the ring stand a factual answer
   sentence read off from the shown figures (total, largest part and share
   such as *"Größter Posten: …"*, naming planned or actual without
   judgment and handling one part, tied top parts, negative or zero
   totals, and missing figures) and the segmented *Kreis | Balken* (*Ring
   | Bars*) switch without the word *"Form"*, within 80 px of the picture
   at the same place on every page with a ring. At 375 px every card, card line, list row and topic chip of the
   overview keeps at least 0.5 rem of room above and below, and
   *"KI fragen"* stands above 1 750 px. At 1 280 px direct segment
   labels sit beside the ring; at 375 px percentages sit directly on the
   band with crisp backing pills while smaller segments carry outside
   number keys. On the overview (`/`), the picture block of the newest
   plan year comes first, with the ring wholly inside the first screen at
   1 280 × 900 px and beginning inside the first screen at 375 × 812 px.
   The ring shows the level one is in as parts of a whole, with the total
   in its centre (and where a year's split comes from another basis than
   its totals, the ring's centre shows both amounts with their words —
   *geplant* and *tatsächlich* — while the explanatory note stands below
   the list). Directly below the ring sits the ranked list as its legend,
   its table and the way deeper, without bars in ring form: each row holds
   its colour swatch, name, amount, small-print share (readable by screen
   readers and rounded identically to the ring), a quiet `›` arrow on
   linked rows, and same-year plan and previous-year deviations as a
   second line (`subLabel`), with the whole row as one link (one tab stop)
   leading one level down to `#bild`, as its segment does. Where an `unassigned` bucket ("Ohne Zuordnung" / "Nicht
   zugeordnet") holds strictly one child, the ring, the ranked list, the
   flow band, explain mover rows and the bucket's own page heading show
   that child's name with *"(im Plan ohne Zuordnung)"* (*"(unassigned in
   plan)"*) and link straight to the unit, while the unit's own breadcrumb
   and parent link skip the redundant bucket. Below every picture block
   (including unit year-chart and empty-picture blocks) stands the quiet
   prompt *"Etwas Bestimmtes suchen? Aufgaben A–Z"*
   (*"Looking for something specific? Tasks A–Z"*) linking
   to that year's alphabetical directory. The comparison table of parts sits below the list in a
   closed `<details>` disclosure with short amount and percent per cell
   (exact figures and held-back notes in its CSV download), followed by
   the plan-deviation and previous-year lines (`LeadCompare`) before the
   flow picture, and the
   closed "Was zählt hier mit?" disclosure below the list explains that
   internal charges are excluded from the picture and, on multi-lens
   roots, how the current lens groups the budget with its glossary link.
   Going deeper keeps the whole in view: the ring's centre links back up
   to the parent level (`↑ {parent}`, padded to a 44 px tall touch target
   while staying centered inside the ring hole), and a thin outer context ring
   shows the whole budget with clickable sibling slices and marks where
   one is. From 960 px up, every ring segment carries its percentage and name
   (measured against the free width on up to three lines before cutting,
   keeping telling words distinct and showing the printed product number
   in list, ring and link accessible name where two entries share the same
   full name, or, where they share the number too, the nearest department
   above that is an entry's own, with a number where two entries have the
   same department; accounts of one name are told apart by their unit) whenever it neither touches another label, a leader line nor
   the ring, nor leaves the picture; a 1-based list position number stays
   for the case that no place is free (and below 960 px, segments from
   5.6 % carry their percentage on the band while smaller ones carry their
   1-based list position outside the ring and before their list row;
   updated Kyell, 2026-12-25); a level entry
   receives a ring segment of its own only if it is among the first seven
   at the top-level task root (or the first five on any shaded ring —
   departments, task sub-levels, income and unit expense kinds — so no
   two named segments share a shade) **and** at least 2 % of the level,
   and everything else is drawn as one "Übrige (n)" / "Other (n)" segment
   with n ≥ 2 (never a rest of one) jumping to `#rest` while every entry
   stays a single row in the list. On a
   unit page the same block shows ordinary expenses by kind instead of
   duplicating that list inside "What is behind this figure?". The list
   reads without JavaScript, on a phone and with a
   screen reader, and it is the table the accessibility rules ask for;
   the ring is never the only way.
   **Bars replace the ring on demand** (Kyell, 2026-12-18; updated Kyell,
   2026-12-24): the *Kreis | Balken* (*Ring | Bars*) segmented radio group
   sits directly above the picture inside `LevelExplorer` on every page
   with a ring (never in a distant control bar and without the visible
   word *"Form"*), switching without JavaScript (CSS `:has()`) and
   remembering the choice across pages with JavaScript (`localStorage`,
   applied in `<head>` via `html[data-picture="bars"]` before the first
   paint). In bar mode the ring steps out of the layout while the
   breadcrumb trail keeps the way up, the list spans the full width, each
   row keeps its segment colour swatch beside its name (without ring-only
   numbers or folded-ring badges), and thick bars (at least 1 rem) appear
   scaled to the largest value with the amount aligned at the end of each
   bar's track — replacing the ring rather than standing beside it.
   Between levels, `#bild` carries `scroll-margin-top` and
   `@view-transition` softens page switches unless
   `prefers-reduced-motion: reduce` is set. On the overview (`/`) and on
   trend pages, each present column and year tick label of the year
   chart links to that year's page or the level in that year, with a
   visible keyboard focus.
   **The picture is the reader's choice** (Kyell, 2026-12-17; updated
   2026-12-18, 2026-12-24): on level and unit pages, one unified control
   bar holds labelled `fieldset` link groups (*Zeige*, *Zahlen*,
   *Gliederung*) where the current choice is plain text with
   `aria-current` (not a self-link). On the year root and the income
   overview page, *Zeige* switches between *Ausgaben*, *Einnahmen* and
   *Investitionen* (*Expenses*, *Income* and *Investments*) without
   JavaScript. The course over the years (*Über die Jahre*, rule 6) is a
   plain link at the picture's caption, and *Verteilung {year}* stands in
   the same place on trend pages.
   **Why a ring** (Kyell, 2026-12-17): it is the one form that shows the
   share of the whole at a glance and keeps that context while one goes
   deeper, as the federal portal's does; its weakness there, 26 slices
   without labels, does not arise with six product areas, direct short
   names or cross-reference numbers, and a list that names every part.
4. **Every view has an address — one address per content** (updated
   Kyell, 2026-12-24). Year, lens
   and unit are in the path, so a view can be linked, shared and cited.
   Income-kind drill-down addresses use readable slugs rather than form
   row numbers: every kind's address part comes from the API
   (`slug_de` / `slug_en`: `steuern` / `taxes`, `gebuehren-und-beitraege` /
   `fees-and-contributions`, etc.), and a kind without one ends the
   build (never `zeile-{row}` or `row-{row}` in canonical pages or
   internal links); retired `zeile-{row}` / `row-{row}` addresses stay
   as redirect stubs to their readable target.
   A page `/{year}/amt/{node}/` (`/en/{year}/department/{node}/`, with
   or without `/plan/`) representing a unit that also has
   `/{year}/einheit/{slug}/` (`/en/{year}/unit/{slug}/`) with the same
   main amounts redirects directly to that unit's canonical address
   (`noindex`, omitted from the directory, search, sitemap and
   `/llms.txt`), while the department entry (`/{year}/amt/`,
   `/en/{year}/department/`) and any department node whose main amounts
   differ or that has no unit page stay.
   An address without `/plan/` shows the best figure known (actual result
   where released annual accounts or a plan's result column hold one,
   otherwise the plan in force); `/plan/` carries a page of its own only
   where its content differs from the standard address, and otherwise
   redirects to the standard address (`noindex`, omitted from the sitemap
   and `/llms.txt`) with no internal link pointing at the redirect.
   Every redirect stub is a minimal HTML document (under 3 KB, no site
   layout or external stylesheet) that names the target page in its
   title, body and fallback link. Every indexable page carries Open Graph
   (`og:type`, `og:site_name`, `og:title`, `og:description`, `og:url`,
   `og:locale` with alternates, `og:image` with width, height and alt
   pointing at absolute `/preview-de.png` or `/preview-en.png`) and
   `twitter:card=summary_large_image` tags, as well as a unique
   `<title>` and `<meta name="description">` within its language. Page
   titles put the page's own name first, followed by what distinguishes
   it (plain-language kind and number such as *Budgetgruppe 4301* or
   *Produktbudget 21107*, view *nach Aufgaben* / *nach Ämtern*, basis
   and year), with the municipality last. A name of up to 48
   characters stays whole; a longer one is cut at a word boundary. A
   build-time check fails the build naming both routes if any two
   indexable pages of one language share a title or a description.
5. **Plan and actual are named in words**, never by colour alone:
   every year page and year-menu entry carries one of four exact status
   words matching `<main data-basis>` — *Plan*, *Ergebnis*,
   *Ergebnis (vorläufig)* (figures read from a later budget plan), or
   *Ergebnis; Aufteilung laut Plan* (whole-budget totals from annual
   accounts, breakdown from the plan; English *Plan*, *Result*,
   *Result (provisional)*, *Result; breakdown from plan*).
6. **The year is the portal's fixed point, and time is a view of its
   own** (Kyell, 2026-12-17; updated 2026-12-18). The year menu stands
   in the header of *every* page: on pages of a year it shows the active
   fiscal year, its neighbour links (carrying the target status word in
   their accessible name) and the status word beside the button at every
   width; on pages without a current year (start, trend, data, method,
   glossary, 404) its button reads *Jahr wählen* (*Choose a year*) with
   no neighbour links. Each menu entry links to the target year's best
   view (`target.best`), keeping the same node where it exists; `/plan/`
   is linked only when the current page is a `/plan/` page of a year
   that has both views. On unit pages, each target year tries the unit
   in its best view, then in its plan view, and only then falls back to
   the nearest ancestor while naming that target (*nur Grundschulen
   gesamt*). Planning years (`status === "planning"`, not adopted) appear
   at the bottom of the year menu as plain text (no link) under a
   separator (*"Finanzplanung, nicht beschlossen"* / *"Financial
   planning, not adopted"*) with a dashed marker, and never in the
   neighbour links.
   **A year shows what was really spent, as far as that is known**
   (Kyell, 2026-12-17). The year in the header is the fiscal year, not
   the plan's year, and what a page shows for it by default is the best
   figure there is: the actual result where a released document holds
   one, otherwise the plan in force, which is the supplementary budget
   once it is read and the plan before that. What residents ask first
   is what was spent; what was planned is the second question, one
   control-bar choice away on every page of a year that holds the place
   in both bases (and otherwise a note linking to the level above), and
   the comparison of the two is a view of its own. The start page (`/`)
   stands above the years (Kyell, 2026-12-17; updated 2026-12-18,
   2026-12-24): it answers "how much, for what, deficit?" in order — H1
   (with the *Quelle ↓* jump link) → the *Ausgaben · Einnahmen ·
   Investitionen* bar (each a link into the newest plan year) beside one
   search field (`<form method="get">` to the newest year's directory
   `?q=`, working without JavaScript) → picture block of the newest plan
   year comes first (ring wholly inside the first screen at 1 280 × 900
   px and starting in the first screen at 375 × 812 px, with the answer
   sentence and *Kreis | Balken* switch above it and the bar-free ranked
   list, *Aufgaben A–Z* and *KI fragen* below it) → the two overview
   cards (newest budget year planned first and newest actual result
   beside it, both showing *Einnahmen*, *Ausgaben*, *Ergebnis* with its
   word *Überschuss* / *Fehlbetrag* / *ausgeglichen* and per-resident
   second lines, plus a one-line plan deviation below on the result card;
   three one-line rows per card at 375 px) follow below it with the quiet
   prototype line → the neutral (`--hh-whole`) year chart that shows
   every year with a plan or a result followed by the planning years as
   dashed outlines (`.is-planning`, without links, with one sentence
   explaining financial planning and linking to the glossary; below 700
   px year charts draw a narrow version whose text renders at
   12 px or more with zero overlap or clipping (labelling every year where
   there is room, else as many as fit, always with the first and the last),
   income and expenditure bars
   differ by hatching in addition to colour, and the start page holds the
   amounts of every year shown in a closed `<details>` table (including
   its per-resident column where population data is loaded; the chart
   above always shows totals without a switch, Kyell, 2026-12-24) beside
   the link *"Als Tabelle und nach Aufgaben: Über die
   Jahre"* to `/verlauf/`) → further pages, source line with CSV
   download,
   per-resident attribution note and a closed glossary fold; from any page of the portal, every
   navigable year is reached from the header. Where released annual accounts exist
   for a fiscal year, the whole budget's actual result comes from them
   ("laut Jahresabschluss {year}", linked to its entry on `/daten/`) and
   the year's root page shows their income and expenses by kind in the
   flow picture and its single closed statement table below; where
   no annual accounts are released for a year, the result comes from a
   later budget plan's provisional result column; wherever the API says a
   figure does not come from annual accounts, it is labelled
   *"vorläufiges Ergebnis"* (*"provisional result"*, opening a
   one-sentence explanation) directly at the figure — headline, cards,
   ring centre, list, year tables, chart legends and assistant text files
   (Kyell, 2026-12-24). Below the root (tasks, departments and units),
   annual accounts give no breakdown: those levels keep the plan's
   provisional result column where one exists (naming any difference from
   the annual accounts above 0.1 % of the total beside the breakdown, and
   smaller differences in the source block) and otherwise stay labelled
   as planned with one sentence saying so. Held-back table marks (`⚠`) appear only on
   figures actually fed by a table named in `Document.held_back_tables`
   whose column total is not independently confirmed complete by another
   clean plan (zero held-back result tables) or read from annual accounts
   (the frozen API carries no overall-plan completeness flag on
   `PlanSummary.totals`), never on figures read from annual accounts; a
   document whose answer predates that field still marks every figure it
   feeds. Every page words a document's held-back count identically from
   `held_back_tables` (for example *"4 Tabellen: 2 Teilergebnispläne,
   2 Teilfinanzpläne"*). Overviews (`/` and `/verlauf/`) report only
   corrections that change a shown total there — never refiles that cancel
   within the node and never whole-document correction counts (Kyell,
   2026-12-24). Where rounded kind
   or statement rows in the flow picture, annual-accounts statement table,
   expense composition or result bridge differ from a printed total
   within cent-to-euro rounding bounds, a one-line *"Rundungsdifferenz"*
   (*"Rounding difference"*) note explains the gap.
   **Comparison on the page, and one unified "Über die Jahre" / "Over
   the years" page** (updated Kyell, 2026-12-24, 2026-12-25): a level names the same
   year's other basis and the year before on the same basis, both for
   itself and for its parts. The main navigation item *Über die Jahre*
   (*Over the years*) leads to one canonical page (`/verlauf/`, English
   `/en/trend/`) that answers up to seven questions in fixed order — each with
   a question headline, one answer sentence, one picture, one line of
   source, and a closed `<details data-print-expand>` table that opens:
   (1) result (more spent than taken in?, including planning years as
   dashed outlines and a column of their own), (2) debt (`#schulden`,
   Kyell, 2026-12-25: where `getSchedules` carries audited `total_debt_nr17`
   figures, one core-budget line `core_loans + cash_loans` runs from the
   oldest official-statistics year up to the year before the first audited
   schedule figure, breaks visibly with one plain sentence for the
   source change, continues with audited schedule figures, and draws
   years after the newest audited year in the chart's own plan style;
   a missing part omits the sum rather than treating it as zero; the
   answer sentence above — shared by one function with `/fragen/` Q2
   and the compact assistant briefs — states the newest audited year,
   the same-scope per-resident figure only where the API carries it
   for that scope, and the last planned year under the condition that
   everything is built and borrowed as planned, naming the short-term
   cash-loans part without judging words or percentages across a break;
   the foldable table lists investment loans, cash loans and their sum
   with enterprise debt (`public_institutions_gt50`,
   `municipal_enterprises` with printed footnotes on their own columns)
   clearly separated and never added (with CSV naming the enterprise
   source document separately), while publisher-comparison columns stay
   on `/statistik/`; beneath the chart, `liabilities_maturity`
   (`investment_loans`: under one year, one to five years, over five
   years) shows when the newest accounts' investment loans fall due,
   using the known foldable notice pattern whenever `horizontal_sum:investment_loans`
   reports a printed-sum discrepancy without inventing values;
   municipalities without schedules keep `#schulden` as before), (3) cash
   (*"Wie viel Geld ist am Jahresende in der Kasse?"* / *"How much cash
   is in the account at year-end?"*, `#kasse`, directly behind `#schulden`,
   built to the same narrow-viewport geometry and 12 px minimum rendered
   label size at 320 px as its neighbours, drawing rows 44–48 of the
   overall financial statement from annual accounts and then the newest
   plan with its supplement, governed strictly by API `cash_check`
   without portal-invented breaks: the answer appends a second sentence
   naming the last comparable planned year and its document whenever the
   plan runs past the current plan year; `not_comparable` gives no point
   and the table explains why in plain language; provisional `role:
   actual` plan columns carry their own mark and *"vorläufiges Ergebnis"*
   / *"provisional result"* label; `basis: original_plan` is a separate
   disconnected stretch labelled *"beruht auf dem ursprünglichen Plan"* /
   *"based on the original plan"*; API-flagged breaks belong strictly to
   the document they come from — drawn as numbered vertical dividers with
   an ordered explanation list naming whose figures they are ONLY where
   both plotted endpoints come from that document, with no divider or
   note between the last annual accounts and the plan; `unfilled` result
   columns are never drawn or printed as 0; rows 46 and 47 carry their
   statutory non-budgetary outflow/inflow names; a negative planned
   balance gets one sentence directly after the answer explaining
   *Kassenkredit* / *cash loan* and that a plan is no account forecast —
   no cap yet, and no new card on `/`; where `third_party_funds_memo`
   carries `third_party_closing`, one plain sentence notes how much of
   the cash balance belongs to others, while `cash_flow_memo`
   `redemption_*` rows are not shown), (4) reserves and provisions
   (*"Wie viel hat die Gemeinde zurückgelegt?"* / *"How much has the
   municipality set aside?"*, `#ruecklagen`, Kyell, 2026-12-25, directly
   behind `#kasse`, omitted when no equity schedule exists:
   `equity_reserves_5yr` (`equity_total`) as a chart honoring documented
   `ScheduleSeries.breaks` and point status, with its components
   (`general_reserve`, `result_reserve`, `carried_forward_deficit`,
   `annual_result`) in the foldable table and CSV, one sentence
   explaining that equity is not money in the bank, and one sentence
   below naming `provisions_total` from `reserves_provisions_nr4`
   (naming pensions only when a pension figure is present, and worded
   explicitly as planned whenever the figure comes from a plan or lies
   after the newest audited year; mixed audited and planned equity draws
   audited years solid and planned years in a separate dashed plan series)), (5) taxes and
   tax rates, (6) levies to district and state, and (7) tasks (linking
   to per-task pages `/verlauf/aufgabe/{node}/`, English
   `/en/trend/task/{node}/`), followed by whole-budget investments and
   loans (`#investitionen` / `#investments`).
   **Annual-accounts cash flows, carry-overs, restatements and the whole
   budget's own tables** (Kyell, 2026-12-25): (a) *Carried-over
   authorisations* (`role: carryover` of `getAccounts`) stand on
   `/{year}/investitionen/#uebertraege` (`/en/{year}/investments/#carryovers`)
   under the plain heading *"Was aus {year} noch ausgegeben werden darf"*
   (*"What may still be spent from {year}"*, with the technical term
   explained in the lead sentence), grouped strictly by API `statement`
   and `block` (never row numbers) into *"Investitionen"* / *"Investments"*
   (financial investment/financing blocks) and *"Laufender Betrieb"* /
   *"Running operations"* (result statement), with operating financial
   rows separated below the second group under *"Dieselben Mittel, wie
   die Finanzrechnung sie als Auszahlung nennt"* so a reader never adds
   the same funds twice (leaf items only when a row is itemised, zero
   said nowhere, no synthetic sum when the API prints none, CSV keeping
   all rows with a group column, closed count counting each
   authorisation once); on the whole-budget unit page they appear as one
   short line naming the deduplicated count and linking to that list,
   while `/haushalt-investitionen.txt` / `/en/budget-investments.txt`
   keep every carried-over amount; (b) *Previous-year restatements*
   (`getAccounts.checks.previous_year.matches === false`) stand as one
   plain line directly at the affected totals on `/{prior_year}/` and
   the whole-budget unit page reporting the API's cent differences;
   (c) *Operating payments* on `/{year}/` show one sentence comparing
   the accrual result and operating cash balance (distinguishing annual
   accounts, provisional result, and plan, and never saying equal sums
   differ) plus a closed `<details data-print-expand>` table + CSV
   without hardcoded state row numbers on summary rows and with no
   picture; (d) *Whole-budget unit pages* (`is_whole_budget: true`,
   linked from `/{year}/` and `/daten/` with a non-wrapping arrow) use
   natural whole-budget headings (*"Wie viel hat {municipality} {year}
   insgesamt ausgegeben?"* / *"Woraus besteht der Gesamthaushalt?"*, and
   planned/English equivalents) and follow the year's page when annual
   accounts exist — headline, totals, accounts waterfall, accounts
   tables (with printed summary totals from `AccountsSummary` and no
   fabricated check verdict), accounts investments line, and the first
   `<SourceNotice>` come from the annual accounts, while the plan's
   rings, ring/bars switch, closed supplement notice at the parts when
   the parts' plan has a supplement, *"Die Teile im Vergleich"* + CSV,
   column chart, sub-unit links, and plan tables
   (*"Gesamtergebnisplan"* / *"Gesamtfinanzplan"*) — with a closed
   supplement notice of their own for the plan totals a supplement
   changed, and a second `<SourceNotice>` naming the plan, its pages
   and its held-back tables — stay on the page
   labelled with their plan basis and split-difference sentence where
   the sum of parts differs from the accounts total; the new glossary
   entries (*Kassenbestand*, *Kassenkredit*, *Übertragene
   Ermächtigungen*) each stay one sentence. Both former addresses —
   `/entwicklung/` (`/en/development/`) and `/verlauf/aufgabe/`
   (`/en/trend/task/`) — stay as `< 3 KB` `noindex` redirects to
   `/verlauf/` (`/en/trend/`) preserving `#anchor` fragments; per-task
   pages (`/verlauf/aufgabe/{node}/`, `/en/trend/task/{node}/`) stay as
   pages of their own showing actual results, planned figures, planning
   years, and parts over at most ten years. Series from two sources are
   never joined into one line; every documented methodology break
   interrupts the line and is explained verbatim below the picture (with
   source-overlap wording gated on `verified_exact` and non-empty
   `overlap_years`), and `/statistik/` (`/en/statistics/`) stays as the
   data appendix (files, licences, definitions, all series), linked from
   the source lines and footer rather than needed for an answer. A trend
   page never prints *"0 €"* for a year the plan does not show, and
   whenever its newest navigable year is `0 €` or absent it explains why
   in one sentence grounded in the released answers (held-back table,
   refiled table, zero figure in the plan, unreported cell, or absent
   classification). A free period is not offered, and a difference is
   drawn only between figures of the same kind (never between a plan of
   one year and a result of another). Across plans, comparison and trend
   pages match product areas and product groups by node id under the
   lens by task; departments and individual units compare within one
   plan's own columns until the years are linked in the data.
7. **Figures a person can hold** (Kyell, 2026-12-17, 2026-12-18; updated
   Kyell, 2026-12-24): euros per resident below every large main amount,
   and amounts written out ("31,2 Mio. €"), with the exact figure in the
   table. When the standalone `bevoelkerung` answers are given at build
   time (`BEVOELKERUNG_API_DIR`), the portal joins them by regional key
   and reference date: the denominator is the official resident count on
   31 December of the year before (the number the year began with), or
   the newest earlier official count naming the day used where 31
   December is absent; planning years (`planning`) use the newest
   official count and mark it; a figure from after the year's start or a
   computed estimate is never used. Wherever a page's main amount stands
   large — start, year, task, department root, unit, topic, kinds of
   income and expenditure, investments, and Over the years — the amount
   per resident stands small below it through one shared component
   (`PerResidentAmount.svelte`) and one wording (`"{amount} je
   Einwohnerin und Einwohner"` / `"{amount} per resident"`, rounded to
   whole euros with the exact quotient in `title`). Pages that already
   carry a totals strip or overview cards (`/{year}/`, tasks,
   department root, units, topics, income overview, start-page cards)
   place it inside each card; pages whose main amount stands in the
   ring's centre without a strip (`/` start page ring, income-kind and
   expense-kind pages) place one quiet line directly below the ring
   above the list (*"Das sind … je Einwohnerin und Einwohner."* /
   *"That is … per resident."*, on the start page with the basis word,
   because it shows both a plan and a result); Over the years places one quiet line
   below its lead sentence for the same two years (without extra
   cards); Investments places one quiet line directly below the chart
   for investing payments out only (nothing for borrowing or
   repayment, without extra cards). On screen, quotients below 1 € per
   resident are left out (`MIN_PER_CAPITA_EUR = 1` in
   `src/lib/population.ts`), as are years without a population figure
   and single rows of a table; the 1 € limit applies to display only,
   while CSV exports keep `0` for `0 €`, the rounded value for any
   other quotient, and an empty cell only where a population figure is
   missing. The overview year chart shows totals
   without a per-resident switch (the former switch and query parameter
   were removed; old links carrying a query parameter show the page as
   it is), while its folded table keeps a per-resident column, just as
   Over the years keeps its per-resident column. Wherever a page
   shows per-resident figures, the footer
   area carries one quiet attribution line naming publisher, linked
   licence text (`DL-DE-BY-2.0`), change note and the source's section
   on `/daten/` (omitted when built without population data), while the
   full explanation and licence stand once on `/methode/#per-capita`
   (Kyell, 2026-12-24); every licence name
   across the portal links to its official text via a checked SPDX map
   (`CC-BY-4.0`, `DL-DE-BY-2.0`, `CC0-1.0`, `MIT`; unknown ids fail the
   build); where a multi-year per-resident series crosses a census break
   (`PopulationFigure.basis` changes), a closed `<details data-print-expand>`
   fold states the transition (Kyell, 2026-12-24); on `/statistik/` the
   chart marks it too. The denominator note on `/daten/` names missing 31
   December days only when a non-planning year actually lacked one,
   never solely for a planning year already explained by the `*` legend.
   Every formatted negative or signed amount and percentage on screen
   uses the true minus sign `−` (U+2212) and binds leading signs to `€`
   with a Word Joiner (U+2060) so an amount never breaks away from its
   sign at narrow widths (Kyell, 2026-12-25; verbatim quotes of printed
   misprints stay as printed); CSV downloads keep ASCII `-` for
   spreadsheets.
8. **A term is explained where it stands, and everyday words lead**
   (updated Kyell, 2026-12-24): technical terms are explained in one
   sentence ("Ergebnisplan: was der laufende Betrieb in einem Jahr kostet
   und einbringt") and again in the glossary. At the first occurrence of a
   glossary term per section — including *"Nachtrag"* / *"supplement"* on
   supplemented pages — a dotted-underlined button (`Term`) opens a native
   `popover="auto"` panel without JavaScript (dismissed by Escape or an
   outside click) carrying that one-sentence explanation and a link
   (*"im Glossar"* / *"in the glossary"*) to the term's anchor
   (`/glossar/#<id>` / `/en/glossary/#<id>`); in browsers without the
   Popover API, the term renders as a plain link to its glossary anchor
   and prints nothing inline (`@supports selector(:popover-open)`). Every
   page holds at most one closed glossary fold at the bottom (no second
   fold on unit pages). On main paths — headline cards, totals strips,
   ring lists, explanations, and the money flow — everyday names stand
   alone (*"Einnahmen"*, *"Ausgaben"*, *"Differenz"* instead of *"Saldo"*,
   and the same everyday income names in the money flow as on the income
   pages); official accounting names stand in tables, the glossary, and
   *"Für Fachleute"*, not in brackets beside the everyday name.
9. **Every number shows where it comes from:** the source stands as
   **one visible line** — document, page, state of the figure (including
   any applied supplement such as *"inkl. 1. Nachtrag"*), and link to the
   publisher's own file with the notice that it leaves malenter.de —
   while specialist details (frozen API addresses, unit metadata, method
   and data links, check and held-back notes) open under *"Für
   Fachleute"* (*"For specialists"*, `<details data-print-expand>`),
   with no raw web address in visible running text (Kyell, 2026-12-24).
   *Builder's choice (open for Kyell to confirm):* multi-document
   overview and trend source lines on `/` and `/verlauf/` list
   the documents read (naming applied supplements) with the publisher
   link and omit a single page number and single-year state because their
   figures span multiple documents and years.
   Release labels and release dates stand on `/daten/` (and
   in the machine files) rather than on every page, while document and
   figure dates stay wherever they are part of an answer (Kyell,
   2026-12-24). What a check found is said
   beside the table, and what is missing is said on the page.
   **Three-stage notice discipline** (Kyell, 2026-12-24): what changes
   the answer stands always visible at the figure (stage 1: *"geplant"*,
   *"vorläufiges Ergebnis"*, *"inkl. 1. Nachtrag"*, held-back warning
   when a total is incomplete); what explains only this figure or table
   folds into `<details data-print-expand>` attached to its picture or
   table and expands automatically in print (stage 2: rounding
   differences, exact-euro list sums, omitted `0 €` kinds, census-break
   text, corrections and supplement details); what holds everywhere
   stands **once on the method page** (`/methode/` / `/en/method/`),
   each topic under its own linkable `id` heading (`#internal-charges`,
   `#investments-loans`, `#explain`, `#units-across-years`, `#rounding`,
   `#truncated-labels`, `#per-capita`), and nowhere else (keeping inline
   links such as *"Investitionen"* and *"nach Aufgabe"* and amounts such
   as *"dazu interne Verrechnungen"*). Where the
   release corrected an entry of the original document (never called a
   misprint: a plan may hold two sets of figures)
   (`getCaveats`, `amend`, `refile`, or `zero_table`, grouped by cause `group_id`), each
   cause is collected **once per page** in one foldable form carrying
   *"berichtigt"* (*"corrected"*, never a `*` mark beside a number; a
   `zero_table` fold line states plainly what is shown instead — *"als
   0 € gezeigt"* / *"shown as €0"* — rather than a bracket `(0 €)`,
   Kyell, 2026-12-25): at
   most one disclosure **above** the picture/chart when the API reports
   that the rounded headline short form changed, and **below** the
   affected picture or table for all other causes on the page (causes
   concerning only a specific unit table stand directly below that table;
   Kyell, 2026-12-24). Opened (and expanded automatically when printed), it says
   in two or three sentences what was wrong and what that changes,
   followed by a four-column table (row, printed, shown, PDF page link —
   stacked vertically on narrow screens so nothing clips) and the link to
   the full list on `/daten/`, where every correction of a document
   stands open beside its held-back tables and their reasons;
   non-correction printed-total discrepancies use a separate disclosure
   (`data-whole-diff-disclosure`). Where an applied supplementary budget
   (*Nachtragshaushalt*, `Plan.supplements`) changes figures of a plan
   year, every standard view shows the figures in force; headline figures
   on `/` (result, income and expenses) and `/{year}/` (result, income,
   expenses and investments) carry *"inkl. 1. Nachtrag"* (*"incl. 1st
   supplement"*, with the matching ordinal) and show the originally
   adopted figure beside them in smaller type (*"ursprünglich …"* /
   *"originally …"*) **only on figures the supplement actually changed** —
   never on an unchanged figure, and never disturbing an annual-accounts
   year view (`/{year}/` shows the accounts result undisturbed when annual
   accounts are released). Where a supplementary budget leaves the result
   plan unchanged (for example changing only investments, borrowing, or
   commitment authorisations), `/{year}/nachtrag/`
   (`/en/{year}/supplement/`) states this in plain language directly from
   the data (*"Einnahmen und Ausgaben bleiben gleich; geändert sind
   Investitionen …"* / *"Income and expenses remain unchanged; investments
   …"*), omits the result diff table in favour of a prose summary of the
   unchanged totals, shows the financial-plan diff table and — where
   changed — a dedicated **commitment authorisations**
   (*Verpflichtungsermächtigungen*) table kept strictly separate from cash
   payments, and suppresses notices above unchanged result views,
   directories and cards. Where multiple years carry applied supplements,
   multi-year notices name every affected displayed year and link each
   year's `/{year}/nachtrag/` page without pulling in years whose displayed
   figure comes from annual accounts or a newer plan. A supplement is
   explained **once per page** (Kyell, 2026-12-24): at the headline
   figure *"inkl. 1. Nachtrag · ursprünglich …"* stays as above, and
   **below the ring** (or below the main chart/summary where a page has
   no ring) stands one closed foldable `<details data-print-expand>`
   line whose short summary counts the changed figures on that page
   (*"1. Nachtrag 2026: 14 Beträge auf dieser Seite sind geändert"*)
   and opens to show the dated explanation once, **every** changed
   figure of that page grouped by section in a four-column table
   (item, before, now, change — stacked vertically on narrow screens),
   and the links to `/{year}/nachtrag/` (`/en/{year}/supplement/`) and both
   official PDFs (expanding automatically when printed). Separate boxes
   above money flow, investments, comparisons and tables are removed;
   their heading or caption says *"inkl. 1. Nachtrag"* (*"incl. 1st
   supplement"*), never marking single table cells. Every supplement
   notice takes its before and after strictly from the same measure as the
   figures of the page or chart it stands on — both above the course and
   above the ring and per unit (for example interest paid on an interest
   topic, expenses on an expenses topic, income on an income topic, matched
   accounts or covered rows on an account-items topic); units whose
   displayed measure did not change are not listed. Wherever before and
   after round to the same short form, both stand in whole euros with the
   signed difference (one rule in one place, used by every notice), and a
   build-time check fails the build if any supplement notice prints two
   equal strings. For derived
   figures (`derived: true`, computed sums on intermediate levels, reviewed
   partial supplement pairings, or whole-budget totals whose changed figures
   cannot all be matched to the supplement's printed overall plan), the notice
   states *"berechnet"* (*"calculated"*) and never invents a printed
   supplement page; whole-budget totals, `gesamthaushalt` unit rows, and
   whole-budget kind rows whose changed figures equal the rows printed in
   the supplement's overall plan carry no `derived: true` and cite the
   printed page of those rows (`supplement_page`, and `page` where the
   original plan's own overall table was released), so `/{year}/nachtrag/`
   and `/en/{year}/supplement/` omit *"berechnet"* / *"calculated"* on all
   verified whole-budget rows (including `gesamthaushalt` in the list of
   changed units), display one source line directly below each overall table
   linking the supplement and original plan with their pages, and
   whole-budget notices (totals and kinds) link directly to the printed page
   of each available document; where an amount's `page` is null, the source
   line reads *"berechnet aus den Produkten"* (*"calculated from the
   products"*). Where a supplementary budget prints a unit by row only and
   drops its single accounts (`amounts` null with `replaced` entries),
   account-based topic and income-kind pages never sum an empty set to
   `0 €`: if the topic's items made up a dropped row in full in the original
   plan (difference 0 after zero items), the row's amount in force stands
   for them with one supplement notice and one clearly marked table of the
   original single accounts below; if they made up only part of the row,
   the topic has no figure for the year and shows the original amounts
   marked as original. Because the API delivers figures
   in force for every fiscal year, year-on-year comparisons use figures
   in force for both years by construction; any plan-vs-result
   comparison against a supplemented plan names it explicitly (*"inkl.
   1. Nachtrag"*). Where the release assigned a unit's product-framework
   code (`manifest.json` `assigned[]`) rather than reading it printed in
   the plan, that unit's page states this in one quiet line.
10. **The download is next to the figure,** the same data as CSV, and
    the page names the fixed newest-release address of the API that
    answers the same question (`/daten/aktuell/…`,
    `/daten/bevoelkerung/aktuell/…`, `/daten/finanzstatistik/aktuell/…`,
    answered by an internal `.htaccess` rewrite with status 200 and a
    short cache time, leaving immutable labelled addresses unchanged);
    where the release label is the point (`/daten/`, `/llms.txt`
    and the OpenAPI documents), both the fixed and the labelled addresses
    stand with one sentence saying which to cite; the assistant text
    briefs name the label in their head only (Kyell, 2026-12-24).
11. **The look is `arbo_design`:** neutrals, one colour for what can be
    clicked, the area's colour for where one is, data colours only
    inside charts; text at 7:1 contrast, non-text chart marks (ring
    segments, bars, flow bands) at ≥ 3:1 against their background and
    separated from neighbours by ≥ 3:1 contrast or a crisp separating
    stroke/gap in both themes (WCAG 1.4.11; chart frames and active
    column highlights stay on `--surface` rather than `--surface-2` so
    every slot keeps ≥ 3:1), touch targets of 44 px for primary controls
    and the ring's `↑` parent link and at least 24×24 px for every
    stand-alone action link (WCAG 2.5.8), a layout that works at 360 px
    and 320 px. Nothing may look like an official page of the
    municipality.
12. **Light and dark from the first version, light by default**
    (Kyell, 2026-12-17): the portal is light for every reader, whatever
    the device asks for, and a button in the header switches to dark and
    remembers it. Every chart takes its colours from the tokens, so it
    follows. The first version followed the device; shown on a phone
    set to dark, the portal looked like a different site from the one
    on the desk.
13. **German and English from the first version** (Kyell, 2026-12-17;
    updated 2026-12-22),
    built like the landing page: German at the plain addresses, English
    under `/en/`, every text of the interface from a catalogue per
    language and none written into a component. The six top-level
    product areas carry an English name from the instance's
    `instance.toml` (`[framework.areas_en]`) with the German name in
    brackets (`lang="de"`) on the ring, lists, tables, breadcrumbs and
    eyebrow; everything below them (product groups, products, line
    labels, document titles) stays German as printed and is marked
    `lang="de"` on English pages. Explanations and the
    glossary exist in both. In German both forms are written out. A
    version in easy language is a later step.
14. **A header that says where you are, a footer that holds the rest**
    (2026-12-17; updated 2026-12-22): every target keeps one canonical
    name across header, H1 (which may add a subtitle, or stand as a
    question under an eyebrow carrying the canonical name), breadcrumb,
    footer, 404 and body links — *Glossar* (*Glossary*), *Methode*
    (*Method*), *Quellen und Daten* (*Sources and data*), *Amtliche
    Statistik* (*Official statistics*), *Aufgaben A–Z* (*Tasks A–Z*),
    *Über die Jahre* (*Over the years*), *KI fragen* (*Ask AI*), and
    *Häufige Fragen* (*Common questions*). The header tells a reader on every
    page where they are (shared decorative three-wave brand mark beside
    the portal name — vertically centred with the other items and aligned
    to the content `.wrap` left edge at 1 280 px where width allows, with
    `public/favicon.svg` and build-generated `/apple-touch-icon.png` —,
    municipality, and the year control —
    with the active year and its status word at every width on year
    pages, or *Jahr wählen* / *Choose a year* outside a year) and holds
    what is needed from every page. On every page the header holds the
    closed list of all navigable years (plus, on year pages, up to two
    neighbour links carrying the target status word in their accessible
    name); each entry in that list carries the exact status word of its
    linked page (matching `<main data-basis>`), and the open list closes
    on Escape and on a click outside. On phones (375 px / 320 px), the
    open year menu sizes up to the remaining viewport height below the
    sticky bar (`calc(100dvh - 6.5rem)`), scrolls inside itself with
    `overscroll-behavior: contain` and scroll-edge cues when needed, and
    closes with a clear bottom border and stage shadow so no entry is
    cut off or visually collides with controls below. Both the desktop
    sticky header and the mobile sticky year bar use a ≥ 96 % opaque
    background (`--hh-sticky-bg`, 97 % `var(--surface)`) in both themes
    so scrolled headings and buttons never show through. In the desktop
    language switch (`LanguageLinks`), the current language renders as
    plain text with `aria-current="true"`, never as a self-link. Whether the figures are planned or
    actual is shown as text beside the year button at every width and
    chosen in the page's control bar, never as a control in the header.
    Its main navigation is identical on every page and in both the
    desktop header and the mobile menu, in fixed order:
    *Start · Aufgaben A–Z · Über die Jahre · Häufige Fragen* (English:
    *Home · Tasks A–Z · Over the years · Common questions*); the year button stays beside it.
    There is no compact nav mode (`data-nav-compact` is removed) and one
    uniform font size across every page; from 70 rem (1 120 px, the
    lowest measured width where all four entries fit alongside the year
    button with two neighbours and the longest status word in both
    languages) the desktop header stays on one line (`<= 72 px` tall),
    while between 48 rem and 69.99 rem it moves the main navigation
    links into the `<details>` menu so brand, menu button, year/status
    and language/theme tools stay on one single line (`<= 72 px` tall)
    in exact Tab order with zero wrapping. Neither the header nor the
    menu carries links to `/ki-fragen/`, `/glossar/`, `/statistik/`,
    `/daten/` or `/methode/`: each of those lives in the footer and in
    context where it is needed (*KI fragen* / *Ask AI* sits below the
    start page's first picture, beside the search and in the
    zero-results text of *Aufgaben A–Z*, on `/404.html`, and in the
    footer). Below 48 rem,
    the header stays at most two rows at 375 px and 320 px: row 1 holds the
    brand, a `<details>` *Menü* (*Menu*) — closing on Escape and on a click
    outside — holding the same main
    navigation entries, a divider with a quiet jump link *Weitere Seiten ↓*
    (*More pages ↓*, accessible name without arrow) that closes the menu
    and moves focus to `#footer-nav`, and the theme button at the bottom
    of the open panel (`.nav-tools` stays hidden below 48 rem), plus a
    visible language button (*EN* / *DE*, at least 44 × 44 px, carrying
    the full language name in its accessible name) beside *Menü* so
    switching language needs no menu tap and adds no third header row;
    row 1 scrolls away with the page, while row 2
    (`.header-context`, the year menu and status word, at most 48 px tall)
    stays sticky at `top: 0` with matching `scroll-margin-top` on `#bild`
    and headings (`<header>` uses `display: contents` below 48 rem so
    `.header-context` sticks across the whole document while carrying an
    explicit `role="banner"` for older Safari/Firefox builds). Visual
    reading order and Tab order match on every width: the year menu
    precedes language and theme on desktop and stays reachable within 6
    tab stops on a phone. One
    footer navigation, directly reachable via a second skip link,
    arranges every destination once with its single canonical name (no
    colon additions, no duplicate targets, and data-independent so a new
    release label or release date never alters unrelated pages; neither
    the footer nor the print line names a release label or release date
    — `"Quellen und Daten"` leads to `/daten/`, which does — and the
    footer links `/daten/aktuell/LICENSE.txt`; Kyell, 2026-12-24) in
    three groups whose group labels are `<p>` elements linked to their
    `<ul>` via `aria-labelledby` (no `<h2>` in the footer content
    outline): understanding the budget (start, common questions once
    present, Ask AI, tasks A–Z, over the years, official statistics when
    configured, glossary, method), using the data (sources and data,
    data licence linking to its licence text, `/daten/aktuell/LICENSE.txt`,
    source code), and project and legal (project site, legal notice,
    privacy, accessibility, report an error or barrier). On every
    page, the last entry of a breadcrumb trail is plain text
    (`aria-current="page"`), never a self-link; no two links on a page
    share an accessible name for different targets or purposes (evidence
    links on `/{year}/nachtrag/` carry a visually hidden unit or
    statement suffix, and repeated per-file licence links on `/daten/`
    are bundled into each download block's intro); on unit pages, the second
    lens trail renders as one compact line (*"auch erreichbar über: …"* /
    *"also reachable via: …"*). Wide tables place their visible caption
    outside the horizontal scroller so headings do not scroll off
    screen, either marking the duplicated caption text
    `aria-hidden="true"` beside a single `sr-only` `<caption>` inside
    `<table>`, or linking a visible caption that holds inline glossary
    triggers via `aria-labelledby` without a duplicate `<caption>`, so
    each table's accessible name appears once in the accessibility tree
    while leaving interactive glossary links and notes accessible. In
    print (`@media print`), tables inside closed `<details>` folds and
    folded notes on corrections, supplements, and what a figure leaves out
    (`[data-print-expand]`) appear automatically via CSS `::details-content`
    where supported, with a small `beforeprint`/`afterprint` fallback that
    opens and restores those folds on browsers without `::details-content`
    (leaving glossary `.term-notes` folds closed).
15. **One node in the middle for where the money comes from and where it
    goes** (2026-12-17; updated 2026-12-18): on a year's root page (`/{year}/`,
    `/{year}/plan/`), a flow picture places ordinary income by kind on
    the left — sorted by amount descending with *"sonstige Erträge"*
    last, each band linking to the matching part of the income drill-down
    (`/{year}/einnahmen/{kind}/#bild` where printed accounts exist, else
    its anchor on `/{year}/einnahmen/`) —, ordinary expenses as one node
    in the middle, and expenses by task area on the right (or, where a
    year's root shows annual accounts, ordinary expenses by kind on the
    right with one sentence saying that annual accounts give no task
    breakdown), with a shortfall (*"Nicht gedeckt vor Zinsen"* / *"Not
    covered before interest"*) or surplus band keeping both sides equal,
    one line below the picture naming the year's result with its word
    (*Überschuss* / *Fehlbetrag* / *ausgeglichen*) and linking to the
    bridge *Von den Einnahmen zum Ergebnis*, and one closed `<details>`
    disclosure below holding the full statement by kind as one table with
    its CSV download (no separate by-kind section; on a year's task root,
    "Was steckt dahinter?" omits expense composition and coverage, which
    the flow picture already shows, and each task area's own-income /
    general-funds split stays on its band's accessible name, `<title>`
    and focus/tap tooltip rather than a second open table). Selecting or
    hovering a band fades only the sibling bands and bars, never the
    diagram's lettering, and the detail tooltip stays open while the pointer
    moves onto it and closes on Escape. Only linked
    `<a>` bands carry `tabindex="0"` and an `aria-label`; non-linked
    `<g>` bands and the middle node carry neither `tabindex` nor an
    unroled `aria-label` (keeping their `<title>` tooltip). On phones
    below 48 rem, whenever narrow bands fall back to number keys (`5 →`,
    `6`, `13 →`) in the vertical SVG, a visible legend directly below
    the diagram maps each number key to its swatch, name (linked where
    applicable) and amount. Every band
    enters or leaves the single middle node — no band runs directly from
    a kind of income to a task — because general municipal income (taxes,
    general grants) is not tied to a single task (*Gesamtdeckungsprinzip*).
16. **One thing, one colour** (2026-12-18; refined 2026-12-19): colour names
    what a thing is, never its rank in a sorted list, and two different things
    never look alike. `src/lib/colours.ts` is the only place that maps a node
    to a slot and shade, and `src/styles/chart-colours.css` is the only file
    outside `styles/arbo/` referencing `--arbo-chart-*`:
    1. *A task area's colour is fixed by its framework code, and every slot
       pair stays distinct in both themes.* The top-level node with
       one-segment code `n` takes slot `n` across every year, basis, lens
       page, chart and language. Every pair of chart slots `1–8` differs by
       at least ΔE_OK 0.10 (OKLab Euclidean distance) in both light and dark
       themes while keeping ≥ 3:1 contrast against the background (in dark
       theme, blue slot `1` and aqua-teal slot `3` are re-spaced apart in
       `chart-colours.css`). Area 6 (*Zentrale Finanzleistungen*) uses crimson
       rather than emerald green so `--hh-income` stays the sole green across
       the portal (ΔE_OK ≥ 0.12 and a clear hue difference). A top-level node
       without a code ("Ohne Zuordnung") takes its own distinct warm-stone
       neutral (`unassigned`, `--hh-unassigned`, at least 3:1 against
       `--ground` and `--surface` in both themes) paired with a neutral dot
       pattern over `--surface` so it stays visually distinct and at least 3:1
       against every adjacent solid area colour. The combined "Übrige" ring
       segment (`other`, `--hh-other`) uses its own lighter grey in light
       theme and quieter slate in dark theme — differing by at least 8 OKLab L
       points from every shade step — paired with fine diagonal stripes
       (`--hh-other-stripe`) and a crisp border so it clears ≥ 3:1 contrast
       and reads unmistakably apart from every named segment; when small
       top-level areas (< 2 %) fold into that ring segment, each area's own
       list swatch, bar and flow band keep its fixed slot `n` while its list
       row pairs its swatch with a small `--hh-other-stripe` ring next to it
       (in ring mode) and carries the ring-only text note (*"in der Grafik
       unter „Übrige“"* / *"grouped under “Other” in the chart"*).
    2. *Everything below an area carries the area's hue* in five lightness
       steps by rank (darkest step no darker than L 32 % in light theme so
       swatches stay recognisable as the area's hue, each shade at least 3:1
       contrast against `--ground` and `--surface` in both themes, adjacent
       shades at least 8 OKLab L points apart, with a precomputed plain sRGB
       fallback declared before every `oklch(from …)` rule for older
       browsers). More than five siblings fold into "Übrige" (with n ≥ 2) so
       no two named segments on one ring share a colour; in bar mode each row
       keeps its small segment colour swatch beside its name; the highlighted
       outer context arc uses the area's base colour.
    3. *A chart about one area, group or unit is drawn in that area's
       colour; a chart about the whole budget in a neutral* (`--hh-whole`,
       backed by `--arbo-cat-slate`): overview year chart, root trend
       chart, flow middle bar and by-kind expense bands.
    4. *Income has one colour of its own — the sole green —* that no task
       area uses (`--hh-income`, slot 8, differing from every area slot
       including area 6 by ΔE_OK ≥ 0.12 and a clear hue step), in the flow
       picture, the unit chart, in shades of `--hh-income` (`shade-1..5`,
       never task-area slots `1–6`) on the income overview and income-kind
       account drill-down pages, for incoming payments (investing receipts
       and borrowing) in investments-and-loans charts (paired with
       `--hh-whole` for investing outflows and loan repayment — no new
       hue), and for revenue indicators and local tax rates on
       `/statistik/` (paired with `--hh-whole` for debt and spending,
       actual years `.is-actual`, no new hue).
    5. *The "Nach Zuständigkeit" (by department) lens is not a task
       classification and takes no area colour:* a five-step neutral ramp of
       `--arbo-cat-slate` capped at five named segments per ring (more than
       five departments fold into "Übrige" with n ≥ 2), never slots 1–8.
       Every named segment on one ring is distinct (≥ 8 OKLab L points apart),
       and "Übrige" (`--hh-other` + fine stripes) differs from every named
       segment by ≥ 8 OKLab L points.
    6. *Actual, planned and planning are never hues, always the same
       texture* across every chart and legend from one catalogue entry:
       filled (`.is-actual`, "tatsächlich (gefüllt)"), outline
       (`.is-plan`, "geplant (Umriss)"), dashed outline (`.is-planning`,
       "Finanzplanung (gestrichelt)"). Wide shortfall/surplus hatching stays
       in the flow picture — shortfall (*"Nicht gedeckt vor Zinsen"* / *"Not
       covered before interest"*) uses its own neutral token `--hh-shortfall`
       (dark anthracite in light theme, bright cool neutral in dark theme,
       hatched over `--surface`, ΔE_OK ≥ 0.10 from area 4 brown and every
       other chart slot and ≥ 3:1 hatched contrast in both themes); warm-stone
       dots mark `unassigned`, and fine slate stripes mark combined "Übrige".
    7. *Held-back (`⚠`) and corrected (`*`) marks use named semantic
       tokens* (`--hh-held-back` from warning, `--hh-corrected` from info
       in light theme and distinct in dark theme from every chart slot by
       at least 15 points of lightness or 60° of hue).
    8. *Forced colours (`@media (forced-colors: active)`) live in one shared
       block in `chart-colours.css`*: chart lettering adopts `CanvasText`
       (`LinkText` for linked SVG labels), while legend swatches and chart
       areas keep their colour (`forced-color-adjust: none`) and gain a
       crisp `CanvasText` edge.

## Three ways through one budget

The same amounts, sorted three ways, like the lenses of the federal
portal and USAspending:

| Lens | Sorts by | Why |
|---|---|---|
| **By task** (the default) | The state's product framework: six product areas, their product groups, the municipality's products | The same in every municipality of the state, stable across a municipality's reorganisations, and so the key for comparing years and neighbours |
| **By department** | The municipality's own budgets, as the plan prints them | How the administration and the council read it |
| **By kind** | The rows of the plan: taxes, grants, staff, goods and services, interest | "Where does the money come from", "what is it spent on", across all tasks |

The framework's product areas are, from the state's rules *(from
memory, to be checked against the rules before they are written into a
code list)*: central administration; schools and culture; social
affairs and youth; health and sport; shaping the environment; central
finance.

## The views

| View | Address (German; English under `/en/`) | Shows | Milestone |
|---|---|---|---|
| **Overview** | `/` | Stands above the years (header carries the neutral *Jahr wählen* / *Choose a year* menu, including planning years as plain text under a separator; updated Kyell, 2026-12-24): H1 (with *Quelle ↓* jump link to `#quelle`) → *Ausgaben · Einnahmen · Investitionen* bar (each a link into the newest plan year) beside one `<form method="get">` search field leading to the newest year's directory `?q=` without JavaScript → picture block of the newest plan year comes first (centered ring wholly inside 1 280 × 900 px and starting inside 375 × 812 px, with answer sentence and *Kreis \| Balken* switch above, one quiet per-resident line directly below the ring above the bar-free ranked list, one-line supplement notice where supplemented, explainer in the closed "Was zählt hier mit?" fold, the *Aufgaben A–Z* prompt, *"Lieber fragen?"* with pill-styled *KI fragen* / *Ask AI* button, and link to the full year page) → the two overview cards follow below it (newest budget year planned first, newest actual result beside it; both showing *Einnahmen*, *Ausgaben*, *Ergebnis* with *Überschuss* / *Fehlbetrag* / *ausgeglichen*, uniform *"je Einwohnerin und Einwohner"* / *"per resident"* second lines, any remainder line such as *"dazu Zinsen: …"*, planning link on the plan card, and result/expenses comparison on the result card) followed by one quiet prototype line → compact *"Schulden laut amtlicher Statistik"* card naming total debt beside per-resident debt, the direction with an earlier year from the unbroken tail (e.g. *"gestiegen (2019: 9,6 Mio. €)"*), and linking straight to `/verlauf/#schulden` (`/en/trend/#schulden`) (Kyell, 2026-12-24) → where configured, *"Häufig gesucht"* / *"Frequently searched"* row of at most 8 featured topic links in curated order → neutral `--hh-whole` year chart across all fiscal years showing totals including planning years after plan years as dashed `.is-planning` outlines without links (clickable columns and tick labels for navigable years, one sentence explaining financial planning with glossary link, one concise line where `[accounting]` is configured in `instance.toml` explaining why years before the switch from *Kameralistik* to *Doppik* are not comparable with inline `Term` popovers, closed `<details>` table carrying totals and a per-resident column, linking *"Über die Jahre"* to `/verlauf/`) → source block (`#quelle`) naming every plan and accounts read with links to the original document, `/methode/`, `/daten/` and CSV download, per-resident attribution note and a closed glossary fold (no *"Weiterführende Seiten"* block, as the footer carries the same links) | 1, per resident with 2 |
| **A year** | `/{year}/`, `/{year}/plan/` | The root level under the lens by task (the best figure known without `/plan/`, planned figures under `/plan/` where they differ from `/{year}/`, otherwise a redirect to `/{year}/`), following the fixed level-page anatomy: trail, H1, totals strip (*Einnahmen*, *Ausgaben*, *Ergebnis* with *Überschuss* / *Fehlbetrag* / *ausgeglichen*, exact amount in `title`, per-resident second line, compact inline *"Kreisumlage …"* and *"Zinsen …"* links to the income page's levy and interest anchors `#kreis-und-land` / `#zinsen` where present, correction notices directly above it) and one unified control bar (*Zeige*, *Zahlen*, *Gliederung*; current choice as text with `aria-current`) → picture (`#bild`, headed *"Wofür? Die Aufgaben {year}"* with *Über die Jahre* link at its caption, answer sentence and *Kreis \| Balken* switch directly above the centered ring; on split-basis years both totals with their words in the ring centre and the split note below the list), bar-free ranked list below (plan/previous-year deviations in `subLabel`, closed "Was zählt hier mit?" fold, closed comparison table with CSV and plan/previous-year `LeadCompare` lines rendered from `getComparisons`, and per-resident attribution note) → flow picture (rendered from `getFlow` with its release-time euro check stored in `published.haushalt_flow_check`: clickable income bands sorted by amount with *"sonstige Erträge"* last, shortfall *"Nicht gedeckt vor Zinsen"*, result line linking to the bridge, and one closed full-statement table with CSV and *"Rundungsdifferenz"* note where rounded rows differ from printed totals) → "Was steckt dahinter?" (change and bridge only on the task root; internal charges only in the bridge, which labels its interest step *"Zinsen (netto)"* and shows gross interest received and interest paid in its closed table alongside a compact step chart and links to `/{year}/investitionen/`) → **Laufende Zahlungen im Vergleich zum Ergebnis** (Kyell, 2026-12-25: operating payments with one sentence comparing accrual result and operating cash balance — distinguishing annual accounts, provisional result, and plan, and never saying equal sums differ — both sums, and a closed `<details data-print-expand>` table + CSV with no hardcoded row numbers on summary rows and no picture; plus *"Alle Zeilen des Gesamthaushalts"* / *"All lines of the whole budget"* linking to the whole-budget unit page, and where `getAccounts.checks.previous_year.matches` is `false`, one restatement line below the totals naming what the later annual accounts report) → **Investitionen und Kredite** (never mixed into the ring of running expenses: compact chart in `--hh-income` and `--hh-whole` with `.is-actual` / `.is-plan` texture, investing balance, closed `<details>` exact five-row table with CSV, absent figures as *nicht ausgewiesen* / *not reported*, one sentence explaining result plan vs financial plan with glossary link, and link to `/{year}/investitionen/`) → source → one closed glossary fold; inline `Term` popovers at the first occurrence per section and everyday words (*Einnahmen*/*Ausgaben*) throughout with technical terms once in brackets | 1 |
| **Investments and loans** | `/{year}/investitionen/` (and `/{year}/plan/investitionen/` where it differs, otherwise a redirect; English `investments`) | Dedicated per-year page for investing payments in, investing payments out, investing balance, new borrowing and loan repayment (verbatim from annual accounts `accounts.financial` or root `financial`, never summed across nodes, never passing planned figures off as actual when accounts omit the financial statement): control bar with the three-way *Zeige* group (*Ausgaben · Einnahmen · Investitionen* / *Expenses · Income · Investments*, matching `/{year}/` and `/{year}/einnahmen/`) and basis switch where distinct, inline `Term` popovers on its explanatory text, chart (`--hh-income` and `--hh-whole`), one quiet per-resident line directly below the chart for investing payments out (where `>= 1 €`, nothing for borrowing or repayment, plus one per-resident attribution note below), closed `<details>` exact table with CSV download, a unit breakdown *"Wofür wird investiert?"* rendered from `getInvestments` (with its release-time units-vs-root check stored in `published.haushalt_investment_check`) listing every unit with investment payments > 0 sorted descending (area colour swatch, amount, share, link to unit; units below 1 % folded into one closed `<details>` *"weitere {n} Vorhaben"*, matching the page investment total to the euro), closed `<details>` breakdown by printed payment kinds (`financial_kinds`) where present, and on annual-accounts years with non-zero carried-over authorisations (`role: carryover` of `getAccounts`, Kyell, 2026-12-25) one line and a closed `<details data-print-expand>` list + CSV covering both financial and result rows (emitting leaf items only when a row is itemised so no amount is doubled, zero is said nowhere, and no sum is invented when the accounts print none), links back to `/{year}/` and to `/verlauf/#investitionen`, source block and glossary fold | 1 |
| **Supplementary budget** | `/{year}/nachtrag/` (`/en/{year}/supplement/`, built for navigable plan years with applied supplements) | Dedicated before-and-after view for a year's applied supplementary budget(s): two-sentence plain-language explanation, supplement document title, date, pages and link beside the original plan, overall result plan and overall financial plan before and after (with difference and CSV download), and every changed unit (before, after, difference, source page or *"berechnet"*) sorted by size of change with links to each unit page; linked from `/{year}/`, every supplement notice, `/daten/`, `/methode/` and `/llms.txt` | 1 |
| **Income** | `/{year}/einnahmen/`, `/{year}/einnahmen/{kind}/` (and `/{year}/plan/einnahmen/[{kind}/]` where it differs, otherwise a redirect; English `income`, `taxes` / `transfers`) | Where the money comes from, rendered from `getIncome` (`/v1/budget/{ars}/income/{fiscal_year}`) using the same ring/bars picture (`LevelExplorer`) in shades of `--hh-income` (never task-area slots): ordinary income kinds sorted descending with *"Sonstiges"* last, showing plain everyday names first (*Steuern*, *Zuweisungen und Zuschüsse*, *Gebühren und Beiträge*, *Mieten und Verkäufe*, *Erstattungen*, *Sonstiges*) with the official printed term beside or below them and zero ellipsis-truncated ring labels from 320 px upwards, plus one at-a-glance preview line of the largest accounts and amounts under each kind and a one-line note when non-cash or internal-charge accounts dominate (`> 50 %`). All state chart-of-accounts metadata (`02_Kontenrahmen_2023_S-H.pdf`, source per entry, never by municipality) lives in `packages/haushaltsrecht/src/haushaltsrecht/account_chart.py` and reaches the portal via the API (`display_label`, `label_truncated`, `cash_effect`, `cash_effect_code`, `chart_source`): marking non-cash accounts (release of provisions, special items, write-ups) and internal charges (internal rent `4411009`), expanding known unambiguous abbreviations (marking 50-character printed cuts with `"…"` and noting on the page that the plan cuts them there, without completing by guess), and rendering empty printed labels as *"Konto {item} (im Plan ohne Namen)"*. For annual-accounts years carrying single-account `items`, every income kind opens from the annual accounts with result, updated plan, difference, PDF page, total row, single rounding note and CSV download. In plan years, income-kind pages show the **whole budget's** amount as their figure (matching the overview to the euro, with one quiet per-resident line directly below the ring above the list where `>= 1 €` and one per-resident attribution note) and list the central accounts alongside other contributing leaf units (pre-computed and checked against the printed row during `haushalt release`, with null cells never shown as `0 €`; accounts-only annual-accounts years without items never pass off planned accounts as actual; supplementary-budget dropped items and § 6 Abs. 1 Nr. 1 GemHVO preliminary-report tax overview fallbacks resolved by `getIncome` and cited as *"laut Vorbericht des {ordinal} Nachtrags {year} (Seite {page}), auf 1.000 € gerundet"*). Followed by a multi-year per-item course (`ItemsYearsCourse`, sparkline cards + closed exact year-by-year table and CSV across all released annual accounts and plans) whenever items span ≥ 2 years. Below the income overview picture stands one short section *"Was {municipality} an Kreis und Land abgibt"* (`#kreis-und-land`; English *"What {municipality} pays out to the district and the state"*, `#district-and-state`) rendered from `IncomeView.levies` (transfer-expense accounts with district levy identified strictly by statutory account number `5372*`, amount and share of the year's taxes, plus *"Zinsen für Kredite"* `#zinsen` / `#interest` showing total gross interest across all units, omitted silently when a plan holds none) | 1 |
| **Expenses (annual accounts)** | `/{year}/ausgaben/{kind}/` (`/en/{year}/expenses/{kind}/`, built for annual-accounts years with expense `items`) | Opens from the right-hand expense-kind bands of the annual-accounts `BudgetFlow` and from the `AccountsKinds` table on `/{year}/`, using the same plain-first / official-second names, chart-of-accounts non-cash and internal-charge markings (`5231009`, `57*`, `505*`–`507*`, `547*`, `5494`, `5498`), label expansions, ring/bars picture (`LevelExplorer` in neutral `--hh-whole` shades, with one quiet per-resident line directly below the ring above the list where `>= 1 €` and one per-resident attribution note), exact table (result, updated plan, difference, PDF page, total, single rounding note, CSV download) and multi-year course (`ItemsYearsCourse`) | 1 |
| **Explore** | `/{year}/aufgabe/{node}/`, `/{year}/amt/[{node}/]` (and `/{year}/plan/…` where it differs from the standard address, otherwise a redirect to it; English `task` / `department`; `/{year}/aufgabe/` redirects to `/{year}/`, and any `/amt/{node}/` or `/department/{node}/` whose unit has a unit page with matching main amounts redirects directly to `/{year}/[plan/]einheit/{slug}/`, Kyell, 2026-12-24) | Same fixed level-page anatomy without the flow picture, headed *"Woraus besteht „{name}“?"* below root (on `/…/amt/`, lens label *Nach Zuständigkeit* and department-root H1 from `[framework.department_heading.<lang>]` in `instance.toml` — for Malente *"Welcher Sachbereich verantwortet {year} wie viel?"* —, the control bar holds *Gliederung* on root, one sentence below the list explains that departments are not yet linked across years, and "Was steckt dahinter?" keeps all four parts including composition and coverage); any task node covered by a curated topic in `getTopics` links to that topic, names the topic's total in the page's own basis (planned on `/plan/` views, actual on actual views, or naming the basis when only the other exists), and states why the amount differs (Kyell, 2026-12-24); after "Was steckt dahinter?" one compact line shows the level's own investing and loan figures verbatim and links to `/{year}/investitionen/` | 1 |
| **A unit** (area, group, product) | `/{year}/einheit/{slug}/` (and `/{year}/plan/einheit/{slug}/` where it differs, otherwise a redirect; English `unit`) | Primary breadcrumb trail (department trail first when the unit lives only under *Nach Zuständigkeit*, last entry as text) plus one compact *"auch erreichbar über: …"* / *"also reachable via: …"* line for the second lens, linking every department ancestor straight to its remaining address (Kyell, 2026-12-24); plain-language eyebrow (*"Produkt im Bereich …"*, plain level words from `[framework.level_names.<lang>]` in `instance.toml`, with key and framework code moved to the source block); the same totals strip (*Einnahmen*, *Ausgaben*, *Ergebnis* with its word, per-resident second line where `>= 1 €` and one attribution note below, quiet bridging line when `income − expenses` differs from `result`), with ancestor correction summaries directly above it where descendant department units carry corrections; on 0 € units whose task is proven in an archived official document to lie outside the core budget, one documented sentence from `[[outside_core_budget]]` in `instance.toml` citing document and page; any unit covered by a curated topic in `getTopics` links to that topic, names the topic's total in the page's own basis (planned on `/plan/` views, actual on actual views, or naming the basis when only the other exists), and states why the amount differs (Kyell, 2026-12-24); where the department page for this unit redirects here (matching main amounts), a parts picture block (`#bild`, `LevelExplorer` with `↑` link up in the department grouping and each child's level, key and code, children supplement notice, closed `CompareTable` or unavailable note, `LeadCompare`, held-back warning in the source block, and A–Z directory prompt) stands first, followed by the ring/bars picture block (`#bild-arten`, or `#bild` on leaf units and non-redirected units, with the answer sentence and *Kreis \| Balken* switch directly above the ring) broken down by kind of ordinary expense, any non-tautological share sentence (omitting 100 % parent or whole-budget tautologies while keeping real `< 100 %` parent shares even when parent and unit share a name), and a quiet one-line notice where `manifest.json` `assigned[]` records that its product-framework code was assigned rather than printed; "Was steckt dahinter?" with internal charges in the bridge *Von den Einnahmen zum Ergebnis* (step chart + closed six-row table, linking to `/{year}/investitionen/`); one compact line with the unit's own investing and loan figures linking to `/{year}/investitionen/`; the rows of its plans with every column the source plan prints (marking the view's column in tables and chart, visible table captions outside the horizontal scroller, CSV downloads as compact `data:` links (percent-encoded only where required, keeping zero extra `.csv` files and no-JS operation), and non-total rows that are zero in every column folded behind *"Auch leere Zeilen zeigen (n)"* / *"Show empty rows too (n)"* without JavaScript — plus closing rows 23 and 24 with their printed names, folding together under the empty-row rule when both are 0 in all columns, Kyell, 2026-12-25); on a whole-budget unit (`is_whole_budget: true`, Kyell, 2026-12-25), where annual accounts exist for that year the default view follows the year's page: headline, totals, accounts waterfall, accounts investments line, `<SourceNotice>`, and statement tables (`Gesamtergebnisrechnung` / `Gesamtfinanzrechnung`, including printed summary totals from `AccountsSummary`, skipping `unfilled` columns, printing non-zero `carryover` only, and omitting any fabricated check verdict) come from the annual accounts while the plan's rings, ring/bars switch, *"Die Teile im Vergleich"* + CSV, column chart, sub-unit links, held-back list, and plan tables (*"Gesamtergebnisplan"* / *"Gesamtfinanzplan"* / *"Overall result plan"* / *"Overall financial plan"*) stay on the page labelled with their plan basis and split-difference sentence where parts differ from the accounts total; linked from `/{year}/` and `/daten/`; shows one compact carryover line listing every non-zero carried-over amount once (itemised and row-level; single-unit carryover lines wait for per-unit carryover data in the API) and any previous-year restatement line directly at the totals; the source block with key, framework code, page and column; the check's verdict (on plan tables); inline `Term` popovers per section and one closed glossary fold at the bottom | 1 |
| **Tasks A–Z** | `/{year}/verzeichnis/` (`/en/{year}/index/`) | Every node and unit of the fiscal year across both lenses (deduplicated by slug) in alphabetical order without JavaScript (updated Kyell, 2026-12-24): progressive-enhancement live search field (hidden without JavaScript, pre-filled from `?q=` when reached from the start page's search form; filters by name, code, unit key, validated `[[unit_synonyms]]` and municipality-specific `[[search_hints]]` from `instance.toml`, curated topic synonyms, generic budget shortcuts for taxes, investments, supplementary budgets, surplus/deficit and plan-vs-actual deviation, and matching question shortcuts on `/fragen/#<anchor>`, announcing hit counts via `aria-live="polite"`, keeping keyboard focus on Escape and Clear, listing matching curated topics first, and stating plainly when a searched subject is not itemised in the budget) with a *KI fragen* / *Ask AI* link beside the search box and zero-results links to *Häufige Fragen*, *Amtliche Statistik* (when configured), *Glossar* and *KI fragen*, area colour swatch (`nodeColour`), name (`lang="de"` on English pages; top-level areas show English name with German in brackets), visible disambiguation when names collide (area, *"Gebäude"* / *"Building"* from `UnitRef.building_for`), *"umgezogen"* (*"moved"*) badge on 0 € forwarding units (`UnitRef.moved_to`) linking directly to the new unit, plain-language kind from `[framework.level_names.<lang>]`, amount (or *nicht ausgewiesen*), link, a keyboard skip link jumping over the A–Z jump marks directly to `#dir-entries`, A–Z jump marks and area colour legend; linked in the main navigation and mobile menu (*Aufgaben A–Z* / *Tasks A–Z*) on every page, below every picture block, on `/404.html` and in the footer | 1 |
| **Common questions** | `/fragen/` (`/en/questions/`) | Static entry page without client-side scripts, charts, search, filters or `FAQPage` markup: short plain-language introduction (at most five sentences covering what a budget is, running operations vs investments and loans, and planned vs actual), *KI fragen* / *Ask AI* link at top and bottom (and a link back from `/ki-fragen/`), up to 15 ordered resident questions with stable `#<id>` anchors (including *Kassenbestand* / *cash balance* directly behind *Schulden*, and naming *Übertragene Ermächtigungen* / *carried-over authorisations* on investments, Kyell, 2026-12-25; glossary explains *Kassenbestand*, *Kassenkredit* and *Übertragene Ermächtigungen* in one sentence each, and briefs + `/llms.txt` use the same words), and one closed page-level glossary fold (`TermNotes`) at the bottom matching the site-wide glossary invariant. Every answer puts its build-time figures first (at most four figures in the headline line, with year and status, computed by the exact same functions as the target pages; no figure, year or unit code in copy; questions or sub-parts lacking instance data are omitted so e.g. Q11's question text and answer name only the parts the instance holds; which topic id from `getTopics` or framework codes answer each slot lives in one validated `[questions]` table in `instance.toml` so no framework codes or search words stand in package code and any unmatched entry ends the build naming it), followed by one or two plain sentences under 20 words without filler and one destination link per answer (one per topic on Kitas/Schulen; English links carrying German unit/group names marked with `lang="de"`). Specifically: Q2 answers with the newest audited year (and same-scope per-resident figure where the API carries it) and the last planned year (naming the short-term cash-loans part under the plan condition; question adapted to match what the answer says, omitting the plan half when the final planned year lacks a part or crosses a schedule break) from the same shared `buildCoreDebtSummary` function as `/verlauf/#schulden` and the compact assistant briefs whenever `getSchedules` carries audited core-budget debt (Kyell, 2026-12-25), falling back to official statistics and `prepareInvestmentsSummaryModel` (borrowing and repayment of the featured year) when no schedules exist; Q6 gives both childcare and schools with their positive subsidies in the headline line from `getTopics` and one link per topic (omitting subsidy text when own income is unreported or covers expenses); Q8 names the last unbroken property-tax rate change via `buildCombinedTaxRates` and `computeUnbrokenTail` (never comparing across a documented break: when no change occurred after the latest break, states only the post-break rate since the break year with no direction word in the question; leaves reasons unnamed and drops *"steigt"* / *"rising"* on a cut); Q10 adds whole-budget staff costs from the plan's expense kinds alongside administration and council (honouring both `{ topic }` and `{ codes }` targets); Q12 answers the reserves half with `#ruecklagen`'s exact `answerSentence` and links to `/verlauf/#ruecklagen` whenever `#ruecklagen` exists (keeping the municipal-works half as an honest no, while `/methode/` under *"Was noch fehlt"* narrows the gap to the full balance sheet; without schedules both pages stay unchanged); Q14 directs formal budget objections to *"nur die Gemeinde"* (*"the municipality"*) without naming a municipality in copy. The five honest-no gaps (reserves and balance sheet — or full balance sheet when `#ruecklagen` exists —, staff plan, municipal works, comparison with other municipalities, reasons for changes) come from one single source (`src/lib/data-gaps.ts`) shared with `/methode/` under *"Was noch fehlt"*. Linked from the main menu (fourth and last entry), footer, start page after *"Häufig gesucht"* (below *"KI fragen"*), directory zero-results and non-unit search hits, `/ki-fragen/`, `/404.html` and `/llms.txt` | 1 |
| **Topics** | `/{year}/themen/{topic}/` (`/en/{year}/topics/{topic}/`), `/themen.json` | Curated everyday topics configured as data in the instance's `topics.toml` (German and English name, description, `measure` `"expenses"`, `"income"` or `"interest"`, synonyms, framework codes, unit names, optional `items` account-line selectors with `items_group_rest`, and optional `featured` flag), validated at release time (`haushalt release` aborts before commit on any dead code, unit-name or `items` selector) and delivered via `getTopics` (`/v1/budget/{ars}/topics.json`) so the portal never reads `topics.toml` or aggregates topics itself; topic resolution and `LevelExplorer` omit `0 €` parts so no topic page renders a `0 €` / `0,0 %` part while unreported `null` parts stay visible as *nicht ausgewiesen* / *not reported*, and equal-name parts in topic charts keep their distinguishing qualifier readable instead of truncating to identical prefixes (no municipality, account number or account name in code): for task expense topics, a three-card totals strip showing expenses, own income and municipal subsidy (`Zuschuss = expenses − income`) with a plain-language summary sentence and per-resident lines; for `"interest"` topics (whole-budget loan interest), gross interest paid, interest income, net interest with a one-sentence explanation matching the start page's net figure, a prominent link to `/{year}/einnahmen/#kreis-und-land` where that section exists, and every unit paying interest > `0 €`; for account-line `items` topics (levies and taxes/grants), individual printed accounts with amount and share (grouping remaining accounts into *"Sonstige"* / *"Other"* when `items_group_rest` is set; where a supplementary budget drops a row's single accounts while the newest supplement's preliminary report in `getTaxOverview` covers them (or covers key grants beside an unmapped catch-all line), those rows display the single taxes, key grants (beside a marked calculated remainder) and levies in force with *"laut Vorbericht des {ordinal} Nachtrags {year} (Seite {page}), auf 1.000 € gerundet"* while preserving the partial plan's exact printed row totals), a prominent link to `/{year}/einnahmen/#kreis-und-land` or `/{year}/einnahmen/steuern/` where the target section or drill-down exists, unit provenance, and a multi-year per-item course (`ItemsYearsCourse`) across released plans with plan and planning years marked. Where a supplementary budget drops a row's single accounts (`amounts` null with `replaced` entries) and no tax-overview match covers them, if the topic's items made up that row in full in the original plan (difference 0 after zero items), the row's amount in force stands for them — showing the ring and list by row with one supplement notice (never repeating the dropped-item sentence per account) and the original single accounts below in one clearly marked table (*"Ursprünglicher Plan, einzeln; der Nachtrag nennt nur noch die Summen"* / *"Original plan, item by item; the supplementary budget reports totals only"*); where they made up only part of the row, the topic has no figure for the year (stating in words that the supplement no longer prints it singly, with the original amounts marked as original). Absent is never `0 €`, and a build-time check fails if any topic page would print `0 €` as its headline while the unit's own total is not `0 €`. Every topic carries the *Kreis \| Balken* switch directly at the picture, `LevelExplorer` parts list, a side-by-side plan-and-result table directly below the hero totals wherever `getTopics` carries both `planned_eur` and `actual_eur` for the year (never computing a difference on the client and never guessing provisional vs final without API basis metadata), a plain-language note below the parts list stating that the budget gives no figures for individual villages or districts (Kyell, 2026-12-24), and an honest multi-year course (`YearsOverviewChart` plus closed `<details>` exact table and CSV carrying own income and subsidy for expense topics, interest income and net for interest topics, and an explicit *"Grundlage"* / *"Data basis"* column stating which column each row's additional figures follow): interior missing years are either filled from a newer plan's restated `previous_plan` column or carry a one-line reason in the table and an empty-bar note in the chart; years whose part set differs from the year before at the same detail level carry a non-colour `≠` marker, a dashed divider and a visible *"anders zusammengesetzt"* (*"different composition"*) label while the table names added and missing parts (gaining account-line detail or falling back to full rows on an `items` topic is never flagged as a composition change), paired with a no-JS toggleable comparable core series (parts present with non-zero figures in every year, with colliding names disambiguated) so reorganisations are never read as growth. Linked from *"Häufig gesucht"* on `/` (at most 8 entries) and listed first in directory search; `/themen.json` exports the topics catalogue with its measure, framework codes, unit-name patterns, `items`, synonyms and live year page URLs for programs and agents | 1 |
| **Over the years** | `/verlauf/` (`/en/trend/`); per-task `/verlauf/aufgabe/{node}/` (`/en/trend/task/{node}/`); `/entwicklung/`, `/en/development/`, `/verlauf/aufgabe/`, `/en/trend/task/` redirect to `/verlauf/` (`/en/trend/`) preserving `#anchor` | Unified page (updated Kyell, 2026-12-24, 2026-12-25) reached from main nav *Über die Jahre* (*Over the years*) and the start-page debt card (`/verlauf/#schulden`), answering up to seven questions in fixed order — each with a question headline, one answer sentence, one picture, one line of source (linking `/statistik/` for the full data appendix where official statistics are used), and a closed `<details data-print-expand>` table with CSV download: (1) **result** (`#ergebnis`, `#bild`: *"Wurde mehr ausgegeben als eingenommen?"* — income, expenses and result across all budget and planning years in chronological order from `getSeries`, with per-resident line, financial-planning sentence, and *Verteilung {year}* link), (2) **debt** (`#schulden`, Kyell, 2026-12-25 — where `getSchedules` carries audited `total_debt_nr17` figures, one core-budget line `core_loans + cash_loans` joins official statistics up to the year before the first audited schedule figure via a marked source-change break to audited schedule figures and planned figures in dashed plan style up to the last planned year, with the line interrupted at every break (including schedule `breaks` and `definition_change`) and between annual accounts and plan (explained directly below the heading and in the chart's `<desc>`); each chart's x-axis ends where its own data end so taxes, tax rates and district charts stay unchanged; answer sentence shared with `/fragen/` Q2 and compact briefs; foldable table keeps pre-audited enterprise figures and footnotes where printed, separates municipal enterprises with column-named printed footnotes, a source line below the table, compact `"Bruch N"` / `"Break N"` cells linked via `aria-describedby` to the chart's numbered break notes (fitting 1,280 px without horizontal scrolling while CSV keeps full break text and enterprise sources), leaving publisher comparisons on `/statistik/`; maturity bar beneath for newest accounts `liabilities_maturity` `investment_loans`; municipalities without schedules keep the official-statistics debt view), (3) **cash** (`#kasse`, Kyell, 2026-12-25 — rows 44–48 from annual accounts and newest comparable plan governed strictly by `cash_check`, with provisional columns marked separately as *"vorläufiges Ergebnis"* / *"provisional result"*, `original_plan` unjoined, API-only breaks drawn with numbered dividers and an ordered list below, `not_comparable` explained in the table, `unfilled` omitted, negative-plan *Kassenkredit* note, one sentence on third-party funds `third_party_closing` where present, and 12 px minimum rendered labels at 320 px matching neighbours; `cash_flow_memo` `redemption_*` omitted), (4) **reserves and provisions** (`#ruecklagen`, Kyell, 2026-12-25, omitted when absent — `equity_reserves_5yr` chart + table + CSV, one sentence explaining equity is not money in the bank, and one sentence on `provisions_total` worded as planned when from a plan or after the newest audited year), (5) **taxes and tax rates** (`#steuern`, `#steuersaetze` — state statistics from 2004 marking combined 2004–2011 span, annual accounts as a separate differently marked series never joined to statistics, planned year as an outline mark, and stepped local tax rates showing state statistics and bylaws as separate unjoined segments on a shared axis with source-overlap wording gated on `verified_exact` and non-empty `overlap_years`), (6) **levies to district and state** (`#kreis-und-land` — key grants and district levy per resident and in EUR with 2019 break, exact annual accounts as a separate series, plan mark, linking `/{year}/einnahmen/#kreis-und-land` where that section exists), and (7) **tasks** (`#aufgaben` — ranked parts over at most ten years linking to per-task pages `/verlauf/aufgabe/{node}/`, plus `#warum-nicht-weiter` accounting-switch explanation), followed by whole-budget investments and loans (`#investitionen` / `#investments`), `#quelle`, and one closed glossary fold. Every documented methodology break interrupts the line with numbered notes below the picture (neighbouring break numbers that would touch at narrow widths stagger onto two heights via a shared helper across all charts with breaks, leaving non-colliding charts unchanged); zero baseline for amounts (with the x-axis drawn at `0 €` when values go negative), prominent non-inflation-adjusted sentence, narrow SVGs carrying `<title>` per point/bar and keeping 5 year ticks and height `< 900 px` at 699 px, up to three non-overlapping break-label rows at 320 px, axe clean. Per-task pages (`/verlauf/aufgabe/{node}/`) keep one task level's own multi-year chart, closed table, parts list, and CSV download without duplicating the whole-budget long series | 1 for areas and groups, 2 for long series & units |
| **Official statistics** | `/statistik/` (`/en/statistics/`, built when `FINANZSTATISTIK_API_DIR` is set) | Data appendix (updated Kyell, 2026-12-24) holding external official finance statistics clearly apart from the municipality's own budget plans and annual accounts — files, licences, definitions, and all individual series with verbatim `breaks` (marked in charts, tables and CSV downloads): one-sentence intro, link to `/verlauf/` and complete four-part source lines → core-budget debt per resident bar chart (up to three non-overlapping break rows at 320 px, noting that the two per-resident debt series differ because the publishers use different population bases and rounding) beside statistical-office debt in euros → seven small per-resident indicator charts → combined local tax assessment rates step chart (source-overlap wording gated on `verified_exact` and non-empty `overlap_years`) → folded chronological ascending table of every indicator and year with CSV download. Linked from the source lines of `/verlauf/`, `/daten/`, `/fragen/` (comparison gap) and the footer; not needed to answer the five everyday questions | 2 |
| **Sources and data** | `/daten/` (`/en/data/`) | Trail *Start › Quellen und Daten* (*Home › Sources and data*, last entry as text), one-paragraph lead, a top section jump list placing official source documents (`#documents`) first, downloads of the budget release (naming the supplement columns `supplement`, `replaced_amount_eur`, `replaced_document_sha256`, `replaced_page`, `supplement_derived` and `source_date`) and API endpoints first (including `original` and `original/lenses/{lens}` for supplemented plan years, naming both the fixed `/daten/aktuell/…` and immutable labelled `/daten/{label}/…` addresses with one sentence stating which to cite; Kyell, 2026-12-24), followed by release metadata, the table of fiscal years (best figure, per resident with planning-year mark, and source document), cross-document checks comparing annual accounts with budget plans and the previous-year chain, all official documents in one table (document, year, pages, released / corrections, plus held back where `held_back > 0`, unreadable tax overviews where present and unread statement pages where present, link — including supplementary budgets with their server modification date (`dateModified` in JSON-LD `isBasedOn`) and link to `/{year}/nachtrag/`) sorted by year descending with plan, supplements and accounts within a year, one leaving-the-portal notice above the table, per-document folded `<details>` blocks carrying corrections, held-back tables only where any remain (`held_back > 0`, with each table's `reason` / `note_en`), any unreadable § 6 Abs. 1 Nr. 1 GemHVO tax overview (`tax_overview_unreadable`, linking to the PDF `#page=`), and at most one quiet line naming unread statement page kinds and counts (`skipped_pages`, such as memo pages and `Teilfinanzplan B` project lists — never listing individual pages and never repeated on other routes), SHA-256 checksums inside a closed `<details>` fold (keeping page height at 1 280 px below 5 000 px with everything closed), visible table captions outside horizontal scrollers, JSON-LD `Dataset` with `isBasedOn`, and where present the standalone `bevoelkerung` population release (`/daten/bevoelkerung/{label}/` beside `/daten/bevoelkerung/aktuell/`, `/bevoelkerung.openapi.yaml`, answers, complete four-part source attribution with linked licence, `official_url` `<details>` list and change note) and `finanzstatistik` official finance-statistics release (`/daten/finanzstatistik/{label}/` beside `/daten/finanzstatistik/aktuell/`, `/finanzstatistik.openapi.yaml`, answers, complete four-part source attributions with linked licences, `official_url` links/`<details>` lists and change notes), the linked licence, how to cite | 1 |
| **Method** | `/methode/` (`/en/method/`) | Trail *Start › Methode* (*Home › Method*, last entry as text), which figure a year shows and why (annual accounts before provisional plan result columns, with the largest observed difference derived at build time, plus how non-binding financial planning years are kept distinct), how supplementary budgets (*Nachtragshaushalte*) are applied (figure in force shown, original kept in `replaced`, both documents and `/{year}/nachtrag/` linked, derived figures marked *"berechnet"*), how investments and loans are shown separately from running operations (result plan vs financial plan), where the numbers come from, how they are checked (showing corrections only where other printed figures prove the right value), rounding (why sums of individually rounded whole-euro rows can differ by a few euros from printed totals), held-back and released tables per document only when any tables are held back (`totalHeldBack > 0`, naming each held-back table's `reason` / `note_en` and stating that the warning mark appears only where a held-back table changes a shown total — omitted completely with zero "withheld" wording when `totalHeldBack === 0`, leaving the link to `corrections.toml` under corrections), how per-resident figures are computed (official count on 31 December of the year before, omitted below 1 € per resident, census break, second homes), official finance statistics in plain words (publishers, why they can differ from plans and accounts, 2011/2022 census breaks, 2021 narrower non-public debt figure), where single taxes, transfers, district/state levies and interest come from (and why whole-budget totals can be larger or annual accounts omit individual accounts), what is missing (carrying the same five honest-no items from `src/lib/data-gaps.ts` as `/fragen/`), what was corrected | 1 |
| **Glossary** | `/glossar/` (`/en/glossary/`), `/glossar.json` | Trail *Start › Glossar* (*Home › Glossary*, last entry as text) and every term used, in a sentence (including *Nachtragshaushalt*, *Fehlbetrag und Überschuss*, *Ordentlicher Haushalt (ordentliche Erträge und Aufwendungen)*, *Einwohnerinnen und Einwohner (amtlich)*, *Kernhaushalt*, *Hebesatz*, *Umlage*, *Schulden und Kredite*, *Investition*, *Zuweisung*, *Doppik*, *Kameralistik* and *Bruch in der Zeitreihe*), with stable `#<id>` anchors targeted by every inline `Term` popover; `/glossar.json` publishes the same terms in both German and English for programs and agents | 1, grows |
| **Ask an AI app** | `/ki-fragen/` (`/en/ask-ai/`), `/haushalt-kompakt.txt`, `/haushalt-schulden.txt`, `/haushalt-steuern.txt`, `/haushalt-aufgaben.txt`, `/haushalt-themen.txt`, `/haushalt-einheiten.txt` (or `/haushalt-einheiten-<n>.txt`), `/haushalt-investitionen.txt`, `/haushalt-nachtrag.txt`, `/haushalt-begriffe.txt`, and `/en/budget-{brief,debt,taxes,tasks,topics,units,investments,supplements,terms}.txt` | Second native way in beside the portal pages (Kyell, 2026-12-22): residents copy a single prepared prompt (`<= 1,500` characters, first person, polite) that names the plain-text file addresses itself with everyday words, asks the AI app to open only the one or two files matching the question, and tells it to name any address that fails to open instead of answering from memory — never asking for a file attachment. **Why split files and no attachment step (measured 2026-12-22):** the single live `/haushalt-kompakt.txt` had 44,301 characters; when tested in Gemini, reading stopped in the middle of section 6 (characters 11,557 to 13,997, showing the app reads roughly 12,000–14,000 characters per URL) and asked for the file to be attached. Because the workflow must stay copy, paste, ask — never handing over a file — the download button and attachment fallback were removed and the text was split by topic into self-contained files of at most 9,000 characters each (the build fails above 9,000 characters naming the file and its size; repeated remarks and licence lines are kept short for headroom, and every topic file divides automatically into `<base>-1.txt`, `<base>-2.txt`, … while `<base>.txt` stays as a short index linking the parts so bookmarked addresses never 404; if several topics split at once and would push the prepared prompt over 1,500 characters, the prompt first shortens verbose base prefixes and drops whole trailing area/section hints (never cutting inside German compounds) and falls back to naming a split topic's base index address only if still over 1,500 characters; every split chunk declares what it holds (area codes, rates, levies, topics) so each example question names every chunk holding its answer figures — or all chunks of that split list if metadata cannot narrow it down; updated Kyell, 2026-12-25). `/haushalt-kompakt.txt` and `/en/budget-brief.txt` are one overview file, split only above the 9,000-character limit (all years, cash balance, the one-sentence debt and equity summaries with link to `/haushalt-schulden.txt` / `/en/budget-debt.txt`, data gaps, licences and links to the other files at the end), while `/haushalt-schulden.txt` and `/en/budget-debt.txt` hold debt levels (accounts/plan and official statistics), new loans, repayment, interest, equity, reserves and provisions; each file starts with a shared head (`<= 900` characters: municipality, contents, release, base address, the five core rules, and a truncation warning), puts the most asked figures first, and ends with `"Ende der Datei"` (`"End of file"`). Residents paste the prompt into ChatGPT, Gemini, Claude or another AI app (plain leaving-the-portal links naming their hosts, no logos, no recommendation, no `?q=` prefill), or pick one of ten grouped example questions whose buttons copy a focused prompt naming only the files (or split chunks) that answer that question (zero-layout-shift screen-reader status confirmation; complete without JavaScript). All brief files are served as `text/plain; charset=utf-8`, `no-cache`, CORS `*`, excluded from `sitemap.xml`, linked via `<link rel="alternate" type="text/plain">` in every page `<head>`, listed first in `/llms.txt` and verified by `scripts/check-live.sh`. Ends with an honest box noting AI mistakes, binding originals, no personal data (vendor terms apply), and that this portal sends nothing and runs no AI of its own | 1 |
| **Machine discovery** | `/llms.txt`, `/haushalt-*.txt`, `/en/budget-*.txt`, `/openapi.yaml`, `/bevoelkerung.openapi.yaml`, `/finanzstatistik.openapi.yaml`, `/glossar.json`, `/themen.json` | Generated from the frozen answers at build time (never hand-kept): `/llms.txt` names all German and English topic brief files (`/haushalt-kompakt.txt`, `/haushalt-schulden.txt`, `/haushalt-steuern.txt`, `/haushalt-aufgaben.txt`, `/haushalt-themen.txt`, `/haushalt-einheiten*.txt`, `/haushalt-investitionen.txt`, `/haushalt-nachtrag.txt`, `/haushalt-begriffe.txt`, and `/en/budget-*.txt`) and `/ki-fragen/` / `/en/ask-ai/` first, then each dataset's frozen API prefix with a concrete fetchable example URL for every `x-frozen: true` endpoint (`budget.json`, `{ars}.json`, `documents.json`, `tax-overview.json` when present, `accounts/{year}.json`, `plans/{year}.json`, `plans/{year}/lenses/{lens}.json`, `plans/{year}/units/{slug}.json`, plus population and finance-statistics endpoints where configured) and every `x-frozen: when-supplemented` endpoint (`plans/{year}/original.json`, `plans/{year}/original/lenses/{lens}.json`) for supplemented plan years, states that standard answers carry figures in force, gives three worked question-to-address examples (a total, a unit over the years, a tax line), the population ↔ budget join rule (31 December of the year before), links to `/glossar/`, `/methode/`, `/daten/`, `/verlauf/`, `/{year}/nachtrag/` (`/en/{year}/supplement/`), the A–Z directory, curated topic pages, `/glossar.json`, `/themen.json` and every published OpenAPI document, and licences (code MIT and each dataset's SPDX licence). Each OpenAPI document is published from its single-source contract under `spec/api/` with `servers` naming both the active release's immutable labelled frozen prefix and the fixed `/aktuell/` prefix (with one sentence saying which to cite; Kyell, 2026-12-24) so `x-frozen: true` (and `x-frozen: when-supplemented` for supplemented plan years) paths resolve directly | 1, grows |
| **Not found** | `/404.html` (served via `.htaccess` and verified in the deploy workflow) | Shared header with the year menu, one sentence, and the main links (*Start*, *Aufgaben A–Z*, *Über die Jahre*, *KI fragen*, *Glossar*, *Quellen und Daten*) | 1 |

## What keeps it free of Malente

- The hierarchy is the state's product framework, a code list of the
  platform, not a list kept for one municipality.
- Every name, amount, year and document comes from the API; the portal
  holds no municipality's data and no municipality's text.
- What is particular is the instance's configuration: its name, its
  legal notice, its explanatory texts.
- A second municipality is a second set of data behind the same API and
  the same portal, and both in one database make comparing them a view.

## How it is built

The portal is a client of the read API and nothing else, in four layers
that can be replaced one at a time (ARCHITECTURE.md, "Components and
their contracts"):

1. **Read-API client** (`src/lib/api/`), generated from the OpenAPI
   document and reading the frozen answers of a release (or the live
   API later).
2. **Neutral statement shape and dataset adapters:**
   `src/lib/statement.ts` defines the dataset-free statement shape
   (`StatementView` — whose, year, planned/actual/provisional, parts
   with amounts and links, course over the years, notices, sources —
   and the small shapes shared by charts, tables and notices). One
   pure adapter per dataset under `src/lib/` (for the budget,
   `src/lib/budget-statement.ts`) turns read-API answers into
   `StatementView` without redefining any neutral shape.
3. **Shared components** (`src/components/`), Svelte charts/tables and
   Astro notices/navigation that import only `src/lib/statement.ts`,
   pure neutral helpers (`text`, `label-rows`, `colours`, `licences`,
   `search-core`, `i18n/locales`), shared CSS, chart math (`d3-scale`,
   `d3-shape`) and other components — never an API type and never a
   dataset module. The `Component Imports` stage in
   `scripts/project_checks.py` enforces that boundary on
   `src/components/`, `src/lib/statement.ts` and every allowed neutral
   helper.
4. **Views and pages** (`src/views/`, `src/pages/`), which call the
   dataset adapters, host dataset-specific page sections (such as the
   municipal tax and district sections under `src/views/years/`),
   and pass neutral props into the shared components. Pages are
   rendered at build time from the frozen answers of a release; if the
   portal one day needs to answer live, the views and pages become a
   SvelteKit application and the other layers stay.

**Charts are Svelte components that render SVG,** with
D3's scales and shapes. A chart that does not react is plain HTML in the
page, with no JavaScript sent; one that does is an island; both are the
same component. The ring and its list are a component of the
portal's own, the ring drawn with D3's arcs, the way down through the
list's links, because no library offers a hierarchy a keyboard can
use. Colours come from
`arbo_design`'s custom properties; numbers are formatted for German
readers by the browser's own `Intl`.
