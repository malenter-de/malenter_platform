// Tests for the hh-questions package:
// - Req 1 & 2: Static /fragen/ and /en/questions/ pages (no client-side script,
//   no FAQPage markup, intro <= 5 short sentences, ordered questions, figure
//   first + 1–2 short sentences < 20 words + 1 link, computed by the same
//   helpers as target pages with figure parity verified against built target
//   pages, no figure/year/unit code in copy, omitted when data absent).
// - Req 3: Honest no (5 gaps) from one single source shared by /fragen/ and
//   /methode/ ("Was noch fehlt").
// - Req 4: Discoverability in main nav (4th entry), footer, start page after
//   "Häufig gesucht" and below "KI fragen", empty directory search, /ki-fragen/
//   back-link, top/bottom of /fragen/, /404.html, and /llms.txt.
// - Req 5: Directory search with validated instance unit synonyms, non-unit
//   everyday words leading to /fragen/#<anchor>, and expanded zero-hit links.
// - Req 6 (M4): Quiet bridging line below result on area/group/unit pages where
//   income - expenses differs from printed result, naming only non-zero parts.
// - Req 7 (M3): Zero-throughout series on /statistik/ rendered as one plain
//   sentence (no chart, row kept in full table) + zero duplicate axis tick
//   labels on /statistik/ and /entwicklung/.
// - Req 8: Proven outside-core-budget note on 0 EUR unit pages only.
// - Live Chromium CDP + axe-core at 375 px & 1,280 px, light & dark, print.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { copy } from "../src/copy/index.ts";
import { questionIds, routes, topicRoute } from "../src/i18n/routes.ts";
import { preparePlanKindsModel } from "../src/lib/accounts-kinds.ts";
import {
	getColumnExpensesOrNull,
	getColumnFigureIndex,
	indexLensTree,
	selectOverviewHighlights,
} from "../src/lib/budget.ts";
import { buildDataGaps, DATA_GAP_IDS } from "../src/lib/data-gaps.ts";
import { validateUnitSynonymsAgainstTrees } from "../src/lib/directory.ts";
import {
	buildBarYTicks,
	buildCombinedTaxRates,
	deduplicateAxisTicks,
	isSeriesAllZero,
	selectNewestDebtPerResident,
} from "../src/lib/finance-stats.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatShare,
	formatSignedChange,
	formatSignedChangeExact,
} from "../src/lib/format.ts";
import {
	parseInstanceOutsideCoreBudgetNotes,
	parseInstanceUnitSynonyms,
	resolveOutsideCoreBudgetNote,
} from "../src/lib/instance-config.ts";
import { prepareInvestmentsSummaryModel, prepareInvestmentUnits } from "../src/lib/investments.ts";
import {
	buildDirectoryQuestionShortcuts,
	prepareQuestionsPageModel as rawPrepareQuestionsPageModel,
} from "../src/lib/questions.ts";
import { findKindBySlugEn } from "../src/lib/row-blocks.ts";
import { findTopicYear } from "../src/lib/topics.ts";
import { buildResultBridgeLine, prepareLevelExplorer } from "../src/lib/view-helpers.ts";
import { loadAxeCoreSource } from "./helpers/axe.mjs";
import { buildSiteCached, runAstroBuildRaw } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";
import { buildSyntheticFlow, buildSyntheticInvestments } from "./helpers/series.mjs";
import { buildSyntheticTopicsList } from "./helpers/topics.mjs";

function prepareQuestionsPageModel(input) {
	const highlights = selectOverviewHighlights(input.budget);
	const featured = highlights.featuredYear;
	const featuredPlanYear = featured.best.plan_year;
	const taskTrees = input.featuredTaskIndex ? { [featuredPlanYear]: input.featuredTaskIndex } : {};
	const featuredFlow =
		input.featuredFlow !== undefined
			? input.featuredFlow
			: buildSyntheticFlow({
					fiscalYear: featured.fiscal_year,
					fyEntry: featured,
					release: input.budget.release,
					area: input.budget.area,
					accountsPayload: input.featuredAccounts ?? null,
					taskTreesByPlanYear: taskTrees,
				});
	const featuredInvestments =
		input.featuredInvestments !== undefined
			? input.featuredInvestments
			: buildSyntheticInvestments({
					fiscalYear: featured.fiscal_year,
					fyEntry: featured,
					release: input.budget.release,
					area: input.budget.area,
					taskTreesByPlanYear: taskTrees,
				});
	const supplementedYear =
		input.supplementedYear && input.supplementedYear.investments === undefined
			? {
					...input.supplementedYear,
					investments: buildSyntheticInvestments({
						fiscalYear: input.supplementedYear.fiscalYear.fiscal_year,
						fyEntry: input.supplementedYear.fiscalYear,
						release: input.budget.release,
						area: input.budget.area,
						taskTreesByPlanYear: input.supplementedYear.taskIndex
							? { [input.supplementedYear.fiscalYear.best.plan_year]: input.supplementedYear.taskIndex }
							: {},
					}),
				}
			: input.supplementedYear;
	return rawPrepareQuestionsPageModel({
		...input,
		featuredFlow,
		featuredInvestments,
		supplementedYear,
	});
}

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const defaultFixtureApiRoot = path.join(__dirname, "fixture/api");
const taxesFixtureDir = path.join(__dirname, "fixture-taxes");
const taxesApiRoot = path.join(taxesFixtureDir, "api");
const popFixtureApiRoot = path.join(__dirname, "fixture/population/api");
const statsFixtureApiRoot = path.join(__dirname, "fixture/finanzstatistik/api");

/** Answers whose figures stand on two pages: per topic, debt and loans, administration and staff. */
const TWO_PAGE_QUESTION_IDS = new Set(["kitas-schulen", "schulden", "verwaltung-personal"]);
const NON_NUMERIC_QUESTION_IDS = new Set(["ruecklagen-gemeindewerke", "gemeindevergleich", "fehler-mitreden"]);

function readRootKindAmountBySlug(root, slugEn, col) {
	const kind = findKindBySlugEn(root.kinds ?? [], slugEn);
	if (!kind) return null;
	const idx = getColumnFigureIndex(root.figures, col);
	if (idx === -1) return null;
	const val = kind.amounts[idx];
	return typeof val === "number" ? val : null;
}

function extractFigureTokens(text) {
	// Match all euro amounts (DE "500 Tsd. €", "−978.900 €", EN "+€500 thousand", "€1,289")
	// and percentage amounts ("23,6 %", "600 %", "23.6%"), never swallowing a trailing sentence period.
	const num = "(?:\\d[\\d.,]*\\d|\\d)";
	const re = new RegExp(
		`(?:[+−-]?€${num}(?:\\s+(?:thousand|million|billion))?|[+−-]?${num}(?:\\s+(?:Mio\\.|Mrd\\.|Tsd\\.))?\\s*€|${num}\\s*%)`,
		"g",
	);
	return [...text.matchAll(re)].map((m) => m[0].replace(/\s+/g, " ").trim());
}

function routeToDistFile(distDir, route) {
	if (route === "/" || route === "") return path.join(distDir, "index.html");
	if (route.endsWith(".html") || route.endsWith(".txt") || route.endsWith(".xml")) {
		return path.join(distDir, route.replace(/^\/+/, ""));
	}
	return path.join(distDir, route.replace(/^\/+/, ""), "index.html");
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replace(/&nbsp;/g, "\u00a0")
		.replace(/&amp;/g, "&")
		.replace(/&ndash;/g, "–")
		.replace(/&#x2013;/g, "–")
		.replace(/&minus;/g, "−")
		.replace(/&#x2212;/g, "−")
		.replace(/&euro;/g, "€")
		.replace(/&lt;/g, "<")
		.replace(/&gt;/g, ">")
		.replace(/&#39;/g, "'")
		.replace(/&quot;/g, '"')
		.replace(/\s+/g, " ")
		.trim();
}

function splitSentences(text) {
	return text
		.replace(/\b(Mio|Mrd|Tsd|bzw|ca|z\.\s*B)\./g, "$1\u0000")
		.replace(/(?<![\d.,])\b(\d{1,2})\.\s+(?=[A-Za-zÄÖÜäöüß])/g, "$1\u0000 ")
		.split(/(?<=[.!?])\s+/)
		.map((s) => s.replaceAll("\u0000", ".").trim())
		.filter(Boolean);
}

function countWords(sentence) {
	return sentence
		.replace(/[.,;:!?()"„“‚‘–—/]/g, " ")
		.split(/\s+/)
		.filter((w) => w.length > 0 && w !== "-" && w !== "·").length;
}

function collectStrings(obj, prefix = "", out = []) {
	if (typeof obj === "string") {
		out.push({ key: prefix, value: obj });
	} else if (Array.isArray(obj)) {
		for (let i = 0; i < obj.length; i += 1) {
			collectStrings(obj[i], `${prefix}[${i}]`, out);
		}
	} else if (obj && typeof obj === "object") {
		for (const [k, v] of Object.entries(obj)) {
			collectStrings(v, prefix ? `${prefix}.${k}` : k, out);
		}
	}
	return out;
}

// ---------------------------------------------------------------------------
// 1. Pure unit tests: data gaps, synonyms, outside-core-budget, M4, M3, copy
// ---------------------------------------------------------------------------

test("Req 3 & copy hygiene: data gaps share one source, sentences stay under 20 words, copy holds no figures/years/codes", () => {
	for (const locale of ["de", "en"]) {
		const gaps = buildDataGaps({
			documents: [],
			financeStats: {
				release: { label: "2026-01-01.1", released_at: "2026-01-01", licence: "DL-DE-BY-2.0" },
				sources: [
					{
						key: "wegweiser_finances",
						title: "Wegweiser Kommune – Finanzen",
						publisher: "Muster-Stiftung",
						address: "https://example.invalid/wegweiser",
						licence: "CC0-1.0",
					},
				],
				area: { ars: "999990000000", name: "Musterstadt" },
				indicators: [],
			},
			locale,
		});

		assert.deepEqual(
			gaps.map((g) => g.id),
			[...DATA_GAP_IDS],
			`${locale}: buildDataGaps must emit the 5 canonical honest-no gaps in order`,
		);
		for (const gap of gaps) {
			const sentences = splitSentences(gap.sentence);
			assert.ok(sentences.length >= 1 && sentences.length <= 2, `${locale} ${gap.id}: 1–2 sentences`);
			for (const s of sentences) {
				assert.ok(countWords(s) < 20, `${locale} ${gap.id}: sentence has ${countWords(s)} words (>= 20): "${s}"`);
			}
			if (gap.link) {
				assert.ok(gap.link.href.length > 0, `${locale} ${gap.id}: link href required`);
				assert.ok(gap.link.label.length > 0, `${locale} ${gap.id}: link label required`);
			}
		}
		const cmpGap = gaps.find((g) => g.id === "municipality-comparison");
		assert.equal(cmpGap?.link.href, "https://example.invalid/wegweiser");
		assert.equal(cmpGap?.link.external, true);

		// Copy hygiene: no hardcoded 4-digit year, euro figure, or dotted unit code in questions / dataGaps copy.
		const strings = [
			...collectStrings(copy[locale].questions, `${locale}.questions`),
			...collectStrings(copy[locale].dataGaps, `${locale}.dataGaps`),
		];
		for (const { key, value } of strings) {
			assert.doesNotMatch(value, /\b20\d{2}\b/, `${key} must not hardcode a fiscal year: "${value}"`);
			assert.doesNotMatch(value, /\d+\s*(?:€|EUR|Mio\.|Tsd\.)/, `${key} must not hardcode a euro amount: "${value}"`);
			assert.doesNotMatch(value, /\b\d\.\d\.\d(?:\.\d{2})?\b/, `${key} must not hardcode a unit code: "${value}"`);
			assert.doesNotMatch(value, /\b\d{6}\b/, `${key} must not hardcode a 6-digit product code: "${value}"`);
		}
	}
});

test("Req 5 & Req 8: unit_synonyms validation and outside_core_budget parsing/resolution", () => {
	const toml = `
[[unit_synonyms]]
codes = ["1.1.1"]
terms_de = ["Bürgermeister", "Gemeindevertretung"]
terms_en = ["mayor", "council"]

[[unit_synonyms]]
unit_names = ["Brandschutz und Rettung"]
terms_de = ["Feuerwehr"]

[[outside_core_budget]]
codes = ["1.1.2.2"]
note_de = "Die Aufgabe liegt seit 2010 beim Zweckverband Musterkreis (Haushaltsplan 2026, S. 42)."
note_en = "This task has rested with Zweckverband Musterkreis since 2010 (Budget plan 2026, p. 42)."
`;
	const synonyms = parseInstanceUnitSynonyms(toml);
	assert.equal(synonyms.length, 2);
	assert.deepEqual(synonyms[0].termsDe, ["Bürgermeister", "Gemeindevertretung"]);

	const fakeTree = {
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [
			{ id: "root", kind: "root", label: "Gesamthaushalt", parent: null, figures: [] },
			{
				id: "unit-a",
				kind: "unit",
				code: "1.1.1",
				label: "Gremien und Verwaltung",
				parent: "root",
				unit: { slug: "produktbudget-11101", code: "1.1.1", name: "Gremien und Verwaltung" },
				figures: [],
			},
			{
				id: "unit-b",
				kind: "unit",
				code: "1.2.1",
				label: "Brandschutz und Rettung",
				parent: "root",
				unit: { slug: "produktbudget-12101", code: "1.2.1", name: "Brandschutz und Rettung" },
				figures: [],
			},
		],
	};
	const idx = indexLensTree(fakeTree);
	assert.doesNotThrow(() => validateUnitSynonymsAgainstTrees(synonyms, [idx]));

	// Dead target must fail loudly at build time.
	const deadSynonym = parseInstanceUnitSynonyms(`
[[unit_synonyms]]
codes = ["9.9.9.99"]
terms_de = ["Geisteramt"]
`);
	assert.throws(() => validateUnitSynonymsAgainstTrees(deadSynonym, [idx]), /9\.9\.9\.99/);

	// outside_core_budget parsing and resolution
	const notes = parseInstanceOutsideCoreBudgetNotes(toml);
	assert.equal(notes.length, 1);
	const matchedDe = resolveOutsideCoreBudgetNote({ code: "1.1.2.2", key: "11203" }, notes, "de");
	assert.ok(matchedDe?.includes("Haushaltsplan 2026, S. 42"));
	const matchedEn = resolveOutsideCoreBudgetNote({ code: "1.1.2.2", key: "11203" }, notes, "en");
	assert.ok(matchedEn?.includes("Budget plan 2026, p. 42"));
	assert.equal(resolveOutsideCoreBudgetNote({ code: "1.1.1", key: "11101" }, notes, "de"), null);

	// Missing note_en must throw during parsing.
	assert.throws(
		() =>
			parseInstanceOutsideCoreBudgetNotes(`
[[outside_core_budget]]
codes = ["1.1.2.2"]
note_de = "Ohne englische Fassung."
`),
		/note_en/,
	);
});

test("Req 6 (M4): buildResultBridgeLine handles equal totals, rounding, internal-only, interest-only, and both", () => {
	// Equal totals -> null
	assert.equal(
		buildResultBridgeLine({ income: 100000, expenses: 300000, result: -200000, kinds: [], colIdx: 0, locale: "de" }),
		null,
	);

	// Pure rounding <= 4 EUR with both internal and financial explicitly zero -> null
	const zeroNonOrdinary = [
		{ row: 24, block: "internal", sign: -1, amounts: [0] },
		{ row: 21, block: "financial", sign: -1, amounts: [0] },
	];
	assert.equal(
		buildResultBridgeLine({
			income: 100000,
			expenses: 300000,
			result: -200002,
			kinds: zeroNonOrdinary,
			colIdx: 0,
			locale: "de",
		}),
		null,
	);

	// Internal only (financial explicitly 0) -> mentions internal, NOT interest
	const internalOnly = [
		{ row: 24, block: "internal", sign: -1, amounts: [14000] },
		{ row: 21, block: "financial", sign: -1, amounts: [0] },
	];
	const bIntDe = buildResultBridgeLine({
		income: 100000,
		expenses: 300000,
		result: -214000,
		kinds: internalOnly,
		colIdx: 0,
		locale: "de",
	});
	assert.ok(bIntDe);
	assert.match(bIntDe.shortText, /interne Verrechnungen/i);
	assert.doesNotMatch(bIntDe.shortText, /Zinsen/i);
	assert.equal(bIntDe.amount, -14000);

	// Interest only (internal explicitly 0) -> mentions interest, NOT internal
	const interestOnly = [
		{ row: 24, block: "internal", sign: -1, amounts: [0] },
		{ row: 21, block: "financial", sign: -1, amounts: [25000] },
	];
	const bFinEn = buildResultBridgeLine({
		income: 100000,
		expenses: 300000,
		result: -225000,
		kinds: interestOnly,
		colIdx: 0,
		locale: "en",
	});
	assert.ok(bFinEn);
	assert.match(bFinEn.shortText, /interest/i);
	assert.doesNotMatch(bFinEn.shortText, /internal/i);

	// Both non-zero -> mentions both
	const bothKinds = [
		{ row: 24, block: "internal", sign: -1, amounts: [10000] },
		{ row: 21, block: "financial", sign: -1, amounts: [5000] },
	];
	const bBothDe = buildResultBridgeLine({
		income: 100000,
		expenses: 300000,
		result: -215000,
		kinds: bothKinds,
		colIdx: 0,
		locale: "de",
	});
	assert.ok(bBothDe);
	assert.match(bBothDe.shortText, /interne Verrechnungen und Zinsen/i);

	// F1: +-1..4 EUR rounding dust when kinds are omitted or incomplete -> null (never claims internal charges & interest)
	assert.equal(
		buildResultBridgeLine({
			income: 100000,
			expenses: 90000,
			result: 10001,
			kinds: undefined,
			colIdx: 0,
			locale: "de",
		}),
		null,
		"F1: +1 EUR gap with omitted kinds must return null",
	);
	assert.equal(
		buildResultBridgeLine({
			income: 100000,
			expenses: 90000,
			result: 9999,
			kinds: [{ row: 24, block: "internal", sign: -1, amounts: [0] }],
			colIdx: 0,
			locale: "de",
		}),
		null,
		"F1: -1 EUR gap with only zero internal row must return null",
	);

	// F1: larger gap with kinds omitted or both non-ordinary rows explicitly zero must never name unprinted parts
	const bUnprintedKinds = buildResultBridgeLine({
		income: 100000,
		expenses: 90000,
		result: 10300,
		kinds: undefined,
		colIdx: 0,
		locale: "de",
	});
	if (bUnprintedKinds !== null) {
		assert.doesNotMatch(
			bUnprintedKinds.shortText,
			/interne Verrechnungen|Zinsen/i,
			`F1: omitted kinds must not name internal charges or interest: "${bUnprintedKinds.shortText}"`,
		);
	}
	const bZeroKindsLarge = buildResultBridgeLine({
		income: 100000,
		expenses: 90000,
		result: 10300,
		kinds: zeroNonOrdinary,
		colIdx: 0,
		locale: "en",
	});
	if (bZeroKindsLarge !== null) {
		assert.doesNotMatch(
			bZeroKindsLarge.shortText,
			/internal|interest/i,
			`F1: zero non-ordinary rows must not name internal charges or interest: "${bZeroKindsLarge.shortText}"`,
		);
	}
});

test("Req 7 (M3): isSeriesAllZero, buildBarYTicks, and deduplicateAxisTicks prevent zero-charts and duplicate labels", () => {
	assert.equal(
		isSeriesAllZero({
			values: [
				{ fiscal_year: 2021, value: 0 },
				{ fiscal_year: 2022, value: 0 },
				{ fiscal_year: 2023, value: 0 },
			],
		}),
		true,
	);
	assert.equal(isSeriesAllZero({ values: [] }), false);
	assert.equal(
		isSeriesAllZero({
			values: [
				{ fiscal_year: 2021, value: 0 },
				{ fiscal_year: 2022, value: 1 },
			],
		}),
		false,
	);

	// Never emit duplicate formatted labels even on tiny/zero ranges.
	for (const values of [[0], [0, 0.2], [0, 0.5], [0, 1], [0, 2], [0, 3], [0, 5], [0, 10], [0, 1000]]) {
		const ticks = buildBarYTicks(values, "EUR_per_resident", "de");
		const labels = ticks.map((t) => t.label);
		assert.equal(
			new Set(labels).size,
			labels.length,
			`Duplicate tick labels for values=${values.join(",")}: ${labels.join(", ")}`,
		);
	}

	const deduped = deduplicateAxisTicks([
		{ value: 0, label: "0 €" },
		{ value: 0.2, label: "0 €" },
		{ value: 0.8, label: "1 €" },
		{ value: 1.0, label: "1 €" },
	]);
	assert.deepEqual(
		deduped.map((t) => t.label),
		["0 €", "1 €"],
	);
});

test("Req 1 & 2: prepareQuestionsPageModel omits questions lacking instance data and keeps every sentence < 20 words", async () => {
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const plan2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const taskIndex = indexLensTree(task2026);

	for (const locale of ["de", "en"]) {
		// Without financeStats and without supplements -> Q4 (nachtrag) and Q8 (grundsteuer-hebesaetze) must be omitted.
		const minimal = prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: { ...plan2026, supplements: [] },
			featuredTaskIndex: taskIndex,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats: null,
			topics: [],
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		});
		const ids = minimal.items.map((item) => item.id);
		assert.equal(ids.includes("nachtrag"), false, `${locale}: Q4 must be omitted when no supplement exists`);
		assert.equal(ids.includes("grundsteuer-hebesaetze"), false, `${locale}: Q8 must be omitted without tax rates`);
		assert.ok(minimal.introSentences.length >= 3 && minimal.introSentences.length <= 5);
		for (const item of minimal.items) {
			for (const s of splitSentences(item.body)) {
				assert.ok(countWords(s) < 20, `${locale} ${item.id}: "${s}" has ${countWords(s)} words (>= 20)`);
			}
		}

		// Directory shortcuts only reference questions actually present in model.
		const shortcuts = buildDirectoryQuestionShortcuts(minimal, locale);
		for (const sc of shortcuts) {
			assert.ok(ids.includes(sc.id), `${locale}: shortcut ${sc.id} must match a rendered question`);
		}
	}
});

test("Req 7 (hh-questions-2): src/lib/questions.ts contains no framework codes, unit keys, or search words", async () => {
	const src = await readFile(path.join(__dirname, "../src/lib/questions.ts"), "utf8");
	const dottedCodes = src.match(/["']\d+\.\d+(?:\.\d+)*["']/g) ?? [];
	assert.deepEqual(
		dottedCodes,
		[],
		`Req 7: questions.ts must not hardcode product-framework codes, found: ${dottedCodes.join(", ")}`,
	);
	const keyMatches = src.match(/\b\d{6}\b/g) ?? [];
	assert.deepEqual(
		keyMatches,
		[],
		`R2-F5: questions.ts must not hardcode 6-digit unit keys, found: ${keyMatches.join(", ")}`,
	);
	for (const forbidden of [
		"ADMIN_AREA_CODE",
		"CHILDCARE_PREFIXES",
		"SCHOOLS_PREFIXES",
		"FIRE_PREFIXES",
		"ROADS_PREFIXES",
		"SPORT_PREFIXES",
		"CULTURE_PREFIXES",
		'"gemeindevertretung"',
		'"council"',
	]) {
		assert.equal(
			src.includes(forbidden),
			false,
			`Req 7: questions.ts must not hardcode ${forbidden}; configure targets in instance.toml [questions]`,
		);
	}
});

test("Req 7 (hh-questions-2): parseInstanceQuestions and validateQuestionsConfig validate [questions] entries loudly", async () => {
	const instanceMod = await import("../src/lib/instance-config.ts");
	const questionsMod = await import("../src/lib/questions.ts");
	assert.equal(typeof instanceMod.parseInstanceQuestions, "function", "parseInstanceQuestions must be exported");
	assert.equal(typeof questionsMod.validateQuestionsConfig, "function", "validateQuestionsConfig must be exported");

	const validToml = `
[questions]
childcare = { topic = "kinder" }
schools = { topic = "schulen" }
administration = { codes = ["1.1"] }
council = { codes = ["1.1.1"] }
fire = { topic = "brand" }
roads = { codes = ["5.4"] }
sport = { codes = ["4.2"] }
culture = { codes = ["2.1.7", "2.1.9"] }
`;
	const parsed = instanceMod.parseInstanceQuestions(validToml, "synthetic.toml");
	assert.deepEqual(parsed.childcare, { topic: "kinder" });
	assert.deepEqual(parsed.culture, { codes: ["2.1.7", "2.1.9"] });
	assert.deepEqual(instanceMod.parseInstanceQuestions("[area]\nname = 'Test'\n"), {});

	// Unknown key rejected with its name.
	assert.throws(
		() => instanceMod.parseInstanceQuestions('[questions]\nunknown_slot = { codes = ["1.1"] }\n', "synthetic.toml"),
		/unknown_slot/,
	);
	// Both topic and codes rejected.
	assert.throws(
		() =>
			instanceMod.parseInstanceQuestions(
				'[questions]\nfire = { topic = "brand", codes = ["1.2"] }\n',
				"synthetic.toml",
			),
		/fire/,
	);
	// Neither topic nor codes rejected.
	assert.throws(() => instanceMod.parseInstanceQuestions("[questions]\nsport = {}\n", "synthetic.toml"), /sport/);
	// Empty codes array rejected.
	assert.throws(
		() => instanceMod.parseInstanceQuestions("[questions]\nculture = { codes = [] }\n", "synthetic.toml"),
		/culture/,
	);

	const fakeTree = {
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [
			{ id: "root", kind: "root", label: "Gesamthaushalt", parent: null, figures: [] },
			{ id: "group-1-1", kind: "group", code: "1.1", label: "Steuerung", parent: "root", figures: [] },
			{
				id: "unit-1",
				kind: "unit",
				code: "1.1.1",
				label: "Gremien",
				parent: "group-1-1",
				unit: { slug: "u-1", code: "1.1.1", name: "Gremien" },
				figures: [],
			},
			{
				id: "unit-2",
				kind: "unit",
				code: "2.1.7",
				label: "Bücherei",
				parent: "root",
				unit: { slug: "u-2", code: "2.1.7", name: "Bücherei" },
				figures: [],
			},
		],
	};
	const trees = new Map([[2026, indexLensTree(fakeTree)]]);
	const topics = [
		{
			id: "kinder",
			name_de: "Kinder",
			name_en: "Childcare",
			description_de: "",
			description_en: "",
			measure: "expenses",
			featured: true,
			link_development: false,
			synonyms_de: [],
			synonyms_en: [],
			codes: ["1.1.1"],
			unit_names: [],
			items: [],
			items_group_rest: false,
			years: [{ fiscal_year: 2026, has_page: true, parts: [{ id: "unit-1" }] }],
			has_any_planning: false,
			has_part_count_variation: false,
			has_composition_change: false,
			core_series: null,
			items_course: null,
		},
	];
	assert.doesNotThrow(() =>
		questionsMod.validateQuestionsConfig(
			{ childcare: { topic: "kinder" }, administration: { codes: ["1.1"] }, culture: { codes: ["2.1.7"] } },
			topics,
			trees,
			[
				{ slot: "administration", codes: ["1.1"], years: [] },
				{ slot: "culture", codes: ["2.1.7"], years: [] },
			],
		),
	);
	// Unmatched topic id ends build with its name.
	assert.throws(
		() => questionsMod.validateQuestionsConfig({ schools: { topic: "missing-topic" } }, topics, trees, []),
		/schools.*missing-topic|missing-topic.*schools/,
	);
	// Unmatched code ends build with its name.
	assert.throws(
		() => questionsMod.validateQuestionsConfig({ sport: { codes: ["9.9.9"] } }, topics, trees, []),
		/sport.*9\.9\.9|9\.9\.9.*sport/,
	);
});

test("review_3 M2: validateQuestionsConfig and prepareQuestionsPageModel refuse missing or mismatched question_targets", async () => {
	const questionsMod = await import("../src/lib/questions.ts");
	const fakeTree = {
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "G",
				code: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 1_000_000, result: -1_000_000 }],
			},
			{
				id: "u-fire",
				parent: "root",
				kind: "unit",
				label: "Feuerwehr",
				code: "1.2.6",
				unit: { slug: "u-fire", code: "1.2.6", name: "Feuerwehr" },
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 500_000, result: -500_000 }],
			},
			{
				id: "u-sport",
				parent: "root",
				kind: "unit",
				label: "Sport",
				code: "5.7.5",
				unit: { slug: "u-sport", code: "5.7.5", name: "Sport" },
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 300_000, result: -300_000 }],
			},
		],
	};
	const idx = indexLensTree(fakeTree);
	const trees = new Map([[2026, idx]]);
	const topics = [];
	const staleTargets = [{ slot: "sport", codes: ["4.2.1"], years: [] }];

	// 1. Mismatched codes between instance.toml [questions] and released question_targets.
	assert.throws(
		() => questionsMod.validateQuestionsConfig({ sport: { codes: ["5.7.5"] } }, topics, trees, staleTargets),
		/sport.*haushalt release.*haushalt freeze/is,
		"M2: mismatched codes must fail with release and freeze again hint",
	);
	// 2. Missing target for a configured codes slot (e.g. fire changed from topic to codes).
	assert.throws(
		() => questionsMod.validateQuestionsConfig({ fire: { codes: ["1.2.6"] } }, topics, trees, staleTargets),
		/fire.*haushalt release.*haushalt freeze/is,
		"M2: missing question_targets entry for a codes slot must fail with release and freeze again hint",
	);
	// 3. Answer lacks question_targets altogether.
	assert.throws(
		() => questionsMod.validateQuestionsConfig({ sport: { codes: ["5.7.5"] } }, topics, trees, undefined),
		/question_targets.*haushalt release.*haushalt freeze/is,
		"M2: missing question_targets array must fail with release and freeze again hint",
	);
	// 4. prepareQuestionsPageModel itself must refuse stale or missing question_targets for a codes slot.
	const minBudget = {
		release: { label: "r1", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterdorf" },
		plans: [{ plan_year: 2026, supplements: [], document: { title: "P26" } }],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", totals: { income: 0, expenses: 1_000_000, result: -1_000_000 } },
				planned: { plan_year: 2026, role: "plan", totals: { income: 0, expenses: 1_000_000, result: -1_000_000 } },
			},
		],
	};
	const minPlan = { plan_year: 2026, lenses: ["task"], supplements: [], document: { title: "P26" } };
	assert.throws(
		() =>
			prepareQuestionsPageModel({
				locale: "de",
				budget: minBudget,
				documents: [],
				featuredPlan: minPlan,
				featuredTaskIndex: idx,
				featuredAccounts: null,
				financeStats: null,
				topics,
				questionTargets: staleTargets,
				questionsConfig: { sport: { codes: ["5.7.5"] } },
				taxOverview: null,
				areasEn: null,
				supplementedYear: null,
			}),
		/sport.*haushalt release.*haushalt freeze/is,
		"M2: prepareQuestionsPageModel must refuse mismatched question_targets codes",
	);
	assert.throws(
		() =>
			prepareQuestionsPageModel({
				locale: "de",
				budget: minBudget,
				documents: [],
				featuredPlan: minPlan,
				featuredTaskIndex: idx,
				featuredAccounts: null,
				financeStats: null,
				topics,
				questionTargets: undefined,
				questionsConfig: { sport: { codes: ["5.7.5"] } },
				taxOverview: null,
				areasEn: null,
				supplementedYear: null,
			}),
		/question_targets.*haushalt release.*haushalt freeze/is,
		"M2: prepareQuestionsPageModel must refuse missing question_targets when codes slots exist",
	);
});

test("R2-F3: Q11 prefers curated topics over single partial units so culture/sport are not under-counted", async () => {
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const plan2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	// Add a synthetic 1.2.6 fire unit and 2.7 culture unit, plus a curated fire topic ONLY (no culture topic).
	const augmentedTask = structuredClone(task2026);
	augmentedTask.nodes.push(
		{
			id: "unit-fire-syn",
			kind: "unit",
			code: "1.2.6",
			label: "Freiwillige Feuerwehr",
			parent: "group-1-2",
			unit: { slug: "produktbudget-12601", code: "1.2.6", name: "Freiwillige Feuerwehr" },
			figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 900000, result: -900000 }],
		},
		{
			id: "unit-lib-syn",
			kind: "unit",
			code: "2.7.2",
			label: "Büchereien",
			parent: "group-2-1",
			unit: { slug: "produktbudget-27201", code: "2.7.2", name: "Büchereien" },
			figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 5000, result: -5000 }],
		},
	);
	const taskIndex = indexLensTree(augmentedTask);
	const qCfgR2F3 = { fire: { topic: "feuerwehr" }, culture: { codes: ["2.7"] } };
	const builtR2F3 = buildSyntheticTopicsList({
		topicConfigs: [
			{
				id: "feuerwehr",
				nameDe: "Feuerwehr",
				nameEn: "Fire brigade",
				descriptionDe: "Brandschutz",
				descriptionEn: "Fire protection",
				measure: "expenses",
				codes: ["1.2.6"],
				unitNames: [],
				synonymsDe: [],
				synonymsEn: [],
			},
		],
		budget,
		taskTreesByPlanYear: { 2026: augmentedTask },
		questionsConfig: qCfgR2F3,
	});
	const fireTopic = builtR2F3.topics[0];
	const modelDe = prepareQuestionsPageModel({
		locale: "de",
		budget,
		documents,
		featuredPlan: plan2026,
		featuredTaskIndex: taskIndex,
		featuredAccounts: null,
		generalFinanceDetails: new Map(),
		financeStats: null,
		topics: [fireTopic],
		questionTargets: builtR2F3.question_targets,
		questionsConfig: qCfgR2F3,
		taxOverview: null,
		areasEn: null,
		supplementedYear: null,
	});
	const q11De = modelDe.items.find((item) => item.id === "feuerwehr-strassen-sport-kultur");
	assert.ok(q11De, "Q11 must be rendered when curated fire topic exists");
	assert.match(q11De.figure, /Feuerwehr/, "Q11 must include the curated Feuerwehr topic");
	assert.doesNotMatch(
		q11De.figure,
		/Büchereien/,
		`R2-F3: Q11 must not present single unit Büchereien as whole culture when curated topics exist: "${q11De.figure}"`,
	);
});

// ---------------------------------------------------------------------------
// 1b. hh-questions-2 unit & function-level parity tests (Reqs 1–8)
// ---------------------------------------------------------------------------

test("hh-questions-2 Req 1 (Q6): childcare and schools both stand in headline with subsidies and one link per topic", async () => {
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const plan2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const augTask = structuredClone(task2026);
	augTask.nodes.push({
		id: "unit-kita-syn",
		kind: "unit",
		code: "3.6.5",
		label: "Tageseinrichtungen",
		parent: "root",
		unit: { slug: "produktbudget-36501", code: "3.6.5", name: "Tageseinrichtungen" },
		figures: [{ fiscal_year: 2026, role: "plan", income: 800000, expenses: 1200000, result: -400000 }],
	});
	const taskIndex = indexLensTree(augTask);
	const [childcareTopic, schoolsTopic] = buildSyntheticTopicsList({
		topicConfigs: [
			{
				id: "kinderbetreuung",
				nameDe: "Kinderbetreuung",
				nameEn: "Childcare",
				descriptionDe: "",
				descriptionEn: "",
				measure: "expenses",
				codes: ["3.6.5"],
				unitNames: [],
				synonymsDe: [],
				synonymsEn: [],
			},
			{
				id: "schulen",
				nameDe: "Schulen",
				nameEn: "Schools",
				descriptionDe: "",
				descriptionEn: "",
				measure: "expenses",
				codes: ["2.1.1", "2.1.2"],
				unitNames: [],
				synonymsDe: [],
				synonymsEn: [],
			},
		],
		budget,
		taskTreesByPlanYear: { 2026: augTask },
	}).topics;
	const kita2026 = findTopicYear(childcareTopic, 2026);
	const schulen2026 = findTopicYear(schoolsTopic, 2026);

	for (const locale of ["de", "en"]) {
		const model = prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: taskIndex,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats: null,
			topics: [childcareTopic, schoolsTopic],
			questionsConfig: {
				childcare: { topic: "kinderbetreuung" },
				schools: { topic: "schulen" },
			},
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		});
		const q6 = model.items.find((it) => it.id === "kitas-schulen");
		assert.ok(q6, `${locale}: Q6 must exist`);

		// Both topic totals and both subsidies must stand in the headline line (<= 4 figures).
		const kitaExp = formatEuroShort(kita2026.amount_eur, locale);
		const kitaSub = formatEuroShort(kita2026.subsidy_eur, locale);
		const schExp = formatEuroShort(schulen2026.amount_eur, locale);
		const schSub = formatEuroShort(schulen2026.subsidy_eur, locale);
		assert.ok(q6.figure.includes(kitaExp), `${locale}: Q6 figure must include childcare expenses ${kitaExp}`);
		assert.ok(q6.figure.includes(kitaSub), `${locale}: Q6 figure must include childcare subsidy ${kitaSub}`);
		assert.ok(q6.figure.includes(schExp), `${locale}: Q6 figure must include schools expenses ${schExp}`);
		assert.ok(q6.figure.includes(schSub), `${locale}: Q6 figure must include schools subsidy ${schSub}`);
		assert.ok(extractFigureTokens(q6.figure).length <= 4, `${locale}: Q6 headline must carry at most 4 figures`);

		// One link per topic.
		assert.ok(Array.isArray(q6.links), `${locale}: Q6 must expose links[]`);
		assert.equal(q6.links.length, 2, `${locale}: Q6 must have one link per topic`);
		assert.deepEqual(
			q6.links.map((l) => l.href),
			[topicRoute(locale, 2026, "kinderbetreuung"), topicRoute(locale, 2026, "schulen")],
		);
		assert.doesNotMatch(
			q6.body,
			/eigene Zahlen im Portal|also look up/i,
			`${locale}: Q6 body must not say "there are figures elsewhere": "${q6.body}"`,
		);
		const bodySentences = splitSentences(q6.body);
		assert.ok(bodySentences.length >= 1 && bodySentences.length <= 2);
		for (const s of bodySentences) {
			assert.ok(countWords(s) < 20, `${locale} Q6 sentence >= 20 words: "${s}"`);
		}
	}
});

test("hh-questions-2 Req 2 (Q11): shows all 4 present parts and omits absent parts from question, headline, and body", async () => {
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const plan2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const augTask = structuredClone(task2026);
	augTask.nodes.push(
		{
			id: "unit-roads-syn",
			kind: "unit",
			code: "5.4.1",
			label: "Gemeindestraßen",
			parent: "root",
			unit: { slug: "produktbudget-54101", code: "5.4.1", name: "Gemeindestraßen" },
			figures: [{ fiscal_year: 2026, role: "plan", income: 100000, expenses: 650000, result: -550000 }],
		},
		{
			id: "unit-sport-syn",
			kind: "unit",
			code: "4.2.1",
			label: "Sportförderung",
			parent: "root",
			unit: { slug: "produktbudget-42101", code: "4.2.1", name: "Sportförderung" },
			figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 85000, result: -85000 }],
		},
	);
	const taskIndex = indexLensTree(augTask);
	const [fireTopic, roadsTopic] = buildSyntheticTopicsList({
		topicConfigs: [
			{
				id: "feuerwehr",
				nameDe: "Feuerwehr",
				nameEn: "Fire brigade",
				descriptionDe: "",
				descriptionEn: "",
				measure: "expenses",
				codes: ["1.2.1"],
				unitNames: [],
				synonymsDe: [],
				synonymsEn: [],
			},
			{
				id: "strassen",
				nameDe: "Straßen",
				nameEn: "Roads",
				descriptionDe: "",
				descriptionEn: "",
				measure: "expenses",
				codes: ["5.4.1"],
				unitNames: [],
				synonymsDe: [],
				synonymsEn: [],
			},
		],
		budget,
		taskTreesByPlanYear: { 2026: augTask },
	}).topics;
	const fireTotal = findTopicYear(fireTopic, 2026).amount_eur;
	const roadsTotal = findTopicYear(roadsTopic, 2026).amount_eur;

	const q11FullCfg = {
		fire: { topic: "feuerwehr" },
		roads: { topic: "strassen" },
		sport: { codes: ["4.2.1"] },
		culture: { codes: ["2.1.7", "2.1.8", "2.1.9"] },
	};
	const q11FullTargets = buildSyntheticTopicsList({
		budget,
		taskTreesByPlanYear: { 2026: taskIndex },
		questionsConfig: q11FullCfg,
	}).question_targets;
	const q11PartCfg = {
		fire: { topic: "feuerwehr" },
		culture: { codes: ["2.1.7", "2.1.8", "2.1.9"] },
	};

	for (const locale of ["de", "en"]) {
		// All 4 configured and present -> all 4 figures in headline and all 4 in question.
		const full = prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: taskIndex,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats: null,
			topics: [fireTopic, roadsTopic],
			questionTargets: q11FullTargets,
			questionsConfig: q11FullCfg,
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		});
		const q11Full = full.items.find((it) => it.id === "feuerwehr-strassen-sport-kultur");
		assert.ok(q11Full, `${locale}: Q11 full must exist`);
		assert.equal(extractFigureTokens(q11Full.figure).length, 4, `${locale}: Q11 full must carry 4 figures`);
		assert.ok(q11Full.figure.includes(formatEuroShort(fireTotal, locale)));
		assert.ok(q11Full.figure.includes(formatEuroShort(roadsTotal, locale)));
		assert.ok(q11Full.figure.includes(formatEuroShort(85000, locale)));
		assert.ok(q11Full.figure.includes(formatEuroShort(800000, locale)));

		// Only 2 present (fire + culture): roads and sport must appear NEITHER in question NOR in figure NOR in body.
		const partial = prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: taskIndex,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats: null,
			topics: [fireTopic],
			questionTargets: q11FullTargets,
			questionsConfig: q11PartCfg,
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		});
		const q11Part = partial.items.find((it) => it.id === "feuerwehr-strassen-sport-kultur");
		assert.ok(q11Part, `${locale}: Q11 partial must exist`);
		assert.equal(extractFigureTokens(q11Part.figure).length, 2, `${locale}: Q11 partial must carry 2 figures`);
		const combinedText = `${q11Part.question} ${q11Part.figure} ${q11Part.body}`;
		assert.doesNotMatch(
			combinedText,
			/Straßen|Roads|Sport/i,
			`${locale}: absent roads/sport must not appear anywhere in Q11: "${combinedText}"`,
		);
		assert.match(
			q11Part.question,
			locale === "de" ? /Feuerwehr und Kultur/ : /fire brigade and culture/i,
			`${locale}: Q11 question text must adapt to present parts: "${q11Part.question}"`,
		);
	}
});

test("hh-questions-2 Req 3 (Q2): planned borrowing and repayment by investments helper; 'neue dazu' only when borrowing > repayment", async () => {
	const budget = JSON.parse(await readFile(path.join(defaultFixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(defaultFixtureApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const plan2026 = JSON.parse(
		await readFile(path.join(defaultFixtureApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(defaultFixtureApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const financeStats = JSON.parse(
		await readFile(path.join(statsFixtureApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);

	const runWithLoans = (borrowing, repayment, locale) => {
		const clone = structuredClone(task2026);
		const root = clone.nodes.find((n) => n.kind === "root");
		const fin2026 = root.financial.find((f) => f.fiscal_year === 2026 && f.role === "plan");
		fin2026.borrowing = borrowing;
		fin2026.repayment = repayment;
		const idx = indexLensTree(clone);
		const model = prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: idx,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats,
			topics: [],
			questionsConfig: {},
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		});
		return { q2: model.items.find((it) => it.id === "schulden"), idx };
	};

	for (const locale of ["de", "en"]) {
		// Case 1: borrowing > repayment
		const { q2: moreBorrow } = runWithLoans(500000, 200000, locale);
		assert.ok(moreBorrow);
		const borStr = formatEuroShort(500000, locale);
		const repStr = formatEuroShort(200000, locale);
		assert.ok(`${moreBorrow.figure} ${moreBorrow.body}`.includes(borStr), `${locale}: Q2 must show borrowing`);
		assert.ok(`${moreBorrow.figure} ${moreBorrow.body}`.includes(repStr), `${locale}: Q2 must show repayment`);
		assert.match(
			moreBorrow.body,
			locale === "de" ? /neue Schulden dazu/i : /new debt is being added/i,
			`${locale}: borrowing > repayment must state new debt is added: "${moreBorrow.body}"`,
		);

		// Case 2: repayment > borrowing -> must say more is repaid than borrowed, NEVER "neue dazu"
		const { q2: moreRepay } = runWithLoans(100000, 400000, locale);
		assert.ok(moreRepay);
		assert.ok(
			`${moreRepay.figure} ${moreRepay.body}`.includes(formatEuroShort(100000, locale)),
			`${locale}: Q2 must show borrowing`,
		);
		assert.ok(
			`${moreRepay.figure} ${moreRepay.body}`.includes(formatEuroShort(400000, locale)),
			`${locale}: Q2 must show repayment`,
		);
		assert.match(
			moreRepay.body,
			locale === "de" ? /mehr getilgt als neu aufgenommen/i : /more is repaid than borrowed/i,
			`${locale}: repayment > borrowing must state more is repaid than borrowed: "${moreRepay.body}"`,
		);
		assert.doesNotMatch(
			moreRepay.body,
			locale === "de" ? /neue Schulden dazu/i : /new debt is being added/i,
			`${locale}: repayment > borrowing must not say new debt is added: "${moreRepay.body}"`,
		);

		// Case 3: borrowing === repayment -> positive assertion (balance out) and never "neue dazu"
		const { q2: equalLoans } = runWithLoans(0, 0, locale);
		assert.ok(equalLoans);
		assert.match(
			equalLoans.body,
			locale === "de" ? /gleichen sich aus/i : /balance out/i,
			`${locale}: equal loans must state borrowing and repayment balance out: "${equalLoans.body}"`,
		);
		assert.doesNotMatch(
			equalLoans.body,
			locale === "de" ? /neue Schulden dazu/i : /new debt is being added/i,
			`${locale}: equal loans must not say new debt is added: "${equalLoans.body}"`,
		);

		// Review 1 F4: borrowing-only and repayment-only paths.
		const { q2: borrowOnly } = runWithLoans(300000, null, locale);
		assert.ok(
			borrowOnly?.body.includes(formatEuroShort(300000, locale)),
			`${locale}: borrowing-only must show borrowing`,
		);
		assert.match(borrowOnly.body, locale === "de" ? /nicht ausgewiesen/i : /not reported/i);

		const { q2: repayOnly } = runWithLoans(null, 250000, locale);
		assert.ok(
			repayOnly?.body.includes(formatEuroShort(250000, locale)),
			`${locale}: repayment-only must show repayment`,
		);
		assert.match(repayOnly.body, locale === "de" ? /nicht ausgewiesen/i : /not reported/i);

		// Review 1 F4: actual featured year must NOT say "geplant" / "planned".
		const actualBudget = structuredClone(budget);
		actualBudget.years = actualBudget.years.filter((y) => y.fiscal_year === 2024);
		actualBudget.years[0].status = "actual";
		actualBudget.years[0].best.role = "actual";
		actualBudget.years[0].accounts = {
			fiscal_year: 2024,
			sha256: "0".repeat(64),
			totals: { fiscal_year: 2024, role: "actual", income: 19000000, expenses: 18400000, result: 600000 },
			financial: {
				fiscal_year: 2024,
				role: "actual",
				operating_in: 19000000,
				operating_out: 18400000,
				operating: 600000,
				investing_in: 100000,
				investing_out: 250000,
				investing: -150000,
				balance: 450000,
				borrowing: 400000,
				repayment: 150000,
			},
		};
		const actualModel = prepareQuestionsPageModel({
			locale,
			budget: actualBudget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: indexLensTree(task2026),
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats,
			topics: [],
			questionsConfig: {},
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		});
		const q2Actual = actualModel.items.find((it) => it.id === "schulden");
		assert.ok(q2Actual, `${locale}: Q2 actual must exist`);
		assert.doesNotMatch(
			q2Actual.body,
			locale === "de" ? /\bgeplant\b/i : /\bplanned\b/i,
			`Review 1 F4 (${locale}): actual featured year must not say planned: "${q2Actual.body}"`,
		);
		assert.ok(q2Actual.body.includes(formatEuroShort(400000, locale)));
		assert.ok(q2Actual.body.includes(formatEuroShort(150000, locale)));
	}
});

test("Review 1 F2 (Q10): [questions].administration and .council honour { topic } targets instead of silently ignoring them", async () => {
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const plan2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const taskIndex = indexLensTree(task2026);
	const adminTopic = buildSyntheticTopicsList({
		topicConfigs: [
			{
				id: "verwaltung-thema",
				nameDe: "Verwaltungsthema",
				nameEn: "Administration topic",
				descriptionDe: "",
				descriptionEn: "",
				measure: "expenses",
				codes: ["1.1.2"],
				unitNames: [],
				synonymsDe: [],
				synonymsEn: [],
			},
		],
		budget,
		taskTreesByPlanYear: { 2026: task2026 },
	}).topics[0];
	const expectedAdminTotal = findTopicYear(adminTopic, 2026).amount_eur;

	const f2QCfg = {
		administration: { topic: "verwaltung-thema" },
		council: { codes: ["1.1.1"] },
	};
	const f2Targets = buildSyntheticTopicsList({
		budget,
		taskTreesByPlanYear: { 2026: taskIndex },
		questionsConfig: f2QCfg,
	}).question_targets;

	for (const locale of ["de", "en"]) {
		const model = prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: taskIndex,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats: null,
			topics: [adminTopic],
			questionTargets: f2Targets,
			questionsConfig: f2QCfg,
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		});
		const q10 = model.items.find((it) => it.id === "verwaltung-personal");
		assert.ok(q10, `${locale}: Q10 must exist`);
		const expectedName = locale === "de" ? "Verwaltungsthema" : "Administration topic";
		assert.ok(
			q10.figure.includes(expectedName),
			`Review 1 F2 (${locale}): Q10 must honour administration { topic }, got "${q10.figure}"`,
		);
		assert.ok(
			q10.figure.includes(formatEuroShort(expectedAdminTotal, locale)),
			`Review 1 F2 (${locale}): Q10 must use topic total ${formatEuroShort(expectedAdminTotal, locale)}, got "${q10.figure}"`,
		);
		assert.equal(q10.links[0]?.href, topicRoute(locale, 2026, "verwaltung-thema"));
	}
});

test("Review 1 F3 (Q6): omits subsidy in headline and body when income is null or covers expenses; matches topic definition when positive", async () => {
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const plan2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);

	const runQ6 = (incomeVal, locale) => {
		const aug = structuredClone(task2026);
		aug.nodes.push({
			id: "unit-kita-f3",
			kind: "unit",
			code: "3.6.5",
			label: "Kita",
			parent: "root",
			unit: { slug: "produktbudget-36501", code: "3.6.5", name: "Kita" },
			figures: [
				{
					fiscal_year: 2026,
					role: "plan",
					income: incomeVal,
					expenses: 1000000,
					result: incomeVal === null ? null : incomeVal - 1000000,
				},
			],
		});
		const topic = buildSyntheticTopicsList({
			topicConfigs: [
				{
					id: "kinder",
					nameDe: "Kinderbetreuung",
					nameEn: "Childcare",
					descriptionDe: "",
					descriptionEn: "",
					measure: "expenses",
					codes: ["3.6.5"],
					unitNames: [],
					synonymsDe: [],
					synonymsEn: [],
				},
			],
			budget,
			taskTreesByPlanYear: { 2026: aug },
		}).topics[0];
		return prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: indexLensTree(aug),
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats: null,
			topics: [topic],
			questionsConfig: { childcare: { topic: "kinder" } },
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		}).items.find((it) => it.id === "kitas-schulen");
	};

	for (const locale of ["de", "en"]) {
		// Unreported income (null) -> no "Zuschuss" / "subsidy" in headline OR body
		const noIncome = runQ6(null, locale);
		assert.ok(noIncome);
		assert.doesNotMatch(
			`${noIncome.figure} ${noIncome.body}`,
			/Zuschuss|subsidy/i,
			`Review 1 F3 (${locale}): null income must not mention subsidy: "${noIncome.figure} | ${noIncome.body}"`,
		);

		// Income > expenses (negative subsidy) -> no "Zuschuss" / "subsidy" in headline OR body
		const surplus = runQ6(1400000, locale);
		assert.ok(surplus);
		assert.doesNotMatch(
			`${surplus.figure} ${surplus.body}`,
			/Zuschuss|subsidy/i,
			`Review 1 F3 (${locale}): negative subsidy must not mention subsidy: "${surplus.figure} | ${surplus.body}"`,
		);

		// Positive subsidy -> matches topic page definition (excluding internal charges)
		const pos = runQ6(600000, locale);
		assert.ok(pos);
		assert.match(
			pos.body,
			locale === "de" ? /ohne interne Verrechnungen/i : /excluding internal charges/i,
			`Review 1 F3 (${locale}): positive subsidy body should match topic definition: "${pos.body}"`,
		);
	}
});

test("hh-questions-2 Req 4 & Req 8 F4 (Q10): includes whole-budget staff costs and tags German unit link with lang=de on EN", async () => {
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const plan2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const taskIndex = indexLensTree(task2026);
	const col = { fiscalYear: 2026, role: "plan" };
	const staffAmount = readRootKindAmountBySlug(taskIndex.root, "staff", col);
	assert.ok(staffAmount !== null && staffAmount > 0, "fixture root must carry staff costs");

	const q10Cfg = {
		administration: { codes: ["1.1"] },
		council: { codes: ["1.1.1"] },
	};
	const q10Targets = buildSyntheticTopicsList({
		budget,
		taskTreesByPlanYear: { 2026: taskIndex },
		questionsConfig: q10Cfg,
	}).question_targets;

	for (const locale of ["de", "en"]) {
		const model = prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: taskIndex,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats: null,
			topics: [],
			questionTargets: q10Targets,
			questionsConfig: q10Cfg,
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		});
		const q10 = model.items.find((it) => it.id === "verwaltung-personal");
		assert.ok(q10, `${locale}: Q10 must exist`);
		const expectedStaff = formatEuroShort(staffAmount, locale);
		assert.ok(
			`${q10.figure} ${q10.body}`.includes(expectedStaff),
			`${locale}: Q10 must include whole-budget staff cost ${expectedStaff}, got fig="${q10.figure}" body="${q10.body}"`,
		);
		assert.ok(extractFigureTokens(q10.figure).length <= 4, `${locale}: Q10 headline must have <= 4 figures`);
		if (locale === "en") {
			const groupLink = q10.links?.[0];
			assert.ok(groupLink, "EN Q10 must have a primary link");
			assert.ok(
				groupLink.labelRuns?.some((r) => r.lang === "de" && r.text.includes("Steuerung und Service")),
				`Req 8 F4: EN Q10 link with German group name must carry lang="de" run, got ${JSON.stringify(groupLink)}`,
			);
		}
	}
});

test("hh-questions-2 Req 5 (Q8): names last property-tax rate change with year & both rates, respects break rule, avoids 'steigt' on cut", async () => {
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const plan2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const taskIndex = indexLensTree(task2026);
	const baseStats = JSON.parse(
		await readFile(path.join(statsFixtureApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);

	const runQ8 = (stats, locale) =>
		prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: taskIndex,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats: stats,
			topics: [],
			questionsConfig: {},
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		}).items.find((it) => it.id === "grundsteuer-hebesaetze");

	for (const locale of ["de", "en"]) {
		const norm = (s) => s.replace(/\u00a0/g, " ");
		// Case 1: Unbroken rise (fixture: 2022: 410 -> 2023: 420 -> 2024: 420)
		const q8Rise = runQ8(baseStats, locale);
		assert.ok(q8Rise);
		assert.match(q8Rise.question, locale === "de" ? /steigt/i : /rising/i);
		assert.ok(q8Rise.body.includes("2023"), `${locale}: must name last change year 2023: "${q8Rise.body}"`);
		assert.ok(norm(q8Rise.body).includes(locale === "de" ? "410 %" : "410%"), `${locale}: must name old rate`);
		assert.ok(norm(q8Rise.body).includes(locale === "de" ? "420 %" : "420%"), `${locale}: must name new rate`);
		assert.match(q8Rise.body, locale === "de" ? /Gründe/i : /reasons/i);

		// Case 2 (Review 1 F1): Change AT a documented break (2024: 420 -> [break 2025] 2025: 550 -> 2026: 550)
		// Break rule: NEVER compare across the break; question carries no direction word ("steigt"/"rising"),
		// and the body is the data's own sentence about the break; the portal computes nothing across it.
		const breakStats = structuredClone(baseStats);
		const propB = breakStats.indicators.find((i) => i.code === "hebesatz_grundsteuer_b");
		propB.values.push({ fiscal_year: 2025, value: 550 }, { fiscal_year: 2026, value: 550 });
		propB.breaks = [
			{
				fiscal_year: 2025,
				kind: "definition",
				text_de: "2025 neuer Hebesatz nach Reform.",
				text_en: "2025 new assessment rate after reform.",
			},
		];
		const q8Break = runQ8(breakStats, locale);
		assert.ok(q8Break);
		assert.doesNotMatch(
			q8Break.question,
			locale === "de" ? /steigt/i : /rising/i,
			`Review 1 F1 (${locale}): break-year change must not use 'steigt'/'rising' in question: "${q8Break.question}"`,
		);
		assert.equal(
			q8Break.body,
			locale === "de" ? "2025 neuer Hebesatz nach Reform." : "2025 new assessment rate after reform.",
			`${locale}: the data's own sentence about the break is the answer`,
		);
		assert.doesNotMatch(
			q8Break.body,
			/420/,
			`Review 1 F1 (${locale}): must not compare pre-break rate 420 across break: "${q8Break.body}"`,
		);
		assert.doesNotMatch(q8Break.body, /[+−-]\d/, `${locale}: must not compute a delta/percentage across break`);

		// Two different notes in the break year: the portal's neutral sentence, with the rate after the break only.
		const twoNotes = structuredClone(breakStats);
		twoNotes.indicators
			.find((i) => i.code === "hebesatz_grundsteuer_b")
			.breaks.push({ fiscal_year: 2025, kind: "source", text_de: "2025 neue Quelle.", text_en: "2025 new source." });
		const q8Two = runQ8(twoNotes, locale);
		assert.ok(norm(q8Two.body).includes(locale === "de" ? "550 %" : "550%"), `${locale}: must name post-break rate`);
		assert.match(q8Two.body, locale === "de" ? /2025.*nicht vergleichbar/ : /2025.*not comparable/);
		assert.doesNotMatch(q8Two.body, /420/);

		// Case 3: Last change was a CUT (2024: 420 -> 2025: 380) -> question must NOT say "steigt" / "rising"
		const cutStats = structuredClone(baseStats);
		const propBCut = cutStats.indicators.find((i) => i.code === "hebesatz_grundsteuer_b");
		propBCut.values.push({ fiscal_year: 2025, value: 380 });
		const q8Cut = runQ8(cutStats, locale);
		assert.ok(q8Cut);
		assert.doesNotMatch(
			q8Cut.question,
			locale === "de" ? /steigt/i : /rising/i,
			`${locale}: cut must not use 'steigt'/'rising' in question: "${q8Cut.question}"`,
		);
		assert.ok(q8Cut.body.includes("2025"), `${locale}: cut must name 2025`);
		assert.ok(norm(q8Cut.body).includes(locale === "de" ? "420 %" : "420%"), `${locale}: cut must name 420`);
		assert.ok(norm(q8Cut.body).includes(locale === "de" ? "380 %" : "380%"), `${locale}: cut must name 380`);
	}
});

test("hh-questions-2 Req 6 (Q14), Keep it short (<=4 headline figures, no filler), and Req 8 F5 (function-level parity)", async () => {
	const budget = JSON.parse(await readFile(path.join(defaultFixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(defaultFixtureApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const plan2026 = JSON.parse(
		await readFile(path.join(defaultFixtureApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(defaultFixtureApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const augTask = structuredClone(task2026);
	augTask.nodes.push(
		{
			id: "unit-kita-parity",
			kind: "unit",
			code: "3.6.5",
			label: "Kita",
			parent: "group-2-1",
			unit: { slug: "produktbudget-36501", code: "3.6.5", name: "Kita" },
			figures: [{ fiscal_year: 2026, role: "plan", income: 700000, expenses: 1100000, result: -400000 }],
		},
		{
			id: "unit-roads-parity",
			kind: "unit",
			code: "5.4.1",
			label: "Gemeindestraßen",
			parent: "group-1-2",
			unit: { slug: "produktbudget-54101", code: "5.4.1", name: "Gemeindestraßen" },
			figures: [{ fiscal_year: 2026, role: "plan", income: 100000, expenses: 650000, result: -550000 }],
		},
		{
			id: "unit-sport-parity",
			kind: "unit",
			code: "4.2.1",
			label: "Sportförderung",
			parent: "group-1-2",
			unit: { slug: "produktbudget-42101", code: "4.2.1", name: "Sportförderung" },
			figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 95000, result: -95000 }],
		},
	);
	const financeStats = JSON.parse(
		await readFile(path.join(statsFixtureApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const taskIndex = indexLensTree(augTask);
	const col = { fiscalYear: 2026, role: "plan" };
	const childcareTopic = {
		id: "kinderbetreuung",
		nameDe: "Kinderbetreuung",
		nameEn: "Childcare",
		descriptionDe: "",
		descriptionEn: "",
		measure: "expenses",
		codes: ["3.6.5"],
		unitNames: [],
		synonymsDe: [],
		synonymsEn: [],
	};
	const fireTopic = {
		id: "feuerwehr",
		nameDe: "Feuerwehr",
		nameEn: "Fire brigade",
		descriptionDe: "",
		descriptionEn: "",
		measure: "expenses",
		codes: ["1.2.1"],
		unitNames: [],
		synonymsDe: [],
		synonymsEn: [],
	};
	const roadsTopic = {
		id: "strassen",
		nameDe: "Straßen",
		nameEn: "Roads",
		descriptionDe: "",
		descriptionEn: "",
		measure: "expenses",
		codes: ["5.4.1"],
		unitNames: [],
		synonymsDe: [],
		synonymsEn: [],
	};
	const schoolsTopic = {
		id: "schulen",
		nameDe: "Schulen",
		nameEn: "Schools",
		descriptionDe: "",
		descriptionEn: "",
		measure: "expenses",
		codes: ["2.1.1", "2.1.2"],
		unitNames: [],
		synonymsDe: [],
		synonymsEn: [],
	};
	const questionsConfig = {
		childcare: { topic: "kinderbetreuung" },
		schools: { topic: "schulen" },
		administration: { codes: ["1.1"] },
		council: { codes: ["1.1.1"] },
		fire: { topic: "feuerwehr" },
		roads: { topic: "strassen" },
		sport: { codes: ["4.2.1"] },
		culture: { codes: ["2.1.7", "2.1.8", "2.1.9"] },
	};

	const forbiddenFiller = [
		/Die Jahresübersicht zeigt alle Bereiche im Überblick/i,
		/The year overview lists every area/i,
		/Die lange Reihe zeigt den Verlauf/i,
		/The long series shows the trend/i,
		/Alle einzelnen Ämter dieser Gruppe stehen auf der Detailseite/i,
		/Every office in this group stands on the detail page/i,
		/gibt es eigene Zahlen im Portal/i,
		/You can also look up/i,
	];

	const builtParityList = buildSyntheticTopicsList({
		topicConfigs: [childcareTopic, fireTopic, roadsTopic, schoolsTopic],
		budget,
		taskTreesByPlanYear: { 2026: taskIndex },
		questionsConfig,
	});
	const builtParityTopics = builtParityList.topics;
	const [builtChildcare, builtFire, builtRoads, builtSchools] = builtParityTopics;

	for (const locale of ["de", "en"]) {
		const model = prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: taskIndex,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats,
			topics: builtParityTopics,
			questionTargets: builtParityList.question_targets,
			questionsConfig,
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		});
		const byId = new Map(model.items.map((it) => [it.id, it]));

		// A second link only where the answer's figures stand on two pages.
		for (const item of model.items) {
			const expectedLinks = TWO_PAGE_QUESTION_IDS.has(item.id) ? 2 : 1;
			assert.equal(
				item.links.length,
				expectedLinks,
				`Review 1 F5 (${locale} ${item.id}): expected ${expectedLinks} link(s), got ${item.links.length}`,
			);
		}

		// Req 6: Q14 says "nur die Gemeinde" / "the municipality" with no municipality name in body.
		const q14 = byId.get("fehler-mitreden");
		assert.ok(q14);
		assert.match(q14.body, locale === "de" ? /nur die Gemeinde/ : /the municipality/);
		assert.equal(q14.body.includes(budget.area.name), false, `${locale} Q14 must not name municipality`);

		// Keep it short: <= 4 figures in headline, 1–2 sentences in body, < 20 words each, no filler.
		for (const item of model.items) {
			assert.ok(
				extractFigureTokens(item.figure).length <= 4,
				`${locale} ${item.id}: headline has > 4 figures: "${item.figure}"`,
			);
			const sentences = splitSentences(item.body);
			assert.ok(sentences.length >= 1 && sentences.length <= 2, `${locale} ${item.id}: body must have 1–2 sentences`);
			for (const s of sentences) {
				assert.ok(countWords(s) < 20, `${locale} ${item.id}: sentence has ${countWords(s)} words: "${s}"`);
			}
			for (const rx of forbiddenFiller) {
				assert.doesNotMatch(item.body, rx, `${locale} ${item.id}: filler found in "${item.body}"`);
			}
		}

		// Req 8 F5: Pin each answer's figures directly to its target page's domain functions.
		const highlights = selectOverviewHighlights(budget);
		const featured = highlights.featuredYear;

		// Q1 vs selectOverviewHighlights
		const q1 = byId.get("haushalt-fehlbetrag");
		assert.ok(q1?.figure.includes(formatSignedChange(featured.best.totals.result, locale)));

		// Q2 vs selectNewestDebtPerResident + backend getInvestments
		const q2 = byId.get("schulden");
		const debt = selectNewestDebtPerResident(financeStats, locale);
		const featInv = buildSyntheticInvestments({
			fiscalYear: featured.fiscal_year,
			fyEntry: featured,
			release: budget.release,
			area: budget.area,
			taskTreesByPlanYear: { [featured.best.plan_year]: taskIndex },
		});
		const invSummary = prepareInvestmentsSummaryModel({
			figures: featInv.default.figures,
			fiscalYear: featured.fiscal_year,
			isActual: featInv.default.is_actual,
			locale,
		});
		const borRow = invSummary.rows.find((r) => r.key === "borrowing");
		const repRow = invSummary.rows.find((r) => r.key === "repayment");
		assert.ok(q2?.figure.includes(debt.totalFormatted));
		assert.ok(q2?.figure.includes(debt.formattedWithUnit));
		assert.ok(q2?.body.includes(borRow.amountShort));
		assert.ok(q2?.body.includes(repRow.amountShort));

		// Q3 vs backend getFlow
		const q3 = byId.get("steuer-euro");
		const featFlow = buildSyntheticFlow({
			fiscalYear: featured.fiscal_year,
			fyEntry: featured,
			release: budget.release,
			area: budget.area,
			taskTreesByPlanYear: { [featured.best.plan_year]: taskIndex },
		});
		assert.equal(featFlow.default.available, true);
		const taxItem = featFlow.default.left_items.find((i) => i.slug_en === "taxes");
		assert.ok(q3?.figure.includes(formatEuroShort(taxItem.amount_eur, locale)));
		assert.ok(q3?.figure.includes(formatShare(taxItem.amount_eur / featFlow.default.side_total_eur, locale)));

		// Q4 vs featured totals + featInv replaced figures
		const q4 = byId.get("nachtrag");
		assert.ok(q4?.figure.includes(formatSignedChangeExact(featured.best.totals.result, locale)));
		assert.ok(q4?.figure.includes(formatSignedChangeExact(featured.best.totals.replaced.result, locale)));
		assert.ok(q4?.body.includes(formatEuroExact(featInv.default.figures.investing_out, locale)));
		assert.ok(q4?.body.includes(formatEuroExact(featInv.default.figures.replaced.investing_out, locale)));

		// Q5 vs prepareLevelExplorer
		const q5 = byId.get("groesste-ausgaben");
		const explorer = prepareLevelExplorer(taskIndex, taskIndex.root, locale, 2026, "task", col, "default", false);
		for (const row of explorer.rows.filter((r) => r.share > 0).slice(0, 3)) {
			assert.ok(q5?.figure.includes(row.amountShort));
		}
		assert.ok(q5?.body.includes(formatEuroShort(getColumnExpensesOrNull(taskIndex.root, col), locale)));

		// Q6 vs backend getTopics figures (Review 1 F6: both childcare AND schools)
		const q6 = byId.get("kitas-schulen");
		const resChildcare = findTopicYear(builtChildcare, 2026);
		const resSchools = findTopicYear(builtSchools, 2026);
		assert.ok(q6?.figure.includes(formatEuroShort(resChildcare.amount_eur, locale)));
		assert.ok(q6?.figure.includes(formatEuroShort(resChildcare.subsidy_eur, locale)));
		assert.ok(q6?.figure.includes(formatEuroShort(resSchools.amount_eur, locale)));
		assert.ok(q6?.figure.includes(formatEuroShort(resSchools.subsidy_eur, locale)));

		// Q7 vs prepareInvestmentsSummaryModel + prepareInvestmentUnits
		const q7 = byId.get("investitionen");
		const invOutRow = invSummary.rows.find((r) => r.key === "investing_out");
		const invUnits = prepareInvestmentUnits({
			view: featInv.default,
			index: taskIndex,
			fiscalYear: 2026,
			unitView: "default",
			locale,
		});
		assert.ok(q7?.figure.includes(invOutRow.amountShort));
		const expectedCount = invUnits.major.length + invUnits.minor.length;
		if (expectedCount > 0) {
			assert.ok(q7?.figure.includes(String(expectedCount)));
		}

		// Q8 vs buildCombinedTaxRates
		const q8 = byId.get("grundsteuer-hebesaetze");
		const combinedRates = buildCombinedTaxRates(financeStats, locale);
		const lastRateRow = combinedRates.tableRows[combinedRates.tableRows.length - 1];
		assert.ok(q8?.figure.includes(lastRateRow.values[0].display));

		// Q10 vs node expenses + preparePlanKindsModel
		const q10 = byId.get("verwaltung-personal");
		const planKinds = preparePlanKindsModel(taskIndex.root, col, 2026, locale);
		const expGroup = planKinds.groups.find((g) => g.id === "expenses");
		const staffRow = expGroup.rows.find((r) => r.row === 11);
		assert.ok(staffRow?.amountExact);
		const staffNum = readRootKindAmountBySlug(taskIndex.root, "staff", col);
		assert.ok(q10?.figure.includes(formatEuroShort(staffNum, locale)));
		assert.ok(
			q10?.figure.includes(formatEuroShort(getColumnExpensesOrNull(taskIndex.byId.get("group-1-1"), col), locale)),
		);
		assert.ok(
			q10?.figure.includes(
				formatEuroShort(getColumnExpensesOrNull(taskIndex.byId.get("unit-produktbudget-11101"), col), locale),
			),
		);

		// Q11 vs backend getTopics & code-slot totals (Review 1 F6: all 4 slots fire, roads, sport, culture)
		const q11 = byId.get("feuerwehr-strassen-sport-kultur");
		const resFire = findTopicYear(builtFire, 2026);
		const resRoads = findTopicYear(builtRoads, 2026);
		const [resSportTopic, resCultureTopic] = buildSyntheticTopicsList({
			topicConfigs: [
				{ id: "sport", nameDe: "Sport", nameEn: "Sport", measure: "expenses", codes: questionsConfig.sport.codes },
				{
					id: "culture",
					nameDe: "Kultur",
					nameEn: "Culture",
					measure: "expenses",
					codes: questionsConfig.culture.codes,
				},
			],
			budget,
			taskTreesByPlanYear: { 2026: taskIndex },
		}).topics;
		assert.ok(q11?.figure.includes(formatEuroShort(resFire.amount_eur, locale)));
		assert.ok(q11?.figure.includes(formatEuroShort(resRoads.amount_eur, locale)));
		assert.ok(q11?.figure.includes(formatEuroShort(findTopicYear(resSportTopic, 2026).amount_eur, locale)));
		assert.ok(q11?.figure.includes(formatEuroShort(findTopicYear(resCultureTopic, 2026).amount_eur, locale)));
	}

	// Q9 vs getIncome levies on fixture-taxes (which has 6.1.1 & 6.1.2)
	const taxesBudget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const taxesPlan = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const taxesTask = indexLensTree(
		JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8")),
	);
	const taxesIncome = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/income/2026.json"), "utf8"),
	);
	const levies = taxesIncome.default.levies;
	const expectedLevy =
		levies.district_levy?.amount_eur ?? levies.transfers.total_eur ?? levies.transfers.check.printed_row_eur;
	for (const locale of ["de", "en"]) {
		const mTax = prepareQuestionsPageModel({
			locale,
			budget: taxesBudget,
			documents,
			featuredPlan: taxesPlan,
			featuredTaskIndex: taxesTask,
			featuredAccounts: null,
			featuredIncome: taxesIncome,
			financeStats: null,
			topics: [],
			questionsConfig: {},
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		});
		const q9 = mTax.items.find((it) => it.id === "kreis-land-zinsen");
		assert.ok(q9, `${locale}: Q9 must exist on fixture-taxes`);
		assert.ok(
			q9.figure.includes(formatEuroShort(expectedLevy, locale)),
			`${locale}: Q9 levy must match getIncome levies`,
		);
	}
});

test("hh-questions-2 Req 7: astro build fails loudly naming any dead [questions] entry in instance.toml", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "hh-questions-dead-"));
	try {
		const baseInst = await readFile(path.join(taxesFixtureDir, "instance.toml"), "utf8");
		const deadInstPath = path.join(tmpRoot, "instance.toml");
		await writeFile(deadInstPath, `${baseInst}\n\n[questions]\nsport = { codes = ["9.9.9"] }\n`, "utf8");
		const res = runAstroBuildRaw(taxesApiRoot, path.join(tmpRoot, "dist"), {
			HAUSHALT_INSTANCE_FILE: deadInstPath,
		});
		assert.notEqual(res.status, 0, "Build must fail when [questions] contains an unmatched code");
		assert.match(
			`${res.stdout}\n${res.stderr}`,
			/sport.*9\.9\.9|9\.9\.9.*sport/,
			`Build error must name the dead [questions] entry, got:\n${res.stderr}`,
		);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

// ---------------------------------------------------------------------------
// 2. Full built-site & Chromium CDP verification on synthetic fixture
// ---------------------------------------------------------------------------

test("Requirements 1–8: built synthetic fixture, figure parity, M3, M4, Req 8, directory search, Chromium + axe-core", async (t) => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "hh-questions-test-"));
	try {
		// Clone synthetic fixture-taxes + finance-stats and add:
		//  - all-zero indicator (social_benefits_per_resident = 0 throughout)
		//  - synthetic instance.toml with [[unit_synonyms]] and [[outside_core_budget]] for 0-EUR unit 1.1.2.2
		const apiDir = path.join(tmpRoot, "haushalt-api");
		const statsDir = path.join(tmpRoot, "stats-api");
		await mkdir(apiDir, { recursive: true });
		await mkdir(statsDir, { recursive: true });
		await cp(taxesApiRoot, apiDir, { recursive: true });
		await cp(statsFixtureApiRoot, statsDir, { recursive: true });

		// Make social_benefits_per_resident strictly 0 across all years in the synthetic finance-stats copy.
		const statsJsonPath = path.join(statsDir, "v1/finance-stats/999990000000.json");
		const statsJson = JSON.parse(await readFile(statsJsonPath, "utf8"));
		const socialInd = statsJson.indicators.find((ind) => ind.code === "social_benefits_per_resident");
		assert.ok(socialInd, "Synthetic finance-stats fixture must contain social_benefits_per_resident");
		for (const pt of socialInd.values) {
			pt.value = 0;
		}
		await writeFile(statsJsonPath, JSON.stringify(statsJson, null, 2), "utf8");

		// Copy fixture-taxes instance.toml and append synthetic [[unit_synonyms]] and [[outside_core_budget]].
		const instancePath = path.join(tmpRoot, "instance.toml");
		const baseInstanceToml = await readFile(path.join(taxesFixtureDir, "instance.toml"), "utf8");
		const syntheticInstanceToml = `${baseInstanceToml}

[[unit_synonyms]]
codes = ["1.1.1"]
terms_de = ["Bürgermeister", "Politik", "Gemeindevertretung"]
terms_en = ["mayor", "politics", "council"]

[[unit_synonyms]]
codes = ["2.1.9"]
terms_de = ["Verein", "Vereine"]
terms_en = ["club", "clubs"]

[[outside_core_budget]]
codes = ["1.1.2.2"]
note_de = "Diese Aufgabe ist im Musterkreis an einen Zweckverband übertragen (Haushaltsplan 2026, S. 42)."
note_en = "This task is delegated to an inter-municipal association in Musterkreis (Budget plan 2026, p. 42)."

[questions]
schools = { codes = ["2.1"] }
administration = { codes = ["1.1"] }
council = { codes = ["1.1.1"] }
fire = { codes = ["1.2.1"] }
culture = { codes = ["2.1.7", "2.1.8", "2.1.9"] }
`;
		await writeFile(instancePath, syntheticInstanceToml, "utf8");
		await enrichApiDir(apiDir, { instanceFile: instancePath });

		const { distDir } = buildSiteCached(apiDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: statsDir,
			HAUSHALT_INSTANCE_FILE: instancePath,
		});

		// --- Req 1, 2, 3, 4: Static /fragen/ and /en/questions/ ---
		await t.test("Req 1, 2, 3: static Q&A pages, intro, anchors, word counts, figure parity, shared gaps", async () => {
			for (const locale of ["de", "en"]) {
				const qRoute = routes.questions[locale];
				const qHtml = await readFile(routeToDistFile(distDir, qRoute), "utf8");

				// No client-side script inside <main>, no FAQPage markup, no fold-in-fold inside answers, no search/chart in <main>.
				const mainHtml = qHtml.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
				assert.ok(mainHtml.length > 0, `${qRoute}: missing <main>`);
				assert.doesNotMatch(mainHtml, /<script\b/i, `${qRoute}: must carry no script inside <main>`);
				assert.doesNotMatch(qHtml, /FAQPage/i, `${qRoute}: must carry no FAQPage structured data`);
				const listHtml = mainHtml.match(/<ol\b[^>]*data-questions-list[^>]*>([\s\S]*?)<\/ol>/i)?.[1] ?? "";
				assert.ok(listHtml.length > 0, `${qRoute}: missing <ol data-questions-list>`);
				assert.doesNotMatch(listHtml, /<details\b/i, `${qRoute}: must carry no fold-in-fold <details> inside answers`);
				assert.doesNotMatch(mainHtml, /<input\b|<svg\b/i, `${qRoute}: must carry no search input or chart`);

				// Intro <= 5 short sentences.
				const introHtml = mainHtml.match(/<div\b[^>]*data-questions-intro[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
				const introSentences = splitSentences(stripTags(introHtml));
				assert.ok(
					introSentences.length >= 3 && introSentences.length <= 5,
					`${qRoute}: intro must have 3–5 short sentences, got ${introSentences.length}`,
				);
				for (const s of introSentences) {
					assert.ok(countWords(s) < 20, `${qRoute}: intro sentence too long (${countWords(s)} words): "${s}"`);
				}

				// Ask AI links at both top and bottom.
				assert.match(mainHtml, /data-questions-ask-ai-top/, `${qRoute}: missing top Ask AI link`);
				assert.match(mainHtml, /data-questions-ask-ai-bottom/, `${qRoute}: missing bottom Ask AI link`);

				// Extract all rendered Q&A items in order.
				const itemMatches = [
					...listHtml.matchAll(/<li\b[^>]*id="([^"]+)"[^>]*data-question-card="([^"]+)"[^>]*>([\s\S]*?)<\/li>/gi),
				];
				assert.ok(itemMatches.length >= 10, `${qRoute}: expected >= 10 rendered questions, got ${itemMatches.length}`);

				// Canonical order check against questionIds.
				const renderedIds = itemMatches.map((m) => m[1]);
				const canonicalOrder = questionIds.filter((id) => renderedIds.includes(id));
				assert.deepEqual(renderedIds, canonicalOrder, `${qRoute}: questions must follow canonical report order`);

				// Every item: figure (<= 4 figures) + 1–2 short sentences (< 20 words each) + 1–2 direct links.
				const itemsById = new Map();
				for (const [, id, dataId, bodyHtml] of itemMatches) {
					assert.equal(id, dataId, `${qRoute}: id and data-question-item must match`);
					const figRawHtml = bodyHtml.match(/<p\b[^>]*data-question-figure[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
					const figText = stripTags(figRawHtml);
					const ansText = stripTags(bodyHtml.match(/<p\b[^>]*data-question-body[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
					const links = [...bodyHtml.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi)];
					assert.ok(figText.length > 0, `${qRoute}#${id}: missing figure/status line`);
					assert.ok(ansText.length > 0, `${qRoute}#${id}: missing body text`);
					assert.ok(
						extractFigureTokens(figText).length <= 4,
						`${qRoute}#${id}: headline must have <= 4 figures: "${figText}"`,
					);
					// This fixture has one Q6 topic and no planned loans: only staff costs stand on a second page.
					const expectedLinks = id === "verwaltung-personal" ? 2 : 1;
					assert.equal(
						links.length,
						expectedLinks,
						`${qRoute}#${id}: expected ${expectedLinks} link(s), got ${links.length}`,
					);
					const bodySentences = splitSentences(ansText);
					assert.ok(
						bodySentences.length >= 1 && bodySentences.length <= 2,
						`${qRoute}#${id}: body must have 1–2 sentences`,
					);
					for (const s of bodySentences) {
						assert.ok(countWords(s) < 20, `${qRoute}#${id}: sentence has ${countWords(s)} words (>= 20): "${s}"`);
					}
					itemsById.set(id, {
						figRawHtml,
						figText,
						ansText,
						href: links[0][1],
						hrefs: links.map((l) => l[1]),
						linksHtml: links.map((l) => l[2]),
					});
				}

				// R2-F1 & Req 8 F4: Q10 reports administration group, council unit, and whole-budget staff;
				// on EN pages, German unit/group names carry lang="de" in BOTH figure and link label.
				const q10 = itemsById.get("verwaltung-personal");
				assert.ok(q10, `${qRoute}: Q10 must be present`);
				assert.match(
					q10.href,
					/\/group-1-1\/#bild$/,
					`R2-F1 ${qRoute}#verwaltung-personal: must link to parent group-1-1 (without 1.2), got "${q10.href}"`,
				);
				assert.match(
					q10.figText,
					locale === "de" ? /Gremien und Verwaltung\s+3,0\s+Mio\.\s+€/ : /Gremien und Verwaltung\s+€3\.0\s+million/,
					`R2-F1 ${qRoute}#verwaltung-personal: must include council unit amount, got "${q10.figText}"`,
				);
				if (locale === "en") {
					assert.match(
						q10.figRawHtml,
						/<span\b[^>]*lang="de"[^>]*>Gremien und Verwaltung<\/span>/,
						`R2-F3 ${qRoute}#verwaltung-personal: German unit name on EN page must carry lang="de"`,
					);
					assert.match(
						q10.linksHtml[0],
						/<span\b[^>]*lang="de"[^>]*>Steuerung und Service<\/span>/,
						`Req 8 F4 ${qRoute}#verwaltung-personal: EN link with German group name must carry lang="de", got "${q10.linksHtml[0]}"`,
					);
				}

				// R2-F6: DE Q9 body must not say "Einnahmenseite" for expense amounts.
				if (locale === "de") {
					const q9 = itemsById.get("kreis-land-zinsen");
					assert.ok(q9, `${qRoute}: Q9 must be present`);
					assert.doesNotMatch(
						q9.ansText,
						/Einnahmenseite/i,
						`R2-F6 ${qRoute}#kreis-land-zinsen: must not say "Einnahmenseite" for levies/interest`,
					);
				}

				// Verify every internal link resolves to an existing built page and anchor, and every numeric answer carries figures.
				for (const [id, item] of itemsById) {
					if (NON_NUMERIC_QUESTION_IDS.has(id)) continue;
					const figTokens = extractFigureTokens(item.figText);
					assert.ok(figTokens.length > 0, `${qRoute}#${id}: expected at least one numeric token in "${item.figText}"`);
					for (const linkHref of item.hrefs) {
						assert.ok(linkHref.startsWith("/"), `${qRoute}#${id}: expected internal link, got "${linkHref}"`);
						const [routePath, anchor] = linkHref.split("#");
						const targetHtml = await readFile(routeToDistFile(distDir, routePath), "utf8");
						if (anchor) {
							assert.ok(
								targetHtml.includes(`id="${anchor}"`),
								`${qRoute}#${id}: anchor #${anchor} not found on ${routePath}`,
							);
						}
					}
					if (id === "investitionen") {
						const targetHtml = await readFile(routeToDistFile(distDir, item.href.split("#")[0]), "utf8");
						const targetMainHtml = targetHtml.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? targetHtml;
						const countMatch = item.figText.match(/(\d+)\s+(?:Vorhaben|projects)/i);
						if (countMatch) {
							const expectedCount = Number(countMatch[1]);
							const unitLinks = new Set(
								[...targetMainHtml.matchAll(/href="\/(?:en\/)?\d{4}\/(?:plan\/)?(?:einheit|unit)\/([^/"#]+)\//g)].map(
									(m) => m[1],
								),
							);
							assert.equal(
								unitLinks.size,
								expectedCount,
								`R2-F2 ${qRoute}#investitionen: project count ${expectedCount} must match ${unitLinks.size} unit links on ${item.href}`,
							);
						}
					}
				}

				// Req 3: single source of truth — /methode/ ("Was noch fehlt") uses exact same gap sentences as /fragen/.
				const methodHtml = await readFile(routeToDistFile(distDir, routes.method[locale]), "utf8");
				const missingSec =
					methodHtml.match(/<section\b[^>]*data-method-section="missing"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
				assert.ok(missingSec.length > 0, `${routes.method[locale]}: missing [data-method-section="missing"]`);
				const missingPlain = stripTags(missingSec);
				const qPlain = stripTags(mainHtml);
				const hasSupplementQuestion = itemsById.has("nachtrag");
				for (const gapId of DATA_GAP_IDS) {
					assert.match(
						missingSec,
						new RegExp(`data-data-gap="${gapId}"`),
						`${routes.method[locale]}: missing gap ${gapId}`,
					);
					if (gapId === "reasons-for-changes" && !hasSupplementQuestion) continue;
					const gapItemHtml = missingSec.match(
						new RegExp(`<li\\b[^>]*data-data-gap="${gapId}"[^>]*>([\\s\\S]*?)<\\/li>`, "i"),
					)?.[1];
					assert.ok(gapItemHtml);
					// Extract the sentence text (excluding the <strong> title and link) in /methode/ and verify it appears verbatim in /fragen/.
					const beforeLink = stripTags(
						gapItemHtml.replace(/<strong\b[\s\S]*?<\/strong>/gi, "").replace(/<a\b[\s\S]*?<\/a>/gi, ""),
					);
					assert.ok(
						qPlain.includes(beforeLink),
						`${qRoute}: must share exact gap sentence from /methode/ for ${gapId}: "${beforeLink}" (method had: "${missingPlain}")`,
					);
				}
			}
		});

		// Also verify Q4 and all 5 shared data gaps on the supplemented default fixture (includes Q4 nachtrag).
		await t.test("F3 & Req 3: supplemented fixture verifies Q4 and all 5 shared gaps", async () => {
			const { distDir: suppDist } = buildSiteCached(defaultFixtureApiRoot, {
				BEVOELKERUNG_API_DIR: popFixtureApiRoot,
				FINANZSTATISTIK_API_DIR: statsFixtureApiRoot,
			});
			for (const locale of ["de", "en"]) {
				const qRoute = routes.questions[locale];
				const qHtml = await readFile(routeToDistFile(suppDist, qRoute), "utf8");
				const listHtml = qHtml.match(/<ol\b[^>]*data-questions-list[^>]*>([\s\S]*?)<\/ol>/i)?.[1] ?? "";
				const cards = [
					...listHtml.matchAll(/<li\b[^>]*id="([^"]+)"[^>]*data-question-card="([^"]+)"[^>]*>([\s\S]*?)<\/li>/gi),
				];
				const ids = new Set(cards.map((m) => m[1]));
				assert.ok(ids.has("nachtrag"), `${qRoute}: supplemented fixture must render Q4 (nachtrag)`);

				for (const [, id, , bodyHtml] of cards) {
					if (NON_NUMERIC_QUESTION_IDS.has(id)) continue;
					const figText = stripTags(bodyHtml.match(/<p\b[^>]*data-question-figure[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
					const links = [...bodyHtml.matchAll(/<a\b[^>]*href="([^"]+)"/gi)].map((m) => m[1]);
					assert.ok(
						extractFigureTokens(figText).length > 0,
						`${qRoute}#${id}: expected numeric tokens in "${figText}"`,
					);
					assert.ok(links.length >= 1, `${qRoute}#${id}: expected at least 1 link`);
					for (const linkHref of links) {
						const [routePath, anchor] = linkHref.split("#");
						const targetHtml = await readFile(routeToDistFile(suppDist, routePath), "utf8");
						if (anchor) {
							assert.ok(
								targetHtml.includes(`id="${anchor}"`),
								`${qRoute}#${id}: missing anchor #${anchor} on ${routePath}`,
							);
						}
					}
				}
			}
		});

		// Optional live-release parity check (runs when VERIFY_LIVE_API_DIR is set; zero municipal figures in test).
		await t.test(
			"R2-F2 (optional live release): figure + body + count parity when VERIFY_LIVE_API_DIR is set",
			async (st) => {
				const liveApiDir = process.env.VERIFY_LIVE_API_DIR?.trim();
				if (!liveApiDir) {
					st.skip("VERIFY_LIVE_API_DIR not set");
					return;
				}
				const { distDir: liveDist } = buildSiteCached(liveApiDir, {
					BEVOELKERUNG_API_DIR: process.env.VERIFY_LIVE_POP_DIR?.trim() || undefined,
					FINANZSTATISTIK_API_DIR: process.env.VERIFY_LIVE_STATS_DIR?.trim() || undefined,
				});
				for (const locale of ["de", "en"]) {
					const qRoute = routes.questions[locale];
					const qHtml = await readFile(routeToDistFile(liveDist, qRoute), "utf8");
					const listHtml = qHtml.match(/<ol\b[^>]*data-questions-list[^>]*>([\s\S]*?)<\/ol>/i)?.[1] ?? "";
					const cards = [
						...listHtml.matchAll(/<li\b[^>]*id="([^"]+)"[^>]*data-question-card="([^"]+)"[^>]*>([\s\S]*?)<\/li>/gi),
					];
					assert.ok(cards.length >= 10, `${qRoute}: expected >= 10 questions on live release`);
					for (const [, id, , bodyHtml] of cards) {
						const figText = stripTags(bodyHtml.match(/<p\b[^>]*data-question-figure[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
						const ansText = stripTags(bodyHtml.match(/<p\b[^>]*data-question-body[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
						const links = [...bodyHtml.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi)];
						assert.ok(
							extractFigureTokens(figText).length <= 4,
							`live ${qRoute}#${id}: headline must have <= 4 figures: "${figText}"`,
						);
						const bodySentences = splitSentences(ansText);
						assert.ok(
							bodySentences.length >= 1 && bodySentences.length <= 2,
							`live ${qRoute}#${id}: body must have 1–2 sentences`,
						);
						for (const s of bodySentences) {
							assert.ok(countWords(s) < 20, `live ${qRoute}#${id}: sentence >= 20 words: "${s}"`);
						}
						const expectedLiveLinks = TWO_PAGE_QUESTION_IDS.has(id) ? 2 : 1;
						assert.equal(
							links.length,
							expectedLiveLinks,
							`live Review 1 F5 ${qRoute}#${id}: expected ${expectedLiveLinks} link(s), got ${links.length}`,
						);
						if (NON_NUMERIC_QUESTION_IDS.has(id)) continue;
						assert.ok(
							extractFigureTokens(figText).length > 0,
							`live ${qRoute}#${id}: expected numeric tokens in "${figText}"`,
						);
						for (const [, linkHref] of links) {
							const [routePath, anchor] = linkHref.split("#");
							const targetHtml = await readFile(routeToDistFile(liveDist, routePath), "utf8");
							if (anchor) {
								assert.ok(
									targetHtml.includes(`id="${anchor}"`),
									`live ${qRoute}#${id}: missing anchor #${anchor} on ${routePath}`,
								);
							}
						}
						if (id === "investitionen") {
							const targetHtml = await readFile(routeToDistFile(liveDist, links[0][1].split("#")[0]), "utf8");
							const targetMainHtml = targetHtml.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? targetHtml;
							const countMatch = figText.match(/(\d+)\s+(?:Vorhaben|projects)/i);
							if (countMatch) {
								const expectedCount = Number(countMatch[1]);
								const unitLinks = new Set(
									[...targetMainHtml.matchAll(/href="\/(?:en\/)?\d{4}\/(?:plan\/)?(?:einheit|unit)\/([^/"#]+)\//g)].map(
										(m) => m[1],
									),
								);
								assert.equal(unitLinks.size, expectedCount, `live ${qRoute}#investitionen: project count mismatch`);
							}
						}
					}
				}
			},
		);

		// --- Req 4: Discoverability across site ---
		await t.test("Req 4: discoverability on home, /ki-fragen/, nav, footer, 404, llms.txt, sitemap", async () => {
			for (const locale of ["de", "en"]) {
				const homeHtml = await readFile(routeToDistFile(distDir, routes.home[locale]), "utf8");
				const topicsIdx = homeHtml.indexOf("data-home-topics");
				const askIdx = homeHtml.indexOf("data-home-ask-ai");
				const qIdx = homeHtml.indexOf("data-home-questions-link-row");
				assert.ok(askIdx > 0 && qIdx > 0, `${locale} home: missing Ask AI or Questions link`);
				assert.ok(qIdx > askIdx, `${locale} home: Questions link must stand below Ask AI`);
				if (topicsIdx > 0) {
					assert.ok(qIdx > topicsIdx, `${locale} home: Questions link must stand after Häufig gesucht`);
				}

				const askAiHtml = await readFile(routeToDistFile(distDir, routes.askAi[locale]), "utf8");
				assert.match(askAiHtml, /data-ask-ai-questions-link/, `${locale} /ki-fragen/: missing back-link to questions`);
				assert.ok(
					askAiHtml.includes(`href="${routes.questions[locale]}"`),
					`${locale} /ki-fragen/: back-link must point to ${routes.questions[locale]}`,
				);
			}

			const llmsTxt = await readFile(path.join(distDir, "llms.txt"), "utf8");
			assert.ok(llmsTxt.includes("/fragen/"), "llms.txt must list /fragen/");
			assert.ok(llmsTxt.includes("/en/questions/"), "llms.txt must list /en/questions/");

			const sitemapXml = await readFile(path.join(distDir, "sitemap.xml"), "utf8");
			assert.ok(sitemapXml.includes("/fragen/"), "sitemap.xml must include /fragen/");
			assert.ok(sitemapXml.includes("/en/questions/"), "sitemap.xml must include /en/questions/");
		});

		// --- Req 6 (M4), Req 7 (M3), Req 8: Built HTML checks ---
		await t.test(
			"Req 6 (M4), Req 7 (M3), Req 8: bridging line, zero-series on /statistik/, outside-core-budget note",
			async () => {
				// Req 6 (M4): unit-produktbudget-21101 has inc=600k, exp=3000k, res=-2440k (diff = -40k) -> bridge shown.
				// unit-produktbudget-11101 has inc=600k, exp=3000k, res=-2400k (diff = 0) -> no bridge.
				const bridgedDe = await readFile(routeToDistFile(distDir, "/2026/einheit/produktbudget-21101/"), "utf8");
				assert.match(bridgedDe, /data-result-bridge/, "Unit with result != income - expenses must render bridge line");
				const bridgedEn = await readFile(routeToDistFile(distDir, "/en/2026/unit/produktbudget-21101/"), "utf8");
				assert.match(
					bridgedEn,
					/data-result-bridge/,
					"EN unit with result != income - expenses must render bridge line",
				);

				const cleanDe = await readFile(routeToDistFile(distDir, "/2026/einheit/produktbudget-11101/"), "utf8");
				assert.doesNotMatch(
					cleanDe,
					/data-result-bridge/,
					"Unit with result === income - expenses must not render bridge",
				);

				// Req 7 (M3): social_benefits_per_resident (all zero) renders sentence + table row, no chart; no duplicate ticks.
				for (const route of ["/statistik/", "/en/statistics/"]) {
					const statsHtml = await readFile(routeToDistFile(distDir, route), "utf8");
					assert.match(
						statsHtml,
						/data-zero-indicator="social_benefits_per_resident"/,
						`${route}: all-zero indicator must render [data-zero-indicator] plain sentence`,
					);
					assert.doesNotMatch(
						statsHtml,
						/data-indicator-card="social_benefits_per_resident"/,
						`${route}: all-zero indicator must NOT render a chart`,
					);
					// Table still keeps its row.
					assert.match(
						statsHtml,
						/<table[\s\S]*?(?:Soziale Leistungen|Social transfer benefits)/i,
						`${route}: full comparison table must still hold the all-zero indicator row`,
					);
				}

				// Zero duplicate y-axis tick labels within any axis panel across every SVG on /statistik/ and /entwicklung/.
				for (const route of ["/statistik/", "/en/statistics/", "/entwicklung/", "/en/development/"]) {
					const html = await readFile(routeToDistFile(distDir, route), "utf8");
					const svgs = [...html.matchAll(/<svg\b[^>]*>([\s\S]*?)<\/svg>/gi)];
					assert.ok(svgs.length > 0, `${route}: expected SVGs`);
					for (let i = 0; i < svgs.length; i += 1) {
						const panels = [[]];
						let prevY = null;
						for (const m of svgs[i][1].matchAll(
							/<text\b([^>]*class="[^"]*(?:y-tick|chart-y|axis-tick)[^"]*"[^>]*)>([^<]+)<\/text>/gi,
						)) {
							const y = Number.parseFloat(m[1].match(/\by="([^"]+)"/)?.[1] ?? "0");
							// A single panel renders ticks top-down or bottom-up monotonically; a large jump in y starts a new panel.
							if (prevY !== null && y > prevY + 20) {
								panels.push([]);
							}
							panels[panels.length - 1].push(m[2].trim());
							prevY = y;
						}
						for (let p = 0; p < panels.length; p += 1) {
							const tickLabels = panels[p];
							assert.equal(
								new Set(tickLabels).size,
								tickLabels.length,
								`${route} SVG #${i} panel #${p}: duplicate y-axis ticks: ${tickLabels.join(", ")}`,
							);
						}
					}
				}

				// Req 8: 0 EUR unit 1.1.2.2 (produktbudget-11203) shows outside-core-budget note with doc & page; non-zero does not.
				const zeroUnitDe = await readFile(routeToDistFile(distDir, "/2026/einheit/produktbudget-11203/"), "utf8");
				assert.match(zeroUnitDe, /data-outside-core-budget-note/, "0 EUR unit must render outside-core-budget note");
				assert.ok(zeroUnitDe.includes("Haushaltsplan 2026") && zeroUnitDe.includes("42"));

				const zeroUnitEn = await readFile(routeToDistFile(distDir, "/en/2026/unit/produktbudget-11203/"), "utf8");
				assert.match(zeroUnitEn, /data-outside-core-budget-note/, "EN 0 EUR unit must render outside-core-budget note");
				assert.ok(zeroUnitEn.includes("Haushaltsplan 2026") && zeroUnitEn.includes("42"));

				assert.doesNotMatch(
					cleanDe,
					/data-outside-core-budget-note/,
					"Non-zero unit must never render outside-core-budget note",
				);
			},
		);

		// --- Live Chromium CDP: Req 5 search interaction, 375 & 1280 px, light & dark, print, axe-core ---
		const chromeBin = findHeadlessChrome();
		if (chromeBin) {
			const srv = await startDistServer(distDir);
			const browser = await launchCdpBrowser(chromeBin);
			const axe = await loadAxeCoreSource();
			try {
				await t.test(
					"Req 5 (Chromium): unit synonyms, non-unit question shortcuts, and zero-hit fallback links",
					async () => {
						await browser.setViewport(1280, 900);
						await browser.goto(`${srv.origin}/2026/verzeichnis/`);

						const runSearch = async (query) =>
							browser.eval(`(() => {
							const input = document.querySelector("[data-directory-search-input]");
							input.value = ${JSON.stringify(query)};
							input.dispatchEvent(new Event("input", { bubbles: true }));
							const visibleRows = [...document.querySelectorAll("[data-directory-row]")].filter((el) => !el.hidden);
							const visibleQuestions = [...document.querySelectorAll("[data-directory-question-row]")].filter((el) => !el.hidden);
							const emptyBox = document.querySelector("[data-directory-empty-ask]");
							return {
								rowLinks: visibleRows.map((el) => el.querySelector("a")?.getAttribute("href") ?? ""),
								questionLinks: visibleQuestions.map((el) => el.querySelector("a")?.getAttribute("href") ?? ""),
								emptyVisible: emptyBox ? !emptyBox.hidden : false,
								emptyHrefs: emptyBox && !emptyBox.hidden
									? [...emptyBox.querySelectorAll("a")].map((a) => a.getAttribute("href"))
									: [],
							};
						})()`);

						// Unit synonyms from synthetic instance.toml
						const bm = await runSearch("Bürgermeister");
						assert.ok(
							bm.rowLinks.some((h) => h.includes("produktbudget-11101")),
							`Expected Bürgermeister synonym to match produktbudget-11101, got ${JSON.stringify(bm)}`,
						);
						const verein = await runSearch("Verein");
						assert.ok(
							verein.rowLinks.some((h) => h.includes("produktbudget-21109")),
							`Expected Verein synonym to match produktbudget-21109, got ${JSON.stringify(verein)}`,
						);

						// Non-unit everyday words lead to /fragen/#<anchor>
						for (const [word, expectedAnchor] of [
							["Schulden", "/fragen/#schulden"],
							["Rücklage", "/fragen/#ruecklagen-gemeindewerke"],
							["Hebesatz", "/fragen/#grundsteuer-hebesaetze"],
							["Gemeindewerke", "/fragen/#ruecklagen-gemeindewerke"],
							["Eigenbetrieb", "/fragen/#ruecklagen-gemeindewerke"],
						]) {
							const res = await runSearch(word);
							assert.ok(
								res.questionLinks.includes(expectedAnchor),
								`Expected "${word}" to surface ${expectedAnchor}, got ${JSON.stringify(res)}`,
							);
							assert.equal(res.emptyVisible, false, `"${word}" must not show empty state`);
						}

						// Zero-hit search shows questions, statistics, glossary, and Ask AI links
						const empty = await runSearch("xyzzy-kein-treffer");
						assert.equal(empty.emptyVisible, true, "Zero-hit search must reveal empty-state links");
						for (const expected of ["/fragen/", "/statistik/", "/glossar/", "/ki-fragen/"]) {
							assert.ok(
								empty.emptyHrefs.includes(expected),
								`Empty state must link to ${expected}, got ${JSON.stringify(empty.emptyHrefs)}`,
							);
						}
					},
				);

				await t.test(
					"Chromium + axe-core: 375px & 1280px, light & dark, print, zero overflow and zero a11y violations",
					async (st) => {
						const routesToCheck = [
							"/fragen/",
							"/en/questions/",
							"/methode/",
							"/statistik/",
							"/2026/verzeichnis/",
							"/2026/einheit/produktbudget-21101/",
							"/2026/einheit/produktbudget-11203/",
						];
						for (const vw of [1280, 375]) {
							await browser.setViewport(vw, 900);
							for (const route of routesToCheck) {
								await browser.goto(`${srv.origin}${route}`);
								for (const theme of ["light", "dark"]) {
									await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)};`);
									const layout = await browser.eval(`(() => ({
										sw: document.documentElement.scrollWidth,
										vw: window.innerWidth,
									}))()`);
									assert.ok(
										layout.sw <= layout.vw,
										`${vw}px ${theme} ${route}: horizontal overflow ${layout.sw} > ${layout.vw}`,
									);

									if (axe) {
										await browser.eval(`(() => {
											if (!window.axe) {
												const s = document.createElement("script");
												s.textContent = ${JSON.stringify(axe.source)};
												document.head.appendChild(s);
											}
										})()`);
										const violations = await browser.eval(`(async () => {
											const res = await window.axe.run(document, {
												runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] },
											});
											return res.violations.map((v) => ({
												id: v.id,
												impact: v.impact,
												nodes: v.nodes.slice(0, 3).map((n) => n.html.slice(0, 140)),
											}));
										})()`);
										assert.deepEqual(
											violations,
											[],
											`${vw}px ${theme} ${route}: axe violations: ${JSON.stringify(violations)}`,
										);
									}
								}
							}
						}
						if (!axe) {
							st.diagnostic("axe-core bundle not installed; skipped axe assertions");
						}

						// @media print check on /fragen/ and /en/questions/
						await browser.setViewport(1280, 900);
						await browser.send("Emulation.setEmulatedMedia", { media: "print" });
						try {
							for (const route of ["/fragen/", "/en/questions/"]) {
								await browser.goto(`${srv.origin}${route}`);
								const printState = await browser.eval(`(() => ({
									items: document.querySelectorAll("[data-question-card]").length,
									visibleItems: [...document.querySelectorAll("[data-question-card]")].filter(
										(el) => getComputedStyle(el).display !== "none"
									).length,
									sw: document.documentElement.scrollWidth,
									vw: window.innerWidth,
								}))()`);
								assert.ok(
									printState.items >= 10 && printState.visibleItems === printState.items,
									`${route}: print items`,
								);
								assert.ok(printState.sw <= printState.vw, `${route} print: horizontal overflow`);
							}
						} finally {
							await browser.send("Emulation.setEmulatedMedia", { media: "" });
						}
					},
				);
			} finally {
				await browser.close();
				await srv.close();
			}
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("review_1 L7: [questions] code target drops 0 EUR placeholder parts and links directly to the single active unit", () => {
	const budget = {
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
					pages: 100,
					fetched_at: "2026-01-01T00:00:00Z",
					tables: 10,
					held_back: 0,
					held_back_tables: [],
				},
				units: 2,
				totals: [
					{
						fiscal_year: 2026,
						role: "plan",
						income: 100_000,
						expenses: 500_000,
						result: -400_000,
						transfers: 0,
						cash_in: null,
						cash_out: null,
						cash_balance: null,
						held_back: 0,
					},
				],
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
						income: 100_000,
						expenses: 500_000,
						result: -400_000,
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
						income: 100_000,
						expenses: 500_000,
						result: -400_000,
						transfers: 0,
						cash_in: null,
						cash_out: null,
						cash_balance: null,
						held_back: 0,
					},
				},
				accounts: null,
				other: [],
			},
		],
	};
	const taskIndex = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: budget.plans[0].totals,
			},
			{
				id: "area-3",
				parent: "root",
				kind: "area",
				label: "Soziales und Jugend",
				code: "3",
				unit: null,
				figures: budget.plans[0].totals,
			},
			{
				id: "u-kita-active",
				parent: "area-3",
				kind: "unit",
				label: "Tageseinrichtungen für Kinder",
				code: "3.6.5.01",
				unit: {
					slug: "produktbudget-36501",
					level: "Produktbudget",
					key: "36501",
					code: "3.6.5.01",
					name: "Tageseinrichtungen für Kinder",
				},
				figures: [
					{
						fiscal_year: 2026,
						role: "plan",
						income: 100_000,
						expenses: 500_000,
						result: -400_000,
						transfers: 0,
						cash_in: null,
						cash_out: null,
						cash_balance: null,
						held_back: 0,
					},
				],
			},
			{
				// 0 EUR placeholder unit under 3.6.5 (no moved_to) must not turn a single active unit into a directory link.
				id: "u-kita-zero",
				parent: "area-3",
				kind: "unit",
				label: "Kita Leerposten",
				code: "3.6.5.02",
				unit: {
					slug: "produktbudget-36502",
					level: "Produktbudget",
					key: "36502",
					code: "3.6.5.02",
					name: "Kita Leerposten",
				},
				figures: [
					{
						fiscal_year: 2026,
						role: "plan",
						income: 0,
						expenses: 0,
						result: 0,
						transfers: 0,
						cash_in: null,
						cash_out: null,
						cash_balance: null,
						held_back: 0,
					},
				],
			},
		],
	});
	const l7Cfg = { childcare: { codes: ["3.6.5"] } };
	const l7Targets = buildSyntheticTopicsList({
		budget,
		taskTreesByPlanYear: { 2026: taskIndex },
		questionsConfig: l7Cfg,
	}).question_targets;
	const model = prepareQuestionsPageModel({
		locale: "de",
		budget,
		documents: [budget.plans[0].document],
		featuredPlan: budget.plans[0],
		featuredTaskIndex: taskIndex,
		featuredAccounts: null,
		generalFinanceDetails: new Map(),
		financeStats: null,
		topics: [],
		questionTargets: l7Targets,
		questionsConfig: l7Cfg,
		taxOverview: null,
		areasEn: null,
		supplementedYear: null,
	});
	const q6 = model.items.find((it) => it.id === "kitas-schulen");
	assert.ok(q6, "expected Q6 for childcare code target");
	assert.equal(
		q6.links[0]?.href,
		"/2026/einheit/produktbudget-36501/#bild",
		`L7: 0 EUR placeholder must be dropped so Q6 links directly to the active unit (got ${JSON.stringify(q6.links)})`,
	);
	assert.ok(
		q6.links[0]?.label.includes("Tageseinrichtungen für Kinder"),
		`L7: link must carry the active unit's name (got "${q6.links[0]?.label}")`,
	);
});

test("review_2 M2: [questions] code target keeps unreported (null) unit instead of linking to one partial unit", () => {
	// Exact review_2 M2 scenario: slot "childcare" targets two codes where one unit has
	// 300,000 EUR and the second unit is unreported (expenses: null). Unreported units
	// stay in the matched parts list (matching backend topics.py), so Q6 must show the
	// slot fallback name ("Kitas") and link to the directory rather than pretending the
	// one reported unit is the whole answer.
	const tree = {
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 300_000, result: -300_000 }],
			},
			{
				id: "area-4",
				parent: "root",
				kind: "area",
				label: "Gesundheit und Sport",
				code: "4",
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 300_000, result: -300_000 }],
			},
			{
				id: "unit-sport",
				parent: "area-4",
				kind: "unit",
				label: "Sportförderung",
				code: "4.2.1",
				unit: {
					slug: "produktbudget-42101",
					level: "Produktbudget",
					key: "42101",
					code: "4.2.1",
					name: "Sportförderung",
				},
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 300_000, result: -300_000 }],
			},
			{
				id: "unit-baeder",
				parent: "area-4",
				kind: "unit",
				label: "Bäder",
				code: "4.2.4",
				unit: { slug: "produktbudget-42401", level: "Produktbudget", key: "42401", code: "4.2.4", name: "Bäder" },
				figures: [{ fiscal_year: 2026, role: "plan", income: null, expenses: null, result: null }],
			},
		],
	};
	const taskIndex = indexLensTree(tree);
	const budget = {
		area: { ars: "999990000001", name: "Musterdorf" },
		release: { label: "r1", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		plans: [
			{
				plan_year: 2026,
				lenses: ["task"],
				document: {
					plan_year: 2026,
					kind: "budget_plan",
					title: "Haushaltsplan 2026",
					official_url: "https://example.invalid/p26.pdf",
					sha256: "a".repeat(64),
					pages: 10,
					fetched_at: "2026-01-01T00:00:00Z",
					tables: 2,
					held_back: 0,
					held_back_tables: [],
				},
				supplements: [],
				totals: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 300_000, result: -300_000 }],
			},
		],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: {
					plan_year: 2026,
					role: "plan",
					totals: { fiscal_year: 2026, role: "plan", income: 0, expenses: 300_000, result: -300_000 },
				},
				planned: {
					plan_year: 2026,
					role: "plan",
					totals: { fiscal_year: 2026, role: "plan", income: 0, expenses: 300_000, result: -300_000 },
				},
			},
		],
	};
	const m2Cfg = { childcare: { codes: ["4.2.1", "4.2.4"] } };
	const m2Targets = buildSyntheticTopicsList({
		budget,
		taskTreesByPlanYear: { 2026: taskIndex },
		questionsConfig: m2Cfg,
	}).question_targets;
	const model = prepareQuestionsPageModel({
		locale: "de",
		budget,
		documents: [budget.plans[0].document],
		featuredPlan: budget.plans[0],
		featuredTaskIndex: taskIndex,
		featuredAccounts: null,
		generalFinanceDetails: new Map(),
		financeStats: null,
		topics: [],
		questionTargets: m2Targets,
		questionsConfig: m2Cfg,
		taxOverview: null,
		areasEn: null,
		supplementedYear: null,
	});
	const q6 = model.items.find((it) => it.id === "kitas-schulen");
	assert.ok(q6, "expected Q6 for childcare code target");
	assert.equal(
		q6.links[0]?.href,
		"/2026/verzeichnis/",
		`M2: unreported (null) unit must remain in matched parts so Q6 links to directory, not single partial unit (got ${JSON.stringify(q6.links)})`,
	);
	assert.match(q6.figure, /Kitas/, `M2: Q6 must use slot fallback name "Kitas", got "${q6.figure}"`);
});
