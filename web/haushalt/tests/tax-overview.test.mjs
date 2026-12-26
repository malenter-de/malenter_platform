// Verification for hh-tax-overview portal integration (Requirement 5):
// 1. `getTaxOverview` reads `/v1/budget/{ars}/tax-overview.json` when present
//    and returns `null` gracefully on `ENOENT` for older releases.
// 2. When a supplemented plan year drops single accounts below Row 1 (Steuern)
//    and Row 15 (Transferaufwendungen) in unit 6.1.1 while `tax-overview.json`
//    holds `supplementary_budget` figures from the preliminary report, the
//    portal displays the individual taxes and levies in force on:
//    - `/{year}/einnahmen/steuern/` and `/en/{year}/income/taxes/`
//    - `/{year}/einnahmen/` and `/en/{year}/income/` (#kreis-und-land levies)
//    - `/{year}/themen/steuern/`, `/en/{year}/topics/steuern/`,
//      `/{year}/themen/kreisumlage/`, `/en/{year}/topics/kreisumlage/`
//    citing "laut Vorbericht des 1. Nachtrags 2026 (Seite 12), auf 1.000 € gerundet"
//    (and English equivalent), without spurious rounding-only gap notes.
// 3. `/daten/` and `/llms.txt` advertise `getTaxOverview` (`tax-overview.json`).

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { copy } from "../src/copy/index.ts";
import { getTaxOverview } from "../src/lib/api/index.ts";
import { prepareItemsCourseModel } from "../src/lib/items-course.ts";
import { buildMultiYearSupplementNotice } from "../src/lib/supplements.ts";
import { findTopicYear } from "../src/lib/topics.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { enrichApiDir, enrichUnitDetail } from "./helpers/row-meta.mjs";
import {
	buildSyntheticKnownTaxOverviewByRow,
	buildSyntheticTopicsList,
	formatSyntheticAccountLinesSupplementNotice,
	formatSyntheticUnitTableSupplementNotice,
} from "./helpers/topics.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const fixtureTaxesApiRoot = path.join(here, "fixture-taxes/api");
const popFixtureApiRoot = path.join(here, "fixture/population/api");

function makeSingleYearBudget2026(income = 20_197_800, expenses = 5_132_800) {
	return {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [
			{
				plan_year: 2026,
				document: {
					plan_year: 2026,
					kind: "budget_plan",
					title: "Haushaltsplan 2026",
					official_url: "https://example.invalid/plan-2026.pdf",
					sha256: "a".repeat(64),
					pages: 600,
					fetched_at: "2026-01-01T00:00:00Z",
					tables: 10,
					held_back: 0,
					held_back_tables: [],
				},
				units: 1,
				totals: [],
			},
		],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: {
					plan_year: 2026,
					role: "plan",
					totals: {
						fiscal_year: 2026,
						role: "plan",
						income,
						expenses,
						result: income - expenses,
						transfers: 0,
						cash_in: null,
						cash_out: null,
						cash_balance: null,
						held_back: 0,
					},
				},
				planned: {
					plan_year: 2026,
					role: "plan",
					totals: {
						fiscal_year: 2026,
						role: "plan",
						income,
						expenses,
						result: income - expenses,
						transfers: 0,
						cash_in: null,
						cash_out: null,
						cash_balance: null,
						held_back: 0,
					},
				},
			},
		],
	};
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&nbsp;", " ")
		.replaceAll("\u00a0", " ")
		.replace(/\s+/g, " ")
		.trim();
}

function makeTaxOverviewPayload(release, area, suppSha) {
	const obs = (amountEur) => ({
		fiscal_year: 2026,
		amount_eur: amountEur,
		kind: "plan",
		precision_eur: 1000,
		source_kind: "supplementary_budget",
		source_plan_year: 2026,
		supplement: 1,
		document_sha256: suppSha,
		page: 12,
		footnote: null,
		others: [],
	});
	return {
		release,
		area,
		years: [2026],
		lines: [
			{
				code: "grundsteuer_b",
				section: "revenue",
				total: false,
				label_de: "Grundsteuer B",
				label_en: "Property tax B",
				budget_row: 1,
				account: "4012000",
				values: [obs(2_470_000)],
			},
			{
				code: "gewerbesteuer",
				section: "revenue",
				total: false,
				label_de: "Gewerbesteuer",
				label_en: "Trade tax",
				budget_row: 1,
				account: "4013000",
				values: [obs(2_650_000)],
			},
			{
				code: "einkommensteuer_anteil",
				section: "revenue",
				total: false,
				label_de: "Gemeindeanteil an der Einkommensteuer",
				label_en: "Municipal share of income tax",
				budget_row: 1,
				account: "4021000",
				values: [obs(6_000_000)],
			},
			{
				code: "umsatzsteuer_anteil",
				section: "revenue",
				total: false,
				label_de: "Gemeindeanteil an der Umsatzsteuer",
				label_en: "Municipal share of VAT",
				budget_row: 1,
				account: "4022000",
				values: [obs(2_504_000)],
			},
			{
				code: "schluesselzuweisungen_land",
				section: "revenue",
				total: false,
				label_de: "Schlüsselzuweisungen",
				label_en: "Key grants",
				budget_row: 2,
				account: "4111000",
				values: [obs(6_059_000)],
			},
			{
				code: "schluesselzuweisungen_15_fag",
				section: "revenue",
				total: false,
				label_de: "Schlüsselzuweisungen § 15 FAG",
				label_en: "Key grants § 15 FAG",
				budget_row: 2,
				account: "4112000",
				values: [obs(283_000)],
			},
			{
				code: "sonstige_finanzzuweisungen",
				section: "revenue",
				total: false,
				label_de: "Sonstige allgemeine Finanzzuweisungen",
				label_en: "Other general grants",
				budget_row: 2,
				account: null,
				values: [obs(462_000)],
			},
			{
				code: "kreisumlage",
				section: "levy",
				total: false,
				label_de: "Kreisumlage",
				label_en: "District levy",
				budget_row: 15,
				account: "5372000",
				values: [obs(4_888_000)],
			},
			{
				code: "gewerbesteuerumlage",
				section: "levy",
				total: false,
				label_de: "Gewerbesteuerumlage",
				label_en: "Trade tax levy",
				budget_row: 15,
				account: "5341000",
				values: [obs(245_000)],
			},
		],
		breaks: [
			{
				fiscal_year: 2019,
				kind: "accounting_basis",
				text_de: "Umstellung von Kameralistik auf Doppik (Zahlen vor 2019 aus dem kameralen Haushalt).",
				text_en: "Switch from cameral to double-entry accounting (figures before 2019 from cameral budgets).",
				footnote: "Zahlen gem. kameralistischem Haushalt",
				document_sha256: "0000000000000000000000000000000000000000000000000000000000000001",
				page: 12,
			},
		],
		corrections: [],
	};
}

test("getTaxOverview returns payload when present and null when absent", async () => {
	const prevDir = process.env.HAUSHALT_API_DIR;
	const tmp = await mkdtemp(path.join(tmpdir(), "hh-tax-overview-client-"));
	try {
		await cp(fixtureTaxesApiRoot, tmp, { recursive: true });
		process.env.HAUSHALT_API_DIR = tmp;
		const present = await getTaxOverview("999990000000");
		assert.ok(present);
		assert.deepEqual(present.years, []);

		await rm(path.join(tmp, "v1/budget/999990000000/tax-overview.json"));
		const missing = await getTaxOverview("999990000000");
		assert.equal(missing, null);
	} finally {
		if (prevDir === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevDir;
		await rm(tmp, { recursive: true, force: true });
	}
});

test("supplemented 2026 pages show single taxes and levies from preliminary-report tax overview with 1,000 EUR note", async () => {
	const tmpRoot = await mkdtemp(path.join(tmpdir(), "hh-tax-overview-web-"));
	const apiDir = path.join(tmpRoot, "api");
	const outDir = path.join(tmpRoot, "dist");
	const topicsPath = path.join(tmpRoot, "topics.toml");
	const ars = "999990000000";
	const suppSha = "f".repeat(64);

	try {
		await cp(fixtureTaxesApiRoot, apiDir, { recursive: true });

		const arsDir = path.join(apiDir, "v1/budget", ars);
		const plan2026Path = path.join(arsDir, "plans/2026.json");
		const unit611Path = path.join(arsDir, "plans/2026/units/produktbudget-61100.json");
		const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
		const unit611 = JSON.parse(await readFile(unit611Path, "utf8"));

		// Simulate 1st supplementary budget 2026 dropping single items below Row 1 (Steuern)
		// and Row 15 (Transferaufwendungen) on unit 6.1.1 while updating Row 1 to 13,624,100 EUR
		// and Row 15 to 5,132,800 EUR.
		const suppRef = {
			number: 1,
			title: "1. Nachtragshaushalt 2026",
			official_url: "https://example.invalid/musterstadt/nachtrag-2026.pdf",
			sha256: suppSha,
			pages: 200,
			source_date: "2026-12-01",
		};
		plan2026.supplements = [suppRef];
		unit611.supplements = [suppRef];

		for (const table of unit611.tables) {
			if (table.statement !== "result") continue;
			const colIdx = table.columns.findIndex((c) => c.fiscal_year === 2026 && c.role === "plan");
			if (colIdx === -1) continue;
			const setRowReplaced = (line, newAmt) => {
				const orig = line.amounts[colIdx];
				line.amounts[colIdx] = newAmt;
				line.replaced = line.amounts.map((_, i) =>
					i === colIdx
						? {
								amount_eur: orig,
								document_sha256: plan2026.document.sha256,
								page: line.page,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 25,
							}
						: null,
				);
			};
			for (const line of table.lines) {
				if (line.row === 1 && line.item === null) {
					setRowReplaced(line, 13_624_100);
				} else if (line.row === 2 && line.item === null) {
					setRowReplaced(line, 6_573_700);
				} else if (line.row === 10 && line.item === null) {
					setRowReplaced(line, 20_197_800);
				} else if (line.row === 15 && line.item === null) {
					setRowReplaced(line, 5_132_800);
				} else if ((line.row === 1 || line.row === 2 || line.row === 15) && line.item !== null) {
					setRowReplaced(line, null);
				}
			}
		}

		await writeFile(plan2026Path, JSON.stringify(plan2026, null, "\t"), "utf8");
		await writeFile(unit611Path, JSON.stringify(unit611, null, "\t"), "utf8");
		const taskLensPath = path.join(arsDir, "plans/2026/lenses/task.json");
		const taskLens = JSON.parse(await readFile(taskLensPath, "utf8"));
		for (const node of taskLens.nodes) {
			if (!["root", "area-6", "group-6-1", "unit-produktbudget-61100"].includes(node.id)) continue;
			const figIdx = node.figures.findIndex((f) => f.fiscal_year === 2026 && f.role === "plan");
			if (figIdx === -1 || !node.kinds) continue;
			for (const kind of node.kinds) {
				if (kind.row === 1) kind.amounts[figIdx] = 13_624_100;
				else if (kind.row === 2) kind.amounts[figIdx] = node.id === "root" ? 7_973_700 : 6_573_700;
			}
		}
		await writeFile(taskLensPath, JSON.stringify(taskLens, null, "\t"), "utf8");
		await writeFile(
			path.join(arsDir, "tax-overview.json"),
			JSON.stringify(makeTaxOverviewPayload(plan2026.release, plan2026.area, suppSha), null, "\t"),
			"utf8",
		);

		await writeFile(
			topicsPath,
			`
[[topics]]
id = "steuern"
name_de = "Steuern und Zuweisungen"
name_en = "Taxes and grants"
measure = "income"
codes = ["6.1.1"]
unit_names = []
items = ["4012000", "4013000", "4021000", "4022000", "411"]
items_group_rest = true

[[topics]]
id = "kreisumlage"
name_de = "Kreisumlage und andere Umlagen"
name_en = "District levy and other levies"
measure = "expenses"
codes = ["6.1.1"]
unit_names = []
items = ["Umlage"]
`,
			"utf8",
		);

		await enrichApiDir(apiDir);
		buildSiteToOutDir(apiDir, outDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			HAUSHALT_TOPICS_FILE: topicsPath,
		});

		// 1. Income drill-down page (DE & EN): /2026/einnahmen/steuern/ & /en/2026/income/taxes/
		const taxesDeHtml = await readFile(path.join(outDir, "2026/einnahmen/steuern/index.html"), "utf8");
		const taxesDeText = stripTags(taxesDeHtml);
		assert.match(taxesDeText, /Grundsteuer B/);
		assert.match(taxesDeText, /Gewerbesteuer/);
		assert.match(taxesDeText, /Gemeindeanteil an der Einkommensteuer/);
		assert.match(taxesDeText, /2\.470\.000 €/);
		assert.match(taxesDeText, /2\.650\.000 €/);
		assert.match(taxesDeText, /6\.000\.000 €/);
		assert.match(taxesDeText, /laut Vorbericht des 1\. Nachtrags 2026 \(Seite 12\), auf 1\.000 € gerundet/);
		assert.doesNotMatch(taxesDeHtml, /data-income-unit-gap-note/);

		const taxesEnHtml = await readFile(path.join(outDir, "en/2026/income/taxes/index.html"), "utf8");
		const taxesEnText = stripTags(taxesEnHtml);
		assert.match(taxesEnText, /Grundsteuer B/);
		assert.match(
			taxesEnText,
			/from the introductory report of the 1st supplementary budget 2026 \(page 12\), rounded to €1,000/,
		);

		// 2. Income overview page (DE & EN): links to Steuern drill-down AND shows levies with rounding note.
		const incomeDeHtml = await readFile(path.join(outDir, "2026/einnahmen/index.html"), "utf8");
		const incomeDeText = stripTags(incomeDeHtml);
		assert.match(incomeDeHtml, /\/2026\/einnahmen\/steuern\//);
		assert.match(incomeDeText, /Kreisumlage/);
		assert.match(incomeDeText, /4\.888\.000 €/);
		assert.match(
			incomeDeText,
			/Einzelne Abgaben für 2026 laut Vorbericht des 1\. Nachtrags 2026 \(Seite 12\), auf 1\.000 € gerundet/,
		);
		assert.doesNotMatch(incomeDeHtml, /data-levies-gap-note="transfers"/);

		const incomeEnHtml = await readFile(path.join(outDir, "en/2026/income/index.html"), "utf8");
		const incomeEnText = stripTags(incomeEnHtml);
		assert.match(
			incomeEnText,
			/Individual levies for 2026 from the introductory report of the 1st supplementary budget 2026 \(page 12\), rounded to €1,000/,
		);

		// 3. Topic pages (DE & EN): /2026/themen/steuern/ & /2026/themen/kreisumlage/
		const topicTaxesDeHtml = await readFile(path.join(outDir, "2026/themen/steuern/index.html"), "utf8");
		const topicTaxesDeText = stripTags(topicTaxesDeHtml);
		assert.match(topicTaxesDeText, /Grundsteuer B/);
		assert.match(topicTaxesDeText, /Gewerbesteuer/);
		assert.match(topicTaxesDeText, /2\.650\.000 €/);
		assert.match(topicTaxesDeHtml, /data-tax-overview-source-note/);
		assert.match(topicTaxesDeText, /laut Vorbericht des 1\. Nachtrags 2026 \(Seite 12\), auf 1\.000 € gerundet/);

		const topicLeviesDeHtml = await readFile(path.join(outDir, "2026/themen/kreisumlage/index.html"), "utf8");
		const topicLeviesDeText = stripTags(topicLeviesDeHtml);
		assert.match(topicLeviesDeText, /Kreisumlage/);
		assert.match(topicLeviesDeText, /Gewerbesteuerumlage/);
		assert.match(topicLeviesDeText, /4\.888\.000 €/);
		assert.match(topicLeviesDeHtml, /data-tax-overview-source-note/);
		assert.match(topicLeviesDeText, /laut Vorbericht des 1\. Nachtrags 2026 \(Seite 12\), auf 1\.000 € gerundet/);

		const topicLeviesEnHtml = await readFile(path.join(outDir, "en/2026/topics/kreisumlage/index.html"), "utf8");
		const topicLeviesEnText = stripTags(topicLeviesEnHtml);
		assert.match(
			topicLeviesEnText,
			/from the introductory report of the 1st supplementary budget 2026 \(page 12\), rounded to €1,000/,
		);

		// 4. Data page and llms.txt advertise getTaxOverview.
		const dataDeHtml = await readFile(path.join(outDir, "daten/index.html"), "utf8");
		assert.match(dataDeHtml, /tax-overview\.json/);
		const llmsTxt = await readFile(path.join(outDir, "llms.txt"), "utf8");
		assert.match(llmsTxt, /tax-overview\.json/);
		assert.match(llmsTxt, /getTaxOverview/);

		// F1: supplement notices on pages displaying preliminary-report taxes/levies must NOT
		// claim those same items are "nicht mehr einzeln ausgewiesen" / "no longer broken down separately".
		assert.doesNotMatch(taxesDeText, /Grundsteuer B:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.doesNotMatch(taxesDeText, /Gewerbesteuer:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.doesNotMatch(
			taxesDeText,
			/Gemeindeanteil an der Einkommensteuer:\s*im Nachtrag nicht mehr einzeln ausgewiesen/,
		);
		assert.doesNotMatch(taxesEnText, /Grundsteuer B:\s*no longer broken down separately/);
		assert.doesNotMatch(incomeDeText, /Kreisumlage:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.doesNotMatch(incomeEnText, /Kreisumlage:\s*no longer broken down separately/);
		assert.doesNotMatch(topicTaxesDeText, /Grundsteuer B:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.doesNotMatch(topicLeviesDeText, /Kreisumlage:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.doesNotMatch(topicLeviesDeText, /Grundsteuer B:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.doesNotMatch(topicLeviesEnText, /Kreisumlage:\s*no longer broken down separately/);

		// F9: multi-year item tables carrying rounded 2026 preliminary-report figures must qualify
		// the caption instead of claiming unqualified "genaue Beträge" / "exact amounts".
		assert.match(taxesDeText, /Ausnahme:.*2026.*Vorbericht.*1\.000 € gerundet/);
		assert.match(taxesEnText, /Exception:.*2026.*introductory report.*rounded to €1,000/);
		assert.match(topicLeviesDeText, /Ausnahme:.*2026.*Vorbericht.*1\.000 € gerundet/);
		assert.match(topicLeviesEnText, /Exception:.*2026.*introductory report.*rounded to €1,000/);

		// F10: worked example 3 ("A single tax, levy or interest line") in llms.txt must point to
		// tax-overview.json (`getTaxOverview`) for supplemented years whose unit 6.1.1 items are null.
		const workedTaxSection = llmsTxt.split("### 3. A single tax, levy or interest line")[1]?.split("\n## ")[0] ?? "";
		assert.match(workedTaxSection, /tax-overview\.json/);
		assert.match(workedTaxSection, /getTaxOverview/);

		// R2 H1 + R3 M3: when rows 1, 2 and 15 all drop single items (and Row 2's whole-row overview
		// overshoots due to sonstige_finanzzuweisungen), topic "steuern" resolves Schlüsselzuweisungen
		// (6,059,000 EUR) from the preliminary report and keeps the remaining 514,700 EUR of Row 2 so
		// the 2026 headline and years table show 20,197,700 EUR rather than losing 6.57M EUR or overshooting.
		assert.match(topicTaxesDeText, /Schlüsselzuweisungen/);
		assert.match(topicTaxesDeText, /6\.059\.000 €/);
		assert.match(topicTaxesDeText, /20\.197\.700 €/);
		assert.doesNotMatch(topicTaxesDeText, /Zusammen:\s*13\.624\.000 €/);

		// R2 M1: the unit page (DE & EN) must also resolve dropped tax/levy items from taxOverview
		// instead of denying the figures exist.
		const unitDeHtml = await readFile(path.join(outDir, "2026/einheit/produktbudget-61100/index.html"), "utf8");
		const unitDeText = stripTags(unitDeHtml);
		assert.doesNotMatch(unitDeText, /Grundsteuer B:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.doesNotMatch(unitDeText, /Gewerbesteuer:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.doesNotMatch(unitDeText, /Kreisumlage:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.match(unitDeText, /Vorbericht/);

		const unitEnHtml = await readFile(path.join(outDir, "en/2026/unit/produktbudget-61100/index.html"), "utf8");
		const unitEnText = stripTags(unitEnHtml);
		assert.doesNotMatch(unitEnText, /Grundsteuer B:\s*no longer broken down separately/);
		assert.doesNotMatch(unitEnText, /Kreisumlage:\s*no longer broken down separately/);
		assert.match(unitEnText, /introductory report/);

		// R2 L3: supplement notice link keeps the unit partial-plan page (page 25 in fixture) and
		// unit source lines do not misattribute preliminary-report page 12 to unit 6.1.1.
		assert.match(topicLeviesDeText, /1\. Nachtragshaushalt 2026, Seite 25/);
		assert.doesNotMatch(topicLeviesDeText, /Steuern, allgemeine Zuweisungen und Umlagen \(PDF-Seite 12\)/);
		assert.doesNotMatch(taxesDeText, /Steuern, allgemeine Zuweisungen und Umlagen \(PDF-Seite 12\)/);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("F2: preliminary-report fallback rejects rows whose overview sum exceeds the unit printed row beyond rounding", () => {
	const suppSha = "e".repeat(64);
	const col = { fiscalYear: 2026, role: "plan" };
	const unitNode = {
		id: "unit-produktbudget-61100",
		kind: "unit",
		label: "Steuern, allgemeine Zuweisungen und Umlagen",
		code: "6.1.1.00",
		unit: {
			slug: "produktbudget-61100",
			level: "Produktbudget",
			key: "61100",
			code: "6.1.1.00",
			name: "Steuern, allgemeine Zuweisungen und Umlagen",
		},
		parent_id: "group-6-1",
		children: [],
		figures: [],
	};
	const unitDetail = enrichUnitDetail({
		unit: unitNode.unit,
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [64],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 1,
						item: null,
						breakdown: null,
						total: false,
						groups: ["40"],
						label: "Steuern und ähnliche Abgaben",
						page: 64,
						amounts: [13_624_100],
					},
					{
						row: 1,
						item: "4012000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Grundsteuer B",
						page: 64,
						amounts: [null],
					},
					{
						row: 2,
						item: null,
						breakdown: null,
						total: false,
						groups: ["41"],
						label: "Zuwendungen und allgemeine Umlagen",
						page: 64,
						amounts: [6_573_700],
						replaced: [
							{
								amount_eur: 6_175_200,
								document_sha256: "a".repeat(64),
								page: 64,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 25,
							},
						],
					},
					{
						row: 2,
						item: "4111000",
						breakdown: true,
						total: false,
						groups: ["41"],
						label: "Schlüsselzuweisungen vom Land",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 6_175_200,
								document_sha256: "a".repeat(64),
								page: 64,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 25,
							},
						],
					},
				],
			},
		],
	});
	const detailsBySlug = new Map([["produktbudget-61100", unitDetail]]);
	const obs = (amountEur) => ({
		fiscal_year: 2026,
		amount_eur: amountEur,
		kind: "plan",
		precision_eur: 1000,
		source_kind: "supplementary_budget",
		source_plan_year: 2026,
		supplement: 1,
		document_sha256: suppSha,
		page: 12,
		footnote: null,
		others: [],
	});
	// Row 1 agrees within rounding (13,624,000 vs 13,624,100); Row 2 overshoots unit 6.1.1 by 230,300 EUR
	// (6,804,000 vs 6,573,700 because sonstige_finanzzuweisungen covers the whole municipality).
	const taxOverview = {
		years: [2026],
		lines: [
			{
				code: "grundsteuer_b",
				section: "revenue",
				total: false,
				label_de: "Grundsteuer B",
				label_en: "Property tax B",
				budget_row: 1,
				account: "4012000",
				values: [obs(13_624_000)],
			},
			{
				code: "schluesselzuweisungen_land",
				section: "revenue",
				total: false,
				label_de: "Schlüsselzuweisungen",
				label_en: "Key grants",
				budget_row: 2,
				account: "4111000",
				values: [obs(6_059_000)],
			},
			{
				code: "schluesselzuweisungen_15_fag",
				section: "revenue",
				total: false,
				label_de: "Schlüsselzuweisungen § 15 FAG",
				label_en: "Key grants § 15 FAG",
				budget_row: 2,
				account: "4112000",
				values: [obs(283_000)],
			},
			{
				code: "sonstige_finanzzuweisungen",
				section: "revenue",
				total: false,
				label_de: "Sonstige allgemeine Finanzzuweisungen",
				label_en: "Other general grants",
				budget_row: 2,
				account: null,
				values: [obs(462_000)],
			},
		],
		breaks: [],
		corrections: [],
	};

	// Row 1 agrees within rounding (13,624,000 vs 13,624,100); Row 2 overshoots unit 6.1.1 by 230,300 EUR
	// (6,804,000 vs 6,573,700 because sonstige_finanzzuweisungen covers the whole municipality).
	const knownByRow = buildSyntheticKnownTaxOverviewByRow({
		taxOverview,
		unitDetails: [...detailsBySlug.values()],
		rows: [1, 2],
		fiscalYear: 2026,
	});
	assert.equal(knownByRow.get(1)?.get("4012000")?.amountEur, 13_624_000);
	assert.equal(knownByRow.get(2)?.get("4111000")?.amountEur, 6_059_000);
	assert.equal(knownByRow.get(2)?.size, 1, "Row 2 must not accept unmapped sonstige_finanzzuweisungen");

	// Topic "steuern" must include Row 1 (13,624,000), Row 2's key grant (6,059,000) and remainder (514,700)
	// = 20,197,700 while keeping the exact printed row total 20,197,800 (never dropping or overshooting).
	const topicTree = {
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				...unitNode,
				parent: null,
				figures: [
					{
						fiscal_year: 2026,
						role: "plan",
						income: 20_197_800,
						expenses: 0,
						result: 20_197_800,
						transfers: 0,
						cash_in: null,
						cash_out: null,
						cash_balance: null,
						held_back: 0,
					},
				],
			},
		],
	};
	const steuernTopic = buildSyntheticTopicsList({
		topicConfigs: [
			{
				id: "steuern",
				name_de: "Steuern und Zuweisungen",
				name_en: "Taxes and grants",
				measure: "income",
				codes: ["6.1.1"],
				unit_names: [],
				items: ["4012000", "411"],
				items_group_rest: true,
			},
		],
		budget: makeSingleYearBudget2026(20_197_800, 0),
		taskTreesByPlanYear: new Map([[2026, topicTree]]),
		detailsByPlanYear: new Map([[2026, detailsBySlug]]),
		taxOverview,
	}).topics[0];
	const topicParts = findTopicYear(steuernTopic, 2026)?.accounts;
	assert.ok(topicParts);
	assert.equal(topicParts.total_eur, 20_197_800);
	assert.equal(topicParts.listed_entries_sum_eur, 20_197_700);
	assert.ok(topicParts.entries.some((e) => e.item === "4111000" && e.amount_eur === 6_059_000));
	assert.ok(topicParts.entries.some((e) => e.is_other_group && e.amount_eur === 514_700));
});

test("F6: preliminary-report fallback finds supplement 2026 in `others` after a newer plan selects 2026", () => {
	const suppSha = "e".repeat(64);
	const plan2027Sha = "d".repeat(64);
	const col = { fiscalYear: 2026, role: "plan" };
	const unitNode = {
		id: "unit-produktbudget-61100",
		kind: "unit",
		label: "Steuern, allgemeine Zuweisungen und Umlagen",
		code: "6.1.1.00",
		unit: {
			slug: "produktbudget-61100",
			level: "Produktbudget",
			key: "61100",
			code: "6.1.1.00",
			name: "Steuern, allgemeine Zuweisungen und Umlagen",
		},
		parent_id: "group-6-1",
		children: [],
		figures: [],
	};
	const unitDetail = enrichUnitDetail({
		unit: unitNode.unit,
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [64],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 1,
						item: null,
						breakdown: null,
						total: false,
						groups: ["40"],
						label: "Steuern und ähnliche Abgaben",
						page: 64,
						amounts: [2_470_200],
					},
					{
						row: 1,
						item: "4012000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Grundsteuer B",
						page: 64,
						amounts: [null],
					},
				],
			},
		],
	});
	const detailsBySlug = new Map([["produktbudget-61100", unitDetail]]);
	// Top-level selected 2026 value is now from budget_plan 2027, while 1st supp 2026 lives in `others`.
	const taxOverview = {
		years: [2026],
		lines: [
			{
				code: "grundsteuer_b",
				section: "revenue",
				total: false,
				label_de: "Grundsteuer B",
				label_en: "Property tax B",
				budget_row: 1,
				account: "4012000",
				values: [
					{
						fiscal_year: 2026,
						amount_eur: 2_470_000,
						kind: "plan",
						precision_eur: 1000,
						source_kind: "budget_plan",
						source_plan_year: 2027,
						supplement: null,
						document_sha256: plan2027Sha,
						page: 25,
						footnote: null,
						others: [
							{
								amount_eur: 2_470_000,
								kind: "plan",
								precision_eur: 1000,
								source_kind: "supplementary_budget",
								source_plan_year: 2026,
								supplement: 1,
								document_sha256: suppSha,
								page: 12,
								footnote: null,
							},
						],
					},
				],
			},
		],
		breaks: [],
		corrections: [],
	};

	const knownByRow = buildSyntheticKnownTaxOverviewByRow({
		taxOverview,
		unitDetails: [...detailsBySlug.values()],
		rows: [1],
		fiscalYear: 2026,
	});
	assert.equal(knownByRow.get(1)?.get("4012000")?.amountEur, 2_470_000);
	assert.equal(knownByRow.get(1)?.get("4012000")?.supplement, 1);
	assert.equal(knownByRow.get(1)?.get("4012000")?.page, 12);

	const topicTree = {
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				...unitNode,
				parent: null,
				figures: [
					{
						fiscal_year: 2026,
						role: "plan",
						income: 2_470_200,
						expenses: 0,
						result: 2_470_200,
						transfers: 0,
						cash_in: null,
						cash_out: null,
						cash_balance: null,
						held_back: 0,
					},
				],
			},
		],
	};
	const steuernTopic = buildSyntheticTopicsList({
		topicConfigs: [
			{
				id: "steuern",
				name_de: "Steuern",
				name_en: "Taxes",
				measure: "income",
				codes: ["6.1.1"],
				unit_names: [],
				items: ["4012000"],
				items_group_rest: false,
			},
		],
		budget: makeSingleYearBudget2026(2_470_200, 0),
		taskTreesByPlanYear: new Map([[2026, topicTree]]),
		detailsByPlanYear: new Map([[2026, detailsBySlug]]),
		taxOverview,
	}).topics[0];
	const topicParts = findTopicYear(steuernTopic, 2026)?.accounts;
	assert.ok(topicParts);
	assert.equal(topicParts.entries.length, 1);
	assert.equal(topicParts.entries[0].amount_eur, 2_470_000);
	assert.equal(topicParts.tax_overview_source?.supplement, 1);
});

test("R3 M3 & L5: key grants from preliminary report appear on income, topic, unit and AI brief pages without 'genau' on rounded sums", async () => {
	const tmpRoot = await mkdtemp(path.join(tmpdir(), "hh-tax-overview-r3-m3-"));
	const apiDir = path.join(tmpRoot, "api");
	const outDir = path.join(tmpRoot, "dist");
	const topicsPath = path.join(tmpRoot, "topics.toml");
	const ars = "999990000000";
	const suppSha = "f".repeat(64);

	try {
		await cp(fixtureTaxesApiRoot, apiDir, { recursive: true });
		const arsDir = path.join(apiDir, "v1/budget", ars);
		const plan2026Path = path.join(arsDir, "plans/2026.json");
		const unit611Path = path.join(arsDir, "plans/2026/units/produktbudget-61100.json");
		const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
		const unit611 = JSON.parse(await readFile(unit611Path, "utf8"));

		const suppRef = {
			number: 1,
			title: "1. Nachtragshaushalt 2026",
			official_url: "https://example.invalid/musterstadt/nachtrag-2026.pdf",
			sha256: suppSha,
			pages: 200,
			source_date: "2026-12-01",
		};
		plan2026.supplements = [suppRef];
		unit611.supplements = [suppRef];

		for (const table of unit611.tables) {
			if (table.statement !== "result") continue;
			const colIdx = table.columns.findIndex((c) => c.fiscal_year === 2026 && c.role === "plan");
			if (colIdx === -1) continue;
			const setReplaced = (line, newAmt) => {
				const orig = line.amounts[colIdx];
				line.amounts[colIdx] = newAmt;
				line.replaced = line.amounts.map((_, i) =>
					i === colIdx
						? {
								amount_eur: orig,
								document_sha256: plan2026.document.sha256,
								page: line.page,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 25,
							}
						: null,
				);
			};
			for (const line of table.lines) {
				if (line.row === 1 && line.item === null) setReplaced(line, 13_624_100);
				else if (line.row === 2 && line.item === null) setReplaced(line, 6_573_700);
				else if (line.row === 10 && line.item === null) setReplaced(line, 20_197_800);
				else if (line.row === 15 && line.item === null) setReplaced(line, 5_132_800);
				else if ((line.row === 1 || line.row === 2 || line.row === 15) && line.item !== null) setReplaced(line, null);
			}
		}

		await writeFile(plan2026Path, JSON.stringify(plan2026, null, "\t"), "utf8");
		await writeFile(unit611Path, JSON.stringify(unit611, null, "\t"), "utf8");
		const taskLensPath = path.join(arsDir, "plans/2026/lenses/task.json");
		const taskLens = JSON.parse(await readFile(taskLensPath, "utf8"));
		for (const node of taskLens.nodes) {
			if (!["root", "area-6", "group-6-1", "unit-produktbudget-61100"].includes(node.id)) continue;
			const figIdx = node.figures.findIndex((f) => f.fiscal_year === 2026 && f.role === "plan");
			if (figIdx === -1 || !node.kinds) continue;
			for (const kind of node.kinds) {
				if (kind.row === 1) kind.amounts[figIdx] = 13_624_100;
				else if (kind.row === 2) kind.amounts[figIdx] = node.id === "root" ? 7_973_700 : 6_573_700;
			}
		}
		await writeFile(taskLensPath, JSON.stringify(taskLens, null, "\t"), "utf8");
		await writeFile(
			path.join(arsDir, "tax-overview.json"),
			JSON.stringify(makeTaxOverviewPayload(plan2026.release, plan2026.area, suppSha), null, "\t"),
			"utf8",
		);
		await writeFile(
			topicsPath,
			`
[[topics]]
id = "steuern"
name_de = "Steuern und Zuweisungen"
name_en = "Taxes and grants"
measure = "income"
codes = ["6.1.1"]
unit_names = []
items = ["4012000", "4013000", "4021000", "4022000", "411"]
items_group_rest = true

[[topics]]
id = "kreisumlage"
name_de = "Kreisumlage und andere Umlagen"
name_en = "District levy and other levies"
measure = "expenses"
codes = ["6.1.1"]
unit_names = []
items = ["Umlage"]
`,
			"utf8",
		);

		await enrichApiDir(apiDir);
		buildSiteToOutDir(apiDir, outDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			HAUSHALT_TOPICS_FILE: topicsPath,
		});

		// M3: no page claims Schlüsselzuweisungen (4111000) is not itemised in the supplement.
		const topicTaxesDe = stripTags(await readFile(path.join(outDir, "2026/themen/steuern/index.html"), "utf8"));
		const unitDe = stripTags(await readFile(path.join(outDir, "2026/einheit/produktbudget-61100/index.html"), "utf8"));
		const unitEn = stripTags(await readFile(path.join(outDir, "en/2026/unit/produktbudget-61100/index.html"), "utf8"));
		const transfersDe = stripTags(await readFile(path.join(outDir, "2026/einnahmen/zuwendungen/index.html"), "utf8"));
		const transfersEn = stripTags(await readFile(path.join(outDir, "en/2026/income/transfers/index.html"), "utf8"));

		assert.doesNotMatch(topicTaxesDe, /Schlüsselzuweisungen:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.doesNotMatch(unitDe, /Schlüsselzuweisungen:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);
		assert.doesNotMatch(unitEn, /Schlüsselzuweisungen:\s*no longer broken down separately/);
		assert.doesNotMatch(transfersDe, /Schlüsselzuweisungen:\s*im Nachtrag nicht mehr einzeln ausgewiesen/);

		// M3 + 2026-12-23: /2026/einnahmen/zuwendungen/ shows the printed key grants (6,059,000 EUR)
		// from the preliminary report instead of only "Summe laut Nachtrag".
		assert.match(transfersDe, /Schlüsselzuweisungen/);
		assert.match(transfersDe, /6\.059\.000 €/);
		assert.match(transfersDe, /laut Vorbericht des 1\. Nachtrags 2026 \(Seite 12\), auf 1\.000 € gerundet/);
		assert.match(transfersEn, /€6,059,000/);

		// Topic "steuern" also shows Schlüsselzuweisungen (6,059,000 EUR) and preserves the exact 20,197,800 EUR total.
		assert.match(topicTaxesDe, /6\.059\.000 €/);
		assert.match(topicTaxesDe, /20\.197\.800 €/);

		// AI brief file /haushalt-steuern.txt shows the 2026 preliminary-report single taxes, grants and levies.
		const briefTaxesDe = await readFile(path.join(outDir, "haushalt-steuern.txt"), "utf8");
		assert.match(briefTaxesDe, /2\.470\.000 €/);
		assert.match(briefTaxesDe, /2\.650\.000 €/);
		assert.match(briefTaxesDe, /6\.059\.000 €/);
		assert.match(briefTaxesDe, /4\.888\.000 €/);

		// L5: rounded preliminary-report sums must NOT be labelled "genau" / "exact".
		const taxesDe = stripTags(await readFile(path.join(outDir, "2026/einnahmen/steuern/index.html"), "utf8"));
		const taxesEn = stripTags(await readFile(path.join(outDir, "en/2026/income/taxes/index.html"), "utf8"));
		const topicLeviesDe = stripTags(await readFile(path.join(outDir, "2026/themen/kreisumlage/index.html"), "utf8"));
		assert.doesNotMatch(taxesDe, /genau 13\.624\.000 €/);
		assert.doesNotMatch(taxesEn, /exact €13,624,000/);
		assert.doesNotMatch(topicLeviesDe, /genau 5\.133\.000 €/);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("R3 M4: later supplement result for 2026 never overrides or hides supplement 2026 plan figures", () => {
	const supp2026Sha = "e".repeat(64);
	const supp2027Sha = "c".repeat(64);
	const col = { fiscalYear: 2026, role: "plan" };
	const unitNode = {
		id: "unit-produktbudget-61100",
		kind: "unit",
		label: "Steuern, allgemeine Zuweisungen und Umlagen",
		code: "6.1.1.00",
		unit: {
			slug: "produktbudget-61100",
			level: "Produktbudget",
			key: "61100",
			code: "6.1.1.00",
			name: "Steuern, allgemeine Zuweisungen und Umlagen",
		},
		parent_id: "group-6-1",
		children: [],
		figures: [],
	};
	const unitDetail = enrichUnitDetail({
		unit: unitNode.unit,
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [64],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 1,
						item: null,
						breakdown: null,
						total: false,
						groups: ["40"],
						label: "Steuern und ähnliche Abgaben",
						page: 64,
						amounts: [2_650_100],
					},
					{
						row: 1,
						item: "4013000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Gewerbesteuer",
						page: 64,
						amounts: [null],
					},
				],
			},
		],
	});
	const detailsBySlug = new Map([["produktbudget-61100", unitDetail]]);

	for (const supp2027ResultEur of [2_900_000, 2_651_000]) {
		const taxOverview = {
			years: [2026],
			lines: [
				{
					code: "gewerbesteuer",
					section: "revenue",
					total: false,
					label_de: "Gewerbesteuer",
					label_en: "Trade tax",
					budget_row: 1,
					account: "4013000",
					values: [
						{
							fiscal_year: 2026,
							amount_eur: supp2027ResultEur,
							kind: "result",
							precision_eur: 1000,
							source_kind: "supplementary_budget",
							source_plan_year: 2027,
							supplement: 1,
							document_sha256: supp2027Sha,
							page: 14,
							footnote: null,
							others: [
								{
									amount_eur: 2_650_000,
									kind: "plan",
									precision_eur: 1000,
									source_kind: "supplementary_budget",
									source_plan_year: 2026,
									supplement: 1,
									document_sha256: supp2026Sha,
									page: 12,
									footnote: null,
								},
							],
						},
					],
				},
			],
			breaks: [],
			corrections: [],
		};

		const knownByRow = buildSyntheticKnownTaxOverviewByRow({
			taxOverview,
			unitDetails: [...detailsBySlug.values()],
			rows: [1],
			fiscalYear: 2026,
		});
		const acc = knownByRow.get(1)?.get("4013000");
		assert.ok(acc, `case supp2027=${supp2027ResultEur}: must keep 2026 plan account`);
		assert.equal(acc.amountEur, 2_650_000);
		assert.equal(acc.page, 12);
	}
});

test("R3 L6: older release without tax-overview.json omits dead links in /daten/ and /llms.txt", async () => {
	const tmpRoot = await mkdtemp(path.join(tmpdir(), "hh-tax-overview-r3-l6-"));
	const apiDir = path.join(tmpRoot, "api");
	const outDir = path.join(tmpRoot, "dist");
	try {
		await cp(fixtureTaxesApiRoot, apiDir, { recursive: true });
		await rm(path.join(apiDir, "v1/budget/999990000000/tax-overview.json"));

		buildSiteToOutDir(apiDir, outDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
		});

		const dataDe = await readFile(path.join(outDir, "daten/index.html"), "utf8");
		const dataEn = await readFile(path.join(outDir, "en/data/index.html"), "utf8");
		const llmsTxt = await readFile(path.join(outDir, "llms.txt"), "utf8");
		assert.doesNotMatch(dataDe, /tax-overview\.json/);
		assert.doesNotMatch(dataEn, /tax-overview\.json/);
		assert.doesNotMatch(llmsTxt, /tax-overview\.json/);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

async function withSupplemented2026Build(fn) {
	const tmpRoot = await mkdtemp(path.join(tmpdir(), "hh-tax-overview-r1-"));
	const apiDir = path.join(tmpRoot, "api");
	const outDir = path.join(tmpRoot, "dist");
	const topicsPath = path.join(tmpRoot, "topics.toml");
	const ars = "999990000000";
	const suppSha = "f".repeat(64);
	try {
		await cp(fixtureTaxesApiRoot, apiDir, { recursive: true });
		const arsDir = path.join(apiDir, "v1/budget", ars);
		const plan2026Path = path.join(arsDir, "plans/2026.json");
		const unit611Path = path.join(arsDir, "plans/2026/units/produktbudget-61100.json");
		const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
		const unit611 = JSON.parse(await readFile(unit611Path, "utf8"));
		const suppRef = {
			number: 1,
			title: "1. Nachtragshaushalt 2026",
			official_url: "https://example.invalid/musterstadt/nachtrag-2026.pdf",
			sha256: suppSha,
			pages: 200,
			source_date: "2026-12-01",
		};
		plan2026.supplements = [suppRef];
		unit611.supplements = [suppRef];
		for (const table of unit611.tables) {
			if (table.statement !== "result") continue;
			const colIdx = table.columns.findIndex((c) => c.fiscal_year === 2026 && c.role === "plan");
			if (colIdx === -1) continue;
			const setReplaced = (line, newAmt) => {
				const orig = line.amounts[colIdx];
				line.amounts[colIdx] = newAmt;
				line.replaced = line.amounts.map((_, i) =>
					i === colIdx
						? {
								amount_eur: orig,
								document_sha256: plan2026.document.sha256,
								page: line.page,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 25,
							}
						: null,
				);
			};
			for (const line of table.lines) {
				if (line.row === 1 && line.item === null) setReplaced(line, 13_624_100);
				else if (line.row === 2 && line.item === null) setReplaced(line, 6_573_700);
				else if (line.row === 10 && line.item === null) setReplaced(line, 20_197_800);
				else if (line.row === 15 && line.item === null) setReplaced(line, 5_132_800);
				else if ((line.row === 1 || line.row === 2 || line.row === 15) && line.item !== null) setReplaced(line, null);
			}
		}
		await writeFile(plan2026Path, JSON.stringify(plan2026, null, "\t"), "utf8");
		await writeFile(unit611Path, JSON.stringify(unit611, null, "\t"), "utf8");
		const taskLensPath = path.join(arsDir, "plans/2026/lenses/task.json");
		const taskLens = JSON.parse(await readFile(taskLensPath, "utf8"));
		for (const node of taskLens.nodes) {
			if (!["root", "area-6", "group-6-1", "unit-produktbudget-61100"].includes(node.id)) continue;
			const figIdx = node.figures.findIndex((f) => f.fiscal_year === 2026 && f.role === "plan");
			if (figIdx === -1 || !node.kinds) continue;
			for (const kind of node.kinds) {
				if (kind.row === 1) kind.amounts[figIdx] = 13_624_100;
				else if (kind.row === 2) kind.amounts[figIdx] = node.id === "root" ? 7_973_700 : 6_573_700;
			}
		}
		await writeFile(taskLensPath, JSON.stringify(taskLens, null, "\t"), "utf8");
		await writeFile(
			path.join(arsDir, "tax-overview.json"),
			JSON.stringify(makeTaxOverviewPayload(plan2026.release, plan2026.area, suppSha), null, "\t"),
			"utf8",
		);
		await writeFile(
			topicsPath,
			`
[[topics]]
id = "steuern"
name_de = "Steuern und Zuweisungen"
name_en = "Taxes and grants"
measure = "income"
codes = ["6.1.1"]
unit_names = []
items = ["4012000", "4013000", "4021000", "4022000", "411"]
items_group_rest = true

[[topics]]
id = "kreisumlage"
name_de = "Kreisumlage und andere Umlagen"
name_en = "District levy and other levies"
measure = "expenses"
codes = ["6.1.1"]
unit_names = []
items = ["Umlage"]
`,
			"utf8",
		);
		await enrichApiDir(apiDir);
		buildSiteToOutDir(apiDir, outDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			HAUSHALT_TOPICS_FILE: topicsPath,
		});
		await fn(outDir);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
}

test("R1 F1: partial-row fallback refuses superseded 1st-supplement overview when 2nd supplement changes row 1 or when row has no unmapped line", () => {
	const supp1Sha = "1".repeat(64);
	const supp2Sha = "2".repeat(64);
	const origSha = "0".repeat(64);
	const col = { fiscalYear: 2026, role: "plan" };
	const unitNode = {
		id: "unit-produktbudget-61100",
		kind: "unit",
		label: "Steuern, allgemeine Zuweisungen und Umlagen",
		code: "6.1.1.00",
		unit: {
			slug: "produktbudget-61100",
			level: "Produktbudget",
			key: "61100",
			code: "6.1.1.00",
			name: "Steuern, allgemeine Zuweisungen und Umlagen",
		},
		parent_id: "group-6-1",
		children: [],
		figures: [],
	};
	// 2nd supplement raises trade tax by 850,000 (row 1 total 5,970,000) and prints no overview.
	const unitDetail = enrichUnitDetail({
		unit: unitNode.unit,
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [64],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 1,
						item: null,
						breakdown: null,
						total: false,
						groups: ["40"],
						label: "Steuern und ähnliche Abgaben",
						page: 64,
						amounts: [5_970_000],
						replaced: [
							{
								amount_eur: 5_120_000,
								document_sha256: origSha,
								page: 95,
								supplement: 2,
								supplement_document_sha256: supp2Sha,
								supplement_page: 20,
							},
						],
					},
					{
						row: 1,
						item: "4012000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Grundsteuer B",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 2_470_000,
								document_sha256: origSha,
								page: 95,
								supplement: 2,
								supplement_document_sha256: supp2Sha,
								supplement_page: 20,
							},
						],
					},
					{
						row: 1,
						item: "4013000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Gewerbesteuer",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 2_650_000,
								document_sha256: origSha,
								page: 95,
								supplement: 2,
								supplement_document_sha256: supp2Sha,
								supplement_page: 20,
							},
						],
					},
				],
			},
		],
	});
	const obs1 = (amt) => ({
		fiscal_year: 2026,
		amount_eur: amt,
		kind: "plan",
		precision_eur: 1000,
		source_kind: "supplementary_budget",
		source_plan_year: 2026,
		supplement: 1,
		document_sha256: supp1Sha,
		page: 12,
		footnote: null,
		others: [],
	});
	const taxOverview = {
		years: [2026],
		lines: [
			{
				code: "grundsteuer_b",
				section: "revenue",
				total: false,
				label_de: "Grundsteuer B",
				label_en: "Property tax B",
				budget_row: 1,
				account: "4012000",
				values: [obs1(2_470_000)],
			},
			{
				code: "gewerbesteuer",
				section: "revenue",
				total: false,
				label_de: "Gewerbesteuer",
				label_en: "Trade tax",
				budget_row: 1,
				account: "4013000",
				values: [obs1(2_650_000)],
			},
		],
		breaks: [],
		corrections: [],
	};

	// Must refuse the stale 1st-supplement overview.
	const staleRow1 = buildSyntheticKnownTaxOverviewByRow({
		taxOverview,
		unitDetails: [unitDetail],
		rows: [1],
		fiscalYear: 2026,
	});
	assert.equal(staleRow1.size, 0);

	// Even if a 2nd supplement changed Row 2 (which DOES have an unmapped line), a 1st-supplement overview is refused.
	const row2Detail = enrichUnitDetail({
		unit: unitNode.unit,
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [64],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 2,
						item: null,
						breakdown: null,
						total: false,
						groups: ["41"],
						label: "Zuwendungen und allgemeine Umlagen",
						page: 64,
						amounts: [7_200_000],
						replaced: [
							{
								amount_eur: 6_573_700,
								document_sha256: origSha,
								page: 95,
								supplement: 2,
								supplement_document_sha256: supp2Sha,
								supplement_page: 20,
							},
						],
					},
					{
						row: 2,
						item: "4111000",
						breakdown: true,
						total: false,
						groups: ["41"],
						label: "Schlüsselzuweisungen",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 6_059_000,
								document_sha256: origSha,
								page: 95,
								supplement: 2,
								supplement_document_sha256: supp2Sha,
								supplement_page: 20,
							},
						],
					},
					{
						row: 2,
						item: "4121000",
						breakdown: true,
						total: false,
						groups: ["41"],
						label: "Zuweisungen vom Land",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 514_700,
								document_sha256: origSha,
								page: 95,
								supplement: 2,
								supplement_document_sha256: supp2Sha,
								supplement_page: 20,
							},
						],
					},
				],
			},
		],
	});
	const row2Overview = {
		years: [2026],
		lines: [
			{
				code: "schluesselzuweisungen",
				section: "revenue",
				total: false,
				label_de: "Schlüsselzuweisungen",
				label_en: "Key grants",
				budget_row: 2,
				account: "4111000",
				values: [obs1(6_059_000)],
			},
			{
				code: "sonstige_finanzzuweisungen",
				section: "revenue",
				total: false,
				label_de: "Sonstige Finanzzuweisungen",
				label_en: "Other grants",
				budget_row: 2,
				account: null,
				values: [obs1(462_000)],
			},
		],
		breaks: [],
		corrections: [],
	};
	const staleRow2 = buildSyntheticKnownTaxOverviewByRow({
		taxOverview: row2Overview,
		unitDetails: [row2Detail],
		rows: [2],
		fiscalYear: 2026,
	});
	assert.equal(staleRow2.size, 0);
});

test("R1 F2: exact printed totals are never labelled rounded to 1,000 EUR, and the calculated remainder is marked as calculated and named accurately beside the ring", async () => {
	await withSupplemented2026Build(async (outDir) => {
		const transfersDe = stripTags(await readFile(path.join(outDir, "2026/einnahmen/zuwendungen/index.html"), "utf8"));
		const transfersEn = stripTags(await readFile(path.join(outDir, "en/2026/income/transfers/index.html"), "utf8"));
		const topicTaxesDe = stripTags(await readFile(path.join(outDir, "2026/themen/steuern/index.html"), "utf8"));
		const topicTaxesEn = stripTags(await readFile(path.join(outDir, "en/2026/topics/steuern/index.html"), "utf8"));

		// No non-multiple-of-1,000 exact total may be followed by "auf 1.000 € gerundet" / "rounded to €1,000".
		assert.doesNotMatch(transfersDe, /6\.573\.700 €,\s*auf 1\.000 € gerundet/);
		assert.doesNotMatch(transfersEn, /€6,573,700,\s*rounded to €1,000/);
		assert.doesNotMatch(topicTaxesDe, /20\.197\.(?:700|800) €,\s*auf 1\.000 € gerundet/);
		assert.doesNotMatch(topicTaxesEn, /€20,197,(?:700|800),\s*rounded to €1,000/);

		// The calculated remainder 231,700 EUR must NOT be called "Summe laut Nachtrag" / "Total in supplement"
		// and MUST be explicitly marked as calculated.
		assert.doesNotMatch(transfersDe, /231\.700 €[^.]*Summe laut Nachtrag/);
		assert.doesNotMatch(transfersEn, /€231,700[^.]*Total in supplement/);
		assert.match(transfersDe, /rechnerisch/i);
		assert.match(transfersEn, /calculated/i);

		// Ring segment / callout beside the ring must NOT label the 231,700 EUR remainder with the whole-row title.
		assert.doesNotMatch(transfersDe, /Zuwendungen und allgemeine Umlagen:\s*231\.700 €/);
		assert.doesNotMatch(transfersEn, /Zuwendungen und allgemeine Umlagen:\s*€231,700/);
	});
});

test("R1 F3: 2026 exact printed totals stay unchanged from main on topic and income pages and non-overview grants stay in the course", async () => {
	await withSupplemented2026Build(async (outDir) => {
		const topicTaxesHtml = await readFile(path.join(outDir, "2026/themen/steuern/index.html"), "utf8");
		const topicLeviesHtml = await readFile(path.join(outDir, "2026/themen/kreisumlage/index.html"), "utf8");
		const incomeTaxesDe = stripTags(await readFile(path.join(outDir, "2026/einnahmen/steuern/index.html"), "utf8"));
		const incomeOverviewDe = stripTags(await readFile(path.join(outDir, "2026/einnahmen/index.html"), "utf8"));
		const transfersHtml = await readFile(path.join(outDir, "2026/einnahmen/zuwendungen/index.html"), "utf8");

		// Topic "steuern" headline, ring, years table and CSV must stay exact 20,197,800 EUR (not 20,197,700);
		// hh-ui-notices Req 10 folded the exact total into <details data-rank-sum-details>.
		const topicTaxesDe = stripTags(topicTaxesHtml);
		assert.match(topicTaxesDe, /Zusammen:\s*20,2 Mio\. €[\s\S]*Genau\s+20\.197\.800 €/);
		assert.match(topicTaxesHtml, /20197800/);

		// Topic "kreisumlage" headline, ring, years table and CSV must stay exact 5,132,800 EUR (not 5,133,000).
		const topicLeviesDe = stripTags(topicLeviesHtml);
		assert.match(topicLeviesDe, /Zusammen:\s*5,1 Mio\. €[\s\S]*Genau\s+5\.132\.800 €/);
		assert.match(topicLeviesHtml, /5132800/);

		// /2026/einnahmen/steuern/ ring and sum stay exact 13,624,100 EUR (not 13,624,000),
		// and /2026/einnahmen/#kreis-und-land keeps exact 5,132,800 EUR.
		assert.match(incomeTaxesDe, /Zusammen:\s*13,6 Mio\. €[\s\S]*Genau\s+13\.624\.100 €/);
		assert.match(incomeOverviewDe, /5\.132\.800 €/);

		// Multi-year course on /2026/einnahmen/zuwendungen/ preserves 4121000's 2026 original-plan 300,000 EUR.
		const courseIdx = transfersHtml.indexOf("data-items-course-table");
		assert.ok(courseIdx > 0, "expected items-course table on /2026/einnahmen/zuwendungen/");
		const courseSection = stripTags(transfersHtml.slice(courseIdx, courseIdx + 6000));
		assert.match(courseSection, /4121000[\s\S]*300\.000 €/);

		// One place, one figure: /2026/einnahmen/zuwendungen/ replaces "Summe laut Nachtrag" with
		// key grants 4111000 & 4112000 plus one named residual while keeping other contributing
		// units in the same ring/list and rendering a single explorer and single course.
		const transfersDe = stripTags(transfersHtml);
		assert.doesNotMatch(transfersDe, /Summe laut Nachtrag/);
		assert.match(transfersDe, /6\.059\.000 €/);
		assert.match(transfersDe, /283\.000 €/);
		assert.match(transfersDe, /231\.700 €/);
		assert.match(transfersDe, /Zusammen:\s*8,0 Mio\. €[\s\S]*Genau\s+7\.973\.700 €/);
		assert.equal(
			(transfersHtml.match(/data-items-course-table/g) ?? []).length,
			1,
			"expected exactly one items-course table on /2026/einnahmen/zuwendungen/",
		);
		assert.match(
			transfersHtml,
			/\/2026\/einheit\/produktbudget-21101\//,
			"other contributing units must remain linked in the same list",
		);
	});
});

test("R1 F4: AI brief /haushalt-steuern.txt preserves the exact 2026 row totals and calculated row-2 remainder", async () => {
	await withSupplemented2026Build(async (outDir) => {
		const briefDe = await readFile(path.join(outDir, "haushalt-steuern.txt"), "utf8");
		const briefEn = await readFile(path.join(outDir, "en/budget-taxes.txt"), "utf8");
		assert.ok(briefDe.length <= 9000, `DE taxes brief exceeds 9000 chars: ${briefDe.length}`);
		assert.ok(briefEn.length <= 9000, `EN taxes brief exceeds 9000 chars: ${briefEn.length}`);

		assert.match(briefDe, /13\.624\.100 €/);
		assert.match(briefDe, /6\.573\.700 €/);
		assert.match(briefDe, /5\.132\.800 €/);
		assert.match(briefDe, /231\.700 €/);

		assert.match(briefEn, /€13,624,100/);
		assert.match(briefEn, /€6,573,700/);
		assert.match(briefEn, /€5,132,800/);
		assert.match(briefEn, /€231,700/);
	});
});

test("R2 M1: grants page with partial overview uses partial original-plan heading and omits misleading whole-row original total", async () => {
	await withSupplemented2026Build(async (outDir) => {
		const transfersDe = stripTags(await readFile(path.join(outDir, "2026/einnahmen/zuwendungen/index.html"), "utf8"));
		const transfersEn = stripTags(await readFile(path.join(outDir, "en/2026/income/transfers/index.html"), "utf8"));

		assert.doesNotMatch(transfersDe, /nennt nur noch die Summen/);
		assert.doesNotMatch(transfersEn, /reports totals only/);
		assert.doesNotMatch(transfersDe, /Summe \(ursprünglicher Plan\)/);
		assert.doesNotMatch(transfersEn, /Total \(original plan\)/);
		assert.match(transfersDe, /Zuweisungen vom Land/);
		assert.match(transfersDe, /300\.000 €/);
		assert.match(transfersEn, /€300,000/);
	});
});

test("R2 M2: rounding difference within preliminary-report precision (<= 1,000 EUR) is not reported as a budget change", async () => {
	const origSha = "a".repeat(64);
	const suppSha = "b".repeat(64);
	const col = { fiscalYear: 2026, role: "plan" };
	const origDoc = {
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: origSha,
		pages: 600,
	};
	const suppRef = {
		number: 1,
		title: "1. Nachtragshaushalt 2026",
		official_url: "https://example.invalid/nachtrag-2026.pdf",
		sha256: suppSha,
		pages: 236,
		source_date: "2026-12-01",
	};
	const unitDetail = enrichUnitDetail({
		unit: {
			slug: "produktbudget-61100",
			level: "Produktbudget",
			key: "61100",
			code: "6.1.1.00",
			name: "Steuern, allgemeine Zuweisungen und Umlagen",
		},
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [64],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 1,
						item: null,
						breakdown: null,
						total: false,
						groups: ["40"],
						label: "Steuern und ähnliche Abgaben",
						page: 64,
						amounts: [3_273_100],
						replaced: [
							{
								amount_eur: 2_623_100,
								document_sha256: origSha,
								page: 584,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 64,
							},
						],
					},
					{
						row: 1,
						item: "4013000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Gewerbesteuer",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 2_000_000,
								document_sha256: origSha,
								page: 584,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 64,
							},
						],
					},
					{
						row: 1,
						item: "4051000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Leistungen nach dem Familienleistungsausgleich",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 623_100,
								document_sha256: origSha,
								page: 584,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 64,
							},
						],
					},
				],
			},
		],
	});
	const obs = (amt) => ({
		fiscal_year: 2026,
		amount_eur: amt,
		kind: "plan",
		precision_eur: 1000,
		source_kind: "supplementary_budget",
		source_plan_year: 2026,
		supplement: 1,
		document_sha256: suppSha,
		page: 12,
		footnote: null,
		others: [],
	});
	const taxOverview = {
		years: [2026],
		lines: [
			{
				code: "gewerbesteuer",
				section: "revenue",
				total: false,
				label_de: "Gewerbesteuer",
				label_en: "Trade tax",
				budget_row: 1,
				account: "4013000",
				values: [obs(2_650_000)],
			},
			{
				code: "familienleistungsausgleich",
				section: "revenue",
				total: false,
				label_de: "Zuweisungen nach § 32 FAG (Familienleistungsausgleich)",
				label_en: "Family-benefit equalisation grant (§ 32 FAG)",
				budget_row: 1,
				account: "4051000",
				values: [obs(623_000)],
			},
		],
		breaks: [],
		corrections: [],
	};

	const knownTaxOverviewByRow = buildSyntheticKnownTaxOverviewByRow({
		taxOverview,
		unitDetails: [unitDetail],
		rows: [1],
		fiscalYear: 2026,
	});

	// 1. Unit table supplement notice must omit 4051000 (623,000 vs 623,100 = 100 EUR <= 1,000 EUR) and keep 4013000.
	const unitNotice = formatSyntheticUnitTableSupplementNotice({
		table: unitDetail.tables[0],
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		knownTaxOverviewByRow,
	});
	assert.ok(unitNotice);
	const unitItems = [...unitNotice.topChanges, ...unitNotice.allChanges];
	assert.ok(unitItems.some((c) => /Gewerbesteuer/.test(c.formattedLine)));
	assert.ok(!unitItems.some((c) => /Familienleistungsausgleich|(?<![\d.])623\.100/.test(c.formattedLine)));

	// 2. Account-lines supplement notice must also omit 4051000 and keep 4013000.
	const acctNotice = formatSyntheticAccountLinesSupplementNotice({
		details: new Map([["produktbudget-61100", unitDetail]]),
		unitSlugs: ["produktbudget-61100"],
		rowFilter: new Set([1]),
		col,
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		knownTaxOverviewByRow,
	});
	assert.ok(acctNotice);
	const acctItems = [...acctNotice.topChanges, ...acctNotice.allChanges];
	assert.ok(acctItems.some((c) => /Gewerbesteuer/.test(c.formattedLine)));
	assert.ok(!acctItems.some((c) => /Familienleistungsausgleich|(?<![\d.])623\.100/.test(c.formattedLine)));

	// 3. Built /2026/einnahmen/steuern/ (including IncomeKind.astro multi-year notice) must not list a 100 EUR rounding diff.
	const tmpRoot = await mkdtemp(path.join(tmpdir(), "hh-tax-overview-r2-m2-"));
	const apiDir = path.join(tmpRoot, "api");
	const outDir = path.join(tmpRoot, "dist");
	try {
		await cp(fixtureTaxesApiRoot, apiDir, { recursive: true });
		const arsDir = path.join(apiDir, "v1/budget/999990000000");
		const plan2026Path = path.join(arsDir, "plans/2026.json");
		const unit611Path = path.join(arsDir, "plans/2026/units/produktbudget-61100.json");
		const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
		const unit611 = JSON.parse(await readFile(unit611Path, "utf8"));
		plan2026.supplements = [suppRef];
		unit611.supplements = [suppRef];
		for (const table of unit611.tables) {
			if (table.statement !== "result") continue;
			const colIdx = table.columns.findIndex((c) => c.fiscal_year === 2026 && c.role === "plan");
			if (colIdx === -1) continue;
			const setRep = (line, origAmt, newAmt) => {
				line.amounts[colIdx] = newAmt;
				line.replaced = line.amounts.map((_, i) =>
					i === colIdx
						? {
								amount_eur: origAmt,
								document_sha256: plan2026.document.sha256,
								page: line.page,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 25,
							}
						: null,
				);
			};
			for (const line of table.lines) {
				if (line.row === 1 && line.item === null) setRep(line, line.amounts[colIdx], 13_624_100);
				else if (line.row === 1 && line.item === "4012000") setRep(line, 2_470_100, null);
				else if (line.row === 1 && line.item !== null) setRep(line, line.amounts[colIdx], null);
			}
		}
		await writeFile(plan2026Path, JSON.stringify(plan2026, null, "\t"), "utf8");
		await writeFile(unit611Path, JSON.stringify(unit611, null, "\t"), "utf8");
		const taskLensPath = path.join(arsDir, "plans/2026/lenses/task.json");
		const taskLens = JSON.parse(await readFile(taskLensPath, "utf8"));
		for (const node of taskLens.nodes) {
			if (!["root", "area-6", "group-6-1", "unit-produktbudget-61100"].includes(node.id)) continue;
			const figIdx = node.figures.findIndex((f) => f.fiscal_year === 2026 && f.role === "plan");
			if (figIdx === -1 || !node.kinds) continue;
			for (const kind of node.kinds) {
				if (kind.row === 1) kind.amounts[figIdx] = 13_624_100;
				else if (kind.row === 2) kind.amounts[figIdx] = node.id === "root" ? 7_973_700 : 6_573_700;
			}
		}
		await writeFile(taskLensPath, JSON.stringify(taskLens, null, "\t"), "utf8");
		await writeFile(
			path.join(arsDir, "tax-overview.json"),
			JSON.stringify(makeTaxOverviewPayload(plan2026.release, plan2026.area, suppSha), null, "\t"),
			"utf8",
		);
		await enrichApiDir(apiDir);
		buildSiteToOutDir(apiDir, outDir, { BEVOELKERUNG_API_DIR: popFixtureApiRoot });
		const taxesDe = stripTags(await readFile(path.join(outDir, "2026/einnahmen/steuern/index.html"), "utf8"));
		assert.doesNotMatch(taxesDe, /2\.470\.100 €/);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("R2 L1: AI brief /haushalt-steuern.txt preserves non-overview grants in 2026 original-plan column and prints row 15 label", async () => {
	await withSupplemented2026Build(async (outDir) => {
		const briefDe = await readFile(path.join(outDir, "haushalt-steuern.txt"), "utf8");
		const briefEn = await readFile(path.join(outDir, "en/budget-taxes.txt"), "utf8");

		assert.match(briefDe, /Zuweisungen vom Land\|[^|\n]*\|[^|\n]*\|300\.000 €/);
		assert.match(briefEn, /Zuweisungen vom Land\|[^|\n]*\|[^|\n]*\|€300,000/);
		assert.match(briefDe, /Transferaufwendungen \(Zeile 15\): 5\.132\.800 €/);
		assert.doesNotMatch(briefDe, /Umlage \(Zeile 15\)/);
		assert.match(briefEn, /Transferaufwendungen \(row 15\): €5,132,800/);
	});
});

test("tax printed as 0 in preliminary report is treated as printed 0 EUR, not dropped", () => {
	const origSha = "a".repeat(64);
	const suppSha = "b".repeat(64);
	const col = { fiscalYear: 2026, role: "plan" };
	const origDoc = {
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: origSha,
		pages: 600,
	};
	const suppRef = {
		number: 1,
		title: "1. Nachtragshaushalt 2026",
		official_url: "https://example.invalid/nachtrag-2026.pdf",
		sha256: suppSha,
		pages: 200,
		source_date: "2026-12-01",
	};
	const unitDetail = enrichUnitDetail({
		unit: { key: "61100", slug: "produktbudget-61100", name: "Steuern", code: "6.1.1.00" },
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [64],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 1,
						item: null,
						breakdown: null,
						total: false,
						groups: ["40"],
						label: "Steuern und ähnliche Abgaben",
						page: 64,
						amounts: [2_650_000],
						replaced: [
							{
								amount_eur: 3_700_000,
								document_sha256: origSha,
								page: 584,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 64,
							},
						],
					},
					{
						row: 1,
						item: "4013000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Gewerbesteuer",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 2_000_000,
								document_sha256: origSha,
								page: 584,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 64,
							},
						],
					},
					{
						row: 1,
						item: "4034000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Zweitwohnungssteuer",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 1_700_000,
								document_sha256: origSha,
								page: 584,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 64,
							},
						],
					},
				],
			},
		],
	});
	const obs = (amountEur) => ({
		fiscal_year: 2026,
		amount_eur: amountEur,
		kind: "plan",
		precision_eur: 1000,
		source_kind: "supplementary_budget",
		source_plan_year: 2026,
		supplement: 1,
		document_sha256: suppSha,
		page: 12,
		footnote: null,
		others: [],
	});
	const taxOverview = {
		years: [2026],
		lines: [
			{
				code: "gewerbesteuer",
				section: "revenue",
				total: false,
				label_de: "Gewerbesteuer",
				label_en: "Trade tax",
				budget_row: 1,
				account: "4013000",
				values: [obs(2_650_000)],
			},
			{
				code: "zweitwohnungssteuer",
				section: "revenue",
				total: false,
				label_de: "Zweitwohnungssteuer",
				label_en: "Second-home tax",
				budget_row: 1,
				account: "4034000",
				values: [obs(0)],
			},
		],
		breaks: [],
		corrections: [],
	};

	const knownTaxOverviewByRow = buildSyntheticKnownTaxOverviewByRow({
		taxOverview,
		unitDetails: [unitDetail],
		rows: [1],
		fiscalYear: 2026,
	});
	assert.equal(
		knownTaxOverviewByRow.get(1)?.get("4034000")?.amountEur,
		0,
		"printed 0 EUR tax must be present in knownTaxOverviewByRow",
	);

	const unitNotice = formatSyntheticUnitTableSupplementNotice({
		table: unitDetail.tables[0],
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		knownTaxOverviewByRow,
	});
	assert.ok(unitNotice);
	const unitLines = [...unitNotice.topChanges, ...unitNotice.allChanges].map((c) => c.formattedLine);
	const secondHomeUnit = unitLines.find((line) => /Zweitwohnungssteuer/.test(line));
	assert.ok(secondHomeUnit, "unit notice must report the cut to 0 EUR");
	assert.doesNotMatch(secondHomeUnit, /nicht mehr einzeln ausgewiesen/);
	assert.match(secondHomeUnit, /0 €/);

	const acctNotice = formatSyntheticAccountLinesSupplementNotice({
		details: new Map([["produktbudget-61100", unitDetail]]),
		unitSlugs: ["produktbudget-61100"],
		rowFilter: new Set([1]),
		col,
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		knownTaxOverviewByRow,
	});
	assert.ok(acctNotice);
	const acctLines = [...acctNotice.topChanges, ...acctNotice.allChanges].map((c) => c.formattedLine);
	const secondHomeAcct = acctLines.find((line) => /Zweitwohnungssteuer/.test(line));
	assert.ok(secondHomeAcct, "account-lines notice must report the cut to 0 EUR");
	assert.doesNotMatch(secondHomeAcct, /nicht mehr einzeln ausgewiesen/);
	assert.match(secondHomeAcct, /0 €/);
});

test("dropped item with original 0 EUR and no figure in force is not reported as a change", () => {
	const origSha = "a".repeat(64);
	const suppSha = "b".repeat(64);
	const col = { fiscalYear: 2026, role: "plan" };
	const origDoc = {
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: origSha,
		pages: 600,
	};
	const suppRef = {
		number: 1,
		title: "1. Nachtragshaushalt 2026",
		official_url: "https://example.invalid/nachtrag-2026.pdf",
		sha256: suppSha,
		pages: 200,
		source_date: "2026-12-01",
	};
	const unitDetail = enrichUnitDetail({
		unit: { key: "61100", slug: "produktbudget-61100", name: "Steuern", code: "6.1.1.00" },
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [64],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 2,
						item: null,
						breakdown: null,
						total: false,
						groups: ["41"],
						label: "Zuwendungen und allgemeine Umlagen",
						page: 64,
						amounts: [6_573_700],
						replaced: [
							{
								amount_eur: 6_285_200,
								document_sha256: origSha,
								page: 584,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 64,
							},
						],
					},
					{
						row: 2,
						item: "4111000",
						breakdown: true,
						total: false,
						groups: ["41"],
						label: "Schlüsselzuweisungen",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 5_905_500,
								document_sha256: origSha,
								page: 584,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 64,
							},
						],
					},
					{
						row: 2,
						item: "4131000",
						breakdown: true,
						total: false,
						groups: ["41"],
						label: "Zuweisungen für übergemeindliche Aufgaben",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 110_000,
								document_sha256: origSha,
								page: 584,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 64,
							},
						],
					},
					{
						row: 2,
						item: "4142000",
						breakdown: true,
						total: false,
						groups: ["41"],
						label: "Zuweisung Gemeinde Kreis",
						page: 64,
						amounts: [null],
						replaced: [
							{
								amount_eur: 0,
								document_sha256: origSha,
								page: 584,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 64,
							},
						],
					},
				],
			},
		],
	});
	const obs = (amountEur) => ({
		fiscal_year: 2026,
		amount_eur: amountEur,
		kind: "plan",
		precision_eur: 1000,
		source_kind: "supplementary_budget",
		source_plan_year: 2026,
		supplement: 1,
		document_sha256: suppSha,
		page: 12,
		footnote: null,
		others: [],
	});
	const taxOverview = {
		years: [2026],
		lines: [
			{
				code: "schluesselzuweisungen_land",
				section: "revenue",
				total: false,
				label_de: "Schlüsselzuweisungen",
				label_en: "Key grants",
				budget_row: 2,
				account: "4111000",
				values: [obs(6_059_000)],
			},
			{
				code: "sonstige_finanzzuweisungen",
				section: "revenue",
				total: false,
				label_de: "Sonstige allgemeine Finanzzuweisungen",
				label_en: "Other general grants",
				budget_row: 2,
				account: null,
				values: [obs(462_000)],
			},
		],
		breaks: [],
		corrections: [],
	};

	const knownTaxOverviewByRow = buildSyntheticKnownTaxOverviewByRow({
		taxOverview,
		unitDetails: [unitDetail],
		rows: [2],
		fiscalYear: 2026,
	});

	const acctNotice = formatSyntheticAccountLinesSupplementNotice({
		details: new Map([["produktbudget-61100", unitDetail]]),
		unitSlugs: ["produktbudget-61100"],
		rowFilter: new Set([2]),
		col,
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		knownTaxOverviewByRow,
	});
	assert.ok(acctNotice);
	const acctLines = [...acctNotice.topChanges, ...acctNotice.allChanges].map((c) => c.formattedLine);
	assert.ok(acctLines.some((line) => /übergemeindliche Aufgaben/.test(line)));
	assert.ok(
		!acctLines.some((line) => /Zuweisung Gemeinde Kreis/.test(line)),
		"original 0 EUR item with no figure in force must not appear in allChanges",
	);

	const unitNotice = formatSyntheticUnitTableSupplementNotice({
		table: unitDetail.tables[0],
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		knownTaxOverviewByRow,
	});
	assert.ok(unitNotice);
	const unitLines = [...unitNotice.topChanges, ...unitNotice.allChanges].map((c) => c.formattedLine);
	assert.ok(
		!unitLines.some((line) => /Zuweisung Gemeinde Kreis/.test(line)),
		"original 0 EUR item with no figure in force must not appear in unit table notice",
	);
});

test("AI taxes brief names the in-force column header when original and in-force columns stand side by side", async () => {
	await withSupplemented2026Build(async (outDir) => {
		const briefDe = await readFile(path.join(outDir, "haushalt-steuern.txt"), "utf8");
		const briefEn = await readFile(path.join(outDir, "en/budget-taxes.txt"), "utf8");

		// Both 2026 columns are present in the details table; the note must explicitly name
		// the in-force column header ("2026 (Plan)" / "2026 (plan)") and distinguish it from
		// the exact original-plan column ("2026 (Ursprungsplan)" / "2026 (orig. plan)").
		assert.match(briefDe, /\|2026 \(Ursprungsplan\)\|2026 \(Plan\)/);
		assert.match(briefDe, /Spalte „2026 \(Plan\)“[^\n]*gültig/i);
		assert.match(briefDe, /„2026 \(Ursprungsplan\)“/);

		assert.match(briefEn, /\|2026 \(orig\. plan\)\|2026 \(plan\)/);
		assert.match(briefEn, /column “2026 \(plan\)”[^\n]*in force/i);
		assert.match(briefEn, /“2026 \(orig\. plan\)”/);
	});
});

test("review_1 F2: topic supplement notice keeps exact printed row-total changes when preliminary report fills dropped rows", () => {
	const origSha = "orig-f2-sha";
	const suppSha = "supp-f2-sha";
	const col = { fiscalYear: 2026, role: "plan" };
	const origDoc = {
		kind: "budget_plan",
		plan_year: 2026,
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: origSha,
		pages: 600,
	};
	const suppRef = {
		number: 1,
		title: "1. Nachtragshaushalt 2026",
		official_url: "https://example.invalid/nachtrag-2026.pdf",
		sha256: suppSha,
		pages: 200,
		source_date: "2026-12-01",
	};
	const rep = (amountEur, origPage) => ({
		amount_eur: amountEur,
		document_sha256: origSha,
		page: origPage,
		supplement: 1,
		supplement_document_sha256: suppSha,
		supplement_page: 64,
	});
	const unitDetail = enrichUnitDetail({
		unit: { key: "61100", slug: "produktbudget-61100", name: "Steuern", code: "6.1.1.00" },
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [64],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 1,
						item: null,
						breakdown: null,
						total: false,
						groups: ["40"],
						label: "Steuern und ähnliche Abgaben",
						page: 64,
						amounts: [13_624_100],
						replaced: [rep(13_553_300, 582)],
					},
					{
						row: 1,
						item: "4013000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Gewerbesteuer",
						page: 64,
						amounts: [null],
						replaced: [rep(2_000_000, 584)],
					},
					{
						row: 1,
						item: "4021000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Gemeindeanteil Einkommenssteuer",
						page: 64,
						amounts: [null],
						replaced: [rep(11_553_300, 584)],
					},
					{
						row: 2,
						item: null,
						breakdown: null,
						total: false,
						groups: ["41"],
						label: "Zuwendungen und allgemeine Umlagen",
						page: 64,
						amounts: [6_573_700],
						replaced: [rep(6_285_200, 582)],
					},
					{
						row: 2,
						item: "4111000",
						breakdown: true,
						total: false,
						groups: ["41"],
						label: "Schlüsselzuweisung vom Land",
						page: 64,
						amounts: [null],
						replaced: [rep(5_905_500, 584)],
					},
					{
						row: 15,
						item: null,
						breakdown: null,
						total: false,
						groups: ["53"],
						label: "Transferaufwendungen",
						page: 64,
						amounts: [5_132_800],
						replaced: [rep(5_027_400, 582)],
					},
					{
						row: 15,
						item: "5372000",
						breakdown: true,
						total: false,
						groups: ["53"],
						label: "Kreisumlage",
						page: 64,
						amounts: [null],
						replaced: [rep(4_842_400, 584)],
					},
					{
						row: 15,
						item: "5341000",
						breakdown: true,
						total: false,
						groups: ["53"],
						label: "Gewerbesteuerumlage",
						page: 64,
						amounts: [null],
						replaced: [rep(185_000, 584)],
					},
				],
			},
		],
	});
	const obs = (amountEur) => ({
		fiscal_year: 2026,
		amount_eur: amountEur,
		kind: "plan",
		precision_eur: 1000,
		source_kind: "supplementary_budget",
		source_plan_year: 2026,
		supplement: 1,
		document_sha256: suppSha,
		page: 12,
		footnote: null,
		others: [],
	});
	const taxOverview = {
		years: [2026],
		lines: [
			{
				code: "gewerbesteuer",
				section: "revenue",
				total: false,
				label_de: "Gewerbesteuer",
				label_en: "Trade tax",
				budget_row: 1,
				account: "4013000",
				values: [obs(2_650_000)],
			},
			{
				code: "einkommensteuer",
				section: "revenue",
				total: false,
				label_de: "Gemeindeanteil an der Einkommensteuer",
				label_en: "Income tax share",
				budget_row: 1,
				account: "4021000",
				values: [obs(10_974_000)],
			},
			{
				code: "schluesselzuweisungen_land",
				section: "revenue",
				total: false,
				label_de: "Schlüsselzuweisungen (§§ 6–14 FAG)",
				label_en: "Key grants",
				budget_row: 2,
				account: "4111000",
				values: [obs(6_059_000)],
			},
			{
				code: "sonstige_finanzzuweisungen",
				section: "revenue",
				total: false,
				label_de: "Sonstige allgemeine Finanzzuweisungen",
				label_en: "Other grants",
				budget_row: 2,
				account: null,
				values: [obs(515_000)],
			},
			{
				code: "kreisumlage",
				section: "levy",
				total: false,
				label_de: "Kreisumlage",
				label_en: "District levy",
				budget_row: 15,
				account: "5372000",
				values: [obs(4_888_000)],
			},
			{
				code: "gewerbesteuerumlage",
				section: "levy",
				total: false,
				label_de: "Gewerbesteuerumlage",
				label_en: "Trade tax levy",
				budget_row: 15,
				account: "5341000",
				values: [obs(245_000)],
			},
		],
		breaks: [],
		corrections: [],
	};

	const knownTaxOverviewByRow = buildSyntheticKnownTaxOverviewByRow({
		taxOverview,
		unitDetails: [unitDetail],
		rows: [1, 2, 15],
		fiscalYear: 2026,
	});

	// Full-row topic (like `steuern`, where itemFilter matches every item in rows 1 & 2)
	const taxesNotice = formatSyntheticAccountLinesSupplementNotice({
		details: new Map([["produktbudget-61100", unitDetail]]),
		unitSlugs: ["produktbudget-61100"],
		rowFilter: new Set([1, 2]),
		itemMatchAll: true,
		col,
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		knownTaxOverviewByRow,
	});
	assert.ok(taxesNotice);
	const taxesLines = [...taxesNotice.topChanges, ...taxesNotice.allChanges].map((c) =>
		c.formattedLine.replaceAll("\u00a0", " "),
	);
	assert.ok(
		taxesLines.some((l) => /Steuern und ähnliche Abgaben: 13\.624\.100 € statt 13\.553\.300 € \(\+70\.800 €\)/.test(l)),
		`expected row-1 exact total change in topic notice, got: ${JSON.stringify(taxesLines)}`,
	);
	assert.ok(
		taxesLines.some((l) =>
			/Zuwendungen und allgemeine Umlagen: 6\.573\.700 € statt 6\.285\.200 € \(\+288\.500 €\)/.test(l),
		),
		`expected row-2 exact total change in topic notice, got: ${JSON.stringify(taxesLines)}`,
	);

	// Full-row levy topic (like `kreisumlage`, where itemFilter matches both accounts of row 15)
	const leviesNotice = formatSyntheticAccountLinesSupplementNotice({
		details: new Map([["produktbudget-61100", unitDetail]]),
		unitSlugs: ["produktbudget-61100"],
		rowFilter: new Set([15]),
		itemPatterns: ["umlage"],
		col,
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		knownTaxOverviewByRow,
	});
	assert.ok(leviesNotice);
	const leviesLines = [...leviesNotice.topChanges, ...leviesNotice.allChanges].map((c) =>
		c.formattedLine.replaceAll("\u00a0", " "),
	);
	assert.ok(
		leviesLines.some((l) => /Transferaufwendungen: 5\.132\.800 € statt 5\.027\.400 € \(\+105\.400 €\)/.test(l)),
		`expected row-15 exact total change in levies topic notice, got: ${JSON.stringify(leviesLines)}`,
	);

	// Partial-row topic (matching only 4013000 in row 1) must NOT include row 1's whole-row total.
	const singleItemNotice = formatSyntheticAccountLinesSupplementNotice({
		details: new Map([["produktbudget-61100", unitDetail]]),
		unitSlugs: ["produktbudget-61100"],
		rowFilter: new Set([1]),
		itemPatterns: ["4013000"],
		col,
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		knownTaxOverviewByRow,
	});
	assert.ok(singleItemNotice);
	const singleLines = [...singleItemNotice.topChanges, ...singleItemNotice.allChanges].map((c) => c.formattedLine);
	assert.ok(!singleLines.some((l) => /Steuern und ähnliche Abgaben/.test(l)));
});

test("review_1 L1: preliminary-report accounts use the unit's printed account name consistently", () => {
	const origSha = "orig-l1-sha";
	const suppSha = "supp-l1-sha";
	const col = { fiscalYear: 2026, role: "plan" };
	const unitNode = {
		id: "unit-611",
		kind: "unit",
		code: "6.1.1.00",
		label: "Steuern",
		unit: { key: "61100", slug: "produktbudget-61100", name: "Steuern", code: "6.1.1.00" },
		figures: [{ fiscal_year: 2026, role: "plan", income: 20_197_800, expenses: 0, result: 20_197_800 }],
	};
	const unitDetail = enrichUnitDetail({
		unit: unitNode.unit,
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [64],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 1,
						item: null,
						breakdown: null,
						total: false,
						groups: ["40"],
						label: "Steuern und ähnliche Abgaben",
						page: 64,
						amounts: [6_623_100],
						replaced: [
							{ amount_eur: 6_546_800, document_sha256: origSha, page: 582, supplement: 1, supplement_page: 64 },
						],
					},
					{
						row: 1,
						item: "4021000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Gemeindeanteil Einkommenssteuer",
						page: 64,
						amounts: [null],
						replaced: [
							{ amount_eur: 5_923_700, document_sha256: origSha, page: 584, supplement: 1, supplement_page: 64 },
						],
					},
					{
						row: 1,
						item: "4051000",
						breakdown: true,
						total: false,
						groups: ["40"],
						label: "Leistungen nach dem Familienleistungsausgleich",
						page: 64,
						amounts: [null],
						replaced: [
							{ amount_eur: 623_100, document_sha256: origSha, page: 584, supplement: 1, supplement_page: 64 },
						],
					},
					{
						row: 2,
						item: null,
						breakdown: null,
						total: false,
						groups: ["41"],
						label: "Zuwendungen und allgemeine Umlagen",
						page: 64,
						amounts: [6_573_700],
						replaced: [
							{ amount_eur: 6_285_200, document_sha256: origSha, page: 582, supplement: 1, supplement_page: 64 },
						],
					},
					{
						row: 2,
						item: "4111000",
						breakdown: true,
						total: false,
						groups: ["41"],
						label: "Schlüsselzuweisung vom Land",
						page: 64,
						amounts: [null],
						replaced: [
							{ amount_eur: 5_905_500, document_sha256: origSha, page: 584, supplement: 1, supplement_page: 64 },
						],
					},
				],
			},
		],
	});
	const obs = (amountEur) => ({
		fiscal_year: 2026,
		amount_eur: amountEur,
		kind: "plan",
		precision_eur: 1000,
		source_kind: "supplementary_budget",
		source_plan_year: 2026,
		supplement: 1,
		document_sha256: suppSha,
		page: 12,
		footnote: null,
		others: [],
	});
	const taxOverview = {
		years: [2026],
		lines: [
			{
				code: "einkommensteuer",
				section: "revenue",
				total: false,
				label_de: "Gemeindeanteil an der Einkommensteuer",
				label_en: "Income tax share",
				budget_row: 1,
				account: "4021000",
				values: [obs(6_000_000)],
			},
			{
				code: "familienleistungsausgleich",
				section: "revenue",
				total: false,
				label_de: "Zuweisungen nach § 32 FAG (Familienleistungsausgleich)",
				label_en: "Family benefit compensation",
				budget_row: 1,
				account: "4051000",
				values: [obs(623_000)],
			},
			{
				code: "schluesselzuweisungen_land",
				section: "revenue",
				total: false,
				label_de: "Schlüsselzuweisungen (§§ 6–14 FAG)",
				label_en: "Key grants",
				budget_row: 2,
				account: "4111000",
				values: [obs(6_059_000)],
			},
			{
				code: "sonstige_finanzzuweisungen",
				section: "revenue",
				total: false,
				label_de: "Sonstige allgemeine Finanzzuweisungen",
				label_en: "Other general grants",
				budget_row: 2,
				account: null,
				values: [obs(515_000)],
			},
		],
		breaks: [],
		corrections: [],
	};
	const details = new Map([["produktbudget-61100", unitDetail]]);
	const topicTree = {
		lens: "task",
		plan_year: 2026,
		nodes: [{ ...unitNode, parent: null }],
	};
	const steuernTopic = buildSyntheticTopicsList({
		topicConfigs: [
			{
				id: "steuern",
				name_de: "Steuern",
				name_en: "Taxes",
				codes: ["6.1.1"],
				measure: "income",
				items: ["4021000", "4051000", "4111000"],
				items_group_rest: true,
			},
		],
		budget: makeSingleYearBudget2026(20_197_800, 0),
		taskTreesByPlanYear: new Map([[2026, topicTree]]),
		detailsByPlanYear: new Map([[2026, details]]),
		taxOverview,
	}).topics[0];
	const topicAccounts = findTopicYear(steuernTopic, 2026)?.accounts;
	assert.ok(topicAccounts);
	assert.equal(topicAccounts.entries.find((e) => e.item === "4021000")?.label, "Gemeindeanteil Einkommenssteuer");
	assert.equal(
		topicAccounts.entries.find((e) => e.item === "4051000")?.label,
		"Leistungen nach dem Familienleistungsausgleich",
	);
	assert.equal(topicAccounts.entries.find((e) => e.item === "4111000")?.label, "Schlüsselzuweisung vom Land");
});

test("review_1 L2: multi-year and account supplement notices preserve original-plan page citations across two pages", () => {
	const origDoc = {
		kind: "budget_plan",
		plan_year: 2026,
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: "orig-l2-sha",
		pages: 600,
	};
	const suppRef = {
		number: 1,
		title: "1. Nachtragshaushalt 2026",
		official_url: "https://example.invalid/nachtrag-2026.pdf",
		sha256: "supp-l2-sha",
		pages: 200,
		source_date: "2026-12-01",
	};
	const entries = [
		{
			fiscalYear: 2026,
			planYear: 2026,
			originalDoc: origDoc,
			supplements: [suppRef],
			supplementNumber: 1,
			inForce: 6_573_700,
			original: 6_285_200,
			label: "Zuwendungen und allgemeine Umlagen",
			supplementPage: 64,
			originalPage: 582,
		},
		{
			fiscalYear: 2026,
			planYear: 2026,
			originalDoc: origDoc,
			supplements: [suppRef],
			supplementNumber: 1,
			inForce: 6_059_000,
			original: 5_905_500,
			label: "Schlüsselzuweisung vom Land",
			isTaxOverviewRounded: true,
			supplementPage: 64,
			originalPage: 584,
		},
	];
	const deNotice = buildMultiYearSupplementNotice(entries, "de");
	assert.ok(deNotice);
	const origLinkDe = deNotice.links.find((l) => l.kind === "original-doc");
	assert.ok(origLinkDe);
	assert.equal(origLinkDe.href, "https://example.invalid/plan-2026.pdf#page=582");
	assert.match(origLinkDe.compactLabel ?? "", /Plan, S\. 582, 584 \(example\.invalid\)/);
	assert.match(origLinkDe.label, /Seiten 582, 584/);

	const enNotice = buildMultiYearSupplementNotice(entries, "en");
	assert.ok(enNotice);
	const origLinkEn = enNotice.links.find((l) => l.kind === "original-doc");
	assert.ok(origLinkEn);
	assert.equal(origLinkEn.href, "https://example.invalid/plan-2026.pdf#page=582");
	assert.match(origLinkEn.compactLabel ?? "", /Plan, pp\. 582, 584 \(example\.invalid\)/);
	assert.match(origLinkEn.label, /pages 582, 584/);
});

test("review_1 L3: course summary line keeps the latest exact pre-supplement plan point beside a rounded supplement plan", () => {
	const model = prepareItemsCourseModel({
		locale: "de",
		heading: "Entwicklung über die Jahre",
		lead: "Verlauf",
		tableSummary: "Tabelle",
		tableCaption: "Verlauf",
		tableRegionLabel: "Verlauf",
		csvLabel: "CSV",
		csvFileName: "course.csv",
		years: [
			{ year: 2019, basis: "plan" },
			{ year: 2024, basis: "actual" },
			{ year: 2025, basis: "plan" },
			{ year: 2026, basis: "plan", isCurrentYear: true, precisionEur: 1000 },
		],
		series: [
			{
				id: "kreisumlage",
				itemCode: "5372000",
				label: "Kreisumlage",
				colorSlot: "slot-1",
				amountsByYear: new Map([
					[2019, 3_500_000],
					[2024, 4_200_000],
					[2025, 4_611_700],
					[2026, 4_888_000],
				]),
			},
		],
	});
	assert.equal(model.items.length, 1);
	const yearsInSummary = model.items[0].summaryEntries.map((e) => e.year);
	assert.deepEqual(
		yearsInSummary,
		[2019, 2024, 2025, 2026],
		`expected 2025 exact plan point to stay in summary line, got ${JSON.stringify(yearsInSummary)}`,
	);
});

test("review_1 L4: tax-overview AI copy names no unit number", () => {
	assert.doesNotMatch(copy.de.llms.workedTaxOverviewAddendum, /\b\d+\.\d+\.\d+\b/);
	assert.doesNotMatch(copy.en.llms.workedTaxOverviewAddendum, /\b\d+\.\d+\.\d+\b/);
});

test("review_1 M3: unit page never applies another unit's preliminary-report tax-overview amount", () => {
	const origSha = "a".repeat(64);
	const suppSha = "b".repeat(64);
	const origDoc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: origSha,
		pages: 600,
	};
	const suppRef = {
		number: 1,
		title: "1. Nachtragshaushalt 2026",
		official_url: "https://example.invalid/nachtrag-2026.pdf",
		sha256: suppSha,
		pages: 200,
		source_date: "2026-12-01",
	};
	// A school unit (produktbudget-21101) drops row-2 account 4111000 (originally 100,000 EUR).
	const schoolDetail = enrichUnitDetail({
		unit: { key: "21101", slug: "produktbudget-21101", name: "Grundschule", code: "2.1.1.01" },
		tables: [
			{
				statement: "result",
				part: 2,
				detailed: true,
				pages: [120],
				check: "exact",
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				lines: [
					{
						row: 2,
						item: null,
						breakdown: null,
						total: false,
						groups: ["41"],
						label: "Zuwendungen und allgemeine Umlagen",
						page: 120,
						amounts: [120_000],
						replaced: [
							{
								amount_eur: 100_000,
								document_sha256: origSha,
								page: 120,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 40,
							},
						],
					},
					{
						row: 2,
						item: "4111000",
						breakdown: true,
						total: false,
						groups: ["41"],
						label: "Zuweisungen vom Land",
						page: 120,
						amounts: [null],
						replaced: [
							{
								amount_eur: 100_000,
								document_sha256: origSha,
								page: 120,
								supplement: 1,
								supplement_document_sha256: suppSha,
								supplement_page: 40,
							},
						],
					},
				],
			},
		],
	});
	// Meanwhile getIncome accepted 4111000 = 3,059,000 EUR from the preliminary report ONLY for unit produktbudget-61100.
	const incomeView = {
		kinds: [
			{
				row: 2,
				tax_overview_source: {
					supplement: 1,
					page: 12,
					precision_eur: 1000,
					unit_slugs: ["produktbudget-61100"],
					known_accounts: [{ item: "4111000", amount_eur: 3_059_000 }],
				},
			},
		],
		levies: null,
	};

	const schoolNotice = formatSyntheticUnitTableSupplementNotice({
		table: schoolDetail.tables[0],
		unitSlug: "produktbudget-21101",
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		incomeView,
	});
	assert.ok(schoolNotice);
	const schoolLines = [...schoolNotice.topChanges, ...schoolNotice.allChanges].map((c) => c.formattedLine);
	const grantLine = schoolLines.find((l) => /Zuweisungen vom Land/.test(l));
	assert.ok(grantLine, `M3: expected dropped grant line in school notice, got: ${JSON.stringify(schoolLines)}`);
	assert.match(
		grantLine,
		/im Nachtrag nicht mehr einzeln ausgewiesen \(ursprünglich 100\.000\s*€\)/,
		`M3: school unit must NOT adopt 61100's 3,059,000 EUR grant (got "${grantLine}")`,
	);
	assert.doesNotMatch(grantLine, /3\.059\.000/);

	// Unit 61100 itself still resolves its own accepted account (3,059,000 EUR vs 100,000 EUR).
	const unit611Notice = formatSyntheticUnitTableSupplementNotice({
		table: schoolDetail.tables[0],
		unitSlug: "produktbudget-61100",
		planYear: 2026,
		originalDoc: origDoc,
		supplements: [suppRef],
		locale: "de",
		incomeView,
	});
	assert.ok(unit611Notice);
	const lines611 = [...unit611Notice.topChanges, ...unit611Notice.allChanges].map((c) => c.formattedLine);
	assert.ok(lines611.some((l) => /3\.059\.000/.test(l)));
});
