// Unit tests for population denominator selection, per-resident amount rounding
// and exact quotient formatting, and planning-year marks.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { formatDate, formatEuroCents, formatInteger, formatSignedEuroCents } from "../src/lib/format.ts";
import {
	buildPerCapitaMultiYearNote,
	computePerCapitaAmount,
	resolvePopulationDenominator,
} from "../src/lib/population.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

const NBSP = "\u00A0";

function makePopulation(figures) {
	return {
		release: {
			label: "2026-01-20.1",
			released_at: "2026-01-20T10:00:00Z",
			licence: "DL-DE-BY-2.0",
		},
		source: {
			title: "Bevölkerung der Gemeinden in Musterland",
			publisher: "Statistisches Landesamt Musterland",
			address: "https://example.invalid/musterland/bevoelkerung",
			licence: "DL-DE-BY-2.0",
		},
		area: { ars: "999990000000", name: "Musterstadt" },
		figures: figures.map((f, idx) => ({
			reference_date: f.date,
			residents: f.residents,
			male: null,
			female: null,
			basis: f.basis ?? "Zensus 2022",
			official_url: `https://example.invalid/pop-${idx}.xlsx`,
			sha256: String(idx + 1).padStart(64, "0"),
		})),
	};
}

test("resolvePopulationDenominator picks 31 Dec of prior year, falls back to newest earlier, never uses post-start figures, and marks planning years", () => {
	const pop = makePopulation([
		{ date: "2021-12-31", residents: 9850, basis: "Zensus 2011" },
		{ date: "2023-12-31", residents: 10000, basis: "Zensus 2022" },
		{ date: "2024-12-31", residents: 10200, basis: "Zensus 2022" },
	]);

	// Exact 31 Dec of year before (2025 -> 2024-12-31).
	const d2025 = resolvePopulationDenominator(pop, 2025, "plan");
	assert.ok(d2025);
	assert.equal(d2025.referenceDate, "2024-12-31");
	assert.equal(d2025.residents, 10200);
	assert.equal(d2025.isFallbackDate, false);
	assert.equal(d2025.isPlanning, false);

	// Missing 2022-12-31 -> 2023 falls back to 2021-12-31 (newest before 2022-12-31), NOT 2023-12-31.
	const d2023 = resolvePopulationDenominator(pop, 2023, "actual");
	assert.ok(d2023);
	assert.equal(d2023.referenceDate, "2021-12-31");
	assert.equal(d2023.residents, 9850);
	assert.equal(d2023.isFallbackDate, true);
	assert.equal(d2023.isPlanning, false);

	// Missing 2025-12-31 -> 2026 falls back to 2024-12-31.
	const d2026 = resolvePopulationDenominator(pop, 2026, "plan");
	assert.ok(d2026);
	assert.equal(d2026.referenceDate, "2024-12-31");
	assert.equal(d2026.residents, 10200);
	assert.equal(d2026.isFallbackDate, true);
	assert.equal(d2026.isPlanning, false);

	// Year 2021 has NO figure on or before 2020-12-31 -> must return null (never use 2021-12-31 after start of 2021!).
	assert.equal(resolvePopulationDenominator(pop, 2021, "actual"), null);

	// Year 2022 has exact 2021-12-31.
	const d2022 = resolvePopulationDenominator(pop, 2022, "actual");
	assert.ok(d2022);
	assert.equal(d2022.referenceDate, "2021-12-31");
	assert.equal(d2022.isFallbackDate, false);

	// Planning year 2027 uses newest official figure (2024-12-31) and carries isPlanning: true.
	const d2027 = resolvePopulationDenominator(pop, 2027, "planning");
	assert.ok(d2027);
	assert.equal(d2027.referenceDate, "2024-12-31");
	assert.equal(d2027.residents, 10200);
	assert.equal(d2027.isPlanning, true);

	// Null population or empty figures -> null.
	assert.equal(resolvePopulationDenominator(null, 2026, "plan"), null);
	assert.equal(resolvePopulationDenominator(makePopulation([]), 2026, "plan"), null);
});

test("computePerCapitaAmount rounds to whole euros and preserves exact cents quotient in both locales", () => {
	const pop = makePopulation([{ date: "2025-12-31", residents: 10300 }]);
	const denom = resolvePopulationDenominator(pop, 2026, "plan");
	assert.ok(denom);

	// 20,000,000 / 10,300 = 1941.74757... -> rounded 1,942; exact 1,941.75
	const deExp = computePerCapitaAmount(20_000_000, denom, "de", false);
	assert.ok(deExp);
	assert.equal(deExp.roundedEur, 1942);
	assert.equal(deExp.roundedFormatted, `1.942${NBSP}€`);
	assert.equal(deExp.exactFormatted, `1.941,75${NBSP}€`);
	assert.equal(deExp.roundedLabel, `1.942${NBSP}€ je Einwohnerin und Einwohner`);
	assert.equal(deExp.exactLabel, `1.941,75${NBSP}€ je Einwohnerin und Einwohner`);

	const enExp = computePerCapitaAmount(20_000_000, denom, "en", false);
	assert.ok(enExp);
	assert.equal(enExp.roundedEur, 1942);
	assert.equal(enExp.roundedFormatted, "€1,942");
	assert.equal(enExp.exactFormatted, "€1,941.75");
	assert.equal(enExp.roundedLabel, "€1,942 per resident");
	assert.equal(enExp.exactLabel, "€1,941.75 per resident");

	// Signed positive and negative results (500,000 / 10,300 = 48.54368... -> +49 / +48.54).
	const deResPos = computePerCapitaAmount(500_000, denom, "de", true);
	assert.ok(deResPos);
	assert.equal(deResPos.roundedFormatted, `+49${NBSP}€`);
	assert.equal(deResPos.exactFormatted, `+48,54${NBSP}€`);

	const enResNeg = computePerCapitaAmount(-500_000, denom, "en", true);
	assert.ok(enResNeg);
	assert.equal(enResNeg.roundedFormatted, "\u2212€49");
	assert.equal(enResNeg.exactFormatted, "\u2212€48.54");

	// Zero stays unsigned.
	const zero = computePerCapitaAmount(0, denom, "de", true);
	assert.ok(zero);
	assert.equal(zero.roundedFormatted, `0${NBSP}€`);
	assert.equal(zero.exactFormatted, `0,00${NBSP}€`);

	// Null amount or null denominator -> null.
	assert.equal(computePerCapitaAmount(null, denom, "de"), null);
	assert.equal(computePerCapitaAmount(1000, null, "de"), null);
});

test("computePerCapitaAmount rounds exact halves symmetrically away from zero (L1)", () => {
	const pop = makePopulation([{ date: "2025-12-31", residents: 10_000 }]);
	const denom = resolvePopulationDenominator(pop, 2026, "plan");
	assert.ok(denom);

	const posHalf = computePerCapitaAmount(485_000, denom, "de", true);
	const negHalf = computePerCapitaAmount(-485_000, denom, "de", true);
	assert.ok(posHalf && negHalf);
	assert.equal(posHalf.roundedEur, 49);
	assert.equal(negHalf.roundedEur, -49);
	assert.equal(negHalf.roundedFormatted, `\u221249${NBSP}€`);
	assert.equal(negHalf.exactFormatted, `\u221248,50${NBSP}€`);

	// Exact negative half below zero (-0.5 -> -1) and small negative below half (-0.4999 -> 0, not -0).
	const negUnitHalf = computePerCapitaAmount(-5_000, denom, "de", true);
	const negBelowHalf = computePerCapitaAmount(-4_999, denom, "de", true);
	assert.ok(negUnitHalf && negBelowHalf);
	assert.equal(negUnitHalf.roundedEur, -1);
	assert.equal(negBelowHalf.roundedEur, 0);
	assert.equal(Object.is(negBelowHalf.roundedEur, -0), false);
});

test("format helpers format resident counts, euro cents, and ISO calendar dates", () => {
	assert.equal(formatInteger(10300, "de"), "10.300");
	assert.equal(formatInteger(10300, "en"), "10,300");
	assert.equal(formatEuroCents(1941.7475, "de"), `1.941,75${NBSP}€`);
	assert.equal(formatEuroCents(1941.7475, "en"), "€1,941.75");
	assert.equal(formatSignedEuroCents(48.5436, "de"), `+48,54${NBSP}€`);
	assert.equal(formatSignedEuroCents(-48.5436, "en"), "\u2212€48.54");
	assert.equal(formatDate("2025-12-31", "de"), "31. Dezember 2025");
	assert.equal(formatDate("2025-12-31", "en"), "31 December 2025");
});

test("buildPerCapitaMultiYearNote detects census break (Req 9) and excludes planning denominators from fallback wording (Req 10)", () => {
	const pop = makePopulation([
		{ date: "2021-12-31", residents: 9850, basis: "Zensus 2011" },
		{ date: "2022-12-31", residents: 9900, basis: "Zensus 2022" },
		{ date: "2023-12-31", residents: 10000, basis: "Zensus 2022" },
		{ date: "2024-12-31", residents: 10200, basis: "Zensus 2022" },
		{ date: "2025-12-31", residents: 10300, basis: "Zensus 2022" },
	]);

	// 1. Multi-year series spanning 2022 (uses 2021-12-31, Zensus 2011) .. 2026 (uses 2025-12-31, Zensus 2022)
	// plus planning year 2027 (isFallbackDate: true, isPlanning: true).
	const crossing = [
		resolvePopulationDenominator(pop, 2022, "actual"),
		resolvePopulationDenominator(pop, 2023, "actual"),
		resolvePopulationDenominator(pop, 2026, "plan"),
		resolvePopulationDenominator(pop, 2027, "planning"),
	].filter(Boolean);

	const noteDe = buildPerCapitaMultiYearNote(pop, crossing, "de");
	assert.ok(noteDe?.censusBreak, "DE: series crossing Zensus 2011 -> Zensus 2022 must carry censusBreak note");
	assert.equal(noteDe.censusBreak.bases, "Zensus 2011 → Zensus 2022");
	assert.equal(noteDe.censusBreak.basesLang, undefined);
	assert.equal(
		noteDe.beforePublisher.includes("fehlt dieser Tag"),
		false,
		"Req 10 (DE): planning-only fallback must not say 'fehlt dieser Tag'",
	);

	const noteEn = buildPerCapitaMultiYearNote(pop, crossing, "en");
	assert.ok(noteEn?.censusBreak, "EN: series crossing Zensus 2011 -> Zensus 2022 must carry censusBreak note");
	assert.equal(noteEn.censusBreak.bases, "Zensus 2011 → Zensus 2022");
	assert.equal(noteEn.censusBreak.basesLang, "de");
	assert.equal(
		noteEn.beforePublisher.includes("where that day is absent"),
		false,
		"Req 10 (EN): planning-only fallback must not say 'where that day is absent'",
	);

	// 2. Series using only Zensus 2022 denominators -> no censusBreak note.
	const singleBasis = [
		resolvePopulationDenominator(pop, 2023, "actual"),
		resolvePopulationDenominator(pop, 2026, "plan"),
		resolvePopulationDenominator(pop, 2027, "planning"),
	].filter(Boolean);
	assert.equal(buildPerCapitaMultiYearNote(pop, singleBasis, "de")?.censusBreak, undefined);
	assert.equal(buildPerCapitaMultiYearNote(pop, singleBasis, "en")?.censusBreak, undefined);

	// 3. When a non-planning year genuinely lacks its 31 Dec prior-year count, fallback wording DOES appear.
	const missingPop = makePopulation([{ date: "2024-12-31", residents: 10200, basis: "Zensus 2022" }]);
	const withRealFallback = [
		resolvePopulationDenominator(missingPop, 2025, "plan"),
		resolvePopulationDenominator(missingPop, 2026, "plan"),
	].filter(Boolean);
	assert.ok(
		buildPerCapitaMultiYearNote(missingPop, withRealFallback, "de")?.beforePublisher.includes("fehlt dieser Tag"),
		"Req 10 (DE): real non-planning fallback must still say 'fehlt dieser Tag'",
	);
	assert.ok(
		buildPerCapitaMultiYearNote(missingPop, withRealFallback, "en")?.beforePublisher.includes(
			"where that day is absent",
		),
		"Req 10 (EN): real non-planning fallback must still say 'where that day is absent'",
	);
});

test("every exported function in src/lib/population.ts is used in src/ (L4)", async () => {
	const popPath = path.join(pkgRoot, "src/lib/population.ts");
	const popSrc = await readFile(popPath, "utf8");
	const exportedFns = [...popSrc.matchAll(/export\s+function\s+(\w+)/g)].map((m) => m[1]);
	assert.ok(exportedFns.length > 0, "src/lib/population.ts must export functions");

	const srcRoot = path.join(pkgRoot, "src");
	const otherSources = [];
	const walk = async (dir) => {
		for (const entry of await readdir(dir, { withFileTypes: true })) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) await walk(full);
			else if (full !== popPath && /\.(ts|astro|svelte|mjs)$/.test(entry.name)) {
				otherSources.push(await readFile(full, "utf8"));
			}
		}
	};
	await walk(srcRoot);
	const combined = otherSources.join("\n");
	for (const fn of exportedFns) {
		assert.match(
			combined,
			new RegExp(`\\b${fn}\\b`),
			`exported function ${fn} in src/lib/population.ts is unused in src/`,
		);
	}
});

test("Req 5: prepending historical 2000-2017 figures leaves 2019+ fixture per-resident figures identical and applies prior-year 31 Dec rule before 2019", async () => {
	const fixturePath = path.join(pkgRoot, "tests/fixture/population/api/v1/population/999990000000.json");
	const original = JSON.parse(await readFile(fixturePath, "utf8"));

	const historicalFigures = [
		{
			reference_date: "2000-12-31",
			residents: 9700,
			male: null,
			female: null,
			basis: "Volkszählung 1987",
			official_url: "https://example.invalid/musterland/timeline/999/",
			sha256: "2000000000000000000000000000000000000000000000000000000000000000",
			source_id: "musterland_population_timeline",
		},
		{
			reference_date: "2010-12-31",
			residents: 9810,
			male: null,
			female: null,
			basis: "Volkszählung 1987",
			official_url: "https://example.invalid/musterland/timeline/999/",
			sha256: "2000000000000000000000000000000000000000000000000000000000000000",
			source_id: "musterland_population_timeline",
		},
		{
			reference_date: "2011-12-31",
			residents: 9500,
			male: null,
			female: null,
			basis: "Zensus 2011",
			official_url: "https://example.invalid/musterland/timeline/999/",
			sha256: "2000000000000000000000000000000000000000000000000000000000000000",
			source_id: "musterland_population_timeline",
		},
		{
			reference_date: "2017-12-31",
			residents: 9650,
			male: null,
			female: null,
			basis: "Zensus 2011",
			official_url: "https://example.invalid/musterland/timeline/999/",
			sha256: "2000000000000000000000000000000000000000000000000000000000000000",
			source_id: "musterland_population_timeline",
		},
		{
			reference_date: "2018-12-31",
			residents: 9800,
			male: 4800,
			female: 5000,
			basis: "Zensus 2011",
			official_url: "https://example.invalid/musterland/bevoelkerung-2018.xlsx",
			sha256: "1000000000000000000000000000000000000000000000000000000000000000",
			source_id: "musterland_population",
		},
	];

	// Extend the fixture's 2021..2025 series with 2018..2020 (or compare every year already in the fixture: 2022..2027).
	const extended = {
		...original,
		sources: [
			{ id: "musterland_population", ...original.source },
			{
				id: "musterland_population_timeline",
				title: "Bevölkerungsstand nach Altersgruppen in Musterstadt am 31.12.",
				publisher: original.source.publisher,
				address: original.source.address,
				licence: original.source.licence,
			},
		],
		figures: [...historicalFigures, ...original.figures.map((fig) => ({ ...fig, source_id: "musterland_population" }))],
	};

	// Every fiscal year from 2019 on covered by the existing fixture (2022..2027) resolves identically.
	for (const [year, status] of [
		[2022, "actual"],
		[2023, "actual"],
		[2024, "actual"],
		[2025, "plan"],
		[2026, "plan"],
		[2027, "planning"],
	]) {
		const before = resolvePopulationDenominator(original, year, status);
		const after = resolvePopulationDenominator(extended, year, status);
		assert.ok(before && after);
		assert.equal(after.referenceDate, before.referenceDate, `year ${year}: referenceDate unchanged`);
		assert.equal(after.residents, before.residents, `year ${year}: residents unchanged`);
		assert.equal(after.isFallbackDate, before.isFallbackDate, `year ${year}: fallback flag unchanged`);
		assert.equal(after.isPlanning, before.isPlanning, `year ${year}: planning flag unchanged`);
		assert.deepEqual(
			computePerCapitaAmount(20_000_000, after, "de", false),
			computePerCapitaAmount(20_000_000, before, "de", false),
			`year ${year}: DE per-capita amount unchanged`,
		);
		assert.deepEqual(
			computePerCapitaAmount(20_000_000, after, "en", false),
			computePerCapitaAmount(20_000_000, before, "en", false),
			`year ${year}: EN per-capita amount unchanged`,
		);
	}

	// Years before 2019 follow "31 December of the year before", never post-start counts.
	assert.equal(resolvePopulationDenominator(extended, 2000, "actual"), null);
	const d2001 = resolvePopulationDenominator(extended, 2001, "actual");
	assert.equal(d2001?.referenceDate, "2000-12-31");
	assert.equal(d2001?.figure.basis, "Volkszählung 1987");
	assert.equal(d2001?.isFallbackDate, false);

	const d2011 = resolvePopulationDenominator(extended, 2011, "actual");
	assert.equal(d2011?.referenceDate, "2010-12-31");
	assert.equal(d2011?.figure.basis, "Volkszählung 1987");

	const d2012 = resolvePopulationDenominator(extended, 2012, "actual");
	assert.equal(d2012?.referenceDate, "2011-12-31");
	assert.equal(d2012?.figure.basis, "Zensus 2011");

	const d2018 = resolvePopulationDenominator(extended, 2018, "actual");
	assert.equal(d2018?.referenceDate, "2017-12-31");
	assert.equal(d2018?.figure.basis, "Zensus 2011");

	const d2019 = resolvePopulationDenominator(extended, 2019, "actual");
	assert.equal(d2019?.referenceDate, "2018-12-31");
	assert.equal(d2019?.residents, 9800);

	// Multi-year series across all three census eras surfaces both breaks in chronological order.
	const spanNote = buildPerCapitaMultiYearNote(
		extended,
		[d2001, d2012, resolvePopulationDenominator(extended, 2026, "plan")].filter(Boolean),
		"de",
	);
	assert.equal(spanNote?.censusBreak?.bases, "Volkszählung 1987 → Zensus 2011 → Zensus 2022");
});
