# Malenter — Roadmap

> **Status:** 2026-12-26. `malenter.de`, the open budget at
> `haushalt.malenter.de` and the elections at `wahlen.malenter.de` are
> public and may be indexed; both portals are marked prototypes. The budget covers the plans 2020 to 2026, the annual
> accounts 2019 to 2025 and the 1st supplementary budgets 2025 and 2026,
> in German and English. Which data releases are live stands on its data page
> (`/daten/`), not here. What comes next is "What comes next" below.

## The parts

Each part is an application with a subdomain of its own
([ARCHITECTURE.md](ARCHITECTURE.md), "Repository layout").

| Part | Subdomain | Idea | Status |
|---|---|---|---|
| Landing page | `malenter.de` | `~/code/web/malenter.de` | Online |
| Open budget | `haushalt.malenter.de` | [haushalt-portal.md](docs/ideas/haushalt-portal.md), [PDF analysis](docs/research/budget-2026-12.md), [data model](docs/research/budget-data-model-2026-12.md) | In work: "The open budget" below; online as a prototype |
| Council meetings and minutes | to be named | [council-data.md](docs/ideas/council-data.md): meetings, papers, decisions and bylaws as data; the council's agenda explained in advance, minutes summarised; standing orders that allow live streams and recordings | Idea, the data planned |
| Calendar | `kalender.malenter.de` | [calendar.md](docs/ideas/calendar.md), [sources and tools](docs/research/calendar-2026-12.md) | In work: readers, matching, feeds, their upload, the page and its deploy are built, online as a prototype since 2026-12-27; "The calendar" below |
| Election results | `wahlen.malenter.de` | [wahlen-portal.md](docs/ideas/wahlen-portal.md), [sources](docs/research/elections-2026-12.md) | Online as a prototype since 2026-12-26; what is missing: "The elections portal" below |
| Environment | `umwelt.malenter.de` | [open-data-portals.md](docs/ideas/open-data-portals.md) | Idea |
| Voices from local politics | on the landing page | editorial content, Markdown ([ARCHITECTURE.md](ARCHITECTURE.md), "What stays out") | Idea |
| Participation | to be named | an existing participation platform ([ARCHITECTURE.md](ARCHITECTURE.md), "What stays out") | Deferred |

## Order

**The open budget comes first** (Kyell, 2026-12-16). Participation is
deferred.

## The open budget

Two strands run side by side from the first day (Kyell, 2026-12-17):
the platform, from database to portal, and the data, until every year
is usable. The platform is built on the one plan that is whole today,
so it can go online before the data strand is done.

**Where the data stands** *(updated 2026-12-18 on the parser's
output)*:

| | Plan 2026 | Plans 2021, 2023 to 2025 | Plans 2020, 2022 |
|---|---|---|---|
| Every table read, every printed total holds | yes | yes — the misnumbered row in 2021 and 2023 is read since commit `9796080`; all five dated overall financial plans (2021, 2023–2026) are read; plan 2023 amends 56 superseded 2023–2026/commitment cells of the retired fire-brigade unit (`3103-produktgruppe-126`, keeping 2021–2022); plan 2025 replaces the four tables of budget groups 3103 and 3104 with their proven 0 EUR via `[[zero_table]]` in `instances/malente/corrections.toml`, leaving zero held-back tables | yes, after visible corrections: 3 refiled tables in 2022, 36 amended amounts (`corrections.toml`) |
| The products add up to the departments | yes, to the euro (income 31,156,300, expenses 33,006,200 EUR) | no: tables repeat in several places and some are attributed to the wrong unit | |
| The departments add up to the printed overall plan (checked 2026-12-22, budget year) | yes, to the euro in both plans; the column of 2024 books one sum under another row | 2021, 2023 and 2025: yes (2023 after the 56 `[[amend]]` entries on `3103-produktgruppe-126`); 2024: the bylaw, the overall result plan and the overall financial plan print 50,000 EUR more on both sides than the partial plans, whose sum the release shows (32 `[[amend]]` entries across both overall plans) | 2020: yes (after four `[[amend]]` entries on `4-51-produktgruppe-511`); 2022: no unit prints the borrowing (noted on the portal; our row-4/5 reader bug is fixed) |
| Units linked to the year before | by the code of the state's product framework: every one of 84 compared totals of 2025 equals its counterpart in the plan 2026 | 83 of 86 and 84 of 88 equal; the rest are the wrongly attributed tables | |

Plans 2021 to 2026 (fiscal years 2019 to 2029) are live on the
portal, with a page over the years for the whole budget, each product
area and each product group (`/verlauf/aufgabe/`). The annual accounts
2019 to 2025 give each closed year's result and its kinds of income and
expense. The plan 2022 has three result tables filed under the unit they
belong to by a visible `[[refile]]` correction. Amounts that other
printed figures prove wrong are corrected by visible `[[amend]]`
entries (Kyell, 2026-12-18): 26 in the plan 2020 (including four for the
internal charge of `4-51-produktgruppe-511`), 10 in the plan 2022's
Sachbereich 3, and 56 in the plan 2023's retired fire-brigade financial
plan (`3103-produktgruppe-126`, columns 2023–2026 and commitments, keeping
2021–2022), and 64 in the plan 2024, which holds two sets of figures (16 in
the overall result plan, 16 in the overall financial plan, 32 in two financial plans of Sachbereich 3); each is named in the release and above the figures it changed. Units a plan prints without a product-framework code are placed
visibly by `[[assign]]` entries in `corrections.toml`, listed in the
release manifest (`assigned`); three entries for the fire-brigade units
of 2024 to 2026 (`1.2.6.00`) are released. Claude Sonnet 5.6, an AI model,
proof-read 80 of the 140 amends and the refiles, hold-backs, codes and
supplement units on 2026-12-22
([report](docs/reviews/2026-12-22-proof-corrections.md)); Claude Opus 5.6,
another AI model, audited every entry on 2026-12-25 and recomputed the
evidence from the pages
([report](docs/reviews/2026-12-25-audit-corrections.md)). No person has
checked them. The integration test `test_correction_evidence.py` recomputes
the evidence, so an amend without proof fails it.
The balance sheets are still open. Every total of the release was compared
with the printed documents on 2026-12-22 (data strand, step 2).
Preliminary-report tax overviews (§ 6 Abs. 1 Nr. 1 GemHVO, in 1,000 €)
are read across plans 2020–2021, 2023–2026 and the 1st supplementary
budget 2026 (plan 2022's overview on page 15 is an unread raster scan
and is reported on load) (`hh-tax-overview`, migration `0017`,
`tax_overview.csv`, and frozen `getTaxOverview` carrying the
cameral-to-double-entry break before 2019 and verified against released
annual accounts' single accounts from 2019 on, with visible
`[[tax_overview_column]]` and `[[tax_overview_cell]]` entries in
`corrections.toml` and 2026 in-force single taxes and levies displayed
on topic and income pages rounded to 1,000 €).

### Milestones

| | Milestone | Done when |
|---|---|---|
| **1** | **The plan 2026 online** at `haushalt.malenter.de` (reached 2026-12-17; indexable by search engines and marked a prototype since 2026-12-18, commit `82b9d24`) | A resident can open the portal, go from the whole budget down to a product, see each number's page in the official document, and download the data |
| **2** | **Every year usable** | Every plan from 2020 on passes three checks (totals in a table, tables up to the overall plan, units linked to the year before), and the portal shows plan and actual across the years |
| **3** | **Open to programs and agents** | The read API and the MCP server answer in public ([ARCHITECTURE.md](ARCHITECTURE.md), "Where it runs": with the home server) |
| **4** | **Explained** | Every product area has a text in plain language, written and reviewed by people |

### Where the first milestone stands

Reached on 2026-12-17, in a day instead of the weeks the order below
assumes, and by shortcuts that are now debts:

| Shortcut | What it left | Settled by |
|---|---|---|
| Four packages were merged as built, before their blind review ended | Open low findings in every package | **Settled:** `hh-harden-core` (`3d59c45`), `hh-harden-pipeline` (`fa1b958`) and `hh-web-ux1` (`3ee680e`) are merged |
| The directing session wrote the deploy workflow, the release's plan-year rule, the year switch and the change table itself | Code no second model read | **Settled:** `rv-session` ran; its findings are in the audit of 2026-12-17 |
| The deploy mirrors by FTP | A slow upload (1,670 files in six to nine minutes), and a changed figure of equal length could stay stale | **Partly settled:** `hh-platform-deploy` diffs `dist/` by SHA-256 against the remote `.deploy-manifest.json` and transfers only new and changed files unconditionally (following commit `8149cce`); rsync over SSH is a later decision |
| The dataset was registered and the first release recut by hand | Steps no command repeats; a release asset replaced once | **Settled:** `hh-harden-pipeline` (`fa1b958`) added `just budget-register` |
| Corrections, glossary, method page and the English texts were written by agents | No person has checked them | **Partly settled:** two AI models read the corrections against the printed pages, Sonnet 5.6 a part of them (2026-12-22), Opus 5.6 every entry (2026-12-25, `docs/reviews/2026-12-25-audit-corrections.md`); no person did. The other texts are open: "What comes next", 1 |
| No browser ran in a test | Contrast, keyboard and screen reader unproven | **Partly settled:** the three reviews of 2026-12-17 and `hh-web-ux2` (`768c2dd`) closed the review findings; browser tests run in every web package since |
| The database tests do not run in CI | A change to a migration is proved on one machine only | Open: "What comes next", 5 |
| The totals are the sums of the partial plans | Checked against the next plan's previous year, not against the printed overall plan | **Proven where the documents allow** (2026-12-22, [report](docs/reviews/2026-12-22-proof-totals.md)): our two errors (E1, plan 2022 p. 246 row 4/5; E2, four supplement cells missing their supplement number) are fixed in code, D1 (56 `[[amend]]` entries preserving 2021–2022) and D2 (4 `[[amend]]` entries) are in `corrections.toml`, D6/D7 differences carry portal notices, and `just budget-proof` exits `0` on a rebuilt release; plan 2022 still needs a live reload and release |

### What comes next

*(Decided by Kyell on 2026-12-24, on six analyses of architecture,
interface layer, navigation, notices, accessibility and charts: sixteen
questions, each answered do, later or no. The rule a package changes in
[haushalt-portal.md](docs/ideas/haushalt-portal.md) changes in that package's
own commits, not before.)*

**Do**, in two lanes that run side by side; built and off the list on
2026-12-24: `hh-ui-errors`, `hh-ui-ring` and `hh-arch-supplements`; on 2026-12-25:
`hh-ui-per-resident`, `hh-arch-history`, `hh-core-law` and `hh-ui-notices`;
on 2026-12-26: `hh-ui-years`, `hh-core-handover`, `hh-ui-cash` and
`hh-proof-texts`. That empties the portal's lane until `bt-ui`; the platform's
lane:

| Step | Package | What changes |
|---|---|---|
| 1 | `hh-api-complete` | An answer that names the newest release, a change list, the rule for amounts per resident, the data knowledge of `instance.toml` in the answers, and a tiny second interface that runs as a test |
| 2 | `hh-core-test-town` | An invented municipality of another state, read from a CSV file, as a test. It holds an invented company shared with a second invented municipality. No page and no real municipality: a second one is still not built |

Beside both lanes, two audits (Kyell, 2026-12-25: every figure there is should
be shown, and the corrections must be right), both done:

- [the corrections](docs/reviews/2026-12-25-audit-corrections.md): every one is
  right; about half were badly explained and are rewritten;
- [the coverage](docs/reviews/2026-12-25-coverage.md), its section 5.3 wins:
  which printed tables the portal does not show.

The first cut of the second is done (the overall financial plans of 2021 and
2023 to 2026, the four tables of 2025 that print the whole budget, and what
could not be read, by name). The rest follows in this order:

| Package | Holds |
|---|---|
| `bt-data` | **The municipality's own enterprises** (Kyell, 2026-12-25): their statements as a dataset of their own, `beteiligungen`, with readers that know no enterprise |
| `bt-ui` | The pages of the enterprises on the budget's own components, through the shared shape of a statement (`web/haushalt/src/lib/statement.ts`) |
| `hh-projects` | The single investments with their amounts per year |
| `hh-grants` | Grants to associations and memberships by recipient, and which tax pays for what |
| `hh-balance` | Balance sheets since 2019, first the fixed assets by class over the years |
| `hh-staffing` | Posts by department and pay grade, summaries only: a single post is a single person |
| `hh-bylaw-caps` | What the council asked for and the supervisory authority allowed: loans, commitments, and the cap on cash loans beside the planned cash |

**Enterprises.** The annexes of the plans and supplements hold business plans
and annual accounts of the utility (`Gemeindewerke Malente AöR`), the energy
company (`Gemeindewerke Malente GmbH`), the tourism company (`MaTS GmbH`) and
the former `Kurverwaltung`, which went back into the budget at the end of 2023.
The budget holds one line for each payment, so no detail can come from it. Three
rules:

- A dataset stands alone ([ARCHITECTURE.md](ARCHITECTURE.md)): no figure of an
  enterprise enters a table, a total or the ring of the budget. **Why:** the
  grant to the tourism company is an expense of the budget and an income of the
  company, and would be counted twice. A page joins the two and says so.
- Released are the statements: income and expense, balance sheet, plan, debt.
  **Never a name, never one person's pay or fee,** although the accounts print
  both.
- Of holdings below 20 % (the `Zweckverband Ostholstein` and four small ones) only share, result and
  link are shown: their accounts are about a whole district, not Malente.

**Later**, none before the packages above:

- a small comparison with municipalities of similar size: tax rates and debt
  per resident only, in alphabetical order, no ranking;
- one page "Der Haushalt einfach erklärt" in plain language, outside the main
  navigation;
- a test by a person who uses a screen reader every day, once the first view
  is rebuilt;
- plan and result on one page per task and year, in place of about 1,100
  pages for the plan alone.

**No:** replacing the ring by a sentence where one part makes up nearly all
of it. **Why** (Kyell): pages of one kind look alike.

Beside these, in the order they become possible:

1. **The plan 2027**, once the municipality publishes it. On 2026-12-22
   its finance page ended with 2026; the weekly source check
   (`.github/workflows/sources.yml`) reports a new document.
2. **Balance sheets and debt from the annual accounts** (step 6): what
   the municipality owns and owes beside what it spends.
3. **The check of the sources** (licence, terms of use, database right;
   [ARCHITECTURE.md](ARCHITECTURE.md), "Release"), put off on purpose
   (Kyell, 2026-12-22).
4. **The next part of the platform**, after the budget stands: council
   meetings or elections. The elections are planned ("The elections
   portal" below); whether they begin beside the budget is Kyell's
   decision. A running API and the MCP server come with
   the first part that needs a server.

Open low findings of the package reviews, none visible to a resident:

- tests that cannot fail: the archive proof of `hh-assign` step 2, two
  answer tests of `finanzstatistik`, the caption-scroll checks of
  `hh-web-terms`; five of the header checks in `scripts/check-live.sh`
  have no fault injected against them;
- `budget_pdf`/`haushalt`: an assigned leaf with a codeless child that
  has a financial plan only loses that plan; the area check turns
  itself off on an empty table and accepts `1.26.0`;
- `finanzstatistik`: the debt reader reads a table in "Tsd. Euro" as
  euros (the file of 2026-12-18 is in euros); values leave the answers
  as floats; an old release breaks once an indicator is renamed;
- `web/haushalt`: trend links are paired with units by index;
  the slot policy partly outside `colours.ts`.

### The platform strand: work packages

Built by `workpack`, one package per row, each against a contract in
[`spec/`](spec/README.md) so that packages without a common file run at
the same time. Profile `deep` where a defect could open a way into a
machine or leak a credential; otherwise the default, `light` for
wording and tests.

| Package | Builds | Needs | Profile | Done when |
|---|---|---|---|---|
| `hh-db` | The compose file with Postgres and PostGIS, reachable from the host only; configuration; the migration history for `spec/tables/`; the roles | | deep | A fresh database migrates, matches every declaration, and the API's role can read `published` and nothing else |
| `hh-load` | The loader: a reading of `budget_pdf` into `haushalt.*` as a new version | `hh-db` | default | Loading the plan 2026 twice leaves two versions and one current one; every amount of the reader is in the database |
| `hh-release` | The release: `published.*`, the data files, the manifest | `hh-load` | default | A release folder matches `spec/release/haushalt/`, and a second release leaves the first untouched |
| `hh-api` | The read API over `published`, its frozen answers in the release folder | `hh-release`, the API contract | default | Code and OpenAPI document agree; every address the portal uses is in the frozen set |
| `hh-web-base` | The portal's frame: layout and tokens from `arbo_design`, the data module generated from the OpenAPI document, navigation, legal pages | the API contract | default | The frame builds from a fixture of frozen answers and passes the accessibility checks |
| `hh-web-shell` | Light and dark with the header's switch; German and English with a catalogue per language; which municipality a build shows, from configuration | `hh-web-base` | default | Every page exists in both languages and both themes, and no text of the interface stands in a component |
| `hh-web-views` | The views of [haushalt-portal.md](docs/ideas/haushalt-portal.md): start page, drill-down, unit page, downloads, method | `hh-web-shell` | default | Each view is built from the fixture and tested in a browser |
| `hh-deploy` | The workflow: build from a release, upload to All-Inkl, smoke test | `hh-web-base` | deep | A run started by hand puts the portal online and verifies it; no secret is readable by a pull request |
| `hh-harden-core` | The database layer's open findings: privileges that survive a move, role creation safe in parallel, every role's rights pinned by a test | milestone 1 | deep | Its reviews' findings are closed |
| `hh-harden-pipeline` | Loader, release and API answers: open findings; registering a dataset as a command; who released, said and not guessed; held-back tables in the manifest | milestone 1 | default | A plan goes from PDF to release folder by documented commands alone |
| `hh-deploy-harden` | Superseded in parts: smoke test script delivered by `hh-live-harden`, upload by content hash delivered by `hh-platform-deploy`; archive unpacking, workflow threat review and database tests in CI remain open | milestone 1 | deep | A second deploy of an unchanged portal uploads nothing; a changed figure of equal length is uploaded |
| `hh-web-ux1` | The year in every page's header, a start page per year, the change over a period within a plan, the dataset's files on the data page | milestone 1 | default | [haushalt-portal.md](docs/ideas/haushalt-portal.md), rule 6, within one plan |
| `hh-web-ux2` | What the reviews of 2026-12-17 find for residents, council members, assistive technology and an unfamiliar agent | the reviews, `hh-web-ux1`, `hh-explain-web` | default | Their blockers and violations are closed; every address a page prints answers |
| `hh-web-flow` | Where a year's money comes from and where it goes: one picture on a year's own page, income by kind on the left, the ordinary expenses in the middle, the task areas on the right, each stream explorable by pointer, keyboard and touch, with its table | `hh-web-ux2` | default | The bands add up to the page's figures to the euro; the page reads the same without script |
| `hh-web-nav` | Three header entries (Start, Daten, Methode), no navigation row on a phone, one footer navigation in three groups that holds glossary, sources, licence, source code, project and legal links | `hh-explain-web` | default | No entry is cut off at 360 px, and every page reaches every other through header or footer |
| `hh-years-api` | `Budget.years`: per fiscal year the best figure there is (the actual result, else the plan) and the plan as decided, each with the plan and column to read | the contract | default | The frozen answers of the real release name the source of every year from 2019 to 2029 |
| `hh-web-actual` | The portal around the fiscal year: a year shows its actual result where one is known and its plan otherwise, the plan is a second view one switch away, the start page stays on the newest budget year | `hh-years-api`, `hh-web-nav` | default | [haushalt-portal.md](docs/ideas/haushalt-portal.md), rule 6: no page of an actual year shows a planned figure as its own |
| `hh-web-context` | One year in the header with its neighbours and a list of all years that opens on demand; result or plan chosen on the page, under the headline | `hh-web-actual` | default | The header has the same height with two years and with twenty-five |
| `hh-web-overview` | `/` stands above the years: the newest plan and the newest result side by side, every year as a picture and a table, then what the newest year's money is for; a year's start is its root level | `hh-web-context` | default | A reader sees at a glance which years are results and which are plans, and reaches any of them in one step |
| `hh-web-compare` | A level names its plan and the year before in two lines and for its parts in a table; a thing over all years is a page of its own under `/verlauf/`; the free period and the picture switch go | `hh-web-overview` | default | From "what was spent in 2024" to "against the plan", "against 2023" and "over the years" in at most one step each |
| `hh-supplement-reader` | `budget_pdf` reads a supplementary budget's two forms and names pages drawn as outlines | | default | The three archived files give checked tables; the five yearly plans read as before |
| `hh-supplement-outlines` | The pages a supplementary budget draws as outlines, read from the shapes themselves with no text recognition and no new dependency | `hh-supplement-reader` | default | The partial result plans of the 2026 supplementary budget are read and pass the form's arithmetic |
| `hh-finance-api` | `Node.financial` and `Node.financial_kinds`: a node's financial plan, where investments and borrowing stand | the contract | default | Every node of the real release says what is paid for investments, and the general finance product what is borrowed |
| `hh-residents-db` | Population as a dataset of its own, built as the budget is: the schema `bevoelkerung`, its released table, a reader for the statistical office's quarterly workbook, a loader, the roles' rights | the dataset `OPENDATA_SH/BEVOELKERUNG_GEMEINDEN` | deep | The eight official figures of 2018 to 2025 are rows of the database, each with its file and its census |
| `hh-residents-release` | The dataset's release and files, and a read API of its own for it; the budget's tables and answers stay as they are, and a page that wants a figure per resident joins the two by regional key and date | `hh-residents-db` | default | A release of `bevoelkerung` can be read without the budget, and the budget without it |
| `hh-population-history` | Historical population back to 2000 from the statistical office's regional-database CSV as a second source beside the 2018–2025 A I 2 workbooks, with overlap proof on 2018–2025, explicit census bases (`Volkszählung 1987`, `Zensus 2011`, `Zensus 2022`), migration `0013` (`source_id`) and additive multi-source API contract (`sources`, `source_id`) | `hh-residents-release` | default | 2000–2017 come from the CSV (null male/female), 2018–2025 stay from the workbooks after proving both agree, every figure cites its own source, URL and SHA-256, and 2019+ per-resident figures are unchanged |
| `hh-release-files` | `amounts.parquet` and `datapackage.json` in every release folder | `hh-harden-pipeline` | default | A release folder holds every file its specification names |
| `hh-stats-history` | Long official finance-statistics histories with document-proven series breaks: core-budget debt PDFs 2009–2020 beside XLSX 2021–2024, Realsteuervergleich L II 7 2004–2024 (checked transcription 2004–2011 + XLSX 2012–2024), `published.finanzstatistik_break` (migration `0015`), additive OpenAPI `breaks` and web types, cross-source comparison check | `finanzstatistik` | default | All archived years (2004–2024) parse and validate, breaks carry document evidence, and cross-source differences above rounding are reported |
| `hh-tax-rates` | Municipal budget bylaw real-tax rates (`bylaw_table`, 2020–2026) as a separate source in `finanzstatistik` with document SHA-256 and nullable PDF `page` (migration `0016`), exact 2020–2024 overlap verification against Realsteuervergleich, documented 2025 property tax rate-increase and reform break, and dataset scoping on instance source files | `hh-stats-history` | default | All seven enacted bylaw PDFs (2020–2026) parse with page and SHA-256, 2020–2024 agree exactly with Realsteuervergleich, and the 2025 break names only what the archived documents state |
| `platform-containers` | One image for loader, release and API, with every tool they call, as services of `deploy/compose.yml` beside the database; recipes that run them on the workstation; the archive mounted read-only ([ARCHITECTURE.md](ARCHITECTURE.md), "What still needs the workstation") | | default | Under Podman on the workstation, one command rebuilds every released dataset in the container, and its frozen answers equal byte for byte those built without one; the image holds no data and no login |
| `platform-host` | The same compose file on another machine: the archive pulled from its mirror, a release token of the host's own, a schedule for the jobs, the nightly dump | `platform-containers` | deep | On an empty VM, with no file and no login from the workstation, the compose file, the pulled archive and one command rebuild every released dataset, and its frozen answers equal the published ones byte for byte |
| `hh-expose` | The API behind the public reverse proxy | milestone 3, `platform-host`, the home server | deep | Only the API's port is reachable from the proxy, and rate limits hold |
| `hh-mcp` | The MCP server on the read API | `hh-api` | default | An agent finds a product and its numbers through the tools alone |

In the directing session, not a package, because they are decisions:
the API contract (the OpenAPI document, written before `hh-api` and
`hh-web-base` start), the portal's concept, and bringing each package
home.

### The data strand

Worked in a session with the documents open, because each step starts
as a question about what the plans print:

1. **Close the structure of 2021 and 2023 to 2025:** tell repeated
   tables from distinct ones, attribute every table to its unit, and add
   the check that children add up to their parent.
2. **Read the overall plans** (Gesamtergebnisplan, Gesamtfinanzplan) and
   check every plan's departments against them. **Proven** on 2026-12-22 by
   `just budget-proof`, a second reader, for release 2026-12-21.4
   ([report](docs/reviews/2026-12-22-proof-totals.md)): the released overall
   plans, the accounts of 2019 to 2025 and the supplement equal their print
   but for named corrections; every released unit figure is printed on its
   page but for one row of plan 2022; the sums of the units differ from the
   overall plans, statutes and overviews only where the documents contradict
   themselves, or through that row. The overall financial plans of 2021 and 2023 to 2026
   were not in that release; they came later, and the proof covers them.
3. **Link the years:** the product framework's code as the key, and a
   reviewed list in the instance's configuration for what was
   reorganised. With it the read API gains the series of an area or a
   product group across the plans, each year with its actual result
   where one exists and its plan otherwise, and the portal its chosen
   period ([haushalt-portal.md](docs/ideas/haushalt-portal.md), rule 6).
4. **Corrections of the source:** a reviewed file in the instance's
   configuration for what the document itself gets wrong (row 39
   printed as 38), applied visibly, never silently.
5. **Adapters for the plans 2022 and 2020,** which also bring the
   actual results of 2020 and 2018.
6. **The annual accounts 2019 to 2025:** the actual totals, and the
   balance sheet with the debt.
7. **Residents per year** from the official statistics, as a source of
   its own, for figures per resident. The denominator is the official
   population on 31 December of the year before the budget year
   (Kyell, 2026-12-17): it exists for every municipality, which the
   three other figures in circulation for Malente do not (the one the
   fiscal equalisation uses, the one the plan's preliminary report
   prints, and the municipality's own count including second homes).
   The A I 2 quarterly workbooks cover 2018–2025 with male/female
   breakdowns; `hh-population-history` adds the regional-database CSV
   time series (`OPENDATA_SH/BEVOELKERUNGSSTAND_MALENTE`, 2000–2025) as
   a second source for 2000–2017 (`male`/`female` null, `Volkszählung
   1987` through 2010 and `Zensus 2011` from 2011), proves exact
   agreement on 2018–2025 while keeping those years from the workbooks,
   and extends the population release and OpenAPI contract additively
   (`sources` and per-figure `source_id`, migration `0013`). Age groups
   remain outside the tables until a dedicated migration is designed.
8. **Supplementary budgets.** A supplementary budget replaces figures
   of a plan during its year and is the plan in force from then on; a
   portal that shows the original says less than the municipality has
   decided. **Done so far:** `budget_pdf` reads supplementary budgets
   and outline-drawn pages (`hh-supplement-reader`,
   `hh-supplement-outlines`, `hh-supp-glyphs` — all 71 tables of the
   1st supplementary budget 2026 read `exact`); `hh-supp-load` adds
   migration `0011` and the published provenance columns, loads
   supplementary budgets beside their base plan without modifying it,
   matches units generically by framework code (`[[assign]]` included)
   and `previous`-column equality (plus `[[supplement_unit]]`
   entries in `corrections.toml`, with `partial = true` entries for
   2026's combined fire/disaster unit `810101`),
   computes figures in force during release with all-or-nothing
   hold-back checks against every printed row of both overall plans
   (whole-budget 2026 figures match printed overall `new` to 0 EUR on
   all 25 result rows and all 48 financial rows, including borrowing
   falling from 14,084,100 € to 4,688,000 € and closing cash balance
   rising from -1,230,532 € to 489,768 €), and extends the OpenAPI
   contract and frozen answers with `replaced` provenance,
   `supplements`, `YearSource.supplement`, and `getOriginalPlan` /
   `getOriginalLens`. The portal shows the
   figures in force beside the original decision (`hh-web-supp`).
   `hh-supp-2025` brings the **1st supplementary budget of 2025** into force
   as well: codeless supplement units pair generically by `(unit_level,
   unit_key)` under the same 0 EUR `previous`-column check (pairing
   `Budgetgruppe 8101` without a `corrections.toml` entry); overall
   financial-plan financing rows (rows 37–43, outside partial financial
   plans) reconcile onto the unique leaf carrying the plan's financing
   activity when `previous` matches to 0 EUR (reconciling 2025's borrowing
   fall from 4,759,800 € to 4,692,200 € to 0 EUR on all 24 overall result
   and 48 overall financial rows without altering 2026); `years.py` ensures
   Plan 2026 beats the 2025 supplement's 2026–2028 planning columns; and the
   portal handles financial-only supplements, commitment authorisations
   (*Verpflichtungsermächtigungen*) and multiple supplemented years without
   disturbing unchanged figures or annual-accounts views. Both are loaded
   and released.

A council member's reading of the live portal on 2026-12-17 adds to
these steps, each still to be checked against the documents:

- to step 2: the plan 2024 prints an overall result plan (PDF page 85)
  whose income and expenses each lie 50,000 € above the sum of its
  units as released;
- to step 3: a unit that moves shows as growth in one place and as a
  loss in another (information technology in the plan 2026, the fire
  brigade in 2023). The plans print the hint themselves ("ab 2026:
  530101"); the reviewed list pairs such units, and the portal names
  them as moved instead of giving a per cent;
- to step 4: the fire brigade's product budget 810101 is printed
  without a code of the product framework from 2024 on and so stood
  under "Nicht zugeordnet" — `hh-assign` adds `[[assign]]` in
  `corrections.toml` with the 2024 to 2026 entries (`1.2.6.00`);
- a new step, **investments:** row 34 of the partial financial plans
  summed per level, the overall financial plan, and the list of
  measures the plans print after the partial plans;
- for the reader: the memo rows below a partial result plan are not
  read, and "(= Zeilen 10 / 18)" loses its stroke.
- from the review of `hh-loans-reader`: the account-item fallback stops
  at the first part with mapped items (a plan that spreads 692 and 792
  over two parts would lose its repayment; none does today), and the
  2026 repayment is row 40's 1,634,700 €, not the brief's 1,515,200 €.
- from the review of `hh-amend`: the re-check of an amended table
  assumes the older form's flags and relies on the reader's notes for
  blank cells (an archive-gated round-trip test would pin it); one
  release test passes without its amends; re-freezing a release older
  than `2026-12-18.4` answers `corrections: []`.

An assistant that did not know the project was asked on 2026-12-17
whether the portal offers an interface for agents. It read the data
page, reported a documented HTTP API, and never reached one. What that
adds:

- **The portal names addresses that do not answer.** The data page, and
  the source notice of every unit and level, print paths of the read
  API; the static site serves none of them, and the frozen answers of
  the release stay behind in the deploy. Decided (Kyell, 2026-12-17):
  the deploy serves them as static files under `/daten/<label>/api/`,
  and every page prints the full address as a link (`hh-web-ux2`).
  Until then the pages overstate what is there.
- **Internal charges are not in "expenses".** A unit's expenses are row
  18 of its partial result plan; what other units charge it (row 25)
  shows only in its result. Product group 5.5.1 reads 28,200 € of
  expenses for 2026 beside a result of -517,500 €, where the plan's own
  overview prints 521,400 €. Across the plan 2026 the charges are
  3,137,500 € on either side, so the totals hold and the shares of the
  ring do not say what a task costs. The answers carry the charges
  already, as the `kinds` that feed row 26. Decided (Kyell,
  2026-12-17): the ring and the shares stay on ordinary expenses, which
  alone add up to the plan's total, and every level names beside them
  what is charged internally (`hh-web-ux2`); the method page says so
  today.
- **No way in for a machine.** No `llms.txt`, no served OpenAPI
  document, no dataset description in the pages, and the data page
  gives paths without host and without the municipality's key. All
  four are requirements of `hh-web-ux2` now, not a matter for the
  launch. *(Settled on 2026-12-18: `/llms.txt`, `/openapi.yaml`, the
  JSON-LD and full addresses are live, and the data page links them.)*
- **The release folder is short of its specification:** no
  `amounts.parquet`, no `datapackage.json`
  ([spec/release/haushalt/](spec/release/haushalt/README.md)); the
  package `hh-release-files` writes them.

### By hand (Kyell)

- A look at the portal on a real phone, with a screen reader and by
  keyboard alone. The automatic checks find nothing; the accessibility
  statement says that this test is missing.
- A hosting place for the internal database, which runs on the
  workstation today: the home server first, one large VM in the end
  ([ARCHITECTURE.md](ARCHITECTURE.md), "Where it runs"). Every released figure is in the GitHub releases, and the
  backup of the internal database is now the reproducible rebuild from
  the archived originals (`just pipeline`,
  [docs/development/database.md](docs/development/database.md)).
- The request to the municipality for the data behind the plans (plan
  and result per product and account, the product plan with its
  predecessors, OParl switched on): Kyell, in a session of his own.
- Handing both sitemaps to Google Search Console and Bing.
- Switching on Dependabot alerts and private vulnerability reports in
  the two GitHub repositories; both are off.

## Without a model for now

Elections, calendar and council data are first built with what code does by
rule: no language model reads, sorts or releases a new entry (Kyell,
2026-12-25). This is the order of work, not a principle, and may change later.
On hold until then: `te-extract`, the release by an agent in `te-review`, and
step 5 of [council-data.md](docs/ideas/council-data.md).

## The elections portal

*(Online as a prototype since 2026-12-26. What it is:
[wahlen-portal.md](docs/ideas/wahlen-portal.md). Its nine questions are
answered (2026-12-25); the table there holds the decisions.)*

| Built and online | In work | Still to do |
|---|---|---|
| `wa-reader-federal`, `wa-reader-state`, `wa-reader-local`, `wa-safe-files`, `wa-safe-text`, `wa-answers`, `wa-answers-state`, `wa-answers-local`, `wa-load` (the database), `wa-release` (`published.wahlen_*` and the open files), `wa-records`, `wa-votes`, `wa-web-base`, `wa-web-places` (with `wa-web-election` and `wa-web-history`), `wa-web-council`, `wa-web-home`, `wa-web-data`, `wa-web-charts`, `wa-ux-rows`, `wa-ux-trends`, `wa-ux-council`, `wa-deploy`, `web-shared`, `wa-terms` (the words for a municipality, its council, its members and its quarters from the instance's `[words]`), `gate-directions` (the inner directions of `wahlen` and `termine` and the names of places held by the gate), `wa-proof` ([no difference](docs/reviews/2026-12-27-wahlen-recount.md)), `wa-history-federal` (Bundestag 1980–1998, villages from 1983), `wa-history-mirrors` (state 1996, 2000, 2012 and county 2013 from GERDA kept office files; county 1994, 1998, 2003 from 2024 report transcriptions kept by GERDA, each marked with its origin), `wa-reference-state` (Schleswig-Holstein statewide totals beside state elections 1996–2022, cross-checked against printed reports for 1996–2017, single-vote 1996 unified into the second-vote line), `wa-history-reports` (24 historical elections 1954–1999 visually transcribed from archived printed SH statistical reports: Bundestag 1972/1976, Europe 1984–1999 with Amt postal split, state 1954 and 1979–1992 with SH statewide totals, county 1974–1990, municipal council seats 1974–1998) | `wa-ux-clear`, `wa-ux-years` (unified interactive `YearsPicture` across Over the years, One place, Turnout at `/verlauf/wahlbeteiligung/` & `/en/history/turnout/`, and compact Start; tap/drag/‹ ›/arrow-key year navigation, `#<party>-<year>` address, honest breaks & hatched shortened gaps > 12 years, pure-CSS `:has()` no-script switching, and 301 redirects for retired single-year pages and `/wahlbeteiligung/`), `wa-ai-briefs` (topic-split plain-text AI briefs `/wahlen-kompakt.txt` & `/wahlen-<part>.txt` plus English twins <= 9,000 chars each, `/ki-fragen/` & `/en/ask-ai/`, fixed `/daten/wahlen/aktuell/` rewrite, `/aktuell.json`, filtered `/openapi.yaml`, and `llms.txt` opening with briefs and `/aktuell.json`; built, not yet deployed) | nothing; `wa-municipality` waits for the municipality's files |

The municipal elections of 2003 and 2013 have no machine-readable source; they
are asked for by letter. `wa-web-changes` was superseded by `wa-ux-rows`
(unified party rows with gains/losses and the places dot strip on One election).

### Milestones

| | Milestone | Done when |
|---|---|---|
| **W1** | **Every election since 2000 in the database** | Every official result since 2000, per polling district where one exists, is loaded, passes the checks of the [elections release contract](spec/release/wahlen/README.md) and equals a second official source where there is one |
| **W2** | **Online as a prototype**, before the state election on 18 April 2027 *(online 2026-12-26; the download is open)* | A resident finds the last result, their own village over the years, the next date and the council, and downloads the data |
| **W3** | **The first election added** | The state election of 2027 stands on the portal the day after its final result is published, by documented commands and without a change to code |
| **W4** | **The long history**, if wanted | The district files from 1983 on are loaded, the printed reports back to 1972 are transcribed twice and released; what the municipality still holds is in, or named as missing |
| **W5** | **Transitions: go or no** | The study has reproduced the official split of first and second votes, or has failed to; Kyell decides on it |

### Before any package

| Step | Who | Why first |
|---|---|---|
| Archive the originals in the dataset catalogue (`~/code/infra/datasets`): the federal files, the office's sheets, the two counties' pages, the municipality's tables | a session there, on Kyell's word | Files of this kind have disappeared before: the state election of 2012 is gone from the office's site |
| Ask the municipality, the statistical office and the two counties ([whom for what](docs/research/elections-2026-12.md)) | Kyell, from drafts | Answers take weeks, and nobody else has the missing years |
| Move the contract out of `spec/draft/`; the nine questions are answered (2026-12-25) | each package its part | Every package is built against it |
| A clickable draft of start, election and place with real figures | the directing session | Judged before the first portal package, not after the last |

### Packages

One contract, one concern, no two at the same time on the same files. *Shares
files with* names what must not run beside it.

Every reader here and in the calendar opens its files through the check and the
sandbox of [ARCHITECTURE.md](ARCHITECTURE.md); neither has a standard of its own
(Kyell, 2026-12-25).
**Why:** a ZIP, a spreadsheet or a web page is as foreign as a PDF.

**The base**, useful to the enterprises' dataset (`bt-data`) as well, and taken
before the budget's next packages on the core (Kyell, 2026-12-25). The directing
session of the elections tests and reads each itself before it goes to `main`:

| Package | Builds | Needs | Shares files with | Profile | Done when |
|---|---|---|---|---|---|
| `core-datasets` | Each application describes its dataset in a file of its own; the pipeline reads that and names none | `hh-core-law` | `hh-core-handover`, `hh-api-complete`, `bt-data` | deep | The plan of the real instance is the same text before and after; an unknown source stops only itself |
| `core-release` | A release of several declared tables; frozen answers with more than one path parameter | | `hh-core-handover`, `bt-data` | deep | Population and finance statistics release byte for byte what they did; three tables succeed or fail together |
| `core-areas` | Levels, relations, areas without a regional key | | `core-organisations`, any migration | deep | Every existing row and answer is unchanged; a polling district and its municipality can be stored and joined |
| `web-shared` | `web/_shared`: tokens, theme, header, footer, languages, terms, source notice, client, test tools, out of `web/haushalt` | | every portal package of the budget | default | The budget portal builds the same pages as before, asset names aside, and nothing shared knows a budget |

**The data:**

| Package | Builds | Needs | Shares files with | Profile | Done when |
|---|---|---|---|---|---|
| `wa-reader-federal` | `packages/election_files`: the neutral reading, and the federal files 1980 to 2025 | the archive | | default | Every file gives the totals of the research note; three key schemes and two numbering faults are covered by tests |
| `wa-reader-state` | The statistical office's sheets 2005 to 2021 and the CSV of `wahlen-sh.de` | `wa-reader-federal` | | default | State, county and municipal elections as in the note; equal to the federal files where both exist |
| `wa-reader-local` | The two counties' result pages, read as text, and the municipality's tables | `wa-safe-files` | | default | State election 2012, municipal elections 2008 and 2018 and the mayor 2022 as in the note; no script is ever run |
| `wa-safe-text` | Web pages and script files as kinds of the intake, checked like every other file | `wa-safe-files` | the core's intake | default | A page or a script is read in the sandbox only |
| `wa-answers` | Places, checks, answers and the freeze from the federal files, without the database | `wa-reader-federal` | | default | The portal builds from frozen answers that match the contract |
| `wa-answers-state` | State, county and municipal elections, with `wahlen-sh.de` as second source | `wa-answers`, `wa-safe-files` | `wa-votes` | default | 20 elections, each equal to its second official source where there is one |
| `wa-answers-local` | What `wa-reader-local` reads, in the answers and on the pages | `wa-reader-local` | `wa-load` | default | The elections named above are on the portal; a gap that stays says why |
| `wa-safe-files` | Every election file through the intake and the reader sandbox, before an answer uses the state readers | `wa-reader-state` | | default | No election file is parsed outside the sandbox; the gate's exception for `election_files` is gone |
| `wa-load` | Schema `wahlen`, loader, places, parties, checks; an invented municipality of another state in every test | `core-areas`, `core-datasets`, `core-release`, a reader | any migration | deep | W1; a district in no place, a wrong sum and an unmapped list each stop it with a sentence |
| `wa-release` | `published.wahlen_*`, the files, the manifest | `wa-load` | | default | The folder matches the contract; a second release leaves the first untouched |
| `wa-records` | Coming elections, council and links, from the instance | `wa-answers` | | default | Every record names its official page and the day it was checked; one that is overdue is reported by the weekly source check |
| `wa-votes` | Direct votes on a question, and how one comes about, from the instance | `wa-records` | | default | Every printed share of the office is met; a vote without an official source says so |
| `wa-api` | The answers: shares, changes, what may be compared and why not | `wa-release`, `wa-records` | | default | Code and contract agree; no figure is compared across bases, shown by a test that tries |
| `wa-proof` | Every released figure against its original, by a model that wrote no reader | `wa-release` | | proof | A dated report under `docs/reviews/` |

**The portal:**

| Package | Builds | Needs | Shares files with | Profile | Done when |
|---|---|---|---|---|---|
| `wa-web-base` | `web/wahlen`: frame, both languages from one list of pages, legal pages, gate stages | `web-shared`, the contract | | ux | Builds from the invented municipality; axe, 320 px and no script pass |
| `wa-web-election` | All elections, one election | `wa-web-base` | | ux | From any result to its official file in two steps |
| `wa-web-places` | The places, one place | `wa-web-base` | | ux | Every break and gap is named on the page; a village stands beside the municipality on the same basis |
| `wa-web-history` | One kind over the years, turnout | `wa-web-base` | | ux | No line joins what may not be compared |
| `wa-web-council` | The council, the coming elections and their calendar file | `wa-records` | | ux | Every member links to the official page; no day is shown as fixed that is not |
| `wa-web-home` | Start, direct votes | `wa-web-places`, `wa-web-council`, `wa-votes` | | ux | The four questions of the start page are answered on the first screen of a phone, or one step below it |
| `wa-web-charts` | Lines that answer to a tap, one party in front, share or votes, gains and losses from election to election | `wa-web-places` | | ux | A resident reads any figure of any year without the table; no script, no difference in what the page says |
| `wa-web-changes` *(superseded by `wa-ux-rows`)* | One election: gains and losses as a picture, how the places differ | `wa-web-charts` | | ux | Every change shown is one the answers hold; a refused comparison says why |
| `wa-web-data` | Data, method, glossary, `llms.txt`, OpenAPI | `wa-api` | | ux | A program finds every figure without reading a page |
| `wa-ai-briefs` | Topic-split plain-text AI briefs (`/wahlen-kompakt.txt`, `/wahlen-<part>.txt` and English twins, each <= 9,000 chars), `/ki-fragen/` & `/en/ask-ai/`, fixed `/aktuell.json`, and `llms.txt` opening with briefs and `/aktuell.json` | `wa-web-data` | | default | An assistant that can only open a web address answers resident election questions truthfully from one short text file and always finds the current release |
| `wa-ux-clear` | **Built (2026-12-30):** UX redesign P1 (`web/wahlen` only): 5-item menu on desktop and in-place phone `<details>` with exact `aria-current`, compact 3-column footer with sister-portal links from `instance.toml`, `.htaccess` redirects for `/verlauf/` and retired `/wahlen/<kind>/`, `/wahlen/` kind cards with year buttons (< 3,000 px at 390 px with 60 elections), silent normal counting basis with one exception per page and zero jargon, one source line + fold per page, single-list Places & Dates, council seats told once with merged replacements and earlier-only strips, seats-only links to council history, and 320 px/200% text reflow + ≥ 24 px target sizes | `wa-web-data` | | ux | Every part is reachable from the menu, no page repeats a finding or explains normal counting, every retired route redirects, and 320 px (folds open) + 200% text scaling pass on every page type |
| `wa-ux-glance` | **Built (2026-12-30):** UX redesign P2 (`web/wahlen` only): four fact tiles on Start, Election and Place replacing finding paragraphs, `PartyRows` with one chosen comparison via native zero-JS `:has(:checked)` radio group (municipality first on Place) and pure CSS bars with one tick, Start in concept order with first-screen place picker and `82 von 100` turnout bars per kind, single-line `.yearnav` election navigation, printed-report provenance notes in the source fold, and no empty "In den Orten" card | `wa-ux-clear`, `wa-answers-glance` | | ux | First screen answers who won, who gained, who lost and how many voted; reader chooses one comparison per row without script; bars keep clean ends at every width |
| `wa-ux-years` | **Built (2026-12-30):** UX redesign P3 ("one picture of the years", `web/wahlen` only): unified `YearsPicture` component for Over the years, One place, Turnout (`/verlauf/wahlbeteiligung/` & `/en/history/turnout/`), and compact Start; party chips with dashed buttons for ended parties bringing a party forward with municipality and reference on the same basis; tap, horizontal drag (preserving touch vertical scroll), 44 px `‹ ›` buttons and arrow keys; URL hash `#<party>-<year>` keeping party across kinds; honest breaks and hatched shortened gaps > 12 years with one "Warum hat die Linie Lücken?" fold from API `code_texts`; collision-free end labels and counted reference labels (`CDU/CSU`); pure-CSS `:has()` no-script party/year choice + table parity; single-election result card without line; retired panels, "Veränderung", "Alle in einem Bild", history election list, 128 single-year pages and `/wahlbeteiligung/` (with `.htaccess` 301 redirects) | `wa-ux-clear`, `wa-answers-glance` | | ux | One interactive picture replaces the four weaker displays, every way to move reaches the same state in light/dark/reduced-motion/no-script, end labels never overlap, table matches chart, and all retired routes redirect |
| `wa-ux-places` | **Built (2026-12-31):** UX redesign P4 (`web/wahlen` only, without council already in `wa-ux-clear`): `PlacesByParty` replaces dot strips on election pages with a native zero-JS `:has(:checked)` party radio group, strongest-down named bars with wrapping place links, municipality and same-basis reference area bars, honest `missing_places` reasons, mixed/unknown-basis refusal, URL hash `#<party>`, and folded full `PlacesTable`; `"Anderer Ort"` / `"Another place"` `<select>` comparison in `PartyRows` on place pages for same-basis places side by side without client arithmetic, pure-CSS `:has(option:checked)` switching, `< 60 KB` compressed at 30 places, and coordinated `#<party>-<year>-<place>` hash preserving old `#<party>-<year>` links; `PlaceView.astro` split into focused sub-components (`PlaceHeader`, `PlaceLatestCard`, `PlaceYearsCard`, `PlaceElectionsFold`) each well below 600 lines; and block-flow print pagination without overlapping rows | `wa-ux-glance`, `wa-ux-years` | | ux | Election pages rank all places by name per chosen party on the same basis, place pages compare side by side with any same-basis place under 60 KB compressed at 30 places, dot strips are deleted, and 3/9/30-place, missing-figures, mixed-basis, no-JS, 320 px, 200% text, print, and WCAG 2.2 AA checks pass |
| `wa-deploy` | Built for `web/wahlen` (`.github/workflows/wahlen.yml`, shared `scripts/deploy-upload.sh` and `scripts/check-live-portal.mjs`, `web/wahlen/public/.htaccess`, `sitemap.xml`, `robots.txt`, `just wahlen-release`); `haushalt.yml` and `te-deploy` adopt the shared scripts next | `wa-web-home` | `.github/workflows/`, `scripts/` | default | One button deploys `web/wahlen` from a verified data release archive and checks the live site; no secret is readable by a pull request |

The subdomain, its certificate, its FTP user and its DNS record are set in
`~/code/infra/all_inkl` and `~/code/infra/hetzner_cloud`, before `wa-deploy`.

**The older elections** (decided 2026-12-27, at the end of the queue; sources
and traps: [the research note](docs/research/elections-2026-12.md)):

| Package | Builds | Needs | Profile | Done when |
|---|---|---|---|---|
| `wa-history-federal` | Bundestag 1980 to 1998 from the archived federal files, eight villages from 1983 | `wa-web-charts` | default | The six totals of the research note; 1990 without places, with the reason |
| `wa-history-mirrors` | **Built (2026-12-29):** State elections 1996, 2000 and 2012 and county election 2013 from kept copies of the office's files (`channel = "mirror"`), plus county elections 1994, 1998 and 2003 from 2024 Excel transcriptions of printed reports B VII 3/5 (`channel = "transcribed"`) kept by GERDA (commit `5d042a48`), each with a bilingual provenance `note`; postal-vote counting basis set from file columns (`B2b`), 2012/2013 cross-checked against county pages | `wa-history-federal` | default | Malente's totals equal the printed reports or county pages (state 1996, 2000 and county 2003 also match statewide; 1994/1998 transcription errors in other municipalities documented); every break names its true reason |
| `wa-history-reports` | **Built (2026-12-29):** 24 historical elections visually transcribed from archived printed SH statistical reports (`report_transcription` format with strict PDF SHA-256, column-sum, Amt-equivalence and printed-percentage proof checks): Bundestag 1972 and 1976, Europe 1984–1999 (Table 6 ballot box + Table 7 amtsfreie-Gemeinde total/postal), state 1954 and 1979–1992 (with SH statewide reference totals, 1979–1992 cross-checked against independent later reports), county 1974–1990, and municipal council seats 1974–1998 (state 1958–1975 remain documented gaps because those reports are not archived; Europe 2004 `B_VII_5_5_04_S.pdf` is archived under `STATISTIK_NORD/WAHLEN_SH/europa-2004/` and not transcribed/loaded yet) | the scans in the archive | default | Every figure read visually from high-res page scans, verified against sums and printed shares, and recounted independently with zero differences |

**After W2:** `wa-municipality` (what the municipality sends). An estimate of
voter transitions is not built: it failed
[the test](docs/research/voter-transitions-2027-01.md).

What can begin at once without touching the budget: the archive, the letters,
the draft of the design, and `wa-reader-federal`.

## The calendar

*(Online as a prototype since 2026-12-27: `te-feeds-reader`, `te-store`, `te-match`,
`te-publish`, `te-web`, `te-deploy` and `te-round` are in `main`, and a timer runs
the round in its container. Six of the eight released calendars are read; the two council
calendars wait for `te-council`. What it is: [calendar.md](docs/ideas/calendar.md); what
is still open stands there, "What is decided".)*

### Milestones

| | Milestone | Done when |
|---|---|---|
| **K1** | **The dates flow** | Every feed of the [research note](docs/research/calendar-2026-12.md) is read on its schedule for two weeks; a date moved, one withdrawn and one broken source were each handled as the [draft contract](spec/draft/termine/README.md) says |
| **K2** | **To subscribe to** | The fixed calendars lie at their final address and have been subscribed to on an iPhone, an Android phone, in Google, Outlook and Thunderbird; a change arrives in each |
| **K3** | **The page** | A resident finds what is on this weekend in their village on the first screen of a phone, subscribes, and reaches the source of any date |
| **K4** | **Proposals** | Pages without a feed wait in the console with their source beside them and can be released there or through its API; the error rate of the model that reads and of the agent that releases is known and written down |
| **K5** | **People** | Someone an admin has released enters a date in a few minutes and sees it in the calendar; someone else cannot |

### Before any package

| Step | Who | Why first |
|---|---|---|
| One mail each to the tourist office, to clubs without a calendar and to the parties and groups without one | Kyell, from drafts, later | Answers take weeks; nothing waits for them |

### Packages

| Package | Builds | Needs | Shares files with | Profile | Done when |
|---|---|---|---|---|---|
| `te-feeds-reader` | `packages/event_feeds`: the reading, one module per format | | | default | Recorded answers of every source give the counts of the research note; each trait named there has a test |
| `te-store` | Schema `termine`, loader, comparison with the last reading, checks; an invented municipality in every test | `core-areas`, `te-feeds-reader` | any migration | deep | A second load of the same answer changes nothing; the database rebuilt from the sources gives the same identifiers |
| `te-match` | Places, villages, categories, and joining the same event from two sources | `te-store` | | default | Church services that stand in two sources appear once; a doubtful pair stays two and is listed |
| `te-publish` | `published.termine_*`, the `.ics`, RSS and JSON files, the second parser, the upload of what changed | `te-match` | any migration | deep | K2's files pass both parsers; an unchanged hour uploads nothing |
| `te-round` | One command for one round on any one machine: fetch, read, load, match, release, publish, upload over FTPS | `te-publish`, `te-deploy` | `packages/malenter` (`intake.py`) | default | A round that breaks anywhere leaves the last good files in place; a round without a change uploads nothing |
| `te-council` | The scheduled GitHub job that reads the two council calendars and stores the readings, no original; the round takes them over; one bad reading holds one source | `te-round` | `.github/workflows/`, `round.py` | default | The council's meetings stand in the calendar; a refusal pauses the job and holds no other source |
| `te-texts` | The text a source gives with its date, as plain text without contacts, with source and licence: on the event's page, in the feeds, in the search (Kyell, 2026-12-28) | `te-council` | any migration | default | An event of each source with texts shows its own; no markup of a source reaches the page |
| `te-tags` | Tags such as music, cinema or children, given by fixed rules from the sources' labels and the title; filter and search by them (Kyell, 2026-12-28) | `te-texts` | any migration | default | Every event of a day's reading has the tags a person expects |
| `te-run` | It runs by itself on a host of its own: the schedule and health of the round's container (`just termine-container` runs one round), the nightly dump, a report when a source stays silent; storing the council calendars' originals; its part in `~/code/infra/linux_sapling` | `te-council` | `deploy/`, `.github/workflows/` | deep | K1; the machine restarts and nothing has to be done by hand |
| `te-web` | `web/termine`: list, month, search, filters, a page per date, subscribing, sources, legal pages | `web-shared`, `te-publish` | | ux | K3; axe, 320 px and no script pass |
| `te-deploy` | The page's upload by one button and once a day (`.github/workflows/termine.yml`), beside the feeds in one folder; redirects, the 404 page, live check, sitemap | `te-web`, `wa-deploy` | `.github/workflows/`, `scripts/` | default | A full upload leaves every feed as it was; the live check passes |
| `te-review` | The proposals in `intake`, the console and its API ([draft](spec/draft/termine/console.openapi.yaml)), in the tailnet, without a password | `te-match` | any migration | ux | A proposal is decided with one key, its source in view; an agent releases a clear one through the API and is refused the others; every decision can be undone |
| `te-extract` | The labelled set, the model's call, the program's checks | `te-review` | | deep | Both models are measured on the set; a page that addresses the model yields at most a marked proposal |
| `te-submit` | Dates and, with a permission, calendars entered by people an admin released once ([idea](docs/ideas/calendar.md), "Dates from people"), signed in with the platform's one account ([idea](docs/ideas/accounts.md): `ac-trial`, `ac-login`; Kyell, 2026-12-28) | `te-run`, `ac-login` | any migration, `deploy/` | deep | Nothing of a person who was not released appears anywhere; a released person's date does without a click; blocking takes all of it back |

The subdomain, its certificate and two uploads limited to its directory stand
since 2026-12-25. The order from here: `te-council`, `te-texts`, `te-tags`, `te-run`;
`te-review` as a console for a person can follow.
