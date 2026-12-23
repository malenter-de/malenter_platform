// Pure view-model preparation for the annual accounts by-kind result statement
// table shown on a year's root page when annual accounts exist (Requirement 4).
// Imports catalogues and formatters here so AccountsKinds.svelte stays pure.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	accountsKindsCsvFileName,
	dataDocumentRoute,
	expenseKindRoute,
	incomeKindRoute,
	planKindsCsvFileName,
	tableCsvDataHref,
} from "../i18n/routes.ts";
import type { AccountsSummary, AnnualAccounts, KindFigures, Node } from "./api/index.ts";
import { type ColumnRef, getColumnFigureIndex, PICTURE_ANCHOR } from "./budget.ts";
import { formatEuroExact, formatEuroPlain, formatSignedChangeExact } from "./format.ts";
import { requireRowBlock } from "./row-blocks.ts";
import { fill, normalizePrintedLabel } from "./text.ts";

export interface AccountsKindRowView {
	row: number;
	label: string;
	labelLang?: string;
	href?: string;
	amountPlain: string | null;
	amountExact: string | null;
	notReportedLabel: string;
	isTotal?: boolean;
	isResult?: boolean;
}

export interface AccountsKindGroupView {
	id: string;
	heading: string;
	rows: AccountsKindRowView[];
	totalLabel: string;
	totalPlain: string | null;
	totalExact: string | null;
	notReportedLabel: string;
}

export interface PreparedAccountsKinds {
	sectionId: string;
	heading: string;
	intro: string;
	sourcePrefix?: string;
	sourceLinkLabel?: string;
	sourceLinkHref?: string;
	regionLabel: string;
	caption: string;
	colRow: string;
	colLabel: string;
	colAmount: string;
	groups: AccountsKindGroupView[];
	resultLabel: string;
	resultPlain: string | null;
	resultExact: string | null;
	roundingNote?: string | null;
	notReportedLabel: string;
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

function escapeCsvCell(value: string): string {
	if (/[",\r\n]/.test(value)) {
		return `"${value.replaceAll('"', '""')}"`;
	}
	return value;
}

function findClosingActualIndex(accounts: AnnualAccounts): number {
	return accounts.columns.findIndex((col) => col.fiscal_year === accounts.fiscal_year && col.role === "actual");
}

function effectiveKindAmount(kind: KindFigures, amt: number | null): number | null {
	if (amt === null) return null;
	// A global expense cut (block === "ordinary_expenses", sign === 1) reduces
	// total expenses, so display and export it as subtracted.
	if (kind.block === "ordinary_expenses" && kind.sign === 1 && amt !== 0) {
		return -amt;
	}
	return amt;
}

function mapKindRows(
	rows: readonly KindFigures[],
	colIdx: number,
	locale: Locale,
	notReportedLabel: string,
	dataLang: string | undefined,
	hrefByRow?: ReadonlyMap<number, string>,
): AccountsKindRowView[] {
	return [...rows]
		.sort((a, b) => a.row - b.row)
		.map((kind) => {
			const rawAmt = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
			const amt = effectiveKindAmount(kind, rawAmt);
			return {
				row: kind.row,
				label: normalizePrintedLabel(kind.label),
				labelLang: dataLang,
				href: hrefByRow?.get(kind.row),
				amountPlain: amt !== null ? formatEuroPlain(amt, locale) : null,
				amountExact: amt !== null ? formatEuroExact(amt, locale) : null,
				notReportedLabel,
			};
		});
}

/**
 * Prepare the pre-formatted view model for AccountsKinds.svelte from one fiscal
 * year's `getAccounts` payload and its `AccountsSummary`. Returns null when the
 * annual accounts hold no released result statement rows.
 */
export function prepareAccountsKindsModel(
	accounts: AnnualAccounts,
	summary: AccountsSummary,
	locale: Locale,
): PreparedAccountsKinds | null {
	if (accounts.result.length === 0) return null;
	const colIdx = findClosingActualIndex(accounts);
	if (colIdx === -1) return null;

	const t = copy[locale];
	const ak = t.accountsKinds;
	const year = accounts.fiscal_year;
	const dataLang = locale === "de" ? undefined : "de";
	const notReported = t.lensView.notReported;

	const incomeRaw = accounts.result.filter(
		(r) => requireRowBlock(r, `accounts ${year} row ${r.row}`) === "ordinary_income",
	);
	const expenseRaw = accounts.result.filter(
		(r) => requireRowBlock(r, `accounts ${year} row ${r.row}`) === "ordinary_expenses",
	);
	const financialRaw = accounts.result.filter(
		(r) => requireRowBlock(r, `accounts ${year} row ${r.row}`) === "financial",
	);

	// Link income and expense rows that carry single-account items to their drill-down pages (Reqs 1 & 6).
	const incomeRowHrefs = new Map<number, string>();
	for (const kind of incomeRaw) {
		const amt = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
		const items = kind.items ?? [];
		const hasNonZeroItem = items.some((it) => {
			const v = colIdx < it.amounts.length ? (it.amounts[colIdx] ?? null) : null;
			return v !== null && v !== 0;
		});
		if (items.length > 0 && ((amt !== null && amt !== 0) || hasNonZeroItem)) {
			incomeRowHrefs.set(kind.row, `${incomeKindRoute(locale, year, kind, "default")}#${PICTURE_ANCHOR}`);
		}
	}
	const expenseRowHrefs = new Map<number, string>();
	for (const kind of expenseRaw) {
		const amt = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
		const items = kind.items ?? [];
		const hasNonZeroItem = items.some((it) => {
			const v = colIdx < it.amounts.length ? (it.amounts[colIdx] ?? null) : null;
			return v !== null && v !== 0;
		});
		if (items.length > 0 && ((amt !== null && amt !== 0) || hasNonZeroItem)) {
			expenseRowHrefs.set(kind.row, `${expenseKindRoute(locale, year, kind)}#${PICTURE_ANCHOR}`);
		}
	}

	const groups: AccountsKindGroupView[] = [];
	if (incomeRaw.length > 0) {
		groups.push({
			id: "income",
			heading: ak.groupIncome,
			rows: mapKindRows(incomeRaw, colIdx, locale, notReported, dataLang, incomeRowHrefs),
			totalLabel: ak.totalIncome,
			totalPlain: summary.totals.income !== null ? formatEuroPlain(summary.totals.income, locale) : null,
			totalExact: summary.totals.income !== null ? formatEuroExact(summary.totals.income, locale) : null,
			notReportedLabel: notReported,
		});
	}
	if (expenseRaw.length > 0) {
		groups.push({
			id: "expenses",
			heading: ak.groupExpenses,
			rows: mapKindRows(expenseRaw, colIdx, locale, notReported, dataLang, expenseRowHrefs),
			totalLabel: ak.totalExpenses,
			totalPlain: summary.totals.expenses !== null ? formatEuroPlain(summary.totals.expenses, locale) : null,
			totalExact: summary.totals.expenses !== null ? formatEuroExact(summary.totals.expenses, locale) : null,
			notReportedLabel: notReported,
		});
	}
	let finBalance: number | null = null;
	if (financialRaw.length > 0) {
		let allFinPresent = true;
		let finSum = 0;
		for (const row of financialRaw) {
			const val = colIdx < row.amounts.length ? (row.amounts[colIdx] ?? null) : null;
			if (val === null) {
				allFinPresent = false;
			} else {
				finSum += row.sign * val;
			}
		}
		if (allFinPresent) {
			finBalance = finSum;
		}
		groups.push({
			id: "financial",
			heading: ak.groupFinancial,
			rows: mapKindRows(financialRaw, colIdx, locale, notReported, dataLang),
			totalLabel: ak.groupFinancial,
			totalPlain: finBalance !== null ? formatEuroPlain(finBalance, locale) : null,
			totalExact: finBalance !== null ? formatSignedChangeExact(finBalance, locale) : null,
			notReportedLabel: notReported,
		});
	}

	if (groups.length === 0) return null;

	const csvHeader = [ak.csvColGroup, ak.csvColRow, ak.csvColLabel, ak.csvColAmount].map(escapeCsvCell).join(",");
	const csvLines: string[] = [csvHeader];
	const appendCsvGroup = (
		groupHeading: string,
		rawRows: readonly KindFigures[],
		totalLabel: string,
		totalValue: number | null,
	) => {
		for (const kind of [...rawRows].sort((a, b) => a.row - b.row)) {
			const rawAmt = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
			const amt = effectiveKindAmount(kind, rawAmt);
			csvLines.push(
				[groupHeading, String(kind.row), kind.label, amt === null ? "" : String(amt)].map(escapeCsvCell).join(","),
			);
		}
		csvLines.push(
			[groupHeading, "", totalLabel, totalValue === null ? "" : String(totalValue)].map(escapeCsvCell).join(","),
		);
	};
	if (incomeRaw.length > 0) {
		appendCsvGroup(ak.groupIncome, incomeRaw, ak.totalIncome, summary.totals.income);
	}
	if (expenseRaw.length > 0) {
		appendCsvGroup(ak.groupExpenses, expenseRaw, ak.totalExpenses, summary.totals.expenses);
	}
	if (financialRaw.length > 0) {
		appendCsvGroup(ak.groupFinancial, financialRaw, ak.groupFinancial, finBalance);
	}
	csvLines.push(
		[ak.totalResult, "", ak.totalResult, summary.totals.result === null ? "" : String(summary.totals.result)]
			.map(escapeCsvCell)
			.join(","),
	);
	const csvText = `\uFEFF${csvLines.join("\n")}\n`;

	const sumRaw = (rawRows: readonly KindFigures[]): number | null => {
		if (rawRows.length === 0) return null;
		let sum = 0;
		for (const row of rawRows) {
			const rawVal = colIdx < row.amounts.length ? (row.amounts[colIdx] ?? null) : null;
			const val = effectiveKindAmount(row, rawVal);
			if (val === null) return null;
			sum += val;
		}
		return sum;
	};
	const incRowsSum = sumRaw(incomeRaw);
	const expRowsSum = sumRaw(expenseRaw);
	const driftValues: number[] = [];
	if (incRowsSum !== null && summary.totals.income !== null && incRowsSum !== summary.totals.income) {
		const incDrift = summary.totals.income - incRowsSum;
		if (Math.abs(incDrift) <= Math.max(1, incomeRaw.length)) {
			driftValues.push(incDrift);
		}
	}
	if (expRowsSum !== null && summary.totals.expenses !== null && expRowsSum !== summary.totals.expenses) {
		const expDrift = summary.totals.expenses - expRowsSum;
		if (Math.abs(expDrift) <= Math.max(1, expenseRaw.length)) {
			driftValues.push(expDrift);
		}
	}
	if (
		summary.totals.income !== null &&
		summary.totals.expenses !== null &&
		finBalance !== null &&
		summary.totals.result !== null
	) {
		const resDrift = summary.totals.result - (summary.totals.income - summary.totals.expenses + finBalance);
		if (resDrift !== 0 && Math.abs(resDrift) <= 4) driftValues.push(resDrift);
	}
	const uniqueDrifts = [...new Set(driftValues.map((d) => formatEuroExact(Math.abs(d), locale)))];
	const roundingNote = uniqueDrifts.length > 0 ? fill(ak.roundingNote, { diff: uniqueDrifts.join(" / ") }) : null;

	return {
		sectionId: ak.sectionId,
		heading: fill(ak.heading, { year }),
		intro: fill(ak.intro, { year }),
		sourcePrefix: ak.sourcePrefix,
		sourceLinkLabel: fill(t.source.fromAccounts, { year }),
		sourceLinkHref: dataDocumentRoute(locale, summary.sha256),
		regionLabel: fill(ak.regionLabel, { year }),
		caption: fill(ak.caption, { year }),
		colRow: ak.colRow,
		colLabel: ak.colLabel,
		colAmount: fill(ak.colAmount, { year }),
		groups,
		resultLabel: ak.totalResult,
		resultPlain: summary.totals.result !== null ? formatEuroPlain(summary.totals.result, locale) : null,
		resultExact: summary.totals.result !== null ? formatSignedChangeExact(summary.totals.result, locale) : null,
		roundingNote,
		notReportedLabel: notReported,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: accountsKindsCsvFileName(locale, year),
		csvLabel: ak.csvLabel,
		csvMeta: ak.csvMeta,
	};
}

/**
 * Prepare the pre-formatted full statement-by-kind view model for a budget plan
 * root node (`root.kinds` + `root.figures`) shown inside the flow picture's
 * single closed `<details>` disclosure. Returns null when the node holds no
 * kinds or lacks the view's column.
 */
export function preparePlanKindsModel(
	root: Node,
	col: ColumnRef,
	fiscalYear: number,
	locale: Locale,
): PreparedAccountsKinds | null {
	const kinds = root.kinds;
	if (!kinds || kinds.length === 0) return null;
	const colIdx = getColumnFigureIndex(root.figures, col);
	if (colIdx === -1) return null;
	const rootFig = root.figures[colIdx];
	if (!rootFig) return null;

	const t = copy[locale];
	const ak = t.accountsKinds;
	const dataLang = locale === "de" ? undefined : "de";
	const notReported = t.lensView.notReported;

	const incomeRaw = kinds.filter((r) => requireRowBlock(r, `plan ${fiscalYear} row ${r.row}`) === "ordinary_income");
	const expenseRaw = kinds.filter((r) => requireRowBlock(r, `plan ${fiscalYear} row ${r.row}`) === "ordinary_expenses");
	const financialRaw = kinds.filter((r) => requireRowBlock(r, `plan ${fiscalYear} row ${r.row}`) === "financial");
	const internalRaw = kinds.filter((r) => requireRowBlock(r, `plan ${fiscalYear} row ${r.row}`) === "internal");

	const computeSignedBalance = (rawRows: readonly KindFigures[]): number | null => {
		let sum = 0;
		for (const row of rawRows) {
			const val = colIdx < row.amounts.length ? (row.amounts[colIdx] ?? null) : null;
			if (val === null) return null;
			sum += row.sign * val;
		}
		return sum;
	};

	const groups: AccountsKindGroupView[] = [];
	if (incomeRaw.length > 0) {
		groups.push({
			id: "income",
			heading: ak.groupIncome,
			rows: mapKindRows(incomeRaw, colIdx, locale, notReported, dataLang),
			totalLabel: ak.totalIncome,
			totalPlain: rootFig.income !== null ? formatEuroPlain(rootFig.income, locale) : null,
			totalExact: rootFig.income !== null ? formatEuroExact(rootFig.income, locale) : null,
			notReportedLabel: notReported,
		});
	}
	if (expenseRaw.length > 0) {
		groups.push({
			id: "expenses",
			heading: ak.groupExpenses,
			rows: mapKindRows(expenseRaw, colIdx, locale, notReported, dataLang),
			totalLabel: ak.totalExpenses,
			totalPlain: rootFig.expenses !== null ? formatEuroPlain(rootFig.expenses, locale) : null,
			totalExact: rootFig.expenses !== null ? formatEuroExact(rootFig.expenses, locale) : null,
			notReportedLabel: notReported,
		});
	}
	const finBalance = financialRaw.length > 0 ? computeSignedBalance(financialRaw) : null;
	if (financialRaw.length > 0) {
		groups.push({
			id: "financial",
			heading: ak.groupFinancial,
			rows: mapKindRows(financialRaw, colIdx, locale, notReported, dataLang),
			totalLabel: ak.groupFinancial,
			totalPlain: finBalance !== null ? formatEuroPlain(finBalance, locale) : null,
			totalExact: finBalance !== null ? formatSignedChangeExact(finBalance, locale) : null,
			notReportedLabel: notReported,
		});
	}

	if (groups.length === 0) return null;

	// Internal charges amounts stand exclusively in Explain's bridge table (hh-web-order Req 2).
	// When the plan carries non-zero internal charges, the bottom line of this statement sums
	// the rows shown (operating + financial) so the table reconciles without repeating the
	// internal-charges block.
	const hasNonZeroInternal = internalRaw.some((row) => {
		const val = colIdx < row.amounts.length ? (row.amounts[colIdx] ?? null) : null;
		return val !== null && val !== 0;
	});
	const resultValue = hasNonZeroInternal
		? rootFig.income !== null && rootFig.expenses !== null && (financialRaw.length === 0 || finBalance !== null)
			? rootFig.income - rootFig.expenses + (finBalance ?? 0)
			: null
		: rootFig.result;
	const resultLabel = hasNonZeroInternal ? ak.planTotalBeforeInternal : ak.planTotalResult;

	const csvHeader = [ak.csvColGroup, ak.csvColRow, ak.csvColLabel, ak.csvColAmount].map(escapeCsvCell).join(",");
	const csvLines: string[] = [csvHeader];
	const appendCsvGroup = (
		groupHeading: string,
		rawRows: readonly KindFigures[],
		totalLabel: string,
		totalValue: number | null,
	) => {
		for (const kind of [...rawRows].sort((a, b) => a.row - b.row)) {
			const rawAmt = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
			const amt = effectiveKindAmount(kind, rawAmt);
			csvLines.push(
				[groupHeading, String(kind.row), kind.label, amt === null ? "" : String(amt)].map(escapeCsvCell).join(","),
			);
		}
		csvLines.push(
			[groupHeading, "", totalLabel, totalValue === null ? "" : String(totalValue)].map(escapeCsvCell).join(","),
		);
	};
	if (incomeRaw.length > 0) {
		appendCsvGroup(ak.groupIncome, incomeRaw, ak.totalIncome, rootFig.income);
	}
	if (expenseRaw.length > 0) {
		appendCsvGroup(ak.groupExpenses, expenseRaw, ak.totalExpenses, rootFig.expenses);
	}
	if (financialRaw.length > 0) {
		appendCsvGroup(ak.groupFinancial, financialRaw, ak.groupFinancial, finBalance);
	}
	csvLines.push(
		[resultLabel, "", resultLabel, resultValue === null ? "" : String(resultValue)].map(escapeCsvCell).join(","),
	);
	const csvText = `\uFEFF${csvLines.join("\n")}\n`;

	return {
		sectionId: ak.sectionId,
		heading: fill(ak.heading, { year: fiscalYear }),
		intro: fill(ak.planIntro, { year: fiscalYear }),
		regionLabel: fill(ak.planRegionLabel, { year: fiscalYear }),
		caption: fill(ak.planCaption, { year: fiscalYear }),
		colRow: ak.colRow,
		colLabel: ak.colLabel,
		colAmount: fill(ak.planColAmount, { year: fiscalYear }),
		groups,
		resultLabel,
		resultPlain: resultValue !== null ? formatEuroPlain(resultValue, locale) : null,
		resultExact: resultValue !== null ? formatSignedChangeExact(resultValue, locale) : null,
		notReportedLabel: notReported,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: planKindsCsvFileName(locale, fiscalYear),
		csvLabel: ak.csvLabel,
		csvMeta: ak.csvMeta,
	};
}
