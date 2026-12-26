// End-to-end verification tests for hh-web-accounts (Requirements 1–9).
// Builds the portal from tests/fixture-accounts/api (which carries annual
// accounts for 2024 [differing from plan 2026's actual column by 45 EUR on
// expenses / 1,200 EUR on income / 2,355 EUR on result] and 2025 [accounts
// only, no plan actual column], plus Document.held_back_tables with a
// financial-only hold-back on plan 2026 and a result hold-back on plan 2025
// under area-1) and verifies every requirement in German and English.

import assert from "node:assert/strict";
import { access, mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { copy } from "../src/copy/index.ts";
import { formatEuroExact } from "../src/lib/format.ts";
import { findCaveatUnitEntry, findDocumentHeldBack, unitHeldBackCountFromCaveats } from "../src/lib/held-back.ts";
import { fill } from "../src/lib/text.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { buildSyntheticComparisons, buildSyntheticFlow } from "./helpers/series.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir);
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

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectFiles(full, baseDir)));
		} else if (entry.isFile()) {
			files.push(path.relative(baseDir, full).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

test("Requirements 1–8: full built-site verification of release with annual accounts (de and en)", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-accounts-"));

	try {
		runAstroBuild(accountsApiRoot, distDir);

		const deDataHtml = await readFile(routeToDistFile(distDir, "/daten/"), "utf8");
		const enDataHtml = await readFile(routeToDistFile(distDir, "/en/data/"), "utf8");

		// --- Requirement 6: Data page shows documents by kind ("Jahresabschluss 2025", "Haushaltsplan 2025") ---
		for (const [locale, html, expectedKinds] of [
			["de", deDataHtml, ["Haushaltsplan 2026", "Jahresabschluss 2025", "Haushaltsplan 2025", "Jahresabschluss 2024"]],
			["en", enDataHtml, ["Budget plan 2026", "Annual accounts 2025", "Budget plan 2025", "Annual accounts 2024"]],
		]) {
			for (const label of expectedKinds) {
				assert.ok(html.includes(label), `${locale} data page must show document kind label "${label}"`);
			}
			// Fiscal-years table: 2025 & 2024 read from annual accounts (with link), 2023 provisional from plan 2025.
			const row2025 = html.match(/<tr\b[^>]*data-fiscal-year="2025"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const row2024 = html.match(/<tr\b[^>]*data-fiscal-year="2024"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const row2023 = html.match(/<tr\b[^>]*data-fiscal-year="2023"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const accPhrase2025 = locale === "de" ? "laut Jahresabschluss 2025" : "according to the annual accounts 2025";
			const accPhrase2024 = locale === "de" ? "laut Jahresabschluss 2024" : "according to the annual accounts 2024";
			const provPhrase2023 =
				locale === "de" ? "laut Haushaltsplan 2025, vorläufig" : "according to budget plan 2025, provisional";
			assert.ok(row2025.includes(accPhrase2025), `${locale} data table 2025 must say "${accPhrase2025}"`);
			assert.ok(row2024.includes(accPhrase2024), `${locale} data table 2024 must say "${accPhrase2024}"`);
			assert.ok(row2023.includes(provPhrase2023), `${locale} data table 2023 must say "${provPhrase2023}"`);
			// H2: years with released annual accounts must NEVER be labelled preliminary/provisional on /daten/.
			const accountsActualRole = locale === "de" ? "Ist-Ergebnis (tatsächlich)" : "Actual result";
			const provisionalRole = locale === "de" ? "Vorläufiges Ergebnis" : "Provisional result";
			assert.doesNotMatch(
				row2025,
				/vorläufig|provisional/i,
				`${locale} data table 2025 (annual accounts) must not be labelled provisional`,
			);
			assert.doesNotMatch(
				row2024,
				/vorläufig|provisional/i,
				`${locale} data table 2024 (annual accounts) must not be labelled provisional`,
			);
			assert.ok(
				row2025.includes(accountsActualRole),
				`${locale} data table 2025 must carry annual-accounts role "${accountsActualRole}"`,
			);
			assert.ok(
				row2024.includes(accountsActualRole),
				`${locale} data table 2024 must carry annual-accounts role "${accountsActualRole}"`,
			);
			assert.ok(
				row2023.includes(provisionalRole),
				`${locale} data table 2023 (no accounts) must carry provisional role "${provisionalRole}"`,
			);
			assert.doesNotMatch(
				row2025,
				/Ansatz \(geplant\)|Estimate \(planned\)/i,
				`${locale} data table 2025 must not label actual as plan`,
			);
			assert.match(row2025, /<a\b[^>]*href="[^"]*#doc-[^"]+"/, `${locale} data table 2025 must link to document entry`);
			assert.match(row2024, /<a\b[^>]*href="[^"]*#doc-[^"]+"/, `${locale} data table 2024 must link to document entry`);
			// Concrete frozen API link for getAccounts exists and resolves.
			assert.match(html, /\/accounts\/2025\.json/, `${locale} data page must list frozen getAccounts endpoint`);
		}

		// --- Requirement 5: Data page shows cross-document checks table in plain words ---
		for (const [locale, html] of [
			["de", deDataHtml],
			["en", enDataHtml],
		]) {
			const checksSection = html.match(/<section\b[^>]*data-accounts-checks[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(checksSection.length > 0, `${locale} data page missing data-accounts-checks section`);
			const checksTable =
				checksSection.match(/<table\b[^>]*data-accounts-checks-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			assert.ok(checksTable.length > 0, `${locale} checks section must contain data-accounts-checks-table`);
			// Parse exact cells of row 2024: [plan, income_diff, expenses_diff, result_diff, prev_year].
			const checkRow2024 = checksTable.match(/<tr\b[^>]*data-check-year="2024"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const cells2024 = [...checkRow2024.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map((m) => stripTags(m[1]));
			assert.equal(cells2024.length, 5, `${locale} checks row 2024 must have 5 <td> cells`);
			assert.deepEqual(
				[parseExactEuro(cells2024[1]), parseExactEuro(cells2024[2]), parseExactEuro(cells2024[3])],
				[-1200, -45, -2355],
				`${locale} checks row 2024 must report exact [income, expenses, result] diffs [-1200, -45, -2355]`,
			);
			const checkRow2025 = checksTable.match(/<tr\b[^>]*data-check-year="2025"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const cells2025 = [...checkRow2025.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map((m) => stripTags(m[1]));
			assert.equal(cells2025.length, 5, `${locale} checks row 2025 must have 5 <td> cells`);
			assert.equal(
				cells2025[4],
				fill(copy[locale].pages.data.checksPrevYearDiffers, {
					priorYear: 2024,
					incomeDiff: locale === "de" ? "0,00 €" : "€0.00",
					expensesDiff: locale === "de" ? "+1,00 €" : "+\u2060€1.00",
					resultDiff: locale === "de" ? "\u22121,00 €" : "\u2212\u2060€1.00",
				}),
				`${locale} checks row 2025 must state previous-year cent mismatch against 2024`,
			);
		}

		// Collect every doc anchor id on /daten/ so we can verify every #doc-... link resolves.
		const deDocIds = new Set([...deDataHtml.matchAll(/\bid="(doc-[a-z0-9-]+)"/gi)].map((m) => m[1]));
		assert.ok(deDocIds.size >= 4, `Expected >= 4 document anchors on /daten/, got ${deDocIds.size}`);

		// --- Requirement 2, 3, 7: Start page (/ and /en/) ---
		for (const [locale, route] of [
			["de", "/"],
			["en", "/en/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const accPhrase2025 = locale === "de" ? "laut Jahresabschluss 2025" : "according to the annual accounts 2025";
			const accPhrase2024 = locale === "de" ? "laut Jahresabschluss 2024" : "according to the annual accounts 2024";
			const provPhrase2023 =
				locale === "de" ? "laut Haushaltsplan 2025, vorläufig" : "according to budget plan 2025, provisional";

			// Actual card must be 2025 (newest year with accounts!) showing 17,450,000 EUR actual,
			// compared against 16,000,000 EUR planned, linked to annual accounts document on data page,
			// with NO held-back warning mark on the actual figure itself (plan 2025 has held-back result table,
			// so planned & diff carry the mark, NOT the accounts actual!).
			const actualCard =
				html.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			assert.ok(actualCard.length > 0, `${route}: missing actual card`);
			assert.match(
				html,
				/data-overview-card="actual"[^>]*data-card-year="2025"/,
				`${route}: newest actual card must be 2025`,
			);
			assert.ok(
				actualCard.includes("17.450.000") || actualCard.includes("17,450,000"),
				`${route}: actual card must show 2025 accounts expenses 17,450,000`,
			);
			assert.ok(actualCard.includes(accPhrase2025), `${route}: actual card must say "${accPhrase2025}"`);
			assert.match(
				actualCard,
				/<a\b[^>]*href="[^"]*#doc-[^"]+"/,
				`${route}: actual card must link to accounts doc on data page`,
			);
			// Primary figure (<div class="card-fig card-fig-primary">) must carry NO held-back mark!
			const actualPrimaryFig =
				actualCard.match(/<div\b[^>]*class="card-fig card-fig-primary"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.doesNotMatch(
				actualPrimaryFig,
				/data-held-back-mark/,
				`${route}: Req 7 — accounts actual figure must carry no held-back mark`,
			);

			// Plan card (2026) comes from plan 2026 which held back ONLY a financial table -> Req 7: NO held-back mark!
			const planCard = html.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			assert.ok(planCard.length > 0, `${route}: missing plan card`);
			assert.doesNotMatch(
				planCard,
				/data-held-back-mark/,
				`${route}: Req 7 — plan 2026 held back only a financial table so plan card must carry NO held-back mark`,
			);

			// Overview years chart slots (the table moved to /verlauf/aufgabe/ in hh-web-home):
			const figHtml = html.match(/<figure\b[^>]*data-years-chart[^>]*>([\s\S]*?)<\/figure>/i)?.[1] ?? "";
			const slot2026 = figHtml.match(/<g\b[^>]*data-year-slot="2026"[\s\S]*?(?=<\/svg>)/i)?.[0] ?? "";
			const slot2025 =
				figHtml.match(/<g\b[^>]*data-year-slot="2025"[\s\S]*?(?=<g\b[^>]*data-year-slot="2026")/i)?.[0] ?? "";
			const slot2024 =
				figHtml.match(/<g\b[^>]*data-year-slot="2024"[\s\S]*?(?=<g\b[^>]*data-year-slot="2025")/i)?.[0] ?? "";
			const slot2023 =
				figHtml.match(/<g\b[^>]*data-year-slot="2023"[\s\S]*?(?=<g\b[^>]*data-year-slot="2024")/i)?.[0] ?? "";
			assert.ok(
				slot2026.length > 0 && slot2025.length > 0 && slot2024.length > 0 && slot2023.length > 0,
				`${route}: expected 2023..2026 chart slots`,
			);

			assert.doesNotMatch(
				slot2026,
				/data-held-back-mark/,
				`${route}: Req 7 — 2026 slot (financial-only hold-back) must carry no mark`,
			);
			assert.ok(
				slot2025.includes("17,5") || slot2025.includes("17.5"),
				`${route}: 2025 slot actual must reflect accounts 17.5M`,
			);
			assert.ok(
				slot2024.includes("18,4") || slot2024.includes("18.4"),
				`${route}: 2024 slot actual must reflect accounts 18.4M`,
			);
			assert.match(
				slot2023,
				/data-held-back-mark/,
				`${route}: Req 7 — 2023 slot (plan 2025 result hold-back) must carry mark`,
			);
			// Overview CSV carries exact accounts totals and sources for every year.
			const sourceLine = html.match(/<aside\b[^>]*data-overview-source[^>]*>([\s\S]*?)<\/aside>/i)?.[1] ?? "";
			const csvMatch = sourceLine.match(/href="data:text\/csv;charset=utf-8,([^"]+)"/i);
			assert.ok(csvMatch, `${route}: missing overview CSV download`);
			const csvText = decodeURIComponent(csvMatch[1].replaceAll("&amp;", "&"));
			assert.ok(csvText.includes("2025,17450000,"), `${route}: CSV 2025 row actual must be accounts 17450000`);
			assert.ok(csvText.includes(accPhrase2025), `${route}: CSV 2025 row must say "${accPhrase2025}"`);
			assert.ok(csvText.includes("2024,18400045,"), `${route}: CSV 2024 row actual must be accounts 18400045`);
			assert.ok(csvText.includes(accPhrase2024), `${route}: CSV 2024 row must say "${accPhrase2024}"`);
			assert.ok(csvText.includes(provPhrase2023), `${route}: CSV 2023 row must say "${provPhrase2023}"`);
			assert.doesNotMatch(
				html,
				/kein geprüfter Jahresabschluss|no audited annual account/i,
				`${route}: Req 3 — no audited caveat wording`,
			);
		}

		// --- Requirement 1, 2, 3, 4: 2025 (accounts only, no plan actual column) at root & below root ---
		for (const [locale, rootRoute, areaRoute, deptRoute, unitRoutePath, planRootRoute] of [
			["de", "/2025/", "/2025/aufgabe/area-1/", "/2025/amt/", "/2025/einheit/produktbudget-11101/", "/2025/plan/"],
			[
				"en",
				"/en/2025/",
				"/en/2025/task/area-1/",
				"/en/2025/department/",
				"/en/2025/unit/produktbudget-11101/",
				"/en/2025/plan/",
			],
		]) {
			const rootHtml = await readFile(routeToDistFile(distDir, rootRoute), "utf8");
			assert.equal(
				extractHeadlineFigure(rootHtml, rootRoute),
				17_450_000,
				`${rootRoute}: root headline must be 2025 accounts expenses`,
			);
			assert.ok(
				rootHtml.includes(locale === "de" ? "laut Jahresabschluss 2025" : "according to the annual accounts 2025"),
				`${rootRoute}: must name annual accounts 2025`,
			);
			assert.match(
				rootHtml,
				/data-accounts-kinds/,
				`${rootRoute}: Req 4 — must show accounts income and expenses by kind`,
			);
			assert.match(rootHtml, /data-flow-section/, `${rootRoute}: Req 4 — must render flow section from accounts`);
			assert.match(
				rootHtml,
				/data-flow-accounts-note/,
				`${rootRoute}: Req 4 — flow must note why expense kinds stand on the right`,
			);
			// Flow right side must show expense kinds (e.g. Personalaufwendungen), not task areas (Schule und Kultur).
			const flowSection = rootHtml.match(/<section\b[^>]*data-flow-section[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(
				flowSection.includes("Personalaufwendungen"),
				`${rootRoute}: Req 4 — flow right side must draw expense kinds`,
			);
			assert.equal(
				flowSection.includes("Schule und Kultur"),
				false,
				`${rootRoute}: Req 4 — accounts flow must not draw task areas on the right`,
			);
			// Breakdown below root on /2025/ MUST be labelled as plan with 1 sentence about accounts by kind only!
			assert.match(
				rootHtml,
				/data-accounts-plan-only-note/,
				`${rootRoute}: Req 1 — must include 1 sentence explaining breakdown below root is planned because accounts are by kind only`,
			);
			const childrenHeading = rootHtml.match(/<h2\b[^>]*id="children-heading"[^>]*>([\s\S]*?)<\/h2>/i)?.[1] ?? "";
			assert.equal(
				childrenHeading.replace(/<[^>]+>/g, "").trim(),
				locale === "de" ? "Wofür? Die Aufgaben 2025" : "What for? Tasks 2025",
				`${rootRoute}: Req 4 — root ring heading uses plain tasks heading`,
			);
			const ringCentre = rootHtml.match(/<div\b[^>]*class="ring-centre[^"]*"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.match(
				ringCentre,
				locale === "de" ? /geplant/i : /planned/i,
				`${rootRoute}: Req 1 & M9 — ring centre must label planned sum`,
			);
			assert.match(
				ringCentre,
				locale === "de" ? /tatsächlich/i : /actual/i,
				`${rootRoute}: M9 — ring centre must also carry actual sum`,
			);
			assert.doesNotMatch(rootHtml, /kein geprüfter Jahresabschluss|no audited annual account/i);

			// Review 1 L1 + hh-ui-notices Req 9: Explain bridge on an accounts root cites the annual accounts,
			// while the Stage 3 calculated-statements footnote lives on /methode/#explain only.
			const explainBridge = rootHtml.match(/<table\b[^>]*data-explain-bridge[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			assert.ok(explainBridge.length > 0, `${rootRoute}: missing Explain bridge`);
			assert.doesNotMatch(
				rootHtml,
				/data-explain-footnote/,
				`${rootRoute}: Stage 3 calculated-statements footnote must stay on /methode/#explain`,
			);
			assert.ok(
				explainBridge.includes(locale === "de" ? "Block im Jahresabschluss" : "Annual accounts block"),
				`${rootRoute}: L1 — Explain bridge column header must name annual accounts`,
			);
			assert.doesNotMatch(
				explainBridge,
				/Block im Plan|Operating plan block|Zeilen des Plans|operating plan/i,
				`${rootRoute}: L1 — Explain block on accounts root must not claim figures come from the plan`,
			);

			// Review 1 L2: LeadCompare on /2025/ (prev-year 2024 from accounts) carries "laut Jahresabschluss 2024" + doc link.
			const rootLeadCompare = rootHtml.match(/<dl\b[^>]*data-lead-compare[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
			const rootPrevEntry =
				rootLeadCompare.match(/<div\b[^>]*data-compare-entry="prev-year"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			const accPhrase2024 = locale === "de" ? "laut Jahresabschluss 2024" : "according to the annual accounts 2024";
			assert.ok(
				rootPrevEntry.includes(accPhrase2024),
				`${rootRoute}: L2 — LeadCompare 2024 entry must say "${accPhrase2024}"`,
			);
			assert.match(
				rootPrevEntry,
				/<a\b[^>]*href="[^"]*#doc-[^"]+"/,
				`${rootRoute}: L2 — LeadCompare 2024 accounts entry must link to data page document`,
			);

			// Review 1 L2: LeadCompare on /2025/amt/ (other-basis 2025 actual from accounts) carries "laut Jahresabschluss 2025" + doc link.
			const dept2025Html = await readFile(routeToDistFile(distDir, deptRoute), "utf8");
			const dept2025LeadCompare = dept2025Html.match(/<dl\b[^>]*data-lead-compare[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
			const dept2025OtherEntry =
				dept2025LeadCompare.match(/<div\b[^>]*data-compare-entry="other-basis"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			const accPhrase2025 = locale === "de" ? "laut Jahresabschluss 2025" : "according to the annual accounts 2025";
			assert.ok(
				dept2025OtherEntry.includes(accPhrase2025),
				`${deptRoute}: L2 — LeadCompare 2025 actual entry must say "${accPhrase2025}"`,
			);
			assert.match(
				dept2025OtherEntry,
				/<a\b[^>]*href="[^"]*#doc-[^"]+"/,
				`${deptRoute}: L2 — LeadCompare 2025 accounts entry must link to data page document`,
			);

			// Below root on 2025 (area, department, unit): NEVER call plan figures actual!
			for (const subRoute of [areaRoute, deptRoute, unitRoutePath]) {
				const subHtml = await readFile(routeToDistFile(distDir, subRoute), "utf8");
				const basisSpan = subHtml.match(/<span\b[^>]*data-header-basis[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? "";
				assert.equal(
					stripTags(basisSpan),
					"Plan",
					`${subRoute}: Req 1 — header basis on accounts-only subpage must be Plan`,
				);
				const heroHtml =
					subHtml.match(/<section\b[^>]*class="section hero[^"]*"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
				const cleanHero = heroHtml
					.replace(/<section\b[^>]*data-control-bar[^>]*>[\s\S]*?<\/section>/gi, "")
					.replace(/<p\b[^>]*data-basis-note[^>]*>[\s\S]*?<\/p>/gi, "")
					.replace(/<dl\b[^>]*data-lead-compare[^>]*>[\s\S]*?<\/dl>/gi, "")
					.replace(/<details\b[^>]*class="term-notes"[^>]*>[\s\S]*?<\/details>/gi, "");
				assert.doesNotMatch(
					stripTags(cleanHero),
					/\b(?:tatsächlich\w*|actual\w*)\b/i,
					`${subRoute}: Req 1 — hero must never label plan figures as actual`,
				);
				const basisNote = subHtml.match(/<p\b[^>]*data-basis-note[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
				assert.ok(basisNote.length > 0, `${subRoute}: Req 1 — must include note that accounts are by kind only`);
				assert.ok(
					basisNote.includes(`href="${rootRoute}"`),
					`${subRoute}: basis note must link to ${rootRoute} for whole-budget actual`,
				);
			}

			// /2025/plan/ stays planned everywhere, with switch to /2025/.
			const planHtml = await readFile(routeToDistFile(distDir, planRootRoute), "utf8");
			assert.equal(extractHeadlineFigure(planHtml, planRootRoute), 16_000_000);
			assert.match(planHtml, /data-control-group="basis"/, `${planRootRoute}: root plan page switches to actual`);
		}

		// --- Requirement 2, 3, 4: 2024 (both accounts AND plan actual column, differing by 45 EUR) ---
		for (const [locale, route2024, dept2024, area2024] of [
			["de", "/2024/", "/2024/amt/", "/2024/aufgabe/area-1/"],
			["en", "/en/2024/", "/en/2024/department/", "/en/2024/task/area-1/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route2024), "utf8");
			assert.equal(
				extractHeadlineFigure(html, route2024),
				18_400_045,
				`${route2024}: root must show 2024 accounts expenses 18,400,045`,
			);
			assert.ok(
				html.includes(locale === "de" ? "laut Jahresabschluss 2024" : "according to the annual accounts 2024"),
				`${route2024}: must say annual accounts 2024`,
			);
			assert.match(html, /data-accounts-kinds/, `${route2024}: Req 4 — must show accounts income & expenses by kind`);
			assert.match(html, /data-flow-accounts-note/, `${route2024}: Req 4 — flow drawn from accounts with note`);
			// Exact difference sentence between accounts (18,400,045) and plan result column sum (18,400,000), diff 45, provisional!
			const diffNote = html.match(/<p\b[^>]*data-accounts-plan-diff-note[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(diffNote.length > 0, `${route2024}: Req 2 — missing accounts-vs-plan diff sentence`);
			const expectedTaskDiff = fill(copy[locale].lensView.accountsPlanDiffNote.task, {
				year: 2024,
				sourcePlanYear: 2026,
				planExact: formatEuroExact(18_400_000, locale),
				accountsExact: formatEuroExact(18_400_045, locale),
				diffExact: formatEuroExact(45, locale),
			}).replace(/\s+/g, " ");
			assert.equal(stripTags(diffNote), expectedTaskDiff, `${route2024}: Req 2 — exact accounts-vs-plan diff sentence`);
			assert.doesNotMatch(html, /kein geprüfter Jahresabschluss|no audited annual account/i);

			// Review 1 L2: LeadCompare on /2024/ (prev-year 2023 from plan 2025) carries provisional source wording.
			const leadCompare2024 = html.match(/<dl\b[^>]*data-lead-compare[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
			const prevEntry2024 =
				leadCompare2024.match(/<div\b[^>]*data-compare-entry="prev-year"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			const provPhrase2023 =
				locale === "de" ? "laut Haushaltsplan 2025, vorläufig" : "according to budget plan 2025, provisional";
			assert.ok(
				prevEntry2024.includes(provPhrase2023),
				`${route2024}: L2 — LeadCompare 2023 plan-actual entry must say "${provPhrase2023}"`,
			);

			// Review 1 M1: department-lens root for 2024 must also show whole-budget accounts figures,
			// link "laut Jahresabschluss 2024", name the exact 45 EUR difference, and not carry a provisional source caveat.
			const deptHtml = await readFile(routeToDistFile(distDir, dept2024), "utf8");
			assert.equal(
				extractHeadlineFigure(deptHtml, dept2024),
				18_400_045,
				`${dept2024}: M1 — department root must show 2024 accounts expenses 18,400,045`,
			);
			assert.ok(
				deptHtml.includes(locale === "de" ? "laut Jahresabschluss 2024" : "according to the annual accounts 2024"),
				`${dept2024}: M1 — department root must say annual accounts 2024`,
			);
			const deptDiffNote = deptHtml.match(/<p\b[^>]*data-accounts-plan-diff-note[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(deptDiffNote.length > 0, `${dept2024}: M1 — department root missing accounts-vs-plan diff sentence`);
			const expectedDeptDiff = fill(copy[locale].lensView.accountsPlanDiffNote.department, {
				year: 2024,
				sourcePlanYear: 2026,
				planExact: formatEuroExact(18_400_000, locale),
				accountsExact: formatEuroExact(18_400_045, locale),
				diffExact: formatEuroExact(45, locale),
			}).replace(/\s+/g, " ");
			assert.equal(
				stripTags(deptDiffNote),
				expectedDeptDiff,
				`${dept2024}: M1 — department root exact accounts-vs-plan diff sentence`,
			);
			assert.doesNotMatch(
				deptHtml,
				/data-source-actual-caveat/,
				`${dept2024}: M1 — department root with annual accounts must not show provisional plan caveat in SourceNotice`,
			);

			const areaHtml = await readFile(routeToDistFile(distDir, area2024), "utf8");
			assert.doesNotMatch(areaHtml, /kein geprüfter Jahresabschluss|no audited annual account/i);
			assert.ok(
				(locale === "de" ? /vorläufig/i : /provisional/i).test(areaHtml),
				`${area2024}: subpage keeps provisional plan actual column`,
			);
		}

		// --- Requirement 1, 2, 7: Trend pages (/verlauf/ and /verlauf/aufgabe/area-1/ and area-2/) ---
		for (const [locale, rootTrend, area1Trend, area2Trend] of [
			["de", "/verlauf/", "/verlauf/aufgabe/area-1/", "/verlauf/aufgabe/area-2/"],
			["en", "/en/trend/", "/en/trend/task/area-1/", "/en/trend/task/area-2/"],
		]) {
			const rootTrendHtml = await readFile(routeToDistFile(distDir, rootTrend), "utf8");
			const row2025 = rootTrendHtml.match(/<tr\b[^>]*data-trend-year="2025"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const row2024 = rootTrendHtml.match(/<tr\b[^>]*data-trend-year="2024"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			assert.ok(
				row2025.includes("17.450.000") || row2025.includes("17,450,000"),
				`${rootTrend}: 2025 actual from accounts`,
			);
			assert.ok(
				row2024.includes("18.400.045") || row2024.includes("18,400,045"),
				`${rootTrend}: 2024 actual from accounts`,
			);
			// Area 1 trend: 2025 MUST NOT have an actual amount (2025 is accounts-only!) and 2025 planned & 2023 actual MUST carry held-back mark (plan 2025 result hold-back on produktbudget-11202 under area-1).
			const area1Html = await readFile(routeToDistFile(distDir, area1Trend), "utf8");
			const area1Row2025 = area1Html.match(/<tr\b[^>]*data-trend-year="2025"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const area1Cells2025 = [...area1Row2025.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map((m) => stripTags(m[1]));
			assert.ok(
				area1Cells2025[0].includes("–") ||
					area1Cells2025[0].includes(locale === "de" ? "nicht ausgewiesen" : "not reported"),
				`${area1Trend}: Req 1 — area-1 must have NO actual figure for accounts-only year 2025 (got "${area1Cells2025[0]}")`,
			);
			assert.match(
				area1Row2025,
				/data-held-back-mark/,
				`${area1Trend}: Req 7 — area-1 2025 planned must carry held-back mark`,
			);

			// Area 2 trend: plan 2025's held-back result table is under area-1, NOT area-2 -> Req 7: NO held-back mark on area-2!
			const area2Html = await readFile(routeToDistFile(distDir, area2Trend), "utf8");
			assert.doesNotMatch(
				area2Html,
				/data-held-back-mark/,
				`${area2Trend}: Req 7 — area-2 has no held-back result table below it and must carry NO held-back mark`,
			);
		}

		// --- Requirement 6 & 8: Method page (/methode/ and /en/method/) ---
		for (const [locale, route] of [
			["de", "/methode/"],
			["en", "/en/method/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const plain = stripTags(html);
			// Req 6: separate entries per document; 2025 accounts NOT added to 2025 plan!
			const heldSection = html.match(/<section\b[^>]*data-method-held-back[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			const heldPlain = stripTags(heldSection);
			assert.ok(
				heldPlain.includes(locale === "de" ? "Jahresabschluss 2025: 0 Tabellen" : "Annual accounts 2025: 0 tables"),
				`${route}: Req 6 — must count Jahresabschluss 2025 separately`,
			);
			assert.ok(
				heldPlain.includes(locale === "de" ? "Haushaltsplan 2025: 1 Tabelle" : "Budget plan 2025: 1 table"),
				`${route}: Req 6 — must count Haushaltsplan 2025 separately (not merged with accounts)`,
			);
			assert.ok(
				heldPlain.includes(locale === "de" ? "Jahresabschluss 2024: 0 Tabellen" : "Annual accounts 2024: 0 tables"),
				`${route}: Req 6 — must count Jahresabschluss 2024 separately`,
			);
			// Req 8: largest diff from checks (2,355 EUR) derived at build time; "Was noch fehlt" loses accounts; no "geprüft"/"audited" of accounts.
			assert.ok(
				plain.includes(locale === "de" ? "2.355" : "2,355"),
				`${route}: Req 8 — method page must state largest difference from checks (2,355 EUR)`,
			);
			const missingHeading = locale === "de" ? "Was noch fehlt" : "What is still missing";
			const missingSection =
				html.match(new RegExp(`<h2[^>]*>${missingHeading}<\\/h2>\\s*<p[^>]*>([\\s\\S]*?)<\\/p>`, "i"))?.[1] ?? "";
			assert.ok(missingSection.length > 0, `${route}: missing "${missingHeading}" section`);
			assert.doesNotMatch(
				missingSection,
				/Jahresabschl|annual account/i,
				`${route}: Req 8 — "${missingHeading}" must no longer list annual accounts`,
			);
			assert.doesNotMatch(
				plain,
				/geprüfte[rn]?\s+Jahresabschl|audited\s+annual\s+account/i,
				`${route}: Req 3 — never say audited of annual accounts`,
			);
		}

		// Verify all built HTML links to /daten/#doc-... resolve to real document ids on /daten/,
		// every frozen API link resolves to a real file, and every page has unique link names per href.
		const allHtml = (await collectFiles(distDir)).filter((f) => f.endsWith(".html"));
		let docAnchorLinksChecked = 0;
		for (const rel of allHtml) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			for (const m of html.matchAll(/href="(?:\/daten\/|\/en\/data\/)#(doc-[a-z0-9-]+)"/gi)) {
				docAnchorLinksChecked += 1;
				assert.ok(deDocIds.has(m[1]), `${rel}: broken document anchor #${m[1]}`);
			}
			// Verify every frozen API link resolves to a real JSON file in accountsApiRoot
			// (labelled prefix on data pages, fixed /daten/aktuell/api/ on all other pages).
			const isDataPage = rel === "daten/index.html" || rel === "en/data/index.html";
			const apiPrefix = isDataPage ? "/daten/2026-12-18.1/api/" : "/daten/aktuell/api/";
			for (const m of html.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*data-frozen-api-link[^>]*>/gi)) {
				const parsed = new URL(m[1]);
				assert.ok(parsed.pathname.startsWith(apiPrefix), `${rel}: unexpected frozen API path ${parsed.pathname}`);
				await access(path.join(accountsApiRoot, parsed.pathname.slice(apiPrefix.length)));
			}
			// Unique link accessible names per distinct href across every page built with accounts.
			const hrefByLinkName = new Map();
			for (const m of html.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)) {
				const attrs = m[1];
				const href = attrs.match(/\bhref="([^"]*)"/i)?.[1];
				if (!href) continue;
				const aria = attrs.match(/\baria-label="([^"]*)"/i)?.[1];
				const name = (aria ?? stripTags(m[2])).trim();
				if (!name) continue;
				const prev = hrefByLinkName.get(name);
				if (prev !== undefined && prev !== href) {
					assert.fail(`${rel}: duplicate link name "${name}" pointing to both "${prev}" and "${href}"`);
				}
				hrefByLinkName.set(name, href);
			}
			// No legacy "kein geprüfter Jahresabschluss" / "no audited annual account" anywhere in accounts release.
			assert.doesNotMatch(
				html,
				/kein geprüfter Jahresabschluss|no audited annual account/i,
				`${rel}: Req 3 — must not carry old audited-account caveat`,
			);
		}
		assert.ok(
			docAnchorLinksChecked >= 10,
			`Expected >= 10 links to data-page document entries, got ${docAnchorLinksChecked}`,
		);

		// Concept doc updated.
		const ideaDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
		assert.match(ideaDoc, /annual accounts/i, "docs/ideas/haushalt-portal.md must describe annual accounts");

		// Verify AccountsKinds.svelte does not import catalogues or formatters (pure component rule).
		const akSource = await readFile(path.join(pkgRoot, "src/components/AccountsKinds.svelte"), "utf8");
		assert.doesNotMatch(akSource, /from\s+["']\.\.\/copy\//, "AccountsKinds.svelte must not import copy/");
		assert.doesNotMatch(akSource, /from\s+["']\.\.\/lib\/format/, "AccountsKinds.svelte must not import format.ts");
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("Requirement 7 unit: held-back scoping distinguishes result vs financial tables and legacy documents", async () => {
	const budget = JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const plan2025 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2025.json"), "utf8"),
	);
	const plan2026 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const plan2025Doc = plan2025.document;
	const plan2026Doc = plan2026.document;
	const task2025Raw = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2025/lenses/task.json"), "utf8"),
	);
	const task2026Raw = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const comp2026 = buildSyntheticComparisons({
		fiscalYear: 2026,
		budget,
		plansByYear: { 2025: plan2025, 2026: plan2026 },
		taskTreesByPlanYear: { 2025: task2025Raw, 2026: task2026Raw },
	});
	const caveats = JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/caveats.json"), "utf8"));
	const hb2026 = (nodeId) =>
		comp2026.default.lenses.task.nodes.find((n) => n.id === nodeId)?.current_held_back_count ?? -1;

	// Plan 2026 holds back only a financial table -> result totals & nodes carry 0 mark.
	assert.equal(findDocumentHeldBack(caveats, plan2026Doc.sha256)?.result_count, 0);
	assert.equal(findDocumentHeldBack(caveats, plan2026Doc.sha256)?.financial_count, 1);
	assert.equal(hb2026("root"), 0);
	assert.equal(hb2026("area-1"), 0);
	const u11203 = findCaveatUnitEntry(caveats, 2026, "produktbudget-11203");
	assert.equal(u11203?.held_back_financial_tables.length, 1);
	assert.equal(u11203?.held_back_result_tables.length, 0);
	assert.equal(unitHeldBackCountFromCaveats(caveats, 2026, "produktbudget-11203"), 1);

	// Plan 2025 holds back a result table on produktbudget-11202 (under area-1 -> group-1-1).
	const comp2025 = buildSyntheticComparisons({
		fiscalYear: 2025,
		budget,
		plansByYear: { 2025: plan2025, 2026: plan2026 },
		taskTreesByPlanYear: { 2025: task2025Raw, 2026: task2026Raw },
	});
	const hb2025 = (nodeId) =>
		comp2025.planned.lenses.task.nodes.find((n) => n.id === nodeId)?.current_held_back_count ?? -1;
	assert.equal(findDocumentHeldBack(caveats, plan2025Doc.sha256)?.result_count, 1);
	assert.equal(hb2025("root"), 1);
	assert.equal(hb2025("area-1"), 1);
	assert.equal(hb2025("group-1-1"), 1);
	assert.equal(hb2025("unit-produktbudget-11201"), 1);
	assert.equal(hb2025("unit-produktbudget-11202"), 1);
	assert.equal(hb2025("area-2"), 0);
	assert.equal(hb2025("unit-produktbudget-11101"), 0);
	assert.equal(findCaveatUnitEntry(caveats, 2025, "produktbudget-11202")?.held_back_result_tables.length ?? 0, 1);
	assert.equal(findCaveatUnitEntry(caveats, 2025, "produktbudget-11101")?.held_back_result_tables.length ?? 0, 0);

	// Legacy document without held_back_tables falls back conservatively to doc.held_back in backend comparisons.
	const legacyDoc = { ...plan2026Doc, held_back_tables: undefined };
	const compLegacy = buildSyntheticComparisons({
		fiscalYear: 2026,
		budget: {
			...budget,
			plans: budget.plans.map((p) => (p.plan_year === 2026 ? { ...p, document: legacyDoc } : p)),
		},
		plansByYear: { 2025: plan2025, 2026: { ...plan2026, document: legacyDoc } },
		taskTreesByPlanYear: { 2025: task2025Raw, 2026: task2026Raw },
	});
	assert.equal(compLegacy.default.lenses.task.nodes.find((n) => n.id === "area-2")?.current_held_back_count, 1);
});

test("Requirement 4 unit: backend getFlow accepts cent-to-euro rounding drift and refuses real mismatches", async () => {
	const accounts2025 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2025.json"), "utf8"),
	);
	const budget = JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const fy2025 = budget.years.find((y) => y.fiscal_year === 2025);
	const summary2025 = fy2025.accounts;
	const task2025 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2025/lenses/task.json"), "utf8"),
	);

	// Exact match succeeds.
	const exact = buildSyntheticFlow({
		fiscalYear: 2025,
		fyEntry: fy2025,
		accountsPayload: accounts2025,
		taskTreesByPlanYear: { 2025: task2025 },
	});
	assert.equal(exact.default.available, true);
	assert.equal(exact.default.check.status, "ok");

	// 1 EUR rounding drift on printed income/expenses is accepted (within floor((N+1)/2)).
	const roundedFy = {
		...fy2025,
		accounts: {
			...summary2025,
			totals: {
				...summary2025.totals,
				income: summary2025.totals.income + 1,
				expenses: summary2025.totals.expenses - 1,
			},
		},
	};
	const rounded = buildSyntheticFlow({
		fiscalYear: 2025,
		fyEntry: roundedFy,
		accountsPayload: accounts2025,
		taskTreesByPlanYear: { 2025: task2025 },
	});
	assert.equal(rounded.default.available, true);
	assert.equal(rounded.default.check.status, "ok");

	// Real discrepancy (500 EUR) is refused as mismatch.
	const badFy = {
		...fy2025,
		accounts: {
			...summary2025,
			totals: {
				...summary2025.totals,
				expenses: summary2025.totals.expenses + 500,
			},
		},
	};
	const bad = buildSyntheticFlow({
		fiscalYear: 2025,
		fyEntry: badFy,
		accountsPayload: accounts2025,
		taskTreesByPlanYear: { 2025: task2025 },
	});
	assert.equal(bad.default.available, false);
	assert.equal(bad.default.check.status, "mismatch");
});

test("Requirement 5 (review_1 L4): previous-year exact match renders checksPrevYearMatches verbatim", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-accounts-match-"));

	try {
		runAstroBuild(taxesApiRoot, distDir);
		for (const [locale, route] of [
			["de", "/daten/"],
			["en", "/en/data/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const checksTable = html.match(/<table\b[^>]*data-accounts-checks-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			const checkRow2025 = checksTable.match(/<tr\b[^>]*data-check-year="2025"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const cells2025 = [...checkRow2025.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map((m) => stripTags(m[1]));
			assert.equal(cells2025.length, 5, `${locale} fixture-taxes checks row 2025 must have 5 <td> cells`);
			assert.equal(
				cells2025[4],
				fill(copy[locale].pages.data.checksPrevYearMatches, { priorYear: 2024 }),
				`${locale} fixture-taxes checks row 2025 must render checksPrevYearMatches verbatim`,
			);
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});
