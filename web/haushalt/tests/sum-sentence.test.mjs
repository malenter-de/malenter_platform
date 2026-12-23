import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { sumSentence as sumSentenceRaw } from "../src/lib/sum-sentence.ts";

const here = path.dirname(fileURLToPath(import.meta.url));
const sumSentence = (...args) => sumSentenceRaw(...args).replaceAll(/[\u00a0\u202f]/g, " ");

test("sumSentence says the rows add up only when they do", () => {
	assert.match(sumSentence([100, 200], 300, "de"), /genau 300 €; die Zeilen ergeben zusammen diesen Betrag/);
	assert.equal(sumSentence([100, 201], 300, "de"), "(genau 300 €; die gerundeten Zeilen weichen davon um 1 € ab).");
	assert.equal(sumSentence([100, 201], 300, "en"), "(exact €300; the rounded rows differ from it by €1).");
	assert.equal(
		sumSentence([100, 250], 300, "de"),
		"(genau 300 €; die aufgeführten Zeilen ergeben zusammen 350 €).",
		"more than one euro per row is no rounding",
	);
});

test("sumSentence covers rounded preliminary-report parts without claiming exact on rounded totals", () => {
	const roundedSumDe = sumSentence([1_000_000, 2_000_000], 3_000_000, "de", {
		roundedParts: { totalIsExactPrinted: false },
	});
	assert.doesNotMatch(roundedSumDe, /genau/i);
	assert.match(roundedSumDe, /3\.000\.000 €, auf 1\.000 € gerundet/);

	const roundedSumEn = sumSentence([1_000_000, 2_000_000], 3_000_000, "en", {
		roundedParts: { totalIsExactPrinted: false },
	});
	assert.doesNotMatch(roundedSumEn, /exact/i);
	assert.match(roundedSumEn, /€3,000,000, rounded to €1,000/);

	const printedDifferDe = sumSentence([6_000_000, 7_624_000], 13_624_100, "de", {
		roundedParts: { totalIsExactPrinted: true },
	});
	assert.match(printedDifferDe, /genau 13\.624\.100 € laut Teilplan/);
	assert.match(printedDifferDe, /Summe der Zeilen 13\.624\.000 €/);

	const printedRemainderDe = sumSentence([6_059_000, 283_000, 231_700], 6_573_700, "de", {
		roundedParts: { totalIsExactPrinted: true, hasCalculatedRemainder: true },
	});
	assert.match(printedRemainderDe, /genau 6\.573\.700 € laut Teilplan/);
	assert.match(printedRemainderDe, /Rest rechnerisch ermittelt/);

	const printedEqualEn = sumSentence([6_000_000, 7_624_000], 13_624_000, "en", {
		roundedParts: { totalIsExactPrinted: true, hasCalculatedRemainder: false },
	});
	assert.match(printedEqualEn, /exact €13,624,000 per partial plan/);
	assert.match(printedEqualEn, /rounded to €1,000/);
});

test("sumSentence is the single place formatting rounded and row-sum detail templates", async () => {
	const libDir = path.join(here, "../src/lib");
	const entries = await readdir(libDir, { withFileTypes: true });
	const forbidden = /\b(sumDetailRounded|sumDetailPrintedWithRoundedParts\w*|sumDetailRounding|sumDetailRowsDiffer)\b/;
	for (const entry of entries) {
		if (!entry.isFile() || !entry.name.endsWith(".ts") || entry.name === "sum-sentence.ts") continue;
		const src = await readFile(path.join(libDir, entry.name), "utf8");
		assert.doesNotMatch(src, forbidden, `src/lib/${entry.name} must route sum sentences through sumSentence()`);
	}
});
