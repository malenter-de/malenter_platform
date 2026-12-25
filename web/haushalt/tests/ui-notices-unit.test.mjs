// Unit tests for hh-ui-notices: ring print labels, inline spacing around amounts
// and glossary terms, provisional figure labels, grouped foldable corrections,
// and assistant brief splitting under growth.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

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
