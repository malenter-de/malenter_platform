import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { sumSentence as sumSentenceRaw, unitGapSentence as unitGapSentenceRaw } from "../src/lib/sum-sentence.ts";

const here = path.dirname(fileURLToPath(import.meta.url));
const sumSentence = (...args) => sumSentenceRaw(...args).replaceAll(/[\u00a0\u202f]/g, " ");
const unitGapSentence = (...args) => {
	const res = unitGapSentenceRaw(...args);
	return res === null ? null : res.replaceAll(/[\u00a0\u202f]/g, " ");
};

test("sumSentence says the rows add up only when they do", () => {
	assert.match(sumSentence([100, 200], 300, "de"), /Genau 300 €; die Zeilen ergeben zusammen diesen Betrag/);
	assert.equal(sumSentence([100, 201], 300, "de"), "Genau 300 €; die gerundeten Zeilen weichen davon um 1 € ab.");
	assert.equal(sumSentence([100, 201], 300, "en"), "Exact €300; the rounded rows differ from it by €1.");
	assert.equal(
		sumSentence([100, 250], 300, "de"),
		"Genau 300 €; die aufgeführten Zeilen ergeben zusammen 350 €.",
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
	assert.match(printedDifferDe, /Genau 13\.624\.100 € laut Teilplan/);
	assert.match(printedDifferDe, /Summe der Zeilen 13\.624\.000 €/);

	const printedRemainderDe = sumSentence([6_059_000, 283_000, 231_700], 6_573_700, "de", {
		roundedParts: { totalIsExactPrinted: true, hasCalculatedRemainder: true },
	});
	assert.match(printedRemainderDe, /Genau 6\.573\.700 € laut Teilplan/);
	assert.match(printedRemainderDe, /Rest rechnerisch ermittelt/);

	const printedEqualEn = sumSentence([6_000_000, 7_624_000], 13_624_000, "en", {
		roundedParts: { totalIsExactPrinted: true, hasCalculatedRemainder: false },
	});
	assert.match(printedEqualEn, /Exact €13,624,000 per partial plan/);
	assert.match(printedEqualEn, /rounded to €1,000/);
});

test("sumSentence covers parent-node, accounts-table and unreported totals", () => {
	assert.equal(sumSentence([], null, "de"), "");
	assert.equal(sumSentence([], null, "en"), "");

	assert.match(
		sumSentence([1_000_000], 1_000_000, "de", { parentNodeTotal: 1_250_000 }),
		/Genau 1\.000\.000 € in den aufgeführten Zeilen.*1\.250\.000 €.*250\.000 €/,
	);
	assert.match(
		sumSentence([1_300_000], 1_300_000, "en", { parentNodeTotal: 1_250_000 }),
		/Exact €1,300,000 across the listed rows.*€1,250,000.*difference €50,000/,
	);
	assert.match(
		sumSentence([1_000_000], 1_000_000, "de", { parentNodeTotal: 1_000_000 }),
		/Genau 1\.000\.000 €; die Zeilen ergeben zusammen diesen Betrag/,
	);

	assert.equal(
		sumSentence([999_999], 1_000_000, "de", {
			accountsTable: { roundingDiffActual: 1, hasAnyTableRoundingDiff: true },
		}),
		"Genau 1.000.000 €.",
	);
	assert.equal(
		sumSentence([1_000_000], 1_000_000, "de", {
			accountsTable: { roundingDiffActual: 0, hasAnyTableRoundingDiff: true },
		}),
		"Genau 1.000.000 €; die Zeilen ergeben zusammen diesen Betrag.",
	);
	assert.equal(
		sumSentence([1_000_000], 1_000_000, "en", {
			accountsTable: { roundingDiffActual: 0, hasAnyTableRoundingDiff: false },
		}),
		"Exact €1,000,000; the rows add up to this total.",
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

test("unitGapSentence formats account-item sum gaps and suppresses zero or tax-overview rounding gaps (hh-tax-home L-1)", () => {
	const check = { status: "gap", accounts_sum_eur: 995_000, printed_row_eur: 1_000_000, gap_eur: -5_000 };
	assert.match(
		unitGapSentence(check, { row: 1, hasTaxOverviewSource: false, locale: "de" }) ?? "",
		/Die aufgeführten Posten ergeben 995\.000 €.*1\.000\.000 €.*Abweichung: 5\.000 €/,
	);
	assert.match(
		unitGapSentence(check, { row: 1, hasTaxOverviewSource: false, locale: "en" }) ?? "",
		/The items listed add up to €995,000.*€1,000,000.*difference: €5,000/,
	);
	assert.equal(
		unitGapSentence(
			{ status: "rounding", accounts_sum_eur: 999_000, printed_row_eur: 1_000_000, gap_eur: -1_000 },
			{ row: 1, hasTaxOverviewSource: true, locale: "de" },
		),
		null,
		"tax-overview rounding gap must be suppressed",
	);
	assert.equal(
		unitGapSentence(
			{ status: "exact", accounts_sum_eur: 1_000_000, printed_row_eur: 1_000_000, gap_eur: 0 },
			{ row: 1, hasTaxOverviewSource: false, locale: "de" },
		),
		null,
		"zero gap produces no note",
	);
});

test("sumSentence is the single place across all of src/ formatting any sum-detail template", async () => {
	const srcDir = path.join(here, "../src");
	const files = await collectSourceFiles(srcDir);
	const forbidden = /\b(sumDetail\w*|explorerSumExact\w*|unitGapNote)\b/;
	for (const file of files) {
		const rel = path.relative(srcDir, file).replaceAll("\\", "/");
		if (rel === "lib/sum-sentence.ts" || rel.startsWith("copy/")) continue;
		const src = await readFile(file, "utf8");
		assert.doesNotMatch(src, forbidden, `src/${rel} must route sum sentences through sum-sentence.ts`);
	}

	// Scan both copy catalogues for any template containing "ergeben" / "add up" so no new row-sum
	// template can be added outside sum-sentence.ts without being explicitly classified.
	const sumKeys = new Set();
	const walkCopy = (obj, prefix = "") => {
		for (const [k, v] of Object.entries(obj)) {
			const fullKey = prefix ? `${prefix}.${k}` : k;
			if (typeof v === "string") {
				if (/\b(?:ergeben|add up)\b/i.test(v)) sumKeys.add(fullKey);
			} else if (v && typeof v === "object") {
				walkCopy(v, fullKey);
			}
		}
	};
	walkCopy(de);
	walkCopy(en);

	const nonRowSumAllowlist = new Set([
		"flow.mismatch",
		"investments.unitsMismatchAccounts",
		"investments.unitsMismatchPlan",
		"investments.commitmentsNote",
		"explorer.expensesBasisNote",
		"corrections.overallDiffRow",
		"pages.method.heldBackIntro",
		"pages.method.rounding.body",
		"pages.method.totals.body",
		"pages.method.sections.0.body",
		"pages.method.sections.1.body",
		"pages.method.sections.2.body",
	]);
	const sumSentenceSrc = await readFile(path.join(srcDir, "lib/sum-sentence.ts"), "utf8");
	for (const fullKey of sumKeys) {
		const leaf = fullKey.split(".").pop();
		if (nonRowSumAllowlist.has(fullKey)) continue;
		// Allow prose in method/data/glossary pages; enforce every explorer/income/accounts row-sum template lives in sum-sentence.ts.
		if (fullKey.startsWith("pages.method.") || fullKey.startsWith("pages.data.") || fullKey.startsWith("pages.glossary.")) {
			continue;
		}
		if (
			fullKey.startsWith("explorer.") ||
			fullKey.startsWith("income.") ||
			fullKey.startsWith("accountsItems.")
		) {
			assert.ok(
				sumSentenceSrc.includes(leaf),
				`copy key "${fullKey}" contains sum wording ("ergeben"/"add up") and must be owned by src/lib/sum-sentence.ts`,
			);
		}
	}
});
