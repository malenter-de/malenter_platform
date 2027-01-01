// Fast unit tests for hh-ui-leftovers (Brief items 3, 4, 6 and open findings).

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import {
	buildHtaccessRules,
	evaluateHtaccessHeaders,
	parseLatestRewritesFromHtaccess,
	resolveLatestRewrite,
	writeLiveBuildArtifacts,
} from "../scripts/live-build.mjs";
import { de } from "../src/copy/de.ts";
import { briefTopicRoute } from "../src/i18n/routes.ts";
import { prepareAccountsKindExplorer } from "../src/lib/accounts-items.ts";
import { loadPortalConfigSync } from "../src/lib/api/instance.ts";
import { buildAskAiPrompt, buildExampleQuestionPrompt, MAX_ASK_AI_PROMPT_CHARS } from "../src/lib/ask-ai.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { MAX_BRIEF_HEAD_CHARS, renderCompactBriefs } from "../src/lib/compact-brief.ts";
import { prepareIncomeKindExplorer } from "../src/lib/income.ts";
import { prepareQuestionsPageModel, validateQuestionsConfig } from "../src/lib/questions.ts";
import { buildRingAnswerSentence } from "../src/lib/ring-answer.ts";
import { annotateTextWithTerms, createSectionTermTracker } from "../src/lib/terms.ts";
import { buildEuroBarYTicks, prepareTopicAccountExplorer, prepareTopicExplorer } from "../src/lib/topics.ts";
import {
	assignRingShortLabels,
	prepareLevelExplorer,
	shortenRingLabel,
	tellApartByUnit,
} from "../src/lib/view-helpers.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

async function compileSvelteToDataUrl(filePath, extraRewrites = {}) {
	const source = await readFile(filePath, "utf8");
	const compiled = compile(source, { filename: filePath, generate: "server", css: "injected" });
	let code = compiled.js.code;
	code = code.replace(/(from\s+)["'](\.[^"']+\.ts)["']/g, (_, from, relSpec) => {
		const target = path.resolve(path.dirname(filePath), relSpec);
		return `${from}${JSON.stringify(pathToFileURL(target).href)}`;
	});
	const replacements = {
		"svelte/internal/server": import.meta.resolve("svelte/internal/server"),
		...extraRewrites,
	};
	for (const [spec, resolved] of Object.entries(replacements)) {
		code = code.replaceAll(`'${spec}'`, JSON.stringify(resolved)).replaceAll(`"${spec}"`, JSON.stringify(resolved));
	}
	return `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
}

test("Brief 3 (unit): annotateTextWithTerms binds adjacent brackets and sentence punctuation to the Term popover", async () => {
	const tracker = createSectionTermTracker("de", "punct-test");
	const segs = annotateTextWithTerms(
		"Größter Posten: Personal (71 % von 2,8 Mio. €, 2024, vorläufiges Ergebnis).",
		tracker,
	);
	const termSeg = segs.find((s) => s.kind === "term");
	assert.ok(termSeg, "expected vorlaeufiges-ergebnis term");
	assert.equal(termSeg.term.label, "vorläufiges Ergebnis", "button label stays clean without punctuation");
	assert.equal(termSeg.term.trailingPunct, ").", "closing bracket and full stop must bind to the term");

	const rebuilt = segs
		.map((s) =>
			s.kind === "text" ? s.value : `${s.term.leadingPunct ?? ""}${s.term.label}${s.term.trailingPunct ?? ""}`,
		)
		.join("");
	assert.equal(rebuilt, "Größter Posten: Personal (71 % von 2,8 Mio. €, 2024, vorläufiges Ergebnis).");

	// Leading opening bracket and trailing comma/period also bind to their term.
	const segs2 = annotateTextWithTerms("Im (Ergebnisplan), siehe Aufwendungen.", tracker);
	const planTerm = segs2.find((s) => s.kind === "term" && s.term.termId === "ergebnisplan");
	const expTerm = segs2.find((s) => s.kind === "term" && s.term.termId === "aufwendungen");
	assert.ok(planTerm && expTerm);
	assert.equal(planTerm.term.leadingPunct, "(");
	assert.equal(planTerm.term.trailingPunct, "),");
	assert.equal(expTerm.term.trailingPunct, ".");

	// Ring answer runs preserve the bound punctuation on the term run.
	const answer = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2024,
		isActual: true,
		isProvisional: true,
		measure: "expenses",
		total: 2_800_000,
		parts: [
			{ label: "Personal", amount: 2_000_000, share: 2 / 2.8 },
			{ label: "Sachkosten", amount: 800_000, share: 0.8 / 2.8 },
		],
		termSectionPrefix: "ring-punct",
	});
	const provRun = answer.runs.find((r) => r.term?.termId === "vorlaeufiges-ergebnis");
	assert.ok(provRun?.term, "ring answer should carry vorlaeufiges-ergebnis term");
	assert.equal(provRun.term.trailingPunct, ").");

	// Rendered Term.svelte keeps the trailing punctuation inside the non-breaking .term-inline wrapper,
	// outside the button label so the accessible name stays clean.
	const termUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/Term.svelte"));
	const Term = (await import(termUrl)).default;
	const { body } = render(Term, { props: { data: termSeg.term } });
	assert.match(body, /class="term-punct-wrap/, "Term with punctuation must render .term-punct-wrap");
	assert.match(
		body,
		/<span class="term-punct[^"]*">\)\.<\/span>/,
		"trailing punctuation renders inside .term-punct-wrap",
	);
	assert.match(body, />vorläufiges Ergebnis<\/button>/, "button text stays clean without whitespace or punctuation");
});

test("Brief 4 (unit): ring and topic labels use two-line room before cutting and keep distinguishing parts", async () => {
	// 1. Names that fit comfortably in 2 lines beside the desktop ring must not be cut to "…".
	assert.equal(shortenRingLabel("Allgemeine Finanzwirtschaft"), "Allgemeine Finanzwirtschaft");
	assert.equal(shortenRingLabel("Sachbereich 3 – Bauen und Umwelt"), "Sachbereich 3 – Bauen und Umwelt");
	assert.equal(shortenRingLabel("Tageseinrichtungen für Kinder"), "Tageseinrichtungen für Kinder");
	assert.equal(shortenRingLabel("Steuern, allgemeine Zuweisungen"), "Steuern, allgemeine Zuweisungen");

	// 2. assignRingShortLabels strips standalone parentheticals and preserves colliding parentheticals
	// without pre-cutting against a fixed character cap (L1 / F3).
	assert.deepEqual(
		assignRingShortLabels([
			"Abschreibungen (Wertverlust von Gebäuden)",
			"Strandbad am Dieksee (Gebäude)",
			"Strandbad am Dieksee (Gesundheit und Sport)",
		]),
		["Abschreibungen", "Strandbad am Dieksee (Gebäude)", "Strandbad am Dieksee (Gesundheit und Sport)"],
	);
	const longPair = [
		"Kinder- und Jugendbetreuung sowie frühkindliche Förderung im Ortsteil Nord",
		"Kinder- und Jugendbetreuung sowie frühkindliche Förderung im Ortsteil Süd",
	];

	// 3. Topic explorer ring labels use the same room-first whole-word rule (no mid-word "…").
	const fakeTopic = {
		id: "kitas-test",
		name_de: "Kitas und Finanzen",
		name_en: "Daycare and finances",
		description_de: "",
		description_en: "",
		measure: "expenses",
		synonyms_de: [],
		synonyms_en: [],
		codes: [],
		unit_names: [],
		years: [],
	};
	const fakeYear = {
		fiscal_year: 2026,
		has_page: true,
		amount_eur: 1_000_000,
		own_income_eur: 0,
		subsidy_eur: 1_000_000,
		unit_total_eur: 1_000_000,
		figure_kind: "plan",
		parts: [
			{
				id: "p1",
				kind: "unit",
				label: "Tageseinrichtungen für Kinder",
				code: "3.6.5",
				slug: "u1",
				expenses_eur: 500_000,
				income_eur: 0,
			},
			{
				id: "p2",
				kind: "unit",
				label: "Allgemeine Finanzwirtschaft",
				code: "6.1.1",
				slug: "u2",
				expenses_eur: 300_000,
				income_eur: 0,
			},
			{
				id: "p3",
				kind: "unit",
				label: longPair[0],
				code: "3.6.6",
				slug: "u3",
				expenses_eur: 100_000,
				income_eur: 0,
			},
			{
				id: "p4",
				kind: "unit",
				label: longPair[1],
				code: "3.6.7",
				slug: "u4",
				expenses_eur: 100_000,
				income_eur: 0,
			},
		],
		accounts: null,
	};
	const topicExp = prepareTopicExplorer(fakeTopic, fakeYear, null, 2026, "de", false);
	assert.equal(topicExp.segments[0].shortLabel, "Tageseinrichtungen für Kinder");
	assert.equal(topicExp.segments[1].shortLabel, "Allgemeine Finanzwirtschaft");
	assert.notEqual(topicExp.segments[2].shortLabel, topicExp.segments[3].shortLabel);
	assert.ok(topicExp.segments[2].shortLabel.includes("Nord"));
	assert.ok(topicExp.segments[3].shortLabel.includes("Süd"));
	assert.equal(topicExp.rows[2].label, longPair[0], "full name stays in the list");
	assert.equal(topicExp.rows[3].label, longPair[1], "full name stays in the list");

	// Topic account explorer also avoids premature 24-char mid-word cuts.
	const accExp = prepareTopicAccountExplorer({
		topic: fakeTopic,
		accounts: {
			mode: "items",
			total_eur: 1_000_000,
			original_total_eur: null,
			entries: [
				{
					id: "a1",
					item: "401100",
					label: "Allgemeine Schlüsselzuweisungen",
					display_label: "Allgemeine Schlüsselzuweisungen",
					label_truncated: false,
					amount_eur: 600_000,
					is_other_group: false,
					grouped_count: 1,
					is_row_fallback: false,
				},
				{
					id: "a2",
					item: "401200",
					label: "Steuern, allgemeine Zuweisungen",
					display_label: "Steuern, allgemeine Zuweisungen",
					label_truncated: false,
					amount_eur: 400_000,
					is_other_group: false,
					grouped_count: 1,
					is_row_fallback: false,
				},
			],
			sources: [],
		},
		baseColorSlot: "1",
		fiscalYear: 2026,
		locale: "de",
		isActual: false,
		isProvisional: false,
	});
	assert.equal(accExp.segments[0].shortLabel, "Allgemeine Schlüsselzuweisungen");
	assert.equal(accExp.segments[1].shortLabel, "Steuern, allgemeine Zuweisungen");

	// 4. SSR LevelExplorer renders multi-line full labels for 27-32 char names and distinct labels for 75-char pairs.
	const termUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/Term.svelte"));
	const perResUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/PerResidentAmount.svelte"));
	const barRowUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/BarRow.svelte"), {
		"d3-scale": import.meta.resolve("d3-scale"),
		"./Term.svelte": termUrl,
	});
	const levelExplorerUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/LevelExplorer.svelte"), {
		"d3-shape": import.meta.resolve("d3-shape"),
		"./BarRow.svelte": barRowUrl,
		"./PerResidentAmount.svelte": perResUrl,
		"./Term.svelte": termUrl,
	});
	const LevelExplorer = (await import(levelExplorerUrl)).default;
	const testLabels = ["Sachbereich 3 – Bauen und Umwelt", "Allgemeine Finanzwirtschaft", longPair[0], longPair[1]];
	const release = { label: "2026-01-15", released_at: "2026-01-15", licence: "CC-BY-4.0" };
	const area = { ars: "999990000000", name: "Musterstadt" };
	const b4Idx = indexLensTree({
		release,
		area,
		plan_year: 2026,
		lens: "task",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 1_000_000, result: -1_000_000 }],
			},
			...testLabels.map((label, i) => ({
				id: `b4-${i}`,
				parent: "root",
				kind: "area",
				label,
				code: String(i + 1),
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 250_000, result: -250_000 }],
			})),
		],
	});
	const b4Prepared = prepareLevelExplorer(b4Idx, b4Idx.root, "de", 2026, "task", {
		fiscalYear: 2026,
		role: "plan",
	});
	const { body: ringHtml } = render(LevelExplorer, {
		props: {
			pictureSwitchLegend: "Darstellung",
			pictureRingLabel: "Kreis",
			pictureBarsLabel: "Balken",
			centreAmountShort: "1,0 Mio. €",
			centreAmountExact: "1.000.000 €",
			centreLabel: "Ausgaben",
			sumSummaryPrefix: "Summe:",
			sumSummaryAmount: "1,0 Mio. €",
			sumSummaryDetail: "genau 1.000.000 €",
			rows: b4Prepared.rows,
			segments: b4Prepared.segments,
		},
	});
	const desktopMatch = ringHtml.match(/<svg class="ring-svg ring-svg-desktop[\s\S]*?<\/svg>/);
	assert.ok(desktopMatch, "expected desktop ring SVG");
	const desktopLabels = [
		...desktopMatch[0].matchAll(/<text\b[^>]*data-ring-label="full"[^>]*>([\s\S]*?)<\/text>/gi),
	].map((m) =>
		[...m[1].matchAll(/<tspan\b[^>]*class="ring-label-name[^"]*"[^>]*>([\s\S]*?)<\/tspan>/gi)]
			.map((t) => t[1].replace(/<[^>]+>/g, "").trim())
			.join(" "),
	);
	assert.equal(
		desktopLabels.length,
		4,
		`all 4 large segments must keep text labels, got ${JSON.stringify(desktopLabels)}`,
	);
	assert.ok(
		desktopLabels.some((l) => l.includes("Sachbereich 3") && l.includes("Bauen und Umwelt") && !l.includes("…")),
		`Sachbereich 3 – Bauen und Umwelt must not be cut: ${JSON.stringify(desktopLabels)}`,
	);
	assert.ok(
		desktopLabels.some((l) => l.includes("Allgemeine") && l.includes("Finanzwirtschaft") && !l.includes("…")),
		`Allgemeine Finanzwirtschaft must not be cut: ${JSON.stringify(desktopLabels)}`,
	);
	assert.equal(
		new Set(desktopLabels).size,
		4,
		`ring labels must be pairwise distinct: ${JSON.stringify(desktopLabels)}`,
	);
	// Full names remain in accessible <title> elements and in the list.
	for (const fullName of testLabels) {
		assert.ok(ringHtml.includes(fullName), `full name "${fullName}" must remain in list and <title>`);
	}
});

test("Brief 6 (unit): development per-resident panel titles write both forms out and wrap in narrow HistoryChart", async () => {
	assert.equal(de.development.q1PanelPerResident, "Je Einwohnerin und Einwohner");
	assert.equal(de.development.q4PanelPerResident, "Je Einwohnerin und Einwohner");
	assert.equal(
		JSON.stringify(de).includes("Einwohner/in"),
		false,
		"de.ts must not contain slashed Einwohner/in anywhere",
	);

	// Verify narrow HistoryChart wraps long panel title across multiple <tspan> lines.
	const labelRowsUrl = await import.meta.resolve("../src/lib/label-rows.ts");
	const historyChartUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/HistoryChart.svelte"), {
		"d3-scale": import.meta.resolve("d3-scale"),
		"d3-shape": import.meta.resolve("d3-shape"),
		"../lib/label-rows.ts": labelRowsUrl,
	});
	const HistoryChart = (await import(historyChartUrl)).default;
	const { body } = render(HistoryChart, {
		props: {
			idPrefix: "test-hist",
			model: {
				captionTitle: "Schulden (2020–2024)",
				altSentence: "Schuldenverlauf.",
				years: [2020, 2021, 2022, 2023, 2024],
				breakNotes: [],
				panels: [
					{
						id: "total",
						title: "Gesamt",
						yTicks: [
							{ value: 0, label: "0 €" },
							{ value: 1000, label: "1.000 €" },
						],
						breaks: [],
						gapYears: [],
						gapRange: null,
						series: [],
					},
					{
						id: "per-resident",
						title: "Je Einwohnerin und Einwohner",
						yTicks: [
							{ value: 0, label: "0 €" },
							{ value: 500, label: "500 €" },
						],
						breaks: [],
						gapYears: [],
						gapRange: null,
						series: [],
					},
				],
			},
			fixedWidth: 680,
			fixedPadLeft: 92,
			fixedPadRight: 28,
			breakLegendLabel: "Bruch",
			planLegendLabel: "Plan",
			accountsLegendLabel: "Jahresabschluss",
			missingGapWord: "fehlt",
		},
	});
	const narrowMatch = body.match(/<svg class="history-svg-narrow[\s\S]*?<\/svg>/);
	assert.ok(narrowMatch, "expected narrow HistoryChart SVG");
	const perResTitle = [
		...narrowMatch[0].matchAll(/<text\b[^>]*class="panel-title[^"]*"[^>]*>([\s\S]*?)<\/text>/gi),
	].find((m) => m[1].includes("Einwohnerin"));
	assert.ok(perResTitle, "expected wrapped per-resident panel title in narrow SVG");
	const tspans = [...perResTitle[1].matchAll(/<tspan\b/gi)];
	assert.ok(tspans.length >= 2, `expected multi-line <tspan> wrap for long panel title, got: ${perResTitle[1]}`);
});

test("hh-questions F3 (unit): buildEuroBarYTicks never repeats a tick label on small euro ranges", () => {
	for (const locale of ["de", "en"]) {
		for (const amount of [0, 0.4, 1, 2, -1]) {
			const ticks = buildEuroBarYTicks(
				[{ year: 2026, present: true, actualExpenses: amount, plannedExpenses: null }],
				locale,
			);
			const labels = ticks.map((t) => t.label);
			assert.equal(
				new Set(labels).size,
				labels.length,
				`${locale} amount=${amount}: duplicate tick labels ${JSON.stringify(labels)}`,
			);
		}
	}
});

test("hh-questions-2 F3, F5, F6a, F6b (unit): Q8 trade-tax-only latest, Q10 accounts staff + dynamic question, featured-year config validation", async () => {
	const fixtureApi = path.join(pkgRoot, "tests/fixture/api");
	const budget = JSON.parse(await readFile(path.join(fixtureApi, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(await readFile(path.join(fixtureApi, "v1/budget/999990000000/documents.json"), "utf8"));
	const plan2026 = JSON.parse(await readFile(path.join(fixtureApi, "v1/budget/999990000000/plans/2026.json"), "utf8"));
	const task2026 = JSON.parse(
		await readFile(path.join(fixtureApi, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const taskIndex = indexLensTree(task2026);
	const baseStats = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/finanzstatistik/api/v1/finance-stats/999990000000.json"), "utf8"),
	);

	// F3: trade_tax_rate ends in 2025, property_tax_b_rate ended in 2024 with a 2023 rise.
	// When latest.rates has only trade_tax_rate, Q8 must NOT ask "Warum steigt die Grundsteuer" under a trade-tax headline.
	const tradeOnlyStats = structuredClone(baseStats);
	tradeOnlyStats.history.tax_rates.latest = {
		fiscal_year: 2025,
		source_kind: "official_stats",
		primary_property_tax_subject: "property_tax_b_rate",
		rates: [
			{
				subject: "trade_tax_rate",
				label_de: "Hebesatz Gewerbesteuer",
				label_en: "Trade tax assessment rate",
				value_exact: "400",
			},
		],
	};
	for (const locale of ["de", "en"]) {
		const q8 = prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: taskIndex,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats: tradeOnlyStats,
			topics: [],
			questionsConfig: {},
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		}).items.find((it) => it.id === "grundsteuer-hebesaetze");
		assert.ok(q8, `${locale}: expected Q8 item`);
		assert.doesNotMatch(
			q8.question,
			locale === "de" ? /steigt/i : /rising/i,
			`F3 (${locale}): trade-tax-only latest row must not use Grundsteuer rise question: "${q8.question}"`,
		);
		assert.doesNotMatch(
			q8.body,
			/2023/,
			`F3 (${locale}): trade-tax-only latest row must not cite 2023 property-tax rise: "${q8.body}"`,
		);
	}

	// F5: Q10 extracts whole-budget staff from featuredAccounts when the featured year has annual accounts.
	const accountsBudget = structuredClone(budget);
	const featuredEntry = accountsBudget.years.find((y) => y.fiscal_year === 2026);
	assert.ok(featuredEntry);
	featuredEntry.accounts = {
		fiscal_year: 2026,
		document_sha256: "a".repeat(64),
		totals: { income: 20_000_000, expenses: 19_000_000, result: 1_000_000 },
	};
	const fakeAccounts = {
		fiscal_year: 2026,
		columns: [{ column: 1, fiscal_year: 2026, role: "actual", unfilled: false }],
		result: [
			{
				row: 11,
				subrow: null,
				block: "ordinary_expenses",
				slug_en: "staff",
				label: "Personalaufwendungen",
				amounts: [7_770_000],
			},
		],
		financial: [],
		checks: { previous_year: null },
		document: {
			sha256: "a".repeat(64),
			title: "Jahresabschluss 2026",
			pages: 40,
			official_url: "https://example.invalid/ja2026.pdf",
		},
	};
	const adminQuestionTargets = [
		{
			slot: "administration",
			codes: ["1.1"],
			years: [
				{
					fiscal_year: 2026,
					source_plan_year: 2026,
					source_role: "plan",
					expenses_eur: 6_600_000,
					own_income_eur: 0,
					subsidy_eur: 6_600_000,
					parts: [],
					top_unit_id: null,
					top_node_id: "group-1-1",
				},
			],
		},
	];
	for (const locale of ["de", "en"]) {
		const q10Acc = prepareQuestionsPageModel({
			locale,
			budget: accountsBudget,
			documents,
			featuredPlan: plan2026,
			featuredTaskIndex: taskIndex,
			featuredAccounts: fakeAccounts,
			generalFinanceDetails: new Map(),
			financeStats: null,
			topics: [],
			questionsConfig: { administration: { codes: ["1.1"] } },
			questionTargets: adminQuestionTargets,
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		}).items.find((it) => it.id === "verwaltung-personal");
		assert.ok(q10Acc, `${locale}: expected Q10 with featuredAccounts`);
		const normFig = q10Acc.figure.replace(/\u00a0/g, " ");
		assert.ok(
			normFig.includes(locale === "de" ? "7,8 Mio. €" : "€7.8 million"),
			`F5 (${locale}): expected accounts staff amount 7.8M in Q10 figure, got "${normFig}"`,
		);
		// F6a: when only administration + staff resolved (no council), question must NOT name Gemeindevertretung/council.
		assert.doesNotMatch(
			q10Acc.question,
			locale === "de" ? /Gemeindevertretung/i : /council/i,
			`F6a (${locale}): Q10 without council must not name council in question: "${q10Acc.question}"`,
		);
		assert.match(
			q10Acc.question,
			locale === "de" ? /Verwaltung.*Personal/i : /administration.*staff/i,
			`F6a (${locale}): Q10 should name present parts, got "${q10Acc.question}"`,
		);
	}

	// F6a: administration alone (no staff, no council) names only administration.
	const planNoStaff = structuredClone(plan2026);
	planNoStaff.expense_kinds = [];
	const taskNoStaff = structuredClone(task2026);
	const rootNode = taskNoStaff.nodes.find((n) => n.kind === "root");
	if (rootNode) {
		rootNode.kinds = [];
	}
	const noStaffIndex = indexLensTree(taskNoStaff);
	for (const locale of ["de", "en"]) {
		const q10AdminOnly = prepareQuestionsPageModel({
			locale,
			budget,
			documents,
			featuredPlan: planNoStaff,
			featuredTaskIndex: noStaffIndex,
			featuredAccounts: null,
			generalFinanceDetails: new Map(),
			financeStats: null,
			topics: [],
			questionsConfig: { administration: { codes: ["1.1"] } },
			questionTargets: adminQuestionTargets,
			taxOverview: null,
			areasEn: null,
			supplementedYear: null,
		}).items.find((it) => it.id === "verwaltung-personal");
		assert.ok(q10AdminOnly, `${locale}: expected Q10 admin-only`);
		assert.doesNotMatch(q10AdminOnly.question, /Gemeindevertretung|Personal|council|staff/i);
	}

	// F6b: validateQuestionsConfig names a code matching only an older plan year when absent in the featured plan year.
	const oldOnlyTask = structuredClone(task2026);
	oldOnlyTask.nodes.push({
		id: "group-old-only",
		kind: "group",
		code: "9.9.9",
		label: "Alter Bereich",
		parent: "area-1",
		figures: [{ fiscal_year: 2025, role: "plan", expenses: 100_000, income: 0, result: -100_000 }],
	});
	const treesByYear = new Map([
		[2025, indexLensTree(oldOnlyTask)],
		[2026, taskIndex],
	]);
	// Review 4 F4: a new year without the data must not stop the build; the answer is left out and named.
	const warningsOf = (run) => {
		const seen = [];
		const original = console.warn;
		console.warn = (...args) => seen.push(args.join(" "));
		try {
			run();
		} finally {
			console.warn = original;
		}
		return seen.join("\n");
	};
	const featured = { fiscalYear: 2026, planYear: 2026 };
	const council = { council: { codes: ["9.9.9"] } };
	const targets = [{ slot: "council", codes: ["9.9.9"] }];
	assert.match(
		warningsOf(() => validateQuestionsConfig(council, [], treesByYear, targets, featured)),
		/\[questions\]\.council.*featured plan 2026/,
		"F6b: a code present only in an older plan is named",
	);
	assert.throws(
		() => validateQuestionsConfig(council, [], new Map([[2026, taskIndex]]), targets, featured),
		/\[questions\]\.council/,
		"a code in no plan at all stays an error",
	);

	// Review 1 L4: topic variant of validateQuestionsConfig leaves out a topic with has_page only in an older year.
	const oldOnlyTopic = {
		id: "old-fire",
		name_de: "Feuerwehr",
		name_en: "Fire brigade",
		description_de: "",
		description_en: "",
		measure: "expenses",
		items: [],
		core_series: null,
		synonyms_de: [],
		synonyms_en: [],
		codes: ["1.2.6"],
		unit_names: [],
		years: [
			{ fiscal_year: 2025, has_page: true, parts: [] },
			{ fiscal_year: 2026, has_page: false, parts: [] },
		],
	};
	assert.match(
		warningsOf(() =>
			validateQuestionsConfig({ fire: { topic: "old-fire" } }, [oldOnlyTopic], treesByYear, [], featured),
		),
		/\[questions\]\.fire.*featured year 2026/,
		"L4: a topic with has_page only in an older year is named",
	);
});

test("hh-arch-portal L4 (unit): importing routes.ts without a valid [portal] instance config throws naming [portal]", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "hh-routes-portal-"));
	try {
		// 1. Direct loadPortalConfigSync without module-dir fallback from an empty dir throws naming [portal].
		assert.throws(
			() => loadPortalConfigSync({ cwd: tmpDir, searchModuleDir: false }),
			/\[portal\]|instance\.toml/i,
			"loadPortalConfigSync from an empty dir without module-dir fallback must fail loudly",
		);

		// 2. Importing src/i18n/routes.ts in a fresh subprocess from cwd=/tmp with HAUSHALT_API_DIR unset
		//    and an instance.toml lacking [portal] must fail loudly naming [portal].
		const bareInst = path.join(tmpDir, "instance.toml");
		await writeFile(bareInst, '[area]\nars = "999990000000"\nname = "Musterstadt"\n', "utf8");
		const routesUrl = pathToFileURL(path.join(pkgRoot, "src/i18n/routes.ts")).href;
		const env = { ...process.env, HAUSHALT_INSTANCE_FILE: bareInst };
		delete env.HAUSHALT_API_DIR;
		delete env.HAUSHALT_ARS;
		const res = spawnSync(
			process.execPath,
			["--input-type=module", "-e", `await import(${JSON.stringify(routesUrl)});`],
			{
				cwd: os.tmpdir(),
				env,
				encoding: "utf8",
			},
		);
		assert.notEqual(res.status, 0, "importing routes.ts without [portal] must exit non-zero");
		assert.match(
			`${res.stdout}\n${res.stderr}`,
			/\[portal\]/,
			`import failure must name [portal], got:\n${res.stderr}`,
		);
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});

function buildMinimalCompactBriefInputs({ areaNames, topics, includeIncomeAndRates = false } = {}) {
	const ars = "999990000077";
	const area = { ars, name: "Musterstadt" };
	const release = { label: "2026-12-22.1", released_at: "2026-12-22T10:00:00Z", licence: "CC-BY-4.0" };
	const doc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026 der Gemeinde Musterstadt",
		official_url: "https://example.invalid/haushalt-2026.pdf",
		sha256: "b".repeat(64),
		pages: 320,
		fetched_at: "2026-01-10T00:00:00Z",
	};
	const names = areaNames ?? ["Innere Verwaltung", "Schule und Wissenschaft"];
	const nodes = [
		{
			id: "root",
			kind: "root",
			code: "",
			label: "Gesamthaushalt",
			parent: null,
			figures: [{ fiscal_year: 2026, role: "plan", expenses: 12_000_000, income: 11_500_000, result: -500_000 }],
			financial: [{ fiscal_year: 2026, role: "plan", investing_out: 800_000, borrowing: 0, repayment: 100_000 }],
		},
	];
	for (let a = 0; a < names.length; a += 1) {
		const areaId = `area-${a + 1}`;
		const pgId = `pg-${a + 1}`;
		nodes.push(
			{
				id: areaId,
				kind: "area",
				code: String(a + 1),
				label: names[a],
				parent: "root",
				figures: [{ fiscal_year: 2026, role: "plan", expenses: 2_000_000, income: 500_000, result: -1_500_000 }],
			},
			{
				id: pgId,
				kind: "group",
				code: `${a + 1}.1`,
				label: `Produktgruppe ${a + 1}.1`,
				parent: areaId,
				figures: [{ fiscal_year: 2026, role: "plan", expenses: 2_000_000, income: 500_000, result: -1_500_000 }],
			},
		);
		for (let u = 1; u <= 6; u += 1) {
			const code = `${a + 1}110${u}`;
			nodes.push({
				id: `u-${a + 1}-${u}`,
				kind: "unit",
				code,
				label: `Einrichtung ${a + 1}.${u}`,
				parent: pgId,
				unit: { slug: `produktbudget-${code}`, name: `Einrichtung ${a + 1}.${u}`, product_code: code },
				figures: [{ fiscal_year: 2026, role: "plan", expenses: 300_000 + u * 1_000, income: 50_000, result: -250_000 }],
			});
		}
	}
	const taskIndex = indexLensTree({
		area,
		release,
		plan_year: 2026,
		lens: "task",
		columns: [{ fiscal_year: 2026, role: "plan", source: { kind: "budget_plan", plan_year: 2026 } }],
		nodes,
	});
	const budget = {
		area,
		release,
		plans: [{ plan_year: 2026, document: doc, supplements: [], columns: [{ fiscal_year: 2026, role: "plan" }] }],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: {
					plan_year: 2026,
					role: "plan",
					totals: { income: 11_500_000, expenses: 12_000_000, result: -500_000 },
				},
				planned: {
					plan_year: 2026,
					role: "plan",
					totals: { income: 11_500_000, expenses: 12_000_000, result: -500_000 },
				},
				accounts: null,
			},
		],
	};
	const incomeByYear = new Map();
	let financeStats = null;
	if (includeIncomeAndRates) {
		incomeByYear.set(2026, {
			area,
			release,
			fiscal_year: 2026,
			default: {
				source_basis: "plan",
				figure_kind: "plan",
				kinds: [
					{
						row: 1,
						slug_de: "steuern",
						slug_en: "taxes",
						label: "Steuern und ähnliche Abgaben",
						amount_eur: 8_200_000,
						plan_amount_eur: 8_200_000,
						has_drilldown: true,
						check: {
							status: "ok",
							accounts_sum_eur: 8_200_000,
							printed_row_eur: 8_200_000,
							gap_eur: 0,
							unreported_count: 0,
						},
						accounts: [
							{
								item: "4011000",
								label: "Grundsteuer A (land- und forstwirtschaftliche Betriebe)",
								amount_eur: 180_000,
								is_row_fallback: false,
							},
							{
								item: "4012000",
								label: "Grundsteuer B (bebaute und bebaubare Grundstücke)",
								amount_eur: 3_100_000,
								is_row_fallback: false,
							},
							{
								item: "4013000",
								label: "Gewerbesteuer nach dem Gewerbesteuergesetz",
								amount_eur: 5_100_000,
								is_row_fallback: false,
							},
							...Array.from({ length: 18 }, (_, i) => ({
								item: `404${String(i + 1).padStart(4, "0")}`,
								label: `Gemeindesteuer- und Abgabenposition Nr. ${i + 1} laut Haushaltsplan`,
								amount_eur: 25_000 + i * 3_500,
								is_row_fallback: false,
							})),
						],
						other_units: [],
						dropped_original_accounts: [],
						all_dropped_original_accounts: [],
						sources: [],
					},
					{
						row: 2,
						slug_de: "zuwendungen",
						slug_en: "transfers",
						label: "Zuwendungen und allgemeine Umlagen",
						amount_eur: 2_300_000,
						plan_amount_eur: 2_300_000,
						has_drilldown: true,
						check: {
							status: "ok",
							accounts_sum_eur: 2_300_000,
							printed_row_eur: 2_300_000,
							gap_eur: 0,
							unreported_count: 0,
						},
						accounts: [
							{
								item: "4111000",
								label: "Schlüsselzuweisungen vom Land",
								amount_eur: 2_300_000,
								is_row_fallback: false,
							},
						],
						other_units: [],
						dropped_original_accounts: [],
						all_dropped_original_accounts: [],
						sources: [],
					},
					{
						row: 5,
						slug_de: "gebuehren",
						slug_en: "fees",
						label: "Öffentlich-rechtliche Leistungsentgelte",
						amount_eur: 1_000_000,
						plan_amount_eur: 1_000_000,
						has_drilldown: false,
						check: {
							status: "ok",
							accounts_sum_eur: null,
							printed_row_eur: 1_000_000,
							gap_eur: null,
							unreported_count: 0,
						},
						accounts: [],
						other_units: [],
						dropped_original_accounts: [],
						all_dropped_original_accounts: [],
						sources: [],
					},
					...Array.from({ length: 14 }, (_, i) => ({
						row: 6 + i,
						slug_de: `ertrag-${i + 1}`,
						slug_en: `income-kind-${i + 1}`,
						label: `Sonstige laufende Ertragsart Nr. ${i + 1} im Gesamtergebnisplan`,
						amount_eur: 40_000 + i * 12_000,
						plan_amount_eur: 40_000 + i * 12_000,
						has_drilldown: false,
						check: {
							status: "ok",
							accounts_sum_eur: null,
							printed_row_eur: 40_000 + i * 12_000,
							gap_eur: null,
							unreported_count: 0,
						},
						accounts: [],
						other_units: [],
						dropped_original_accounts: [],
						all_dropped_original_accounts: [],
						sources: [],
					})),
				],
				levies: {
					transfers: {
						row: 15,
						row_label: "Transferaufwendungen",
						accounts: [{ item: "5372000", label: "Allgemeine Kreisumlage", amount_eur: 4_800_000 }],
						dropped_original_accounts: [],
						check: {
							status: "ok",
							accounts_sum_eur: 4_800_000,
							printed_row_eur: 4_800_000,
							gap_eur: 0,
							unreported_count: 0,
						},
					},
				},
			},
			planned: null,
			plan_actual: null,
			original_plan: null,
		});
		financeStats = includeIncomeAndRates === true ? null : includeIncomeAndRates;
	}
	return {
		locale: "de",
		site: new URL("https://haushalt.malenter.de/"),
		budget,
		documents: [doc],
		series: { area, release, rows: [] },
		supplements: { area, release, plans: [] },
		caveats: { area, release, plan_amendments: [], held_back_tables: [] },
		population: null,
		financeStats,
		taxOverview: null,
		topics: topics ?? [],
		snapshots: new Map([[2026, { taskIndex, kindIndex: null }]]),
		incomeByYear,
		accountsByYear: new Map(),
		wholeBudgetInterest: null,
	};
}

test("hh-ui-notices L4 (unit): buildAskAiPrompt stays <= 1,500 chars even when 4+ topics split", () => {
	const site = new URL("https://haushalt.malenter.de/");
	const files = [
		{
			topic: "overview",
			path: "/haushalt-kompakt-1.txt",
			promptLabel: "Überblick Teil 1 (Jahre, Kassenbestand, Kredite/Zinsen)",
		},
		{ topic: "overview", path: "/haushalt-kompakt-2.txt", promptLabel: "Überblick Teil 2 (Schulden, Lücken, Quellen)" },
		{
			topic: "overview",
			path: "/haushalt-kompakt.txt",
			promptLabel: de.compactBrief.files.overview.promptLabel,
			isIndex: true,
		},
		{ topic: "taxes", path: "/haushalt-steuern.txt", promptLabel: de.compactBrief.files.taxes.promptLabel },
		{
			topic: "tasks",
			path: "/haushalt-aufgaben-1.txt",
			promptLabel:
				"Aufgabenbereiche und Produktgruppen (Innere Verwaltung, Sicherheit und Ordnung, Schulträgeraufgaben)",
		},
		{
			topic: "tasks",
			path: "/haushalt-aufgaben-2.txt",
			promptLabel:
				"Aufgabenbereiche und Produktgruppen (Kultur und Wissenschaft, Soziale Leistungen, Bauen und Wohnen)",
		},
		{
			topic: "tasks",
			path: "/haushalt-aufgaben.txt",
			promptLabel: de.compactBrief.files.tasks.promptLabel,
			isIndex: true,
		},
		{ topic: "topics", path: "/haushalt-themen.txt", promptLabel: de.compactBrief.files.topics.promptLabel },
		{
			topic: "units",
			path: "/haushalt-einheiten-1.txt",
			promptLabel: "Einzelne Einrichtungen und Produkte (Innere Verwaltung, Sicherheit und Ordnung)",
		},
		{
			topic: "units",
			path: "/haushalt-einheiten-2.txt",
			promptLabel: "Einzelne Einrichtungen und Produkte (Schulträgeraufgaben, Soziale Leistungen)",
		},
		{
			topic: "units",
			path: "/haushalt-einheiten-3.txt",
			promptLabel: "Einzelne Einrichtungen und Produkte (Gesundheitsdienste und Sport, Bauen und Wohnen)",
		},
		{
			topic: "units",
			path: "/haushalt-einheiten.txt",
			promptLabel: de.compactBrief.files.units.promptLabel,
			isIndex: true,
		},
		{
			topic: "investments",
			path: "/haushalt-investitionen.txt",
			promptLabel: de.compactBrief.files.investments.promptLabel,
		},
		{
			topic: "supplements",
			path: "/haushalt-nachtraege-1.txt",
			promptLabel: "Nachtragshaushalte (vorher und nachher) (2024, 2025)",
		},
		{
			topic: "supplements",
			path: "/haushalt-nachtraege-2.txt",
			promptLabel: "Nachtragshaushalte (vorher und nachher) (2026)",
		},
		{
			topic: "supplements",
			path: "/haushalt-nachtraege.txt",
			promptLabel: de.compactBrief.files.supplements.promptLabel,
			isIndex: true,
		},
		{ topic: "terms", path: "/haushalt-begriffe.txt", promptLabel: de.compactBrief.files.terms.promptLabel },
	];
	for (const locale of ["de", "en"]) {
		const prompt = buildAskAiPrompt(locale, "Gemeinde Malente", site, files);
		assert.ok(
			prompt.length <= MAX_ASK_AI_PROMPT_CHARS,
			`L4 (${locale}): 4 split topics must fit within ${MAX_ASK_AI_PROMPT_CHARS} chars, got ${prompt.length}`,
		);
		for (const topic of ["overview", "taxes", "tasks", "topics", "units", "investments", "supplements", "terms"]) {
			const topicFiles = files.filter((f) => f.topic === topic);
			assert.ok(
				topicFiles.some((f) => prompt.includes(`https://haushalt.malenter.de${f.path}`)),
				`L4 (${locale}): topic ${topic} must remain reachable in main prompt`,
			);
		}
	}

	// Review 1 L3: when Step 1 compacts split labels (overview + units split -> ~1,580 chars full),
	// keep every direct split URL AND preserve distinguishing area/section hints (never bare "(1/3)").
	const twoSplitFiles = [
		{
			topic: "overview",
			path: "/haushalt-kompakt-1.txt",
			promptLabel: "Überblick Teil 1 (Jahre, Kassenbestand, Kredite/Zinsen)",
		},
		{ topic: "overview", path: "/haushalt-kompakt-2.txt", promptLabel: "Überblick Teil 2 (Schulden, Lücken, Quellen)" },
		{
			topic: "overview",
			path: "/haushalt-kompakt.txt",
			promptLabel: de.compactBrief.files.overview.promptLabel,
			isIndex: true,
		},
		{ topic: "taxes", path: "/haushalt-steuern.txt", promptLabel: de.compactBrief.files.taxes.promptLabel },
		{ topic: "tasks", path: "/haushalt-aufgaben.txt", promptLabel: de.compactBrief.files.tasks.promptLabel },
		{ topic: "topics", path: "/haushalt-themen.txt", promptLabel: de.compactBrief.files.topics.promptLabel },
		{
			topic: "units",
			path: "/haushalt-einheiten-1.txt",
			promptLabel: "Einzelne Einrichtungen und Produkte (Innere Verwaltung, Sicherheit und Ordnung)",
		},
		{
			topic: "units",
			path: "/haushalt-einheiten-2.txt",
			promptLabel: "Einzelne Einrichtungen und Produkte (Schulträgeraufgaben, Soziale Leistungen)",
		},
		{
			topic: "units",
			path: "/haushalt-einheiten-3.txt",
			promptLabel: "Einzelne Einrichtungen und Produkte (Gesundheitsdienste und Sport, Bauen und Wohnen)",
		},
		{
			topic: "units",
			path: "/haushalt-einheiten.txt",
			promptLabel: de.compactBrief.files.units.promptLabel,
			isIndex: true,
		},
		{
			topic: "investments",
			path: "/haushalt-investitionen.txt",
			promptLabel: de.compactBrief.files.investments.promptLabel,
		},
		{
			topic: "supplements",
			path: "/haushalt-nachtraege.txt",
			promptLabel: de.compactBrief.files.supplements.promptLabel,
		},
		{ topic: "terms", path: "/haushalt-begriffe.txt", promptLabel: de.compactBrief.files.terms.promptLabel },
	];
	const compactPrompt = buildAskAiPrompt("de", "Gemeinde Malente", site, twoSplitFiles);
	assert.ok(
		compactPrompt.length <= MAX_ASK_AI_PROMPT_CHARS,
		`L3: 2-split prompt must fit <= ${MAX_ASK_AI_PROMPT_CHARS}, got ${compactPrompt.length}`,
	);
	for (const partPath of ["/haushalt-einheiten-1.txt", "/haushalt-einheiten-2.txt", "/haushalt-einheiten-3.txt"]) {
		assert.ok(compactPrompt.includes(partPath), `L3: direct split URL ${partPath} must stay in prompt`);
	}
	assert.doesNotMatch(compactPrompt, /\(1\/3\)|\(2\/3\)|\(3\/3\)/, "L3: must not replace area hints with bare (1/3)");
	for (const hint of ["Innere", "Schulträgeraufgaben", "Gesundheitsdienste"]) {
		assert.ok(
			compactPrompt.includes(hint),
			`L3: compacted split prompt must retain area hint "${hint}"\n${compactPrompt}`,
		);
	}
});

test("hh-ask-short F1, F2, F5, F6 (unit): taxes/topics split cleanly, long area lists stay <= 900 head chars, full taxes URL in topics, exact split-tasks selection", async () => {
	const fixtureFinanceStats = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/finanzstatistik/api/v1/finance-stats/999990000000.json"), "utf8"),
	);
	// F1: taxes and topics split cleanly when exceeding maxChars without dropping figures.
	const topicsFixture = Array.from({ length: 18 }, (_, idx) => ({
		id: `topic-${idx + 1}`,
		name_de: `Alltagsthema ${idx + 1} mit ausführlichem Namen`,
		name_en: `Everyday topic ${idx + 1} with descriptive name`,
		description_de: `Beschreibung für Thema ${idx + 1}.`,
		description_en: `Description for topic ${idx + 1}.`,
		measure: "expenses",
		items: [],
		core_series: null,
		synonyms_de: [`Suchbegriff ${idx + 1}A`, `Suchbegriff ${idx + 1}B`],
		synonyms_en: [`Keyword ${idx + 1}A`, `Keyword ${idx + 1}B`],
		years: [
			{
				fiscal_year: 2026,
				has_page: true,
				amount_eur: 100_000 * (idx + 1),
				own_income_eur: 10_000 * (idx + 1),
				subsidy_eur: 90_000 * (idx + 1),
				parts: [{ unit_slug: `produktbudget-1110${idx + 1}` }],
				accounts:
					idx === 0
						? {
								mode: "rows-fallback",
								dropped_row_summaries: [{ row: 15, label: "Transferaufwendungen", amount_eur: 4_800_000 }],
							}
						: null,
			},
		],
	}));

	const base = buildMinimalCompactBriefInputs({
		topics: topicsFixture,
		includeIncomeAndRates: fixtureFinanceStats,
	});
	const unsplit = renderCompactBriefs({ ...base, maxChars: 500_000 });
	const taxesSingle = unsplit.find((f) => f.topic === "taxes");
	const topicsSingle = unsplit.find((f) => f.topic === "topics");
	assert.ok(taxesSingle && topicsSingle);

	// F5: cross-reference to taxes file inside topics brief carries full URL when site is set, bare path without site.
	const expectedTaxesFullUrl = `https://haushalt.malenter.de${briefTopicRoute("de", "taxes")}`;
	assert.ok(
		topicsSingle.text.includes(expectedTaxesFullUrl),
		`F5: topics brief must emit full taxes URL "${expectedTaxesFullUrl}" when site is set`,
	);
	const noSiteFiles = renderCompactBriefs({ ...base, site: undefined, maxChars: 500_000 });
	const noSiteTopics = noSiteFiles.find((f) => f.topic === "topics");
	assert.ok(
		noSiteTopics.text.includes(briefTopicRoute("de", "taxes")) && !noSiteTopics.text.includes("https://"),
		"F5: without site, topics brief falls back to bare path",
	);

	// F1: tight maxChars forces both taxes and topics to split into numbered parts + base index file.
	assert.ok(taxesSingle.chars > 3_900, `expected taxesSingle > 3900 chars, got ${taxesSingle.chars}`);
	const tightTaxesMax = Math.max(3_400, Math.floor(taxesSingle.chars * 0.85));
	const splitTaxesSet = renderCompactBriefs({ ...base, maxChars: tightTaxesMax });
	const taxesParts = splitTaxesSet.filter((f) => f.topic === "taxes" && !f.isIndex);
	const taxesIndex = splitTaxesSet.find((f) => f.topic === "taxes" && f.isIndex);
	assert.ok(taxesParts.length >= 2 && taxesIndex, `F1: taxes must split under tight maxChars (${tightTaxesMax})`);
	const taxesCombined = taxesParts.map((f) => f.text).join("\n");
	assert.ok(
		taxesCombined.includes("%") && taxesCombined.includes("Grundsteuer B") && taxesCombined.includes("8.200.000 €"),
	);

	assert.ok(topicsSingle.chars > 4_000, `expected topicsSingle > 4000 chars, got ${topicsSingle.chars}`);
	const tightTopicsMax = Math.max(3_400, Math.floor(topicsSingle.chars * 0.78));
	const splitTopicsSet = renderCompactBriefs({ ...base, maxChars: tightTopicsMax });
	const topicsParts = splitTopicsSet.filter((f) => f.topic === "topics" && !f.isIndex);
	const topicsIndex = splitTopicsSet.find((f) => f.topic === "topics" && f.isIndex);
	assert.ok(topicsParts.length >= 2 && topicsIndex, `F1: topics must split under tight maxChars (${tightTopicsMax})`);
	const topicsCombined = topicsParts.map((f) => f.text).join("\n");
	for (let i = 1; i <= 6; i += 1) {
		assert.ok(topicsCombined.includes(`Alltagsthema ${i}`), `F1: Alltagsthema ${i} lost when splitting topics`);
	}

	// F2: 6 areas with very long German names packed into one split chunk must never blow MAX_BRIEF_HEAD_CHARS (900).
	const longAreaNames = [
		"Innere Verwaltung und zentrale Verwaltungssteuerung der Gemeinde",
		"Öffentliche Sicherheit, Ordnung, Brandschutz und Katastrophenhilfe",
		"Schulträgeraufgaben, Grundschulen und kommunale Bildungsangebote",
		"Kultur, Wissenschaft, Heimatpflege und kommunale Büchereien",
		"Soziale Leistungen, Kinderbetreuung, Jugendhilfe und Seniorenarbeit",
		"Gesundheitsdienste, Sportförderung, Bäder und Freizeitflächen",
	];
	const longAreaInputs = buildMinimalCompactBriefInputs({ areaNames: longAreaNames });
	for (const locale of ["de", "en"]) {
		const built = renderCompactBriefs({ ...longAreaInputs, locale, maxChars: 2_600 });
		const splitUnits = built.filter((f) => f.topic === "units" && !f.isIndex);
		assert.ok(splitUnits.length >= 2, `F2 (${locale}): expected units to split`);
		for (const f of built) {
			assert.ok(
				f.headChars <= MAX_BRIEF_HEAD_CHARS,
				`F2 (${locale}) ${f.path}: headChars ${f.headChars} exceeded ${MAX_BRIEF_HEAD_CHARS}`,
			);
		}
	}

	// F6: selectTopicFiles exact chunk selection on split tasks (area 4 vs area 2, hit-count beats order, 2-slot cap, unmatched secondary).
	const site = new URL("https://haushalt.malenter.de/");
	const splitTaskFiles = [
		{ topic: "topics", path: "/haushalt-themen.txt", promptLabel: de.compactBrief.files.topics.promptLabel },
		{ topic: "tasks", path: "/haushalt-aufgaben-1.txt", promptLabel: "Aufgaben (Bereich 1, 2)", areaCodes: ["1", "2"] },
		{ topic: "tasks", path: "/haushalt-aufgaben-2.txt", promptLabel: "Aufgaben (Bereich 4)", areaCodes: ["4"] },
		{ topic: "tasks", path: "/haushalt-aufgaben-3.txt", promptLabel: "Aufgaben (Bereich 5)", areaCodes: ["5"] },
	];
	// F6 / Review 2 M3: selectTopicFiles includes EVERY chunk matching preferred areaCodes
	// in preference order (area 4 before area 2, never dropping area 2) and falls back to
	// all chunks of a split topic when metadata cannot narrow it down.
	const qSportCulture = buildExampleQuestionPrompt(
		"de",
		"Musterstadt",
		site,
		splitTaskFiles,
		["topics", "tasks"],
		"Wie viel für Sport und Kultur?",
		["4", "2"],
	);
	assert.ok(
		qSportCulture.includes("/haushalt-themen.txt") &&
			qSportCulture.includes("/haushalt-aufgaben-2.txt") &&
			qSportCulture.includes("/haushalt-aufgaben-1.txt") &&
			!qSportCulture.includes("/haushalt-aufgaben-3.txt"),
		"M3: Sport+Kultur question names topics + both matching area chunks (4 and 2), skipping unrelated area 5",
	);
	assert.ok(
		qSportCulture.indexOf("/haushalt-aufgaben-2.txt") < qSportCulture.indexOf("/haushalt-aufgaben-1.txt"),
		"F6: preferred area 4 chunk precedes secondary area 2 chunk",
	);

	// Tasks-only (2 slots available) + areaCodes ["4", "2"]: picks BOTH area-4 chunk first, then area-2 chunk.
	const qTasksOnly = buildExampleQuestionPrompt(
		"de",
		"Musterstadt",
		site,
		splitTaskFiles,
		["tasks"],
		"Vergleich Sport und Kultur?",
		["4", "2"],
	);
	assert.ok(
		qTasksOnly.indexOf("/haushalt-aufgaben-2.txt") > 0 &&
			qTasksOnly.indexOf("/haushalt-aufgaben-1.txt") > qTasksOnly.indexOf("/haushalt-aufgaben-2.txt"),
		"F6: tasks-only picks both matching chunks in preference order (4 before 2)",
	);

	// Chunk with 2 matching areaCodes ranks before chunk with 1 matching areaCode.
	const bothHitFiles = [
		{ topic: "topics", path: "/haushalt-themen.txt", promptLabel: de.compactBrief.files.topics.promptLabel },
		{ topic: "tasks", path: "/haushalt-aufgaben-1.txt", promptLabel: "Aufgaben (4)", areaCodes: ["4"] },
		{ topic: "tasks", path: "/haushalt-aufgaben-2.txt", promptLabel: "Aufgaben (2, 4)", areaCodes: ["2", "4"] },
		{ topic: "tasks", path: "/haushalt-aufgaben-3.txt", promptLabel: "Aufgaben (5)", areaCodes: ["5"] },
	];
	const qBothHit = buildExampleQuestionPrompt(
		"de",
		"Musterstadt",
		site,
		bothHitFiles,
		["topics", "tasks"],
		"Sport und Kultur?",
		["4", "2"],
	);
	assert.ok(
		qBothHit.indexOf("/haushalt-aufgaben-2.txt") < qBothHit.indexOf("/haushalt-aufgaben-1.txt") &&
			!qBothHit.includes("/haushalt-aufgaben-3.txt"),
	);

	// M3: secondary split topic with no matching areaCode names ALL chunks of that split list
	// rather than silently dropping the topic or picking only chunk 1.
	const qUnmatchedSecondary = buildExampleQuestionPrompt(
		"de",
		"Musterstadt",
		site,
		splitTaskFiles,
		["topics", "tasks"],
		"Unbekannter Bereich?",
		["9"],
	);
	assert.ok(
		qUnmatchedSecondary.includes("/haushalt-themen.txt") &&
			qUnmatchedSecondary.includes("/haushalt-aufgaben-1.txt") &&
			qUnmatchedSecondary.includes("/haushalt-aufgaben-2.txt") &&
			qUnmatchedSecondary.includes("/haushalt-aufgaben-3.txt"),
	);
});

test("hh-web-latest F1 & F2 (unit): alternate /aktuell/ spellings get max-age=300, <FilesMatch> merges before <If>, ErrorDocument 404 carries no-cache", () => {
	const generated = buildHtaccessRules({
		host: "haushalt.malenter.de",
		scriptHashes: [],
		rootMachineFiles: ["llms.txt"],
		releaseLabels: {
			budget: "2026-01-15.1",
			population: "2026-01-20.1",
			financeStats: "2026-01-25.1",
		},
	});
	const fullHtaccess = `ErrorDocument 404 /404.html\n\n${generated}`;
	const rules = parseLatestRewritesFromHtaccess(fullHtaccess);
	assert.equal(rules.length, 3, "expected 3 latest rewrite rules");

	// F1: alternate raw request spellings that Apache rewrites to /daten/<label>/... must still receive max-age=300.
	const targetUri = "/daten/2026-01-15.1/manifest.json";
	for (const rawSpelling of [
		"/daten/aktuell/manifest.json",
		"/daten//aktuell/manifest.json",
		"//daten/aktuell/manifest.json",
		"/daten/%61ktuell/manifest.json",
	]) {
		const decoded = decodeURIComponent(rawSpelling);
		assert.equal(resolveLatestRewrite(decoded, rules), targetUri, `F1: rewrite must match ${rawSpelling}`);
		const hdrs = evaluateHtaccessHeaders(fullHtaccess, {
			method: "GET",
			requestTarget: rawSpelling,
			requestUri: targetUri,
			status: 200,
		});
		assert.equal(
			hdrs["cache-control"],
			"public, max-age=300",
			`F1: ${rawSpelling} must get max-age=300, got ${hdrs["cache-control"]}`,
		);
	}

	// F2 (section merge order): moving <FilesMatch> below <If> must yield the exact same headers as Apache merges <FilesMatch> first.
	const fmRe = /<FilesMatch "[^"]+">\r?\n[\s\S]*?<\/FilesMatch>/;
	const fmMatch = fullHtaccess.match(fmRe);
	assert.ok(fmMatch, "expected <FilesMatch> block");
	const reordered = fullHtaccess
		.replace(fmMatch[0], "")
		.replace("</IfModule>\n\n<IfModule mod_deflate.c>", `${fmMatch[0]}\n</IfModule>\n\n<IfModule mod_deflate.c>`);
	const licReordered = evaluateHtaccessHeaders(reordered, {
		method: "GET",
		requestTarget: "/daten/aktuell/LICENSE.txt",
		requestUri: "/daten/2026-01-15.1/LICENSE.txt",
		status: 200,
	});
	assert.equal(
		licReordered["cache-control"],
		"public, max-age=300",
		"F2: <FilesMatch> placed after <If> must still merge before <If> and preserve max-age=300",
	);

	// F2 (ErrorDocument 404 /404.html): local 404 page runs onsuccess Header set -> no-cache, never CORS or immutable/max-age=300.
	const h404 = evaluateHtaccessHeaders(fullHtaccess, {
		method: "GET",
		requestTarget: "/daten/aktuell/missing.json",
		requestUri: "/404.html",
		status: 404,
	});
	assert.equal(h404["cache-control"], "no-cache", "F2: ErrorDocument 404 /404.html must carry Cache-Control: no-cache");
	assert.equal(h404["access-control-allow-origin"], undefined, "F2: ErrorDocument 404 must not leak CORS");
});

test("Brief 3 (guard): no file in src/ drops bound punctuation by post-filtering Term segments to seg.term.label", async () => {
	const { readdir } = await import("node:fs/promises");
	const srcRoot = path.join(pkgRoot, "src");
	const entries = await readdir(srcRoot, { recursive: true, withFileTypes: true });
	for (const ent of entries) {
		if (!ent.isFile() || !/\.(ts|astro|svelte)$/.test(ent.name)) continue;
		const full = path.join(ent.parentPath ?? srcRoot, ent.name);
		const text = await readFile(full, "utf8");
		assert.doesNotMatch(
			text,
			/value:\s*seg\.term\.label\b/,
			`${path.relative(pkgRoot, full)} must pass allowedTermIds to annotateTextWithTerms instead of dropping bound punctuation via seg.term.label`,
		);
	}
});

test("Review 1 H1 & F3 (unit): production path (prepareLevelExplorer + LevelExplorer) keeps differing middle words when shared suffix is long", async () => {
	const termUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/Term.svelte"));
	const perResUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/PerResidentAmount.svelte"));
	const barRowUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/BarRow.svelte"), {
		"d3-scale": import.meta.resolve("d3-scale"),
		"./Term.svelte": termUrl,
	});
	const levelExplorerUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/LevelExplorer.svelte"), {
		"d3-shape": import.meta.resolve("d3-shape"),
		"./BarRow.svelte": barRowUrl,
		"./PerResidentAmount.svelte": perResUrl,
		"./Term.svelte": termUrl,
	});
	const LevelExplorer = (await import(levelExplorerUrl)).default;
	const release = { label: "2026-01-15", released_at: "2026-01-15", licence: "CC-BY-4.0" };
	const area = { ars: "999990000000", name: "Musterstadt" };

	const renderNamesThroughProductionPath = (names) => {
		const amounts = names.map((_, i) => 400_000 - i * 20_000);
		const total = amounts.reduce((sum, a) => sum + a, 0);
		const idx = indexLensTree({
			release,
			area,
			plan_year: 2026,
			lens: "task",
			nodes: [
				{
					id: "root",
					parent: null,
					kind: "root",
					label: "Gesamthaushalt",
					code: null,
					unit: null,
					figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: total, result: -total }],
				},
				...names.map((label, i) => ({
					id: `h1-${i}`,
					parent: "root",
					kind: "area",
					label,
					code: String(i + 1),
					unit: null,
					figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: amounts[i], result: -amounts[i] }],
				})),
			],
		});
		const prepared = prepareLevelExplorer(idx, idx.root, "de", 2026, "task", {
			fiscalYear: 2026,
			role: "plan",
		});
		// Production path hands uncut names to LevelExplorer (measure first, cut last).
		for (const seg of prepared.segments) {
			assert.equal(seg.shortLabel, seg.label, "prepareLevelExplorer must pass uncut names to ring");
		}
		const { body } = render(LevelExplorer, {
			props: {
				pictureSwitchLegend: "Darstellung",
				pictureRingLabel: "Kreis",
				pictureBarsLabel: "Balken",
				centreAmountShort: "1,0 Mio. €",
				centreAmountExact: "1.000.000 €",
				centreLabel: "Ausgaben",
				sumSummaryPrefix: "Summe:",
				sumSummaryAmount: "1,0 Mio. €",
				sumSummaryDetail: "genau 1.000.000 €",
				rows: prepared.rows,
				segments: prepared.segments,
			},
		});
		const desktopMatch = body.match(/<svg class="ring-svg ring-svg-desktop[\s\S]*?<\/svg>/);
		assert.ok(desktopMatch, "expected desktop ring SVG");
		return [...desktopMatch[0].matchAll(/<text\b[^>]*data-ring-label="full"[^>]*>([\s\S]*?)<\/text>/gi)].map((m) =>
			m[1]
				.replace(/<[^>]+>/g, " ")
				.replace(/\s+/g, " ")
				.trim(),
		);
	};

	const pairA = [
		"Unterhaltung und Erneuerung kommunaler Gemeindestraßen im Ortsteil Malkwitz einschließlich aller Brücken und Durchlässe",
		"Unterhaltung und Erneuerung kommunaler Gemeindestraßen im Ortsteil Kreuzfeld einschließlich aller Brücken und Durchlässe",
	];
	const pairB = [
		"Freiwillige Feuerwehr und Brandschutz der Gemeindewehr Ortswehr Bad Malente Gremsmühlen Fahrzeuge und Geräte",
		"Freiwillige Feuerwehr und Brandschutz der Gemeindewehr Ortswehr Kreuzfeld Fahrzeuge und Geräte",
	];
	const ringFour = renderNamesThroughProductionPath([...pairA, ...pairB]);
	assert.equal(
		ringFour.length,
		4,
		`expected 4 rendered ring labels, got ${ringFour.length}: ${JSON.stringify(ringFour)}`,
	);
	assert.equal(
		new Set(ringFour).size,
		4,
		`rendered ring labels must be pairwise distinct: ${JSON.stringify(ringFour)}`,
	);
	assert.ok(ringFour[0].includes("Malkwitz"), `ring[0] must keep "Malkwitz", got "${ringFour[0]}"`);
	assert.ok(ringFour[1].includes("Kreuzfeld"), `ring[1] must keep "Kreuzfeld", got "${ringFour[1]}"`);
	assert.ok(
		ringFour[2].includes("Bad") && ringFour[2].includes("Malente"),
		`ring[2] must keep "Bad Malente", got "${ringFour[2]}"`,
	);
	assert.ok(ringFour[3].includes("Kreuzfeld"), `ring[3] must keep "Kreuzfeld", got "${ringFour[3]}"`);

	// Three-way collision where two items share an extra middle word and diverge later (rendered via production path).
	const tripleC = [
		"Tiefbau Gemeindestraßen Bereich Nord Abschnitt Ost mit Straßenbeleuchtung und Entwässerung",
		"Tiefbau Gemeindestraßen Bereich Nord Abschnitt West mit Straßenbeleuchtung und Entwässerung",
		"Tiefbau Gemeindestraßen Bereich Süd Abschnitt Mitte mit Straßenbeleuchtung und Entwässerung",
	];
	const ringThree = renderNamesThroughProductionPath(tripleC);
	assert.equal(
		new Set(ringThree).size,
		3,
		`H1 Triple C must produce 3 distinct ring labels: ${JSON.stringify(ringThree)}`,
	);
	assert.ok(ringThree[0].includes("Ost"), `H1 Triple C[0] must keep "Ost", got "${ringThree[0]}"`);
	assert.ok(ringThree[1].includes("West"), `H1 Triple C[1] must keep "West", got "${ringThree[1]}"`);
	assert.ok(ringThree[2].includes("Süd"), `H1 Triple C[2] must keep "Süd", got "${ringThree[2]}"`);

	// Review 4 F3: told apart by the number alone, a long name keeps the words that fit beside it.
	const longName =
		"Unterhaltung und Erneuerung kommunaler Gemeindestraßen im Ortsteil Malkwitz einschließlich aller Brücken und Durchlässe";
	const byNumber = renderNamesThroughProductionPath([`${longName} (54101)`, `${longName} (54102)`, "Schule"]);
	for (const [i, number] of ["(54101)", "(54102)"].entries()) {
		assert.match(byNumber[i], /Unterhaltung und Erneuerung/);
		assert.ok(byNumber[i].endsWith(number), byNumber[i]);
	}
});

test("Review 2 M3 (unit): split taxes and topics briefs name the chunks holding each example question's answer figures", async () => {
	const fixtureFinanceStats = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/finanzstatistik/api/v1/finance-stats/999990000000.json"), "utf8"),
	);
	const makeTopic = (id, nameDe, nameEn, codes, items, amountEur, synonymsDe) => ({
		id,
		name_de: nameDe,
		name_en: nameEn,
		description_de: `${nameDe} im Haushalt der Gemeinde Musterstadt über alle Jahre mit ausführlicher Beschreibung.`,
		description_en: `${nameEn} in the municipality's budget over all years.`,
		measure: items.length > 0 ? "expenses" : "expenses",
		featured: true,
		link_development: false,
		synonyms_de: synonymsDe,
		synonyms_en: [nameEn],
		codes,
		unit_names: [],
		items,
		items_group_rest: false,
		has_any_planning: false,
		has_part_count_variation: false,
		has_composition_change: false,
		core_series: null,
		items_course: null,
		years: [2020, 2021, 2022, 2023, 2024, 2025, 2026].map((yr) => ({
			fiscal_year: yr,
			has_page: true,
			amount_eur: yr === 2026 ? amountEur : amountEur - (2026 - yr) * 10_000,
			own_income_eur: 100_000,
			subsidy_eur: (yr === 2026 ? amountEur : amountEur - (2026 - yr) * 10_000) - 100_000,
			interest_paid_eur: null,
			interest_income_eur: null,
			net_interest_eur: null,
			part_count: 1,
			parts: [{ id: `part-${id}`, name: nameDe, amount_eur: amountEur, share: 1 }],
			accounts: null,
		})),
	});

	const topics = [
		makeTopic("kinder", "Kinderbetreuung und Kitas", "Childcare", ["3.6"], [], 2_100_000, [
			"Kita",
			"Kindergarten",
			"Kinderbetreuung",
		]),
		makeTopic("schulen", "Schulen und Bildung", "Schools", ["2.1"], [], 1_400_000, ["Grundschule", "Schulträger"]),
		makeTopic("kultur", "Bücherei, Musik und Kultur", "Culture", ["2.5"], [], 320_000, [
			"Gemeindebücherei",
			"Veranstaltungen",
			"Heimatpflege",
			"Kulturförderung",
		]),
		makeTopic("umwelt", "Natur, Klima und Umwelt", "Environment", ["5.5"], [], 290_000, [
			"Klimaschutz",
			"Grünflächen",
			"Landschaftspflege",
			"Baumkataster",
		]),
		makeTopic("sport", "Sport, Kultur und Vereine", "Sport and culture", ["4.2", "2.5"], [], 680_000, [
			"Schwimmbad",
			"Sportplatz",
			"Vereinsförderung",
		]),
		makeTopic("feuerwehr", "Freiwillige Feuerwehr", "Fire brigade", ["1.2"], [], 450_000, [
			"Brandschutz",
			"Feuerwehr",
			"Löschzüge",
		]),
		makeTopic("strassen", "Straßen, Wege und Beleuchtung", "Roads and paths", ["5.4"], [], 980_000, [
			"Straßenbau",
			"Straßenbeleuchtung",
			"Radwege",
		]),
		makeTopic("kreisumlage", "Kreisumlage und Abgaben", "District levy", [], ["5372000"], 4_800_000, [
			"Kreisumlage",
			"Umlagen",
			"Kreis und Land",
		]),
	];

	const inputs = buildMinimalCompactBriefInputs({
		includeIncomeAndRates: fixtureFinanceStats,
		topics,
	});
	// Tight maxChars forces taxes to split into 3 chunks (rates, details/levies, income kinds)
	// and topics to split into >= 2 chunks.
	const files = renderCompactBriefs({ ...inputs, maxChars: 2_800 });
	const taxesChunks = files.filter((f) => f.topic === "taxes" && !f.isIndex);
	const topicsChunks = files.filter((f) => f.topic === "topics" && !f.isIndex);
	assert.ok(taxesChunks.length >= 3, `expected taxes to split into >= 3 chunks, got ${taxesChunks.length}`);
	assert.ok(topicsChunks.length >= 2, `expected topics to split into >= 2 chunks, got ${topicsChunks.length}`);

	const fileByUrl = new Map(files.map((f) => [new URL(f.path, inputs.site).href, f]));
	const allQuestions = de.askAi.questionGroups.flatMap((g) => g.questions);

	const namedFilesFor = (q) => {
		const prompt = buildExampleQuestionPrompt(
			"de",
			"Musterstadt",
			inputs.site,
			files,
			q.files,
			q.text,
			q.areaCodes,
			"contentTags" in q ? q.contentTags : undefined,
		);
		assert.ok(prompt.length <= MAX_ASK_AI_PROMPT_CHARS + q.text.length + 2, `prompt too long: ${prompt.length}`);
		const urls = [...prompt.matchAll(/https:\/\/[^\s]+/g)].map((m) => m[0]);
		const combined = urls.map((u) => fileByUrl.get(u)?.text ?? "").join("\n");
		return { prompt, urls, combined };
	};

	// Q3 (index 2): where money comes from + property tax & trade tax -> needs rates + details + income kinds!
	const q3 = namedFilesFor(allQuestions[2]);
	assert.ok(q3.combined.includes("Grundsteuer B"), `Q3 must include tax rates / property tax; urls=${q3.urls}`);
	assert.ok(q3.combined.includes("5.100.000"), `Q3 must include Gewerbesteuer figure 5.100.000; urls=${q3.urls}`);
	assert.ok(
		q3.combined.includes("Öffentlich-rechtliche Leistungsentgelte"),
		`Q3 must include ordinary income kinds chunk; urls=${q3.urls}`,
	);

	// Q4 (index 3): district levy (Kreisumlage) -> must NOT name only haushalt-steuern-1 (rates); must include Kreisumlage figure!
	const q4 = namedFilesFor(allQuestions[3]);
	assert.ok(q4.combined.includes("4.800.000"), `Q4 must include Kreisumlage 4.800.000; urls=${q4.urls}`);
	assert.ok(
		q4.urls.some((u) => u.includes("themen")),
		`Q4 must name the matching topics chunk too; urls=${q4.urls}`,
	);

	// Q7 (index 6): Fire brigade (area 1, located in a later topics chunk) -> must include Feuerwehr 450.000!
	const q7 = namedFilesFor(allQuestions[6]);
	assert.ok(q7.combined.includes("450.000"), `Q7 must include Feuerwehr 450.000; urls=${q7.urls}`);

	// Q9 (index 8): Roads (area 5, located in a later topics chunk) -> must include Straßen 980.000!
	const q9 = namedFilesFor(allQuestions[8]);
	assert.ok(q9.combined.includes("980.000"), `Q9 must include Straßen 980.000; urls=${q9.urls}`);

	// Untagged split list: when no metadata tells which chunk holds the answer, name ALL chunks of that list.
	const untaggedSplit = [
		{ topic: "investments", path: "/haushalt-investitionen-1.txt", promptLabel: "Investitionen Teil 1" },
		{ topic: "investments", path: "/haushalt-investitionen-2.txt", promptLabel: "Investitionen Teil 2" },
		{ topic: "investments", path: "/haushalt-investitionen-3.txt", promptLabel: "Investitionen Teil 3" },
	];
	const qInv = buildExampleQuestionPrompt(
		"de",
		"Musterstadt",
		inputs.site,
		untaggedSplit,
		["investments"],
		"Wofür plant Musterstadt Investitionen?",
	);
	assert.ok(
		qInv.includes("investitionen-1.txt") &&
			qInv.includes("investitionen-2.txt") &&
			qInv.includes("investitionen-3.txt"),
		`untagged split list must name all chunks, got:\n${qInv}`,
	);
});

test("Review 2 L2 (unit): compacted main prompt never cuts German compounds like Ver- or Natur-", () => {
	const site = new URL("https://haushalt.malenter.de/");
	const files = [
		{ topic: "overview", path: "/haushalt-kompakt.txt", promptLabel: de.compactBrief.files.overview.promptLabel },
		{ topic: "taxes", path: "/haushalt-steuern.txt", promptLabel: de.compactBrief.files.taxes.promptLabel },
		{
			topic: "tasks",
			path: "/haushalt-aufgaben-1.txt",
			promptLabel:
				"Aufgabenbereiche und Produktgruppen (Innere Verwaltung, Sicherheit und Ordnung, Schulträgeraufgaben und Kultur)",
		},
		{
			topic: "tasks",
			path: "/haushalt-aufgaben-2.txt",
			promptLabel:
				"Aufgabenbereiche und Produktgruppen (Soziales und Jugend, Gesundheitsdienste, Sport und Freizeit, Ver- und Entsorgung, Natur- und Landschaftspflege)",
		},
		{
			topic: "tasks",
			path: "/haushalt-aufgaben.txt",
			promptLabel: de.compactBrief.files.tasks.promptLabel,
			isIndex: true,
		},
		{ topic: "topics", path: "/haushalt-themen.txt", promptLabel: de.compactBrief.files.topics.promptLabel },
		{
			topic: "units",
			path: "/haushalt-einrichtungen-1.txt",
			promptLabel:
				"Einzelne Einrichtungen (Innere Verwaltung, Sicherheit und Ordnung, Schulträgeraufgaben und Kultur, Soziales und Jugend)",
		},
		{
			topic: "units",
			path: "/haushalt-einrichtungen-2.txt",
			promptLabel:
				"Einzelne Einrichtungen (Gesundheitsdienste, Sport und Freizeit, Räumliche Planung und Entwicklung, Ver- und Entsorgung, Natur- und Landschaftspflege)",
		},
		{
			topic: "units",
			path: "/haushalt-einrichtungen.txt",
			promptLabel: de.compactBrief.files.units.promptLabel,
			isIndex: true,
		},
		{
			topic: "investments",
			path: "/haushalt-investitionen.txt",
			promptLabel: de.compactBrief.files.investments.promptLabel,
		},
		{
			topic: "supplements",
			path: "/haushalt-nachtraege.txt",
			promptLabel: de.compactBrief.files.supplements.promptLabel,
		},
		{ topic: "terms", path: "/haushalt-begriffe.txt", promptLabel: de.compactBrief.files.terms.promptLabel },
	];

	const prompt = buildAskAiPrompt("de", "Gemeinde Malente", site, files);
	assert.ok(prompt.length <= MAX_ASK_AI_PROMPT_CHARS, `prompt exceeded 1500 chars: ${prompt.length}`);
	const fileLines = prompt.split("\n").filter((l) => l.includes("https://haushalt.malenter.de/"));
	for (const line of fileLines) {
		const labelPart = line.slice(0, line.indexOf(": https://"));
		assert.equal(
			/\b\p{L}+-(?=[,)\s]|$)/u.test(labelPart),
			false,
			`L2: prompt label must never end a word with a dangling hyphen: "${labelPart}"`,
		);
	}
});

async function loadLevelExplorerComponent() {
	const termUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/Term.svelte"));
	const perResUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/PerResidentAmount.svelte"));
	const barRowUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/BarRow.svelte"), {
		"d3-scale": import.meta.resolve("d3-scale"),
		"./Term.svelte": termUrl,
	});
	const levelExplorerUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/LevelExplorer.svelte"), {
		"d3-shape": import.meta.resolve("d3-shape"),
		"./BarRow.svelte": barRowUrl,
		"./PerResidentAmount.svelte": perResUrl,
		"./Term.svelte": termUrl,
	});
	return (await import(levelExplorerUrl)).default;
}

test("Review 2 L1 (unit): 70-character names on a 3-slice ring render complete without ellipsis", async () => {
	const LevelExplorer = await loadLevelExplorerComponent();
	const release = { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" };
	const area = { ars: "999990000000", name: "Musterstadt" };
	const longA = "Kinder-, Jugend- und Familienhilfe sowie Tageseinrichtungen für Kinder";
	const longB = "Zentrale Verwaltung, Finanzen, Sicherheit, Ordnung und Bürgerdienste";
	const shortC = "Bauen und Wohnen";
	const idx = indexLensTree({
		release,
		area,
		plan_year: 2026,
		lens: "task",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 1_000_000, result: -1_000_000 }],
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: longA,
				code: "3",
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 450_000, result: -450_000 }],
			},
			{
				id: "area-2",
				parent: "root",
				kind: "area",
				label: longB,
				code: "1",
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 350_000, result: -350_000 }],
			},
			{
				id: "area-3",
				parent: "root",
				kind: "area",
				label: shortC,
				code: "5",
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 200_000, result: -200_000 }],
			},
		],
	});
	const prepared = prepareLevelExplorer(idx, idx.root, "de", 2026, "task", { fiscalYear: 2026, role: "plan" });
	const { body } = render(LevelExplorer, {
		props: {
			pictureSwitchLegend: "Darstellung",
			pictureRingLabel: "Kreis",
			pictureBarsLabel: "Balken",
			centreAmountShort: "1,0 Mio. €",
			centreAmountExact: "1.000.000 €",
			centreLabel: "Gesamthaushalt",
			sumSummaryPrefix: "Summe:",
			sumSummaryAmount: "1,0 Mio. €",
			sumSummaryDetail: "(1.000.000 €)",
			rows: prepared.rows,
			segments: prepared.segments,
		},
	});
	const desktopSvg = body.match(/<svg class="ring-svg ring-svg-desktop[\s\S]*?<\/svg>/)?.[0] ?? "";
	const fullLabels = [...desktopSvg.matchAll(/<text\b[^>]*data-ring-label="full"[^>]*>([\s\S]*?)<\/text>/gi)].map((m) =>
		m[1]
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ")
			.trim(),
	);
	assert.equal(fullLabels.length, 3, `expected 3 full labels, got ${JSON.stringify(fullLabels)}`);
	assert.ok(
		fullLabels.some((l) => l.includes(longA) && !l.includes("…")),
		`L1: 70-char name must render uncut without "…", got ${JSON.stringify(fullLabels)}`,
	);
	assert.ok(
		fullLabels.some((l) => l.includes(longB) && !l.includes("…")),
		`L1: 68-char name must render uncut without "…", got ${JSON.stringify(fullLabels)}`,
	);
});

test("Session S2 (unit): desktop ring shows up to 3-line names wherever room is free (Personal 55/11/11/8/6 and Gesamthaushalt 39/26/16/5/4/8)", async () => {
	const LevelExplorer = await loadLevelExplorerComponent();

	// Shape A: /2019/ausgaben/personal/ (55, 11, 11, 8, 6 % + 9 % other, long account names).
	const personalItems = [
		["5012000", "Dienstaufwendungen Arbeitnehmer", 2_915_000],
		["5032000", "Beiträge Sozialversicherungen Arbeitnehmer", 583_000],
		["5022000", "Beiträge Zusatzversorgung Arbeitnehmer", 583_000],
		["5011000", "Dienstaufwendungen Beamte", 424_000],
		["5021000", "Beiträge Versorgungskasse Beamte", 318_000],
		["5041000", "Beihilfen und Unterstützungsleistungen", 150_000],
		["5051000", "Zuführungen zu Pensionsrückstellungen", 120_000],
		["5061000", "Zuführungen zu Beihilferückstellungen", 90_000],
		["5071000", "Aufwendungen für sonstige Beschäftigte", 67_000],
		["5091000", "Sonstige Personalaufwendungen", 50_000],
	].map(([item, label, actual]) => ({
		item,
		mergedItems: [item],
		label,
		labelLang: undefined,
		actual,
		plan: actual,
		diff: 0,
		page: 97,
		cashEffectNote: null,
	}));
	const personalExplorer = prepareAccountsKindExplorer({
		locale: "de",
		accounts: {
			fiscal_year: 2019,
			area: { ars: "999990000000", name: "Musterstadt" },
			columns: [{ fiscal_year: 2019, role: "actual" }],
			result: [],
		},
		drilldownRows: new Set([11]),
		breakdown: {
			row: 11,
			side: "expenses",
			slug: "personal",
			plainLabel: "Personal",
			printedLabel: "Personalaufwendungen",
			rowActual: 5_300_000,
			rowPlan: 5_300_000,
			itemsActualSum: 5_300_000,
			nettedItems: personalItems,
			rawItems: personalItems,
			hasMergedPairs: false,
		},
	});
	const { body: persBody } = render(LevelExplorer, {
		props: {
			pictureSwitchLegend: "Darstellung",
			pictureRingLabel: "Kreis",
			pictureBarsLabel: "Balken",
			centreAmountShort: "5,3 Mio. €",
			centreAmountExact: "5.300.000 €",
			centreLabel: "Personal",
			sumSummaryPrefix: "Summe:",
			sumSummaryAmount: "5,3 Mio. €",
			sumSummaryDetail: "(5.300.000 €)",
			rows: personalExplorer.rows,
			segments: personalExplorer.segments,
		},
	});
	const persSvg = persBody.match(/<svg class="ring-svg ring-svg-desktop[\s\S]*?<\/svg>/)?.[0] ?? "";
	const persFull = [...persSvg.matchAll(/<text\b[^>]*data-ring-label="full"[^>]*>([\s\S]*?)<\/text>/gi)].map((m) =>
		m[1]
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ")
			.trim(),
	);
	const persNums = [...persSvg.matchAll(/<text\b[^>]*data-ring-label="number"[^>]*>\s*([^<]+?)\s*<\/text>/gi)].map(
		(m) => m[1],
	);
	assert.deepEqual(persNums, [], `S2 Personal: slices 2 and 3 have free space and must not be bare numbers`);
	assert.ok(
		persFull.some((l) => l.includes("Beiträge Sozialversicherungen Arbeitnehmer")),
		`S2 Personal: must show full name for 11% slice 2, got ${JSON.stringify(persFull)}`,
	);
	assert.ok(
		persFull.some((l) => l.includes("Beiträge Zusatzversorgung Arbeitnehmer")),
		`S2 Personal: must show full name for 11% slice 3, got ${JSON.stringify(persFull)}`,
	);

	// Shape B: /2026/einheit/gesamthaushalt/ (39, 26, 16, 5, 4 % + 10 % other with 4 small items).
	const release = { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" };
	const area = { ars: "999990000000", name: "Musterstadt" };
	const deptIdx = indexLensTree({
		release,
		area,
		plan_year: 2026,
		lens: "department",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 31_800_000, result: -31_800_000 }],
			},
			...[
				["d1", "Sachbereich 3 Bürgerservice", 12_400_000],
				["d2", "Sachbereich 4 Bauamt", 8_200_000],
				["d3", "Allgemeine Finanzwirtschaft", 5_100_000],
				["d4", "Sachbereich 1 Zentrale Dienste", 1_650_000],
				["d5", "Sachbereich 2 Finanzen", 1_450_000],
				["d6", "Bürgermeister und Gremien", 900_000],
				["d7", "Rechnungsprüfung", 800_000],
				["d8", "Gleichstellung und Archiv", 700_000],
				["d9", "Sonstige Querschnittsaufgaben", 600_000],
			].map(([id, label, exp]) => ({
				id,
				parent: "root",
				kind: "unit",
				label,
				code: id,
				unit: { slug: `unit-${id}`, level: "Sachbereich", key: id, code: id, name: label },
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: exp, result: -exp }],
			})),
		],
	});
	const deptPrepared = prepareLevelExplorer(deptIdx, deptIdx.root, "de", 2026, "department", {
		fiscalYear: 2026,
		role: "plan",
	});
	const { body: deptBody } = render(LevelExplorer, {
		props: {
			pictureSwitchLegend: "Darstellung",
			pictureRingLabel: "Kreis",
			pictureBarsLabel: "Balken",
			centreAmountShort: "31,8 Mio. €",
			centreAmountExact: "31.800.000 €",
			centreLabel: "Gesamthaushalt",
			sumSummaryPrefix: "Summe:",
			sumSummaryAmount: "31,8 Mio. €",
			sumSummaryDetail: "(31.800.000 €)",
			rows: deptPrepared.rows,
			segments: deptPrepared.segments,
		},
	});
	const deptSvg = deptBody.match(/<svg class="ring-svg ring-svg-desktop[\s\S]*?<\/svg>/)?.[0] ?? "";
	const deptFull = [...deptSvg.matchAll(/<text\b[^>]*data-ring-label="full"[^>]*>([\s\S]*?)<\/text>/gi)].map((m) =>
		m[1]
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ")
			.trim(),
	);
	const deptNums = [...deptSvg.matchAll(/<text\b[^>]*data-ring-label="number"[^>]*>\s*([^<]+?)\s*<\/text>/gi)].map(
		(m) => m[1],
	);
	assert.deepEqual(
		deptNums,
		[],
		`S2 Gesamthaushalt: slices 4 and 5 (~5%, ~4%) have free space and must show names, not bare numbers`,
	);
	assert.ok(
		deptFull.some((l) => l.includes("Sachbereich 1 Zentrale Dienste")),
		`S2 Gesamthaushalt: slice 4 must show its name, got ${JSON.stringify(deptFull)}`,
	);
	assert.ok(
		deptFull.some((l) => l.includes("Sachbereich 2 Finanzen")),
		`S2 Gesamthaushalt: slice 5 must show its name, got ${JSON.stringify(deptFull)}`,
	);
});

test("Session S1 (unit): duplicate full names show printed product number in list sub-line, ring label and link aria-label while unique names stay unchanged", async () => {
	const LevelExplorer = await loadLevelExplorerComponent();
	const release = { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" };
	const area = { ars: "999990000000", name: "Musterstadt" };

	// Six products with identical name "Verwaltungssteuerung und -service" (like /2019/aufgabe/group-1-1-1/).
	const dupEntries = [
		["11101", 1_400_000],
		["11102", 1_300_000],
		["11103", 545_000],
		["11104", 375_000],
		["11105", 176_000],
		["11106", 4_620],
	];
	const totalExp = dupEntries.reduce((s, [, e]) => s + e, 0);
	const dupIdx = indexLensTree({
		release,
		area,
		plan_year: 2019,
		lens: "task",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2019, role: "actual", income: 0, expenses: 17_000_000, result: -17_000_000 }],
			},
			{
				id: "group-1-1-1",
				parent: "root",
				kind: "group",
				label: "Verwaltungssteuerung und -service",
				code: "1.1.1",
				unit: null,
				figures: [
					{ fiscal_year: 2019, role: "actual", income: 463_000, expenses: totalExp, result: 463_000 - totalExp },
				],
			},
			...dupEntries.map(([key, exp]) => ({
				id: `unit-produkt-${key}`,
				parent: "group-1-1-1",
				kind: "unit",
				label: "Verwaltungssteuerung und -service",
				code: "1.1.1",
				unit: {
					slug: `produkt-${key}`,
					level: "Produkt",
					key,
					code: "1.1.1",
					name: "Verwaltungssteuerung und -service",
				},
				figures: [{ fiscal_year: 2019, role: "actual", income: 0, expenses: exp, result: -exp }],
			})),
		],
	});

	const dupPrepared = prepareLevelExplorer(
		dupIdx,
		dupIdx.byId.get("group-1-1-1"),
		"de",
		2019,
		"task",
		{ fiscalYear: 2019, role: "actual" },
		"default",
		true,
	);
	assert.equal(dupPrepared.rows.length, 6);
	for (let i = 0; i < dupEntries.length; i += 1) {
		const [key] = dupEntries[i];
		const row = dupPrepared.rows[i];
		assert.ok(
			row.subLabel?.includes(key),
			`S1: duplicate-name row ${i} second line must include printed number ${key}, got "${row.subLabel}"`,
		);
		assert.ok(
			row.ariaLabel?.includes("Verwaltungssteuerung und -service") && row.ariaLabel?.includes(key),
			`S1: duplicate-name row ${i} aria-label must include label + number ${key}, got "${row.ariaLabel}"`,
		);
	}
	assert.equal(
		new Set(dupPrepared.rows.map((r) => r.ariaLabel)).size,
		6,
		"S1: all 6 duplicate-name links must have distinct accessible names",
	);

	const { body: dupBody } = render(LevelExplorer, {
		props: {
			pictureSwitchLegend: "Darstellung",
			pictureRingLabel: "Kreis",
			pictureBarsLabel: "Balken",
			centreAmountShort: "3,8 Mio. €",
			centreAmountExact: "3.800.620 €",
			centreLabel: "Verwaltungssteuerung und -service",
			sumSummaryPrefix: "Summe:",
			sumSummaryAmount: "3,8 Mio. €",
			sumSummaryDetail: "(3.800.620 €)",
			rows: dupPrepared.rows,
			segments: dupPrepared.segments,
		},
	});
	const dupSvg = dupBody.match(/<svg class="ring-svg ring-svg-desktop[\s\S]*?<\/svg>/)?.[0] ?? "";
	const dupRingLabels = [...dupSvg.matchAll(/<text\b[^>]*data-ring-label="full"[^>]*>([\s\S]*?)<\/text>/gi)].map((m) =>
		m[1]
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ")
			.trim(),
	);
	assert.ok(dupRingLabels.length >= 4, `S1: expected >= 4 full ring labels, got ${JSON.stringify(dupRingLabels)}`);
	assert.equal(
		new Set(dupRingLabels).size,
		dupRingLabels.length,
		`S1: duplicate-name ring labels must be pairwise distinct: ${JSON.stringify(dupRingLabels)}`,
	);
	for (const key of ["11101", "11102", "11103", "11104"]) {
		assert.ok(
			dupRingLabels.some((l) => l.includes(key)),
			`S1: ring label must show printed product number ${key} beside the name, got ${JSON.stringify(dupRingLabels)}`,
		);
	}

	// The same number under several departments tells nothing apart: the department's name does.
	const departments = ["Haushalt und Finanzen", "Gemeindeorgane", "Gebäudemanagement"];
	const sameNumber = (parentOf) => [
		{
			id: "root",
			parent: null,
			kind: "root",
			label: "Gesamthaushalt",
			code: null,
			unit: null,
			figures: dupIdx.root.figures,
		},
		...(parentOf
			? departments.map((label, i) => ({
					id: `dept-${i}`,
					parent: "root",
					kind: "unit",
					label,
					code: null,
					unit: { slug: `amt-${i}`, level: "Amt", key: `${i}`, code: null, name: label },
					figures: [
						{ fiscal_year: 2019, role: "actual", income: 0, expenses: 1000 * (3 - i), result: -1000 * (3 - i) },
					],
				}))
			: []),
		...departments.map((_, i) => ({
			id: `u-${i}`,
			parent: parentOf ? `dept-${i}` : "root",
			kind: "unit",
			label: "Verwaltungssteuerung",
			code: "1.1.1",
			unit: {
				slug: `${i + 1}-produktgruppe-111`,
				level: "Produktgruppe",
				key: "111",
				code: "1.1.1",
				name: "Verwaltungssteuerung",
			},
			figures: [{ fiscal_year: 2019, role: "actual", income: 0, expenses: 1000 * (3 - i), result: -1000 * (3 - i) }],
		})),
	];
	const meta = { release, area, plan_year: 2019 };
	const byTask = indexLensTree({ ...meta, lens: "task", nodes: sameNumber(false) });
	const byDept = indexLensTree({ ...meta, lens: "department", nodes: sameNumber(true) });
	const prepareSame = (deptIndex) =>
		prepareLevelExplorer(
			byTask,
			byTask.root,
			"de",
			2019,
			"task",
			{ fiscalYear: 2019, role: "actual" },
			"default",
			true,
			null,
			"default",
			null,
			null,
			byTask,
			true,
			true,
			deptIndex,
		);
	const named = prepareSame(byDept);
	assert.match(JSON.stringify(named.answerSentence), /Haushalt und Finanzen/, "the answer line names the department");
	assert.deepEqual(
		named.segments.map((s) => s.shortLabel),
		departments,
	);
	for (const [i, row] of named.rows.entries()) {
		assert.ok(row.subLabel?.startsWith(departments[i]), `second line must name the department, got "${row.subLabel}"`);
		assert.equal(row.ariaLabel, `Verwaltungssteuerung (${departments[i]})`);
	}
	// From doppik on a budget group of the same name stands between the entry and its department.
	const nested = sameNumber(true).flatMap((node) => {
		if (!node.id.startsWith("u-")) return [node];
		const i = node.id.slice(2);
		const step = {
			...node,
			id: `step-${i}`,
			unit: { slug: `gruppe-${i}`, level: "Budgetgruppe", key: `${i}01`, code: null, name: node.label },
		};
		// Some years put a step between them that is named alike in every department.
		const area = {
			...step,
			id: `area-${i}`,
			label: "Innere Verwaltung",
			unit: { slug: `bereich-${i}`, level: "Produktbereich", key: "11", code: null, name: "Innere Verwaltung" },
		};
		return [area, { ...step, parent: area.id }, { ...node, parent: step.id }];
	});
	assert.deepEqual(
		prepareSame(indexLensTree({ ...meta, lens: "department", nodes: nested })).segments.map((s) => s.shortLabel),
		departments,
		"the search goes on above a step that repeats the entry's own name",
	);
	// A step above every entry is no department, two entries of one department add their numbers,
	// and an entry without a department keeps its name with the number.
	const whole = nested
		.filter((node) => node.id !== "dept-2")
		.flatMap((node) => {
			if (node.id === "area-2") return [{ ...node, parent: "whole" }];
			if (node.id === "dept-1") return [];
			if (node.id === "area-1") return [{ ...node, parent: "dept-0" }];
			if (node.id !== "dept-0") return [node];
			const unit = { ...node.unit, slug: "gesamt", level: "Gesamthaushalt", key: "0", name: "Gesamthaushalt" };
			return [
				{ ...node, id: "whole", label: "Gesamthaushalt", unit },
				{ ...node, parent: "whole" },
			];
		});
	assert.deepEqual(
		prepareSame(indexLensTree({ ...meta, lens: "department", nodes: whole })).segments.map((s) => s.shortLabel),
		["Haushalt und Finanzen (001)", "Haushalt und Finanzen (101)", "Verwaltungssteuerung (201)"],
	);
	// Without the department tree the number and its parent stay.
	assert.match(prepareSame(null).rows[0].ariaLabel ?? "", /Produktgruppe 111 \(unter 1\)/);

	// Unique names stay completely unchanged (no printed number appended to subLabel, ring label, or ariaLabel).
	const uniqIdx = indexLensTree({
		release,
		area,
		plan_year: 2019,
		lens: "task",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2019, role: "actual", income: 0, expenses: 1_000_000, result: -1_000_000 }],
			},
			{
				id: "u1",
				parent: "root",
				kind: "unit",
				label: "Bürgerbüro",
				code: "1.1.2",
				unit: { slug: "produkt-11201", level: "Produkt", key: "11201", code: "1.1.2", name: "Bürgerbüro" },
				figures: [{ fiscal_year: 2019, role: "actual", income: 0, expenses: 600_000, result: -600_000 }],
			},
			{
				id: "u2",
				parent: "root",
				kind: "unit",
				label: "Ordnungsamt",
				code: "1.2.1",
				unit: { slug: "produkt-12101", level: "Produkt", key: "12101", code: "1.2.1", name: "Ordnungsamt" },
				figures: [{ fiscal_year: 2019, role: "actual", income: 0, expenses: 400_000, result: -400_000 }],
			},
		],
	});
	const uniqPrepared = prepareLevelExplorer(uniqIdx, uniqIdx.root, "de", 2019, "task", {
		fiscalYear: 2019,
		role: "actual",
	});
	for (const row of uniqPrepared.rows) {
		assert.equal(row.ariaLabel, undefined, `S1: unique row "${row.label}" must not get an ariaLabel override`);
		assert.equal(Boolean(row.subLabel?.includes("11201") || row.subLabel?.includes("12101")), false);
	}
	for (const seg of uniqPrepared.segments) {
		assert.equal(Boolean(seg.shortLabel?.includes("11201") || seg.shortLabel?.includes("12101")), false);
	}
});

test("Review 1 (r3) F1, F2, F4 (unit): colliding names keep clearance check active, 3-way long names keep telling words, and print keeps small shortened list numbers", async (t) => {
	const termUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/Term.svelte"));
	const perResUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/PerResidentAmount.svelte"));
	const barRowUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/BarRow.svelte"), {
		"d3-scale": import.meta.resolve("d3-scale"),
		"./Term.svelte": termUrl,
	});
	const levelExplorerUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/LevelExplorer.svelte"), {
		"d3-shape": import.meta.resolve("d3-shape"),
		"./BarRow.svelte": barRowUrl,
		"./PerResidentAmount.svelte": perResUrl,
		"./Term.svelte": termUrl,
	});
	const LevelExplorer = (await import(levelExplorerUrl)).default;

	const release = { label: "2026-01-15", released_at: "2026-01-15", licence: "CC-BY-4.0" };
	const area = { ars: "999990000000", name: "Musterstadt" };

	const buildRingViaProductionPath = (entries, totalExpenses) => {
		const idx = indexLensTree({
			release,
			area,
			plan_year: 2026,
			lens: "task",
			nodes: [
				{
					id: "root",
					parent: null,
					kind: "root",
					label: "Gesamthaushalt",
					code: null,
					unit: null,
					figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: totalExpenses, result: -totalExpenses }],
				},
				...entries.map((entry, i) => ({
					id: `area-${i + 1}`,
					parent: "root",
					kind: "area",
					label: entry.name,
					code: String(i + 1),
					unit: null,
					figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: entry.amount, result: -entry.amount }],
				})),
			],
		});
		const prepared = prepareLevelExplorer(idx, idx.root, "de", 2026, "task", {
			fiscalYear: 2026,
			role: "plan",
		});
		const { body } = render(LevelExplorer, {
			props: {
				pictureSwitchLegend: "Darstellung",
				pictureRingLabel: "Kreis",
				pictureBarsLabel: "Balken",
				centreAmountShort: "10,0 Mio. €",
				centreAmountExact: "10.000.000 €",
				centreLabel: "Ausgaben",
				sumSummaryPrefix: "Summe:",
				sumSummaryAmount: "10,0 Mio. €",
				sumSummaryDetail: "(10.000.000 €)",
				rows: prepared.rows,
				segments: prepared.segments,
			},
		});
		return { prepared, body };
	};

	const parseDesktopSvgGeometry = (html) => {
		const svg = html.match(/<svg class="ring-svg ring-svg-desktop[\s\S]*?<\/svg>/)?.[0] ?? "";
		const vbMatch = svg.match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/);
		const w = vbMatch ? Number(vbMatch[1]) : 960;
		const h = vbMatch ? Number(vbMatch[2]) : 440;
		const cx = w / 2;
		const cy = h / 2;
		const outerR = Number(svg.match(/data-outer-r="([\d.]+)"/)?.[1] ?? "190");

		const leaders = [...svg.matchAll(/<polyline\b[^>]*class="ring-leader[^"]*"[^>]*points="([^"]+)"/g)].map((m) => {
			const pts = m[1]
				.trim()
				.split(/\s+/)
				.map((p) => p.split(",").map(Number));
			const segs = [];
			for (let i = 0; i + 1 < pts.length; i += 1) segs.push([pts[i], pts[i + 1]]);
			return segs;
		});

		const estPx = (txt, px) => {
			let u = 0;
			for (const ch of txt) {
				if (ch === " " || ch === "\u00A0") u += 0.28;
				else if (/[iljtfrI1.,:;!|'()[\]]/.test(ch)) u += 0.36;
				else if (/[MWmwÄÖÜG%–—…€↑]/.test(ch)) u += 0.8;
				else if (/[A-ZÄÖÜ]/.test(ch)) u += 0.68;
				else u += 0.56;
			}
			return u * px * 1.1;
		};

		const labels = [
			...svg.matchAll(
				/<text\b[^>]*class="ring-label[^"]*"[^>]*x="([\d.]+)"[^>]*y="([\d.]+)"[^>]*text-anchor="(start|end)"[^>]*data-ring-label="(full|number)"[^>]*>([\s\S]*?)<\/text>/g,
			),
		].map((m) => {
			const x = Number(m[1]);
			const y = Number(m[2]);
			const anchor = m[3];
			const kind = m[4];
			const inner = m[5];
			const pctText = (inner.match(/<tspan\b[^>]*class="ring-label-pct[^"]*"[^>]*>([\s\S]*?)<\/tspan>/)?.[1] ?? "")
				.replace(/<[^>]+>/g, "")
				.replace(/\s+/g, " ")
				.trim();
			const nameLines = [];
			const nameStarts = [...inner.matchAll(/<tspan\b[^>]*class="ring-label-name[^"]*"[^>]*>/g)];
			for (let k = 0; k < nameStarts.length; k += 1) {
				const start = nameStarts[k].index + nameStarts[k][0].length;
				const end = k + 1 < nameStarts.length ? nameStarts[k + 1].index : inner.length;
				const chunk = inner
					.slice(start, end)
					.replace(/<[^>]+>/g, "")
					.replace(/\s+/g, " ")
					.trim();
				if (chunk) nameLines.push(chunk);
			}
			const lines =
				kind === "number"
					? [
							inner
								.replace(/<[^>]+>/g, "")
								.replace(/\s+/g, " ")
								.trim(),
						]
					: [pctText, ...nameLines].filter(Boolean);
			const boxH = kind === "number" ? 20 : 24 + nameLines.length * 19;
			const maxW = kind === "number" ? 18 : Math.max(...lines.map((line, i) => estPx(line, i === 0 ? 15.5 : 15)));
			const left = anchor === "start" ? x - 1 : x - maxW - 1;
			const right = anchor === "start" ? x + maxW + 1 : x + 1;
			return {
				kind,
				x,
				y,
				text: lines.join(" "),
				box: { left, right, top: y - boxH / 2 - 1, bottom: y + boxH / 2 + 1 },
			};
		});

		const orient = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
		const segsCross = (a, b, c, d) => {
			const o1 = orient(a, b, c);
			const o2 = orient(a, b, d);
			const o3 = orient(c, d, a);
			const o4 = orient(c, d, b);
			return ((o1 > 0 && o2 < 0) || (o1 < 0 && o2 > 0)) && ((o3 > 0 && o4 < 0) || (o3 < 0 && o4 > 0));
		};
		const ptInBox = (p, b) => p[0] >= b.left && p[0] <= b.right && p[1] >= b.top && p[1] <= b.bottom;
		const segHitsBox = (a, b, box) => {
			if (ptInBox(a, box) || ptInBox(b, box)) return true;
			const corners = [
				[box.left, box.top],
				[box.right, box.top],
				[box.right, box.bottom],
				[box.left, box.bottom],
			];
			return (
				segsCross(a, b, corners[0], corners[1]) ||
				segsCross(a, b, corners[1], corners[2]) ||
				segsCross(a, b, corners[2], corners[3]) ||
				segsCross(a, b, corners[3], corners[0])
			);
		};
		const segCutsRing = (a, b) => {
			const dx = b[0] - a[0];
			const dy = b[1] - a[1];
			const lenSq = dx * dx + dy * dy;
			if (lenSq < 1e-6) return false;
			const t = Math.max(0.02, Math.min(0.98, ((cx - a[0]) * dx + (cy - a[1]) * dy) / lenSq));
			const px = a[0] + t * dx;
			const py = a[1] + t * dy;
			return Math.hypot(px - cx, py - cy) < outerR - 3;
		};

		const issues = [];
		for (let i = 0; i < labels.length; i += 1) {
			const b = labels[i].box;
			if (b.left < 0 || b.right > w || b.top < 0 || b.bottom > h) {
				issues.push(`bounds(${i}:${labels[i].text})`);
			}
			for (const [s1, s2] of leaders[i] ?? []) {
				if (segCutsRing(s1, s2)) issues.push(`ring-cut(${i}:${labels[i].text})`);
			}
			for (let j = i + 1; j < labels.length; j += 1) {
				const bj = labels[j].box;
				if (b.left < bj.right && bj.left < b.right && b.top < bj.bottom && bj.top < b.bottom) {
					issues.push(`label-overlap(${i},${j})`);
				}
				for (const [a1, a2] of leaders[i] ?? []) {
					if (segHitsBox(a1, a2, bj)) issues.push(`leader-hits-label(${i}->${j})`);
					for (const [b1, b2] of leaders[j] ?? []) {
						if (segsCross(a1, a2, b1, b2)) issues.push(`leader-cross(${i},${j})`);
					}
				}
				for (const [b1, b2] of leaders[j] ?? []) {
					if (segHitsBox(b1, b2, b)) issues.push(`leader-hits-label(${j}->${i})`);
				}
			}
		}
		return { svg, labels, leaders, issues };
	};

	await t.test("F1: 6-slice ring with two colliding long names still runs S2 clearance check", () => {
		const f1 = buildRingViaProductionPath(
			[
				{
					name: "Unterhaltung und Erneuerung kommunaler Gemeindestraßen und Wege einschließlich Brücken im Ortsteil Malkwitz",
					amount: 3_700_000,
				},
				{
					name: "Unterhaltung und Erneuerung kommunaler Gemeindestraßen und Wege einschließlich Brücken im Ortsteil Kreuzfeld",
					amount: 2_100_000,
				},
				{ name: "Allgemeine Finanzwirtschaft und Steuern", amount: 800_000 },
				{ name: "Schule, Bildung und Kindertagesstätten", amount: 400_000 },
				{ name: "Kultur, Freizeit und Sportanlagen", amount: 400_000 },
				{ name: "Feuerwehr, Brandschutz und Rettungswesen", amount: 300_000 },
			],
			7_700_000,
		);
		const f1Geom = parseDesktopSvgGeometry(f1.body);
		assert.equal(f1Geom.leaders.length, 6, `F1: expected 6 parsed leaders, got ${f1Geom.leaders.length}`);
		assert.equal(f1Geom.labels.length, 6, `F1: expected 6 parsed labels, got ${f1Geom.labels.length}`);
		assert.deepEqual(
			f1Geom.issues,
			[],
			`F1: colliding long names must not disable S2 leader/label clearance check: ${JSON.stringify(f1Geom.issues)}`,
		);
	});

	await t.test("F2: 3 long names where two share a middle block keep all three telling words", () => {
		const f2 = buildRingViaProductionPath(
			[
				{
					name: "Unterhaltung und Erneuerung kommunaler Gemeindestraßen und öffentlicher Verkehrsflächen im Bereich Nord mit allen zugehörigen Brücken, Durchlässen, Gehwegen, Radwegen, Entwässerung und Beleuchtung Abschnitt Ost",
					amount: 4_000_000,
				},
				{
					name: "Unterhaltung und Erneuerung kommunaler Gemeindestraßen und öffentlicher Verkehrsflächen im Bereich Nord mit allen zugehörigen Brücken, Durchlässen, Gehwegen, Radwegen, Entwässerung und Beleuchtung Abschnitt West",
					amount: 3_500_000,
				},
				{
					name: "Unterhaltung und Erneuerung kommunaler Gemeindestraßen und öffentlicher Verkehrsflächen im Bereich Süd mit allen zugehörigen Brücken, Durchlässen, Gehwegen, Radwegen, Entwässerung und Beleuchtung Abschnitt Mitte",
					amount: 2_500_000,
				},
			],
			10_000_000,
		);
		const f2Geom = parseDesktopSvgGeometry(f2.body);
		const f2Texts = f2Geom.labels.filter((l) => l.kind === "full").map((l) => l.text);
		assert.equal(f2Texts.length, 3, `F2: expected 3 full desktop labels, got ${JSON.stringify(f2Texts)}`);
		assert.ok(
			f2Texts.some((txt) => txt.includes("Ost")),
			`F2: must keep "Ost", got ${JSON.stringify(f2Texts)}`,
		);
		assert.ok(
			f2Texts.some((txt) => txt.includes("West")),
			`F2: must keep "West", got ${JSON.stringify(f2Texts)}`,
		);
		assert.ok(
			f2Texts.some((txt) => txt.includes("Süd")),
			`F2: must keep "Süd", got ${JSON.stringify(f2Texts)}`,
		);
		assert.deepEqual(f2Geom.issues, [], `F2: zero geometry issues expected, got ${JSON.stringify(f2Geom.issues)}`);
	});

	await t.test("F4: shortened < 5.6 % slice keeps its matching list number visible in print", () => {
		const f4 = buildRingViaProductionPath(
			[
				{ name: "Allgemeine Verwaltung", amount: 5_000_000 },
				{ name: "Schulen und Kitas", amount: 4_600_000 },
				{
					name: "Sehr ausführliche kommunale Straßenunterhaltung, Brückenbauwerke, Entwässerung, Beleuchtung, Winterdienst und Verkehrszeichen im gesamten Gemeindegebiet",
					amount: 400_000,
				},
			],
			10_000_000,
		);
		const f4Svg = f4.body.match(/<svg class="ring-svg ring-svg-desktop[\s\S]*?<\/svg>/)?.[0] ?? "";
		assert.match(
			f4Svg,
			/class="ring-label-print-num[^"]*">3\./,
			"F4 test setup: expected 4 % shortened slice to print '3.' on the desktop ring",
		);
		const f4Rows = [...f4.body.matchAll(/<div\b[^>]*class="bar-row[\s\S]*?<\/div>\s*<\/div>/g)].map((m) => m[0]);
		const thirdRowHtml = f4Rows[2] ?? f4.body;
		assert.match(
			thirdRowHtml,
			/data-bar-num-print/,
			"F4: shortened < 5.6 % slice must render a print-visible list badge (data-bar-num-print) matching '3.' on the printed ring",
		);
		assert.doesNotMatch(
			thirdRowHtml,
			/class="bar-num bar-num-narrow-only\b/,
			"F4: shortened < 5.6 % slice must not use bar-num-narrow-only (which hides the badge in @media print)",
		);
	});
});

test("Review 4 F2 (unit): one account booked by two units shows the unit in the ring name", () => {
	const fees = "Benutzungsgebühren und ähnliche Entgelte";
	const account = (unit, code, amount) => ({
		item: "432100",
		label: fees,
		display_label: null,
		amount_eur: amount,
		unit_slug: code,
		unit_name: unit,
		unit_code: code,
		is_row_fallback: false,
		cash_effect_code: null,
		row: 4,
		kind: "income",
		label_truncated: false,
		years: [],
	});
	const ringNames = (accounts) =>
		prepareIncomeKindExplorer({
			kind: {
				row: 4,
				sources: [{}, {}],
				other_units: [],
				accounts,
				unallocated_amount_eur: null,
				tax_overview_source: null,
				plan_amount_eur: 1_000_000,
				amount_eur: 1_000_000,
				positive_parts_sum_eur: 1_000_000,
				check: { printed_row_eur: 1_000_000, accounts_sum_eur: 1_000_000 },
			},
			kindLabel: "Entgelte",
			incomeView: { kinds: [], positive_kinds_sum_eur: null, printed_total_eur: null, total_reported_eur: null },
			locale: "de",
			fiscalYear: 2026,
			rootView: "default",
			subpageView: "default",
		}).segments.map((segment) => segment.shortLabel);
	assert.deepEqual(ringNames([account("Kanalisation", "53801", 600_000), account("Friedhof", "55301", 400_000)]), [
		`${fees} (Kanalisation)`,
		`${fees} (Friedhof)`,
	]);

	const part = (label, unitName, unitCode) => ({ label, unitName, unitCode });
	assert.deepEqual(tellApartByUnit([part("Mieten", "Schule", "1"), part("Pachten", "Schule", "1")]), [
		"Mieten",
		"Pachten",
	]);
	assert.deepEqual(tellApartByUnit([part("Mieten", "Schule", "1"), part("Mieten", "Schule", "2")]), [
		"Mieten (1)",
		"Mieten (2)",
	]);
	assert.deepEqual(tellApartByUnit([part("Mieten", null, null), part("Mieten", null, null)]), ["Mieten", "Mieten"]);
});

test("writeLiveBuildArtifacts rejects built pages whose supplement notice prints equal before/after strings", async () => {
	const outDir = await mkdtemp(path.join(os.tmpdir(), "haushalt-live-build-notice-"));
	try {
		await writeFile(
			path.join(outDir, "index.html"),
			`<!doctype html><html><head><link rel="canonical" href="https://example.invalid/" /></head><body><div data-supplement-notice><p>Stand 1. Nachtrag 2026: 2026 5,8&nbsp;Mio.&nbsp;€ statt 5,8&nbsp;Mio.&nbsp;€.</p></div></body></html>`,
			"utf8",
		);
		await assert.rejects(
			() => writeLiveBuildArtifacts({ outDir, site: "https://example.invalid" }),
			/supplement notice\(s\) printed equal before\/after strings/,
		);
	} finally {
		await rm(outDir, { recursive: true, force: true });
	}
});
