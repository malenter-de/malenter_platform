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

test("sumSentence covers parent-node, accounts-table and unreported totals", () => {
	assert.equal(sumSentence([], null, "de"), "");
	assert.equal(sumSentence([], null, "en"), "");

	assert.match(
		sumSentence([1_000_000], 1_000_000, "de", { parentNodeTotal: 1_250_000 }),
		/genau 1\.000\.000 € in den aufgeführten Zeilen.*1\.250\.000 €.*250\.000 €/,
	);
	assert.match(
		sumSentence([1_300_000], 1_300_000, "en", { parentNodeTotal: 1_250_000 }),
		/exact €1,300,000 across the listed rows.*€1,250,000.*difference €50,000/,
	);
	assert.match(
		sumSentence([1_000_000], 1_000_000, "de", { parentNodeTotal: 1_000_000 }),
		/genau 1\.000\.000 €; die Zeilen ergeben zusammen diesen Betrag/,
	);

	assert.equal(
		sumSentence([999_999], 1_000_000, "de", {
			accountsTable: { roundingDiffActual: 1, hasAnyTableRoundingDiff: true },
		}),
		"(genau 1.000.000 €).",
	);
	assert.equal(
		sumSentence([1_000_000], 1_000_000, "de", {
			accountsTable: { roundingDiffActual: 0, hasAnyTableRoundingDiff: true },
		}),
		"(genau 1.000.000 €; die Zeilen ergeben zusammen diesen Betrag).",
	);
	assert.equal(
		sumSentence([1_000_000], 1_000_000, "en", {
			accountsTable: { roundingDiffActual: 0, hasAnyTableRoundingDiff: false },
		}),
		"(exact €1,000,000; the rows add up to this total, shares are rounded).",
	);
});

async function collectSourceFiles(dir) {
	const out = [];
	const entries = await readdir(dir, { withFileTypes: true });
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			out.push(...(await collectSourceFiles(full)));
		} else if (entry.isFile() && /\.(ts|js|mjs|astro|svelte)$/.test(entry.name)) {
			out.push(full);
		}
	}
	return out;
}

test("sumSentence is the single place across all of src/ formatting any sum-detail template", async () => {
	const srcDir = path.join(here, "../src");
	const files = await collectSourceFiles(srcDir);
	const forbidden = /\b(sumDetail\w*|explorerSumExact\w*)\b/;
	for (const file of files) {
		const rel = path.relative(srcDir, file).replaceAll("\\", "/");
		if (rel === "lib/sum-sentence.ts" || rel.startsWith("copy/")) continue;
		const src = await readFile(file, "utf8");
		assert.doesNotMatch(src, forbidden, `src/${rel} must route sum sentences through sumSentence()`);
	}
});
