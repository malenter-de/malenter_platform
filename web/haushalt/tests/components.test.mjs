// Server-side render tests for LevelExplorer, UnitColumnsChart and BudgetTable
// using Svelte 5's compiler and server renderer, plus boundary verification
// that no Svelte component imports catalogues, locales or formatters.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const componentsDir = path.join(pkgRoot, "src/components");

async function compileSvelteToDataUrl(filePath, cache = new Map()) {
	if (cache.has(filePath)) return cache.get(filePath);
	const source = await readFile(filePath, "utf8");
	const compiled = compile(source, {
		filename: filePath,
		generate: "server",
		css: "injected",
	});
	let code = compiled.js.code;

	// Recursively compile relative .svelte imports (e.g. BarRow.svelte inside LevelExplorer.svelte).
	for (const match of [...code.matchAll(/from\s+["'](\.[^"']+\.svelte)["']/g)]) {
		const relSpec = match[1];
		const targetPath = path.resolve(path.dirname(filePath), relSpec);
		const targetUrl = await compileSvelteToDataUrl(targetPath, cache);
		code = code
			.replaceAll(`'${relSpec}'`, JSON.stringify(targetUrl))
			.replaceAll(`"${relSpec}"`, JSON.stringify(targetUrl));
	}

	for (const specifier of ["svelte/internal/server", "d3-scale", "d3-shape"]) {
		const resolved = import.meta.resolve(specifier);
		code = code
			.replaceAll(`'${specifier}'`, JSON.stringify(resolved))
			.replaceAll(`"${specifier}"`, JSON.stringify(resolved));
	}

	const url = `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
	cache.set(filePath, url);
	return url;
}

async function loadSvelteComponent(filename) {
	const url = await compileSvelteToDataUrl(path.join(componentsDir, filename));
	const mod = await import(url);
	return mod.default;
}

test("no Svelte component imports a catalogue, locale module, or formatter", async () => {
	const entries = await readdir(componentsDir);
	const svelteFiles = entries.filter((name) => name.endsWith(".svelte"));
	assert.ok(svelteFiles.length >= 4, "Expected at least 4 Svelte components");
	for (const file of svelteFiles) {
		const source = await readFile(path.join(componentsDir, file), "utf8");
		assert.doesNotMatch(source, /from\s+["'][^"']*(?:copy|i18n|format)/, `${file} must not import copy/i18n/format`);
	}
});

test("LevelExplorer SSR renders the switch, ring with outer context and 7+Other, the change table, and full BarRow list", async () => {
	const LevelExplorer = await loadSvelteComponent("LevelExplorer.svelte");
	const rows = Array.from({ length: 9 }, (_, i) => ({
		id: `child-${i}`,
		label: `Produkt ${i + 1}`,
		labelLang: "de",
		amountShort: `${9 - i}00 Tsd. €`,
		amountExact: `${9 - i}00.000 €`,
		shareLabel: "11,1 %",
		share: (9 - i) / 45,
		colorSlot: i < 7 ? String(i + 1) : "other",
		segmentKey: i < 7 ? String(i) : "other",
		href: `/2026/einheit/p-${i}/`,
	}));
	const periodColumns = [
		{ fiscalYear: 2024, role: "actual", heading: "Ist 2024", isActual: true },
		{ fiscalYear: 2025, role: "previous_plan", heading: "Plan 2025", isActual: false },
		{ fiscalYear: 2026, role: "plan", heading: "Plan 2026", isActual: false },
	];
	const segments = [
		...rows.slice(0, 7).map((r, i) => ({
			key: String(i),
			label: r.label,
			labelLang: "de",
			isOther: false,
			amountShort: r.amountShort,
			amountExact: r.amountExact,
			shareLabel: r.shareLabel,
			shareDirectLabel: `${Math.round(r.share * 100)} %`,
			share: r.share,
			value: (9 - i) * 100_000,
			colorSlot: r.colorSlot,
			href: r.href,
			yearValues: [
				{ fiscalYear: 2024, role: "actual", value: (8 - i) * 100_000 },
				{ fiscalYear: 2025, role: "previous_plan", value: (9 - i) * 95_000 },
				{ fiscalYear: 2026, role: "plan", value: (9 - i) * 100_000 },
			],
			fromAmountShort: `${(9 - i) * 95} Tsd. €`,
			toAmountShort: r.amountShort,
			changeShort: `+${(9 - i) * 5} Tsd. €`,
			deltaLabel: "+5 %",
			change: (9 - i) * 5_000,
			sparkPaths: ["M8 22 L88 6"],
			sparkPoints: [
				{ fiscalYear: 2025, role: "previous_plan", isActual: false, x: 8, y: 22 },
				{ fiscalYear: 2026, role: "plan", isActual: false, x: 88, y: 6 },
			],
			sparkAlt: `Verlauf für ${r.label}: Plan 2025 ${(9 - i) * 95} Tsd. €, Plan 2026 ${r.amountShort}.`,
		})),
		{
			key: "other",
			label: "Übrige",
			isOther: true,
			amountShort: "300 Tsd. €",
			amountExact: "300.000 €",
			shareLabel: "6,7 %",
			shareDirectLabel: "7 %",
			share: 3 / 45,
			value: 300_000,
			colorSlot: "other",
			yearValues: [
				{ fiscalYear: 2024, role: "actual", value: 260_000 },
				{ fiscalYear: 2025, role: "previous_plan", value: 280_000 },
				{ fiscalYear: 2026, role: "plan", value: 300_000 },
			],
			fromAmountShort: "280 Tsd. €",
			toAmountShort: "300 Tsd. €",
			changeShort: "+20 Tsd. €",
			deltaLabel: "+7 %",
			change: 20_000,
			sparkPaths: ["M8 22 L88 6"],
			sparkPoints: [
				{ fiscalYear: 2025, role: "previous_plan", isActual: false, x: 8, y: 22 },
				{ fiscalYear: 2026, role: "plan", isActual: false, x: 88, y: 6 },
			],
			sparkAlt: "Verlauf für Übrige: Plan 2025 280 Tsd. €, Plan 2026 300 Tsd. €.",
		},
	];

	const { body } = render(LevelExplorer, {
		props: {
			idPrefix: "test-exp",
			switchLegend: "Darstellung",
			labelRing: "Ring",
			labelYears: "Veränderung",
			centreAmountShort: "4,5 Mio. €",
			centreAmountExact: "4.500.000 €",
			centreLabel: "Schulträgeraufgaben",
			centreLabelLang: "de",
			periodLegend: "Zeitraum",
			periodFromLabel: "Von",
			periodToLabel: "Bis",
			periodColumns,
			defaultFromIdx: 1,
			defaultToIdx: 2,
			changeCaption: "Veränderung von Plan 2025 bis Plan 2026.",
			changeHeadName: "Bereich",
			changeHeadCourse: "Verlauf",
			changeHeadDelta: "Veränderung",
			changeNone: "kein Wert für diesen Zeitraum",
			notReportedLabel: "nicht ausgewiesen",
			periodDataJson: JSON.stringify({ columns: periodColumns, rows: [] }),
			sumSummaryPrefix: "Zusammen:",
			sumSummaryAmount: "4,5 Mio. €",
			sumSummaryDetail: "(genau 4.500.000 €)",
			rows,
			segments,
			outerRing: {
				slices: [
					{ startAngle: 0, endAngle: Math.PI },
					{ startAngle: Math.PI, endAngle: Math.PI * 2 },
				],
				highlight: { startAngle: 0, endAngle: Math.PI },
				colorSlot: "1",
				nodeName: "Schulträgeraufgaben",
				nodeNameLang: "de",
				shareNoteAfter: ": 50,0 % des Haushalts (äußerer Ring).",
			},
		},
	});

	assert.equal([...body.matchAll(/data-pic-choice="(ring|years)"/g)].length, 2);
	assert.doesNotMatch(body, /data-pic(?:-choice)?="bars"/, "the bars picture repeated the list and is gone");
	assert.match(body, /data-pic="ring"/);
	assert.match(body, /data-pic="years"/);
	// The change table: one row per segment, each naming its entry, with the
	// two years and the change as text, not only as a bar.
	assert.equal([...body.matchAll(/data-change-row="/g)].length, 8, "one change row per segment");
	assert.match(body, /<th scope="col"[^>]*>Plan 2025<\/th>/);
	assert.match(body, /<th scope="col"[^>]*>Plan 2026<\/th>/);
	assert.equal([...body.matchAll(/data-ring-segment="/g)].length, 8, "7 individual segments + 1 Other segment");
	assert.equal([...body.matchAll(/data-bar-row\b/g)].length, 9, "ranked list keeps all 9 rows");
	assert.match(body, /class="ring-rest[^"]*"/, "outer context ring muted slices rendered");
	assert.match(body, /class="ring-hl[^"]*"/, "outer context ring highlight rendered");
	assert.match(body, /<a[^>]*tabindex="-1"[^>]*aria-hidden="true"[^>]*data-ring-segment="0"/);
	assert.ok(body.includes("4,5 Mio. €"));
	assert.ok(body.includes('<span class="sr-only">4.500.000 €</span>'));
});

test("LevelExplorer hides ring direct labels below the angle threshold and keeps chart slots in order (L2)", async () => {
	const LevelExplorer = await loadSvelteComponent("LevelExplorer.svelte");
	// Shares chosen so 0..4 are well above 0.35 rad (~5.6%) and 5..7 are well below (3%, 2%, 1%).
	const shares = [0.32, 0.24, 0.18, 0.12, 0.08, 0.03, 0.02, 0.01];
	const total = 10_000_000;
	const periodColumns = [
		{ fiscalYear: 2025, role: "previous_plan", heading: "Plan 2025", isActual: false },
		{ fiscalYear: 2026, role: "plan", heading: "Plan 2026", isActual: false },
	];
	const segments = shares.map((share, i) => {
		const isOther = i === 7;
		const key = isOther ? "other" : String(i);
		const colorSlot = isOther ? "other" : String(i + 1);
		const val = Math.round(share * total);
		return {
			key,
			label: isOther ? "Übrige" : `Bereich ${i + 1}`,
			isOther,
			amountShort: `${Math.round(val / 1000)} Tsd. €`,
			amountExact: `${val} €`,
			shareLabel: `${(share * 100).toFixed(1)} %`,
			shareDirectLabel: `${Math.round(share * 100)} %`,
			share,
			value: val,
			colorSlot,
			href: isOther ? undefined : `/2026/aufgabe/n-${i}/`,
			yearValues: [
				{ fiscalYear: 2025, role: "previous_plan", value: val },
				{ fiscalYear: 2026, role: "plan", value: val },
			],
			fromAmountShort: `${Math.round(val / 1000)} Tsd. €`,
			toAmountShort: `${Math.round(val / 1000)} Tsd. €`,
			changeShort: "0 €",
			changeExact: "0 €",
			change: 0,
			sparkPaths: ["M8 14 L88 14"],
			sparkPoints: [
				{ fiscalYear: 2025, role: "previous_plan", isActual: false, x: 8, y: 14 },
				{ fiscalYear: 2026, role: "plan", isActual: false, x: 88, y: 14 },
			],
			sparkAlt: `Verlauf für ${isOther ? "Übrige" : `Bereich ${i + 1}`}.`,
		};
	});
	const rows = segments.map((seg, i) => ({
		id: `n-${i}`,
		label: seg.label,
		amountShort: seg.amountShort,
		amountExact: seg.amountExact,
		shareLabel: seg.shareLabel,
		share: seg.share,
		colorSlot: seg.colorSlot,
		segmentKey: seg.key,
		href: seg.href,
	}));

	const { body } = render(LevelExplorer, {
		props: {
			idPrefix: "test-l2",
			switchLegend: "Darstellung",
			labelRing: "Ring",
			labelYears: "Veränderung",
			centreAmountShort: "10,0 Mio. €",
			centreAmountExact: "10.000.000 €",
			centreLabel: "Gesamthaushalt",
			periodLegend: "Zeitraum",
			periodFromLabel: "Von",
			periodToLabel: "Bis",
			periodColumns,
			defaultFromIdx: 0,
			defaultToIdx: 1,
			changeCaption: "Vergleich",
			changeHeadName: "Bereich",
			changeHeadCourse: "Verlauf",
			changeHeadDelta: "Veränderung",
			changeNone: "kein Wert",
			notReportedLabel: "nicht ausgewiesen",
			periodDataJson: JSON.stringify({ columns: periodColumns, rows: [] }),
			sumSummaryPrefix: "Zusammen:",
			sumSummaryAmount: "10,0 Mio. €",
			sumSummaryDetail: "(genau 10.000.000 €)",
			rows,
			segments,
		},
	});

	// Direct labels appear only for segments >= 0.35 rad (32%, 24%, 18%, 12%, 8%), never for 3%, 2%, 1%.
	const ringLabels = [...body.matchAll(/<text\b[^>]*class="ring-label[^"]*"[^>]*>\s*([^<]+?)\s*<\/text>/gi)].map(
		(m) => m[1],
	);
	assert.deepEqual(ringLabels, ["32 %", "24 %", "18 %", "12 %", "8 %"]);

	// Every segment i in 0..6 carries slot-(i+1) in order, and "other" carries slot-other.
	for (let i = 0; i < 7; i++) {
		assert.match(
			body,
			new RegExp(`data-ring-segment="${i}"[^>]*>[\\s\\S]*?class="ring-seg\\s+slot-${i + 1}\\b`),
			`segment ${i} must carry slot-${i + 1}`,
		);
	}
	assert.match(
		body,
		/data-ring-segment="other"[^>]*>[\s\S]*?class="ring-seg\s+slot-other\b/,
		'segment "other" must carry slot-other',
	);
});

test("LevelExplorer change table renders period selects, column role headings, build-time sparklines with filled/open points and missing-value words", async () => {
	const LevelExplorer = await loadSvelteComponent("LevelExplorer.svelte");
	const periodColumns = [
		{ fiscalYear: 2024, role: "actual", heading: "Ist 2024", isActual: true },
		{ fiscalYear: 2025, role: "previous_plan", heading: "Plan 2025", isActual: false },
		{ fiscalYear: 2026, role: "plan", heading: "Plan 2026", isActual: false },
		{ fiscalYear: 2027, role: "planning", heading: "Planung 2027", isActual: false },
	];
	const segments = [
		{
			key: "0",
			label: "Schule und Kultur",
			isOther: false,
			amountShort: "10,0 Mio. €",
			amountExact: "10.000.000 €",
			shareLabel: "70,0 %",
			shareDirectLabel: "70 %",
			share: 0.7,
			value: 10_000_000,
			colorSlot: "1",
			href: "/2026/aufgabe/area-2/",
			yearValues: [
				{ fiscalYear: 2024, role: "actual", value: 9_200_000 },
				{ fiscalYear: 2025, role: "previous_plan", value: 9_600_000 },
				{ fiscalYear: 2026, role: "plan", value: 10_000_000 },
				{ fiscalYear: 2027, role: "planning", value: 10_400_000 },
			],
			fromAmountShort: "9,2 Mio. €",
			fromAmountExact: "9.200.000 €",
			toAmountShort: "10,0 Mio. €",
			toAmountExact: "10.000.000 €",
			changeShort: "+800 Tsd. €",
			changeExact: "+800.000 €",
			deltaLabel: "+9 %",
			change: 800_000,
			sparkPaths: ["M8 22 L48 14 L88 6"],
			sparkPoints: [
				{ fiscalYear: 2024, role: "actual", isActual: true, x: 8, y: 22 },
				{ fiscalYear: 2025, role: "previous_plan", isActual: false, x: 48, y: 14 },
				{ fiscalYear: 2026, role: "plan", isActual: false, x: 88, y: 6 },
			],
			sparkAlt: "Verlauf für Schule und Kultur: Ist 2024 9,2 Mio. €, Plan 2025 9,6 Mio. €, Plan 2026 10,0 Mio. €.",
		},
		{
			key: "1",
			label: "Neuer Bereich",
			isOther: false,
			amountShort: "500 Tsd. €",
			amountExact: "500.000 €",
			shareLabel: "30,0 %",
			shareDirectLabel: "30 %",
			share: 0.3,
			value: 500_000,
			colorSlot: "2",
			href: "/2026/aufgabe/area-3/",
			yearValues: [
				{ fiscalYear: 2024, role: "actual", value: null },
				{ fiscalYear: 2025, role: "previous_plan", value: null },
				{ fiscalYear: 2026, role: "plan", value: 500_000 },
				{ fiscalYear: 2027, role: "planning", value: 550_000 },
			],
			fromAmountShort: undefined,
			fromAmountExact: undefined,
			toAmountShort: "500 Tsd. €",
			toAmountExact: "500.000 €",
			changeShort: undefined,
			changeExact: undefined,
			deltaLabel: undefined,
			change: null,
			sparkPaths: [],
			sparkPoints: [{ fiscalYear: 2026, role: "plan", isActual: false, x: 88, y: 14 }],
			sparkAlt:
				"Verlauf für Neuer Bereich: Ist 2024 nicht ausgewiesen, Plan 2025 nicht ausgewiesen, Plan 2026 500 Tsd. €.",
		},
	];
	const rows = segments.map((s, i) => ({
		id: `r-${i}`,
		label: s.label,
		amountShort: s.amountShort,
		amountExact: s.amountExact,
		shareLabel: s.shareLabel,
		share: s.share,
		colorSlot: s.colorSlot,
		segmentKey: s.key,
		href: s.href,
	}));

	const { body } = render(LevelExplorer, {
		props: {
			idPrefix: "test-period",
			switchLegend: "Darstellung",
			labelRing: "Ring",
			labelYears: "Veränderung",
			centreAmountShort: "10,5 Mio. €",
			centreAmountExact: "10.500.000 €",
			centreLabel: "Gesamthaushalt",
			periodLegend: "Zeitraum",
			periodFromLabel: "Von",
			periodToLabel: "Bis",
			periodColumns,
			defaultFromIdx: 0,
			defaultToIdx: 2,
			changeCaption:
				"Veränderung von Ist 2024 bis Plan 2026. Gefüllte Punkte zeigen Ist-Ergebnisse, offene geplante Werte.",
			changeHeadName: "Bereich",
			changeHeadCourse: "Verlauf",
			changeHeadDelta: "Veränderung",
			changeNone: "kein Wert für diesen Zeitraum",
			notReportedLabel: "nicht ausgewiesen",
			periodDataJson: JSON.stringify({ columns: periodColumns, rows: [] }),
			sumSummaryPrefix: "Zusammen:",
			sumSummaryAmount: "10,5 Mio. €",
			sumSummaryDetail: "(genau 10.500.000 €)",
			rows,
			segments,
		},
	});

	// Period selects labelled "Von" and "Bis" with every fiscal-year column heading.
	assert.match(body, /<label\b[^>]*for="test-period-from"[^>]*>Von<\/label>/);
	assert.match(body, /<select\b[^>]*id="test-period-from"[^>]*data-period-from/);
	assert.match(body, /<label\b[^>]*for="test-period-to"[^>]*>Bis<\/label>/);
	assert.match(body, /<select\b[^>]*id="test-period-to"[^>]*data-period-to/);
	for (const col of periodColumns) {
		assert.ok(body.includes(col.heading), `Period select must include option "${col.heading}"`);
	}

	// Table caption and column headers name role + year.
	assert.match(body, /<caption\b[^>]*data-chg-caption[^>]*>[\s\S]*Ist 2024[\s\S]*Plan 2026[\s\S]*<\/caption>/);
	assert.match(body, /<th\b[^>]*data-chg-head-from[^>]*>Ist 2024<\/th>/);
	assert.match(body, /<th\b[^>]*data-chg-head-to[^>]*>Plan 2026<\/th>/);

	// Row 0 sparkline has 3 points (1 filled actual, 2 open planned) and ONE <title> sentence.
	const row0 = body.match(/<tr\b[^>]*data-change-row="0"[^>]*>([\s\S]*?)<\/tr>/i);
	assert.ok(row0, "Expected row 0");
	const r0Spark = row0[1].match(/<svg\b[^>]*data-chg-spark[^>]*>([\s\S]*?)<\/svg>/i);
	assert.ok(r0Spark, "Expected sparkline SVG in row 0");
	assert.equal([...r0Spark[1].matchAll(/<title\b/gi)].length, 1, "One <title> per row sparkline, not per point");
	assert.equal([...r0Spark[1].matchAll(/<circle\b/gi)].length, 3, "Three points for 2024..2026 period");
	assert.equal([...r0Spark[1].matchAll(/class="spark-pt is-actual"/g)].length, 1, "One filled actual point (2024)");
	assert.equal(
		[...r0Spark[1].matchAll(/class="spark-pt is-planned"/g)].length,
		2,
		"Two open planned points (2025, 2026)",
	);

	// Row 1 missing first-year figure says so in words and has NO bar rect.
	const row1 = body.match(/<tr\b[^>]*data-change-row="1"[^>]*>([\s\S]*?)<\/tr>/i);
	assert.ok(row1, "Expected row 1");
	assert.ok(row1[1].includes("nicht ausgewiesen"), "Missing first-year figure must say so in words");
	assert.ok(row1[1].includes("kein Wert für diesen Zeitraum"), "Missing change must say so in words");
	assert.doesNotMatch(row1[1], /data-chg-bar-rect/, "Row without first-year figure must have no bar");
});

test("UnitColumnsChart SSR renders figure, caption, desc, zero axis, grouped bars, patterns and roles", async () => {
	const UnitColumnsChart = await loadSvelteComponent("UnitColumnsChart.svelte");
	const { body } = render(UnitColumnsChart, {
		props: {
			idPrefix: "unit-ch",
			captionHeading: "Erträge und Aufwendungen nach Spalte",
			captionLegend: "Ist-Ergebnis voll, Ansatz schraffiert, Finanzplanung gestrichelt.",
			altSentence: "Im Jahr 2026 stehen 600 Tsd. € Erträgen 3,0 Mio. € Aufwendungen gegenüber.",
			incomeLegend: "Erträge",
			expensesLegend: "Aufwendungen",
			actualLegend: "Ist-Ergebnis (voll)",
			plannedLegend: "Ansatz geplant (schraffiert)",
			planningLegend: "Finanzplanung (gestrichelt)",
			columns: [
				{
					fiscalYear: 2024,
					role: "actual",
					roleLabel: "Ist-Ergebnis",
					income: 500_000,
					incomeShort: "500 Tsd. €",
					expenses: 2_800_000,
					expensesShort: "2,8 Mio. €",
				},
				{
					fiscalYear: 2026,
					role: "plan",
					roleLabel: "Ansatz",
					income: 600_000,
					incomeShort: "600 Tsd. €",
					expenses: 3_000_000,
					expensesShort: "3,0 Mio. €",
				},
				{
					fiscalYear: 2027,
					role: "planning",
					roleLabel: "Finanzplanung",
					income: 600_000,
					incomeShort: "600 Tsd. €",
					expenses: 3_100_000,
					expensesShort: "3,1 Mio. €",
				},
			],
		},
	});

	assert.match(body, /<figure\b[^>]*data-unit-chart/);
	assert.match(body, /<figcaption\b[^>]*id="unit-ch-cap"/);
	assert.match(body, /<svg\b[^>]*role="img"[^>]*aria-labelledby="unit-ch-title unit-ch-desc"/);
	assert.match(body, /<title\b[^>]*id="unit-ch-title">Erträge und Aufwendungen/);
	assert.match(body, /<desc\b[^>]*id="unit-ch-desc">Im Jahr 2026/);
	assert.match(body, /<line\b[^>]*class="chart-axis[^"]*"/);
	assert.match(body, /<pattern\b[^>]*id="unit-ch-hatch-inc"/);
	assert.match(body, /<pattern\b[^>]*id="unit-ch-hatch-exp"/);
	assert.ok(body.includes("Ist-Ergebnis"));
	assert.ok(body.includes("Ansatz"));
	assert.ok(body.includes("Finanzplanung"));
	assert.ok(body.includes("3,0 Mio. €"));
});

test("UnitColumnsChart direct labels never overlap within or across 6 groups when income ≈ expenses (M3)", async () => {
	const UnitColumnsChart = await loadSvelteComponent("UnitColumnsChart.svelte");

	function checkNoLabelOverlaps(svgHtml, caseName) {
		const vbMatch = svgHtml.match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/);
		assert.ok(vbMatch, `${caseName}: missing SVG viewBox`);
		const vbW = Number.parseFloat(vbMatch[1]);
		const vbH = Number.parseFloat(vbMatch[2]);

		const labels = [];
		for (const m of svgHtml.matchAll(/<text\b([^>]*)>([\s\S]*?)<\/text>/gi)) {
			const attrs = m[1];
			if (!/\bclass="[^"]*\bbar-val\b/.test(attrs)) continue;
			const xMatch = attrs.match(/\bx="(-?[\d.]+)"/);
			const yMatch = attrs.match(/\by="(-?[\d.]+)"/);
			const anchorMatch = attrs.match(/\btext-anchor="([^"]+)"/);
			assert.ok(xMatch && yMatch, `${caseName}: bar-val missing x/y`);
			const x = Number.parseFloat(xMatch[1]);
			const y = Number.parseFloat(yMatch[1]);
			const anchor = anchorMatch ? anchorMatch[1] : "start";
			const text = m[2].replace(/<[^>]+>/g, "").trim();
			// Conservative glyph box at 11px font size (0.60em width, 12px height).
			const width = text.length * 11 * 0.6;
			const height = 12;
			const left = anchor === "middle" ? x - width / 2 : anchor === "end" ? x - width : x;
			const right = left + width;
			const top = y - height + 2;
			const bottom = y + 2;
			assert.ok(
				left >= -1 && right <= vbW + 1,
				`${caseName}: label "${text}" [${left.toFixed(1)}, ${right.toFixed(1)}] outside viewBox width ${vbW}`,
			);
			assert.ok(
				top >= -1 && bottom <= vbH + 1,
				`${caseName}: label "${text}" [${top.toFixed(1)}, ${bottom.toFixed(1)}] outside viewBox height ${vbH}`,
			);
			labels.push({ text, x, y, left, right, top, bottom });
		}

		assert.ok(labels.length >= 12, `${caseName}: expected at least 12 bar-val labels, got ${labels.length}`);
		for (let i = 0; i < labels.length; i++) {
			for (let j = i + 1; j < labels.length; j++) {
				const a = labels[i];
				const b = labels[j];
				const hGap = Math.max(b.left - a.right, a.left - b.right);
				const vGap = Math.max(b.top - a.bottom, a.top - b.bottom);
				assert.ok(
					hGap >= 2 || vGap >= 2,
					`${caseName}: labels "${a.text}" @(${a.x},${a.y}) and "${b.text}" @(${b.x},${b.y}) overlap (hGap=${hGap.toFixed(1)}, vGap=${vGap.toFixed(1)})`,
				);
			}
		}
	}

	const sixColsEn = [
		{
			fiscalYear: 2024,
			role: "actual",
			roleLabel: "Actual",
			income: 400_000,
			incomeShort: "€400 thousand",
			expenses: 410_000,
			expensesShort: "€410 thousand",
		},
		{
			fiscalYear: 2025,
			role: "previous_plan",
			roleLabel: "Prev. plan",
			income: 405_000,
			incomeShort: "€405 thousand",
			expenses: 415_000,
			expensesShort: "€415 thousand",
		},
		{
			fiscalYear: 2026,
			role: "plan",
			roleLabel: "Plan",
			income: 420_000,
			incomeShort: "€420 thousand",
			expenses: 420_000,
			expensesShort: "€420 thousand",
		},
		{
			fiscalYear: 2027,
			role: "planning",
			roleLabel: "Planning",
			income: 425_000,
			incomeShort: "€425 thousand",
			expenses: 430_000,
			expensesShort: "€430 thousand",
		},
		{
			fiscalYear: 2028,
			role: "planning",
			roleLabel: "Planning",
			income: 430_000,
			incomeShort: "€430 thousand",
			expenses: 435_000,
			expensesShort: "€435 thousand",
		},
		{
			fiscalYear: 2029,
			role: "planning",
			roleLabel: "Planning",
			income: 440_000,
			incomeShort: "€440 thousand",
			expenses: 445_000,
			expensesShort: "€445 thousand",
		},
	];

	const sixColsDe = [
		{
			fiscalYear: 2024,
			role: "actual",
			roleLabel: "Ist-Ergebnis",
			income: 400_000,
			incomeShort: "400 Tsd. €",
			expenses: 410_000,
			expensesShort: "410 Tsd. €",
		},
		{
			fiscalYear: 2025,
			role: "previous_plan",
			roleLabel: "Vorjahresansatz",
			income: 405_000,
			incomeShort: "405 Tsd. €",
			expenses: 415_000,
			expensesShort: "415 Tsd. €",
		},
		{
			fiscalYear: 2026,
			role: "plan",
			roleLabel: "Ansatz",
			income: 420_000,
			incomeShort: "420 Tsd. €",
			expenses: 420_000,
			expensesShort: "420 Tsd. €",
		},
		{
			fiscalYear: 2027,
			role: "planning",
			roleLabel: "Finanzplanung",
			income: 425_000,
			incomeShort: "425 Tsd. €",
			expenses: 430_000,
			expensesShort: "430 Tsd. €",
		},
		{
			fiscalYear: 2028,
			role: "planning",
			roleLabel: "Finanzplanung",
			income: 430_000,
			incomeShort: "430 Tsd. €",
			expenses: 435_000,
			expensesShort: "435 Tsd. €",
		},
		{
			fiscalYear: 2029,
			role: "planning",
			roleLabel: "Finanzplanung",
			income: 440_000,
			incomeShort: "440 Tsd. €",
			expenses: 445_000,
			expensesShort: "445 Tsd. €",
		},
	];

	for (const [caseName, columns] of [
		["en-6-cols", sixColsEn],
		["de-6-cols", sixColsDe],
	]) {
		const { body } = render(UnitColumnsChart, {
			props: {
				idPrefix: `overlap-${caseName}`,
				captionHeading: "Income and expenses by column",
				captionLegend: "Legend",
				altSentence: "Chart summary sentence.",
				incomeLegend: "Income",
				expensesLegend: "Expenses",
				actualLegend: "Actual",
				plannedLegend: "Plan",
				planningLegend: "Planning",
				columns,
			},
		});
		checkNoLabelOverlaps(body, caseName);
	}
});

test("BudgetTable SSR renders caption, indented items, total sr-only prefix, blank nulls, lang=de, verdict and CSV link", async () => {
	const BudgetTable = await loadSvelteComponent("BudgetTable.svelte");
	const { body } = render(BudgetTable, {
		props: {
			id: "tbl-1",
			captionTitle: "Partial result plan (Part 2, detailed)",
			captionExplainer: "Result plan: what running the municipality costs and brings in over a year.",
			captionMeta: "Pages 25–26 · Part 2",
			glossaryHref: "/en/glossary/#ergebnisplan",
			glossaryLinkLabel: "Glossary",
			rowHeader: "Row",
			groupsHeader: "Group",
			labelHeader: "Line",
			columns: [
				{ yearLabel: "2024", roleLabel: "Actual", isActive: false },
				{ yearLabel: "2026", roleLabel: "Plan", isActive: true },
			],
			rows: [
				{
					row: 11,
					item: null,
					isTotal: false,
					groups: ["50"],
					label: "Personalaufwendungen",
					labelLang: "de",
					amounts: ["€1,000,000", "€1,100,000"],
				},
				{
					row: 11,
					item: "5011000",
					isTotal: false,
					groups: ["50"],
					label: "Dienstbezüge und Entgelte",
					labelLang: "de",
					amounts: ["€800,000", null],
				},
				{
					row: 18,
					item: null,
					isTotal: true,
					groups: [],
					label: "Summe der Aufwendungen",
					labelLang: "de",
					amounts: ["€1,400,000", "€1,500,000"],
				},
			],
			totalSrPrefix: "Total",
			checkVerdict: "Verified within euro rounding.",
			checkKind: "rounding",
			csvHref: "data:text/csv;charset=utf-8,Row%2CLabel%0A1%2CTaxes",
			csvFileName: "2026-produktbudget-11201-result-2.csv",
			csvLabel: "Download table as CSV",
			csvMeta: "UTF-8",
		},
	});

	assert.match(body, /<table\b[^>]*class="budget-table/);
	const captionMatch = body.match(/<caption\b[^>]*>([\s\S]*?)<\/caption>/);
	assert.ok(captionMatch, "BudgetTable must render a <caption>");
	assert.ok(captionMatch[1].includes("Partial result plan (Part 2, detailed)"), "caption must include title");
	assert.ok(captionMatch[1].includes("Pages 25–26 · Part 2"), "caption must include pages and part");
	assert.ok(
		captionMatch[1].includes("Result plan: what running the municipality costs and brings in over a year."),
		"caption must include the statement explainer sentence (L1)",
	);
	assert.match(
		captionMatch[1],
		/<a\b[^>]*href="\/en\/glossary\/#ergebnisplan"/,
		"caption must include the glossary link beside the statement explainer (L1)",
	);
	assert.doesNotMatch(
		body,
		/<h2\b[^>]*>[\s\S]*Partial result plan/,
		"BudgetTable must not duplicate caption title in an <h2> (L1)",
	);
	assert.match(body, /<tr[^>]*class="[^"]*\bis-item\b[^"]*"/);
	assert.match(body, /<tr[^>]*class="[^"]*\bis-total\b[^"]*"/);
	assert.match(body, /<span class="sr-only">Total:\s*<\/span>/);
	assert.match(body, /<span\b[^>]*lang="de">Personalaufwendungen<\/span>/);
	assert.match(body, /<td[^>]*class="cell-groups[^"]*"[^>]*lang="de"[^>]*>50<\/td>/);
	// Null cell stays empty and active column carries is-active + data-active-col.
	assert.match(body, /<td[^>]*class="cell-amount[^"]*\bis-active\b[^"]*"[^>]*data-active-col="true"[^>]*><\/td>/);
	assert.ok(body.includes("Verified within euro rounding."));
	assert.match(
		body,
		/<a[^>]*href="data:text\/csv;charset=utf-8,Row%2CLabel%0A1%2CTaxes"[^>]*download="2026-produktbudget-11201-result-2\.csv"/,
	);
});

test("UnitColumnsChart marks only the active actual column with col-active-bg and data-chart-active", async () => {
	const UnitColumnsChart = await loadSvelteComponent("UnitColumnsChart.svelte");
	const { body } = render(UnitColumnsChart, {
		props: {
			idPrefix: "test-active",
			captionTitle: "Erträge und Aufwendungen im Verlauf",
			captionNote: "Spalten des Teilergebnisplans",
			svgTitle: "Erträge und Aufwendungen im Verlauf",
			svgDesc: "Erträge und Aufwendungen je Spalte.",
			legendIncome: "Erträge",
			legendExpenses: "Aufwendungen",
			legendActual: "tatsächlich",
			legendPlanned: "geplant",
			columns: [
				{
					fiscalYear: 2024,
					role: "actual",
					roleLabel: "Ergebnis",
					isActive: true,
					income: 200_000,
					expenses: 400_000,
					incomeShort: "200 Tsd. €",
					expensesShort: "400 Tsd. €",
				},
				{
					fiscalYear: 2026,
					role: "plan",
					roleLabel: "Ansatz",
					isActive: false,
					income: 250_000,
					expenses: 450_000,
					incomeShort: "250 Tsd. €",
					expensesShort: "450 Tsd. €",
				},
			],
		},
	});

	assert.match(body, /data-chart-col="2024"[^>]*data-chart-role="actual"[^>]*data-chart-active="true"/);
	assert.doesNotMatch(body, /data-chart-col="2026"[^>]*data-chart-active="true"/);
	const bgMatches = [...body.matchAll(/class="col-active-bg\b/g)];
	assert.equal(bgMatches.length, 1, "exactly one active column background rect");
});
