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

test("LevelExplorer SSR renders 3-way switch, ring with outer context and 7+Other, bars, years, and full BarRow list", async () => {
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
			deltaLabel: "+5 %",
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
			deltaLabel: "+7 %",
		},
	];

	const { body } = render(LevelExplorer, {
		props: {
			idPrefix: "test-exp",
			switchLegend: "Darstellung",
			labelRing: "Ring",
			labelBars: "Balken",
			labelYears: "Jahresvergleich",
			centreAmountShort: "4,5 Mio. €",
			centreAmountExact: "4.500.000 €",
			centreLabel: "Schulträgeraufgaben",
			centreLabelLang: "de",
			barsNote: "Jeder Balken ist der Anteil an dieser Summe.",
			yearsLegend: "2024 Ist-Ergebnis (voll), 2025 Vorjahresansatz (umrandet), 2026 Ansatz (schraffiert).",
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

	assert.equal([...body.matchAll(/data-pic-choice="(ring|bars|years)"/g)].length, 3);
	assert.match(body, /data-pic="ring"/);
	assert.match(body, /data-pic="bars"/);
	assert.match(body, /data-pic="years"/);
	assert.equal([...body.matchAll(/data-ring-segment="/g)].length, 8, "7 individual segments + 1 Other segment");
	assert.equal([...body.matchAll(/data-bar-row\b/g)].length, 9, "ranked list keeps all 9 rows");
	assert.match(body, /class="ring-rest[^"]*"/, "outer context ring muted slices rendered");
	assert.match(body, /class="ring-hl[^"]*"/, "outer context ring highlight rendered");
	assert.match(body, /<a[^>]*tabindex="-1"[^>]*aria-hidden="true"[^>]*data-ring-segment="0"/);
	assert.ok(body.includes("4,5 Mio. €"));
	assert.ok(body.includes('<span class="sr-only">4.500.000 €</span>'));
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
				{ yearLabel: "2024", roleLabel: "Actual", isPlan: false },
				{ yearLabel: "2026", roleLabel: "Plan", isPlan: true },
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
			csvHref: "/en/2026/unit/produktbudget-11201/result-2.csv",
			csvLabel: "Download table as CSV",
			csvMeta: "UTF-8",
		},
	});

	assert.match(body, /<table\b[^>]*class="budget-table/);
	assert.match(body, /<caption\b[^>]*>[\s\S]*Pages 25–26 · Part 2[\s\S]*<\/caption>/);
	assert.match(body, /<tr[^>]*class="[^"]*\bis-item\b[^"]*"/);
	assert.match(body, /<tr[^>]*class="[^"]*\bis-total\b[^"]*"/);
	assert.match(body, /<span class="sr-only">Total:\s*<\/span>/);
	assert.match(body, /<span\b[^>]*lang="de">Personalaufwendungen<\/span>/);
	assert.match(body, /<td[^>]*class="cell-groups[^"]*"[^>]*lang="de"[^>]*>50<\/td>/);
	// Null cell stays empty.
	assert.match(body, /<td[^>]*class="cell-amount[^"]*\bis-plan\b[^"]*"[^>]*><\/td>/);
	assert.ok(body.includes("Verified within euro rounding."));
	assert.match(body, /<a[^>]*href="\/en\/2026\/unit\/produktbudget-11201\/result-2\.csv"[^>]*download/);
});
