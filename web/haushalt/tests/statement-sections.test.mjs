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
		const helperPath = path.join(pkgRoot, "tests/helpers/enterprise-statement.ts");
		await writeFile(
			path.join(tmpRoot, "pages/index.astro"),
			`---
import YearsDebtSection from ${JSON.stringify(debtSectionPath)};
import { buildEnterpriseDebtSection } from ${JSON.stringify(helperPath)};

const debt = buildEnterpriseDebtSection("de");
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

test("M1: YearsDebtSection keeps every row aligned with its column headers when an optional cell is absent", async () => {
	const prevTelemetry = process.env.ASTRO_TELEMETRY_DISABLED;
	process.env.ASTRO_TELEMETRY_DISABLED = "1";
	await mkdir(path.join(pkgRoot, ".astro"), { recursive: true });
	const tmpRoot = await mkdtemp(path.join(pkgRoot, ".astro/test-m1-debt-"));
	try {
		await mkdir(path.join(tmpRoot, "pages"), { recursive: true });
		const debtSectionPath = path.join(pkgRoot, "src/components/years/YearsDebtSection.astro");
		const helperPath = path.join(pkgRoot, "tests/helpers/enterprise-statement.ts");
		await writeFile(
			path.join(tmpRoot, "pages/index.astro"),
			`---
import YearsDebtSection from ${JSON.stringify(debtSectionPath)};
import { buildEnterpriseDebtSection } from ${JSON.stringify(helperPath)};

const base = buildEnterpriseDebtSection("de");
const debt = {
	...base,
	columns: [
		...base.columns,
		{ key: "bank", label: "Bei Banken" },
		{ key: "per_connection", label: "Je Anschluss" },
	],
	hasAnyBreaks: true,
	tableRows: [
		{
			...base.tableRows[0],
			// Trailing cells omitted in 2024: must render as not_collected, never shift Hinweis left.
			cells: [base.tableRows[0].cells[0]],
			breakNotes: ["Bruch"],
		},
		{
			...base.tableRows[1],
			cells: [
				base.tableRows[1].cells[0],
				{
					state: "value" as const,
					formatted: { display: "BANK", exact: "BANK", unitLabel: "€" },
				},
				{
					state: "value" as const,
					formatted: { display: "JE-ANSCHLUSS", exact: "JE-ANSCHLUSS", unitLabel: "€" },
				},
			],
			breakNotes: ["Bruch"],
		},
	],
};
---
<YearsDebtSection
	idPrefix="enterprise-debt-m1"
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
		const theadMatch = html.match(/<thead>([\s\S]*?)<\/thead>/);
		assert.ok(theadMatch);
		const headerCount = [...theadMatch[1].matchAll(/<th\b[^>]*>/g)].length;
		assert.equal(headerCount, 5, `expected 5 headers, got ${headerCount}`);

		const row2024Match = html.match(/<tr[^>]*data-dev-debt-year="2024"[^>]*>([\s\S]*?)<\/tr>/);
		assert.ok(row2024Match, "expected 2024 row");
		const cells2024 = [...row2024Match[1].matchAll(/<t[hd]\b[^>]*>([\s\S]*?)<\/t[hd]>/g)];
		assert.equal(
			cells2024.length,
			headerCount,
			`2024 row must have ${headerCount} cells matching headers, got ${cells2024.length}`,
		);
		assert.ok(
			cells2024[2][1].includes("nicht erhoben"),
			`column 3 (Bei Banken) in 2024 must show not_collected, got: ${cells2024[2][1]}`,
		);
		assert.ok(
			cells2024[3][1].includes("nicht erhoben"),
			`column 4 (Je Anschluss) in 2024 must show not_collected when omitted, got: ${cells2024[3][1]}`,
		);
		assert.ok(
			cells2024[4][1].includes("Bruch"),
			`column 5 (Hinweis) in 2024 must stay aligned on Bruch, got: ${cells2024[4][1]}`,
		);
		const row2025Match = html.match(/<tr[^>]*data-dev-debt-year="2025"[^>]*>([\s\S]*?)<\/tr>/);
		assert.ok(row2025Match, "expected 2025 row");
		const cells2025 = [...row2025Match[1].matchAll(/<t[hd]\b[^>]*>([\s\S]*?)<\/t[hd]>/g)];
		assert.equal(cells2025.length, headerCount);
		assert.ok(cells2025[2][1].includes("BANK"));
		assert.ok(cells2025[3][1].includes("JE-ANSCHLUSS"));
	} finally {
		if (prevTelemetry === undefined) {
			delete process.env.ASTRO_TELEMETRY_DISABLED;
		} else {
			process.env.ASTRO_TELEMETRY_DISABLED = prevTelemetry;
		}
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Req 10: YearsReservesSection and YearsDebtSection (with maturity & separated columns) render an enterprise from neutral statement shapes alone", async () => {
	const prevTelemetry = process.env.ASTRO_TELEMETRY_DISABLED;
	process.env.ASTRO_TELEMETRY_DISABLED = "1";
	await mkdir(path.join(pkgRoot, ".astro"), { recursive: true });
	const tmpRoot = await mkdtemp(path.join(pkgRoot, ".astro/test-req10-enterprise-"));
	try {
		await mkdir(path.join(tmpRoot, "pages"), { recursive: true });
		const debtSectionPath = path.join(pkgRoot, "src/components/years/YearsDebtSection.astro");
		const reservesSectionPath = path.join(pkgRoot, "src/components/years/YearsReservesSection.astro");
		const helperPath = path.join(pkgRoot, "tests/helpers/enterprise-statement.ts");
		await writeFile(
			path.join(tmpRoot, "pages/index.astro"),
			`---
import YearsDebtSection from ${JSON.stringify(debtSectionPath)};
import YearsReservesSection from ${JSON.stringify(reservesSectionPath)};
import { buildEnterpriseDebtSection, buildEnterpriseReservesSection } from ${JSON.stringify(helperPath)};

const baseDebt = buildEnterpriseDebtSection("de");
const debt = {
	...baseDebt,
	columnGroups: [
		{ label: "Gesellschaft", span: 1 },
		{ label: "Tochter (getrennt)", span: 1, apart: true },
	],
	columns: [
		{ key: "total", label: "Verbindlichkeiten", isTotal: true },
		{ key: "sub", label: "Tochtergesellschaft", apart: true },
	],
	tableRows: baseDebt.tableRows.map((row) => ({
		...row,
		cells: [
			row.cells[0],
			{ state: "value" as const, formatted: { display: "400.000", exact: "400.000 €", unitLabel: "€" } },
		],
	})),
	maturity: {
		fiscalYear: 2025,
		heading: "Restlaufzeiten",
		sentence: "Von 2,9 Mio. € werden 300.000 € binnen eines Jahres fällig.",
		totalEur: 2_900_000,
		totalShort: "2,9 Mio. €",
		totalExact: "2.900.000 €",
		barAriaLabel: "Restlaufzeiten 2025",
		buckets: [
			{ key: "lt_1y" as const, label: "Bis 1 Jahr", amountEur: 300_000, amountShort: "300 Tsd. €", amountExact: "300.000 €", share: 300_000 / 2_900_000, shareLabel: "10,3 %" },
			{ key: "1_5y" as const, label: "1 bis 5 Jahre", amountEur: 1_100_000, amountShort: "1,1 Mio. €", amountExact: "1.100.000 €", share: 1_100_000 / 2_900_000, shareLabel: "37,9 %" },
			{ key: "gt_5y" as const, label: "Über 5 Jahre", amountEur: 1_500_000, amountShort: "1,5 Mio. €", amountExact: "1.500.000 €", share: 1_500_000 / 2_900_000, shareLabel: "51,7 %" },
		],
		diffDisclosure: null,
		sourceLabel: "Jahresabschluss 2025",
		sourceHref: "/unternehmen/waermenetz-ostsee/daten/2025/",
	},
};
const reserves = buildEnterpriseReservesSection("de");
---
<main>
	<YearsDebtSection
		idPrefix="enterprise-debt-ext"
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
	<YearsReservesSection
		idPrefix="enterprise-reserves"
		reserves={reserves}
		sourcePrefix="Quelle:"
		dataHref="/unternehmen/waermenetz-ostsee/daten/"
		dataLinkLabel="Daten"
		colYear="Jahr"
		missingGapWord="fehlt"
		notCollectedWord="–"
		notCollectedAlt="nicht erhoben"
		breakLegendLabel="Bruch"
		planLegendLabel="Plan"
		accountsLegendLabel="Abschluss"
		accountsPlanLegendLabel="Abschluss & Plan"
		accountsShortLabel="Abschluss"
		planShortLabel="Plan"
	/>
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
		assert.ok(html.includes("data-debt-maturity"), "enterprise debt maturity rendered");
		assert.ok(html.includes("Tochter (getrennt)"), "enterprise separated column group rendered");
		assert.ok(html.includes("data-years-reserves-section"), "enterprise YearsReservesSection rendered");
		assert.ok(html.includes("Kapitalrücklage"), "enterprise reserves table column rendered");
		assert.ok(html.includes("420.000"), "enterprise provisions sentence rendered");
	} finally {
		if (prevTelemetry === undefined) {
			delete process.env.ASTRO_TELEMETRY_DISABLED;
		} else {
			process.env.ASTRO_TELEMETRY_DISABLED = prevTelemetry;
		}
		await rm(tmpRoot, { recursive: true, force: true });
	}
});
