// Verification for hh-web-supp (Requirements 1–10):
// 1. Figures in force everywhere for supplemented plan years; `derived: true`
//    says "berechnet" / "calculated" and names no printed supplement page;
//    `page: null` says "berechnet aus den Produkten" / "calculated from the products".
// 2. Calm inline notice directly above every table or figure changed by a
//    supplement (never a mark at a cell/number): plain-language lead, original
//    figure(s), links to /{year}/nachtrag/, supplement PDF/page, original plan
//    PDF/page; > 3 changed rows lists largest 3 + no-JS <details> "Alle Änderungen zeigen".
// 3. Headline figures on / and /{year}/ read "inkl. 1. Nachtrag" / "incl. 1st
//    supplement" and show the original figure beside them ("ursprünglich …").
// 4. Dedicated view /{year}/nachtrag/ (/en/{year}/supplement/) with two-sentence
//    intro, document & date, overall result & financial plan before/after, every
//    changed unit sorted by change size linking to its unit page, CSV downloads,
//    linked from /{year}/, notices, /daten/, and /methode/.
// 5. /methode/ removes the "supplements not read" sentence and explains how
//    supplements are applied; /daten/ lists supplementary budgets with pages,
//    date and link, and names supplement columns in download descriptions.
// 6. Honest comparisons: YoY uses figures in force of both years; plan-vs-result
//    comparisons name which plan they compare with (e.g. "inkl. 1. Nachtrag").
// 7. Machine outputs: llms.txt, /themen.json, /glossar.json ("nachtragshaushalt"),
//    and JSON-LD isBasedOn on /daten/.
// 8. English parity across every text, notice, page and download description.
// 9. Fixture supplement in tests/fixture/api (2026 supplemented, 2025 unsupplemented):
//    notices above changed tables, original values, supplement page, and ZERO
//    supplement notices on plan year 2025.
// 10. Frozen original answers advertised (`x-frozen: when-supplemented`).

import assert from "node:assert/strict";
import { access, cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeFiscalYears } from "../scripts/gen-fixture-years.mjs";
import {
	buildMultiYearSupplementNotice,
	findSupplementPlan,
	formatPagesOrDerived,
	formatPlanWithSupplementLabel,
	formatSupplementPageModel,
	formatSupplementShortTag,
	formatTotalsSupplementNotice,
} from "../src/lib/supplements.ts";
import { formatPages } from "../src/lib/view-helpers.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir, enrichLine } from "./helpers/row-meta.mjs";
import { buildSyntheticSupplements, formatSyntheticUnitTableSupplementNotice } from "./helpers/topics.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const fixtureApiRoot = path.join(here, "fixture/api");
const fixtureTaxesApiRoot = path.join(here, "fixture-taxes/api");
const popFixtureApiRoot = path.join(here, "fixture/population/api");
const astroCache = path.join(pkgRoot, ".astro");

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replaceAll("&nbsp;", " ")
		.replaceAll("\u00a0", " ")
		.replace(/\s+/g, " ")
		.trim();
}

function runAstroBuild(apiDir, outDir, extraEnv = {}) {
	buildSiteToOutDir(apiDir, outDir, extraEnv);
}

/**
 * Extract the full balanced `<div>...</div>` starting at `startIndex` (where
 * `html.slice(startIndex)` begins with `<div`), handling nested `<div>` blocks
 * such as `.supplement-fold-body` inside folded entry notices.
 */
function extractBalancedDiv(html, startIndex) {
	const tagRe = /<\/?div\b[^>]*>/gi;
	tagRe.lastIndex = startIndex;
	let depth = 0;
	let match = tagRe.exec(html);
	while (match) {
		if (match[0].startsWith("</")) {
			depth -= 1;
			if (depth === 0) {
				return {
					html: html.slice(startIndex, match.index + match[0].length),
					endIndex: match.index + match[0].length,
				};
			}
		} else {
			depth += 1;
		}
		match = tagRe.exec(html);
	}
	return null;
}

/**
 * Assert that a `<div ... data-supplement-scope="${scope}" ...>...</div>` notice
 * appears directly above `targetPattern` with no intervening section, heading,
 * table, figure, details disclosure, explorer, compare section, or budget table
 * between the notice's closing `</div>` and the target.
 */
function assertNoticeDirectlyAbove(html, scope, targetPattern, label) {
	const openRe = new RegExp(`<div\\b[^>]*data-supplement-scope="${scope}"[^>]*>`, "i");
	const openMatch = openRe.exec(html);
	assert.ok(openMatch, `${label}: missing supplement notice scope="${scope}"`);
	const block = extractBalancedDiv(html, openMatch.index);
	assert.ok(block, `${label}: unbalanced <div> for supplement notice scope="${scope}"`);
	const afterNotice = html.slice(block.endIndex);
	const targetMatch = targetPattern.exec(afterNotice);
	assert.ok(targetMatch, `${label}: target ${targetPattern} must appear after notice scope="${scope}"`);
	const between = afterNotice.slice(0, targetMatch.index);
	assert.doesNotMatch(
		between,
		/<(?:section|h[1-6]|table|figure|details)\b|data-level-explorer|data-compare-section|data-budget-table/i,
		`${label}: notice scope="${scope}" must sit directly above its target without intervening sections/headings/tables/figures/details/components`,
	);
	return block.html;
}

const SAMPLE_ORIG_DOC = {
	plan_year: 2026,
	kind: "budget_plan",
	title: "Haushaltsplan 2026",
	official_url: "https://example.invalid/plan-2026.pdf",
	sha256: "0000000000000000000000000000000000000000000000000000000000000001",
	pages: 120,
	fetched_at: "2026-01-10T08:00:00Z",
	tables: 10,
	held_back: 0,
};

const SAMPLE_SUPP_REF = {
	number: 1,
	title: "1. Nachtragshaushalt 2026",
	official_url: "https://example.invalid/nachtrag-1-2026.pdf",
	sha256: "0000000000000000000000000000000000000000000000000000000000000003",
	pages: 28,
	source_date: "2026-07-15",
};

test("Unit (Reqs 1, 2, 6, 8): derived figures omit printed supplement pages, null pages say calculated from products, and >3 changed rows fold into details", () => {
	// Ordinals & honest plan labels in DE and EN.
	assert.equal(formatSupplementShortTag(1, "de"), "inkl. 1. Nachtrag");
	assert.equal(formatSupplementShortTag(1, "en"), "incl. 1st supplement");
	assert.equal(formatSupplementShortTag(2, "en"), "incl. 2nd supplement");
	assert.equal(formatPlanWithSupplementLabel(2026, 1, "de"), "Plan 2026 (inkl. 1. Nachtrag)");
	assert.equal(formatPlanWithSupplementLabel(2026, 1, "en"), "Plan 2026 (incl. 1st supplement)");

	// page: null -> "berechnet aus den Produkten" / "calculated from the products".
	assert.equal(formatPagesOrDerived([null], "de", formatPages), "berechnet aus den Produkten");
	assert.equal(formatPagesOrDerived([null], "en", formatPages), "calculated from the products");
	assert.equal(formatPagesOrDerived([], "de", formatPages, true), "berechnet aus den Produkten");
	assert.equal(formatPagesOrDerived([14], "de", formatPages), "PDF-Seite 14");

	// derived: true on result totals -> notice says "berechnet" / "calculated" and NEVER links a printed supplement page.
	const samplePlanSummary = {
		plan_year: 2026,
		original_document: SAMPLE_ORIG_DOC,
		supplements: [SAMPLE_SUPP_REF],
		latest_supplement: SAMPLE_SUPP_REF,
	};
	const derivedGroup = {
		supplement_number: 1,
		supplement_document_sha256: SAMPLE_SUPP_REF.sha256,
		any_derived: true,
		all_derived: true,
		supplement_page: 99, // even if passed, all_derived: true must NEVER invent/link a printed page
		original_page: null,
		changes: [
			{
				key: "income",
				label: "income",
				measure_key: "income",
				node_id: null,
				row: null,
				block: null,
				original_eur: 1_300_000,
				in_force_eur: 1_400_000,
				diff_eur: 100_000,
				abs_delta_eur: 100_000,
				signed: false,
				derived: true,
				supplement_number: 1,
				supplement_document_sha256: SAMPLE_SUPP_REF.sha256,
				supplement_page: null,
				original_page: null,
			},
			{
				key: "expenses",
				label: "expenses",
				measure_key: "expenses",
				node_id: null,
				row: null,
				block: null,
				original_eur: 6_800_000,
				in_force_eur: 7_000_000,
				diff_eur: 200_000,
				abs_delta_eur: 200_000,
				signed: false,
				derived: true,
				supplement_number: 1,
				supplement_document_sha256: SAMPLE_SUPP_REF.sha256,
				supplement_page: null,
				original_page: null,
			},
			{
				key: "result",
				label: "result",
				measure_key: "result",
				node_id: null,
				row: null,
				block: null,
				original_eur: -5_500_000,
				in_force_eur: -5_600_000,
				diff_eur: -100_000,
				abs_delta_eur: 100_000,
				signed: true,
				derived: true,
				supplement_number: 1,
				supplement_document_sha256: SAMPLE_SUPP_REF.sha256,
				supplement_page: null,
				original_page: null,
			},
		],
	};
	const derivedNoticeDe = formatTotalsSupplementNotice({
		planSummary: samplePlanSummary,
		group: derivedGroup,
		locale: "de",
	});
	assert.ok(derivedNoticeDe);
	assert.ok(
		(derivedNoticeDe.lead.match(/\bStand\b/g) ?? []).length <= 1,
		`DE notice lead must not repeat "Stand" twice (got: "${derivedNoticeDe.lead}")`,
	);
	assert.match(derivedNoticeDe.derivedNote ?? "", /berechnet/i);
	const suppLinkDe = derivedNoticeDe.links.find((l) => l.kind === "supplement-doc");
	assert.ok(suppLinkDe);
	assert.equal(suppLinkDe.href, "https://example.invalid/nachtrag-1-2026.pdf", "derived figure must omit #page=N");
	assert.doesNotMatch(suppLinkDe.label, /S\.\s*99/);

	const derivedNoticeEn = formatTotalsSupplementNotice({
		planSummary: samplePlanSummary,
		group: { ...derivedGroup, supplement_page: null },
		locale: "en",
	});
	assert.ok(derivedNoticeEn);
	assert.match(derivedNoticeEn.derivedNote ?? "", /calculated/i);

	// > 3 changed rows + dropped item (amounts[i] = null with replaced[i]) in unit table notice.
	const unitTable = {
		statement: "result",
		part: 1,
		detailed: false,
		pages: [12],
		check: "exact",
		columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
		lines: [
			enrichLine(
				{
					row: 4,
					item: null,
					breakdown: null,
					total: false,
					groups: [],
					label: "Entgelte",
					page: 12,
					amounts: [600_000],
					replaced: [
						{
							amount_eur: 500_000,
							document_sha256: SAMPLE_ORIG_DOC.sha256,
							page: 12,
							supplement: 1,
							supplement_document_sha256: SAMPLE_SUPP_REF.sha256,
							supplement_page: 14,
						},
					],
				},
				"result",
			),
			enrichLine(
				{
					row: 11,
					item: null,
					breakdown: null,
					total: false,
					groups: [],
					label: "Personal",
					page: 12,
					amounts: [2_200_000],
					replaced: [
						{
							amount_eur: 2_000_000,
							document_sha256: SAMPLE_ORIG_DOC.sha256,
							page: 12,
							supplement: 1,
							supplement_document_sha256: SAMPLE_SUPP_REF.sha256,
							supplement_page: 14,
						},
					],
				},
				"result",
			),
			enrichLine(
				{
					row: 13,
					item: null,
					breakdown: null,
					total: false,
					groups: [],
					label: "Sachleistungen",
					page: 12,
					amounts: [900_000],
					replaced: [
						{
							amount_eur: 500_000,
							document_sha256: SAMPLE_ORIG_DOC.sha256,
							page: 12,
							supplement: 1,
							supplement_document_sha256: SAMPLE_SUPP_REF.sha256,
							supplement_page: 14,
						},
					],
				},
				"result",
			),
			enrichLine(
				{
					row: 16,
					item: "5411000",
					breakdown: null,
					total: false,
					groups: [],
					label: "Weggefallener Einzelposten",
					page: 12,
					amounts: [null],
					replaced: [
						{
							amount_eur: 75_000,
							document_sha256: SAMPLE_ORIG_DOC.sha256,
							page: 12,
							supplement: 1,
							supplement_document_sha256: SAMPLE_SUPP_REF.sha256,
							supplement_page: 14,
						},
					],
				},
				"result",
			),
		],
	};
	const tableNotice = formatSyntheticUnitTableSupplementNotice({
		table: unitTable,
		planYear: 2026,
		originalDoc: SAMPLE_ORIG_DOC,
		supplements: [SAMPLE_SUPP_REF],
		locale: "de",
	});
	assert.ok(tableNotice);
	assert.equal(tableNotice.topChanges.length, 3, "must show top 3 largest changes inline");
	assert.equal(tableNotice.allChanges.length, 4, "must hold all 4 changes for <details>");
	assert.equal(tableNotice.allChangesSummary, "Alle Änderungen zeigen (4)");
	assert.equal(tableNotice.topChanges[0].label, "Sachleistungen", "largest delta (+400k) sorted first");
	const dropped = tableNotice.allChanges.find((c) => c.label === "Weggefallener Einzelposten");
	assert.ok(dropped?.isDropped);
	assert.match(dropped.formattedLine, /nicht mehr einzeln ausgewiesen/i);
	assert.equal(
		tableNotice.links.find((l) => l.kind === "supplement-doc")?.href,
		"https://example.invalid/nachtrag-1-2026.pdf#page=14",
	);
	assert.equal(
		tableNotice.links.find((l) => l.kind === "original-doc")?.href,
		"https://example.invalid/plan-2026.pdf#page=12",
	);
});

test("Unit (Req 4): formatSupplementPageModel sorts changed units by size of change and compares original vs in-force", async () => {
	const supplementsPayload = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/supplements.json"), "utf8"),
	);
	const plan2026 = findSupplementPlan(supplementsPayload, 2026);
	assert.ok(plan2026);

	const modelDe = formatSupplementPageModel(plan2026, "de");
	assert.equal(modelDe.planYear, 2026);
	assert.equal(modelDe.supplements.length, 1);
	assert.equal(modelDe.resultRows.length, 3);
	assert.equal(modelDe.resultRows[2].original, -100_000);
	assert.equal(modelDe.resultRows[2].inForce, 500_000);
	assert.equal(modelDe.resultRows[2].diff, 600_000);
	assert.ok(modelDe.financialRows.length >= 4, "must include financial plan before/after rows");
	assert.equal(modelDe.changedUnits.length, 2, "2026 fixture changes 2 units (21101 and 11101)");
	assert.equal(
		modelDe.changedUnits[0].slug,
		"produktbudget-21101",
		"Grundschulen (result delta +700k) sorts ahead of Gremien und Verwaltung (delta 200k)",
	);
	assert.equal(modelDe.changedUnits[1].slug, "produktbudget-11101");
	assert.equal(modelDe.changedUnits[0].href, "/2026/einheit/produktbudget-21101/#bild");
});

test("Unit (review_3 F7): null or missing original renders 'nicht ausgewiesen' / 'not reported', never the figure in force", async () => {
	const supplementsPayload = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/supplements.json"), "utf8"),
	);
	const plan2026 = findSupplementPlan(supplementsPayload, 2026);
	assert.ok(plan2026);

	// Case 1: Specific original figures are null (not reported).
	const planNull = structuredClone(plan2026);
	const incRowApi = planNull.result_totals.rows.find((r) => r.key === "income");
	incRowApi.original_eur = null;
	incRowApi.diff_eur = null;
	incRowApi.diff_share = null;
	const borrowRowApi = planNull.financial_totals.rows.find((r) => r.key === "borrowing");
	borrowRowApi.original_eur = null;
	borrowRowApi.diff_eur = null;
	borrowRowApi.diff_share = null;
	for (const [locale, expectedMissing] of [
		["de", "nicht ausgewiesen"],
		["en", "not reported"],
	]) {
		const model = formatSupplementPageModel(planNull, locale);
		const incRow = model.resultRows.find((r) => r.key === "income");
		assert.equal(incRow?.original, null, `${locale}: null original income must stay null, not fall back to in-force`);
		assert.equal(incRow?.originalExact, expectedMissing);
		const borrowRow = model.financialRows.find((r) => r.key === "borrowing");
		assert.equal(borrowRow?.original, null, `${locale}: null original borrowing must stay null`);
		assert.equal(borrowRow?.originalExact, expectedMissing);
	}

	// Case 2: Missing original plan entirely (computed through Python build_supplements_answer_from_loaders
	// with original_plan=None and no replaced dict) -> every row stays null and renders 'nicht ausgewiesen' / 'not reported'.
	const fixtureBudget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const fixturePlan2026 = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const planNoReplaced = structuredClone(fixturePlan2026);
	for (const row of planNoReplaced.totals ?? []) {
		delete row.replaced;
	}
	const synthMissingOrig = buildSyntheticSupplements({
		release: fixtureBudget.release,
		area: fixtureBudget.area,
		budget: fixtureBudget,
		plansByYear: { 2026: planNoReplaced },
	});
	const planAllNull = findSupplementPlan(synthMissingOrig, 2026);
	assert.ok(planAllNull, "missing-original synthetic plan 2026 must exist");
	for (const [locale, expectedMissing] of [
		["de", "nicht ausgewiesen"],
		["en", "not reported"],
	]) {
		const model = formatSupplementPageModel(planAllNull, locale);
		for (const row of [...model.resultRows, ...model.financialRows]) {
			assert.equal(
				row.original,
				null,
				`${locale}: missing original for ${row.key} must be null, never the in-force figure ${row.inForce}`,
			);
			assert.equal(row.originalExact, expectedMissing);
		}
	}
});

test("Reqs 1–9 (built fixture site): notices above changed tables/figures, headline originals, /{year}/nachtrag/ in DE & EN, /daten/ & /methode/, zero notices on 2025, and Chromium 375px check", async (t) => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-site-"));
	try {
		const distDir = path.join(tmpRoot, "dist");
		runAstroBuild(fixtureApiRoot, distDir, { BEVOELKERUNG_API_DIR: popFixtureApiRoot });

		// 1. Start page / and /en/: headline figures say "inkl. 1. Nachtrag" / "incl. 1st supplement" + concrete original
		//    figures, and notices stand directly above #bild and the years chart.
		for (const [_locale, route, expectedTag, expectedOrig, origInc, origExp, origRes] of [
			["de", "/", "inkl. 1. Nachtrag", "ursprünglich", "20.300.000", "20.400.000", "−100.000"],
			["en", "/en/", "incl. 1st supplement", "originally", "€20,300,000", "€20,400,000", "−€100,000"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const planCard = html.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			assert.ok(planCard.includes(expectedTag), `${route}: plan card must say "${expectedTag}"`);
			assert.ok(planCard.includes(expectedOrig), `${route}: plan card must show "${expectedOrig}"`);
			assert.match(
				planCard,
				/data-supplement-original/,
				`${route}: plan card must render original figure beside headline`,
			);
			// Concrete original amounts must appear alongside "ursprünglich" / "originally" (catching swapped pairs).
			for (const origVal of [origInc, origExp, origRes]) {
				assert.ok(
					planCard.includes(`${expectedOrig} ${origVal}`),
					`${route}: plan card must report concrete original "${expectedOrig} ${origVal}"`,
				);
			}

			assertNoticeDirectlyAbove(html, "home-areas", /<div\b[^>]*id="bild"/, `${route} (#bild)`);
			const homeYearsNotice = assertNoticeDirectlyAbove(
				html,
				"home-years",
				/<figure\b[^>]*class="years-chart/,
				`${route} (years-chart)`,
			);
			assert.ok(
				homeYearsNotice.includes("https://example.invalid/musterstadt/nachtrag-1-2026.pdf#page=5"),
				`${route}: home-years notice must link supplement PDF #page=5`,
			);
			assert.ok(
				homeYearsNotice.includes("https://example.invalid/musterstadt/haushalt-2026.pdf#page=7"),
				`${route}: home-years notice must link original plan PDF #page=7`,
			);
		}

		// 2. Year 2026 root (/2026/ and /en/2026/): headline figures + TotalsStrip + InvestmentsSummary + notices directly
		//    above TotalsStrip, #bild, BudgetFlow, InvestmentsSummary, and link to /{year}/nachtrag/.
		for (const [_locale, route, suppHref, expectedTag, expectedOrig, origInc, origExp, origRes, origInv] of [
			[
				"de",
				"/2026/",
				"/2026/nachtrag/",
				"inkl. 1. Nachtrag",
				"ursprünglich",
				"20.300.000",
				"20.400.000",
				"−100.000",
				"450.000",
			],
			[
				"en",
				"/en/2026/",
				"/en/2026/supplement/",
				"incl. 1st supplement",
				"originally",
				"€20,300,000",
				"€20,400,000",
				"−€100,000",
				"€450,000",
			],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const strip = html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
			assert.ok(strip.includes(expectedTag), `${route}: TotalsStrip must say "${expectedTag}"`);
			for (const origVal of [origInc, origExp, origRes]) {
				assert.ok(
					strip.includes(`${expectedOrig} ${origVal}`),
					`${route}: TotalsStrip must report concrete original "${expectedOrig} ${origVal}"`,
				);
			}

			const invSection = html.match(/<section\b[^>]*data-investments-section[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(invSection.includes(expectedTag), `${route}: InvestmentsSummary must say "${expectedTag}"`);
			assert.ok(
				invSection.includes(expectedOrig) && invSection.includes(origInv),
				`${route}: InvestmentsSummary must show "${expectedOrig}" and concrete original ${origInv}`,
			);
			const lensInvNotice = assertNoticeDirectlyAbove(
				invSection,
				"lens-investments",
				/<[a-z]+\b[^>]*data-investments-summary/,
				`${route} (InvestmentsSummary)`,
			);
			assert.ok(
				lensInvNotice.includes("https://example.invalid/musterstadt/nachtrag-1-2026.pdf#page=6"),
				`${route}: lens-investments notice must link supplement PDF #page=6`,
			);
			assert.ok(
				lensInvNotice.includes("https://example.invalid/musterstadt/haushalt-2026.pdf#page=9"),
				`${route}: lens-investments notice must link original plan PDF #page=9`,
			);
			// Review 3 F1: TotalsStrip already shows "ursprünglich …"; only ONE compact entry notice stands above #bild.
			assert.equal(
				html.includes('data-supplement-scope="lens-totals"'),
				false,
				`${route}: must not render a second supplement notice above TotalsStrip (shared entry notice above #bild)`,
			);
			const picNotice = assertNoticeDirectlyAbove(html, "lens-picture", /<div\b[^>]*id="bild"/, `${route} (#bild)`);
			assert.match(
				picNotice,
				/<details\b(?![^>]*\bopen\b)[^>]*data-supplement-entry-fold/i,
				`${route}: entry notice above #bild must fold original figures into a closed <details>`,
			);
			// Review F1: CompareTable ("Die Teile im Vergleich") carries its own supplement notice directly above the table.
			const cmpOpen = /<div\b[^>]*data-compare-section[^>]*>/i.exec(html);
			assert.ok(cmpOpen, `${route}: expected compare section`);
			const cmpBlock = extractBalancedDiv(html, cmpOpen.index);
			assert.ok(cmpBlock, `${route}: balanced compare section`);
			const cmpNotice = assertNoticeDirectlyAbove(
				cmpBlock.html,
				"lens-compare",
				/<section\b[^>]*class="compare-table-wrap/,
				`${route} (CompareTable)`,
			);
			assert.ok(
				cmpNotice.includes(_locale === "de" ? "10.600.000" : "10,600,000") &&
					cmpNotice.includes(_locale === "de" ? "6.800.000" : "6,800,000"),
				`${route}: compare-table supplement notice must name concrete original part figures`,
			);
			assertNoticeDirectlyAbove(html, "lens-flow", /<figure\b[^>]*data-flow-figure/, `${route} (BudgetFlow)`);
			assert.ok(html.includes(`href="${suppHref}"`), `${route}: must link to ${suppHref}`);

			// F5: no two consecutive supplement notices on a year page may repeat identical text.
			const noticeTexts = [...html.matchAll(/<div\b[^>]*data-supplement-notice[^>]*>/gi)].map((m) =>
				stripTags(extractBalancedDiv(html, m.index)?.html ?? ""),
			);
			for (let idx = 1; idx < noticeTexts.length; idx++) {
				assert.notEqual(
					noticeTexts[idx],
					noticeTexts[idx - 1],
					`${route}: consecutive supplement notices #${idx} and #${idx + 1} must not repeat identical text`,
				);
			}
		}

		// 3. Derived upper node (/2026/aufgabe/area-1/) & sub-levels (/2026/aufgabe/group-1-1/, /2026/amt/):
		//    single entry notice above #bild says "berechnet" / "calculated" and omits any printed supplement page,
		//    and the compare table carries its own supplement notice directly above the table.
		for (const [_locale, route, word, cmpOrig] of [
			["de", "/2026/aufgabe/area-1/", "berechnet", "4.300.000"],
			["en", "/en/2026/task/area-1/", "calculated", "4,300,000"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.equal(
				html.includes('data-supplement-scope="lens-totals"'),
				false,
				`${route}: must not render a second supplement notice above TotalsStrip`,
			);
			const picNotice = assertNoticeDirectlyAbove(html, "lens-picture", /<div\b[^>]*id="bild"/, `${route} (#bild)`);
			assert.match(picNotice, new RegExp(word, "i"), `${route}: derived upper node notice must say "${word}"`);
			assert.doesNotMatch(
				picNotice,
				/nachtrag-1-2026\.pdf#page=/i,
				`${route}: derived upper node must NEVER invent a printed supplement page`,
			);
			const cmpOpen = /<div\b[^>]*data-compare-section[^>]*>/i.exec(html);
			assert.ok(cmpOpen, `${route}: expected compare section`);
			const cmpBlock = extractBalancedDiv(html, cmpOpen.index);
			assert.ok(cmpBlock, `${route}: balanced compare section`);
			const cmpNotice = assertNoticeDirectlyAbove(
				cmpBlock.html,
				"lens-compare",
				/<section\b[^>]*class="compare-table-wrap/,
				`${route} (CompareTable)`,
			);
			assert.ok(cmpNotice.includes(cmpOrig), `${route}: compare-table notice must name original ${cmpOrig}`);
		}
		for (const [route, cmpOrigs] of [
			["/2026/aufgabe/group-1-1/", ["2.800.000"]],
			["/2026/amt/", ["3.600.000", "2.800.000"]],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const cmpOpen = /<div\b[^>]*data-compare-section[^>]*>/i.exec(html);
			assert.ok(cmpOpen, `${route}: expected compare section`);
			const cmpBlock = extractBalancedDiv(html, cmpOpen.index);
			assert.ok(cmpBlock, `${route}: balanced compare section`);
			const cmpNotice = assertNoticeDirectlyAbove(
				cmpBlock.html,
				"lens-compare",
				/<section\b[^>]*class="compare-table-wrap/,
				`${route} (CompareTable)`,
			);
			for (const cmpOrig of cmpOrigs) {
				assert.ok(cmpNotice.includes(cmpOrig), `${route}: compare-table notice must name original ${cmpOrig}`);
			}
		}

		// 4. Changed unit (/2026/einheit/produktbudget-11101/ and EN):
		//    - One compact entry notice above #bild (none above TotalsStrip)
		//    - Notice directly above result table (with >3 rows -> no-JS <details> "Alle Änderungen zeigen (6)")
		//    - Notice directly above financial table
		//    - Links to supplement PDF #page=14 (result) and #page=15 (financial) and original PDF #page=12 / #page=13.
		for (const [_locale, route, allSummary, resOrig, finOrig] of [
			["de", "/2026/einheit/produktbudget-11101/", "Alle Änderungen zeigen (6)", "2.800.000", "450.000"],
			["en", "/en/2026/unit/produktbudget-11101/", "Show all changes (6)", "2,800,000", "450,000"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.equal(
				html.includes('data-supplement-scope="unit-totals"'),
				false,
				`${route}: must not render a second supplement notice above TotalsStrip`,
			);
			const unitPicNotice = assertNoticeDirectlyAbove(html, "unit-picture", /<div\b[^>]*id="bild"/, `${route} (#bild)`);
			assert.match(
				unitPicNotice,
				/<details\b(?![^>]*\bopen\b)[^>]*data-supplement-entry-fold/i,
				`${route}: entry notice above #bild must fold original figures into a closed <details>`,
			);
			const resNotice = assertNoticeDirectlyAbove(
				html,
				"unit-table-result-1",
				/<div\b[^>]*id="table-result-1"[^>]*data-budget-table/,
				`${route} (result table)`,
			);
			const finNotice = assertNoticeDirectlyAbove(
				html,
				"unit-table-financial-1",
				/<div\b[^>]*id="table-financial-1"[^>]*data-budget-table/,
				`${route} (financial table)`,
			);
			assert.ok(resNotice.includes(resOrig), `${route}: result table notice must name concrete original ${resOrig}`);
			assert.ok(finNotice.includes(finOrig), `${route}: financial table notice must name concrete original ${finOrig}`);
			assert.ok(
				html.includes(allSummary),
				`${route}: result table notice must fold 6 changed rows behind "${allSummary}"`,
			);
			assert.ok(
				html.includes("https://example.invalid/musterstadt/nachtrag-1-2026.pdf#page=14"),
				`${route}: must link supplement PDF page 14`,
			);
			assert.ok(
				html.includes("https://example.invalid/musterstadt/nachtrag-1-2026.pdf#page=15"),
				`${route}: must link supplement PDF page 15`,
			);
			assert.ok(
				html.includes("https://example.invalid/musterstadt/haushalt-2026.pdf#page=12"),
				`${route}: must link original plan PDF page 12`,
			);
			// No inline marks inside table cells (Kyell's rule: notices stand above the table, never beside numbers).
			const tableMatches = [...html.matchAll(/<table\b[^>]*class="budget-table[^"]*"[^>]*>([\s\S]*?)<\/table>/gi)];
			assert.ok(tableMatches.length >= 2);
			for (const tm of tableMatches) {
				assert.doesNotMatch(tm[1], /data-supplement-mark/, `${route}: no supplement mark inside table cells`);
			}
		}

		// 5. Unchanged unit in 2026 (/2026/einheit/produktbudget-12101/): NO supplement notice above its table!
		const unchangedUnitHtml = await readFile(routeToDistFile(distDir, "/2026/einheit/produktbudget-12101/"), "utf8");
		assert.equal(
			unchangedUnitHtml.includes("data-supplement-notice"),
			false,
			"Unchanged unit in a supplemented plan must show no supplement notice above its unchanged tables",
		);

		// 6. Requirement 9: Plan year WITHOUT a supplement (2025) shows ZERO supplement notices anywhere and NO /2025/nachtrag/.
		for (const route of [
			"/2025/",
			"/en/2025/",
			"/2025/aufgabe/area-1/",
			"/2025/verzeichnis/",
			"/2025/einheit/produktbudget-11101/",
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.equal(
				html.includes("data-supplement-notice"),
				false,
				`${route}: plan year 2025 without a supplement must show ZERO supplement notices`,
			);
			assert.equal(
				html.includes("data-supplement-original"),
				false,
				`${route}: plan year 2025 without a supplement must show ZERO original-figure labels`,
			);
		}
		await assert.rejects(access(routeToDistFile(distDir, "/2025/nachtrag/")));
		await assert.rejects(access(routeToDistFile(distDir, "/en/2025/supplement/")));

		// 7. Dedicated view /2026/nachtrag/ and /en/2026/supplement/ (Req 4 & 8).
		for (const [locale, route, unitHref, origInc, origExp, origRes, origInv] of [
			[
				"de",
				"/2026/nachtrag/",
				"/2026/einheit/produktbudget-21101/#bild",
				"20.300.000",
				"20.400.000",
				"−100.000",
				"450.000",
			],
			[
				"en",
				"/en/2026/supplement/",
				"/en/2026/unit/produktbudget-21101/#bild",
				"20,300,000",
				"20,400,000",
				"−€100,000",
				"450,000",
			],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const text = stripTags(html);
			assert.match(html, /data-supplement-intro/, `${route}: must have two-sentence plain-language intro`);
			assert.match(html, /data-supplement-documents/, `${route}: must show document and date`);
			assert.ok(
				text.includes(locale === "de" ? "15. Juli 2026" : "15 July 2026"),
				`${route}: must display formatted supplement source date`,
			);
			const resultTbl = html.match(/<table\b[^>]*data-supplement-result-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			assert.ok(resultTbl.length > 0, `${route}: must show overall result plan before/after`);
			assert.doesNotMatch(
				resultTbl,
				/berechnet|calculated|derived-badge/i,
				`${route}: printed whole-budget result rows must not say "berechnet"/"calculated"`,
			);
			for (const origVal of [origInc, origExp, origRes]) {
				assert.ok(resultTbl.includes(origVal), `${route}: result table must carry concrete original ${origVal}`);
			}
			const finTbl = html.match(/<table\b[^>]*data-supplement-financial-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			assert.ok(finTbl.length > 0, `${route}: must show overall financial plan before/after`);
			assert.doesNotMatch(
				finTbl,
				/berechnet|calculated|derived-badge/i,
				`${route}: printed whole-budget financial rows must not say "berechnet"/"calculated"`,
			);
			assert.ok(finTbl.includes(origInv), `${route}: financial table must carry concrete original ${origInv}`);
			assert.match(html, /data-supplement-units-table/, `${route}: must list every changed unit`);
			assert.ok(html.includes(`href="${unitHref}"`), `${route}: changed unit must link to ${unitHref}`);
			assert.match(html, /data-supplement-totals-csv/, `${route}: must offer CSV download for overall totals`);
			assert.match(html, /data-supplement-units-csv/, `${route}: must offer CSV download for changed units`);
			// Verify order: Grundschulen (21101, larger change) precedes Gremien und Verwaltung (11101).
			assert.ok(
				html.indexOf('data-supplement-unit-row="produktbudget-21101"') > 0 &&
					html.indexOf('data-supplement-unit-row="produktbudget-21101"') <
						html.indexOf('data-supplement-unit-row="produktbudget-11101"'),
				`${route}: changed units must be sorted by size of change`,
			);
		}

		// 8. Investments page /2026/investitionen/ and trend page /verlauf/aufgabe/ carry supplement notices with page links.
		for (const invRoute of ["/2026/investitionen/", "/en/2026/investments/"]) {
			const invHtml = await readFile(routeToDistFile(distDir, invRoute), "utf8");
			const invSummaryNotice =
				invHtml.match(/<div\b[^>]*data-supplement-scope="investments-summary"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(invSummaryNotice.length > 0, `${invRoute}: investments-summary notice must exist`);
			assert.ok(
				invSummaryNotice.includes("https://example.invalid/musterstadt/nachtrag-1-2026.pdf#page=6"),
				`${invRoute}: investments-summary notice must link supplement PDF #page=6`,
			);
			assert.ok(
				invSummaryNotice.includes("https://example.invalid/musterstadt/haushalt-2026.pdf#page=9"),
				`${invRoute}: investments-summary notice must link original plan PDF #page=9`,
			);
			assert.match(invHtml, /data-supplement-scope="investments-units"/);
		}
		const trendHtml = await readFile(routeToDistFile(distDir, "/verlauf/aufgabe/"), "utf8");
		assert.match(trendHtml, /data-supplement-scope="trend-years"/);
		assert.match(trendHtml, /data-supplement-scope="trend-investments"/);
		// F2: Root trend chart/table shows income, expenses, and result, so the notice above it must report all three originals.
		for (const [trendRoute, origIncome, origExpenses, origResult] of [
			["/verlauf/aufgabe/", "20.300.000", "20.400.000", "−100.000"],
			["/en/trend/task/", "20,300,000", "20,400,000", "−€100,000"],
		]) {
			const html = await readFile(routeToDistFile(distDir, trendRoute), "utf8");
			const trendNotice =
				html.match(/<div\b[^>]*data-supplement-scope="trend-years"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(trendNotice.length > 0, `${trendRoute}: trend-years notice must exist`);
			assert.ok(
				trendNotice.includes("https://example.invalid/musterstadt/nachtrag-1-2026.pdf#page=5"),
				`${trendRoute}: trend-years notice must link supplement PDF #page=5`,
			);
			assert.ok(
				trendNotice.includes("https://example.invalid/musterstadt/haushalt-2026.pdf#page=7"),
				`${trendRoute}: trend-years notice must link original plan PDF #page=7`,
			);
			assert.ok(
				trendNotice.includes(origIncome),
				`${trendRoute}: trend-years notice must name original income ${origIncome}`,
			);
			assert.ok(
				trendNotice.includes(origExpenses),
				`${trendRoute}: trend-years notice must name original expenses ${origExpenses}`,
			);
			assert.ok(
				trendNotice.includes(origResult),
				`${trendRoute}: trend-years notice must name original result ${origResult}`,
			);
			const trendInvNotice =
				html.match(/<div\b[^>]*data-supplement-scope="trend-investments"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(trendInvNotice.length > 0, `${trendRoute}: trend-investments notice must exist`);
			assert.ok(
				trendInvNotice.includes("https://example.invalid/musterstadt/nachtrag-1-2026.pdf#page=6"),
				`${trendRoute}: trend-investments notice must link supplement PDF #page=6`,
			);
			assert.ok(
				trendInvNotice.includes("https://example.invalid/musterstadt/haushalt-2026.pdf#page=9"),
				`${trendRoute}: trend-investments notice must link original plan PDF #page=9`,
			);
		}

		// 8b. F2 (WCAG 2.5.3 Label in Name): every supplement link's accessible name must contain its visible text.
		for (const route of [
			"/",
			"/en/",
			"/2026/",
			"/en/2026/",
			"/2026/einheit/produktbudget-11101/",
			"/2026/nachtrag/",
			"/en/2026/supplement/",
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			for (const match of html.matchAll(/<a\b([^>]*data-supplement-link[^>]*)>([\s\S]*?)<\/a>/gi)) {
				const attrs = match[1];
				const visible = stripTags(match[2]).toLowerCase();
				const ariaMatch = attrs.match(/\baria-label="([^"]*)"/i);
				if (ariaMatch) {
					const accName = ariaMatch[1].replace(/\s+/g, " ").trim().toLowerCase();
					assert.ok(
						accName.includes(visible),
						`${route}: accessible name "${accName}" must contain visible link text "${visible}" (WCAG 2.5.3)`,
					);
				}
			}
		}

		// 9. Method & Data pages (Req 5 & 8):
		for (const [_locale, methodRoute, dataRoute, suppHref] of [
			["de", "/methode/", "/daten/", "/2026/nachtrag/"],
			["en", "/en/method/", "/en/data/", "/en/2026/supplement/"],
		]) {
			const methodHtml = await readFile(routeToDistFile(distDir, methodRoute), "utf8");
			assert.doesNotMatch(
				methodHtml,
				/Nachtragshaushalte[^.]*noch nicht|supplementary budgets[^.]*not read/i,
				`${methodRoute}: must NOT say supplementary budgets are not read yet`,
			);
			const suppSec =
				methodHtml.match(/<section\b[^>]*data-method-section="supplements"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(suppSec.length > 0, `${methodRoute}: must include a supplements explanation section`);
			assert.ok(suppSec.includes(`href="${suppHref}"`), `${methodRoute}: must link to ${suppHref}`);

			const dataHtml = await readFile(routeToDistFile(distDir, dataRoute), "utf8");
			assert.ok(dataHtml.includes(`href="${suppHref}"`), `${dataRoute}: must link to ${suppHref}`);
			assert.ok(
				dataHtml.includes("1. Nachtragshaushalt 2026 der Stadt Musterstadt"),
				`${dataRoute}: must list the supplementary budget document`,
			);
			for (const col of [
				"supplement",
				"replaced_amount_eur",
				"replaced_document_sha256",
				"replaced_page",
				"supplement_derived",
				"source_date",
			]) {
				assert.ok(dataHtml.includes(col), `${dataRoute}: download descriptions must name column "${col}"`);
			}
			const expectedServerDateLabel = dataRoute.startsWith("/en/")
				? "File last changed on the server"
				: "Datei auf dem Server zuletzt geändert";
			assert.ok(
				dataHtml.includes(expectedServerDateLabel),
				`${dataRoute}: data page must label source_date as "${expectedServerDateLabel}"`,
			);
			// JSON-LD isBasedOn includes the document's server modification date as dateModified, not datePublished.
			assert.match(
				dataHtml,
				/"isBasedOn"[\s\S]*"dateModified":"2026-07-15"/,
				`${dataRoute}: JSON-LD Dataset must include document source_date in isBasedOn as dateModified`,
			);
			assert.doesNotMatch(
				dataHtml,
				/"isBasedOn"[\s\S]*"datePublished":"2026-07-15"/,
				`${dataRoute}: JSON-LD isBasedOn must use dateModified, not datePublished`,
			);
		}

		// 10. Chromium CDP check at 375 px & 1280 px on supplement page + year/level/unit entry-picture limits (review_3 F1).
		await t.test("Chromium CDP checks on supplemented fixture pages", async (st) => {
			const chromePath = await findHeadlessChrome();
			if (!chromePath) {
				st.skip("Headless Chromium not available");
				return;
			}
			const srv = await startDistServer(distDir);
			const browser = await launchCdpBrowser(chromePath);
			try {
				// 40 px of room on vertical pixel limits: another browser build sets the same text a line higher or lower.
				for (const vp of [
					{ width: 375, height: 812, maxRingTop: 1218, maxNoticeH: 240 },
					{ width: 1280, height: 900, maxRingTop: 760, maxNoticeH: 160 },
				]) {
					await browser.setViewport(vp.width, vp.height);
					for (const route of [
						"/2026/nachtrag/",
						"/en/2026/supplement/",
						"/2026/",
						"/2026/aufgabe/area-1/",
						"/2026/einheit/produktbudget-11101/",
					]) {
						await browser.goto(`${srv.origin}${route}`);
						const m = await browser.eval(`(() => {
							const bild = document.querySelector("#bild");
							const ring = [...document.querySelectorAll(".ring-svg")].find((s) => s.getBoundingClientRect().width > 0);
							const bildTop = bild ? Math.round(bild.getBoundingClientRect().top + window.scrollY) : -1;
							const ringTop = ring ? Math.round(ring.getBoundingClientRect().top + window.scrollY) : -1;
							const notices = [...document.querySelectorAll("[data-supplement-notice]")];
							const aboveBild = bildTop > 0
								? notices.filter((el) => Math.round(el.getBoundingClientRect().bottom + window.scrollY) <= bildTop + 2)
								: [];
							const aboveRing = ringTop > 0
								? notices.filter((el) => Math.round(el.getBoundingClientRect().bottom + window.scrollY) <= ringTop + 2)
								: [];
							return {
								sw: document.documentElement.scrollWidth,
								vw: document.documentElement.clientWidth,
								h: document.documentElement.scrollHeight,
								notices: notices.length,
								bildTop,
								ringTop,
								aboveBildN: aboveBild.length,
								aboveBildH: aboveBild.reduce((acc, el) => acc + Math.round(el.getBoundingClientRect().height), 0),
								aboveRingN: aboveRing.length,
								aboveRingH: aboveRing.reduce((acc, el) => acc + Math.round(el.getBoundingClientRect().height), 0),
							};
						})()`);
						st.diagnostic(
							`CDP ${vp.width}px ${route}: h=${m.h}px bildTop=${m.bildTop} ringTop=${m.ringTop} aboveRing=${m.aboveRingN}(${m.aboveRingH}px) notices=${m.notices} sw=${m.sw}/${m.vw}`,
						);
						assert.ok(m.sw <= m.vw, `${vp.width}px ${route}: horizontal overflow ${m.sw} > ${m.vw}`);

						if (route === "/2026/" || route === "/2026/aufgabe/area-1/") {
							assert.equal(
								m.aboveRingN,
								1,
								`${vp.width}px ${route}: must render exactly ONE supplement notice above the ring, got ${m.aboveRingN}`,
							);
							assert.ok(
								m.aboveRingH <= vp.maxNoticeH,
								`${vp.width}px ${route}: entry supplement notice height ${m.aboveRingH}px exceeds ${vp.maxNoticeH}px`,
							);
							assert.ok(
								m.ringTop > 0 && m.ringTop <= vp.maxRingTop,
								`${vp.width}px ${route}: ring top ${m.ringTop}px exceeds supplemented limit ${vp.maxRingTop}px`,
							);
						}
						if (route === "/2026/einheit/produktbudget-11101/") {
							assert.equal(
								m.aboveBildN,
								1,
								`${vp.width}px ${route}: must render exactly ONE supplement notice above #bild, got ${m.aboveBildN}`,
							);
							assert.ok(
								m.aboveBildH <= vp.maxNoticeH,
								`${vp.width}px ${route}: entry supplement notice height ${m.aboveBildH}px exceeds ${vp.maxNoticeH}px`,
							);
							if (vp.width === 1280) {
								assert.ok(
									// 40 px of room: another browser build sets the same text a line higher or lower.
									m.bildTop > 0 && m.bildTop < 810,
									`1280px ${route}: #bild top ${m.bildTop}px must be < 810px`,
								);
							}
						}
					}
				}
			} finally {
				await browser.close();
				await srv.close();
			}
		});
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Req 6 (synthetic actual-vs-supplemented-plan): annual accounts for 2026 explicitly name 'inkl. 1. Nachtrag' / 'incl. 1st supplement' when comparing against the supplemented 2026 plan", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-accounts-"));
	try {
		const apiDir = path.join(tmpRoot, "api");
		const distDir = path.join(tmpRoot, "dist");
		await cp(fixtureApiRoot, apiDir, { recursive: true });

		const ars = "999990000000";
		const arsDir = path.join(apiDir, `v1/budget/${ars}`);
		const accSha = "4000000000000000000000000000000000000000000000000000000000000004";
		const accDoc = {
			plan_year: 2026,
			kind: "annual_accounts",
			title: "Jahresabschluss 2026 der Stadt Musterstadt",
			official_url: "https://example.invalid/musterstadt/jahresabschluss-2026.pdf",
			sha256: accSha,
			pages: 48,
			fetched_at: "2027-06-01T08:00:00Z",
			tables: 2,
			held_back: 0,
			held_back_tables: [],
			corrections: [],
		};

		// Add annual accounts 2026 to documents.json
		const docsPath = path.join(arsDir, "documents.json");
		const docs = JSON.parse(await readFile(docsPath, "utf8"));
		docs.documents.unshift(accDoc);
		await writeFile(docsPath, JSON.stringify(docs, null, "\t"), "utf8");

		// Write accounts/2026.json
		await mkdir(path.join(arsDir, "accounts"), { recursive: true });
		await writeFile(
			path.join(arsDir, "accounts/2026.json"),
			JSON.stringify(
				{
					release: docs.release,
					area: docs.area,
					fiscal_year: 2026,
					document: accDoc,
					columns: [
						{ column: 1, kind: "plan", role: "updated_plan", fiscal_year: 2026 },
						{ column: 2, kind: "result", role: "actual", fiscal_year: 2026 },
					],
					result: [
						{
							row: 1,
							label: "Steuern und ähnliche Abgaben",
							sign: 1,
							feeds: 10,
							amounts: [12_300_000, 12_600_000],
						},
						{
							row: 2,
							label: "Zuwendungen und allgemeine Umlagen",
							sign: 1,
							feeds: 10,
							amounts: [8_200_000, 8_200_000],
						},
						{
							row: 11,
							label: "Personalaufwendungen",
							sign: -1,
							feeds: 17,
							amounts: [10_000_000, 9_900_000],
						},
						{
							row: 13,
							label: "Aufwendungen für Sach- und Dienstleistungen",
							sign: -1,
							feeds: 17,
							amounts: [10_000_000, 10_000_000],
						},
					],
					financial: [],
					checks: { previous_year: null, plan_comparisons: [] },
				},
				null,
				"\t",
			),
			"utf8",
		);

		// Add accounts summary for 2026 in 999990000000.json and recompute years
		const budgetPath = `${arsDir}.json`;
		const budget = JSON.parse(await readFile(budgetPath, "utf8"));
		const accMap = new Map([
			[
				2026,
				{
					sha256: accSha,
					totals: { fiscal_year: 2026, role: "actual", income: 20_800_000, expenses: 19_900_000, result: 900_000 },
					updated_plan: { fiscal_year: 2026, role: "plan", income: 20_500_000, expenses: 20_000_000, result: 500_000 },
					financial: null,
				},
			],
		]);
		budget.years = computeFiscalYears(budget.plans, accMap);
		await writeFile(budgetPath, JSON.stringify(budget, null, "\t"), "utf8");

		await enrichApiDir(apiDir);
		runAstroBuild(apiDir, distDir);

		// On / and /en/, the ACTUAL card's plan-comparison lines must specifically name the supplemented 2026 plan
		// (review_2 F5: scoped inside data-overview-card="actual" so unrelated occurrences on the page cannot pass it).
		for (const [route, needle] of [
			["/", "inkl. 1. Nachtrag"],
			["/en/", "incl. 1st supplement"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const actualCard =
				html.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			assert.ok(actualCard.length > 0, `${route}: expected actual-year overview card`);
			const resultDiff = actualCard.match(/<p\b[^>]*data-card-result-diff[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			const expenseDiff = actualCard.match(/<p\b[^>]*data-card-diff[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(
				resultDiff.includes(needle),
				`${route}: actual-card result comparison line must specifically name "${needle}"`,
			);
			assert.ok(
				expenseDiff.includes(needle),
				`${route}: actual-card expense comparison line must specifically name "${needle}"`,
			);
		}
		// On /2026/ and /en/2026/, the plan-vs-actual comparison source label must specifically name the supplemented plan.
		for (const [route, needle] of [
			["/2026/", "Plan 2026 (inkl. 1. Nachtrag)"],
			["/en/2026/", "Plan 2026 (incl. 1st supplement)"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const cmpSources = [...html.matchAll(/<span\b[^>]*data-compare-source[^>]*>([\s\S]*?)<\/span>/gi)].map((m) =>
				stripTags(m[1]),
			);
			assert.ok(
				cmpSources.some((src) => src.includes(needle)),
				`${route}: plan-vs-actual comparison source must specifically name "${needle}" (got ${JSON.stringify(cmpSources)})`,
			);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("F2 (null line page on income-kind and items-topic views): provenance and source lines say 'berechnet aus den Produkten' / 'calculated from the products'", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-null-page-"));
	try {
		const apiDir = path.join(tmpRoot, "api");
		const distDir = path.join(tmpRoot, "dist");
		await cp(fixtureTaxesApiRoot, apiDir, { recursive: true });

		// Set page: null on every line of the 6.1.1 general-finance unit in 2026 (simulating a computed upper unit).
		const taxUnitPath = path.join(apiDir, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json");
		const taxUnit = JSON.parse(await readFile(taxUnitPath, "utf8"));
		for (const tbl of taxUnit.tables) {
			tbl.pages = [];
			for (const line of tbl.lines) {
				line.page = null;
			}
		}
		await writeFile(taxUnitPath, JSON.stringify(taxUnit, null, "\t"), "utf8");

		const topicsFile = path.join(tmpRoot, "topics.toml");
		await writeFile(
			topicsFile,
			[
				"[[topics]]",
				'id = "steuern"',
				'name_de = "Steuern"',
				'name_en = "Taxes"',
				'description_de = "Wichtigste Steuerarten."',
				'description_en = "Main municipal taxes."',
				'measure = "income"',
				'synonyms_de = ["Grundsteuer", "Gewerbesteuer"]',
				'synonyms_en = ["property tax", "trade tax"]',
				'codes = ["6.1.1"]',
				"unit_names = []",
				'items = ["Grundsteuer", "Gewerbesteuer"]',
				"items_group_rest = true",
				"",
			].join("\n"),
			"utf8",
		);

		await enrichApiDir(apiDir);
		runAstroBuild(apiDir, distDir, { HAUSHALT_TOPICS_FILE: topicsFile });

		for (const [route, expectedText] of [
			["/2026/einnahmen/steuern/", "berechnet aus den Produkten"],
			["/en/2026/income/taxes/", "calculated from the products"],
			["/2026/themen/steuern/", "berechnet aus den Produkten"],
			["/en/2026/topics/steuern/", "calculated from the products"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const prov = html.match(/<p\b[^>]*data-(?:income|topic)-provenance[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(
				stripTags(prov).includes(expectedText),
				`${route}: provenance line must say "${expectedText}" when all unit lines have page: null (got: "${stripTags(prov)}")`,
			);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("F3 & Req 1/7 (topics, directory, per-resident and /themen.json): supplemented 2026 emits topic/directory notices, in-force per-resident figures, and themen.json supplement: 1 (2025 omits all)", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-topics-"));
	try {
		const distDir = path.join(tmpRoot, "dist");
		const topicsFile = path.join(tmpRoot, "topics.toml");
		await writeFile(
			topicsFile,
			[
				"[[topics]]",
				'id = "verwaltung"',
				'name_de = "Verwaltung"',
				'name_en = "Administration"',
				'description_de = "Steuerung und Bürgerservice."',
				'description_en = "Management and citizen services."',
				'measure = "expenses"',
				'synonyms_de = ["Rathaus", "Bürgerbüro"]',
				'synonyms_en = ["town hall", "citizen office"]',
				'codes = ["1.1"]',
				"unit_names = []",
				"",
				"[[topics]]",
				'id = "schulen"',
				'name_de = "Schulen"',
				'name_en = "Schools"',
				'description_de = "Grundschulen und Schulverwaltung."',
				'description_en = "Primary schools and school administration."',
				'measure = "expenses"',
				'synonyms_de = ["Grundschule"]',
				'synonyms_en = ["primary school"]',
				'codes = ["2.1"]',
				"unit_names = []",
				"",
			].join("\n"),
			"utf8",
		);

		runAstroBuild(fixtureApiRoot, distDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			HAUSHALT_TOPICS_FILE: topicsFile,
		});

		// /themen.json: 2026 carries supplement: 1; 2025 omits supplement.
		const themenDoc = JSON.parse(await readFile(path.join(distDir, "themen.json"), "utf8"));
		assert.equal(themenDoc.topics.length, 2);
		for (const topic of themenDoc.topics) {
			const page2026 = topic.pages.find((p) => p.fiscal_year === 2026);
			const page2025 = topic.pages.find((p) => p.fiscal_year === 2025);
			assert.ok(page2026, `${topic.id}: expected 2026 page in /themen.json`);
			assert.equal(page2026.supplement, 1, `${topic.id}: 2026 page in /themen.json must carry supplement: 1`);
			assert.ok(page2025, `${topic.id}: expected 2025 page in /themen.json`);
			assert.equal(page2025.supplement, undefined, `${topic.id}: 2025 page in /themen.json must omit supplement`);
		}

		// Topic pages for 2026 carry notices above parts list and multi-year chart, plus per-resident figures from in-force totals (10,300 residents: 4.5M -> 437 €, 10.0M -> 971 €).
		for (const [route, expectedPerCapita] of [
			["/2026/themen/verwaltung/", "437"],
			["/en/2026/topics/verwaltung/", "437"],
			["/2026/themen/schulen/", "971"],
			["/en/2026/topics/schulen/", "971"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const partsNoticeIdx = html.indexOf('data-supplement-scope="topic-parts"');
			const bildIdx = html.indexOf('id="bild"');
			assert.ok(partsNoticeIdx > 0 && partsNoticeIdx < bildIdx, `${route}: notice must stand directly above #bild`);
			const yearsNoticeIdx = html.indexOf('data-supplement-scope="topic-years"');
			const yearsChartIdx = html.indexOf('class="years-chart');
			assert.ok(
				yearsNoticeIdx > 0 && yearsNoticeIdx < yearsChartIdx,
				`${route}: notice must stand directly above multi-year chart`,
			);
			const pcMatches = [...html.matchAll(/data-per-capita[^>]*>([^<]+)</g)].map((m) => m[1]);
			assert.ok(
				pcMatches.some((text) => text.includes(expectedPerCapita)),
				`${route}: per-resident figure must reflect in-force 2026 total (${expectedPerCapita}), got ${JSON.stringify(pcMatches)}`,
			);
		}

		// 2025 topic pages carry NO topic-parts supplement notice (unsupplemented plan year).
		for (const route of ["/2025/themen/verwaltung/", "/en/2025/topics/verwaltung/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.equal(
				html.includes('data-supplement-scope="topic-parts"'),
				false,
				`${route}: unsupplemented 2025 topic page must not render a topic-parts supplement notice`,
			);
		}

		// Directory pages: 2026 carries directory supplement notice linking to /{year}/nachtrag/; 2025 carries none.
		for (const [route, suppHref] of [
			["/2026/verzeichnis/", "/2026/nachtrag/"],
			["/en/2026/index/", "/en/2026/supplement/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.match(html, /data-supplement-scope="directory"/, `${route}: expected directory supplement notice`);
			assert.ok(html.includes(`href="${suppHref}"`), `${route}: directory notice must link to ${suppHref}`);
		}
		for (const route of ["/2025/verzeichnis/", "/en/2025/index/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.equal(html.includes("data-supplement-notice"), false, `${route}: 2025 directory must have no notice`);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Req 6 (computed whole-budget total): keeps 'berechnet' / 'calculated' and omits supplement #page= when derived: true", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-derived-total-"));
	try {
		const apiDir = path.join(tmpRoot, "api");
		const distDir = path.join(tmpRoot, "dist");
		await cp(fixtureApiRoot, apiDir, { recursive: true });

		// Mutate root financial 2026 in both lenses so it models a genuinely computed whole-budget total.
		for (const lens of ["task", "department"]) {
			const lensPath = path.join(apiDir, `v1/budget/999990000000/plans/2026/lenses/${lens}.json`);
			const lensDoc = JSON.parse(await readFile(lensPath, "utf8"));
			const fin2026 = lensDoc.nodes[0].financial.find((f) => f.fiscal_year === 2026 && f.role === "plan");
			fin2026.replaced.derived = true;
			fin2026.replaced.supplement_page = null;
			fin2026.replaced.page = null;
			await writeFile(lensPath, JSON.stringify(lensDoc, null, "\t"), "utf8");
		}

		await enrichApiDir(apiDir);
		runAstroBuild(apiDir, distDir);

		for (const [route, expectedWord] of [
			["/2026/nachtrag/", "berechnet"],
			["/en/2026/supplement/", "calculated"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const resultTbl = html.match(/<table\b[^>]*data-supplement-result-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			const finTbl = html.match(/<table\b[^>]*data-supplement-financial-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			assert.doesNotMatch(
				resultTbl,
				/berechnet|calculated|derived-badge/i,
				`${route}: printed whole-budget result rows must still omit "${expectedWord}"`,
			);
			assert.match(
				finTbl,
				new RegExp(`\\(${expectedWord}\\)`, "i"),
				`${route}: genuinely computed whole-budget financial rows must keep "(${expectedWord})"`,
			);
			const finSources = html.match(/<p\b[^>]*data-supplement-financial-sources[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(finSources.length > 0, `${route}: expected financial source line below table`);
			assert.doesNotMatch(
				finSources,
				/nachtrag-1-2026\.pdf#page=/i,
				`${route}: computed financial source line must not invent a supplement #page= link`,
			);
		}

		for (const [route, scope, expectedWord] of [
			["/2026/", "lens-investments", "berechnet"],
			["/en/2026/", "lens-investments", "calculated"],
			["/2026/investitionen/", "investments-summary", "berechnet"],
			["/en/2026/investments/", "investments-summary", "calculated"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const notice =
				html.match(new RegExp(`<div\\b[^>]*data-supplement-scope="${scope}"[^>]*>([\\s\\S]*?)<\\/div>`, "i"))?.[1] ??
				"";
			assert.ok(notice.length > 0, `${route}: expected notice scope="${scope}"`);
			assert.match(notice, new RegExp(expectedWord, "i"), `${route}: computed notice must say "${expectedWord}"`);
			assert.doesNotMatch(
				notice,
				/nachtrag-1-2026\.pdf#page=/i,
				`${route}: computed whole-budget financial notice must not invent a supplement #page= link`,
			);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Req 11 (supplement page sources & whole-budget unit rows): links supplement and original pages directly below both overall tables and clears 'berechnet'/'calculated' on gesamthaushalt", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-req11-sources-"));
	try {
		const apiDir = path.join(tmpRoot, "api");
		const distDir = path.join(tmpRoot, "dist");
		await cp(fixtureApiRoot, apiDir, { recursive: true });

		// Model real 2026: original overall financial plan has page: null (not read), and
		// department.json includes a gesamthaushalt unit node whose result and financial
		// totals carry printed supplement pages without derived (Req 5 + Req 10).
		for (const lens of ["task", "department"]) {
			const lensPath = path.join(apiDir, `v1/budget/999990000000/plans/2026/lenses/${lens}.json`);
			const lensDoc = JSON.parse(await readFile(lensPath, "utf8"));
			const rootFin = lensDoc.nodes[0].financial.find((f) => f.fiscal_year === 2026 && f.role === "plan");
			rootFin.replaced.page = null;
			if (lens === "department") {
				const root = lensDoc.nodes[0];
				const ghUnit = {
					id: "gesamthaushalt",
					parent: "root",
					kind: "unit",
					label: "Gesamthaushalt",
					code: null,
					unit: { slug: "gesamthaushalt", level: "Gesamthaushalt", key: null, name: "Gesamthaushalt" },
					figures: root.figures,
					financial: root.financial,
					kinds: root.kinds,
					financial_kinds: root.financial_kinds,
				};
				lensDoc.nodes.splice(1, 0, ghUnit);
			}
			await writeFile(lensPath, JSON.stringify(lensDoc, null, "\t"), "utf8");
		}
		const origDeptPath = path.join(apiDir, "v1/budget/999990000000/plans/2026/original/lenses/department.json");
		const origDeptDoc = JSON.parse(await readFile(origDeptPath, "utf8"));
		const origRoot = origDeptDoc.nodes[0];
		origDeptDoc.nodes.splice(1, 0, {
			id: "gesamthaushalt",
			parent: "root",
			kind: "unit",
			label: "Gesamthaushalt",
			code: null,
			unit: { slug: "gesamthaushalt", level: "Gesamthaushalt", key: null, name: "Gesamthaushalt" },
			figures: origRoot.figures,
			financial: origRoot.financial,
			kinds: origRoot.kinds,
			financial_kinds: origRoot.financial_kinds,
		});
		await writeFile(origDeptPath, JSON.stringify(origDeptDoc, null, "\t"), "utf8");

		const sampleUnitPath = path.join(apiDir, "v1/budget/999990000000/plans/2026/units/produktbudget-11101.json");
		const sampleUnit = JSON.parse(await readFile(sampleUnitPath, "utf8"));
		sampleUnit.unit = { slug: "gesamthaushalt", level: "Gesamthaushalt", key: null, name: "Gesamthaushalt" };
		await writeFile(
			path.join(apiDir, "v1/budget/999990000000/plans/2026/units/gesamthaushalt.json"),
			JSON.stringify(sampleUnit, null, "\t"),
			"utf8",
		);

		await enrichApiDir(apiDir);
		runAstroBuild(apiDir, distDir);

		for (const [route, suppPageRe, origPageRe, origNoPageLabel] of [
			["/2026/nachtrag/", /Seite 5/, /Seite 7/, "Haushaltsplan 2026 (example.invalid)"],
			["/en/2026/supplement/", /page 5/, /page 7/, "Budget plan 2026 (example.invalid)"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");

			// Result table source line appears directly after result table and links both documents with pages.
			const resTableIdx = html.indexOf("data-supplement-result-table");
			const resSrcIdx = html.indexOf("data-supplement-result-sources");
			const finSectionIdx = html.indexOf("data-supplement-financial-section");
			assert.ok(
				resTableIdx > 0 && resSrcIdx > resTableIdx && resSrcIdx < finSectionIdx,
				`${route}: result source line must appear directly below the overall result table`,
			);
			const resSrc = html.match(/<p\b[^>]*data-supplement-result-sources[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(
				resSrc.includes('href="https://example.invalid/musterstadt/nachtrag-1-2026.pdf#page=5"'),
				`${route}: result source line must link supplement page 5`,
			);
			assert.match(resSrc, suppPageRe, `${route}: result source line must name supplement page 5`);
			assert.ok(
				resSrc.includes('href="https://example.invalid/musterstadt/haushalt-2026.pdf#page=7"'),
				`${route}: result source line must link original page 7`,
			);
			assert.match(resSrc, origPageRe, `${route}: result source line must name original page 7`);

			// Financial table source line appears directly after financial table: supplement page 6,
			// original financial plan without #page= (since replaced.page is null).
			const finTableIdx = html.indexOf("data-supplement-financial-table");
			const finSrcIdx = html.indexOf("data-supplement-financial-sources");
			assert.ok(
				finTableIdx > 0 && finSrcIdx > finTableIdx,
				`${route}: financial source line must appear directly below the overall financial table`,
			);
			const finSrc = html.match(/<p\b[^>]*data-supplement-financial-sources[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(
				finSrc.includes('href="https://example.invalid/musterstadt/nachtrag-1-2026.pdf#page=6"'),
				`${route}: financial source line must link supplement page 6`,
			);
			assert.ok(
				finSrc.includes('href="https://example.invalid/musterstadt/haushalt-2026.pdf"') &&
					!finSrc.includes("haushalt-2026.pdf#page="),
				`${route}: financial source line must link original plan without #page= when page is null`,
			);
			assert.ok(
				finSrc.includes(origNoPageLabel),
				`${route}: financial source line must label original plan without a page`,
			);

			// Whole-budget unit rows (gesamthaushalt) in "Alle geänderten Einheiten" / "Every changed unit"
			// must not say "berechnet" / "calculated".
			const ghRows = [
				...html.matchAll(/<tr\b[^>]*data-supplement-unit-row="gesamthaushalt"[^>]*>([\s\S]*?)<\/tr>/gi),
			].map((m) => m[1]);
			assert.ok(ghRows.length >= 4, `${route}: expected result + financial rows for gesamthaushalt`);
			for (const rowHtml of ghRows) {
				assert.doesNotMatch(
					rowHtml,
					/berechnet|calculated|derived-badge/i,
					`${route}: gesamthaushalt row in changed units must not read "berechnet"/"calculated"`,
				);
			}
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("hh-supp-2025 Req 5 (two supplemented years, 2025 financial-only + annual accounts): plain-language summary, commitments, no notice on unchanged figures, multi-year notices & links", async () => {
	// 1. Unit check: buildMultiYearSupplementNotice names and links BOTH years when two years changed.
	const doc2025 = { ...SAMPLE_ORIG_DOC, plan_year: 2025, title: "Haushaltsplan 2025" };
	const supp2025 = {
		...SAMPLE_SUPP_REF,
		title: "1. Nachtragshaushalt 2025",
		official_url: "https://example.invalid/nachtrag-1-2025.pdf",
		sha256: "0000000000000000000000000000000000000000000000000000000000000025",
		source_date: "2025-07-01",
	};
	for (const [locale, expectedYears, href26, href25] of [
		["de", "2026 und 2025", "/2026/nachtrag/", "/2025/nachtrag/"],
		["en", "2026 and 2025", "/en/2026/supplement/", "/en/2025/supplement/"],
	]) {
		const multi = buildMultiYearSupplementNotice(
			[
				{
					fiscalYear: 2026,
					planYear: 2026,
					originalDoc: SAMPLE_ORIG_DOC,
					supplements: [SAMPLE_SUPP_REF],
					supplementNumber: 1,
					inForce: 4_688_000,
					original: 14_084_100,
					label: locale === "de" ? "Auszahlungen für Investitionen" : "Investment payments",
				},
				{
					fiscalYear: 2025,
					planYear: 2025,
					originalDoc: doc2025,
					supplements: [supp2025],
					supplementNumber: 1,
					inForce: 4_692_200,
					original: 4_759_800,
					label: locale === "de" ? "Auszahlungen für Investitionen" : "Investment payments",
				},
			],
			locale,
		);
		assert.ok(multi, `${locale}: expected multi-year notice`);
		assert.ok(multi.lead.includes(expectedYears), `${locale}: lead must name both years (${multi.lead})`);
		const hrefs = multi.links.map((l) => l.href);
		assert.ok(hrefs.includes(href26), `${locale}: must link ${href26}`);
		assert.ok(hrefs.includes(href25), `${locale}: must link ${href25}`);
	}

	// 2. Built site with TWO supplemented years:
	//    - 2026: result + financial supplement (existing fixture)
	//    - 2025: financial-only supplement (no result change; investments & borrowing -67,600 EUR,
	//            commitment authorisations +1,097,700 EUR) PLUS annual accounts 2025 released.
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-two-years-"));
	try {
		const apiDir = path.join(tmpRoot, "api");
		const distDir = path.join(tmpRoot, "dist");
		await cp(fixtureApiRoot, apiDir, { recursive: true });

		const ars = "999990000000";
		const supp25Sha = "e3c87d558f373297ab0acc70d8bff8becbb862b8e68f217d558f8522791a6f61";
		const acc25Sha = "aaaa000000000000000000000000000000000000000000000000000000002025";
		const supp25Ref = {
			number: 1,
			title: "1. Nachtragshaushalt 2025",
			official_url: "https://example.invalid/musterstadt/nachtrag-1-2025.pdf",
			sha256: supp25Sha,
			pages: 48,
			source_date: "2025-07-01",
		};

		// Update documents.json with Supplement 1 2025 and Annual Accounts 2025.
		const docsPath = path.join(apiDir, `v1/budget/${ars}/documents.json`);
		const docsDoc = JSON.parse(await readFile(docsPath, "utf8"));
		const plan25OrigDoc = docsDoc.documents.find((d) => d.plan_year === 2025 && d.kind === "budget_plan");
		docsDoc.documents.push(
			{
				plan_year: 2025,
				kind: "supplementary_budget",
				title: supp25Ref.title,
				official_url: supp25Ref.official_url,
				sha256: supp25Sha,
				pages: 48,
				fetched_at: "2025-07-02T08:00:00Z",
				tables: 14,
				held_back: 0,
				held_back_tables: [],
				corrections: [],
				supplement: 1,
				source_date: "2025-07-01",
			},
			{
				plan_year: 2025,
				kind: "annual_accounts",
				title: "Jahresabschluss 2025",
				official_url: "https://example.invalid/musterstadt/jahresabschluss-2025.pdf",
				sha256: acc25Sha,
				pages: 90,
				fetched_at: "2026-06-01T08:00:00Z",
				tables: 2,
				held_back: 0,
				held_back_tables: [],
				corrections: [],
			},
		);
		await writeFile(docsPath, JSON.stringify(docsDoc, null, "\t"), "utf8");

		// Write accounts/2025.json so 2025 shows its actual result from annual accounts first.
		await mkdir(path.join(apiDir, `v1/budget/${ars}/accounts`), { recursive: true });
		const acc25Payload = {
			release: docsDoc.release,
			area: docsDoc.area,
			fiscal_year: 2025,
			document: docsDoc.documents.find((d) => d.sha256 === acc25Sha),
			columns: [
				{ column: 4, kind: "result", role: "actual", fiscal_year: 2024 },
				{ column: 5, kind: "plan", role: "updated_plan", fiscal_year: 2025 },
				{ column: 6, kind: "result", role: "actual", fiscal_year: 2025 },
			],
			result: [
				{
					row: 1,
					label: "Steuern und ähnliche Abgaben",
					sign: 1,
					feeds: 10,
					amounts: [18_500_000, 19_000_000, 19_200_000],
				},
				{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 17, amounts: [18_600_000, 19_300_000, 19_100_000] },
			],
			financial: [
				{
					row: 29,
					label: "Auszahlungen bewegliches Anlagevermögen",
					sign: -1,
					feeds: 34,
					amounts: [400_000, 332_400, 310_000],
				},
				{
					row: 37,
					label: "Aufnahme von Krediten für Investitionen",
					sign: 1,
					feeds: 43,
					amounts: [400_000, 332_400, 310_000],
				},
			],
			checks: { previous_year: null, plan_comparisons: [] },
		};
		await writeFile(
			path.join(apiDir, `v1/budget/${ars}/accounts/2025.json`),
			JSON.stringify(acc25Payload, null, "\t"),
			"utf8",
		);

		// Snapshot original 2025 plan & lenses BEFORE applying the financial-only 2025 supplement.
		const plan25Path = path.join(apiDir, `v1/budget/${ars}/plans/2025.json`);
		const plan25Orig = JSON.parse(await readFile(plan25Path, "utf8"));
		await mkdir(path.join(apiDir, `v1/budget/${ars}/plans/2025/original/lenses`), { recursive: true });
		await writeFile(
			path.join(apiDir, `v1/budget/${ars}/plans/2025/original.json`),
			JSON.stringify(plan25Orig, null, "\t"),
			"utf8",
		);

		// Attach supplement metadata to Plan 2025 (result totals unchanged -> NO replaced on totals!).
		const plan25Supp = structuredClone(plan25Orig);
		plan25Supp.supplements = [supp25Ref];
		await writeFile(plan25Path, JSON.stringify(plan25Supp, null, "\t"), "utf8");

		for (const lens of ["task", "department"]) {
			const lensPath = path.join(apiDir, `v1/budget/${ars}/plans/2025/lenses/${lens}.json`);
			const origLens = JSON.parse(await readFile(lensPath, "utf8"));
			// Ensure baseline 2025 financial & commitment columns exist on original 2025 lens.
			for (const node of origLens.nodes) {
				if (node.kind === "root") {
					node.financial = [
						{
							fiscal_year: 2025,
							role: "plan",
							operating_in: 16_200_000,
							operating_out: 16_000_000,
							operating: 200_000,
							investing_in: 0,
							investing_out: 400_000,
							investing: -400_000,
							balance: -200_000,
							borrowing: 400_000,
							repayment: 100_000,
						},
						{
							fiscal_year: null,
							role: "commitment",
							operating_in: 0,
							operating_out: 0,
							operating: 0,
							investing_in: 0,
							investing_out: 12_001_700,
							investing: -12_001_700,
							balance: -12_001_700,
							borrowing: 0,
							repayment: 0,
						},
					];
				} else if (node.unit?.slug === "produktbudget-11101") {
					node.financial = [
						{
							fiscal_year: 2025,
							role: "plan",
							operating_in: 800_000,
							operating_out: 3_900_000,
							operating: -3_100_000,
							investing_in: 0,
							investing_out: 166_500,
							investing: -166_500,
							balance: -3_266_500,
							borrowing: 0,
							repayment: 0,
						},
						{
							fiscal_year: null,
							role: "commitment",
							operating_in: 0,
							operating_out: 0,
							operating: 0,
							investing_in: 0,
							investing_out: 0,
							investing: 0,
							balance: 0,
							borrowing: 0,
							repayment: 0,
						},
					];
				} else if (node.unit?.slug === "produktbudget-21101") {
					node.financial = [
						{
							fiscal_year: 2025,
							role: "plan",
							operating_in: 0,
							operating_out: 0,
							operating: 0,
							investing_in: 0,
							investing_out: 233_500,
							investing: -233_500,
							balance: -233_500,
							borrowing: 0,
							repayment: 0,
						},
						{
							fiscal_year: null,
							role: "commitment",
							operating_in: 0,
							operating_out: 0,
							operating: 0,
							investing_in: 0,
							investing_out: 0,
							investing: 0,
							balance: 0,
							borrowing: 0,
							repayment: 0,
						},
					];
				}
			}
			await writeFile(
				path.join(apiDir, `v1/budget/${ars}/plans/2025/original/lenses/${lens}.json`),
				JSON.stringify(origLens, null, "\t"),
				"utf8",
			);

			const suppLens = structuredClone(origLens);
			for (const node of suppLens.nodes) {
				if (!node.financial) continue;
				const fin25 = node.financial.find((f) => f.fiscal_year === 2025 && f.role === "plan");
				const comm25 = node.financial.find((f) => f.fiscal_year === null && f.role === "commitment");
				if (node.kind === "root" && fin25 && comm25) {
					const oldInvOut = fin25.investing_out ?? 400_000;
					const oldBor = fin25.borrowing ?? 400_000;
					const oldInv = fin25.investing ?? -oldInvOut;
					const oldBal = fin25.balance ?? -oldInvOut;
					fin25.replaced = {
						operating_in: fin25.operating_in,
						operating_out: fin25.operating_out,
						operating: fin25.operating,
						investing_in: fin25.investing_in,
						investing_out: oldInvOut,
						investing: oldInv,
						balance: oldBal,
						borrowing: oldBor,
						repayment: fin25.repayment,
						document_sha256: plan25OrigDoc.sha256,
						page: null,
						supplement: 1,
						supplement_document_sha256: supp25Sha,
						supplement_page: 20,
					};
					fin25.investing_out = oldInvOut - 67_600;
					fin25.investing = oldInv + 67_600;
					fin25.balance = oldBal + 67_600;
					fin25.borrowing = oldBor - 67_600;

					comm25.replaced = {
						operating_in: 0,
						operating_out: 0,
						operating: 0,
						investing_in: 0,
						investing_out: 12_001_700,
						investing: -12_001_700,
						balance: -12_001_700,
						borrowing: 0,
						repayment: 0,
						document_sha256: plan25OrigDoc.sha256,
						page: null,
						supplement: 1,
						supplement_document_sha256: supp25Sha,
						supplement_page: null,
						derived: true,
					};
					comm25.investing_out = 13_099_400;
					comm25.investing = -13_099_400;
					comm25.balance = -13_099_400;
				} else if (node.unit?.slug === "produktbudget-11101" && comm25) {
					// Commitment-only change (+150,000 EUR, like DMS in 1201).
					comm25.replaced = {
						operating_in: 0,
						operating_out: 0,
						operating: 0,
						investing_in: 0,
						investing_out: 0,
						investing: 0,
						balance: 0,
						borrowing: 0,
						repayment: 0,
						document_sha256: plan25OrigDoc.sha256,
						page: 110,
						supplement: 1,
						supplement_document_sha256: supp25Sha,
						supplement_page: 30,
					};
					comm25.investing_out = 150_000;
					comm25.investing = -150_000;
					comm25.balance = -150_000;
				} else if (node.unit?.slug === "produktbudget-21101" && fin25 && comm25) {
					// Investment (-67,600) + commitment (+947,700) change (like Fire in 8101).
					const oldInvOut = fin25.investing_out ?? 233_500;
					const oldInv = fin25.investing ?? -oldInvOut;
					const oldBal = fin25.balance ?? -oldInvOut;
					fin25.replaced = {
						operating_in: fin25.operating_in,
						operating_out: fin25.operating_out,
						operating: fin25.operating,
						investing_in: fin25.investing_in,
						investing_out: oldInvOut,
						investing: oldInv,
						balance: oldBal,
						borrowing: fin25.borrowing,
						repayment: fin25.repayment,
						document_sha256: plan25OrigDoc.sha256,
						page: 379,
						supplement: 1,
						supplement_document_sha256: supp25Sha,
						supplement_page: 47,
					};
					fin25.investing_out = oldInvOut - 67_600;
					fin25.investing = oldInv + 67_600;
					fin25.balance = oldBal + 67_600;

					comm25.replaced = {
						operating_in: 0,
						operating_out: 0,
						operating: 0,
						investing_in: 0,
						investing_out: 0,
						investing: 0,
						balance: 0,
						borrowing: 0,
						repayment: 0,
						document_sha256: plan25OrigDoc.sha256,
						page: 379,
						supplement: 1,
						supplement_document_sha256: supp25Sha,
						supplement_page: 47,
					};
					comm25.investing_out = 947_700;
					comm25.investing = -947_700;
					comm25.balance = -947_700;
				}
			}
			await writeFile(lensPath, JSON.stringify(suppLens, null, "\t"), "utf8");
		}

		// Update budget.json: Plan 2025 carries supplements, AND 2025 carries annual accounts.
		const budgetPath = path.join(apiDir, `v1/budget/${ars}.json`);
		const budgetDoc = JSON.parse(await readFile(budgetPath, "utf8"));
		const plan25Summary = budgetDoc.plans.find((p) => p.plan_year === 2025);
		plan25Summary.supplements = [supp25Ref];
		budgetDoc.years = computeFiscalYears(budgetDoc.plans);
		const y25 = budgetDoc.years.find((y) => y.fiscal_year === 2025);
		y25.status = "actual";
		y25.accounts = {
			sha256: acc25Sha,
			totals: { fiscal_year: 2025, role: "actual", income: 19_200_000, expenses: 19_100_000, result: 100_000 },
			updated_plan: { fiscal_year: 2025, role: "plan", income: 19_000_000, expenses: 19_300_000, result: -300_000 },
			financial: {
				fiscal_year: 2025,
				role: "actual",
				operating_in: 19_200_000,
				operating_out: 19_100_000,
				operating: 100_000,
				investing_in: 0,
				investing_out: 310_000,
				investing: -310_000,
				balance: -210_000,
				borrowing: 310_000,
				repayment: 100_000,
			},
		};
		await writeFile(budgetPath, JSON.stringify(budgetDoc, null, "\t"), "utf8");

		await enrichApiDir(apiDir);
		runAstroBuild(apiDir, distDir, { BEVOELKERUNG_API_DIR: popFixtureApiRoot });

		// A. /2025/nachtrag/ and /en/2025/supplement/ exist and explain the financial-only supplement cleanly.
		for (const [locale, route, expectedSummary, otherYearHref] of [
			[
				"de",
				"/2025/nachtrag/",
				"Einnahmen und Ausgaben bleiben gleich; geändert sind Investitionen",
				"/2026/nachtrag/",
			],
			["en", "/en/2025/supplement/", "Income and expenses remain unchanged; investments", "/en/2026/supplement/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const text = stripTags(html);
			assert.ok(text.includes(expectedSummary), `${route}: must state plain-language summary "${expectedSummary}"`);
			assert.equal(
				html.includes("data-supplement-result-table"),
				false,
				`${route}: unchanged result plan must NOT render a before/after diff table`,
			);
			assert.match(html, /data-supplement-result-unchanged/, `${route}: must state unchanged result totals in prose`);
			assert.match(html, /data-supplement-financial-table/, `${route}: must show overall financial before/after table`);
			assert.match(html, /data-supplement-commitment-table/, `${route}: must show commitment authorisations table`);
			assert.match(html, /data-supplement-units-table/, `${route}: must show changed units table`);
			assert.ok(
				html.includes('data-supplement-unit-row="produktbudget-21101"'),
				`${route}: investment+commitment unit must appear in changed units`,
			);
			assert.ok(
				html.includes('data-supplement-unit-row="produktbudget-11101"'),
				`${route}: commitment-only unit must appear in changed units`,
			);
			assert.ok(html.includes(`href="${otherYearHref}"`), `${route}: year menu must reach ${otherYearHref}`);
			// The year has annual accounts, yet this page compares two plans: its note must not say "actual".
			const planned = locale === "de" ? "Geplant. Diese Seite vergleicht" : "Planned. This page compares";
			assert.ok(text.includes(planned), `${route}: the basis note must say that the page shows the plan`);
			assert.ok(
				!/Tatsächlich\. Für diese Ebene|Actual\. /.test(text),
				`${route}: the basis note must not call plan figures actual`,
			);
		}

		// B. /2025/ shows annual accounts first with ZERO supplement notices/tags/labels disturbing it.
		for (const [route, tag] of [
			["/2025/", "inkl. 1. Nachtrag"],
			["/en/2025/", "incl. 1st supplement"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.equal(
				html.includes("data-supplement-notice"),
				false,
				`${route}: annual-accounts 2025 must have no supplement notice`,
			);
			assert.equal(
				html.includes("data-supplement-original"),
				false,
				`${route}: annual-accounts 2025 must have no "ursprünglich" line`,
			);
			assert.equal(
				html.includes("data-supplement-tag"),
				false,
				`${route}: annual-accounts 2025 must have no supplement tag`,
			);
			assert.equal(
				html.includes(tag),
				false,
				`${route}: annual-accounts 2025 must not label unchanged 2025 result plan with "${tag}"`,
			);
		}

		// C. /2025/plan/ has unchanged result totals -> NO "ursprünglich", NO "inkl. 1. Nachtrag" on TotalsStrip,
		//    NO notice above result picture/flow/explain, while InvestmentsSummary DOES show its supplement notice!
		for (const route of ["/2025/plan/", "/en/2025/plan/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const strip = html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
			assert.equal(
				strip.includes("data-supplement-original"),
				false,
				`${route}: unchanged TotalsStrip must have no "ursprünglich"`,
			);
			assert.equal(
				strip.includes("data-supplement-tag"),
				false,
				`${route}: unchanged TotalsStrip must have no supplement tag`,
			);
			assert.equal(
				html.includes('data-supplement-scope="lens-entry"'),
				false,
				`${route}: unchanged result picture must have no notice`,
			);
			assert.equal(
				html.includes('data-supplement-scope="lens-flow"'),
				false,
				`${route}: unchanged flow must have no notice`,
			);
			assert.match(
				html,
				/data-supplement-scope="lens-investments"/,
				`${route}: changed investments section must carry its notice`,
			);
		}

		// D. /2025/verzeichnis/ and /en/2025/index/ have unchanged result figures -> ZERO supplement notice.
		for (const route of ["/2025/verzeichnis/", "/en/2025/index/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.equal(
				html.includes("data-supplement-notice"),
				false,
				`${route}: unchanged 2025 directory must have no notice`,
			);
		}

		// E. Start page / and /en/: 2025 annual-accounts card stays clean (no "inkl. 1. Nachtrag"), while 2026 plan card keeps it.
		for (const [route, tag] of [
			["/", "inkl. 1. Nachtrag"],
			["/en/", "incl. 1st supplement"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const actualCard =
				html.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			assert.equal(
				actualCard.includes(tag),
				false,
				`${route}: 2025 annual-accounts card must not show "${tag}" when 2025 result was unchanged`,
			);
			const planCard = html.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			assert.ok(planCard.includes(tag), `${route}: 2026 plan card must still show "${tag}"`);
		}

		// F. /verlauf/aufgabe/ investments trend notice must NOT cite 2025 (2025 displayed bar is annual accounts, not plan),
		//    and trend source lines (review 1 L5) must NOT label Plan 2025 as "inkl. 1. Nachtrag" when 2025 result figures did not change.
		const trendHtml = await readFile(routeToDistFile(distDir, "/verlauf/aufgabe/"), "utf8");
		const trendInvNotice =
			trendHtml.match(/<div\b[^>]*data-supplement-scope="trend-investments"[^>]*>[\s\S]*?<\/div>/i)?.[0] ?? "";
		assert.ok(
			trendInvNotice.includes("/2026/nachtrag/"),
			"/verlauf/aufgabe/: trend-investments notice must link /2026/nachtrag/",
		);
		assert.equal(
			trendInvNotice.includes("/2025/nachtrag/"),
			false,
			"/verlauf/aufgabe/: trend-investments notice must not cite 2025 when 2025 is shown from annual accounts",
		);
		for (const route of ["/verlauf/aufgabe/", "/verlauf/aufgabe/area-1/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const text = stripTags(html);
			assert.ok(
				text.includes("Plan 2026 (inkl. 1. Nachtrag)"),
				`${route}: trend source line must keep "Plan 2026 (inkl. 1. Nachtrag)" for changed 2026 result figures`,
			);
			assert.equal(
				text.includes("Plan 2025 (inkl. 1. Nachtrag)"),
				false,
				`${route}: trend source line must not label unchanged 2025 result figures as "Plan 2025 (inkl. 1. Nachtrag)"`,
			);
		}

		// G. /daten/, /methode/, and /llms.txt list BOTH 2026 and 2025 supplement pages.
		for (const route of ["/daten/", "/methode/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.ok(html.includes('href="/2026/nachtrag/"'), `${route}: must link /2026/nachtrag/`);
			assert.ok(html.includes('href="/2025/nachtrag/"'), `${route}: must link /2025/nachtrag/`);
		}
		const llms = await readFile(path.join(distDir, "llms.txt"), "utf8");
		assert.ok(
			llms.includes("/2026/nachtrag/") && llms.includes("/2025/nachtrag/"),
			"llms.txt must list both DE supplement pages",
		);
		assert.ok(
			llms.includes("/en/2026/supplement/") && llms.includes("/en/2025/supplement/"),
			"llms.txt must list both EN supplement pages",
		);
		assert.ok(
			llms.includes("/plans/2026/original") && llms.includes("/plans/2025/original"),
			"llms.txt must list both years' original API endpoints",
		);

		// H. Multi-year supplement notice with TWO distinct supplemented years names both years and links both pages.
		const origDoc25 = {
			sha256: plan25OrigDoc.sha256,
			kind: "budget_plan",
			plan_year: 2025,
			title: "Haushaltsplan 2025",
			official_url: "https://example.invalid/plan-2025.pdf",
			pages: 410,
			tables_read: 50,
			tables_held_back: 0,
		};
		const origDoc26 = {
			sha256: "0000000000000000000000000000000000000000000000000000000000000001",
			kind: "budget_plan",
			plan_year: 2026,
			title: "Haushaltsplan 2026",
			official_url: "https://example.invalid/plan-2026.pdf",
			pages: 420,
			tables_read: 52,
			tables_held_back: 0,
		};
		const supp26Ref = {
			number: 1,
			sha256: "0000000000000000000000000000000000000000000000000000000000000003",
			title: "1. Nachtragshaushaltsplan 2026",
			official_url: "https://example.invalid/nachtrag-2026.pdf",
			pages: 100,
			source_date: "2026-06-15",
		};
		const multiEntries = [
			{
				fiscalYear: 2025,
				planYear: 2025,
				originalDoc: origDoc25,
				supplements: [supp25Ref],
				supplementNumber: 1,
				inForce: 332_400,
				original: 400_000,
				label: "Investitionsauszahlungen",
			},
			{
				fiscalYear: 2026,
				planYear: 2026,
				originalDoc: origDoc26,
				supplements: [supp26Ref],
				supplementNumber: 1,
				inForce: 500_000,
				original: 600_000,
				label: "Investitionsauszahlungen",
			},
		];
		const multiDe = buildMultiYearSupplementNotice(multiEntries, "de");
		assert.ok(
			multiDe?.lead.includes("2026") && multiDe.lead.includes("2025"),
			"DE multi-year notice must name both 2026 and 2025",
		);
		assert.deepEqual(
			multiDe.links.map((l) => l.href),
			["/2026/nachtrag/", "/2025/nachtrag/"],
			"DE multi-year notice must link both /2026/nachtrag/ and /2025/nachtrag/",
		);
		const multiEn = buildMultiYearSupplementNotice(multiEntries, "en");
		assert.ok(
			multiEn?.lead.includes("2026") && multiEn.lead.includes("2025"),
			"EN multi-year notice must name both 2026 and 2025",
		);
		assert.deepEqual(
			multiEn.links.map((l) => l.href),
			["/en/2026/supplement/", "/en/2025/supplement/"],
			"EN multi-year notice must link both /en/2026/supplement/ and /en/2025/supplement/",
		);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Review 1 Req 2: formatSupplementPageModel surfaces a notice from planSummary.check when derived", async () => {
	const fixtureSupps = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/supplements.json"), "utf8"),
	);
	const basePlan = fixtureSupps.plans[0];
	assert.ok(basePlan, "fixture must contain a supplemented plan");

	const verifiedModel = formatSupplementPageModel(basePlan, "de");
	assert.equal(verifiedModel.checkStatus, "verified");
	assert.equal(verifiedModel.checkNotice, null, "verified supplement must show no derived-check notice");

	const derivedPlan = {
		...basePlan,
		check: {
			...basePlan.check,
			status: "derived",
			commitment_status: "derived",
			derived_units_count: 1,
		},
	};
	const derivedDe = formatSupplementPageModel(derivedPlan, "de");
	assert.equal(derivedDe.checkStatus, "derived");
	assert.ok(
		typeof derivedDe.checkNotice === "string" && derivedDe.checkNotice.includes("1 von 2"),
		"DE derived supplement must surface checkNotice naming derived unit count",
	);
	const derivedEn = formatSupplementPageModel(derivedPlan, "en");
	assert.equal(derivedEn.checkStatus, "derived");
	assert.ok(
		typeof derivedEn.checkNotice === "string" && derivedEn.checkNotice.includes("1 of 2"),
		"EN derived supplement must surface checkNotice naming derived unit count",
	);
});

test("Review 2 L1: derived checkNotice states exact derived sections and credits the release, never portal or products", async () => {
	const fixtureSupps = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/supplements.json"), "utf8"),
	);
	const basePlan = fixtureSupps.plans[0];
	assert.ok(basePlan, "fixture must contain a supplemented plan");

	// Case 1: derived units only (e.g. a unit without child products) — must not mention portal,
	// products, overall totals, or "oder"/"or".
	const unitsOnlyPlan = {
		...basePlan,
		check: {
			...basePlan.check,
			status: "derived",
			result_overall_status: "verified",
			financial_overall_status: "verified",
			commitment_status: "unchanged",
			changed_units_count: 2,
			derived_units_count: 1,
		},
	};
	const uDe = formatSupplementPageModel(unitsOnlyPlan, "de").checkNotice ?? "";
	const uEn = formatSupplementPageModel(unitsOnlyPlan, "en").checkNotice ?? "";
	assert.ok(uDe.includes("1 von 2"), `DE units-only notice should name 1 von 2, got: ${uDe}`);
	assert.ok(uDe.includes("Veröffentlichung"), `DE notice must credit release, got: ${uDe}`);
	assert.ok(!/portal/i.test(uDe), `DE notice must not credit portal, got: ${uDe}`);
	assert.ok(!/produkt/i.test(uDe), `DE notice must not claim sum of products, got: ${uDe}`);
	assert.ok(!/\boder\b/i.test(uDe), `DE notice must not leave open with 'oder', got: ${uDe}`);
	assert.ok(!/Verpflichtungsermächtigungen/i.test(uDe), `DE units-only must not name commitments: ${uDe}`);
	assert.ok(uEn.includes("1 of 2"), `EN units-only notice should name 1 of 2, got: ${uEn}`);
	assert.ok(uEn.includes("release"), `EN notice must credit release, got: ${uEn}`);
	assert.ok(!/portal/i.test(uEn), `EN notice must not credit portal, got: ${uEn}`);
	assert.ok(!/product/i.test(uEn), `EN notice must not claim sum of products, got: ${uEn}`);
	assert.ok(!/\bor\b/i.test(uEn), `EN notice must not leave open with 'or', got: ${uEn}`);

	// Case 2: commitments + units derived (Malente 2025/2026 shape).
	const commAndUnitsPlan = {
		...basePlan,
		check: {
			...basePlan.check,
			status: "derived",
			result_overall_status: "unchanged",
			financial_overall_status: "verified",
			commitment_status: "derived",
			changed_units_count: 6,
			derived_units_count: 3,
		},
	};
	const cuDe = formatSupplementPageModel(commAndUnitsPlan, "de").checkNotice ?? "";
	const cuEn = formatSupplementPageModel(commAndUnitsPlan, "en").checkNotice ?? "";
	assert.ok(cuDe.includes("Verpflichtungsermächtigungen") && cuDe.includes("3 von 6"), `DE: ${cuDe}`);
	assert.ok(!/Gesamtergebnisplan|Gesamtfinanzplan/.test(cuDe), `DE must not claim printed plans are derived: ${cuDe}`);
	assert.ok(cuEn.includes("commitment authorisations") && cuEn.includes("3 of 6"), `EN: ${cuEn}`);
	assert.ok(!/overall result plan|overall financial plan/i.test(cuEn), `EN: ${cuEn}`);

	// Case 3: overall result plan derived only (0 derived units).
	const overallOnlyPlan = {
		...basePlan,
		check: {
			...basePlan.check,
			status: "derived",
			result_overall_status: "derived",
			financial_overall_status: "verified",
			commitment_status: "unchanged",
			changed_units_count: 4,
			derived_units_count: 0,
		},
	};
	const oDe = formatSupplementPageModel(overallOnlyPlan, "de").checkNotice ?? "";
	const oEn = formatSupplementPageModel(overallOnlyPlan, "en").checkNotice ?? "";
	assert.ok(oDe.includes("Gesamtergebnisplan"), `DE overall-only: ${oDe}`);
	assert.ok(!/Einheiten/.test(oDe), `DE overall-only must not name units: ${oDe}`);
	assert.ok(oEn.includes("overall result plan"), `EN overall-only: ${oEn}`);
	assert.ok(!/units/i.test(oEn), `EN overall-only must not name units: ${oEn}`);
});

test("derived checkNotice says what the release calculated, never what the supplement does not print", async () => {
	const fixtureSupps = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/supplements.json"), "utf8"),
	);
	const basePlan = fixtureSupps.plans[0];
	const statuses = ["derived", "verified"];
	for (const result of statuses) {
		for (const financial of statuses) {
			for (const commitment of statuses) {
				for (const units of [0, 1]) {
					const check = {
						...basePlan.check,
						status: "derived",
						result_overall_status: result,
						financial_overall_status: financial,
						commitment_status: commitment,
						derived_units_count: units,
					};
					// "derived" only means that no table read held the figure: the statute may still print it.
					for (const [locale, claim] of [
						["de", /druckt|gedruckt/i],
						["en", /print/i],
					]) {
						const notice = formatSupplementPageModel({ ...basePlan, check }, locale).checkNotice ?? "";
						assert.ok(notice.length > 0, `${locale}: a derived check has a notice`);
						assert.ok(!claim.test(notice), `${locale}: ${notice}`);
					}
				}
			}
		}
	}
});
