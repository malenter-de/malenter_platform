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
	assertNoEqualSupplementNoticeStrings,
	buildChildrenSupplementNotice,
	buildMultiYearSupplementNotice,
} from "../src/lib/supplements.ts";
import { prepareTopicItemsCourse } from "../src/lib/topics.ts";
import { parseTopicsToml } from "../src/lib/topics-toml.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";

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

	// Also mark financial investments on root as supplemented so /verlauf/aufgabe/#investitionen sees it.
	if (rootNode.financial?.[colIdx]) {
		const fin = rootNode.financial[colIdx];
		fin.replaced = {
			operating_in: fin.operating_in,
			operating_out: fin.operating_out,
			operating: fin.operating,
			investing_in: fin.investing_in,
			investing_out: fin.investing_out + 1_500_000,
			investing: fin.investing !== null ? fin.investing - 1_500_000 : null,
			balance: fin.balance,
			borrowing: fin.borrowing !== null ? fin.borrowing + 1_500_000 : null,
			repayment: fin.repayment,
			document_sha256: ORIG_DOC_SHA,
			page: 18,
			supplement: 1,
			supplement_document_sha256: SUPP_DOC_SHA,
			supplement_page: 6,
		};
	}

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
	//    - unit 21101: expenses 6,895,500 instead of 6,927,500 (both round to 6.9M -> Req 2!)
	//    - unit 21102: expenses UNCHANGED, income CHANGED -> must NOT appear in expenses topic notice!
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

			// Req 4: Interest chart has labelled y-axis values
			const yearsSection = html.match(/<section[^>]*data-topic-years[\s\S]*?<\/section>/i)?.[0] ?? "";
			const yTicks = [...yearsSection.matchAll(/<text[^>]*class="[^"]*\by-tick\b[^"]*"[^>]*>([^<]+)<\/text>/gi)].map(
				(m) => m[1].trim(),
			);
			assert.ok(
				yTicks.length >= 2,
				`${route}: interest years chart must have labelled y-axis ticks (got ${JSON.stringify(yTicks)})`,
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

		// --- Req 1 & Req 6 (L1): Rows-fallback topic (`steuern`, DE & EN) ---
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

		// --- Req 4: Investments course names "inkl. 1. Nachtrag" / "incl. 1st supplement" and has no "((UTF-8" ---
		const trendDe = await readFile(routeToDistFile(distDir, "/verlauf/aufgabe/"), "utf8");
		const trendEn = await readFile(routeToDistFile(distDir, "/en/trend/task/"), "utf8");
		const invRow2026De = trendDe.match(/<tr[^>]*data-trend-inv-year="2026"[\s\S]*?<\/tr>/i)?.[0] ?? "";
		const invRow2026En = trendEn.match(/<tr[^>]*data-trend-inv-year="2026"[\s\S]*?<\/tr>/i)?.[0] ?? "";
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
				locale === "de" ? /2026,.*inkl\. 1\. Nachtrag/ : /2026,.*incl\. 1st supplement/i,
				`${locale}: investments trend CSV must name supplement on 2026`,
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
		const { topicsFile, task2026, unit61100, budget } = await buildSupplementNoticesFixture(tmpRoot);
		const topics = parseTopicsToml(await readFile(topicsFile, "utf8"));
		const steuernTopic = topics.find((t) => t.id === "steuern");
		assert.ok(steuernTopic);

		const task2025 = indexLensTree(
			JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/lenses/task.json"), "utf8")),
		);
		const detail2025 = JSON.parse(
			await readFile(
				path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/units/produktbudget-61100.json"),
				"utf8",
			),
		);
		const snapshots = new Map([
			[
				2026,
				{
					planYear: 2026,
					heldBack: 0,
					document: unit61100.document,
					supplements: unit61100.supplements,
					taskIndex: indexLensTree(task2026),
					departmentIndex: null,
				},
			],
			[
				2025,
				{
					planYear: 2025,
					heldBack: 0,
					document: detail2025.document,
					taskIndex: task2025,
					departmentIndex: null,
				},
			],
		]);
		const detailsByPlanYear = new Map([
			[2026, new Map([["produktbudget-61100", unit61100]])],
			[2025, new Map([["produktbudget-61100", detail2025]])],
		]);

		for (const locale of ["de", "en"]) {
			const course = prepareTopicItemsCourse({
				topic: steuernTopic,
				fiscalYear: 2026,
				budget,
				snapshots,
				detailsByPlanYear,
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
			}
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Req 6 L2 (static): no `sumAmounts(...) ?? 0` fallbacks remain in topics.ts or income.ts", async () => {
	for (const rel of ["src/lib/topics.ts", "src/lib/income.ts"]) {
		const src = await readFile(path.join(pkgRoot, rel), "utf8");
		assert.doesNotMatch(
			src,
			/sumAmounts\s*\([^)]*\)\s*\?\?\s*0\b/,
			`${rel} must handle null from sumAmounts() explicitly without \`?? 0\``,
		);
	}
});
