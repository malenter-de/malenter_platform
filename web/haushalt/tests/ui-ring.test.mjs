// Verification tests for hh-ui-ring (Requirements 1–9):
// 1. Large centered ring (~400 px at 1280 px, ~290 px at 375 px), thicker band
//    than 88 % hole, invariant across name lengths and part counts.
// 2. List below the ring with no bars in ring form: one row per part (name,
//    amount, small-print screen-reader-readable share, deeper arrow on links),
//    whole row stays one link, ring and list round the same share identically.
// 3. "Kreis | Balken" directly at the picture, above it, without "Form", at
//    most 80 px from the picture on every ring page; bars replace the ring
//    without JS and persist via localStorage.
// 4. Factual read-off answer sentence above the ring (total, largest part,
//    share, planned/actual; right for 1 part, negative total, and no figure).
// 5. Start page: newest plan year's ring comes first, wholly inside 1280x900
//    and beginning inside 375x812; the two overview cards follow below it.
// 6. Start page search (<form method="get"> -> /{year}/verzeichnis/?q=...)
//    working without JS; all 8 words from report 3 (Hundesteuer, Investitionen,
//    Nachtrag, Überschuss, Abweichung, Müll, Kurpark, Krummsee) resolve to the
//    answering page or state plainly the budget does not show it, with
//    municipality-specific words in instance.toml, never in code.
// 7. Start page bar "Ausgaben, Einnahmen, Investitionen" above the ring, each
//    linking into the newest year.
// 8. Year, level, and unit pages keep the three totals above the ring without
//    pushing the ring later than before.
// 9. Pinned across five+ kinds of page at 1280, 375, and 320 px (with WCAG
//    1.4.12 text spacing, light/dark, and forced colours).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { copy } from "../src/copy/index.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { prepareDirectory, validateSearchHintsAgainstTrees } from "../src/lib/directory.ts";
import { formatPartShare } from "../src/lib/format.ts";
import { parseInstanceSearchHints, parseInstanceUnitSynonyms } from "../src/lib/instance-config.ts";
import { buildRingAnswerSentence } from "../src/lib/ring-answer.ts";
import { createSearchMatcher } from "../src/lib/search-core.js";
import { prepareLevelExplorer } from "../src/lib/view-helpers.ts";
import { buildSiteCached } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture");
const malenteInstancePath = path.join(repoRoot, "instances/malente/instance.toml");

async function collectSourceFiles(dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectSourceFiles(full)));
		} else if (entry.isFile() && /\.(?:ts|js|mjs|astro|svelte|css)$/.test(entry.name)) {
			files.push(full);
		}
	}
	return files;
}

test("Req 6 & F5/F11 (instance isolation & real Malente config): municipality-specific words live in instances/malente/instance.toml, parse cleanly and match via createSearchMatcher; generic tax title stays municipality-neutral", async () => {
	const srcFiles = await collectSourceFiles(path.join(pkgRoot, "src"));
	for (const file of srcFiles) {
		const content = await readFile(file, "utf8");
		assert.doesNotMatch(
			content,
			/\b(?:Kurpark|Krummsee)\b/i,
			`${path.relative(repoRoot, file)} must not hardcode municipality-specific search words`,
		);
	}

	// F11: generic shortcut title must not assert local-statute taxes like dog tax for every municipality.
	assert.doesNotMatch(
		copy.de.directory.shortcuts.taxesTitle,
		/Hundesteuer/i,
		"DE generic taxes shortcut title must not assert Hundesteuer for every instance",
	);
	assert.doesNotMatch(
		copy.en.directory.shortcuts.taxesTitle,
		/dog tax/i,
		"EN generic taxes shortcut title must not assert dog tax for every instance",
	);

	// F5: parse the REAL instances/malente/instance.toml and run the real search matcher against its terms.
	const malenteToml = await readFile(malenteInstancePath, "utf8");
	const realHints = parseInstanceSearchHints(malenteToml, malenteInstancePath);
	const realSynonyms = parseInstanceUnitSynonyms(malenteToml, malenteInstancePath);
	const matcher = createSearchMatcher();

	const matchHintIds = (query) =>
		realHints.filter((h) => matcher.matchesSearchQuery([h.titleDe, ...h.termsDe].join(" "), query)).map((h) => h.id);

	assert.ok(
		matchHintIds("Kurpark").includes("kurpark"),
		`Real Malente [[search_hints]] must match "Kurpark" via hint id "kurpark", got ${JSON.stringify(matchHintIds("Kurpark"))}`,
	);
	assert.ok(
		matchHintIds("Krummsee").includes("ortsteile"),
		`Real Malente [[search_hints]] must match "Krummsee" via hint id "ortsteile", got ${JSON.stringify(matchHintIds("Krummsee"))}`,
	);
	assert.ok(
		matchHintIds("Müll").includes("muellabfuhr"),
		`Real Malente [[search_hints]] must match "Müll" via hint id "muellabfuhr", got ${JSON.stringify(matchHintIds("Müll"))}`,
	);
	assert.ok(
		realSynonyms.some((s) => s.codes.includes("5.3.7") && matcher.matchesSearchQuery(s.termsDe.join(" "), "Müll")),
		'Real Malente [[unit_synonyms]] must map "Müll" to 5.3.7',
	);

	// Review 2 M1: a note says something about the budget, so it names the document and page it was read from.
	for (const h of realHints) {
		assert.match(
			h.noteDe,
			/\(Haushaltsplan 20\d\d, PDF-Seiten? \d+/,
			`${h.id}: German note must cite plan and PDF page`,
		);
		assert.match(h.noteEn, /\(20\d\d budget plan, PDF pages? \d+/, `${h.id}: English note must cite plan and PDF page`);
	}
	assert.deepEqual(matchHintIds("Diekseepromenade"), ["diekseepromenade"], "the promenade is an investment of its own");
	assert.equal(realHints.find((h) => h.id === "muellabfuhr").targetCode, "5.3.7");
});

test("Review 2 L7 (unit): a search hint is found by its terms and title, never by the words of its note", () => {
	const directory = prepareDirectory({
		taskIndex: null,
		deptIndex: null,
		col: { fiscal_year: 2026, role: "budget" },
		fiscalYear: 2026,
		locale: "de",
		searchHints: [
			{
				id: "park",
				termsDe: ["Kurgarten"],
				termsEn: [],
				titleDe: "Park",
				titleEn: "Park",
				noteDe: "Der Haushaltsplan der Gemeinde nennt kein Produkt dafür.",
				noteEn: "No product.",
			},
		],
	});
	const hint = directory.hints.find((h) => h.id === "hint-park");
	const { matchesSearchQuery } = createSearchMatcher();
	assert.equal(matchesSearchQuery(hint.searchText, "Kurgarten"), true);
	assert.equal(matchesSearchQuery(hint.searchText, "Park"), true);
	for (const word of ["Haushaltsplan", "Gemeinde", "Produkt"]) {
		assert.equal(matchesSearchQuery(hint.searchText, word), false, `"${word}" stands only in the note`);
	}
});

test("Req 2 (unit): formatPartShare rounds identically to the ring (whole % from 1 %, 1 decimal below, < 0,1 % floor)", () => {
	assert.equal(formatPartShare(0.265, "de"), "27\u00a0%");
	assert.equal(formatPartShare(0.265, "en"), "27%");
	assert.equal(formatPartShare(0.024, "de"), "2\u00a0%");
	assert.equal(formatPartShare(0.0095, "de"), "1\u00a0%");
	assert.equal(formatPartShare(0.004, "de"), "0,4\u00a0%");
	assert.equal(formatPartShare(0.004, "en"), "0.4%");
	assert.equal(formatPartShare(0.0002, "de"), "<\u00a00,1\u00a0%");
	assert.equal(formatPartShare(0.0002, "en"), "<0.1%");
	assert.equal(formatPartShare(-0.0002, "de"), ">\u00a0\u22120,1\u00a0%", "a tiny negative share keeps its sign");
	assert.equal(formatPartShare(0.997, "de"), ">\u00a099\u00a0%", "a part beside others is never the whole");
	assert.equal(formatPartShare(0.997, "en"), ">99%");
	assert.equal(formatPartShare(1, "de"), "100\u00a0%");
	assert.equal(formatPartShare(0, "de"), "0\u00a0%");
	assert.equal(formatPartShare(0, "en"), "0%");
});

test("Req 4 (unit): buildRingAnswerSentence handles multiple parts, 2-way tie, 1 part, negative total, zero total, and no figure", () => {
	const deMany = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2026,
		isActual: false,
		measure: "expenses",
		total: 20_000_000,
		parts: [
			{ label: "Schule und Kultur", amount: 9_000_000, share: 0.45, shareLabel: "45\u00a0%", reported: true },
			{ label: "Innere Verwaltung", amount: 6_000_000, share: 0.3, shareLabel: "30\u00a0%", reported: true },
		],
	});
	assert.match(deMany.text, /2026/);
	assert.match(deMany.text, /geplant/i);
	assert.match(deMany.text, /Schule und Kultur/);
	assert.match(deMany.text, /45\u00a0%/);
	assert.match(deMany.text, /20(?:,0)?\s*Mio\.\s*€/);

	const enActual = buildRingAnswerSentence({
		locale: "en",
		fiscalYear: 2024,
		isActual: true,
		measure: "income",
		total: 15_000_000,
		parts: [
			{ label: "Taxes", amount: 9_000_000, share: 0.6, shareLabel: "60%", reported: true },
			{ label: "Grants", amount: 6_000_000, share: 0.4, shareLabel: "40%", reported: true },
		],
	});
	assert.match(enActual.text, /2024/);
	assert.match(enActual.text, /actual/i);
	assert.match(enActual.text, /Most came from/i);
	assert.match(enActual.text, /Taxes/);
	assert.match(enActual.text, /60%/);

	const deTie = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2026,
		isActual: false,
		measure: "expenses",
		total: 1_000_000,
		parts: [
			{ label: "Teil A", amount: 500_000, share: 0.5, shareLabel: "50\u00a0%", reported: true },
			{ label: "Teil B", amount: 500_000, share: 0.5, shareLabel: "50\u00a0%", reported: true },
		],
	});
	assert.ok(deTie.text.includes("Teil A") && deTie.text.includes("Teil B"), `tied sentence: ${deTie.text}`);

	const deSingle = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2026,
		isActual: false,
		measure: "expenses",
		total: 250_000,
		parts: [{ label: "Personal", amount: 250_000, share: 1, shareLabel: "100\u00a0%", reported: true }],
	});
	assert.doesNotMatch(deSingle.text, /Größter|Am meisten kostet/i);
	assert.match(deSingle.text, /Personal/);

	const deNeg = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2024,
		isActual: true,
		measure: "expenses",
		total: -120_000,
		parts: [
			{ label: "Erstattung", amount: -200_000, share: 0, shareLabel: "0\u00a0%", reported: true },
			{ label: "Betrieb", amount: 80_000, share: 1, shareLabel: "100\u00a0%", reported: true },
		],
	});
	assert.match(deNeg.text, /\u2212120/);
	assert.doesNotMatch(deNeg.text, /Größter|Am meisten kostet/i);

	const deZero = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2026,
		isActual: false,
		measure: "expenses",
		total: 0,
		parts: [],
	});
	assert.match(deZero.text, /0\s*€/);

	const deNone = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2026,
		isActual: false,
		measure: "expenses",
		total: null,
		parts: [],
	});
	assert.match(deNone.text, /keine geplanten Beträge ausgewiesen/i);
});

test("F1 (unit): buildRingAnswerSentence never states a positive-base share 'of' the net total when negative rows are present", () => {
	const negExceedsTotal = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2023,
		isActual: true,
		measure: "income",
		total: 400,
		parts: [
			{ label: "Konzessionsabgaben", amount: 800, share: 800 / 1300, shareLabel: "62\u00a0%", reported: true },
			{ label: "Bußgelder", amount: 500, share: 500 / 1300, shareLabel: "38\u00a0%", reported: true },
			{ label: "Korrektur Vorjahr", amount: -900, share: 0, shareLabel: "\u221269\u00a0%", reported: true },
		],
	});
	assert.doesNotMatch(
		negExceedsTotal.text,
		/62\s*%\s+von\s+400|\d+\s*%\s+von\b/i,
		`F1: must not print positive-base share "von" net total when negative rows exist: ${negExceedsTotal.text}`,
	);
	assert.ok(
		negExceedsTotal.text.includes("Konzessionsabgaben") &&
			negExceedsTotal.text.includes("800") &&
			negExceedsTotal.text.includes("400") &&
			negExceedsTotal.text.includes("tatsächlich"),
		`F1: must state largest part amount (800), net total (400), and actual basis: ${negExceedsTotal.text}`,
	);

	const negEqualsTop = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2023,
		isActual: true,
		measure: "income",
		total: 900,
		parts: [
			{ label: "Steuern", amount: 900, share: 900 / 1300, shareLabel: "69\u00a0%", reported: true },
			{ label: "Zuweisungen", amount: 400, share: 400 / 1300, shareLabel: "31\u00a0%", reported: true },
			{ label: "Sonstiges", amount: -400, share: 0, shareLabel: "\u221231\u00a0%", reported: true },
		],
	});
	assert.doesNotMatch(
		negEqualsTop.text,
		/69\s*%\s+von\s+900|\d+\s*%\s+von\b/i,
		`F1: must not state "69 % von 900 €" when Steuern is 900 €: ${negEqualsTop.text}`,
	);

	const negCancelsZero = buildRingAnswerSentence({
		locale: "en",
		fiscalYear: 2024,
		isActual: true,
		measure: "expenses",
		total: 0,
		parts: [
			{ label: "Operating", amount: 500, share: 1, shareLabel: "100%", reported: true },
			{ label: "Reimbursement", amount: -500, share: 0, shareLabel: "\u2212100%", reported: true },
		],
	});
	assert.doesNotMatch(
		negCancelsZero.text,
		/100%\s+of\b/i,
		`F1: zero net total with positive+negative rows must not print "100% of €0": ${negCancelsZero.text}`,
	);
});

test("F3 (unit): German ring answer sentence uses number-neutral phrasing for plural part names", () => {
	for (const [measure, isActual, label] of [
		["income", false, "Steuern"],
		["income", true, "Steuern"],
		["expenses", true, "Grundschulen"],
		["expenses", false, "Zuschüsse und Umlagen (auch Sozialleistungen)"],
	]) {
		const s = buildRingAnswerSentence({
			locale: "de",
			fiscalYear: 2026,
			isActual,
			measure,
			total: 20_500_000,
			parts: [
				{ label, amount: 12_300_000, share: 0.6, shareLabel: "60\u00a0%", reported: true },
				{ label: "Sonstiges", amount: 8_200_000, share: 0.4, shareLabel: "40\u00a0%", reported: true },
			],
		});
		assert.doesNotMatch(
			s.text,
			/\b(?:kostet|kostete|bringt|brachte|ist|war)\s+(?:Steuern|Grundschulen|Zuschüsse)/i,
			`F3: broken German verb agreement for plural "${label}": ${s.text}`,
		);
		assert.ok(s.text.includes(label), `F3: must name "${label}" in "${s.text}"`);
	}
	const deSinglePlural = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2026,
		isActual: false,
		measure: "income",
		total: 250_000,
		parts: [{ label: "Steuern", amount: 250_000, share: 1, shareLabel: "100\u00a0%", reported: true }],
	});
	assert.doesNotMatch(
		deSinglePlural.text,
		/\bist\s+Steuern\b/i,
		`F3: single-part plural sentence must avoid "ist Steuern": ${deSinglePlural.text}`,
	);
});

test("Review 2 L4 (unit): the answer never calls one of several parts the only one, nor names a largest when a computed rest is larger", () => {
	const oneOfThree = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2026,
		isActual: false,
		measure: "expenses",
		total: 1_000_000,
		parts: [
			{ label: "A", amount: 1_000_000, share: 1 },
			{ label: "B", amount: null, reported: false },
			{ label: "C", amount: null, reported: false },
		],
	});
	assert.doesNotMatch(oneOfThree.text, /einzig/i);
	assert.match(oneOfThree.text, /Größter Posten: A/);

	const restIsLargest = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2026,
		isActual: false,
		measure: "income",
		total: 1_000_000,
		parts: [
			{ label: "Übrige Konten", amount: 900_000, share: 0.9, isRest: true },
			{ label: "Steuern", amount: 100_000, share: 0.1 },
		],
	});
	assert.doesNotMatch(restIsLargest.text, /Übrige Konten|Größte|Steuern/, "what the rest holds is not printed");
	assert.match(restIsLargest.text, /^Die geplanten Einnahmen 2026 liegen bei /);
});

test("F10 (unit): buildRingAnswerSentence handles 3 or more equal top parts without naming only two", () => {
	const deTieThree = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2026,
		isActual: false,
		measure: "expenses",
		total: 1_000_000,
		parts: [
			{ label: "Teil A", amount: 250_000, share: 0.25, shareLabel: "25\u00a0%", reported: true },
			{ label: "Teil B", amount: 250_000, share: 0.25, shareLabel: "25\u00a0%", reported: true },
			{ label: "Teil C", amount: 250_000, share: 0.25, shareLabel: "25\u00a0%", reported: true },
			{ label: "Teil D", amount: 250_000, share: 0.25, shareLabel: "25\u00a0%", reported: true },
		],
	});
	assert.match(deTieThree.text, /\b4\b/, `F10: 4-way tie must report 4 equal parts, got "${deTieThree.text}"`);
	assert.doesNotMatch(
		deTieThree.text,
		/Teil A und Teil B/,
		`F10: 4-way tie must not say only "Teil A und Teil B", got "${deTieThree.text}"`,
	);

	const enTieThree = buildRingAnswerSentence({
		locale: "en",
		fiscalYear: 2024,
		isActual: true,
		measure: "expenses",
		total: 900_000,
		parts: [
			{ label: "Part A", amount: 300_000, share: 1 / 3, shareLabel: "33%", reported: true },
			{ label: "Part B", amount: 300_000, share: 1 / 3, shareLabel: "33%", reported: true },
			{ label: "Part C", amount: 300_000, share: 1 / 3, shareLabel: "33%", reported: true },
		],
	});
	assert.match(enTieThree.text, /\b3\b/, `F10: EN 3-way tie must report 3 equal parts, got "${enTieThree.text}"`);
	assert.doesNotMatch(
		enTieThree.text,
		/Part A and Part B/,
		`F10: EN 3-way tie must not say only "Part A and Part B", got "${enTieThree.text}"`,
	);
});

test("F7 & F8 (unit): directory shortcuts name planned/actual basis without bare unremarked figures, and derive supplementary budget from fiscal year's plan even when a later plan supplies actuals", () => {
	const tree = indexLensTree({
		lens: "task",
		plan_year: 2027,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2025, role: "actual", income: 12_000_000, expenses: 11_500_000, result: 500_000 }],
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Innere Verwaltung",
				code: "1",
				unit: null,
				figures: [{ fiscal_year: 2025, role: "actual", income: 1_000_000, expenses: 3_000_000, result: -2_000_000 }],
			},
		],
	});
	const sourcePlan2027 = {
		plan_year: 2027,
		document: { title: "Haushaltsplan 2027", pages: 100, official_url: "https://example.invalid/2027.pdf" },
		supplements: [],
	};
	const plans = [
		{
			plan_year: 2025,
			document: { title: "Haushaltsplan 2025", pages: 100, official_url: "https://example.invalid/2025.pdf" },
			supplements: [
				{
					number: 1,
					document: { title: "1. Nachtrag 2025", pages: 20, official_url: "https://example.invalid/2025-n1.pdf" },
				},
			],
		},
		sourcePlan2027,
	];
	const income2025 = {
		fiscal_year: 2025,
		default: {
			source_basis: "plan",
			source_plan_year: 2027,
			column_role: "actual",
			is_accounts_only: false,
			printed_total_eur: 12_000_000,
			total_reported_eur: 12_000_000,
			kinds: [
				{
					row: 1,
					label: "Steuern",
					slug_de: "steuern",
					slug_en: "taxes",
					amount_eur: 7_500_000,
					has_drilldown: true,
				},
			],
			drilldown_slugs_en: ["taxes"],
		},
		planned: null,
	};
	const investments2025 = {
		fiscal_year: 2025,
		default: {
			source_kind: "plan",
			source_plan_year: 2027,
			column_role: "actual",
			is_actual: true,
			figures: { investing_out: 2_400_000 },
		},
		planned: null,
	};

	const dir = prepareDirectory({
		taskIndex: tree,
		deptIndex: null,
		col: { fiscalYear: 2025, role: "actual" },
		fiscalYear: 2025,
		locale: "de",
		plan: sourcePlan2027,
		plans,
		income: income2025,
		investments: investments2025,
	});

	// F8: 2025 has a supplement in budget.plans[2025], even though sourcePlan is 2027!
	const supp = dir.hints.find((h) => h.id === "shortcut-supplement");
	assert.ok(supp, "missing shortcut-supplement");
	assert.equal(
		supp.href,
		"/2025/nachtrag/",
		`F8: /2025/verzeichnis/ must link to /2025/nachtrag/ when plans[2025] has supplements even if source plan is 2027 (got href=${supp.href}, desc="${supp.description}")`,
	);
	assert.equal(supp.isPlainNote, false);

	// F7: shortcut descriptions must name basis (tatsächlich/geplant) and never emit bare unremarked € amounts.
	assert.equal(dir.hints.find((h) => h.id === "shortcut-taxes")?.href, "/2025/einnahmen/steuern/");
	for (const id of ["shortcut-taxes", "shortcut-investments", "shortcut-result"]) {
		const item = dir.hints.find((h) => h.id === id);
		assert.ok(item, `missing ${id}`);
		assert.match(
			item.description,
			/tatsächlich/i,
			`F7: ${id} description must state basis ("tatsächlich"), got "${item.description}"`,
		);
		assert.doesNotMatch(
			item.description,
			/€/,
			`F7: ${id} shortcut must not print bare unremarked euro figure, got "${item.description}"`,
		);
	}
});

test("F9 (unit): outerRing note/title and sub-row shareOfWholeSub use formatPartShare (whole % from 1 %, matching root ring/list)", () => {
	const tree = indexLensTree({
		lens: "task",
		plan_year: 2024,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2024, role: "actual", income: 18_000_000, expenses: 18_400_000, result: -400_000 }],
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Innere Verwaltung",
				code: "1",
				unit: null,
				figures: [{ fiscal_year: 2024, role: "actual", income: 0, expenses: 6_400_000, result: -6_400_000 }],
			},
			{
				id: "area-2",
				parent: "root",
				kind: "area",
				label: "Schule und Kultur",
				code: "2",
				unit: null,
				figures: [{ fiscal_year: 2024, role: "actual", income: 0, expenses: 12_000_000, result: -12_000_000 }],
			},
			{
				id: "group-1-1",
				parent: "area-1",
				kind: "group",
				label: "Steuerung und Service",
				code: "1.1",
				unit: null,
				figures: [{ fiscal_year: 2024, role: "actual", income: 0, expenses: 4_200_000, result: -4_200_000 }],
			},
			{
				id: "group-1-2",
				parent: "area-1",
				kind: "group",
				label: "Sicherheit und Ordnung",
				code: "1.2",
				unit: null,
				figures: [{ fiscal_year: 2024, role: "actual", income: 0, expenses: 2_200_000, result: -2_200_000 }],
			},
		],
	});
	const area1 = tree.byId.get("area-1");
	// 6,400,000 / 18,400,000 = 34.7826 % -> formatPartShare = "35%" (not "34.8%")
	// 4,200,000 / 18,400,000 = 22.8261 % -> formatPartShare = "23%" (not "22.8%")
	// 2,200,000 / 18,400,000 = 11.9565 % -> formatPartShare = "12%" (not "12.0%")
	const expEn = prepareLevelExplorer(
		tree,
		area1,
		"en",
		2024,
		"task",
		{ fiscalYear: 2024, role: "actual" },
		"default",
		true,
	);
	assert.ok(expEn.outerRing, "expected outerRing on area-1");
	assert.match(
		expEn.outerRing.shareNoteAfter,
		/\b35%/,
		`F9: outerRing note must round 34.78% to 35% matching root ring/list, got "${expEn.outerRing.shareNoteAfter}"`,
	);
	assert.doesNotMatch(expEn.outerRing.shareNoteAfter, /34\.8%/);
	assert.match(
		expEn.outerRing.highlight.title,
		/\(35%\)/,
		`F9: outerRing highlight title must use 35%, got "${expEn.outerRing.highlight.title}"`,
	);
	assert.match(
		expEn.rows[0].subLabel ?? "",
		/\b23%/,
		`F9: child row shareOfWholeSub must round 22.83% to 23%, got "${expEn.rows[0].subLabel}"`,
	);
	assert.doesNotMatch(expEn.rows[0].subLabel ?? "", /22\.8%/);
});

test("Req 6 (unit): parseInstanceSearchHints and validateSearchHintsAgainstTrees parse valid config and reject dead target_code", () => {
	const parsed = parseInstanceSearchHints(`
[[search_hints]]
id = "park"
terms_de = ["Park"]
terms_en = ["park"]
title_de = "Park"
title_en = "Park"
note_de = "Nicht einzeln ausgewiesen."
note_en = "Not itemised separately."
target_code = "5.5.1"
`);
	assert.equal(parsed.length, 1);
	assert.equal(parsed[0].targetCode, "5.5.1");

	const goodTree = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [
			{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: [] },
			{ id: "u1", parent: "root", kind: "unit", label: "Grün", code: "5.5.1", unit: null, figures: [] },
		],
	});
	assert.doesNotThrow(() => validateSearchHintsAgainstTrees(parsed, new Map([[2026, goodTree]])));

	const deadTree = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: [] }],
	});
	assert.throws(() => validateSearchHintsAgainstTrees(parsed, new Map([[2026, deadTree]])), /target_code "5\.5\.1"/);
});

test("Req 1–9 (Chromium CDP across 6 kinds of page at 1280, 375 and 320 px): large centered ring, list below without bars, switch <= 80 px without 'Form', answer sentence, start page order/search/show-bar, and directory search for all 8 words", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		if (process.env.CI || process.env.REQUIRE_CHROMIUM === "1") {
			assert.fail("No headless Chromium binary found for hh-ui-ring verification");
		}
		t.skip("No headless Chromium binary found; skipping live Chromium verification");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-ring-"));
	const fixtureCopy = path.join(tmpBase, "fixture");
	await cp(fixtureRoot, fixtureCopy, { recursive: true });

	// Add a test topic and instance search hints + unit synonyms to the fixture copy
	// so all 6 kinds of page (including topic) and all 8 search words are exercised live.
	const topicsToml = path.join(tmpBase, "topics.toml");
	await writeFile(
		topicsToml,
		`[[topics]]
id = "sicherheit"
name_de = "Sicherheit und Ordnung"
name_en = "Public safety"
measure = "expenses"
codes = ["1.2"]
`,
		"utf8",
	);

	// Append the real Malente [[search_hints]] (stripped of any unverified target_code not in the fixture tree)
	// plus a fixture unit synonym for 1.1.1 so live directory search exercises the real Malente hint wording.
	const malenteHintsRaw = (await readFile(malenteInstancePath, "utf8"))
		.split(/\r?\n/)
		.reduce(
			(acc, line) => {
				if (line.startsWith("[[search_hints]]")) {
					acc.inHint = true;
					acc.lines.push(line);
				} else if (acc.inHint && (line.startsWith("[[") || /^\[[a-z]/i.test(line))) {
					acc.inHint = false;
				} else if (acc.inHint && !line.startsWith("target_code")) {
					acc.lines.push(line);
				}
				return acc;
			},
			{ inHint: false, lines: [] },
		)
		.lines.join("\n");

	const instPath = path.join(fixtureCopy, "instance.toml");
	const baseInst = await readFile(instPath, "utf8");
	await writeFile(
		instPath,
		`${baseInst}

[[unit_synonyms]]
codes = ["1.1.1"]
terms_de = ["Müll", "Abfall"]
terms_en = ["waste", "rubbish"]

${malenteHintsRaw}
`,
		"utf8",
	);

	const buildRes = buildSiteCached(path.join(fixtureCopy, "api"), {
		BEVOELKERUNG_API_DIR: path.join(fixtureCopy, "population/api"),
		FINANZSTATISTIK_API_DIR: path.join(fixtureCopy, "finanzstatistik/api"),
		HAUSHALT_TOPICS_FILE: topicsToml,
	});
	const server = await startDistServer(buildRes.distDir, (html, urlObj) => {
		if (urlObj.searchParams.get("probe") === "nojs") {
			return html.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "");
		}
		return html;
	});
	const browser = await launchCdpBrowser(chromeBin);

	const sixPageKinds = [
		{ kind: "start", route: "/", expectedBasisDe: "geplant" },
		{ kind: "year", route: "/2026/", expectedBasisDe: "geplant" },
		{ kind: "level", route: "/2026/aufgabe/area-2/", expectedBasisDe: "geplant" },
		{ kind: "unit", route: "/2026/einheit/produktbudget-11101/", expectedBasisDe: "geplant" },
		{ kind: "income", route: "/2026/einnahmen/", expectedBasisDe: "geplant" },
		{ kind: "topic", route: "/2026/themen/sicherheit/", expectedBasisDe: "geplant" },
	];

	try {
		// 1. Pin ring diameter, centre, band thickness, list below without bars, switch <= 80 px without "Form",
		//    one row / one amount / one share (screen-reader-readable, matching ring rounding), and answer sentence.
		for (const vp of [
			{ width: 1280, height: 900, minDiam: 390, maxDiam: 410, centerTol: 6 },
			{ width: 375, height: 812, minDiam: 280, maxDiam: 300, centerTol: 6 },
		]) {
			await browser.setViewport(vp.width, vp.height);
			const measuredDiams = [];

			for (const spec of sixPageKinds) {
				await browser.goto(`${server.origin}${spec.route}`);
				const m = await browser.eval(`(() => {
					localStorage.removeItem("picture");
					const explorer = document.querySelector("[data-level-explorer]");
					if (!explorer) return { error: "missing [data-level-explorer]" };
					const svgs = [...explorer.querySelectorAll(".ring-svg")];
					const svg = svgs.find((s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none");
					if (!svg) return { error: "missing visible .ring-svg" };

					const segs = [...svg.querySelectorAll(".ring-seg")];
					let minL = 1e9, maxR = -1e9, minT = 1e9, maxB = -1e9;
					for (const p of segs) {
						const r = p.getBoundingClientRect();
						if (r.width <= 0 || r.height <= 0) continue;
						minL = Math.min(minL, r.left);
						maxR = Math.max(maxR, r.right);
						minT = Math.min(minT, r.top);
						maxB = Math.max(maxB, r.bottom);
					}
					const segDiam = segs.length ? Math.round(maxR - minL) : 0;
					const segCx = segs.length ? Math.round((minL + maxR) / 2) : 0;
					const segTop = segs.length ? Math.round(minT) : 0;
					const segBot = segs.length ? Math.round(maxB) : 0;

					const innerR = Number(svg.dataset.innerR) || 0;
					const outerR = Number(svg.dataset.outerR) || 0;
					const holeRatio = outerR > 0 ? innerR / outerR : 1;

					const controlBarForm = document.querySelector('[data-control-bar] [data-control-group="form"]');
					const sw = explorer.querySelector("[data-picture-switch]");
					const swRect = sw ? sw.getBoundingClientRect() : null;
					const svgRect = svg.getBoundingClientRect();
					const swLegend = sw?.querySelector("legend");
					const swLegendVisible = swLegend
						? !(swLegend.classList.contains("sr-only") || swLegend.getBoundingClientRect().width <= 2)
						: false;
					const swVisibleText = sw
						? [...sw.querySelectorAll("label span")].map((s) => s.textContent.trim()).join(" | ")
						: "";
					const swTextAll = sw ? sw.textContent.replace(/\\s+/g, " ").trim() : "";

					const answerEl = explorer.querySelector("[data-ring-answer]");
					const answerRect = answerEl ? answerEl.getBoundingClientRect() : null;
					const answerText = answerEl ? answerEl.textContent.replace(/\\s+/g, " ").trim() : "";

					const listEl = explorer.querySelector(".explorer-list");
					const listRect = listEl ? listEl.getBoundingClientRect() : null;

					const rows = [...explorer.querySelectorAll("[data-bar-row]")].map((row) => {
						const tracks = [...row.querySelectorAll(".bar-track-wrap, .bar-svg")].filter((el) => {
							const r = el.getBoundingClientRect();
							return getComputedStyle(el).display !== "none" && r.height > 0 && r.width > 0;
						});
						const amounts = [...row.querySelectorAll(".bar-amount")];
						const shares = [...row.querySelectorAll(".bar-share")];
						const links = [...row.querySelectorAll("a[href]")];
						const arrow = row.querySelector(".bar-arrow");
						const amtPx = amounts[0] ? parseFloat(getComputedStyle(amounts[0]).fontSize) : 0;
						const sharePx = shares[0] ? parseFloat(getComputedStyle(shares[0]).fontSize) : 0;
						const shareAriaHidden = shares[0]?.getAttribute("aria-hidden") === "true";
						const shareText = shares[0]?.textContent?.trim() ?? "";
						const segKey = row.closest("li[data-seg]")?.getAttribute("data-seg") ?? "";
						return {
							segKey,
							visibleBarCount: tracks.length,
							amountCount: amounts.length,
							shareCount: shares.length,
							linkCount: links.length,
							hasArrow: Boolean(arrow && getComputedStyle(arrow).display !== "none"),
							amtPx,
							sharePx,
							shareAriaHidden,
							shareText,
						};
					});

					// Collect visible ring percentage texts by segment key to verify rounding parity with list rows.
					const ringPctBySeg = {};
					for (const lbl of svg.querySelectorAll("[data-ring-pct-for]")) {
						const key = lbl.getAttribute("data-ring-pct-for");
						const txt = lbl.textContent?.trim() ?? "";
						if (key && txt) ringPctBySeg[key] = txt;
					}

					const strip = document.querySelector("[data-totals-strip]");
					const stripRect = strip ? strip.getBoundingClientRect() : null;

					return {
						vw: document.documentElement.clientWidth,
						sw: document.documentElement.scrollWidth,
						segDiam,
						segCx,
						segTop,
						segBot,
						svgTop: Math.round(svgRect.top),
						holeRatio,
						hasControlBarForm: Boolean(controlBarForm),
						hasExplorerSwitch: Boolean(sw),
						swLegendVisible,
						swVisibleText,
						swTextAll,
						swToSvgDist: swRect ? Math.round(svgRect.top - swRect.bottom) : null,
						swToSegDist: swRect && segs.length ? Math.round(minT - swRect.bottom) : null,
						hasAnswer: Boolean(answerEl),
						answerText,
						answerAboveRing: Boolean(answerRect && answerRect.bottom <= svgRect.top + 4),
						listBelowRing: Boolean(listRect && listRect.top >= maxB - 2),
						rows,
						ringPctBySeg,
						stripBottom: stripRect ? Math.round(stripRect.bottom) : null,
					};
				})()`);

				assert.equal(m.error, undefined, `${vp.width}px ${spec.route}: ${m.error}`);
				assert.ok(m.sw <= m.vw, `${vp.width}px ${spec.route}: horizontal overflow ${m.sw} > ${m.vw}`);

				// Req 1 & 9: ring diameter, centre, and clearly thicker band (< 0.72 hole ratio vs 0.88 before).
				assert.ok(
					m.segDiam >= vp.minDiam && m.segDiam <= vp.maxDiam,
					`${vp.width}px ${spec.kind} (${spec.route}): ring diameter ${m.segDiam} px outside [${vp.minDiam}, ${vp.maxDiam}]`,
				);
				assert.ok(
					Math.abs(m.segCx - vp.width / 2) <= vp.centerTol,
					`${vp.width}px ${spec.kind} (${spec.route}): ring centre ${m.segCx} px not centered near ${vp.width / 2} px`,
				);
				assert.ok(
					m.holeRatio <= 0.72,
					`${vp.width}px ${spec.kind} (${spec.route}): ring hole ratio ${m.holeRatio.toFixed(3)} must be <= 0.72 (thicker band)`,
				);
				measuredDiams.push({ kind: spec.kind, diam: m.segDiam });

				// Req 2 & 9: list below ring, NO bars in ring form, one row / one amount / one share (small print, readable by SR), arrow on links, identical rounding.
				assert.equal(
					m.listBelowRing,
					true,
					`${vp.width}px ${spec.kind} (${spec.route}): list must stand below the ring`,
				);
				assert.ok(m.rows.length >= 1, `${vp.width}px ${spec.kind} (${spec.route}): expected at least 1 row`);
				for (const row of m.rows) {
					assert.equal(
						row.visibleBarCount,
						0,
						`${vp.width}px ${spec.kind} (${spec.route}): Req 2 & 9 — no bar may be visible in ring form`,
					);
					assert.equal(row.amountCount, 1, `${vp.width}px ${spec.kind}: one row must have one amount`);
					assert.equal(row.shareCount, 1, `${vp.width}px ${spec.kind}: one row must have one share`);
					assert.equal(
						row.shareAriaHidden,
						false,
						`${vp.width}px ${spec.kind}: share must be readable by a screen reader (not aria-hidden)`,
					);
					assert.ok(
						row.sharePx < row.amtPx,
						`${vp.width}px ${spec.kind}: share (${row.sharePx}px) must be in small print relative to amount (${row.amtPx}px)`,
					);
					if (row.linkCount > 0) {
						assert.equal(row.linkCount, 1, `${vp.width}px ${spec.kind}: whole row stays strictly one link`);
						assert.equal(row.hasArrow, true, `${vp.width}px ${spec.kind}: linked row must show arrow leading deeper`);
					}
					if (row.segKey && m.ringPctBySeg[row.segKey]) {
						assert.equal(
							m.ringPctBySeg[row.segKey],
							row.shareText,
							`${vp.width}px ${spec.kind}: ring share (${m.ringPctBySeg[row.segKey]}) and list share (${row.shareText}) must round identically`,
						);
					}
				}

				// Req 3 & 9: switch inside LevelExplorer (never in ControlBar), without visible "Form", <= 80 px from picture.
				assert.equal(m.hasControlBarForm, false, `${vp.width}px ${spec.route}: Form must be removed from ControlBar`);
				assert.equal(m.hasExplorerSwitch, true, `${vp.width}px ${spec.route}: switch must sit inside LevelExplorer`);
				assert.equal(
					m.swLegendVisible,
					false,
					`${vp.width}px ${spec.route}: switch must not show visible "Form" legend`,
				);
				assert.doesNotMatch(
					m.swTextAll,
					/\bForm\b/,
					`${vp.width}px ${spec.route}: switch must not contain the word "Form" (got "${m.swTextAll}")`,
				);
				assert.equal(m.swVisibleText, "Kreis | Balken", `${vp.width}px ${spec.route}: switch labels`);
				assert.ok(
					m.swToSvgDist !== null && m.swToSvgDist >= -4 && m.swToSvgDist <= 80,
					`${vp.width}px ${spec.route}: switch-to-SVG distance ${m.swToSvgDist} px exceeds 80 px`,
				);
				assert.ok(
					m.swToSegDist !== null && m.swToSegDist >= 0 && m.swToSegDist <= 80,
					`${vp.width}px ${spec.route}: switch-to-ring distance ${m.swToSegDist} px exceeds 80 px`,
				);

				// Req 4: answer sentence directly above the ring naming planned/actual.
				assert.equal(m.hasAnswer, true, `${vp.width}px ${spec.route}: missing answer sentence above ring`);
				assert.equal(m.answerAboveRing, true, `${vp.width}px ${spec.route}: answer sentence must sit above ring`);
				assert.ok(
					m.answerText.toLowerCase().includes(spec.expectedBasisDe),
					`${vp.width}px ${spec.route}: answer sentence must name "${spec.expectedBasisDe}", got "${m.answerText}"`,
				);

				// Req 5: start page ring wholly inside 1280x900 and beginning inside 375x812.
				if (spec.kind === "start") {
					if (vp.width === 1280) {
						assert.ok(
							m.segTop > 0 && m.segBot <= 900,
							`1280x900 start page: ring (${m.segTop}..${m.segBot} px) must sit wholly inside 900 px`,
						);
					} else {
						assert.ok(
							m.segTop > 0 && m.segTop < 812,
							`375x812 start page: ring top (${m.segTop} px) must begin inside 812 px`,
						);
					}
				}

				// Req 8: totals stay above the ring on year, level, and unit pages, starting no later than before.
				if (spec.kind === "year" || spec.kind === "level" || spec.kind === "unit") {
					assert.ok(
						m.stripBottom !== null && m.stripBottom < m.svgTop,
						`${vp.width}px ${spec.route}: totals strip (bottom ${m.stripBottom}) must stay above ring (${m.svgTop})`,
					);
					const baselineMaxSvgTop =
						vp.width === 1280
							? spec.kind === "year"
								? 683
								: spec.kind === "level"
									? 617
									: 717
							: spec.kind === "year"
								? 1137
								: spec.kind === "level"
									? 869
									: 859;
					assert.ok(
						m.svgTop <= baselineMaxSvgTop,
						`${vp.width}px ${spec.route}: ring svgTop (${m.svgTop} px) must not begin later than baseline (${baselineMaxSvgTop} px)`,
					);
				}
			}

			// Req 1: ring size invariant across all 6 kinds of page (name length / part count).
			const dVals = measuredDiams.map((x) => x.diam);
			assert.ok(
				Math.max(...dVals) - Math.min(...dVals) <= 4,
				`${vp.width}px: ring diameter must not vary with names/parts, got ${JSON.stringify(measuredDiams)}`,
			);
		}

		// 1b. F2: ring on 375 px phone must not start later than the untouched baseline on non-2026 / department / unit pages too.
		await browser.setViewport(375, 812);
		for (const [route, maxSegTop, maxSvgTop] of [
			["/2024/aufgabe/area-2/", 752, 707],
			["/2024/aufgabe/group-1-2/", 773, 729],
			["/en/2026/department/", 896, 862],
			// Unit pages carry per-resident lines under each main figure since hh-ui-per-resident (Decision 9, Kyell 2026-12-24),
			// adding 3 compact lines (~42 px) to the mobile totals strip while staying well inside the 812 px first screen.
			["/en/2024/plan/unit/produktbudget-11201/", 715, 695],
		]) {
			await browser.goto(`${server.origin}${route}`);
			const pos = await browser.eval(`(() => {
				const svg = [...document.querySelectorAll(".ring-svg")].find((s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none");
				if (!svg) return { error: "missing visible .ring-svg" };
				const segs = [...svg.querySelectorAll(".ring-seg")];
				const segTop = segs.length ? Math.round(Math.min(...segs.map((p) => p.getBoundingClientRect().top))) : -1;
				const svgTop = Math.round(svg.getBoundingClientRect().top);
				return { segTop, svgTop, sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth };
			})()`);
			assert.equal(pos.error, undefined, `F2 375px ${route}: ${pos.error}`);
			assert.ok(pos.sw <= pos.vw, `F2 375px ${route}: horizontal overflow ${pos.sw} > ${pos.vw}`);
			assert.ok(
				pos.segTop > 0 && pos.segTop <= maxSegTop,
				`F2 375px ${route}: ring top ${pos.segTop} px begins later than baseline ${maxSegTop} px`,
			);
			assert.ok(
				pos.svgTop > 0 && pos.svgTop <= maxSvgTop,
				`F2 375px ${route}: svgTop ${pos.svgTop} px begins later than baseline ${maxSvgTop} px`,
			);
		}

		// 1c. F4: at intermediate widths (700 px and 768 px), ring must not shrink below phone size,
		//     labels must stay >= 12 px, and centre text must remain strictly inside the inner hole.
		for (const vw of [700, 768]) {
			await browser.setViewport(vw, 900);
			for (const route of ["/en/2024/task/area-1/", "/2026/", "/2026/aufgabe/area-2/"]) {
				await browser.goto(`${server.origin}${route}`);
				const mid = await browser.eval(`(() => {
					const svg = [...document.querySelectorAll(".ring-svg")].find((s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none");
					if (!svg) return { error: "missing visible .ring-svg" };
					const vb = svg.viewBox.baseVal;
					const svgRect = svg.getBoundingClientRect();
					const scale = vb && vb.width > 0 ? svgRect.width / vb.width : 1;
					const segs = [...svg.querySelectorAll(".ring-seg")];
					let minL = 1e9, maxR = -1e9, minT = 1e9, maxB = -1e9;
					for (const p of segs) {
						const r = p.getBoundingClientRect();
						if (r.width <= 0 || r.height <= 0) continue;
						minL = Math.min(minL, r.left);
						maxR = Math.max(maxR, r.right);
						minT = Math.min(minT, r.top);
						maxB = Math.max(maxB, r.bottom);
					}
					const segDiam = Math.round(maxR - minL);
					const cx = (minL + maxR) / 2;
					const cy = (minT + maxB) / 2;
					const innerR = (Number(svg.dataset.innerR) || 0) * scale;

					const textNodes = [...svg.querySelectorAll("text")].filter((el) => el.getBoundingClientRect().width > 0);
					let minFontPx = 999;
					for (const el of textNodes) {
						const fs = Number.parseFloat(getComputedStyle(el).fontSize) * scale;
						if (fs > 0) minFontPx = Math.min(minFontPx, fs);
					}

					const centre = svg.closest(".ring-box")?.querySelector(".ring-centre");
					let maxCornerOverflow = 0;
					let overflowText = "";
					if (centre && innerR > 0) {
						for (const el of centre.querySelectorAll(".rc-amt, .rc-lbl, .rc-secondary, .rc-parent-text")) {
							const r = el.getBoundingClientRect();
							if (r.width <= 0 || r.height <= 0) continue;
							for (const [x, y] of [
								[r.left, r.top],
								[r.right, r.top],
								[r.left, r.bottom],
								[r.right, r.bottom],
							]) {
								const d = Math.hypot(x - cx, y - cy) - innerR;
								if (d > maxCornerOverflow) {
									maxCornerOverflow = d;
									overflowText = el.textContent?.trim() ?? "";
								}
							}
						}
					}

					return {
						segDiam,
						minFontPx: textNodes.length ? Math.round(minFontPx * 10) / 10 : null,
						maxCornerOverflow: Math.round(maxCornerOverflow * 10) / 10,
						overflowText,
						sw: document.documentElement.scrollWidth,
						vw: document.documentElement.clientWidth,
					};
				})()`);
				assert.equal(mid.error, undefined, `F4 ${vw}px ${route}: ${mid.error}`);
				assert.ok(mid.sw <= mid.vw, `F4 ${vw}px ${route}: overflow ${mid.sw} > ${mid.vw}`);
				assert.ok(
					mid.segDiam >= 290,
					`F4 ${vw}px ${route}: ring diameter ${mid.segDiam} px must be >= 290 px (not smaller than on a phone)`,
				);
				assert.ok(
					mid.minFontPx === null || mid.minFontPx >= 12,
					`F4 ${vw}px ${route}: smallest rendered ring label ${mid.minFontPx} px must be >= 12 px`,
				);
				assert.ok(
					mid.maxCornerOverflow <= 0,
					`F4 ${vw}px ${route}: centre text "${mid.overflowText}" overflows inner hole by ${mid.maxCornerOverflow} px`,
				);
			}
		}

		// 2. Start page specifics (Req 5, 6, 7): order (search + show-bar -> ring -> overview cards),
		//    search form works without JS, and "Ausgaben, Einnahmen, Investitionen" links into newest year.
		await browser.setViewport(1280, 900);
		for (const [route, expectedDir, expectedLinks] of [
			["/", "/2026/verzeichnis/", ["/2026/", "/2026/einnahmen/", "/2026/investitionen/"]],
			["/en/", "/en/2026/index/", ["/en/2026/", "/en/2026/income/", "/en/2026/investments/"]],
		]) {
			await browser.goto(`${server.origin}${route}?probe=nojs`);
			const home = await browser.eval(`(() => {
				const form = document.querySelector('[data-home-search] form[method="get"]');
				const input = form?.querySelector('input[name="q"]');
				const submit = form?.querySelector('button[type="submit"], input[type="submit"]');
				const showBar = document.querySelector("[data-home-show-bar]");
				const showLinks = showBar ? [...showBar.querySelectorAll("a[href]")].map((a) => ({
					text: a.textContent.trim(),
					href: a.getAttribute("href"),
					h: Math.round(a.getBoundingClientRect().height),
				})) : [];
				const bild = document.getElementById("bild");
				const cards = document.querySelector("[data-overview-cards]");
				return {
					action: form?.getAttribute("action") ?? null,
					hasInput: Boolean(input),
					hasSubmit: Boolean(submit),
					formTop: form ? Math.round(form.getBoundingClientRect().top) : -1,
					showBarTop: showBar ? Math.round(showBar.getBoundingClientRect().top) : -1,
					showLinks,
					bildTop: bild ? Math.round(bild.getBoundingClientRect().top) : -1,
					bildBottom: bild ? Math.round(bild.getBoundingClientRect().bottom) : -1,
					cardsTop: cards ? Math.round(cards.getBoundingClientRect().top) : -1,
				};
			})()`);

			assert.equal(home.action, expectedDir, `${route}: Req 6 search form action must target ${expectedDir}`);
			assert.equal(home.hasInput, true, `${route}: Req 6 search form must have input[name="q"]`);
			assert.equal(home.hasSubmit, true, `${route}: Req 6 search form must have submit button for no-JS`);
			assert.ok(home.formTop > 0 && home.formTop < home.bildTop, `${route}: Req 6 search must stand above #bild`);
			assert.ok(
				home.showBarTop > 0 && home.showBarTop < home.bildTop,
				`${route}: Req 7 show bar must stand above #bild`,
			);
			assert.deepEqual(
				home.showLinks.map((l) => l.href),
				expectedLinks,
				`${route}: Req 7 bar must link Ausgaben, Einnahmen, Investitionen into newest year`,
			);
			for (const l of home.showLinks) {
				assert.ok(l.h >= 44, `${route}: Req 7 show-bar link "${l.text}" target height ${l.h}px < 44px`);
			}
			assert.ok(
				home.cardsTop >= home.bildBottom - 2,
				`${route}: Req 5 overview cards (top ${home.cardsTop}) must follow below ring/list (bottom ${home.bildBottom})`,
			);
		}

		// 3. Req 6 & F5: all 8 search words from report 3 resolve to the SPECIFIC expected answering row/href or honest plain note.
		const expectedSearchOutcomes = [
			{ word: "Hundesteuer", expectedId: "shortcut-taxes", expectedHref: "/2026/einnahmen/" },
			{ word: "Investitionen", expectedId: "shortcut-investments", expectedHref: "/2026/investitionen/" },
			{ word: "Nachtrag", expectedId: "shortcut-supplement", expectedHref: "/2026/nachtrag/" },
			{ word: "Überschuss", expectedId: "shortcut-result", expectedHref: "/2026/" },
			{ word: "Abweichung", expectedId: "shortcut-deviation", expectedHref: "/verlauf/aufgabe/" },
			{ word: "Müll", expectedId: "hint-muellabfuhr", expectedHref: null },
			{ word: "Kurpark", expectedId: "hint-kurpark", expectedHref: null },
			{ word: "Krummsee", expectedId: "hint-ortsteile", expectedHref: null },
		];
		for (const spec of expectedSearchOutcomes) {
			await browser.goto(`${server.origin}/2026/verzeichnis/?q=${encodeURIComponent(spec.word)}`);
			const res = await browser.eval(`(() => {
				const hintRows = [...document.querySelectorAll("[data-directory-hint-row]:not([hidden])")].map((el) => ({
					id: el.getAttribute("data-directory-hint-row"),
					href: el.querySelector("a[href]")?.getAttribute("href") ?? null,
					isPlain: Boolean(el.querySelector("[data-directory-hint-plain]")),
					text: el.textContent.replace(/\\s+/g, " ").trim(),
				}));
				const emptyAskVisible = !document.querySelector("[data-directory-empty-ask]")?.hidden;
				return { hintRows, emptyAskVisible };
			})()`);
			assert.equal(res.emptyAskVisible, false, `Req 6: "${spec.word}" must not show empty-search state`);
			const hit = res.hintRows.find((r) => r.id === spec.expectedId);
			assert.ok(
				hit,
				`F5/Req 6: searching "${spec.word}" must show expected row "${spec.expectedId}", got ${JSON.stringify(res.hintRows)}`,
			);
			if (spec.expectedHref) {
				assert.equal(
					hit.href,
					spec.expectedHref,
					`F5/Req 6: "${spec.word}" row "${spec.expectedId}" must link to "${spec.expectedHref}", got "${hit.href}"`,
				);
			} else {
				assert.equal(
					hit.isPlain,
					true,
					`F5/Req 6: "${spec.word}" row "${spec.expectedId}" must be a plain honest note when no dedicated page exists`,
				);
			}
		}

		// 4. Req 3 (no-JS bars switch + localStorage persistence): bars replace the ring without JS and remember across pages.
		await browser.setViewport(1280, 900);
		for (const route of ["/", "/2026/"]) {
			await browser.goto(`${server.origin}${route}?probe=nojs`);
			const noJs = await browser.eval(`(() => {
				const barsRadio = document.querySelector('[data-level-explorer] input[type="radio"][value="bars"]');
				barsRadio.click();
				const picsDisplay = getComputedStyle(document.querySelector(".pics")).display;
				const track = document.querySelector(".bar-track-wrap");
				const tr = track ? track.getBoundingClientRect() : null;
				return { picsDisplay, barH: tr ? Math.round(tr.height) : 0 };
			})()`);
			assert.equal(noJs.picsDisplay, "none", `${route} no-JS: selecting Balken must hide .pics via :has()`);
			assert.ok(noJs.barH >= 16, `${route} no-JS: bar track height ${noJs.barH}px must be >= 16px`);
		}

		await browser.goto(`${server.origin}/`);
		await browser.eval(`(() => {
			localStorage.removeItem("picture");
			const r = document.querySelector('[data-level-explorer] input[type="radio"][value="bars"]');
			r.click();
			r.dispatchEvent(new Event("change", { bubbles: true }));
		})()`);
		await browser.goto(`${server.origin}/2026/aufgabe/area-2/`);
		const persisted = await browser.eval(`(() => {
			const picsDisplay = getComputedStyle(document.querySelector(".pics")).display;
			const barsChecked = Boolean(document.querySelector('[data-level-explorer] input[type="radio"][value="bars"]')?.checked);
			localStorage.removeItem("picture");
			return { picsDisplay, barsChecked };
		})()`);
		assert.equal(persisted.picsDisplay, "none", "Req 3: bars mode must persist across navigation");
		assert.equal(persisted.barsChecked, true, "Req 3: Balken radio must stay checked after navigation");

		// 5. WCAG 1.4.12 text spacing at 320 px: zero horizontal overflow.
		await browser.setViewport(320, 640);
		for (const route of ["/", "/2026/", "/2026/einheit/produktbudget-11101/"]) {
			await browser.goto(`${server.origin}${route}`);
			const sp = await browser.eval(`(() => {
				const st = document.createElement("style");
				st.textContent = "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";
				document.head.appendChild(st);
				void document.body.offsetWidth;
				return { sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth };
			})()`);
			assert.ok(sp.sw <= sp.vw, `320px WCAG 1.4.12 text spacing ${route}: horizontal overflow ${sp.sw} > ${sp.vw}`);
		}

		// 6. F5: Forced-colours mode preserves meaningful segment fills and crisp CanvasText outlines (not just geometry).
		await browser.setViewport(1280, 900);
		await browser.goto(`${server.origin}/`);
		await browser.send("Emulation.setEmulatedMedia", {
			features: [{ name: "forced-colors", value: "active" }],
		});
		const fc = await browser.eval(`(() => {
			const segs = [...document.querySelectorAll(".ring-svg-desktop .ring-seg")];
			const painted = segs.map((s) => {
				const cs = getComputedStyle(s);
				return {
					w: s.getBoundingClientRect().width,
					fca: cs.forcedColorAdjust,
					fill: cs.fill,
					stroke: cs.stroke,
					sw: Number.parseFloat(cs.strokeWidth) || 0,
				};
			});
			return { total: segs.length, painted };
		})()`);
		await browser.send("Emulation.setEmulatedMedia", { features: [] });
		assert.ok(fc.total >= 2, `forced-colors: expected >= 2 segments, got ${fc.total}`);
		for (const s of fc.painted) {
			assert.ok(s.w > 0, "forced-colors: segment must be visible");
			assert.equal(s.fca, "none", `forced-colors: .ring-seg must set forced-color-adjust: none (got "${s.fca}")`);
			assert.ok(s.fill && s.fill !== "none", `forced-colors: .ring-seg must keep non-none fill (got "${s.fill}")`);
			assert.ok(
				s.stroke && s.stroke !== "none" && s.sw >= 1,
				`forced-colors: .ring-seg must keep visible >= 1 px outline (got stroke="${s.stroke}", width=${s.sw})`,
			);
		}

		// 7. Dark mode keeps ring segments painted with distinct fills and zero horizontal overflow.
		await browser.setViewport(1280, 900);
		await browser.goto(`${server.origin}/`);
		const dark = await browser.eval(`(() => {
			document.documentElement.setAttribute("data-theme", "dark");
			const segs = [...document.querySelectorAll(".ring-svg-desktop .ring-seg")];
			const fills = [...new Set(segs.map((s) => getComputedStyle(s).fill))];
			const bg = getComputedStyle(document.body).backgroundColor;
			const sw = document.documentElement.scrollWidth;
			const vw = document.documentElement.clientWidth;
			document.documentElement.removeAttribute("data-theme");
			return { count: segs.length, distinctFills: fills.length, bg, sw, vw };
		})()`);
		assert.ok(
			dark.count >= 2 && dark.distinctFills >= 2,
			`dark mode: expected distinct segment fills, got ${JSON.stringify(dark)}`,
		);
		assert.ok(dark.sw <= dark.vw, `dark mode: overflow ${dark.sw} > ${dark.vw}`);
	} finally {
		await browser.close();
		await server.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
