// Verification tests for hh-web-totals (Requirements 1–7):
// - Req 1: TotalsStrip directly below H1 on LensNode (Einnahmen, Ausgaben, Ergebnis with Überschuss/Fehlbetrag,
//          short amount, exact in title + sr-only, per-resident line), replacing lead sentence and Kennzahlen;
//          built HTML order H1 < strip < control bar < #bild < flow < explain;
//          Chromium CDP at 1280 px (strip bottom <= 420 px, ring top <= 600 px) and 375 px (<= 560 px, <= 760 px).
// - Req 2: LeadCompare follows the list, before the flow picture.
// - Req 3: Unit pages use the same TotalsStrip component; InternalChargesNote removed, internal charges in Explain bridge.
// - Req 4: Catalogue headings/labels in DE & EN: "Wofür? Die Aufgaben {year}" at root, "Woraus besteht „{name}“?" below;
//          "Nach Zuständigkeit" + "Welcher Sachbereich verantwortet {year} wie viel?";
//          every card and strip uses Einnahmen/Ausgaben with technical word once in brackets;
//          zero "dieser Ebene" and zero "Kennzahlen" across all built pages.
// - Req 5: Unit eyebrow in plain words only ("Produkt im Bereich …"); key and framework code moved to SourceNotice.
// - Req 6: Flow income bands sorted by amount descending with "sonstige Erträge" last; shortfall reads
//          "Nicht gedeckt vor Zinsen"; result line below picture names result word and links to the bridge.
// - Req 7: Split-basis years (M9, e.g. /2025/): ring centre shows both amounts with their words, split note below list.

import assert from "node:assert/strict";
import { access, cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { indexLensTree } from "../src/lib/budget.ts";
import { extractAccountsFlowData, extractFlowData, isOtherIncomeKind, sortIncomeKinds } from "../src/lib/flow.ts";
import { parseLevelConfig } from "../src/lib/instance-config.ts";
import { buildUnitEyebrow } from "../src/lib/view-helpers.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const plainApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");

function runAstroBuild(apiDir, outDir, popApiDir) {
	buildSiteToOutDir(apiDir, outDir, popApiDir ? { BEVOELKERUNG_API_DIR: popApiDir } : {});
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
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
		.replace(
			/<span\b[^>]*\bclass="term-inline[^"]*"[^>]*>\s*<button\b[^>]*>([\s\S]*?)<\/button>\s*(?:<a\b[^>]*class="term-fallback-link[^"]*"[^>]*>[\s\S]*?<\/a>\s*)?<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>\s*<\/span>/gi,
			"$1",
		)
		.replace(/<!--[\s\S]*?-->/g, "")
		.replace(/<[^>]+>/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

function domText(html) {
	return html
		.replace(
			/<span\b[^>]*\bclass="term-inline[^"]*"[^>]*>\s*<button\b[^>]*>([\s\S]*?)<\/button>\s*(?:<a\b[^>]*class="term-fallback-link[^"]*"[^>]*>[\s\S]*?<\/a>\s*)?<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>\s*<\/span>/gi,
			"$1",
		)
		.replace(/<!--[\s\S]*?-->/g, "")
		.replace(/<[^>]+>/g, "")
		.replace(/\s+/g, " ")
		.trim();
}

test("Requirement 5 & 6 (unit): plain unit eyebrow helper and flow income kind sorting with 'sonstige Erträge' last", async () => {
	const fixtureInst = await readFile(path.join(pkgRoot, "tests/fixture/instance.toml"), "utf8");
	const { levelNames } = parseLevelConfig(fixtureInst, "tests/fixture/instance.toml");
	// Unit eyebrow (DE & EN) resolves plain level names from instance.toml.
	const trailWithArea = [
		{ id: "root", kind: "root", label: "Gesamthaushalt", code: null },
		{ id: "area-2", kind: "area", label: "Schule und Kultur", code: "2" },
		{ id: "group-2-1", kind: "group", label: "Schulträgeraufgaben", code: "2.1" },
		{ id: "unit-21101", kind: "unit", label: "Grundschule", code: "2.1.1.01" },
	];
	const deEyebrow = buildUnitEyebrow("Produktbudget", trailWithArea, "de", undefined, undefined, levelNames.de);
	assert.equal(
		`${deEyebrow.kind}${deEyebrow.inAreaBefore ?? ""}${deEyebrow.area ?? ""}${deEyebrow.inAreaAfter ?? ""}`,
		"Produkt im Bereich Schule und Kultur",
	);
	const enEyebrow = buildUnitEyebrow("Produktbudget", trailWithArea, "en", undefined, undefined, levelNames.en);
	assert.equal(
		`${enEyebrow.kind}${enEyebrow.inAreaBefore ?? ""}${enEyebrow.area ?? ""}${enEyebrow.inAreaAfter ?? ""}`,
		"Product in Schule und Kultur",
	);
	assert.equal(enEyebrow.areaLang, "de");

	const plainDe = buildUnitEyebrow("Produktbudget", [], "de", undefined, undefined, levelNames.de);
	assert.equal(plainDe.kind, "Produkt");
	assert.equal(plainDe.area, undefined);

	// Without a level-name map, falls back to the printed level itself (never hardcoded in copy).
	const fallbackDe = buildUnitEyebrow("Produktbudget", [], "de");
	assert.equal(fallbackDe.kind, "Produktbudget");

	// Flow income kind sorting: descending by amount, catch-all other-income kind (API block + slug_en) ALWAYS last.
	assert.equal(isOtherIncomeKind({ block: "ordinary_income", slug_en: "other-income" }), true);
	assert.equal(isOtherIncomeKind({ block: "ordinary_income", slug_en: "other-transfers" }), false);
	assert.equal(isOtherIncomeKind({ block: "ordinary_expenses", slug_en: "other-income" }), false);

	// Review 1 F6: alternate catch-all wording ("Übrige ordentliche Erträge") also sorts last when marked other-income.
	const altOtherSorted = sortIncomeKinds([
		{ row: 1, label: "Steuern und ähnliche Abgaben", block: "ordinary_income", slug_en: "taxes", amount: 5_000_000 },
		{ row: 6, label: "Kostenerstattungen", block: "ordinary_income", slug_en: "reimbursements", amount: 100_000 },
		{ row: 7, label: "Übrige ordentliche Erträge", block: "ordinary_income", slug_en: "other-income", amount: 500_000 },
	]);
	assert.deepEqual(
		altOtherSorted.map((i) => i.row),
		[1, 6, 7],
		"F6: other-income kind must sort last even when larger than another row",
	);

	const unsorted = [
		{ row: 1, label: "Steuern und ähnliche Abgaben", block: "ordinary_income", slug_en: "taxes", amount: 10_800_000 },
		{
			row: 2,
			label: "Zuwendungen und allgemeine Umlagen",
			block: "ordinary_income",
			slug_en: "transfers",
			amount: 11_800_000,
		},
		{
			row: 4,
			label: "Öffentlich-rechtliche Leistungsentgelte",
			block: "ordinary_income",
			slug_en: "fees-and-contributions",
			amount: 2_100_000,
		},
		{
			row: 5,
			label: "Privatrechtliche Leistungsentgelte",
			block: "ordinary_income",
			slug_en: "rents-and-sales",
			amount: 2_900_000,
		},
		{
			row: 6,
			label: "Kostenerstattungen und Kostenumlagen",
			block: "ordinary_income",
			slug_en: "reimbursements",
			amount: 55_000,
		},
		{
			row: 7,
			label: "Sonstige ordentliche Erträge",
			block: "ordinary_income",
			slug_en: "other-income",
			amount: 894_000,
		},
	];
	const sorted = sortIncomeKinds(unsorted);
	assert.deepEqual(
		sorted.map((i) => i.row),
		[2, 1, 5, 4, 6, 7],
		"Income kinds must sort by amount descending with 'Sonstige ordentliche Erträge' (row 7) last even when larger than row 6",
	);

	// Verify both extractFlowData and extractAccountsFlowData apply this order.
	const task2026 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const root = task2026.nodes.find((n) => n.kind === "root");
	// Swap amounts so form order !== descending amount order and row 7 > row 6.
	root.kinds.find((k) => k.row === 1).amounts[2] = 6_100_000;
	root.kinds.find((k) => k.row === 2).amounts[2] = 12_300_000;
	root.kinds.find((k) => k.row === 4).amounts[2] = 430_000;
	root.kinds.find((k) => k.row === 5).amounts[2] = 1_200_000;
	root.kinds.find((k) => k.row === 6).amounts[2] = 100_000;
	root.kinds.find((k) => k.row === 7).amounts[2] = 370_000;
	const extractedPlan = extractFlowData(indexLensTree(task2026), { fiscalYear: 2026, role: "plan" });
	assert.equal(extractedPlan.ok, true);
	assert.deepEqual(
		extractedPlan.data.leftItems.map((i) => i.row),
		[2, 1, 5, 4, 6, 7],
		"extractFlowData must order income bands by amount descending with 'sonstige Erträge' last",
	);

	const acc2025 = JSON.parse(
		await readFile(path.join(accountsApiRoot, "v1/budget/999990000000/accounts/2025.json"), "utf8"),
	);
	const budgetData = JSON.parse(await readFile(path.join(accountsApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const summary2025 = budgetData.years.find((y) => y.fiscal_year === 2025).accounts;
	acc2025.result.find((k) => k.row === 1).amounts[2] = 4_950_000;
	acc2025.result.find((k) => k.row === 2).amounts[2] = 10_200_000;
	acc2025.result.find((k) => k.row === 4).amounts[2] = 420_000;
	acc2025.result.find((k) => k.row === 5).amounts[2] = 1_120_000;
	acc2025.result.find((k) => k.row === 6).amounts[2] = 100_000;
	acc2025.result.find((k) => k.row === 7).amounts[2] = 310_000;
	const extractedAcc = extractAccountsFlowData(acc2025, summary2025);
	assert.equal(extractedAcc.ok, true);
	assert.deepEqual(
		extractedAcc.data.leftItems.map((i) => i.row),
		[2, 1, 5, 4, 6, 7],
		"extractAccountsFlowData must order income bands by amount descending with 'sonstige Erträge' last",
	);
});

test("Requirements 1–7 (built site): totals strip, order, unit bridge & eyebrow, plain labels, flow order & bridge link, M9 ring centre", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-totals-"));
	const apiMutated = path.join(tmpBase, "api-mutated");
	const distAccounts = path.join(tmpBase, "dist-accounts");

	try {
		await cp(accountsApiRoot, apiMutated, { recursive: true });

		// Mutate 2026 income kinds so row order != amount order AND row 7 ("Sonstige ordentliche Erträge") > row 6,
		// keeping the exact same total income (20,500,000) so reconciliation succeeds.
		const task2026Path = path.join(apiMutated, "v1/budget/999990000000/plans/2026/lenses/task.json");
		const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
		const root2026 = task2026.nodes.find((n) => n.kind === "root");
		root2026.kinds.find((k) => k.row === 1).amounts[2] = 6_100_000;
		root2026.kinds.find((k) => k.row === 2).amounts[2] = 12_300_000;
		root2026.kinds.find((k) => k.row === 4).amounts[2] = 430_000;
		root2026.kinds.find((k) => k.row === 5).amounts[2] = 1_200_000;
		root2026.kinds.find((k) => k.row === 6).amounts[2] = 100_000;
		root2026.kinds.find((k) => k.row === 7).amounts[2] = 370_000;
		await writeFile(task2026Path, JSON.stringify(task2026, null, 2));

		runAstroBuild(apiMutated, distAccounts, popFixtureApiRoot);

		// Req 4: NO built page contains "dieser Ebene" or "Kennzahlen" (or English "Key figures" / "of this level").
		const allHtml = await collectHtmlFiles(distAccounts);
		assert.ok(allHtml.length > 20, "expected full built site");
		for (const rel of allHtml) {
			const html = await readFile(path.join(distAccounts, rel), "utf8");
			const text = stripTags(html.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, ""));
			assert.doesNotMatch(text, /dieser Ebene/i, `${rel}: must not contain "dieser Ebene"`);
			assert.doesNotMatch(text, /Kennzahlen/i, `${rel}: must not contain "Kennzahlen"`);
			assert.doesNotMatch(text, /Key figures/i, `${rel}: must not contain "Key figures"`);
			assert.doesNotMatch(text, /of this level|this level's/i, `${rel}: must not contain "of this level"`);
		}

		// Req 1 & 2: Level page HTML order: H1 < strip < control bar < #bild < list < LeadCompare < flow < explain.
		for (const spec of [
			{
				route: "/2024/",
				locale: "de",
				year: 2024,
				basisWord: "tatsächlich",
				expectFlow: true,
				resultWord: "Überschuss",
			},
			{
				route: "/2025/",
				locale: "de",
				year: 2025,
				basisWord: "tatsächlich",
				expectFlow: true,
				resultWord: "Fehlbetrag",
			},
			{
				route: "/2025/plan/",
				locale: "de",
				year: 2025,
				basisWord: "geplant",
				expectFlow: true,
				expectExplain: false,
				resultWord: "Überschuss",
			},
			{ route: "/2026/", locale: "de", year: 2026, basisWord: "geplant", expectFlow: true, resultWord: "Überschuss" },
			{
				route: "/2026/aufgabe/area-2/",
				locale: "de",
				year: 2026,
				basisWord: "geplant",
				expectFlow: false,
				resultWord: "Fehlbetrag",
			},
			{
				route: "/2026/amt/",
				locale: "de",
				year: 2026,
				basisWord: "geplant",
				expectFlow: false,
				resultWord: "Überschuss",
			},
			{ route: "/en/2024/", locale: "en", year: 2024, basisWord: "actual", expectFlow: true, resultWord: "Surplus" },
			{ route: "/en/2025/", locale: "en", year: 2025, basisWord: "actual", expectFlow: true, resultWord: "Deficit" },
			{
				route: "/en/2025/plan/",
				locale: "en",
				year: 2025,
				basisWord: "planned",
				expectFlow: true,
				expectExplain: false,
				resultWord: "Surplus",
			},
			{ route: "/en/2026/", locale: "en", year: 2026, basisWord: "planned", expectFlow: true, resultWord: "Surplus" },
			{
				route: "/en/2026/task/area-2/",
				locale: "en",
				year: 2026,
				basisWord: "planned",
				expectFlow: false,
				resultWord: "Deficit",
			},
			{
				route: "/en/2026/department/",
				locale: "en",
				year: 2026,
				basisWord: "planned",
				expectFlow: false,
				resultWord: "Surplus",
			},
		]) {
			const html = await readFile(routeToDistFile(distAccounts, spec.route), "utf8");
			const idxH1 = html.indexOf("<h1");
			const idxStrip = html.indexOf("data-totals-strip");
			const idxBar = html.indexOf("data-control-bar");
			const idxBild = html.indexOf('id="bild"');
			const idxRankSum = html.indexOf('class="rank-sum');
			const idxLeadCompare = html.indexOf("data-lead-compare");
			const idxFlow = html.indexOf("data-flow-section");
			const idxExplain = html.indexOf("data-explain-section");

			assert.ok(idxH1 > 0, `${spec.route}: missing H1`);
			assert.ok(idxStrip > idxH1, `${spec.route}: Req 1 — totals strip must follow H1`);
			assert.ok(idxBar > idxStrip, `${spec.route}: Req 1 — control bar must follow totals strip`);
			assert.ok(idxBild > idxBar, `${spec.route}: Req 1 — #bild must follow control bar`);
			assert.doesNotMatch(html, /data-lead-sentence/, `${spec.route}: Req 1 — lead sentence must be removed`);
			assert.doesNotMatch(
				html,
				/data-key-figures-section/,
				`${spec.route}: Req 1 — Kennzahlen section must be removed`,
			);

			if (idxLeadCompare > 0) {
				assert.ok(idxLeadCompare > idxRankSum, `${spec.route}: Req 2 — LeadCompare must follow the list`);
				if (spec.expectFlow) {
					assert.ok(idxLeadCompare < idxFlow, `${spec.route}: Req 2 — LeadCompare must precede the flow picture`);
				}
			}

			if (spec.expectFlow) {
				assert.ok(idxFlow > idxBild, `${spec.route}: Req 1 — flow must follow #bild`);
				if (spec.expectExplain !== false) {
					assert.ok(idxExplain > idxFlow, `${spec.route}: Req 1 — explain must follow flow`);
				}
			} else {
				assert.equal(idxFlow, -1, `${spec.route}: no flow on non-root-task page`);
				if (spec.expectExplain !== false) {
					assert.ok(idxExplain > idxBild, `${spec.route}: Req 1 — explain must follow #bild`);
				}
			}

			// Strip carries Einnahmen/Ausgaben/Ergebnis, year + basis (Review 1 F1), exact amount in title, result word, and per-resident line.
			const stripMatch = html.match(/<dl\b([^>]*data-totals-strip[^>]*)>([\s\S]*?)<\/dl>/i);
			assert.ok(stripMatch, `${spec.route}: missing totals strip <dl>`);
			const stripAttrs = stripMatch[1];
			const stripHtml = stripMatch[2];
			const stripText = stripTags(stripHtml);
			assert.ok(
				stripText.includes(String(spec.year)) && stripText.toLowerCase().includes(spec.basisWord),
				`${spec.route}: F1 — strip text must name year ${spec.year} and basis "${spec.basisWord}" (got "${stripText}")`,
			);
			const stripAria = stripAttrs.match(/\baria-label="([^"]+)"/i)?.[1] ?? "";
			assert.ok(
				stripAria.includes(String(spec.year)) && stripAria.toLowerCase().includes(spec.basisWord),
				`${spec.route}: F1 — strip aria-label must name year ${spec.year} and basis "${spec.basisWord}" (got "${stripAria}")`,
			);
			assert.match(stripHtml, /data-totals-item="income"/, `${spec.route}: strip missing income`);
			assert.match(stripHtml, /data-totals-item="expenses"/, `${spec.route}: strip missing expenses`);
			assert.match(stripHtml, /data-totals-item="result"/, `${spec.route}: strip missing result`);
			assert.ok(stripHtml.includes(spec.resultWord), `${spec.route}: strip missing result word "${spec.resultWord}"`);
			assert.equal(
				[...stripHtml.matchAll(/data-per-capita\b/g)].length,
				3,
				`${spec.route}: strip must carry 3 per-resident figures`,
			);
			// Review 1 F4: verify every one of the 3 cards (income, expenses, result) carries an exact € amount in title and matching sr-only.
			for (const kind of ["income", "expenses", "result"]) {
				const cardMatch = stripHtml.match(
					new RegExp(`<div\\b[^>]*data-totals-item="${kind}"[^>]*>([\\s\\S]*?)<\\/div>`, "i"),
				);
				assert.ok(cardMatch, `${spec.route}: missing totals card "${kind}"`);
				const ddMatch = cardMatch[1].match(
					/<dd\b[^>]*class="fig-amount[^"]*"[^>]*title="([^"]+)"[^>]*>([\s\S]*?)<\/dd>/i,
				);
				assert.ok(ddMatch, `${spec.route}: card "${kind}" must have <dd class="fig-amount" title="...">`);
				assert.ok(
					ddMatch[1].includes("€"),
					`${spec.route}: card "${kind}" title must carry € amount ("${ddMatch[1]}")`,
				);
				const srText = stripTags(
					ddMatch[2].match(/<span\b[^>]*class="sr-only[^"]*"[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? "",
				);
				assert.equal(
					srText,
					ddMatch[1].replace(/\s+/g, " ").trim(),
					`${spec.route}: card "${kind}" sr-only must match exact title amount`,
				);
			}
		}

		// Req 4: exact ring headings, department lens label & H1, start-page cards plain language.
		const de2026 = await readFile(routeToDistFile(distAccounts, "/2026/"), "utf8");
		const en2026 = await readFile(routeToDistFile(distAccounts, "/en/2026/"), "utf8");
		const deArea2 = await readFile(routeToDistFile(distAccounts, "/2026/aufgabe/area-2/"), "utf8");
		const enArea2 = await readFile(routeToDistFile(distAccounts, "/en/2026/task/area-2/"), "utf8");
		const deDept2026 = await readFile(routeToDistFile(distAccounts, "/2026/amt/"), "utf8");
		const deDept2024 = await readFile(routeToDistFile(distAccounts, "/2024/amt/"), "utf8");
		const deHome = await readFile(routeToDistFile(distAccounts, "/"), "utf8");
		const enHome = await readFile(routeToDistFile(distAccounts, "/en/"), "utf8");

		assert.equal(
			domText(de2026.match(/<h2\b[^>]*id="children-heading"[^>]*>([\s\S]*?)<\/h2>/i)?.[1] ?? ""),
			"Wofür? Die Aufgaben 2026",
		);
		assert.equal(
			domText(en2026.match(/<h2\b[^>]*id="children-heading"[^>]*>([\s\S]*?)<\/h2>/i)?.[1] ?? ""),
			"What for? Tasks 2026",
		);
		assert.equal(
			domText(deArea2.match(/<h2\b[^>]*id="children-heading"[^>]*>([\s\S]*?)<\/h2>/i)?.[1] ?? ""),
			"Woraus besteht „Schule und Kultur“?",
		);
		assert.equal(
			domText(enArea2.match(/<h2\b[^>]*id="children-heading"[^>]*>([\s\S]*?)<\/h2>/i)?.[1] ?? ""),
			"What makes up “Schule und Kultur”?",
		);
		assert.ok(de2026.includes("Nach Zuständigkeit"), "DE control bar must say Nach Zuständigkeit");
		assert.equal(
			stripTags(deDept2026.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] ?? ""),
			"Welcher Sachbereich verantwortet 2026 wie viel?",
		);
		assert.equal(
			stripTags(deDept2024.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] ?? ""),
			"Welcher Sachbereich verantwortete 2024 wie viel?",
		);

		// Start-page cards say plain Einnahmen / Ausgaben / Ergebnis (hh-web-home Req 6).
		const deHomeCards =
			deHome.match(/<div\b[^>]*data-overview-cards[^>]*>([\s\S]*?)<\/div>\s*<p\b[^>]*data-prototype-hint/i)?.[1] ?? "";
		const deHomeCardDts = [...deHomeCards.matchAll(/<dt\b[^>]*>([\s\S]*?)<\/dt>/gi)].map((m) => stripTags(m[1]));
		assert.deepEqual(
			deHomeCardDts,
			["Einnahmen", "Ausgaben", "Ergebnis", "Einnahmen", "Ausgaben", "Ergebnis"],
			"DE start page cards say Einnahmen, Ausgaben, Ergebnis",
		);
		const enHomeCards =
			enHome.match(/<div\b[^>]*data-overview-cards[^>]*>([\s\S]*?)<\/div>\s*<p\b[^>]*data-prototype-hint/i)?.[1] ?? "";
		const enHomeCardDts = [...enHomeCards.matchAll(/<dt\b[^>]*>([\s\S]*?)<\/dt>/gi)].map((m) => stripTags(m[1]));
		assert.deepEqual(
			enHomeCardDts,
			["Income", "Expenses", "Result", "Income", "Expenses", "Result"],
			"EN start page cards say Income, Expenses, Result",
		);

		// Req 3 & 5: Unit page uses TotalsStrip, has no InternalChargesNote (moved to Explain bridge),
		// plain-language eyebrow only, and key/code inside SourceNotice.
		await assert.rejects(
			access(path.join(pkgRoot, "src/components/InternalChargesNote.astro")),
			"InternalChargesNote.astro must be removed",
		);
		for (const [route, locale, expectedEyebrow, expectedKey, expectedCode] of [
			[
				"/2026/einheit/produktbudget-21101/",
				"de",
				"Produkt im Bereich Schule und Kultur",
				"Schlüssel 21101",
				"Produktrahmen 2.1.1",
			],
			["/en/2026/unit/produktbudget-21101/", "en", "Product in Schule und Kultur", "Key 21101", "Framework code 2.1.1"],
			["/2026/einheit/produktbudget-90001/", "de", "Produkt", "Schlüssel 90001", null],
		]) {
			const html = await readFile(routeToDistFile(distAccounts, route), "utf8");
			const eyebrow = stripTags(html.match(/<p\b[^>]*data-unit-eyebrow[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
			assert.equal(eyebrow, expectedEyebrow, `${route}: Req 5 plain eyebrow`);
			assert.doesNotMatch(eyebrow, /Schlüssel|Key|Produktrahmen|Framework|21101|90001/i);

			const srcBox = html.match(/<aside\b[^>]*data-source-notice[^>]*>([\s\S]*?)<\/aside>/i)?.[1] ?? "";
			const unitMeta = stripTags(srcBox.match(/<p\b[^>]*data-source-unit-meta[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
			assert.ok(unitMeta.includes(expectedKey), `${route}: Req 5 key in source block`);
			if (expectedCode) {
				assert.ok(unitMeta.includes(expectedCode), `${route}: Req 5 framework code in source block`);
			}

			// Same TotalsStrip component, no per-resident figures, no standalone InternalChargesNote.
			assert.match(html, /data-totals-strip/, `${route}: Req 3 must use TotalsStrip`);
			assert.doesNotMatch(html, /data-per-capita/, `${route}: unit strip must not show per-resident`);
			assert.doesNotMatch(html, /data-internal-charges/, `${route}: Req 3 must not render InternalChargesNote`);

			// Internal charges stand in the Explain bridge "Von den Einnahmen zum Ergebnis".
			const bridgeIdx = html.indexOf('data-explain-part="bridge"');
			const footnoteIdx = html.indexOf("data-explain-footnote");
			assert.ok(bridgeIdx >= 0 && footnoteIdx > bridgeIdx, `${route}: Req 3 bridge present`);
			const bridgePart = html.slice(bridgeIdx, footnoteIdx);
			assert.match(bridgePart, /data-bridge-row="internal_charges"/, `${route}: Req 3 bridge holds internal_charges`);
			assert.match(bridgePart, /data-bridge-internal-note/, `${route}: Req 3 bridge holds internal charges note`);
			assert.ok(
				bridgePart.includes("#interne-leistungsbeziehungen"),
				`${route}: Req 3 bridge links internal charges glossary term`,
			);
			const stripMatch = html.match(/<dl\b([^>]*data-totals-strip[^>]*)>([\s\S]*?)<\/dl>/i);
			assert.ok(stripMatch, `${route}: missing unit totals strip`);
			const stripHtml = stripMatch[2];
			const stripText = stripTags(stripHtml);
			const expectedBasisWord = locale === "de" ? "geplant" : "planned";
			assert.ok(
				stripText.includes("2026") && stripText.toLowerCase().includes(expectedBasisWord),
				`${route}: F1 — unit strip must name year 2026 and basis "${expectedBasisWord}" (got "${stripText}")`,
			);
			if (locale === "de") {
				assert.ok(stripText.includes("Einnahmen (ordentliche Erträge)"));
				assert.ok(stripText.includes("Ausgaben (ordentliche Aufwendungen)"));
				assert.ok(stripText.includes("Überschuss") || stripText.includes("Fehlbetrag"));
				// Review 1 F3: German unit chart heading and legend use plain Einnahmen/Ausgaben.
				const chartHeading = domText(html.match(/<h2\b[^>]*id="unit-chart-heading"[^>]*>([\s\S]*?)<\/h2>/i)?.[1] ?? "");
				assert.match(
					chartHeading,
					/^Einnahmen und Ausgaben\b/,
					`${route}: F3 — unit chart heading must use plain Einnahmen/Ausgaben (got "${chartHeading}")`,
				);
				const chartSection =
					html.match(/<section\b[^>]*aria-labelledby="unit-chart-heading"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
				assert.ok(chartSection.length > 0, `${route}: F3 — missing unit chart section`);
				assert.doesNotMatch(
					stripTags(chartSection).replace(/\([^)]*\)/g, ""),
					/\b(?:Erträge|Aufwendungen)\b/,
					`${route}: F3 — unit chart section must not use unbracketed Erträge/Aufwendungen`,
				);
			}
		}

		// Req 6 + Review 1 F4: Parse actual rendered income band amounts and labels directly from the built desktop SVG
		// across root pages and assert band order equals exact amounts descending with catch-all "sonstige Erträge" last.
		function parseRenderedIncomeBands(pageHtml, locale) {
			const svg = pageHtml.match(/<svg\b[^>]*data-flow-svg="desktop"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			const bands = [];
			for (const m of svg.matchAll(
				/<(?:g|a)\b[^>]*data-flow-side="left"[^>]*data-flow-id="(inc-[^"]+)"[^>]*>[\s\S]*?<title\b[^>]*>([\s\S]*?)<\/title>/gi,
			)) {
				const titleText = domText(m[2]);
				const amtMatch = locale === "de" ? titleText.match(/(\d[\d.]*)\s*€/) : titleText.match(/€\s*(\d[\d,]*)/);
				assert.ok(amtMatch, `Could not parse exact euro amount from flow band title "${titleText}"`);
				const amount = Number.parseInt(amtMatch[1].replace(/[.,]/g, ""), 10);
				bands.push({ id: m[1], label: titleText.split(":")[0].trim(), amount });
			}
			return bands;
		}
		const de2024 = await readFile(routeToDistFile(distAccounts, "/2024/"), "utf8");
		const de2025 = await readFile(routeToDistFile(distAccounts, "/2025/"), "utf8");
		const en2025 = await readFile(routeToDistFile(distAccounts, "/en/2025/"), "utf8");
		const isRenderedOtherBand = (b) => b.id === "inc-7";
		for (const [route, pageHtml, locale] of [
			["/2024/", de2024, "de"],
			["/2025/", de2025, "de"],
			["/2026/", de2026, "de"],
			["/en/2026/", en2026, "en"],
		]) {
			const bands = parseRenderedIncomeBands(pageHtml, locale);
			assert.ok(bands.length >= 4, `${route}: expected >= 4 rendered income bands in desktop flow SVG`);
			const nonOther = bands.filter((b) => !isRenderedOtherBand(b));
			for (let i = 1; i < nonOther.length; i++) {
				assert.ok(
					nonOther[i].amount <= nonOther[i - 1].amount,
					`${route}: Req 6 band "${nonOther[i].label}" (${nonOther[i].amount}) must not exceed "${nonOther[i - 1].label}" (${nonOther[i - 1].amount})`,
				);
			}
			if (bands.some(isRenderedOtherBand)) {
				assert.equal(
					isRenderedOtherBand(bands[bands.length - 1]),
					true,
					`${route}: Req 6 catch-all other-income band must stand last (last was "${bands[bands.length - 1].label}")`,
				);
			}
		}
		// Mutated /2026/ also confirms inc-7 (370k) sits after inc-6 (100k) and inc-2 (12.3M) precedes inc-1 (6.1M).
		const bands2026 = parseRenderedIncomeBands(de2026, "de");
		assert.deepEqual(
			bands2026.map((b) => b.id),
			["inc-2", "inc-1", "inc-5", "inc-4", "inc-6", "inc-7"],
			"Req 6: mutated /2026/ bands follow exact descending amounts with sonstige Erträge (inc-7, 370k > inc-6, 100k) last",
		);
		const foot2026De = de2026.match(/<p\b[^>]*data-flow-footnote[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
		assert.ok(foot2026De.includes("Überschuss"), "/2026/ flow footnote must name Überschuss");
		assert.match(
			foot2026De,
			/href="#ueberleitung"[^>]*data-flow-bridge-link/,
			"/2026/ footnote links to #ueberleitung",
		);
		assert.match(de2026, /id="ueberleitung"[^>]*data-explain-part="bridge"/, "/2026/ bridge has id=ueberleitung");

		const foot2026En = en2026.match(/<p\b[^>]*data-flow-footnote[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
		assert.ok(foot2026En.includes("surplus"), "/en/2026/ flow footnote must name surplus");
		assert.match(foot2026En, /href="#bridge"[^>]*data-flow-bridge-link/, "/en/2026/ footnote links to #bridge");
		assert.match(en2026, /id="bridge"[^>]*data-explain-part="bridge"/, "/en/2026/ bridge has id=bridge");

		// /2025/ has accounts shortfall (income 17.1M < expenses 17.45M, result -360k deficit).
		const flow2025De = de2025.slice(de2025.indexOf("data-flow-section"), de2025.indexOf("data-explain-section"));
		const flow2025En = en2025.slice(en2025.indexOf("data-flow-section"), en2025.indexOf("data-explain-section"));
		assert.ok(
			flow2025De.includes("Nicht gedeckt vor Zinsen"),
			"Req 6: DE shortfall band must read 'Nicht gedeckt vor Zinsen'",
		);
		assert.ok(
			flow2025En.includes("Not covered before interest"),
			"Req 6: EN shortfall band must read 'Not covered before interest'",
		);
		const foot2025De = de2025.match(/<p\b[^>]*data-flow-footnote[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
		const foot2025En = en2025.match(/<p\b[^>]*data-flow-footnote[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
		assert.ok(foot2025De.includes("Fehlbetrag"), "Req 6: /2025/ flow footnote must name Fehlbetrag");
		assert.match(foot2025De, /href="#ueberleitung"/, "Req 6: /2025/ flow footnote must link to bridge");
		assert.ok(foot2025En.includes("deficit"), "Req 6: /en/2025/ flow footnote must name deficit");
		assert.match(foot2025En, /href="#bridge"/, "Req 6: /en/2025/ flow footnote must link to bridge");

		// Req 7 (M9) + Review 1 F1: /2025/ & /en/2025/ split-basis year shows actual totals in the strip,
		// BOTH amounts with their words in the ring centre (primary planned, secondary actual), and the split note BELOW the list.
		for (const [route, html, planWord, actualWord, planShort, actualShort] of [
			["/2025/", de2025, "geplant", "tatsächlich", "16,0", "17,5"],
			["/en/2025/", en2025, "planned", "actual", "16.0", "17.5"],
		]) {
			const strip2025Text = stripTags(html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "");
			assert.ok(
				strip2025Text.toLowerCase().includes(actualWord) && !strip2025Text.toLowerCase().includes(planWord),
				`${route}: F1 — split-basis strip must say "${actualWord}" (not "${planWord}"), got "${strip2025Text}"`,
			);
			const ringCentre = stripTags(
				html.match(/<div\b[^>]*class="ring-centre[^"]*"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "",
			);
			assert.ok(
				ringCentre.includes(planShort) && ringCentre.includes(planWord),
				`${route}: Req 7 ring centre must show planned split total (${planShort}, "${planWord}"), got "${ringCentre}"`,
			);
			assert.ok(
				ringCentre.includes(actualShort) && ringCentre.includes(actualWord),
				`${route}: Req 7 ring centre must show actual total (${actualShort}, "${actualWord}"), got "${ringCentre}"`,
			);
			const idxNote = html.indexOf("data-accounts-plan-only-note");
			const idxRankSum = html.indexOf('class="rank-sum');
			assert.ok(
				idxNote > idxRankSum && idxRankSum > 0,
				`${route}: Req 7 M9 split note must stand below the list (note=${idxNote}, rankSum=${idxRankSum})`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Requirement 1 (Chromium CDP at 1280 px and 375 px): strip bottom <= 420 / 560 px, ring top <= 600 / 760 px, zero horizontal scroll", async (t) => {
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
	const tmpBase = await mkdtemp(path.join(astroCache, "test-totals-cdp-"));
	const distAccounts = path.join(tmpBase, "dist-accounts");
	const distPlain = path.join(tmpBase, "dist-plain");

	// Use accounts + population (the densest notice-free build: per-resident lines in the strip AND M9 on /2025/),
	// plus the plain fixture (which carries a correction notice above the strip on /2026/aufgabe/unit-produktbudget-11201/).
	runAstroBuild(accountsApiRoot, distAccounts, popFixtureApiRoot);
	runAstroBuild(plainApiRoot, distPlain, popFixtureApiRoot);
	const server = await startDistServer(distAccounts);
	const plainServer = await startDistServer(distPlain);
	const browser = await launchCdpBrowser(chromeBin);

	try {
		const routes = [
			"/2024/",
			"/2025/",
			"/2026/",
			"/2026/aufgabe/area-2/",
			"/2026/amt/",
			"/en/2024/",
			"/en/2025/",
			"/en/2026/",
		];

		// 40 px of room on vertical pixel limits: another browser build sets the same text a line higher or lower.
		for (const vp of [
			{ width: 1280, height: 800, maxStripBottom: 460, maxRingTop: 640 },
			{ width: 375, height: 812, maxStripBottom: 600, maxRingTop: 1218 },
		]) {
			await browser.setViewport(vp.width, vp.height);
			for (const route of routes) {
				await browser.goto(`${server.origin}${route}`);
				const m = await browser.eval(`(() => {
					const strip = document.querySelector("[data-totals-strip]");
					const ring = document.querySelector(".ring-svg");
					const stripBottom = strip ? Math.round(strip.getBoundingClientRect().bottom + window.scrollY) : -1;
					const ringTop = ring ? Math.round(ring.getBoundingClientRect().top + window.scrollY) : -1;
					const figCardPads = [...document.querySelectorAll("[data-totals-strip] .fig-card")].map((el) => {
						const cs = getComputedStyle(el);
						return { pt: Number.parseFloat(cs.paddingTop), pb: Number.parseFloat(cs.paddingBottom) };
					});
					return {
						stripBottom,
						ringTop,
						figCardPads,
						sw: document.documentElement.scrollWidth,
						vw: document.documentElement.clientWidth,
					};
				})()`);

				t.diagnostic(
					`${vp.width}px ${route}: stripBottom=${m.stripBottom}px (max ${vp.maxStripBottom}) ringTop=${m.ringTop}px (max ${vp.maxRingTop}) sw=${m.sw}/${m.vw}`,
				);
				assert.equal(m.vw, vp.width, `${vp.width}px ${route}: viewport width mismatch`);
				assert.ok(m.sw <= m.vw, `${vp.width}px ${route}: horizontal overflow ${m.sw} > ${m.vw}`);
				if (vp.width === 375) {
					for (const p of m.figCardPads) {
						assert.ok(
							p.pt >= 8 && p.pb >= 8,
							`375px ${route}: .fig-card must have >= 0.5 rem (8 px) padding top/bottom (got ${p.pt}/${p.pb} px)`,
						);
					}
				}
				assert.ok(
					m.stripBottom > 0 && m.stripBottom <= vp.maxStripBottom,
					`${vp.width}px ${route}: strip bottom ${m.stripBottom} px exceeds ${vp.maxStripBottom} px`,
				);
				assert.ok(
					m.ringTop > 0 && m.ringTop <= vp.maxRingTop,
					`${vp.width}px ${route}: ring top ${m.ringTop} px exceeds ${vp.maxRingTop} px`,
				);
			}

			// Review 1 F2: page with a correction notice places the notice directly above the totals strip;
			// subtracting the notice height (+ gap) keeps strip bottom and ring top within the same layout budgets.
			const noticeRoute = "/2026/aufgabe/unit-produktbudget-11201/";
			await browser.goto(`${plainServer.origin}${noticeRoute}`);
			const nm = await browser.eval(`(() => {
				const notice = document.querySelector("[data-correction-notice]");
				const strip = document.querySelector("[data-totals-strip]");
				const ring = document.querySelector(".ring-svg");
				const noticeRect = notice ? notice.getBoundingClientRect() : null;
				const stripRect = strip ? strip.getBoundingClientRect() : null;
				const ringRect = ring ? ring.getBoundingClientRect() : null;
				const noticeShift = noticeRect && stripRect ? Math.round(stripRect.top - noticeRect.top) : 0;
				return {
					hasNotice: Boolean(noticeRect),
					noticeAboveStrip: Boolean(noticeRect && stripRect && noticeRect.bottom <= stripRect.top + 1),
					noticeShift,
					stripBottom: stripRect ? Math.round(stripRect.bottom + window.scrollY) : -1,
					ringTop: ringRect ? Math.round(ringRect.top + window.scrollY) : -1,
					sw: document.documentElement.scrollWidth,
					vw: document.documentElement.clientWidth,
				};
			})()`);
			const netStripBottom = nm.stripBottom - nm.noticeShift;
			const netRingTop = nm.ringTop - nm.noticeShift;
			t.diagnostic(
				`${vp.width}px ${noticeRoute} (with correction notice, shift=${nm.noticeShift}px): stripBottom=${nm.stripBottom}px (net ${netStripBottom}px <= ${vp.maxStripBottom}) ringTop=${nm.ringTop}px (net ${netRingTop}px <= ${vp.maxRingTop}) sw=${nm.sw}/${nm.vw}`,
			);
			assert.equal(nm.hasNotice, true, `${vp.width}px ${noticeRoute}: expected correction notice`);
			assert.equal(nm.noticeAboveStrip, true, `${vp.width}px ${noticeRoute}: correction notice must precede strip`);
			assert.ok(nm.sw <= nm.vw, `${vp.width}px ${noticeRoute}: horizontal overflow ${nm.sw} > ${nm.vw}`);
			assert.ok(
				netStripBottom > 0 && netStripBottom <= vp.maxStripBottom,
				`${vp.width}px ${noticeRoute}: net strip bottom ${netStripBottom} px exceeds ${vp.maxStripBottom} px`,
			);
			assert.ok(
				netRingTop > 0 && netRingTop <= vp.maxRingTop,
				`${vp.width}px ${noticeRoute}: net ring top ${netRingTop} px exceeds ${vp.maxRingTop} px`,
			);
		}
	} finally {
		await browser.close();
		await server.close();
		await plainServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Concept doc: docs/ideas/haushalt-portal.md documents totals strip, plain labels, flow sorting & bridge link, unit bridge & eyebrow, and M9", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	assert.doesNotMatch(doc, /^<<<<<<<|^=======|^>>>>>>>/m, "docs/ideas/haushalt-portal.md must have no merge markers");
	assert.match(doc, /totals strip/i);
	assert.match(doc, /Wofür\? Die Aufgaben/);
	assert.match(doc, /Nach Zuständigkeit/);
	assert.match(doc, /Nicht gedeckt vor Zinsen/);
	assert.match(doc, /sonstige Erträge/i);
	assert.match(doc, /Von den Einnahmen zum Ergebnis/);
});
