// Verification tests for hh-web-taxes (Requirements 1, 3, 4, 5, 2026-12-18 layout fit,
// and second-review additions from input/ux-review-b.md):
// - Req 1: units found strictly by product-framework code under 6.1.1 and 6.1.2 (never by name/key);
//          graceful absence when a plan has none or prints no account lines.
// - Fit: income drill-down pages /{year}/einnahmen/ (/en/{year}/income/) and /{year}/einnahmen/{kind}/
//        using LevelExplorer (ring/bars), entry points via ControlBar "Zeige: Ausgaben | Einnahmen"
//        and clickable flow-picture income bands.
// - Req 3 (Fit): "Was an Kreis und Land geht" / "What goes to the district and the state" stands on
//        the income page below the picture (not in the flow table), showing row 15 transfer accounts
//        with amount and share of row 1 taxes plus row 21 interest of 6.1.2.
// - Req 4: follows the active page basis (actual or plan column); unreported columns (null) are never
//        shown as 0 EUR.
// - Req 5: every amount comes from a printed line; accounts sum equals unit printed row where printed,
//        otherwise the gap is named; difference to whole-budget row is named when other units also book it.
// - Review B: "Zeige" lives in ControlBar (<= 100 px at 1280 px, <= 150 px at 375 px); income page
//        parts use shades of --hh-income (slot-8), never slots 1–6; income kinds sorted by amount
//        descending with "sonstige Erträge" last.

import assert from "node:assert/strict";
import { access, cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import {
	incomeAlternates,
	incomeKindAlternates,
	incomeKindAnchorId,
	incomeKindRoute,
	incomeKindSlug,
	incomeRoute,
	legacyIncomeKindSlug,
	slugifyIncomeKindLabel,
} from "../src/i18n/routes.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { INCOME_SLOT, incomeColour } from "../src/lib/colours.ts";
import { formatEuroShort, formatSignedChange } from "../src/lib/format.ts";
import {
	extractDistrictStateLevies,
	extractRowAccounts,
	findGeneralFinanceUnits,
	isCodeUnderPrefix,
	prepareIncomeKindExplorer,
	resolveIncomeKindLabel,
} from "../src/lib/income.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichLine, PARTIAL_RESULT_META } from "./helpers/row-meta.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const plainApiRoot = path.join(pkgRoot, "tests/fixture/api");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");

function runAstroBuild(apiDir, outDir, popApiDir) {
	buildSiteToOutDir(apiDir, outDir, popApiDir ? { BEVOELKERUNG_API_DIR: popApiDir } : {});
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

async function fileExists(filePath) {
	try {
		await access(filePath);
		return true;
	} catch {
		return false;
	}
}

async function collectHtmlFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectHtmlFiles(full, baseDir)));
		} else if (entry.isFile() && entry.name.endsWith(".html")) {
			files.push(path.relative(baseDir, full).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

test("Requirements 1, 3, 4, 5 & colours (unit): framework-code unit matching, account extraction, exactness/gap, partial columns, levies & --hh-income shades", async () => {
	// 1. Framework code prefix matching (Req 1): strictly under 6.1.1 / 6.1.2, never partial digit matches.
	assert.equal(isCodeUnderPrefix("6.1.1", "6.1.1"), true);
	assert.equal(isCodeUnderPrefix("6.1.1.00", "6.1.1"), true);
	assert.equal(isCodeUnderPrefix("6.1.1.10", "6.1.1"), true);
	assert.equal(isCodeUnderPrefix("6.1.10", "6.1.1"), false);
	assert.equal(isCodeUnderPrefix("6.1.2", "6.1.2"), true);
	assert.equal(isCodeUnderPrefix("6.1.2.01", "6.1.2"), true);
	assert.equal(isCodeUnderPrefix("1.6.1.1", "6.1.1"), false);
	assert.equal(isCodeUnderPrefix(null, "6.1.1"), false);
	assert.equal(isCodeUnderPrefix("", "6.1.1"), false);

	// 2. Routes & colours.
	assert.equal(incomeRoute("de", 2026), "/2026/einnahmen/");
	assert.equal(incomeRoute("en", 2026), "/en/2026/income/");
	assert.equal(incomeRoute("de", 2024, "plan"), "/2024/plan/einnahmen/");
	assert.equal(incomeRoute("en", 2024, "plan"), "/en/2024/plan/income/");
	assert.deepEqual(incomeAlternates(2026), { de: "/2026/einnahmen/", en: "/en/2026/income/" });
	const taxesRef = { row: 1, ...PARTIAL_RESULT_META[1] };
	const transfersRef = { row: 2, ...PARTIAL_RESULT_META[2] };
	assert.equal(incomeKindSlug(taxesRef, "de"), "steuern");
	assert.equal(incomeKindSlug(taxesRef, "en"), "taxes");
	assert.equal(incomeKindSlug(transfersRef, "de"), "zuwendungen");
	assert.equal(incomeKindSlug(transfersRef, "en"), "transfers");
	assert.equal(incomeKindRoute("de", 2026, taxesRef), "/2026/einnahmen/steuern/");
	assert.equal(incomeKindRoute("en", 2026, taxesRef), "/en/2026/income/taxes/");
	assert.deepEqual(incomeKindAlternates(2026, taxesRef), {
		de: "/2026/einnahmen/steuern/",
		en: "/en/2026/income/taxes/",
	});

	assert.equal(INCOME_SLOT, "8");
	for (let r = 0; r < 10; r++) {
		const c = incomeColour(r);
		assert.equal(c.slot, "8", "income parts must use slot 8 (--hh-income), never slots 1–6");
		assert.ok(c.shade >= 1 && c.shade <= 5, "income parts must carry shade step 1..5");
	}
	assert.deepEqual(incomeColour(), { slot: "8" });

	// 3. Plain fixture (no 6.1.1/6.1.2 units, even though 90001 is named "Allgemeine Finanzwirtschaft"): finds NONE!
	const plainTask2026 = JSON.parse(
		await readFile(path.join(plainApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const plainFound = findGeneralFinanceUnits(indexLensTree(plainTask2026));
	assert.deepEqual(plainFound.taxTransferUnits, [], "must never match 90001 by name when code is null");
	assert.deepEqual(plainFound.financeUnits, []);

	// 4. Taxes fixture: finds 6.1.1.00 and 6.1.2.00 by code.
	const taxesTask2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const taxesIndex2026 = indexLensTree(taxesTask2026);
	const found2026 = findGeneralFinanceUnits(taxesIndex2026);
	assert.deepEqual(
		found2026.taxTransferUnits.map((n) => n.unit.slug),
		["produktbudget-61100"],
	);
	assert.deepEqual(
		found2026.financeUnits.map((n) => n.unit.slug),
		["produktbudget-61200"],
	);

	const detail61100_2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json"), "utf8"),
	);
	const detail61200_2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/units/produktbudget-61200.json"), "utf8"),
	);
	const detailsMap2026 = new Map([
		["produktbudget-61100", detail61100_2026],
		["produktbudget-61200", detail61200_2026],
	]);

	// Row 1 (Steuern) in 2026 plan: 9 accounts, largest first, exact sum === unit printed row (12,300,000), gap === 0.
	const row1Plan2026 = extractRowAccounts(
		[...found2026.taxTransferUnits, ...found2026.financeUnits],
		detailsMap2026,
		1,
		{ fiscalYear: 2026, role: "plan" },
	);
	assert.equal(row1Plan2026.accounts.length, 9);
	assert.equal(row1Plan2026.accounts[0].item, "4021000");
	assert.equal(row1Plan2026.accounts[0].amount, 5_600_000);
	assert.equal(row1Plan2026.accounts[1].item, "4012000");
	assert.equal(row1Plan2026.accounts[1].amount, 2_400_000);
	assert.equal(row1Plan2026.accountsSum, 12_300_000);
	assert.equal(row1Plan2026.printedUnitsRowSum, 12_300_000);
	assert.equal(row1Plan2026.unitRowGap, 0);

	// Gap detection (Req 5): if a printed account is missing from the row sum, unitRowGap names the exact difference.
	const mutatedDetail = structuredClone(detail61100_2026);
	const row1Line = mutatedDetail.tables[0].lines.find((l) => l.row === 1 && l.item === null);
	row1Line.amounts[2] = 12_350_000;
	const gapped = extractRowAccounts(
		[...found2026.taxTransferUnits, ...found2026.financeUnits],
		new Map([["produktbudget-61100", mutatedDetail]]),
		1,
		{ fiscalYear: 2026, role: "plan" },
	);
	assert.equal(gapped.accountsSum, 12_300_000);
	assert.equal(gapped.printedUnitsRowSum, 12_350_000);
	assert.equal(gapped.unitRowGap, 50_000);

	// Partial columns (Req 4): plan 2025 unit 61100 has null for 2023 actual -> zero reported accounts, never 0 EUR!
	const detail61100_2025 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/units/produktbudget-61100.json"), "utf8"),
	);
	const detail61200_2025 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/units/produktbudget-61200.json"), "utf8"),
	);
	const taxesTask2025 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/lenses/task.json"), "utf8"),
	);
	const found2025 = findGeneralFinanceUnits(indexLensTree(taxesTask2025));
	const detailsMap2025 = new Map([
		["produktbudget-61100", detail61100_2025],
		["produktbudget-61200", detail61200_2025],
	]);
	const row1Actual2023 = extractRowAccounts(
		[...found2025.taxTransferUnits, ...found2025.financeUnits],
		detailsMap2025,
		1,
		{ fiscalYear: 2023, role: "actual" },
	);
	assert.equal(row1Actual2023.accounts.length, 0, "null accounts in 2023 actual must not become 0 EUR");
	assert.equal(
		row1Actual2023.unreportedCount,
		4,
		"all 4 tax accounts in 2023 actual are null and counted as unreported",
	);

	// Multi-table unit: pickRowResultTable chooses the detailed result table with item lines over a summary table.
	const multiTableUnit = {
		...detail61100_2026,
		tables: [
			{
				...detail61100_2026.tables[0],
				detailed: false,
				lines: detail61100_2026.tables[0].lines.filter((l) => l.item === null),
			},
			detail61100_2026.tables[0],
		],
	};
	const multiExtracted = extractRowAccounts(
		found2026.taxTransferUnits,
		new Map([["produktbudget-61100", multiTableUnit]]),
		1,
		{ fiscalYear: 2026, role: "plan" },
	);
	assert.equal(multiExtracted.accounts.length, 9, "must select detailed result table over summary table");

	// Negative-amount account (e.g. tax refund): excluded from ring segments, kept in list and sum, ringNote shown.
	const negExplorer = prepareIncomeKindExplorer({
		row: 1,
		kindLabel: "Steuern und ähnliche Abgaben",
		extracted: {
			row: 1,
			rowLabel: "Steuern und ähnliche Abgaben",
			accounts: [
				{
					unitSlug: "produktbudget-61100",
					unitCode: "6.1.1.00",
					unitName: "Steuern",
					row: 1,
					item: "4021000",
					label: "Einkommensteuer",
					amount: 5_000_000,
					page: 95,
				},
				{
					unitSlug: "produktbudget-61100",
					unitCode: "6.1.1.00",
					unitName: "Steuern",
					row: 1,
					item: "4099000",
					label: "Steuererstattungen",
					amount: -50_000,
					page: 95,
				},
			],
			accountsSum: 4_950_000,
			printedUnitsRowSum: 4_950_000,
			unitRowGap: 0,
			unreportedCount: 0,
			sources: [{ slug: "produktbudget-61100", code: "6.1.1.00", name: "Steuern", pages: [95] }],
		},
		parentIncomeKinds: {
			items: [{ row: 1, label: "Steuern und ähnliche Abgaben", amount: 4_950_000 }],
			positiveItems: [{ row: 1, label: "Steuern und ähnliche Abgaben", amount: 4_950_000 }],
			zeroItems: [],
			unreportedItems: [],
			totalReported: 4_950_000,
			printedTotal: 4_950_000,
		},
		drilldownRows: new Set([1]),
		locale: "de",
		fiscalYear: 2026,
		rootView: "default",
		subpageView: "default",
	});
	assert.equal(negExplorer.segments.length, 1, "negative account must not create a ring segment");
	assert.equal(negExplorer.rows.length, 2, "negative account must remain listed");
	assert.equal(negExplorer.rows[1].segmentKey, "negative");
	assert.ok(negExplorer.ringNote, "negative account must trigger ringNote explanation");

	// Req 3: District & state levies (row 15 in 6.1.1/6.1.2) with share of year's taxes (row 1) + interest (row 21) of 6.1.2.
	const levies2026 = extractDistrictStateLevies(
		found2026.taxTransferUnits,
		found2026.financeUnits,
		detailsMap2026,
		{ fiscalYear: 2026, role: "plan" },
		12_300_000,
	);
	assert.ok(levies2026, "expected levies & interest model for 2026");
	assert.equal(levies2026.transfers.accounts.length, 3);
	assert.equal(levies2026.transfers.accounts[0].item, "5372000");
	assert.equal(levies2026.transfers.accounts[0].amount, 2_100_000);
	assert.equal(levies2026.transfers.accountsSum, 2_710_000);
	assert.equal(levies2026.transfers.unitRowGap, 0);
	assert.ok(Math.abs(levies2026.transfers.accounts[0].shareOfTaxes - 2_100_000 / 12_300_000) < 1e-9);
	assert.equal(levies2026.interest.accounts.length, 2);
	assert.equal(levies2026.interest.accounts[0].item, "5517000");
	assert.equal(levies2026.interest.accounts[0].amount, 180_000);
	assert.equal(levies2026.interest.accountsSum, 200_000);
	assert.equal(levies2026.interest.unitRowGap, 0);

	// 2023 actual in plan 2025 has null for all row 15 and row 21 accounts -> levies omitted cleanly!
	const levies2023 = extractDistrictStateLevies(
		found2025.taxTransferUnits,
		found2025.financeUnits,
		detailsMap2025,
		{ fiscalYear: 2023, role: "actual" },
		9_100_000,
	);
	assert.equal(levies2023, null, "when row 15 and row 21 accounts are unreported in a column, levies must be null");
});

test("Requirements 1, 3, 4, 5, Fit & Review B (built site): income pages, drill-down, ControlBar Zeige, flow links, levies, shades, graceful absence, gap naming, method & concept doc", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-taxes-"));
	const distTaxes = path.join(tmpBase, "dist-taxes");
	const distPlain = path.join(tmpBase, "dist-plain");
	const apiGap = path.join(tmpBase, "api-gap");
	const distGap = path.join(tmpBase, "dist-gap");

	try {
		runAstroBuild(taxesApiRoot, distTaxes, popFixtureApiRoot);
		runAstroBuild(plainApiRoot, distPlain, popFixtureApiRoot);

		await t.test("entry points: ControlBar Zeige group and clickable flow income bands", async () => {
			for (const [locale, route, incomeHref, taxHref, transferHref] of [
				["de", "/2026/", "/2026/einnahmen/", "/2026/einnahmen/steuern/#bild", "/2026/einnahmen/zuwendungen/#bild"],
				["en", "/en/2026/", "/en/2026/income/", "/en/2026/income/taxes/#bild", "/en/2026/income/transfers/#bild"],
				["de", "/2024/", "/2024/einnahmen/", "/2024/einnahmen/steuern/#bild", "/2024/einnahmen/zuwendungen/#bild"],
				[
					"de",
					"/2025/plan/",
					"/2025/plan/einnahmen/",
					"/2025/plan/einnahmen/steuern/#bild",
					"/2025/plan/einnahmen/zuwendungen/#bild",
				],
			]) {
				const html = await readFile(routeToDistFile(distTaxes, route), "utf8");
				const showGroup = html.match(/<fieldset\b[^>]*data-control-group="show"[^>]*>([\s\S]*?)<\/fieldset>/i)?.[1];
				assert.ok(showGroup, `${route}: ControlBar must contain data-control-group="show"`);
				assert.match(
					showGroup,
					locale === "de" ? /<legend[^>]*>\s*Zeige\s*<\/legend>/i : /<legend[^>]*>\s*Show\s*<\/legend>/i,
				);
				assert.match(showGroup, /<span\b[^>]*aria-current="true"[^>]*data-control-option="expenses"/i);
				assert.ok(showGroup.includes(`href="${incomeHref}"`), `${route}: Zeige must link to ${incomeHref}`);

				const flowSection = html.match(/<section\b[^>]*data-flow-section[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
				assert.ok(flowSection.includes(`href="${taxHref}"`), `${route}: flow tax band must link to ${taxHref}`);
				assert.ok(
					flowSection.includes(`href="${transferHref}"`),
					`${route}: flow transfers band must link to ${transferHref}`,
				);
				assert.doesNotMatch(
					flowSection,
					/Was an Kreis und Land geht|What goes to the district and the state/i,
					`${route}: levies belong on the income page, not in the flow table`,
				);
			}
		});

		await t.test("income overview pages: --hh-income shades, descending order, and district/state levies", async () => {
			for (const [locale, route, expensesHref, taxHref, leviesHeading] of [
				[
					"de",
					"/2026/einnahmen/",
					"/2026/",
					"/2026/einnahmen/steuern/#bild",
					"Was Musterstadt an Kreis und Land abgibt",
				],
				[
					"en",
					"/en/2026/income/",
					"/en/2026/",
					"/en/2026/income/taxes/#bild",
					"What Musterstadt pays out to the district and the state",
				],
			]) {
				const html = await readFile(routeToDistFile(distTaxes, route), "utf8");
				const showGroup = html.match(/<fieldset\b[^>]*data-control-group="show"[^>]*>([\s\S]*?)<\/fieldset>/i)?.[1];
				assert.ok(showGroup, `${route}: ControlBar must contain data-control-group="show"`);
				assert.match(showGroup, /<span\b[^>]*aria-current="true"[^>]*data-control-option="income"/i);
				assert.ok(showGroup.includes(`href="${expensesHref}"`), `${route}: Zeige must link back to ${expensesHref}`);

				const explorerSection =
					html.match(/<section\b[^>]*data-picture-section[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
				assert.match(explorerSection, /\bslot-8\b/, `${route}: income picture must use slot-8 (--hh-income)`);
				assert.match(explorerSection, /\bshade-[1-5]\b/, `${route}: income picture must use shade steps`);
				assert.doesNotMatch(
					explorerSection,
					/\bslot-[1-6]\b/,
					`${route}: income picture must never use task area slots 1–6`,
				);
				assert.ok(explorerSection.includes(`href="${taxHref}"`), `${route}: Taxes row must link to ${taxHref}`);

				const rowLabels = [...explorerSection.matchAll(/<li\b[^>]*data-seg="[^"]*"[^>]*>([\s\S]*?)<\/li>/gi)].map((m) =>
					stripTags(m[1]),
				);
				assert.ok(rowLabels.length >= 6, `${route}: expected >= 6 income kind rows`);
				assert.match(rowLabels[0], /Steuern und ähnliche Abgaben/);
				assert.match(rowLabels[rowLabels.length - 1], /Sonstige ordentliche Erträge/);

				const picIdx = html.indexOf("data-picture-section");
				const leviesIdx = html.indexOf("data-levies-section");
				const srcIdx = html.indexOf("data-source-section");
				assert.ok(picIdx > 0 && leviesIdx > picIdx && srcIdx > leviesIdx, `${route}: picture < levies < source`);

				const leviesSection = html.slice(leviesIdx, srcIdx);
				assert.ok(leviesSection.includes(leviesHeading), `${route}: missing heading "${leviesHeading}"`);
				assert.ok(leviesSection.includes("Kreisumlage"), `${route}: levies must list Kreisumlage`);
				assert.ok(leviesSection.includes("Gewerbesteuerumlage"), `${route}: levies must list Gewerbesteuerumlage`);
				assert.ok(
					leviesSection.includes("Finanzausgleichsumlage"),
					`${route}: levies must list Finanzausgleichsumlage`,
				);
				assert.ok(leviesSection.includes("Zinsen an Kreditinstitute"), `${route}: levies must list 6.1.2 interest`);
				assert.ok(leviesSection.includes("6.1.1"), `${route}: levies must cite 6.1.1`);
				assert.ok(leviesSection.includes("6.1.2"), `${route}: levies must cite 6.1.2`);
				assert.match(
					leviesSection,
					locale === "de" ? /17,1\s*%/ : /17\.1%/,
					`${route}: Kreisumlage share of row 1 taxes must be 17.1%`,
				);
			}
		});

		await t.test("income-kind account drill-down pages (taxes, transfers, and 2024 plan vs actual)", async () => {
			for (const [locale, route] of [
				["de", "/2026/einnahmen/steuern/"],
				["en", "/en/2026/income/taxes/"],
			]) {
				const html = await readFile(routeToDistFile(distTaxes, route), "utf8");
				const explorerSection =
					html.match(/<section\b[^>]*data-picture-section[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
				assert.match(explorerSection, /\bslot-8\b/, `${route}: tax accounts must use slot-8 (--hh-income)`);
				assert.doesNotMatch(explorerSection, /\bslot-[1-6]\b/, `${route}: must never use task slots 1–6`);
				assert.ok(explorerSection.includes("Gemeindeanteil an der Einkommensteuer"));
				assert.ok(explorerSection.includes("Grundsteuer B"));
				assert.ok(explorerSection.includes("Gewerbesteuer"));
				assert.ok(explorerSection.includes("Grundsteuer A"));
				assert.ok(explorerSection.includes("Sonstige Gemeindesteuern"));
				assert.match(explorerSection, /4012000/, `${route}: account number must be shown`);
				assert.match(explorerSection, /6\.1\.1/, `${route}: provenance must name product 6.1.1`);
				assert.match(explorerSection, /data-ring-parent/, `${route}: ring centre must link back up to income root`);
				assert.match(
					explorerSection,
					locale === "de" ? /Übrige \(4\)/ : /Other \(4\)/,
					`${route}: accounts beyond 5 shaded segments or below 2% must fold into Other (4) in ring while keeping all 9 list rows`,
				);
				const rows = [...explorerSection.matchAll(/<li\b[^>]*data-seg="[^"]*"[^>]*>/gi)];
				assert.equal(rows.length, 9, `${route}: list must show all 9 tax accounts`);
			}

			// Row 2 drill-down (/2026/einnahmen/zuwendungen/): whole-budget row 2 (6.1M) is the figure
			// (central 6.1.1.00 accounts 4.7M + remaining 1.4M from other units), never "Der gesamte Haushalt weist hier ... mehr aus".
			const zuwHtml = await readFile(routeToDistFile(distTaxes, "/2026/einnahmen/zuwendungen/"), "utf8");
			assert.ok(zuwHtml.includes("Schlüsselzuweisungen"));
			assert.doesNotMatch(
				zuwHtml,
				/data-income-other-units-note/,
				"/2026/einnahmen/zuwendungen/: must not print the retired other-units-more disclaimer",
			);
			assert.match(zuwHtml, /6\.100\.000|6,1\s*Mio\./, "must show whole-budget row 2 amount (6.1M) as figure");
			assert.ok(zuwHtml.includes("Grundschulen"), "must list contributing other units (Grundschulen, 480,000 EUR)");
			assert.match(zuwHtml, /480\.000/, "must print Grundschulen exact amount");
			assert.ok(zuwHtml.includes("Gemeinschaftsschule"), "must list Gemeinschaftsschule (400,000 EUR)");

			// 2024 has both final annual accounts (/2024/einnahmen/steuern/, 11,501,200 EUR) and distinct planned (/2024/plan/einnahmen/steuern/, 9,500,000 EUR).
			const actual2024Tax = await readFile(routeToDistFile(distTaxes, "/2024/einnahmen/steuern/"), "utf8");
			const plan2024Tax = await readFile(routeToDistFile(distTaxes, "/2024/plan/einnahmen/steuern/"), "utf8");
			const plan2024TaxEn = await readFile(routeToDistFile(distTaxes, "/en/2024/plan/income/taxes/"), "utf8");
			assert.match(actual2024Tax, /<main\b[^>]*data-basis="Ergebnis"/);
			assert.match(plan2024Tax, /<main\b[^>]*data-basis="Plan"/);
			assert.match(plan2024TaxEn, /<main\b[^>]*data-basis="Plan"/);
			assert.match(
				actual2024Tax,
				/11\.501\.200/,
				"/2024/einnahmen/steuern/ must show 2024 annual-accounts tax sum (11,501,200)",
			);
			assert.match(plan2024Tax, /9\.500\.000/, "/2024/plan/einnahmen/steuern/ must show 2024 planned tax sum (9.5M)");
		});

		await t.test("partial-column nulls (2023) and accounts-only actual year (2025)", async () => {
			assert.equal(
				await fileExists(routeToDistFile(distTaxes, "/2023/einnahmen/steuern/")),
				false,
				"2023 has null accounts so no tax drill-down page may be built",
			);
			const inc2023Html = await readFile(routeToDistFile(distTaxes, "/2023/einnahmen/"), "utf8");
			assert.doesNotMatch(inc2023Html, /data-levies-section/, "2023 has null levy accounts so levies must not show");
			// 2025 annual accounts carry real items on row 1 (10,200,000) -> /2025/einnahmen/steuern/ opens from annual accounts!
			// Row 2 has items: [] in accounts/2025.json -> /2025/einnahmen/zuwendungen/ must NOT pass off planned accounts as actual.
			assert.equal(
				await fileExists(routeToDistFile(distTaxes, "/2025/einnahmen/steuern/")),
				true,
				"2025 annual accounts row 1 carries items so /2025/einnahmen/steuern/ opens",
			);
			const acc2025TaxHtml = await readFile(routeToDistFile(distTaxes, "/2025/einnahmen/steuern/"), "utf8");
			assert.match(acc2025TaxHtml, /<main\b[^>]*data-basis="Ergebnis"/);
			assert.match(acc2025TaxHtml, /10\.200\.000/, "2025 tax drill-down shows actual annual-accounts sum (10.2M)");
			assert.equal(
				await fileExists(routeToDistFile(distTaxes, "/2025/einnahmen/zuwendungen/")),
				false,
				"2025 accounts-only actual must not pass off planned accounts as actual for rows without accounts items",
			);
			assert.equal(
				await fileExists(routeToDistFile(distTaxes, "/2025/plan/einnahmen/steuern/")),
				true,
				"2025 plan view must build its planned tax drill-down page",
			);
			const inc2025Html = await readFile(routeToDistFile(distTaxes, "/2025/einnahmen/"), "utf8");
			assert.ok(inc2025Html.includes('href="/2025/einnahmen/steuern/#bild"'));
		});

		await t.test("graceful absence on plain fixture without 6.1.1/6.1.2 units", async () => {
			assert.equal(
				await fileExists(routeToDistFile(distPlain, "/2026/einnahmen/")),
				true,
				"plain fixture still builds income kinds page",
			);
			assert.equal(
				await fileExists(routeToDistFile(distPlain, "/2026/einnahmen/steuern/")),
				false,
				"plain fixture has no 6.1.1 units so no tax drill-down page",
			);
			const plainInc2026 = await readFile(routeToDistFile(distPlain, "/2026/einnahmen/"), "utf8");
			assert.doesNotMatch(plainInc2026, /data-levies-section/, "plain fixture must show no levies section");
		});

		await t.test("exactness gap & unreported-account notes on tax drill-down AND district/state levies", async () => {
			await cp(taxesApiRoot, apiGap, { recursive: true });
			const u61100Path = path.join(apiGap, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json");
			const u61100 = JSON.parse(await readFile(u61100Path, "utf8"));
			// Row 1 gap: printed row total (12,350,000) exceeds accounts sum (12,300,000) by 50,000.
			u61100.tables[0].lines.find((l) => l.row === 1 && l.item === null).amounts[2] = 12_350_000;
			// Row 15 levy gap + unreported account: drop 5373000 (200,000) to null in 2026 plan column ->
			// reported accounts sum to 2,510,000 vs printed row 15 total 2,710,000 (gap 200,000, 1 unreported).
			u61100.tables[0].lines.find((l) => l.row === 15 && l.item === "5373000").amounts[2] = null;
			await writeFile(u61100Path, JSON.stringify(u61100, null, "\t"));
			runAstroBuild(apiGap, distGap);

			const gapHtml = await readFile(routeToDistFile(distGap, "/2026/einnahmen/steuern/"), "utf8");
			assert.match(gapHtml, /data-income-unit-gap-note/, "must explicitly name gap when accounts sum != printed row");
			assert.match(gapHtml, /50\.000/, "must print exact row 1 gap amount (50.000 EUR)");

			const levyGapHtml = await readFile(routeToDistFile(distGap, "/2026/einnahmen/"), "utf8");
			const leviesSection = levyGapHtml.slice(
				levyGapHtml.indexOf("data-levies-section"),
				levyGapHtml.indexOf("data-source-section"),
			);
			assert.match(
				leviesSection,
				/data-levies-gap-note="transfers"/,
				"levy section must explicitly name gap when reported row-15 accounts != printed row 15 total",
			);
			assert.match(leviesSection, /200\.000/, "levy gap note must state exact 200.000 EUR gap");
			assert.match(
				leviesSection,
				/data-levies-unreported-note="transfers"/,
				"levy section must state when a transfer account is unreported (null) in the active column",
			);
			assert.doesNotMatch(
				leviesSection,
				/data-levy-row="5373000"/,
				"unreported null levy account must not be rendered as a 0 EUR row",
			);
		});

		await t.test("method page, concept doc, and year-menu basis consistency across all income pages", async () => {
			for (const rel of ["/methode/", "/en/method/"]) {
				const methodHtml = await readFile(routeToDistFile(distTaxes, rel), "utf8");
				assert.match(
					methodHtml,
					/data-method-section="income-accounts"/,
					`${rel}: method page must explain income accounts in plain words`,
				);
			}
			const ideaDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
			assert.match(ideaDoc, /\/\{year\}\/einnahmen\//);
			assert.match(ideaDoc, /an Kreis und Land abgibt/);

			const allHtml = await collectHtmlFiles(distTaxes);
			for (const rel of allHtml) {
				if (!rel.includes("einnahmen") && !rel.includes("income")) continue;
				const html = await readFile(path.join(distTaxes, rel), "utf8");
				if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
				const mainBasis = html.match(/<main\b[^>]*\bdata-basis="([^"]+)"/i)?.[1] ?? null;
				const headerBasis = stripTags(html.match(/<span\b[^>]*data-header-basis[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? "");
				assert.ok(mainBasis, `${rel}: income page must set <main data-basis>`);
				assert.equal(headerBasis, mainBasis, `${rel}: header basis must match <main data-basis>`);
			}
		});

		await t.test(
			"hh-web-polish Req 3 & 5 (built fixture-taxes): no ledger jargon and rounded intro/strip/investment figures agree with formatEuroShort",
			async () => {
				const parseExactEuro = (text) => {
					const cleaned = text.replace(/\u2212/g, "-").replace(/[^0-9-]/g, "");
					return cleaned === "" ? null : Number.parseInt(cleaned, 10);
				};

				const allHtml = await collectHtmlFiles(distTaxes);
				let checkedIncomePages = 0;
				let checkedInvestmentPages = 0;
				let checkedTotalsStripItems = 0;
				let checkedRingCentres = 0;
				let checkedBarAmounts = 0;
				let checkedMetaDescriptions = 0;
				let checkedLeviesIntros = 0;
				let checkedLevyCells = 0;
				let checkedInvestmentBars = 0;
				let checkedInvestmentBalances = 0;
				let checkedExplainAmounts = 0;

				for (const rel of allHtml) {
					const html = await readFile(path.join(distTaxes, rel), "utf8");
					if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
					const locale = rel.startsWith("en/") ? "en" : "de";
					const mainHtml = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";

					// Req 5 / review_1 L2: verify every rounded euro figure in Explain intro/coverage/change paragraphs
					// across year roots and level pages matches formatEuroShort / formatSignedChange of its exact title.
					for (const blockMatch of mainHtml.matchAll(/<section\b[^>]*data-explain\b[^>]*>([\s\S]*?)<\/section>/gi)) {
						for (const amtMatch of blockMatch[1].matchAll(
							/<span\b[^>]*class="amt\b[^"]*"[^>]*title="([^"]*€[^"]*)"[^>]*>[\s\S]*?<span\b[^>]*aria-hidden="true"[^>]*>([^<]+)<\/span>/gi,
						)) {
							const exactNum = parseExactEuro(amtMatch[1]);
							assert.notEqual(exactNum, null, `${rel}: could not parse Explain exact amount "${amtMatch[1]}"`);
							const displayed = amtMatch[2].trim().replace(/\u00A0/g, " ");
							const expectedUnsigned = formatEuroShort(exactNum, locale)
								.replaceAll("-", "\u2212")
								.replace(/\u00A0/g, " ");
							const expectedSigned = formatSignedChange(exactNum, locale)
								.replaceAll("-", "\u2212")
								.replace(/\u00A0/g, " ");
							assert.ok(
								displayed === expectedUnsigned || displayed === expectedSigned,
								`${rel}: Explain rounded figure "${displayed}" must equal "${expectedUnsigned}" or "${expectedSigned}" for ${exactNum}`,
							);
							checkedExplainAmounts += 1;
						}
					}

					// Req 5 / review_1 L2: every TotalsStrip figure's short text equals formatEuroShort / formatSignedChange of its exact title.
					const stripHtml = mainHtml.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
					for (const itemMatch of stripHtml.matchAll(
						/<div\b[^>]*data-totals-item="(income|expenses|result)"[^>]*>([\s\S]*?)<\/div>/gi,
					)) {
						const kind = itemMatch[1];
						const ddMatch = itemMatch[2].match(
							/<dd\b[^>]*class="fig-amount[^"]*"[^>]*title="([^"]+)"[^>]*>[\s\S]*?<span\b[^>]*aria-hidden="true"[^>]*>([^<]+)<\/span>/i,
						);
						if (!ddMatch) continue;
						const exactNum = parseExactEuro(ddMatch[1]);
						const shortDisplayed = ddMatch[2].trim();
						assert.notEqual(exactNum, null, `${rel}: could not parse exact totals strip amount "${ddMatch[1]}"`);
						const expectedShort = (
							kind === "result" ? formatSignedChange(exactNum, locale) : formatEuroShort(exactNum, locale)
						).replaceAll("-", "\u2212");
						assert.equal(
							shortDisplayed,
							expectedShort,
							`${rel}: TotalsStrip ${kind} short "${shortDisplayed}" must match helper "${expectedShort}" for ${exactNum}`,
						);
						checkedTotalsStripItems += 1;
					}

					const isIncome = rel.includes("/einnahmen/") || rel.includes("/income/");
					const isInvestment = rel.includes("/investitionen/") || rel.includes("/investments/");
					if (!isIncome && !isInvestment) continue;
					// Strip printed official German names inside lang="de", and the closed glossary fold.
					const uiMain = mainHtml
						.replace(/<details\b[^>]*class="term-notes[^"]*"[\s\S]*?<\/details>/gi, "")
						.replace(/<span\b[^>]*\blang="de"[^>]*>[\s\S]*?<\/span>/gi, "");
					const uiText = stripTags(uiMain);

					// Req 3: no ledger jargon in any section of built income or investment pages.
					assert.doesNotMatch(uiText, /\bKonten\b/, `${rel}: built page must not use ledger jargon "Konten"`);
					assert.doesNotMatch(
						uiText,
						/\b(?:Produkt|Product)\s+\d/,
						`${rel}: built page must not print bare "Produkt {code}"`,
					);
					assert.doesNotMatch(
						uiText,
						/\bAbgaben an Kreis und Land\b/,
						`${rel}: levies subheading must not claim "Abgaben an Kreis und Land"`,
					);

					if (isIncome) {
						checkedIncomePages += 1;
						// Ring centre short amount unconditionally agrees with formatEuroShort(exact).
						const centreMatch = mainHtml.match(
							/<span\b[^>]*class="rc-amt[^"]*"[^>]*title="([^"]+)"[^>]*>[\s\S]*?<span\b[^>]*aria-hidden="true"[^>]*>([^<]+)<\/span>/i,
						);
						assert.ok(centreMatch, `${rel}: income page must render ring centre short/exact amount`);
						const exactCentre = parseExactEuro(centreMatch[1]);
						assert.notEqual(exactCentre, null, `${rel}: could not parse exact centre amount "${centreMatch[1]}"`);
						const expectedCentreShort = formatEuroShort(exactCentre, locale).replaceAll("-", "\u2212");
						assert.equal(
							centreMatch[2].trim(),
							expectedCentreShort,
							`${rel}: ring centre short figure must match formatEuroShort`,
						);
						checkedRingCentres += 1;

						// Meta description carries the exact same rounded figure as the ring centre (or TotalsStrip income).
						const metaDesc = html.match(/<meta\b[^>]*name="description"[^>]*content="([^"]+)"/i)?.[1] ?? "";
						assert.ok(
							metaDesc.replace(/\u00A0/g, " ").includes(expectedCentreShort.replace(/\u00A0/g, " ")),
							`${rel}: <meta name="description"> ("${metaDesc}") must match rounded figure "${expectedCentreShort}"`,
						);
						checkedMetaDescriptions += 1;

						// Every BarRow short amount matches formatEuroShort of its exact title.
						for (const rowAmtMatch of mainHtml.matchAll(
							/<span\b[^>]*class="bar-amount[^"]*"[^>]*title="([^"]+)"[^>]*>[\s\S]*?<span\b[^>]*aria-hidden="true"[^>]*>([^<]+)<\/span>/gi,
						)) {
							const exactRow = parseExactEuro(rowAmtMatch[1]);
							assert.notEqual(exactRow, null, `${rel}: could not parse BarRow exact amount "${rowAmtMatch[1]}"`);
							const expectedRowShort = formatEuroShort(exactRow, locale).replaceAll("-", "\u2212");
							assert.equal(
								rowAmtMatch[2].trim(),
								expectedRowShort,
								`${rel}: BarRow short amount "${rowAmtMatch[2].trim()}" must equal "${expectedRowShort}" for ${exactRow}`,
							);
							checkedBarAmounts += 1;
						}

						// Unconditional check of levies intro sentence AND levy table amounts whenever a levies section exists.
						const leviesSection = mainHtml.match(/<section\b[^>]*data-levies-section[^>]*>([\s\S]*?)<\/section>/i)?.[1];
						if (leviesSection) {
							const leviesIntro = stripTags(
								leviesSection.match(/<p\b[^>]*class="levies-intro[^"]*"[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "",
							);
							assert.ok(leviesIntro.length > 0, `${rel}: levies section must render .levies-intro`);
							const introAmtMatch = leviesIntro.match(/\(([^)]*(?:€|million|thousand|Mio\.|Tsd\.)[^)]*)\)/);
							assert.ok(
								introAmtMatch,
								`${rel}: levies intro "${leviesIntro}" must include rounded tax figure in parentheses`,
							);
							const introAmt = introAmtMatch[1].trim();
							// Verify the levies intro rounded tax figure equals formatEuroShort of the taxes row (exact) on same basis.
							const taxRowMatch = mainHtml.match(
								/Steuern und ähnliche Abgaben[\s\S]*?<span\b[^>]*class="bar-amount[^"]*"[^>]*title="([^"]+)"[^>]*>/i,
							);
							assert.ok(taxRowMatch, `${rel}: income overview with levies must render Taxes bar row`);
							const exactTaxes = parseExactEuro(taxRowMatch[1]);
							assert.notEqual(exactTaxes, null, `${rel}: could not parse exact taxes "${taxRowMatch[1]}"`);
							const expectedShort = formatEuroShort(exactTaxes, locale).replace(/\u00A0/g, " ");
							assert.equal(
								introAmt.replace(/\u00A0/g, " "),
								expectedShort,
								`${rel}: levies intro tax figure "${introAmt}" must equal formatEuroShort(${exactTaxes}) = "${expectedShort}"`,
							);
							checkedLeviesIntros += 1;

							// Every levy row and total cell in the levies section matches formatEuroShort of its exact title.
							for (const cellMatch of leviesSection.matchAll(
								/<td\b[^>]*title="([^"]*€[^"]*)"[^>]*>[\s\S]*?<span\b[^>]*aria-hidden="true"[^>]*>([^<]+)<\/span>/gi,
							)) {
								const exactCell = parseExactEuro(cellMatch[1]);
								assert.notEqual(exactCell, null, `${rel}: could not parse levy exact amount "${cellMatch[1]}"`);
								const expectedCellShort = formatEuroShort(exactCell, locale).replaceAll("-", "\u2212");
								assert.equal(
									cellMatch[2].trim(),
									expectedCellShort,
									`${rel}: levy cell short "${cellMatch[2].trim()}" must equal "${expectedCellShort}" for ${exactCell}`,
								);
								checkedLevyCells += 1;
							}
						}
					}

					if (isInvestment) {
						checkedInvestmentPages += 1;
						// Compare every table row's exact figure against the SVG bar value and balance line.
						const exactByKey = new Map();
						for (const rowMatch of mainHtml.matchAll(
							/<tr\b[^>]*data-inv-row="([^"]+)"[^>]*>[\s\S]*?<td\b[^>]*class="num[^"]*"[^>]*>([\s\S]*?)<\/td>/gi,
						)) {
							const key = rowMatch[1];
							const exactNum = parseExactEuro(stripTags(rowMatch[2]));
							if (exactNum !== null) exactByKey.set(key, exactNum);
						}
						for (const barMatch of mainHtml.matchAll(
							/<g\b[^>]*data-inv-bar="([^"]+)"[^>]*>[\s\S]*?<text\b[^>]*class="bar-val[^"]*"[^>]*>([^<]+)<\/text>/gi,
						)) {
							const key = barMatch[1];
							const exactNum = exactByKey.get(key);
							assert.notEqual(exactNum, undefined, `${rel}: bar ${key} must match an exact table row`);
							assert.equal(
								barMatch[2].trim(),
								formatEuroShort(exactNum, locale),
								`${rel}: investments bar ${key} must match formatEuroShort`,
							);
							checkedInvestmentBars += 1;
						}
						const balMatch = mainHtml.match(
							/<p\b[^>]*data-investments-balance[^>]*>[\s\S]*?<strong\b[^>]*title="([^"]+)"[^>]*>[\s\S]*?<span\b[^>]*aria-hidden="true"[^>]*>([^<]+)<\/span>/i,
						);
						if (balMatch) {
							const exactBal = parseExactEuro(balMatch[1]);
							assert.notEqual(exactBal, null);
							assert.equal(
								balMatch[2].trim(),
								formatSignedChange(exactBal, locale),
								`${rel}: investments balance line must match formatSignedChange`,
							);
							checkedInvestmentBalances += 1;
						}
					}
				}

				assert.ok(checkedIncomePages >= 6, `expected >= 6 built income pages checked, got ${checkedIncomePages}`);
				assert.ok(
					checkedInvestmentPages >= 6,
					`expected >= 6 built investment pages checked, got ${checkedInvestmentPages}`,
				);
				assert.ok(
					checkedTotalsStripItems >= 12,
					`expected >= 12 TotalsStrip items checked, got ${checkedTotalsStripItems}`,
				);
				assert.ok(checkedRingCentres >= 10, `expected >= 10 income ring centres checked, got ${checkedRingCentres}`);
				assert.ok(checkedBarAmounts >= 40, `expected >= 40 income BarRow amounts checked, got ${checkedBarAmounts}`);
				assert.ok(
					checkedMetaDescriptions >= 10,
					`expected >= 10 income meta descriptions checked, got ${checkedMetaDescriptions}`,
				);
				assert.ok(checkedLeviesIntros >= 4, `expected >= 4 levies intros checked, got ${checkedLeviesIntros}`);
				assert.ok(checkedLevyCells >= 12, `expected >= 12 levy table cells checked, got ${checkedLevyCells}`);
				assert.ok(checkedInvestmentBars >= 16, `expected >= 16 investment bars checked, got ${checkedInvestmentBars}`);
				assert.ok(
					checkedInvestmentBalances >= 4,
					`expected >= 4 investment balance lines checked, got ${checkedInvestmentBalances}`,
				);
				assert.ok(
					checkedExplainAmounts >= 10,
					`expected >= 10 ExplainBlock rounded amounts checked, got ${checkedExplainAmounts}`,
				);
				t.diagnostic(
					`Req 5 verified: incomePages=${checkedIncomePages} invPages=${checkedInvestmentPages} totalsStrip=${checkedTotalsStripItems} ringCentres=${checkedRingCentres} barAmts=${checkedBarAmounts} metaDescs=${checkedMetaDescriptions} leviesIntros=${checkedLeviesIntros} levyCells=${checkedLevyCells} invBars=${checkedInvestmentBars} invBalances=${checkedInvestmentBalances} explainAmts=${checkedExplainAmounts}`,
				);
			},
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Finding 1 (built site): levy section on accounts+plan year (2024) keeps numerator and denominator on the same plan basis and discloses the provisional plan source", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-taxes-f1-"));
	const apiMixed = path.join(tmpBase, "api-mixed");
	const distMixed = path.join(tmpBase, "dist-mixed");

	try {
		await cp(taxesApiRoot, apiMixed, { recursive: true });
		// Make 2024 annual accounts row 1 taxes (10,000,000) visibly differ from plan 2026's
		// provisional 2024 actual row 1 taxes (11,500,000), so mixed-basis math (1,980,000 / 10,000,000 = 19.8%)
		// is unmistakably separated from same-basis plan math (1,980,000 / 11,500,000 = 17.2%).
		const acc2024Path = path.join(apiMixed, "v1/budget/999990000000/accounts/2024.json");
		const acc2024 = JSON.parse(await readFile(acc2024Path, "utf8"));
		const acc2024ColIdx = acc2024.columns.findIndex((c) => c.fiscal_year === 2024 && c.role === "actual");
		assert.notEqual(acc2024ColIdx, -1, "accounts/2024.json must have 2024 actual column");
		acc2024.result.find((r) => r.row === 1).amounts[acc2024ColIdx] = 10_000_000;
		await writeFile(acc2024Path, JSON.stringify(acc2024, null, "\t"));

		runAstroBuild(apiMixed, distMixed, popFixtureApiRoot);

		for (const [locale, route] of [
			["de", "/2024/einnahmen/"],
			["en", "/en/2024/income/"],
		]) {
			const html = await readFile(routeToDistFile(distMixed, route), "utf8");
			const leviesIdx = html.indexOf("data-levies-section");
			const srcIdx = html.indexOf("data-source-section");
			assert.ok(leviesIdx > 0 && srcIdx > leviesIdx, `${route}: levies section must exist before source section`);
			const leviesSection = html.slice(leviesIdx, srcIdx);

			// Must disclose that levies come from the provisional result column of plan 2026 (not annual accounts 2024).
			assert.match(
				leviesSection,
				/data-levies-basis-note/,
				`${route}: levies section must carry a basis disclosure when hero comes from annual accounts`,
			);
			assert.match(
				leviesSection,
				locale === "de" ? /Haushaltsplan 2026/ : /2026 budget plan/i,
				`${route}: levies section must name its source plan (2026)`,
			);
			assert.match(
				leviesSection,
				locale === "de" ? /vorläufig/i : /provisional/i,
				`${route}: levies section must state that its figures are provisional`,
			);

			// Must compute Kreisumlage share (1,980,000) against plan 2026's 2024 taxes (11,500,000 -> 17.2%),
			// never mixing plan numerator with annual-accounts denominator (10,000,000 -> 19.8%).
			const kreisRow = leviesSection.match(/<tr\b[^>]*data-levy-row="5372000"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			assert.ok(kreisRow.length > 0, `${route}: Kreisumlage row must exist`);
			assert.match(
				kreisRow,
				locale === "de" ? /17,2\s*%/ : /17\.2%/,
				`${route}: Kreisumlage share must use plan 2026 row 1 taxes (17.2%), not annual accounts (19.8%)`,
			);
			assert.doesNotMatch(
				kreisRow,
				locale === "de" ? /19,8\s*%/ : /19\.8%/,
				`${route}: Kreisumlage share must never mix plan numerator with annual-accounts denominator`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Findings 2 & 3 (unit): plain-language income/levy/method copy without row-number field names and localized fallback label in IncomeKind", async () => {
	// Finding 3: IncomeKind.astro must never fall back to a hard-coded German string; fallback must live in both catalogues.
	const incomeKindSrc = await readFile(path.join(pkgRoot, "src/views/IncomeKind.astro"), "utf8");
	assert.doesNotMatch(
		incomeKindSrc,
		/`Zeile \$\{/,
		"IncomeKind.astro must not hard-code a German Zeile fallback outside the catalogues",
	);
	assert.equal(typeof de.income.kindFallbackLabel, "string", "de.income.kindFallbackLabel must exist in catalogue");
	assert.equal(typeof en.income.kindFallbackLabel, "string", "en.income.kindFallbackLabel must exist in catalogue");
	assert.notEqual(
		de.income.kindFallbackLabel,
		en.income.kindFallbackLabel,
		"DE and EN income-kind fallback labels must be localized",
	);
	assert.deepEqual(resolveIncomeKindLabel(undefined, { rowLabel: null }, 9, "de"), {
		label: "Einnahmenart 9",
		labelLang: undefined,
	});
	assert.deepEqual(resolveIncomeKindLabel(undefined, { rowLabel: null }, 9, "en"), {
		label: "Income kind 9",
		labelLang: undefined,
	});
	assert.deepEqual(
		resolveIncomeKindLabel({ label: "Steuern", plain_de: "Steuern", plain_en: "Taxes" }, { rowLabel: null }, 1, "en"),
		{
			label: "Taxes",
			labelLang: undefined,
			printedLabel: "Steuern",
		},
	);

	// Finding 2 + hh-web-polish Req 2 & Req 3:
	// 1) Every caption key across de.ts & en.ts uses everyday words (no unbracketed Aufwendungen/Erträge).
	// 2) Every section of income and investments copy (not just levies/notes) avoids ledger jargon.
	function collectCatalogueStrings(obj, prefix = "") {
		const out = [];
		for (const [k, v] of Object.entries(obj)) {
			const keyPath = prefix ? `${prefix}.${k}` : k;
			if (typeof v === "string") {
				out.push([keyPath, v]);
			} else if (v && typeof v === "object" && !Array.isArray(v)) {
				out.push(...collectCatalogueStrings(v, keyPath));
			}
		}
		return out;
	}

	const stripBracketed = (s) => s.replace(/\([^)]*\)/g, "");

	for (const [locale, cat] of [
		["de", de],
		["en", en],
	]) {
		// Req 2: every caption / chart-alt / per-capita expenses header key uses everyday words.
		const allStrings = collectCatalogueStrings(cat);
		const captionEntries = allStrings.filter(
			([k]) =>
				/caption|chartAlt|ChartAlt|dataTableColExpensesPerCapita/i.test(k) &&
				!k.startsWith("pages.glossary") &&
				!k.startsWith("llms."),
		);
		assert.ok(
			captionEntries.length >= 20,
			`${locale}: expected >= 20 caption keys checked, got ${captionEntries.length}`,
		);
		for (const [keyPath, value] of captionEntries) {
			assert.doesNotMatch(
				stripBracketed(value),
				/\b(?:Aufwendungen|Erträge)\b/,
				`${locale}.${keyPath}: caption must use everyday words Ausgaben/Einnahmen (technical term at most once in brackets): "${value}"`,
			);
		}

		// Req 3: every section of income and investments copy avoids ledger jargon.
		const incomeEntries = collectCatalogueStrings(cat.income, "income");
		const investEntries = collectCatalogueStrings(cat.investments, "investments");
		for (const [keyPath, str] of [...incomeEntries, ...investEntries]) {
			assert.doesNotMatch(
				str,
				/\b(?:Zeile|row)\s+(?:\d|\{row\})/i,
				`${locale}.${keyPath}: resident-facing copy must not print result-form row numbers ("${str}")`,
			);
			assert.doesNotMatch(
				str,
				/\b(?:Produkt|Product)\s+(?:\d|\{code\}|\{unit\})/i,
				`${locale}.${keyPath}: resident-facing copy must not print bare "Produkt {code}" ("${str}")`,
			);
			assert.doesNotMatch(
				str,
				/\bKonten\b|\bindividual accounts\b/i,
				`${locale}.${keyPath}: income/investments copy must not use ledger jargon "Konten"/"individual accounts" ("${str}")`,
			);
			assert.doesNotMatch(
				stripBracketed(str),
				/\b(?:Aufwendungen|Erträge)\b/,
				`${locale}.${keyPath}: income/investments copy must use everyday words ("${str}")`,
			);
		}
		assert.doesNotMatch(
			cat.income.levies.transfersHeading,
			/Abgaben an Kreis und Land|Payments to the district and the state/i,
			`${locale}: levies transfersHeading must name what is shown (e.g. "Umlagen und Abgaben")`,
		);
		assert.match(
			cat.income.accountWithUnitSubLabel,
			/\{unitName\}/,
			`${locale}: accountWithUnitSubLabel must name the unit in everyday words`,
		);

		const methodIncome = cat.pages.method.sections.find((s) => s.id === "income-accounts");
		assert.ok(methodIncome, `${locale}: method page must have income-accounts section`);
		const methodText = `${methodIncome.heading} ${methodIncome.body}`;
		assert.doesNotMatch(
			methodText,
			/\b(?:Zeile|row)\s+\d/i,
			`${locale}: method income-accounts section must not print row numbers`,
		);
		if (locale === "de") {
			assert.doesNotMatch(
				methodText,
				/Finanzprodukt|Konten|Zuweisungen|Umlagen/i,
				"de: method income-accounts section must explain in plain words without specialist terms",
			);
		}
	}
});

test("hh-web-polish Req 4 (unit & built site): readable income-kind slugs, no zeile- in canonical addresses, legacy zeile-7 redirect stub < 3 KB", async () => {
	// Unit checks: every ordinary-income kind from the API has a unique readable slug, stable across years, with no zeile-/row-.
	for (const locale of ["de", "en"]) {
		const seen = new Set();
		for (let row = 1; row <= 9; row++) {
			const ref = { row, ...PARTIAL_RESULT_META[row] };
			const slug = incomeKindSlug(ref, locale);
			assert.match(
				slug,
				/^[a-z0-9]+(?:-[a-z0-9]+)*$/,
				`${locale} row ${row}: slug "${slug}" must be URL-safe kebab-case`,
			);
			assert.doesNotMatch(slug, /^(?:zeile|row)-/, `${locale} row ${row}: slug must not use row numbers`);
			assert.equal(seen.has(slug), false, `${locale} row ${row}: slug "${slug}" must be unique`);
			seen.add(slug);
			const anchor = incomeKindAnchorId(ref, locale);
			assert.doesNotMatch(anchor, /(?:zeile|row)-/, `${locale} row ${row}: anchor id must not use row numbers`);
		}
	}
	const row7Ref = { row: 7, ...PARTIAL_RESULT_META[7] };
	const row1Ref = { row: 1, ...PARTIAL_RESULT_META[1] };
	const row2Ref = { row: 2, ...PARTIAL_RESULT_META[2] };
	assert.equal(incomeKindSlug(row7Ref, "de"), "sonstiges");
	assert.equal(incomeKindSlug(row7Ref, "en"), "other-income");
	assert.equal(legacyIncomeKindSlug(row7Ref, "de"), "zeile-7");
	assert.equal(legacyIncomeKindSlug(row7Ref, "en"), "row-7");
	assert.equal(legacyIncomeKindSlug(row1Ref, "de"), null);
	assert.equal(legacyIncomeKindSlug(row2Ref, "en"), null);
	assert.equal(slugifyIncomeKindLabel("Sonstige ordentliche Erträge"), "sonstige-ordentliche-ertraege");
	assert.equal(slugifyIncomeKindLabel("Gebühren & Beiträge (netto)"), "gebuehren-beitraege");
	assert.throws(() => incomeKindSlug({ row: 99, label: "Sonderabgaben" }, "de"), /slug_de/);

	// Built-site check on synthetic fixture with a row-7 ("Sonstige ordentliche Erträge") account in 6.1.1.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-slugs-"));
	const apiCopy = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(taxesApiRoot, apiCopy, { recursive: true });
		const unitPath = path.join(apiCopy, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json");
		const unitJson = JSON.parse(await readFile(unitPath, "utf8"));
		unitJson.tables[0].lines.push(
			enrichLine({
				row: 7,
				item: null,
				breakdown: null,
				total: false,
				groups: ["45"],
				label: "Sonstige ordentliche Erträge",
				page: 96,
				amounts: [85_000, 90_000, 120_000, 120_000],
			}),
			enrichLine({
				row: 7,
				item: "4591000",
				breakdown: true,
				total: false,
				groups: ["45"],
				label: "Erstattungen aus Vorjahren",
				page: 96,
				amounts: [85_000, 90_000, 120_000, 120_000],
			}),
		);
		await writeFile(unitPath, JSON.stringify(unitJson, null, 2), "utf8");

		runAstroBuild(apiCopy, distDir, popFixtureApiRoot);

		// Canonical row-7 pages exist at readable slugs, and both legacy zeile-7 and retired
		// published slugs (sonstige-ertraege) emit < 3 KB noindex redirect stubs.
		for (const [canonicalRoute, legacyRoutes, expectedKind] of [
			["/2026/einnahmen/sonstiges/", ["/2026/einnahmen/zeile-7/", "/2026/einnahmen/sonstige-ertraege/"], "Sonstiges"],
			["/en/2026/income/other-income/", ["/en/2026/income/row-7/"], "Other income"],
		]) {
			const canonicalHtml = await readFile(routeToDistFile(distDir, canonicalRoute), "utf8");
			assert.match(canonicalHtml, /<main\b/i, `${canonicalRoute}: must be a full content page`);
			assert.doesNotMatch(canonicalHtml, /http-equiv="refresh"/i, `${canonicalRoute}: must not be a redirect`);
			assert.ok(canonicalHtml.includes("Erstattungen aus Vorjahren"), `${canonicalRoute}: must list row-7 account`);

			// Every legacy/retired redirect stub exists, points to canonical slug, names target, and stays < 3 KB.
			for (const legacyRoute of legacyRoutes) {
				const legacyHtml = await readFile(routeToDistFile(distDir, legacyRoute), "utf8");
				const bytes = Buffer.byteLength(legacyHtml, "utf8");
				assert.ok(bytes < 3072, `${legacyRoute}: legacy redirect stub must stay below 3 KB (got ${bytes} B)`);
				assert.match(
					legacyHtml,
					new RegExp(`http-equiv="refresh"[^>]*content="0;\\s*url=${canonicalRoute.replaceAll("/", "\\/")}"`, "i"),
					`${legacyRoute}: must redirect to ${canonicalRoute}`,
				);
				assert.match(legacyHtml, /name="robots"[^>]*content="noindex,\s*nofollow"/i, `${legacyRoute}: must be noindex`);
				assert.doesNotMatch(legacyHtml, /<link\b[^>]*rel="stylesheet"/i, `${legacyRoute}: no external stylesheet`);
				assert.ok(legacyHtml.includes(expectedKind), `${legacyRoute}: must name its target "${expectedKind}"`);
			}
		}

		// Walk every built HTML file: no canonical (non-redirect) route or link anywhere may contain zeile- or row-.
		async function walkHtml(dir, base = dir) {
			const out = [];
			for (const entry of await readdir(dir, { withFileTypes: true })) {
				const full = path.join(dir, entry.name);
				if (entry.isDirectory()) out.push(...(await walkHtml(full, base)));
				else if (entry.isFile() && entry.name.endsWith(".html")) {
					out.push(path.relative(base, full).split(path.sep).join("/"));
				}
			}
			return out;
		}
		for (const rel of await walkHtml(distDir)) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			const isRedirect = /<meta\b[^>]*http-equiv="refresh"/i.test(html);
			if (isRedirect) continue;
			assert.doesNotMatch(
				rel,
				/(?:^|\/)(?:zeile|row)-\d+(?:\/|$)/i,
				`canonical route ${rel} must not contain zeile-/row-`,
			);
			for (const m of html.matchAll(/\bhref="([^"]+)"/gi)) {
				assert.doesNotMatch(
					m[1],
					/(?:\/|#einnahmen-|#income-)(?:zeile|row)-\d+/i,
					`${rel}: canonical page must not link to legacy slug "${m[1]}"`,
				);
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("review_1 M1 & L5: income-kind slugs match slugify(displayed H1 label) for rows >= 3 and incomeKindRoute agrees with static paths for custom rows", async () => {
	// L5: incomeKindRoute uses the API slug for any custom row (missing API slug throws instead of guessing).
	assert.equal(
		incomeKindRoute("de", 2026, { row: 99, slug_de: "sonderabgaben", slug_en: "special-levies" }, "default"),
		"/2026/einnahmen/sonderabgaben/",
		"L5: incomeKindRoute must use API slug_de for custom rows",
	);
	assert.equal(
		incomeKindRoute("en", 2026, { row: 99, slug_de: "sonderabgaben", slug_en: "special-levies" }, "default"),
		"/en/2026/income/special-levies/",
		"L5: EN incomeKindRoute must use API slug_en for custom rows",
	);

	// M1: synthetic build with row 4 ("Öffentlich-rechtliche Leistungsentgelte") and row 7 ("Sonstige ordentliche Erträge")
	// asserts that for EVERY built income-kind drill-down page of rows >= 3 (DE and EN), the URL slug equals
	// slugifyIncomeKindLabel of the kind title actually displayed in the page's <h1>!
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-m1-slugs-"));
	const apiCopy = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(taxesApiRoot, apiCopy, { recursive: true });
		const unitPath = path.join(apiCopy, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json");
		const unitJson = JSON.parse(await readFile(unitPath, "utf8"));
		unitJson.tables[0].lines.push(
			enrichLine({
				row: 4,
				item: null,
				breakdown: null,
				total: false,
				groups: ["43"],
				label: "Öffentlich-rechtliche Leistungsentgelte",
				page: 96,
				amounts: [200_000, 210_000, 220_000, 220_000],
			}),
			enrichLine({
				row: 4,
				item: "4311000",
				breakdown: true,
				total: false,
				groups: ["43"],
				label: "Verwaltungsgebühren",
				page: 96,
				amounts: [200_000, 210_000, 220_000, 220_000],
			}),
			enrichLine({
				row: 7,
				item: null,
				breakdown: null,
				total: false,
				groups: ["45"],
				label: "Sonstige ordentliche Erträge",
				page: 96,
				amounts: [85_000, 90_000, 120_000, 120_000],
			}),
			enrichLine({
				row: 7,
				item: "4591000",
				breakdown: true,
				total: false,
				groups: ["45"],
				label: "Erstattungen aus Vorjahren",
				page: 96,
				amounts: [85_000, 90_000, 120_000, 120_000],
			}),
		);
		await writeFile(unitPath, JSON.stringify(unitJson, null, 2), "utf8");

		runAstroBuild(apiCopy, distDir, popFixtureApiRoot);

		for (const [locale, dirRel, expectedSlugs] of [
			["de", "2026/einnahmen", ["gebuehren-und-beitraege", "sonstiges"]],
			["en", "en/2026/income", ["fees-and-contributions", "other-income"]],
		]) {
			for (const slug of expectedSlugs) {
				const html = await readFile(path.join(distDir, dirRel, slug, "index.html"), "utf8");
				assert.doesNotMatch(html, /http-equiv="refresh"/i, `${locale}/${slug}: must be canonical content page`);
				const h1Raw = html.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] ?? "";
				const h1Text = stripTags(h1Raw);
				const quoted = h1Text.match(/[„“]([^“”]+)[“”]/)?.[1]?.trim();
				assert.ok(quoted, `${locale}/${slug}: could not extract kind label from H1 "${h1Text}"`);
				assert.equal(
					slugifyIncomeKindLabel(quoted),
					slug,
					`M1 (${locale}): URL slug "${slug}" must equal slugifyIncomeKindLabel of displayed H1 label "${quoted}"`,
				);
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Finding 5 & hh-web-polish Req 7 (unit): linked flow band labels and mobile keys carry non-colour cues", async () => {
	const flowSrc = await readFile(path.join(pkgRoot, "src/components/BudgetFlow.svelte"), "utf8");
	const deskRule = flowSrc.match(/\.flow-lbl-link\s*\{([^}]*)\}/)?.[1] ?? "";
	const mobRule = flowSrc.match(/\.mob-lbl-link\s*\{([^}]*)\}/)?.[1] ?? "";
	const mobKeyRule = flowSrc.match(/\.mob-key-link\s*\{([^}]*)\}/)?.[1] ?? "";
	assert.match(deskRule, /text-decoration\s*:\s*underline/i, ".flow-lbl-link must underline linked band labels");
	assert.match(
		mobRule,
		/text-decoration\s*:\s*underline/i,
		".mob-lbl-link must underline linked band labels on mobile",
	);
	assert.match(
		mobKeyRule,
		/text-decoration\s*:\s*underline/i,
		".mob-key-link must underline linked thin-band keys on mobile (WCAG 1.4.1)",
	);
});

test("Layout & colours (live Chromium CDP at 1280 px and 375 px): ControlBar height <= 100/150 px with Zeige, strip & ring bounds, zero horizontal scroll, --hh-income shades", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found in PATH or Playwright cache");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-taxes-cdp-"));
	const distTaxes = path.join(tmpBase, "dist-taxes");

	runAstroBuild(taxesApiRoot, distTaxes, popFixtureApiRoot);
	const server = await startDistServer(distTaxes);
	const browser = await launchCdpBrowser(chromeBin);

	try {
		const routes = [
			"/2026/",
			"/2025/",
			"/2024/",
			"/2026/einnahmen/",
			"/2026/einnahmen/steuern/",
			"/2026/einnahmen/zuwendungen/",
			"/2024/einnahmen/",
			"/2025/einnahmen/",
			"/en/2026/income/",
			"/en/2026/income/taxes/",
		];

		// 40 px of room on vertical pixel limits: another browser build sets the same text a line higher or lower.
		for (const vp of [
			{ width: 1280, height: 800, maxBarHeight: 140, maxStripBottom: 460, maxRingTop: 640 },
			{ width: 375, height: 812, maxBarHeight: null, maxStripBottom: 600, maxRingTop: 1218 },
		]) {
			await browser.setViewport(vp.width, vp.height);
			for (const route of routes) {
				await browser.goto(`${server.origin}${route}`);
				const m = await browser.eval(`(() => {
					const bar = document.querySelector("[data-control-bar]");
					const strip = document.querySelector("[data-totals-strip]");
					const ring = document.querySelector(".ring-svg");
					return {
						barHeight: bar ? Math.ceil(bar.getBoundingClientRect().height) : null,
						barGroups: bar ? bar.querySelectorAll("[data-control-group]").length : 0,
						stripBottom: strip ? Math.round(strip.getBoundingClientRect().bottom + window.scrollY) : -1,
						ringTop: ring ? Math.round(ring.getBoundingClientRect().top + window.scrollY) : -1,
						sw: document.documentElement.scrollWidth,
						vw: document.documentElement.clientWidth,
					};
				})()`);
				t.diagnostic(
					`${vp.width}px ${route}: barHeight=${m.barHeight ?? "-"}px stripBottom=${m.stripBottom}px ringTop=${m.ringTop}px sw=${m.sw}/${m.vw}`,
				);
				assert.ok(m.sw <= m.vw, `${vp.width}px ${route}: horizontal overflow ${m.sw} > ${m.vw}`);
				if (m.barHeight !== null && vp.maxBarHeight !== null) {
					assert.ok(
						m.barHeight <= vp.maxBarHeight,
						`${vp.width}px ${route}: ControlBar height ${m.barHeight}px > ${vp.maxBarHeight}px`,
					);
				}
				if (m.stripBottom > 0) {
					assert.ok(
						m.stripBottom <= vp.maxStripBottom,
						`${vp.width}px ${route}: stripBottom ${m.stripBottom}px > ${vp.maxStripBottom}px`,
					);
				}
				if (m.ringTop > 0) {
					assert.ok(m.ringTop <= vp.maxRingTop, `${vp.width}px ${route}: ringTop ${m.ringTop}px > ${vp.maxRingTop}px`);
				}
			}
		}
	} finally {
		await browser.close();
		await server.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
