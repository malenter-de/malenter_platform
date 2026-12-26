// Built-HTML and built-CSS verification for hh-web-context:
// Req 1: one fiscal-year nav in <header> on /{year}/ pages (<=2 neighbour links + closed <details> with year-only summary)
// Req 2: <details> lists all actual/plan years newest first with status alt, aria-current, decade headings >12, O(1) header outside <details> (25 vs 2 years)
// Req 3: rule 3 target resolution (same basis -> default, same node/unit -> nearest task ancestor -> year root), data-year-fallback, ↑, aria-label, neighbour legend
// Req 4: neighbour links strictly fiscal_year - 1 and fiscal_year + 1 when navigable (gaps produce no neighbour)
// Req 5: pages outside /{year}/ hold no such nav
// Req 6: header basis word after year nav from 48rem, hidden below 48rem, no basis control in <header>
// Req 7: first element after <h1> is 2-link basis <nav> when place exists in both bases, else p[data-basis-note] for plan-only / actual-only / fallback with 1 link
// Req 8: "kein geprüfter Jahresabschluss" / "no audited annual account" wherever a result is named with source; no "abgerechnet", no "noch nicht veröffentlicht"
// Req 9: <details> panel in-flow below 48rem (no fixed/absolute), max-height + overflow-y: auto from 48rem
// Req 10: concept doc rule 14 updated

import assert from "node:assert/strict";
import { access, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeFiscalYears } from "../scripts/gen-fixture-years.mjs";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { resolvePageBasisForHref } from "../src/lib/budget.ts";
import { basisStatusWord } from "../src/lib/plan-header.ts";
import { fill } from "../src/lib/text.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");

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

function routeFromHtmlRel(relPath) {
	if (relPath === "index.html") return "/";
	return `/${relPath.replace(/\/index\.html$/, "")}/`;
}

function stripTags(html) {
	return html
		.replace(
			/<span\b[^>]*\bclass="term-inline[^"]*"[^>]*>\s*<button\b[^>]*>([\s\S]*?)<\/button>\s*(?:<a\b[^>]*class="term-fallback-link[^"]*"[^>]*>[\s\S]*?<\/a>\s*)?<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>\s*<\/span>/gi,
			"$1",
		)
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

function domText(html) {
	return html
		.replace(
			/<span\b[^>]*\bclass="term-inline[^"]*"[^>]*>\s*<button\b[^>]*>([\s\S]*?)<\/button>\s*(?:<a\b[^>]*class="term-fallback-link[^"]*"[^>]*>[\s\S]*?<\/a>\s*)?<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>\s*<\/span>/gi,
			"$1",
		)
		.replace(/<[^>]+>/g, "")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

function parseAnchors(fragmentHtml) {
	return [...fragmentHtml.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)].map((m) => {
		const attrs = m[1];
		return {
			attrs,
			href: attrs.match(/\bhref="([^"]+)"/i)?.[1] ?? null,
			ariaCurrent: attrs.match(/\baria-current="([^"]+)"/i)?.[1] ?? null,
			ariaLabel: attrs.match(/\baria-label="([^"]+)"/i)?.[1] ?? null,
			hasFallback: /\bdata-year-fallback\b/i.test(attrs),
			rawInner: m[2],
			text: stripTags(m[2]),
		};
	});
}

function extractCssRules(css) {
	const rules = [];
	let i = 0;
	while (i < css.length) {
		const openIdx = css.indexOf("{", i);
		if (openIdx === -1) break;
		const header = css.slice(i, openIdx).trim();
		let depth = 1;
		let j = openIdx + 1;
		while (j < css.length && depth > 0) {
			if (css[j] === "{") depth += 1;
			else if (css[j] === "}") depth -= 1;
			j += 1;
		}
		const body = css.slice(openIdx + 1, j - 1);
		i = j;
		if (header.startsWith("@media")) {
			for (const inner of extractCssRules(body)) {
				rules.push({ media: header, selector: inner.selector, body: inner.body });
			}
		} else if (!header.startsWith("@")) {
			rules.push({ media: null, selector: header, body });
		}
	}
	return rules;
}

function countElementsOutsideDetails(headerHtml) {
	const withoutDetails = headerHtml.replace(/<details\b[^>]*>[\s\S]*?<\/details>/gi, "");
	const openingTags = withoutDetails.match(/<[a-z][a-z0-9-]*(?:\s|>)/gi) ?? [];
	return openingTags.length;
}

/**
 * Create a minimal valid frozen API directory for an arbitrary list of plan
 * years, computing `Budget.years` through `scripts/gen-fixture-years.mjs`.
 */
async function createSyntheticApi(targetDir, planSpecs) {
	const ars = "999990000001";
	const area = { ars, name: "Testdorf" };
	const release = { label: "2026-12-17.1", released_at: "2026-12-17T10:00:00Z", licence: "CC-BY-4.0" };
	const sortedSpecs = [...planSpecs].sort((a, b) => b.planYear - a.planYear);

	const budgetDir = path.join(targetDir, "v1/budget");
	const arsDir = path.join(budgetDir, ars);
	await mkdir(arsDir, { recursive: true });

	await writeFile(
		path.join(targetDir, "v1/budget.json"),
		JSON.stringify({ release, budgets: [{ area, plan_years: sortedSpecs.map((s) => s.planYear) }] }),
		"utf8",
	);

	const plans = [];
	const documents = [];

	for (const spec of sortedSpecs) {
		const py = spec.planYear;
		const doc = {
			plan_year: py,
			kind: "budget_plan",
			title: `Haushaltsplan ${py} der Gemeinde Testdorf`,
			official_url: `https://example.invalid/testdorf/haushalt-${py}.pdf`,
			sha256: String(py).padStart(64, "0"),
			pages: 40,
			fetched_at: `${py}-01-10T08:00:00Z`,
			tables: 1,
			held_back: 0,
		};
		documents.push(doc);

		const cols = spec.columns.map((c, idx) => ({
			column: idx + 1,
			kind: c.role === "actual" ? "result" : "plan",
			role: c.role,
			fiscal_year: c.fiscalYear,
		}));
		const totals = spec.columns.map((c) => ({
			fiscal_year: c.fiscalYear,
			role: c.role,
			income: 1_000_000,
			expenses: 900_000,
			result: 100_000,
		}));

		plans.push({ plan_year: py, document: doc, units: 1, totals });

		const planDir = path.join(arsDir, "plans", String(py));
		await mkdir(path.join(planDir, "lenses"), { recursive: true });
		await mkdir(path.join(planDir, "units"), { recursive: true });

		const unitRef = {
			slug: "produktbudget-11101",
			level: "Produktbudget",
			key: "11101",
			code: "1.1.1",
			name: "Verwaltung",
		};
		const childUnitRef = {
			slug: "produktbudget-11102",
			level: "Produkt",
			key: "11102",
			code: "1.1.1.1",
			name: "Kanzlei",
		};
		const hasDept = Boolean(spec.withDepartmentLens);
		const lenses = hasDept ? ["task", "department"] : ["task"];
		const unitCount = hasDept ? 2 : 1;

		await writeFile(
			path.join(arsDir, "plans", `${py}.json`),
			JSON.stringify({
				release,
				area,
				plan_year: py,
				document: doc,
				units: unitCount,
				columns: cols,
				totals,
				lenses,
			}),
			"utf8",
		);

		const nodes = [
			{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: totals },
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Innere Verwaltung",
				code: "1",
				unit: null,
				figures: totals,
			},
			{
				id: "unit-produktbudget-11101",
				parent: "area-1",
				kind: "unit",
				label: "Verwaltung",
				code: "1.1.1",
				unit: unitRef,
				figures: totals,
			},
			...(hasDept
				? [
						{
							id: "unit-produktbudget-11102",
							parent: "unit-produktbudget-11101",
							kind: "unit",
							label: "Kanzlei",
							code: "1.1.1.1",
							unit: childUnitRef,
							figures: totals,
						},
					]
				: []),
		];
		await writeFile(
			path.join(planDir, "lenses/task.json"),
			JSON.stringify({ release, area, plan_year: py, lens: "task", nodes }),
			"utf8",
		);
		if (hasDept) {
			const deptNodes = [
				{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: totals },
				{
					id: "dept-1",
					parent: "root",
					kind: "department",
					label: "Amt I",
					code: "I",
					unit: null,
					figures: totals,
				},
				{
					id: "unit-produktbudget-11101",
					parent: "dept-1",
					kind: "unit",
					label: "Verwaltung",
					code: "1.1.1",
					unit: unitRef,
					figures: totals,
				},
				{
					id: "unit-produktbudget-11102",
					parent: "unit-produktbudget-11101",
					kind: "unit",
					label: "Kanzlei",
					code: "1.1.1.1",
					unit: childUnitRef,
					figures: totals,
				},
			];
			await writeFile(
				path.join(planDir, "lenses/department.json"),
				JSON.stringify({ release, area, plan_year: py, lens: "department", nodes: deptNodes }),
				"utf8",
			);
		}
		const makeUnitPayload = (ref, taskTrail, deptTrail, children) => ({
			release,
			area,
			plan_year: py,
			document: doc,
			unit: ref,
			trails: { task: taskTrail, department: deptTrail },
			children,
			tables: [
				{
					statement: "result",
					part: 1,
					detailed: false,
					pages: [10],
					check: "exact",
					columns: cols,
					lines: [
						{
							row: 18,
							item: null,
							breakdown: null,
							total: true,
							groups: [],
							label: "Summe der Aufwendungen",
							page: 10,
							amounts: totals.map((t) => t.expenses),
						},
					],
				},
			],
		});
		await writeFile(
			path.join(planDir, "units/produktbudget-11101.json"),
			JSON.stringify(
				makeUnitPayload(
					unitRef,
					[
						{ id: "root", kind: "root", label: "Gesamthaushalt" },
						{ id: "area-1", kind: "area", label: "Innere Verwaltung" },
						{ id: "unit-produktbudget-11101", kind: "unit", label: "Verwaltung" },
					],
					hasDept
						? [
								{ id: "root", kind: "root", label: "Gesamthaushalt" },
								{ id: "dept-1", kind: "department", label: "Amt I" },
								{ id: "unit-produktbudget-11101", kind: "unit", label: "Verwaltung" },
							]
						: [
								{ id: "root", kind: "root", label: "Gesamthaushalt" },
								{ id: "unit-produktbudget-11101", kind: "unit", label: "Verwaltung" },
							],
					hasDept ? [childUnitRef] : [],
				),
			),
			"utf8",
		);
		if (hasDept) {
			await writeFile(
				path.join(planDir, "units/produktbudget-11102.json"),
				JSON.stringify(
					makeUnitPayload(
						childUnitRef,
						[
							{ id: "root", kind: "root", label: "Gesamthaushalt" },
							{ id: "area-1", kind: "area", label: "Innere Verwaltung" },
							{ id: "unit-produktbudget-11101", kind: "unit", label: "Verwaltung" },
							{ id: "unit-produktbudget-11102", kind: "unit", label: "Kanzlei" },
						],
						[
							{ id: "root", kind: "root", label: "Gesamthaushalt" },
							{ id: "dept-1", kind: "department", label: "Amt I" },
							{ id: "unit-produktbudget-11101", kind: "unit", label: "Verwaltung" },
							{ id: "unit-produktbudget-11102", kind: "unit", label: "Kanzlei" },
						],
						[],
					),
				),
				"utf8",
			);
		}
	}

	const years = computeFiscalYears(plans);
	await writeFile(path.join(budgetDir, `${ars}.json`), JSON.stringify({ release, area, plans, years }), "utf8");
	await writeFile(path.join(arsDir, "documents.json"), JSON.stringify({ release, area, documents }), "utf8");
}

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir);
}

test("Requirements 1, 2, 3, 4, 5, 6, 7, 8, 9: fixture build satisfies all context, header, basis, wording and CSS rules", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-context-"));

	try {
		runAstroBuild(fixtureApiRoot, distDir);

		const allFiles = await collectFiles(distDir);
		const htmlFiles = allFiles.filter((f) => f.endsWith(".html"));
		const cssFiles = allFiles.filter((f) => f.endsWith(".css"));
		assert.ok(htmlFiles.length > 0 && cssFiles.length > 0);

		const fileCss = (await Promise.all(cssFiles.map((f) => readFile(path.join(distDir, f), "utf8")))).join("\n");
		// Astro inlines a small style sheet into the pages that use it, so the
		// rules of a component are in the CSS files or in a page's <style>.
		const pagesWithStyles = await Promise.all(
			allFiles.filter((f) => f.endsWith(".html")).map((f) => readFile(path.join(distDir, f), "utf8")),
		);
		const inlineCss = [
			...new Set(
				pagesWithStyles.flatMap((html) => [...html.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi)].map((m) => m[1])),
			),
		].join("\n");
		const allCss = `${fileCss}\n${inlineCss}`;
		const cssRules = extractCssRules(allCss);

		// hh-web-yearnav Req 3 & 5 CSS: .header-basis stays visible at every width (never display: none),
		// .header-context is sticky below 48rem, and .year-menu scrolls with max-height from 48rem.
		const basisHiddenRule = cssRules.find(
			(r) => /\.header-basis(?![\w-])/.test(r.selector) && /display\s*:\s*none/i.test(r.body),
		);
		assert.equal(basisHiddenRule, undefined, "Req 3: .header-basis must stay visible at every width");

		const stickyHeaderContextBelow48 = cssRules.find((r) => {
			if (!r.media || !/\.header-context(?![\w-])/.test(r.selector) || !/position\s*:\s*sticky/i.test(r.body)) {
				return false;
			}
			const m = r.media.match(/(?:max-width\s*:\s*|width\s*<=\s*)([\d.]+)rem/i);
			return m !== null && Number.parseFloat(m[1]) <= 48;
		});
		assert.ok(stickyHeaderContextBelow48, "Req 5: .header-context must be position: sticky below 48rem");

		const panelDesktopScroll = cssRules.find(
			(r) =>
				r.media !== null &&
				/(?:min-width\s*:\s*48rem|width\s*>=\s*48rem)/i.test(r.media) &&
				/\.year-menu(?![\w-])/.test(r.selector) &&
				/max-height\s*:/i.test(r.body) &&
				/overflow-y\s*:\s*auto/i.test(r.body),
		);
		assert.ok(panelDesktopScroll, "Req 9: .year-menu from 48rem must set max-height and overflow-y: auto");

		const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
		const navigableYears = budget.years
			.filter((y) => y.status === "actual" || y.status === "plan")
			.sort((a, b) => b.fiscal_year - a.fiscal_year);
		const navigableSet = new Set(navigableYears.map((y) => y.fiscal_year));

		let yearPageCount = 0;
		let nonYearPageCount = 0;

		for (const rel of htmlFiles) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			const route = routeFromHtmlRel(rel);
			const locale = route === "/en/" || route.startsWith("/en/") ? "en" : "de";
			const t = locale === "de" ? de : en;
			const label = `${locale}:${route}`;

			// Redirect stubs (retired task-root addresses and duplicate /plan/ routes) have no header shell.
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) {
				continue;
			}

			// Requirement 8: no built page contains "abgerechnet" or "noch nicht veröffentlicht".
			assert.doesNotMatch(html, /abgerechnet/i, `${label}: must not contain "abgerechnet"`);
			assert.doesNotMatch(html, /noch nicht veröffentlicht/i, `${label}: must not contain "noch nicht veröffentlicht"`);

			const headerMatch = html.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i);
			assert.ok(headerMatch, `${label}: missing <header>`);
			const headerHtml = headerMatch[1];

			const yearNavLabel = t.ui.planYears;
			const yearLabelMatchesInDoc = [...html.matchAll(new RegExp(`\\baria-label="${yearNavLabel}"`, "g"))];
			const yearMatch = route.match(/^\/(?:en\/)?(\d{4})(\/plan)?\//);

			if (!yearMatch) {
				nonYearPageCount += 1;
				// hh-web-yearnav Req 1: pages outside /{year}/ hold the neutral year menu ("Jahr wählen" / "Choose a year"),
				// with no neighbour links and no header basis text.
				assert.equal(
					yearLabelMatchesInDoc.length,
					1,
					`${label}: Req 1 — page outside /{year}/ must hold neutral year nav`,
				);
				assert.doesNotMatch(headerHtml, /data-header-basis\b/, `${label}: page outside /{year}/ holds no basis word`);
				assert.doesNotMatch(
					headerHtml,
					/data-year-neighbor=/,
					`${label}: page outside /{year}/ must hold no neighbour links`,
				);
				continue;
			}

			yearPageCount += 1;
			const fiscalYear = Number.parseInt(yearMatch[1], 10);
			const isPlanView = yearMatch[2] === "/plan";
			const fyEntry = navigableYears.find((y) => y.fiscal_year === fiscalYear);
			assert.ok(fyEntry, `${label}: fiscal year ${fiscalYear} must be navigable`);
			const isActual = fyEntry.status === "actual" && !isPlanView;

			// Requirement 1: exactly one nav labelled "Haushaltsjahr"/"Fiscal year" in <header>, none elsewhere.
			assert.equal(
				yearLabelMatchesInDoc.length,
				1,
				`${label}: Req 1 — document must hold exactly one "${yearNavLabel}"`,
			);
			const yearNavMatches = [
				...headerHtml.matchAll(
					new RegExp(`<nav\\b[^>]*\\baria-label="${yearNavLabel}"[^>]*>([\\s\\S]*?)<\\/nav>`, "gi"),
				),
			];
			assert.equal(yearNavMatches.length, 1, `${label}: Req 1 — <header> must hold one "${yearNavLabel}" nav`);
			const yearNavBody = yearNavMatches[0][1];

			// Requirement 1 & 2: one closed <details> whose <summary> text is the page's year and nothing else.
			const detailsMatches = [...yearNavBody.matchAll(/<details\b([^>]*)>([\s\S]*?)<\/details>/gi)];
			assert.equal(detailsMatches.length, 1, `${label}: Req 1 — year nav must hold exactly one <details>`);
			assert.doesNotMatch(detailsMatches[0][1], /\bopen\b/i, `${label}: Req 1 — <details> must be closed`);
			const summaryMatch = detailsMatches[0][2].match(/<summary\b[^>]*>([\s\S]*?)<\/summary>/i);
			assert.ok(summaryMatch, `${label}: Req 1 — <details> missing <summary>`);
			assert.equal(
				stripTags(summaryMatch[1]),
				String(fiscalYear),
				`${label}: Req 1 — <summary> text must be the page's year and nothing else`,
			);

			// Requirement 1 & 4: outside <details>, at most two neighbour links for fiscal_year - 1 and fiscal_year + 1.
			const outsideDetails = yearNavBody.replace(/<details\b[^>]*>[\s\S]*?<\/details>/gi, "");
			const neighborLinks = parseAnchors(outsideDetails);
			assert.ok(neighborLinks.length <= 2, `${label}: Req 1 — at most two neighbour links`);
			const expectedNeighborYears = [fiscalYear - 1, fiscalYear + 1].filter((y) => navigableSet.has(y));
			assert.deepEqual(
				neighborLinks.map((a) => Number.parseInt(a.text.replace("↑", "").trim(), 10)),
				expectedNeighborYears,
				`${label}: Req 4 — neighbour links must match navigable fiscal_year ± 1`,
			);

			for (const nb of neighborLinks) {
				assert.ok(nb.href, `${label}: neighbour link missing href`);
				await access(routeToDistFile(distDir, nb.href));
				const nbYear = nb.text.replace("↑", "").trim();
				assert.ok(nb.ariaLabel?.includes(nbYear), `${label}: neighbour aria-label must name ${nbYear}`);
				if (nb.hasFallback) {
					assert.ok(nb.text.includes("↑"), `${label}: Req 3 — fallback neighbour link must show visible ↑`);
					assert.ok(
						nb.ariaLabel?.includes("nur ") ||
							nb.ariaLabel?.includes("only ") ||
							nb.ariaLabel?.includes("whole budget only"),
						`${label}: hh-web-yearnav Req 4 — fallback neighbour aria-label must name fallback target ("${nb.ariaLabel}")`,
					);
				} else {
					assert.equal(nb.text, nbYear, `${label}: Req 1 — neighbour link text must be the year`);
				}
			}

			// Requirement 2 & 3: <details> lists every actual/plan year newest first with status alt & fallback marks.
			const menuLinks = parseAnchors(detailsMatches[0][2]);
			assert.equal(menuLinks.length, navigableYears.length, `${label}: Req 2 — <details> lists every navigable year`);
			assert.deepEqual(
				menuLinks.map((l) => {
					const m = l.rawInner.match(/<span\b[^>]*class="year-num[^"]*"[^>]*>\s*(\d{4})\s*<\/span>/i);
					return m ? Number.parseInt(m[1], 10) : null;
				}),
				navigableYears.map((y) => y.fiscal_year),
				`${label}: Req 2 — <details> lists years newest first`,
			);
			// Fixture has 4 years (<= 12): no decade headings inside <details>.
			assert.doesNotMatch(
				detailsMatches[0][2],
				/<h[1-6]\b/i,
				`${label}: Req 2 — <=12 years must have no decade headings`,
			);

			for (let idx = 0; idx < menuLinks.length; idx++) {
				const link = menuLinks[idx];
				const fy = navigableYears[idx];
				const targetBasis = resolvePageBasisForHref(fy, link.href, locale);
				const statusWord = basisStatusWord(targetBasis, locale);
				const escapedStatusWord = statusWord.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
				await access(routeToDistFile(distDir, link.href));
				assert.match(
					link.rawInner,
					new RegExp(`<span\\b[^>]*class="year-status-word[^"]*"[^>]*>\\s*${escapedStatusWord}\\s*<\\/span>`),
					`${label}: Req 2/H3 — year ${fy.fiscal_year} link (${link.href}) must show visible status "${statusWord}"`,
				);
				assert.doesNotMatch(
					link.rawInner,
					/class="year-status-word[^"]*"[^>]*aria-hidden|aria-hidden[^>]*class="year-status-word/,
					`${label}: N6 — year ${fy.fiscal_year} status word must not carry aria-hidden`,
				);
				assert.doesNotMatch(
					link.rawInner,
					/class="sr-only"/,
					`${label}: N6 — year ${fy.fiscal_year} link must not carry a hidden sr-only twin`,
				);
				if (fy.fiscal_year === fiscalYear) {
					assert.equal(link.ariaCurrent, "true", `${label}: Req 2 — current year carries aria-current`);
				} else {
					assert.equal(link.ariaCurrent, null, `${label}: Req 2 — other year has no aria-current`);
				}
				if (link.hasFallback) {
					assert.ok(link.text.includes("↑"), `${label}: Req 3 — fallback menu link shows ↑`);
					assert.ok(
						link.ariaLabel?.includes("nur ") ||
							link.ariaLabel?.includes("only ") ||
							link.ariaLabel?.includes("whole budget only"),
						`${label}: Req 4 — fallback menu link aria-label names target ("${link.ariaLabel}")`,
					);
					assert.ok(
						link.ariaLabel?.includes(statusWord),
						`${label}: Req 2+3 — fallback menu link aria-label preserves status "${statusWord}"`,
					);
				}
			}

			// Requirement 6 + hh-web-yearnav Req 3: year nav followed inside <header> by text element with basis word; no basis control in <header>.
			const expectedBasisWord = basisStatusWord(isActual ? "actual-provisional" : "plan", locale);
			const afterYearNav = headerHtml.slice(headerHtml.indexOf(yearNavMatches[0][0]) + yearNavMatches[0][0].length);
			const basisTextMatch = afterYearNav.match(/^\s*<span\b[^>]*data-header-basis[^>]*>([\s\S]*?)<\/span>/i);
			assert.ok(basisTextMatch, `${label}: Req 6 — year nav must be followed inside <header> by basis text element`);
			assert.equal(stripTags(basisTextMatch[1]), expectedBasisWord, `${label}: Req 6 — basis text word`);
			for (const a of parseAnchors(headerHtml)) {
				assert.doesNotMatch(
					a.text,
					/^(?:Tatsächlich|Geplant|Actual|Planned|Ergebnis|Result|Plan)$/i,
					`${label}: Req 6 — no basis link allowed inside <header>`,
				);
			}
			assert.doesNotMatch(
				headerHtml,
				/data-control-bar|data-basis-switch|data-view-switch/i,
				`${label}: Req 6 — no basis control in header`,
			);

			// Requirement 7 + hh-web-yearnav Req 7: basis control sits in ControlBar wrapper in page head after <h1>:
			// either <fieldset data-control-group="basis"> (current choice as <span aria-current="true">, other as <a>)
			// or <p data-basis-note="..."> for plan-only / actual-only / fallback.
			const wrapIdx = html.indexOf("data-control-bar-wrap");
			const h1Idx = html.indexOf("<h1");
			assert.ok(wrapIdx > h1Idx && h1Idx >= 0, `${label}: Req 7 — missing ControlBar wrapper in head after <h1>`);
			const basisFieldset = html.match(/<fieldset\b[^>]*data-control-group="basis"[^>]*>([\s\S]*?)<\/fieldset>/i);
			const basisNoteMatch = html.match(/<p\b([^>]*data-basis-note="([^"]+)"[^>]*)>([\s\S]*?)<\/p>/i);
			const hasBothBases = fyEntry.status === "actual" && fyEntry.planned !== null;
			if (!hasBothBases) {
				assert.equal(basisFieldset, null, `${label}: Req 7 — single-basis year must not render basis fieldset`);
				assert.ok(basisNoteMatch, `${label}: Req 7 — single-basis year must render p[data-basis-note]`);
				const expectedReason = fyEntry.status === "plan" ? "plan-only" : "actual-only";
				assert.equal(
					basisNoteMatch[2],
					expectedReason,
					`${label}: Req 7 — expected data-basis-note="${expectedReason}"`,
				);
				const expectedText = fill(
					fyEntry.status === "plan"
						? t.ui.basisNotePlanOnly
						: fyEntry.accounts
							? t.ui.basisNoteActualOnly
							: t.ui.basisNoteProvisionalOnly,
					{
						year: fiscalYear,
					},
				);
				assert.equal(stripTags(basisNoteMatch[3]), expectedText, `${label}: Req 7 — basis note text`);
				assert.equal(
					parseAnchors(basisNoteMatch[3]).length,
					0,
					`${label}: Req 7 — single-basis note must hold no link`,
				);
			} else if (basisFieldset) {
				const swLinks = parseAnchors(basisFieldset[1]);
				assert.equal(swLinks.length, 1, `${label}: Req 7 — basis group must have 1 link (other choice)`);
				assert.match(
					basisFieldset[1],
					/<span\b[^>]*\baria-current="true"[^>]*>/i,
					`${label}: Req 7 — current basis choice must be text <span aria-current="true">`,
				);
				await access(routeToDistFile(distDir, swLinks[0].href));
			} else {
				assert.ok(basisNoteMatch, `${label}: Req 7 — non-switch basis place must render p[data-basis-note]`);
				assert.equal(basisNoteMatch[2], "fallback", `${label}: Req 7 — must carry data-basis-note="fallback"`);
				const noteLinks = parseAnchors(basisNoteMatch[3]);
				assert.equal(noteLinks.length, 1, `${label}: Req 7 — fallback basis note must have exactly one link`);
				await access(routeToDistFile(distDir, noteLinks[0].href));
				const plainFallbackNote = domText(basisNoteMatch[3]);
				assert.doesNotMatch(
					plainFallbackNote,
					/\s+[,.]/,
					`${label}: L1 — fallback basis note must not contain a space before comma or full stop: "${plainFallbackNote}"`,
				);
				assert.doesNotMatch(
					noteLinks[0].rawInner,
					/^\s|\s$/,
					`${label}: L1 — fallback link must not contain leading/trailing whitespace inside <a>`,
				);
			}

			// Requirement 8 (incl. L1) / hh-web-accounts Req 3: every actual page AND every page whose budget table
			// prints an actual-result column carries the exact provisional catalogue phrase in SourceNotice.
			const hasActualTableCol = new RegExp(
				`<span\\b[^>]*class="th-role[^"]*"[^>]*>\\s*${t.rolesHead.actual.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*<\\/span>`,
			).test(html);
			if (isActual || hasActualTableCol) {
				const sourceNotice = html.match(/<aside\b[^>]*data-source-notice[^>]*>([\s\S]*?)<\/aside>/i);
				assert.ok(sourceNotice, `${label}: missing SourceNotice`);
				const noticeText = stripTags(sourceNotice[1]);
				if (isActual) {
					const escaped = t.source.actualCaveat.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
					const pattern = new RegExp(escaped.replace("\\{sourcePlanYear\\}", "\\d{4}"));
					assert.match(
						noticeText,
						pattern,
						`${label}: Req 8 / accounts Req 3 — SourceNotice must match actualCaveat template`,
					);
				} else {
					assert.ok(
						noticeText.includes(t.source.tableActualColumnCaveat),
						`${label}: Req 8 / accounts Req 3 — SourceNotice must contain exact tableActualColumnCaveat`,
					);
				}
			}
		}

		assert.equal(
			nonYearPageCount,
			25,
			"Expected 25 pages outside /{year}/ (/, /daten/, /methode/, /glossar/, /ki-fragen/, /fragen/ + 6 trend pages x2 + 404.html)",
		);
		assert.ok(yearPageCount >= 100, `Expected year pages built, got ${yearPageCount}`);

		// Requirement 3 & hh-web-yearnav Req 2 spot-checks on concrete fixture pages:
		// 1) /2026/ (plan-only year) links to 2024's best view (/2024/, status "actual"), NOT /2024/plan/.
		//    Only /2024/plan/ stays in /plan/ across years with both views.
		const de2026 = await readFile(routeToDistFile(distDir, "/2026/"), "utf8");
		assert.match(
			de2026,
			/href="\/2024\/"[^>]*data-year-status="actual"/,
			"hh-web-yearnav Req 2: /2026/ links 2024 to its best view /2024/ (actual)",
		);
		assert.match(
			de2026,
			/href="\/2023\/"[^>]*data-year-status="actual"/,
			"Req 3: /2026/ links 2023 to /2023/ (actual)",
		);

		// 1b) In-place basis switch vs fallback note spot-checks on 2024 (both languages).
		for (const switchRoute of [
			"/2024/",
			"/2024/plan/",
			"/2024/aufgabe/area-1/",
			"/2024/einheit/produktbudget-11101/",
			"/en/2024/",
			"/en/2024/plan/",
			"/en/2024/task/area-1/",
			"/en/2024/unit/produktbudget-11101/",
		]) {
			const html = await readFile(routeToDistFile(distDir, switchRoute), "utf8");
			assert.match(
				html,
				/<section\b[^>]*data-control-bar[^>]*>[\s\S]*?<fieldset\b[^>]*data-control-group="basis"/i,
				`Req 7: ${switchRoute} must render basis group inside ControlBar`,
			);
		}
		for (const [fallbackRoute, expectedHref, forbiddenKeyClaim, expectedText] of [
			[
				"/2024/aufgabe/unassigned/",
				"/2024/plan/",
				/anderen Schlüssel/i,
				"Vorläufiges Ergebnis. Für diese Ebene enthält der Plan 2024 keine eigenen Zahlen; die Planzahlen der übergeordneten Ebene: Gesamthaushalt, Plan.",
			],
			[
				"/en/2024/task/unassigned/",
				"/en/2024/plan/",
				/another key/i,
				"Provisional result. The 2024 plan holds no figures of its own for this level; planned figures for the level above: Whole budget, Plan.",
			],
			[
				"/2024/einheit/produktbudget-90001/",
				"/2024/plan/",
				null,
				"Vorläufiges Ergebnis. Im Plan 2024 steht diese Einheit unter einem anderen Schlüssel; die Planzahlen der übergeordneten Ebene: Gesamthaushalt, Plan.",
			],
			[
				"/en/2024/unit/produktbudget-90001/",
				"/en/2024/plan/",
				null,
				"Provisional result. This unit is listed under another key in the 2024 plan; planned figures for the level above: Whole budget, Plan.",
			],
			[
				"/2024/plan/einheit/produktbudget-21199/",
				"/2024/aufgabe/group-2-1/",
				null,
				"Geplant. Im vorläufigen Ergebnis 2024 steht diese Einheit unter einem anderen Schlüssel; die vorläufigen Zahlen der übergeordneten Ebene: Schulträgeraufgaben, Ergebnis (vorläufig).",
			],
			[
				"/en/2024/plan/unit/produktbudget-21199/",
				"/en/2024/task/group-2-1/",
				null,
				"Planned. This unit is listed under another key in the 2024 provisional result; provisional figures for the level above: Schulträgeraufgaben, Result (provisional).",
			],
		]) {
			const html = await readFile(routeToDistFile(distDir, fallbackRoute), "utf8");
			const m = html.match(/data-control-bar-wrap[\s\S]*?<p\b[^>]*data-basis-note="fallback"[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(m, `Req 7: ${fallbackRoute} must render fallback p[data-basis-note] inside ControlBar`);
			const links = parseAnchors(m[1]);
			assert.equal(links.length, 1, `Req 7: ${fallbackRoute} fallback note must hold exactly one link`);
			assert.equal(links[0].href, expectedHref, `Req 7: ${fallbackRoute} fallback link target`);
			const plainNote = domText(m[1]);
			if (forbiddenKeyClaim) {
				assert.doesNotMatch(
					plainNote,
					forbiddenKeyClaim,
					`Req 7 (M1): ${fallbackRoute} level fallback must not claim re-keying: "${plainNote}"`,
				);
			}
			assert.equal(plainNote, expectedText, `Req 7 (M1/L1): ${fallbackRoute} fallback note text`);
		}

		// 2) Unit absent in neighbouring years (produktbudget-11203) resolves to nearest task ancestor (unit-produktbudget-11201),
		// carries data-year-fallback, visible ↑, target-naming aria-label, and basis-note fallback link without stray spaces.
		for (const [locale, route, prevHref, nextHref, planAncestorHref, fallbackSnippet] of [
			[
				"de",
				"/2024/einheit/produktbudget-11203/",
				"/2023/aufgabe/unit-produktbudget-11201/",
				"/2025/aufgabe/unit-produktbudget-11201/",
				"/2024/plan/aufgabe/unit-produktbudget-11201/",
				"nur Bürgerbüro und Wahlen gesamt",
			],
			[
				"en",
				"/en/2024/unit/produktbudget-11203/",
				"/en/2023/task/unit-produktbudget-11201/",
				"/en/2025/task/unit-produktbudget-11201/",
				"/en/2024/plan/task/unit-produktbudget-11201/",
				"only Bürgerbüro und Wahlen overall",
			],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.match(
				html,
				new RegExp(`href="${prevHref.replaceAll("/", "\\/")}"[^>]*data-year-neighbor="prev"[^>]*data-year-fallback`),
				`${locale}: prev neighbour must fall back to ${prevHref}`,
			);
			assert.match(
				html,
				new RegExp(`href="${nextHref.replaceAll("/", "\\/")}"[^>]*data-year-neighbor="next"[^>]*data-year-fallback`),
				`${locale}: next neighbour must fall back to ${nextHref}`,
			);
			assert.ok(html.includes(fallbackSnippet), `${locale}: fallback text must name target ("${fallbackSnippet}")`);
			const noteMatch = html.match(/<p\b[^>]*data-basis-note="fallback"[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(noteMatch, `${locale}: unit missing in plan must render fallback basis note`);
			assert.ok(
				noteMatch[1].includes(`href="${planAncestorHref}"`),
				`${locale}: basis note links to ${planAncestorHref}`,
			);
			const plainUnitNote = domText(noteMatch[1]);
			assert.doesNotMatch(
				plainUnitNote,
				/\s+[,.]/,
				`${locale}: L1 — basis note must not have a space before comma or full stop: "${plainUnitNote}"`,
			);
		}

		// 2b) Hard-coded expected hrefs on department root and canonical unit pages (L2: actual, /plan/, root, EN).
		for (const [route, expectedPrev, expectedNext, expectedOtherBasis] of [
			["/2024/amt/", "/2023/amt/", "/2025/amt/", "/2024/plan/amt/"],
			[
				"/2024/einheit/produktbudget-11201/",
				"/2023/einheit/produktbudget-11201/",
				"/2025/einheit/produktbudget-11201/",
				"/2024/plan/einheit/produktbudget-11201/",
			],
			[
				"/2024/plan/einheit/produktbudget-11201/",
				"/2023/einheit/produktbudget-11201/",
				"/2025/einheit/produktbudget-11201/",
				"/2024/einheit/produktbudget-11201/",
			],
			[
				"/en/2024/unit/produktbudget-11201/",
				"/en/2023/unit/produktbudget-11201/",
				"/en/2025/unit/produktbudget-11201/",
				"/en/2024/plan/unit/produktbudget-11201/",
			],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.match(
				html,
				new RegExp(`href="${expectedPrev.replaceAll("/", "\\/")}"[^>]*data-year-neighbor="prev"`),
				`L2: ${route} prev neighbour must point to ${expectedPrev}`,
			);
			assert.doesNotMatch(
				html,
				new RegExp(`href="${expectedPrev.replaceAll("/", "\\/")}"[^>]*data-year-fallback`),
				`L2: ${route} prev neighbour must not mark fallback`,
			);
			assert.match(
				html,
				new RegExp(`href="${expectedNext.replaceAll("/", "\\/")}"[^>]*data-year-neighbor="next"`),
				`L2: ${route} next neighbour must point to ${expectedNext}`,
			);
			const sw = html.match(/<fieldset\b[^>]*data-control-group="basis"[^>]*>([\s\S]*?)<\/fieldset>/i);
			assert.ok(sw, `L2: ${route} must render basis group inside ControlBar`);
			assert.ok(
				sw[1].includes(`href="${expectedOtherBasis}"`),
				`L2: ${route} basis group must link to ${expectedOtherBasis}`,
			);
		}

		// 3) Data page fiscal-years table names "laut Haushaltsplan {planYear}, vorläufig" / "according to budget plan {planYear}, provisional" on plan-actual rows (hh-web-accounts Req 3).
		for (const [locale, route, tpl] of [
			["de", "/daten/", de.pages.data.yearsSourcePlanActual],
			["en", "/en/data/", en.pages.data.yearsSourcePlanActual],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			for (const fy of budget.years.filter((y) => y.status === "actual")) {
				const row = html.match(
					new RegExp(`<tr\\b[^>]*data-fiscal-year="${fy.fiscal_year}"[^>]*>([\\s\\S]*?)<\\/tr>`, "i"),
				);
				assert.ok(row, `${locale} data page missing row for ${fy.fiscal_year}`);
				const expected = tpl.replace("{planYear}", String(fy.best.plan_year));
				assert.ok(
					row[1].includes(expected),
					`${locale} data page actual row ${fy.fiscal_year} must include "${expected}"`,
				);
			}
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("Requirements 2 & 4: 25-year fixture groups by decade and matches 2-year header element count; gaps omit non-adjacent neighbours", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-context-scale-"));

	try {
		// 1) 25 navigable years: 2002..2026 (2002..2024 actual + 2025..2026 plan)
		const api25 = path.join(tmpBase, "api-25");
		const out25 = path.join(tmpBase, "dist-25");
		const specs25 = [];
		for (let py = 2004; py <= 2026; py++) {
			specs25.push({
				planYear: py,
				columns: [
					{ fiscalYear: py - 2, role: "actual" },
					{ fiscalYear: py - 1, role: "previous_plan" },
					{ fiscalYear: py, role: "plan" },
				],
			});
		}
		await createSyntheticApi(api25, specs25);
		await enrichApiDir(api25);
		runAstroBuild(api25, out25);

		// 2) 2 navigable years: 2025..2026 (plan)
		const api2 = path.join(tmpBase, "api-2");
		const out2 = path.join(tmpBase, "dist-2");
		await createSyntheticApi(api2, [
			{
				planYear: 2026,
				columns: [
					{ fiscalYear: 2025, role: "previous_plan" },
					{ fiscalYear: 2026, role: "plan" },
				],
			},
		]);
		await enrichApiDir(api2);
		runAstroBuild(api2, out2);

		// 3) Gap fixture: 2021 (actual), 2024 (actual), 2026 (plan) — no 2023 and no 2025!
		const apiGap = path.join(tmpBase, "api-gap");
		const outGap = path.join(tmpBase, "dist-gap");
		await createSyntheticApi(apiGap, [
			{
				planYear: 2026,
				columns: [
					{ fiscalYear: 2024, role: "actual" },
					{ fiscalYear: 2026, role: "plan" },
				],
			},
			{
				planYear: 2023,
				columns: [{ fiscalYear: 2021, role: "actual" }],
			},
		]);
		await enrichApiDir(apiGap);
		runAstroBuild(apiGap, outGap);

		for (const [locale, route2026, expectedDecades] of [
			["de", "/2026/", ["2020er", "2010er", "2000er"]],
			["en", "/en/2026/", ["2020s", "2010s", "2000s"]],
		]) {
			const html25 = await readFile(routeToDistFile(out25, route2026), "utf8");
			const html2 = await readFile(routeToDistFile(out2, route2026), "utf8");

			const header25 = html25.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i)?.[1] ?? "";
			const header2 = html2.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i)?.[1] ?? "";

			// Req 2: 25-year and 2-year fixtures give the exact same element count in <header> outside <details>.
			assert.equal(
				countElementsOutsideDetails(header25),
				countElementsOutsideDetails(header2),
				`${locale}: Req 2 — <header> element count outside <details> must match between 25-year and 2-year fixtures`,
			);

			// Req 2 & L2: 25-year <details> groups links under one label per decade without placing <h1>-<h6> inside <header> before <main><h1>.
			assert.doesNotMatch(header25, /<h[1-6]\b/i, `${locale}: L2 — <header> must contain no h1–h6 before <main> h1`);
			const details25 =
				header25.match(/<details\b[^>]*class="year-picker[^"]*"[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			const headings25 = [
				...details25.matchAll(/<p\b[^>]*class="[^"]*\byear-decade-heading\b[^"]*"[^>]*>([\s\S]*?)<\/p>/gi),
			].map((m) => stripTags(m[1]));
			assert.deepEqual(headings25, expectedDecades, `${locale}: Req 2 — 25-year decade headings`);
			assert.equal(parseAnchors(details25).length, 25, `${locale}: Req 2 — 25 links inside <details>`);

			const details2 = header2.match(/<details\b[^>]*class="year-picker[^"]*"[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			assert.doesNotMatch(
				details2,
				/year-decade-heading/i,
				`${locale}: Req 2 — 2-year fixture must have no decade headings`,
			);
			assert.equal(parseAnchors(details2).length, 2, `${locale}: Req 2 — 2 links inside <details>`);
		}

		// Req 4: On 2024 with a gap on both sides (only 2021 and 2026 exist), zero neighbour links appear.
		for (const [locale, route2024, navLabel] of [
			["de", "/2024/", de.ui.planYears],
			["en", "/en/2024/", en.ui.planYears],
		]) {
			const htmlGap = await readFile(routeToDistFile(outGap, route2024), "utf8");
			const navBody =
				htmlGap.match(new RegExp(`<nav\\b[^>]*\\baria-label="${navLabel}"[^>]*>([\\s\\S]*?)<\\/nav>`, "i"))?.[1] ?? "";
			const outsideDetails = navBody.replace(/<details\b[^>]*>[\s\S]*?<\/details>/gi, "");
			assert.deepEqual(
				parseAnchors(outsideDetails),
				[],
				`${locale}: Req 4 — year 2024 with gaps on both sides must have zero neighbour links`,
			);
			const detailsBody = navBody.match(/<details\b[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			assert.equal(parseAnchors(detailsBody).length, 3, `${locale}: all 3 navigable years still listed in <details>`);
		}
		// 4) Department-lens missing in older plan (L2 + M1): plan 2026 carries task + department (with dept-1 and branch unit-produktbudget-11101);
		// plan 2025 carries task only (with area-1 and leaf unit-produktbudget-11101).
		const apiDept = path.join(tmpBase, "api-dept");
		const outDept = path.join(tmpBase, "dist-dept");
		await createSyntheticApi(apiDept, [
			{
				planYear: 2026,
				withDepartmentLens: true,
				columns: [
					{ fiscalYear: 2024, role: "actual" },
					{ fiscalYear: 2025, role: "previous_plan" },
					{ fiscalYear: 2026, role: "plan" },
				],
			},
			{
				planYear: 2025,
				withDepartmentLens: false,
				columns: [
					{ fiscalYear: 2023, role: "actual" },
					{ fiscalYear: 2024, role: "previous_plan" },
					{ fiscalYear: 2025, role: "plan" },
				],
			},
		]);
		await enrichApiDir(apiDept);
		runAstroBuild(apiDept, outDept);

		for (const [route, expectedPrev2023, expectedPlanFallbackHref, expectedBasisNote] of [
			[
				"/2024/amt/",
				"/2023/",
				"/2024/plan/",
				"Vorläufiges Ergebnis. Für diese Ebene enthält der Plan 2024 keine eigenen Zahlen; die Planzahlen der übergeordneten Ebene: Gesamthaushalt, Plan.",
			],
			[
				"/2024/amt/dept-1/",
				"/2023/",
				"/2024/plan/",
				"Vorläufiges Ergebnis. Für diese Ebene enthält der Plan 2024 keine eigenen Zahlen; die Planzahlen der übergeordneten Ebene: Gesamthaushalt, Plan.",
			],
			[
				"/en/2024/department/dept-1/",
				"/en/2023/",
				"/en/2024/plan/",
				"Provisional result. The 2024 plan holds no figures of its own for this level; planned figures for the level above: Whole budget, Plan.",
			],
		]) {
			const html = await readFile(routeToDistFile(outDept, route), "utf8");
			assert.match(
				html,
				new RegExp(
					`href="${expectedPrev2023.replaceAll("/", "\\/")}"[^>]*data-year-neighbor="prev"[^>]*data-year-fallback`,
				),
				`L2 (missing department lens): ${route} prev neighbour 2023 must fall back to ${expectedPrev2023}`,
			);
			const noteMatch = html.match(
				/data-control-bar-wrap[\s\S]*?<p\b[^>]*data-basis-note="fallback"[^>]*>([\s\S]*?)<\/p>/i,
			);
			assert.ok(noteMatch, `M1/L2: ${route} must render fallback basis note in ControlBar`);
			const links = parseAnchors(noteMatch[1]);
			assert.equal(links.length, 1, `M1/L2: ${route} fallback note has one link`);
			assert.equal(links[0].href, expectedPlanFallbackHref, `M1/L2: ${route} fallback note target`);
			assert.doesNotMatch(links[0].rawInner, /^\s|\s$/, `L1: ${route} fallback link has no edge spaces`);
			assert.equal(domText(noteMatch[1]), expectedBasisNote, `M1/L1: ${route} neutral level fallback text`);
		}

		// M1 (Review 2): unit-produktbudget-11101 is a branch in plan 2026 and a leaf with a built unit page in plan 2025.
		// Year links and basis switch must keep the unit at its unit page without fallback.
		const html2026TaskUnit = await readFile(
			routeToDistFile(outDept, "/2026/aufgabe/unit-produktbudget-11101/"),
			"utf8",
		);
		assert.match(
			html2026TaskUnit,
			/href="\/2025\/einheit\/produktbudget-11101\/"[^>]*data-year-neighbor="prev"/,
			"M1: /2026/aufgabe/unit-produktbudget-11101/ prev link must point to /2025/einheit/produktbudget-11101/",
		);
		assert.doesNotMatch(
			html2026TaskUnit,
			/href="\/2025\/einheit\/produktbudget-11101\/"[^>]*data-year-fallback/,
			"M1: /2026/aufgabe/unit-produktbudget-11101/ prev link must not mark data-year-fallback",
		);
		for (const [route, expectedPrev2023, expectedPlanHref] of [
			[
				"/2024/aufgabe/unit-produktbudget-11101/",
				"/2023/einheit/produktbudget-11101/",
				"/2024/plan/einheit/produktbudget-11101/",
			],
			[
				"/2024/einheit/produktbudget-11101/",
				"/2023/einheit/produktbudget-11101/",
				"/2024/plan/einheit/produktbudget-11101/",
			],
			[
				"/en/2024/unit/produktbudget-11101/",
				"/en/2023/unit/produktbudget-11101/",
				"/en/2024/plan/unit/produktbudget-11101/",
			],
		]) {
			const html = await readFile(routeToDistFile(outDept, route), "utf8");
			assert.match(
				html,
				new RegExp(`href="${expectedPrev2023.replaceAll("/", "\\/")}"[^>]*data-year-neighbor="prev"`),
				`M1: ${route} prev neighbour 2023 must keep unit at ${expectedPrev2023}`,
			);
			assert.doesNotMatch(
				html,
				new RegExp(`href="${expectedPrev2023.replaceAll("/", "\\/")}"[^>]*data-year-fallback`),
				`M1: ${route} prev neighbour 2023 must not mark data-year-fallback`,
			);
			const swMatch = html.match(
				/<section\b[^>]*data-control-bar[^>]*>[\s\S]*?<fieldset\b[^>]*data-control-group="basis"[^>]*>([\s\S]*?)<\/fieldset>/i,
			);
			assert.ok(swMatch, `M1: ${route} must render basis group inside ControlBar`);
			const swLinks = parseAnchors(swMatch[1]);
			assert.equal(swLinks.length, 1, `M1: ${route} basis group must hold 1 link (other basis)`);
			assert.equal(swLinks[0].href, expectedPlanHref, `M1: ${route} planned link must point to ${expectedPlanHref}`);
			await access(routeToDistFile(outDept, expectedPlanHref));
			await access(routeToDistFile(outDept, expectedPrev2023));
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Requirement 10: docs/ideas/haushalt-portal.md rule 14 describes the header year control, sticky mobile bar and on-page basis choice", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	const rawRule14 = doc.split("\n14. ")[1]?.split("\n## ")[0] ?? "";
	const rule14 = rawRule14.replace(/\s+/g, " ");
	assert.ok(rule14.length > 0, "Missing rule 14 in docs/ideas/haushalt-portal.md");
	assert.match(rule14, /on every page/i);
	assert.match(rule14, /sticky/i);
	assert.match(rule14, /48 rem/i);
	assert.match(rule14, /chosen in the page's control bar/i);
});
