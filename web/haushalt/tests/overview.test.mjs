// Built-HTML and built-CSS verification for hh-web-overview (requirements 1–13):
// Req 1: / and /en/ exact element order (h1, 2 cards or 1 without plan year, figure, table, task ranked list, 3 links, source line)
// Req 2: / holds no select, input, year nav, or basis/lens/view switch
// Req 3: overview figure (actual/plan marks, no planning, gap slots, fill vs outline CSS classes, legend, no links, inflation note, absent <3 years)
// Req 4: overview table (year link, actual, planned, diff EUR & %, plans read; >8 years folds rows after newest 4 into closed decade <details>)
// Req 5: Document.held_back > 0 mark + text alt at figure mark and row (naming plan + count), diff carries mark and no %
// Req 6: no sentence on / holds a difference or % between figures of two different years
// Req 7: source line names every plan read, links data page, offers table as CSV
// Req 8: /{year}/ is task root with level anatomy; /{year}/aufgabe/ and /{year}/plan/aufgabe/ (and /en/ task) are minimal meta-refresh stubs with zero incoming links
// Req 9: lens links exist on /{year}/, /{year}/amt/ and /plan/ forms only if plan has >1 lens, and never below root
// Req 10: /{year}/plan/... built for every year with non-null planned (including plan-only years)
// Req 11: brand and "Start"/"Home" lead to / on every page; year page trails begin with Start (/) and year (/{year}/)
// Req 12: below 48rem level and unit pages show one parent link before h1 and trails inside a closed <details>
// Req 13: docs/ideas/haushalt-portal.md rules 3, 4, 6 and views table updated

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeFiscalYears } from "../scripts/gen-fixture-years.mjs";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { routes } from "../src/i18n/routes.ts";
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
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

function parseAnchors(fragmentHtml) {
	return [...fragmentHtml.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)].map((m) => ({
		attrs: m[1],
		href: m[1].match(/\bhref="([^"]+)"/i)?.[1] ?? null,
		download: m[1].match(/\bdownload="([^"]+)"/i)?.[1] ?? null,
		text: stripTags(m[2]),
	}));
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

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir);
}

/** Build a minimal synthetic frozen API directory with configurable plans, columns, held_back, and lenses. */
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
			tables: 10,
			held_back: spec.heldBack ?? 0,
		};
		documents.push(doc);

		const cols = spec.columns.map((c, idx) => ({
			column: idx + 1,
			kind: c.role === "actual" ? "result" : "plan",
			role: c.role,
			fiscal_year: c.fiscalYear,
		}));
		const totals = spec.columns.map((c) => {
			const exp = c.expenses ?? 10_000_000;
			const inc = c.income ?? 10_500_000;
			return {
				fiscal_year: c.fiscalYear,
				role: c.role,
				income: inc,
				expenses: exp,
				result: inc - exp,
			};
		});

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
		const lenses = spec.lenses ?? ["task"];

		await writeFile(
			path.join(arsDir, "plans", `${py}.json`),
			JSON.stringify({
				release,
				area,
				plan_year: py,
				document: doc,
				units: 1,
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
		];
		await writeFile(
			path.join(planDir, "lenses/task.json"),
			JSON.stringify({ release, area, plan_year: py, lens: "task", nodes }),
			"utf8",
		);
		if (lenses.includes("department")) {
			const deptNodes = [
				{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: totals },
				{
					id: "unit-produktbudget-11101",
					parent: "root",
					kind: "unit",
					label: "Verwaltung",
					code: "1.1.1",
					unit: unitRef,
					figures: totals,
				},
			];
			await writeFile(
				path.join(planDir, "lenses/department.json"),
				JSON.stringify({ release, area, plan_year: py, lens: "department", nodes: deptNodes }),
				"utf8",
			);
		}
		await writeFile(
			path.join(planDir, "units/produktbudget-11101.json"),
			JSON.stringify({
				release,
				area,
				plan_year: py,
				document: doc,
				unit: unitRef,
				trails: {
					task: [
						{ id: "root", kind: "root", label: "Gesamthaushalt" },
						{ id: "area-1", kind: "area", label: "Innere Verwaltung" },
						{ id: "unit-produktbudget-11101", kind: "unit", label: "Verwaltung" },
					],
					department: [
						{ id: "root", kind: "root", label: "Gesamthaushalt" },
						{ id: "unit-produktbudget-11101", kind: "unit", label: "Verwaltung" },
					],
				},
				children: [],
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
			}),
			"utf8",
		);
	}

	const years = computeFiscalYears(plans);
	await writeFile(path.join(budgetDir, `${ars}.json`), JSON.stringify({ release, area, plans, years }), "utf8");
	await writeFile(path.join(arsDir, "documents.json"), JSON.stringify({ release, area, documents }), "utf8");
}

test("Requirements 1–12: fixture build satisfies overview anatomy, chart/table/held-back/CSV rules, redirects, lens switch placement, plan routes, trails and mobile CSS", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-overview-"));

	try {
		runAstroBuild(fixtureApiRoot, distDir);

		const allFiles = await collectFiles(distDir);
		const htmlFiles = allFiles.filter((f) => f.endsWith(".html"));
		const cssFiles = allFiles.filter((f) => f.endsWith(".css"));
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

		// Req 3 / hh-web-colours Req 7 CSS: .is-actual maps to fill and .is-plan maps to outline (fill: none + stroke).
		const actualFillRule = cssRules.find(
			(r) => /\bsvg\s+\.is-actual(?![\w-])/.test(r.selector) && /fill\s*:\s*(?!none\b)[^;]+/i.test(r.body),
		);
		const planOutlineRule = cssRules.find(
			(r) =>
				/\bsvg\s+\.is-plan(?![\w-])/.test(r.selector) &&
				/fill\s*:\s*none\b/i.test(r.body) &&
				/stroke\s*:/i.test(r.body),
		);
		assert.ok(actualFillRule, "Req 3: CSS must map svg .is-actual to fill");
		assert.ok(planOutlineRule, "Req 3: CSS must map svg .is-plan to outline (fill: none + stroke)");

		// Req 12 CSS: below 48rem .trail-desktop is hidden and .trail-mobile is shown; above 48rem .trail-mobile is hidden.
		const trailMobileHiddenDefault = cssRules.find(
			(r) => r.media === null && /\.trail-mobile(?![\w-])/.test(r.selector) && /display\s*:\s*none/i.test(r.body),
		);
		const trailDesktopHiddenBelow48 = cssRules.find((r) => {
			if (!r.media || !/\.trail-desktop(?![\w-])/.test(r.selector) || !/display\s*:\s*none/i.test(r.body)) {
				return false;
			}
			const m = r.media.match(/(?:max-width\s*:\s*|width\s*<=\s*)([\d.]+)rem/i);
			return m !== null && Number.parseFloat(m[1]) <= 48;
		});
		const trailMobileShownBelow48 = cssRules.find((r) => {
			if (
				!r.media ||
				!/\.trail-mobile(?![\w-])/.test(r.selector) ||
				!/display\s*:\s*(?:grid|flex|block)/i.test(r.body)
			) {
				return false;
			}
			const m = r.media.match(/(?:max-width\s*:\s*|width\s*<=\s*)([\d.]+)rem/i);
			return m !== null && Number.parseFloat(m[1]) <= 48;
		});
		assert.ok(trailMobileHiddenDefault, "Req 12: .trail-mobile must be hidden by default (>= 48rem)");
		assert.ok(trailDesktopHiddenBelow48, "Req 12: .trail-desktop must be hidden below 48rem");
		assert.ok(trailMobileShownBelow48, "Req 12: .trail-mobile must be shown below 48rem");

		// --- Check `/` and `/en/` (Requirements 1, 2, 3, 4, 5, 6, 7) ---
		for (const [locale, route] of [
			["de", "/"],
			["en", "/en/"],
		]) {
			const t = locale === "de" ? de : en;
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const mainHtml = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
			assert.ok(mainHtml.length > 0, `${route}: missing <main>`);

			// Req 2 + hh-web-yearnav Req 1 + hh-web-picture: no <select>, no basis/lens/view switch on /;
			// the header holds the neutral year menu ("Jahr wählen" / "Choose a year") and LevelExplorer holds its 2 Form radios.
			assert.doesNotMatch(html, /<select\b/i, `${route}: Req 2 — must hold no <select>`);
			const inputs = [...html.matchAll(/<input\b([^>]*)>/gi)];
			const radios = inputs.filter((inp) => /type="radio"/i.test(inp[1]));
			const searches = inputs.filter((inp) => /type="search"/i.test(inp[1]));
			assert.equal(radios.length, 2, `${route}: unified LevelExplorer must hold exactly 2 picture-mode radios`);
			assert.equal(searches.length, 1, `${route}: start page must hold 1 search field (hh-ui-ring Req 6)`);
			assert.equal(inputs.length, 3, `${route}: start page must hold only the search field and 2 picture radios`);
			for (const inp of radios) {
				assert.match(inp[1], /data-picture-choice/i, `${route}: radio must carry data-picture-choice`);
			}
			assert.match(
				html,
				new RegExp(`aria-label="${t.ui.planYears}"`),
				`${route}: hh-web-yearnav Req 1 — every page holds the year menu`,
			);
			assert.doesNotMatch(
				html,
				/data-control-bar|data-basis-switch|data-basis-note|data-lens-switch|data-pic-choice/i,
				`${route}: Req 2 — must hold no basis, lens or view switch`,
			);

			// Req 1 + hh-web-home Req 2, 3, 6: strict order inside <main>:
			// h1 -> plan card -> actual card -> prototype hint -> picture block (#bild / ranked list) -> year chart (<figure>, no <table>) -> trend link -> 3 links -> source line -> closed glossary fold.
			const h1Matches = [...mainHtml.matchAll(/<h1\b[^>]*>[\s\S]*?<\/h1>/gi)];
			assert.equal(h1Matches.length, 1, `${route}: Req 1 — exactly one <h1>`);

			const idxH1 = mainHtml.indexOf("<h1");
			const idxPlanCard = mainHtml.indexOf('data-overview-card="plan"');
			const idxActualCard = mainHtml.indexOf('data-overview-card="actual"');
			const idxProto = mainHtml.indexOf("data-prototype-hint");
			const idxPicture = mainHtml.indexOf('id="bild"');
			const idxRanked = mainHtml.indexOf('class="ranked-list');
			const idxFigure = mainHtml.indexOf("<figure");
			const idxTrend = mainHtml.indexOf("data-overview-trend-link");
			const idxSource = mainHtml.indexOf("data-overview-source");
			const idxTerms = mainHtml.indexOf('class="term-notes');
			assert.ok(
				idxH1 >= 0 &&
					idxPicture > idxH1 &&
					idxRanked > idxPicture &&
					idxPlanCard > idxRanked &&
					idxActualCard > idxPlanCard &&
					idxProto > idxActualCard &&
					idxFigure > idxProto &&
					idxTrend > idxFigure &&
					idxSource > idxTrend &&
					idxTerms > idxSource,
				`${route}: hh-ui-ring Req 5 — elements out of required order (${[idxH1, idxPicture, idxRanked, idxPlanCard, idxActualCard, idxProto, idxFigure, idxTrend, idxSource, idxTerms].join(", ")})`,
			);
			const mainWithoutClosedDetails = mainHtml.replace(/<details\b[^>]*>[\s\S]*?<\/details>/gi, (m) =>
				/\bopen\b/i.test(m.slice(0, m.indexOf(">"))) ? m : "",
			);
			assert.doesNotMatch(
				mainWithoutClosedDetails,
				/<table\b/i,
				`${route}: hh-web-home Req 2 — start page holds no open years table`,
			);
			assert.doesNotMatch(
				mainHtml,
				/<aside\b[^>]*class="term-notes/i,
				`${route}: hh-web-home Req 3 — no open glossary`,
			);
			const termFold = mainHtml.match(/<details\b([^>]*class="term-notes[^"]*"[^>]*)>/i);
			assert.ok(termFold, `${route}: hh-web-home Req 3 — glossary stands in a closed <details>`);
			assert.doesNotMatch(termFold[1], /\bopen\b/i, `${route}: hh-web-home Req 3 — glossary <details> must be closed`);

			// Req 1 + hh-web-home Req 1 & 6: Plan card holds Einnahmen, Ausgaben, Ergebnis (Income, Expenses, Result) with heading naming "geplant"/"planned", result word, and 1 link to /2026/.
			const planCard = mainHtml.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i);
			assert.ok(planCard, `${route}: Req 1 — missing plan card`);
			const planDts = [...planCard[1].matchAll(/<dt\b[^>]*>([\s\S]*?)<\/dt>/gi)].map((m) => stripTags(m[1]));
			assert.deepEqual(
				planDts,
				locale === "de" ? ["Einnahmen", "Ausgaben", "Ergebnis"] : ["Income", "Expenses", "Result"],
				`${route}: hh-web-home Req 1 & 6 — plan card must list Einnahmen, Ausgaben, Ergebnis`,
			);
			const plannedWord = locale === "de" ? "geplant" : "planned";
			assert.ok(
				planCard[1].toLowerCase().includes(plannedWord),
				`${route}: Req 1 — plan card must say "${plannedWord}"`,
			);
			assert.match(planCard[1], /data-result-word/, `${route}: hh-web-home Req 1 — plan card shows result word`);
			const planLinks = parseAnchors(planCard[1]).filter((a) => !a.href.includes("#"));
			assert.equal(
				planLinks.length,
				2,
				`${route}: Req 1 — plan card must have exactly two navigation links (year + trend planning)`,
			);
			assert.equal(planLinks[0].href, locale === "de" ? "/2026/" : "/en/2026/");
			assert.equal(planLinks[1].href, locale === "de" ? "/verlauf/" : "/en/trend/");
			// Overview L7 & Review 1 L2: plan 2026 has 1 financial table held back in getCaveats, matching /daten/ and /methode/.
			assert.match(planCard[1], /data-held-back-mark/, `${route}: L7 — plan card must carry held-back mark`);
			assert.ok(
				planCard[1].includes(
					locale === "de"
						? "Haushaltsplan 2026: 1 Tabelle: 1 Teilfinanzplan zurückgehalten"
						: "Budget plan 2026: 1 table: 1 partial financial plan held back",
				),
				`${route}: L7 — plan card must name plan 2026 and 1 table held back`,
			);

			// Req 1 & 5 + hh-web-home Req 1 & 6: Actual card holds Einnahmen, Ausgaben, Ergebnis with result word, plus one-line same-year plan deviation (with held-back mark & no % because 2024 actual is from plan 2026 with held_back=1), and 1 link to /2024/.
			const actualCard = mainHtml.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i);
			assert.ok(actualCard, `${route}: Req 1 — missing actual card`);
			const actualDts = [...actualCard[1].matchAll(/<dt\b[^>]*>([\s\S]*?)<\/dt>/gi)].map((m) => stripTags(m[1]));
			assert.deepEqual(
				actualDts,
				locale === "de" ? ["Einnahmen", "Ausgaben", "Ergebnis"] : ["Income", "Expenses", "Result"],
				`${route}: hh-web-home Req 1 & 6 — actual card must list Einnahmen, Ausgaben, Ergebnis`,
			);
			assert.match(actualCard[1], /data-result-word/, `${route}: hh-web-home Req 1 — actual card shows result word`);
			const actualWord = locale === "de" ? "vorläufiges ergebnis" : "provisional result";
			assert.ok(
				actualCard[1].toLowerCase().includes(actualWord),
				`${route}: Req 1 & hh-ui-notices Req 5 — provisional actual card must say "${actualWord}"`,
			);
			assert.ok(
				actualCard[1].toLowerCase().includes(plannedWord),
				`${route}: Req 1 — actual card must name same-year planned expenses`,
			);
			const expectedCardCaveat = t.overview.actualCardSourceCaveat.replace("{planYear}", "2026");
			assert.ok(
				actualCard[1].includes(expectedCardCaveat),
				`${route}: actual card must include provisional source wording "${expectedCardCaveat}"`,
			);
			const cardDiff = actualCard[1].match(/<p\b[^>]*data-card-diff[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(cardDiff, `${route}: Req 1 — actual card must show one-line plan deviation when planned is not null`);
			assert.ok(cardDiff[1].includes("⚠"), `${route}: Req 5 — 2024 diff (held_back=1) must carry warning mark`);
			assert.equal(cardDiff[1].includes("%"), false, `${route}: Req 5 — diff with held-back side must carry no %`);
			assert.match(actualCard[1], /data-held-back-mark/, `${route}: L7 — actual card must carry held-back mark`);
			assert.ok(
				actualCard[1].includes(
					locale === "de"
						? "Haushaltsplan 2026: 1 Tabelle: 1 Teilfinanzplan zurückgehalten"
						: "Budget plan 2026: 1 table: 1 partial financial plan held back",
				),
				`${route}: L7 — actual card must name plan 2026 and count 1`,
			);
			const actualLinks = parseAnchors(actualCard[1]).filter((a) => !a.href.includes("#"));
			assert.equal(actualLinks.length, 1, `${route}: Req 1 — actual card must have exactly one navigation link`);
			assert.equal(actualLinks[0].href, locale === "de" ? "/2024/" : "/en/2024/");

			// Req 3 & 5 + hh-web-picture req 11: <figure> checks (present year columns link to year pages).
			const figHtml = mainHtml.match(/<figure\b[^>]*data-years-chart[^>]*>([\s\S]*?)<\/figure>/i)?.[1] ?? "";
			assert.ok(figHtml.length > 0, `${route}: Req 3 — missing years chart figure`);
			const desktopSvgHtml = figHtml.match(/<svg\b[^>]*years-svg-desktop[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? figHtml;
			const figAnchors = parseAnchors(desktopSvgHtml);
			assert.deepEqual(
				figAnchors.map((a) => a.href),
				[2023, 2024, 2025, 2026].map((yr) => (locale === "de" ? `/${yr}/` : `/en/${yr}/`)),
				`${route}: hh-web-picture req 11 — every present year column in <figure> must link to its year page`,
			);
			const figcaption = figHtml.match(/<figcaption\b[^>]*>([\s\S]*?)<\/figcaption>/i)?.[1] ?? "";
			const inflationPhrase = locale === "de" ? "nicht preisbereinigt" : "not adjusted for inflation";
			assert.ok(figcaption.includes(inflationPhrase), `${route}: Req 3 — figcaption must contain "${inflationPhrase}"`);
			assert.ok(
				figcaption.toLowerCase().includes(actualWord) && figcaption.toLowerCase().includes(plannedWord),
				`${route}: Req 3 — legend must name actual and planned in words`,
			);

			const slotYears = [...figHtml.matchAll(/data-year-slot="(\d{4})"/g)].map((m) => Number.parseInt(m[1], 10));
			assert.deepEqual(
				slotYears,
				[2023, 2024, 2025, 2026, 2027],
				`${route}: Req 3 + hh-web-planning — figure must have 2023..2026 plus planning year 2027`,
			);
			const slot2027 = figHtml.match(/<g\b[^>]*data-year-slot="2027"[^>]*>([\s\S]*?)<\/g>/i)?.[1] ?? "";
			assert.match(slot2027, /year-bar is-planning/, `${route}: hh-web-planning — 2027 must have planning mark`);
			assert.doesNotMatch(slot2027, /<a\b/i, `${route}: hh-web-planning — planning year 2027 must carry no link`);
			// 2024 has both actual and plan marks; 2023 actual only; 2025 & 2026 plan only.
			const slot2024 =
				figHtml.match(
					/<g\b[^>]*data-year-slot="2024"[^>]*>([\s\S]*?)<\/g>\s*(?=<g\b[^>]*data-year-slot="2025")/i,
				)?.[1] ?? "";
			assert.match(slot2024, /year-bar is-actual/, `${route}: Req 3 — 2024 must have actual mark`);
			assert.match(slot2024, /year-bar is-plan/, `${route}: Req 3 — 2024 must have plan mark`);
			assert.match(
				slot2024,
				/data-held-back-mark[\s\S]*<title>[^<]+<\/title>[\s\S]*⚠/,
				`${route}: Req 5 — 2024 figure mark must have warning mark with text alternative`,
			);
			const slot2023 =
				figHtml.match(
					/<g\b[^>]*data-year-slot="2023"[^>]*>([\s\S]*?)<\/g>\s*(?=<g\b[^>]*data-year-slot="2024")/i,
				)?.[1] ?? "";
			assert.doesNotMatch(
				slot2023,
				/data-held-back-mark/,
				`${route}: Req 5 — clean year 2023 must carry no held-back mark`,
			);

			// hh-web-home Req 2: no overview table on /; the trend link sends readers to /verlauf/aufgabe/ (/en/trend/task/).
			const trendLinkRow = mainHtml.match(/<p\b[^>]*data-overview-trend-link[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			const trendAnchors = parseAnchors(trendLinkRow);
			assert.equal(trendAnchors.length, 1, `${route}: hh-web-home Req 2 — trend link under year chart`);
			assert.equal(
				trendAnchors[0].href,
				locale === "de" ? "/verlauf/" : "/en/trend/",
				`${route}: hh-web-home Req 2 — trend link targets Over the years`,
			);
			assert.equal(
				trendAnchors[0].text,
				locale === "de" ? "Über die Jahre" : "Over the years",
				`${route}: hh-web-home Req 2 — exact trend link wording`,
			);

			// Req 6: no sentence on / holds a difference or per cent between two different years.
			const proseWithoutTablesAndSvg = mainHtml
				.replace(/<table\b[\s\S]*?<\/table>/gi, "")
				.replace(/<svg\b[\s\S]*?<\/svg>/gi, "")
				.replace(/<ol\b[^>]*class="ranked-list[\s\S]*?<\/ol>/gi, "")
				.replace(/<\/(?:p|h[1-6]|li|dt|dd|figcaption|article|section|div)>/gi, "\n");
			const sentences = proseWithoutTablesAndSvg
				.split(/\n+/)
				.flatMap((block) => stripTags(block).split(/(?<=[.!?])\s+/))
				.filter(Boolean);
			for (const sentence of sentences) {
				const distinctYears = new Set(sentence.match(/\b20\d{2}\b/g) ?? []);
				if (distinctYears.size >= 2) {
					assert.doesNotMatch(
						sentence,
						/(?:%|mehr|weniger|more|less|steigen|gefallen|gestiegen|gesunken|[+−]\s*\d)/i,
						`${route}: Req 6 — sentence mentions two different years with a difference or per cent: "${sentence}"`,
					);
				}
			}

			// "Weiterführende Seiten" block removed (footer holds the same links).
			assert.doesNotMatch(mainHtml, /data-overview-links/, `${route}: overview links block must be removed`);

			// Req 7 & L2: source line prose (outside <a> tags, so CSV data URLs cannot false-pass) names every plan read.
			const sourceLine = mainHtml.match(/<aside\b[^>]*data-overview-source[^>]*>([\s\S]*?)<\/aside>/i)?.[1] ?? "";
			const sourceTextOutsideLinks = stripTags(sourceLine.replace(/<a\b[\s\S]*?<\/a>/gi, " "));
			const planPrefix = locale === "de" ? "Haushaltsplan" : "Budget plan";
			assert.ok(
				sourceTextOutsideLinks.includes(`${planPrefix} 2025`) && sourceTextOutsideLinks.includes(`${planPrefix} 2026`),
				`${route}: Req 7 & L2 — source prose outside links must name every plan read ("${sourceTextOutsideLinks}")`,
			);
			const sourceAnchors = parseAnchors(sourceLine);
			assert.ok(
				sourceAnchors.some((a) => a.href === routes.data[locale]),
				`${route}: Req 7 — source line links data page`,
			);
			const csvAnchor = sourceAnchors.find(
				(a) => a.href?.startsWith("data:text/csv;charset=utf-8,") && a.download?.endsWith(".csv"),
			);
			assert.ok(csvAnchor, `${route}: Req 7 — source line offers table as CSV`);
			const csvText = decodeURIComponent(csvAnchor.href.split(",").slice(1).join(",").replaceAll("&amp;", "&"));
			assert.equal(csvText.startsWith("\uFEFF"), true, `${route}: Req 12 — overview CSV must start with UTF-8 BOM`);
			const csvLines = csvText.slice(1).trimEnd().split("\n");
			assert.equal(
				csvLines.length,
				6,
				`${route}: Req 7 + hh-web-planning — CSV has header + 4 navigable years + 1 planning year`,
			);
			assert.ok(csvLines[1].startsWith("2026,,20000000,"), `${route}: Req 7 — CSV 2026 row exact euros`);
			assert.ok(
				csvLines[3].startsWith("2024,18400000,15300000,3100000,,"),
				`${route}: Req 7 & 5 — CSV 2024 row has exact diff and blank % due to held_back`,
			);
			assert.ok(
				csvLines[5].startsWith("2027,,,,,"),
				`${route}: hh-web-planning — CSV 2027 planning row leaves actual/planned blank`,
			);
		}

		// --- Check ALL built HTML files for Requirements 8, 9, 10, 11, 12 and deduplicated /plan/ redirects ---
		const redirectRoutes = new Map();
		for (const rel of htmlFiles) {
			const route = routeFromHtmlRel(rel);
			const html = await readFile(path.join(distDir, rel), "utf8");
			const refresh = html.match(/<meta\b[^>]*http-equiv="refresh"[^>]*content="0;\s*url=([^"]+)"/i);
			if (refresh) {
				redirectRoutes.set(route, { html, target: refresh[1] });
			}
		}

		// Retired task-root addresses and duplicate /plan/ routes (2025 & 2026 are plan-only in fixture) must be RedirectPages.
		for (const [redir, expectedTarget] of [
			["/2026/aufgabe/", "/2026/"],
			["/2025/aufgabe/", "/2025/"],
			["/2024/aufgabe/", "/2024/"],
			["/2023/aufgabe/", "/2023/"],
			["/2026/plan/", "/2026/"],
			["/2026/plan/aufgabe/", "/2026/"],
			["/2025/plan/", "/2025/"],
			["/2025/plan/aufgabe/", "/2025/"],
			["/2024/plan/aufgabe/", "/2024/plan/"],
			["/en/2026/task/", "/en/2026/"],
			["/en/2025/task/", "/en/2025/"],
			["/en/2024/task/", "/en/2024/"],
			["/en/2023/task/", "/en/2023/"],
			["/en/2026/plan/", "/en/2026/"],
			["/en/2026/plan/task/", "/en/2026/"],
			["/en/2025/plan/", "/en/2025/"],
			["/en/2025/plan/task/", "/en/2025/"],
			["/en/2024/plan/task/", "/en/2024/plan/"],
		]) {
			const entry = redirectRoutes.get(redir);
			assert.ok(entry, `${redir}: expected RedirectPage`);
			assert.equal(entry.target, expectedTarget, `${redir}: must redirect to ${expectedTarget}`);
		}

		for (const [redir, { html, target }] of redirectRoutes) {
			// Req 8 / H3: holds meta refresh, noindex, one link to target (which is not itself a redirect), and nothing else.
			assert.equal(
				redirectRoutes.has(target),
				false,
				`${redir}: redirect target ${target} must not itself be a redirect`,
			);
			const anchors = parseAnchors(html);
			assert.equal(anchors.length, 1, `${redir}: Req 8 — redirect page must hold strictly one link`);
			assert.equal(anchors[0].href, target, `${redir}: Req 8 — redirect link must target ${target}`);
			const hashPreservingRedirects = new Set([
				"/entwicklung/",
				"/en/development/",
				"/verlauf/aufgabe/",
				"/en/trend/task/",
			]);
			assert.doesNotMatch(
				html,
				hashPreservingRedirects.has(redir)
					? /<(?:header|footer|nav|main|h1)\b/i
					: /<(?:header|footer|nav|main|script|h1)\b/i,
				`${redir}: Req 8 — redirect page must hold nothing else`,
			);
		}

		const checkedRoutes = new Set();
		let checkedUnitPages = 0;

		for (const rel of htmlFiles) {
			const route = routeFromHtmlRel(rel);
			if (redirectRoutes.has(route)) continue;
			checkedRoutes.add(route);
			const html = await readFile(path.join(distDir, rel), "utf8");
			const locale = route === "/en/" || route.startsWith("/en/") ? "en" : "de";
			const expectedHome = routes.home[locale];

			// Req 8 & hh-web-addresses Req 2: no built page links to any redirect page.
			for (const a of parseAnchors(html)) {
				if (a.href) {
					const pathname = a.href.split("#")[0];
					assert.equal(redirectRoutes.has(pathname), false, `${route}: must not link to redirect page ${pathname}`);
				}
			}

			// Req 11: brand and "Start"/"Home" lead to / (/en/) on every page.
			const brandHref = html.match(/<a\b[^>]*class="brand"[^>]*href="([^"]+)"/i)?.[1];
			assert.equal(brandHref, expectedHome, `${route}: Req 11 — brand must link to ${expectedHome}`);
			const headerHtml = html.match(/<header\b[\s\S]*?<\/header>/i)?.[0] ?? "";
			const startLabel = locale === "de" ? "Start" : "Home";
			const headerStart = parseAnchors(headerHtml).find((a) => a.text === startLabel);
			assert.ok(headerStart, `${route}: Req 11 — header must have "${startLabel}" link`);
			assert.equal(
				headerStart.href,
				expectedHome,
				`${route}: Req 11 — "${startLabel}" link must lead to ${expectedHome}`,
			);

			const yearMatch = route.match(/^\/(?:en\/)?(\d{4})(\/plan)?\//);
			if (!yearMatch) continue;
			if (/\/unit-/.test(route)) checkedUnitPages += 1;

			const fiscalYear = Number.parseInt(yearMatch[1], 10);
			const isPlanView = yearMatch[2] === "/plan";
			const expectedYearHref = `${locale === "de" ? "" : "/en"}/${fiscalYear}${isPlanView ? "/plan" : ""}/`;
			const isRootPage =
				route === expectedYearHref || route === `${expectedYearHref}${locale === "de" ? "amt" : "department"}/`;

			// Req 9: lens links exist on /{year}/, /{year}/amt/ and /plan/ forms (fixture has 2 lenses), and on NO level below.
			if (isRootPage) {
				assert.match(html, /data-control-group="lens"/, `${route}: Req 9 — root level page must hold lens group`);
			} else {
				assert.doesNotMatch(
					html,
					/data-control-group="lens"/,
					`${route}: Req 9 — non-root page must hold no lens group`,
				);
			}

			// Req 11 & hh-web-terms Req 6: every trail on a year page begins with Start (to /) and the year,
			// with the last entry rendered as plain text (<span aria-current="page">), never a self-link.
			const desktopTrailNavs = [...html.matchAll(/<nav\b[^>]*data-trail[^>]*>([\s\S]*?)<\/nav>/gi)];
			assert.ok(desktopTrailNavs.length >= 1, `${route}: Req 11 — year page must hold breadcrumb trail`);
			for (const navMatch of desktopTrailNavs) {
				const links = parseAnchors(navMatch[1]);
				const currentMatch = navMatch[1].match(/<span\b[^>]*aria-current="page"[^>]*>([\s\S]*?)<\/span>/i);
				assert.ok(currentMatch, `${route}: hh-web-terms Req 6 — last trail entry must be <span aria-current="page">`);
				assert.ok(links.length >= 1, `${route}: Req 11 — trail must have at least Start link`);
				assert.equal(links[0].href, expectedHome, `${route}: Req 11 — trail must begin with Start -> ${expectedHome}`);
				assert.equal(links[0].text, locale === "de" ? "Start" : "Home");
				if (links.length >= 2) {
					assert.equal(
						links[1].href,
						expectedYearHref,
						`${route}: Req 11 — second trail step must link to ${expectedYearHref}`,
					);
					assert.equal(links[1].text, String(fiscalYear));
				} else {
					assert.equal(
						stripTags(currentMatch[1]),
						String(fiscalYear),
						`${route}: Req 11 — year root current trail entry must read ${fiscalYear}`,
					);
				}
			}

			// Req 12: before <h1>, mobile trails hold one link to parent and trails inside a closed <details>.
			const h1Idx = html.indexOf("<h1");
			const mobileIdx = html.indexOf("data-trail-mobile");
			assert.ok(
				mobileIdx >= 0 && mobileIdx < h1Idx,
				`${route}: Req 12 — mobile parent link & trail details must stand before <h1>`,
			);
			const mobileBlock = html.slice(mobileIdx, h1Idx);
			const detailsMatch = mobileBlock.match(/<details\b([^>]*)data-trail-details[^>]*>([\s\S]*?)<\/details>/i);
			assert.ok(detailsMatch, `${route}: Req 12 — missing trail <details> before <h1>`);
			assert.doesNotMatch(detailsMatch[1], /\bopen\b/i, `${route}: Req 12 — trail <details> must be closed`);
			const outsideDetails = mobileBlock
				.replace(/<details\b[^>]*>[\s\S]*?<\/details>/gi, "")
				.replace(/<a\b[^>]*class="term-fallback-link[^"]*"[^>]*>[\s\S]*?<\/a>/gi, "")
				.replace(/<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>/gi, "");
			const parentLinks = parseAnchors(outsideDetails);
			assert.equal(
				parentLinks.length,
				1,
				`${route}: Req 12 — mobile block must hold strictly one parent link outside <details>`,
			);
			const primaryTrailLinks = parseAnchors(desktopTrailNavs[0][1]);
			assert.equal(
				parentLinks[0].href,
				primaryTrailLinks[primaryTrailLinks.length - 1].href,
				`${route}: Req 12 — parent link must target immediate parent step`,
			);
		}

		// Req 10, 12 & H3: distinct /plan/ routes (2024) are built content pages; plan-only /plan/ routes (2025, 2026) redirect.
		assert.ok(checkedUnitPages >= 4, "Req 12 — expected unit pages in fixture build");
		for (const requiredPlanRoute of ["/2024/plan/", "/en/2024/plan/"]) {
			assert.ok(checkedRoutes.has(requiredPlanRoute), `Req 10 — expected ${requiredPlanRoute} to be built as content`);
		}
		for (const duplicatePlanRoute of ["/2026/plan/", "/2025/plan/", "/en/2026/plan/", "/en/2025/plan/"]) {
			assert.ok(redirectRoutes.has(duplicatePlanRoute), `H3 — expected ${duplicatePlanRoute} to redirect`);
		}
		assert.equal(checkedRoutes.has("/2023/plan/"), false, "Req 10 — 2023 has planned=null so no /2023/plan/");
		assert.equal(redirectRoutes.has("/2023/plan/"), false, "Req 10 — 2023 has planned=null so no /2023/plan/ redirect");
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("Requirements 1, 3, 4, 5, 9, 10: synthetic fixtures verify <3 years, missing-year gap, >8 years decade folding, held_back=0 vs 4, single-lens plan, and no-plan-year card", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-overview-synth-"));

	try {
		// 1) 2 navigable years + single lens ("task" only): figure absent (Req 3), no lens switch even on root (Req 9), /plan/ built for both (Req 10).
		const api2 = path.join(tmpBase, "api-2");
		const out2 = path.join(tmpBase, "dist-2");
		await createSyntheticApi(api2, [
			{
				planYear: 2026,
				lenses: ["task"],
				columns: [
					{ fiscalYear: 2025, role: "previous_plan", expenses: 9_000_000 },
					{ fiscalYear: 2026, role: "plan", expenses: 10_000_000 },
				],
			},
		]);
		await enrichApiDir(api2);
		runAstroBuild(api2, out2);

		for (const route of ["/", "/en/"]) {
			const html = await readFile(routeToDistFile(out2, route), "utf8");
			assert.doesNotMatch(html, /<figure\b/i, `${route}: Req 3 — <figure> must be absent with fewer than 3 years`);
			assert.doesNotMatch(html, /<table\b/i, `${route}: hh-web-home Req 2 — no table on start page`);
			assert.match(html, /data-overview-trend-link/, `${route}: trend link still present with 2 years`);
		}
		for (const rootRoute of ["/2026/", "/en/2026/"]) {
			const html = await readFile(routeToDistFile(out2, rootRoute), "utf8");
			assert.doesNotMatch(
				html,
				/data-control-group="lens"|data-lens-switch/,
				`${rootRoute}: Req 9 — single-lens plan must render no lens switch`,
			);
		}
		for (const [planRoot, targetRoot] of [
			["/2026/plan/", "/2026/"],
			["/en/2026/plan/", "/en/2026/"],
		]) {
			const html = await readFile(routeToDistFile(out2, planRoot), "utf8");
			assert.match(
				html,
				new RegExp(
					`<meta\\b[^>]*http-equiv="refresh"[^>]*content="0;\\s*url=${targetRoot.replaceAll("/", "\\/")}"`,
					"i",
				),
				`${planRoot}: plan-only /plan/ root redirects to ${targetRoot}`,
			);
		}

		// 2) Gap fixture (2021, 2024, 2026 -> 3 navigable years with 2022, 2023, 2025 missing) + clean held_back=0 on 2024 and held_back=4 on 2021.
		const apiGap = path.join(tmpBase, "api-gap");
		const outGap = path.join(tmpBase, "dist-gap");
		await createSyntheticApi(apiGap, [
			{
				planYear: 2026,
				heldBack: 0,
				columns: [
					{ fiscalYear: 2024, role: "actual", expenses: 9_500_000 },
					{ fiscalYear: 2026, role: "plan", expenses: 10_500_000 },
				],
			},
			{
				planYear: 2024,
				heldBack: 0,
				columns: [{ fiscalYear: 2024, role: "plan", expenses: 10_000_000 }],
			},
			{
				planYear: 2023,
				heldBack: 4,
				columns: [{ fiscalYear: 2021, role: "actual", expenses: 8_000_000 }],
			},
		]);
		await enrichApiDir(apiGap);
		runAstroBuild(apiGap, outGap);

		for (const [locale, route] of [
			["de", "/"],
			["en", "/en/"],
		]) {
			const html = await readFile(routeToDistFile(outGap, route), "utf8");
			const slots = [...html.matchAll(/data-year-slot="(\d{4})"\s+data-year-present="(true|false)"/g)].map((m) => [
				Number.parseInt(m[1], 10),
				m[2] === "true",
			]);
			assert.deepEqual(
				slots,
				[
					[2021, true],
					[2022, false],
					[2023, false],
					[2024, true],
					[2025, false],
					[2026, true],
				],
				`${route}: Req 3 — missing years 2022, 2023, 2025 must leave empty slots`,
			);
			// Clean year 2024 (held_back=0 on both sides) shows percentage (-5%) and NO warning mark on actual card diff.
			const actualCard2024 =
				html.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			const diff2024 = actualCard2024.match(/<p\b[^>]*data-card-diff[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(diff2024.includes("%"), `${route}: Req 4 — clean 2024 card diff must include per cent`);
			assert.equal(diff2024.includes("⚠"), false, `${route}: Req 5 — clean 2024 card diff must carry no warning mark`);

			// L6: clean 2024 CSV row uses plain numeric diffPct (e.g. -5), no % or Unicode minus.
			const gapSourceLine = html.match(/<aside\b[^>]*data-overview-source[^>]*>([\s\S]*?)<\/aside>/i)?.[1] ?? "";
			const gapCsvAnchor = parseAnchors(gapSourceLine).find(
				(a) => a.href?.startsWith("data:text/csv;charset=utf-8,") && a.download?.endsWith(".csv"),
			);
			assert.ok(gapCsvAnchor, `${route}: L6 — missing gap overview CSV link`);
			const gapCsvLines = decodeURIComponent(gapCsvAnchor.href.split(",").slice(1).join(",").replaceAll("&amp;", "&"))
				.trimEnd()
				.split("\n");
			const csv2024 = gapCsvLines.find((line) => line.startsWith("2024,"));
			assert.ok(csv2024, `${route}: L6 — missing 2024 row in CSV`);
			const csv2024Cols = csv2024.split(",");
			assert.match(
				csv2024Cols[4],
				/^-?\d+(?:\.\d+)?$/,
				`${route}: L6 — CSV diffPct must be plain numeric, got "${csv2024Cols[4]}"`,
			);
			assert.equal(csv2024Cols[4], "-5", `${route}: L6 — expected exact numeric -5 for 9.5M vs 10.0M`);

			// Year 2021 (held_back=4) names plan 2023 and count 4 in chart mark alt and CSV.
			const slot2021 =
				html.match(/<g\b[^>]*data-year-slot="2021"[^>]*>([\s\S]*?)<\/g>\s*(?=<g\b[^>]*data-year-slot="2022")/i)?.[1] ??
				"";
			assert.ok(
				slot2021.includes(
					locale === "de" ? "Haushaltsplan 2023: 4 Tabellen zurückgehalten" : "Budget plan 2023: 4 tables held back",
				),
				`${route}: Req 5 — 2021 chart slot must name plan 2023 and count 4`,
			);
		}

		// 3) 11 navigable years (2016..2026): all 11 years render as chart slots and CSV rows (no table on /; plan 2022 heldBack=3 marked in chart slot and CSV).
		const api11 = path.join(tmpBase, "api-11");
		const out11 = path.join(tmpBase, "dist-11");
		const specs11 = [];
		for (let py = 2018; py <= 2026; py++) {
			specs11.push({
				planYear: py,
				heldBack: py === 2022 ? 3 : 0,
				columns: [
					{ fiscalYear: py - 2, role: "actual", expenses: 9_000_000 + (py - 2018) * 100_000 },
					{ fiscalYear: py - 1, role: "previous_plan", expenses: 9_200_000 + (py - 2018) * 100_000 },
					{ fiscalYear: py, role: "plan", expenses: 9_500_000 + (py - 2018) * 100_000 },
				],
			});
		}
		await createSyntheticApi(api11, specs11);
		await enrichApiDir(api11);
		runAstroBuild(api11, out11);

		for (const [locale, route] of [
			["de", "/"],
			["en", "/en/"],
		]) {
			const html = await readFile(routeToDistFile(out11, route), "utf8");
			const htmlWithoutClosedDetails = html.replace(/<details\b[^>]*>[\s\S]*?<\/details>/gi, (m) =>
				/\bopen\b/i.test(m.slice(0, m.indexOf(">"))) ? m : "",
			);
			assert.doesNotMatch(
				htmlWithoutClosedDetails,
				/<table\b/i,
				`${route}: hh-web-home Req 2 — no open table on start page even with 11 years`,
			);
			const slotYears11 = [...html.matchAll(/data-year-slot="(\d{4})"/g)].map((m) => Number.parseInt(m[1], 10));
			assert.deepEqual(
				slotYears11,
				[2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026],
				`${route}: 11 navigable years render in chart`,
			);
			const slot2020 =
				html.match(/<g\b[^>]*data-year-slot="2020"[^>]*>([\s\S]*?)<\/g>\s*(?=<g\b[^>]*data-year-slot="2021")/i)?.[1] ??
				"";
			assert.ok(slot2020.includes("⚠"), `${route}: 2020 chart slot must carry held-back mark`);
			assert.ok(
				slot2020.includes(
					locale === "de" ? "Haushaltsplan 2022: 3 Tabellen zurückgehalten" : "Budget plan 2022: 3 tables held back",
				),
				`${route}: 2020 chart slot must name plan 2022 and count 3`,
			);
		}

		// 4) No year of status "plan" exists -> Req 1: strictly one card on / and /en/.
		const apiNoPlan = path.join(tmpBase, "api-no-plan");
		const outNoPlan = path.join(tmpBase, "dist-no-plan");
		await cp(fixtureApiRoot, apiNoPlan, { recursive: true });
		const budgetPath = path.join(apiNoPlan, "v1/budget/999990000000.json");
		const budgetData = JSON.parse(await readFile(budgetPath, "utf8"));
		budgetData.years = budgetData.years.filter((y) => y.status !== "plan");
		await writeFile(budgetPath, JSON.stringify(budgetData, null, 2), "utf8");
		await enrichApiDir(apiNoPlan);
		runAstroBuild(apiNoPlan, outNoPlan);

		for (const route of ["/", "/en/"]) {
			const html = await readFile(routeToDistFile(outNoPlan, route), "utf8");
			const cards = [...html.matchAll(/<article\b[^>]*data-overview-card="([^"]+)"/gi)].map((m) => m[1]);
			assert.deepEqual(
				cards,
				["actual"],
				`${route}: Req 1 — without any plan year, exactly one card (actual) must appear`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Requirement 13: docs/ideas/haushalt-portal.md updates rules 3, 4, 6 and views table", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	const norm = (s) => s.replace(/\s+/g, " ");

	const rule3 = norm(doc.split("\n3. ")[1]?.split("\n4. ")[0] ?? "");
	assert.match(
		rule3,
		/on the overview[\s\S]*picture block[\s\S]*comes first/i,
		"Req 13 / hh-ui-ring Req 5: rule 3 must state picture block comes first on overview",
	);

	const rule4 = norm(doc.split("\n4. ")[1]?.split("\n5. ")[0] ?? "");
	assert.match(
		rule4,
		/without `\/plan\/` shows the best figure known/i,
		"Req 13: rule 4 must state address without /plan/ shows best figure known",
	);

	const rule6 = norm(doc.split("\n6. ")[1]?.split("\n7. ")[0] ?? "");
	assert.match(rule6, /stands above the years/i, "Req 13: rule 6 must state start stands above the years");
	assert.match(
		rule6,
		/newest budget year planned first and newest actual result beside it/i,
		"Req 13: rule 6 must name newest budget year planned first and newest actual result beside it",
	);
	assert.match(rule6, /shows every year/i, "Req 13: rule 6 must state start shows every year");

	const views = doc.split("## The views")[1]?.split("## ")[0] ?? "";
	assert.match(views, /\|\s*\*\*Overview\*\*\s*\|\s*`\/`\s*\|/, "Req 13: views table must name / as Overview");
	assert.match(views, /\|\s*\*\*A year\*\*\s*\|\s*`\/\{year\}\/`/, "Req 13: views table must name /{year}/ as a year");
});
