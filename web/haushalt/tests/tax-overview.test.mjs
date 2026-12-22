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
import { getTaxOverview } from "../src/lib/api/index.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const fixtureTaxesApiRoot = path.join(here, "fixture-taxes/api");
const popFixtureApiRoot = path.join(here, "fixture/population/api");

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
				before_year: 2019,
				kind: "accounting_basis",
				label_de: "Umstellung von Kameralistik auf Doppik (Zahlen vor 2019 aus dem kameralen Haushalt)",
				label_en: "Switch from cameral to double-entry accounting (figures before 2019 from cameral budgets)",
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
			for (const line of table.lines) {
				if (line.row === 1 && line.item === null) {
					line.amounts[colIdx] = 13_624_100;
				} else if (line.row === 15 && line.item === null) {
					line.amounts[colIdx] = 5_132_800;
				} else if ((line.row === 1 || line.row === 15) && line.item !== null) {
					const orig = line.amounts[colIdx];
					line.amounts[colIdx] = null;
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
				}
			}
		}

		await writeFile(plan2026Path, JSON.stringify(plan2026, null, "\t"), "utf8");
		await writeFile(unit611Path, JSON.stringify(unit611, null, "\t"), "utf8");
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
			/from the preliminary report of the 1st supplementary budget 2026 \(page 12\), rounded to €1,000/,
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
			/Individual levies for 2026 from the preliminary report of the 1st supplementary budget 2026 \(page 12\), rounded to €1,000/,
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
			/from the preliminary report of the 1st supplementary budget 2026 \(page 12\), rounded to €1,000/,
		);

		// 4. Data page and llms.txt advertise getTaxOverview.
		const dataDeHtml = await readFile(path.join(outDir, "daten/index.html"), "utf8");
		assert.match(dataDeHtml, /tax-overview\.json/);
		const llmsTxt = await readFile(path.join(outDir, "llms.txt"), "utf8");
		assert.match(llmsTxt, /tax-overview\.json/);
		assert.match(llmsTxt, /getTaxOverview/);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});
