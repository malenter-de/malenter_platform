// Pure arithmetic explanation engine for a budget node and its direct children.
// Answers four questions from Node.kinds and Node.figures alone:
// 1. Composition: what the plan-year expenses are made of, by kind (rounded shares sum to 100.0%).
// 2. Coverage: how ordinary income, interest/internal charges and general funds relate to expenses and result.
// 3. Change: how plan-year expenses moved against previous_plan, by kind and by child.
// 4. Bridge: from ordinary income and expenses via financial result and internal charges to the result.
//
// No text, no formatting, no catalogue, no filesystem or network access:
// numbers, signs, rounding decisions, and structural keys only.

import type { KindFigures, Node, ResultFigures, RowBlock } from "./api/index.ts";
import type { ColumnRef } from "./budget.ts";
import { requireRowBlock } from "./row-blocks.ts";

/** Strict upper bounds for calling an expense change "nearly unchanged". */
export const FLAT_CHANGE_EUR_THRESHOLD = 1_000;
export const FLAT_CHANGE_PCT_THRESHOLD = 0.01;

/** Maximum number of individual kinds listed for a year-on-year change. */
export const MAX_KIND_MOVERS = 4;
/** Share of total absolute movement to explain before stopping (4/5 = 80%). */
export const KIND_MOVERS_COVERAGE_NUM = 4;
export const KIND_MOVERS_COVERAGE_DEN = 5;

/** Maximum number of continuing children listed as largest movers. */
export const MAX_CHILD_MOVERS = 3;

/** Tenths-of-a-percent scale (1 unit = 0.1%, 1,000 units = 100.0%). */
export const PERCENT_TENTHS_SCALE = 1_000;

export type PercentDisplay = { kind: "exact"; fraction: number } | { kind: "below_min"; minFraction: number };

export interface CompositionItem {
	row: number;
	printedLabel: string;
	plainDe?: string | null;
	slugEn?: string | null;
	plainEn?: string | null;
	amount: number;
	/** Exact signed fraction of totalExpenses; null when totalExpenses === 0. */
	share: number | null;
	/** Largest-remainder rounded 0.1% share summing to 1.0 (100.0%); null when totalExpenses === 0. */
	shareRounded: number | null;
}

export interface Composition {
	planYear: number;
	totalExpenses: number;
	/** Printed total expenses from the node's figure (may differ from totalExpenses by rounding). */
	nodeExpenses: number;
	/** nodeExpenses - totalExpenses; non-zero when rounded kind rows differ from the printed total. */
	roundingDiff: number;
	/** True only when all expense kinds are printed and |roundingDiff| fits cent-to-euro rounding bounds. */
	isRoundingDiff: boolean;
	items: CompositionItem[];
	/** Count of expense kinds explicitly printed as 0 EUR in the plan year. */
	omittedZeroCount: number;
	/** Count of expense kinds whose plan-year amount is null (not printed in that column). */
	omittedUnprintedCount: number;
}

export type BalanceStatus = "surplus" | "deficit" | "balanced";
export type OrdinaryCoverageStatus = BalanceStatus | "empty";

export type CoverageStatus =
	| "root_surplus"
	| "root_deficit"
	| "root_balanced"
	| "surplus"
	| "deficit"
	| "balanced"
	| "empty";

export interface CoverageItem {
	row: number;
	printedLabel: string;
	plainDe?: string | null;
	slugEn?: string | null;
	plainEn?: string | null;
	amount: number;
	shareOfIncome: number | null;
	shareOfExpenses: number | null;
}

export type CoverageEntryKind = "income" | "financial" | "internal" | "general_funds";

export interface CoverageEntry {
	kind: CoverageEntryKind;
	row: number | null;
	printedLabel: string | null;
	plainDe?: string | null;
	slugEn?: string | null;
	plainEn?: string | null;
	/** Signed euro contribution; for non-root nodes with result <= 0, entries sum to expenses. */
	amount: number;
}

export interface Coverage {
	isRoot: boolean;
	status: CoverageStatus;
	/** Relation of ordinary income to ordinary expenses alone. */
	ordinaryStatus: OrdinaryCoverageStatus;
	/** Sign of the overall result, including financial result and internal charges. */
	resultStatus: BalanceStatus;
	planYear: number;
	income: number;
	expenses: number;
	ordinaryBalance: number;
	financialResult: number;
	internalResult: number;
	/** financialResult + internalResult (the blocks between ordinary balance and result). */
	nonOrdinaryResult: number;
	result: number;
	/** Positive amount remaining to be covered from general municipal funds (-result when non-root and result < 0). */
	generalFundsNeeded: number;
	/** Positive surplus amount (result when result > 0, else 0). */
	surplusAmount: number;
	/** Positive deficit amount (-result when result < 0, else 0). */
	deficitAmount: number;
	/** Ordinary income divided by ordinary expenses only when 0 < income < expenses; null otherwise. */
	coverageShare: number | null;
	/** Rounded 0.1% display decision for coverageShare; never rounds a non-zero share down to 0.0%. */
	coverageShareDisplay: PercentDisplay | null;
	incomeItems: CoverageItem[];
	/** Reconciled coverage entries (income kinds, non-zero financial/internal blocks, and general funds). */
	entries: CoverageEntry[];
}

export type ChangeDirection = "up" | "down" | "flat";

export interface KindChangeItem {
	row: number;
	printedLabel: string;
	plainDe?: string | null;
	slugEn?: string | null;
	plainEn?: string | null;
	previousAmount: number;
	planAmount: number;
	delta: number;
}

export interface OtherKindsChange {
	amount: number;
	count: number;
}

export interface ChildChangeItem {
	id: string;
	label: string;
	unitSlug: string | null;
	previousAmount: number | null;
	planAmount: number;
	delta: number;
}

export type ChangeUnavailableReason = "no_column" | "different_basis" | "missing_previous" | "missing_target";

export interface UnavailableChange {
	available: false;
	reason: ChangeUnavailableReason;
	planYear: number;
	previousYear: number | null;
}

export interface AvailableChange {
	available: true;
	planYear: number;
	previousYear: number;
	previousExpenses: number;
	planExpenses: number;
	delta: number;
	/** Signed fractional change (delta / previousExpenses) when previousExpenses > 0; null otherwise. */
	percentChange: number | null;
	/** Rounded 0.1% display decision; non-zero changes smaller than 0.05% report below_min instead of 0.0%. */
	percentDisplay: PercentDisplay | null;
	direction: ChangeDirection;
	kindMovers: KindChangeItem[];
	otherKinds: OtherKindsChange | null;
	hasChildren: boolean;
	childMovers: ChildChangeItem[];
	newChildren: ChildChangeItem[];
	endedChildren: ChildChangeItem[];
}

export type ExpenseChange = UnavailableChange | AvailableChange;

export type BridgeRowKind =
	| "ordinary_income"
	| "ordinary_expenses"
	| "ordinary_balance"
	| "financial_result"
	| "internal_charges"
	| "result";

export interface BridgeRow {
	kind: BridgeRowKind;
	/** Signed euro contribution as it enters the bridge arithmetic. */
	amount: number;
	isSubtotal: boolean;
	isTotal: boolean;
}

export interface ResultBridge {
	planYear: number;
	ordinaryIncome: number;
	ordinaryExpenses: number;
	ordinaryBalance: number;
	interestReceived: number;
	interestPaid: number;
	financialResult: number;
	internalReceived: number;
	internalCharged: number;
	internalResult: number;
	computedResult: number;
	result: number;
	/** result - computedResult; non-zero when rounded blocks differ from the printed result. */
	roundingDiff: number;
	/** True only when all bridge kinds are printed and |roundingDiff| fits cent-to-euro rounding bounds. */
	isRoundingDiff: boolean;
	rows: BridgeRow[];
}

export interface NodeExplanation {
	planYear: number;
	composition: Composition;
	coverage: Coverage;
	change: ExpenseChange;
	bridge: ResultBridge;
}

function kindAmountAt(kind: KindFigures, index: number): number | null {
	if (index < 0 || index >= kind.amounts.length) return null;
	return kind.amounts[index] ?? null;
}

function sumKindsSigned(kinds: readonly KindFigures[], block: RowBlock, index: number): number {
	let total = 0;
	for (const kind of kinds) {
		if (requireRowBlock(kind, `kind row ${kind.row}`) !== block) continue;
		const amt = kindAmountAt(kind, index);
		if (amt !== null) {
			total += kind.sign * amt;
		}
	}
	return total;
}

function sumKindsBySign(kinds: readonly KindFigures[], block: RowBlock, sign: 1 | -1, index: number): number {
	let total = 0;
	for (const kind of kinds) {
		if (requireRowBlock(kind, `kind row ${kind.row}`) !== block || kind.sign !== sign) continue;
		const amt = kindAmountAt(kind, index);
		if (amt !== null) {
			total += amt;
		}
	}
	return total;
}

/**
 * Round a ratio to 0.1% (one tenth of a percent), refusing to round a non-zero
 * numerator down to 0.0% by returning `below_min` instead.
 */
export function roundPercentDisplay(numerator: number, denominator: number): PercentDisplay | null {
	if (denominator <= 0) return null;
	if (numerator === 0) return { kind: "exact", fraction: 0 };
	const fraction = numerator / denominator;
	const roundedAbsTenths = Math.round(Math.abs(fraction) * PERCENT_TENTHS_SCALE);
	if (roundedAbsTenths === 0) {
		return { kind: "below_min", minFraction: 1 / PERCENT_TENTHS_SCALE };
	}
	const signedTenths = fraction < 0 ? -roundedAbsTenths : roundedAbsTenths;
	return { kind: "exact", fraction: signedTenths / PERCENT_TENTHS_SCALE };
}

/**
 * Round exact item shares to 0.1% using largest-remainder (Hamilton) apportionment
 * so that the rounded percentages sum to exactly 100.0% (1,000 tenths).
 */
export function roundCompositionShares(items: readonly { row: number; amount: number }[], total: number): number[] {
	if (total <= 0 || items.length === 0) return [];
	const exactTenths = items.map((item) => (item.amount / total) * PERCENT_TENTHS_SCALE);
	const floors = exactTenths.map((value) => Math.floor(value));
	const remainders = exactTenths.map((value, idx) => value - floors[idx]);
	const floorSum = floors.reduce((sum, value) => sum + value, 0);
	const deficit = Math.round(PERCENT_TENTHS_SCALE - floorSum);

	const order = items.map((_, idx) => idx);
	order.sort(
		(a, b) =>
			remainders[b] - remainders[a] ||
			Math.abs(items[b].amount) - Math.abs(items[a].amount) ||
			items[a].row - items[b].row,
	);

	const tenths = [...floors];
	if (deficit > 0) {
		for (let i = 0; i < deficit && i < order.length; i++) {
			tenths[order[i]] += 1;
		}
	} else if (deficit < 0) {
		for (let i = 0; i < -deficit && i < order.length; i++) {
			tenths[order[order.length - 1 - i]] -= 1;
		}
	}
	return tenths.map((t) => t / PERCENT_TENTHS_SCALE);
}

/** Build Part 1: plan-year ordinary expense composition by kind, largest first, omitting zeros and unprinted rows. */
export function computeComposition(
	kinds: readonly KindFigures[],
	planIndex: number,
	planYear: number,
	nodeExpensesOverride?: number | null,
): Composition {
	const nonZero: {
		row: number;
		printedLabel: string;
		plainDe: string | null;
		slugEn: string | null;
		plainEn: string | null;
		amount: number;
	}[] = [];
	let omittedZeroCount = 0;
	let omittedUnprintedCount = 0;

	for (const kind of kinds) {
		if (requireRowBlock(kind, `kind row ${kind.row}`) !== "ordinary_expenses") continue;
		const raw = kindAmountAt(kind, planIndex);
		if (raw === null) {
			omittedUnprintedCount += 1;
			continue;
		}
		if (raw === 0) {
			omittedZeroCount += 1;
			continue;
		}
		// A kind in `ordinary_expenses` with sign === 1 (e.g. a global expense
		// reduction) lowers expenses: keep it visible as a negative composition item
		// so the unit picture and breakdown name the cut instead of omitting it.
		const signed = kind.sign === 1 ? -raw : raw;
		nonZero.push({
			row: kind.row,
			printedLabel: kind.label,
			plainDe: kind.plain_de ?? null,
			slugEn: kind.slug_en ?? null,
			plainEn: kind.plain_en ?? null,
			amount: signed,
		});
	}

	const positiveItems = nonZero.filter((item) => item.amount > 0);
	const grossExpenses = positiveItems.reduce((sum, item) => sum + item.amount, 0);
	const totalExpenses = nonZero.reduce((sum, item) => sum + item.amount, 0);
	const nodeExpenses = nodeExpensesOverride ?? totalExpenses;
	const roundingDiff = nodeExpenses - totalExpenses;
	const printedExpenseRows = nonZero.length + omittedZeroCount;
	const isRoundingDiff =
		omittedUnprintedCount === 0 && roundingDiff !== 0 && Math.abs(roundingDiff) <= Math.max(1, printedExpenseRows);
	nonZero.sort((a, b) => b.amount - a.amount || a.row - b.row);

	const shareBase = grossExpenses > 0 ? grossExpenses : totalExpenses;
	const positiveSorted = nonZero.filter((item) => item.amount > 0);
	const roundedPositiveShares = shareBase > 0 ? roundCompositionShares(positiveSorted, shareBase) : [];
	let posIdx = 0;
	const items: CompositionItem[] = nonZero.map((item) => {
		if (item.amount <= 0) {
			return { ...item, share: null, shareRounded: null };
		}
		const idx = posIdx;
		posIdx += 1;
		return {
			...item,
			share: shareBase > 0 ? item.amount / shareBase : null,
			shareRounded: shareBase > 0 ? (roundedPositiveShares[idx] ?? null) : null,
		};
	});

	return {
		planYear,
		totalExpenses,
		nodeExpenses,
		roundingDiff,
		isRoundingDiff,
		items,
		omittedZeroCount,
		omittedUnprintedCount,
	};
}

/** Build Part 4: bridge from ordinary income and expenses to the result. */
export function computeBridge(
	kinds: readonly KindFigures[],
	planIndex: number,
	planFigure: ResultFigures,
): ResultBridge {
	const countKinds = (block: RowBlock) => {
		let printed = 0;
		let unprinted = 0;
		for (const kind of kinds) {
			if (requireRowBlock(kind, `kind row ${kind.row}`) !== block) continue;
			if (kindAmountAt(kind, planIndex) === null) unprinted += 1;
			else printed += 1;
		}
		return { printed, unprinted };
	};
	const incCounts = countKinds("ordinary_income");
	const expCounts = countKinds("ordinary_expenses");
	const finCounts = countKinds("financial");
	const intCounts = countKinds("internal");

	const kindsIncomeSigned = sumKindsSigned(kinds, "ordinary_income", planIndex);
	const kindsExpensesSigned = sumKindsSigned(kinds, "ordinary_expenses", planIndex);
	const kindsIncome = kindsIncomeSigned;
	const kindsExpenses = -kindsExpensesSigned;

	// Align ordinary income/expenses to the printed figure only when all feeding rows
	// are printed and the gap lies within cent-to-euro rounding bounds (<= N rows).
	const alignIncome =
		planFigure.income !== null &&
		incCounts.printed > 0 &&
		incCounts.unprinted === 0 &&
		Math.abs(planFigure.income - kindsIncome) <= Math.max(1, incCounts.printed);
	const alignExpenses =
		planFigure.expenses !== null &&
		expCounts.printed > 0 &&
		expCounts.unprinted === 0 &&
		Math.abs(planFigure.expenses - kindsExpenses) <= Math.max(1, expCounts.printed);

	const ordinaryIncome = alignIncome ? (planFigure.income as number) : kindsIncome;
	const ordinaryExpenses = alignExpenses ? (planFigure.expenses as number) : kindsExpenses;
	const ordinaryIncomeSigned = alignIncome ? (planFigure.income as number) : kindsIncomeSigned;
	const ordinaryExpensesSigned = alignExpenses ? -(planFigure.expenses as number) : kindsExpensesSigned;
	const ordinaryBalance = ordinaryIncomeSigned + ordinaryExpensesSigned;

	const interestReceived = sumKindsBySign(kinds, "financial", 1, planIndex);
	const interestPaid = sumKindsBySign(kinds, "financial", -1, planIndex);
	const financialResult = sumKindsSigned(kinds, "financial", planIndex);

	const internalReceived = sumKindsBySign(kinds, "internal", 1, planIndex);
	const internalCharged = sumKindsBySign(kinds, "internal", -1, planIndex);
	const internalResult = sumKindsSigned(kinds, "internal", planIndex);

	const computedResult = ordinaryBalance + financialResult + internalResult;
	const result = planFigure.result ?? computedResult;
	const roundingDiff = result - computedResult;
	const hasUnprintedBridgeKind =
		incCounts.unprinted > 0 || expCounts.unprinted > 0 || finCounts.unprinted > 0 || intCounts.unprinted > 0;
	const isRoundingDiff = !hasUnprintedBridgeKind && roundingDiff !== 0 && Math.abs(roundingDiff) <= 4;

	const rows: BridgeRow[] = [
		{ kind: "ordinary_income", amount: ordinaryIncomeSigned, isSubtotal: false, isTotal: false },
		{ kind: "ordinary_expenses", amount: ordinaryExpensesSigned, isSubtotal: false, isTotal: false },
		{ kind: "ordinary_balance", amount: ordinaryBalance, isSubtotal: true, isTotal: false },
		{ kind: "financial_result", amount: financialResult, isSubtotal: false, isTotal: false },
		{ kind: "internal_charges", amount: internalResult, isSubtotal: false, isTotal: false },
		{ kind: "result", amount: result, isSubtotal: false, isTotal: true },
	];

	return {
		planYear: planFigure.fiscal_year,
		ordinaryIncome,
		ordinaryExpenses,
		ordinaryBalance,
		interestReceived,
		interestPaid,
		financialResult,
		internalReceived,
		internalCharged,
		internalResult,
		computedResult,
		result,
		roundingDiff,
		isRoundingDiff,
		rows,
	};
}

/** Build Part 2: how own income, interest/internal charges and general funds cover the plan-year expenses. */
export function computeCoverage(
	node: Node,
	kinds: readonly KindFigures[],
	planIndex: number,
	bridge: ResultBridge,
): Coverage {
	const isRoot = node.kind === "root";
	const income = bridge.ordinaryIncome;
	const expenses = bridge.ordinaryExpenses;
	const ordinaryBalance = bridge.ordinaryBalance;
	const financialResult = bridge.financialResult;
	const internalResult = bridge.internalResult;
	const nonOrdinaryResult = financialResult + internalResult;
	const result = bridge.result;

	const rawIncomeItems: CoverageItem[] = [];
	for (const kind of kinds) {
		if (requireRowBlock(kind, `kind row ${kind.row}`) !== "ordinary_income") continue;
		const amount = kindAmountAt(kind, planIndex) ?? 0;
		if (amount === 0) continue;
		rawIncomeItems.push({
			row: kind.row,
			printedLabel: kind.label,
			plainDe: kind.plain_de ?? null,
			slugEn: kind.slug_en ?? null,
			plainEn: kind.plain_en ?? null,
			amount,
			shareOfIncome: income !== 0 ? amount / income : null,
			shareOfExpenses: expenses > 0 ? amount / expenses : null,
		});
	}
	rawIncomeItems.sort((a, b) => b.amount - a.amount || a.row - b.row);

	const isEmpty = !isRoot && expenses === 0 && income === 0 && result === 0 && nonOrdinaryResult === 0;
	const ordinaryStatus: OrdinaryCoverageStatus = isEmpty
		? "empty"
		: ordinaryBalance > 0
			? "surplus"
			: ordinaryBalance < 0
				? "deficit"
				: "balanced";
	const resultStatus: BalanceStatus = result > 0 ? "surplus" : result < 0 ? "deficit" : "balanced";

	let status: CoverageStatus;
	if (isRoot) {
		status = result > 0 ? "root_surplus" : result < 0 ? "root_deficit" : "root_balanced";
	} else if (isEmpty) {
		status = "empty";
	} else if (result > 0) {
		status = "surplus";
	} else if (result === 0) {
		status = "balanced";
	} else {
		status = "deficit";
	}

	const generalFundsNeeded = !isRoot && result < 0 ? -result : 0;
	const coverageShare = expenses > 0 && income > 0 && income < expenses ? income / expenses : null;
	const coverageShareDisplay =
		expenses > 0 && income > 0 && income < expenses ? roundPercentDisplay(income, expenses) : null;

	const entries: CoverageEntry[] = rawIncomeItems.map((item) => ({
		kind: "income",
		row: item.row,
		printedLabel: item.printedLabel,
		plainDe: item.plainDe ?? null,
		slugEn: item.slugEn ?? null,
		plainEn: item.plainEn ?? null,
		amount: item.amount,
	}));
	if (financialResult !== 0) {
		entries.push({ kind: "financial", row: null, printedLabel: null, amount: financialResult });
	}
	if (internalResult !== 0) {
		entries.push({ kind: "internal", row: null, printedLabel: null, amount: internalResult });
	}
	if (generalFundsNeeded > 0) {
		entries.push({ kind: "general_funds", row: null, printedLabel: null, amount: generalFundsNeeded });
	}

	return {
		isRoot,
		status,
		ordinaryStatus,
		resultStatus,
		planYear: bridge.planYear,
		income,
		expenses,
		ordinaryBalance,
		financialResult,
		internalResult,
		nonOrdinaryResult,
		result,
		generalFundsNeeded,
		surplusAmount: Math.max(result, 0),
		deficitAmount: result < 0 ? -result : 0,
		coverageShare,
		coverageShareDisplay,
		incomeItems: rawIncomeItems,
		entries,
	};
}

/** Classify expense movement direction using the strict < 1% and < 1,000 € flat threshold. */
export function classifyChangeDirection(delta: number, percentChange: number | null): ChangeDirection {
	if (delta === 0) return "flat";
	if (
		Math.abs(delta) < FLAT_CHANGE_EUR_THRESHOLD &&
		percentChange !== null &&
		Math.abs(percentChange) < FLAT_CHANGE_PCT_THRESHOLD
	) {
		return "flat";
	}
	return delta > 0 ? "up" : "down";
}

/** Build Part 3: change of ordinary expenses against the immediately preceding same-basis column of the same plan. */
export function computeChange(
	node: Node,
	kinds: readonly KindFigures[],
	targetIndex: number,
	children: readonly Node[],
): ExpenseChange {
	const targetFigure = node.figures[targetIndex];
	const planYear = targetFigure.fiscal_year;
	const prevIndex = targetIndex > 0 ? targetIndex - 1 : -1;

	if (prevIndex === -1) {
		return { available: false, reason: "no_column", planYear, previousYear: null };
	}

	const prevFigure = node.figures[prevIndex];
	const targetIsActual = targetFigure.role === "actual";
	const prevIsActual = prevFigure.role === "actual";
	// Never compare planned figures against actual results (actual L1).
	if (targetIsActual !== prevIsActual) {
		return { available: false, reason: "different_basis", planYear, previousYear: prevFigure.fiscal_year };
	}

	if (targetFigure.expenses === null) {
		return { available: false, reason: "missing_target", planYear, previousYear: prevFigure.fiscal_year };
	}
	if (prevFigure.expenses === null) {
		return { available: false, reason: "missing_previous", planYear, previousYear: prevFigure.fiscal_year };
	}

	const previousExpenses = prevFigure.expenses;
	const planExpenses = targetFigure.expenses;
	const delta = planExpenses - previousExpenses;
	const percentChange = previousExpenses > 0 ? delta / previousExpenses : null;
	const percentDisplay = roundPercentDisplay(delta, previousExpenses);
	const direction = classifyChangeDirection(delta, percentChange);

	// Kind contributions to ordinary expenses.
	const allMovers: KindChangeItem[] = [];
	for (const kind of kinds) {
		if (requireRowBlock(kind, `kind row ${kind.row}`) !== "ordinary_expenses") continue;
		const expenseSign = -kind.sign;
		const previousAmount = expenseSign * (kindAmountAt(kind, prevIndex) ?? 0);
		const planAmount = expenseSign * (kindAmountAt(kind, targetIndex) ?? 0);
		const kindDelta = planAmount - previousAmount;
		if (kindDelta === 0) continue;
		allMovers.push({
			row: kind.row,
			printedLabel: kind.label,
			plainDe: kind.plain_de ?? null,
			slugEn: kind.slug_en ?? null,
			plainEn: kind.plain_en ?? null,
			previousAmount,
			planAmount,
			delta: kindDelta,
		});
	}

	allMovers.sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta) || b.delta - a.delta || a.row - b.row);

	const totalAbsMovement = allMovers.reduce((sum, item) => sum + Math.abs(item.delta), 0);
	const kindMovers: KindChangeItem[] = [];
	let coveredAbs = 0;
	for (const item of allMovers) {
		if (kindMovers.length >= MAX_KIND_MOVERS) break;
		kindMovers.push(item);
		coveredAbs += Math.abs(item.delta);
		if (KIND_MOVERS_COVERAGE_DEN * coveredAbs >= KIND_MOVERS_COVERAGE_NUM * totalAbsMovement) {
			break;
		}
	}

	const restMovers = allMovers.slice(kindMovers.length);
	const otherKinds: OtherKindsChange | null =
		restMovers.length > 0
			? {
					amount: restMovers.reduce((sum, item) => sum + item.delta, 0),
					count: restMovers.length,
				}
			: null;

	// Direct children: separate continuing movers (at most 3) from new and ended children.
	const continuing: ChildChangeItem[] = [];
	const newChildren: ChildChangeItem[] = [];
	const endedChildren: ChildChangeItem[] = [];

	for (const child of children) {
		const childPlanFig = child.figures.find(
			(fig) => fig.fiscal_year === targetFigure.fiscal_year && fig.role === targetFigure.role,
		);
		const childPrevFig = child.figures.find(
			(fig) => fig.fiscal_year === prevFigure.fiscal_year && fig.role === prevFigure.role,
		);
		const cPrevExp = childPrevFig?.expenses ?? null;
		const cPlanExp = childPlanFig?.expenses ?? null;
		const cPrevInc = childPrevFig?.income ?? null;
		const cPlanInc = childPlanFig?.income ?? null;
		const cPrevRes = childPrevFig?.result ?? null;
		const cPlanRes = childPlanFig?.result ?? null;
		const hasPrevExp = cPrevExp !== null && cPrevExp !== 0;
		const hasPlanExp = cPlanExp !== null && cPlanExp !== 0;
		const hasPrevAny = hasPrevExp || (cPrevInc !== null && cPrevInc !== 0) || (cPrevRes !== null && cPrevRes !== 0);
		const hasPlanAny = hasPlanExp || (cPlanInc !== null && cPlanInc !== 0) || (cPlanRes !== null && cPlanRes !== 0);

		if (!hasPrevAny && hasPlanExp) {
			newChildren.push({
				id: child.id,
				label: child.label,
				unitSlug: child.unit?.slug ?? null,
				previousAmount: cPrevExp,
				planAmount: cPlanExp,
				delta: cPlanExp,
			});
		} else if (hasPrevExp && !hasPlanAny) {
			endedChildren.push({
				id: child.id,
				label: child.label,
				unitSlug: child.unit?.slug ?? null,
				previousAmount: cPrevExp,
				planAmount: cPlanExp ?? 0,
				delta: -cPrevExp,
			});
		} else if (hasPrevExp || hasPlanExp) {
			const prevVal = cPrevExp ?? 0;
			const planVal = cPlanExp ?? 0;
			const cDelta = planVal - prevVal;
			if (cDelta !== 0) {
				continuing.push({
					id: child.id,
					label: child.label,
					unitSlug: child.unit?.slug ?? null,
					previousAmount: cPrevExp,
					planAmount: planVal,
					delta: cDelta,
				});
			}
		}
	}

	continuing.sort(
		(a, b) => Math.abs(b.delta) - Math.abs(a.delta) || b.delta - a.delta || a.label.localeCompare(b.label, "de-DE"),
	);
	newChildren.sort(
		(a, b) => Math.abs(b.planAmount) - Math.abs(a.planAmount) || a.label.localeCompare(b.label, "de-DE"),
	);
	endedChildren.sort(
		(a, b) =>
			Math.abs(b.previousAmount ?? 0) - Math.abs(a.previousAmount ?? 0) || a.label.localeCompare(b.label, "de-DE"),
	);

	return {
		available: true,
		planYear,
		previousYear: prevFigure.fiscal_year,
		previousExpenses,
		planExpenses,
		delta,
		percentChange,
		percentDisplay,
		direction,
		kindMovers,
		otherKinds,
		hasChildren: children.length > 0,
		childMovers: continuing.slice(0, MAX_CHILD_MOVERS),
		newChildren,
		endedChildren,
	};
}

export interface InternalCharges {
	/** Sum of rows with block === "internal" and sign === -1 (charged internally by other areas); null where the plan prints no such row. */
	chargedInternally: number | null;
	/** Sum of rows with block === "internal" and sign === 1 (charged to other areas); null where the plan prints no such row. */
	chargedToOthers: number | null;
}

/**
 * Extract internal charges (`block === "internal"`) for a node in the requested column
 * (defaults to the plan's own `plan` column).
 * Returns null when the node carries no `kinds`, has no matching column figure,
 * or has no internal rows with a printed amount in that column.
 */
export function extractInternalCharges(node: Node | null | undefined, col?: ColumnRef): InternalCharges | null {
	if (!node) return null;
	const kinds = node.kinds;
	if (!kinds || kinds.length === 0) return null;

	const targetIndex = col
		? node.figures.findIndex((fig) => fig.fiscal_year === col.fiscalYear && fig.role === col.role)
		: node.figures.findIndex((fig) => fig.role === "plan");
	if (targetIndex === -1) return null;

	const internalRows = kinds.filter(
		(k) => requireRowBlock(k, `kind row ${k.row}`) === "internal" && kindAmountAt(k, targetIndex) !== null,
	);
	if (internalRows.length === 0) return null;

	// A side the plan prints no row for is not reported, never nought.
	const chargedInternally = internalRows.some((k) => k.sign === -1)
		? sumKindsBySign(internalRows, "internal", -1, targetIndex)
		: null;
	const chargedToOthers = internalRows.some((k) => k.sign === 1)
		? sumKindsBySign(internalRows, "internal", 1, targetIndex)
		: null;

	return { chargedInternally, chargedToOthers };
}

/**
 * Compute the complete explanation data for a lens node and its direct children
 * for the requested column (defaults to the plan's own `plan` column).
 * Returns null when the node carries no kinds or has no figures in that column.
 */
export function explainNode(node: Node, children: readonly Node[] = [], col?: ColumnRef): NodeExplanation | null {
	const kinds = node.kinds;
	if (!kinds || kinds.length === 0) return null;

	const targetIndex = col
		? node.figures.findIndex((fig) => fig.fiscal_year === col.fiscalYear && fig.role === col.role)
		: node.figures.findIndex((fig) => fig.role === "plan");
	if (targetIndex === -1) return null;

	const targetFigure = node.figures[targetIndex];
	const hasAnyTargetFigure =
		targetFigure.income !== null ||
		targetFigure.expenses !== null ||
		targetFigure.result !== null ||
		kinds.some((k) => kindAmountAt(k, targetIndex) !== null);
	if (!hasAnyTargetFigure) return null;

	const composition = computeComposition(kinds, targetIndex, targetFigure.fiscal_year, targetFigure.expenses);
	const bridge = computeBridge(kinds, targetIndex, targetFigure);
	const coverage = computeCoverage(node, kinds, targetIndex, bridge);
	const change = computeChange(node, kinds, targetIndex, children);

	return {
		planYear: targetFigure.fiscal_year,
		composition,
		coverage,
		change,
		bridge,
	};
}
