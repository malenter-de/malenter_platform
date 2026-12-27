// Proof test for the neutral statement shape (src/lib/statement.ts):
// drives four shared UI components (ring with bars, course over the years,
// table of parts, and statement table) with an invented StatementView of a
// non-municipality organisation using ONLY the neutral shape and neutral
// helpers — never an API type and never a budget/dataset module.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import { CHART_SLOTS } from "../src/lib/colours.ts";
import { formatEuroExact, formatEuroPlain, formatEuroShort, formatShare } from "../src/lib/format.ts";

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

/**
 * Build an invented StatementView for a district-heating company (not a
 * municipality) strictly from plain figures and neutral helpers.
 *
 * @param {"de" | "en"} locale
 * @returns {import("../src/lib/statement.ts").StatementView}
 */
function buildEnterpriseStatement(locale) {
	const rawParts = [
		{ id: "heat-generation", label: "Wärmeerzeugung", current: 2_850_000, previous: 2_600_000 },
		{ id: "distribution-grid", label: "Verteilnetz", current: 1_450_000, previous: 1_380_000 },
		{ id: "customer-service", label: "Kundenservice & Verwaltung", current: 500_000, previous: 470_000 },
	];
	const totalExpenses = rawParts.reduce((sum, p) => sum + p.current, 0); // 4,800,000
	const totalIncome = 5_120_000;
	const netResult = totalIncome - totalExpenses; // +320,000
	const maxShare = Math.max(...rawParts.map((p) => p.current / totalExpenses));

	const rows = rawParts.map((part, idx) => {
		const share = part.current / totalExpenses;
		const slot = CHART_SLOTS[idx];
		return {
			id: part.id,
			label: part.label,
			labelLang: locale === "en" ? "de" : undefined,
			amountShort: formatEuroShort(part.current, locale),
			amountExact: formatEuroExact(part.current, locale),
			shareLabel: formatShare(share, locale),
			share,
			maxShare,
			colorSlot: slot,
			segmentKey: part.id,
			href: `/unternehmen/waermenetz-ostsee/2025/${part.id}/`,
		};
	});

	const segments = rows.map((row, idx) => ({
		key: row.segmentKey,
		label: row.label,
		shortLabel: row.label,
		labelLang: row.labelLang,
		isOther: false,
		amountShort: row.amountShort,
		amountExact: row.amountExact,
		shareLabel: row.shareLabel,
		shareDirectLabel: `${Math.round(row.share * 100)} %`,
		share: row.share,
		value: rawParts[idx].current,
		colorSlot: row.colorSlot,
		href: row.href,
	}));

	const courseYears = [
		{ year: 2022, status: "actual", income: 4_350_000, expenses: 4_120_000 },
		{ year: 2023, status: "actual", income: 4_720_000, expenses: 4_550_000 },
		{ year: 2024, status: "actual", income: 4_910_000, expenses: 4_450_000 },
		{ year: 2025, status: "actual", income: totalIncome, expenses: totalExpenses },
		{ year: 2026, status: "plan", income: 5_300_000, expenses: 4_950_000 },
	];

	const slots = courseYears.map((entry) => {
		const res = entry.income - entry.expenses;
		const isActual = entry.status === "actual";
		return {
			year: entry.year,
			present: true,
			href: `/unternehmen/waermenetz-ostsee/${entry.year}/`,
			actualExpenses: isActual ? entry.expenses : null,
			actualShort: isActual ? formatEuroShort(entry.expenses, locale) : null,
			plannedExpenses: isActual ? null : entry.expenses,
			plannedShort: isActual ? null : formatEuroShort(entry.expenses, locale),
			bestIncome: entry.income,
			bestIncomeShort: formatEuroShort(entry.income, locale),
			bestResult: res,
			bestResultShort: formatEuroShort(res, locale, { signed: true }),
			bestBasis: isActual ? "actual" : "plan",
			hasHeldBack: false,
			heldBackText: null,
			markAlt: `${entry.year}: ${formatEuroExact(entry.expenses, locale)}`,
		};
	});

	const compareRows = rawParts.map((part) => {
		const diff = part.current - part.previous;
		return {
			id: part.id,
			label: part.label,
			labelLang: locale === "en" ? "de" : undefined,
			href: `/unternehmen/waermenetz-ostsee/2025/${part.id}/`,
			currentAmountShort: formatEuroShort(part.current, locale),
			currentAmountExact: formatEuroExact(part.current, locale),
			currentHeldBack: false,
			currentMissingLabel: "–",
			currentMissingReason: null,
			otherBasis: null,
			prevYear: {
				comparable: true,
				amountShort: formatEuroShort(part.previous, locale),
				amountExact: formatEuroExact(part.previous, locale),
				amountHeldBack: false,
				basisWord: null,
				diffShort: formatEuroShort(diff, locale, { signed: true }),
				diffExact: formatEuroExact(diff, locale),
				diffPct: null,
				diffHeldBack: false,
			},
		};
	});

	return {
		subject: {
			name: "Wärmenetz Ostsee GmbH",
			nameLang: locale === "en" ? "de" : undefined,
			kind: locale === "de" ? "Kommunales Unternehmen" : "Municipal enterprise",
		},
		year: 2025,
		basis: "actual",
		parts: {
			blockId: "enterprise-picture",
			radioName: `enterprise-view-${locale}`,
			pictureSwitchLegend: locale === "de" ? "Darstellung" : "Display",
			pictureRingLabel: locale === "de" ? "Kreis" : "Ring",
			pictureBarsLabel: locale === "de" ? "Balken" : "Bars",
			centreAmountShort: formatEuroShort(totalExpenses, locale),
			centreAmountExact: formatEuroExact(totalExpenses, locale),
			centreLabel: locale === "de" ? "Aufwendungen 2025" : "Expenses 2025",
			sumSummaryPrefix: locale === "de" ? "Summe der Bereiche" : "Sum of divisions",
			sumSummaryAmount: formatEuroExact(totalExpenses, locale),
			sumSummaryDetail: locale === "de" ? "3 Geschäftsbereiche" : "3 business divisions",
			rows,
			segments,
		},
		course: {
			idPrefix: `enterprise-course-${locale}`,
			captionTitle:
				locale === "de"
					? "Wärmenetz Ostsee GmbH: Erträge, Aufwendungen und Jahresergebnis 2022–2026"
					: "Wärmenetz Ostsee GmbH: income, expenses and annual result 2022–2026",
			altSentence:
				locale === "de"
					? "Jahresverlauf der Erträge und Aufwendungen von 2022 bis 2026."
					: "Multi-year course of income and expenses from 2022 to 2026.",
			legendActual: locale === "de" ? "Jahresabschluss" : "Annual statement",
			legendPlanned: locale === "de" ? "Wirtschaftsplan" : "Business plan",
			colorSlot: "neutral",
			showIncomeAndResult: true,
			panelIncomeExpensesLabel: locale === "de" ? "Erträge & Aufwendungen" : "Income & expenses",
			panelResultLabel: locale === "de" ? "Jahresergebnis" : "Annual result",
			legendIncome: locale === "de" ? "Erträge" : "Income",
			legendExpenses: locale === "de" ? "Aufwendungen" : "Expenses",
			legendSurplus: locale === "de" ? "Jahresüberschuss" : "Net surplus",
			legendDeficit: locale === "de" ? "Jahresfehlbetrag" : "Net deficit",
			slots,
		},
		compare: {
			sectionId: `enterprise-parts-${locale}`,
			heading: locale === "de" ? "Geschäftsbereiche im Vergleich" : "Business divisions compared",
			caption: locale === "de" ? "Aufwendungen 2025 gegenüber 2024" : "Expenses 2025 compared with 2024",
			regionLabel: locale === "de" ? "Vergleichstabelle Geschäftsbereiche" : "Business divisions comparison table",
			colPart: locale === "de" ? "Bereich" : "Division",
			colCurrent: "2025",
			colOtherBasis: null,
			colPrevYear: "2024",
			heldBackShortAlt: locale === "de" ? "Hinweis" : "Note",
			heldBackDiffAlt: locale === "de" ? "Hinweis zur Abweichung" : "Difference note",
			heldBackNotes: [],
			rows: compareRows,
		},
		table: {
			id: `enterprise-guv-${locale}`,
			captionTitle: locale === "de" ? "Gewinn- und Verlustrechnung 2025" : "Income statement 2025",
			captionExplainer: locale === "de" ? "Beträge in Euro." : "Amounts in euros.",
			captionMeta:
				locale === "de"
					? "Wärmenetz Ostsee GmbH · Jahresabschluss 2025"
					: "Wärmenetz Ostsee GmbH · Annual statement 2025",
			rowHeader: locale === "de" ? "Nr." : "No.",
			groupsHeader: locale === "de" ? "HGB" : "Code",
			labelHeader: locale === "de" ? "Posten" : "Line item",
			columns: [
				{ roleLabel: locale === "de" ? "Abschluss" : "Actual", yearLabel: "2024", isActive: false },
				{ roleLabel: locale === "de" ? "Abschluss" : "Actual", yearLabel: "2025", isActive: true },
			],
			rows: [
				{
					row: 1,
					item: null,
					groups: ["§ 275 (2) Nr. 1"],
					label: "Umsatzerlöse",
					labelLang: locale === "en" ? "de" : undefined,
					isTotal: false,
					amounts: [formatEuroPlain(4_910_000, locale), formatEuroPlain(totalIncome, locale)],
				},
				{
					row: 2,
					item: null,
					groups: ["§ 275 (2) Nr. 5–8"],
					label: "Betriebliche Aufwendungen",
					labelLang: locale === "en" ? "de" : undefined,
					isTotal: false,
					amounts: [formatEuroPlain(4_450_000, locale), formatEuroPlain(totalExpenses, locale)],
				},
				{
					row: 3,
					item: null,
					groups: ["§ 275 (2) Nr. 17"],
					label: "Jahresüberschuss",
					labelLang: locale === "en" ? "de" : undefined,
					isTotal: true,
					amounts: [formatEuroPlain(460_000, locale), formatEuroPlain(netResult, locale)],
				},
			],
			totalSrPrefix: locale === "de" ? "Summe:" : "Total:",
			checkVerdict: locale === "de" ? "Summe geprüft" : "Sum checked",
			checkKind: "exact",
			csvHref: "data:text/csv;charset=utf-8,placeholder",
			csvFileName: "waermenetz-ostsee-2025.csv",
			csvLabel: "CSV",
			csvMeta: "UTF-8",
		},
	};
}

test("shared components render a non-municipality StatementView from the neutral shape alone", async () => {
	const [LevelExplorer, YearsOverviewChart, CompareTable, BudgetTable] = await Promise.all([
		loadSvelteComponent("LevelExplorer.svelte"),
		loadSvelteComponent("YearsOverviewChart.svelte"),
		loadSvelteComponent("CompareTable.svelte"),
		loadSvelteComponent("BudgetTable.svelte"),
	]);

	for (const locale of ["de", "en"]) {
		const statement = buildEnterpriseStatement(locale);
		assert.equal(statement.subject.name, "Wärmenetz Ostsee GmbH");
		assert.equal(statement.year, 2025);
		assert.equal(statement.basis, "actual");

		// 1. Ring with bars (LevelExplorer)
		const partsHtml = render(LevelExplorer, { props: statement.parts }).body;
		assert.match(partsHtml, /Wärmeerzeugung/);
		assert.match(partsHtml, /Verteilnetz/);
		assert.match(partsHtml, /Kundenservice &amp; Verwaltung/);
		assert.ok(
			partsHtml.includes(formatEuroPlain(4_800_000, locale)),
			`expected ring/bars total ${formatEuroPlain(4_800_000, locale)} in LevelExplorer (${locale})`,
		);
		assert.ok(
			partsHtml.includes(formatEuroPlain(2_850_000, locale)),
			`expected part amount ${formatEuroPlain(2_850_000, locale)} in LevelExplorer (${locale})`,
		);
		assert.match(partsHtml, /\/unternehmen\/waermenetz-ostsee\/2025\/heat-generation\//);

		// 2. Course over the years (YearsOverviewChart)
		const courseHtml = render(YearsOverviewChart, { props: statement.course }).body;
		assert.match(courseHtml, /Wärmenetz Ostsee GmbH/);
		for (const yr of ["2022", "2023", "2024", "2025", "2026"]) {
			assert.ok(courseHtml.includes(yr), `expected year ${yr} in YearsOverviewChart (${locale})`);
		}
		assert.ok(
			courseHtml.includes(formatEuroPlain(4_800_000, locale)),
			`expected 2025 expenses ${formatEuroPlain(4_800_000, locale)} in YearsOverviewChart (${locale})`,
		);
		assert.match(courseHtml, /\/unternehmen\/waermenetz-ostsee\/2025\//);

		// 3. Table of parts (CompareTable)
		const compareHtml = render(CompareTable, { props: statement.compare }).body;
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
		assert.match(tableHtml, /Umsatzerlöse/);
		assert.match(tableHtml, /Jahresüberschuss/);
		assert.ok(
			tableHtml.includes(formatEuroPlain(5_120_000, locale)),
			`expected revenue ${formatEuroPlain(5_120_000, locale)} in BudgetTable (${locale})`,
		);
		assert.ok(
			tableHtml.includes(formatEuroPlain(320_000, locale)),
			`expected net result ${formatEuroPlain(320_000, locale)} in BudgetTable (${locale})`,
		);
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
});
