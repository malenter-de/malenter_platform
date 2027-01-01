// Pure view-model helpers for annual-accounts carryover (Req 2), previous-year
// total restatement notices (Req 3), operating payments rows 1–17 & 36 (Req 4),
// and whole-budget annual-accounts statement tables (Req 5).
// Never sums carryover rows to invent a total when the accounts print none,
// never prints zero for carryover, and never prints unfilled columns.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import {
	accountsWholeStatementCsvFileName,
	carryoverCsvFileName,
	dataDocumentRoute,
	glossaryAnchor,
	investmentsRoute,
	operatingPaymentsCsvFileName,
	tableCsvDataHref,
} from "../i18n/routes.ts";
import { formatApiAccountLabel } from "./accounts-chart.ts";
import {
	type AccountsSummary,
	type AnnualAccounts,
	type Budget,
	type Column,
	getAccounts,
	type Statement,
	type UnitDetail,
} from "./api/index.ts";
import type { ColumnRef } from "./budget.ts";
import {
	formatEuroExact,
	formatEuroPlain,
	formatEuroShort,
	formatSignedCentsExact,
	formatSignedChangeExact,
} from "./format.ts";
import { requireRowBlock } from "./row-blocks.ts";
import type { StatementTableView, TableColumnHeader, TableRowData } from "./statement.ts";
import { normalizePrintedLabel } from "./text.ts";

function escapeCsvCell(value: string): string {
	return /[",\r\n]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
}

export type CarryoverGroupId = "investing" | "financing" | "operating_result" | "operating_financial";

export interface CarryoverEntry {
	group: CarryoverGroupId;
	groupLabel: string;
	statement: Statement;
	statementLabel: string;
	row: number;
	item: string | null;
	label: string;
	labelLang?: string;
	amountEur: number;
	amountExact: string;
	amountPlain: string;
}

export interface CarryoverModel {
	fiscalYear: number;
	heading: string;
	leadSentence: string;
	printedTotalEur: number | null;
	printedTotalExact: string | null;
	entries: CarryoverEntry[];
	investingEntries: CarryoverEntry[];
	financingEntries: CarryoverEntry[];
	operatingResultEntries: CarryoverEntry[];
	operatingFinancialEntries: CarryoverEntry[];
	authorisationCount: number;
	detailsSummary: string;
	tableCaption: string;
	tableRegionLabel: string;
	csvHref: string;
	csvFileName: string;
}

export interface UnitCarryoverLine {
	count: number;
	text: string;
	linkHref: string;
	linkLabel: string;
}

const FINANCIAL_OPERATING_CARRYOVER_BLOCKS = new Set(["operating_in", "operating_out", "operating"]);

function classifyCarryoverGroup(statement: Statement, block: string): CarryoverGroupId {
	if (statement === "result") return "operating_result";
	if (FINANCIAL_OPERATING_CARRYOVER_BLOCKS.has(block)) return "operating_financial";
	if (block === "financing") return "financing";
	return "investing";
}

/** Row number as the document prints it: "35a" for a sub-row, "35" otherwise. */
function printedRow(row: { row: number | null; subrow?: string | null }): string {
	return row.subrow ?? (row.row === null ? "" : String(row.row));
}

function isColumnUnfilled(acc: AnnualAccounts, col: Column): boolean {
	if (col.unfilled === true) return true;
	const check = acc.checks.column_checks?.find(
		(c) => c.column === col.column || (c.fiscal_year === col.fiscal_year && c.role === col.role),
	);
	return Boolean(check && !check.filled);
}

/**
 * Extract non-zero carried-over authorisations (`role: carryover`) from an
 * annual-accounts answer, grouped strictly by API `statement` and `block`
 * (never row numbers): Investments (`investing`), Running operations
 * (`operating_result`), and financial-statement operating mirrors
 * (`operating_financial`). Zero is omitted everywhere; no sum is invented when
 * the accounts carry no printed total row.
 */
export function prepareCarryoverModel(
	accounts: AnnualAccounts | null,
	locale: Locale,
	options?: { statementFilter?: "financial" | "result" | "all" },
): CarryoverModel | null {
	if (!accounts) return null;
	const co = copy[locale].carryover;
	const dataLang = locale === "de" ? undefined : "de";
	const filter = options?.statementFilter ?? "all";

	const carryIdx = accounts.columns.findIndex((c) => c.role === "carryover" && !isColumnUnfilled(accounts, c));
	if (carryIdx < 0) return null;

	const statements: Statement[] =
		filter === "all" ? ["financial", "result"] : filter === "result" ? ["result"] : ["financial"];

	let printedTotalEur: number | null = null;
	const investingEntries: CarryoverEntry[] = [];
	const financingEntries: CarryoverEntry[] = [];
	const operatingResultEntries: CarryoverEntry[] = [];
	const operatingFinancialEntries: CarryoverEntry[] = [];

	const groupLabelFor = (group: CarryoverGroupId): string =>
		group === "investing"
			? co.groupInvesting
			: group === "financing"
				? co.groupFinancing
				: group === "operating_result"
					? co.groupOperatingResult
					: co.csvGroupOperatingMirror;

	const pushEntry = (entry: CarryoverEntry) => {
		if (entry.group === "investing") investingEntries.push(entry);
		else if (entry.group === "financing") financingEntries.push(entry);
		else if (entry.group === "operating_result") operatingResultEntries.push(entry);
		else operatingFinancialEntries.push(entry);
	};

	for (const stmt of statements) {
		const rows = stmt === "financial" ? accounts.financial : accounts.result;
		const stmtLabel = stmt === "financial" ? co.stmtFinancial : co.stmtResult;
		for (const row of rows) {
			const val = row.amounts[carryIdx];
			if (val !== null && val !== undefined && val !== 0 && row.total) {
				if (printedTotalEur === null) printedTotalEur = val;
				continue;
			}
			const nonZeroItems = (row.items ?? []).filter((item) => {
				const itemVal = item.amounts[carryIdx];
				return itemVal !== null && itemVal !== undefined && itemVal !== 0;
			});
			const hasNonZeroRowVal = val !== null && val !== undefined && val !== 0;
			if (nonZeroItems.length === 0 && !hasNonZeroRowVal) continue;

			const block = requireRowBlock(row, `accounts/${accounts.fiscal_year} ${stmt} carryover row ${row.row}`);
			const group = classifyCarryoverGroup(stmt, block);
			const groupLabel = groupLabelFor(group);

			if (nonZeroItems.length > 0) {
				// Emit leaf single-account items only so a row and its item are never counted twice.
				for (const item of nonZeroItems) {
					const itemVal = item.amounts[carryIdx] as number;
					const formatted = formatApiAccountLabel(item, locale);
					pushEntry({
						group,
						groupLabel,
						statement: stmt,
						statementLabel: stmtLabel,
						row: row.row,
						item: item.item,
						label: formatted.label,
						labelLang: formatted.labelLang,
						amountEur: itemVal,
						amountExact: formatEuroExact(itemVal, locale),
						amountPlain: formatEuroPlain(itemVal, locale),
					});
				}
			} else if (hasNonZeroRowVal) {
				pushEntry({
					group,
					groupLabel,
					statement: stmt,
					statementLabel: stmtLabel,
					row: row.row,
					item: null,
					label: normalizePrintedLabel(row.label),
					labelLang: dataLang,
					amountEur: val,
					amountExact: formatEuroExact(val, locale),
					amountPlain: formatEuroPlain(val, locale),
				});
			}
		}
	}

	const entries = [...investingEntries, ...financingEntries, ...operatingResultEntries, ...operatingFinancialEntries];
	if (entries.length === 0 && printedTotalEur === null) return null;

	// Count each authorisation once: financial operating rows mirror result-statement operating authorisations,
	// so only count them if no result-statement operating authorisations are present.
	const authorisationCount =
		investingEntries.length +
		financingEntries.length +
		(operatingResultEntries.length > 0 ? operatingResultEntries.length : operatingFinancialEntries.length);

	const printedTotalExact = printedTotalEur !== null ? formatEuroExact(printedTotalEur, locale) : null;
	const leadSentence =
		printedTotalExact !== null
			? fill(co.leadWithPrintedTotal, { year: accounts.fiscal_year, total: printedTotalExact })
			: fill(co.leadNoPrintedTotal, { year: accounts.fiscal_year });

	const csvHeaders = [
		co.colGroup,
		co.colStatement,
		co.colRow,
		co.colAccount,
		co.colLabel,
		fill(co.colAmount, { year: accounts.fiscal_year }),
	];
	const csvRows = entries.map((e) => [
		e.groupLabel,
		e.statementLabel,
		String(e.row),
		e.item ?? "",
		e.label,
		String(e.amountEur),
	]);
	const csvText = `\uFEFF${[csvHeaders, ...csvRows].map((r) => r.map(escapeCsvCell).join(",")).join("\r\n")}\r\n`;

	return {
		fiscalYear: accounts.fiscal_year,
		heading: fill(co.heading, { year: accounts.fiscal_year }),
		leadSentence,
		printedTotalEur,
		printedTotalExact,
		entries,
		investingEntries,
		financingEntries,
		operatingResultEntries,
		operatingFinancialEntries,
		authorisationCount,
		detailsSummary: fill(co.detailsSummary, { count: authorisationCount }),
		tableCaption: fill(co.tableCaption, { year: accounts.fiscal_year }),
		tableRegionLabel: fill(co.tableRegionLabel, { year: accounts.fiscal_year }),
		csvHref: tableCsvDataHref(csvText),
		csvFileName: carryoverCsvFileName(locale, accounts.fiscal_year),
	};
}

/**
 * Build one short carryover line for the whole-budget unit page naming the
 * deduplicated authorisation count and linking to `/{year}/investitionen/#uebertraege`
 * (`/en/{year}/investments/#carryovers`). Zero is omitted everywhere.
 */
export function extractUnitCarryoverLine(
	detail: UnitDetail,
	fiscalYear: number,
	locale: Locale,
	accounts?: AnnualAccounts | null,
): UnitCarryoverLine | null {
	if (!detail.unit.is_whole_budget || !accounts) return null;
	const co = copy[locale].carryover;
	const model = prepareCarryoverModel(accounts, locale, { statementFilter: "all" });
	if (!model || model.authorisationCount === 0) return null;
	const count = model.authorisationCount;
	const text = model.printedTotalExact
		? fill(count === 1 ? co.unitLineWithTotalOne : co.unitLineWithTotalMany, {
				year: fiscalYear,
				total: model.printedTotalExact,
				count,
			})
		: fill(count === 1 ? co.unitLineOne : co.unitLineMany, {
				year: fiscalYear,
				count,
			});
	return {
		count,
		text,
		linkHref: `${investmentsRoute(locale, fiscalYear, "default")}#${co.sectionId}`,
		linkLabel: fill(co.unitLineLinkLabel, { year: fiscalYear }),
	};
}

export interface PreviousYearRestatement {
	priorYear: number;
	laterYear: number;
	laterDocHref: string;
	laterDocLabel: string;
	sentence: string;
}

/**
 * Check whether any later annual accounts document flags `checks.previous_year`
 * with `prior_year === fiscalYear && matches === false` (Req 3).
 */
export async function findPreviousYearRestatement(
	ars: string,
	budget: Budget,
	fiscalYear: number,
	locale: Locale,
): Promise<PreviousYearRestatement | null> {
	const laterAccountsYears = (budget.years ?? [])
		.filter((y) => y.accounts != null && y.fiscal_year > fiscalYear)
		.map((y) => y.fiscal_year)
		.sort((a, b) => a - b);

	const ar = copy[locale].accountsRestatement;
	for (const laterYear of laterAccountsYears) {
		const laterAcc = await getAccounts(ars, laterYear);
		const prev = laterAcc.checks.previous_year;
		if (!prev || prev.prior_year !== fiscalYear || prev.matches) continue;
		const diffParts: string[] = [];
		if (prev.income_diff_cents !== 0) {
			diffParts.push(fill(ar.diffIncome, { diff: formatSignedCentsExact(prev.income_diff_cents, locale) }));
		}
		if (prev.expenses_diff_cents !== 0) {
			diffParts.push(fill(ar.diffExpenses, { diff: formatSignedCentsExact(prev.expenses_diff_cents, locale) }));
		}
		if (prev.result_diff_cents !== 0) {
			diffParts.push(fill(ar.diffResult, { diff: formatSignedCentsExact(prev.result_diff_cents, locale) }));
		}
		if (diffParts.length === 0) {
			diffParts.push(fill(ar.diffResult, { diff: formatSignedCentsExact(prev.result_diff_cents, locale) }));
		}
		return {
			priorYear: fiscalYear,
			laterYear,
			laterDocHref: dataDocumentRoute(locale, laterAcc.document.sha256),
			laterDocLabel: fill(ar.laterDocLink, { laterYear }),
			sentence: fill(ar.line, {
				priorYear: fiscalYear,
				laterYear,
				diffs: diffParts.join(", "),
			}),
		};
	}
	return null;
}

export interface OperatingPaymentRow {
	row: number | null;
	/** The number as printed, with the letter of a sub-row. */
	rowText?: string;
	label: string;
	labelLang?: string;
	isTotal: boolean;
	amountEur: number | null;
	amountText: string | null;
	updatedPlanEur: number | null;
	updatedPlanText: string | null;
}

export interface OperatingPaymentsModel {
	heading: string;
	sentence: string;
	operatingBalanceEur: number;
	operatingBalanceShort: string;
	operatingBalanceExact: string;
	resultEur: number | null;
	detailsSummary: string;
	tableCaption: string;
	tableRegionLabel: string;
	hasUpdatedPlanCol: boolean;
	rows: OperatingPaymentRow[];
	csvHref: string;
	csvFileName: string;
}

const OPERATING_BLOCKS = new Set(["operating_in", "operating_out", "operating", "third_party_funds", "balance"]);

/**
 * Build the operating payments model (rows 1–17, optional 35a–35c, and row 36)
 * for `/{year}/` (Req 4). Explains why accrual result and operating cash differ
 * and exposes the rows in a closed `<details>` table + CSV (no picture).
 */
export function prepareOperatingPaymentsModel(params: {
	accounts: AnnualAccounts | null;
	accountsFinancialSummary?: AccountsSummary["financial"] | null;
	wholeBudgetUnit: UnitDetail | null;
	col: ColumnRef;
	fiscalYear: number;
	resultEur: number | null;
	isAccounts: boolean;
	locale: Locale;
}): OperatingPaymentsModel | null {
	const {
		accounts,
		accountsFinancialSummary = null,
		wholeBudgetUnit,
		col,
		fiscalYear,
		resultEur,
		isAccounts,
		locale,
	} = params;
	const op = copy[locale].operatingPayments;
	const dataLang = locale === "de" ? undefined : "de";

	const rows: OperatingPaymentRow[] = [];
	let operatingBalanceEur: number | null = null;
	let hasUpdatedPlanCol = false;

	if (isAccounts && accounts) {
		const actualIdx = accounts.columns.findIndex(
			(c) => c.role === "actual" && c.fiscal_year === fiscalYear && !isColumnUnfilled(accounts, c),
		);
		if (actualIdx < 0) return null;
		const updIdx = accounts.columns.findIndex(
			(c) => c.role === "updated_plan" && c.fiscal_year === fiscalYear && !isColumnUnfilled(accounts, c),
		);
		hasUpdatedPlanCol = updIdx >= 0;

		const opInRows: OperatingPaymentRow[] = [];
		const opOutRows: OperatingPaymentRow[] = [];
		const opBalRows: OperatingPaymentRow[] = [];
		const thirdPartyRows: OperatingPaymentRow[] = [];
		const netBalRows: OperatingPaymentRow[] = [];

		for (const line of accounts.financial) {
			const block = requireRowBlock(line, `accounts/${fiscalYear} financial row ${line.row}`);
			if (!OPERATING_BLOCKS.has(block)) continue;
			const amt = line.amounts[actualIdx] ?? null;
			const upd = updIdx >= 0 ? (line.amounts[updIdx] ?? null) : null;
			const entry: OperatingPaymentRow = {
				row: line.row,
				rowText: printedRow(line),
				label: normalizePrintedLabel(line.label),
				labelLang: dataLang,
				isTotal: Boolean(line.total),
				amountEur: amt,
				amountText: amt !== null ? formatEuroPlain(amt, locale) : null,
				updatedPlanEur: upd,
				updatedPlanText: upd !== null ? formatEuroPlain(upd, locale) : null,
			};
			if (block === "operating_in") opInRows.push(entry);
			else if (block === "operating_out") opOutRows.push(entry);
			else if (block === "operating") {
				if (amt !== null) operatingBalanceEur = amt;
				opBalRows.push(entry);
			} else if (block === "third_party_funds") thirdPartyRows.push(entry);
			else if (block === "balance") netBalRows.push(entry);
		}

		// Printed summary totals come verbatim from `AccountsSummary.financial`
		// because `getAccounts.financial` carries non-total kind rows only (no hardcoded row numbers).
		const fin = accountsFinancialSummary;
		if (!opInRows.some((r) => r.isTotal) && fin?.operating_in !== null && fin?.operating_in !== undefined) {
			opInRows.push({
				row: null,
				label: op.totalOperatingInLabel,
				isTotal: true,
				amountEur: fin.operating_in,
				amountText: formatEuroPlain(fin.operating_in, locale),
				updatedPlanEur: null,
				updatedPlanText: null,
			});
		}
		if (!opOutRows.some((r) => r.isTotal) && fin?.operating_out !== null && fin?.operating_out !== undefined) {
			opOutRows.push({
				row: null,
				label: op.totalOperatingOutLabel,
				isTotal: true,
				amountEur: fin.operating_out,
				amountText: formatEuroPlain(fin.operating_out, locale),
				updatedPlanEur: null,
				updatedPlanText: null,
			});
		}
		if (operatingBalanceEur === null && fin?.operating !== null && fin?.operating !== undefined) {
			operatingBalanceEur = fin.operating;
			opBalRows.push({
				row: null,
				label: op.totalOperatingBalanceLabel,
				isTotal: true,
				amountEur: fin.operating,
				amountText: formatEuroPlain(fin.operating, locale),
				updatedPlanEur: null,
				updatedPlanText: null,
			});
		}
		if (!netBalRows.some((r) => r.isTotal) && fin?.balance !== null && fin?.balance !== undefined) {
			netBalRows.push({
				row: null,
				label: op.totalNetBalanceLabel,
				isTotal: true,
				amountEur: fin.balance,
				amountText: formatEuroPlain(fin.balance, locale),
				updatedPlanEur: null,
				updatedPlanText: null,
			});
		}
		rows.push(...opInRows, ...opOutRows, ...opBalRows, ...thirdPartyRows, ...netBalRows);
	} else if (wholeBudgetUnit) {
		const finTable = wholeBudgetUnit.tables.find((t) => t.statement === "financial");
		if (!finTable) return null;
		const colIdx = finTable.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
		if (colIdx < 0) return null;

		for (const line of finTable.lines) {
			if (line.item !== null) continue;
			const block = requireRowBlock(line, `whole-budget financial row ${line.row}`);
			if (!OPERATING_BLOCKS.has(block)) continue;
			const amt = line.amounts[colIdx] ?? null;
			if (block === "operating" && amt !== null) {
				operatingBalanceEur = amt;
			}
			rows.push({
				row: line.row,
				rowText: printedRow(line),
				label: normalizePrintedLabel(line.label),
				labelLang: dataLang,
				isTotal: Boolean(line.total),
				amountEur: amt,
				amountText: amt !== null ? formatEuroPlain(amt, locale) : null,
				updatedPlanEur: null,
				updatedPlanText: null,
			});
		}
	}

	if (rows.length === 0 || operatingBalanceEur === null) return null;

	const operatingBalanceShort = formatEuroShort(operatingBalanceEur, locale);
	const operatingBalanceExact = formatEuroExact(operatingBalanceEur, locale);
	const columnKind: "accounts" | "provisional" | "plan" = isAccounts
		? "accounts"
		: col.role === "actual"
			? "provisional"
			: "plan";
	const sumsMatch = resultEur !== null && resultEur === operatingBalanceEur;
	const sentenceTemplate =
		resultEur === null
			? op.sentenceNoResult
			: columnKind === "accounts"
				? sumsMatch
					? op.sentenceAccountsEqual
					: op.sentenceAccounts
				: columnKind === "provisional"
					? sumsMatch
						? op.sentenceProvisionalEqual
						: op.sentenceProvisional
					: sumsMatch
						? op.sentencePlanEqual
						: op.sentencePlan;
	const sentence =
		resultEur !== null
			? fill(sentenceTemplate, {
					year: fiscalYear,
					result: formatEuroExact(resultEur, locale),
					operatingBalance: operatingBalanceExact,
				})
			: fill(sentenceTemplate, {
					year: fiscalYear,
					operatingBalance: operatingBalanceExact,
				});

	const csvHeaders = [
		op.colRow,
		op.colLabel,
		fill(op.colAmount, { year: fiscalYear }),
		...(hasUpdatedPlanCol ? [fill(op.colUpdatedPlan, { year: fiscalYear })] : []),
	];
	const csvRows = rows.map((r) => [
		r.row !== null ? (r.rowText ?? String(r.row)) : "",
		r.label,
		r.amountEur !== null ? String(r.amountEur) : "",
		...(hasUpdatedPlanCol ? [r.updatedPlanEur !== null ? String(r.updatedPlanEur) : ""] : []),
	]);
	const csvText = `\uFEFF${[csvHeaders, ...csvRows].map((r) => r.map(escapeCsvCell).join(",")).join("\r\n")}\r\n`;

	return {
		heading: op.heading,
		sentence,
		operatingBalanceEur,
		operatingBalanceShort,
		operatingBalanceExact,
		resultEur,
		detailsSummary: op.detailsSummary,
		tableCaption: fill(op.tableCaption, { year: fiscalYear }),
		tableRegionLabel: fill(op.tableRegionLabel, { year: fiscalYear }),
		hasUpdatedPlanCol,
		rows,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: operatingPaymentsCsvFileName(locale, fiscalYear),
	};
}

export interface PreparedAccountsWholeTable
	extends Pick<
		StatementTableView,
		| "id"
		| "captionTitle"
		| "captionExplainer"
		| "captionMeta"
		| "columns"
		| "rows"
		| "checkVerdict"
		| "csvHref"
		| "csvFileName"
		| "csvLabel"
	> {
	statement: Statement;
	glossaryHref: string;
	glossaryLinkLabel: string;
	checkKind: "exact" | "rounding" | null;
}

export interface AccountsInvestmentsLine {
	prefix: string;
	summaryText: string;
	linkHref: string;
	linkLabel: string;
}

/**
 * Build one compact investments-and-loans line from `AccountsSummary.financial`
 * for the whole-budget unit page of an accounts year so annual-accounts
 * investment receipts/outflows (never the plan's) stand beside the summary.
 */
export function prepareAccountsInvestmentsLine(
	accountsSummary: AccountsSummary | null,
	fiscalYear: number,
	investmentsHref: string,
	locale: Locale,
): AccountsInvestmentsLine | null {
	const fin = accountsSummary?.financial;
	if (!fin) return null;
	if (
		fin.investing_in === null &&
		fin.investing_out === null &&
		fin.investing === null &&
		fin.borrowing === null &&
		fin.repayment === null
	) {
		return null;
	}
	const t = copy[locale];
	const inv = t.investments;
	const missing = t.lensView.notReported;
	return {
		prefix: fill(inv.lowerLevelPrefix, { year: fiscalYear, basis: t.totalsStrip.basisActual }),
		summaryText: fill(inv.lowerLevelSummary, {
			investingIn: fin.investing_in !== null ? formatEuroExact(fin.investing_in, locale) : missing,
			investingOut: fin.investing_out !== null ? formatEuroExact(fin.investing_out, locale) : missing,
			investing: fin.investing !== null ? formatSignedChangeExact(fin.investing, locale) : missing,
			borrowing: fin.borrowing !== null ? formatEuroExact(fin.borrowing, locale) : missing,
			repayment: fin.repayment !== null ? formatEuroExact(fin.repayment, locale) : missing,
		}),
		linkHref: investmentsHref,
		linkLabel: fill(inv.lowerLevelLinkLabel, { year: fiscalYear }),
	};
}

/**
 * Prepare BudgetTable-compatible whole-budget statement tables directly from an
 * annual-accounts answer (`Gesamtergebnisrechnung` and `Gesamtfinanzrechnung`),
 * including printed summary total rows from `AccountsSummary` and `cash_check`
 * without inventing a per-table check verdict or hardcoding state-law row numbers.
 */
export function prepareAccountsStatementTables(
	accounts: AnnualAccounts,
	locale: Locale,
	accountsSummary: AccountsSummary | null = null,
): PreparedAccountsWholeTable[] {
	const t = copy[locale];
	const totLbl = t.wholeBudget.accountsTotalLabels;
	const dataLang = locale === "de" ? undefined : "de";

	// Keep filled columns of the closing year (actual, updated_plan, carryover).
	const keptCols: { col: Column; index: number }[] = [];
	accounts.columns.forEach((col, index) => {
		if (isColumnUnfilled(accounts, col)) return;
		if (col.role === "actual" && col.fiscal_year !== accounts.fiscal_year) return;
		keptCols.push({ col, index });
	});
	if (keptCols.length === 0) return [];

	const columns: TableColumnHeader[] = keptCols.map(({ col }) => ({
		roleLabel: col.role === "actual" ? t.accountsActualRole : t.rolesHead[col.role],
		yearLabel: col.fiscal_year !== null ? String(col.fiscal_year) : null,
		isActive: col.role === "actual" && col.fiscal_year === accounts.fiscal_year,
	}));

	const pushSummaryRow = (
		rows: TableRowData[],
		csvRows: string[][],
		label: string,
		block: string,
		valForCol: (col: Column) => number | null | undefined,
	) => {
		const rawVals = keptCols.map(({ col }) => {
			const v = valForCol(col);
			return v === undefined ? null : v;
		});
		if (rawVals.every((v) => v === null)) return;
		rows.push({
			row: null,
			item: null,
			isTotal: true,
			block,
			groups: [],
			label,
			amounts: rawVals.map((v) => (v !== null ? formatEuroPlain(v, locale) : null)),
		});
		csvRows.push(["", "", label, ...rawVals.map((v) => (v !== null ? String(v) : ""))]);
	};

	const cashCol =
		accounts.cash_check && accounts.cash_check.status !== "not_comparable" && accounts.cash_check.status !== "absent"
			? (accounts.cash_check.columns.find(
					(c) => c.fiscal_year === accounts.fiscal_year && c.role === "actual" && c.comparable,
				) ?? null)
			: null;

	const statements: Statement[] = ["result", "financial"];
	const tables: PreparedAccountsWholeTable[] = [];

	for (const stmt of statements) {
		const srcRows = stmt === "result" ? accounts.result : accounts.financial;
		if (srcRows.length === 0) continue;

		const rows: TableRowData[] = [];
		const csvRows: string[][] = [];

		// Append printed kind/item rows grouped by block so summary totals stand at each block boundary.
		let lastBlock: string | null = null;
		const flushBlockTotals = (prevBlock: string | null) => {
			if (!prevBlock || !accountsSummary) return;
			if (stmt === "result") {
				if (prevBlock === "ordinary_income") {
					pushSummaryRow(rows, csvRows, totLbl.income, "ordinary_income", (col) =>
						col.role === "actual"
							? accountsSummary.totals.income
							: col.role === "updated_plan"
								? accountsSummary.updated_plan?.income
								: null,
					);
				} else if (prevBlock === "ordinary_expenses") {
					pushSummaryRow(rows, csvRows, totLbl.expenses, "ordinary_expenses", (col) =>
						col.role === "actual"
							? accountsSummary.totals.expenses
							: col.role === "updated_plan"
								? accountsSummary.updated_plan?.expenses
								: null,
					);
				}
			} else if (stmt === "financial" && accountsSummary.financial) {
				const fin = accountsSummary.financial;
				if (prevBlock === "operating_in") {
					pushSummaryRow(rows, csvRows, totLbl.operating_in, "operating_in", (col) =>
						col.role === "actual" ? fin.operating_in : null,
					);
				} else if (prevBlock === "operating_out") {
					pushSummaryRow(rows, csvRows, totLbl.operating_out, "operating_out", (col) =>
						col.role === "actual" ? fin.operating_out : null,
					);
					pushSummaryRow(rows, csvRows, totLbl.operating, "operating", (col) =>
						col.role === "actual" ? fin.operating : null,
					);
				} else if (prevBlock === "investing_in") {
					pushSummaryRow(rows, csvRows, totLbl.investing_in, "investing_in", (col) =>
						col.role === "actual" ? fin.investing_in : null,
					);
				} else if (prevBlock === "investing_out") {
					pushSummaryRow(rows, csvRows, totLbl.investing_out, "investing_out", (col) =>
						col.role === "actual" ? fin.investing_out : null,
					);
					pushSummaryRow(rows, csvRows, totLbl.investing, "investing", (col) =>
						col.role === "actual" ? fin.investing : null,
					);
					pushSummaryRow(rows, csvRows, totLbl.balance, "balance", (col) =>
						col.role === "actual" ? fin.balance : null,
					);
				}
			}
		};

		const flushedBlocks = new Set<string>();
		for (const row of srcRows) {
			const block = requireRowBlock(row, `accounts/${accounts.fiscal_year} ${stmt} row ${row.row}`);
			if (lastBlock && lastBlock !== block && !flushedBlocks.has(lastBlock)) {
				flushBlockTotals(lastBlock);
				flushedBlocks.add(lastBlock);
			}
			lastBlock = block;
			const amounts = keptCols.map(({ col, index }) => {
				const raw = row.amounts[index];
				if (raw === null || raw === undefined) return null;
				if (col.role === "carryover" && raw === 0) return null;
				return formatEuroPlain(raw, locale);
			});
			const label = normalizePrintedLabel(row.label);
			rows.push({
				row: row.row,
				rowText: printedRow(row),
				item: null,
				isTotal: Boolean(row.total),
				block,
				groups: [],
				label,
				labelLang: dataLang,
				amounts,
			});
			csvRows.push([
				printedRow(row),
				"",
				label,
				...keptCols.map(({ col, index }) => {
					const raw = row.amounts[index];
					if (raw === null || raw === undefined) return "";
					if (col.role === "carryover" && raw === 0) return "";
					return String(raw);
				}),
			]);

			for (const item of row.items ?? []) {
				const formatted = formatApiAccountLabel(item, locale);
				const itemAmounts = keptCols.map(({ col, index }) => {
					const raw = item.amounts[index];
					if (raw === null || raw === undefined) return null;
					if (col.role === "carryover" && raw === 0) return null;
					return formatEuroPlain(raw, locale);
				});
				rows.push({
					row: row.row,
					rowText: printedRow(row),
					item: item.item,
					page: item.page ?? undefined,
					isTotal: false,
					block,
					groups: [],
					label: formatted.label,
					labelLang: formatted.labelLang,
					amounts: itemAmounts,
				});
				csvRows.push([
					printedRow(row),
					item.item,
					formatted.label,
					...keptCols.map(({ col, index }) => {
						const raw = item.amounts[index];
						if (raw === null || raw === undefined) return "";
						if (col.role === "carryover" && raw === 0) return "";
						return String(raw);
					}),
				]);
			}
		}
		if (lastBlock && !flushedBlocks.has(lastBlock)) {
			flushBlockTotals(lastBlock);
			flushedBlocks.add(lastBlock);
		}
		// Ensure key summary totals appear even if a statement had no non-zero rows in a given block.
		if (stmt === "result" && accountsSummary) {
			if (!flushedBlocks.has("ordinary_income")) flushBlockTotals("ordinary_income");
			if (!flushedBlocks.has("ordinary_expenses")) flushBlockTotals("ordinary_expenses");
			pushSummaryRow(rows, csvRows, totLbl.result, "result", (col) =>
				col.role === "actual"
					? accountsSummary.totals.result
					: col.role === "updated_plan"
						? accountsSummary.updated_plan?.result
						: null,
			);
		} else if (stmt === "financial" && accountsSummary?.financial) {
			for (const blk of ["operating_in", "operating_out", "investing_in", "investing_out"]) {
				if (!flushedBlocks.has(blk)) flushBlockTotals(blk);
			}
			if (cashCol) {
				pushSummaryRow(rows, csvRows, totLbl.opening_cash, "cash", (col) =>
					col.role === "actual" ? cashCol.opening_eur : null,
				);
				pushSummaryRow(rows, csvRows, totLbl.closing_cash, "cash", (col) =>
					col.role === "actual" ? cashCol.closing_eur : null,
				);
			}
		}

		const captionTitle = `${t.overallAccountsStatements[stmt]} ${accounts.fiscal_year}`;
		const glossaryId = stmt === "result" ? "ergebnisplan" : "finanzplan";
		const glossaryTerm = t.pages.glossary.terms.find((e) => e.id === glossaryId)?.term ?? captionTitle;
		const csvHeader = [
			t.unitView.tableRowHeader,
			t.unitView.tableItemHeader,
			t.unitView.tableLabelHeader,
			// The table's own column names, without the soft hyphens that only serve the page.
			...columns.map((c) => `${[c.roleLabel.replaceAll("\u00AD", ""), c.yearLabel].filter(Boolean).join(" ")} (EUR)`),
		];
		const csvText = `\uFEFF${[csvHeader, ...csvRows].map((r) => r.map(escapeCsvCell).join(",")).join("\r\n")}\r\n`;

		tables.push({
			id: `accounts-table-${stmt}`,
			statement: stmt,
			captionTitle,
			captionExplainer: t.statementExplainers[stmt],
			captionMeta: `${t.documentKinds.annual_accounts} ${accounts.fiscal_year} · ${t.unitView.tableAmountsUnit}`,
			glossaryHref: glossaryAnchor(locale, glossaryId),
			glossaryLinkLabel: fill(t.ui.glossaryTermLink, { term: glossaryTerm }),
			columns,
			rows,
			checkKind: null,
			checkVerdict: null,
			csvHref: tableCsvDataHref(csvText),
			csvFileName: accountsWholeStatementCsvFileName(locale, accounts.fiscal_year, stmt),
			csvLabel: fill(t.unitView.csvLabelTable, { caption: captionTitle }),
		});
	}

	return tables;
}
