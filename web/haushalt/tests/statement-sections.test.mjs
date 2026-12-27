// Integration test rendering decoupled Astro course sections from the
// type-checked non-municipality StatementView helper (`helpers/enterprise-statement.ts`).
// Sorted into the `built` tier by `scripts/run-tests.mjs` because it invokes `astro`.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import svelte from "@astrojs/svelte";
import { build as astroBuild } from "astro";
import { formatEuroPlain } from "../src/lib/format.ts";
import { ENTERPRISE_NET_RESULT, ENTERPRISE_TOTAL_EXPENSES } from "./helpers/enterprise-statement.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("decoupled Astro course sections (YearsResultSection & YearsTasksSection) render a non-municipality StatementView without budget adapters", async () => {
	const prevTelemetry = process.env.ASTRO_TELEMETRY_DISABLED;
	process.env.ASTRO_TELEMETRY_DISABLED = "1";
	await mkdir(path.join(pkgRoot, ".astro"), { recursive: true });
	const tmpRoot = await mkdtemp(path.join(pkgRoot, ".astro/test-statement-"));
	try {
		await mkdir(path.join(tmpRoot, "pages"), { recursive: true });
		const resultSectionPath = path.join(pkgRoot, "src/components/years/YearsResultSection.astro");
		const tasksSectionPath = path.join(pkgRoot, "src/components/years/YearsTasksSection.astro");
		const helperPath = path.join(pkgRoot, "tests/helpers/enterprise-statement.ts");
		await writeFile(
			path.join(tmpRoot, "pages/index.astro"),
			`---
import YearsResultSection from ${JSON.stringify(resultSectionPath)};
import YearsTasksSection from ${JSON.stringify(tasksSectionPath)};
import {
	buildEnterpriseResultSectionProps,
	buildEnterpriseStatement,
	buildEnterpriseTasksSectionProps,
} from ${JSON.stringify(helperPath)};

const statementDe = buildEnterpriseStatement("de");
const resultPropsDe = buildEnterpriseResultSectionProps(statementDe, "de");
const tasksPropsDe = buildEnterpriseTasksSectionProps(statementDe, "de");
---
<main>
	<YearsResultSection {...resultPropsDe} />
	<YearsTasksSection {...tasksPropsDe} />
</main>
`,
		);
		await astroBuild({
			root: pkgRoot,
			srcDir: tmpRoot,
			outDir: path.join(tmpRoot, "dist"),
			cacheDir: path.join(tmpRoot, "cache"),
			integrations: [svelte()],
			compressHTML: true,
			logLevel: "silent",
			configFile: false,
		});
		const html = await readFile(path.join(tmpRoot, "dist/index.html"), "utf8");
		assert.match(html, /Wärmenetz Ostsee GmbH/);
		assert.match(html, /Jahresabschluss/);
		assert.match(html, /Wärmeerzeugung/);
		assert.match(html, /Verteilnetz/);
		assert.ok(
			html.includes(formatEuroPlain(ENTERPRISE_TOTAL_EXPENSES, "de")),
			`expected total ${formatEuroPlain(ENTERPRISE_TOTAL_EXPENSES, "de")} in YearsResultSection HTML`,
		);
		assert.ok(
			html.includes(formatEuroPlain(ENTERPRISE_NET_RESULT, "de")),
			`expected net result ${formatEuroPlain(ENTERPRISE_NET_RESULT, "de")} in YearsResultSection HTML`,
		);
		assert.ok(
			html.includes(formatEuroPlain(2_850_000, "de")),
			`expected top division ${formatEuroPlain(2_850_000, "de")} in YearsTasksSection HTML`,
		);
		assert.match(html, /\/unternehmen\/waermenetz-ostsee\/2025\/heat-generation\//);
	} finally {
		if (prevTelemetry === undefined) {
			delete process.env.ASTRO_TELEMETRY_DISABLED;
		} else {
			process.env.ASTRO_TELEMETRY_DISABLED = prevTelemetry;
		}
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("F4: YearsResultSection preserves the baseline inter-paragraph whitespace after the per-capita lead", async () => {
	const prevTelemetry = process.env.ASTRO_TELEMETRY_DISABLED;
	process.env.ASTRO_TELEMETRY_DISABLED = "1";
	await mkdir(path.join(pkgRoot, ".astro"), { recursive: true });
	const tmpRoot = await mkdtemp(path.join(pkgRoot, ".astro/test-f4-space-"));
	try {
		await mkdir(path.join(tmpRoot, "pages"), { recursive: true });
		const resultSectionPath = path.join(pkgRoot, "src/components/years/YearsResultSection.astro");
		const helperPath = path.join(pkgRoot, "tests/helpers/enterprise-statement.ts");
		await writeFile(
			path.join(tmpRoot, "pages/index.astro"),
			`---
import YearsResultSection from ${JSON.stringify(resultSectionPath)};
import { buildEnterpriseResultSectionProps, buildEnterpriseStatement } from ${JSON.stringify(helperPath)};

const statementDe = buildEnterpriseStatement("de");
const resultPropsDe = buildEnterpriseResultSectionProps(statementDe, "de");
---
<YearsResultSection
	{...resultPropsDe}
	leadPerCapitaParts={[{ kind: "text", value: "Pro Kopf." }]}
	newestYearNote={null}
	planningSummary={{ text: "Planung 2027." }}
/>
`,
		);
		await astroBuild({
			root: pkgRoot,
			srcDir: tmpRoot,
			outDir: path.join(tmpRoot, "dist"),
			cacheDir: path.join(tmpRoot, "cache"),
			integrations: [svelte()],
			compressHTML: true,
			logLevel: "silent",
			configFile: false,
		});
		const html = await readFile(path.join(tmpRoot, "dist/index.html"), "utf8");
		assert.ok(
			html.includes('Pro Kopf. </p>   <p class="planning-summary'),
			`expected exact baseline inter-paragraph whitespace after per-capita lead, got: ${html.slice(html.indexOf("Pro Kopf"), html.indexOf("Pro Kopf") + 100)}`,
		);
	} finally {
		if (prevTelemetry === undefined) {
			delete process.env.ASTRO_TELEMETRY_DISABLED;
		} else {
			process.env.ASTRO_TELEMETRY_DISABLED = prevTelemetry;
		}
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("F7: YearsDebtSection lives in src/components/years/ and renders an enterprise debt history without per-resident columns", async () => {
	const prevTelemetry = process.env.ASTRO_TELEMETRY_DISABLED;
	process.env.ASTRO_TELEMETRY_DISABLED = "1";
	await mkdir(path.join(pkgRoot, ".astro"), { recursive: true });
	const tmpRoot = await mkdtemp(path.join(pkgRoot, ".astro/test-f7-debt-"));
	try {
		await mkdir(path.join(tmpRoot, "pages"), { recursive: true });
		const debtSectionPath = path.join(pkgRoot, "src/components/years/YearsDebtSection.astro");
		await writeFile(
			path.join(tmpRoot, "pages/index.astro"),
			`---
import YearsDebtSection from ${JSON.stringify(debtSectionPath)};

const debt = {
	heading: "Wärmenetz Ostsee GmbH: Schulden im Verlauf",
	sentence: "Die Verbindlichkeiten sanken 2025 auf 2,9 Mio. €.",
	chart: {
		captionTitle: "Schulden 2024–2025",
		altSentence: "Schulden 2024 bis 2025.",
		years: [2024, 2025],
		panels: [
			{
				id: "total",
				title: "Verbindlichkeiten gesamt",
				yMin: 0,
				yMax: 4_000_000,
				yTicks: [
					{ value: 0, label: "0 €" },
					{ value: 4_000_000, label: "4 Mio. €" },
				],
				series: [
					{
						id: "debt-total",
						label: "Verbindlichkeiten",
						unitLabel: "€",
						colorSlot: "neutral",
						colorShade: "1",
						kind: "accounts",
						points: [
							{ year: 2024, value: 3_200_000, display: "3,2 Mio. €", exact: "3.200.000 €", markAlt: "2024: 3.200.000 €" },
							{ year: 2025, value: 2_900_000, display: "2,9 Mio. €", exact: "2.900.000 €", markAlt: "2025: 2.900.000 €" },
						],
					},
				],
				breaks: [],
			},
		],
		breakNotes: [],
	},
	sharedYearDiffNote: null,
	nonPublicNote: null,
	colTotalLabel: "Verbindlichkeiten",
	tableTitle: "Schulden",
	tableRegionLabel: "Schuldentabelle Wärmenetz Ostsee GmbH",
	tableCaption: "Verbindlichkeiten 2024–2025",
	tableRows: [
		{
			year: 2024,
			totalEur: { state: "value", formatted: { display: "3,2 Mio. €", exact: "3.200.000 €", unitLabel: "€" } },
			breakNotes: [],
		},
		{
			year: 2025,
			totalEur: { state: "value", formatted: { display: "2,9 Mio. €", exact: "2.900.000 €", unitLabel: "€" } },
			breakNotes: [],
		},
	],
	hasAnyBreaks: false,
	sourceKeys: ["annual-report"],
	csvHref: "data:text/csv;charset=utf-8,year,debt",
	csvFileName: "waermenetz-ostsee-schulden.csv",
};
---
<YearsDebtSection
	idPrefix="enterprise-debt-de"
	debt={debt}
	sources={[{ publisher: "Wärmenetz Ostsee GmbH" }]}
	sourcePrefix="Quelle:"
	tableSummary="Alle Jahre als Tabelle (Schulden)"
	colYear="Jahr"
	colBreak="Hinweis"
	missingGapWord="fehlt"
	notCollectedWord="–"
	notCollectedAlt="nicht erhoben"
	noBreakAlt="kein Bruch"
	csvLabel="Schulden als CSV"
	csvMeta="UTF-8"
	breakLegendLabel="Bruch"
	planLegendLabel="Plan"
	accountsLegendLabel="Abschluss"
	accountsPlanLegendLabel="Abschluss & Plan"
	accountsShortLabel="Abschluss"
	planShortLabel="Plan"
/>
`,
		);
		await astroBuild({
			root: pkgRoot,
			srcDir: tmpRoot,
			outDir: path.join(tmpRoot, "dist"),
			cacheDir: path.join(tmpRoot, "cache"),
			integrations: [svelte()],
			compressHTML: true,
			logLevel: "silent",
			configFile: false,
		});
		const html = await readFile(path.join(tmpRoot, "dist/index.html"), "utf8");
		assert.match(html, /Wärmenetz Ostsee GmbH: Schulden im Verlauf/);
		assert.ok(
			html.includes(formatEuroPlain(2_900_000, "de")),
			`expected 2025 debt ${formatEuroPlain(2_900_000, "de")} in YearsDebtSection HTML`,
		);
		assert.ok(
			html.includes(formatEuroPlain(3_200_000, "de")),
			`expected 2024 debt ${formatEuroPlain(3_200_000, "de")} in YearsDebtSection HTML`,
		);
		// Only Year + Total columns rendered — no municipal per-resident columns.
		const theadMatch = html.match(/<thead>([\s\S]*?)<\/thead>/);
		assert.ok(theadMatch, "expected table header in YearsDebtSection");
		const headers = [...theadMatch[1].matchAll(/<th\b[^>]*>/g)];
		assert.equal(headers.length, 2, `expected 2 columns without per-resident data, got ${headers.length}`);
	} finally {
		if (prevTelemetry === undefined) {
			delete process.env.ASTRO_TELEMETRY_DISABLED;
		} else {
			process.env.ASTRO_TELEMETRY_DISABLED = prevTelemetry;
		}
		await rm(tmpRoot, { recursive: true, force: true });
	}
});
