# Budget pipeline: from PDF to release folder

> **Status:** Normative · **Scope:** anyone configuring an instance or running
> a budget plan through register, load, release and freeze

This guide describes the operator workflow that takes an archived budget PDF
to a published release folder and frozen read-API answers. Starting and
migrating the database is in [database.md](database.md); discovering and
archiving source documents is in [sources.md](sources.md). Every command
reads `MALENTER_DATABASE_URL` from the environment (or the gitignored `.env`
loaded by `just`) and never takes a connection string on the command line.

## Instance configuration

An instance directory `instances/<name>/` holds everything specific to one
municipality:

### `instance.toml`

| Section / key | Required | Meaning |
|---|---|---|
| `state` | yes | Two-letter German federal state code selecting the statutory `StateProfile` from `packages/haushaltsrecht/` (e.g. `"SH"` for Schleswig-Holstein). An unknown state ends `load`, `register`, `release`, `freeze`, and `proof` with an error naming the code and the available profiles. |
| `[area]` `ars`, `name`, `level` | yes | 12-digit regional key (ARS), official name, and area level (`municipality`). |
| `[[area.former_keys]]` `ars`, `valid_to`, `valid_from`, `evidence`, `evidence_en` | no | Former 12-digit regional keys (ARS) of the same municipality before a key change: `valid_to` (last day the former key applied, required), optional `valid_from`, and non-empty German/English evidence (`evidence`, `evidence_en`). Periods must be contiguous without overlaps or gaps and must not repeat `[area].ars`. Resolved by date via `malenter.instance.ars_on_date` for elections; budget and statistics continue reading `[area].ars`. A merger of several municipalities needs several keys at once and a declared sum, and is refused, not guessed. |
| `[datasets.<id>]` `title`, `description`, `licence`, `cadence` | for `register` | Dataset catalogue entry written to `core.dataset`: title, description, SPDX licence identifier (e.g. `CC-BY-4.0`), and cadence (`yearly`, `daily`, `hourly`, `realtime`). |
| `[project]` `name` | no | Attribution name credited as reader/checker in `LICENSE.txt` (falls back to a neutral platform description when omitted). |
| `root_levels` | yes | Non-empty list of level names identifying the whole-budget root unit (e.g. `["Gesamtbudget"]`). May be placed at top level or inside `[framework]`, never both. Units of these levels — together with the overall plan unit (`Gesamthaushalt`) and annual accounts (`Jahresabschluss`) — carry `is_whole_budget = true` in `published.haushalt_unit`, `published.haushalt_correction`, and the read API. After applying migration `0018`, run a new release (`haushalt release`) before freezing (`haushalt freeze`) so the new columns are populated rather than left at their defaults; portal builds fail if a frozen answer carries corrections without `unit.is_whole_budget`. |
| `[framework]` `key_levels` | no | Levels whose numeric key (3 to 5 digits starting with a product area of the instance's state, e.g. `1`–`6` in Schleswig-Holstein) is used as the product-framework code when a plan prints no separate code (e.g. `["Produktgruppe", "Produkt"]`). Also derives dotted `printed_code` on refiled headings (a heading emptied by `[[refile]]` needs no code at all). Any key in these levels or any printed framework code that does not fit the state's framework aborts the release naming both the code and the unit, unless repaired by a reviewed `[[assign]]` entry in `corrections.toml` (for any unit — leaf, container with children below it, or held-back unit). |
| `[framework]` `moved_note` | no | Strict plain-text template naming how the municipality prints a forwarding note in a unit's name, carrying `{year}` and `{key}` once each (e.g. `"ab {year}: {key}"`, no regex). The release derives `moved_to` automatically for every plan year; a printed note whose target key matches no released unit of its named year emits a release warning rather than aborting. |
| `[framework.level_names.<lang>]` | for portal build and every `<lang>` in `[portal] languages` | Map of printed unit level words (e.g. `Produktbudget`, `Budgetgruppe`, `Sachbereich`) to plain-language labels shown on portal unit and directory views. |
| `[framework.department_heading.<lang>]` | for portal build and every `<lang>` in `[portal] languages` | `actual` and `planned` heading templates (each carrying `{year}`) for the department lens root page using the municipality's own organisational level word. |
| `[framework.areas_en]` | no | Map of single-digit top-level product-area codes (`"1"`–`"6"`) to plain-English area names shown alongside the German printed name in brackets on English portal pages. |
| `[[units.moved]]` | no | Override for a move a plan does not print or prints wrong (`plan_year`, `slug`, `year`, `key`); wins over `[framework] moved_note`. Written to `published.haushalt_unit` (`moved_to_year`, `moved_to_key`) and surfaced as `UnitRef.moved_to`. An entry whose `slug` matches no released unit of `plan_year`, or whose destination `key` matches no released unit of `year` when `year` is being released, aborts the release naming the entry. |
| `[[units.buildings]]` | no | Pairs a building unit with the task unit whose building it holds (`from_plan_year`, optional `to_plan_year`, `building_slug`, `task_slug`), written to `published.haushalt_unit.building_for_slug` and surfaced as `UnitRef.building_for`. Holds from `from_plan_year` onward until `to_plan_year` (inclusive) or a later entry for the same `building_slug`. An entry that fails to match released units in `from_plan_year` (or matches no loaded plan year) aborts the release naming the entry; in a later plan year it emits a warning without aborting. |
| `[portal]` `languages` | no | Portal languages published for this instance (e.g. `["de", "en"]`). When English (`"en"` or `"en-*"`) is listed, every entry in `corrections.toml` must provide `note_en`. |
| `[portal]` `site`, `project_name`, `source_code`, `[portal.{project,imprint,privacy,accessibility,feedback}]` (`de`, `en`) | for portal build | The portal's own origin (`site`), the project's display name (`project_name`), the source repository (`source_code`) and the localized project, legal and feedback URLs. Read by `web/haushalt` (Astro config, routes, footer, `check-llms-urls.mjs`) and by `scripts/check-live.sh --instance`; a missing entry ends the portal build with its name. |
| `[questions]` (`childcare`, `schools`, `administration`, `council`, `fire`, `roads`, `sport`, `culture`) | no | Optional mapping telling `/fragen/` (`/en/questions/`) which topic id (`{ topic = "..." }`) or product-framework codes (`{ codes = ["..."] }`) answer each resident-question slot, keeping framework codes and search words out of package code. Read and validated during `haushalt release` (stored in `published.haushalt_question_slot`, migration `0020`, and served as `question_targets` in `getTopics`): any unknown slot or dead topic/code aborts the release. Because code-targeted slot totals are computed from `published.haushalt_question_slot`, changing any `[questions]` code requires running `haushalt release` and `haushalt freeze` again before rebuilding the portal; the portal build refuses missing or mismatched `question_targets`. |
| `[schedule_row_keys.<schedule>]` | no | Optional mapping from normalized printed row labels to stable row keys for dynamic statutory schedules (such as `credit_like_nr9` lease tables), keeping municipality-specific labels out of package code. Applied during `haushalt load` and `haushalt release`; when a mapped row's printed label changes across years, `getSchedules` attaches a `definition_change` mark on that point and in `series.breaks`. |

### `topics.toml` (optional)

Defines curated everyday topics (`[[topics]]` entries with `id`, German and
English names/descriptions/synonyms, `measure` `"expenses"`, `"income"` or
`"interest"`, `codes`, `unit_names`, optional `items` / `items_group_rest`,
`featured`, and `link_development`). Read and validated during `haushalt release`
against the released plans: any dead `codes`, `unit_names`, or `items` selector
that matches nothing across the released plans aborts the release before commit.
Validated topic definitions and `[questions]` slot targets are stored in
`published.haushalt_topic_release`, `published.haushalt_topic`, and
`published.haushalt_question_slot` (migration `0020`) and served through
`getTopics` (`/v1/budget/{ars}/topics.json`). The portal never reads
`topics.toml` directly.

### `sources/<id>.toml` and `<stem>.state.json`

Beside the discovery rules documented in [sources.md](sources.md), loading a
document requires:

- `id`: stable source identifier matching `"source"` in `<stem>.state.json`.
- `title` and `publisher`: non-empty strings written to `core.source` (and
  updated on subsequent loads when changed).
- `address` or `base`: source URL recorded in `core.source`.
- `licence` and `terms` (optional): publisher licence and terms-of-use note.
- `[load]` `reader` (optional, default `"budget_pdf"`): name of the sandboxed
  reader that turns archived files from this source into the neutral
  `malenter.reading.Reading` format ([`spec/readings/budget_reading.md`](../../spec/readings/budget_reading.md)).
  `"kslplus"` reads the archived answers of a KSLplus budget portal; its
  loads are account figures, never a plan of their own ("Account figures from
  a budget portal" below).
- A state entry may carry `supplement` (the number of the supplementary
  budget) where the file itself does not say it, and its `archive_path` tells
  apart files that share a name.

### `corrections.toml` (optional)

Lists reviewed corrections for defects and omissions printed in the official
PDFs themselves. Eight kinds exist; pick the narrowest one the evidence supports:

| Kind | When to use | Effect |
|---|---|---|
| `[[hold_back]]` | A table is wrong and the right figures cannot be proven from the document or another published document. | Omits the table from the release and records it under `held_back` and `published.haushalt_held_back`. |
| `[[zero_table]]` | A unit's printed table erroneously prints another unit's (for example the overall budget's) figures and the document's own arithmetic and overviews prove that the unit's own figures are `0` in every cell. | Replaces every cell with `0`, proves both halves during release (printed table equals the overall plan on shared rows; parent minus other children equals `0` on plan/commitment columns and `overview_pages` confirm historical columns), records one entry per table in `published.haushalt_correction` (`kind = 'zero_table'`, keeping `printed_totals` reachable) and `manifest.json["zeroed_tables"]`, and releases the unit like any 0-EUR unit. |
| `[[refile]]` | Only the printed unit heading is wrong; the table's figures belong to another unit of the same budget plan. | Files the table under the target unit before arithmetic and structure checks, and records it under `refiled` and `published.haushalt_correction`. |
| `[[amend]]` | A specific printed amount is wrong (or blank) and the right figure is proven from the document's own arithmetic or another published document. | Replaces that cell before re-running `malenter.statement_checks.check` and the structure check, publishes the corrected amount, and records it under `amended` and `published.haushalt_correction`. |
| `[[assign]]` | A budget-plan unit prints no valid product-framework code (and does not derive a valid one via `[framework] key_levels`, including when a misprinted code or key does not fit the state's framework), and the evidence proves which framework code it belongs to. | Writes the reviewed code to `published.haushalt_unit` so the task lens and multi-year series group the unit under its code instead of `unassigned`, and records it under `assigned` in `manifest.json`. |
| `[[supplement_unit]]` | A supplementary budget's partial plan cannot be paired to its plan unit by framework code and `previous`-column equality alone (for example, when two units have identical `previous` columns or the supplement amends one product inside a combined plan unit). | Pairs the supplement table with `plan_slug` during release (either replacing rows with `new` or, with `partial = true` and declared `unamended_rows`, verifying `previous + unamended_rows == plan` on every row and adding the delta `new - previous` while marking derived cells `supplement_derived = 'partial_delta'`), and records it under `supplement_units` in `manifest.json`. |
| `[[tax_overview_column]]` | A preliminary-report tax overview table (§ 6 Abs. 1 Nr. 1 GemHVO) prints a typo or wrong column kind (for example `"Ergebinis"` or `"Ergebnis"` over a column that actually prints plan figures). | Classifies that column as `result` or `plan` during release (checking `printed_head` strictly against the loaded table when that document is loaded; reporting unapplied entries when that document is absent or held back), writes the entry to `published.haushalt_tax_overview_correction` and `manifest.json["tax_overview_corrections"]`, and surfaces it in `getTaxOverview`. |
| `[[tax_overview_cell]]` | A specific printed cell in a preliminary-report tax overview table disagrees with the released annual accounts beyond 1,000 EUR rounding (for example an older plan printing a figure in a result column that disagrees with the released annual accounts and is corrected in a later plan). | Verifies `printed_eur` and `accounts_eur` strictly against the loaded table and annual accounts, records the reviewed German/English explanation in `published.haushalt_tax_overview_correction` and `manifest.json["tax_overview_corrections"]`, and surfaces it in `getTaxOverview`. |

#### `[[hold_back]]`

| Field | Required | Meaning |
|---|---|---|
| `plan_year` | yes | Positive budget year of the plan. |
| `reason` | yes | Plain-language German reason shown on the portal's German pages (`/methode/`), in the release summary and in `manifest.json`; visitor copy, so German like `note`. |
| `note_en` | no | The same reason in plain English for the English pages. |
| `level` | unless `slug` is set | Printed unit level word (e.g. `"Budgetgruppe"`, `"Gesamtbudget"`). |
| `key` | no | Printed unit key. Omit `key` (without `slug`) to match a unit that has no key (e.g. `Gesamtbudget`). |
| `slug` | no | Unit slug (e.g. `"1203-produktgruppe-551"`) to single out one unit when two units share level and key, or to target a unit directly. |
| `statement` | no | `"result"` or `"financial"`. Omit to hold back both statements of the unit. |
| `note_en` | when `[portal] languages` includes English | English explanation of why the table was held back; carried in `published.haushalt_held_back`, `manifest.json` and the frozen API (`held_back_tables`), not currently displayed by the portal. |

Every `[[hold_back]]` entry must match at least one loaded table; an unmatched
entry aborts the release so stale corrections are caught.

#### `[[zero_table]]`

Replaces an entire misprinted unit table with `0` in every cell when the
document itself proves both halves: (1) every printed cell of the table equals
the overall plan's cell on shared rows (with partial financial row 36 compared
against overall row 36 minus the whole-budget balance sub-rows `35c` and `35e`),
and (2) the unit's
parent minus its other children equals `0` on every plan and commitment column
(and historical columns that the parent cannot prove alone because of retired
sibling units are covered by declared `overview_pages` printed in the same
document). Recorded once per table in `published.haushalt_correction`
(`kind = 'zero_table'`, `printed_pages`, `evidence_pages`, `printed_source`,
`printed_totals`) and `manifest.json["zeroed_tables"]`:

| Field | Required | Meaning |
|---|---|---|
| `plan_year` | yes | Positive budget year of the plan. |
| `statement` | yes | `"result"` or `"financial"`. |
| `level` | unless `slug` is set | Printed unit level word (e.g. `"Budgetgruppe"`). |
| `key` | no | Printed unit key (e.g. `"3103"`). |
| `slug` | unless `level` is set | Unit slug to target or disambiguate a unit directly. |
| `pages` | yes | 1-based PDF pages on which the erroneous table is printed (stored as `printed_pages` in `published.haushalt_correction` and the read API). |
| `evidence_pages` | yes | 1-based PDF pages carrying the proof (overviews, parent tables, target unit pages). |
| `printed_source` | yes | What the erroneous table actually printed (currently `"overall"`). |
| `overview_pages` | when a historical column cannot be proven by parent minus siblings alone | 1-based PDF pages of the preliminary-report overviews printing `0` for the unit in those historical columns. |
| `group` | no | Optional `[[correction_group]]` id so result and financial zeroed tables fold into one portal notice per page. |
| `reason` | yes | Technical evidence explaining both halves of the proof. |
| `note` | yes | Plain-language German one-sentence reader note for German portal pages. |
| `note_en` | when `[portal] languages` includes English | Faithful English rendering of `note` for English portal pages. |

If either half of the proof fails, or `pages` does not match the loaded
table, the release aborts naming the offending entry and mismatch.

#### `[[refile]]`

Moves one table of a budget plan whose printed unit heading is wrong to the
unit it belongs to. The release applies them before its checks and lists each
in `manifest.json` under `refiled` and in `published.haushalt_correction`:

| Field | Required | Meaning |
|---|---|---|
| `plan_year` | yes | Budget year of the plan. |
| `page` | yes | PDF page the table starts on. |
| `statement` | yes | `"result"` or `"financial"`. |
| `level`, `key` | yes | Level and key of the unit the table belongs to. |
| `slug` | no | That unit's slug, when two units share level and key. |
| `reason` | yes | The evidence, shown in the release summary and `manifest.json`. |
| `note` | yes | Plain German sentence for the portal's readers naming the printed heading and where the figures belong. |
| `note_en` | when `[portal] languages` includes English | Faithful English rendering of `note` for English portal pages. |

An entry that matches no table of a budget plan, or whose unit is not in that
plan's load, aborts the release. Annual accounts are never refiled.

#### `[[amend]]`

Corrects one proven misprinted amount (one entry per cell, no ranges or
formulas) before re-checking the table with `malenter.statement_checks.check` and
running the structure check. Every applied amend is recorded in `manifest.json`
under `amended` and in `published.haushalt_correction`:

| Field | Required | Meaning |
|---|---|---|
| `plan_year` | yes | Budget year of the plan. |
| `statement` | yes | `"result"` or `"financial"`. |
| `level` | yes | Unit level word (e.g. `"Produktgruppe"`, `"Gesamthaushalt"`). |
| `key` | no | Unit key; omit when the unit prints no key (e.g. `Gesamthaushalt`). |
| `slug` | no | Unit slug to disambiguate when two units share `level` and `key`. |
| `page` | yes | PDF page the amount is printed on. |
| `row` | yes | Model form row number of the line. |
| `item` | no | Printed item number (e.g. `"4562000"`) when amending an item below a row. |
| `column` | yes | Printed column number. |
| `printed` | unless cell is blank | Printed amount in whole euros as read by the reader; omit when the document prints nothing in that cell. Checked strictly so stale entries abort instead of silently overwriting re-read values. |
| `corrected` | yes | Proven amount in whole euros shown in the release (must differ from `printed`). |
| `note` | yes | One or two sentences in plain German for the portal's readers explaining why the corrected amount is right. |
| `note_en` | when `[portal] languages` includes English | Faithful English rendering of `note` for English portal pages. |

An amend whose table, line or column does not exist, whose `printed` value does
not match the current load, that duplicates another entry for the same cell, or
that leaves the table failing or incomplete under `malenter.statement_checks.check`
aborts the release naming the offending entries. Annual accounts are never
amended.

The archive-gated test
`packages/haushalt/tests/integration/test_correction_evidence.py` recomputes the
evidence from the PDFs with a reader of its own: an `[[amend]]` that no printed
figure proves fails it.

#### `[[assign]]`

Assigns a reviewed product-framework code to one budget-plan unit whose plan
prints no valid code (and whose key does not already derive a valid code via
`[framework] key_levels`, including a misprinted code or key that does not fit
the state's framework and would otherwise abort the release), so the unit
appears under its product area and group in the task lens instead of
`unassigned`. Every applied assignment is written to
`published.haushalt_unit.code` and recorded in `manifest.json` under
`assigned`:

| Field | Required | Meaning |
|---|---|---|
| `plan_year` | yes | Positive budget year of the plan. |
| `slug` | unless `level` is set | Unit slug (e.g. `"produktbudget-810101"`) to target a unit directly or disambiguate when two units share `level` and `key`. |
| `level` | unless `slug` is set | Printed unit level word (e.g. `"Produktbudget"`, `"Budgetgruppe"`). |
| `key` | no | Printed unit key; omit (without `slug`) to match a unit that prints no key. |
| `code` | yes | Dot-separated product-framework code matching the instance state's product framework (`haushaltsrecht`, e.g. `"1.2.6.00"` under Schleswig-Holstein's `frameworks/product_areas.toml`). |
| `reason` | yes | Human-readable evidence (framework name, the unit's code in another plan, the products it contains) shown in the release summary and `manifest.json`. |
| `note_en` | when `[portal] languages` includes English | English explanation of why the framework code was assigned; carried in `manifest.json`, not currently displayed by the portal. |

An `[[assign]]` entry whose unit does not exist in that plan's load, matches
multiple units ambiguously, duplicates another assignment for the same unit,
already prints a valid framework code, already derives a valid code from
`key_levels`, names an invalid code or unknown product area, or assigns a
3-part group code whose unit name conflicts with a printed product group of the
same code aborts the release naming the entry (assign a 4-part product code
such as `"1.2.6.00"` so the product group keeps its framework name). When a
unit has no printed or key-derived code at all (as opposed to repairing an
unfit printed/key code), it must also have a released result table and be a
task-lens leaf (no descendant with a released result table). Repairing an unfit
printed or key-derived framework code is allowed on any unit — leaf, container
with children below it, or held-back unit. Annual accounts are never
assigned. Leave units whose framework code cannot be proven with confidence
unassigned rather than guessing.

#### `[[supplement_unit]]`

Pairs a supplementary budget's partial plan with a unit of its base plan when
generic matching (normalized framework code with `[[assign]]`, disambiguated by
exact `previous`-column equality across every printed row) cannot resolve the
unit on its own. Every applied entry is recorded in `manifest.json` under
`supplement_units`:

| Field | Required | Meaning |
|---|---|---|
| `plan_year` | yes | Positive budget year of the plan the supplement amends. |
| `supplement` | yes | Supplement number (`1` for the 1st supplementary budget). |
| `supplement_slug` | unless `supplement_level` or `supplement_key` is set | Slug of the unit as printed in the supplementary budget (e.g. `"produkt-12600"`). |
| `supplement_level` | optional selector | Printed unit level word in the supplement (e.g. `"Produkt"`). |
| `supplement_key` | optional selector | Printed unit key in the supplement (e.g. `"12600"`). |
| `statement` | no | `"result"` or `"financial"`; omit to match both statements of that supplement unit. |
| `plan_slug` | yes | Target unit slug in the base plan (e.g. `"produktbudget-810101"`). |
| `partial` | no (default `false`) | Set `true` when the supplement amends only one product inside a combined plan unit: applies the supplement's delta (`new - previous`) to the plan unit so unamended sibling products remain intact. Every updated cell is marked `supplement_derived = 'partial_delta'` (`derived: true` in the API) because `plan + (new - previous)` is derived rather than printed verbatim. |
| `unamended_rows` | when `partial = true` and sibling amounts are non-zero | TOML inline table mapping base row numbers (as strings, e.g. `{ "11" = 700, "13" = 10800 }`) to the whole-euro amounts of unamended sibling products bundled into `plan_slug`. Requires `partial = true` and `statement`. Expanded through the model-form total rules so every printed row is strictly checked (`plan == previous + expected_offset`); any unexplained deviation still holds the supplement back. |
| `reason` | yes | Human-readable evidence explaining the pairing, recorded in `manifest.json`. |
| `note` | optional | Plain-language German reader note explaining the pairing for German portal pages; carried in `manifest.json`. |
| `note_en` | when `[portal] languages` includes English | English explanation of why the pairing is needed; carried in `manifest.json`. |

For `partial = true` entries, `manifest.json["supplement_units"]` also lists
every cell written with `supplement_derived = 'partial_delta'` under
`derived_cells` so the portal can explain which figures were derived.

When a loaded supplementary budget is evaluated, any `[[supplement_unit]]`
entry for that `(plan_year, supplement)` whose `plan_slug` does not exist in
the plan or that matches no table in the supplement aborts the release.

#### `[[tax_overview_column]]`

Corrects a misprinted or mislabeled column head in the statutory
preliminary-report tax overview table (§ 6 Abs. 1 Nr. 1 GemHVO, in 1,000 EUR).
Every applied entry is persisted in `published.haushalt_tax_overview_correction`,
listed in `manifest.json["tax_overview_corrections"]`, and returned by
`getTaxOverview`:

| Field | Required | Meaning |
|---|---|---|
| `plan_year` | yes | Budget year of the plan or supplementary budget containing the table. |
| `supplement` | for supplements | Supplement number (`1` for the 1st supplementary budget); omit for yearly budget plans. |
| `page` | yes | 1-based PDF page where the tax overview table stands. |
| `fiscal_year` | yes | Fiscal year of the column being corrected. |
| `printed_head` | yes | Exact column head printed above the year (for example `"Ergebinis"` or `"Ergebnis"`), or `""` for an unlabeled column; verified strictly against the loaded table so stale entries fail. |
| `corrected_kind` | yes | Resolved kind: `"result"` or `"plan"`. |
| `reason` | yes | Evidence explaining the correction, shown in the release summary and `manifest.json`. |
| `note` | yes | Plain-language German reader note surfaced in `getTaxOverview`. |
| `note_en` | when `[portal] languages` includes English | Faithful English rendering of `note` for English portal pages. |

#### `[[tax_overview_cell]]`

Documents a specific printed cell in a preliminary-report tax overview table
that disagrees with released annual accounts beyond 1,000 EUR rounding:

| Field | Required | Meaning |
|---|---|---|
| `plan_year` | yes | Budget year of the plan or supplementary budget containing the table. |
| `supplement` | for supplements | Supplement number (`1` for the 1st supplementary budget); omit for yearly budget plans. |
| `page` | yes | 1-based PDF page where the tax overview table stands. |
| `fiscal_year` | yes | Fiscal year of the column containing the cell. |
| `line_code` | yes | Canonical tax-overview line code (for example `"gewerbesteuerumlage"`). |
| `printed_eur` | yes | Whole-euro amount printed in the overview table (verified strictly against the loaded cell). |
| `accounts_eur` | yes | Whole-euro amount reported in the released annual accounts (verified strictly against annual accounts when loaded). |
| `reason` | yes | Evidence explaining the discrepancy, shown in the release summary and `manifest.json`. |
| `note` | yes | Plain-language German reader note surfaced in `getTaxOverview`. |
| `note_en` | when `[portal] languages` includes English | Faithful English rendering of `note` for English portal pages. |

**Unlabeled columns and accounts verification:** Older budget plans print
year headers without `"Ergebnis"` or `"Plan"` labels. During release, each
unlabeled column is classified and logged in the release summary:

1. `fiscal_year >= plan_year` is always `"plan"`.
2. When annual accounts are released for `fiscal_year`, the column's single
   accounts are compared against annual accounts within 1,000 EUR rounding:
   zero discrepancies classify it as `"result"`; a column with 1–2 isolated
   discrepancies where at least half of comparable lines agree with annual
   accounts (including `plan_year - 1`) also classifies as `"result"` so each
   specific cell discrepancy is flagged rather than hiding the whole column as
   a plan; more than 2 discrepancies, or strictly more than half of comparable
   lines differing (for example 2 of 3), classify it as `"plan"`. Any
   unlabeled column can also be classified explicitly via
   `[[tax_overview_column]]` with `printed_head = ""`.
3. Without annual accounts for that year, a cameral-budget footnote or
   `fiscal_year <= plan_year - 2` classifies as `"result"`, otherwise `"plan"`.

Every column classified as `"result"` (or printed as `"Ergebnis"`) is verified
against released annual accounts' single accounts (`Ergebnisrechnung` item
lines) whenever accounts are released for that fiscal year. Lines without a
1:1 single account (such as `"sonstige_finanzzuweisungen"`) or absent from
that year's accounts are logged in the release summary as uncompared. Per
`(line_code, fiscal_year)`, the newest overview `"result"` wins; only when
that newest overview `"result"` itself disagrees with released annual accounts
beyond 1,000 EUR rounding does the annual accounts figure take precedence
(`precision_eur = 1`, `source_kind = "annual_accounts"`), with the difference
printed in the release summary, written to
`manifest.json["tax_overview_accounts_diffs"]`, and recorded in
`published.haushalt_tax_overview_correction`; any section subtotal or balance
row recomputed after such an override is published with
`source_kind = "calculated"`, `document_sha256 = null`, `page = null`, and
every contributing source document and page listed in `calculated_sources`
(`sources` in `getTaxOverview`). After applying migration `0017`
to an existing database, reload existing budget plans and supplementary
budgets with `haushalt.load` so `haushalt.tax_overview_table` is populated;
any `[[tax_overview_column]]` or `[[tax_overview_cell]]` entry targeting an
unloaded or held-back document is logged as unapplied rather than aborting
the release.

## Step by step

### 1. Register datasets

```sh
uv run --locked python -m haushalt.register --instance instances/<name>
```

- **Needs:** a migrated database ([database.md](database.md)), `[datasets.<id>]`
  in `instance.toml`, and `MALENTER_DATABASE_URL` with the **database owner's**
  rights (other roles cannot write `core.dataset` and fail with an error saying
  so).
- **Prints / exits:** one line per dataset showing `created`, `updated` or
  `unchanged`, its SPDX licence, cadence and title. Exits `0` on success, `1`
  on error.
- **Person decides:** confirm the dataset's title, description, SPDX licence
  and cadence before the first release, and re-run whenever those metadata
  change.

### 2. Load a budget plan, supplementary budget or annual accounts document

```sh
uv run --locked python -m haushalt load \
  --instance instances/<name> \
  --source <id> \
  --plan-year <year> \
  --fetched-at <ISO date or timestamp> \
  /path/to/Haushaltsplan_<year>.pdf
```

The loader dispatches the archived file to the sandboxed reader declared under
`[load].reader` in `instances/<name>/sources/<id>.toml` (default `budget_pdf`)
and checks the resulting core neutral reading
([`spec/readings/budget_reading.md`](../../spec/readings/budget_reading.md)).
It refuses any `--plan-year` that does not match a year carried by the reading.

For a **two-year budget** (*Doppelhaushalt*) whose file holds tables for two
plan years, run `haushalt load` once for each `--plan-year` (the load summary
lists any other plan year(s) present in the document that were not loaded in
that run). `haushalt.current_load` keeps the newest load per
`(document_id, plan_year)`, so both plan years stand side by side under the same
`core.document`, and preliminary-report tax overview tables shared by both loads
are deduplicated by `(document_sha256, page)` during release.

For a supplementary budget PDF (`1._Nachtragshaushalt..._<year>....pdf`), load
the base budget plan for `<year>` first, then run the same `haushalt load`
command with the supplementary PDF:

```sh
uv run --locked python -m haushalt load \
  --instance instances/<name> \
  --source <id> \
  --plan-year <year> \
  --fetched-at <ISO date or timestamp> \
  /path/to/1._Nachtragshaushalt_<year>.pdf
```

- **Supplementary budget rules:** the loader verifies that the supplement's
  fiscal year matches `--plan-year` (refusing cleanly naming both years if
  not), verifies that a current base plan load exists for `(area, plan_year)`
  (refusing cleanly if not), verifies that every table in the PDF agrees on
  one supplement number (refusing mixed numbers), records `supplement` and
  `amends_load_id` on `haushalt.load`, stores each column's `supplement_part`
  (`previous`, `more`, `less`, `new`, `change`) on `haushalt.amount`, and
  leaves the base plan load untouched. Where `sources/<stem>.state.json`
  records `last_modified` (or `source_date`), the calendar date is stored in
  `core.document.source_date`.

For an annual accounts PDF (`Jahresabschluss_<year>_ohne_Teilrechnungen.pdf`),
pass the closing year with `--fiscal-year <year>` (an alias of `--plan-year`):

```sh
uv run --locked python -m haushalt load \
  --instance instances/<name> \
  --source <id> \
  --fiscal-year <year> \
  --fetched-at <ISO date or timestamp> \
  /path/to/Jahresabschluss_<year>_ohne_Teilrechnungen.pdf
```

- **Needs:** `MALENTER_DATABASE_URL` as a role with `malenter_loader` rights,
  the archived document whose filename is recorded in `sources/<stem>.state.json`,
  and `title`/`publisher` set in `sources/<id>.toml`.
- **Cents and rounding (annual accounts):** every printed total, item sum,
  financial sub-row (`35a`–`35c`), and comparison column (`Ansatz - Ist` on
  `Ergebnisrechnung`, `Ist - Ansatz` on `Finanzrechnung`) is checked in exact
  cents with zero tolerance **before** rounding. Passing amounts are then
  stored in `haushalt.amount.amount_eur` rounded half away from zero to whole
  euros, while the exact printed cent value is kept in
  `haushalt.amount.amount_cents` for cross-document release checks. The
  comparison column is checked and never stored as amounts. All tables of an
  annual accounts document attach to one overall unit (`slug = jahresabschluss`).
- **Prints / exits:** one summary line with the new load id, unit count, table
  count broken down across `exact`, `rounding`, `sums_only`, `unchecked`,
  `failed` and `incomplete`, line count, amount count, and load diagnostics
  (`skipped_pages`, `outlined_pages`, `tax_overview_unreadable`, persisted on
  `haushalt.load` since migration `0029`, `schedules_unreadable` persisted since
  migration `0039` and printed as `unreadable schedules: ...` including any
  isolated schedule-table refusals, plus any remaining plan year(s) in a
  two-year document). Exits `0` when committed, `1` with `error: <reason>`
  on stderr otherwise (leaving the database unchanged).
- **Person decides:** inspect the `failed` and `incomplete` counts. Re-loading
  a document under the same `--plan-year` after a reader fix or correction
  creates a new load without overwriting
  earlier ones; for each fiscal year, the release picks the latest load among
  annual accounts (`annual_accounts`) and the latest load among all other
  document kinds (so e.g. `budget_statute` and `budget_plan` share one plan
  slot per year while plans and annual accounts coexist).

### 3. Release checked plans

```sh
uv run --locked python -m haushalt.release \
  --instance instances/<name> \
  --out _workspace/release \
  --released-by "<your name>" \
  --note "<what changed>"
```

- **Needs:** `haushalt` registered in `core.dataset` (Step 1), at least one
  loaded plan (Step 2), `--released-by` set explicitly, and
  `MALENTER_DATABASE_URL` as a login role that may `SET LOCAL ROLE
  malenter_release`. After applying migration `0039`, every released plan and
  applied supplement must come from a post-0039 load (`haushalt.load.schedules_unreadable
  IS NOT NULL`); `haushalt release` refuses pre-0039 loads and instructs the
  operator to run `just budget-load`, `just budget-release`, and `just
  budget-freeze` again. When statutory schedules are present, the release
  exports `schedule_tables.csv`, `schedules.csv`, and `schedule_checks.csv`
  beside `datapackage.json`.
- **Prints / exits:** a release header (label `YYYY-MM-DD.<n>`, release id,
  output path) and, per plan:
  - verdict (`released` or `not released`), unit and table counts, plan-year
    totals (`income`, `expenses`, `result` in EUR);
  - every held-back table with its unit, statement, part and reason;
  - blocking structure mismatches in the plan's own year column (with unit
    count);
  - other-year structure differences under their own non-blocking heading (with
    unit count);
  - for supplementary budgets loaded against a passing plan year: applied in
    ascending supplement order without altering the base plan load in
    `haushalt.*`. Each supplement is evaluated all-or-nothing: its
    `amends_load_id` must match the current base plan load (reloading a base
    plan holds back older supplement loads until they are reloaded), every
    table must pass `exact` or `rounding`, both the overall result plan and the
    overall financial plan must be present with `previous` and `new` columns,
    every partial table must match a unique plan unit (by normalized framework
    code after `[[assign]]` — or by printed `(level, key)` when the supplement
    unit prints no framework code and no framework-code match exists —
    disambiguated by exact `previous`-column equality across every printed row
    and item, or by a reviewed `[[supplement_unit]]` entry), every matched
    table's `previous` column must equal the plan's current figure on every
    printed row and printed item (for `partial = true`, `previous` plus the
    declared `unamended_rows` expanded through the model-form rules must equal
    the plan figure on every row), when no partial financial table prints
    financing rows 37–43 and the overall financial plan amends rows 37–42 whose
    `previous` matches the plan's financial leaves to 0 EUR and strictly one
    financial leaf carries the plan's financing activity, only the changed
    financing rows (37–43) are attributed to that unique financing leaf with
    `page` null, `supplement_derived = 'overall_attribution'` (API
    `supplement_page: null` and `derived: true` on the leaf, while the
    whole-budget root still verifies against
    `published.haushalt_supplement_overall` and cites the printed overall page),
    dropping only changed extra financing items below row 36 while leaving
    unchanged financing items untouched without duplicating explicit rows, and
    every
    printed row of both overall plans (`new` column) must match the figures in
    force (rows 1–22 of the overall result plan and rows 1–43 of the overall
    financial plan reconcile against leaf sums across both 26- and 27-row
    partial result forms; overall result closing rows 23–25 are matched by
    statutory Muster 1 role across 24- and 25-row forms, taking the
    supplement's printed `new` or recomputing the result after reserve when
    omitted, carrying zero-EUR supplement-only rows with supplement provenance
    and holding back non-zero unplaceable rows; overall financial cash rows
    44–48 take the supplement's printed `new` where printed or keep the plan's
    cash balance — never letting an unpopulated opening-cash row
    (`previous = 0, new = 0`) overwrite a non-zero printed opening cash balance —
    verifying row 44 = 36 + 43 and row 48 = 44 + 45 - 46 + 47).
    Any failure holds back the whole supplement under
    `manifest.json["held_back"]` with its reason and releases the plan as first
    decided (or through earlier passing supplements); supplements loaded for an
    unreleased plan year are likewise reported as held back in the summary. For
    each applied supplement, figures in force take `new` where printed (or
    `plan + (new - previous)` for a reviewed `partial = true` pairing, marked
    `supplement_derived = 'partial_delta'` and API `derived: true`) and the
    plan figure otherwise, new item lines printed by the supplement are added
    with supplement provenance, plan items below rows whose amount changed and
    that the supplement reprints without them (or extra financing items
    replaced by explicit rows 37–43) are dropped from figures in force —
    while items below rows reprinted unchanged stay in force — counted and
    reported in the summary and `manifest.json["supplements"]`, and preserved
    in `published.haushalt_dropped_item` so `getUnit` keeps their original
    amount and provenance under `replaced` (`amounts[i] = null`), intermediate
    upper units are recomputed from their leaves in force (mapping 26- and
    27-row partial result forms per unit; `page` null,
    `supplement_derived = 'upper_sum'`, API `supplement_page: null` and
    `derived: true`), the whole-budget root keeps the supplement's printed
    overall page, every applied supplement's printed overall result and
    financial rows (`new` column) are persisted in
    `published.haushalt_supplement_overall` (so whole-budget totals can verify
    numeric equality and cite their printed pages without duplicating rows in
    `amounts.csv`, `amounts.parquet`, or `units.csv`), and every changed
    published cell carries `supplement` and `replaced_*` provenance pointing
    back to the original plan;
  - for annual accounts: per-year release status, table counts, held-back
    tables, and two non-blocking cross-document checks persisted in
    `published.haushalt_accounts_check` — the previous-year chain in exact
    cents against earlier released accounts, and whole-euro differences
    (income, expenses, result) against every released budget plan printing a
    previous-year result column for that closing year;
  - for preliminary-report tax overviews (§ 6 Abs. 1 Nr. 1 GemHVO): every
    passing overview table loaded into `haushalt.tax_overview_table` is
    reconciled across all released plans and applied supplements, verified
    against released annual accounts' single accounts (with accounts winning
    where a printed result differs beyond 1,000 EUR rounding), written to
    `published.haushalt_tax_overview` (`tax_overview.csv`) and
    `published.haushalt_tax_overview_correction`, and summarised with its
    released row count, applied `[[tax_overview_column]]` entries, and
    any annual-accounts discrepancies. Footnotes marking cameral-budget years
    are preserved so `haushalt.freeze` derives `breaks` automatically in
    `getTaxOverview` (`/v1/budget/{ars}/tax-overview.json`);
  - for income row-sum checks (migration `0019`): for every fiscal year and
    view (`default`, `planned`, `plan_actual`, `original_plan`),
    `haushalt.release` sums the individual accounts of every ordinary-income
    kind and of the transfer-levies and interest-paid blocks, compares each sum
    against the printed row (treating half-euro-per-account cent rounding on any
    `actual` column — annual accounts or plan actual — as `rounding`, keeping
    `plan` columns `mismatch`, and recording row-only levy fallbacks without
    single accounts as `unverified` with `accounts_sum_eur` null), persists the
    check outcomes in `published.haushalt_income_check` (read back by
    `getIncome`), and reports the counts and any `mismatch` rows (year, view,
    section, slug, accounts sum, printed row, and gap) in the release summary;
  - for cash roll-forward and annual-accounts column-fill checks (migration
    `0029`): `haushalt.release` checks every released document's overall
    financial cash rows (`44`–`48`) for year-to-year roll-forward continuity
    (`closing[t] == opening[t+1]` within 1 EUR rounding) and post-supplement
    original-plan basis (`ok`, `not_comparable`, `partial_original_basis`,
    `absent`), storing the result in `published.haushalt_cash_check`, and checks
    every non-closing `actual` column of released annual accounts for an
    unpopulated all-zero column beside a non-zero closing result (storing
    `filled = false` in `published.haushalt_accounts_column_check` so frozen
    `getAccounts` marks that column `unfilled: true` and never treats it as a
    0-EUR prior-year figure). It also carries `skipped_pages`, `outlined_pages`,
    `tax_overview_unreadable`, `tax_overview_omitted`, `zeroed_tables`, and any omitted `failed` or
    `incomplete` tables into `published.haushalt_document` and `manifest.json`.
    After applying migration `0029` to an existing database, reload existing
    budget plans, supplementary budgets, and annual accounts with
    `haushalt.load` so the five dated overall financial plans (`2021`,
    `2023`–`2026`) and load diagnostics (`skipped_pages`, `outlined_pages`,
    `tax_overview_unreadable`) are populated before running `haushalt.release`.
  - for curated everyday topics (migration `0020`): reads
    `instances/<name>/topics.toml` (empty list when absent), validates every
    `codes`, `unit_names`, and `items` selector against the released plan trees
    and detailed unit tables before committing (aborting the release naming
    every dead selector rather than leaving a broken topic for the portal
    build), and persists the release marker in `published.haushalt_topic_release`
    and the validated definitions in `published.haushalt_topic` (read back by
    `getTopics`).
  Writes `amounts.csv`, `amounts.parquet`, `units.csv`, `documents.csv`,
  `tax_overview.csv` (when tax overview tables are present),
  `datapackage.json`, `LICENSE.txt` and `manifest.json` (including `held_back`
  entries for every held-back table and held-back supplementary budget, plus
  `supplements`, `supplement_units`, `tax_overview_corrections`,
  `tax_overview_accounts_diffs`, `tax_overview_omitted`, `tax_overview_unreadable`,
  `skipped_pages`, `outlined_pages`, and `zeroed_tables` when present)
  under `<out>/haushalt/<label>/`
  ([spec/release/haushalt/README.md](../../spec/release/haushalt/README.md)).
  Exits `0` if at least one plan was released, `1` otherwise or on error.
- **Person decides:**
  - Verify legal clearance of the sources (licence, terms of use, database
    rights, personal data — [ARCHITECTURE.md](../../ARCHITECTURE.md),
    "Release") before putting your name in `--released-by`.
  - Review every held-back table and any blocking mismatch. If the official PDF
    itself prints a wrong table, review the rendered page and add the narrowest
    supported entry to `corrections.toml` (`[[refile]]` when only the heading
    is wrong, `[[amend]]` when a specific printed amount is wrong and the right
    figure can be proven, or `[[hold_back]]` when it cannot be proven), then
    re-run.
  - Check other-year structure differences to distinguish expected departmental
    reorganisations from real reader problems.

#### Account figures from a budget portal

A printed plan stops at product and row of the model form. Where a loaded
source's reader is `kslplus`, the release adds the single accounts below:

- For every row of a product (first part, without a printed breakdown) it sums
  the portal's accounts of that product, row and year: the plan's, plus the
  changes of its supplementary budgets.
- Where the sum is the released figure, the accounts become the row's items in
  `published.haushalt_amount`, each with the portal file's SHA-256 and
  `source_line`. The file is listed in `published.haushalt_document` with the
  kind `budget_data`.
- Where it is not, the released figure stands without accounts, and the
  release log and `manifest.json` (`account_figures`) name the cell with both
  figures.
- A file whose own totals do not add up, or most of whose figures are not the
  released plan's, is left out whole and named; `--require-complete` then
  fails, because the source declares the wrong file.
- A later year the printed supplementary budget leaves alone takes the plan's
  accounts without the portal's change (`cells_without_supplement`).

Rows, totals, checks and every other figure are the printed documents' in both
cases. To release from the PDFs alone, load no `kslplus` source.

### 4. Freeze read-API answers

```sh
uv run --locked python -m haushalt.freeze \
  --instance instances/<name> \
  --release <label or latest> \
  --population-api-dir _workspace/release \
  --out _workspace/release/haushalt/<label>/api
```

- **Needs:** `--instance <dir>` (whose `instance.toml` selects the state's
  `StateProfile`), a committed release in `published.*` (Step 3),
  `MALENTER_DATABASE_URL` with at least `malenter_api` rights, and the OpenAPI
  contract ([spec/api/haushalt.openapi.yaml](../../spec/api/haushalt.openapi.yaml);
  override with `--spec <path>` if needed). Pass `--population-api-dir <dir>`
  to compute `debt_per_resident` in `getSchedules` from the frozen
  `bevoelkerung` answer (`v1/population/{ars}.json`, built first at pipeline
  `order = 5` before `haushalt` at `order = 10`); when omitted during a
  standalone `just budget-freeze`, `haushalt.freeze` falls back to reading
  `published.bevoelkerung_population` (`spec/tables/published.bevoelkerung_population.yaml`),
  and prints a warning to `stderr` plus a `note`/`note_en` on
  `debt_per_resident` if no population answer is available. `haushalt.freeze`
  refuses releases lacking the `release_summary` marker in
  `published.haushalt_schedule_check` (pre-0039 releases), instructing the
  operator to run `just budget-load`, `just budget-release`, and `just
  budget-freeze` again.
- **Prints / exits:** validates every frozen answer against the OpenAPI
  contract before writing, prunes stale `*.json` answers under
  `<out>/v1/budget/` on re-freeze (leaving all other files untouched), and
  prints `wrote <N> files to <out>`. For every supplemented plan year, every
  answer (`getBudget`, `getPlan`, `getLens`, `getUnit`) serves the figures in
  force with `replaced` provenance on changed figures and `supplements` on the
  plan/unit/document views; for whole-budget amounts (`Plan.totals`,
  `PlanSummary.totals`, `Budget.years`, each lens root's and every
  `gesamthaushalt` unit node's `figures` and `financial`, and each changed
  row of their `kinds` and `financial_kinds`), every changed figure is
  checked field by field against the supplement's printed overall plan in
  `published.haushalt_supplement_overall` (omitting `derived` and setting
  `supplement_page` to the first page among those changed rows when all
  match, otherwise keeping `derived: true` and `supplement_page: null` for
  totals, or leaving a differing/unprinted kind row as today) and against the
  original plan's own overall tables for `page` (staying `null` where that
  overall table was not read or not released, or differs); intermediate
  levels and units below the whole budget keep `derived` as before. Releases published before migration `0012` have an empty
  `published.haushalt_supplement_overall` table, so re-freezing them leaves
  whole-budget totals `derived: true` with `supplement_page: null` (while
  `page` still resolves from the original overall table); run
  `haushalt release` again for whole-budget supplement pages to take effect.
  The plan as first decided is also frozen under
  `getOriginalPlan` (`/v1/budget/{ars}/plans/{plan_year}/original`) and
  `getOriginalLens` (`/v1/budget/{ars}/plans/{plan_year}/original/lenses/{lens}`).
  For annual accounts (`getAccounts`), each row of `result` and `financial`
  carries its single-account breakdown in `items` (always present in answers
  frozen from now on; older frozen answers lack it), plus backend-computed
  correction-pair netting (`netted_items`), non-cash/internal dominance
  verdicts (`cash_effect_dominance`), and item sums (`items_actual_sum_eur`,
  `items_updated_plan_sum_eur`) so clients never recompute account netting or
  dominance. `items` is empty where the
  document prints none for that row, where the detailed table carrying them was
  held back (named in `document.held_back_tables`), or where the items fail the
  sum check; accounts with a dash in every column are omitted, and labels stay
  as read from the document (including any printed truncation). Every row's
  items are checked against the row total in every column within half a euro
  per item (including items under rows absent from the summary table or in
  columns absent from the statement); where any column differs by more than
  rounding, `items` is left empty for that row and the freeze prints a warning
  naming the row, column and difference to `stderr`.
  Exits `0` on success, `1` with `error: <reason>` on stderr if validation or
  database access fails (leaving `--out` untouched on validation failure).
  Every kind in plans and annual accounts (`Node.kinds`, `Node.financial_kinds`,
  `AnnualAccounts.result`, `AnnualAccounts.financial`), every unit table line
  (`UnitDetail.tables[].lines`), and every `amend` correction in
  `Document.corrections` carries its named statutory `block` (such as
  `ordinary_income`, `ordinary_expenses`, `financial`, `internal`,
  `investing_in`, `investing_out`, `financing`, `third_party_funds` for
  financial sub-rows `35a`–`35c` (third-party funds) and `35d`–`35f` (member
  municipalities of an Amt)) and `total` flag derived from
  `haushaltsrecht.state_forms`, and every kind and table line carries its plain
  names (`plain_de`, `plain_en`) and address parts (`slug_de`, `slug_en`).
  Every fiscal year in `Budget.years` is also frozen under `getIncome`
  (`/v1/budget/{ars}/income/{fiscal_year}.json`), answering income by kind and
  single account — including a separate `plan_actual` view whenever an
  annual-accounts year also has a plan's actual column (so callers needing a
  uniform general-finance scope across plan and accounts years never mix
  whole-municipality accounts into general-finance tables), an `original_plan`
  view whenever an applied supplementary budget amends that year's plan (kinds,
  exact original single accounts, and levies before the supplement),
  backend-computed positive-slice denominators (`positive_kinds_sum_eur`,
  `positive_netted_sum_eur`, `positive_parts_sum_eur`), correction-pair netting (`netted_accounts`),
  per-year course aggregation (`course_accounts`, `dropped_course_accounts`),
  non-cash/internal dominance verdicts (`cash_effect_dominance`),
  dropped-original totals (`dropped_original_total_eur`), annual-accounts
  updated-plan totals (`updated_plan_row_eur`,
  `updated_plan_accounts_sum_eur`), `"Paid on to district and state"`
  (`levies`, identifying the district levy strictly by statutory account number
  `5372*` from `haushaltsrecht.account_chart`), release-time row-sum check results
  from `published.haushalt_income_check` (covering `default`, `planned`,
  `plan_actual`, and `original_plan`), and state chart-of-accounts annotations
  (`display_label`, `label_truncated`, `cash_effect`, `cash_effect_code`,
  `chart_source` from `haushaltsrecht.account_chart`, also attached to `Line` and
  `AccountsItem`). `haushalt.freeze` refuses to freeze a release that has no
  stored rows in `published.haushalt_income_check`,
  `published.haushalt_topic_release`, `published.haushalt_flow_check`,
  `published.haushalt_investment_check`, `published.haushalt_result_check`,
  `published.haushalt_supplement_check`, `published.haushalt_caveat_check`,
  `published.haushalt_cash_check`, or (when annual accounts are released)
  `published.haushalt_accounts_column_check`:
  run `haushalt release` again before `haushalt freeze`.
  Curated everyday topics are frozen under `getTopics`
  (`/v1/budget/{ars}/topics.json`) from the validated definitions in
  `published.haushalt_topic`, answering per topic and fiscal year with exact
  totals, original plan totals, own income and municipal subsidy, matched parts
  with structured qualifiers, composition changes, comparable core series,
  account-item breakdowns (sharing the single preliminary-report tax-overview
  fallback with `getIncome` and surfacing `known_accounts` on
  `TaxOverviewSource`), per-item multi-year courses, and whole-budget interest
  totals.
  Cross-year node series, comparisons, whole-budget money flow, and investments
  are frozen under `getSeries` (`/v1/budget/{ars}/series.json`),
  `getComparisons` (`/v1/budget/{ars}/comparisons/{fiscal_year}.json`),
  `getFlow` (`/v1/budget/{ars}/flow/{fiscal_year}.json`), and `getInvestments`
  (`/v1/budget/{ars}/investments/{fiscal_year}.json`). Release-time euro
  reconciliation of the money flow, investment-unit sum checks against the
  root (with financial whole-budget diffs), and printed-overall vs unit-sum
  result-plan diffs are stored in `published.haushalt_flow_check`,
  `published.haushalt_investment_check` (migration `0021`), and
  `published.haushalt_result_check` (migration `0022`) and returned inside the
  frozen answers.
  Supplementary-budget before-and-after comparisons per plan, unit, table,
  node and multi-year series are frozen under `getSupplements`
  (`/v1/budget/{ars}/supplements.json`), backed by the release-time
  verification checks stored in `published.haushalt_supplement_check`
  (migration `0024`) and reported in the release summary.
  Per-measure correction impacts (printed amount, shown amount, euro delta,
  and whether the canonical short form changes), correction groups
  (`[[correction_group]]` in `corrections.toml` plus same-delta auto-grouping),
  refile cancellation within shared ancestors, unused-row isolation,
  source-based `figure_kind` (`planned`, `preliminary_result`,
  `annual_accounts`, `financial_planning`), and named withheld tables are
  frozen under `getCaveats` (`/v1/budget/{ars}/caveats.json`), backed by
  release-time verification checks stored in `published.haushalt_caveat_check`
  (migration `0025`).
  Any row lacking a valid `block` aborts `haushalt.freeze` before writing
  `--out`, and aborts the portal build. An older data release frozen before
  these fields, `income/{fiscal_year}.json`, `topics.json`, `series.json`,
  `comparisons/{fiscal_year}.json`, `flow/{fiscal_year}.json`,
  `investments/{fiscal_year}.json`, `supplements.json`, or `caveats.json` were
  added aborts the portal build: run `haushalt release` and `haushalt freeze`
  again before building the portal.
- **Person decides:** choose the release label to publish and hand the release
  folder (`_workspace/release/haushalt/<label>/`, containing the CSVs,
  `LICENSE.txt`, `manifest.json`, and `api/`) to the portal build.

### 5. Prove the totals

**When to run:** run `just budget-proof` after every release (once its read-API
answers are frozen in Step 4), **before the release is published** to the
portal build. No release goes out until the proof exits `0`.

The proof compares every released total against the printed documents using a
second PDF reader of its own (`pdftotext` from poppler, never `budget_pdf`
or `haushalt.load`). The tax overview reader, the release and the proof share
the static statutory model-form table in
[packages/haushaltsrecht/src/haushaltsrecht/state_forms.py](../../packages/haushaltsrecht/src/haushaltsrecht/state_forms.py),
so a wrong row number in that table would not be caught by the proof alone and
is pinned by unit tests instead. The form total rules live in
[forms.py](../../packages/haushaltsrecht/src/haushaltsrecht/forms.py) beside
it; `test_state_forms.py` compares the totals and outflow rows of both.

```sh
just budget-proof \
  --release _workspace/release/haushalt/<label> \
  --archive <folder of the archived PDFs> \
  --instance instances/<name> \
  --report _workspace/release/haushalt/<label>-proof.md
```

- **Needs:** the release folder of Steps 3 and 4 (`documents.csv`, `units.csv`,
  `amounts.csv`, and frozen `api/` unit answers for the release's own list of
  supplement-dropped items), below `--archive` every PDF `documents.csv` names
  (found by SHA-256) and any budget statute that stands in a file of its own.
  No database.
- **Compares**, in whole euros: every row and column of the overall result and
  financial plans, against the released whole and against the sum of the leaf
  units; §§ 1 and 2 of each budget statute; the overviews by product area of the
  preliminary report (including blank cells, checked against 0); every row and
  released part of the annual accounts, previous-year column included; a
  supplement's overall plans before and after it; and every released unit table
  against the pages it cites: each figure with its sign under its column, no
  printed figure left out, the years over the columns, the unit's framework
  code, and that no other unit is read from the same page. A release may omit
  an account-line cell that a supplement dropped — confirmed against the
  release's own dropped-item list (`haushalt_dropped_item` in frozen `api/`
  unit answers) — and columns of a row the plan prints only as account lines.
- **Classes each difference:** a known correction (an `[[amend]]` of
  `corrections.toml`, named); rounding (only in a sum of actual results, whose
  summands are released in whole euros); the document's own, only where a
  `[[finding]]` of `proof.toml` says so; anything else is unexplained. Beside
  an unexplained sum the report notes when every figure behind it is printed
  so on its page: the fault is then in the document, and a person still has to
  say what it is.
- **Prints / exits:** counts per cause and every unexplained figure; `--report`
  writes the table per year and every difference. Exits `0` when everything is
  explained, `1` on an unexplained difference, a finding that matches nothing,
  a check that compared nothing or a statute figure it could not read, `2` when
  it cannot run (for example a missing archived PDF or a supplemented release
  without frozen `api/` unit answers). It takes well under a minute.
- **Person decides:** read every unexplained figure on its page. An error of the
  pipeline is fixed in the reader and released again; an error of the document
  gets the narrowest entry in `corrections.toml` that the evidence proves, or,
  where none applies yet, a `[[finding]]` with the reason. Once the proof exits
  `0`, choose the release label to publish and hand the release folder
  (`_workspace/release/haushalt/<label>/`, containing the CSVs, `LICENSE.txt`,
  `manifest.json`, and `api/`) to the portal build.
  **Rollout ordering for annual accounts:** do not publish a release containing
  `annual_accounts` to a portal built from the current `web/haushalt` before
  the portal package is updated to read `FiscalYear.accounts`. The current
  portal pairs `FiscalYear.status === "actual"` with `FiscalYear.best` (not
  `FiscalYear.accounts`), so any year that has released annual accounts while
  no released plan prints a result column for it (such as 2020 or 2025) would
  otherwise display `best`'s planned figures under an "Ist-Ergebnis" label.

### `proof.toml` (optional)

What the proof cannot settle by itself, in the instance directory:

| Table | Fields | Meaning |
|---|---|---|
| `[[finding]]` | `plan_year`, `check`, `reason`, `cells` (each `row`, `column`, `printed`, `released`), `cause` (`"document"`, the default, or `"rounding"`) | Figures that differ for one reason read in the document. `check`, `row` and `column` as the report prints them; both values are pinned and one cell explains one difference (a figure two pages print wrongly takes two cells), so a finding that no longer matches fails the proof. |
| `[[not_compared]]` | `plan_year`, `check`, `reason` | A check no text can be read for, such as a scanned page, or one statute figure (`check = "statute loans"`). It is reported as not compared, never as equal. |

## A fiscal year's best figure

Each released budget plan prints columns for several fiscal years — typically an
actual result from two years earlier (`actual`), the preceding year's plan
(`previous_plan`), its own budget year (`plan`), and later financial-planning
years (`planning`). Because the same fiscal year therefore appears in multiple
released plans, `getBudget` (`v1/budget/<ars>.json`) carries a `years` list
(oldest fiscal year first, ignoring commitment columns without a year) naming
which plan and column to read for each fiscal year:

- **`best`** picks the first available source in this order:
  1. `actual` from the newest released plan that prints a result for the year;
  2. `plan` from the year's own released plan;
  3. `previous_plan` from the newest later plan that repeats the year's plan;
  4. `planning` from the newest plan whose financial planning reaches the year.
- **`status`** states what the year holds: `actual` whenever annual accounts
  carry a released result statement for the year (at least one non-null figure
  in `accounts.totals`) or `best` is a plan's `actual` column; otherwise `plan`
  (for either `plan` or `previous_plan`), or `planning`. Where annual accounts
  with a released result statement exist for a year whose released plans print
  no result column, `status` is `actual`, `accounts` carries the closing
  result, and `best` stays the plan column whose units and lenses exist; if
  only the financial statement of annual accounts was released (result
  statement held back), `status` follows `best`.
- **`accounts`** is `null` where no annual accounts are released for the year,
  or an `AccountsSummary` (`sha256`, `totals` with `role: "actual"`,
  `updated_plan` with `role: "plan"`, and `financial` or `null`). Detailed
  statement kinds (each row with its verified single-account breakdown under
  `items`) and cross-document checks live at `getAccounts`
  (`v1/budget/<ars>/accounts/<fiscal_year>.json`).
- **`planned`** follows the same order without `actual` and without `planning`,
  and is `null` when neither exists (where `best` is itself a plan, `planned`
  equals it).
- **`totals`** on each source repeats that column's `ResultFigures` object from
  the chosen plan's `totals` (with `replaced` when a supplementary budget
  changed the figures in force). Where a plan column includes an applied
  supplementary budget, `YearSource` also carries `supplement: <n>`.

The pure selection rule lives in `fiscal_years` inside
[packages/haushalt/src/haushalt/years.py](../../packages/haushalt/src/haushalt/years.py),
is wired into `get_budget` in
[packages/haushalt/src/haushalt/answers.py](../../packages/haushalt/src/haushalt/answers.py),
and matches the `Budget.years`, `FiscalYear` and `YearSource` schemas in
[spec/api/haushalt.openapi.yaml](../../spec/api/haushalt.openapi.yaml).

## A node's financial plan

Every node returned by `getLens`
(`v1/budget/<ars>/plans/<plan_year>/lenses/<lens>.json`) carries its financial
plan alongside its result plan, in two properties: `financial` (one
`FinancialFigures` entry per column of the plan's financial plans in printed
order, keeping commitment columns with `fiscal_year: null` and
`role: "commitment"` in their printed place) and `financial_kinds` (one
`KindFigures` entry per non-total row that feeds a total of the financial model
form, with `amounts` in the order of `financial`).

Each field of `FinancialFigures` corresponds to one row of the financial model
form ([packages/haushaltsrecht/src/haushaltsrecht/state_forms.py](../../packages/haushaltsrecht/src/haushaltsrecht/state_forms.py),
beside [forms.py](../../packages/haushaltsrecht/src/haushaltsrecht/forms.py)):

| Field | Row | Meaning |
|---|---|---|
| `operating_in` | 9 | Payments received in running the administration (sum of rows 1 to 8) |
| `operating_out` | 16 | Payments made in running the administration (sum of rows 10 to 15) |
| `operating` | 17 | Operating cash balance (row 9 minus row 16) |
| `investing_in` | 26 | Payments received for investments (sum of rows 18 to 25) |
| `investing_out` | 34 | Payments made for investments (sum of rows 27 to 33) |
| `investing` | 35 | Investing cash balance (row 26 minus row 34) |
| `balance` | 36 | Combined surplus or shortfall (row 17 plus row 35) |
| `borrowing` | 37 | Loans taken up for investments (optional financing block; where only accounts below row 36 list them, the sum of account group 692; `null` where no unit below has either) |
| `repayment` | 40 | Loan repayments (optional financing block; where only accounts below row 36 list them, the sum of account group 792; `null` where no unit below has either) |

Aggregation follows the same rules as `figures` and `kinds`: a unit with its
own financial plan carries its first financial table (smallest `part`, ignoring
item breakdowns), except borrowing and repayment, which come from a later part
or from the account items below row 36 where the first table prints no row 37 or 40; a node above units (root, area, group, unassigned, or a
container unit without its own financial plan) sums the financial leaves below
it; a unit without a financial plan and a node with none below carry empty
lists (`[]`). In the `task` lens, any plan financial leaf that is not itself a
result leaf (such as a financial-only child unit under a branch unit that prints
a result plan, or a container printing the sole financial plan of its subtree)
is attributed first to its nearest ancestor unit present in the `task` tree,
and only when no ancestor unit sits in the `task` tree to its framework group
or area — or, when codeless, to the lowest common non-unit ancestor of its
task-lens descendants, falling back to `unassigned` or `root`. That way every
unit present in both lenses carries identical `figures`, `financial`, `kinds`
and `financial_kinds`, and the `task` and `department` roots always agree
without adding synthetic nodes to the `task` tree. `haushalt release` checks
that agreement for every released budget plan, refuses any disagreement, and
stores the result in `published.haushalt_lens_unit_check` (migration `0026`);
`haushalt freeze` verifies the stored check row against the frozen lens answers
and surfaces it as `LensTree.unit_agreement_check`.
`financial_kinds` is derived from `RULES["financial"]` through
the shared mechanism in
[packages/haushalt/src/haushalt/kinds.py](../../packages/haushalt/src/haushalt/kinds.py)
(`feeds` is `9`, `16`, `26`, `34` or `43`; `sign` is `1` for inflows and `-1`
for outflows), wired into `get_lens` in
[packages/haushalt/src/haushalt/answers.py](../../packages/haushalt/src/haushalt/answers.py)
and validated against `Node.financial`, `Node.financial_kinds` and
`FinancialFigures` in
[spec/api/haushalt.openapi.yaml](../../spec/api/haushalt.openapi.yaml).
