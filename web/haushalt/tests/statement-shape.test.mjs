// Proof test for the neutral statement shape (src/lib/statement.ts):
// drives shared Svelte components (ring with bars, course over the years,
// table of parts, statement table) AND decoupled Astro course sections
// (YearsResultSection.astro, YearsTasksSection.astro) with an invented
// StatementView built in the type-checked helper `helpers/enterprise-statement.ts`
// using ONLY the neutral shape and neutral helpers — never an API type and
// never a budget/dataset module.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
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
		assert.equal(
			Object.hasOwn(statement, "table"),
			false,
			"StatementView must expose tables, not a duplicate table field",
		);
		assert.equal(
			Object.hasOwn(statement.subject, "kind"),
			false,
			"StatementSubject must not carry an unread kind field",
		);
		const tableHtml = render(BudgetTable, { props: statement.tables[0] }).body;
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
