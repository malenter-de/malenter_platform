// Comprehensive tests for hh-ui-cash:
// - Req 1: Cash section ("Wie viel Geld ist am Jahresende in der Kasse?") on /verlauf/ (/en/trend/) behind #schulden,
//   strictly respecting cash_check (status, comparable, basis, breaks), original_plan disconnected stretch,
//   not_comparable gives no point & table explains why, unfilled never drawn/printed as 0, negative planned balance
//   note (Kassenkredit, no forecast, no cap), start page gets no new card.
// - Req 2: Money carried over (role: carryover of getAccounts) on /{year}/investitionen/ (and unit page when present),
//   zero said nowhere, no invented sum when API carries no printed total row.
// - Req 3: Previous-year totals diff (getAccounts.checks.previous_year.matches === false) shown as one line at the
//   totals concerned on /{prior_year}/.
// - Req 4: Operating payments (rows 1-17 and row 36) on /{year}/ with one sentence explaining why result and account
//   cash differ (with both sums) and a closed <details> table (no picture).
// - Req 5: Whole budget's own tables (/{year}/einheit/gesamthaushalt/): shows annual accounts where released while
//   keeping the plan's column with its name, headed "Gesamtergebnisplan" / "Gesamtfinanzplan", linked from /{year}/
//   ("Alle Zeilen des Gesamthaushalts") and /daten/.
// - Req 6: Closing rows 23 & 24 appear with their printed names when non-zero and fold under the empty-row rule when
//   both are 0 in all columns; signed amounts never break away from their sign at 320 px on any page.
// - Req 7: Coverage test over the fixture's answers finding every released whole-budget amount and every non-zero
//   carryover amount on at least one built page, table or file, with a shrinking-only intentional-omission allowlist.
// - Req 8: /fragen/, compact briefs, /llms.txt name cash and carried-over money with the same words; glossary explains
//   Kassenbestand, Kassenkredit and Übertragene Ermächtigungen in one sentence each.
// - Small fix: zero_table closed fold line says what is shown instead of "(0 €)" / "(€0)".

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { glossaryTermIds } from "../src/i18n/routes.ts";
import {
	extractUnitCarryoverLine,
	prepareAccountsStatementTables,
	prepareCarryoverModel,
	prepareOperatingPaymentsModel,
} from "../src/lib/accounts-cash-flows.ts";
import { prepareCashHistoryModel } from "../src/lib/cash.ts";
import { formatResultSequence } from "../src/lib/compare.ts";
import { buildFoldableCorrectionDisclosure } from "../src/lib/corrections.ts";
import { formatEuroExact, formatEuroPlain, formatEuroShort, formatSignedChange } from "../src/lib/format.ts";
import { buildYearsHeroLead } from "../src/lib/years-overview.ts";
import { loadAxeCoreSource } from "./helpers/axe.mjs";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const popApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const statsApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");

const WJ = "\u2060";

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function escapeRe(str) {
	return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Strip tags, scripts, styles, and attributes (including data: URIs) to leave visible text only. */
function visibleText(html) {
	return html
		.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, " ")
		.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, " ")
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&nbsp;", " ")
		.replaceAll("&amp;", "&")
		.replaceAll("&lt;", "<")
		.replaceAll("&gt;", ">")
		.replaceAll("&quot;", '"')
		.replaceAll("&#39;", "'")
		.replace(/\s+/g, " ")
		.trim();
}

/** Whole-number boundary check on visible text (DE grouped euro or signed value). */
function hasExactAmount(text, val) {
	const plain = formatEuroPlain(val, "de");
	return new RegExp(`(?<!\\d)${escapeRe(plain)}(?!\\d)`).test(text);
}

function decodeCsvDataUri(href) {
	const prefix = "data:text/csv;charset=utf-8,";
	assert.ok(href.startsWith(prefix), `expected CSV data URI, got: ${href.slice(0, 40)}`);
	return decodeURIComponent(href.slice(prefix.length)).replace(/^\uFEFF/, "");
}

test("hh-ui-cash unit: glossary terms, zero_table fold wording without (0 €), and sign-amount word joiner", () => {
	// Req 8: glossary explains Kassenbestand, Kassenkredit, Übertragene Ermächtigungen in one sentence each.
	for (const id of ["kassenbestand", "kassenkredit", "uebertragene-ermaechtigungen"]) {
		assert.ok(glossaryTermIds.includes(id), `glossaryTermIds must include "${id}"`);
		for (const [locale, cat] of [
			["de", de],
			["en", en],
		]) {
			const entry = cat.pages.glossary.terms.find((t) => t.id === id);
			assert.ok(entry, `${locale}: glossary must define "${id}"`);
			assert.ok(entry.short.trim().length > 10, `${locale} ${id}: non-empty definition`);
			// L2: both `short` AND `definition` (rendered on /glossar/) must be ONE sentence each.
			for (const [field, text] of [
				["short", entry.short],
				["definition", entry.definition],
			]) {
				const sentences = text
					.trim()
					.split(/(?<=[.!?])\s+/)
					.filter(Boolean);
				assert.equal(sentences.length, 1, `${locale} ${id}.${field}: glossary entry must be one sentence ("${text}")`);
			}
		}
	}

	// Small fix: zero_table closed fold line must NOT print "(0 €)" or "(€0)" like a delta.
	const doc = {
		plan_year: 2025,
		kind: "budget_plan",
		title: "Haushaltsplan 2025",
		official_url: "https://example.invalid/plan-2025.pdf",
		sha256: "a".repeat(64),
		pages: 580,
		fetched_at: "2026-12-25T10:00:00Z",
		tables: 138,
		held_back: 0,
	};
	const z1 = {
		kind: "zero_table",
		unit: { slug: "bg-3103", level: "Budgetgruppe", key: "3103", name: "Brandschutz", is_whole_budget: false },
		statement: "result",
		part: 1,
		page: 179,
		printed_unit: null,
		row: null,
		item: null,
		label: null,
		column: null,
		fiscal_year: null,
		column_kind: null,
		figure_kind: null,
		printed_eur: null,
		corrected_eur: null,
		note: "Als 0 € gezeigt.",
		note_en: "Shown as €0.",
		group_id: "g-zero",
		printed_pages: [179],
		evidence_pages: [77],
		printed_source: "overall",
		printed_totals: [],
	};
	const z2 = { ...z1, statement: "financial", page: 210 };
	for (const [locale, expectedRe, forbiddenRe] of [
		["de", /als 0\s*€ gezeigt/i, /\(0\s*€\)/],
		["en", /shown as €0/i, /\(€0\)/],
	]) {
		for (const corrs of [[z1], [z1, z2]]) {
			const disc = buildFoldableCorrectionDisclosure({
				entries: [{ doc, corrections: corrs, year: 2025 }],
				locale,
			});
			assert.ok(disc, `${locale}: expected disclosure`);
			assert.doesNotMatch(
				disc.summary,
				forbiddenRe,
				`${locale}: summary must not use ambiguous (0 €)/(€0): "${disc.summary}"`,
			);
			assert.match(disc.summary, expectedRe, `${locale}: summary must say what is shown instead: "${disc.summary}"`);
		}
	}

	// Req 6 (small): English negative/signed currency amounts bind their sign to € with Word Joiner (U+2060).
	assert.ok(
		formatEuroShort(-4_600_000, "en").includes(`\u2212${WJ}€4.6`),
		`formatEuroShort must bind minus to €: ${JSON.stringify(formatEuroShort(-4_600_000, "en"))}`,
	);
	assert.ok(
		formatEuroExact(-1_250, "en").includes(`\u2212${WJ}€1,250`),
		`formatEuroExact must bind minus to €: ${JSON.stringify(formatEuroExact(-1_250, "en"))}`,
	);
	assert.ok(
		formatSignedChange(500_000, "en").includes(`+${WJ}€500`),
		`formatSignedChange must bind plus to €: ${JSON.stringify(formatSignedChange(500_000, "en"))}`,
	);
	const seqEn = formatResultSequence([-2_700_000, -4_600_000], "en");
	assert.ok(seqEn.includes(`\u2212${WJ}€4.6`), `formatResultSequence must bind minus to €: ${JSON.stringify(seqEn)}`);
});

test("review_1 H1 (unit): rows 46 and 47 copy names non-budgetary outflows and inflows, never third-party funds", () => {
	assert.doesNotMatch(de.cash.colRow46, /fremde Mittel/i, `H1 DE colRow46: "${de.cash.colRow46}"`);
	assert.doesNotMatch(de.cash.colRow47, /fremde Mittel/i, `H1 DE colRow47: "${de.cash.colRow47}"`);
	assert.match(de.cash.colRow46, /Auszahlungen/i, `H1 DE colRow46 must name Auszahlungen: "${de.cash.colRow46}"`);
	assert.match(de.cash.colRow47, /Einzahlungen/i, `H1 DE colRow47 must name Einzahlungen: "${de.cash.colRow47}"`);
	assert.doesNotMatch(en.cash.colRow46, /third-party funds/i, `H1 EN colRow46: "${en.cash.colRow46}"`);
	assert.doesNotMatch(en.cash.colRow47, /third-party funds/i, `H1 EN colRow47: "${en.cash.colRow47}"`);
	assert.match(en.cash.colRow46, /outflows/i, `H1 EN colRow46 must name outflows: "${en.cash.colRow46}"`);
	assert.match(en.cash.colRow47, /inflows/i, `H1 EN colRow47 must name inflows: "${en.cash.colRow47}"`);
});

test("review_1 H2 (unit): prepareAccountsStatementTables emits no fabricated check verdict", async () => {
	const acc2024 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2024.json"), "utf8"),
	);
	const budgetJson = JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const acc2024Summary = budgetJson.years.find((y) => y.fiscal_year === 2024)?.accounts ?? null;

	const accTables = prepareAccountsStatementTables(acc2024, "de", acc2024Summary);
	assert.ok(accTables.length === 2, "H2: expected result and financial tables for accounts 2024");
	for (const tbl of accTables) {
		assert.equal(tbl.checkKind, null, `H2: ${tbl.id} must have checkKind=null, got ${tbl.checkKind}`);
		assert.equal(tbl.checkVerdict, null, `H2: ${tbl.id} must have checkVerdict=null, got ${tbl.checkVerdict}`);
	}
});

test("review_1 M1 (unit): prepareCarryoverModel lists financial and result carryovers without doubling", async () => {
	const acc2024 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2024.json"), "utf8"),
	);
	const co2024 = prepareCarryoverModel(acc2024, "de");
	assert.ok(co2024, "M1: expected carryover model for accounts 2024");
	const amounts = co2024.entries.map((e) => e.amountEur).sort((a, b) => a - b);
	assert.deepEqual(
		amounts,
		[12_000, 85_000],
		`M1: must list 12,000 and 85,000 once each, got ${JSON.stringify(amounts)}`,
	);
	const csvLines = decodeCsvDataUri(co2024.csvHref).trim().split(/\r?\n/).slice(1);
	const csvSum = csvLines.reduce((sum, line) => sum + Number(line.split(",").at(-1)), 0);
	assert.equal(csvSum, 97_000, `M1: CSV amounts must sum to 97,000 (not doubled 170,000), got ${csvSum}`);
});

test("review_1 M2 (unit): prepareCashHistoryModel never invents breaks when API reports none", async () => {
	const acc2024 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2024.json"), "utf8"),
	);
	const acc2025 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2025.json"), "utf8"),
	);
	const budgetJson = JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const accA = structuredClone(acc2024);
	const accB = structuredClone(acc2025);
	accA.cash_check = {
		status: "ok",
		rolls_forward: true,
		opening_unpopulated: false,
		columns: [
			{
				column: 3,
				fiscal_year: 2024,
				role: "actual",
				opening_eur: 1_000_000,
				closing_eur: 1_500_000,
				comparable: true,
				basis: "in_force",
				rolls_forward_from_prev: null,
			},
		],
		breaks: [],
	};
	accB.cash_check = {
		status: "ok",
		rolls_forward: true,
		opening_unpopulated: false,
		columns: [
			{
				column: 3,
				fiscal_year: 2025,
				role: "actual",
				opening_eur: 1_900_000, // differs from 1_500_000, but API reported NO break
				closing_eur: 2_100_000,
				comparable: true,
				basis: "in_force",
				rolls_forward_from_prev: null,
			},
		],
		breaks: [],
	};
	const m2Model = prepareCashHistoryModel(
		{
			budget: budgetJson,
			accountsByYear: new Map([
				[2024, accA],
				[2025, accB],
			]),
			plansByYear: new Map(),
			wholeBudgetUnitsByPlanYear: new Map(),
		},
		"de",
	);
	assert.ok(m2Model, "M2: expected cash model");
	assert.deepEqual(m2Model.chart.breakYears, [], "M2: portal must not invent breakYears when API reports no break");
	assert.equal(
		m2Model.chart.series[0]?.points.some((p) => p.breakBefore),
		false,
		"M2: portal must not set breakBefore when API reports no break",
	);
});

test("review_1 M3 (unit): prepareCashHistoryModel independently enforces not_comparable, comparable:false and unfilled filters", async () => {
	const acc2024 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2024.json"), "utf8"),
	);
	const budgetJson = JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const plan2026Json = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	// M3a: newest plan itself is not_comparable -> zero plan points, documented in nonComparableNotes.
	const ncPlan = structuredClone(plan2026Json);
	ncPlan.cash_check = {
		status: "not_comparable",
		rolls_forward: false,
		opening_unpopulated: true,
		columns: [
			{
				column: 3,
				fiscal_year: 2026,
				role: "plan",
				opening_eur: 0,
				closing_eur: 999_000,
				comparable: false,
				basis: "unpopulated",
				rolls_forward_from_prev: false,
			},
		],
		breaks: [],
	};
	const m3aModel = prepareCashHistoryModel(
		{
			budget: budgetJson,
			accountsByYear: new Map(),
			plansByYear: new Map([[2026, ncPlan]]),
			wholeBudgetUnitsByPlanYear: new Map(),
		},
		"de",
	);
	assert.ok(m3aModel, "M3a: not_comparable newest plan still yields table note");
	assert.equal(m3aModel.chart.series.length, 0, "M3a: not_comparable newest plan must plot 0 points");
	assert.equal(m3aModel.rows.length, 0, "M3a: not_comparable newest plan must emit 0 table rows");
	assert.equal(m3aModel.nonComparableNotes.length, 1, "M3a: must explain why newest plan was omitted");

	// M3b: ok plan with one column marked comparable: false -> that column excluded.
	const partialCompPlan = structuredClone(plan2026Json);
	partialCompPlan.cash_check = {
		status: "ok",
		rolls_forward: true,
		opening_unpopulated: false,
		columns: [
			{
				column: 3,
				fiscal_year: 2026,
				role: "plan",
				opening_eur: 1_000_000,
				closing_eur: 1_200_000,
				comparable: true,
				basis: "in_force",
				rolls_forward_from_prev: null,
			},
			{
				column: 4,
				fiscal_year: 2027,
				role: "planning",
				opening_eur: 0,
				closing_eur: -888_000,
				comparable: false,
				basis: "unpopulated",
				rolls_forward_from_prev: false,
			},
		],
		breaks: [],
	};
	const m3bModel = prepareCashHistoryModel(
		{
			budget: budgetJson,
			accountsByYear: new Map(),
			plansByYear: new Map([[2026, partialCompPlan]]),
			wholeBudgetUnitsByPlanYear: new Map(),
		},
		"de",
	);
	assert.deepEqual(
		m3bModel?.rows.map((r) => r.year),
		[2026],
		"M3b: comparable:false column 2027 must be excluded",
	);

	// M3c: accounts column marked unfilled:true with closing_eur:0 -> must never be drawn or printed as 0.
	const unfilledAcc = structuredClone(acc2024);
	unfilledAcc.cash_check.columns = [
		{
			column: 1,
			fiscal_year: 2023,
			role: "actual",
			opening_eur: 0,
			closing_eur: 0,
			comparable: true,
			basis: "in_force",
			rolls_forward_from_prev: null,
		},
		...unfilledAcc.cash_check.columns.filter((c) => c.column !== 1),
	];
	const m3cModel = prepareCashHistoryModel(
		{
			budget: budgetJson,
			accountsByYear: new Map([[2024, unfilledAcc]]),
			plansByYear: new Map(),
			wholeBudgetUnitsByPlanYear: new Map(),
		},
		"de",
	);
	assert.deepEqual(
		m3cModel?.rows.map((r) => r.year),
		[2024],
		"M3c: unfilled column 1 (2023) must never be drawn or printed as 0",
	);
});

test("review_1 L1 (unit): buildYearsHeroLead omits cash balance when hasCash is false", () => {
	for (const [locale, forbiddenRe, requiredRe] of [
		["de", /Kassenbestand/i, /Kassenbestand/i],
		["en", /cash balance/i, /cash balance/i],
	]) {
		const withoutCash = buildYearsHeroLead(
			{ hasDebt: false, hasCash: false, hasTaxes: false, hasTaxRates: false, hasDistrictState: false, hasTasks: true },
			locale,
		);
		assert.doesNotMatch(
			withoutCash,
			forbiddenRe,
			`L1 (${locale}): must not announce cash when absent: "${withoutCash}"`,
		);
		const withCash = buildYearsHeroLead(
			{ hasDebt: false, hasCash: true, hasTaxes: false, hasTaxRates: false, hasDistrictState: false, hasTasks: true },
			locale,
		);
		assert.match(withCash, requiredRe, `L1 (${locale}): must announce cash when present: "${withCash}"`);
	}
});

test("review_1 L2 (unit): prepareOperatingPaymentsModel summary rows carry row=null instead of hardcoded row numbers", async () => {
	const acc2024 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2024.json"), "utf8"),
	);
	const budgetJson = JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const acc2024Summary = budgetJson.years.find((y) => y.fiscal_year === 2024)?.accounts ?? null;

	const opModel = prepareOperatingPaymentsModel({
		fiscalYear: 2024,
		accounts: acc2024,
		accountsFinancialSummary: acc2024Summary?.financial ?? null,
		wholeBudgetUnit: null,
		col: { fiscalYear: 2024, role: "actual" },
		resultEur: acc2024Summary?.totals.result ?? null,
		isAccounts: true,
		locale: "de",
	});
	assert.ok(opModel, "L2: expected operating payments model");
	const summaryRows = opModel.rows.filter((r) => r.isTotal);
	assert.ok(summaryRows.length >= 4, "L2: expected summary rows from AccountsSummary.financial");
	for (const sr of summaryRows) {
		assert.equal(sr.row, null, `L2: summary row "${sr.label}" must have row=null, got ${sr.row}`);
	}
});

test("decisions_2 R1/L1/R2/R3 (unit): carryover groups investments, operating result and operating financial mirror; whole-budget line is short with count and link", async () => {
	const gh = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2026/units/gesamthaushalt.json"), "utf8"),
	);
	const acc2025 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2025.json"), "utf8"),
	);
	const acc2024 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2024.json"), "utf8"),
	);

	// R2: 2025 carries 62,000 (investing), 12,500 + 6,000 (operating result items), and 18,500 (financial operating mirror).
	const m25De = prepareCarryoverModel(acc2025, "de");
	assert.ok(m25De, "R2: expected 2025 carryover model");
	assert.equal(
		m25De.authorisationCount,
		3,
		`R2: 2025 deduplicated count must be 3 (1 inv + 2 op), got ${m25De.authorisationCount}`,
	);
	assert.equal(m25De.investingEntries.length, 1, "R2: 1 investment carryover entry in 2025");
	assert.equal(m25De.operatingResultEntries.length, 2, "R2: 2 result-statement operating entries in 2025");
	assert.equal(m25De.operatingFinancialEntries.length, 1, "R2: 1 financial-statement operating mirror entry in 2025");
	assert.match(
		m25De.detailsSummary,
		/\(3\)/,
		`R2: closed summary must count 3 authorisations, got "${m25De.detailsSummary}"`,
	);
	assert.match(
		m25De.heading,
		/Was aus 2025 noch ausgegeben werden darf/,
		`R3: plain heading required, got "${m25De.heading}"`,
	);
	const csv25 = decodeCsvDataUri(m25De.csvHref);
	assert.match(csv25.split("\r\n")[0], /Gruppe/i, "R2: CSV must include a group column");
	assert.equal(csv25.trim().split("\r\n").length, 5, "R2: CSV must keep header + all 4 rows (incl. mirror)");

	// R1 + L1: whole-budget carryover line is short, names deduplicated count (3 for 2025, 2 for 2024), links to investments page,
	// and stays short even with 26 items.
	const line25 = extractUnitCarryoverLine(gh, 2025, "de", acc2025);
	assert.ok(line25 && typeof line25 === "object", "R1: expected structured carryover line object");
	assert.match(line25.text, /\b3\b/, `R1: 2025 line must state deduplicated count 3: "${line25.text}"`);
	assert.equal(
		line25.linkHref,
		"/2025/investitionen/#uebertraege",
		"R1: must link to /2025/investitionen/#uebertraege",
	);

	const line24 = extractUnitCarryoverLine(gh, 2024, "de", acc2024);
	assert.ok(line24 && typeof line24 === "object", "R1: expected 2024 carryover line");
	assert.match(line24.text, /\b2\b/, `R1: 2024 line must state count 2: "${line24.text}"`);

	// Real-scale check (probe case C): 26 item-level carryovers must stay ONE short line (< 160 chars).
	const big = structuredClone(acc2025);
	const invRow = big.financial.find((r) => r.items.length > 0);
	invRow.items = Array.from({ length: 26 }, (_, i) => ({
		...invRow.items[0],
		item: String(7851000 + i),
		amounts: [null, null, null, 1000 + i],
	}));
	const bigLine = extractUnitCarryoverLine(gh, 2025, "de", big);
	assert.ok(bigLine && typeof bigLine === "object", "R1: big carryover line must exist");
	assert.ok(
		bigLine.text.length < 160,
		`R1/L1: whole-budget carryover line with 26 items must stay short (< 160 chars), got ${bigLine.text.length}: "${bigLine.text}"`,
	);
});

test("decisions_2 M1, R4 & L3 (unit): document-scoped cash breaks, last planned year in answer, and plain non-API copy", async () => {
	const budget = JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const acc2024 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2024.json"), "utf8"),
	);
	const acc2025 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2025.json"), "utf8"),
	);
	const plan2026 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);

	// M1: NO break divider/note between accounts 2025 and plan 2026; ONLY 1 break (2026 -> 2027) naming both documents.
	const todayDe = prepareCashHistoryModel(
		{
			budget,
			accountsByYear: new Map([
				[2024, acc2024],
				[2025, acc2025],
			]),
			plansByYear: new Map([[2026, plan2026]]),
			wholeBudgetUnitsByPlanYear: new Map(),
		},
		"de",
	);
	assert.ok(todayDe, "M1: expected cash model");
	assert.deepEqual(
		todayDe.breaks.map((b) => [b.fromYear, b.toYear]),
		[[2026, 2027]],
		`M1: must have ONLY the 2026->2027 break (none between accounts 2025 and plan 2026), got ${JSON.stringify(todayDe.breaks)}`,
	);
	assert.match(
		todayDe.breaks[0].text,
		/Der Plan mit Nachtrag endet 2026 mit .*der ursprüngliche Plan beginnt 2027 mit .*Die Jahre ab 2027 hat der Nachtrag nicht neu gerechnet\./,
		`M1: break note must name both documents cleanly: "${todayDe.breaks[0].text}"`,
	);
	assert.equal(
		todayDe.rows.find((r) => r.year === 2026)?.note,
		null,
		"M1: 2026 plan row must carry no break note from the hidden 2025 plan column",
	);

	// R4: cash answer sentence must follow up with the last comparable planned year (2027 original plan -350 Tsd. €).
	assert.match(
		todayDe.answerSentence,
		/Nach dem ursprünglichen Plan 2026 wären es Ende 2027 \u2212\u2060?350\s*Tsd\.\s*€\./,
		`R4 (DE): cash answer must name last planned year 2027 (−350 Tsd. €): "${todayDe.answerSentence}"`,
	);
	const todayEn = prepareCashHistoryModel(
		{
			budget,
			accountsByYear: new Map([
				[2024, acc2024],
				[2025, acc2025],
			]),
			plansByYear: new Map([[2026, plan2026]]),
			wholeBudgetUnitsByPlanYear: new Map(),
		},
		"en",
	);
	assert.match(
		todayEn?.answerSentence ?? "",
		/original 2026 plan.*\u2212\u2060?€350\s+thousand.*2027/i,
		`R4 (EN): cash answer must name last planned year 2027: "${todayEn?.answerSentence}"`,
	);

	// M1 probe case A: JA 2026 released beside Plan 2026 -> JA 2026 row has NO plan note, NO divider between 2025 and 2026.
	const acc2026 = structuredClone(acc2025);
	acc2026.fiscal_year = 2026;
	acc2026.document.sha256 = "f".repeat(64);
	acc2026.cash_check = {
		status: "ok",
		rolls_forward: true,
		opening_unpopulated: false,
		breaks: [],
		columns: [
			{
				column: 3,
				fiscal_year: 2026,
				role: "actual",
				opening_eur: 2_200_000,
				closing_eur: 2_400_000,
				comparable: true,
				basis: "in_force",
				rolls_forward_from_prev: null,
			},
		],
	};
	const probeA = prepareCashHistoryModel(
		{
			budget,
			accountsByYear: new Map([
				[2025, acc2025],
				[2026, acc2026],
			]),
			plansByYear: new Map([[2026, plan2026]]),
			wholeBudgetUnitsByPlanYear: new Map(),
		},
		"de",
	);
	assert.equal(
		probeA?.rows.find((r) => r.year === 2026)?.note,
		null,
		"M1 probe A: accounts 2026 row must never inherit Plan 2026's break note",
	);
	assert.equal(
		probeA?.breaks.some((b) => b.toYear === 2026),
		false,
		"M1 probe A: no divider may split or cross accounts 2025->2026",
	);

	// L3: resident-facing cash notes must not mention "API" or "laut Prüfung".
	for (const [locale, cat] of [
		["de", de],
		["en", en],
	]) {
		for (const key of ["noteAccountsDetailMissing", "noteNonComparableGeneric"]) {
			assert.doesNotMatch(
				cat.cash[key],
				/\bAPI\b|laut Prüfung/i,
				`L3 (${locale}): cash.${key} must use plain resident words, got "${cat.cash[key]}"`,
			);
		}
	}
});

test("third run H1 & H2 (unit): the note blames no document, and a break inside annual accounts is shown", async () => {
	for (const [cat, wrong] of [
		[de, /bleiben dort leer/],
		[en, /stay blank there/],
	]) {
		assert.doesNotMatch(cat.cash.noteAccountsDetailMissing, wrong);
		assert.match(cat.cash.noteAccountsDetailMissing, /44, 46 (und|and) 47/);
	}
	const read = async (p) => JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget", p), "utf8"));
	const [budget, a24, a25] = await Promise.all(
		["999990000000.json", "999990000000/accounts/2024.json", "999990000000/accounts/2025.json"].map(read),
	);
	const col = (column, fiscal_year, opening_eur, closing_eur) => ({
		column,
		fiscal_year,
		role: "actual",
		opening_eur,
		closing_eur,
		comparable: true,
		basis: "in_force",
		rolls_forward_from_prev: null,
	});
	// The 2025 accounts open the year 300,000 above what they print as the close of 2024.
	a25.cash_check = {
		status: "ok",
		rolls_forward: false,
		opening_unpopulated: false,
		columns: [col(1, 2024, 1_800_000, 2_200_000), col(3, 2025, 2_500_000, 2_200_000)],
		breaks: [
			{
				from_year: 2024,
				to_year: 2025,
				prev_closing_eur: 2_200_000,
				next_opening_eur: 2_500_000,
				diff_eur: 300_000,
				kind: "roll_forward_mismatch",
			},
		],
	};
	const model = prepareCashHistoryModel(
		{
			budget,
			accountsByYear: new Map([
				[2024, a24],
				[2025, a25],
			]),
			plansByYear: new Map(),
			wholeBudgetUnitsByPlanYear: new Map(),
		},
		"de",
	);
	assert.equal(model.breaks.length, 1);
	assert.match(model.breaks[0].text, /Jahresabschluss 2025.*2\.200\.000.*2\.500\.000/);
	const point = model.chart.series.flatMap((s) => s.points).find((p) => p.year === 2025);
	assert.equal(point.breakBefore, true, "no line may join 2024 and 2025 across the break");
});

test("third run L1, L2 & L3 (unit): loans have a group of their own, CSV headings are words, 35a keeps its letter", async () => {
	const a25 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2025.json"), "utf8"),
	);
	const loan = a25.financial.find((r) => r.block === "financing");
	loan.amounts[a25.columns.findIndex((c) => c.role === "carryover")] = 1_234_567;
	loan.items = [];
	const at = a25.financial.indexOf(loan);
	for (const [i, subrow] of ["35a", "35b", "35c"].entries()) {
		a25.financial.splice(at + i, 0, {
			...loan,
			row: 35,
			subrow,
			block: "third_party_funds",
			label: `Fremde Finanzmittel ${subrow}`,
			amounts: a25.columns.map((c) => (c.role === "actual" ? 100 + i : null)),
		});
	}
	for (const [locale, group, heading] of [
		["de", "Kredite", `${de.accountsActualRole} 2025 (EUR)`],
		["en", "Loans", `${en.accountsActualRole} 2025 (EUR)`],
	]) {
		const m = prepareCarryoverModel(a25, locale);
		assert.equal(m.financingEntries.length, 1);
		assert.equal(m.financingEntries[0].groupLabel, group);
		assert.ok(!m.investingEntries.some((e) => e.amountEur === 1_234_567));

		const financial = prepareAccountsStatementTables(a25, locale).find((t) => t.statement === "financial");
		assert.deepEqual(
			financial.rows.filter((r) => r.row === 35).map((r) => r.rowText),
			["35a", "35b", "35c"],
		);
		const csv = decodeCsvDataUri(financial.csvHref);
		const head = csv.split("\r\n")[0];
		assert.doesNotMatch(head, /updated_plan|carryover|\bactual \(|\u00AD/);
		assert.ok(head.includes(heading), head);
		assert.match(csv, /\r\n35b,/);
	}
});

test("review_2 H3 (unit): operating payments sentence distinguishes accounts, provisional result and plan, and never says equal sums differ", async () => {
	const gh = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2026/units/gesamthaushalt.json"), "utf8"),
	);
	const acc2024 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2024.json"), "utf8"),
	);
	const budgetJson = JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const acc2024Summary = budgetJson.years.find((y) => y.fiscal_year === 2024)?.accounts ?? null;

	// Provisional result column (role: "actual", isAccounts: false) must NEVER say "geplant" / "planned".
	for (const [locale, forbiddenRe, requiredRe] of [
		["de", /\bgeplant/i, /vorläufig/i],
		["en", /\bplanned\b/i, /provisional/i],
	]) {
		const mProv = prepareOperatingPaymentsModel({
			accounts: null,
			wholeBudgetUnit: gh,
			col: { fiscalYear: 2024, role: "actual" },
			fiscalYear: 2024,
			resultEur: 400_000,
			isAccounts: false,
			locale,
		});
		assert.ok(mProv, `H3 (${locale}): expected provisional model`);
		assert.doesNotMatch(
			mProv.sentence,
			forbiddenRe,
			`H3 (${locale}): provisional must not say planned: ${mProv.sentence}`,
		);
		assert.match(
			mProv.sentence,
			requiredRe,
			`H3 (${locale}): provisional must name provisional result: ${mProv.sentence}`,
		);

		// Equal sums (resultEur === operatingBalanceEur) must NEVER say "weicht ... ab" / "differs from".
		const mProvEq = prepareOperatingPaymentsModel({
			accounts: null,
			wholeBudgetUnit: gh,
			col: { fiscalYear: 2024, role: "actual" },
			fiscalYear: 2024,
			resultEur: mProv.operatingBalanceEur,
			isAccounts: false,
			locale,
		});
		assert.ok(mProvEq, `H3 (${locale}): expected provisional equal-sums model`);
		assert.doesNotMatch(
			mProvEq.sentence,
			forbiddenRe,
			`H3 (${locale}): equal provisional must not say planned: ${mProvEq.sentence}`,
		);
		assert.doesNotMatch(
			mProvEq.sentence,
			/weicht|differs/i,
			`H3 (${locale}): equal provisional sums must never say differs: ${mProvEq.sentence}`,
		);

		const mAccEq = prepareOperatingPaymentsModel({
			accounts: acc2024,
			accountsFinancialSummary: acc2024Summary?.financial ?? null,
			wholeBudgetUnit: null,
			col: { fiscalYear: 2024, role: "actual" },
			fiscalYear: 2024,
			resultEur: acc2024Summary?.financial?.operating ?? 0,
			isAccounts: true,
			locale,
		});
		assert.ok(mAccEq, `H3 (${locale}): expected accounts equal-sums model`);
		assert.doesNotMatch(
			mAccEq.sentence,
			/weicht|differs/i,
			`H3 (${locale}): equal accounts sums must never say differs: ${mAccEq.sentence}`,
		);

		const mPlanEq = prepareOperatingPaymentsModel({
			accounts: null,
			wholeBudgetUnit: gh,
			col: { fiscalYear: 2026, role: "plan" },
			fiscalYear: 2026,
			resultEur: 900_000,
			isAccounts: false,
			locale,
		});
		assert.ok(mPlanEq, `H3 (${locale}): expected plan model`);
		const mPlanEqExact = prepareOperatingPaymentsModel({
			accounts: null,
			wholeBudgetUnit: gh,
			col: { fiscalYear: 2026, role: "plan" },
			fiscalYear: 2026,
			resultEur: mPlanEq.operatingBalanceEur,
			isAccounts: false,
			locale,
		});
		assert.doesNotMatch(
			mPlanEqExact?.sentence ?? "",
			/weicht|differs/i,
			`H3 (${locale}): equal plan sums must never say differs: ${mPlanEqExact?.sentence}`,
		);
	}
});

test("review_2 M1 (unit): provisional result column in cash series is labelled vorläufiges Ergebnis / provisional result as its own series", async () => {
	const plan2026 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const actualYears = plan2026.cash_check.columns
		.filter((c) => c.role === "actual" && c.comparable)
		.map((c) => c.fiscal_year);
	assert.ok(actualYears.length > 0, "M1 setup: fixture plan 2026 must have a comparable actual column");

	for (const [locale, expectedRe] of [
		["de", /vorläufiges Ergebnis/i],
		["en", /provisional result/i],
	]) {
		const m = prepareCashHistoryModel(
			{
				budget: {},
				accountsByYear: new Map(),
				plansByYear: new Map([[2026, plan2026]]),
				wholeBudgetUnitsByPlanYear: new Map(),
			},
			locale,
		);
		assert.ok(m, `M1 (${locale}): expected cash model`);
		const row = m.rows.find((r) => r.year === actualYears[0]);
		assert.ok(row, `M1 (${locale}): expected row for ${actualYears[0]}`);
		assert.equal(
			row.seriesKind,
			"provisional",
			`M1 (${locale}): ${actualYears[0]} must have seriesKind="provisional", got "${row.seriesKind}" ("${row.statusLabel}")`,
		);
		assert.match(
			row.statusLabel,
			expectedRe,
			`M1 (${locale}): statusLabel must name provisional result: "${row.statusLabel}"`,
		);
		const provSeries = m.chart.series.find((s) => s.id === "provisional");
		assert.ok(
			provSeries?.points.some((p) => p.year === actualYears[0]),
			`M1 (${locale}): provisional column must sit in its own chart series`,
		);
	}
});

test("hh-ui-cash built (Reqs 1–8 + coverage + Chromium 320/375/1280): end-to-end verification on extended fixture-accounts", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-hh-ui-cash-"));

	try {
		const buildRes = buildSiteToOutDir(accountsApiRoot, distDir, {
			BEVOELKERUNG_API_DIR: popApiRoot,
			FINANZSTATISTIK_API_DIR: statsApiRoot,
		});
		assert.equal(buildRes.status, 0, `build failed:\n${buildRes.stderr}\n${buildRes.stdout}`);

		// ---- Req 1: Cash section on /verlauf/ and /en/trend/ behind #schulden; no new card on / ----
		for (const [_locale, trendPath, homePath, expectedHeading, expectedOrigPhrase] of [
			["de", "/verlauf/", "/", "Wie viel Geld ist am Jahresende in der Kasse?", "beruht auf dem ursprünglichen Plan"],
			["en", "/en/trend/", "/en/", "How much cash is in the account at year-end?", "based on the original plan"],
		]) {
			const html = await readFile(routeToDistFile(distDir, trendPath), "utf8");
			const debtIdx = html.indexOf('id="schulden"');
			const cashIdx = html.indexOf('id="kasse"');
			const taxIdx = html.indexOf('id="steuern"');
			assert.ok(debtIdx > 0 && cashIdx > debtIdx, `${trendPath}: #kasse must appear behind #schulden`);
			assert.ok(taxIdx > cashIdx, `${trendPath}: #kasse must appear before #steuern`);
			const cashSec = html.slice(cashIdx, taxIdx);
			assert.ok(cashSec.includes(expectedHeading), `${trendPath}: missing cash heading "${expectedHeading}"`);
			assert.match(cashSec, /data-question-sentence="cash"/, `${trendPath}: missing cash answer sentence`);
			assert.match(cashSec, /<svg\b[^>]*data-cash-chart/, `${trendPath}: missing cash SVG picture`);
			assert.match(cashSec, /data-section-source="cash"/, `${trendPath}: missing cash source line`);
			assert.match(cashSec, /<details\b[^>]*data-years-cash-table/, `${trendPath}: missing foldable cash table`);
			// original_plan 2027 must be a separate stretch, not joined to 2026!
			assert.ok(cashSec.includes(expectedOrigPhrase), `${trendPath}: must label original_plan stretch`);
			assert.match(cashSec, /data-cash-series="original_plan"/, `${trendPath}: missing separate original_plan series`);
			// Negative planned balance (-350,000 in 2027) must trigger the Kassenkredit / cash loan note, not "debt".
			assert.match(cashSec, /data-cash-negative-note/, `${trendPath}: missing negative planned balance note`);
			assert.match(
				cashSec,
				/Kassenkredit|cash loan/i,
				`${trendPath}: negative note must mention Kassenkredit/cash loan`,
			);
			// H1: rows 46 & 47 column headers must name non-budgetary outflows/inflows, never fremde Mittel / third-party funds.
			assert.doesNotMatch(cashSec, /fremde Mittel|third-party funds/i, `${trendPath}: H1 wrong row 46/47 heading`);
			assert.match(
				cashSec,
				_locale === "de" ? /haushaltsunwirksame Auszahlungen/i : /other non-budgetary outflows/i,
				`${trendPath}: H1 row 46 must name non-budgetary outflows`,
			);
			assert.match(
				cashSec,
				_locale === "de" ? /haushaltsunwirksame Einzahlungen/i : /other non-budgetary inflows/i,
				`${trendPath}: H1 row 47 must name non-budgetary inflows`,
			);
			// L3 & M1: numbered break marker ONLY for 2026->2027 (never between accounts 2025 and plan 2026).
			const breakLines = [...cashSec.matchAll(/data-cash-break-line="(\d+)"/g)].map((m) => m[1]);
			assert.deepEqual(
				breakLines,
				["1"],
				`${trendPath}: M1 must have exactly 1 break divider (2026->2027), got ${JSON.stringify(breakLines)}`,
			);
			assert.match(cashSec, /data-cash-breaks-list/, `${trendPath}: L3 missing numbered break explanation list`);
			// M3: Plan 2026 row in [data-years-cash-table] must hold ALL FIVE numeric cells (rows 44..48, none blank/dash).
			const cashRow26 = cashSec.match(/<tr\b[^>]*data-cash-row-year="2026"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const cashCells26 = [...cashRow26.matchAll(/<td\b[^>]*class="num[^"]*"[^>]*>([\s\S]*?)<\/td>/gi)].map((m) =>
				visibleText(m[1]),
			);
			assert.equal(cashCells26.length, 5, `${trendPath}: M3 expected 5 numeric cells (rows 44..48) in 2026 cash row`);
			for (let ci = 0; ci < 5; ci++) {
				assert.match(
					cashCells26[ci],
					/\d/,
					`${trendPath}: M3 2026 cash row cell #${ci + 1} (row ${44 + ci}) must carry a number, got "${cashCells26[ci]}"`,
				);
			}
			// M3: Plan 2025 (not_comparable, sha ...0002) must NOT produce any chart point, and table explains why.
			assert.doesNotMatch(
				cashSec,
				/data-cash-point-doc="0000000000000000000000000000000000000000000000000000000000000002"/,
				`${trendPath}: not_comparable Plan 2025 must not plot any chart point`,
			);
			assert.match(
				cashSec,
				/data-cash-not-comparable-note/,
				`${trendPath}: table must explain why not_comparable doc has no point`,
			);
			// Unfilled 2023 column of Accounts 2024 must NEVER be drawn or printed as 0 in cash chart/table.
			assert.doesNotMatch(
				cashSec,
				/data-cash-year="2023"[^>]*data-cash-source="accounts"/,
				`${trendPath}: unfilled 2023 accounts column must never appear as a cash figure`,
			);

			// Start page gets no new cash card (stays at exactly 2 overview cards: plan + actual).
			const homeHtml = await readFile(routeToDistFile(distDir, homePath), "utf8");
			const homeCards = [...homeHtml.matchAll(/data-overview-card="([^"]+)"/g)].map((m) => m[1]);
			assert.deepEqual(
				homeCards.sort(),
				["actual", "plan"],
				`${homePath}: start page must stay at [actual, plan] cards only, got ${JSON.stringify(homeCards)}`,
			);
		}

		// ---- Req 2 & R2 & R3: Money carried over on /{year}/investitionen/ (grouped, plain heading, mirror separated) ----
		for (const [locale, invPath, expectedFinAmt, expectedOpAmts, expMirrorAmt, expCount] of [
			["de", "/2024/investitionen/", "85.000", ["12.000"], null, 2],
			["en", "/en/2024/investments/", "85,000", ["12,000"], null, 2],
			["de", "/2025/investitionen/", "62.000", ["12.500", "6.000"], "18.500", 3],
			["en", "/en/2025/investments/", "62,000", ["12,500", "6,000"], "18,500", 3],
		]) {
			const html = await readFile(routeToDistFile(distDir, invPath), "utf8");
			const carryBlock = html.match(/<section\b[^>]*data-carryover-section[\s\S]*?<\/section>/i)?.[0] ?? "";
			assert.ok(carryBlock.length > 0, `${invPath}: missing data-carryover-section`);
			// R3: plain heading ("Was aus {year} noch ausgegeben werden darf" / "What may still be spent from {year}")
			const expectedHead =
				locale === "de" ? /Was aus 202[45] noch ausgegeben werden darf/ : /What may still be spent from 202[45]/;
			assert.match(visibleText(carryBlock), expectedHead, `${invPath}: R3 must use plain carryover heading`);
			assert.match(
				carryBlock,
				new RegExp(`<summary[^>]*>[^<]*\\(${expCount}\\)`),
				`${invPath}: R2 closed summary must count ${expCount} distinct authorisations`,
			);
			assert.match(
				carryBlock,
				/<details\b[^>]*data-carryover-details/,
				`${invPath}: carryover list must open in <details>`,
			);
			const carryTbody = carryBlock.match(/<tbody\b[^>]*>([\s\S]*?)<\/tbody>/i)?.[1] ?? "";
			const finCount = (carryTbody.match(new RegExp(escapeRe(expectedFinAmt), "g")) ?? []).length;
			assert.equal(
				finCount,
				1,
				`${invPath}: M1 financial carryover ${expectedFinAmt} must appear ONCE (got ${finCount})`,
			);
			for (const opAmt of expectedOpAmts) {
				assert.ok(
					carryTbody.includes(opAmt),
					`${invPath}: R2 result operating carryover ${opAmt} must appear on investments page`,
				);
			}
			assert.match(carryBlock, /data-carryover-group="investing"/, `${invPath}: R2 must have Investments group`);
			assert.match(
				carryBlock,
				/data-carryover-group="operating_result"/,
				`${invPath}: R2 must have Running operations group`,
			);
			if (expMirrorAmt) {
				assert.match(
					carryBlock,
					/data-carryover-group="operating_financial"/,
					`${invPath}: R2 2025 must separate financial operating mirror under its own sub-heading`,
				);
				assert.match(
					visibleText(carryBlock),
					locale === "de"
						? /Dieselben Mittel, wie die Finanzrechnung sie als Auszahlung nennt/
						: /same funds, as listed as payments in the financial statement/i,
					`${invPath}: R2 mirror sentence missing`,
				);
				assert.ok(carryTbody.includes(expMirrorAmt), `${invPath}: R2 mirror row ${expMirrorAmt} must appear`);
			}
			// Row 29 had carryover = 0 -> must NEVER appear in carryover block!
			assert.ok(
				!carryBlock.includes("beweglichem Anlagevermögen"),
				`${invPath}: zero carryover row must not appear (zero is said nowhere)`,
			);
		}
		// Plan-only year 2026 has no annual accounts carryover -> must not render carryover section.
		const inv2026 = await readFile(routeToDistFile(distDir, "/2026/investitionen/"), "utf8");
		assert.doesNotMatch(inv2026, /data-carryover-section/, "/2026/investitionen/: no carryover section on plan year");

		// ---- Req 3: Previous-year totals mismatch on /2024/ (from Accounts 2025 checks.previous_year) ----
		for (const [_locale, yearPath] of [
			["de", "/2024/"],
			["en", "/en/2024/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, yearPath), "utf8");
			const prevNote = html.match(/<p\b[^>]*data-previous-year-restatement[^>]*>([\s\S]*?)<\/p>/i)?.[0] ?? "";
			assert.ok(prevNote.length > 0, `${yearPath}: missing previous-year restatement line at totals`);
			assert.ok(prevNote.includes("2025"), `${yearPath}: restatement line must name later accounts year 2025`);
			assert.match(prevNote, /1[.,]00/, `${yearPath}: restatement line must name the 1.00 EUR difference`);
		}

		// ---- Req 4: Operating payments (rows 1-17 & row 36) on /{year}/ with sentence & closed table, NO picture ----
		for (const [_locale, yearPath, expOpBal, expRes] of [
			["de", "/2024/", "1.750.000", "602.355"],
			["en", "/en/2024/", "1,750,000", "602,355"],
			["de", "/2025/", "650.000", "360.000"],
			["en", "/en/2025/", "650,000", "360,000"],
		]) {
			const html = await readFile(routeToDistFile(distDir, yearPath), "utf8");
			const opSec = html.match(/<section\b[^>]*data-operating-payments-section[\s\S]*?<\/section>/i)?.[0] ?? "";
			assert.ok(opSec.length > 0, `${yearPath}: missing operating payments section`);
			assert.doesNotMatch(opSec, /<svg\b/i, `${yearPath}: operating payments must have NO picture`);
			assert.ok(
				opSec.includes(expOpBal),
				`${yearPath}: operating sentence/table must show operating balance ${expOpBal}`,
			);
			assert.ok(opSec.includes(expRes), `${yearPath}: operating sentence must show accrual result ${expRes}`);
			assert.match(
				opSec,
				/<details\b[^>]*data-operating-payments-table/,
				`${yearPath}: rows 1-17 & 36 must sit in a closed table`,
			);
			assert.match(
				opSec,
				/Finanzmittelüberschuss|Net financing balance/i,
				`${yearPath}: operating table must include net financing balance row (row 36)`,
			);
		}

		// ---- Req 5 & 6a: Whole budget's own tables (/{year}/einheit/gesamthaushalt/) + rows 23-24 + links ----
		for (const [locale, gh2024, _gh2025, gh2026, year2024, dataPath, expResHead, expFinHead, linkText] of [
			[
				"de",
				"/2024/einheit/gesamthaushalt/",
				"/2025/einheit/gesamthaushalt/",
				"/2026/einheit/gesamthaushalt/",
				"/2024/",
				"/daten/",
				"Gesamtergebnisplan",
				"Gesamtfinanzplan",
				"Alle Zeilen des Gesamthaushalts",
			],
			[
				"en",
				"/en/2024/unit/gesamthaushalt/",
				"/en/2025/unit/gesamthaushalt/",
				"/en/2026/unit/gesamthaushalt/",
				"/en/2024/",
				"/en/data/",
				"Overall result plan",
				"Overall financial plan",
				"All lines of the whole budget",
			],
		]) {
			// Linked from year page and data page.
			const y24Html = await readFile(routeToDistFile(distDir, year2024), "utf8");
			assert.ok(y24Html.includes(`href="${gh2024}"`), `${year2024}: must link to ${gh2024}`);
			assert.ok(y24Html.includes(linkText), `${year2024}: link must read "${linkText}"`);
			const dataHtml = await readFile(routeToDistFile(distDir, dataPath), "utf8");
			assert.ok(dataHtml.includes(gh2026), `${dataPath}: must link to ${gh2026}`);

			// 2024 has annual accounts: shows annual accounts figures (400,000 investing_in, 18,400,045 expenses),
			// NOT only plan provisional 100,000 / 18,400,000, while keeping the plan's column in its table!
			const html24 = await readFile(routeToDistFile(distDir, gh2024), "utf8");
			assert.ok(html24.includes(expResHead), `${gh2024}: table must be headed "${expResHead}"`);
			assert.ok(html24.includes(expFinHead), `${gh2024}: table must be headed "${expFinHead}"`);
			assert.doesNotMatch(
				html24,
				/<span class="cap-title">Teil(?:ergebnis|finanz)plan/i,
				`${gh2024}: whole-budget table must not be headed Teilergebnisplan/Teilfinanzplan`,
			);
			assert.ok(
				html24.includes(formatEuroPlain(18_400_045, locale)),
				`${gh2024}: must show annual accounts expenses 18,400,045`,
			);
			assert.ok(
				html24.includes(formatEuroPlain(400_000, locale)),
				`${gh2024}: must show annual accounts investing receipts 400,000`,
			);
			// Plan 2026's provisional 2024 column still stays in the plan table!
			assert.ok(
				html24.includes(formatEuroPlain(18_400_000, locale)),
				`${gh2024}: plan column must stay in the plan table`,
			);
			// H2: accounts tables must NOT print a fabricated check verdict.
			for (const accTblMatch of html24.matchAll(
				/<div\b[^>]*data-accounts-whole-table="[^"]+"[^>]*>([\s\S]*?)<\/div>\s*(?=<div\b|<h3\b|<\/div>)/gi,
			)) {
				assert.doesNotMatch(
					accTblMatch[1],
					/class="verdict\b|nachgerechnet|recalculated/i,
					`${gh2024}: H2 annual-accounts table must not claim a check that never happened`,
				);
			}
			// H3 (review_1) + H1 (review_2): whole-budget accounts page keeps its rings, comparison, column chart and unit links
			// labelled with their plan basis, while hero totals, accounts tables and source block cite annual accounts.
			const sourceCol24 =
				html24.match(/<div\b[^>]*class="source-col"[^>]*>([\s\S]*?)<\/div>\s*<\/div>\s*<\/section>/i)?.[1] ?? "";
			assert.ok(
				sourceCol24.includes("jahresabschluss-2024.pdf"),
				`${gh2024}: H3 source block must link annual accounts 2024 PDF`,
			);
			assert.doesNotMatch(
				sourceCol24,
				/vorläufige[sn]?\s+Ist-Ergebnis|provisional actual result/i,
				`${gh2024}: H3 source block must not call accounts page provisional actual result`,
			);
			const heroSec24 =
				html24.match(/<section\b[^>]*class="[^"]*\bhero\b[^"]*"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.doesNotMatch(
				heroSec24,
				/vorläufiges Ergebnis|provisional result/i,
				`${gh2024}: hero totals strip must show annual accounts, not provisional result`,
			);

			// Review 2 H1: both 2024 and 2025 whole-budget accounts pages keep rings, ring/bars switch, CompareTable+CSV,
			// column chart, sub-unit links, and split-basis notes matching the year's page.
			const gh2025 = locale === "de" ? "/2025/einheit/gesamthaushalt/" : "/en/2025/unit/gesamthaushalt/";
			const html25 = await readFile(routeToDistFile(distDir, gh2025), "utf8");
			for (const [ghRoute, ghHtml, expChildSlug, expBasisRe, expectCompareTable, expectKindRing] of [
				[gh2024, html24, "produktbudget-11101", /45\s*€|€45/, false, true],
				[gh2025, html25, "produktbudget-11101", /geplant|planned/i, true, false],
			]) {
				const partsStart = ghHtml.indexOf("data-unit-parts-section");
				const kindStart = ghHtml.indexOf("data-unit-picture-section");
				const partsSec =
					partsStart >= 0 ? ghHtml.slice(partsStart, kindStart > partsStart ? kindStart : undefined) : "";
				assert.ok(partsSec.length > 0, `${ghRoute}: review_2 H1 must keep data-unit-parts-section`);
				assert.match(partsSec, /class="[^"]*\bring-svg\b/, `${ghRoute}: review_2 H1 parts section must keep ring SVG`);
				assert.match(
					partsSec,
					/name="picture-unit-parts-/,
					`${ghRoute}: review_2 H1 parts section must keep ring/bars switch`,
				);
				if (expectCompareTable) {
					assert.match(
						partsSec,
						/data-compare-table/,
						`${ghRoute}: review_2 H1 must keep "Die Teile im Vergleich" comparison table`,
					);
					assert.match(partsSec, /data:text\/csv/, `${ghRoute}: review_2 H1 comparison table must keep CSV download`);
				}
				assert.ok(
					partsSec.includes(expChildSlug),
					`${ghRoute}: review_2 H1 must keep child unit links (${expChildSlug})`,
				);
				assert.match(
					visibleText(partsSec),
					expBasisRe,
					`${ghRoute}: review_2 H1 parts section must carry basis/split-difference note`,
				);

				if (expectKindRing) {
					const kindSec =
						ghHtml.match(/<section\b[^>]*data-unit-picture-section[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
					assert.ok(kindSec.length > 0, `${ghRoute}: review_2 H1 must keep expense-kinds ring section`);
					assert.match(
						kindSec,
						/class="[^"]*\bring-svg\b/,
						`${ghRoute}: review_2 H1 expense-kinds section must keep ring SVG`,
					);
				}

				assert.match(ghHtml, /id="unit-chart-heading"/, `${ghRoute}: review_2 H1 must keep UnitColumnsChart`);
			}

			// Review 3 M3: previous-year restatement line MUST also appear on /2024/einheit/gesamthaushalt/.
			const gh24Restate = visibleText(
				html24.match(/<p\b[^>]*data-previous-year-restatement[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "",
			);
			assert.ok(gh24Restate.length > 0, `${gh2024}: M3 missing data-previous-year-restatement on whole-budget page`);
			assert.match(gh24Restate, /1[.,]00/, `${gh2024}: M3 restatement line must show 1.00 EUR difference`);

			// Review 3 R6: natural whole-budget headings ("insgesamt ausgegeben" / "der Gesamthaushalt", never "für „Gesamthaushalt“").
			const h1_24 = visibleText(html24.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] ?? "");
			assert.match(
				h1_24,
				locale === "de" ? /insgesamt ausgegeben\?/ : /spend in total in 2024\?/,
				`${gh2024}: R6 H1 must use natural whole-budget phrasing, got "${h1_24}"`,
			);
			const partsHead24 = visibleText(
				html24.match(/<h2\b[^>]*id="unit-parts-heading"[^>]*>([\s\S]*?)<\/h2>/i)?.[1] ?? "",
			);
			assert.equal(
				partsHead24,
				locale === "de" ? "Woraus besteht der Gesamthaushalt?" : "What makes up the whole budget?",
				`${gh2024}: R6 parts heading must be natural whole-budget phrasing`,
			);

			// Review 3 M2: provisional-year unit page (/2023/einheit/gesamthaushalt/) must keep the term popover on "vorläufiges Ergebnis" in parts answer sentence!
			const gh2023 = locale === "de" ? "/2023/einheit/gesamthaushalt/" : "/en/2023/unit/gesamthaushalt/";
			const html23 = await readFile(routeToDistFile(distDir, gh2023), "utf8");
			const partsStart23 = html23.indexOf("data-unit-parts-section");
			const kindStart23 = html23.indexOf("data-unit-picture-section");
			const partsSec23 =
				partsStart23 >= 0 ? html23.slice(partsStart23, kindStart23 > partsStart23 ? kindStart23 : undefined) : "";
			assert.match(
				partsSec23,
				/data-term="vorlaeufiges-ergebnis"/,
				`${gh2023}: M2 provisional-year unit page must keep vorlaeufiges-ergebnis term popover in parts answer sentence`,
			);

			// Review 3 R1 & L1: whole-budget carry-over line is ONE short line naming count + link to /{year}/investitionen/#uebertraege.
			const coLine24Raw = html24.match(/<p\b[^>]*data-unit-carryover-line[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			const coLine24 = visibleText(coLine24Raw);
			assert.ok(coLine24.length > 0, `${gh2024}: missing data-unit-carryover-line`);
			assert.match(coLine24, /\b2\b/, `${gh2024}: R1 carry-over line must state count 2, got "${coLine24}"`);
			assert.match(
				coLine24Raw,
				locale === "de" ? /href="\/2024\/investitionen\/#uebertraege"/ : /href="\/en\/2024\/investments\/#carryovers"/,
				`${gh2024}: R1 carry-over line must link to investments carryover anchor`,
			);
			const coLine25Raw = html25.match(/<p\b[^>]*data-unit-carryover-line[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			const coLine25 = visibleText(coLine25Raw);
			assert.ok(coLine25.length > 0, `${gh2025}: missing data-unit-carryover-line`);
			assert.match(
				coLine25,
				/\b3\b/,
				`${gh2025}: R1/R2 carry-over line must state deduplicated count 3, got "${coLine25}"`,
			);
			assert.match(
				coLine25Raw,
				locale === "de" ? /href="\/2025\/investitionen\/#uebertraege"/ : /href="\/en\/2025\/investments\/#carryovers"/,
				`${gh2025}: R1 carry-over line must link to investments carryover anchor`,
			);

			// Review 2 H3: built provisional year (/2023/ & /en/2023/) operating sentence never says planned and never says equal sums differ.
			const y23Route = locale === "de" ? "/2023/" : "/en/2023/";
			const y23Html = await readFile(routeToDistFile(distDir, y23Route), "utf8");
			const y23OpSent = visibleText(
				y23Html.match(/<p\b[^>]*data-operating-payments-sentence[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "",
			);
			assert.ok(y23OpSent.length > 0, `${y23Route}: missing operating payments sentence`);
			assert.doesNotMatch(
				y23OpSent,
				locale === "de" ? /\bgeplant/i : /\bplanned\b/i,
				`${y23Route}: review_2 H3 provisional operating sentence must never say planned: "${y23OpSent}"`,
			);
			assert.match(
				y23OpSent,
				locale === "de" ? /vorläufig/i : /provisional/i,
				`${y23Route}: review_2 H3 provisional operating sentence must say provisional: "${y23OpSent}"`,
			);
			assert.doesNotMatch(
				y23OpSent,
				/weicht|differs/i,
				`${y23Route}: review_2 H3 equal sums (460,000 == 460,000) must never say differs: "${y23OpSent}"`,
			);

			// 2026 has non-zero row 24 -> rows 23 and 24 appear visible (not folded as empty), AND R6 planned H1.
			const html26 = await readFile(routeToDistFile(distDir, gh2026), "utf8");
			const h1_26 = visibleText(html26.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] ?? "");
			assert.match(
				h1_26,
				locale === "de" ? /plant Musterstadt 2026 insgesamt auszugeben\?/ : /plan to spend in total in 2026\?/,
				`${gh2026}: R6 planned whole-budget H1 must use natural phrasing, got "${h1_26}"`,
			);
			assert.ok(html26.includes("Inanspruchnahme der Ausgleichsrücklage"), `${gh2026}: row 23 must appear`);
			assert.ok(
				html26.includes("Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage"),
				`${gh2026}: row 24 must appear`,
			);
			const row24Match26 =
				html26.match(
					/<tr\b[^>]*>[\s\S]*?Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage[\s\S]*?<\/tr>/i,
				)?.[0] ?? "";
			assert.doesNotMatch(
				row24Match26,
				/data-empty-row="true"/,
				`${gh2026}: non-zero row 24 must not be folded as empty`,
			);

			// 2025 plan table has rows 23 & 24 BOTH 0 in all columns -> both fold under the empty-row rule!
			const gh2025Plan = locale === "de" ? "/2025/plan/einheit/gesamthaushalt/" : "/en/2025/plan/unit/gesamthaushalt/";
			const html25Plan = await readFile(routeToDistFile(distDir, gh2025Plan), "utf8");
			const row23Match25 =
				html25Plan.match(/<tr\b[^>]*>[\s\S]*?Inanspruchnahme der Ausgleichsrücklage[\s\S]*?<\/tr>/i)?.[0] ?? "";
			const row24Match25 =
				html25Plan.match(
					/<tr\b[^>]*>[\s\S]*?Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage[\s\S]*?<\/tr>/i,
				)?.[0] ?? "";
			assert.match(row23Match25, /data-empty-row="true"/, `${gh2025Plan}: all-zero row 23 must fold as empty`);
			assert.match(
				row24Match25,
				/data-empty-row="true"/,
				`${gh2025Plan}: all-zero row 24 must fold as empty when both 23 & 24 are 0`,
			);
		}

		// ---- Req 8: /fragen/, briefs, llms.txt name cash and carried-over money ----
		for (const [qPath, briefPath, invBriefPath, cashWord, carryWord] of [
			[
				"/fragen/",
				"/haushalt-kompakt.txt",
				"/haushalt-investitionen.txt",
				"Kassenbestand",
				"Übertragene Ermächtigungen",
			],
			[
				"/en/questions/",
				"/en/budget-brief.txt",
				"/en/budget-investments.txt",
				"Cash balance",
				"Carried-over authorisations",
			],
		]) {
			const qHtml = await readFile(routeToDistFile(distDir, qPath), "utf8");
			// Review 3 M3: assert inside the dedicated question cards (NOT the glossary fold at the bottom!).
			const cashCard = visibleText(
				qHtml.match(/<li\b[^>]*data-question-card="kassenbestand"[^>]*>([\s\S]*?)<\/li>/i)?.[1] ?? "",
			);
			assert.ok(cashCard.length > 0, `${qPath}: M3 missing data-question-card="kassenbestand"`);
			assert.match(cashCard, new RegExp(cashWord, "i"), `${qPath}: M3 cash card must name ${cashWord}`);
			const invCard = visibleText(
				qHtml.match(/<li\b[^>]*data-question-card="investitionen"[^>]*>([\s\S]*?)<\/li>/i)?.[1] ?? "",
			);
			assert.ok(invCard.length > 0, `${qPath}: M3 missing data-question-card="investitionen"`);
			assert.match(invCard, new RegExp(carryWord, "i"), `${qPath}: M3 investments card must name ${carryWord}`);

			// Review 3 L2: rendered glossary entries on /glossar/ and /en/glossary/ must be ONE sentence each.
			const glossPath = qPath.startsWith("/en/") ? "/en/glossary/" : "/glossar/";
			const glossHtml = await readFile(routeToDistFile(distDir, glossPath), "utf8");
			for (const gid of ["kassenbestand", "kassenkredit", "uebertragene-ermaechtigungen"]) {
				const glossEntry = glossHtml.match(
					new RegExp(`<div\\b[^>]*id="${gid}"[^>]*>[\\s\\S]*?<dd\\b[^>]*>([\\s\\S]*?)<\\/dd>`, "i"),
				)?.[1];
				assert.ok(glossEntry, `${glossPath}: L2 missing rendered <dd> for #${gid}`);
				const ddSentences = visibleText(glossEntry)
					.split(/(?<=[.!?])\s+/)
					.filter(Boolean);
				assert.equal(
					ddSentences.length,
					1,
					`${glossPath} #${gid}: L2 rendered glossary definition must be ONE sentence, got: "${visibleText(glossEntry)}"`,
				);
			}

			const briefTxt = await readFile(path.join(distDir, briefPath.replace(/^\//, "")), "utf8");
			const invBriefTxt = await readFile(path.join(distDir, invBriefPath.replace(/^\//, "")), "utf8");
			const combinedBrief = `${briefTxt}\n${invBriefTxt}`;
			assert.match(combinedBrief, new RegExp(cashWord, "i"), `${briefPath}/${invBriefPath}: must name cash`);
			assert.match(
				combinedBrief,
				new RegExp(carryWord, "i"),
				`${briefPath}/${invBriefPath}: must name carried-over money`,
			);
			assert.ok(briefTxt.length <= 9_000, `${briefPath}: exceeds 9,000 chars (${briefTxt.length})`);
			assert.ok(invBriefTxt.length <= 9_000, `${invBriefPath}: exceeds 9,000 chars (${invBriefTxt.length})`);
			// Review 2 H2 & Review 3 R1/R2: investments brief must keep EVERY carried-over amount (incl. itemised 85k, 62k, 12.5k, 6k).
			const isEnBrief = invBriefPath.startsWith("/en/");
			for (const [amt, label] of [
				[85_000, "2024 investment carryover 85,000"],
				[12_000, "2024 result carryover 12,000"],
				[62_000, "2025 investment carryover 62,000"],
				[12_500, "2025 result carryover item 12,500"],
				[6_000, "2025 result carryover item 6,000"],
			]) {
				const expectedStr = formatEuroPlain(amt, isEnBrief ? "en" : "de");
				assert.ok(
					invBriefTxt.includes(expectedStr),
					`${invBriefPath}: review_2 H2 must include ${label} (${expectedStr})`,
				);
			}
		}
		const llmsTxt = await readFile(path.join(distDir, "llms.txt"), "utf8");
		assert.match(llmsTxt, /cash balance|Kassenbestand/i, "llms.txt must name cash");
		assert.match(
			llmsTxt,
			/carried-over authorisations|Übertragene Ermächtigungen/i,
			"llms.txt must name carried-over money",
		);

		// ---- Req 7 & M2: Per-block visible-text coverage test with pinned exact omission allowlist ----
		// Every released whole-budget amount, carryover amount, cash_check figure, and previous_year diff
		// must appear in the VISIBLE TEXT of the exact block that owns it (never via HTML attributes or data: URIs).
		const pageHtmlCache = new Map();
		const getPageHtml = async (routePath) => {
			if (!pageHtmlCache.has(routePath)) {
				pageHtmlCache.set(routePath, await readFile(routeToDistFile(distDir, routePath), "utf8"));
			}
			return pageHtmlCache.get(routePath);
		};
		const extractAccountsTablesText = (html) => {
			const blocks = [
				...html.matchAll(
					/<div\b[^>]*data-accounts-whole-table="[^"]+"[^>]*>([\s\S]*?)<\/div>\s*(?=<div\b|<h3\b|<\/div>)/gi,
				),
			].map((m) => visibleText(m[1]));
			return blocks.join(" ");
		};
		const extractPlanTablesText = (html) => {
			const withoutAccounts = html.replace(
				/<div\b[^>]*data-accounts-whole-table="[^"]+"[^>]*>[\s\S]*?<\/div>\s*(?=<div\b|<h3\b|<\/div>)/gi,
				" ",
			);
			const tablesCol =
				withoutAccounts.match(/<div\b[^>]*class="tables-col"[^>]*>([\s\S]*?)<div\b[^>]*class="source-col"/i)?.[1] ?? "";
			return visibleText(tablesCol);
		};

		// Pinned exact omission allowlist (may ONLY shrink — any unpinned or stale entry fails).
		const PINNED_OMISSION_KEYS = [
			"accounts:2024:col1:unfilled",
			"accounts:2024:financial:row29:carryover:0",
			"accounts:2024:result:row1:item4012000:carryover:0",
			"accounts:2024:result:row1:item4013000:carryover:0",
			"accounts:2024:result:row1:item4021000:carryover:0",
			"accounts:2025:financial:row29:carryover:0",
			"accounts:2025:prev_year_rows",
			"accounts:2025:result:row1:item4012000:carryover:0",
			"accounts:2025:result:row1:item4013000:carryover:0",
			"accounts:2025:result:row1:item4021000:carryover:0",
			"plan:2025:cash_check:not_comparable",
			"plan:2026:cash_check:superseded_by_accounts",
		];
		const INTENTIONAL_OMISSIONS = new Map([
			[
				"accounts:2024:col1:unfilled",
				"Unfilled prior-year result column (all zeros beside non-zero closing result); never drawn or printed as 0",
			],
			["accounts:2024:financial:row29:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2025:financial:row29:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2024:result:row1:item4021000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2024:result:row1:item4012000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2024:result:row1:item4013000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2025:result:row1:item4021000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2025:result:row1:item4012000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2025:result:row1:item4013000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			[
				"accounts:2025:prev_year_rows",
				"Annual-accounts previous-year per-row comparison deferred to hh-api-complete (only the three totals check is released)",
			],
			[
				"plan:2025:cash_check:not_comparable",
				"Plan 2025 cash_check is not_comparable (opening cash unpopulated); documented in #kasse table instead of plotted",
			],
			[
				"plan:2026:cash_check:superseded_by_accounts",
				"Plan 2026 historical columns (2024, 2025) are superseded in #kasse by released annual accounts for those years",
			],
		]);
		assert.deepEqual(
			[...INTENTIONAL_OMISSIONS.keys()].sort(),
			PINNED_OMISSION_KEYS,
			"M2: intentional omission allowlist keys must match pinned list exactly",
		);
		const usedOmissions = new Set();
		const missingAmounts = [];

		const trendDeHtml = await getPageHtml("/verlauf/");
		const trendCashSectionRaw = trendDeHtml.slice(
			trendDeHtml.indexOf('id="kasse"'),
			trendDeHtml.indexOf('id="steuern"'),
		);
		const trendCashTableText = visibleText(
			trendCashSectionRaw.match(/<details\b[^>]*data-years-cash-table[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "",
		);
		const dataDeHtml = await getPageHtml("/daten/");
		const dataChecksTableText = visibleText(
			dataDeHtml.match(/<table\b[^>]*data-accounts-checks-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "",
		);

		const budgetSummary = JSON.parse(
			await readFile(path.join(accountsApiRoot, "v1/budget/999990000000.json"), "utf8"),
		);
		const accYears = budgetSummary.years
			.filter((y) => Boolean(y.accounts))
			.map((y) => y.fiscal_year)
			.sort((a, b) => a - b);
		const maxAccYear = Math.max(...accYears);
		const planYears = budgetSummary.plans.map((p) => p.plan_year).sort((a, b) => a - b);

		// 1. Annual accounts: rows, items, carryovers, cash_check, and previous_year diffs in their exact owning blocks.
		for (const accYear of accYears) {
			const acc = JSON.parse(
				await readFile(path.join(accountsApiRoot, `v1/budget/999990000000/accounts/${accYear}.json`), "utf8"),
			);
			const ghHtml = await getPageHtml(`/${accYear}/einheit/gesamthaushalt/`);
			const ghAccountsText = extractAccountsTablesText(ghHtml);
			const invHtml = await getPageHtml(`/${accYear}/investitionen/`);
			const invCarryoverText = visibleText(
				invHtml.match(/<section\b[^>]*data-carryover-section[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "",
			);
			const cols = acc.columns;
			for (const stmt of ["result", "financial"]) {
				for (const row of acc[stmt]) {
					for (let ci = 0; ci < cols.length; ci++) {
						const col = cols[ci];
						const amt = row.amounts[ci];
						if (amt === null || amt === undefined) continue;
						if (col.unfilled) {
							usedOmissions.add(`accounts:${accYear}:col${col.column}:unfilled`);
							continue;
						}
						if (col.role === "actual" && col.fiscal_year !== accYear) {
							usedOmissions.add(`accounts:${accYear}:prev_year_rows`);
							continue;
						}
						if (col.role === "carryover") {
							if (amt === 0) {
								usedOmissions.add(`accounts:${accYear}:${stmt}:row${row.row}:carryover:0`);
								continue;
							}
							if (!hasExactAmount(invCarryoverText, amt)) {
								missingAmounts.push(
									`accounts/${accYear} ${stmt} row ${row.row} carryover ${amt} missing in [data-carryover-section] on /${accYear}/investitionen/`,
								);
							}
							if (!hasExactAmount(ghAccountsText, amt)) {
								missingAmounts.push(
									`accounts/${accYear} ${stmt} row ${row.row} carryover ${amt} missing in [data-accounts-whole-table] on /${accYear}/einheit/gesamthaushalt/`,
								);
							}
							continue;
						}
						if (!hasExactAmount(ghAccountsText, amt)) {
							missingAmounts.push(
								`accounts/${accYear} ${stmt} row ${row.row} col ${col.role}/${col.fiscal_year}: ${amt} missing in [data-accounts-whole-table] on /${accYear}/einheit/gesamthaushalt/`,
							);
						}
					}
					for (const item of row.items ?? []) {
						for (let ci = 0; ci < cols.length; ci++) {
							const col = cols[ci];
							const amt = item.amounts[ci];
							if (amt === null || amt === undefined) continue;
							if (col.unfilled) {
								usedOmissions.add(`accounts:${accYear}:col${col.column}:unfilled`);
								continue;
							}
							if (col.role === "actual" && col.fiscal_year !== accYear) {
								usedOmissions.add(`accounts:${accYear}:prev_year_rows`);
								continue;
							}
							if (col.role === "carryover") {
								if (amt === 0) {
									usedOmissions.add(`accounts:${accYear}:${stmt}:row${row.row}:item${item.item}:carryover:0`);
									continue;
								}
								if (!hasExactAmount(invCarryoverText, amt)) {
									missingAmounts.push(
										`accounts/${accYear} ${stmt} item ${item.item} carryover ${amt} missing in [data-carryover-section] on /${accYear}/investitionen/`,
									);
								}
								if (!hasExactAmount(ghAccountsText, amt)) {
									missingAmounts.push(
										`accounts/${accYear} ${stmt} item ${item.item} carryover ${amt} missing in [data-accounts-whole-table] on /${accYear}/einheit/gesamthaushalt/`,
									);
								}
								continue;
							}
							if (!hasExactAmount(ghAccountsText, amt)) {
								missingAmounts.push(
									`accounts/${accYear} ${stmt} row ${row.row} item ${item.item} col ${col.role}/${col.fiscal_year}: ${amt} missing in [data-accounts-whole-table] on /${accYear}/einheit/gesamthaushalt/`,
								);
							}
						}
					}
				}
			}
			for (const cc of acc.cash_check?.columns ?? []) {
				const matchingCol = cols.find((c) => c.column === cc.column);
				if (matchingCol?.unfilled) {
					usedOmissions.add(`accounts:${accYear}:col${cc.column}:unfilled`);
					continue;
				}
				if (!cc.comparable) continue;
				for (const [k, v] of [
					["opening_eur", cc.opening_eur],
					["closing_eur", cc.closing_eur],
				]) {
					if (v !== null && v !== undefined && !hasExactAmount(trendCashTableText, v)) {
						missingAmounts.push(
							`accounts/${accYear} cash_check ${cc.fiscal_year} ${k}: ${v} missing in [data-years-cash-table] on /verlauf/#kasse`,
						);
					}
				}
			}
			const prev = acc.checks.previous_year;
			if (prev && !prev.matches) {
				const priorYearHtml = await getPageHtml(`/${prev.prior_year}/`);
				const priorRestatementText = visibleText(
					priorYearHtml.match(/<p\b[^>]*data-previous-year-restatement[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "",
				);
				const priorIncomeHtml = await getPageHtml(`/${prev.prior_year}/einnahmen/`);
				const priorIncomeRestatementText = visibleText(
					priorIncomeHtml.match(/<p\b[^>]*data-previous-year-restatement[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "",
				);
				const priorIncomeEnHtml = await getPageHtml(`/en/${prev.prior_year}/income/`);
				const priorIncomeEnRestatementText = visibleText(
					priorIncomeEnHtml.match(/<p\b[^>]*data-previous-year-restatement[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "",
				);
				for (const [k, cents, labelDe] of [
					["income_diff_cents", prev.income_diff_cents, "Erträge"],
					["expenses_diff_cents", prev.expenses_diff_cents, "Aufwendungen"],
					["result_diff_cents", prev.result_diff_cents, "Ergebnis"],
				]) {
					if (!cents) continue;
					const sign = cents > 0 ? "+" : "\u2212";
					const signedFormatted = `${sign}${(Math.abs(cents) / 100).toFixed(2).replace(".", ",")}`;
					const labelledSigned = new RegExp(`${labelDe}[^,;.]*${signedFormatted.replace("+", "\\+")}`);
					if (!labelledSigned.test(priorRestatementText)) {
						missingAmounts.push(
							`accounts/${accYear} previous_year ${k} (${labelDe} ${signedFormatted}) missing in [data-previous-year-restatement] on /${prev.prior_year}/`,
						);
					}
					if (!labelledSigned.test(priorIncomeRestatementText)) {
						missingAmounts.push(
							`accounts/${accYear} previous_year ${k} (${labelDe} ${signedFormatted}) missing in [data-previous-year-restatement] on /${prev.prior_year}/einnahmen/`,
						);
					}
					if (!priorIncomeEnRestatementText) {
						missingAmounts.push(
							`accounts/${accYear} previous_year ${k} missing [data-previous-year-restatement] on /en/${prev.prior_year}/income/`,
						);
					}
					if (!labelledSigned.test(dataChecksTableText)) {
						missingAmounts.push(
							`accounts/${accYear} previous_year ${k} (${labelDe} ${signedFormatted}) missing in [data-accounts-checks-table] on /daten/`,
						);
					}
				}
			}
		}

		// 2. Plan cash_check columns across released plans -> checked in [data-years-cash-table] visible text.
		for (const py of planYears) {
			const planObj = JSON.parse(
				await readFile(path.join(accountsApiRoot, `v1/budget/999990000000/plans/${py}.json`), "utf8"),
			);
			if (planObj.cash_check?.status === "not_comparable") {
				usedOmissions.add(`plan:${py}:cash_check:not_comparable`);
				continue;
			}
			for (const cc of planObj.cash_check?.columns ?? []) {
				if (!cc.comparable) continue;
				if (cc.fiscal_year !== null && cc.fiscal_year <= maxAccYear) {
					usedOmissions.add(`plan:${py}:cash_check:superseded_by_accounts`);
					continue;
				}
				for (const [k, v] of [
					["opening_eur", cc.opening_eur],
					["closing_eur", cc.closing_eur],
				]) {
					if (v !== null && v !== undefined && !hasExactAmount(trendCashTableText, v)) {
						missingAmounts.push(
							`plan/${py} cash_check ${cc.fiscal_year} ${k}: ${v} missing in [data-years-cash-table] on /verlauf/#kasse`,
						);
					}
				}
			}
		}

		// 3. Whole-budget `gesamthaushalt` unit table amounts across released plans -> checked in plan tables visible text.
		for (const py of planYears) {
			const owningRoute = `/${py}/einheit/gesamthaushalt/`;
			const gh = JSON.parse(
				await readFile(
					path.join(accountsApiRoot, `v1/budget/999990000000/plans/${py}/units/gesamthaushalt.json`),
					"utf8",
				),
			);
			const owningPlanTablesText = extractPlanTablesText(await getPageHtml(owningRoute));
			for (const tbl of gh.tables) {
				for (const line of tbl.lines) {
					for (let ci = 0; ci < tbl.columns.length; ci++) {
						const amt = line.amounts[ci];
						if (amt === null || amt === undefined) continue;
						if (!hasExactAmount(owningPlanTablesText, amt)) {
							missingAmounts.push(
								`plan/${py} gesamthaushalt ${tbl.statement} row ${line.row} col ${ci}: ${amt} missing in plan tables visible text on ${owningRoute}`,
							);
						}
					}
				}
			}
		}

		assert.deepEqual(
			missingAmounts,
			[],
			`Released whole-budget / carryover amounts missing from their owning blocks:\n${missingAmounts.join("\n")}`,
		);
		assert.deepEqual(
			[...usedOmissions].sort(),
			PINNED_OMISSION_KEYS,
			"M2: used omissions must match pinned allowlist exactly (no unpinned additions, no stale entries)",
		);

		// ---- Live Chromium verification: 320 px WCAG 1.4.12 + 375 px + M4 cash chart label sizes/gaps + L3 DE/EN axe ----
		const chrome = findHeadlessChrome();
		assert.ok(chrome, "L3: headless Chromium must be available for browser checks");
		const axeBundle = await loadAxeCoreSource();
		assert.ok(axeBundle?.source, "L3: axe-core bundle must be present (never skip silently)");
		const srv = await startDistServer(distDir);
		const browser = await launchCdpBrowser(chrome);
		try {
			const checkRoutes = [
				"/verlauf/",
				"/en/trend/",
				"/2024/",
				"/en/2024/",
				"/2024/investitionen/",
				"/en/2024/investments/",
				"/2024/einheit/gesamthaushalt/",
				"/en/2024/unit/gesamthaushalt/",
				"/2026/einheit/gesamthaushalt/",
				"/en/2026/unit/gesamthaushalt/",
				"/fragen/",
				"/en/questions/",
			];
			const measureViewport = async (route, width, injectTextSpacing) => {
				await browser.setViewport(width, 800);
				await browser.goto(`${srv.origin}${route}`);
				return browser.eval(`(() => {
					if (${injectTextSpacing}) {
						const styleEl = document.createElement("style");
						styleEl.textContent = "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";
						document.head.appendChild(styleEl);
						void document.body.offsetHeight;
					}

					const overflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
					const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
					const signBreaks = [];
					let n;
					while ((n = walker.nextNode())) {
						const p = n.parentElement;
						if (!p || p.closest("script,style,svg,[hidden],.sr-only")) continue;
						const style = getComputedStyle(p);
						if (style.display === "none" || style.visibility === "hidden") continue;
						const txt = n.nodeValue || "";
						for (let i = 0; i < txt.length - 1; i++) {
							if (txt[i] !== "\\u2212" && txt[i] !== "+") continue;
							let j = i + 1;
							while (j < txt.length && txt[j] === "\\u2060") j++;
							if (j >= txt.length) continue;
							if (!/[€\\d]/.test(txt[j])) continue;
							const r1 = document.createRange(); r1.setStart(n, i); r1.setEnd(n, i + 1);
							const r2 = document.createRange(); r2.setStart(n, j); r2.setEnd(n, j + 1);
							const b1 = r1.getBoundingClientRect();
							const b2 = r2.getBoundingClientRect();
							if (b1.width > 0 && b2.width > 0 && Math.abs(b1.top - b2.top) > 2) {
								signBreaks.push(txt.slice(Math.max(0, i - 6), Math.min(txt.length, j + 10)));
							}
						}
					}

					const blocks = [...document.querySelectorAll("main h1, main h2, main h3, main p, main summary")]
						.filter((el) => {
							if (el.closest("[hidden],.sr-only,details:not([open]) > :not(summary)")) return false;
							const cs = getComputedStyle(el);
							if (cs.display === "none" || cs.visibility === "hidden") return false;
							const r = el.getBoundingClientRect();
							return r.width > 2 && r.height > 2;
						})
						.map((el) => ({ tag: el.tagName, text: (el.textContent || "").trim().slice(0, 30), r: el.getBoundingClientRect(), el }));
					const overlaps = [];
					for (let i = 0; i < blocks.length; i++) {
						for (let j = i + 1; j < blocks.length; j++) {
							const a = blocks[i];
							const b = blocks[j];
							if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
							const dx = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
							const dy = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
							if (dx > 2 && dy > 2) {
								overlaps.push(a.tag + ":" + a.text + " <-> " + b.tag + ":" + b.text);
							}
						}
					}
					return { overflow, signBreaks, overlaps };
				})()`);
			};
			for (const route of checkRoutes) {
				const layout320 = await measureViewport(route, 320, true);
				assert.ok(
					layout320.overflow <= 1,
					`${route} at 320px (WCAG 1.4.12): horizontal overflow ${layout320.overflow}px`,
				);
				assert.deepEqual(
					layout320.signBreaks,
					[],
					`${route} at 320px (WCAG 1.4.12): sign broke from amount: ${layout320.signBreaks.join(", ")}`,
				);
				assert.deepEqual(
					layout320.overlaps,
					[],
					`${route} at 320px (WCAG 1.4.12): overlapping blocks: ${layout320.overlaps.slice(0, 5).join("; ")}`,
				);
			}
			// L3: also verify 375 px phone viewport across core routes.
			for (const route of [
				"/verlauf/",
				"/en/trend/",
				"/2024/",
				"/2024/investitionen/",
				"/2024/einheit/gesamthaushalt/",
				"/en/2024/unit/gesamthaushalt/",
			]) {
				const layout375 = await measureViewport(route, 375, false);
				assert.ok(layout375.overflow <= 1, `${route} at 375px: horizontal overflow ${layout375.overflow}px`);
				assert.deepEqual(layout375.signBreaks, [], `${route} at 375px: sign broke from amount`);
				assert.deepEqual(layout375.overlaps, [], `${route} at 375px: overlapping blocks`);
			}

			// M4: Cash chart labels at 320 px must be >= 12 px rendered (matching neighbours),
			// and neighbouring year labels must stay >= 3 px apart across 320, 335, 350, 359, 375, 390, 415 px.
			for (const width of [320, 335, 350, 359, 375, 390, 415]) {
				await browser.setViewport(width, 900);
				await browser.goto(`${srv.origin}/verlauf/?m4=${width}#kasse`);
				const m4 = await browser.eval(`(() => {
					const svg = document.querySelector("#kasse .cash-svg-narrow");
					if (!svg) return null;
					const svgRect = svg.getBoundingClientRect();
					const vb = svg.viewBox.baseVal;
					const scale = vb && vb.width > 0 ? svgRect.width / vb.width : 1;
					const yearTicks = [...svg.querySelectorAll("text.year-tick")].map((el) => {
						const r = el.getBoundingClientRect();
						const fs = Number.parseFloat(getComputedStyle(el).fontSize) || 0;
						return { text: (el.textContent || "").trim(), left: r.left, right: r.right, height: r.height, renderedFontPx: fs * scale };
					});
					const yTicks = [...svg.querySelectorAll("text.y-tick")].map((el) => {
						const r = el.getBoundingClientRect();
						const fs = Number.parseFloat(getComputedStyle(el).fontSize) || 0;
						return { text: (el.textContent || "").trim(), height: r.height, renderedFontPx: fs * scale };
					});
					const minGap = yearTicks.slice(1).reduce((min, cur, i) => Math.min(min, cur.left - yearTicks[i].right), Infinity);
					return { yearTicks, yTicks, minGap, scale };
				})()`);
				assert.ok(m4 && m4.yearTicks.length >= 2, `M4 (${width}px): expected narrow cash SVG with year ticks`);
				if (width === 320) {
					const minYearPx = Math.min(...m4.yearTicks.map((t) => t.renderedFontPx));
					const minYPx = Math.min(...m4.yTicks.map((t) => t.renderedFontPx));
					assert.ok(
						minYearPx >= 11.8 && minYPx >= 11.8,
						`M4 (320px): cash chart rendered label size must be >= 12px (matching neighbours), got year=${minYearPx.toFixed(1)}px y=${minYPx.toFixed(1)}px`,
					);
				}
				assert.ok(
					m4.minGap >= 3,
					`M4 (${width}px): neighbouring year labels in cash chart must be >= 3px apart, got ${m4.minGap.toFixed(1)}px`,
				);
			}

			// Small (decisions_2): arrow on "Alle Zeilen des Gesamthaushalts →" has a visible gap and stays on the last word's line at 320 px.
			for (const route of ["/2024/", "/en/2024/"]) {
				await browser.setViewport(320, 800);
				await browser.goto(`${srv.origin}${route}`);
				const arrow = await browser.eval(`(() => {
					const a = document.querySelector("[data-whole-budget-tables-link]");
					if (!a) return null;
					const sp = a.querySelector('span[aria-hidden="true"]');
					if (!sp) return null;
					const textNode = [...a.childNodes].find((n) => n.nodeType === Node.TEXT_NODE && (n.nodeValue || "").trim().length > 0);
					if (!textNode) return null;
					const txt = textNode.nodeValue || "";
					const lastIdx = txt.trimEnd().length - 1;
					const rLast = document.createRange();
					rLast.setStart(textNode, lastIdx);
					rLast.setEnd(textNode, lastIdx + 1);
					const bLast = rLast.getBoundingClientRect();
					const rArrow = document.createRange();
					rArrow.selectNodeContents(sp);
					const bArrow = rArrow.getBoundingClientRect();
					return { gap: bArrow.left - bLast.right, dy: Math.abs(bArrow.top - bLast.top) };
				})()`);
				assert.ok(arrow, `${route}: expected [data-whole-budget-tables-link] with arrow span`);
				assert.ok(arrow.gap > 1.5, `${route}: arrow must have a visible gap after text, got ${arrow.gap.toFixed(2)}px`);
				assert.ok(
					arrow.dy < 4,
					`${route}: arrow must stay on the same line as last word at 320px, dy=${arrow.dy.toFixed(2)}px`,
				);
			}

			// L3: Run axe-core on BOTH German and English changed page kinds at 1280px light & dark.
			for (const route of [
				"/verlauf/",
				"/en/trend/",
				"/2024/",
				"/en/2024/",
				"/2024/investitionen/",
				"/en/2024/investments/",
				"/2024/einheit/gesamthaushalt/",
				"/en/2024/unit/gesamthaushalt/",
				"/daten/",
				"/en/data/",
				"/fragen/",
				"/en/questions/",
			]) {
				await browser.setViewport(1280, 900);
				await browser.goto(`${srv.origin}${route}`);
				await browser.eval(axeBundle.source);
				for (const theme of ["light", "dark"]) {
					await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
					const axeRes = await browser.eval(
						`axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] })`,
					);
					const violations = axeRes.violations ?? [];
					assert.deepEqual(
						violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`),
						[],
						`${route} (${theme}): axe violations`,
					);
				}
			}
		} finally {
			await browser.close();
			await srv.close();
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("review_1 H4 & review_3 R5 (built fixture variant): whole-budget accounts page shows investing_in total (787,686) and keeps closed supplement notice at parts", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-hh-ui-cash-h4-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(accountsApiRoot, apiDir, { recursive: true });
		const budgetPath = path.join(apiDir, "v1/budget/999990000000.json");
		const budgetData = JSON.parse(await readFile(budgetPath, "utf8"));
		const y2024 = budgetData.years.find((y) => y.fiscal_year === 2024);
		assert.ok(y2024?.accounts?.financial, "fixture must have 2024 accounts financial summary");
		y2024.accounts.financial.investing_in = 787_686;
		await writeFile(budgetPath, JSON.stringify(budgetData, null, "\t"), "utf8");

		// R5: give Plan 2025 (whose parts back accounts-only year 2025) a 1st supplement in supplements.json + plans/2025.json.
		const suppPath = path.join(apiDir, "v1/budget/999990000000/supplements.json");
		const suppData = JSON.parse(await readFile(suppPath, "utf8"));
		const p26Supp = suppData.plans.find((p) => p.plan_year === 2026);
		assert.ok(p26Supp, "fixture must have plan 2026 supplement");
		const p25Supp = JSON.parse(JSON.stringify(p26Supp).replaceAll("2026", "2025"));
		p25Supp.original_document.sha256 = "0000000000000000000000000000000000000000000000000000000000000002";
		suppData.plans = [...suppData.plans.filter((p) => p.plan_year !== 2025), p25Supp];
		if (Array.isArray(suppData.checks)) {
			suppData.checks = suppData.checks.map((c) => (c.plan_year === 2025 ? p25Supp.check : c));
		}
		await writeFile(suppPath, JSON.stringify(suppData, null, "\t"), "utf8");
		const plan25Path = path.join(apiDir, "v1/budget/999990000000/plans/2025.json");
		const plan25Data = JSON.parse(await readFile(plan25Path, "utf8"));
		plan25Data.supplements = p25Supp.supplements;
		await writeFile(plan25Path, JSON.stringify(plan25Data, null, "\t"), "utf8");

		const buildRes = buildSiteToOutDir(apiDir, distDir);
		assert.equal(buildRes.status, 0, `H4/R5 build failed:\n${buildRes.stderr}\n${buildRes.stdout}`);

		for (const [route, expectedTotal] of [
			["/2024/einheit/gesamthaushalt/", "787.686"],
			["/en/2024/unit/gesamthaushalt/", "787,686"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const finTable =
				html.match(
					/<div\b[^>]*data-accounts-whole-table="financial"[^>]*>([\s\S]*?)<\/div>\s*(?=<div\b|<h3\b|<\/div>)/i,
				)?.[1] ?? "";
			assert.ok(
				finTable.includes(expectedTotal),
				`${route}: H4 accounts financial table must display accounts investing_in total ${expectedTotal}`,
			);
			const invLine = html.match(/<div\b[^>]*data-investments-line[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(
				invLine.includes(expectedTotal),
				`${route}: H4 whole-budget accounts page must also show accounts investing_in ${expectedTotal} in investments line`,
			);
			// R5 negative check: 2024 parts are provisional actual (not planned), so Plan 2026's supplement must NOT leak onto 2024 parts.
			const partsStart24 = html.indexOf("data-unit-parts-section");
			const kindStart24 = html.indexOf("data-unit-picture-section");
			const partsSec24 =
				partsStart24 >= 0 ? html.slice(partsStart24, kindStart24 > partsStart24 ? kindStart24 : undefined) : "";
			assert.doesNotMatch(
				partsSec24,
				/data-supplement-notice/,
				`${route}: R5 Plan 2026 supplement must not leak onto 2024 provisional-actual parts`,
			);
		}

		// R5 positive check: 2025 whole-budget accounts page shows Plan 2025's parts with supplement -> closed notice stays at parts!
		for (const [route, expectedSuppRe] of [
			["/2025/einheit/gesamthaushalt/", /1\.\s*Nachtrag\s+2025/],
			["/en/2025/unit/gesamthaushalt/", /1st\s+supplement\s+2025/i],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const partsStart = html.indexOf("data-unit-parts-section");
			const kindStart = html.indexOf("data-unit-picture-section");
			const partsSec = partsStart >= 0 ? html.slice(partsStart, kindStart > partsStart ? kindStart : undefined) : "";
			assert.match(
				partsSec,
				/<details\b[^>]*data-supplement-notice\b[^>]*data-supplement-scope="unit-parts"/,
				`${route}: R5 whole-budget accounts page must keep closed supplement notice at parts`,
			);
			assert.match(
				visibleText(partsSec),
				expectedSuppRe,
				`${route}: R5 parts supplement notice must name 2025 supplement`,
			);
			// The plan's own tables stay on this page below the accounts', so its changed totals are told there.
			const notice =
				html.match(/<details\b[^>]*data-supplement-scope="unit-plan-tables"[\s\S]*?<\/details>/)?.[0] ?? "";
			for (const total of [20_300_000, 20_500_000, 20_400_000, 20_000_000]) {
				const printed = formatEuroPlain(total, route.startsWith("/en/") ? "en" : "de");
				assert.ok(visibleText(notice).includes(printed), `${route}: changed plan total ${total} must be told`);
			}
			// Both documents are named as a source, each once, with the plan's held-back tables.
			const sources = [...html.matchAll(/<aside\b[^>]*data-source-notice[\s\S]*?<\/aside>/g)].map((m) => m[0]);
			assert.equal(sources.length, 2, `${route}: accounts and plan are both sources`);
			const planSource = sources.find((x) => /id="quelle-plan"/.test(x)) ?? "";
			assert.ok(planSource.includes(plan25Data.document.official_url), `${route}: plan document must be linked`);
			assert.match(planSource, /data-source-held-back/, `${route}: the plan's held-back tables must be named`);
			assert.ok(html.indexOf("plan-tables-subheading") < html.indexOf('id="quelle-plan"'), "beside the plan's tables");
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
