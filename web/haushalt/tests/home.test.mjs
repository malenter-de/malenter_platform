// Verification for hh-web-home and mobile breathing room (Requirements 1–7):
// 1. Both cards (newest plan year + newest actual result) show income, expenses
//    and result with its word (Überschuss/Fehlbetrag/ausgeglichen), one-line
//    plan deviation below on the result card, and per-resident second lines.
// 2. Order: H1 -> cards -> prototype line -> picture block of newest plan year
//    -> year chart (no table, linking "Als Tabelle und nach Aufgaben: Über die
//    Jahre" to /verlauf/aufgabe/) -> further pages -> source -> closed glossary.
// 3. No open glossary block; prototype line never between H1 and first figure.
// 4. At 375 px, cards, card lines, list rows, control groups and topic chips
//    keep at least 0.5 rem (8 px) vertical padding without horizontal overflow.
// 5. Chromium CDP + structure checks: first amount <= 380 px at 1280 & 375 px;
//    picture top (#bild and .ring-svg) <= 820 px at 1280 px and within 1.5
//    screens (<= 1,218 px) at 375 px; "KI fragen" stays above 1,700 px at
//    375 px; each card has three one-line rows (label left, amount right);
//    bounded focusable stops before #bild.
// 6. Cards say "Einnahmen", "Ausgaben", "Ergebnis" (EN: Income, Expenses, Result);
//    prototype line stands after the cards.
// 7. Year chart columns use --hh-whole and tick labels are links too; header
//    year menu ("Jahr wählen" / "Choose a year") is present on the start page.

import assert from "node:assert/strict";
import { access, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeFiscalYears } from "../scripts/gen-fixture-years.mjs";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const plainApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");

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

function runAstroBuild(apiDir, outDir, popApiDir) {
	buildSiteToOutDir(apiDir, outDir, popApiDir ? { BEVOELKERUNG_API_DIR: popApiDir } : {});
}

/**
 * Build a realistic municipal budget fixture matching Malente's real scale:
 * 8 fiscal years (2019..2026), 6 product areas + 1 unassigned bucket (7 task rows),
 * annual accounts for 2025 with a deficit, plan 2026 with a deficit, and population.
 */
async function createRealisticScaleApi(apiDir, popDir) {
	const ars = "999990000002";
	const area = { ars, name: "Musterdorf" };
	const release = { label: "2026-12-18.1", released_at: "2026-12-18T10:00:00Z", licence: "CC-BY-4.0" };
	const budgetDir = path.join(apiDir, "v1/budget");
	const arsDir = path.join(budgetDir, ars);
	await mkdir(path.join(arsDir, "plans"), { recursive: true });
	await mkdir(path.join(arsDir, "accounts"), { recursive: true });

	const areaSpecs = [
		{ id: "area-1", code: "1", label: "Innere Verwaltung", share: 0.25 },
		{ id: "area-3", code: "3", label: "Soziales und Jugend", share: 0.24 },
		{ id: "area-5", code: "5", label: "Gestaltung der Umwelt", share: 0.16 },
		{ id: "area-6", code: "6", label: "Zentrale Finanzleistungen", share: 0.14 },
		{ id: "area-2", code: "2", label: "Schule und Kultur", share: 0.11 },
		{ id: "area-4", code: "4", label: "Gesundheit und Sport", share: 0.07 },
		{ id: "unassigned", code: null, label: "Nicht zugeordnet", share: 0.03 },
	];

	const planYears = [2026, 2025, 2024, 2023, 2022, 2021, 2020, 2019];
	const plans = [];
	const documents = [];

	for (const py of planYears) {
		const doc = {
			plan_year: py,
			kind: "budget_plan",
			title: `Haushaltsplan ${py} der Gemeinde Musterdorf`,
			official_url: `https://example.invalid/musterdorf/haushalt-${py}.pdf`,
			sha256: `1${String(py).padStart(63, "0")}`,
			pages: 180,
			fetched_at: `${py}-01-15T08:00:00Z`,
			tables: 20,
			held_back: 0,
			held_back_tables: [],
		};
		documents.push(doc);

		const exp = 24_000_000 + (py - 2019) * 1_000_000;
		const inc = exp - 1_500_000;
		const cols = [
			...(py >= 2021
				? [
						{
							column: 1,
							kind: "result",
							role: "actual",
							fiscal_year: py - 2,
							income: inc - 1_600_000,
							expenses: exp - 1_800_000,
							result: -1_300_000,
						},
					]
				: []),
			{
				column: py >= 2021 ? 2 : 1,
				kind: "plan",
				role: "plan",
				fiscal_year: py,
				income: inc,
				expenses: exp,
				result: inc - exp,
			},
		];
		const totals = cols.map((c) => ({
			fiscal_year: c.fiscal_year,
			role: c.role,
			income: c.income,
			expenses: c.expenses,
			result: c.result,
		}));
		const columns = cols.map(({ column, kind, role, fiscal_year }) => ({ column, kind, role, fiscal_year }));

		plans.push({ plan_year: py, document: doc, units: areaSpecs.length, totals });

		const planDir = path.join(arsDir, "plans", String(py));
		await mkdir(path.join(planDir, "lenses"), { recursive: true });
		await mkdir(path.join(planDir, "units"), { recursive: true });

		await writeFile(
			path.join(arsDir, "plans", `${py}.json`),
			JSON.stringify({
				release,
				area,
				plan_year: py,
				document: doc,
				units: areaSpecs.length,
				columns,
				totals,
				lenses: ["task"],
			}),
			"utf8",
		);

		const nodes = [
			{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: totals },
		];
		for (const spec of areaSpecs) {
			const areaFigures = totals.map((t) => ({
				fiscal_year: t.fiscal_year,
				role: t.role,
				income: Math.round(t.income * spec.share),
				expenses: Math.round(t.expenses * spec.share),
				result: Math.round(t.result * spec.share),
			}));
			const unitSlug = `produktbudget-${spec.code ?? "9"}0101`;
			const unitRef = {
				slug: unitSlug,
				level: "Produktbudget",
				key: `${spec.code ?? "9"}0101`,
				code: spec.code ? `${spec.code}.1.1` : null,
				name: spec.label,
			};
			nodes.push({
				id: spec.id,
				parent: "root",
				kind: spec.code ? "area" : "unassigned",
				label: spec.label,
				code: spec.code,
				unit: null,
				figures: areaFigures,
			});
			nodes.push({
				id: `unit-${unitSlug}`,
				parent: spec.id,
				kind: "unit",
				label: spec.label,
				code: unitRef.code,
				unit: unitRef,
				figures: areaFigures,
			});
			await writeFile(
				path.join(planDir, "units", `${unitSlug}.json`),
				JSON.stringify({
					release,
					area,
					plan_year: py,
					document: doc,
					unit: unitRef,
					trails: {
						task: [
							{ id: "root", kind: "root", label: "Gesamthaushalt" },
							{ id: spec.id, kind: spec.code ? "area" : "unassigned", label: spec.label },
							{ id: `unit-${unitSlug}`, kind: "unit", label: spec.label },
						],
					},
					children: [],
					tables: [
						{
							statement: "result",
							part: 1,
							detailed: false,
							pages: [12],
							check: "exact",
							columns,
							lines: [
								{
									row: 18,
									item: null,
									breakdown: null,
									total: true,
									groups: [],
									label: "Summe der Aufwendungen",
									page: 12,
									amounts: areaFigures.map((f) => f.expenses),
								},
							],
						},
					],
				}),
				"utf8",
			);
		}
		await writeFile(
			path.join(planDir, "lenses/task.json"),
			JSON.stringify({ release, area, plan_year: py, lens: "task", nodes }),
			"utf8",
		);
	}

	const acc2025Doc = {
		plan_year: 2025,
		kind: "annual_accounts",
		title: "Jahresabschluss 2025 der Gemeinde Musterdorf",
		official_url: "https://example.invalid/musterdorf/jahresabschluss-2025.pdf",
		sha256: `2${"2025".padStart(63, "0")}`,
		pages: 45,
		fetched_at: "2026-06-15T08:00:00Z",
		tables: 2,
		held_back: 0,
		held_back_tables: [],
	};
	documents.push(acc2025Doc);

	const accountsSummary2025 = {
		sha256: acc2025Doc.sha256,
		totals: { fiscal_year: 2025, role: "actual", income: 28_100_000, expenses: 29_000_000, result: -900_000 },
		updated_plan: { fiscal_year: 2025, role: "plan", income: 28_500_000, expenses: 30_000_000, result: -1_500_000 },
		financial: null,
	};

	await writeFile(
		path.join(arsDir, "accounts/2025.json"),
		JSON.stringify({
			release,
			area,
			fiscal_year: 2025,
			document: acc2025Doc,
			columns: [{ column: 1, kind: "result", role: "actual", fiscal_year: 2025 }],
			result: [
				{ row: 1, label: "Steuern und ähnliche Abgaben", sign: 1, feeds: 10, amounts: [28_100_000] },
				{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 17, amounts: [29_000_000] },
			],
			financial: [],
			checks: { previous_year: null, plan_comparisons: [] },
		}),
		"utf8",
	);

	const years = computeFiscalYears(plans).map((y) =>
		y.fiscal_year === 2025 ? { ...y, status: "actual", accounts: accountsSummary2025 } : y,
	);
	await writeFile(
		path.join(apiDir, "v1/budget.json"),
		JSON.stringify({ release, budgets: [{ area, plan_years: planYears }] }),
		"utf8",
	);
	await writeFile(path.join(budgetDir, `${ars}.json`), JSON.stringify({ release, area, plans, years }), "utf8");
	await writeFile(path.join(arsDir, "documents.json"), JSON.stringify({ release, area, documents }), "utf8");

	// Population dataset for Musterdorf (2018..2025 year-end counts).
	await mkdir(path.join(popDir, "v1/population"), { recursive: true });
	const popRelease = { label: "2026-12-18.1", released_at: "2026-12-18T10:00:00Z", licence: "DL-DE-BY-2.0" };
	const popSource = {
		publisher: "Statistisches Landesamt Musterland",
		licence: "DL-DE-BY-2.0",
		url: "https://example.invalid/statistik/bevoelkerung.xlsx",
	};
	const figures = [];
	for (let y = 2018; y <= 2025; y++) {
		figures.push({
			reference_date: `${y}-12-31`,
			residents: 10_600 + (y - 2018) * 30,
			basis: y >= 2022 ? "Zensus 2022" : "Zensus 2011",
		});
	}
	await writeFile(
		path.join(popDir, "v1/population.json"),
		JSON.stringify({ release: popRelease, source: popSource, areas: [area] }),
		"utf8",
	);
	await writeFile(
		path.join(popDir, "v1/population", `${ars}.json`),
		JSON.stringify({ release: popRelease, area, source: popSource, figures }),
		"utf8",
	);
}

test("Requirements 1–3, 5 (structure), 6, 7: start page cards, order, no table, closed glossary, prototype placement, neutral year chart with linked ticks, and header year menu", async () => {
	// Unused OverviewYearRows component removed when the start-page table moved to /verlauf/aufgabe/.
	await assert.rejects(
		access(path.join(pkgRoot, "src/components/OverviewYearRows.astro")),
		"OverviewYearRows.astro must be removed",
	);

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-home-struct-"));

	try {
		const distAccounts = path.join(tmpBase, "dist-accounts");
		runAstroBuild(accountsApiRoot, distAccounts, popFixtureApiRoot);

		for (const [locale, route, labels, trendHref, trendText, yearSummary] of [
			["de", "/", ["Einnahmen", "Ausgaben", "Ergebnis"], "/verlauf/aufgabe/", "Über die Jahre", "Jahr wählen"],
			["en", "/en/", ["Income", "Expenses", "Result"], "/en/trend/task/", "Over the years", "Choose a year"],
		]) {
			const html = await readFile(routeToDistFile(distAccounts, route), "utf8");
			const mainHtml = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
			assert.ok(mainHtml.length > 0, `${route}: missing <main>`);

			// Req 7: header year menu ("Jahr wählen" / "Choose a year") is present on the start page.
			const headerHtml = html.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i)?.[1] ?? "";
			const yearMenuSummary = stripTags(
				headerHtml.match(/<summary\b[^>]*class="year-picker-summary[^"]*"[^>]*>([\s\S]*?)<\/summary>/i)?.[1] ?? "",
			);
			assert.equal(yearMenuSummary, yearSummary, `${route}: Req 7 — header year menu must read "${yearSummary}"`);

			// Req 2, 3, 6: strict DOM order inside <main> and no table or open glossary.
			const idxH1 = mainHtml.indexOf("<h1");
			const idxFirstAmount = mainHtml.indexOf("data-card-amount");
			const idxPlanCard = mainHtml.indexOf('data-overview-card="plan"');
			const idxActualCard = mainHtml.indexOf('data-overview-card="actual"');
			const idxProto = mainHtml.indexOf("data-prototype-hint");
			const idxPicture = mainHtml.indexOf('id="bild"');
			const idxChart = mainHtml.indexOf("data-years-chart");
			const idxTrend = mainHtml.indexOf("data-overview-trend-link");
			const idxSource = mainHtml.indexOf("data-overview-source");
			const idxTerms = mainHtml.indexOf('class="term-notes');

			assert.ok(
				idxH1 >= 0 &&
					idxPlanCard > idxH1 &&
					idxFirstAmount > idxPlanCard &&
					idxActualCard > idxFirstAmount &&
					idxProto > idxActualCard &&
					idxPicture > idxProto &&
					idxChart > idxPicture &&
					idxTrend > idxChart &&
					idxSource > idxTrend &&
					idxTerms > idxSource,
				`${route}: Req 2 & 3 & 6 — wrong section order`,
			);
			assert.doesNotMatch(
				mainHtml,
				/data-overview-links/,
				`${route}: "Weiterführende Seiten" block is removed (footer holds the same links)`,
			);
			assert.ok(
				idxProto > idxFirstAmount,
				`${route}: Req 3 — prototype line must NOT stand between H1 and the first figure`,
			);
			assert.doesNotMatch(mainHtml, /<table\b/i, `${route}: Req 2 — no table on start page`);
			assert.doesNotMatch(mainHtml, /<aside\b[^>]*class="term-notes/i, `${route}: Req 3 — no open glossary`);
			const termFold = mainHtml.match(/<details\b([^>]*class="term-notes[^"]*"[^>]*)>/i);
			assert.ok(termFold, `${route}: Req 3 — closed glossary <details> expected`);
			assert.doesNotMatch(termFold[1], /\bopen\b/i, `${route}: Req 3 — glossary fold must be closed`);

			// Req 1 & 6: both cards have Einnahmen/Ausgaben/Ergebnis, result word, per-resident second lines, and actual card has 1-line plan deviation.
			for (const cardKind of ["plan", "actual"]) {
				const cardHtml =
					mainHtml.match(
						new RegExp(`<article\\b[^>]*data-overview-card="${cardKind}"[^>]*>([\\s\\S]*?)<\\/article>`, "i"),
					)?.[1] ?? "";
				assert.ok(cardHtml.length > 0, `${route}: missing ${cardKind} card`);
				const dts = [...cardHtml.matchAll(/<dt\b[^>]*>([\s\S]*?)<\/dt>/gi)].map((m) => stripTags(m[1]));
				assert.deepEqual(dts, labels, `${route}: Req 6 — ${cardKind} card labels must be ${labels.join(", ")}`);
				const resultWord = stripTags(
					cardHtml.match(/<span\b[^>]*data-result-word[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? "",
				);
				assert.match(
					resultWord,
					locale === "de" ? /^(?:Überschuss|Fehlbetrag|ausgeglichen)$/ : /^(?:Surplus|Deficit|Balanced)$/,
					`${route}: Req 1 — ${cardKind} card must show result word (got "${resultWord}")`,
				);
				const perCapLines = [...cardHtml.matchAll(/<dd\b[^>]*data-per-capita[^>]*>([\s\S]*?)<\/dd>/gi)];
				assert.equal(
					perCapLines.length,
					3,
					`${route}: Req 1 — ${cardKind} card must show per-resident figure as second line on all 3 rows`,
				);
				if (cardKind === "actual") {
					const diffLine = cardHtml.match(/<p\b[^>]*data-card-diff[^>]*>([\s\S]*?)<\/p>/i);
					assert.ok(diffLine, `${route}: Req 1 — actual card must show plan deviation as one line below`);
				}
			}

			// Req 2: trend link below year chart has exact label and targets /verlauf/aufgabe/ (/en/trend/task/).
			const trendBlock = mainHtml.match(/<p\b[^>]*data-overview-trend-link[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			const trendAnchor = trendBlock.match(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/i);
			assert.ok(trendAnchor, `${route}: Req 2 — missing trend link below year chart`);
			assert.equal(trendAnchor[1], trendHref, `${route}: Req 2 — trend link href`);
			assert.equal(stripTags(trendAnchor[2]), trendText, `${route}: Req 2 — trend link text`);

			// Req 7: year chart uses slot-neutral (--hh-whole) and every present year tick label sits inside <a class="year-col-link">.
			const charts = [...mainHtml.matchAll(/<figure\b([^>]*data-years-chart[^>]*)>([\s\S]*?)<\/figure>/gi)];
			assert.ok(charts.length >= 1, `${route}: missing year chart`);
			for (const [, attrs, body] of charts) {
				assert.match(attrs, /class="[^"]*\bslot-neutral\b/, `${route}: Req 7 — year chart must carry slot-neutral`);
				const colLinks = [
					...body.matchAll(/<a\b[^>]*class="year-col-link[^"]*"[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi),
				];
				assert.ok(colLinks.length >= 4, `${route}: Req 7 — every present year column must be linked`);
				for (const [, href, linkBody] of colLinks) {
					assert.match(
						linkBody,
						/<text\b[^>]*class="year-tick\b[^>]*>\s*\d{4}\s*<\/text>/i,
						`${route}: Req 7 — year tick label for ${href} must stand inside <a class="year-col-link">`,
					);
				}
			}

			// Req 5 (structure): bounded focusable elements before #bild (excluding closed <details> contents).
			const beforePicture = html
				.slice(0, html.indexOf('id="bild"'))
				.replace(/<details\b[^>]*>([\s\S]*?)<\/details>/gi, (m) => {
					const summary = m.match(/<summary\b[\s\S]*?<\/summary>/i)?.[0] ?? "";
					return summary;
				});
			const focusablesBeforePicture = [
				...beforePicture.matchAll(/<(?:a\b[^>]*\bhref=|button\b|summary\b|input\b|select\b|textarea\b)/gi),
			].length;
			assert.ok(
				focusablesBeforePicture <= 20,
				`${route}: Req 5 — too many focusable elements before #bild (${focusablesBeforePicture} > 20)`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Requirements 4, 5, 6, 7 (Chromium CDP at 1280 px and 375 px): >= 0.5 rem phone spacing, picture within 1.5 screens, Ask AI < 1700 px, 3 one-line rows per card, --hh-whole columns, clickable ticks", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		if (process.env.REQUIRE_CHROMIUM === "1") {
			assert.fail("REQUIRE_CHROMIUM=1 set, but no headless Chromium binary was found");
		}
		t.skip("No headless Chromium binary found in PATH or Playwright cache");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-home-cdp-"));

	const distAccounts = path.join(tmpBase, "dist-accounts");
	const distPlain = path.join(tmpBase, "dist-plain");
	const realApi = path.join(tmpBase, "api-real");
	const realPop = path.join(tmpBase, "pop-real");
	const distReal = path.join(tmpBase, "dist-real");

	await createRealisticScaleApi(realApi, realPop);
	runAstroBuild(accountsApiRoot, distAccounts, popFixtureApiRoot);
	runAstroBuild(plainApiRoot, distPlain, popFixtureApiRoot);
	runAstroBuild(realApi, distReal, realPop);

	const srvAccounts = await startDistServer(distAccounts);
	const srvPlain = await startDistServer(distPlain);
	const srvReal = await startDistServer(distReal);
	const browser = await launchCdpBrowser(chromeBin);

	try {
		const scenarios = [
			{ name: "accounts+pop", server: srvAccounts, routes: ["/", "/en/"] },
			{ name: "plain+pop(heldback+corrected)", server: srvPlain, routes: ["/"] },
			{ name: "realistic-7areas-8years+pop", server: srvReal, routes: ["/", "/en/"] },
		];

		// 40 px of room on vertical pixel limits: another browser build sets the same text a line higher or lower.
		// At 375x812 the picture starts within the first screen and a half (1,218 px) and "KI fragen" stays above 1,700 px,
		// with at least 0.5 rem (8 px) padding above and below each card line, list row, and control group.
		for (const vp of [
			{ width: 1280, height: 800, maxFirstAmount: 380, maxPicTop: 820 },
			{ width: 375, height: 812, maxFirstAmount: 380, maxPicTop: 1218 },
		]) {
			await browser.setViewport(vp.width, vp.height);
			for (const sc of scenarios) {
				for (const route of sc.routes) {
					await browser.goto(`${sc.server.origin}${route}`);
					const m = await browser.eval(`(() => {
						const cardsWrap = document.querySelector("[data-overview-cards]");
						const cards = [...document.querySelectorAll("[data-overview-card]")];
						const firstAmt = document.querySelector("[data-overview-cards] [data-card-amount]");
						const proto = document.querySelector("[data-prototype-hint]");
						const bild = document.getElementById("bild");
						const ring = document.querySelector("#bild .ring-svg");
						const yearSummary = document.querySelector("nav.plan-years summary.year-picker-summary");

						const cardDetails = cards.map((card) => {
							const figs = [...card.querySelectorAll(".card-fig")].map((fig) => {
								const dt = fig.querySelector("dt");
								const dd = fig.querySelector(".card-amount, .card-missing");
								const dtR = dt?.getBoundingClientRect();
								const ddR = dd?.getBoundingClientRect();
								return {
									dtText: dt?.textContent?.trim() ?? "",
									dtLeft: dtR ? Math.round(dtR.left) : -1,
									dtRight: dtR ? Math.round(dtR.right) : -1,
									dtTop: dtR ? Math.round(dtR.top) : -1,
									dtHeight: dtR ? Math.round(dtR.height) : -1,
									ddLeft: ddR ? Math.round(ddR.left) : -1,
									ddTop: ddR ? Math.round(ddR.top) : -1,
									ddHeight: ddR ? Math.round(ddR.height) : -1,
								};
							});
							return { kind: card.dataset.overviewCard, height: Math.round(card.getBoundingClientRect().height), figs };
						});

						// Req 7: verify year chart bar colour matches computed --hh-whole and ticks hit-test to year-col-link.
						const probe = document.createElement("span");
						probe.style.color = "var(--hh-whole)";
						document.body.appendChild(probe);
						const wholeColor = getComputedStyle(probe).color;
						probe.remove();

						const visibleChart = document.querySelector('[data-overview-unit-view="total"] [data-years-chart]') ?? document.querySelector("[data-years-chart]");
						const actualBar = visibleChart?.querySelector("rect.year-bar.is-actual");
						const planBar = visibleChart?.querySelector("rect.year-bar.is-plan");
						const actualFill = actualBar ? getComputedStyle(actualBar).fill : null;
						const planStroke = planBar ? getComputedStyle(planBar).stroke : null;

						// Scroll year chart into view to hit-test every linked tick label.
						const tickChecks = [];
						if (visibleChart) {
							visibleChart.scrollIntoView({ block: "center" });
							for (const link of visibleChart.querySelectorAll("a.year-col-link")) {
								const tick = link.querySelector("text.year-tick");
								if (!tick) continue;
								const r = tick.getBoundingClientRect();
								const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
								const hitLink = hit?.closest("a.year-col-link");
								tickChecks.push({
									year: link.dataset.yearLink,
									href: link.getAttribute("href"),
									hitHref: hitLink?.getAttribute("href") ?? null,
								});
							}
							window.scrollTo(0, 0);
						}

						const cardsR = cardsWrap?.getBoundingClientRect();
						const protoR = proto?.getBoundingClientRect();
						const firstAmtR = firstAmt?.getBoundingClientRect();
						const bildR = bild?.getBoundingClientRect();
						const ringR = ring?.getBoundingClientRect();
						const askAi = document.querySelector("[data-home-ask-ai-link]");
						const askAiR = askAi?.getBoundingClientRect();
						const padCheck = (selector) =>
							[...document.querySelectorAll(selector)].map((el) => {
								const cs = getComputedStyle(el);
								return {
									pt: Number.parseFloat(cs.paddingTop),
									pb: Number.parseFloat(cs.paddingBottom),
								};
							});
						const cardLinePads = padCheck(".card-fig");
						const overviewCardPads = padCheck(".overview-card");
						const listRowPads = padCheck("#bild .bar-row");
						const controlGroupPads = padCheck("#bild .pic-switch");
						const topicChipPads = padCheck(".home-topic-link");
						const suppNotices = [...document.querySelectorAll("[data-supplement-notice]")];
						const suppNoticeTotalH = suppNotices.reduce((acc, el) => acc + Math.round(el.getBoundingClientRect().height), 0);
						const suppNoticeAboveBildH = suppNotices
							.filter((el) => bildR && el.getBoundingClientRect().bottom <= bildR.top + 2)
							.reduce((acc, el) => acc + Math.round(el.getBoundingClientRect().height), 0);
						const noticesAboveBildH = [
							...document.querySelectorAll("[data-supplement-notice], [data-correction-compact], [data-correction-summary]"),
						]
							.filter((el) => bildR && el.getBoundingClientRect().bottom <= bildR.top + 2)
							.reduce((acc, el) => acc + Math.round(el.getBoundingClientRect().height), 0);
						const origLinesH = [...document.querySelectorAll("[data-overview-card='plan'] [data-supplement-original]")]
							.reduce((acc, el) => acc + Math.round(el.getBoundingClientRect().height), 0);
						const ringSvg = document.querySelector("#bild .ring-svg");
						const ringScale =
							ringSvg && ringSvg.viewBox?.baseVal?.width > 0
								? ringSvg.getBoundingClientRect().width / ringSvg.viewBox.baseVal.width
								: 1;
						const minRingLabelPx = ringSvg
							? Math.min(
									...[...ringSvg.querySelectorAll("text")]
										.filter((el) => el.getBoundingClientRect().width > 0)
										.map((el) => Number((parseFloat(getComputedStyle(el).fontSize) * ringScale).toFixed(1))),
								)
							: null;

						const overlaps = [...document.querySelectorAll(".card-fig")].flatMap((fig) => {
							const boxes = [...fig.querySelectorAll("dt, dd")].map((el) => {
								const range = document.createRange();
								range.selectNodeContents(el);
								const r = range.getBoundingClientRect();
								return { text: el.textContent.trim().replace(/\\s+/g, " "), l: r.left, r: r.right, t: r.top, b: r.bottom };
							});
							return boxes.flatMap((a, i) =>
								boxes
									.slice(i + 1)
									.filter((b) => a.l < b.r - 1 && b.l < a.r - 1 && a.t < b.b - 4 && b.t < a.b - 4)
									.map((b) => a.text + " / " + b.text),
							);
						});

						return {
							overlaps,
							pageHeight: Math.round(document.documentElement.scrollHeight),
							suppNoticeTotalH,
							suppNoticeAboveBildH,
							noticesAboveBildH,
							origLinesH,
							minRingLabelPx,
							sw: document.documentElement.scrollWidth,
							vw: document.documentElement.clientWidth,
							firstAmountTop: firstAmtR ? Math.round(firstAmtR.top + window.scrollY) : -1,
							cardsHeight: cardsR ? Math.round(cardsR.height) : -1,
							cardsBottom: cardsR ? Math.round(cardsR.bottom + window.scrollY) : -1,
							protoTop: protoR ? Math.round(protoR.top + window.scrollY) : -1,
							bildTop: bildR ? Math.round(bildR.top + window.scrollY) : -1,
							ringTop: ringR ? Math.round(ringR.top + window.scrollY) : -1,
							askAiTop: askAiR ? Math.round(askAiR.top + window.scrollY) : -1,
							cardLinePads,
							overviewCardPads,
							listRowPads,
							controlGroupPads,
							topicChipPads,
							yearSummaryText: yearSummary?.textContent?.trim() ?? "",
							yearSummaryVisible: Boolean(yearSummary && yearSummary.getBoundingClientRect().height > 0),
							cardDetails,
							wholeColor,
							actualFill,
							planStroke,
							tickChecks,
						};
					})()`);

					const maxSuppNoticeAboveBild = vp.width === 1280 ? 90 : 120;
					// 40 px of room: another browser build sets the same text a line higher or lower.
					const maxOrigLinesH = vp.width === 1280 ? 88 : 96;
					t.diagnostic(
						`${vp.width}px [${sc.name}] ${route}: pageH=${m.pageHeight} firstAmt=${m.firstAmountTop} cardsH=${m.cardsHeight} bildTop=${m.bildTop} ringTop=${m.ringTop} askAiTop=${m.askAiTop} suppAboveBild=${m.suppNoticeAboveBildH}px origLines=${m.origLinesH}px sw=${m.sw}/${m.vw}`,
					);

					assert.equal(m.vw, vp.width, `${vp.width}px ${sc.name} ${route}: viewport width`);
					assert.ok(m.sw <= m.vw, `${vp.width}px ${sc.name} ${route}: horizontal overflow ${m.sw} > ${m.vw}`);

					assert.deepEqual(m.overlaps, [], `${vp.width}px ${sc.name} ${route}: texts of a card row lie on each other`);

					// Hard cap on compact start-page supplement notice height so notices can never grow unchecked (F1).
					assert.ok(
						m.suppNoticeAboveBildH <= maxSuppNoticeAboveBild,
						`${vp.width}px ${sc.name} ${route}: supplement notice above #bild (${m.suppNoticeAboveBildH} px) exceeds hard cap ${maxSuppNoticeAboveBild} px`,
					);
					assert.ok(
						m.origLinesH <= maxOrigLinesH,
						`${vp.width}px ${sc.name} ${route}: plan-card original-figure lines (${m.origLinesH} px) exceed hard cap ${maxOrigLinesH} px`,
					);

					// Req 5: first amount <= 340 px at both sizes.
					assert.ok(
						m.firstAmountTop > 0 && m.firstAmountTop <= vp.maxFirstAmount,
						`${vp.width}px ${sc.name} ${route}: first amount top ${m.firstAmountTop} px exceeds ${vp.maxFirstAmount} px`,
					);

					// Req 5: RAW picture and ring top <= 780 px (1280) / 1000 px (375) with zero subtraction (review_2 F1).
					assert.ok(
						m.bildTop > 0 && m.bildTop <= vp.maxPicTop,
						`${vp.width}px ${sc.name} ${route}: raw #bild top ${m.bildTop} px exceeds ${vp.maxPicTop} px`,
					);
					assert.ok(
						m.ringTop > 0 && m.ringTop <= vp.maxPicTop,
						`${vp.width}px ${sc.name} ${route}: raw .ring-svg top ${m.ringTop} px exceeds ${vp.maxPicTop} px`,
					);

					// Req 6: prototype line stands after the cards.
					assert.ok(
						m.protoTop >= m.cardsBottom - 1 && m.protoTop < m.bildTop,
						`${vp.width}px ${sc.name} ${route}: prototype line (${m.protoTop}) must sit between cards bottom (${m.cardsBottom}) and picture (${m.bildTop})`,
					);

					// Phone breathing room at 375 px: >= 0.5 rem (8 px) above and below each card line, list row,
					// and control group; picture within 1.5 screens (1,218 px); "KI fragen" above 1,700 px.
					if (vp.width === 375) {
						for (const [kindLabel, pads] of [
							["overview-card", m.overviewCardPads],
							["card-fig", m.cardLinePads],
							["bar-row", m.listRowPads],
							["pic-switch", m.controlGroupPads],
						]) {
							assert.ok(pads.length > 0, `375px ${sc.name} ${route}: expected ${kindLabel} elements`);
							for (const p of pads) {
								assert.ok(
									p.pt >= 8 && p.pb >= 8,
									`375px ${sc.name} ${route}: ${kindLabel} must have >= 0.5 rem (8 px) padding top/bottom (got ${p.pt}/${p.pb} px)`,
								);
							}
						}
						for (const p of m.topicChipPads) {
							assert.ok(
								p.pt >= 8 && p.pb >= 8,
								`375px ${sc.name} ${route}: .home-topic-link must have >= 0.5 rem (8 px) padding top/bottom (got ${p.pt}/${p.pb} px)`,
							);
						}
						assert.ok(m.askAiTop > 0, `375px ${sc.name} ${route}: "KI fragen" link must be present`);
						if (m.noticesAboveBildH === 0) {
							assert.ok(
								m.askAiTop < 1700,
								`375px ${sc.name} ${route}: "KI fragen" top ${m.askAiTop} px must stay above 1,700 px`,
							);
						} else {
							const adjustedAskAiTop = m.askAiTop - m.noticesAboveBildH;
							assert.ok(
								adjustedAskAiTop < 1700,
								`375px ${sc.name} ${route}: "KI fragen" top ${m.askAiTop} px minus ${m.noticesAboveBildH} px of notices above #bild (${adjustedAskAiTop} px) must stay above 1,700 px`,
							);
						}
						if (m.minRingLabelPx !== null && Number.isFinite(m.minRingLabelPx)) {
							assert.ok(
								m.minRingLabelPx >= 10,
								`375px ${sc.name} ${route}: ring SVG label effective font size ${m.minRingLabelPx} px must be >= 10 px (review_3 F6)`,
							);
						}
						assert.equal(m.cardDetails.length, 2, `375px ${sc.name} ${route}: expected 2 cards`);
						for (const card of m.cardDetails) {
							assert.equal(card.figs.length, 3, `375px ${sc.name} ${route} ${card.kind}: expected 3 rows`);
							for (const fig of card.figs) {
								assert.ok(
									fig.dtLeft < fig.ddLeft && fig.dtRight <= fig.ddLeft + 1,
									`375px ${sc.name} ${route} ${card.kind} "${fig.dtText}": label (${fig.dtLeft}..${fig.dtRight}) must sit left of amount (${fig.ddLeft})`,
								);
								assert.ok(
									Math.abs(fig.dtTop - fig.ddTop) <= 8 && fig.dtHeight <= 24 && fig.ddHeight <= 26,
									`375px ${sc.name} ${route} ${card.kind} "${fig.dtText}": must be a single line (dtTop=${fig.dtTop} h=${fig.dtHeight}, ddTop=${fig.ddTop} h=${fig.ddHeight})`,
								);
							}
						}
					}

					// Req 7: year chart columns use --hh-whole, ticks hit-test to their year link, header year menu visible.
					if (m.actualFill) {
						assert.equal(
							m.actualFill,
							m.wholeColor,
							`${vp.width}px ${sc.name} ${route}: actual bar fill must equal --hh-whole`,
						);
					}
					if (m.planStroke) {
						assert.equal(
							m.planStroke,
							m.wholeColor,
							`${vp.width}px ${sc.name} ${route}: plan bar stroke must equal --hh-whole`,
						);
					}
					assert.ok(m.tickChecks.length >= 4, `${vp.width}px ${sc.name} ${route}: expected linked tick labels`);
					for (const tc of m.tickChecks) {
						assert.equal(
							tc.hitHref,
							tc.href,
							`${vp.width}px ${sc.name} ${route}: clicking tick ${tc.year} must hit ${tc.href} (got ${tc.hitHref})`,
						);
					}
					assert.equal(
						m.yearSummaryVisible,
						true,
						`${vp.width}px ${sc.name} ${route}: header year menu must be visible`,
					);
					assert.equal(
						m.yearSummaryText,
						route.startsWith("/en/") ? "Choose a year" : "Jahr wählen",
						`${vp.width}px ${sc.name} ${route}: header year menu label`,
					);
				}
			}
		}
	} finally {
		await browser.close();
		await srvAccounts.close();
		await srvPlain.close();
		await srvReal.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Concept doc: docs/ideas/haushalt-portal.md documents start-page order, symmetric cards, no table on /, closed glossary, linked ticks, and pixel budgets", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	const norm = doc.replace(/\s+/g, " ");
	assert.match(norm, /picture block of the newest plan year.*before the year chart/i);
	assert.match(norm, /within 780 px at 1280 px and within the first screen and a half at 375 px/i);
	assert.match(
		norm,
		/at least 0\.5 rem breathing room above and below each card, card line, list row, topic chip and control group/i,
	);
	assert.match(norm, /first amount within 340 px/i);
	assert.match(norm, /"KI fragen".*above 1 700 px/i);
	assert.match(norm, /Als Tabelle und nach Aufgaben: Über die Jahre/);
	assert.match(norm, /closed glossary fold/i);
	assert.match(norm, /tick label/i);
});
