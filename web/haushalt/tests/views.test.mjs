// Comprehensive built-site verification tests covering every built HTML page
// and CSV file in dist/ across both languages: route completeness, internal
// link & anchor integrity, way-down ring/list/sum/share/trail invariants,
// 3-way CSS picture switch, unit charts/tables/CSVs, official link notices,
// zero external asset requests, accessibility, and cross-language separation.

import assert from "node:assert/strict";
import { access, mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { defaultLocale, localeInfo, locales } from "../src/i18n/locales.ts";
import {
	directoryRoute,
	glossaryAnchor,
	glossaryTermIds,
	incomeRoute,
	investmentsRoute,
	lensRoute,
	routes,
	supplementRoute,
	tableCsvFileName,
	trendRoute,
	unitRoute,
	yearRoute,
} from "../src/i18n/routes.ts";
import {
	canonicalInvestmentsView,
	canonicalYearView,
	countIndividualSegments,
	getBranchNodes,
	getColumnExpenses,
	getColumnFigure,
	getNavigableYears,
	getTrail,
	hasBothYearViews,
	hasDistinctInvestmentsPlan,
	hasDistinctPlanRoot,
	hasDistinctPlanSubpages,
	hasPlanView,
	indexLensTree,
	MAX_INDIVIDUAL_SEGMENTS,
	resolveDepartmentUnitRedirectSlug,
	selectStartYear,
	sortChildrenByExpenses,
} from "../src/lib/budget.ts";
import { MAX_SHADED_SEGMENTS } from "../src/lib/colours.ts";
import { formatEuroPlain, formatPartShare } from "../src/lib/format.ts";
import { hasReportedIncomeKinds, selectIncomeView } from "../src/lib/income.ts";
import { basisStatusWord } from "../src/lib/plan-header.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
const siteOrigin = "https://haushalt.malenter.de";

async function loadFixtureJson(relPath) {
	return JSON.parse(await readFile(path.join(fixtureApiRoot, relPath), "utf8"));
}

async function collectAllFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectAllFiles(fullPath, baseDir)));
		} else if (entry.isFile()) {
			files.push(path.relative(baseDir, fullPath).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

function parseExactEuro(text, locale) {
	// Handles German "3.000.000 €" / "-500.000 €" and English "€3,000,000" / "-€500,000".
	const normalized = text.replace(/\u2212/g, "-").replace(/[^\d-]/g, "");
	const value = Number.parseInt(normalized, 10);
	assert.ok(!Number.isNaN(value), `Failed to parse exact euro amount "${text}" (${locale})`);
	return value;
}

/** Parse one RFC 4180 CSV line into cells. */
function parseCsvLine(line) {
	const cells = [];
	let current = "";
	let inQuotes = false;
	for (let i = 0; i < line.length; i++) {
		const ch = line[i];
		if (inQuotes) {
			if (ch === '"' && line[i + 1] === '"') {
				current += '"';
				i += 1;
			} else if (ch === '"') {
				inQuotes = false;
			} else {
				current += ch;
			}
		} else if (ch === '"') {
			inQuotes = true;
		} else if (ch === ",") {
			cells.push(current);
			current = "";
		} else {
			current += ch;
		}
	}
	cells.push(current);
	return cells;
}

function stripGermanTaggedElements(html) {
	return html.replace(/<([a-z0-9-]+)\b[^>]*\blang="de"[^>]*>[\s\S]*?<\/\1>/gi, "");
}

function decodeHtmlEntities(text) {
	return text.replaceAll("&#39;", "'").replaceAll("&apos;", "'").replaceAll("&quot;", '"').replaceAll("&amp;", "&");
}

function escapeRegExp(str) {
	return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function extractCataloguePhrases(obj) {
	const phrases = new Set();
	function walk(node) {
		if (typeof node === "string") {
			for (const chunk of node.split(/\{[^}]+\}/)) {
				const cleaned = chunk.replace(/^[\s–·:,()./-]+|[\s–·:,()./-]+$/g, "").trim();
				if (cleaned.includes(" ") && cleaned.length >= 8) {
					phrases.add(cleaned);
				}
			}
			return;
		}
		if (node && typeof node === "object") {
			for (const value of Object.values(node)) walk(value);
		}
	}
	walk(obj);
	return phrases;
}

// Words that legitimately appear verbatim in both catalogues at different keys
// (e.g. de.ui.yearStatusPlanned = "Plan" vs en.rolesShort.plan = "Plan",
// and de.corrections.docShortPlan = "Plan" vs en.corrections.docShortPlan = "plan").
const SHARED_BILINGUAL_LEAVES = new Set(["Plan", "plan"]);

function collectDifferingLeaves(deNode, enNode, out = { deOnly: new Set(), enOnly: new Set() }) {
	if (typeof deNode === "string" && typeof enNode === "string") {
		const deTrim = deNode.trim();
		const enTrim = enNode.trim();
		if (deTrim && enTrim && deTrim !== enTrim && !deTrim.includes("{") && !enTrim.includes("{")) {
			if (!SHARED_BILINGUAL_LEAVES.has(deTrim)) out.deOnly.add(deTrim);
			if (!SHARED_BILINGUAL_LEAVES.has(enTrim)) out.enOnly.add(enTrim);
		}
		return out;
	}
	if (deNode && enNode && typeof deNode === "object" && typeof enNode === "object") {
		for (const key of Object.keys(deNode)) {
			if (key in enNode) collectDifferingLeaves(deNode[key], enNode[key], out);
		}
	}
	return out;
}

test("built site covers every route, link, way-down invariant, unit table/CSV, source notice, and zero-external-request rule", async () => {
	// Build into an isolated outDir so parallel test files never race on dist/.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-views-"));
	try {
		buildSiteToOutDir(fixtureApiRoot, distDir);
		const routeToDistFile = (routePath) => {
			const trimmed = routePath.replace(/^\/+|\/+$/g, "");
			if (trimmed === "") return path.join(distDir, "index.html");
			if (trimmed.endsWith(".html")) return path.join(distDir, trimmed);
			return path.join(distDir, trimmed, "index.html");
		};

		const budgetList = await loadFixtureJson("v1/budget.json");
		const ars = budgetList.budgets[0].area.ars;
		const planYears = budgetList.budgets[0].plan_years;
		const budget = await loadFixtureJson(`v1/budget/${ars}.json`);
		const navigableYears = getNavigableYears(budget);
		const startYearEntry = selectStartYear(budget);
		const docs = await loadFixtureJson(`v1/budget/${ars}/documents.json`);

		const plansByYear = new Map();
		const lensIndicesByYear = new Map();
		for (const py of planYears) {
			const plan = await loadFixtureJson(`v1/budget/${ars}/plans/${py}.json`);
			const taskTree = await loadFixtureJson(`v1/budget/${ars}/plans/${py}/lenses/task.json`);
			const deptTree = await loadFixtureJson(`v1/budget/${ars}/plans/${py}/lenses/department.json`);
			plansByYear.set(py, plan);
			lensIndicesByYear.set(py, { task: indexLensTree(taskTree), department: indexLensTree(deptTree) });
		}

		// Build the list of (fiscalYear, view, source, isActual) views that get routes.
		// Duplicate /plan/ routes where default already shows the same plan become RedirectPages (H3).
		const activeViews = [];
		for (const fy of navigableYears) {
			activeViews.push({
				fiscalYear: fy.fiscal_year,
				fy,
				view: "default",
				source: fy.best,
				column: { fiscalYear: fy.fiscal_year, role: fy.best.role },
				isActual: fy.status === "actual",
				hasBoth: hasBothYearViews(fy),
				distinctRoot: true,
				distinctSubpages: true,
			});
			if (hasPlanView(fy) && fy.planned) {
				activeViews.push({
					fiscalYear: fy.fiscal_year,
					fy,
					view: "plan",
					source: fy.planned,
					column: { fiscalYear: fy.fiscal_year, role: fy.planned.role },
					isActual: false,
					hasBoth: hasBothYearViews(fy),
					distinctRoot: hasDistinctPlanRoot(fy),
					distinctSubpages: hasDistinctPlanSubpages(fy),
				});
			}
		}

		// 1. Enumerate every expected route in both languages across all navigable fiscal years, views, and trend nodes.
		const trendNodeIds = new Set();
		for (const py of planYears) {
			const taskIdx = lensIndicesByYear.get(py).task;
			for (const node of taskIdx.byId.values()) {
				if (node.kind === "root" || node.kind === "area" || node.kind === "group") {
					trendNodeIds.add(node.id);
				}
			}
		}
		const expectedHtmlRoutes = [
			{
				route: "/404.html",
				locale: "de",
				kind: "notFound",
				fiscalYear: null,
				view: "default",
				sourcePlanYear: null,
				column: null,
				isActual: false,
				hasBoth: false,
			},
		];
		const redirectRoutes = [
			{ route: "/verlauf/aufgabe/", target: "/verlauf/", locale: "de" },
			{ route: "/en/trend/task/", target: "/en/trend/", locale: "en" },
			{ route: "/entwicklung/", target: "/verlauf/", locale: "de" },
			{ route: "/en/development/", target: "/en/trend/", locale: "en" },
		];
		for (const locale of locales) {
			for (const key of Object.keys(routes)) {
				expectedHtmlRoutes.push({
					route: routes[key][locale],
					locale,
					kind: key,
					fiscalYear: key === "home" ? startYearEntry.fiscal_year : null,
					view: "default",
					sourcePlanYear: key === "home" ? startYearEntry.best.plan_year : null,
					column: key === "home" ? { fiscalYear: startYearEntry.fiscal_year, role: startYearEntry.best.role } : null,
					isActual: key === "home" ? startYearEntry.status === "actual" : false,
					hasBoth: false,
				});
			}
			for (const nodeId of trendNodeIds) {
				expectedHtmlRoutes.push({
					route: trendRoute(locale, nodeId === "root" ? undefined : nodeId),
					locale,
					kind: "trend",
					fiscalYear: null,
					view: "default",
					sourcePlanYear: null,
					column: null,
					isActual: false,
					hasBoth: false,
				});
			}
			for (const v of activeViews) {
				const plan = plansByYear.get(v.source.plan_year);
				const indices = lensIndicesByYear.get(v.source.plan_year);
				const taskSeg = locale === "de" ? "aufgabe" : "task";
				const redirectPrefix = `${locale === "de" ? "" : "/en"}/${v.fiscalYear}${v.view === "plan" ? "/plan" : ""}`;
				if (plan.lenses.includes("task")) {
					redirectRoutes.push({
						route: `${redirectPrefix}/${taskSeg}/`,
						target: yearRoute(locale, v.fiscalYear, v.distinctRoot ? v.view : "default"),
						locale,
					});
				}
				for (const lens of plan.lenses) {
					const idx = indices[lens];
					for (const node of getBranchNodes(idx)) {
						const isTaskRoot = lens === "task" && node.kind === "root";
						const route = lensRoute(locale, v.fiscalYear, lens, node.kind === "root" ? undefined : node.id, v.view);
						const redirectUnitSlug =
							lens === "department" && node.kind !== "root"
								? resolveDepartmentUnitRedirectSlug(node, idx, indices.task, v.column)
								: null;
						if (redirectUnitSlug !== null) {
							redirectRoutes.push({
								route,
								target: unitRoute(locale, v.fiscalYear, redirectUnitSlug, v.distinctSubpages ? v.view : "default"),
								locale,
							});
							continue;
						}
						if (isTaskRoot ? !v.distinctRoot : !v.distinctSubpages) {
							redirectRoutes.push({
								route,
								target: lensRoute(locale, v.fiscalYear, lens, node.kind === "root" ? undefined : node.id, "default"),
								locale,
							});
							continue;
						}
						expectedHtmlRoutes.push({
							route,
							locale,
							kind: "lens",
							fiscalYear: v.fiscalYear,
							view: v.view,
							sourcePlanYear: v.source.plan_year,
							column: v.column,
							isActual: v.isActual,
							hasBoth: v.hasBoth,
							lens,
							node,
						});
					}
				}
				if (
					plan.lenses.includes("task") &&
					hasReportedIncomeKinds(
						selectIncomeView(await loadFixtureJson(`v1/budget/${ars}/income/${v.fiscalYear}.json`), v.view),
					)
				) {
					const incRoute = incomeRoute(locale, v.fiscalYear, v.view);
					if (!v.distinctRoot) {
						redirectRoutes.push({
							route: incRoute,
							target: incomeRoute(locale, v.fiscalYear, "default"),
							locale,
						});
					} else {
						expectedHtmlRoutes.push({
							route: incRoute,
							locale,
							kind: "income",
							fiscalYear: v.fiscalYear,
							view: v.view,
							sourcePlanYear: v.source.plan_year,
							column: v.column,
							isActual: v.isActual,
							hasBoth: v.hasBoth,
						});
					}
				}
				{
					const invRoute = investmentsRoute(locale, v.fiscalYear, v.view);
					const invDistinct = v.view === "default" || hasDistinctInvestmentsPlan(v.fy);
					if (!invDistinct) {
						redirectRoutes.push({
							route: invRoute,
							target: investmentsRoute(locale, v.fiscalYear, "default"),
							locale,
						});
					} else {
						expectedHtmlRoutes.push({
							route: invRoute,
							locale,
							kind: "investments",
							fiscalYear: v.fiscalYear,
							view: v.view,
							sourcePlanYear: v.source.plan_year,
							column: v.column,
							isActual: v.isActual,
							hasBoth: v.hasBoth,
						});
					}
				}
				if (v.view === "default") {
					expectedHtmlRoutes.push({
						route: directoryRoute(locale, v.fiscalYear),
						locale,
						kind: "directory",
						fiscalYear: v.fiscalYear,
						view: "default",
						sourcePlanYear: v.source.plan_year,
						column: v.column,
						isActual: v.isActual,
						hasBoth: v.hasBoth,
					});
					const planForYear = budget.plans.find((p) => p.plan_year === v.fiscalYear);
					if ((planForYear?.supplements?.length ?? 0) > 0) {
						expectedHtmlRoutes.push({
							route: supplementRoute(locale, v.fiscalYear),
							locale,
							kind: "supplement",
							fiscalYear: v.fiscalYear,
							view: "default",
							sourcePlanYear: v.fiscalYear,
							column: v.column,
							isActual: false,
							hasBoth: v.hasBoth,
						});
					}
				}
				const unitSlugs = new Set([...indices.task.unitNodeBySlug.keys(), ...indices.department.unitNodeBySlug.keys()]);
				for (const slug of unitSlugs) {
					const route = unitRoute(locale, v.fiscalYear, slug, v.view);
					if (!v.distinctSubpages) {
						redirectRoutes.push({
							route,
							target: unitRoute(locale, v.fiscalYear, slug, "default"),
							locale,
						});
						continue;
					}
					expectedHtmlRoutes.push({
						route,
						locale,
						kind: "unit",
						fiscalYear: v.fiscalYear,
						view: v.view,
						sourcePlanYear: v.source.plan_year,
						column: v.column,
						isActual: v.isActual,
						hasBoth: v.hasBoth,
						slug,
					});
				}
			}
		}

		const allDistFiles = await collectAllFiles(distDir);
		const builtHtmlFiles = allDistFiles.filter((f) => f.endsWith(".html"));
		assert.equal(
			builtHtmlFiles.length,
			expectedHtmlRoutes.length + redirectRoutes.length,
			`Built HTML file count (${builtHtmlFiles.length}) must match expected routes (${expectedHtmlRoutes.length + redirectRoutes.length})`,
		);

		// Cache HTML contents for fragment/link verification.
		const htmlByFile = new Map();
		for (const entry of expectedHtmlRoutes) {
			const filePath = routeToDistFile(entry.route);
			await access(filePath);
			htmlByFile.set(filePath, await readFile(filePath, "utf8"));
		}
		for (const redir of redirectRoutes) {
			await access(routeToDistFile(redir.route));
		}

		// Pin literal expected routes independent of src/i18n/routes.ts (L3), so a
		// wrong localized path segment (e.g. /aufgabe/ on English pages) cannot slip through.
		const literalExpectedHtmlRoutes = [
			"/",
			"/2026/",
			"/2026/plan/",
			"/2025/",
			"/2025/plan/",
			"/2024/",
			"/2024/plan/",
			"/2023/",
			"/daten/",
			"/methode/",
			"/glossar/",
			"/2026/aufgabe/",
			"/2026/aufgabe/area-1/",
			"/2026/aufgabe/group-2-1/",
			"/2026/aufgabe/unit-produktbudget-11201/",
			"/2026/amt/",
			"/2026/amt/unit-produktbudget-11201/",
			"/2026/einheit/produktbudget-11101/",
			"/2026/plan/aufgabe/",
			"/2026/plan/amt/",
			"/2025/aufgabe/",
			"/2025/aufgabe/area-1/",
			"/2025/einheit/produktbudget-21199/",
			"/2025/plan/aufgabe/",
			"/2025/plan/amt/",
			"/2024/aufgabe/",
			"/2024/aufgabe/unassigned/",
			"/2024/einheit/produktbudget-11203/",
			"/2024/plan/aufgabe/",
			"/2024/plan/aufgabe/area-1/",
			"/2024/plan/einheit/produktbudget-21199/",
			"/2023/aufgabe/",
			"/2023/einheit/produktbudget-21199/",
			"/en/",
			"/en/2026/",
			"/en/2026/plan/",
			"/en/2025/",
			"/en/2025/plan/",
			"/en/2024/",
			"/en/2024/plan/",
			"/en/2023/",
			"/en/data/",
			"/en/method/",
			"/en/glossary/",
			"/en/2026/task/",
			"/en/2026/task/area-1/",
			"/en/2026/task/group-2-1/",
			"/en/2026/task/unit-produktbudget-11201/",
			"/en/2026/department/",
			"/en/2026/department/unit-produktbudget-11201/",
			"/en/2026/unit/produktbudget-11101/",
			"/en/2026/plan/task/",
			"/en/2025/task/",
			"/en/2025/plan/task/",
			"/en/2025/unit/produktbudget-21199/",
			"/en/2024/task/",
			"/en/2024/plan/task/",
			"/en/2024/plan/unit/produktbudget-21199/",
			"/en/2023/task/",
			"/verlauf/",
			"/verlauf/aufgabe/area-1/",
			"/verlauf/aufgabe/group-1-1/",
			"/en/trend/",
			"/en/trend/task/area-1/",
			"/en/trend/task/group-1-1/",
		];
		for (const literalRoute of literalExpectedHtmlRoutes) {
			await access(routeToDistFile(literalRoute));
		}
		// A table's CSV travels inside its page: the build writes no CSV file.
		const csvFiles = (await readdir(distDir, { recursive: true })).filter((name) => name.endsWith(".csv"));
		assert.deepEqual(csvFiles, [], "the build must write no CSV file");

		// Prepare cross-language checks across ALL built pages.
		const dePhrases = extractCataloguePhrases(de);
		const enPhrases = extractCataloguePhrases(en);
		const deOnlyPhrases = [...dePhrases].filter((p) => !enPhrases.has(p));
		const enOnlyPhrases = [...enPhrases].filter((p) => !dePhrases.has(p));
		const leaves = collectDifferingLeaves(de, en);
		// Pre-filter only when every character in `value` has a 1-to-1 bijection
		// between `toLowerCase()` and JS non-Unicode `/i` case folding (verified
		// across all 65,536 BMP code points); any other string runs the regexes directly.
		const SAFE_LOWER_PREFILTER = /^[\t\n\r -~äöüÄÖÜß€–—„“‚‘’…·§°²³\u00a0\u202f]*$/;
		const deLeafChecks = [...leaves.deOnly].map((value) => ({
			value,
			valueLower: SAFE_LOWER_PREFILTER.test(value) ? value.toLowerCase() : null,
			textRe: new RegExp(`<(?!title\\b)[a-z0-9-]+(?![^>]*\\blang="de")[^>]*>\\s*${escapeRegExp(value)}\\s*</`, "i"),
			ariaRe: new RegExp(`\\baria-label="${escapeRegExp(value)}"`),
		}));
		const enLeafChecks = [...leaves.enOnly].map((value) => ({
			value,
			valueLower: SAFE_LOWER_PREFILTER.test(value) ? value.toLowerCase() : null,
			textRe: new RegExp(`<[a-z0-9-]+[^>]*>\\s*${escapeRegExp(value)}\\s*</`, "i"),
			ariaRe: new RegExp(`\\baria-label="${escapeRegExp(value)}"`),
		}));

		const officialUrls = new Set(docs.documents.map((d) => d.official_url));
		const datasetFileNames = ["amounts.csv", "units.csv", "documents.csv", "manifest.json", "LICENSE.txt"];
		const deployedDatasetUrls = new Set([
			...datasetFileNames.map((name) => `/daten/${budgetList.release.label}/${name}`),
			"/daten/aktuell/LICENSE.txt",
		]);

		// 2. Global invariants across ALL built HTML pages.
		for (const entry of expectedHtmlRoutes) {
			const filePath = routeToDistFile(entry.route);
			const html = htmlByFile.get(filePath);
			const label = `${entry.locale}:${entry.route}`;
			const t = entry.locale === "de" ? de : en;

			// Right html lang & exactly one h1.
			assert.match(
				html,
				new RegExp(`<html\\b[^>]*\\blang="${localeInfo[entry.locale].htmlLang}"`),
				`${label}: html lang`,
			);
			const h1s = [...html.matchAll(/<h1\b[^>]*>[\s\S]*?<\/h1>/gi)];
			assert.equal(h1s.length, 1, `${label}: exactly one h1`);

			// hreflang alternates exist and resolve to built files (404.html is a single root error page).
			if (entry.kind !== "notFound") {
				const hreflangs = new Map();
				for (const m of html.matchAll(
					/<link\b[^>]*rel="alternate"[^>]*hreflang="([^"]+)"[^>]*href="([^"]+)"[^>]*>/gi,
				)) {
					hreflangs.set(m[1], m[2]);
				}
				assert.ok(hreflangs.has("de") && hreflangs.has("en") && hreflangs.has("x-default"), `${label}: hreflangs`);
				assert.equal(hreflangs.get("x-default"), hreflangs.get(defaultLocale), `${label}: x-default -> de`);
				for (const href of hreflangs.values()) {
					const url = new URL(href);
					assert.equal(url.origin, siteOrigin);
					await access(routeToDistFile(url.pathname));
				}
			}

			// No external .js, no astro-island, only ThemeScript inline (plus BudgetFlowScript on year-root pages with flow SVG).
			assert.doesNotMatch(html, /<astro-island\b/i, `${label}: no astro-island`);
			assert.doesNotMatch(html, /\b(?:src|href)\s*=\s*["'][^"']+\.m?js(?:[?#][^"']*)?["']/i, `${label}: no .js files`);
			const allScripts = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)];
			const jsonLdScripts = allScripts.filter((s) => /\btype\s*=\s*["']application\/ld\+json["']/i.test(s[1]));
			const scripts = allScripts.filter((s) => !/\btype\s*=\s*["']application\/ld\+json["']/i.test(s[1]));
			const hasFlowPicture = html.includes('data-flow-svg="desktop"');
			const hasDirectorySearch = html.includes("data-directory-search");
			const hasCopyPrompt = html.includes("data-ask-ai-root");
			const expectedScripts = 1 + (hasFlowPicture ? 1 : 0) + (hasDirectorySearch ? 1 : 0) + (hasCopyPrompt ? 1 : 0);
			assert.equal(
				scripts.length,
				expectedScripts,
				`${label}: executable inline script count (expected ${expectedScripts})`,
			);
			for (const s of allScripts) {
				assert.doesNotMatch(s[1], /\bsrc\s*=/i, `${label}: script must be inline`);
			}
			for (const s of jsonLdScripts) {
				assert.doesNotThrow(() => JSON.parse(s[2]), `${label}: JSON-LD script must be valid JSON`);
			}
			assert.match(scripts[0][2], /theme-toggle/, `${label}: first executable inline script is ThemeScript`);
			if (hasFlowPicture) {
				assert.match(scripts[1][2], /data-flow-wrap/, `${label}: second executable inline script is BudgetFlowScript`);
			}
			if (hasDirectorySearch) {
				assert.match(
					scripts[1][2],
					/data-directory-search/,
					`${label}: second executable inline script is DirectorySearchScript`,
				);
			}
			if (hasCopyPrompt) {
				assert.match(
					scripts[1][2],
					/data-ask-ai-root/,
					`${label}: second executable inline script is CopyPromptScript`,
				);
			}

			// No request leaves the site (no absolute URL in src, stylesheet/preload/icon href).
			assert.doesNotMatch(html, /\bsrc\s*=\s*["'](?:https?:)?\/\//i, `${label}: no external src`);
			for (const linkTag of html.matchAll(/<link\b([^>]*)>/gi)) {
				const attrs = linkTag[1];
				if (/\brel\s*=\s*["'](?:stylesheet|preload|icon|modulepreload)["']/i.test(attrs)) {
					assert.doesNotMatch(attrs, /\bhref\s*=\s*["'](?:https?:)?\/\//i, `${label}: no external asset link`);
				}
			}

			// No embedded document or local PDF link.
			assert.doesNotMatch(html, /<(?:iframe|embed|object)\b/i, `${label}: no embedded documents`);
			assert.doesNotMatch(html, /\bhref\s*=\s*["']\/[^"']*\.pdf(?:[?#][^"']*)?["']/i, `${label}: no local PDF link`);

			// Requirement 1: year, planned status word, and single year switch in <header>
			// on every plan page; absent on non-plan pages (data, method, glossary); never in <main>.
			const headerMatch = html.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i);
			assert.ok(headerMatch, `${label}: missing <header>`);
			const headerHtml = headerMatch[1];
			const mainBlockMatch = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i);
			assert.ok(mainBlockMatch, `${label}: missing <main>`);
			assert.doesNotMatch(
				mainBlockMatch[1],
				/class="plan-years\b/,
				`${label}: year switch must live in the header, not in <main>`,
			);

			if (entry.fiscalYear !== null && entry.kind !== "home") {
				assert.match(headerHtml, /data-header-context\b/, `${label}: year page header must render year context`);
				const expectedBasis = basisStatusWord(entry.isActual ? "actual-provisional" : "plan", entry.locale);
				assert.match(
					headerHtml,
					new RegExp(`<span\\b[^>]*data-header-basis[^>]*>\\s*${escapeRegExp(expectedBasis)}\\s*<\\/span>`),
					`${label}: header must show basis word "${expectedBasis}"`,
				);
				const yearSwitches = [...headerHtml.matchAll(/<nav\b[^>]*class="plan-years[^"]*"[^>]*>([\s\S]*?)<\/nav>/gi)];
				assert.equal(yearSwitches.length, 1, `${label}: header must contain exactly one year nav`);
				const yearDetailsMatch = yearSwitches[0][1].match(/<details\b[^>]*>([\s\S]*?)<\/details>/i);
				assert.ok(yearDetailsMatch, `${label}: year nav must contain a <details>`);
				const yearDetailsHtml = yearDetailsMatch[1];
				const currentMarks = [...yearDetailsHtml.matchAll(/\baria-current="[^"]+"/gi)];
				assert.equal(currentMarks.length, 1, `${label}: year list must have exactly one aria-current`);

				const yearLinks = [...yearDetailsHtml.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)].map((m) => {
					const numMatch = m[2].match(/<span\b[^>]*class="year-num[^"]*"[^>]*>\s*(\d{4})\s*<\/span>/i);
					assert.ok(numMatch, `${label}: year list link missing .year-num`);
					return { attrs: m[1], year: Number.parseInt(numMatch[1], 10) };
				});
				assert.deepEqual(
					yearLinks.map((m) => m.year),
					navigableYears.map((y) => y.fiscal_year),
					`${label}: year list must list every navigable fiscal year newest first`,
				);
				for (const { attrs, year: targetYear } of yearLinks) {
					const hrefMatch = attrs.match(/\bhref="([^"]+)"/);
					assert.ok(hrefMatch, `${label}: year list link for ${targetYear} missing href`);
					const targetHref = hrefMatch[1];
					await access(routeToDistFile(targetHref));

					if (targetYear === entry.fiscalYear) {
						assert.match(
							attrs,
							/\baria-current="true"/,
							`${label}: current year ${targetYear} must carry aria-current`,
						);
					} else {
						assert.doesNotMatch(
							attrs,
							/\baria-current=/,
							`${label}: other year ${targetYear} must not carry aria-current`,
						);
					}

					const targetFy = navigableYears.find((y) => y.fiscal_year === targetYear);
					// Independent hh-web-yearnav Req 2 & 4 oracle:
					// /plan/ is linked ONLY when staying in /plan/ from a /plan/ page of a year with both views;
					// otherwise target.best. Unit pages try primary view, then target.planned, then nearest task ancestor.
					const stayInPlanView = entry.view === "plan" && entry.hasBoth;
					const wantedView = stayInPlanView && targetFy.status === "actual" && targetFy.planned ? "plan" : "default";
					const targetRootView = canonicalYearView(targetFy, wantedView, "root");
					const targetSubpageView = canonicalYearView(targetFy, wantedView, "subpage");
					const targetSource = wantedView === "plan" ? targetFy.planned : targetFy.best;
					const resolveIndependentTaskAncestor = (trail, targetTaskIndex) => {
						for (let i = trail.length - 2; i >= 1; i--) {
							const anc = trail[i];
							const match = targetTaskIndex.byId.get(anc.id);
							if (!match || match.kind === "root") continue;
							if ((targetTaskIndex.childrenByParent.get(match.id)?.length ?? 0) > 0) {
								return lensRoute(entry.locale, targetYear, "task", match.id, targetSubpageView);
							}
							if (match.kind === "unit" && match.unit) {
								return unitRoute(entry.locale, targetYear, match.unit.slug, targetSubpageView);
							}
						}
						return yearRoute(entry.locale, targetYear, targetRootView);
					};
					let expectedHref;
					let expectedFallback = false;
					if (entry.kind === "yearHome") {
						expectedHref =
							targetYear === entry.fiscalYear ? entry.route : yearRoute(entry.locale, targetYear, targetRootView);
					} else if (entry.kind === "lens") {
						if (targetYear === entry.fiscalYear) {
							expectedHref = entry.route;
						} else {
							const targetPlan = plansByYear.get(targetSource.plan_year);
							const otherIndices = lensIndicesByYear.get(targetSource.plan_year);
							const otherLensTree = targetPlan.lenses.includes(entry.lens) ? otherIndices[entry.lens] : null;
							const existsAsBranch = Boolean(
								otherLensTree?.byId.has(entry.node.id) &&
									(entry.node.kind === "root" || (otherLensTree.childrenByParent.get(entry.node.id)?.length ?? 0) > 0),
							);
							const existsAsUnit = Boolean(
								entry.node.kind === "unit" &&
									entry.node.unit &&
									(otherIndices.task.unitNodeBySlug.has(entry.node.unit.slug) ||
										otherIndices.department.unitNodeBySlug.has(entry.node.unit.slug)),
							);
							if (existsAsBranch) {
								const isTargetTaskRoot = entry.lens === "task" && entry.node.kind === "root";
								expectedHref = lensRoute(
									entry.locale,
									targetYear,
									entry.lens,
									entry.node.kind === "root" ? undefined : entry.node.id,
									isTargetTaskRoot ? targetRootView : targetSubpageView,
								);
							} else if (existsAsUnit) {
								expectedHref = unitRoute(entry.locale, targetYear, entry.node.unit.slug, targetSubpageView);
							} else {
								const curIndices = lensIndicesByYear.get(entry.sourcePlanYear);
								const curTaskTrail =
									entry.lens === "task"
										? getTrail(curIndices.task, entry.node.id)
										: entry.node.kind === "unit" &&
												entry.node.unit &&
												curIndices.task.unitNodeBySlug.has(entry.node.unit.slug)
											? getTrail(curIndices.task, curIndices.task.unitNodeBySlug.get(entry.node.unit.slug).id)
											: curIndices.task.byId.has(entry.node.id)
												? getTrail(curIndices.task, entry.node.id)
												: [];
								expectedHref = resolveIndependentTaskAncestor(curTaskTrail, otherIndices.task);
								expectedFallback = true;
							}
						}
					} else if (entry.kind === "unit") {
						if (targetYear === entry.fiscalYear) {
							expectedHref = entry.route;
						} else {
							const otherIndices = lensIndicesByYear.get(targetSource.plan_year);
							const hasUnit =
								otherIndices.task.unitNodeBySlug.has(entry.slug) ||
								otherIndices.department.unitNodeBySlug.has(entry.slug);
							if (hasUnit) {
								expectedHref = unitRoute(entry.locale, targetYear, entry.slug, targetSubpageView);
							} else if (wantedView === "default" && targetFy.planned && hasDistinctPlanSubpages(targetFy)) {
								const planIndices = lensIndicesByYear.get(targetFy.planned.plan_year);
								const hasUnitInPlan =
									planIndices.task.unitNodeBySlug.has(entry.slug) ||
									planIndices.department.unitNodeBySlug.has(entry.slug);
								if (hasUnitInPlan) {
									expectedHref = unitRoute(entry.locale, targetYear, entry.slug, "plan");
								} else {
									const curIndices = lensIndicesByYear.get(entry.sourcePlanYear);
									const curTaskUnit = curIndices.task.unitNodeBySlug.get(entry.slug);
									const curTaskTrail = curTaskUnit ? getTrail(curIndices.task, curTaskUnit.id) : [];
									expectedHref = resolveIndependentTaskAncestor(curTaskTrail, otherIndices.task);
									expectedFallback = true;
								}
							} else {
								const curIndices = lensIndicesByYear.get(entry.sourcePlanYear);
								const curTaskUnit = curIndices.task.unitNodeBySlug.get(entry.slug);
								const curTaskTrail = curTaskUnit ? getTrail(curIndices.task, curTaskUnit.id) : [];
								expectedHref = resolveIndependentTaskAncestor(curTaskTrail, otherIndices.task);
								expectedFallback = true;
							}
						}
					} else if (entry.kind === "income") {
						if (targetYear === entry.fiscalYear) {
							expectedHref = entry.route;
						} else {
							const otherIndices = lensIndicesByYear.get(targetSource.plan_year);
							const targetIncome = await loadFixtureJson(`v1/budget/${ars}/income/${targetYear}.json`);
							const hasTargetIncome =
								Boolean(otherIndices?.task) && hasReportedIncomeKinds(selectIncomeView(targetIncome, targetRootView));
							if (hasTargetIncome) {
								expectedHref = incomeRoute(entry.locale, targetYear, targetRootView);
							} else {
								expectedHref = yearRoute(entry.locale, targetYear, targetRootView);
								expectedFallback = true;
							}
						}
					} else if (entry.kind === "investments") {
						expectedHref =
							targetYear === entry.fiscalYear
								? entry.route
								: investmentsRoute(entry.locale, targetYear, canonicalInvestmentsView(targetFy, wantedView));
					} else if (entry.kind === "directory") {
						expectedHref = directoryRoute(entry.locale, targetYear);
					} else if (entry.kind === "supplement") {
						const targetPlan = budget.plans.find((p) => p.plan_year === targetYear);
						if (targetYear === entry.fiscalYear) {
							expectedHref = entry.route;
						} else if ((targetPlan?.supplements?.length ?? 0) > 0) {
							expectedHref = supplementRoute(entry.locale, targetYear);
						} else {
							expectedHref = yearRoute(entry.locale, targetYear, "default");
							expectedFallback = true;
						}
					}
					assert.equal(targetHref, expectedHref, `${label}: year switch to ${targetYear} target`);
					assert.equal(
						/\bdata-year-fallback\b/i.test(attrs),
						expectedFallback,
						`${label}: year switch to ${targetYear} data-year-fallback flag`,
					);
				}
			} else {
				// hh-web-yearnav Req 1: non-year pages carry the neutral year menu without basis text or neighbours.
				assert.match(
					headerHtml,
					/data-header-context\b/,
					`${label}: page outside /{year}/ carries neutral year context`,
				);
				assert.match(headerHtml, /class="plan-years\b/, `${label}: page outside /{year}/ carries year nav`);
				assert.doesNotMatch(headerHtml, /data-header-basis\b/, `${label}: page outside /{year}/ shows no header basis`);
				assert.doesNotMatch(headerHtml, /data-year-neighbor=/, `${label}: page outside /{year}/ shows no neighbours`);
			}

			// No link to another page may carry aria-current="page" (L3).
			for (const currentMatch of html.matchAll(/<a\b([^>]*\baria-current="page"[^>]*)>/gi)) {
				const hrefMatch = currentMatch[1].match(/\bhref\s*=\s*["']([^"']+)["']/i);
				assert.ok(hrefMatch, `${label}: aria-current="page" link missing href (L3)`);
				assert.equal(
					hrefMatch[1],
					entry.route,
					`${label}: aria-current="page" must not mark a link to another page (${hrefMatch[1]}) (L3)`,
				);
			}

			// Every internal link (<a>) resolves to an existing file (and fragment id if present).
			for (const anchor of html.matchAll(/<a\b([^>]*)>/gi)) {
				const attrs = anchor[1];
				const hrefMatch = attrs.match(/\bhref\s*=\s*["']([^"']+)["']/i);
				if (!hrefMatch) continue;
				const href = hrefMatch[1];

				if (officialUrls.has(href.split("#")[0])) {
					// Official document link: must carry rel="noopener noreferrer external" and visible leaving-portal notice.
					const relMatch = attrs.match(/\brel\s*=\s*["']([^"']+)["']/i);
					assert.ok(relMatch, `${label}: official link missing rel attribute`);
					const relTokens = new Set(relMatch[1].split(/\s+/));
					for (const reqToken of ["noopener", "noreferrer", "external"]) {
						assert.ok(relTokens.has(reqToken), `${label}: official link rel missing "${reqToken}"`);
					}
					// The link says where it leads: by its host in the text, or by the page's leaving notice.
					const linkText = html.slice(anchor.index, html.indexOf("</a>", anchor.index));
					assert.ok(
						linkText.includes(`(${new URL(href).host})`) || decodeHtmlEntities(html).includes(t.source.leavingNotice),
						`${label}: an official link must name its host or the page show the leaving notice`,
					);
					continue;
				}

				if (href.startsWith("#")) {
					const frag = href.slice(1);
					assert.match(html, new RegExp(`\\bid="${escapeRegExp(frag)}"`), `${label}: missing local anchor #${frag}`);
					continue;
				}

				const fullFrozenApiPrefixes = [
					`${siteOrigin}/daten/${budgetList.release.label}/api/`,
					`${siteOrigin}/daten/aktuell/api/`,
				];
				const matchedFullPrefix = fullFrozenApiPrefixes.find((p) => href.startsWith(p));
				if (matchedFullPrefix) {
					const apiRel = href.slice(matchedFullPrefix.length);
					await access(path.join(fixtureApiRoot, apiRel));
					continue;
				}

				if (href.startsWith("/")) {
					if (deployedDatasetUrls.has(href)) {
						continue;
					}
					const frozenApiPrefixes = [`/daten/${budgetList.release.label}/api/`, "/daten/aktuell/api/"];
					const matchedRelPrefix = frozenApiPrefixes.find((p) => href.startsWith(p));
					if (matchedRelPrefix) {
						const apiRel = href.slice(matchedRelPrefix.length);
						await access(path.join(fixtureApiRoot, apiRel));
						continue;
					}
					const [pathname, fragment] = href.split("#");
					const isFileAsset = /\.[a-z0-9]+$/i.test(pathname);
					const targetPath = isFileAsset ? path.join(distDir, pathname.replace(/^\/+/, "")) : routeToDistFile(pathname);
					await access(targetPath);
					if (fragment) {
						const targetHtml = htmlByFile.get(targetPath) ?? (await readFile(targetPath, "utf8"));
						assert.match(
							targetHtml,
							new RegExp(`\\bid="${escapeRegExp(fragment)}"`),
							`${label}: broken fragment ${href} (id="${fragment}" not found)`,
						);
					}
				}
			}

			// Every <figure> has a <figcaption> and accessible text alternative; every <svg> is accessible or aria-hidden.
			// Static SVGs keep role="img"; interactive SVGs (data-flow-svg, data-years-svg) use native SVG graphics-document semantics.
			for (const figMatch of html.matchAll(/<figure\b[^>]*>([\s\S]*?)<\/figure>/gi)) {
				const figBody = figMatch[1];
				assert.match(figBody, /<figcaption\b[^>]*>[\s\S]+?<\/figcaption>/i, `${label}: <figure> missing <figcaption>`);
				const hasSvgAlt =
					/<svg\b[^>]*role="img"[^>]*>[\s\S]*?<desc\b[^>]*>[\s\S]+?<\/desc>/i.test(figBody) ||
					/<svg\b[^>]*data-(?:flow|years)-svg="[^"]+"[^>]*aria-labelledby="[^"]+"[^>]*>[\s\S]*?<desc\b[^>]*>[\s\S]+?<\/desc>/i.test(
						figBody,
					) ||
					/<img\b[^>]*\balt="[^"]+"/i.test(figBody);
				assert.ok(hasSvgAlt, `${label}: <figure> lacks a text alternative`);
			}
			for (const svgMatch of html.matchAll(/<svg\b([^>]*)>([\s\S]*?)<\/svg>/gi)) {
				const attrs = svgMatch[1];
				const isHidden = /\baria-hidden="true"/i.test(attrs);
				const hasRoleImg = /\brole="img"/i.test(attrs) && /\baria-labelledby="[^"]+"/i.test(attrs);
				const isAccessibleInteractiveSvg =
					/\bdata-(?:flow|years)-svg="[^"]+"/i.test(attrs) && /\baria-labelledby="[^"]+"/i.test(attrs);
				const hasTitle = /<title\b[^>]*>[\s\S]+?<\/title>/i.test(svgMatch[2]);
				assert.ok(
					isHidden || ((hasRoleImg || isAccessibleInteractiveSvg) && hasTitle),
					`${label}: <svg> lacks aria-hidden or accessible role/title`,
				);
			}

			// Cross-language isolation across ALL 58 pages (checking <body>; <title>/<meta> cannot carry lang="de" on German API names).
			const bodyMatch = html.match(/<body\b[^>]*>([\s\S]*?)<\/body>/i);
			assert.ok(bodyMatch, `${label}: missing <body>`);
			const bodyHtml = bodyMatch[1];
			const bodyLower = bodyHtml.toLowerCase();
			if (entry.locale === "de") {
				for (const phrase of enOnlyPhrases) {
					assert.equal(bodyHtml.includes(phrase), false, `${label}: leaked English phrase "${phrase}"`);
				}
				for (const chk of enLeafChecks) {
					if (chk.valueLower !== null && !bodyLower.includes(chk.valueLower)) continue;
					assert.equal(chk.textRe.test(bodyHtml), false, `${label}: leaked English leaf "${chk.value}"`);
					assert.equal(chk.ariaRe.test(bodyHtml), false, `${label}: leaked English aria-label "${chk.value}"`);
				}
			} else {
				const stripped = stripGermanTaggedElements(bodyHtml);
				for (const phrase of deOnlyPhrases) {
					assert.equal(stripped.includes(phrase), false, `${label}: leaked German phrase "${phrase}"`);
				}
				for (const chk of deLeafChecks) {
					if (chk.valueLower !== null && !bodyLower.includes(chk.valueLower)) continue;
					assert.equal(chk.textRe.test(bodyHtml), false, `${label}: leaked German leaf "${chk.value}"`);
					assert.equal(chk.ariaRe.test(bodyHtml), false, `${label}: leaked German aria-label "${chk.value}"`);
				}
			}
		}

		// Verify built CSS bundles make zero external requests (no http(s) url()/@import).
		const builtCssFiles = allDistFiles.filter((f) => f.endsWith(".css"));
		assert.ok(builtCssFiles.length > 0, "Expected built CSS files in dist/");
		const cssByPath = new Map();
		for (const cssRel of builtCssFiles) {
			const css = await readFile(path.join(distDir, cssRel), "utf8");
			cssByPath.set(`/${cssRel}`, css);
			assert.doesNotMatch(css, /url\(\s*["']?(?:https?:)?\/\//i, `${cssRel}: external url()`);
			assert.doesNotMatch(css, /@import\s+["'](?:https?:)?\/\//i, `${cssRel}: external @import`);
		}

		// 3. Way-down pages (every lens branch page, including /{year}/ as task root): rows, segments, shares, sums, switch, trail.
		const explorerPages = expectedHtmlRoutes
			.filter((e) => e.kind === "lens")
			.map((e) => ({
				route: e.route,
				locale: e.locale,
				fiscalYear: e.fiscalYear,
				view: e.view,
				sourcePlanYear: e.sourcePlanYear,
				column: e.column,
				isActual: e.isActual,
				isLensPage: true,
				isRoot: e.node.kind === "root",
				lens: e.lens,
				node: e.node,
				children: lensIndicesByYear.get(e.sourcePlanYear)[e.lens].childrenByParent.get(e.node.id) ?? [],
			}));

		for (const page of explorerPages) {
			const html = htmlByFile.get(routeToDistFile(page.route));
			const label = `${page.locale}:${page.route}`;

			// Picture switch offers ring/bars radios via CSS :has() (hh-web-picture req 2); no period selects.
			assert.match(html, /<input\b[^>]*type="radio"[^>]*value="ring"/i, `${label}: ring radio present`);
			assert.match(html, /<input\b[^>]*type="radio"[^>]*value="bars"/i, `${label}: bars radio present`);
			assert.doesNotMatch(html, /<select\b/i, `${label}: no period select`);

			// Row count === children.length; segment count === children.length or 7 + Other.
			const barRows = [...html.matchAll(/<li\b[^>]*data-seg="[^"]+"[^>]*>([\s\S]*?)<\/li>/gi)];
			assert.equal(barRows.length, page.children.length, `${label}: one BarRow per child`);
			for (const rowMatch of barRows) {
				assert.match(rowMatch[1], /\bdata-bar-row\b/, `${label}: each list item must render a BarRow`);
			}

			const reportedChildren = sortChildrenByExpenses(
				page.children.filter((c) => {
					const fig = getColumnFigure(c.figures, page.column);
					return fig !== undefined && fig.expenses !== null;
				}),
				page.column,
			);
			const reportedTotal = reportedChildren.reduce(
				(sum, c) => sum + Math.max(0, getColumnExpenses(c, page.column)),
				0,
			);
			const maxIndividual = page.lens === "task" && page.isRoot ? MAX_INDIVIDUAL_SEGMENTS : MAX_SHADED_SEGMENTS;
			const headCount = countIndividualSegments(reportedChildren, page.column, reportedTotal, maxIndividual);
			const hasOther = reportedChildren.length > headCount;
			const desktopRingSvg =
				html.match(/<svg\b[^>]*class="ring-svg ring-svg-desktop[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			const ringSegments = [...desktopRingSvg.matchAll(/data-ring-segment="([^"]+)"/g)].map((m) => m[1]);
			// A part of 0 EUR has its row, but no slice.
			const headSlices = reportedChildren
				.slice(0, headCount)
				.filter((c) => getColumnExpenses(c, page.column) > 0).length;
			const expectedSegments = hasOther ? headSlices + 1 : headSlices;
			assert.equal(ringSegments.length, expectedSegments, `${label}: ring segment count`);
			if (hasOther) {
				assert.equal(ringSegments[headSlices], "other", `${label}: last segment must be "other"`);
				const otherWord = page.locale === "de" ? "Übrige" : "Other";
				assert.ok(html.includes(otherWord), `${label}: must visibly name the combined "${otherWord}" segment`);
				// Every reported row combined into "other" must state that in words (not colour alone).
				const otherRows = barRows.slice(headCount, reportedChildren.length);
				assert.ok(otherRows.length === reportedChildren.length - headCount);
				for (const rowMatch of otherRows) {
					assert.ok(
						rowMatch[0].includes(otherWord),
						`${label}: row in combined rest must name "${otherWord}" in text, not only by colour`,
					);
				}
			}

			// Outer context ring present below root, absent on root/Start.
			if (page.isRoot) {
				assert.doesNotMatch(html, /class="ring-hl\b/, `${label}: root should not render outer highlight ring`);
			} else {
				assert.match(html, /class="ring-rest\b/, `${label}: sublevel must render outer context ring`);
				assert.match(html, /class="ring-hl\b/, `${label}: sublevel must render highlighted outer arc`);
			}

			// Rows add up to node's column expenses; shares add up to 100% within rounding.
			// Children whose expenses are null in this column render .bar-amount-missing (notReported) with no bar or share.
			const notReportedText = page.locale === "de" ? de.lensView.notReported : en.lensView.notReported;
			const expectedUnreported = page.children.filter((c) => {
				const fig = getColumnFigure(c.figures, page.column);
				return fig === undefined || fig.expenses === null;
			}).length;
			const expectedReported = page.children.length - expectedUnreported;
			const missingMatches = [...html.matchAll(/<span class="bar-amount bar-amount-missing[^"]*">([^<]+)<\/span>/gi)];
			assert.equal(missingMatches.length, expectedUnreported, `${label}: unreported row count must match null figures`);
			for (const m of missingMatches) {
				assert.equal(m[1].trim(), notReportedText, `${label}: unreported row must say "${notReportedText}"`);
			}
			const rowExactMatches = [
				...html.matchAll(/<span class="bar-amount(?!\s+bar-amount-missing)[^"]*"[^>]*title="([^"]+)"[^>]*>/gi),
			];
			assert.equal(rowExactMatches.length, expectedReported, `${label}: exact amount per reported row`);
			const rowSum = rowExactMatches.reduce((sum, m) => sum + parseExactEuro(m[1].trim(), page.locale), 0);
			assert.equal(rowSum, getColumnExpenses(page.node, page.column), `${label}: row amounts must sum to node figure`);

			const shareMatches = [...html.matchAll(/<span class="bar-share[^"]*">([^<]+)<\/span>/gi)];
			assert.equal(shareMatches.length, expectedReported, `${label}: share per reported row`);
			const rowAmounts = rowExactMatches.map((m) => parseExactEuro(m[1].trim(), page.locale));
			const positiveSum = rowAmounts.reduce((sum, amount) => sum + Math.max(0, amount), 0);
			assert.deepEqual(
				shareMatches.map((m) =>
					m[1].replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&nbsp;", "\u00a0").trim(),
				),
				rowAmounts.map((amount) => formatPartShare(Math.max(0, amount) / positiveSum, page.locale)),
				`${label}: every row share must be its own amount divided by the level`,
			);

			// Trail on lens pages: Start (/) -> Year (/{year}/) -> [By department ->] non-root nodes (hh-web-overview req 11).
			if (page.isLensPage) {
				const trailMatch = html.match(/<nav\b[^>]*data-trail[^>]*>([\s\S]*?)<\/nav>/i);
				assert.ok(trailMatch, `${label}: missing breadcrumb trail`);
				const trailLinks = [...trailMatch[1].matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)];
				const expectedTrailNodes = getTrail(lensIndicesByYear.get(page.sourcePlanYear)[page.lens], page.node.id).filter(
					(n) => n.kind !== "root",
				);
				const expectedHrefs = [
					routes.home[page.locale],
					yearRoute(page.locale, page.fiscalYear, page.view),
					...(page.lens === "department"
						? [lensRoute(page.locale, page.fiscalYear, "department", undefined, page.view)]
						: []),
					...expectedTrailNodes.map((n) => lensRoute(page.locale, page.fiscalYear, page.lens, n.id, page.view)),
				];
				const actualHrefs = trailLinks.map((m) => {
					const hrefMatch = m[1].match(/\bhref="([^"]+)"/);
					assert.ok(hrefMatch, `${label}: trail link missing href`);
					return hrefMatch[1];
				});
				// hh-web-terms Req 6: last trail entry is plain text (<span aria-current="page">), not a self-link.
				assert.deepEqual(
					actualHrefs,
					expectedHrefs.slice(0, -1),
					`${label}: trail links must cover all ancestors up to (excluding) current page`,
				);
				assert.match(
					trailMatch[1],
					/<span\b[^>]*aria-current="page"[^>]*>[\s\S]*?<\/span>/i,
					`${label}: last trail step must be <span aria-current="page">`,
				);
				assert.doesNotMatch(
					trailMatch[1],
					/<a\b[^>]*aria-current="page"/i,
					`${label}: last trail step must not be a self-link`,
				);
			}
		}

		// Lens group inside ControlBar exists ONLY on root pages (/{year}/, /{year}/amt/ and /plan/ forms), never below root.
		const deTaskRoot = htmlByFile.get(routeToDistFile("/2026/"));
		assert.match(deTaskRoot, /data-control-group="lens"[\s\S]*href="\/2026\/amt\/"/);
		const enDeptRoot = htmlByFile.get(routeToDistFile("/en/2026/department/"));
		assert.match(enDeptRoot, /data-control-group="lens"[\s\S]*href="\/en\/2026\/"/);
		const deTaskUnitBranch = htmlByFile.get(routeToDistFile("/2026/aufgabe/unit-produktbudget-11201/"));
		assert.doesNotMatch(deTaskUnitBranch, /data-control-group="lens"/);
		const enTaskArea1 = htmlByFile.get(routeToDistFile("/en/2026/task/area-1/"));
		assert.doesNotMatch(enTaskArea1, /data-control-group="lens"/);

		// 4. Every non-redirect unit page across all active views shows every line & amount of every fixture table, and the built CSV matches identically.
		for (const v of activeViews) {
			if (!v.distinctSubpages) continue;
			const py = v.source.plan_year;
			const pyTaskIndex = lensIndicesByYear.get(py).task;
			for (const slug of pyTaskIndex.unitNodeBySlug.keys()) {
				const unitDetail = await loadFixtureJson(`v1/budget/${ars}/plans/${py}/units/${slug}.json`);
				for (const locale of locales) {
					const route = unitRoute(locale, v.fiscalYear, slug, v.view);
					const html = htmlByFile.get(routeToDistFile(route));
					const label = `${locale}:${route}`;

					// Unit name, plain-language eyebrow (hh-web-totals Req 5), key/code in SourceNotice, both trails, chart.
					assert.ok(html.includes(unitDetail.unit.name), `${label}: unit name`);
					assert.match(html, /data-unit-eyebrow/, `${label}: plain-language unit eyebrow`);
					const sourceNotice = html.match(/<aside\b[^>]*data-source-notice[^>]*>([\s\S]*?)<\/aside>/i)?.[1] ?? "";
					if (unitDetail.unit.key) {
						assert.ok(sourceNotice.includes(unitDetail.unit.key), `${label}: unit key in SourceNotice`);
					}
					if (unitDetail.unit.code) {
						assert.ok(sourceNotice.includes(unitDetail.unit.code), `${label}: unit code in SourceNotice`);
					}
					assert.equal([...html.matchAll(/<nav\b[^>]*data-trail/gi)].length, 1, `${label}: single primary lens trail`);
					assert.match(html, /data-trail-secondary/, `${label}: compact secondary lens trail line`);
					assert.match(html, /data-unit-chart/, `${label}: unit columns chart`);

					// Child units listed if present.
					for (const child of unitDetail.children) {
						assert.ok(
							html.includes(unitRoute(locale, v.fiscalYear, child.slug, v.view)),
							`${label}: must link to child unit ${child.slug}`,
						);
					}

					// Requirement 5: PDF #page= anchor, PDF-Seite/PDF page wording, and table jump links above first table.
					const unitPages = unitDetail.tables.flatMap((tbl) => tbl.pages);
					if (unitPages.length > 0) {
						const minPage = Math.min(...unitPages);
						assert.ok(
							html.includes(`href="${unitDetail.document.official_url}#page=${minPage}"`),
							`${label}: Req 5 — official PDF link must carry #page=${minPage}`,
						);
						const pdfPageWord = locale === "de" ? "PDF-Seite" : "PDF page";
						assert.ok(html.includes(pdfPageWord), `${label}: Req 5 — unit page must say "${pdfPageWord}"`);
					}
					if (unitDetail.tables.length > 0) {
						const jumpIdx = html.indexOf("data-table-jump-nav");
						const firstTblIdx = html.indexOf("data-budget-table");
						assert.ok(
							jumpIdx >= 0 && jumpIdx < firstTblIdx,
							`${label}: Req 5 — table jump nav must stand above the first table`,
						);
						for (const tbl of unitDetail.tables) {
							assert.ok(
								html.slice(jumpIdx, firstTblIdx).includes(`href="#table-${tbl.statement}-${tbl.part}"`),
								`${label}: Req 5 — jump nav must link #table-${tbl.statement}-${tbl.part}`,
							);
						}
					}

					// Every table line & amount in HTML and CSV.
					for (const table of unitDetail.tables) {
						for (const line of table.lines) {
							assert.ok(html.includes(line.label), `${label}: missing line label "${line.label}"`);
							if (locale === "en") {
								assert.match(
									html,
									new RegExp(`<span\\b[^>]*lang="de"[^>]*>${escapeRegExp(line.label)}<\\/span>`),
									`${label}: English unit page must mark printed line "${line.label}" with lang="de"`,
								);
							}
							for (const amt of line.amounts) {
								if (amt !== null) {
									// Table cells hold the figure without the currency sign; the caption names the unit.
									const formatted = formatEuroPlain(amt, locale);
									assert.match(
										html,
										new RegExp(`<td[^>]*class="cell-amount[^"]*"[^>]*>\\s*${escapeRegExp(formatted)}\\s*</td>`),
										`${label}: missing table amount "${formatted}"`,
									);
								}
							}
						}

						// The download link carries the table's CSV, and it matches every row & amount.
						const csvUrl = tableCsvFileName(py, slug, table.statement, table.part);
						const csvLink = html.match(
							new RegExp(`href="data:text/csv;charset=utf-8,([^"]*)"[^>]*download="${csvUrl.replaceAll(".", "\\.")}"`),
						);
						assert.ok(csvLink, `${label}: page must carry the download link ${csvUrl}`);
						const csvText = decodeURIComponent(csvLink[1].replaceAll("&#39;", "'").replaceAll("&amp;", "&"));
						assert.equal(
							csvText.startsWith("\uFEFF"),
							true,
							`${csvUrl}: Req 12 — unit table CSV must start with UTF-8 BOM`,
						);
						const csvLines = csvText.slice(1).trimEnd().split("\n");
						assert.equal(
							csvLines.length,
							table.lines.length + 1,
							`${csvUrl}: CSV must have 1 header line + ${table.lines.length} data lines`,
						);
						for (let i = 0; i < table.lines.length; i++) {
							const line = table.lines[i];
							const cells = parseCsvLine(csvLines[i + 1]);
							assert.equal(cells[0], String(line.row), `${csvUrl} row ${i + 1}: row number`);
							assert.equal(cells[1], line.item ?? "", `${csvUrl} row ${i + 1}: item`);
							assert.equal(cells[2], line.groups.join(" "), `${csvUrl} row ${i + 1}: groups`);
							assert.equal(cells[3], line.label, `${csvUrl} row ${i + 1}: label`);
							assert.equal(cells[4], String(line.page), `${csvUrl} row ${i + 1}: page`);
							const expectedAmounts = line.amounts.map((a) => (a === null ? "" : String(a)));
							assert.deepEqual(cells.slice(5), expectedAmounts, `${csvUrl} row ${i + 1}: amounts`);
						}
					}
				}
			}
		}

		// 5. Data, Method, Glossary content checks in both languages.
		for (const locale of locales) {
			const dataHtml = htmlByFile.get(routeToDistFile(routes.data[locale]));
			assert.ok(dataHtml.includes("2026-01-15.1"));
			assert.ok(dataHtml.includes("CC-BY-4.0"));
			const docsTableMatch = dataHtml.match(/<table\b[^>]*data-documents-table[^>]*>([\s\S]*?)<\/table>/i);
			assert.ok(
				docsTableMatch,
				`Data page (${locale}) must render all official documents in one table (hh-web-terms Req 5)`,
			);
			for (const doc of docs.documents) {
				assert.ok(
					docsTableMatch[1].includes(doc.title),
					`Data page (${locale}) documents table missing title "${doc.title}"`,
				);
				const anchorId = `doc-${doc.sha256.toLowerCase()}`;
				const rowRe = new RegExp(`<tr\\b[^>]*id="${escapeRegExp(anchorId)}"[^>]*>([\\s\\S]*?)<\\/tr>`, "i");
				const rowMatch = docsTableMatch[1].match(rowRe);
				assert.ok(rowMatch, `Data page (${locale}) missing table row for ${anchorId}`);
				// review_1 F4: assert exact year, pages, and released / held-back / corrections cell text.
				const numCells = [...rowMatch[1].matchAll(/<td\b[^>]*class="num[^"]*"[^>]*>([\s\S]*?)<\/td>/gi)].map((m) =>
					m[1].replace(/<[^>]+>/g, "").trim(),
				);
				assert.deepEqual(
					numCells,
					[String(doc.plan_year), String(doc.pages)],
					`Data page (${locale}) row ${anchorId} year/pages cells must match exactly`,
				);
				const countsMatch = rowMatch[1].match(/<td\b[^>]*class="doc-cell-counts[^"]*"[^>]*>([\s\S]*?)<\/td>/i);
				assert.ok(countsMatch, `Data page (${locale}) row ${anchorId} missing .doc-cell-counts cell`);
				const actualCounts = countsMatch[1]
					.replace(/<[^>]+>/g, "")
					.replace(/\s+/g, " ")
					.trim();
				const expectedCountsByDoc =
					locale === "de"
						? {
								"budget_plan:2026": "17 freigegeben · 1 Tabelle: 1 Teilfinanzplan zurückgehalten · 4 Korrekturen",
								"supplementary_budget:2026": "4 freigegeben · 0 Tabellen zurückgehalten · 0 Korrekturen",
								"budget_plan:2025": "6 freigegeben · 0 Tabellen zurückgehalten · 0 Korrekturen",
							}
						: {
								"budget_plan:2026": "17 released · 1 table: 1 partial financial plan held back · 4 corrections",
								"supplementary_budget:2026": "4 released · 0 tables held back · 0 corrections",
								"budget_plan:2025": "6 released · 0 tables held back · 0 corrections",
							};
				assert.equal(
					actualCounts,
					expectedCountsByDoc[`${doc.kind}:${doc.plan_year}`],
					`Data page (${locale}) row ${anchorId} must report exact released / held back / corrected counts (review_1 F4 / review_2 L4)`,
				);
				assert.ok(
					rowMatch[1].includes(`href="${doc.official_url}"`),
					`Data page (${locale}) row ${anchorId} must link to official_url`,
				);
			}
			const expectedFrozenEndpoints = [
				`/daten/${budgetList.release.label}/api/v1/budget.json`,
				`/daten/${budgetList.release.label}/api/v1/budget/${ars}.json`,
				`/daten/${budgetList.release.label}/api/v1/budget/${ars}/documents.json`,
				`/daten/${budgetList.release.label}/api/v1/budget/${ars}/plans/2026.json`,
				`/daten/${budgetList.release.label}/api/v1/budget/${ars}/plans/2026/lenses/task.json`,
			];
			for (const relHref of expectedFrozenEndpoints) {
				const fullHref = `${siteOrigin}${relHref}`;
				assert.ok(
					dataHtml.includes(`href="${fullHref}"`),
					`Data page (${locale}) must link frozen API file ${fullHref}`,
				);
			}

			// Requirement 5: data page links every release file under /daten/<release.label>/
			// with a sentence describing it and naming its licence, instead of "downloads follow".
			for (const fileName of datasetFileNames) {
				const expectedHref = `/daten/${budgetList.release.label}/${fileName}`;
				assert.match(
					dataHtml,
					new RegExp(`<a\\b[^>]*href="${escapeRegExp(expectedHref)}"[^>]*>[\\s\\S]*?${escapeRegExp(fileName)}`),
					`Data page (${locale}) must link dataset file ${expectedHref}`,
				);
			}
			assert.doesNotMatch(
				dataHtml,
				/noch nicht verfügbar|not available yet/i,
				`Data page (${locale}) must no longer say bulk downloads follow`,
			);
			const downloadsSection = dataHtml.match(
				/<section\b[^>]*aria-labelledby="downloads-heading"[^>]*>([\s\S]*?)<\/section>/i,
			);
			assert.ok(downloadsSection, `Data page (${locale}) missing downloads section`);
			const licenceMentions = downloadsSection[1].split(budgetList.release.licence).length - 1;
			assert.ok(
				licenceMentions >= 1,
				`Data page (${locale}) downloads section must state the bundled licence in its intro (found ${licenceMentions})`,
			);

			const glossHtml = htmlByFile.get(routeToDistFile(routes.glossary[locale]));
			for (const termId of glossaryTermIds) {
				assert.match(glossHtml, new RegExp(`id="${termId}"`), `Glossary (${locale}) missing anchor #${termId}`);
			}
			if (locale === "de") {
				for (const entry of de.pages.glossary.terms) {
					assert.ok(glossHtml.includes(entry.definition), `German glossary missing definition for ${entry.id}`);
				}
			} else {
				for (const entry of en.pages.glossary.terms) {
					assert.match(
						glossHtml,
						new RegExp(`<span\\b[^>]*lang="de"[^>]*>${escapeRegExp(entry.germanTerm)}<\\/span>`),
						`English glossary must show German term "${entry.germanTerm}" in brackets with lang="de"`,
					);
				}
			}
		}

		// 6. Requirement 10 (M2): wherever a glossary term stands on a non-glossary page,
		// that page carries its one-sentence explanation and a link to its glossary anchor.
		const glossaryTermPatterns = {
			de: {
				haushaltsplan: /\bHaushaltsplan(?:s|es)?\b|\bHaushaltspläne(?:n)?\b/i,
				ergebnisplan: /\b(?:Teil)?ergebnisplan(?:s|es)?\b|\bGesamtergebnisplan\b/i,
				finanzplan: /\b(?:Teil)?finanzplan(?:s|es)?\b/i,
				ertraege: /\bErträge(?:n)?\b/i,
				aufwendungen: /\bAufwendungen\b/i,
				"ordentlicher-haushalt": /\bordentliche[rn]?\s+(?:Haushalt(?:s|es)?|Erträge|Aufwendungen)\b/i,
				ergebnis: /(?<![\p{L}-])Ergebnis(?![\p{L}-])/u,
				"fehlbetrag-ueberschuss": /\bFehlbetrag(?:s|es)?\b|\bÜberschuss(?:es)?\b/i,
				ansatz: /\b(?:Vorjahres)?ansatz\b|\bAnsätze(?:n)?\b/i,
				"ist-ergebnis": /\bIst-Ergebnis(?:se|sen)?\b/i,
				"vorlaeufiges-ergebnis": /\bvorläufige[sn]?\s+(?:Ist-)?Ergebnis(?:se)?\b/i,
				finanzplanung: /\bFinanzplanung(?:sjahre)?\b/i,
				teilplan: /\bTeilplan(?:s|es)?\b|\bTeilpläne(?:n)?\b/i,
				produkt: /(?<![\p{L}-])Produkt(?:e|en|s)?(?![\p{L}-])/u,
				"produktbereich-produktgruppe": /\bProduktbereich(?:e|en|s)?\b|\bProduktgruppe(?:n)?\b/i,
				"interne-leistungsbeziehungen": /\binterne[n]?\s+Leistungsbeziehungen\b/i,
				verpflichtungsermaechtigung: /\bVerpflichtungsermächtigung(?:en)?\b/i,
				"einwohner-amtlich": /\bEinwohner(?:innen|in)?\b|\bEinwohnerzahl(?:en)?\b/i,
				kernhaushalt: /\bKernhaushalt(?:s|es)?\b/i,
				hebesatz: /\bHebesatz\b|\bHebesätze(?:n)?\b/i,
				nachtragshaushalt: /\bNachtragshaushalt(?:s|es)?\b|\bNachtragshaushälte(?:n)?\b/i,
				umlage: /\bSteuern und Umlagen\b|\bUmlage-Posten\b/,
				"schulden-kredite":
					/\bSchulden und Kredite\b|\bKreditaufnahmen und Tilgungen\b|\bSchulden laut amtlicher Statistik\b/i,
				kassenbestand: /\bKassenbestand(?:s|es)?\b|\bFinanzmittelbestand(?:s|es)?\b/i,
				kassenkredit: /\bKassenkredit(?:e|en|s)?\b|\bLiquiditätskredit(?:e|en|s)?\b/i,
				"uebertragene-ermaechtigungen": /\bübertragene[rn]?\s+Ermächtigung(?:en)?\b|\bHaushaltsrest(?:e|en)?\b/i,
				investition: /\bInvestitionen, Kreditaufnahmen\b|\bInvestitionen – zum Beispiel Gebäude\b/i,
				zuweisung: /\bSchlüsselzuweisungen\b|\bSteuern und Zuweisungen\b/,
				doppik: /\bDoppik\b/i,
				kameralistik: /\bKameralistik\b/i,
				"bruch-zeitreihe": /\bBruch in der Zeitreihe\b/i,
			},
			en: {
				haushaltsplan: /\bbudget plans?\b/i,
				ergebnisplan: /\b(?:partial )?result plans?\b/i,
				finanzplan: /\b(?:partial )?financial plans?\b/i,
				ertraege: /\bincome\b/i,
				aufwendungen: /\bexpenses\b/i,
				"ordentlicher-haushalt": /\bordinary (?:budget|income|expenses)\b/i,
				ergebnis: /\b(?<!actual )result(?! plan)\b/i,
				"fehlbetrag-ueberschuss": /\b(?:deficit|surplus)\b/i,
				ansatz: /\b(?:planned )?estimates?\b|\bprevious plan\b|\bplan \(planned\)/i,
				"ist-ergebnis": /\bactual results?\b/i,
				"vorlaeufiges-ergebnis": /\bprovisional (?:actual )?results?\b/i,
				finanzplanung: /\bfinancial planning\b/i,
				teilplan: /\bpartial plans?\b/i,
				produkt: /\bproducts?\b(?! (?:area|group|framework))/i,
				"produktbereich-produktgruppe": /\bproduct (?:areas?|groups?)\b/i,
				"interne-leistungsbeziehungen": /\binternal charges\b/i,
				verpflichtungsermaechtigung: /\bcommitment authorisations?\b/i,
				"einwohner-amtlich": /\bper resident\b|\bofficially registered residents\b|\bofficial count of residents\b/i,
				kernhaushalt: /\bcore budget\b/i,
				hebesatz: /\bassessment rates?\b/i,
				nachtragshaushalt: /\bsupplementary budgets?\b/i,
				umlage: /\btaxes and levies\b|\bdistrict and state levies\b/i,
				"schulden-kredite":
					/\bdebt and loans\b|\binvestments, new borrowing and repayments\b|\bdebt according to official statistics\b/i,
				kassenbestand: /\bcash balance(?:s)?\b|\bclosing cash\b/i,
				kassenkredit: /\bcash[- ]advance credit(?:s)?\b|\bliquidity credit(?:s)?\b/i,
				"uebertragene-ermaechtigungen": /\bcarried[- ]over authorisations?\b|\bcarryovers?\b/i,
				investition: /\binvestments, new borrowing and repayments\b|\bPayments for investments\b/i,
				zuweisung: /\btaxes or grants\b|\bkey grants\b/i,
				doppik: /\bDoppik\b/i,
				kameralistik: /\bKameralistik\b/i,
				"bruch-zeitreihe": /\bbreak in a time series\b/i,
			},
		};

		const linkedTermsByLocale = { de: new Set(), en: new Set() };
		const missingTermLinks = [];
		const missingTermSentences = [];

		for (const entry of expectedHtmlRoutes) {
			if (entry.kind === "glossary" || entry.kind === "askAi") continue;
			const html = htmlByFile.get(routeToDistFile(entry.route));
			const mainMatch = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i);
			assert.ok(mainMatch, `${entry.locale}:${entry.route}: missing <main>`);
			let mainHtml = mainMatch[1]
				.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
				.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, "");
			if (entry.locale === "en") {
				mainHtml = stripGermanTaggedElements(mainHtml);
			}
			const mainText = decodeHtmlEntities(mainHtml.replace(/<[^>]+>/g, " ").replace(/\s+/g, " "));
			// Exclude folded glossary definitions and inline popover definitions when detecting which
			// terms a page's own prose uses, so one glossary entry mentioning another word does not
			// demand that word on unrelated pages.
			const bodyHtml = mainHtml
				.replace(/<(?:details|aside)\b[^>]*class="[^"]*\bterm-notes\b[^"]*"[^>]*>[\s\S]*?<\/(?:details|aside)>/gi, "")
				.replace(/<span\b[^>]*popover="auto"[^>]*>[\s\S]*?<\/span>/gi, "");
			const bodyText = decodeHtmlEntities(bodyHtml.replace(/<[^>]+>/g, " ").replace(/\s+/g, " "));
			const glossaryEntries = (entry.locale === "de" ? de : en).pages.glossary.terms;

			for (const termEntry of glossaryEntries) {
				const expectedHref = glossaryAnchor(entry.locale, termEntry.id);
				const hasLink = html.includes(`href="${expectedHref}"`);
				if (hasLink) {
					linkedTermsByLocale[entry.locale].add(termEntry.id);
				}

				const pattern = glossaryTermPatterns[entry.locale][termEntry.id];
				if (!pattern.test(bodyText)) continue;

				if (!hasLink) {
					missingTermLinks.push(`${entry.locale}:${entry.route} -> #${termEntry.id}`);
				}

				const firstSentence = termEntry.definition.split(/(?<=\.)\s+/)[0];
				if (!mainText.includes(firstSentence)) {
					missingTermSentences.push(`${entry.locale}:${entry.route} -> #${termEntry.id}`);
				}
			}
		}

		assert.deepEqual(
			missingTermLinks,
			[],
			`Pages using glossary terms without linking their anchor (showing first 10): ${missingTermLinks.slice(0, 10).join(", ")}`,
		);
		assert.deepEqual(
			missingTermSentences,
			[],
			`Pages using glossary terms without their one-sentence explanation (showing first 10): ${missingTermSentences.slice(0, 10).join(", ")}`,
		);
		for (const locale of locales) {
			for (const termId of glossaryTermIds) {
				assert.ok(
					linkedTermsByLocale[locale].has(termId),
					`Glossary term #${termId} (${locale}) was never linked from any non-glossary page`,
				);
			}
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("hh-web-polish Req 13 (views on fixture-taxes): income and investment pages hold one H1, trail, year menu, valid links and anchors, no external assets, and scroll-safe tables", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-views-taxes-"));

	try {
		buildSiteToOutDir(taxesApiRoot, distDir);

		const routeToFile = (routePath) => {
			const trimmed = routePath.replace(/^\/+|\/+$/g, "");
			if (trimmed === "") return path.join(distDir, "index.html");
			if (trimmed.endsWith(".html")) return path.join(distDir, trimmed);
			return path.join(distDir, trimmed, "index.html");
		};

		const allFiles = await collectAllFiles(distDir);
		const allFilesSet = new Set(allFiles);
		const htmlFiles = allFiles.filter((f) => f.endsWith(".html"));
		const htmlByPath = new Map();
		const idsByPath = new Map();
		for (const rel of htmlFiles) {
			const full = path.join(distDir, rel);
			const html = await readFile(full, "utf8");
			htmlByPath.set(full, html);
			const ids = new Set();
			for (const m of html.matchAll(/\bid="([^"]+)"/gi)) ids.add(m[1]);
			idsByPath.set(full, ids);
		}

		const budgetList = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget.json"), "utf8"));
		const datasetUrls = new Set([
			...["amounts.csv", "units.csv", "documents.csv", "manifest.json", "LICENSE.txt"].map(
				(name) => `/daten/${budgetList.release.label}/${name}`,
			),
			"/daten/aktuell/LICENSE.txt",
		]);

		let checkedIncome = 0;
		let checkedInvestments = 0;

		for (const rel of htmlFiles) {
			const full = path.join(distDir, rel);
			const html = htmlByPath.get(full);
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;

			const locale = rel.startsWith("en/") ? "en" : "de";
			const label = `taxes:${rel}`;
			const isIncome = /(?:^|\/)(?:einnahmen|income)\//.test(rel);
			const isInvestments = /(?:^|\/)(?:investitionen|investments)\//.test(rel);
			if (isIncome) checkedIncome += 1;
			if (isInvestments) checkedInvestments += 1;

			// Right html lang & strictly one H1.
			assert.match(html, new RegExp(`<html\\b[^>]*\\blang="${localeInfo[locale].htmlLang}"`), `${label}: html lang`);
			const h1s = [...html.matchAll(/<h1\b[^>]*>[\s\S]*?<\/h1>/gi)];
			assert.equal(h1s.length, 1, `${label}: expected exactly one <h1>, got ${h1s.length}`);

			// Year menu present in <header>, never in <main>.
			const headerHtml = html.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i)?.[1] ?? "";
			const mainHtml = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
			assert.ok(headerHtml.includes('class="plan-years'), `${label}: missing year menu in <header>`);
			assert.doesNotMatch(mainHtml, /class="plan-years\b/, `${label}: year menu must not live in <main>`);

			// Every income and investment page carries a breadcrumb trail ending in plain text (no self-link).
			if (isIncome || isInvestments) {
				const trail = mainHtml.match(/<nav\b[^>]*data-trail[^>]*>([\s\S]*?)<\/nav>/i)?.[1];
				assert.ok(trail, `${label}: missing breadcrumb trail`);
				assert.match(trail, /<span\b[^>]*aria-current="page"/i, `${label}: trail must end with current span`);
				assert.doesNotMatch(trail, /<a\b[^>]*aria-current="page"/i, `${label}: trail must not self-link`);
			}

			// Scroll-safe tables: every <table> on income/investment pages sits inside a focusable scroll wrapper (tabindex="0")
			// so narrow screens never produce page-level horizontal scroll.
			if (isIncome || isInvestments) {
				const tableCount = (mainHtml.match(/<table\b/gi) ?? []).length;
				const scrollWraps = (mainHtml.match(/<section\b[^>]*tabindex="0"[^>]*>[\s\S]*?<table\b/gi) ?? []).length;
				assert.equal(
					scrollWraps,
					tableCount,
					`${label}: every <table> (${tableCount}) must sit inside a keyboard-scrollable <section tabindex="0"> wrapper`,
				);
			}

			// Zero external assets or astro islands.
			assert.doesNotMatch(html, /<astro-island\b/i, `${label}: no astro-island`);
			assert.doesNotMatch(html, /\bsrc\s*=\s*["'](?:https?:)?\/\//i, `${label}: no external src`);
			assert.doesNotMatch(html, /<(?:iframe|embed|object)\b/i, `${label}: no embedded documents`);

			// Every internal <a href> resolves to an existing built file (and fragment #id if present).
			for (const m of html.matchAll(/<a\b[^>]*\bhref="([^"]+)"/gi)) {
				const raw = m[1];
				if (
					raw.startsWith("https://") ||
					raw.startsWith("http://") ||
					raw.startsWith("mailto:") ||
					raw.startsWith("data:")
				) {
					continue;
				}
				const [pathPart, hashPart] = raw.split("#");
				if (pathPart && datasetUrls.has(pathPart)) continue;
				const trimmed = pathPart ? pathPart.replace(/^\/+|\/+$/g, "") : "";
				if (trimmed && allFilesSet.has(trimmed)) continue;
				const targetFile = pathPart ? routeToFile(pathPart) : full;
				assert.ok(htmlByPath.has(targetFile), `${label}: broken internal link "${raw}" -> ${targetFile}`);
				if (hashPart) {
					assert.ok(
						idsByPath.get(targetFile)?.has(hashPart),
						`${label}: broken internal anchor "${raw}" (missing #${hashPart} in ${targetFile})`,
					);
				}
			}
		}

		assert.ok(checkedIncome >= 12, `expected >= 12 income pages checked in fixture-taxes, got ${checkedIncome}`);
		assert.ok(
			checkedInvestments >= 8,
			`expected >= 8 investment pages checked in fixture-taxes, got ${checkedInvestments}`,
		);
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("language catalogues hold no dataset file addresses", async () => {
	for (const rel of ["src/copy/de.ts", "src/copy/en.ts"]) {
		const source = await readFile(path.join(pkgRoot, rel), "utf8");
		assert.doesNotMatch(source, /\/daten\//, `${rel} must not hardcode /daten/ dataset addresses`);
	}
});
