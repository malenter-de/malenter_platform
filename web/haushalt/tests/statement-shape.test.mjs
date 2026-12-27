// Proof test for the neutral statement shape (src/lib/statement.ts):
// drives shared Svelte components (ring with bars, course over the years,
// table of parts, statement table) AND decoupled Astro course sections
// (YearsResultSection.astro, YearsTasksSection.astro) with an invented
// StatementView built in the type-checked helper `helpers/enterprise-statement.ts`
// using ONLY the neutral shape and neutral helpers — never an API type and
// never a budget/dataset module.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import svelte from "@astrojs/svelte";
import { build as astroBuild } from "astro";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import { formatEuroPlain } from "../src/lib/format.ts";
import {
	buildEnterpriseStatement,
	ENTERPRISE_NET_RESULT,
	ENTERPRISE_TOTAL_EXPENSES,
	ENTERPRISE_TOTAL_INCOME,
} from "./helpers/enterprise-statement.ts";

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

	for (const match of [...code.matchAll(/from\s+["'](\.[^"']+\.svelte)["']/g)]) {
		const relSpec = match[1];
		const targetPath = path.resolve(path.dirname(filePath), relSpec);
		const targetUrl = await compileSvelteToDataUrl(targetPath, cache);
		code = code
			.replaceAll(`'${relSpec}'`, JSON.stringify(targetUrl))
			.replaceAll(`"${relSpec}"`, JSON.stringify(targetUrl));
	}

	code = code.replace(/(from\s+)["'](\.[^"']+\.ts)["']/g, (_, from, relSpec) => {
		const target = path.resolve(path.dirname(filePath), relSpec);
		return `${from}${JSON.stringify(pathToFileURL(target).href)}`;
	});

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

test("shared Svelte components render a type-checked non-municipality StatementView from the neutral shape alone", async () => {
	const [LevelExplorer, YearsOverviewChart, CompareTable, BudgetTable] = await Promise.all([
		loadSvelteComponent("LevelExplorer.svelte"),
		loadSvelteComponent("YearsOverviewChart.svelte"),
		loadSvelteComponent("CompareTable.svelte"),
		loadSvelteComponent("BudgetTable.svelte"),
	]);

	for (const locale of /** @type {const} */ (["de", "en"])) {
		const statement = buildEnterpriseStatement(locale);
		const expectedBasisWord = locale === "de" ? "Jahresabschluss" : "Annual statement";

		// 1. Ring with bars (LevelExplorer)
		const partsHtml = render(LevelExplorer, { props: statement.parts }).body;
		assert.match(partsHtml, /Wärmenetz Ostsee GmbH/);
		assert.ok(partsHtml.includes(expectedBasisWord), `expected basis word ${expectedBasisWord} in LevelExplorer`);
		assert.match(partsHtml, /Wärmeerzeugung/);
		assert.match(partsHtml, /Verteilnetz/);
		assert.match(partsHtml, /Kundenservice &amp; Verwaltung/);
		assert.ok(
			partsHtml.includes(formatEuroPlain(ENTERPRISE_TOTAL_EXPENSES, locale)),
			`expected ring/bars total ${formatEuroPlain(ENTERPRISE_TOTAL_EXPENSES, locale)} in LevelExplorer (${locale})`,
		);
		assert.ok(
			partsHtml.includes(formatEuroPlain(2_850_000, locale)),
			`expected part amount ${formatEuroPlain(2_850_000, locale)} in LevelExplorer (${locale})`,
		);
		assert.match(partsHtml, /\/unternehmen\/waermenetz-ostsee\/2025\/heat-generation\//);

		// 2. Course over the years (YearsOverviewChart)
		const courseHtml = render(YearsOverviewChart, { props: statement.course }).body;
		assert.match(courseHtml, /Wärmenetz Ostsee GmbH/);
		assert.ok(courseHtml.includes(expectedBasisWord), `expected basis word ${expectedBasisWord} in YearsOverviewChart`);
		for (const yr of ["2022", "2023", "2024", "2025", "2026"]) {
			assert.ok(courseHtml.includes(yr), `expected year ${yr} in YearsOverviewChart (${locale})`);
		}
		assert.ok(
			courseHtml.includes(formatEuroPlain(ENTERPRISE_TOTAL_EXPENSES, locale)),
			`expected 2025 expenses ${formatEuroPlain(ENTERPRISE_TOTAL_EXPENSES, locale)} in YearsOverviewChart (${locale})`,
		);
		assert.match(courseHtml, /\/unternehmen\/waermenetz-ostsee\/2025\//);

		// 3. Table of parts (CompareTable)
		const compareHtml = render(CompareTable, { props: statement.compare }).body;
		assert.match(compareHtml, /Wärmenetz Ostsee GmbH/);
		assert.ok(compareHtml.includes(expectedBasisWord), `expected basis word ${expectedBasisWord} in CompareTable`);
		assert.match(compareHtml, /Wärmeerzeugung/);
		assert.match(compareHtml, /Verteilnetz/);
		assert.ok(
			compareHtml.includes(formatEuroPlain(1_450_000, locale)),
			`expected Verteilnetz amount ${formatEuroPlain(1_450_000, locale)} in CompareTable (${locale})`,
		);
		assert.ok(
			compareHtml.includes(formatEuroPlain(1_380_000, locale)),
			`expected previous-year amount ${formatEuroPlain(1_380_000, locale)} in CompareTable (${locale})`,
		);

		// 4. Statement table (BudgetTable)
		const tableHtml = render(BudgetTable, { props: statement.table }).body;
		assert.match(tableHtml, /Wärmenetz Ostsee GmbH/);
		assert.ok(tableHtml.includes(expectedBasisWord), `expected basis word ${expectedBasisWord} in BudgetTable`);
		assert.match(tableHtml, /Umsatzerlöse/);
		assert.match(tableHtml, /Jahresüberschuss/);
		assert.ok(
			tableHtml.includes(formatEuroPlain(ENTERPRISE_TOTAL_INCOME, locale)),
			`expected revenue ${formatEuroPlain(ENTERPRISE_TOTAL_INCOME, locale)} in BudgetTable (${locale})`,
		);
		assert.ok(
			tableHtml.includes(formatEuroPlain(ENTERPRISE_NET_RESULT, locale)),
			`expected net result ${formatEuroPlain(ENTERPRISE_NET_RESULT, locale)} in BudgetTable (${locale})`,
		);
	}
});

test("F2: decoupled Astro course sections (YearsResultSection & YearsTasksSection) render a non-municipality StatementView without budget adapters", async () => {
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

test("F6: neutral statement shape and YearsCashSection use semantic cash-flow names, never municipal row numbers", async () => {
	const statementSrc = await readFile(path.join(pkgRoot, "src/lib/statement.ts"), "utf8");
	const cashSectionSrc = await readFile(path.join(pkgRoot, "src/components/years/YearsCashSection.astro"), "utf8");

	assert.doesNotMatch(
		statementSrc,
		/\brow4[4-8](?:Text)?\b/,
		"statement.ts must not carry municipal model-form row numbers (row44..row48)",
	);
	assert.doesNotMatch(
		cashSectionSrc,
		/\bcolRow4[4-8]\b|\brow4[4-8](?:Text)?\b/,
		"YearsCashSection.astro must not carry municipal model-form row numbers",
	);
	for (const field of ["change", "openingBalance", "otherOutflows", "otherInflows", "closingBalance"]) {
		assert.match(
			statementSrc,
			new RegExp(`\\b${field}:\\s*number\\s*\\|\\s*null\\b`),
			`CashTableRow must expose semantic field ${field}`,
		);
	}
});

test("F1: shared Svelte components use Statement*View directly without duplicate Props, and budget adapter/views produce StatementView", async () => {
	const componentContracts = [
		["src/components/LevelExplorer.svelte", "StatementPartsView"],
		["src/components/YearsOverviewChart.svelte", "StatementCourseView"],
		["src/components/CompareTable.svelte", "StatementCompareTableView"],
		["src/components/BudgetTable.svelte", "StatementTableView"],
	];
	for (const [relPath, shapeName] of componentContracts) {
		const src = await readFile(path.join(pkgRoot, relPath), "utf8");
		assert.doesNotMatch(
			src,
			/\binterface\s+Props\b/,
			`${relPath} must use ${shapeName} directly instead of declaring a second Props interface`,
		);
		assert.match(
			src,
			new RegExp(`\\b${shapeName}\\b`),
			`${relPath} must type its $props() directly with ${shapeName} from statement.ts`,
		);
	}

	const viewHelpersSrc = await readFile(path.join(pkgRoot, "src/lib/view-helpers.ts"), "utf8");
	assert.match(
		viewHelpersSrc,
		/export\s+function\s+buildBudgetStatementView\b[\s\S]*?:\s*StatementView\b/,
		"src/lib/view-helpers.ts must export buildBudgetStatementView returning StatementView",
	);

	for (const viewRel of ["src/views/LensNode.astro", "src/views/Unit.astro", "src/views/YearsOverview.astro"]) {
		const src = await readFile(path.join(pkgRoot, viewRel), "utf8");
		assert.match(
			src,
			/\bbuildBudgetStatementView\b/,
			`${viewRel} must build its page statement through buildBudgetStatementView`,
		);
	}

	// Bidirectional TypeScript contract file (checked by svelte-check and astro check) must exist.
	const contractSrc = await readFile(path.join(pkgRoot, "tests/statement-contract.ts"), "utf8");
	assert.match(contractSrc, /ComponentProps<typeof LevelExplorer>/);
	assert.match(contractSrc, /ComponentProps<typeof YearsOverviewChart>/);
	assert.match(contractSrc, /ComponentProps<typeof CompareTable>/);
	assert.match(contractSrc, /ComponentProps<typeof BudgetTable>/);
	assert.match(contractSrc, /ReturnType<typeof buildEnterpriseStatement>/);
});
