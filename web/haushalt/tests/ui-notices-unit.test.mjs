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
