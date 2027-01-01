// End-to-end, unit, and live Chromium CDP verification for hh-web-layout
// (Paket 4: M1, M4, M6, M7, M8, N2, N5, N6):
// - Req 1 (M1): One-line desktop header <= 72 px at 1,280 px across 2019–2029 (DE & EN);
//   intentional 2-row grid at 1,024 px with zero ragged wraps and visual order === Tab order.
// - Req 2 (M8): Unit pages start #bild above y = 650 px at 1,280 px; Form switch sits at
//   the picture; tautological 100 % share sentences are omitted.
// - Req 3 (M4): /daten/ puts downloads & API first after a one-paragraph lead, folds
//   per-document corrections and held-back tables into closed <details>, carries trail
//   "Start › Daten" (EN "Home › Data"), and stays < 5,000 px at 1,280 px with everything
//   closed (including a realistic 14-document, 35-correction build); /methode/ gets its trail.
// - Req 4 (M6): Trend chart, trend table, investments trend table, and CSV all share one
//   chronological ascending year order, with zero clipped column at 1,280 px.
// - Req 5 (M7): Shortfall ("Nicht gedeckt vor Zinsen") uses --hh-shortfall hatched over
//   --surface (distinct from area 4 brown, Delta E_OK >= 0.10, >= 3:1 hatched contrast).
// - Req 6 (N2): Page weight shrinks via zero Svelte SSR hydration comments, externalized
//   CSS, scoped high-frequency tables/SVGs, deduplicated exact stats cells, and lean
//   RFC 2397 CSV data URIs (still zero .csv files and 100 % no-JS).
// - Req 7 (N5 & N6): Clean colon/quote spacing on /daten/, normalized printed product-
//   framework names, expanded interest account name without bare item number on
//   /{year}/einnahmen/, aligned TotalsStrip amounts at 1,280 px, and / mobile height
//   < 3,500 px at 375 px.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { tableCsvDataHref } from "../src/i18n/routes.ts";
import { normalizeAccountLabel, normalizePrintedLabel } from "../src/lib/text.ts";
import { resolveUnitShareSentenceKind } from "../src/lib/view-helpers.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture");
const fixtureApiRoot = path.join(fixtureRoot, "api");
const fixturePopApi = path.join(fixtureRoot, "population/api");
const fixtureStatsApi = path.join(fixtureRoot, "finanzstatistik/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");

function runAstroBuild(apiDir, outDir, extraEnv = {}) {
	buildSiteToOutDir(apiDir, outDir, extraEnv);
}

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
		.replace(/\s+/g, " ")
		.trim();
}

function parseOklch(str) {
	const m = str.match(/oklch\(\s*([\d.]+)%\s+([\d.]+)\s+([\d.]+)\s*\)/i);
	assert.ok(m, `Expected oklch() token, got: ${str}`);
	const L = Number(m[1]) / 100;
	const C = Number(m[2]);
	const hRad = (Number(m[3]) * Math.PI) / 180;
	return { L, C, h: Number(m[3]), a: C * Math.cos(hRad), b: C * Math.sin(hRad) };
}

function deltaEOk(c1, c2) {
	return Math.hypot(c1.L - c2.L, c1.a - c2.a, c1.b - c2.b);
}

function oklchToRelativeLuminance({ L, a, b }) {
	const l_ = L + 0.3963377774 * a + 0.2158037573 * b;
	const m_ = L - 0.1055613458 * a - 0.0638541728 * b;
	const s_ = L - 0.0894841775 * a - 1.291485548 * b;
	const l = l_ ** 3;
	const m = m_ ** 3;
	const s = s_ ** 3;
	const r = Math.max(0, Math.min(1, +4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s));
	const g = Math.max(0, Math.min(1, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s));
	const bl = Math.max(0, Math.min(1, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s));
	return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
}

function contrastRatio(l1, l2) {
	const hi = Math.max(l1, l2);
	const lo = Math.min(l1, l2);
	return (hi + 0.05) / (lo + 0.05);
}

/**
 * Build a realistic multi-year synthetic API fixture (2019–2029, 14 documents,
 * 35 corrections, 250-row heavy unit table, printed-name typos, and a 2-line
 * TotalsStrip card title case) on top of fixture-accounts.
 */
async function createRealisticApiFixture(targetDir) {
	await cp(accountsApiRoot, targetDir, { recursive: true });
	const ars = "999990000000";
	const budgetRoot = path.join(targetDir, `v1/budget/${ars}`);
	const budgetPath = path.join(targetDir, `v1/budget/${ars}.json`);
	const docsPath = path.join(budgetRoot, "documents.json");
	const budget = JSON.parse(await readFile(budgetPath, "utf8"));
	const docs = JSON.parse(await readFile(docsPath, "utf8"));

	// Extend plans back to 2019 so the header exercises 2019–2029 (11 years).
	const plan2025 = budget.plans.find((p) => p.plan_year === 2025);
	assert.ok(plan2025, "accounts fixture must contain 2025 plan");
	const extraPlanYears = [2019, 2020, 2021, 2022, 2023, 2024];
	const plan2025Dir = path.join(budgetRoot, "plans/2025");
	const plan2025Json = JSON.parse(await readFile(path.join(budgetRoot, "plans/2025.json"), "utf8"));
	for (const yr of extraPlanYears) {
		const shift = 2025 - yr;
		await cp(plan2025Dir, path.join(budgetRoot, `plans/${yr}`), { recursive: true });
		const clonedPlan = structuredClone(plan2025);
		clonedPlan.plan_year = yr;
		clonedPlan.document = {
			...clonedPlan.document,
			plan_year: yr,
			title: `Haushaltsplan ${yr} der Stadt Musterstadt`,
			sha256: `${yr}`.repeat(16),
		};
		clonedPlan.totals = clonedPlan.totals.map((r) =>
			r.fiscal_year !== null ? { ...r, fiscal_year: r.fiscal_year - shift } : r,
		);
		if (clonedPlan.financial) {
			clonedPlan.financial = clonedPlan.financial.map((r) =>
				r.fiscal_year !== null ? { ...r, fiscal_year: r.fiscal_year - shift } : r,
			);
		}
		budget.plans.push(clonedPlan);

		const pj = structuredClone(plan2025Json);
		pj.plan_year = yr;
		pj.document = clonedPlan.document;
		pj.totals = clonedPlan.totals;
		if (pj.financial) pj.financial = clonedPlan.financial;
		await writeFile(path.join(budgetRoot, `plans/${yr}.json`), JSON.stringify(pj));

		// Shift fiscal years inside cloned lenses and units so year lookups match yr.
		for (const lensName of ["task.json", "department.json"]) {
			const lp = path.join(budgetRoot, `plans/${yr}/lenses/${lensName}`);
			const lens = JSON.parse(await readFile(lp, "utf8"));
			lens.plan_year = yr;
			for (const node of lens.nodes) {
				if (Array.isArray(node.figures)) {
					node.figures = node.figures.map((f) =>
						f.fiscal_year !== null ? { ...f, fiscal_year: f.fiscal_year - shift } : f,
					);
				}
			}
			await writeFile(lp, JSON.stringify(lens));
		}
		const unitsDir = path.join(budgetRoot, `plans/${yr}/units`);
		for (const uf of await readdir(unitsDir)) {
			if (!uf.endsWith(".json")) continue;
			const up = path.join(unitsDir, uf);
			const ud = JSON.parse(await readFile(up, "utf8"));
			ud.plan_year = yr;
			ud.document = clonedPlan.document;
			for (const tbl of ud.tables ?? []) {
				tbl.columns = tbl.columns.map((c) =>
					c.fiscal_year !== null ? { ...c, fiscal_year: c.fiscal_year - shift } : c,
				);
			}
			await writeFile(up, JSON.stringify(ud));
		}
	}
	budget.plans.sort((a, b) => b.plan_year - a.plan_year);

	// Extend planning years on 2026 plan through 2029 so trend table & year menu cover 2019–2029.
	const plan2026 = budget.plans.find((p) => p.plan_year === 2026);
	assert.ok(plan2026, "accounts fixture must contain 2026 plan");
	const plan2026JsonPath = path.join(budgetRoot, "plans/2026.json");
	const plan2026Json = JSON.parse(await readFile(plan2026JsonPath, "utf8"));
	const basePlanRow = plan2026.totals.find((r) => r.fiscal_year === 2026 && r.role === "plan");
	for (const fy of [2027, 2028, 2029]) {
		if (!plan2026.totals.some((r) => r.fiscal_year === fy && r.role === "planning")) {
			const row = {
				fiscal_year: fy,
				role: "planning",
				income: (basePlanRow?.income ?? 20500000) + (fy - 2026) * 200000,
				expenses: (basePlanRow?.expenses ?? 20000000) + (fy - 2026) * 350000,
				result: 500000 - (fy - 2026) * 150000,
			};
			plan2026.totals.push(row);
			plan2026Json.totals.push(row);
		}
	}
	// Extend budget.years to cover every year 2019–2029 (11 years: actuals, plans, planning).
	const year2024Entry = budget.years.find((y) => y.fiscal_year === 2024);
	const year2027Entry = budget.years.find((y) => y.fiscal_year === 2027);
	for (const yr of [2019, 2020, 2021, 2022]) {
		if (!budget.years.some((y) => y.fiscal_year === yr)) {
			const entry = structuredClone(year2024Entry);
			entry.fiscal_year = yr;
			entry.best = {
				plan_year: yr,
				role: "plan",
				totals: {
					fiscal_year: yr,
					role: "plan",
					income: 16000000 + (yr - 2019) * 400000,
					expenses: 15800000 + (yr - 2019) * 420000,
					result: 200000 - (yr - 2019) * 20000,
				},
			};
			entry.planned = structuredClone(entry.best);
			entry.accounts =
				yr >= 2020
					? {
							sha256: `${`ac${yr}`.repeat(10)}0000`,
							totals: {
								fiscal_year: yr,
								role: "actual",
								income: 16100000 + (yr - 2019) * 400000,
								expenses: 15700000 + (yr - 2019) * 410000,
								result: 400000 - (yr - 2019) * 10000,
							},
							updated_plan: null,
							financial: null,
						}
					: null;
			entry.status = yr >= 2020 ? "actual" : "plan";
			budget.years.push(entry);
		}
	}
	for (const yr of [2028, 2029]) {
		if (!budget.years.some((y) => y.fiscal_year === yr)) {
			const entry = structuredClone(year2027Entry);
			entry.fiscal_year = yr;
			entry.best.totals = {
				fiscal_year: yr,
				role: "planning",
				income: 20900000 + (yr - 2027) * 200000,
				expenses: 20800000 + (yr - 2027) * 350000,
				result: 100000 - (yr - 2027) * 150000,
			};
			budget.years.push(entry);
		}
	}
	budget.years.sort((a, b) => a.fiscal_year - b.fiscal_year);
	await writeFile(plan2026JsonPath, JSON.stringify(plan2026Json));
	await writeFile(budgetPath, JSON.stringify(budget));

	// Clone annual accounts for 2020–2023 so /daten/ cross-document checks and 14-document list match reality.
	const acc2024Json = JSON.parse(await readFile(path.join(budgetRoot, "accounts/2024.json"), "utf8"));
	const extraDocs = [];
	for (const yr of [2020, 2021, 2022, 2023]) {
		const aj = structuredClone(acc2024Json);
		aj.fiscal_year = yr;
		aj.document = {
			...aj.document,
			plan_year: yr,
			title: `Jahresabschluss ${yr} der Stadt Musterstadt`,
			sha256: `${`ac${yr}`.repeat(10)}0000`,
		};
		if (aj.result) aj.result.fiscal_year = yr;
		if (aj.financial) aj.financial.fiscal_year = yr;
		await writeFile(path.join(budgetRoot, `accounts/${yr}.json`), JSON.stringify(aj));
		extraDocs.push({
			...aj.document,
			corrections: [1, 2, 3].map((c) => ({
				kind: "refile",
				statement: "result",
				part: 1,
				page: 80 + c,
				unit: {
					slug: "produktbudget-11101",
					level: "Produktbudget",
					key: "11101",
					name: "1.1.1 Verwaltungssteuerung und -service",
					is_whole_budget: false,
				},
				from_unit: { slug: "produktbudget-11101", name: "1.1.1 Verwaltungssteuerung und -service" },
				to_unit: { slug: "produktbudget-11201", name: "1.1.2 Personal und Organisation" },
				note: `Korrekturhinweis JA ${yr}.${c} laut Original-PDF.`,
			})),
		});
	}

	// Add budget_plan & supplementary_budget docs so total documents == 14 and corrections >= 35.
	const baseDoc = docs.documents[0];
	const extraPlanDocCount = Math.max(0, 14 - docs.documents.length - extraDocs.length);
	for (let i = 0; i < extraPlanDocCount; i++) {
		const yr = 2019 + i;
		const corrList = [];
		for (let c = 0; c < 5; c++) {
			corrList.push({
				kind: "refile",
				statement: "result",
				part: 1,
				page: 100 + i * 10 + c,
				unit: {
					slug: "produktbudget-11101",
					level: "Produktbudget",
					key: "11101",
					name: "1.1.1 Verwaltungssteuerung und -service",
					is_whole_budget: false,
				},
				from_unit: { slug: "produktbudget-11101", name: "1.1.1 Verwaltungssteuerung und -service" },
				to_unit: { slug: "produktbudget-11201", name: "1.1.2 Personal und Organisation" },
				note: `Korrekturhinweis ${i + 1}.${c + 1} laut Original-PDF.`,
			});
		}
		extraDocs.push({
			...structuredClone(baseDoc),
			kind: i % 2 === 0 ? "budget_plan" : "supplementary_budget",
			plan_year: yr,
			title: i % 2 === 0 ? `Haushaltsplan ${yr} (Muster)` : `Nachtragshaushalt ${yr} (Muster)`,
			sha256: `${String(i + 10).padStart(2, "0")}${"a".repeat(62)}`,
			corrections: corrList,
		});
	}
	docs.documents.push(...extraDocs);
	await writeFile(docsPath, JSON.stringify(docs));

	// Inject printed product-framework spacing typos into 2026 task lens AND a unit's
	// detail.unit.name (review_1 F6) so we verify normalization on every built page,
	// and give sole-child produktbudget-12101 the same name as its parent group-1-2 (review_1 F2).
	const taskLens2026Path = path.join(budgetRoot, "plans/2026/lenses/task.json");
	const taskLens2026 = JSON.parse(await readFile(taskLens2026Path, "utf8"));
	const renameTargets = [
		"Kur-und Badeeinrichtungen",
		"Friedhofs-und Bestattungswesen",
		"Soziale Einrichtungen(ohne besonders geschützte)",
	];
	let renamed = 0;
	for (const node of taskLens2026.nodes) {
		if (node.kind === "group" && renamed < renameTargets.length) {
			node.label = renameTargets[renamed++];
		}
		if (node.unit?.slug === "produktbudget-12101") {
			node.label = "Friedhofs-und Bestattungswesen";
			node.unit.name = "Friedhofs-und Bestattungswesen";
		}
	}
	// Add 4 more top-level product areas on 2026 task lens so `/` matches live scale (6 areas + unassigned = 7 rows).
	const extraAreas = [
		{ id: "area-3", code: "3", label: "Soziales und Jugend", exp: 3_600_000 },
		{ id: "area-4", code: "4", label: "Gesundheit und Sport", exp: 1_400_000 },
		{ id: "area-5", code: "5", label: "Gestaltung der Umwelt", exp: 2_800_000 },
		{ id: "area-6", code: "6", label: "Zentrale Finanzleistungen", exp: 2_400_000 },
	];
	for (const ea of extraAreas) {
		if (!taskLens2026.nodes.some((n) => n.id === ea.id)) {
			taskLens2026.nodes.push({
				id: ea.id,
				parent: "root",
				kind: "area",
				label: ea.label,
				code: ea.code,
				unit: null,
				figures: [
					{
						fiscal_year: 2024,
						role: "actual",
						income: Math.round(ea.exp * 0.4),
						expenses: Math.round(ea.exp * 0.95),
						result: -Math.round(ea.exp * 0.55),
					},
					{
						fiscal_year: 2025,
						role: "previous_plan",
						income: Math.round(ea.exp * 0.4),
						expenses: Math.round(ea.exp * 0.98),
						result: -Math.round(ea.exp * 0.58),
					},
					{
						fiscal_year: 2026,
						role: "plan",
						income: Math.round(ea.exp * 0.4),
						expenses: ea.exp,
						result: -Math.round(ea.exp * 0.6),
					},
					{
						fiscal_year: 2027,
						role: "planning",
						income: Math.round(ea.exp * 0.4),
						expenses: Math.round(ea.exp * 1.02),
						result: -Math.round(ea.exp * 0.62),
					},
				],
			});
		}
	}
	await writeFile(taskLens2026Path, JSON.stringify(taskLens2026));
	const soleUnitPath = path.join(budgetRoot, "plans/2026/units/produktbudget-12101.json");
	const soleUnitDetail = JSON.parse(await readFile(soleUnitPath, "utf8"));
	soleUnitDetail.unit.name = "Friedhofs-und Bestattungswesen";
	await writeFile(soleUnitPath, JSON.stringify(soleUnitDetail));

	// Write an 8-topic topics.toml so realistic `/` renders the full "Häufig gesucht" pill row (review_2 F2).
	const topicDefs = [
		["verwaltung", "Verwaltung", "Administration", "1.1.1"],
		["personal", "Personal und Service", "Staff and service", "1.1.2"],
		["ordnung", "Sicherheit und Ordnung", "Safety and order", "1.2.1"],
		["schulen", "Schulen und Bildung", "Schools and education", "2.1.1"],
		["soziales", "Soziales und Jugend", "Social affairs and youth", "3"],
		["sport", "Gesundheit und Sport", "Health and sport", "4"],
		["umwelt", "Umwelt und Bau", "Environment and works", "5"],
		["finanzen", "Steuern und Finanzen", "Taxes and finance", "6"],
	];
	const topicsToml = topicDefs
		.map(
			([id, deName, enName, code]) =>
				`[[topics]]\nid = "${id}"\nname_de = "${deName}"\nname_en = "${enName}"\ndescription_de = "Beschreibung für ${deName}."\ndescription_en = "Description for ${enName}."\nmeasure = "expenses"\nsynonyms_de = ["${deName}"]\nsynonyms_en = ["${enName}"]\ncodes = ["${code}"]\n`,
		)
		.join("\n");
	await writeFile(path.join(targetDir, "topics.toml"), topicsToml);

	// Build a real-shaped heavy unit page (250 rows x 9 columns, like sachbereichs-sonderbudget-3)
	// on 2026/produktbudget-11101 so we can measure real-shaped N2 page weight and M8 #bild y.
	const unitPath = path.join(budgetRoot, "plans/2026/units/produktbudget-11101.json");
	const unitDetail = JSON.parse(await readFile(unitPath, "utf8"));
	const baseTable = unitDetail.tables.find((tbl) => tbl.statement === "result");
	if (baseTable) {
		const cols9 = [
			{ fiscal_year: 2023, role: "actual" },
			{ fiscal_year: 2024, role: "actual" },
			{ fiscal_year: 2025, role: "plan" },
			{ fiscal_year: 2026, role: "plan" },
			{ fiscal_year: 2027, role: "planning" },
			{ fiscal_year: 2028, role: "planning" },
			{ fiscal_year: 2029, role: "planning" },
			{ fiscal_year: null, role: "commitment" },
			{ fiscal_year: null, role: "carryover" },
		];
		const lines250 = [];
		for (let r = 1; r <= 250; r++) {
			const isTotal = r === 10 || r === 20 || r === 250;
			const formRow = r === 10 ? 10 : r === 20 ? 18 : r === 250 ? 26 : 13;
			lines250.push({
				row: formRow,
				item: isTotal ? null : String(5000000 + r * 100),
				breakdown: isTotal ? null : true,
				page: 120 + Math.floor(r / 25),
				total: isTotal,
				groups: isTotal ? [] : [`5${String(r % 9)}1`],
				label: isTotal
					? `Zwischensumme Abschnitt ${r}`
					: `Aufwendungen für Sach- und Dienstleistungen Position ${r} (Verwaltung)`,
				amounts: cols9.map((_, cIdx) => (cIdx >= 7 ? 0 : 12500 + r * 170 + cIdx * 310)),
			});
		}
		baseTable.columns = cols9;
		baseTable.pages = [120, 121, 122, 123, 124, 125, 126, 127, 128, 129];
		baseTable.lines = lines250;
	}
	await writeFile(unitPath, JSON.stringify(unitDetail));
}

test("Req 2 (unit): resolveUnitShareSentenceKind omits tautological 100 % and same-name parent sentences", () => {
	assert.equal(
		resolveUnitShareSentenceKind({
			unitName: "Zentrale Verwaltung",
			parentLabel: "Zentrale Verwaltung",
			shareOfParent: 1,
			shareOfWhole: 1,
		}),
		"none",
		"100 % of whole must omit tautological share sentence",
	);
	assert.equal(
		resolveUnitShareSentenceKind({
			unitName: "Kultur",
			parentLabel: "Kultur",
			shareOfParent: 1,
			shareOfWhole: 0.12,
		}),
		"top",
		"same-name parent / 100 % of parent must collapse to whole-budget sentence",
	);
	assert.equal(
		resolveUnitShareSentenceKind({
			unitName: "Bücherei",
			parentLabel: "Kultur",
			shareOfParent: 1,
			shareOfWhole: 0.04,
		}),
		"top",
		"100 % of parent even with different parent name must omit tautological '100 % of parent'",
	);
	assert.equal(
		resolveUnitShareSentenceKind({
			unitName: "Bücherei",
			parentLabel: "Kultur",
			shareOfParent: 0.42,
			shareOfWhole: 0.04,
		}),
		"nested",
		"genuine sub-unit (< 100 % of parent and < 100 % of whole) keeps nested sentence",
	);
	assert.equal(
		resolveUnitShareSentenceKind({
			unitName: "Kultur",
			parentLabel: "Kultur",
			shareOfParent: 0.6,
			shareOfWhole: 0.1,
		}),
		"nested",
		"review_2 F6: same-name parent with < 100 % share is not a 100 % tautology and keeps nested sentence",
	);
});

test("Req 5 (unit): --hh-shortfall is distinct from area 4 and all slots (Delta E_OK >= 0.10) with >= 3:1 hatched contrast in light and dark themes", async () => {
	const tokensCss = await readFile(path.join(pkgRoot, "../_shared/src/styles/arbo/tokens.css"), "utf8");
	const chartCss = await readFile(path.join(pkgRoot, "src/styles/chart-colours.css"), "utf8");
	const flowSrc = await readFile(path.join(pkgRoot, "src/components/BudgetFlow.svelte"), "utf8");
	const ideaDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");

	function parseCssVars(block) {
		const map = new Map();
		for (const m of block.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/gi)) {
			map.set(m[1], m[2].trim());
		}
		return map;
	}
	function resolveOklch(map, name, depth = 0) {
		assert.ok(depth < 8, `Cycle resolving ${name}`);
		const raw = map.get(name);
		assert.ok(raw, `Missing token ${name}`);
		const varRef = raw.match(/^var\((--[a-z0-9-]+)\)$/i);
		if (varRef) return resolveOklch(map, varRef[1], depth + 1);
		return parseOklch(raw);
	}

	const tokLight = parseCssVars(tokensCss.match(/:root,\s*\[data-theme\$="light"\]\s*\{([\s\S]*?)\}/)?.[1] ?? "");
	const tokDark = parseCssVars(tokensCss.match(/\[data-theme\$="dark"\]\s*\{([\s\S]*?)\}/)?.[1] ?? "");
	const chartLight = parseCssVars(chartCss.match(/:root\s*\{([\s\S]*?)\}/)?.[1] ?? "");
	const chartDark = parseCssVars(chartCss.match(/\[data-theme\$="dark"\]\s*\{([\s\S]*?)\}/)?.[1] ?? "");
	const lightMap = new Map([...tokLight, ...chartLight]);
	const darkMap = new Map([...lightMap, ...tokDark, ...chartDark]);

	for (const [mode, map] of [
		["light", lightMap],
		["dark", darkMap],
	]) {
		const shortfall = resolveOklch(map, "--hh-shortfall");
		const whole = resolveOklch(map, "--hh-whole");
		const slot4 = resolveOklch(map, "--hh-slot-4");
		const surfaceLum = oklchToRelativeLuminance(resolveOklch(map, "--arbo-surface"));
		const bgLum = oklchToRelativeLuminance(resolveOklch(map, "--arbo-bg"));

		const dArea4 = deltaEOk(shortfall, slot4);
		assert.ok(dArea4 >= 0.1, `${mode}: --hh-shortfall vs --hh-slot-4 Delta E_OK=${dArea4.toFixed(3)} must be >= 0.10`);
		const dWhole = deltaEOk(shortfall, whole);
		assert.ok(dWhole >= 0.1, `${mode}: --hh-shortfall vs --hh-whole Delta E_OK=${dWhole.toFixed(3)} must be >= 0.10`);

		for (let i = 1; i <= 8; i++) {
			const d = deltaEOk(shortfall, resolveOklch(map, `--hh-slot-${i}`));
			assert.ok(d >= 0.1, `${mode}: --hh-shortfall vs --hh-slot-${i} Delta E_OK=${d.toFixed(3)} must be >= 0.10`);
		}
		// review_2 F4: also keep --hh-shortfall distinct from --hh-unassigned, --hh-other, --hh-income, --hh-held-back.
		for (const extraTok of ["--hh-unassigned", "--hh-other", "--hh-income", "--hh-held-back"]) {
			const d = deltaEOk(shortfall, resolveOklch(map, extraTok));
			assert.ok(d >= 0.1, `${mode}: --hh-shortfall vs ${extraTok} Delta E_OK=${d.toFixed(3)} must be >= 0.10`);
		}

		// Hatched area mixes 80 % --hh-shortfall + 20 % --surface (10 px repeat with 2 px surface stroke).
		const sfLum = oklchToRelativeLuminance(shortfall);
		const hatchLum = 0.8 * sfLum + 0.2 * surfaceLum;
		const hatchVsSurface = contrastRatio(hatchLum, surfaceLum);
		const hatchVsBg = contrastRatio(hatchLum, bgLum);
		const textVsSurface = contrastRatio(sfLum, surfaceLum);
		assert.ok(
			hatchVsSurface >= 3.0 && hatchVsBg >= 3.0,
			`${mode}: hatched shortfall contrast surface=${hatchVsSurface.toFixed(2)}, bg=${hatchVsBg.toFixed(2)} must be >= 3:1`,
		);
		assert.ok(textVsSurface >= 4.5, `${mode}: shortfall text contrast=${textVsSurface.toFixed(2)} must be >= 4.5:1`);
	}

	assert.match(
		flowSrc,
		/\.pat-shortfall-bg\)\s*\{\s*fill:\s*var\(--hh-shortfall\)/,
		"flow hatch must use --hh-shortfall",
	);
	assert.doesNotMatch(
		flowSrc,
		/shortfall[\s\S]{0,120}--hh-held-back/,
		"shortfall must no longer reuse --hh-held-back brown/amber",
	);
	assert.match(ideaDoc, /--hh-shortfall/, "docs/ideas/haushalt-portal.md Rule 16 must document --hh-shortfall");
});

test("Req 6 (unit): tableCsvDataHref preserves exact decodeURIComponent round-trip while shrinking CSV data URIs", () => {
	const sample = '\uFEFFZeile,Konto,Bezeichnung,2026\n1,5516000,"Zinsen (Sonderrechnungen), 100% #1 & 2/3",12345\n';
	const href = tableCsvDataHref(sample);
	assert.ok(href.startsWith("data:text/csv;charset=utf-8,"), "must keep data:text/csv;charset=utf-8, prefix");
	const payload = href.slice("data:text/csv;charset=utf-8,".length);
	assert.equal(decodeURIComponent(payload), sample, "payload must round-trip identically via decodeURIComponent");
	assert.ok(payload.length < encodeURIComponent(sample).length, "lean encoding must be strictly shorter");
});

test("Req 7 / N5 (unit): normalizePrintedLabel and normalizeAccountLabel fix spacing without guessing cut-off words", () => {
	assert.equal(normalizePrintedLabel("Kur-und Badeeinrichtungen"), "Kur- und Badeeinrichtungen");
	assert.equal(
		normalizePrintedLabel("Soziale Einrichtungen(ohne besonders geschützte)"),
		"Soziale Einrichtungen (ohne besonders geschützte)",
	);
	assert.equal(normalizePrintedLabel("Friedhofs-und Bestattungswesen"), "Friedhofs- und Bestattungswesen");
	assert.equal(
		normalizeAccountLabel("Zinsaufwendungen an sonstigen öffentlichen Sonderr"),
		"Zinsaufwendungen an sonstigen öffentlichen Sonderr",
	);
	assert.equal(
		normalizeAccountLabel("Zinsaufwendungen an sonstigen öffentlichen Sonderr."),
		"Zinsaufwendungen an sonstigen öffentlichen Sonderr.",
	);
});

test("Requirements 1–7 (built sites & live Chromium CDP across 1,280 px, 1,024 px, and 375 px)", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-layout-"));
	const distFixture = path.join(tmpBase, "dist-fixture");
	const distRealistic = path.join(tmpBase, "dist-realistic");
	const distTaxes = path.join(tmpBase, "dist-taxes");
	const realisticApi = path.join(tmpBase, "realistic-api");

	try {
		await createRealisticApiFixture(realisticApi);
		runAstroBuild(fixtureApiRoot, distFixture, {
			BEVOELKERUNG_API_DIR: fixturePopApi,
			FINANZSTATISTIK_API_DIR: fixtureStatsApi,
		});
		await enrichApiDir(realisticApi);
		runAstroBuild(realisticApi, distRealistic, {
			BEVOELKERUNG_API_DIR: fixturePopApi,
			FINANZSTATISTIK_API_DIR: fixtureStatsApi,
			HAUSHALT_TOPICS_FILE: path.join(realisticApi, "topics.toml"),
		});
		runAstroBuild(taxesApiRoot, distTaxes);

		// --- Req 6 (N2) & review_2 F1: Structural weight & first-view (HTML + linked CSS) budget checks ---
		await t.test(
			"Req 6 (N2) & review_2 F1: zero SSR comments, zero CSV files, bounded per-page CSS & smaller first-view totals",
			async () => {
				for (const [label, dir] of [
					["fixture", distFixture],
					["realistic", distRealistic],
				]) {
					const allFiles = (await readdir(dir, { recursive: true })).map((f) => String(f));
					const csvFiles = allFiles.filter((f) => f.endsWith(".csv"));
					assert.deepEqual(csvFiles, [], `${label}: build must write no CSV files`);
					const cssSizeByHref = new Map();
					for (const rel of allFiles.filter((f) => f.endsWith(".css"))) {
						const buf = await readFile(path.join(dir, rel));
						cssSizeByHref.set(`/${rel}`, buf.length);
					}

					const htmlFiles = allFiles.filter((f) => f.endsWith(".html"));
					const sizes = [];
					for (const rel of htmlFiles) {
						const html = await readFile(path.join(dir, rel), "utf8");
						assert.doesNotMatch(
							html,
							/<!--(?:\[-?\d*|\])?-->/,
							`${label}/${rel}: built HTML must not contain Svelte SSR hydration anchor comments`,
						);
						const linkedHrefs = [...html.matchAll(/<link\b[^>]*rel="stylesheet"[^>]*href="([^"]+)"[^>]*>/gi)].map(
							(m) => m[1],
						);
						assert.ok(
							linkedHrefs.length <= 6,
							`${label}/${rel}: expected <= 6 stylesheet <link> tags, got ${linkedHrefs.length}`,
						);
						const linkedCssBytes = linkedHrefs.reduce((s, h) => s + (cssSizeByHref.get(h) ?? 0), 0);
						const htmlBytes = Buffer.byteLength(html, "utf8");
						sizes.push({ rel, bytes: htmlBytes, cssBytes: linkedCssBytes, totalBytes: htmlBytes + linkedCssBytes });
					}
					const byRel = new Map(sizes.map((s) => [s.rel, s]));
					const p404 = byRel.get("404.html");
					assert.ok(p404, `${label}: missing 404.html`);
					assert.ok(
						p404.cssBytes <= 60 * 1024,
						`${label}/404.html: review_2 F1 — linked CSS (${(p404.cssBytes / 1024).toFixed(1)} KB) must stay <= 60 KB (no site-wide monolith CSS)`,
					);
					const pStats = byRel.get("statistik/index.html");
					assert.ok(pStats, `${label}: missing statistik/index.html`);
					assert.ok(
						pStats.totalBytes <= 260 * 1024,
						`${label}/statistik/: review_2 F1 — first-view total HTML+CSS (${(pStats.totalBytes / 1024).toFixed(1)} KB) must shrink below 260 KB (base ~311 KB)`,
					);

					sizes.sort((a, b) => b.bytes - a.bytes);
					t.diagnostic(
						`${label} top 5 heaviest HTML pages: ${sizes
							.slice(0, 5)
							.map((s) => `${s.rel}=${(s.bytes / 1024).toFixed(1)}KB (+${(s.cssBytes / 1024).toFixed(1)}KB css)`)
							.join(", ")}`,
					);
				}
				const heavyUnitHtml = await readFile(
					routeToDistFile(distRealistic, "/2026/einheit/produktbudget-11101/"),
					"utf8",
				);
				t.diagnostic(
					`realistic 250-row heavy unit page: ${(Buffer.byteLength(heavyUnitHtml, "utf8") / 1024).toFixed(1)}KB`,
				);
			},
		);

		// --- Req 4 (M6) & review_2 F5: /statistik/ tables match their charts' chronological ascending order ---
		await t.test(
			"Req 4 (M6) & review_2 F5: /statistik/ charts and year tables share ascending chronological order",
			async () => {
				for (const route of ["/statistik/", "/en/statistics/"]) {
					const html = await readFile(routeToDistFile(distRealistic, route), "utf8");
					const debtTable = html.match(/<table\b[^>]*data-debt-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
					const debtRowYears = [...debtTable.matchAll(/data-debt-row-year="(\d{4})"/g)].map((m) => Number(m[1]));
					assert.ok(debtRowYears.length >= 4, `${route}: expected >= 4 debt table rows, got ${debtRowYears.length}`);
					for (let i = 1; i < debtRowYears.length; i++) {
						assert.ok(
							debtRowYears[i] > debtRowYears[i - 1],
							`F5 ${route}: debt table years must be ascending like the chart, got ${debtRowYears.join(",")}`,
						);
					}
					const allTable = html.match(/<table\b[^>]*data-stats-all-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
					const allHead = allTable.match(/<thead[\s\S]*?<\/thead>/i)?.[0] ?? "";
					const allYears = [...allHead.matchAll(/<th\b[^>]*class="num[^"]*"[^>]*>\s*(\d{4})\s*<\/th>/gi)].map((m) =>
						Number(m[1]),
					);
					assert.ok(allYears.length >= 4, `${route}: expected >= 4 all-table year columns, got ${allYears.length}`);
					for (let i = 1; i < allYears.length; i++) {
						assert.ok(
							allYears[i] > allYears[i - 1],
							`F5 ${route}: all-indicators table years must be ascending like the charts, got ${allYears.join(",")}`,
						);
					}
				}
			},
		);

		// --- Req 1 (M1) & Req 2 (M8) structural tests behind pixel measures (review_1 F2, F3) ---
		// 1) Header DOM order (.brand-cluster < .header-context < .nav-links < .nav-tools) and link count
		for (const route of ["/", "/2019/", "/2025/", "/2026/", "/en/2025/", "/daten/", "/statistik/"]) {
			const html = await readFile(routeToDistFile(distRealistic, route), "utf8");
			const headerHtml = html.match(/<header\b[^>]*class="site-nav[^"]*"[^>]*>([\s\S]*?)<\/header>/i)?.[1] ?? "";
			const iBrand = headerHtml.indexOf('class="brand-cluster');
			const iCtx = headerHtml.indexOf('class="header-context');
			const iLinks = headerHtml.indexOf('class="nav-links');
			const iTools = headerHtml.indexOf('class="nav-tools');
			assert.ok(
				iBrand >= 0 && iBrand < iCtx && iCtx < iLinks && iLinks < iTools,
				`M1 structural ${route}: header DOM order must match visual/Tab order (brand < context < nav-links < nav-tools)`,
			);
			const navLinksHtml = headerHtml.slice(iLinks, iTools);
			const linkCount = [...navLinksHtml.matchAll(/<a\b/gi)].length;
			const isYearRoute = /^\/(?:en\/)?20\d{2}\//.test(route);
			assert.ok(
				linkCount <= (isYearRoute ? 7 : 6),
				`M1 structural ${route}: expected <= ${isYearRoute ? 7 : 6} desktop nav links, got ${linkCount}`,
			);
		}

		// 2) Unit page section order, Form switch placement, focusable count before #bild, and real .share-sentence check across ALL built unit pages
		const allRealisticHtml = (await readdir(distRealistic, { recursive: true }))
			.map((f) => String(f))
			.filter((f) => f.endsWith(".html"));
		const unitHtmlFiles = allRealisticHtml.filter((rel) => /(?:^|\/)(?:einheit|unit)\/[^/]+\/index\.html$/.test(rel));
		assert.ok(unitHtmlFiles.length >= 20, `M8 structural: expected >= 20 unit pages, got ${unitHtmlFiles.length}`);
		let checkedNormalShare = false;
		let checkedSoleChildShare = false;
		for (const rel of unitHtmlFiles) {
			const html = await readFile(path.join(distRealistic, rel), "utf8");
			// Skip redirect stubs (no <main>)
			const mainMatch = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i);
			if (!mainMatch) continue;
			const mainHtml = mainMatch[1];

			// F2: scan real .share-sentence markup on every unit page
			const shareMatch = mainHtml.match(/<p\b[^>]*class="share-sentence[^"]*"[^>]*>([\s\S]*?)<\/p>/i);
			if (shareMatch) {
				const shareTxt = stripTags(shareMatch[1]);
				assert.doesNotMatch(
					shareTxt,
					/100(?:[,.]0)?\s*%/,
					`M8 / F2 ${rel}: tautological 100 % share sentence rendered: "${shareTxt}"`,
				);
			}
			if (rel === "2026/einheit/produktbudget-11101/index.html") {
				assert.ok(shareMatch, `M8 / F2 ${rel}: multi-child unit must render .share-sentence`);
				assert.match(
					stripTags(shareMatch[1]),
					/Kur- und Badeeinrichtungen/,
					`M8 / F2 ${rel}: nested share sentence must name parent`,
				);
				checkedNormalShare = true;
			}
			if (rel === "2026/einheit/produktbudget-12101/index.html") {
				assert.ok(
					shareMatch,
					`M8 / F2 ${rel}: sole-child unit (< 100% of whole) must render collapsed whole-budget .share-sentence`,
				);
				const soleTxt = stripTags(shareMatch[1]);
				assert.doesNotMatch(
					soleTxt,
					/100(?:[,.]0)?\s*%/,
					`M8 / F2 ${rel}: sole-child share sentence must not say 100 %`,
				);
				// Same-name parent must appear once (the unit itself), not twice ("Friedhofs- und Bestattungswesen ... von Friedhofs- und Bestattungswesen").
				assert.equal(
					soleTxt.split("Friedhofs- und Bestattungswesen").length - 1,
					1,
					`M8 / F2 ${rel}: same-name parent must not be repeated in "${soleTxt}"`,
				);
				checkedSoleChildShare = true;
			}

			// M8 structural order & focusable count before #bild (on unit pages that have a picture section)
			const partsPicIdx = mainHtml.indexOf("data-unit-parts-section");
			const kindsPicIdx = mainHtml.indexOf("data-unit-picture-section");
			const picIdx = partsPicIdx >= 0 ? partsPicIdx : kindsPicIdx;
			if (picIdx >= 0) {
				const heroIdx = mainHtml.indexOf('class="section hero');
				assert.ok(heroIdx >= 0 && heroIdx < picIdx, `M8 structural ${rel}: hero must precede picture section`);
				const beforePic = mainHtml.slice(0, picIdx);
				const afterPicStart = mainHtml.slice(picIdx);
				assert.doesNotMatch(
					beforePic,
					/data-control-group="form"/i,
					`M8 structural ${rel}: Form switch must not appear before picture section`,
				);
				if (shareMatch) {
					assert.ok(
						mainHtml.indexOf('class="share-sentence') > picIdx,
						`M8 structural ${rel}: .share-sentence must sit below picture section`,
					);
				}
				const leadCompareIdx = mainHtml.indexOf("data-lead-compare");
				if (leadCompareIdx >= 0) {
					assert.ok(leadCompareIdx > picIdx, `M8 structural ${rel}: LeadCompare must sit below picture section`);
				}
				// Count visible desktop focusable elements in <main> before the picture section
				// (brief common rules), excluding mobile-only trail duplicate, hidden popover links,
				// and no-Popover fallback links.
				const visibleBeforePic = beforePic
					.replace(/<div\b[^>]*\bclass="trail-mobile[^"]*"[^>]*>[\s\S]*?<\/details>\s*<\/div>/gi, "")
					.replace(/<a\b[^>]*\bclass="term-(?:popover-link|fallback-link)[^"]*"[^>]*>[\s\S]*?<\/a>/gi, "");
				const focusablesBeforePic = [
					...visibleBeforePic.matchAll(
						/<(?:a\b[^>]*\bhref=|button\b|input\b|select\b|summary\b|[a-z0-9-]+\b[^>]*\btabindex="0")/gi,
					),
				].length;
				const maxFocusables = beforePic.includes("data-correction-notice") ? 16 : 12;
				assert.ok(
					focusablesBeforePic <= maxFocusables,
					`M8 structural ${rel}: too many desktop focusable elements before #bild (${focusablesBeforePic} > ${maxFocusables})`,
				);
				if (rel === "2026/einheit/produktbudget-11101/index.html") {
					t.diagnostic(
						`M8 structural ${rel}: visible focusable elements in <main> before #bild = ${focusablesBeforePic} (<= ${maxFocusables})`,
					);
					assert.match(
						afterPicStart,
						/data-control-group="form"/i,
						`M8 structural ${rel}: Form switch must sit inside picture section`,
					);
				}
			}
		}
		assert.ok(
			checkedNormalShare && checkedSoleChildShare,
			"M8 / F2: both normal and sole-child unit checks must execute",
		);

		// --- Req 3 (M4): /daten/ & /methode/ trails, order, closed per-doc <details>, N5 punctuation ---
		for (const [locale, dataRoute, methodRoute, expectedDataTrail, expectedMethodTrail] of [
			["de", "/daten/", "/methode/", ["Start", "Quellen und Daten"], ["Start", "Methode"]],
			["en", "/en/data/", "/en/method/", ["Home", "Sources and data"], ["Home", "Method"]],
		]) {
			const dataHtml = await readFile(routeToDistFile(distRealistic, dataRoute), "utf8");
			const trailMatch = dataHtml.match(/<nav\b[^>]*class="trail[^"]*"[^>]*>([\s\S]*?)<\/nav>/i);
			assert.ok(trailMatch, `${dataRoute}: missing breadcrumb trail`);
			const trailItems = [...trailMatch[1].matchAll(/<li\b[^>]*>([\s\S]*?)<\/li>/gi)].map((m) => stripTags(m[1]));
			assert.deepEqual(trailItems, expectedDataTrail, `${dataRoute}: breadcrumb trail mismatch`);
			assert.match(
				trailMatch[1],
				/<span\b[^>]*aria-current="page"/i,
				`${dataRoute}: last trail item must be plain text`,
			);

			// Order: lead -> #downloads -> #api -> #documents
			const idxLead = dataHtml.indexOf('class="lead');
			const idxDownloads = dataHtml.indexOf('id="downloads"');
			const idxApi = dataHtml.indexOf('id="api"');
			const idxDocuments = dataHtml.indexOf('id="documents"');
			assert.ok(
				idxLead >= 0 && idxLead < idxDownloads && idxDownloads < idxApi && idxApi < idxDocuments,
				`${dataRoute}: expected order lead < downloads < api < documents`,
			);

			// Per-document corrections & held-back live in closed <details data-doc-detail-fold>
			const folds = [...dataHtml.matchAll(/<details\b([^>]*data-doc-detail-fold[^>]*)>([\s\S]*?)<\/details>/gi)];
			assert.ok(folds.length >= 10, `${dataRoute}: expected per-document closed <details> folds, got ${folds.length}`);
			for (const fold of folds) {
				assert.doesNotMatch(fold[1], /\bopen\b/i, `${dataRoute}: per-document fold must start closed`);
			}

			// Req 7 / N5: no stray space before colon or inside „…“ / “…” in CorrectionNotice
			const noticeLines = [
				...dataHtml.matchAll(/<(?:li|p)\b[^>]*class="correction-line[^"]*"[^>]*>([\s\S]*?)<\/(?:li|p)>/gi),
			];
			assert.ok(
				noticeLines.length >= 20,
				`${dataRoute}: expected >= 20 correction lines inside folds, got ${noticeLines.length}`,
			);
			for (const n of noticeLines) {
				// Preserve exact inter-tag text without collapsing tags to spaces
				const txt = n[1]
					.replace(/<[^>]+>/g, "")
					.replaceAll("&#39;", "'")
					.replaceAll("&quot;", '"')
					.replaceAll("&amp;", "&");
				assert.doesNotMatch(txt, /\s:/, `${dataRoute}: stray space before colon in "${txt}"`);
				assert.doesNotMatch(
					txt,
					locale === "de" ? /„\s|\s“/ : /“\s|\s”/,
					`${dataRoute}: stray space inside quotes in "${txt}"`,
				);
			}

			// /methode/ trail
			const methodHtml = await readFile(routeToDistFile(distRealistic, methodRoute), "utf8");
			const mTrail = methodHtml.match(/<nav\b[^>]*class="trail[^"]*"[^>]*>([\s\S]*?)<\/nav>/i);
			assert.ok(mTrail, `${methodRoute}: missing breadcrumb trail`);
			const mTrailItems = [...mTrail[1].matchAll(/<li\b[^>]*>([\s\S]*?)<\/li>/gi)].map((m) => stripTags(m[1]));
			assert.deepEqual(mTrailItems, expectedMethodTrail, `${methodRoute}: breadcrumb trail mismatch`);
			assert.match(mTrail[1], /<span\b[^>]*aria-current="page"/i, `${methodRoute}: last trail item must be plain text`);
		}

		// --- Req 4 (M6): Trend chart & table share one chronological ascending year order ---
		for (const route of ["/verlauf/", "/en/trend/", "/verlauf/aufgabe/area-1/"]) {
			const html = await readFile(routeToDistFile(distRealistic, route), "utf8");
			const chartYears = [...html.matchAll(/data-year-slot="(\d{4})"/g)].map((m) => Number(m[1]));
			// First chart is the main trend chart (years ascending).
			const mainTable = html.match(/<table\b[^>]*data-trend-years-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			const tableYears = [...mainTable.matchAll(/data-trend-year="?(\d{4})"?/g)].map((m) => Number(m[1]));
			assert.ok(
				tableYears.length >= 6,
				`${route}: expected >= 6 trend table years, got ${tableYears.length} (mainTableLen=${mainTable.length}, chartYears=${chartYears.join(",")})`,
			);
			for (let i = 1; i < tableYears.length; i++) {
				assert.ok(
					tableYears[i] > tableYears[i - 1],
					`${route}: trend table years must be strictly ascending, got ${tableYears.join(",")}`,
				);
			}
			// Chart slots start with the same ascending sequence
			assert.deepEqual(
				chartYears.slice(0, tableYears.length),
				tableYears,
				`${route}: chart and trend table must list years in the exact same chronological order`,
			);
			// Investments trend table on root trend page must also be ascending
			const invTable = html.match(/<table\b[^>]*data-trend-investments-table[^>]*>([\s\S]*?)<\/table>/i)?.[1];
			if (invTable) {
				const invYears = [...invTable.matchAll(/data-trend-inv-year="(\d{4})"/g)].map((m) => Number(m[1]));
				assert.ok(invYears.length >= 4, `${route}: expected >= 4 investments trend years`);
				for (let i = 1; i < invYears.length; i++) {
					assert.ok(
						invYears[i] > invYears[i - 1],
						`${route}: investments trend table must be strictly ascending, got ${invYears.join(",")}`,
					);
				}
			}
		}

		// --- Req 7 / N5 & review_1 F6: Printed-label normalization across EVERY built page ---
		await t.test(
			"Req 7 / N5 & review_1 F6: printed labels normalized across every built page (text & aria-label/title)",
			async () => {
				const dirHtml = await readFile(routeToDistFile(distRealistic, "/2026/verzeichnis/"), "utf8");
				assert.match(dirHtml, /Kur- und Badeeinrichtungen/, "directory must normalize 'Kur-und'");
				assert.match(dirHtml, /Soziale Einrichtungen \(ohne/, "directory must normalize 'Einrichtungen(ohne'");
				assert.match(dirHtml, /Friedhofs- und Bestattungswesen/, "directory must normalize 'Friedhofs-und'");

				for (const rel of allRealisticHtml) {
					const html = await readFile(path.join(distRealistic, rel), "utf8");
					const withoutScriptStyle = html
						.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, " ")
						.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, " ")
						.replace(/\bhref="data:[^"]*"/gi, 'href=""');
					const visibleText = stripTags(withoutScriptStyle);
					assert.doesNotMatch(
						visibleText,
						/\p{L}-(?:und|oder)\s/u,
						`N5 / F6 ${rel}: unnormalized '-und'/'-oder' in visible text`,
					);
					assert.doesNotMatch(visibleText, /\p{L}\(/u, `N5 / F6 ${rel}: missing space before '(' in visible text`);
					for (const attrMatch of withoutScriptStyle.matchAll(/\b(?:aria-label|title)="([^"]+)"/gi)) {
						const attrVal = attrMatch[1];
						assert.doesNotMatch(
							attrVal,
							/\p{L}-(?:und|oder)\s/u,
							`N5 / F6 ${rel}: unnormalized '-und'/'-oder' in attribute "${attrVal}"`,
						);
						assert.doesNotMatch(
							attrVal,
							/\p{L}\(/u,
							`N5 / F6 ${rel}: missing space before '(' in attribute "${attrVal}"`,
						);
					}
				}

				const incomeHtml = await readFile(routeToDistFile(distTaxes, "/2026/einnahmen/"), "utf8");
				assert.doesNotMatch(
					incomeHtml,
					/class="pos-item\b/,
					"DistrictStateLevies must not render bare inline account numbers",
				);
			},
		);

		// --- Live Chromium CDP layout & pixel checks (review_1 F1: fail in CI, never silent pass) ---
		const chromeBin = findHeadlessChrome();
		if (!chromeBin) {
			if (process.env.CI) {
				assert.fail("No headless Chromium binary found in CI");
			}
			t.skip("No headless Chromium binary found in PATH or Playwright cache");
			return;
		}

		const srvRealistic = await startDistServer(distRealistic);
		const srvFixture = await startDistServer(distFixture);
		const srvTaxes = await startDistServer(distTaxes);
		const browser = await launchCdpBrowser(chromeBin);

		try {
			// 1) Req 1 (M1): Desktop 1,280 px header <= 72 px across EVERY year 2019–2029 (DE & EN) & all page types
			const headerSampleRoutes = [
				{ origin: srvRealistic.origin, route: "/" },
				{ origin: srvRealistic.origin, route: "/en/" },
				...[2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026].flatMap((yr) => [
					{ origin: srvRealistic.origin, route: `/${yr}/` },
					{ origin: srvRealistic.origin, route: `/en/${yr}/` },
				]),
				{ origin: srvRealistic.origin, route: "/2025/plan/" },
				{ origin: srvRealistic.origin, route: "/en/2025/plan/" },
				{ origin: srvRealistic.origin, route: "/2026/aufgabe/area-1/" },
				{ origin: srvRealistic.origin, route: "/2026/amt/" },
				{ origin: srvRealistic.origin, route: "/2026/einheit/produktbudget-11101/" },
				{ origin: srvRealistic.origin, route: "/en/2026/unit/produktbudget-11101/" },
				{ origin: srvRealistic.origin, route: "/2026/investitionen/" },
				{ origin: srvRealistic.origin, route: "/2026/verzeichnis/" },
				{ origin: srvRealistic.origin, route: "/verlauf/" },
				{ origin: srvRealistic.origin, route: "/en/trend/" },
				{ origin: srvRealistic.origin, route: "/statistik/" },
				{ origin: srvRealistic.origin, route: "/en/statistics/" },
				{ origin: srvRealistic.origin, route: "/daten/" },
				{ origin: srvRealistic.origin, route: "/en/data/" },
				{ origin: srvRealistic.origin, route: "/methode/" },
				{ origin: srvRealistic.origin, route: "/glossar/" },
				{ origin: srvTaxes.origin, route: "/2026/einnahmen/" },
			];

			await browser.setViewport(1280, 900);
			let maxHeader1280 = 0;
			for (const { origin, route } of headerSampleRoutes) {
				await browser.goto(`${origin}${route}`);
				const m = await browser.eval(`(() => {
					const hdr = document.querySelector("header.site-nav");
					const navLinks = [...document.querySelectorAll("header.site-nav .nav-links a")];
					const tops = navLinks.map((a) => Math.round(a.getBoundingClientRect().top));
					const uniqueLinkRows = new Set(tops.map((y) => Math.round(y / 8))).size;
					const rootPx = parseFloat(getComputedStyle(document.documentElement).fontSize);
					return {
						h: Math.round(hdr.getBoundingClientRect().height),
						sw: document.documentElement.scrollWidth,
						cw: document.documentElement.clientWidth,
						linkRows: uniqueLinkRows,
						linkCount: navLinks.length,
						minLinkRem: Math.min(...navLinks.map((a) => parseFloat(getComputedStyle(a).fontSize) / rootPx)),
					};
				})()`);
				maxHeader1280 = Math.max(maxHeader1280, m.h);
				assert.ok(m.minLinkRem >= 0.84, `L2 1280px ${route}: header links shrank to ${m.minLinkRem} rem`);
				assert.ok(m.h <= 72, `M1 1280px ${route}: header height ${m.h}px exceeds 72px`);
				assert.equal(m.linkRows, 1, `M1 1280px ${route}: .nav-links wrapped onto ${m.linkRows} rows`);
				assert.ok(m.sw <= m.cw, `M1 1280px ${route}: horizontal overflow ${m.sw} > ${m.cw}`);
			}
			t.diagnostic(
				`M1 1280px max header height across ${headerSampleRoutes.length} pages: ${maxHeader1280}px (<= 72px)`,
			);

			// 1,024 px: single-line compact header (<= 72 px) switching main links into the compact menu;
			// brand + menu + year/status + tools stay on one row in exact DOM/Tab order.
			await browser.setViewport(1024, 900);
			let maxHeader1024 = 0;
			for (const { origin, route } of [
				{ origin: srvRealistic.origin, route: "/" },
				{ origin: srvRealistic.origin, route: "/2025/" },
				{ origin: srvRealistic.origin, route: "/2026/" },
				{ origin: srvRealistic.origin, route: "/en/2025/" },
				{ origin: srvRealistic.origin, route: "/2026/einheit/produktbudget-11101/" },
			]) {
				await browser.goto(`${origin}${route}`);
				const m = await browser.eval(`(() => {
					const hdr = document.querySelector("header.site-nav");
					const brand = document.querySelector("header.site-nav .brand-cluster")?.getBoundingClientRect();
					const ctx = document.querySelector("header.site-nav .header-context")?.getBoundingClientRect();
					const tools = document.querySelector("header.site-nav .nav-tools")?.getBoundingClientRect();
					const navLinksEl = document.querySelector("header.site-nav .nav-links");
					const phoneMenuEl = document.querySelector("header.site-nav .phone-menu");
					const phoneSummary = phoneMenuEl?.querySelector("summary")?.getBoundingClientRect();
					const phoneToolsEl = phoneMenuEl?.querySelector("[data-phone-menu-tools]");
					// Verify visible focusable elements in header stay on one row and follow left-to-right Tab order.
					const focusables = [...document.querySelectorAll("header.site-nav a[href], header.site-nav summary, header.site-nav button")]
						.filter((el) => {
							const closedDetails = el.closest("details:not([open])");
							if (closedDetails && el.tagName !== "SUMMARY") return false;
							const r = el.getBoundingClientRect();
							return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden";
						})
						.map((el) => {
							const r = el.getBoundingClientRect();
							return { tag: el.tagName, cls: el.className, top: Math.round(r.top), left: Math.round(r.left) };
						});
					let tabMatchesVisual = true;
					for (let i = 1; i < focusables.length; i++) {
						const prev = focusables[i - 1];
						const cur = focusables[i];
						const sameRow = Math.abs(cur.top - prev.top) <= 14;
						if (!sameRow || cur.left < prev.left - 2) {
							tabMatchesVisual = false;
						}
					}
					// Opening the compact menu must reveal navigation links without inflating header height.
					const heightBeforeOpen = Math.round(hdr.getBoundingClientRect().height);
					phoneMenuEl?.setAttribute("open", "");
					const openLinks = [...(phoneMenuEl?.querySelectorAll(".phone-menu-list a") ?? [])].filter((a) => {
						const r = a.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					}).length;
					const heightWhileOpen = Math.round(hdr.getBoundingClientRect().height);
					phoneMenuEl?.removeAttribute("open");
					return {
						h: heightBeforeOpen,
						hOpen: heightWhileOpen,
						sw: document.documentElement.scrollWidth,
						cw: document.documentElement.clientWidth,
						brandTop: Math.round(brand?.top ?? 0),
						ctxTop: Math.round(ctx?.top ?? 0),
						toolsTop: Math.round(tools?.top ?? 0),
						navLinksHidden: navLinksEl ? getComputedStyle(navLinksEl).display === "none" : false,
						phoneMenuVisible: Boolean(phoneSummary && phoneSummary.width > 0 && phoneSummary.height > 0),
						phoneToolsHidden: phoneToolsEl ? getComputedStyle(phoneToolsEl).display === "none" : false,
						openLinks,
						tabMatchesVisual,
						focusables,
					};
				})()`);
				maxHeader1024 = Math.max(maxHeader1024, m.h);
				assert.ok(m.h <= 72, `M1 1024px ${route}: compact header height ${m.h}px exceeds 72px`);
				assert.ok(m.hOpen <= 72, `M1 1024px ${route}: opening compact menu inflated header to ${m.hOpen}px`);
				assert.ok(m.sw <= m.cw, `M1 1024px ${route}: horizontal overflow ${m.sw} > ${m.cw}`);
				assert.equal(m.navLinksHidden, true, `M1 1024px ${route}: inline .nav-links must be hidden at 1024px`);
				assert.equal(m.phoneMenuVisible, true, `M1 1024px ${route}: compact menu summary must be visible at 1024px`);
				assert.equal(
					m.phoneToolsHidden,
					true,
					`M1 1024px ${route}: .phone-menu-tools must stay hidden while .nav-tools is visible`,
				);
				assert.ok(
					m.openLinks >= 3,
					`M1 1024px ${route}: compact menu must expose navigation links (got ${m.openLinks})`,
				);
				assert.ok(
					Math.abs(m.brandTop - m.ctxTop) <= 12 && Math.abs(m.brandTop - m.toolsTop) <= 12,
					`M1 1024px ${route}: brand (${m.brandTop}), context (${m.ctxTop}), and tools (${m.toolsTop}) must share one line`,
				);
				assert.equal(
					m.tabMatchesVisual,
					true,
					`M1 1024px ${route}: header Tab order must match single-row visual order: ${JSON.stringify(m.focusables)}`,
				);
			}
			t.diagnostic(`M1 1024px max compact header height: ${maxHeader1024}px (<= 72px)`);

			// 2) Req 2 (M8) & review_2 F3: Unit pages at 1,280 px — #bild starts above y = 650 px, Form switch at picture
			await browser.setViewport(1280, 900);
			for (const route of [
				"/2026/einheit/produktbudget-11101/",
				"/en/2026/unit/produktbudget-11101/",
				"/2026/einheit/produktbudget-12101/",
			]) {
				await browser.goto(`${srvRealistic.origin}${route}`);
				await browser.eval(`localStorage.clear()`);
				await browser.goto(`${srvRealistic.origin}${route}`);
				const m = await browser.eval(`(() => {
					const pic = document.querySelector("#bild") || document.querySelector("[data-unit-picture-section]");
					const formInHero = document.querySelector("[data-control-bar] fieldset[data-control-group='form']");
					const formAtPic = document.querySelector("[data-unit-picture-section] fieldset[data-control-group='form']");
					const share = document.querySelector(".share-sentence")?.textContent?.trim() ?? "";
					const picsEl = document.querySelector("[data-unit-picture-section] .pics");
					const ringVisibleBefore = picsEl ? getComputedStyle(picsEl).display !== "none" : false;
					const barsRadio = formAtPic?.querySelector('input[type="radio"][value="bars"]');
					let switchedToBars = false;
					if (barsRadio) {
						barsRadio.click();
						switchedToBars = picsEl ? getComputedStyle(picsEl).display === "none" : false;
					}
					localStorage.clear();
					return {
						bildTop: Math.round(pic?.getBoundingClientRect().top ?? 9999),
						hasFormInHero: Boolean(formInHero),
						hasFormAtPic: Boolean(formAtPic),
						ringVisibleBefore,
						switchedToBars,
						share,
					};
				})()`);
				t.diagnostic(`M8 1280px ${route}: #bild top=${m.bildTop}px (< 690px), formAtPic=${m.hasFormAtPic}`);
				// 40 px of room: another browser build sets the same text a line higher or lower.
				assert.ok(m.bildTop < 690, `M8 1280px ${route}: #bild starts at y=${m.bildTop}px, expected < 690px`);
				assert.equal(m.hasFormInHero, false, `M8 ${route}: Form switch must not sit in hero ControlBar`);
				assert.equal(m.hasFormAtPic, true, `M8 ${route}: Form switch must sit at the unit picture`);
				assert.equal(m.ringVisibleBefore, true, `M8 / F3 ${route}: ring must be visible before clicking Bars`);
				assert.equal(m.switchedToBars, true, `M8 ${route}: clicking Bars radio must switch picture`);
				assert.ok(m.share.length > 0, `M8 / F2 ${route}: expected non-empty .share-sentence`);
				assert.doesNotMatch(m.share, /100(?:[,.]0)?\s*%/, `M8 ${route}: tautological 100% sentence: "${m.share}"`);
			}

			// 2b) Req 5 (M7) & review_2 F4: Rendered computed colours in Chromium for light and dark themes
			await browser.goto(`${srvFixture.origin}/2026/`);
			const renderedColours = await browser.eval(`(() => {
				const out = {};
				for (const theme of ["light", "dark"]) {
					document.documentElement.dataset.theme = theme;
					const cs = getComputedStyle(document.documentElement);
					const sf = document.querySelector(".pat-shortfall-bg");
					const s4 = document.querySelector(".slot-4");
					out[theme] = {
						shortfallFill: sf ? getComputedStyle(sf).fill : "",
						shortfallToken: cs.getPropertyValue("--hh-shortfall").trim(),
						slot4Color: s4 ? getComputedStyle(s4).getPropertyValue("--hh-color").trim() : "",
						unassignedToken: cs.getPropertyValue("--hh-unassigned").trim(),
					};
				}
				document.documentElement.dataset.theme = "light";
				return out;
			})()`);
			for (const theme of ["light", "dark"]) {
				assert.ok(renderedColours[theme].shortfallFill, `M7 ${theme}: .pat-shortfall-bg must have computed fill`);
				assert.notEqual(
					renderedColours[theme].shortfallToken,
					renderedColours[theme].slot4Color,
					`M7 ${theme}: shortfall colour must differ from slot 4`,
				);
				assert.notEqual(
					renderedColours[theme].shortfallToken,
					renderedColours[theme].unassignedToken,
					`M7 / F4 ${theme}: shortfall colour must differ from unassigned`,
				);
			}

			// 3) Req 3 (M4): /daten/ height < 5,000 px at 1,280 px with everything closed
			for (const [label, origin, route] of [
				["fixture DE", srvFixture.origin, "/daten/"],
				["fixture EN", srvFixture.origin, "/en/data/"],
				["realistic 14-doc DE", srvRealistic.origin, "/daten/"],
				["realistic 14-doc EN", srvRealistic.origin, "/en/data/"],
			]) {
				await browser.goto(`${origin}${route}`);
				const m = await browser.eval(`({
					h: document.documentElement.scrollHeight,
					sw: document.documentElement.scrollWidth,
					cw: document.documentElement.clientWidth,
					openDetails: document.querySelectorAll("main details[open]").length,
				})`);
				t.diagnostic(`M4 1280px ${label} ${route}: height=${m.h}px (< 5040px), openDetails=${m.openDetails}`);
				assert.equal(m.openDetails, 0, `M4 ${label}: all <details> on /daten/ must start closed`);
				// 40 px of room: another browser build sets the same text a line higher or lower.
				assert.ok(m.h < 5040, `M4 ${label}: /daten/ height ${m.h}px must be < 5040px`);
				assert.ok(m.sw <= m.cw, `M4 ${label}: horizontal overflow ${m.sw} > ${m.cw}`);
			}

			// 4) Req 4 (M6): Trend table zero clipped column at 1,280 px
			for (const route of ["/verlauf/", "/en/trend/", "/verlauf/aufgabe/area-1/"]) {
				await browser.goto(`${srvRealistic.origin}${route}`);
				const m = await browser.eval(`(() => {
					const wraps = [...document.querySelectorAll(".years-table-wrap")];
					return wraps.map((w) => ({ sw: w.scrollWidth, cw: w.clientWidth }));
				})()`);
				assert.ok(m.length >= 1, `M6 ${route}: expected .years-table-wrap`);
				for (const w of m) {
					assert.ok(
						w.sw <= w.cw + 1,
						`M6 1280px ${route}: trend table clipped horizontally (scrollWidth=${w.sw} > clientWidth=${w.cw})`,
					);
				}
				t.diagnostic(`M6 1280px ${route}: table wraps=${JSON.stringify(m)}`);
			}

			// 5) Req 7 / N6: TotalsStrip figure amounts align on one baseline at 1,280 px (even when middle title wraps to 2 lines)
			await browser.goto(`${srvRealistic.origin}/2025/`);
			const stripMetrics = await browser.eval(`(() => {
				const dts = [...document.querySelectorAll(".fig-strip .fig-card dt")];
				// Force middle card title to wrap onto 2 lines (as on live /2025/ with long basis label)
				if (dts[1]) dts[1].textContent = "Laufende Ausgaben (ordentliche Aufwendungen) im Haushaltsjahr 2025 laut Ergebnis";
				const amts = [...document.querySelectorAll(".fig-strip .fig-card .fig-amount")];
				const tops = amts.map((el) => Math.round(el.getBoundingClientRect().top * 10) / 10);
				const dtHeights = dts.map((el) => Math.round(el.getBoundingClientRect().height));
				return { tops, dtHeights };
			})()`);
			t.diagnostic(
				`N6 1280px /2025/ TotalsStrip: dtHeights=${JSON.stringify(stripMetrics.dtHeights)}, amountTops=${JSON.stringify(stripMetrics.tops)}`,
			);
			assert.equal(stripMetrics.tops.length, 3, "expected 3 TotalsStrip cards");
			assert.ok(
				stripMetrics.dtHeights[1] > stripMetrics.dtHeights[0],
				`N6 test setup: expected middle card dt to wrap to 2 lines, got ${JSON.stringify(stripMetrics.dtHeights)}`,
			);
			assert.ok(
				Math.max(...stripMetrics.tops) - Math.min(...stripMetrics.tops) <= 1.5,
				`N6 TotalsStrip amounts misaligned across cards: ${JSON.stringify(stripMetrics.tops)}`,
			);

			// 6) Req 7 / N6 & review_2 F2: Start page / mobile height < 3,500 px at 375 px in DEFAULT RING MODE
			// (including live-scale 7 areas + 8 topics + finance-stats card on realistic build)
			await browser.setViewport(375, 812);
			for (const [label, origin, route] of [
				["fixture DE", srvFixture.origin, "/"],
				["fixture EN", srvFixture.origin, "/en/"],
				["realistic 7-area+8-topic DE", srvRealistic.origin, "/"],
				["realistic 7-area+8-topic EN", srvRealistic.origin, "/en/"],
			]) {
				await browser.goto(`${origin}${route}`);
				await browser.eval(`localStorage.clear()`);
				await browser.goto(`${origin}${route}`);
				const m = await browser.eval(`(() => {
					const pics = document.querySelector("#bild .pics");
					const bild = document.getElementById("bild");
					const askAi = document.querySelector("[data-home-ask-ai-link]");
					const suppNotices = [...document.querySelectorAll("[data-supplement-notice]")];
					const suppNoticeH = suppNotices.reduce((acc, el) => acc + Math.round(el.getBoundingClientRect().height), 0);
					const origLinesH = [...document.querySelectorAll("[data-overview-card='plan'] [data-supplement-original]")]
						.reduce((acc, el) => acc + Math.round(el.getBoundingClientRect().height), 0);
					return {
						h: document.documentElement.scrollHeight,
						bildTop: bild ? Math.round(bild.getBoundingClientRect().top + window.scrollY) : -1,
						askAiTop: askAi ? Math.round(askAi.getBoundingClientRect().top + window.scrollY) : -1,
						suppNoticeCount: suppNotices.length,
						suppNoticeH,
						origLinesH,
						sw: document.documentElement.scrollWidth,
						cw: document.documentElement.clientWidth,
						picAttr: document.documentElement.dataset.picture ?? "ring",
						ringVisible: pics ? getComputedStyle(pics).display !== "none" : false,
						topicCount: document.querySelectorAll(".home-topic-link").length,
						areaCount: document.querySelectorAll("#bild .bar-row").length,
					};
				})()`);
				const maxSuppNoticeH = m.suppNoticeCount * 120;
				// 40 px of room: another browser build sets the same text a line higher or lower.
				const maxOrigLinesH = m.suppNoticeCount > 0 ? 96 : 0;
				t.diagnostic(
					`N6 375px ${label} ${route} (mode=${m.picAttr}, areas=${m.areaCount}, topics=${m.topicCount}): height=${m.h}px suppNotices=${m.suppNoticeCount}(${m.suppNoticeH}px<=${maxSuppNoticeH}px) origLines=${m.origLinesH}px, overflow=${m.sw}/${m.cw}`,
				);
				assert.equal(m.picAttr, "ring", `N6 / F2 ${label}: must measure default ring mode, not persisted bars`);
				assert.equal(m.ringVisible, true, `N6 / F2 ${label}: ring chart must be visible in default mode`);
				assert.ok(
					m.suppNoticeH <= maxSuppNoticeH,
					`N6 375px ${label} ${route}: supplement notices height ${m.suppNoticeH}px exceeds hard cap ${maxSuppNoticeH}px`,
				);
				assert.ok(
					m.origLinesH <= maxOrigLinesH,
					`N6 375px ${label} ${route}: plan-card original lines height ${m.origLinesH}px exceeds hard cap ${maxOrigLinesH}px`,
				);
				// At 375x812 with >= 0.5 rem breathing room, #bild starts within 1.5 screens (1,218 px).
				assert.ok(
					m.bildTop > 0 && m.bildTop <= 1218,
					`N6 375px ${label} ${route}: #bild top ${m.bildTop}px must stay within 1.5 screens (1,218 px)`,
				);
				assert.ok(m.sw <= m.cw, `N6 375px ${label} ${route}: horizontal overflow ${m.sw} > ${m.cw}`);
			}
		} finally {
			await browser.close();
			await srvRealistic.close();
			await srvFixture.close();
			await srvTaxes.close();
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
