// Verification for hh-supp-notices (Requirements 1–6):
// 1. Measure-matched supplement notices: every notice takes before/after from
//    the same measure as the figures on its page (interest, whole-unit
//    expenses/income, items, rows-fallback), both above the course and above
//    the ring/per unit; units whose measure did not change are not listed.
// 2. No "X statt X": where before and after round to the same short form, both
//    stand in whole euros with the signed difference; one rule in one place,
//    with a build-time check failing if any notice prints two equal strings.
// 3. Link keeps its promise: "Alle Umlagen, Abgaben und Zinsen ... (Kreis und
//    Land)" links to an existing section with an anchor or is not rendered;
//    every internal link with a #fragment across all built pages hits an id.
// 4. Interest chart has labelled y-axis values; investments course names
//    "inkl. 1. Nachtrag" / "incl. 1st supplement" as source for supplemented
//    years; no "((UTF-8 ...))" double bracket.
// 5. docs/ideas/haushalt-portal.md states rules 1 and 2.
// 6. From hh-topic-dropped review: single-accounts course names a
//    supplement-dropped year with original plan amounts marked as original
//    (never as a point of the line in force) (L1); no `sumAmounts(...) ?? 0`
//    in topics.ts or income.ts (L2).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { assertNoEqualSupplementNoticesInHtml } from "../scripts/live-build.mjs";
import { indexLensTree } from "../src/lib/budget.ts";
import {
	prepareIncomeKindExplorer,
	prepareIncomeKindItemsCourse,
	prepareIncomeOverviewExplorer,
} from "../src/lib/income.ts";
import {
	assertNoEqualSupplementNoticeStrings,
	buildAccountLinesSupplementNotice,
	buildChildrenSupplementNotice,
	buildMultiYearSupplementNotice,
	extractNodeInterestPaidSupplement,
	formatTopicPartsSupplementNotice,
} from "../src/lib/supplements.ts";
import { prepareTopicAccountExplorer, prepareTopicExplorer, prepareTopicItemsCourse } from "../src/lib/topics.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { enrichApiDir, enrichNode, enrichUnitDetail } from "./helpers/row-meta.mjs";
import { buildSyntheticTopicsList } from "./helpers/topics.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const fixtureApiRoot = path.join(here, "fixture/api");
const fixtureAccountsApiRoot = path.join(here, "fixture-accounts/api");
const taxesApiRoot = path.join(here, "fixture-taxes/api");
const popFixtureApiRoot = path.join(here, "fixture/population/api");
const astroCache = path.join(pkgRoot, ".astro");

const ORIG_DOC_SHA = "0000000000000000000000000000000000000000000000000000000000000001";
const SUPP_DOC_SHA = "0000000000000000000000000000000000000000000000000000000000000099";

const SAMPLE_SUPPLEMENT = {
	number: 1,
	title: "1. Nachtragshaushalt 2026 der Stadt Musterstadt",
	official_url: "https://example.invalid/musterstadt/nachtrag-1-2026.pdf",
	sha256: SUPP_DOC_SHA,
	pages: 18,
	source_date: "2026-12-02",
	fetched_at: "2026-12-05T10:00:00Z",
};

const SAMPLE_ORIGINAL_DOC = {
	plan_year: 2026,
	kind: "budget_plan",
	title: "Haushaltsplan 2026 der Stadt Musterstadt",
	official_url: "https://example.invalid/musterstadt/haushalt-2026.pdf",
	sha256: ORIG_DOC_SHA,
	pages: 120,
	fetched_at: "2026-01-10T08:00:00Z",
	tables: 17,
	held_back: 0,
};

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&nbsp;", " ")
		.replaceAll("\u00a0", " ")
		.replaceAll("&#8722;", "\u2212")
		.replaceAll("&minus;", "\u2212")
		.replaceAll("&amp;", "&")
		.replaceAll("&quot;", '"')
		.replaceAll("&#39;", "'")
		.replace(/\s+/g, " ")
		.trim();
}

function extractBalancedDiv(html, startIndex) {
	const tagRe = /<\/?div\b[^>]*>/gi;
	tagRe.lastIndex = startIndex;
	let depth = 0;
	let match = tagRe.exec(html);
	while (match) {
		if (match[0].startsWith("</")) {
			depth -= 1;
			if (depth === 0) {
				return html.slice(startIndex, match.index + match[0].length);
			}
		} else {
			depth += 1;
		}
		match = tagRe.exec(html);
	}
	return null;
}

function extractSupplementNoticeText(html, scope) {
	const re = new RegExp(`<div\\b[^>]*data-supplement-scope="${scope}"[^>]*>`, "i");
	const m = re.exec(html);
	if (!m) return null;
	const raw = extractBalancedDiv(html, m.index);
	return raw ? stripTags(raw) : null;
}

async function collectAllHtmlFiles(distDir, rel = "") {
	const dir = rel ? path.join(distDir, rel) : distDir;
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const ent of entries) {
		const next = rel ? `${rel}/${ent.name}` : ent.name;
		if (ent.isDirectory()) {
			out.push(...(await collectAllHtmlFiles(distDir, next)));
		} else if (ent.isFile() && ent.name.endsWith(".html")) {
			out.push(next);
		}
	}
	return out.sort();
}

/**
 * Scan every built HTML file in `distDir` and assert that every internal
 * `<a href="...#fragment">` resolves to an existing `id="..."` on the target page.
 */
async function assertAllInternalFragmentLinksResolve(distDir, label) {
	const files = await collectAllHtmlFiles(distDir);
	const htmlByRoute = new Map();
	const idsByRoute = new Map();

	const relToRoute = (rel) => {
		if (rel === "index.html") return "/";
		if (rel.endsWith("/index.html")) return `/${rel.slice(0, -"index.html".length)}`;
		return `/${rel}`;
	};

	for (const rel of files) {
		const route = relToRoute(rel);
		const html = await readFile(path.join(distDir, rel), "utf8");
		htmlByRoute.set(route, html);
		const ids = new Set();
		for (const m of html.matchAll(/\bid\s*=\s*(?:"([^"]+)"|'([^']+)')/gi)) {
			ids.add(m[1] ?? m[2]);
		}
		idsByRoute.set(route, ids);
	}

	const broken = [];
	for (const [sourceRoute, html] of htmlByRoute.entries()) {
		for (const m of html.matchAll(/<a\b[^>]*\bhref\s*=\s*(?:"([^"]*)"|'([^']*)')/gi)) {
			const rawHref = (m[1] ?? m[2] ?? "").trim();
			if (!rawHref?.includes("#")) continue;
			if (/^(?:https?:|mailto:|tel:|data:|javascript:)/i.test(rawHref)) continue;

			const hashIdx = rawHref.indexOf("#");
			const pathPart = rawHref.slice(0, hashIdx);
			const rawFragment = rawHref.slice(hashIdx + 1);
			if (!rawFragment) continue;
			const fragment = decodeURIComponent(rawFragment);

			let targetRoute;
			if (pathPart === "") {
				targetRoute = sourceRoute;
			} else {
				const resolved = new URL(pathPart, `https://example.invalid${sourceRoute}`);
				targetRoute = resolved.pathname;
			}

			// Normalize trailing slash lookup
			let targetIds = idsByRoute.get(targetRoute);
			if (!targetIds && !targetRoute.endsWith("/") && !targetRoute.endsWith(".html")) {
				targetIds = idsByRoute.get(`${targetRoute}/`);
			}
			if (!targetIds) {
				broken.push(`${sourceRoute} -> ${rawHref} (target page "${targetRoute}" not found)`);
				continue;
			}
			if (!targetIds.has(fragment)) {
				broken.push(`${sourceRoute} -> ${rawHref} (missing id="${fragment}" on ${targetRoute})`);
			}
		}
	}

	assert.deepEqual(broken, [], `${label}: found broken internal fragment links:\n${broken.join("\n")}`);
}

/**
 * Create a synthetic supplemented API directory cloned from fixture-taxes that
 * exercises all 4 topic kinds (interest, whole-unit expenses, whole-unit
 * income, items, and rows-fallback) plus rounding tautologies and investments
 * trend supplements.
 */
async function buildSupplementNoticesFixture(tmpRoot) {
	const synthApi = path.join(tmpRoot, "api");
	await cp(taxesApiRoot, synthApi, { recursive: true });

	const arsDir = path.join(synthApi, "v1/budget/999990000000");
	const budgetPath = path.join(synthApi, "v1/budget/999990000000.json");
	const docsPath = path.join(arsDir, "documents.json");
	const plan2026Path = path.join(arsDir, "plans/2026.json");
	const task2026Path = path.join(arsDir, "plans/2026/lenses/task.json");
	const dept2026Path = path.join(arsDir, "plans/2026/lenses/department.json");
	const unit61100Path = path.join(arsDir, "plans/2026/units/produktbudget-61100.json");
	const unit61200Path = path.join(arsDir, "plans/2026/units/produktbudget-61200.json");

	const budget = JSON.parse(await readFile(budgetPath, "utf8"));
	const docs = JSON.parse(await readFile(docsPath, "utf8"));
	const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
	const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
	const dept2026 = JSON.parse(await readFile(dept2026Path, "utf8"));
	const unit61100 = JSON.parse(await readFile(unit61100Path, "utf8"));
	const unit61200 = JSON.parse(await readFile(unit61200Path, "utf8"));

	docs.documents.push({
		plan_year: 2026,
		kind: "supplementary_budget",
		supplement: 1,
		title: SAMPLE_SUPPLEMENT.title,
		official_url: SAMPLE_SUPPLEMENT.official_url,
		sha256: SAMPLE_SUPPLEMENT.sha256,
		pages: SAMPLE_SUPPLEMENT.pages,
		source_date: SAMPLE_SUPPLEMENT.source_date,
		fetched_at: SAMPLE_SUPPLEMENT.fetched_at,
		tables: 6,
		held_back: 0,
	});

	const colIdx = 2; // 2026 plan column
	const makeRepAmount = (origAmt, page, suppPage, derived = false) => ({
		amount_eur: origAmt,
		document_sha256: ORIG_DOC_SHA,
		page,
		supplement: 1,
		supplement_document_sha256: SUPP_DOC_SHA,
		supplement_page: derived ? null : suppPage,
		...(derived ? { derived: true } : {}),
	});

	// Attach supplement metadata to budget, plan2026, trees, and unit details.
	plan2026.supplements = [SAMPLE_SUPPLEMENT];
	task2026.supplements = [SAMPLE_SUPPLEMENT];
	dept2026.supplements = [SAMPLE_SUPPLEMENT];
	unit61100.supplements = [SAMPLE_SUPPLEMENT];
	unit61200.supplements = [SAMPLE_SUPPLEMENT];

	const planSummary2026 = budget.plans.find((p) => p.plan_year === 2026);
	if (planSummary2026) planSummary2026.supplements = [SAMPLE_SUPPLEMENT];

	// 1. Interest topic (live defect H2):
	//    - root interest paid: 589,100 instead of 908,200 (-319,100)
	//    - unit 61200: ordinary expenses 5,200,000 instead of 5,210,000, interest paid 586,600 instead of 905,700
	//    - unit 11101: ordinary expenses 580,000 instead of 575,000, interest paid 2,500 UNCHANGED (2,500 -> 2,500)
	//    Notice: sum of ordinary expenses of the two interest units is 5,780,000 (5.8M) vs 5,785,000 (5.8M)!
	const rootNode = task2026.nodes.find((n) => n.kind === "root");
	const rootRow21 = rootNode.kinds.find((k) => k.row === 21);
	rootRow21.amounts[colIdx] = 589_100;
	rootRow21.replaced = [null, null, makeRepAmount(908_200, 14, 4), null];

	// Populate real non-null financial figures on root so /verlauf/aufgabe/#investitionen
	// exercises both real figures and the "inkl. 1. Nachtrag" / "incl. 1st supplement" source.
	rootNode.financial = [
		{
			fiscal_year: 2024,
			role: "actual",
			operating_in: 19_000_000,
			operating_out: 18_500_000,
			operating: 500_000,
			investing_in: 1_200_000,
			investing_out: 3_400_000,
			investing: -2_200_000,
			balance: -1_700_000,
			borrowing: 2_000_000,
			repayment: 900_000,
		},
		{
			fiscal_year: 2025,
			role: "previous_plan",
			operating_in: 19_500_000,
			operating_out: 19_200_000,
			operating: 300_000,
			investing_in: 1_500_000,
			investing_out: 4_100_000,
			investing: -2_600_000,
			balance: -2_300_000,
			borrowing: 2_500_000,
			repayment: 1_000_000,
		},
		{
			fiscal_year: 2026,
			role: "plan",
			operating_in: 20_000_000,
			operating_out: 20_100_000,
			operating: -100_000,
			investing_in: 1_400_000,
			investing_out: 4_688_000,
			investing: -3_288_000,
			balance: -3_388_000,
			borrowing: 4_690_000,
			repayment: 1_500_000,
			replaced: {
				operating_in: 20_000_000,
				operating_out: 20_100_000,
				operating: -100_000,
				investing_in: 1_400_000,
				investing_out: 6_188_000,
				investing: -4_788_000,
				balance: -4_888_000,
				borrowing: 6_190_000,
				repayment: 1_500_000,
				document_sha256: ORIG_DOC_SHA,
				page: 18,
				supplement: 1,
				supplement_document_sha256: SUPP_DOC_SHA,
				supplement_page: 6,
			},
		},
		{
			fiscal_year: 2027,
			role: "planning",
			operating_in: 20_500_000,
			operating_out: 20_700_000,
			operating: -200_000,
			investing_in: 1_100_000,
			investing_out: 5_000_000,
			investing: -3_900_000,
			balance: -4_100_000,
			borrowing: 4_000_000,
			repayment: 1_600_000,
		},
	];

	const node61200 = task2026.nodes.find((n) => n.unit?.slug === "produktbudget-61200");
	node61200.figures[colIdx].expenses = 5_200_000;
	node61200.figures[colIdx].replaced = {
		income: node61200.figures[colIdx].income,
		expenses: 5_210_000,
		result: node61200.figures[colIdx].result - 10_000,
		document_sha256: ORIG_DOC_SHA,
		page: 98,
		supplement: 1,
		supplement_document_sha256: SUPP_DOC_SHA,
		supplement_page: 12,
	};
	const u61200Row21 = node61200.kinds.find((k) => k.row === 21);
	u61200Row21.amounts[colIdx] = 586_600;
	u61200Row21.replaced = [null, null, makeRepAmount(905_700, 98, 12), null];

	const node11101 = task2026.nodes.find((n) => n.unit?.slug === "produktbudget-11101");
	node11101.figures[colIdx].expenses = 580_000;
	node11101.figures[colIdx].replaced = {
		income: node11101.figures[colIdx].income,
		expenses: 575_000,
		result: node11101.figures[colIdx].result + 5_000,
		document_sha256: ORIG_DOC_SHA,
		page: 22,
		supplement: 1,
		supplement_document_sha256: SUPP_DOC_SHA,
		supplement_page: 8,
	};
	node11101.kinds = [
		...(node11101.kinds ?? []),
		{
			row: 21,
			label: "Zinsen und sonstige Finanzaufwendungen",
			sign: -1,
			feeds: 22,
			amounts: [2_500, 2_500, 2_500, 2_500],
		},
	];

	// 2. Whole-unit expenses topic (2.1.1 / 2.1.2):
	//    - unit 21101: expenses 6,895,500 instead of 6,927,500 (both round to 6.9M -> Req 2!),
	//      and BOTH an income kind (row 2, feeds 10) and an expense kind (row 11, feeds 18) changed (review_1 L1).
	//    - unit 21102: expenses UNCHANGED, ONLY an income kind (row 2, feeds 10) changed (review_1 L1).
	const node21101 = task2026.nodes.find((n) => n.unit?.slug === "produktbudget-21101");
	node21101.figures[colIdx].expenses = 6_895_500;
	node21101.figures[colIdx].replaced = {
		income: node21101.figures[colIdx].income,
		expenses: 6_927_500,
		result: node21101.figures[colIdx].result - 32_000,
		document_sha256: ORIG_DOC_SHA,
		page: 41,
		supplement: 1,
		supplement_document_sha256: SUPP_DOC_SHA,
		supplement_page: 10,
	};
	const u21101IncomeKind = node21101.kinds?.find((k) => k.feeds === 10);
	if (u21101IncomeKind) {
		const origInc = u21101IncomeKind.amounts[colIdx];
		u21101IncomeKind.amounts[colIdx] = origInc + 25_000;
		u21101IncomeKind.replaced = [null, null, makeRepAmount(origInc, 41, 10), null];
	}
	const u21101ExpenseKind = node21101.kinds?.find((k) => k.feeds === 18);
	if (u21101ExpenseKind) {
		const origExp = u21101ExpenseKind.amounts[colIdx];
		u21101ExpenseKind.amounts[colIdx] = origExp - 32_000;
		u21101ExpenseKind.replaced = [null, null, makeRepAmount(origExp, 41, 10), null];
	}
	const node21102 = task2026.nodes.find((n) => n.unit?.slug === "produktbudget-21102");
	node21102.figures[colIdx].income = 250_000;
	node21102.figures[colIdx].replaced = {
		income: 200_000,
		expenses: node21102.figures[colIdx].expenses, // UNCHANGED expenses!
		result: node21102.figures[colIdx].result - 50_000,
		document_sha256: ORIG_DOC_SHA,
		page: 42,
		supplement: 1,
		supplement_document_sha256: SUPP_DOC_SHA,
		supplement_page: 11,
	};
	node21102.kinds = [
		...(node21102.kinds ?? []).filter((k) => k.row !== 2),
		{
			row: 2,
			label: "Zuwendungen und allgemeine Umlagen",
			sign: 1,
			feeds: 10,
			amounts: [200_000, 200_000, 250_000, 200_000],
			replaced: [null, null, makeRepAmount(200_000, 42, 11), null],
		},
	];

	// 3. Whole-unit income topic (1.1.2):
	//    - unit 11201: income 420,000 instead of 380,000, expenses UNCHANGED
	//    - unit 11202: income UNCHANGED, expenses CHANGED -> must NOT appear in income topic notice!
	const node11201 = task2026.nodes.find((n) => n.unit?.slug === "produktbudget-11201");
	node11201.figures[colIdx].income = 420_000;
	node11201.figures[colIdx].replaced = {
		income: 380_000,
		expenses: node11201.figures[colIdx].expenses,
		result: node11201.figures[colIdx].result - 40_000,
		document_sha256: ORIG_DOC_SHA,
		page: 30,
		supplement: 1,
		supplement_document_sha256: SUPP_DOC_SHA,
		supplement_page: 9,
	};
	const node11202 = task2026.nodes.find((n) => n.unit?.slug === "produktbudget-11202");
	node11202.figures[colIdx].expenses = 610_000;
	node11202.figures[colIdx].replaced = {
		income: node11202.figures[colIdx].income, // UNCHANGED income!
		expenses: 560_000,
		result: node11202.figures[colIdx].result + 50_000,
		document_sha256: ORIG_DOC_SHA,
		page: 31,
		supplement: 1,
		supplement_document_sha256: SUPP_DOC_SHA,
		supplement_page: 9,
	};

	// 4. Unit 61100:
	//    - Row 1 & Row 2: supplement DROPPED all single accounts (rows-fallback for `steuern`!)
	//    - Row 15: single accounts KEPT; Kreisumlage changed 2,000,000 -> 2,040,000 (both round to 2.0M!),
	//      Finanzausgleichsumlage changed 310,000 -> 360,000 (NOT in `kreisumlage-nur` topic!)
	const table61100 = unit61100.tables[0];
	const newRowTotals = new Map([
		[1, 12_500_000],
		[2, 5_000_000],
		[10, 17_500_000],
		[15, 2_800_000],
	]);
	for (const line of table61100.lines) {
		const origAmt = line.amounts[colIdx];
		if ((line.row === 1 || line.row === 2) && line.item !== null) {
			line.amounts[colIdx] = null;
			line.replaced = [null, null, makeRepAmount(origAmt, line.page ?? 95, 14), null];
		} else if (newRowTotals.has(line.row) && line.item === null) {
			const nextAmt = newRowTotals.get(line.row);
			line.amounts[colIdx] = nextAmt;
			line.replaced = [null, null, makeRepAmount(origAmt, line.page ?? 95, 14), null];
		} else if (line.row === 15 && line.item === "5372000") {
			// Kreisumlage: 2,100,000 -> 2,120,000 (both round to 2,1 Mio. €)
			line.amounts[colIdx] = 2_120_000;
			line.replaced = [null, null, makeRepAmount(origAmt, line.page ?? 96, 15), null];
		} else if (line.row === 15 && line.item === "5373000") {
			// Finanzausgleichsumlage: 310,000 -> 360,000 (not matched by `kreisumlage-nur`)
			line.amounts[colIdx] = 360_000;
			line.replaced = [null, null, makeRepAmount(origAmt, line.page ?? 96, 15), null];
		}
	}

	// Update unit 61200's interest line to match 586,600 (was 905,700)
	const table61200 = unit61200.tables[0];
	for (const line of table61200.lines) {
		if (line.row === 21 && line.item === null) {
			line.amounts[colIdx] = 586_600;
			line.replaced = [null, null, makeRepAmount(905_700, line.page ?? 98, 12), null];
		} else if (line.row === 21 && line.item !== null) {
			line.amounts[colIdx] = 586_600;
			line.replaced = [null, null, makeRepAmount(905_700, line.page ?? 98, 12), null];
		}
	}

	await writeFile(budgetPath, JSON.stringify(budget), "utf8");
	await writeFile(docsPath, JSON.stringify(docs), "utf8");
	await writeFile(plan2026Path, JSON.stringify(plan2026), "utf8");
	await writeFile(task2026Path, JSON.stringify(task2026), "utf8");
	await writeFile(dept2026Path, JSON.stringify(dept2026), "utf8");
	await writeFile(unit61100Path, JSON.stringify(unit61100), "utf8");
	await writeFile(unit61200Path, JSON.stringify(unit61200), "utf8");

	const topicsToml = `
[[topics]]
id = "zinsen"
name_de = "Zinsen für Kredite"
name_en = "Interest on loans"
description_de = "Gezahlte Kreditzinsen im gesamten Haushalt."
description_en = "Loan interest paid across the whole budget."
measure = "interest"
synonyms_de = ["Zinsen", "Kreditzinsen"]
synonyms_en = ["interest", "loan interest"]
codes = ["6.1.2"]
unit_names = []

[[topics]]
id = "bildung"
name_de = "Bildung und Schulen"
name_en = "Education and schools"
description_de = "Schulen und Bildungseinrichtungen."
description_en = "Schools and education facilities."
measure = "expenses"
synonyms_de = ["Schulen", "Bildung"]
synonyms_en = ["schools", "education"]
codes = ["2.1.1", "2.1.2"]
unit_names = []

[[topics]]
id = "einnahmen-verwaltung"
name_de = "Einnahmen der Verwaltung"
name_en = "Administration income"
description_de = "Laufende Einnahmen ausgewählter Verwaltungseinheiten."
description_en = "Running income of selected administration units."
measure = "income"
synonyms_de = ["Verwaltungseinnahmen"]
synonyms_en = ["administration income"]
codes = ["1.1.2"]
unit_names = []

[[topics]]
id = "kreisumlage-nur"
name_de = "Kreisumlage"
name_en = "District levy"
description_de = "Nur die Kreisumlage als Einzelposten."
description_en = "Only the district levy as an individual account."
measure = "expenses"
synonyms_de = ["Kreisumlage"]
synonyms_en = ["district levy"]
codes = ["6.1.1"]
unit_names = []
items = ["5372000"]

[[topics]]
id = "steuern"
name_de = "Steuern und Zuweisungen"
name_en = "Taxes and grants"
description_de = "Grundsteuer, Gewerbesteuer und Schlüsselzuweisungen."
description_en = "Property tax, trade tax and general grants."
measure = "income"
synonyms_de = ["Steuern", "Zuweisungen"]
synonyms_en = ["taxes", "grants"]
codes = ["6.1.1"]
unit_names = []
items = ["4011000", "4012000", "4013000", "4021000", "4022000", "411"]
items_group_rest = true
`;
	const topicsFile = path.join(tmpRoot, "topics.toml");
	await writeFile(topicsFile, topicsToml.trim(), "utf8");

	return { synthApi, topicsFile, task2026, unit61100, budget };
}

test("Req 1, 2, 4, 6 (real build): supplement notices match page measure, forbid X statt X, label interest y-axis, polish investments trend, and name dropped year in items course", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-notices-full-"));
	try {
		const { synthApi, topicsFile } = await buildSupplementNoticesFixture(tmpRoot);
		const distDir = path.join(tmpRoot, "dist");
		await enrichApiDir(synthApi);
		buildSiteToOutDir(synthApi, distDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			HAUSHALT_TOPICS_FILE: topicsFile,
		});

		// --- Req 1: Interest topic (DE & EN) ---
		for (const [locale, route] of [
			["de", "/2026/themen/zinsen/"],
			["en", "/en/2026/topics/zinsen/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const yearsNotice = extractSupplementNoticeText(html, "topic-years");
			const partsNotice = extractSupplementNoticeText(html, "topic-parts");

			assert.ok(yearsNotice, `${route}: expected topic-years supplement notice`);
			assert.doesNotMatch(
				yearsNotice,
				/5,8\s*Mio\.|€5\.8\s*million/i,
				`${route}: interest course notice must NEVER show 5.8M ordinary expenses (got: "${yearsNotice}")`,
			);
			if (locale === "de") {
				assert.match(yearsNotice, /589\s*Tsd\.\s*€\s+statt\s+908\s*Tsd\.\s*€/, `${route}: got "${yearsNotice}"`);
			} else {
				assert.match(yearsNotice, /€589\s+thousand\s+instead of\s+€908\s+thousand/, `${route}: got "${yearsNotice}"`);
			}

			assert.ok(partsNotice, `${route}: expected topic-parts supplement notice`);
			assert.match(
				partsNotice,
				/586[.,]600/,
				`${route}: ring notice must report unit 61200 interest in force 586,600 (got: "${partsNotice}")`,
			);
			assert.match(
				partsNotice,
				/905[.,]700/,
				`${route}: ring notice must report unit 61200 original interest 905,700 (got: "${partsNotice}")`,
			);
			assert.doesNotMatch(
				partsNotice,
				/5[.,]200[.,]000|5[.,]210[.,]000/,
				`${route}: ring notice must NEVER show unit 61200 ordinary expenses (got: "${partsNotice}")`,
			);
			assert.doesNotMatch(
				partsNotice,
				/Gremien und Verwaltung/,
				`${route}: unit 11101 whose interest did not change must NOT be listed (got: "${partsNotice}")`,
			);

			// Req 4 + review_1 L5a: Interest chart has labelled y-axis values with unclipped left padding
			const yearsSection = html.match(/<section[^>]*data-topic-years[\s\S]*?<\/section>/i)?.[0] ?? "";
			const yTickMatches = [
				...yearsSection.matchAll(/<text[^>]*class="[^"]*\by-tick\b[^"]*"[^>]*\bx="([^"]+)"[^>]*>([^<]+)<\/text>/gi),
			];
			const yTicks = yTickMatches.map((m) => ({ x: Number.parseFloat(m[1]), label: m[2].trim() }));
			assert.ok(
				yTicks.length >= 2,
				`${route}: interest years chart must have labelled y-axis ticks (got ${JSON.stringify(yTicks)})`,
			);
			for (const tick of yTicks) {
				assert.ok(
					tick.x >= 50,
					`${route}: y-tick "${tick.label}" must have enough left padding to avoid clipping (x=${tick.x})`,
				);
			}
		}

		// --- review_1 L1: Per-unit picture notice scopes strictly to FEEDS_ORDINARY_EXPENSES ---
		{
			const unit21102De = await readFile(routeToDistFile(distDir, "/2026/einheit/produktbudget-21102/"), "utf8");
			const unit21102Notice = extractSupplementNoticeText(unit21102De, "unit-picture");
			assert.ok(unit21102Notice, "unit 21102 (income-only change) must still show hero-totals entry notice");
			assert.match(
				unit21102De,
				/data-supplement-scope="unit-picture"[\s\S]*?data-supplement-originally/,
				"unit 21102 (income-only change) must fall back to hero-totals notice (originally summary), not picture kinds",
			);
			assert.doesNotMatch(
				unit21102Notice,
				/Zuwendungen und allgemeine Umlagen/,
				`unit 21102 income-only change must NOT list income kind row above expenses ring (got: "${unit21102Notice}")`,
			);

			const unit21101De = await readFile(routeToDistFile(distDir, "/2026/einheit/produktbudget-21101/"), "utf8");
			const unit21101Notice = extractSupplementNoticeText(unit21101De, "unit-picture");
			assert.ok(unit21101Notice, "unit 21101 must show picture notice for changed expense kind");
			assert.match(unit21101Notice, /Personalaufwendungen/, "unit 21101 picture notice must list changed expense kind");
			assert.doesNotMatch(
				unit21101Notice,
				/Zuwendungen und allgemeine Umlagen/,
				`unit 21101 picture notice must NOT list changed income kind above expenses ring (got: "${unit21101Notice}")`,
			);

			const unitAstroSrc = await readFile(path.join(pkgRoot, "src/views/Unit.astro"), "utf8");
			assert.doesNotMatch(
				unitAstroSrc,
				/feedsFilter:\s*new Set\(\[18\]\)/,
				"Unit.astro must use named constant FEEDS_ORDINARY_EXPENSES rather than bare literal 18",
			);
		}

		// --- Req 1 & Req 2: Whole-unit expenses topic (21101 6,895,500 vs 6,927,500 + 21102 2,500,000 -> both 9.4M!) ---
		for (const [locale, route] of [
			["de", "/2026/themen/bildung/"],
			["en", "/en/2026/topics/bildung/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const yearsNotice = extractSupplementNoticeText(html, "topic-years");
			const partsNotice = extractSupplementNoticeText(html, "topic-parts");

			assert.ok(yearsNotice, `${route}: expected topic-years supplement notice`);
			assert.doesNotMatch(
				yearsNotice,
				/(?:9,4\s*Mio\.\s*€\s+statt\s+9,4\s*Mio\.\s*€|€9\.4\s+million\s+instead of\s+€9\.4\s+million)/i,
				`${route}: compact notice must NEVER print X statt X (got: "${yearsNotice}")`,
			);
			// Whole euros + signed difference (−32,000)
			assert.match(yearsNotice, /−€?32[.,]000/, `${route}: must include signed diff −32,000 (got: "${yearsNotice}")`);
			assert.match(
				yearsNotice,
				locale === "de" ? /9\.395\.500\s*€\s+statt\s+9\.427\.500\s*€/ : /€9,395,500\s+instead of\s+€9,427,500/,
				`${route}: must switch both to exact whole euros (got: "${yearsNotice}")`,
			);

			assert.ok(partsNotice, `${route}: expected topic-parts supplement notice`);
			assert.match(partsNotice, /6[.,]895[.,]500/, `${route}: must list changed unit 21101 expenses`);
			assert.doesNotMatch(
				partsNotice,
				/250[.,]000|200[.,]000/,
				`${route}: must NOT list unit 21102 whose expenses did not change (got: "${partsNotice}")`,
			);
		}

		// --- Req 1: Whole-unit income topic (DE & EN) ---
		for (const route of ["/2026/themen/einnahmen-verwaltung/", "/en/2026/topics/einnahmen-verwaltung/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const yearsNotice = extractSupplementNoticeText(html, "topic-years");
			const partsNotice = extractSupplementNoticeText(html, "topic-parts");

			assert.ok(yearsNotice, `${route}: expected topic-years supplement notice for income topic`);
			assert.ok(partsNotice, `${route}: expected topic-parts supplement notice for income topic`);
			assert.match(partsNotice, /420[.,]000/, `${route}: must report unit 11201 income change`);
			assert.doesNotMatch(
				partsNotice,
				/610[.,]000|560[.,]000/,
				`${route}: must NOT list unit 11202 whose income did not change (got: "${partsNotice}")`,
			);
		}

		// --- Req 1 & Req 2: Single-item topic (`kreisumlage-nur`, items mode, 2,120,000 vs 2,100,000 -> both 2.1M) ---
		for (const [locale, route] of [
			["de", "/2026/themen/kreisumlage-nur/"],
			["en", "/en/2026/topics/kreisumlage-nur/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const yearsNotice = extractSupplementNoticeText(html, "topic-years");
			const partsNotice = extractSupplementNoticeText(html, "topic-parts");

			assert.ok(yearsNotice, `${route}: expected topic-years notice for items topic`);
			assert.doesNotMatch(
				yearsNotice,
				/(?:2,1\s*Mio\.\s*€\s+statt\s+2,1\s*Mio\.\s*€|€2\.1\s+million\s+instead of\s+€2\.1\s+million)/i,
				`${route}: items topic course notice must NEVER print X statt X (got: "${yearsNotice}")`,
			);
			assert.match(
				yearsNotice,
				locale === "de" ? /2\.120\.000\s*€\s+statt\s+2\.100\.000\s*€/ : /€2,120,000\s+instead of\s+€2,100,000/,
				`${route}: items topic course notice must use exact euros + diff (got: "${yearsNotice}")`,
			);
			assert.match(yearsNotice, /\+€?20[.,]000/, `${route}: must show +20,000 diff (got: "${yearsNotice}")`);

			assert.ok(partsNotice, `${route}: expected topic-parts notice for items topic`);
			assert.match(partsNotice, /Kreisumlage/, `${route}: must list matched item Kreisumlage`);
			assert.doesNotMatch(
				partsNotice,
				/Finanzausgleichsumlage/,
				`${route}: must NOT list unmatched row-15 item Finanzausgleichsumlage (got: "${partsNotice}")`,
			);
		}

		// --- Req 1, Req 6 (L1) & review_1 L6: Rows-fallback topic (`steuern`, DE & EN) ---
		for (const [locale, route] of [
			["de", "/2026/themen/steuern/"],
			["en", "/en/2026/topics/steuern/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const yearsNotice = extractSupplementNoticeText(html, "topic-years");
			assert.ok(yearsNotice, `${route}: expected topic-years notice for rows-fallback topic`);
			assert.match(
				yearsNotice,
				locale === "de"
					? /17,5\s*Mio\.\s*€\s+statt\s+17,0\s*Mio\.\s*€/
					: /€17\.5\s+million\s+instead of\s+€17\.0\s+million/,
				`${route}: rows-fallback course notice must compare in-force vs original row sums (got: "${yearsNotice}")`,
			);

			// review_1 L6: assert rows-fallback ring notice explicitly
			const partsNotice = extractSupplementNoticeText(html, "topic-parts");
			assert.ok(partsNotice, `${route}: expected topic-parts ring notice for rows-fallback topic`);
			assert.match(
				partsNotice,
				/Zuwendungen und allgemeine Umlagen[\s\S]*5[.,]000[.,]000[\s\S]*4[.,]700[.,]000/,
				`${route}: rows-fallback ring notice must report row 2 total change (got: "${partsNotice}")`,
			);
			assert.match(
				partsNotice,
				/Steuern und ähnliche Abgaben[\s\S]*12[.,]500[.,]000[\s\S]*12[.,]300[.,]000/,
				`${route}: rows-fallback ring notice must report row 1 total change (got: "${partsNotice}")`,
			);
			assert.match(
				html,
				/data-supplement-dropped-note/,
				`${route}: rows-fallback ring notice must state items dropped`,
			);

			// L1: Single-accounts course must name 2026 as original, never as a point of the line in force
			const itemsCourseSection = html.match(/<section[^>]*data-topic-items-course[\s\S]*?<\/section>/i)?.[0] ?? "";
			assert.ok(itemsCourseSection, `${route}: expected items-course section`);
			assert.match(
				itemsCourseSection,
				/data-items-course-dropped-note/,
				`${route}: items course must explain supplement-dropped year 2026`,
			);
			assert.match(
				itemsCourseSection,
				/data-year-col="2026"[^>]*data-year-basis="original"/,
				`${route}: items course table must include 2026 column marked as basis="original"`,
			);
			assert.match(
				itemsCourseSection,
				/data-original-before-supplement="true"/,
				`${route}: items course must mark original-plan amounts with data-original-before-supplement`,
			);
			assert.doesNotMatch(
				itemsCourseSection,
				/data-point-year="2026"/,
				`${route}: dropped year 2026 must NEVER be plotted as a point of the sparkline in force`,
			);
			const itemsCsvMatch = html.match(/href="(data:text\/csv[^"]+)"[^>]*data-items-course-csv/i);
			assert.ok(itemsCsvMatch, `${route}: expected items course CSV link`);
			const itemsCsv = decodeURIComponent(itemsCsvMatch[1].replace(/^data:text\/csv;charset=utf-8,/, ""));
			assert.match(
				itemsCsv.split(/\r?\n/)[0],
				locale === "de" ? /2026 \(ursprünglicher Plan, EUR\)/ : /2026 \(original plan, EUR\)/,
				`${route}: items course CSV header must mark 2026 as original plan`,
			);
		}

		// --- review_1 L5b: Income-kind drill-down items course handles supplement-dropped year identically ---
		for (const [locale, route] of [
			["de", "/2026/einnahmen/steuern/"],
			["en", "/en/2026/income/taxes/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.match(html, /data-items-course-dropped-note/, `${route}: income-kind course must name dropped year 2026`);
			assert.match(
				html,
				/data-year-col="2026"[^>]*data-year-basis="original"/,
				`${route}: income-kind course table must mark 2026 as original`,
			);
			assert.doesNotMatch(
				html,
				/data-point-year="2026"/,
				`${route}: income-kind course must never plot 2026 on sparkline`,
			);
			const csvMatch = html.match(/href="(data:text\/csv[^"]+)"[^>]*data-items-course-csv/i);
			assert.ok(csvMatch, `${route}: expected income-kind items course CSV link`);
			const csv = decodeURIComponent(csvMatch[1].replace(/^data:text\/csv;charset=utf-8,/, ""));
			assert.match(
				csv.split(/\r?\n/)[0],
				locale === "de" ? /2026 \(ursprünglicher Plan, EUR\)/ : /2026 \(original plan, EUR\)/,
				`${route}: income-kind CSV header must mark 2026 as original`,
			);
		}

		// --- Req 4: Investments course names "inkl. 1. Nachtrag" / "incl. 1st supplement" WITH real figures, no "((UTF-8" ---
		const trendDe = await readFile(routeToDistFile(distDir, "/verlauf/aufgabe/"), "utf8");
		const trendEn = await readFile(routeToDistFile(distDir, "/en/trend/task/"), "utf8");
		const invRow2026De = trendDe.match(/<tr[^>]*data-trend-inv-year="2026"[\s\S]*?<\/tr>/i)?.[0] ?? "";
		const invRow2026En = trendEn.match(/<tr[^>]*data-trend-inv-year="2026"[\s\S]*?<\/tr>/i)?.[0] ?? "";
		assert.match(
			invRow2026De,
			/4\.688\.000/,
			`DE investments trend row 2026 must carry real investing_out figure 4.688.000 (got: ${invRow2026De})`,
		);
		assert.match(
			invRow2026En,
			/4,688,000/,
			`EN investments trend row 2026 must carry real investing_out figure 4,688,000 (got: ${invRow2026En})`,
		);
		assert.match(
			invRow2026De,
			/inkl\.\s*1\.\s*Nachtrag/,
			`DE investments trend row 2026 must name "inkl. 1. Nachtrag" (got: ${invRow2026De})`,
		);
		assert.match(
			invRow2026En,
			/incl\.\s*1st\s*supplement/i,
			`EN investments trend row 2026 must name "incl. 1st supplement" (got: ${invRow2026En})`,
		);
		for (const [locale, html] of [
			["de", trendDe],
			["en", trendEn],
		]) {
			const csvMatch = html.match(/href="(data:text\/csv[^"]+)"[^>]*data-trend-investments-csv/i);
			assert.ok(csvMatch, `${locale}: expected trend investments CSV link`);
			const csv = decodeURIComponent(csvMatch[1].replace(/^data:text\/csv;charset=utf-8,/, ""));
			assert.match(
				csv,
				locale === "de"
					? /2026,1400000,4688000,.*inkl\. 1\. Nachtrag/
					: /2026,1400000,4688000,.*incl\. 1st supplement/i,
				`${locale}: investments trend CSV must carry figures and supplement label on 2026`,
			);
		}
		assert.doesNotMatch(trendDe, /\(\(UTF-8/, "DE trend page must not have double opening bracket ((UTF-8");
		assert.doesNotMatch(trendEn, /\(\(UTF-8/, "EN trend page must not have double opening bracket ((UTF-8");

		// --- Req 3: Every internal link with a fragment hits an existing id across ALL built pages ---
		await assertAllInternalFragmentLinksResolve(distDir, "supplemented fixture-taxes build");
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Req 3 (real build): levies link is omitted when /einnahmen/ has no #kreis-und-land section, and every fragment link across fixture builds resolves", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-notices-links-"));
	try {
		// Build default fixture/api and fixture-accounts/api and check all fragment links across every built page.
		const defaultDist = path.join(tmpRoot, "dist-default");
		buildSiteToOutDir(fixtureApiRoot, defaultDist, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
		});
		await assertAllInternalFragmentLinksResolve(defaultDist, "default fixture build");

		const accountsDist = path.join(tmpRoot, "dist-accounts");
		buildSiteToOutDir(fixtureAccountsApiRoot, accountsDist, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
		});
		await assertAllInternalFragmentLinksResolve(accountsDist, "fixture-accounts build");

		// Build a fixture-taxes clone where 2026 has NO levies or interest on 6.1.1/6.1.2 (so /2026/einnahmen/
		// omits #kreis-und-land), while /2026/themen/zinsen/ still renders via root interest.
		const noLeviesApi = path.join(tmpRoot, "api-no-levies");
		await cp(taxesApiRoot, noLeviesApi, { recursive: true });
		const arsDir = path.join(noLeviesApi, "v1/budget/999990000000");
		for (const slug of ["produktbudget-61100", "produktbudget-61200"]) {
			const p = path.join(arsDir, `plans/2026/units/${slug}.json`);
			const u = JSON.parse(await readFile(p, "utf8"));
			for (const tbl of u.tables) {
				for (const line of tbl.lines) {
					if (line.row === 15 || line.row === 21) {
						line.amounts[2] = null;
					}
				}
			}
			await writeFile(p, JSON.stringify(u), "utf8");
		}
		const topicsFile = path.join(tmpRoot, "topics.toml");
		await writeFile(
			topicsFile,
			`
[[topics]]
id = "zinsen"
name_de = "Zinsen für Kredite"
name_en = "Interest on loans"
description_de = "Gezahlte Kreditzinsen."
description_en = "Paid loan interest."
measure = "interest"
synonyms_de = ["Zinsen"]
synonyms_en = ["interest"]
codes = ["6.1.2"]
unit_names = []
`,
			"utf8",
		);
		const noLeviesDist = path.join(tmpRoot, "dist-no-levies");
		await enrichApiDir(noLeviesApi);
		buildSiteToOutDir(noLeviesApi, noLeviesDist, {
			HAUSHALT_TOPICS_FILE: topicsFile,
		});

		const incDe = await readFile(routeToDistFile(noLeviesDist, "/2026/einnahmen/"), "utf8");
		assert.equal(incDe.includes('id="kreis-und-land"'), false, "precondition: /2026/einnahmen/ has no #kreis-und-land");

		for (const route of ["/2026/themen/zinsen/", "/en/2026/topics/zinsen/"]) {
			const html = await readFile(routeToDistFile(noLeviesDist, route), "utf8");
			assert.doesNotMatch(
				html,
				/data-topic-cross-link="levies"/,
				`${route}: must NOT render "Kreis und Land" link when /einnahmen/ has no levies section`,
			);
		}
		await assertAllInternalFragmentLinksResolve(noLeviesDist, "no-levies build");
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Req 2 (unit): no X statt X in buildMultiYearSupplementNotice and buildChildrenSupplementNotice when short forms match", () => {
	for (const locale of ["de", "en"]) {
		const multi = buildMultiYearSupplementNotice(
			[
				{
					fiscalYear: 2026,
					planYear: 2026,
					originalDoc: SAMPLE_ORIGINAL_DOC,
					supplements: [SAMPLE_SUPPLEMENT],
					supplementNumber: 1,
					inForce: 6_895_500,
					original: 6_927_500,
				},
			],
			locale,
		);
		assert.ok(multi?.compactText);
		assert.doesNotMatch(multi.compactText, /6,9\s*Mio\.|€6\.9M/i, `${locale}: got "${multi.compactText}"`);
		assert.match(multi.compactText, /6[.,]895[.,]500/, `${locale}: must print exact inForce`);
		assert.match(multi.compactText, /6[.,]927[.,]500/, `${locale}: must print exact original`);
		assert.match(multi.compactText, /−€?32[.,]000/, `${locale}: must print signed difference`);

		const child = {
			id: "unit-a",
			kind: "unit",
			label: "Kita Muster",
			code: "3.6.5",
			parent: "root",
			figures: [
				{
					fiscal_year: 2026,
					role: "plan",
					income: 100_000,
					expenses: 1_100_400,
					result: -1_000_400,
					replaced: {
						income: 100_000,
						expenses: 1_120_000,
						result: -1_020_000,
						document_sha256: ORIG_DOC_SHA,
						page: 20,
						supplement: 1,
						supplement_document_sha256: SUPP_DOC_SHA,
						supplement_page: 5,
					},
				},
			],
		};
		const childrenNotice = buildChildrenSupplementNotice({
			children: [child],
			col: { fiscalYear: 2026, role: "plan" },
			planYear: 2026,
			originalDoc: SAMPLE_ORIGINAL_DOC,
			supplements: [SAMPLE_SUPPLEMENT],
			locale,
		});
		assert.ok(childrenNotice?.compactText);
		assert.doesNotMatch(
			childrenNotice.compactText,
			/1,1\s*Mio\.|€1\.1M/i,
			`${locale}: got "${childrenNotice.compactText}"`,
		);
		assert.match(childrenNotice.compactText, /1[.,]100[.,]400/, `${locale}: must print exact inForce`);
		assert.match(childrenNotice.compactText, /1[.,]120[.,]000/, `${locale}: must print exact original`);
		assert.match(childrenNotice.compactText, /−€?19[.,]600/, `${locale}: must print signed difference`);
	}

	// Build-time guard: fails when any supplement notice prints two equal strings (DE & EN).
	assert.throws(
		() =>
			assertNoEqualSupplementNoticeStrings(
				{
					planYear: 2026,
					supplementNumber: 1,
					lead: "Stand nach dem 1. Nachtragshaushalt 2026.",
					compactText: "2026 6,9 Mio. € statt 6,9 Mio. €.",
					topChanges: [],
					allChanges: [],
					links: [],
				},
				"topic-years",
			),
		/6,9 Mio\. € statt 6,9 Mio\. €/,
	);
	assert.throws(
		() =>
			assertNoEqualSupplementNoticesInHtml([
				{
					rel: "2026/themen/zinsen/index.html",
					html: "<div data-supplement-notice><p>Stand 1. Nachtrag 2026: 2026 5,8&nbsp;Mio.&nbsp;€ statt 5,8&nbsp;Mio.&nbsp;€.</p></div>",
				},
			]),
		/5,8 Mio\. € statt 5,8 Mio\. €/,
	);
	assert.throws(
		() =>
			assertNoEqualSupplementNoticesInHtml([
				{
					rel: "en/2026/topics/bildung/index.html",
					html: "<div data-supplement-notice><p>1st supplement 2026: 2026 €6.9 million instead of €6.9 million.</p></div>",
				},
			]),
		/€6\.9 million instead of €6\.9 million/,
	);
	// Distinct values pass cleanly.
	assert.doesNotThrow(() =>
		assertNoEqualSupplementNoticesInHtml([
			{
				rel: "2026/themen/zinsen/index.html",
				html: "<div data-supplement-notice><p>Stand 1. Nachtrag 2026: 2026 589&nbsp;Tsd.&nbsp;€ statt 908&nbsp;Tsd.&nbsp;€.</p></div>",
			},
			{
				rel: "2026/themen/bildung/index.html",
				html: "<div data-supplement-notice><p>Stand 1. Nachtrag 2026: 2026 6.895.500&nbsp;€ statt 6.927.500&nbsp;€ (−32.000&nbsp;€).</p></div>",
			},
		]),
	);
});

test("Req 6 L1 (unit): prepareTopicItemsCourse names supplement-dropped year as original, never as a point in force", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-notices-l1-"));
	try {
		const { synthApi, topicsFile, task2026, unit61100, budget } = await buildSupplementNoticesFixture(tmpRoot);
		await enrichApiDir(synthApi);
		const arsDir = path.join(synthApi, "v1/budget/999990000000");
		const task2025 = JSON.parse(
			await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/lenses/task.json"), "utf8"),
		);
		const detail2025 = JSON.parse(
			await readFile(
				path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/units/produktbudget-61100.json"),
				"utf8",
			),
		);
		const builtTopics = buildSyntheticTopicsList({
			topicsToml: await readFile(topicsFile, "utf8"),
			budget,
			taskTreesByPlanYear: { 2025: task2025, 2026: task2026 },
			detailsByPlanYear: {
				2025: { "produktbudget-61100": detail2025 },
				2026: { "produktbudget-61100": unit61100 },
			},
		}).topics;
		const steuernTopic = builtTopics.find((t) => t.id === "steuern");
		assert.ok(steuernTopic);

		for (const locale of ["de", "en"]) {
			const course = prepareTopicItemsCourse({
				topic: steuernTopic,
				fiscalYear: 2026,
				baseColorSlot: "8",
				locale,
			});
			assert.equal(course.show, true);
			const yr2026 = course.years.find((y) => y.year === 2026);
			assert.ok(yr2026, `${locale}: dropped year 2026 must be named in course.years`);
			assert.equal(yr2026.basis, "original", `${locale}: dropped year 2026 must carry basis="original"`);
			assert.ok(course.droppedYearsNote?.includes("2026"), `${locale}: droppedYearsNote must name 2026`);
			for (const item of course.items) {
				assert.equal(
					item.sparkPoints.some((pt) => pt.fiscalYear === 2026),
					false,
					`${locale}: item "${item.label}" must NEVER plot dropped year 2026 on sparkline in force`,
				);
				// review_1 L3: sparkline must leave an x-slot gap at dropped year 2026 and break the path across it.
				const pt2024 = item.sparkPoints.find((pt) => pt.fiscalYear === 2024);
				const pt2025 = item.sparkPoints.find((pt) => pt.fiscalYear === 2025);
				const pt2027 = item.sparkPoints.find((pt) => pt.fiscalYear === 2027);
				if (pt2024 && pt2025 && pt2027) {
					const step = pt2025.x - pt2024.x;
					assert.ok(step > 0, `${locale}: expected positive x step between 2024 and 2025`);
					assert.ok(
						Math.abs(pt2027.x - pt2025.x - 2 * step) < 1.5,
						`${locale}: dropped year 2026 must leave a 2-step gap between 2025 (x=${pt2025.x}) and 2027 (x=${pt2027.x}), step=${step}`,
					);
					assert.equal(
						item.sparkPaths.some((d) => d.includes(`L${pt2027.x},`)),
						false,
						`${locale}: sparkline path must NOT bridge across dropped year 2026 to 2027 (${JSON.stringify(item.sparkPaths)})`,
					);
				}
				// review_1 L3: sparkAlt must keep 2026 out of the in-force line sequence, naming it in a separate sentence.
				const [lineSentence, ...restSentences] = item.sparkAlt.split(/\.\s+/);
				assert.doesNotMatch(
					lineSentence,
					/\b2026\b/,
					`${locale}: sparkAlt line sentence must not list dropped year 2026 inline (got: "${item.sparkAlt}")`,
				);
				assert.match(
					restSentences.join(". "),
					/\b2026\b/,
					`${locale}: sparkAlt must mention dropped year 2026 in a separate trailing note (got: "${item.sparkAlt}")`,
				);
			}

			// review_1 L5b: prepareIncomeKindItemsCourse handles supplement-dropped year identically.
			const incomeByYear = new Map();
			for (const fy of budget.years ?? []) {
				const incJson = JSON.parse(await readFile(path.join(arsDir, `income/${fy.fiscal_year}.json`), "utf8"));
				incomeByYear.set(fy.fiscal_year, incJson);
			}
			const incCourse = prepareIncomeKindItemsCourse({
				slugEn: "taxes",
				kindRef: { row: 1, label: "Steuern", slug_de: "steuern", slug_en: "taxes" },
				kindLabel: "Steuern",
				fiscalYear: 2026,
				budget,
				incomeByYear,
				locale,
			});
			assert.equal(incCourse.show, true);
			const incYr2026 = incCourse.years.find((y) => y.year === 2026);
			assert.ok(incYr2026, `${locale}: income-kind course must name dropped year 2026`);
			assert.equal(incYr2026.basis, "original");
			assert.ok(incCourse.droppedYearsNote?.includes("2026"));
			for (const item of incCourse.items) {
				assert.equal(
					item.sparkPoints.some((pt) => pt.fiscalYear === 2026),
					false,
				);
			}
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

/** Scan balanced parentheses after every `sumAmounts(` call and report any followed by `?? 0`. */
function findSumAmountsZeroFallbacks(src) {
	const hits = [];
	const needle = "sumAmounts(";
	let pos = 0;
	while (true) {
		const start = src.indexOf(needle, pos);
		if (start === -1) break;
		let depth = 1;
		let i = start + needle.length;
		while (i < src.length && depth > 0) {
			if (src[i] === "(") depth += 1;
			else if (src[i] === ")") depth -= 1;
			i += 1;
		}
		const after = src.slice(i);
		if (/^\s*\?\?\s*0\b/.test(after)) {
			hits.push(src.slice(start, Math.min(src.length, i + 12)));
		}
		pos = i;
	}
	return hits;
}

test("Req 6 L2 + review_1 L4 (unit + static): nested sumAmounts ?? 0 scanner and null-safe explorer behaviour", async () => {
	// Verify the balanced-paren scanner catches nested calls that a flat regex misses.
	assert.equal(findSumAmountsZeroFallbacks("const x = sumAmounts(a.map((i) => i.y)) ?? 0;").length, 1);
	assert.equal(findSumAmountsZeroFallbacks("const x = sumAmounts(a.map((i) => i.y));").length, 0);

	for (const rel of ["src/lib/topics.ts", "src/lib/income.ts"]) {
		const src = await readFile(path.join(pkgRoot, rel), "utf8");
		assert.deepEqual(
			findSumAmountsZeroFallbacks(src),
			[],
			`${rel} must handle null from sumAmounts() explicitly without \`?? 0\``,
		);
	}

	// Behavioural test: every explorer with all-null / empty positive parts produces zero NaN and no fabricated "0 €".
	const dummyNode = {
		id: "unit-null",
		kind: "unit",
		label: "Unbekannt",
		code: "1.1.1",
		parent: "root",
		figures: [{ fiscal_year: 2026, role: "plan", income: null, expenses: null, result: null }],
		unit: { slug: "produktbudget-11101", level: "Produktbudget", key: "11101", name: "Unbekannt", code: "1.1.1" },
	};
	const dummyTree = indexLensTree({
		release: { label: "2026-12-18.1", released_at: "2026-12-18T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		document: SAMPLE_ORIGINAL_DOC,
		nodes: [
			{
				id: "root",
				kind: "root",
				label: "Gesamt",
				code: null,
				parent: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: null, expenses: null, result: null }],
			},
			dummyNode,
		],
	});
	const dummyTopic = {
		id: "null-topic",
		nameDe: "Null-Thema",
		name_en: "Null topic",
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
		years: [],
		has_any_planning: false,
		has_part_count_variation: false,
		has_composition_change: false,
		core_series: null,
		items_course: null,
	};

	const nullYearData = {
		fiscal_year: 2026,
		is_planning: false,
		is_missing: false,
		in_course: true,
		has_page: true,
		source_plan_year: 2026,
		source_role: "plan",
		supplement: null,
		best_basis: "plan",
		missing_reason_kind: null,
		missing_reason_plan_year: null,
		missing_reason_supplement: null,
		restated_from_plan_year: null,
		amount_eur: null,
		original_amount_eur: null,
		unit_total_eur: null,
		actual_eur: null,
		planned_eur: null,
		planning_eur: null,
		own_income_eur: null,
		subsidy_eur: null,
		actual_own_income_eur: null,
		actual_subsidy_eur: null,
		planned_own_income_eur: null,
		planned_subsidy_eur: null,
		planning_own_income_eur: null,
		planning_subsidy_eur: null,
		interest_paid_eur: null,
		interest_income_eur: null,
		net_interest_eur: null,
		actual_interest_income_eur: null,
		actual_net_interest_eur: null,
		planned_interest_income_eur: null,
		planned_net_interest_eur: null,
		planning_interest_income_eur: null,
		planning_net_interest_eur: null,
		parts: [
			{
				id: dummyNode.id,
				kind: "unit",
				code: "1.1.1",
				label: dummyNode.label,
				unit_slug: dummyNode.unit?.slug ?? null,
				unit_key: dummyNode.unit?.key ?? null,
				unit_name: dummyNode.unit?.name ?? null,
				building_for: null,
				area_code: null,
				area_label: null,
				canonical_key: "unit:1.1.1",
				income_eur: null,
				expenses_eur: null,
				result_eur: null,
				original_income_eur: null,
				original_expenses_eur: null,
				replaced_supplement: null,
				replaced_derived: false,
				replaced_page: null,
				replaced_supplement_page: null,
			},
		],
		covered_node_ids: ["unit-null"],
		leaf_unit_slugs: [],
		accounts: null,
		parts_supplement: null,
		year_supplement: null,
		part_resolution: "units",
		part_count: 1,
		course_parts: [],
		composition_changed: false,
		added_parts: [],
		removed_parts: [],
		core_actual_eur: null,
		core_planned_eur: null,
		core_planning_eur: null,
	};

	for (const locale of ["de", "en"]) {
		const missingWord = locale === "de" ? "nicht ausgewiesen" : "not reported";

		const topicExp = prepareTopicExplorer(dummyTopic, nullYearData, dummyTree, 2026, locale, false);
		assert.equal(topicExp.segments.length, 0);
		assert.equal(topicExp.centreAmountShort, missingWord);
		assert.equal(Number.isNaN(topicExp.rows[0].share), false);
		assert.equal(topicExp.rows[0].shareLabel, "—");

		const accExp = prepareTopicAccountExplorer({
			topic: { ...dummyTopic, items: ["5372000"] },
			accounts: {
				mode: "unreported",
				entries: [],
				total_eur: null,
				original_total_eur: null,
				listed_entries_sum_eur: null,
				total_is_exact_printed: false,
				has_calculated_remainder: false,
				cut_to_zero_by_supplement: false,
				cut_to_zero_items: [],
				dropped_original_items: [],
				dropped_row_summaries: [],
				dropped_supplement_number: null,
				changed_supplement_number: null,
				covered_rows: [],
				covered_block_slugs: [],
				sources: [],
				unreported_count: 1,
				tax_overview_source: null,
			},
			baseColorSlot: "1",
			fiscalYear: 2026,
			locale,
			isActual: false,
		});
		assert.equal(accExp.segments.length, 0);
		assert.equal(accExp.centreAmountShort, missingWord);

		const emptyIncomeKind = {
			row: 1,
			label: "Steuern",
			sign: 1,
			block: "ordinary_income",
			total: false,
			plain_de: "Steuern",
			plain_en: "Taxes",
			slug_de: "steuern",
			slug_en: "taxes",
			amount_eur: null,
			has_drilldown: false,
			breakdown_source: "none",
			accounts: [],
			other_units: [],
			other_units_sum_eur: 0,
			unallocated_amount_eur: null,
			dropped_original_accounts: [],
			all_dropped_original_accounts: [],
			dropped_supplement_number: null,
			check: {
				status: "unverified",
				accounts_sum_eur: null,
				printed_row_eur: null,
				gap_eur: null,
				unreported_count: 1,
			},
			sources: [],
			tax_overview_source: null,
		};
		const emptyIncomeView = {
			source_basis: "plan",
			source_plan_year: 2026,
			column_role: "plan",
			is_accounts_only: false,
			printed_total_eur: null,
			total_reported_eur: null,
			kinds: [emptyIncomeKind],
			drilldown_slugs_en: [],
			general_finance_unit_slugs: [],
			levies: null,
		};
		const incOverviewExp = prepareIncomeOverviewExplorer({
			incomeView: emptyIncomeView,
			locale,
			fiscalYear: 2026,
			isActual: false,
			subpageView: "default",
		});
		assert.equal(incOverviewExp.segments.length, 0);
		assert.equal(incOverviewExp.centreAmountShort, missingWord);
		assert.equal(Number.isNaN(incOverviewExp.rows[0].share), false);

		const incKindExp = prepareIncomeKindExplorer({
			kind: emptyIncomeKind,
			kindLabel: "Steuern",
			incomeView: emptyIncomeView,
			locale,
			fiscalYear: 2026,
			rootView: "default",
			subpageView: "default",
		});
		assert.equal(incKindExp.segments.length, 0);
		assert.equal(incKindExp.centreAmountShort, missingWord);
	}
});

test("review_1 M1 + L5c (real build): item cut to 0 by supplement shows 0 EUR with supplement notice (never 'nicht ausgewiesen')", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "supp-notices-m1-zero-"));
	try {
		const synthApi = path.join(tmpRoot, "api");
		await cp(taxesApiRoot, synthApi, { recursive: true });
		const arsDir = path.join(synthApi, "v1/budget/999990000000");
		const budgetPath = path.join(synthApi, "v1/budget/999990000000.json");
		const docsPath = path.join(arsDir, "documents.json");
		const plan2026Path = path.join(arsDir, "plans/2026.json");
		const task2026Path = path.join(arsDir, "plans/2026/lenses/task.json");
		const unit61100Path = path.join(arsDir, "plans/2026/units/produktbudget-61100.json");

		const budget = JSON.parse(await readFile(budgetPath, "utf8"));
		const docs = JSON.parse(await readFile(docsPath, "utf8"));
		const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
		const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
		const unit61100 = JSON.parse(await readFile(unit61100Path, "utf8"));

		const colIdx = 2;
		plan2026.supplements = [SAMPLE_SUPPLEMENT];
		task2026.supplements = [SAMPLE_SUPPLEMENT];
		unit61100.supplements = [SAMPLE_SUPPLEMENT];
		const planSummary2026 = budget.plans.find((p) => p.plan_year === 2026);
		if (planSummary2026) planSummary2026.supplements = [SAMPLE_SUPPLEMENT];
		docs.documents.push({
			plan_year: 2026,
			kind: "supplementary_budget",
			supplement: 1,
			title: SAMPLE_SUPPLEMENT.title,
			official_url: SAMPLE_SUPPLEMENT.official_url,
			sha256: SAMPLE_SUPPLEMENT.sha256,
			pages: SAMPLE_SUPPLEMENT.pages,
			source_date: SAMPLE_SUPPLEMENT.source_date,
			fetched_at: SAMPLE_SUPPLEMENT.fetched_at,
			tables: 2,
			held_back: 0,
		});

		// Cut account 5372000 (Kreisumlage) from 2,100,000 to 0 in the 1st supplement, keeping 5373000 at 310,000.
		const table = unit61100.tables[0];
		for (const line of table.lines) {
			if (line.row === 15 && line.item === "5372000") {
				const origAmt = line.amounts[colIdx];
				line.amounts[colIdx] = 0;
				line.replaced = [
					null,
					null,
					{
						amount_eur: origAmt,
						document_sha256: ORIG_DOC_SHA,
						page: line.page ?? 96,
						supplement: 1,
						supplement_document_sha256: SUPP_DOC_SHA,
						supplement_page: 15,
					},
					null,
				];
			} else if (line.row === 15 && line.item === null) {
				const origAmt = line.amounts[colIdx];
				line.amounts[colIdx] = origAmt - 2_100_000;
				line.replaced = [
					null,
					null,
					{
						amount_eur: origAmt,
						document_sha256: ORIG_DOC_SHA,
						page: line.page ?? 96,
						supplement: 1,
						supplement_document_sha256: SUPP_DOC_SHA,
						supplement_page: 15,
					},
					null,
				];
			}
		}

		await writeFile(budgetPath, JSON.stringify(budget), "utf8");
		await writeFile(docsPath, JSON.stringify(docs), "utf8");
		await writeFile(plan2026Path, JSON.stringify(plan2026), "utf8");
		await writeFile(task2026Path, JSON.stringify(task2026), "utf8");
		await writeFile(unit61100Path, JSON.stringify(unit61100), "utf8");

		const topicsFile = path.join(tmpRoot, "topics.toml");
		await writeFile(
			topicsFile,
			`
[[topics]]
id = "kreisumlage-nur"
name_de = "Kreisumlage"
name_en = "District levy"
description_de = "Nur die Kreisumlage als Einzelposten."
description_en = "Only the district levy as an individual account."
measure = "expenses"
synonyms_de = ["Kreisumlage"]
synonyms_en = ["district levy"]
codes = ["6.1.1"]
unit_names = []
items = ["5372000"]

[[topics]]
id = "umlagen-gemischt"
name_de = "Kreis- und Finanzausgleichsumlage"
name_en = "District and equalisation levies"
description_de = "Zwei Umlagen, von denen eine im Nachtrag auf 0 € gekürzt wurde."
description_en = "Two levies, one of which was cut to €0 in the supplement."
measure = "expenses"
synonyms_de = ["Umlagen"]
synonyms_en = ["levies"]
codes = ["6.1.1"]
unit_names = []
items = ["5372000", "5373000"]
`,
			"utf8",
		);

		const distDir = path.join(tmpRoot, "dist");
		await enrichApiDir(synthApi);
		buildSiteToOutDir(synthApi, distDir, { HAUSHALT_TOPICS_FILE: topicsFile });

		// Lone item cut to 0: headline is 0 EUR (never "nicht ausgewiesen"), notices show 0 EUR instead of 2,100,000 EUR.
		for (const [locale, route] of [
			["de", "/2026/themen/kreisumlage-nur/"],
			["en", "/en/2026/topics/kreisumlage-nur/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const headSection = html.match(/<section[^>]*data-topic-head[\s\S]*?<\/section>/i)?.[0] ?? "";
			const headText = stripTags(headSection);
			assert.doesNotMatch(
				headText,
				/nicht ausgewiesen|not reported/i,
				`${route}: lone item cut to 0 must NOT say "nicht ausgewiesen" in headline (got: "${headText}")`,
			);
			assert.match(headText, locale === "de" ? /0\s*€/ : /€0/, `${route}: headline must print 0 EUR`);
			assert.doesNotMatch(html, /data-topic-unreported/, `${route}: must NOT render unreported-items message`);

			const partsNotice = extractSupplementNoticeText(html, "topic-parts");
			assert.ok(partsNotice, `${route}: expected topic-parts supplement notice for lone item cut to 0`);
			assert.match(
				partsNotice,
				locale === "de" ? /0\s*€\s+statt\s+2\.100\.000\s*€/ : /€0\s+instead of\s+€2,100,000/,
				`${route}: parts notice must show 0 EUR instead of 2,100,000 EUR (got: "${partsNotice}")`,
			);

			const yearsNotice = extractSupplementNoticeText(html, "topic-years");
			assert.ok(yearsNotice, `${route}: expected topic-years supplement notice for lone item cut to 0`);
			assert.match(
				yearsNotice,
				locale === "de" ? /0\s*€\s+statt\s+2,1\s*Mio\.\s*€/ : /€0\s+instead of\s+€2\.1\s+million/,
				`${route}: years notice must show 0 EUR instead of 2.1M (got: "${yearsNotice}")`,
			);

			const row2026 = html.match(/<tr[^>]*data-topic-year-row="2026"[\s\S]*?<\/tr>/i)?.[0] ?? "";
			assert.ok(row2026, `${route}: multi-year table must include row 2026`);
			assert.doesNotMatch(row2026, /data-missing-year="true"/, `${route}: 2026 must NOT be marked missing`);
		}

		// Multi-item where one item is cut to 0 (was 2,100,000) and 5373000 stays 200,000 -> 200k instead of 2.3M.
		for (const [locale, route] of [
			["de", "/2026/themen/umlagen-gemischt/"],
			["en", "/en/2026/topics/umlagen-gemischt/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const yearsNotice = extractSupplementNoticeText(html, "topic-years");
			assert.ok(yearsNotice, `${route}: expected topic-years notice for mixed cut-to-0 topic`);
			assert.match(
				yearsNotice,
				locale === "de"
					? /200\s*Tsd\.\s*€\s+statt\s+2,3\s*Mio\.\s*€/
					: /€200\s+thousand\s+instead of\s+€2\.3\s+million/,
				`${route}: years notice must include the cut-to-0 item in the original total (got: "${yearsNotice}")`,
			);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("review_1 L7 (unit): extractNodeInterestPaidSupplement extracts paid interest across all financial-block shapes", async () => {
	const col = { fiscalYear: 2026, role: "plan" };
	const shapes = [
		// Single row-21 kind with supplement
		{
			node: {
				id: "u1",
				kind: "unit",
				label: "U1",
				code: "6.1.2",
				parent: "root",
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 100, result: -100 }],
				kinds: [
					{ row: 20, label: "Finanzerträge", sign: 1, feeds: 22, amounts: [120_000] },
					{
						row: 21,
						label: "Zinsen",
						sign: -1,
						feeds: 22,
						amounts: [589_100],
						replaced: [
							{
								amount_eur: 908_200,
								document_sha256: ORIG_DOC_SHA,
								page: 14,
								supplement: 1,
								supplement_document_sha256: SUPP_DOC_SHA,
								supplement_page: 4,
							},
						],
					},
				],
			},
			expected: 589_100,
		},
		// Multiple feeds=22 sign=-1 rows summed together
		{
			node: {
				id: "u2",
				kind: "unit",
				label: "U2",
				code: "6.1.2",
				parent: "root",
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 100, result: -100 }],
				kinds: [
					{ row: 21, label: "Zinsen A", sign: -1, feeds: 22, amounts: [40_000] },
					{ row: 21, label: "Zinsen B", sign: -1, feeds: 22, amounts: [15_000] },
				],
			},
			expected: 55_000,
		},
		// Null interest amount
		{
			node: {
				id: "u3",
				kind: "unit",
				label: "U3",
				code: "6.1.2",
				parent: "root",
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 100, result: -100 }],
				kinds: [{ row: 21, label: "Zinsen", sign: -1, feeds: 22, amounts: [null] }],
			},
			expected: null,
		},
		// No kinds
		{
			node: {
				id: "u4",
				kind: "unit",
				label: "U4",
				code: "1.1.1",
				parent: "root",
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 100, result: -100 }],
			},
			expected: null,
		},
	];
	for (const { node: rawNode, expected } of shapes) {
		const node = enrichNode(rawNode);
		const noticePaid = extractNodeInterestPaidSupplement(node, col)?.inForce ?? null;
		assert.equal(noticePaid, expected, `node ${node.id}: expected ${expected}, got ${noticePaid}`);
	}
});

test("a row the unit prints in its overview and again in its account table is one change (unit)", () => {
	const columns = [{ column: 6, fiscal_year: 2026, kind: "plan", role: "plan" }];
	const line = (page, label, row, now, before) => ({
		row,
		item: null,
		label,
		page,
		amounts: [now],
		breakdown: null,
		replaced: [
			{
				amount_eur: before,
				page,
				document_sha256: ORIG_DOC_SHA,
				supplement: 1,
				supplement_document_sha256: SUPP_DOC_SHA,
				supplement_page: 64,
			},
		],
	});
	const table = (part, detailed, page) => ({
		statement: "result",
		part,
		detailed,
		pages: [page],
		columns,
		lines: [line(page, "Steuern", 1, 13_624_100, 13_553_300), line(page, "Zuwendungen", 2, 6_573_700, 6_285_200)],
	});
	const notice = buildAccountLinesSupplementNotice({
		details: new Map([["u", enrichUnitDetail({ tables: [table(1, false, 582), table(2, true, 584)] })]]),
		unitSlugs: ["u"],
		col: { fiscalYear: 2026, role: "plan" },
		planYear: 2026,
		originalDoc: SAMPLE_ORIGINAL_DOC,
		supplements: [SAMPLE_SUPPLEMENT],
		locale: "de",
	});
	assert.deepEqual(notice.topChanges.map((change) => change.label).sort(), ["Steuern", "Zuwendungen"]);
	assert.deepEqual(notice.allChanges, [], "two changes need no fold");

	const entry = (originalPage) => ({
		fiscalYear: 2026,
		planYear: 2026,
		originalDoc: SAMPLE_ORIGINAL_DOC,
		supplements: [SAMPLE_SUPPLEMENT],
		supplementNumber: 1,
		inForce: 13_624_100,
		original: 13_553_300,
		label: "Steuern",
		supplementPage: 64,
		originalPage,
	});
	const years = buildMultiYearSupplementNotice([entry(582), entry(584)], "de");
	assert.equal(years.topChanges.length, 1, "nor twice in the line above a chart over the years");
});

test("review_1 M1: topic parts supplement notice names no page when any changed part lacks a page", () => {
	const notice = formatTopicPartsSupplementNotice({
		partsSupplement: {
			kind: "children",
			supplement_number: 1,
			supplement_document_sha256: SUPP_DOC_SHA,
			any_derived: true,
			all_derived: false,
			supplement_pages: [40, 39, null],
			original_pages: [371, 372, null],
			has_tax_overview_filled_rows: false,
			dropped_rows: [],
			changes: [
				{
					item: null,
					label: "Grundschulen",
					display_label: null,
					label_truncated: false,
					is_interest_fallback_label: false,
					in_force_eur: 300_000,
					original_eur: 280_000,
					derived: false,
					is_tax_overview_rounded: false,
				},
				{
					item: null,
					label: "Gymnasien",
					display_label: null,
					label_truncated: false,
					is_interest_fallback_label: false,
					in_force_eur: 250_000,
					original_eur: 240_000,
					derived: false,
					is_tax_overview_rounded: false,
				},
				{
					item: null,
					label: "Gesamtschulen/ Gemeinschaftsschulen",
					display_label: null,
					label_truncated: false,
					is_interest_fallback_label: false,
					in_force_eur: 350_000,
					original_eur: 607_200,
					derived: true,
					is_tax_overview_rounded: false,
				},
			],
		},
		topicName: "Schulen",
		planYear: 2026,
		originalDoc: SAMPLE_ORIGINAL_DOC,
		supplements: [SAMPLE_SUPPLEMENT],
		locale: "de",
	});
	assert.ok(notice);
	for (const link of notice.links) {
		assert.doesNotMatch(
			link.label,
			/Seite|page/i,
			`M1: notice link must not cite pages when a changed part has no page (got "${link.label}")`,
		);
		assert.doesNotMatch(link.href, /#page=/, `M1: notice link href must not target a PDF page (got "${link.href}")`);
	}
});
