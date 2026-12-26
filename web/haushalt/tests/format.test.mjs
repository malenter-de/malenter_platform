// Unit tests for German (de-DE) and English (en-GB) euro, share, signed change and date formatting.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
	formatDate,
	formatEuroExact,
	formatEuroShort,
	formatShare,
	formatSignedChange,
	formatSignedChangeExact,
	formatSignedShareChange,
} from "../src/lib/format.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const srcDir = path.join(pkgRoot, "src");

const NBSP = "\u00A0";
const MINUS = "\u2212";
const WJ = "\u2060";

test("formatEuroExact formats positive, negative and zero amounts in German and English", () => {
	assert.equal(formatEuroExact(31_156_300, "de"), `31.156.300${NBSP}€`);
	assert.equal(formatEuroExact(9_999, "de"), `9.999${NBSP}€`);
	assert.equal(formatEuroExact(0, "de"), `0${NBSP}€`);
	assert.equal(formatEuroExact(-0, "de"), `0${NBSP}€`);
	assert.equal(formatEuroExact(-1_250, "de"), `${MINUS}1.250${NBSP}€`);
	assert.equal(formatEuroExact(-31_156_300, "de"), `${MINUS}31.156.300${NBSP}€`);

	assert.equal(formatEuroExact(31_156_300, "en"), "€31,156,300");
	assert.equal(formatEuroExact(9_999, "en"), "€9,999");
	assert.equal(formatEuroExact(0, "en"), "€0");
	assert.equal(formatEuroExact(-0, "en"), "€0");
	assert.equal(formatEuroExact(-1_250, "en"), `${MINUS}${WJ}€1,250`);
	assert.equal(formatEuroExact(-31_156_300, "en"), `${MINUS}${WJ}€31,156,300`);
});

test("formatEuroShort uses locale units and exact form below 10,000", () => {
	assert.equal(formatEuroShort(31_156_300, "de"), `31,2${NBSP}Mio.${NBSP}€`);
	assert.equal(formatEuroShort(20_000_000, "de"), `20,0${NBSP}Mio.${NBSP}€`);
	assert.equal(formatEuroShort(845_000, "de"), `845${NBSP}Tsd.${NBSP}€`);
	assert.equal(formatEuroShort(10_000, "de"), `10${NBSP}Tsd.${NBSP}€`);
	assert.equal(formatEuroShort(9_999, "de"), `9.999${NBSP}€`);
	assert.equal(formatEuroShort(0, "de"), `0${NBSP}€`);
	assert.equal(formatEuroShort(-0, "de"), `0${NBSP}€`);
	assert.equal(formatEuroShort(-9_999, "de"), `${MINUS}9.999${NBSP}€`);
	assert.equal(formatEuroShort(-845_000, "de"), `${MINUS}845${NBSP}Tsd.${NBSP}€`);
	assert.equal(formatEuroShort(-31_156_300, "de"), `${MINUS}31,2${NBSP}Mio.${NBSP}€`);
	assert.equal(formatEuroShort(999_600, "de"), `1,0${NBSP}Mio.${NBSP}€`);
	assert.equal(formatEuroShort(1_250_000_000, "de"), `1,3${NBSP}Mrd.${NBSP}€`);

	assert.equal(formatEuroShort(31_156_300, "en"), `€31.2${NBSP}million`);
	assert.equal(formatEuroShort(20_000_000, "en"), `€20.0${NBSP}million`);
	assert.equal(formatEuroShort(845_000, "en"), `€845${NBSP}thousand`);
	assert.equal(formatEuroShort(10_000, "en"), `€10${NBSP}thousand`);
	assert.equal(formatEuroShort(9_999, "en"), "€9,999");
	assert.equal(formatEuroShort(0, "en"), "€0");
	assert.equal(formatEuroShort(-0, "en"), "€0");
	assert.equal(formatEuroShort(-9_999, "en"), `${MINUS}${WJ}€9,999`);
	assert.equal(formatEuroShort(-845_000, "en"), `${MINUS}${WJ}€845${NBSP}thousand`);
	assert.equal(formatEuroShort(-31_156_300, "en"), `${MINUS}${WJ}€31.2${NBSP}million`);
	assert.equal(formatEuroShort(999_600, "en"), `€1.0${NBSP}million`);
	assert.equal(formatEuroShort(1_250_000_000, "en"), `€1.3${NBSP}billion`);
});

test("formatShare formats fractions as German and English percentages", () => {
	assert.equal(formatShare(0.5, "de"), `50,0${NBSP}%`);
	assert.equal(formatShare(0.35, "de"), `35,0${NBSP}%`);
	assert.equal(formatShare(0, "de"), `0,0${NBSP}%`);
	assert.equal(formatShare(-0, "de"), `0,0${NBSP}%`);
	assert.equal(formatShare(-0.123, "de"), `${MINUS}12,3${NBSP}%`);

	assert.equal(formatShare(0.5, "en"), "50.0%");
	assert.equal(formatShare(0.35, "en"), "35.0%");
	assert.equal(formatShare(0, "en"), "0.0%");
	assert.equal(formatShare(-0, "en"), "0.0%");
	assert.equal(formatShare(-0.123, "en"), `${MINUS}12.3%`);
});

test("formatSignedChange and exact/percent variants mark direction and leave zero unsigned", () => {
	assert.equal(formatSignedChange(500_000, "de"), `+500${NBSP}Tsd.${NBSP}€`);
	assert.equal(formatSignedChange(31_156_300, "de"), `+31,2${NBSP}Mio.${NBSP}€`);
	assert.equal(formatSignedChange(500, "de"), `+500${NBSP}€`);
	assert.equal(formatSignedChange(0, "de"), `0${NBSP}€`);
	assert.equal(formatSignedChange(-0, "de"), `0${NBSP}€`);
	assert.equal(formatSignedChange(-500, "de"), `${MINUS}500${NBSP}€`);
	assert.equal(formatSignedChange(-845_000, "de"), `${MINUS}845${NBSP}Tsd.${NBSP}€`);
	assert.equal(formatSignedChange(-2_400_000, "de"), `${MINUS}2,4${NBSP}Mio.${NBSP}€`);

	assert.equal(formatSignedChangeExact(500_000, "de"), `+500.000${NBSP}€`);
	assert.equal(formatSignedChangeExact(0, "de"), `0${NBSP}€`);
	assert.equal(formatSignedChangeExact(-500_000, "de"), `${MINUS}500.000${NBSP}€`);

	assert.equal(formatSignedShareChange(0.042, "de"), `+4,2${NBSP}%`);
	assert.equal(formatSignedShareChange(0, "de"), `0,0${NBSP}%`);
	assert.equal(formatSignedShareChange(-0.042, "de"), `${MINUS}4,2${NBSP}%`);

	assert.equal(formatSignedChange(500_000, "en"), `+${WJ}€500${NBSP}thousand`);
	assert.equal(formatSignedChange(31_156_300, "en"), `+${WJ}€31.2${NBSP}million`);
	assert.equal(formatSignedChange(500, "en"), `+${WJ}€500`);
	assert.equal(formatSignedChange(0, "en"), "€0");
	assert.equal(formatSignedChange(-0, "en"), "€0");
	assert.equal(formatSignedChange(-500, "en"), `${MINUS}${WJ}€500`);
	assert.equal(formatSignedChange(-845_000, "en"), `${MINUS}${WJ}€845${NBSP}thousand`);
	assert.equal(formatSignedChange(-2_400_000, "en"), `${MINUS}${WJ}€2.4${NBSP}million`);

	assert.equal(formatSignedChangeExact(500_000, "en"), `+${WJ}€500,000`);
	assert.equal(formatSignedChangeExact(0, "en"), "€0");
	assert.equal(formatSignedChangeExact(-500_000, "en"), `${MINUS}${WJ}€500,000`);

	assert.equal(formatSignedShareChange(0.042, "en"), "+4.2%");
	assert.equal(formatSignedShareChange(0, "en"), "0.0%");
	assert.equal(formatSignedShareChange(-0.042, "en"), `${MINUS}4.2%`);
});

test("formatDate formats ISO dates in German and English and rejects invalid timestamps", () => {
	assert.equal(formatDate("2026-01-15T10:00:00Z", "de"), "15. Januar 2026");
	assert.equal(formatDate("2026-01-15T10:00:00Z", "en"), "15 January 2026");
	assert.throws(() => formatDate("not-a-date", "de"), /Invalid ISO timestamp/);
	assert.throws(() => formatDate("not-a-date", "en"), /Invalid ISO timestamp/);
});

async function collectSourceFiles(dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectSourceFiles(fullPath)));
		} else if (entry.isFile() && /\.(ts|js|mjs|astro|svelte)$/.test(entry.name)) {
			files.push(fullPath);
		}
	}
	return files;
}

test("short-number unit words live only in src/copy/ catalogues (L4)", async () => {
	const copyDir = path.join(srcDir, "copy");
	const files = await collectSourceFiles(srcDir);
	// Refuse short-amount scale words in string literals outside src/copy/.
	const forbiddenUnitLiteral = /["'](?:Mio\.|Tsd\.|Mrd\.|million|thousand|billion)["']/;
	for (const filePath of files) {
		if (filePath.startsWith(`${copyDir}${path.sep}`)) continue;
		const content = await readFile(filePath, "utf8");
		const rel = path.relative(pkgRoot, filePath);
		assert.equal(
			forbiddenUnitLiteral.test(content),
			false,
			`Short-number unit word literal found outside src/copy/ in ${rel}`,
		);
	}
});

test("hh-arch-caveats Req 1: formatEuroShort agrees with Python haushalt.caveats.changes_short_form on boundary pairs", () => {
	const repoRoot = path.resolve(pkgRoot, "../..");
	const pyBin = path.join(repoRoot, ".venv/bin/python");
	const python = existsSync(pyBin) ? pyBin : "python3";
	const pairs = [
		// Plan 2024 4x50k example: both round to "27,2 Mio. €" -> changes_short_form is false.
		[27_211_900, 27_161_900],
		// Crossing a 0.1 Mio. boundary -> changes_short_form is true.
		[27_250_000, 27_149_999],
		// Below 10,000 exact boundary.
		[9_999, 9_998],
		[9_999, 10_000],
		[10_000, 10_499],
		[10_000, 10_500],
		// Thousand-to-million boundary (999,500 rounds to 1.0 Mio.).
		[999_499, 999_500],
		[999_500, 1_049_999],
		[999_500, 1_050_000],
		// Million-to-billion boundary.
		[999_949_999, 999_950_000],
		// Negative and zero symmetries.
		[0, 0],
		[-27_211_900, -27_161_900],
		[-999_499, -999_500],
		[-10_499, -10_500],
	];
	const pyResults = JSON.parse(
		execFileSync(
			python,
			[
				"-c",
				"import json, sys; from haushalt.caveats import changes_short_form; print(json.dumps([changes_short_form(a, b) for a, b in json.loads(sys.argv[1])]))",
				JSON.stringify(pairs),
			],
			{ cwd: repoRoot, encoding: "utf8" },
		),
	);
	for (let i = 0; i < pairs.length; i++) {
		const [a, b] = pairs[i];
		for (const locale of ["de", "en"]) {
			const jsChanged = formatEuroShort(a, locale) !== formatEuroShort(b, locale);
			assert.equal(
				jsChanged,
				pyResults[i],
				`short-form mismatch for (${a}, ${b}) in ${locale}: JS=${formatEuroShort(a, locale)} vs ${formatEuroShort(b, locale)}, Python=${pyResults[i]}`,
			);
		}
	}
});
