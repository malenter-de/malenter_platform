// Verification tests for hh-web-actual: fiscal-year pages, best-figure
// selection from Budget.years, actual/planned wording separation, view switch,
// year bar status markers, start-page plan comparison, source column & caveat,
// method rule section, column-scoped ring/list/change/explain, unit table &
// chart active-column marking, data page fiscal-years table, and concept doc.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { access, cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeFiscalYears } from "../scripts/gen-fixture-years.mjs";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { locales } from "../src/i18n/locales.ts";
import {
	directoryRoute,
	incomeRoute,
	investmentsRoute,
	lensRoute,
	routes,
	unitRoute,
	yearRoute,
} from "../src/i18n/routes.ts";
import {
	getBranchNodes,
	getColumnFigure,
	getNavigableYears,
	hasBothYearViews,
	hasDistinctInvestmentsPlan,
	hasDistinctPlanRoot,
	hasDistinctPlanSubpages,
	hasPlanView,
	indexLensTree,
	resolveDepartmentUnitRedirectSlug,
	resolvePageBasisForHref,
	targetPageIsActualForHref,
} from "../src/lib/budget.ts";
import { hasReportedIncomeKinds, selectIncomeView } from "../src/lib/income.ts";
import { basisStatusWord } from "../src/lib/plan-header.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");

async function loadJson(filePath) {
	return JSON.parse(await readFile(filePath, "utf8"));
}

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectFiles(fullPath, baseDir)));
		} else if (entry.isFile()) {
			files.push(path.relative(baseDir, fullPath).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function stripTags(html) {
	return html
		.replace(
			/<span\b[^>]*\bclass="term-inline[^"]*"[^>]*>\s*<button\b[^>]*>([\s\S]*?)<\/button>\s*(?:<a\b[^>]*class="term-fallback-link[^"]*"[^>]*>[\s\S]*?<\/a>\s*)?<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>\s*<\/span>/gi,
			"$1",
		)
		.replace(/<!--[\s\S]*?-->/g, "")
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

function parseExactEuro(text) {
	const normalized = text.replace(/\u2212/g, "-").replace(/[^\d-]/g, "");
	const value = Number.parseInt(normalized, 10);
	assert.ok(!Number.isNaN(value), `Failed to parse exact euro amount "${text}"`);
	return value;
}

function extractHeadlineFigure(html, label) {
	const match = html.match(
		/<(?:strong|dd)\b[^>]*data-headline-figure[^>]*>[\s\S]*?<span\b[^>]*class="sr-only"[^>]*>([^<]+)<\/span>/i,
	);
	assert.ok(match, `${label}: missing data-headline-figure`);
	return parseExactEuro(match[1]);
}

function extractOwnFiguresText(html) {
	const parts = [];
	const basis = html.match(/<span\b[^>]*data-header-basis[^>]*>([\s\S]*?)<\/span>/i);
	if (basis) parts.push(basis[1]);

	const hero = html.match(/<section\b[^>]*class="section hero[^"]*"[^>]*>([\s\S]*?)<\/section>/i);
	if (hero) {
		// Remove TermNotes, ControlBar, basis note, and lead comparison <dl> inside hero so glossary definitions,
		// other-basis links and comparison figures (hh-web-compare req 3) are excluded from own-figure wording checks.
		const cleanHero = hero[1]
			.replace(/<details\b[^>]*class="term-notes"[^>]*>[\s\S]*?<\/details>/gi, "")
			.replace(/<section\b[^>]*data-control-bar[^>]*>[\s\S]*?<\/section>/gi, "")
			.replace(/<p\b[^>]*data-basis-note[^>]*>[\s\S]*?<\/p>/gi, "")
			.replace(/<dl\b[^>]*data-lead-compare[^>]*>[\s\S]*?<\/dl>/gi, "");
		parts.push(cleanHero);
	}

	const areasHeading = html.match(/<h2\b[^>]*id="areas-heading"[^>]*>([\s\S]*?)<\/h2>/i);
	if (areasHeading) parts.push(areasHeading[1]);

	const childrenHeading = html.match(/<h2\b[^>]*id="children-heading"[^>]*>([\s\S]*?)<\/h2>/i);
	if (childrenHeading) parts.push(childrenHeading[1]);

	const ringCentre = html.match(/<div\b[^>]*class="ring-centre[^"]*"[^>]*>([\s\S]*?)<\/div>/i);
	if (ringCentre) parts.push(ringCentre[1]);

	const overview = html.match(/<section\b[^>]*aria-labelledby="overview-heading"[^>]*>([\s\S]*?)<\/section>/i);
	if (overview) {
		const cleanOverview = overview[1]
			.replace(/<span\b[^>]*data-plan-comparison="[^"]*"[^>]*>[\s\S]*?<\/span>(?=\s*<\/dd>)/gi, "")
			.replace(/<p\b[^>]*data-plan-comparison-link[^>]*>[\s\S]*?<\/p>/gi, "")
			.replace(/<details\b[^>]*class="term-notes"[^>]*>[\s\S]*?<\/details>/gi, "");
		parts.push(cleanOverview);
	}

	const explain = html.match(/<section\b[^>]*data-explain\b[^>]*>([\s\S]*?)<\/section>\s*(?!<\/table>)/i);
	if (explain) parts.push(explain[1]);

	const chartDesc = html.match(/<desc\b[^>]*>([\s\S]*?)<\/desc>/i);
	if (chartDesc) {
		// The first clause lists all columns in the plan; the clause after ";" describes this view's own year.
		const afterSemi = chartDesc[1].split(";")[1];
		if (afterSemi) parts.push(afterSemi);
	}

	// Remove German-tagged API data so printed German unit names do not trigger false positives.
	return stripTags(parts.join(" ").replace(/<([a-z0-9-]+)\b[^>]*\blang="de"[^>]*>[\s\S]*?<\/\1>/gi, ""));
}

test("Requirement 1: gen-fixture-years.mjs --check confirms fixture years have not drifted", () => {
	const res = spawnSync(process.execPath, [path.join(pkgRoot, "scripts/gen-fixture-years.mjs"), "--check"], {
		cwd: pkgRoot,
		encoding: "utf8",
	});
	assert.equal(res.status, 0, `gen-fixture-years --check failed:\n${res.stdout}\n${res.stderr}`);
});

test("Requirements 2, 4, 5, 6, 7, 8, 9, 10, 11: full built-site verification of fiscal-year portal", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-actual-"));

	try {
		buildSiteToOutDir(fixtureApiRoot, distDir);

		const budget = await loadJson(path.join(fixtureApiRoot, "v1/budget/999990000000.json"));
		const navigable = getNavigableYears(budget);
		const plansByYear = new Map();
		const treesByPlan = new Map();
		for (const p of budget.plans) {
			const py = p.plan_year;
			plansByYear.set(py, await loadJson(path.join(fixtureApiRoot, `v1/budget/999990000000/plans/${py}.json`)));
			treesByPlan.set(py, {
				task: indexLensTree(
					await loadJson(path.join(fixtureApiRoot, `v1/budget/999990000000/plans/${py}/lenses/task.json`)),
				),
				department: indexLensTree(
					await loadJson(path.join(fixtureApiRoot, `v1/budget/999990000000/plans/${py}/lenses/department.json`)),
				),
			});
		}

		const allHtml = (await collectFiles(distDir)).filter((f) => f.endsWith(".html"));

		// Planning year (2027) and planned:null year (2023) get NO /plan/ page;
		// every year with non-null planned (2024, 2025, 2026) DOES get /plan/ pages (hh-web-overview req 10).
		for (const rel of allHtml) {
			assert.doesNotMatch(rel, /^(?:en\/)?2027\//, `Planning year 2027 must get no page (found ${rel})`);
			assert.doesNotMatch(rel, /^(?:en\/)?2023\/plan\//, `Year 2023 (planned: null) must get no /plan/ page (${rel})`);
		}
		for (const expectedPlanRoute of [
			"/2026/plan/",
			"/2025/plan/",
			"/2024/plan/",
			"/en/2026/plan/",
			"/en/2025/plan/",
			"/en/2024/plan/",
		]) {
			await access(routeToDistFile(distDir, expectedPlanRoute));
		}

		// Enumerate every fiscal-year & view content page and verify headline figure + wording + view switch + source.
		// Duplicate /plan/ routes (plan-only years 2025, 2026) are verified as RedirectPages below.
		const viewsToCheck = [];
		for (const fy of navigable) {
			viewsToCheck.push({
				fiscalYear: fy.fiscal_year,
				fy,
				view: "default",
				source: fy.best,
				otherSource: hasBothYearViews(fy) ? fy.planned : null,
				isActual: fy.status === "actual",
				hasBoth: hasBothYearViews(fy),
				isRootAlias: false,
				distinctRoot: true,
				distinctSubpages: true,
			});
			if (hasPlanView(fy) && fy.planned && (hasDistinctPlanRoot(fy) || hasDistinctPlanSubpages(fy))) {
				viewsToCheck.push({
					fiscalYear: fy.fiscal_year,
					fy,
					view: "plan",
					source: fy.planned,
					otherSource: hasBothYearViews(fy) ? fy.best : null,
					isActual: false,
					hasBoth: hasBothYearViews(fy),
					isRootAlias: false,
					distinctRoot: hasDistinctPlanRoot(fy),
					distinctSubpages: hasDistinctPlanSubpages(fy),
				});
			}
		}

		let checkedPages = 0;

		for (const v of viewsToCheck) {
			const plan = plansByYear.get(v.source.plan_year);
			const indices = treesByPlan.get(v.source.plan_year);
			const col = { fiscalYear: v.fiscalYear, role: v.source.role };

			const pageSpecs = [];
			for (const locale of locales) {
				for (const lens of plan.lenses) {
					const idx = indices[lens];
					for (const node of getBranchNodes(idx)) {
						const isTaskRoot = lens === "task" && node.kind === "root";
						if (isTaskRoot ? !v.distinctRoot : !v.distinctSubpages) continue;
						if (
							lens === "department" &&
							node.kind !== "root" &&
							resolveDepartmentUnitRedirectSlug(node, idx, indices.task, col) !== null
						) {
							continue;
						}
						const fig = getColumnFigure(node.figures, col);
						pageSpecs.push({
							locale,
							route: lensRoute(locale, v.fiscalYear, lens, node.kind === "root" ? undefined : node.id, v.view),
							kind: "lens",
							lens,
							node,
							expectedExpenses: fig?.expenses ?? null,
						});
					}
				}
				if (
					v.distinctRoot &&
					plan.lenses.includes("task") &&
					hasReportedIncomeKinds(
						selectIncomeView(
							await loadJson(path.join(fixtureApiRoot, `v1/budget/999990000000/income/${v.fiscalYear}.json`)),
							v.view,
						),
					)
				) {
					const rootFig = getColumnFigure(indices.task.root.figures, col);
					pageSpecs.push({
						locale,
						route: incomeRoute(locale, v.fiscalYear, v.view),
						kind: "income",
						expectedExpenses: rootFig?.expenses ?? null,
					});
				}
				if (v.view === "default" || hasDistinctInvestmentsPlan(v.fy)) {
					pageSpecs.push({
						locale,
						route: investmentsRoute(locale, v.fiscalYear, v.view),
						kind: "investments",
						expectedExpenses: null,
					});
				}
				if (v.view === "default") {
					pageSpecs.push({
						locale,
						route: directoryRoute(locale, v.fiscalYear),
						kind: "directory",
						expectedExpenses: null,
					});
				}
				if (v.distinctSubpages) {
					const slugs = new Set([...indices.task.unitNodeBySlug.keys(), ...indices.department.unitNodeBySlug.keys()]);
					for (const slug of slugs) {
						const unitNode = indices.task.unitNodeBySlug.get(slug) ?? indices.department.unitNodeBySlug.get(slug);
						const fig = unitNode ? getColumnFigure(unitNode.figures, col) : undefined;
						pageSpecs.push({
							locale,
							route: unitRoute(locale, v.fiscalYear, slug, v.view),
							kind: "unit",
							slug,
							expectedExpenses: fig?.expenses ?? null,
						});
					}
				}
			}

			for (const spec of pageSpecs) {
				checkedPages += 1;
				const html = await readFile(routeToDistFile(distDir, spec.route), "utf8");
				const label = `${spec.locale}:${spec.route}`;

				// Requirement 2 & L3: headline figure matches the exact column of the API answer,
				// and pages whose column has no expenses carry no headline figure and show notReported.
				if (spec.kind === "investments" || spec.kind === "directory") {
					// Investments and directory pages do not render a single running-expenses headline figure.
					assert.doesNotMatch(
						html,
						/data-headline-figure/,
						`${label}: ${spec.kind} page has no running-expenses headline`,
					);
				} else if (spec.expectedExpenses !== null) {
					const actualHeadline = extractHeadlineFigure(html, label);
					assert.equal(
						actualHeadline,
						spec.expectedExpenses,
						`${label}: headline figure ${actualHeadline} must equal column (${col.fiscalYear}, ${col.role}) expenses ${spec.expectedExpenses}`,
					);
				} else {
					assert.doesNotMatch(
						html,
						/data-headline-figure/,
						`${label}: null expenses must not render data-headline-figure`,
					);
					const notRep = spec.locale === "de" ? "nicht ausgewiesen" : "not reported";
					const noRes = spec.locale === "de" ? "kein Teilergebnisplan" : "No partial result plan";
					assert.ok(
						html.includes(notRep) || html.includes(noRes),
						`${label}: null expenses page must state "${notRep}" or "${noRes}"`,
					);
				}

				// Requirement 4 & hh-web-context: header basis word (year pages only) & own-figure wording grep.
				const headerMatch = html.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i);
				assert.ok(headerMatch, `${label}: missing <header>`);
				const headerHtml = headerMatch[1];

				const ownText = extractOwnFiguresText(html);
				if (v.isActual) {
					assert.doesNotMatch(
						ownText,
						/\b(?:plant|geplant\w*|eingeplant\w*|planned)\b/i,
						`${label}: actual page must not say plant/geplant/planned of its own figures: "${ownText}"`,
					);
				} else {
					assert.doesNotMatch(
						ownText,
						/\b(?:tatsächlich\w*|actual\w*)\b/i,
						`${label}: planned view must not say tatsächlich/actual of its own figures: "${ownText}"`,
					);
				}

				if (v.isRootAlias) {
					// Pages outside /{year}/ carry neutral year nav in the header.
					assert.match(headerHtml, /class="plan-years\b/, `${label}: / holds neutral year nav`);
				} else {
					const expectedBasisWord = basisStatusWord(v.isActual ? "actual-provisional" : "plan", spec.locale);
					const basisSpan = headerHtml.match(/<span\b[^>]*data-header-basis[^>]*>([\s\S]*?)<\/span>/i);
					assert.ok(basisSpan, `${label}: year page header must hold basis text element`);
					assert.equal(stripTags(basisSpan[1]), expectedBasisWord, `${label}: header basis word`);
					assert.doesNotMatch(
						headerHtml,
						/data-control-bar|data-basis-switch|data-view-switch/,
						`${label}: no basis control may live inside <header>`,
					);

					// Year nav inside header: closed <details> lists fiscal years newest first with markers & one visible status word matching each linked page's basis (no aria-hidden twin).
					const yearNav = headerHtml.match(/<nav\b[^>]*class="plan-years[^"]*"[^>]*>([\s\S]*?)<\/nav>/i);
					assert.ok(yearNav, `${label}: missing year nav`);
					const detailsMatch = yearNav[1].match(/<details\b([^>]*)>([\s\S]*?)<\/details>/i);
					assert.ok(detailsMatch, `${label}: year nav missing <details>`);
					assert.doesNotMatch(detailsMatch[1], /\bopen\b/i, `${label}: year <details> must be closed`);
					const menuAnchors = [...detailsMatch[2].matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)];
					assert.equal(menuAnchors.length, navigable.length, `${label}: menu anchor count`);
					for (let idx = 0; idx < navigable.length; idx++) {
						const fy = navigable[idx];
						const [attrs, inner] = [menuAnchors[idx][1], menuAnchors[idx][2]];
						const href = attrs.match(/\bhref="([^"]+)"/i)?.[1];
						assert.ok(href, `${label}: menu entry ${fy.fiscal_year} missing href`);
						const expectedActual = targetPageIsActualForHref(fy, href, spec.locale);
						const expectedStatus = expectedActual ? "actual" : "plan";
						const targetBasis = resolvePageBasisForHref(fy, href, spec.locale);
						const statusWord = basisStatusWord(targetBasis, spec.locale);
						const escapedWord = statusWord.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
						assert.match(
							attrs,
							new RegExp(`data-year-status="${expectedStatus}"`),
							`${label}: year list entry ${fy.fiscal_year} (${href}) must have data-year-status="${expectedStatus}"`,
						);
						assert.match(
							inner,
							new RegExp(
								`class="year-mark is-${expectedStatus}[^"]*"[\\s\\S]*?${fy.fiscal_year}[\\s\\S]*?<span\\b[^>]*class="year-status-word[^"]*"[^>]*>\\s*${escapedWord}\\s*<\\/span>`,
							),
							`${label}: year list entry ${fy.fiscal_year} must have visual mark and visible status "${statusWord}"`,
						);
						assert.doesNotMatch(
							inner,
							/class="year-status-word[^"]*"[^>]*aria-hidden|aria-hidden[^>]*class="year-status-word/,
							`${label}: year list entry ${fy.fiscal_year} status word must not be aria-hidden (N6)`,
						);
						assert.doesNotMatch(
							inner,
							/class="sr-only"/,
							`${label}: year list entry ${fy.fiscal_year} must not carry a hidden sr-only twin (N6)`,
						);
					}

					// On-page basis control in the page head after <h1> via unified ControlBar:
					// <fieldset data-control-group="basis"> whenever the place exists in both bases, else p[data-basis-note].
					assert.match(html, /data-control-bar-wrap/, `${label}: missing ControlBar wrapper in page head after <h1>`);
					const basisGroupEl = html.match(/<fieldset\b[^>]*data-control-group="basis"[^>]*>([\s\S]*?)<\/fieldset>/i);
					const noteEl = html.match(/<p\b[^>]*data-basis-note="([^"]+)"[^>]*>([\s\S]*?)<\/p>/i);
					let placeExistsInOtherBasis = false;
					if (v.hasBoth && v.otherSource) {
						const otherPlan = plansByYear.get(v.otherSource.plan_year);
						const otherIndices = treesByPlan.get(v.otherSource.plan_year);
						if (spec.kind === "start") {
							placeExistsInOtherBasis = true;
						} else if (spec.kind === "lens") {
							const otherTree = otherPlan.lenses.includes(spec.lens) ? otherIndices[spec.lens] : null;
							const existsAsBranch = Boolean(
								otherTree?.byId.has(spec.node.id) &&
									(spec.node.kind === "root" || (otherTree.childrenByParent.get(spec.node.id)?.length ?? 0) > 0),
							);
							const existsAsUnit = Boolean(
								spec.node.kind === "unit" &&
									spec.node.unit &&
									(otherIndices.task.unitNodeBySlug.has(spec.node.unit.slug) ||
										otherIndices.department.unitNodeBySlug.has(spec.node.unit.slug)),
							);
							placeExistsInOtherBasis = existsAsBranch || existsAsUnit;
						} else if (spec.kind === "unit") {
							placeExistsInOtherBasis =
								otherIndices.task.unitNodeBySlug.has(spec.slug) ||
								otherIndices.department.unitNodeBySlug.has(spec.slug);
						} else if (spec.kind === "income") {
							const otherIncome = await loadJson(
								path.join(fixtureApiRoot, `v1/budget/999990000000/income/${v.fiscalYear}.json`),
							);
							const otherView = v.view === "default" ? "plan" : "default";
							placeExistsInOtherBasis =
								otherPlan.lenses.includes("task") && hasReportedIncomeKinds(selectIncomeView(otherIncome, otherView));
						} else if (spec.kind === "investments") {
							placeExistsInOtherBasis = hasDistinctInvestmentsPlan(v.fy);
						}
					}
					if (v.hasBoth && placeExistsInOtherBasis) {
						assert.ok(
							basisGroupEl,
							`${label}: hasBoth page whose place exists in both bases must render basis fieldset in ControlBar`,
						);
						const items = [
							...basisGroupEl[1].matchAll(/<(a|span)\b([^>]*data-control-option="([^"]+)"[^>]*)>([\s\S]*?)<\/\1>/gi),
						].map((m) => ({
							tag: m[1].toLowerCase(),
							attrs: m[2],
							option: m[3],
							href: m[2].match(/\bhref="([^"]+)"/i)?.[1] ?? null,
							ariaCurrent: m[2].match(/\baria-current="([^"]+)"/i)?.[1] ?? null,
							text: stripTags(m[4]),
						}));
						assert.deepEqual(
							items.map((l) => l.text),
							spec.locale === "de" ? ["Ergebnis", "Plan"] : ["Result", "Plan"],
							`${label}: basis switch labels`,
						);
						assert.equal(items[0].ariaCurrent, v.view === "default" ? "true" : null, `${label}: actual aria-current`);
						assert.equal(items[1].ariaCurrent, v.view === "plan" ? "true" : null, `${label}: planned aria-current`);
						for (const item of items) {
							if (item.ariaCurrent === "true") {
								assert.equal(item.tag, "span", `${label}: active basis choice must be text <span>, not a link`);
							} else {
								assert.equal(item.tag, "a", `${label}: inactive basis choice must be <a>`);
								await access(routeToDistFile(distDir, item.href));
							}
						}
					} else {
						assert.equal(
							basisGroupEl,
							null,
							`${label}: page without in-place other basis must not render basis fieldset`,
						);
						assert.ok(noteEl, `${label}: year page without in-place switch must hold p[data-basis-note]`);
						if (v.hasBoth) {
							assert.equal(
								noteEl[1],
								"fallback",
								`${label}: hasBoth page missing in other basis must use fallback note`,
							);
						}
					}
				}

				// Requirement 8: source notice names source plan + column, and actual caveat on actual views only.
				const t = spec.locale === "de" ? de : en;
				const plainText = stripTags(html);
				const expectedColText = t.source.sourceColumn[v.source.role]
					.replace("{sourcePlanYear}", String(v.source.plan_year))
					.replace("{year}", String(v.fiscalYear));
				assert.ok(
					plainText.includes(expectedColText),
					`${label}: source notice must name plan and column "${expectedColText}"`,
				);
				if (v.isActual) {
					const expectedCaveat = t.source.actualCaveat.replace("{sourcePlanYear}", String(v.source.plan_year));
					assert.ok(
						plainText.includes(expectedCaveat),
						`${label}: actual view source notice must include provisional caveat "${expectedCaveat}"`,
					);
				} else {
					assert.equal(
						html.includes("data-source-actual-caveat"),
						false,
						`${label}: planned view must not render actual caveat`,
					);
				}

				// Requirement 10: unit pages mark the view's column in tables and chart.
				if (spec.kind === "unit") {
					const activeThs = [...html.matchAll(/<th\b[^>]*data-active-col="true"[^>]*>([\s\S]*?)<\/th>/gi)];
					assert.ok(activeThs.length >= 1, `${label}: unit tables must mark the active view column`);
					for (const th of activeThs) {
						assert.ok(
							th[1].includes(String(v.fiscalYear)),
							`${label}: active table column header must be ${v.fiscalYear}, got "${stripTags(th[1])}"`,
						);
					}
					const activeChartGroups = [...html.matchAll(/<g\b([^>]*data-chart-active="true"[^>]*)>/gi)];
					assert.equal(activeChartGroups.length, 1, `${label}: unit chart must mark exactly one active column`);
					assert.match(
						activeChartGroups[0][1],
						new RegExp(`data-chart-col="${v.fiscalYear}"`),
						`${label}: active chart column must be ${v.fiscalYear}`,
					);
					assert.match(
						activeChartGroups[0][1],
						new RegExp(`data-chart-role="${v.source.role}"`),
						`${label}: active chart column role must be ${v.source.role}`,
					);
				}
			}
		}

		// Confirm we walked every non-redirect fiscal-year/view HTML page (all built HTML minus overview/data/method/glossary/askAi/questions x2 + 404.html = 13,
		// minus redirect stubs [retired task-root + duplicate /plan/ + /verlauf/ & /en/trend/], and minus /verlauf/aufgabe/ & /en/trend/task/ pages).
		let redirectCount = 0;
		for (const rel of allHtml) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) {
				redirectCount += 1;
			}
		}
		const trendCount = allHtml.filter((rel) => /^(?:verlauf\/aufgabe|en\/trend\/task)\//.test(rel)).length;
		const supplementCount = allHtml.filter((rel) => /^(?:en\/)?[0-9]{4}\/(?:nachtrag|supplement)\//.test(rel)).length;
		assert.ok(trendCount >= 2, "Expected trend pages under /verlauf/aufgabe/ and /en/trend/task/");
		assert.equal(supplementCount, 2, "Expected 2026 supplement pages in both DE and EN");
		assert.equal(
			checkedPages,
			allHtml.length - 13 - redirectCount - trendCount - supplementCount,
			"Must have walked every non-redirect fiscal-year/view HTML page",
		);

		// Requirement 5 & hh-web-context req 7: in-place basis switch vs fallback note on 2024.
		const switchHref = async (route, option) => {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const basisGroup = html.match(/<fieldset\b[^>]*data-control-group="basis"[^>]*>([\s\S]*?)<\/fieldset>/i);
			assert.ok(basisGroup, `${route}: missing basis group in ControlBar`);
			const m = basisGroup[1].match(new RegExp(`<a\\b[^>]*href="([^"]+)"[^>]*data-control-option="${option}"`, "i"));
			assert.ok(m, `${route}: missing basis switch option "${option}"`);
			return m[1];
		};
		const noteHref = async (route) => {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const m = html.match(/<p\b[^>]*data-basis-note="fallback"[^>]*>[\s\S]*?<a\b[^>]*href="([^"]+)"/i);
			assert.ok(m, `${route}: missing fallback basis note with link`);
			return m[1];
		};
		assert.equal(await switchHref("/2024/aufgabe/area-1/", "planned"), "/2024/plan/aufgabe/area-1/");
		assert.equal(await switchHref("/2024/plan/aufgabe/area-1/", "actual"), "/2024/aufgabe/area-1/");
		assert.equal(await noteHref("/2024/aufgabe/unassigned/"), "/2024/plan/");
		assert.equal(
			await switchHref("/2024/einheit/produktbudget-11101/", "planned"),
			"/2024/plan/einheit/produktbudget-11101/",
		);
		assert.equal(await noteHref("/2024/einheit/produktbudget-11203/"), "/2024/plan/aufgabe/unit-produktbudget-11201/");
		assert.equal(await noteHref("/2024/plan/einheit/produktbudget-21199/"), "/2024/aufgabe/group-2-1/");
		assert.equal(await noteHref("/en/2024/task/unassigned/"), "/en/2024/plan/");
		assert.equal(await noteHref("/en/2024/plan/unit/produktbudget-21199/"), "/en/2024/task/group-2-1/");

		// Overview page actual card (2024) shows income, expenses, result, plus same-year planned expenses and diff, and links to /2024/.
		for (const [locale, homeRoute, expectedYearHref] of [
			["de", "/", "/2024/"],
			["en", "/en/", "/en/2024/"],
		]) {
			const htmlHome = await readFile(routeToDistFile(distDir, homeRoute), "utf8");
			const cardMatch = htmlHome.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i);
			assert.ok(cardMatch, `${locale}:${homeRoute}: missing actual overview card`);
			const cardHtmlWithoutResultDiff = cardMatch[1].replace(/<p\b[^>]*data-card-result-diff[^>]*>[\s\S]*?<\/p>/gi, "");
			const srAmounts = [...cardHtmlWithoutResultDiff.matchAll(/<span\b[^>]*class="sr-only"[^>]*>([^<]+)<\/span>/gi)]
				.map((x) => x[1].trim())
				.filter((text) => /\d/.test(text))
				.map((text) => parseExactEuro(text));
			assert.deepEqual(
				srAmounts,
				[19_000_000, 18_400_000, 600_000, 15_300_000, 3_100_000],
				`${locale}:${homeRoute}: actual card must hold [income, expenses, result, planned, diff]`,
			);
			assert.match(
				cardMatch[1],
				/data-card-result-diff/,
				`${locale}:${homeRoute}: actual card must also compare actual vs planned result`,
			);
			assert.ok(
				cardMatch[1].includes(`href="${expectedYearHref}"`),
				`${locale}:${homeRoute}: actual card must link to ${expectedYearHref}`,
			);
		}

		// Requirement 9 + hh-web-order Req 3: on 2024 actual (plan 2026 col 0), Explain omits
		// change (no earlier column in plan 2026); on the year's root it also omits composition
		// and coverage (rendering bridge only), while on non-root actual levels it renders
		// composition, coverage and bridge.
		for (const [locale, route] of [
			["de", "/2024/"],
			["en", "/en/2024/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(
				html,
				/data-explain-part="composition"/,
				`${locale}:${route}: root Explain omits composition`,
			);
			assert.doesNotMatch(html, /data-explain-part="coverage"/, `${locale}:${route}: root Explain omits coverage`);
			assert.match(html, /data-explain-part="bridge"/, `${locale}:${route}: Explain must render bridge`);
			assert.doesNotMatch(
				html,
				/data-explain-part="change"/,
				`${locale}:${route}: Explain must leave out change when source plan holds no earlier column`,
			);
		}
		for (const [locale, route] of [
			["de", "/2024/aufgabe/area-1/"],
			["en", "/en/2024/task/area-1/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.match(html, /data-explain-part="composition"/, `${locale}:${route}: Explain must render composition`);
			assert.match(html, /data-explain-part="coverage"/, `${locale}:${route}: Explain must render coverage`);
			assert.match(html, /data-explain-part="bridge"/, `${locale}:${route}: Explain must render bridge`);
			assert.doesNotMatch(
				html,
				/data-explain-part="change"/,
				`${locale}:${route}: Explain must leave out change when source plan holds no earlier column`,
			);
		}

		// Requirement 8 / hh-web-accounts Req 3: Method page explains the fiscal-year rule in both languages (provisional, never audited).
		const deMethod = await readFile(routeToDistFile(distDir, routes.method.de), "utf8");
		assert.ok(deMethod.includes("Ist-Ergebnis vor Plan"), "German method page must explain actual-before-plan rule");
		assert.ok(
			deMethod.includes("Es ist deshalb vorläufig."),
			"German method page must carry the exact provisional sentence",
		);
		assert.doesNotMatch(deMethod, /kein geprüfter Jahresabschluss/i);
		const enMethod = await readFile(routeToDistFile(distDir, routes.method.en), "utf8");
		assert.ok(
			enMethod.includes("actual result before plan"),
			"English method page must explain actual-before-plan rule",
		);
		assert.ok(
			enMethod.includes("It is therefore provisional."),
			"English method page must carry the exact provisional sentence",
		);
		assert.doesNotMatch(enMethod, /no audited annual account/i);

		// Requirement 11: Data page renders fiscal-years table with year, best figure, and source plan.
		for (const [locale, route] of [
			["de", routes.data.de],
			["en", routes.data.en],
		]) {
			const t = locale === "de" ? de : en;
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const tableMatch = html.match(/<table\b[^>]*data-fiscal-years-table[^>]*>([\s\S]*?)<\/table>/i);
			assert.ok(tableMatch, `${locale} data page missing fiscal-years table`);
			const tableHtml = tableMatch[1];
			for (const fy of budget.years) {
				const rowMatch = tableHtml.match(
					new RegExp(`<tr\\b[^>]*data-fiscal-year="${fy.fiscal_year}"[^>]*>([\\s\\S]*?)<\\/tr>`, "i"),
				);
				assert.ok(rowMatch, `${locale} data page missing fiscal-year row for ${fy.fiscal_year}`);
				assert.ok(
					rowMatch[1].includes(t.roles[fy.best.role]),
					`${locale} data page row ${fy.fiscal_year} must name best figure "${t.roles[fy.best.role]}"`,
				);
				const expectedPlan = (
					fy.status === "actual" ? t.pages.data.yearsSourcePlanActual : t.pages.data.yearsSourcePlan
				).replace("{planYear}", String(fy.best.plan_year));
				assert.ok(
					rowMatch[1].includes(expectedPlan),
					`${locale} data page row ${fy.fiscal_year} must name source plan "${expectedPlan}"`,
				);
				if (fy.status === "planning") {
					assert.doesNotMatch(rowMatch[1], /<a\b/i, `${locale} data page planning row ${fy.fiscal_year} must not link`);
				} else {
					assert.match(
						rowMatch[1],
						new RegExp(`href="${yearRoute(locale, fy.fiscal_year, "default").replaceAll("/", "\\/")}"`),
						`${locale} data page row ${fy.fiscal_year} must link to its year page`,
					);
				}
			}
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("Requirement 3: / never picks a planning year even when only actual and planning years exist", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-start-planning-"));
	const tmpApi = path.join(tmpBase, "api");
	const tmpOut = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, tmpApi, { recursive: true });
		const budgetPath = path.join(tmpApi, "v1/budget/999990000000.json");
		const budget = await loadJson(budgetPath);
		// Keep only 2024 (actual) and 2027 (planning) in Budget.years so 2027 is newest but planning.
		budget.years = computeFiscalYears(budget.plans).filter((y) => y.fiscal_year === 2024 || y.fiscal_year === 2027);
		await writeFile(budgetPath, JSON.stringify(budget, null, 2), "utf8");

		buildSiteToOutDir(tmpApi, tmpOut);

		const deHome = await readFile(routeToDistFile(tmpOut, "/"), "utf8");
		assert.match(
			deHome,
			/data-overview-card="actual"[^>]*data-card-year="2024"/,
			"/ must show 2024 actual card, never 2027 planning",
		);
		assert.doesNotMatch(deHome, /data-overview-card="plan"/, "/ must hold only one card when no plan year exists");
		assert.equal(extractHeadlineFigure(deHome, "de:/"), 18_400_000);

		const enHome = await readFile(routeToDistFile(tmpOut, "/en/"), "utf8");
		assert.match(
			enHome,
			/data-overview-card="actual"[^>]*data-card-year="2024"/,
			"/en/ must show 2024 actual card, never 2027 planning",
		);
		assert.doesNotMatch(enHome, /data-overview-card="plan"/, "/en/ must hold only one card when no plan year exists");
		assert.equal(extractHeadlineFigure(enHome, "en:/en/"), 18_400_000);

		const built = (await collectFiles(tmpOut)).filter((f) => f.endsWith(".html"));
		assert.equal(
			built.some((f) => /^(?:en\/)?2027\//.test(f)),
			false,
			"Planning year 2027 must get no built page",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Requirement 12: docs/ideas/haushalt-portal.md views table names the fiscal-year and plan addresses", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	const viewsSection = doc.split("## The views")[1]?.split("## ")[0] ?? "";
	assert.ok(viewsSection.length > 0, "Missing '## The views' section in docs/ideas/haushalt-portal.md");
	for (const addr of ["/{year}/", "/{year}/plan/", "/{year}/aufgabe/", "/{year}/amt/", "/{year}/einheit/{slug}/"]) {
		assert.ok(viewsSection.includes(addr), `Views table must name address "${addr}"`);
	}
});
