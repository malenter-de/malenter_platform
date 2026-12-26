// Fast unit tests for hh-ui-leftovers (Brief items 3, 4, 6 and open findings).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import { de } from "../src/copy/de.ts";
import { buildRingAnswerSentence } from "../src/lib/ring-answer.ts";
import { annotateTextWithTerms, createSectionTermTracker } from "../src/lib/terms.ts";
import { prepareTopicAccountExplorer, prepareTopicExplorer } from "../src/lib/topics.ts";
import { assignRingShortLabels, shortenRingLabel } from "../src/lib/view-helpers.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

async function compileSvelteToDataUrl(filePath, extraRewrites = {}) {
	const source = await readFile(filePath, "utf8");
	const compiled = compile(source, { filename: filePath, generate: "server", css: "injected" });
	let code = compiled.js.code;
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
	assert.match(body, /class="term-inline[^"]*has-punct/, "Term with punctuation must mark .term-inline.has-punct");
	assert.match(body, /<span class="term-punct[^"]*">\)\.<\/span>/, "trailing punctuation renders inside .term-inline");
	assert.match(body, />vorläufiges Ergebnis<\/button>/, "button text stays clean without whitespace or punctuation");
});

test("Brief 4 (unit): ring and topic labels use two-line room before cutting and keep distinguishing parts", async () => {
	// 1. Names that fit comfortably in 2 lines beside the desktop ring must not be cut to "…".
	assert.equal(shortenRingLabel("Allgemeine Finanzwirtschaft"), "Allgemeine Finanzwirtschaft");
	assert.equal(shortenRingLabel("Sachbereich 3 – Bauen und Umwelt"), "Sachbereich 3 – Bauen und Umwelt");
	assert.equal(shortenRingLabel("Tageseinrichtungen für Kinder"), "Tageseinrichtungen für Kinder");
	assert.equal(shortenRingLabel("Steuern, allgemeine Zuweisungen"), "Steuern, allgemeine Zuweisungen");

	// 2. Very long names cut only beyond the room and never cut two distinct names to the same text.
	const longPair = [
		"Kinder- und Jugendbetreuung sowie frühkindliche Förderung im Ortsteil Nord",
		"Kinder- und Jugendbetreuung sowie frühkindliche Förderung im Ortsteil Süd",
	];
	const shortenedPair = assignRingShortLabels(longPair);
	assert.notEqual(shortenedPair[0], shortenedPair[1], "colliding long names must stay distinct");
	assert.ok(shortenedPair[0].includes("Nord"), `expected distinguishing part "Nord", got "${shortenedPair[0]}"`);
	assert.ok(shortenedPair[1].includes("Süd"), `expected distinguishing part "Süd", got "${shortenedPair[1]}"`);
	for (const s of shortenedPair) {
		assert.doesNotMatch(s, /[\p{L}\p{N}]…$/u, `must not cut mid-word: "${s}"`);
	}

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
	const testShorts = assignRingShortLabels(testLabels);
	const testSegments = testLabels.map((label, i) => ({
		key: `s${i}`,
		label,
		shortLabel: testShorts[i],
		isOther: false,
		amountShort: "250.000 €",
		amountExact: "250.000 €",
		shareLabel: "25 %",
		shareDirectLabel: "25 %",
		share: 0.25,
		value: 250_000,
		colorSlot: String(i + 1),
	}));
	const testRows = testSegments.map((s) => ({
		id: s.key,
		label: s.label,
		amountShort: s.amountShort,
		amountExact: s.amountExact,
		shareLabel: s.shareLabel,
		share: s.share,
		colorSlot: s.colorSlot,
		segmentKey: s.key,
	}));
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
			rows: testRows,
			segments: testSegments,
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
