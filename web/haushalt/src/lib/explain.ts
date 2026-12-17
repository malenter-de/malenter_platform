// Pure arithmetic explanation engine for a budget node and its direct children.
// Answers four questions from Node.kinds and Node.figures alone:
// 1. Composition: what the plan-year expenses are made of, by kind.
// 2. Coverage: how own income and general funds pay for the expenses.
// 3. Change: how plan-year expenses moved against previous_plan, by kind and by child.
// 4. Bridge: from ordinary income and expenses via financial result and internal charges to the result.
//
// No text, no formatting, no catalogue, no filesystem or network access:
// numbers, signs, and structural keys only.

import type { KindFigures, Node, ResultFigures } from "./api/index.ts";

export const FEEDS_ORDINARY_INCOME = 10;
export const FEEDS_ORDINARY_EXPENSES = 18;
export const FEEDS_FINANCIAL = 22;
export const FEEDS_INTERNAL = 26;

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

export interface CompositionItem {
	row: number;
	printedLabel: string;
	amount: number;
	/** Signed fraction of totalExpenses (sums to 1 when totalExpenses !== 0); null when totalExpenses === 0. */
	share: number | null;
}

export interface Composition {
	planYear: number;
	totalExpenses: number;
	items: CompositionItem[];
	omittedZeroCount: number;
}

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
	amount: number;
	shareOfIncome: number | null;
	shareOfExpenses: number | null;
}

export interface Coverage {
	isRoot: boolean;
	status: CoverageStatus;
	planYear: number;
	income: number;
	expenses: number;
	result: number;
	/** Positive amount remaining to be covered from general municipal funds (-result when non-root and result < 0). */
	generalFundsNeeded: number;
	/** Positive surplus amount (result when result > 0, else 0). */
	surplusAmount: number;
	/** Positive deficit amount (-result when result < 0, else 0). */
	deficitAmount: number;
	/** Ordinary income divided by ordinary expenses when expenses > 0; null otherwise. */
	coverageShare: number | null;
	incomeItems: CoverageItem[];
}

export type ChangeDirection = "up" | "down" | "flat";

export interface KindChangeItem {
	row: number;
	printedLabel: string;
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

export interface UnavailableChange {
	available: false;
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

function sumKindsRaw(kinds: readonly KindFigures[], feeds: number, index: number): number {
	let total = 0;
	for (const kind of kinds) {
		if (kind.feeds !== feeds) continue;
		const amt = kindAmountAt(kind, index);
		if (amt !== null) {
			total += amt;
		}
	}
	return total;
}

function sumKindsSigned(kinds: readonly KindFigures[], feeds: number, index: number): number {
	let total = 0;
	for (const kind of kinds) {
		if (kind.feeds !== feeds) continue;
		const amt = kindAmountAt(kind, index);
		if (amt !== null) {
			total += kind.sign * amt;
		}
	}
	return total;
}

function sumKindsBySign(kinds: readonly KindFigures[], feeds: number, sign: 1 | -1, index: number): number {
	let total = 0;
	for (const kind of kinds) {
		if (kind.feeds !== feeds || kind.sign !== sign) continue;
		const amt = kindAmountAt(kind, index);
		if (amt !== null) {
			total += amt;
		}
	}
	return total;
}

/** Build Part 1: plan-year ordinary expense composition by kind, largest first, omitting zeros. */
export function computeComposition(kinds: readonly KindFigures[], planIndex: number, planYear: number): Composition {
	const nonZero: CompositionItem[] = [];
	let omittedZeroCount = 0;

	for (const kind of kinds) {
		if (kind.feeds !== FEEDS_ORDINARY_EXPENSES) continue;
		const amount = kindAmountAt(kind, planIndex) ?? 0;
		if (amount === 0) {
			omittedZeroCount += 1;
			continue;
		}
		nonZero.push({
			row: kind.row,
			printedLabel: kind.label,
			amount,
			share: null,
		});
	}

	const totalExpenses = nonZero.reduce((sum, item) => sum + item.amount, 0);
	nonZero.sort((a, b) => b.amount - a.amount || a.row - b.row);

	const items = nonZero.map((item) => ({
		...item,
		share: totalExpenses !== 0 ? item.amount / totalExpenses : null,
	}));

	return {
		planYear,
		totalExpenses,
		items,
		omittedZeroCount,
	};
}

/** Build Part 4: bridge from ordinary income and expenses to the result. */
export function computeBridge(
	kinds: readonly KindFigures[],
	planIndex: number,
	planFigure: ResultFigures,
): ResultBridge {
	const ordinaryIncome = sumKindsRaw(kinds, FEEDS_ORDINARY_INCOME, planIndex);
	const ordinaryExpenses = sumKindsRaw(kinds, FEEDS_ORDINARY_EXPENSES, planIndex);
	const ordinaryExpensesSigned = sumKindsSigned(kinds, FEEDS_ORDINARY_EXPENSES, planIndex);
	const ordinaryIncomeSigned = sumKindsSigned(kinds, FEEDS_ORDINARY_INCOME, planIndex);
	const ordinaryBalance = ordinaryIncomeSigned + ordinaryExpensesSigned;

	const interestReceived = sumKindsBySign(kinds, FEEDS_FINANCIAL, 1, planIndex);
	const interestPaid = sumKindsBySign(kinds, FEEDS_FINANCIAL, -1, planIndex);
	const financialResult = sumKindsSigned(kinds, FEEDS_FINANCIAL, planIndex);

	const internalReceived = sumKindsBySign(kinds, FEEDS_INTERNAL, 1, planIndex);
	const internalCharged = sumKindsBySign(kinds, FEEDS_INTERNAL, -1, planIndex);
	const internalResult = sumKindsSigned(kinds, FEEDS_INTERNAL, planIndex);

	const computedResult = ordinaryBalance + financialResult + internalResult;
	const result = planFigure.result ?? computedResult;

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
		rows,
	};
}

/** Build Part 2: how own income and general municipal funds cover the plan-year expenses. */
export function computeCoverage(
	node: Node,
	kinds: readonly KindFigures[],
	planIndex: number,
	bridge: ResultBridge,
): Coverage {
	const isRoot = node.kind === "root";
	const income = bridge.ordinaryIncome;
	const expenses = bridge.ordinaryExpenses;
	const result = bridge.result;

	const rawIncomeItems: CoverageItem[] = [];
	for (const kind of kinds) {
		if (kind.feeds !== FEEDS_ORDINARY_INCOME) continue;
		const amount = kindAmountAt(kind, planIndex) ?? 0;
		if (amount === 0) continue;
		rawIncomeItems.push({
			row: kind.row,
			printedLabel: kind.label,
			amount,
			shareOfIncome: income !== 0 ? amount / income : null,
			shareOfExpenses: expenses > 0 ? amount / expenses : null,
		});
	}
	rawIncomeItems.sort((a, b) => b.amount - a.amount || a.row - b.row);

	let status: CoverageStatus;
	if (isRoot) {
		status = result > 0 ? "root_surplus" : result < 0 ? "root_deficit" : "root_balanced";
	} else if (expenses === 0 && income === 0 && result === 0) {
		status = "empty";
	} else if (result > 0 || (income > expenses && result >= 0)) {
		status = "surplus";
	} else if (result === 0) {
		status = "balanced";
	} else {
		status = "deficit";
	}

	return {
		isRoot,
		status,
		planYear: bridge.planYear,
		income,
		expenses,
		result,
		generalFundsNeeded: !isRoot && result < 0 ? -result : 0,
		surplusAmount: Math.max(result, 0),
		deficitAmount: result < 0 ? -result : 0,
		coverageShare: expenses > 0 ? income / expenses : null,
		incomeItems: rawIncomeItems,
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

/** Build Part 3: change of ordinary expenses against previous_plan, by kind and by direct child. */
export function computeChange(
	node: Node,
	kinds: readonly KindFigures[],
	planIndex: number,
	children: readonly Node[],
): ExpenseChange {
	const planFigure = node.figures[planIndex];
	const planYear = planFigure.fiscal_year;
	const prevIndex = node.figures.findIndex((fig) => fig.role === "previous_plan");

	if (prevIndex === -1) {
		return { available: false, planYear, previousYear: null };
	}

	const prevFigure = node.figures[prevIndex];
	if (prevFigure.expenses === null || planFigure.expenses === null) {
		return { available: false, planYear, previousYear: prevFigure.fiscal_year };
	}

	const previousExpenses = prevFigure.expenses;
	const planExpenses = planFigure.expenses;
	const delta = planExpenses - previousExpenses;
	const percentChange = previousExpenses > 0 ? delta / previousExpenses : null;
	const direction = classifyChangeDirection(delta, percentChange);

	// Kind contributions to ordinary expenses (feeds === 18).
	const allMovers: KindChangeItem[] = [];
	for (const kind of kinds) {
		if (kind.feeds !== FEEDS_ORDINARY_EXPENSES) continue;
		const previousAmount = kindAmountAt(kind, prevIndex) ?? 0;
		const planAmount = kindAmountAt(kind, planIndex) ?? 0;
		const kindDelta = planAmount - previousAmount;
		if (kindDelta === 0) continue;
		allMovers.push({
			row: kind.row,
			printedLabel: kind.label,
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
		const childPlanFig = child.figures.find((fig) => fig.role === "plan");
		const childPrevFig = child.figures.find((fig) => fig.role === "previous_plan");
		const cPrev = childPrevFig?.expenses ?? null;
		const cPlan = childPlanFig?.expenses ?? null;
		const hasPrev = cPrev !== null && cPrev !== 0;
		const hasPlan = cPlan !== null && cPlan !== 0;

		if (!hasPrev && hasPlan) {
			newChildren.push({
				id: child.id,
				label: child.label,
				unitSlug: child.unit?.slug ?? null,
				previousAmount: cPrev,
				planAmount: cPlan,
				delta: cPlan,
			});
		} else if (hasPrev && !hasPlan) {
			endedChildren.push({
				id: child.id,
				label: child.label,
				unitSlug: child.unit?.slug ?? null,
				previousAmount: cPrev,
				planAmount: cPlan ?? 0,
				delta: -cPrev,
			});
		} else if (hasPrev && hasPlan) {
			const cDelta = cPlan - cPrev;
			if (cDelta !== 0) {
				continuing.push({
					id: child.id,
					label: child.label,
					unitSlug: child.unit?.slug ?? null,
					previousAmount: cPrev,
					planAmount: cPlan,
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
		direction,
		kindMovers,
		otherKinds,
		hasChildren: children.length > 0,
		childMovers: continuing.slice(0, MAX_CHILD_MOVERS),
		newChildren,
		endedChildren,
	};
}

/**
 * Compute the complete four-part explanation data for a lens node and its direct children.
 * Returns null when the node carries no kinds or has no plan-year figures.
 */
export function explainNode(node: Node, children: readonly Node[] = []): NodeExplanation | null {
	const kinds = node.kinds;
	if (!kinds || kinds.length === 0) return null;

	const planIndex = node.figures.findIndex((fig) => fig.role === "plan");
	if (planIndex === -1) return null;

	const planFigure = node.figures[planIndex];
	const hasAnyPlanFigure =
		planFigure.income !== null ||
		planFigure.expenses !== null ||
		planFigure.result !== null ||
		kinds.some((k) => kindAmountAt(k, planIndex) !== null);
	if (!hasAnyPlanFigure) return null;

	const composition = computeComposition(kinds, planIndex, planFigure.fiscal_year);
	const bridge = computeBridge(kinds, planIndex, planFigure);
	const coverage = computeCoverage(node, kinds, planIndex, bridge);
	const change = computeChange(node, kinds, planIndex, children);

	return {
		planYear: planFigure.fiscal_year,
		composition,
		coverage,
		change,
		bridge,
	};
}
