// Unit tests for hh-ui-notices: ring print labels, inline spacing around amounts
// and glossary terms, provisional figure labels, grouped foldable corrections,
// and assistant brief splitting under growth.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { copy } from "../src/copy/index.ts";
import { buildRingAnswerSentence } from "../src/lib/ring-answer.ts";
import { sumSentence } from "../src/lib/sum-sentence.ts";
import { annotateTextWithTerms, createSectionTermTracker } from "../src/lib/terms.ts";
import { buildTotalsStripItems } from "../src/lib/view-helpers.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("hh-ui-notices (ring print): LevelExplorer print CSS shows desktop labelled ring and hides narrow percentages-only ring", async () => {
	const src = await readFile(path.join(pkgRoot, "src/components/LevelExplorer.svelte"), "utf8");
	const printBlocks = [...src.matchAll(/@media\s+print\s*\{([\s\S]*?)\n\}/g)].map((m) => m[1]);
	assert.ok(printBlocks.length > 0, "LevelExplorer.svelte must define @media print rules");
	const printCss = printBlocks.join("\n");
	assert.match(
		printCss,
		/\.ring-svg-desktop\s*\{[^}]*display:\s*block/,
		"In print, LevelExplorer must show .ring-svg-desktop (names and list numbers) instead of percentages-only narrow ring",
	);
	assert.match(
		printCss,
		/\.ring-svg-narrow\s*\{[^}]*display:\s*none/,
		"In print, LevelExplorer must hide .ring-svg-narrow",
	);
	assert.doesNotMatch(
		src,
		/@media\s*\(max-width:\s*959px\)\s*,\s*print/,
		"Print ring-centre geometry must stay aligned with desktop ring, not narrow ring",
	);
});

test("hh-ui-notices (spacing): TrendNode, LeadCompare, UnitColumnsChart, Layout, and Term emit no spurious spaces around punctuation", async () => {
	const unitChartSrc = await readFile(path.join(pkgRoot, "src/components/UnitColumnsChart.svelte"), "utf8");
	assert.doesNotMatch(
		unitChartSrc,
		/\{" \("\}\s*\n\s*<span/,
		"UnitColumnsChart caption must not put whitespace between '(' and subject span",
	);

	const leadCompareSrc = await readFile(path.join(pkgRoot, "src/components/LeadCompare.astro"), "utf8");
	assert.doesNotMatch(
		leadCompareSrc,
		/\(\s*\n\s*\{entry\.sourceHref/,
		"LeadCompare source parenthetical must not emit whitespace after '('",
	);

	const trendSrc = await readFile(path.join(pkgRoot, "src/views/TrendNode.astro"), "utf8");
	assert.doesNotMatch(
		trendSrc,
		/<strong title=\{newestActual\.amountExact\}>\s*\n/,
		"TrendNode lead amount must not emit trailing whitespace before '.'",
	);

	const layoutSrc = await readFile(path.join(pkgRoot, "src/layouts/Layout.astro"), "utf8");
	assert.doesNotMatch(
		layoutSrc,
		/<a href=\{populationSectionHref\} lang=\{dataLang\}>\s*\n\s*\{populationAttribution\.publisher\}\s*\n\s*<\/a>/,
		"Layout footer population publisher link must not emit trailing space before comma",
	);

	const incomeOverviewSrc = await readFile(path.join(pkgRoot, "src/views/IncomeOverview.astro"), "utf8");
	assert.match(
		incomeOverviewSrc,
		/\.section-stack\s*\{[^}]*gap:/,
		"IncomeOverview.astro must define .section-stack vertical gap so notices never touch the picture row",
	);
});

test("hh-ui-notices Req 5 (vorläufig): glossary term, TotalsStrip, ring answer, and chart textures name provisional results in both languages", () => {
	for (const locale of ["de", "en"]) {
		const term = copy[locale].pages.glossary.terms.find((entry) => entry.id === "vorlaeufiges-ergebnis");
		assert.ok(term, `${locale}: glossary must define vorlaeufiges-ergebnis`);
		assert.ok(term.short.length > 20, `${locale}: vorlaeufiges-ergebnis must have a one-sentence explanation`);

		const tracker = createSectionTermTracker(locale, `prov-${locale}`);
		const strip = buildTotalsStripItems({
			income: 10_000_000,
			expenses: 11_000_000,
			result: -1_000_000,
			fiscalYear: 2024,
			isActual: true,
			isProvisional: true,
			locale,
			termTracker: tracker,
		});
		const expectedWord = locale === "de" ? "vorläufiges Ergebnis" : "provisional result";
		const forbiddenWord = locale === "de" ? /\btatsächlich\b/i : /\bactual\b/i;
		for (const item of strip.items) {
			assert.ok(
				item.label.includes(`2024, ${expectedWord}`),
				`${locale} TotalsStrip ${item.kind}: expected "2024, ${expectedWord}", got "${item.label}"`,
			);
			assert.doesNotMatch(
				item.label,
				forbiddenWord,
				`${locale} TotalsStrip ${item.kind}: must not say actual/tatsächlich`,
			);
		}
		const hasProvPopover = strip.items.some((item) =>
			item.labelSegments?.some((seg) => seg.kind === "term" && seg.term.termId === "vorlaeufiges-ergebnis"),
		);
		assert.ok(hasProvPopover, `${locale}: provisional word in TotalsStrip must open its one-sentence glossary popover`);

		const answer = buildRingAnswerSentence({
			locale,
			fiscalYear: 2024,
			isActual: true,
			isProvisional: true,
			measure: "expenses",
			total: 11_000_000,
			parts: [
				{ label: "Schule und Kultur", amount: 6_000_000, share: 6 / 11, shareLabel: "55\u00a0%", reported: true },
				{ label: "Verwaltung", amount: 5_000_000, share: 5 / 11, shareLabel: "45\u00a0%", reported: true },
			],
		});
		assert.ok(answer.text.includes(expectedWord), `${locale} ring answer must say "${expectedWord}": ${answer.text}`);
		assert.doesNotMatch(
			answer.text,
			forbiddenWord,
			`${locale} ring answer must not say actual/tatsächlich: ${answer.text}`,
		);

		const annTracker = createSectionTermTracker(locale, `ann-${locale}`);
		const segs = annotateTextWithTerms(`2024, ${expectedWord}`, annTracker);
		assert.ok(
			segs.some((s) => s.kind === "term" && s.term.termId === "vorlaeufiges-ergebnis"),
			`${locale}: annotateTextWithTerms must link "${expectedWord}" to vorlaeufiges-ergebnis`,
		);
		assert.ok(copy[locale].chartTextures.provisional, `${locale}: chartTextures.provisional must be defined`);
		assert.ok(copy[locale].chartTextures.actualMixed, `${locale}: chartTextures.actualMixed must be defined`);
	}
});

test("hh-ui-notices Reqs 1–3 (corrections): single-cause group collapses to one foldable line below unless headline changes", async () => {
	const corrMod = await import("../src/lib/corrections.ts");
	assert.equal(
		typeof corrMod.buildFoldableCorrectionDisclosure,
		"function",
		"corrections.ts must export buildFoldableCorrectionDisclosure",
	);
	const doc = {
		sha256: "a".repeat(64),
		kind: "budget_plan",
		plan_year: 2024,
		official_url: "https://example.org/plan-2024.pdf",
		held_back: 0,
	};
	const mkAmend = (row, label, printed, corrected) => ({
		kind: "amend",
		group_id: "g-50k",
		unit: { slug: "gesamthaushalt", name: "Gesamthaushalt", level: "gesamt", key: null, is_whole_budget: true },
		statement: "result",
		part: 1,
		page: 85,
		row,
		item: null,
		label,
		column: 3,
		column_kind: "year",
		fiscal_year: 2024,
		printed_eur: printed,
		corrected_eur: corrected,
		total: row === 10 || row === 18,
		note: "Im Druck 50.000 EUR zu hoch.",
		note_en: "Printed 50,000 EUR too high.",
	});
	const corrections = [
		mkAmend(5, "privatrechtliche Leistungsentgelte", 2_079_100, 2_029_100),
		mkAmend(10, "ordentliche Erträge", 27_211_900, 27_161_900),
		mkAmend(13, "Aufwendungen für Sach- und Dienstleistungen", 6_550_000, 6_500_000),
		mkAmend(18, "ordentliche Aufwendungen", 30_201_800, 30_151_800),
	];
	const caveats = {
		documents: [
			{
				sha256: doc.sha256,
				plan_year: 2024,
				kind: "budget_plan",
				supplement: null,
				correction_count: 4,
				corrections,
				groups: [
					{
						id: "g-50k",
						title_de: "Gesamtergebnisplan: 50.000 € zu hoch",
						title_en: "Overall result plan: €50,000 too high",
						reason_de:
							"Der Plan druckt Einnahmen und Ausgaben je 50.000 € zu hoch. Das zeigen seine eigenen Teilpläne.",
						reason_en: "The plan prints income and expenses €50,000 too high each, as its own unit plans show.",
						explicit: true,
						changes_any_total: true,
						unused_rows_only: false,
						corrections,
					},
				],
				unused_row_corrections: [],
			},
		],
	};
	const measuresNoShortChange = [
		{
			measure: "income",
			printed_eur: 27_211_900,
			shown_eur: 27_161_900,
			diff_eur: -50_000,
			changes_short_form: false,
			group_ids: ["g-50k"],
		},
		{
			measure: "expenses",
			printed_eur: 30_201_800,
			shown_eur: 30_151_800,
			diff_eur: -50_000,
			changes_short_form: false,
			group_ids: ["g-50k"],
		},
	];

	for (const locale of ["de", "en"]) {
		const below = corrMod.buildFoldableCorrectionDisclosure({
			entries: [{ doc, corrections }],
			caveats,
			measures: measuresNoShortChange,
			anyShortFormChanged: false,
			locale,
		});
		assert.ok(below, `${locale}: disclosure must be built`);
		assert.equal(below.placement, "below", `${locale}: must be placed below when headline short form is unchanged`);
		assert.equal(below.groups.length, 1, `${locale}: 4 rows with one group_id must collapse to 1 group`);
		assert.equal(below.groups[0].rows.length, 4, `${locale}: opened table must list all 4 rows`);
		assert.ok(
			below.summary.toLowerCase().includes(locale === "de" ? "berichtigt" : "corrected"),
			`${locale}: summary must always contain berichtigt/corrected: ${below.summary}`,
		);
		assert.ok(
			below.summary.includes(locale === "de" ? "50.000" : "50,000"),
			`${locale}: summary should show the 50,000 € amount: ${below.summary}`,
		);
		assert.ok(below.groups[0].rows[0].pageHref.endsWith("#page=85"), `${locale}: PDF page link must point to #page=85`);
		assert.ok(below.dataLinks.length === 1, `${locale}: must link to /daten/`);

		const above = corrMod.buildFoldableCorrectionDisclosure({
			entries: [{ doc, corrections }],
			caveats,
			measures: [{ ...measuresNoShortChange[1], changes_short_form: true }],
			anyShortFormChanged: true,
			locale,
		});
		assert.equal(above.placement, "above", `${locale}: must be placed above when headline short form changes`);
	}
});

test("Req 9, 10, 14: method page has linkable headings for all moved topics, and Stage 3 sentences stay off component copy", async () => {
	const methodSrc = await readFile(path.join(pkgRoot, "src/views/Method.astro"), "utf8");
	assert.match(
		methodSrc,
		/<section[^>]*id=\{section\.id\}[^>]*data-method-section=\{section\.id\}/,
		"Method.astro must give every method section an id={section.id} so other pages can link directly to it",
	);

	const requiredMethodIds = [
		"internal-charges",
		"investments-loans",
		"explain",
		"units-across-years",
		"rounding",
		"truncated-labels",
	];
	for (const locale of ["de", "en"]) {
		const sectionIds = new Set(copy[locale].pages.method.sections.map((s) => s.id));
		for (const id of requiredMethodIds) {
			assert.ok(sectionIds.has(id), `${locale}: Method page must define dedicated section "${id}"`);
		}
		assert.equal(copy[locale].pages.method.perCapitaSection.id, "per-capita");

		// Req 9: "Anteile sind gerundet" / "shares are rounded" must not appear in sumSentence outputs.
		const exactDetail = sumSentence([100, 200], 300, locale);
		assert.doesNotMatch(
			exactDetail,
			/Anteile sind gerundet|shares are rounded/i,
			`${locale}: sumSentence must omit Stage 3 share-rounding text: ${exactDetail}`,
		);
		const roundedDetail = sumSentence([100, 200], 300, locale, {
			roundedParts: { totalIsExactPrinted: false },
		});
		assert.doesNotMatch(
			roundedDetail,
			/Anteile sind gerundet|shares are rounded/i,
			`${locale}: rounded sumSentence must omit Stage 3 share-rounding text: ${roundedDetail}`,
		);
	}

	// Req 9 & 10: component templates must not render Stage 3 footnotes/explainers openly and must fold Stage 2 items.
	const explainSrc = await readFile(path.join(pkgRoot, "src/components/Explain.svelte"), "utf8");
	assert.doesNotMatch(
		explainSrc,
		/data-explain-footnote/,
		"Explain.svelte must not render the Stage 3 calculated-statements footnote",
	);
	assert.doesNotMatch(
		explainSrc,
		/data-bridge-internal-note/,
		"Explain.svelte must not render the Stage 3 internal-charges-not-in-expenses sentence",
	);
	assert.doesNotMatch(
		explainSrc,
		/data-bridge-investments-note/,
		"Explain.svelte must not render the Stage 3 investments-not-in-result-plan sentence (keep the link only)",
	);

	const invSrc = await readFile(path.join(pkgRoot, "src/components/InvestmentsSummary.svelte"), "utf8");
	assert.doesNotMatch(
		invSrc,
		/data-investments-explainer/,
		"InvestmentsSummary.svelte must not render the Stage 3 result-vs-financial-plan explainer",
	);

	const perCapitaSrc = await readFile(path.join(pkgRoot, "src/components/PerCapitaNote.astro"), "utf8");
	assert.doesNotMatch(
		perCapitaSrc,
		/data-per-capita-note/,
		"PerCapitaNote.astro must not render the Stage 3 residents licence paragraph on every page (footer carries licence)",
	);

	const explorerSrc = await readFile(path.join(pkgRoot, "src/components/LevelExplorer.svelte"), "utf8");
	assert.match(
		explorerSrc,
		/<details[^>]*data-rank-sum-details[^>]*data-print-expand/,
		"LevelExplorer.svelte must fold the exact-total detail (Stage 2) into a print-expanding <details>",
	);
});

test("Req 11: SourceNotice renders one visible source line and folds specialist details under Für Fachleute / For specialists", async () => {
	const src = await readFile(path.join(pkgRoot, "src/components/SourceNotice.astro"), "utf8");
	assert.match(
		src,
		/<p[^>]*data-source-line/,
		"SourceNotice.astro must render one visible source line ([data-source-line])",
	);
	assert.match(
		src,
		/<details[^>]*data-source-specialists[^>]*data-print-expand/,
		"SourceNotice.astro must fold technical links, API URLs and metadata into <details data-source-specialists data-print-expand>",
	);
	assert.ok(
		src.includes("Für Fachleute") && src.includes("For specialists"),
		"SourceNotice.astro must label the specialist fold 'Für Fachleute' / 'For specialists'",
	);
	// Frozen API link must sit INSIDE the specialist fold, never outside it.
	const foldStart = src.indexOf("data-source-specialists");
	const apiIdx = src.indexOf("data-frozen-api-link");
	assert.ok(foldStart > 0 && apiIdx > foldStart, "data-frozen-api-link must sit inside data-source-specialists");
});

test("Req 12 & 13: Nachtrag maps to glossary term, Saldo becomes Differenz, and TotalsStrip/cards omit bracketed official names", () => {
	// Req 12a: "Nachtrag" / "supplement" maps to nachtragshaushalt on first appearance.
	const deTracker = createSectionTermTracker("de", "req12-de");
	const deSegs = annotateTextWithTerms("inkl. 1. Nachtrag", deTracker);
	const deTerm = deSegs.find((s) => s.kind === "term" && s.term.termId === "nachtragshaushalt");
	assert.ok(deTerm, `DE "inkl. 1. Nachtrag" must trigger nachtragshaushalt popover: ${JSON.stringify(deSegs)}`);

	const enTracker = createSectionTermTracker("en", "req12-en");
	const enSegs = annotateTextWithTerms("incl. 1st supplement", enTracker);
	const enTerm = enSegs.find((s) => s.kind === "term" && s.term.termId === "nachtragshaushalt");
	assert.ok(enTerm, `EN "incl. 1st supplement" must trigger nachtragshaushalt popover: ${JSON.stringify(enSegs)}`);

	// Req 12b: no visible "Saldo" in DE user-facing copy strings.
	assert.doesNotMatch(copy.de.investments.labelInvestingBalance, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.investments.lowerLevelSummary, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.investments.trendColInvestingBalance, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.explain.coverage.internalLabel, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.supplements.page.measureOperating, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.supplements.page.measureInvesting, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.supplements.page.measureBalance, /saldo/i);

	// Req 13: main-path strip & card labels do not put official accounting names in brackets beside everyday names.
	assert.doesNotMatch(copy.de.totalsStrip.incomeLabel, /ordentliche Erträge/i);
	assert.doesNotMatch(copy.de.totalsStrip.expensesLabel, /ordentliche Aufwendungen/i);
	assert.doesNotMatch(copy.de.overview.planCardIncomeLabel, /ordentliche Erträge/i);
	assert.doesNotMatch(copy.de.overview.planCardExpensesLabel, /ordentliche Aufwendungen/i);
	assert.doesNotMatch(copy.en.totalsStrip.incomeLabel, /ordinary income/i);
	assert.doesNotMatch(copy.en.totalsStrip.expensesLabel, /ordinary expenses/i);
	assert.doesNotMatch(copy.en.overview.planCardIncomeLabel, /ordinary income/i);
	assert.doesNotMatch(copy.en.overview.planCardExpensesLabel, /ordinary expenses/i);
});
