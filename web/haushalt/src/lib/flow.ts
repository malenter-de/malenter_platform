// Pure domain arithmetic and view-model preparation for the year-root money
// flow picture ("Where does the money come from, and where does it go?"):
// - Left: root ordinary income kinds (block === "ordinary_income", sign === 1) sorted by
//   amount descending with "sonstige Erträge" last, omitting zero rows from
//   the picture (naming them in the table), plus a shortfall band ("Nicht
//   gedeckt vor Zinsen" / "Not covered before interest") when expenses > income.
// - Middle: ordinary expenses as one node.
// - Right: root children under the task lens ordered by expenses descending,
//   each linking to its page of the same year and basis, plus a surplus band
//   ("Überschuss" / "Surplus") when income > expenses.
// Strict euro reconciliation: if either side's single items do not add up to
// the root's figures to the euro, the picture is withheld and the catalogue's
// explanation is returned instead.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { type PreparedAccountsKinds, prepareAccountsKindsModel, preparePlanKindsModel } from "./accounts-kinds.ts";
import type { AccountsSummary, AnnualAccounts, Document, Node, RowBlock } from "./api/index.ts";
import {
	type ColumnRef,
	getChildTargetHref,
	getColumnFigure,
	getColumnFigureIndex,
	type LensIndex,
	sortChildrenByExpenses,
	type YearContext,
} from "./budget.ts";
import { type ChartSlot, nodeColour } from "./colours.ts";
import { formatEuroExact, formatEuroShort, formatShare } from "./format.ts";
import type { AreaEnglishNames } from "./instance-config.ts";
import { KIND_SLUG_OTHER_INCOME, requireRowBlock } from "./row-blocks.ts";
import { fill, tokenize } from "./text.ts";
import { displayNodeLabel, formatHeldBackDetail } from "./view-helpers.ts";

export type FlowUnavailableReason = "no_figures" | "no_kinds" | "non_positive" | "mismatch";

export interface FlowIncomeKindItem {
	row: number;
	label: string;
	amount: number;
	block?: RowBlock | null;
	plain_de?: string | null;
	plain_en?: string | null;
	slug_de?: string | null;
	slug_en?: string | null;
}

export interface FlowUnreportedKindItem {
	row: number;
	label: string;
	block?: RowBlock | null;
	plain_de?: string | null;
	plain_en?: string | null;
	slug_de?: string | null;
	slug_en?: string | null;
}

export interface FlowAreaItem {
	id: string;
	node: Node;
	amount: number;
	ownIncome: number | null;
	generalFunds: number | null;
}

export interface FlowUnreportedAreaItem {
	id: string;
	node: Node;
}

export interface FlowExtractedData {
	fiscalYear: number;
	rootIncome: number;
	rootExpenses: number;
	rootResult: number | null;
	sideTotal: number;
	shortfall: number;
	surplus: number;
	leftItems: FlowIncomeKindItem[];
	zeroIncomeItems: FlowIncomeKindItem[];
	unreportedIncomeItems: FlowUnreportedKindItem[];
	rightAreaItems: FlowAreaItem[];
	zeroAreaItems: FlowAreaItem[];
	unreportedAreaItems: FlowUnreportedAreaItem[];
}

export type FlowExtractionResult = { ok: true; data: FlowExtractedData } | { ok: false; reason: FlowUnavailableReason };

/** Whether an income kind row is the catch-all other-ordinary-income kind declared by the API. */
export function isOtherIncomeKind(item: { block?: RowBlock | null; slug_en?: string | null }): boolean {
	return item.block === "ordinary_income" && item.slug_en === KIND_SLUG_OTHER_INCOME;
}

/** Sort positive income kinds by amount descending, always placing the catch-all other-income kind last. */
export function sortIncomeKinds<T extends FlowIncomeKindItem>(items: readonly T[]): T[] {
	return [...items].sort((a, b) => {
		const aOther = isOtherIncomeKind(a) ? 1 : 0;
		const bOther = isOtherIncomeKind(b) ? 1 : 0;
		if (aOther !== bOther) return aOther - bOther;
		return b.amount - a.amount || a.row - b.row;
	});
}

/**
 * Extract and strictly reconcile the ordinary income-by-kind and
 * expenses-by-task-area streams for one column of a task-lens root node.
 */
export function extractFlowData(index: LensIndex, col: ColumnRef): FlowExtractionResult {
	const root = index.root;
	const colIdx = getColumnFigureIndex(root.figures, col);
	if (colIdx === -1) {
		return { ok: false, reason: "no_figures" };
	}
	const rootFig = root.figures[colIdx];
	if (!rootFig || rootFig.income === null || rootFig.expenses === null) {
		return { ok: false, reason: "no_figures" };
	}
	const rootIncome = rootFig.income;
	const rootExpenses = rootFig.expenses;
	const sideTotal = Math.max(rootIncome, rootExpenses);
	if (rootIncome < 0 || rootExpenses < 0 || sideTotal <= 0) {
		return { ok: false, reason: "non_positive" };
	}

	const kinds = root.kinds;
	if (!kinds || kinds.length === 0) {
		return { ok: false, reason: "no_kinds" };
	}

	const incomeKinds = kinds
		.filter((k) => requireRowBlock(k, `root kind row ${k.row}`) === "ordinary_income" && k.sign === 1)
		.sort((a, b) => a.row - b.row);
	if (incomeKinds.length === 0) {
		return { ok: false, reason: "no_kinds" };
	}

	const leftItems: FlowIncomeKindItem[] = [];
	const zeroIncomeItems: FlowIncomeKindItem[] = [];
	const unreportedIncomeItems: FlowUnreportedKindItem[] = [];
	let incomeKindsSum = 0;

	for (const kind of incomeKinds) {
		const meta = {
			row: kind.row,
			label: kind.label,
			block: kind.block,
			plain_de: kind.plain_de,
			plain_en: kind.plain_en,
			slug_de: kind.slug_de,
			slug_en: kind.slug_en,
		};
		const amt = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
		if (amt === null) {
			unreportedIncomeItems.push(meta);
			continue;
		}
		if (amt < 0) {
			return { ok: false, reason: "mismatch" };
		}
		if (amt === 0) {
			zeroIncomeItems.push({ ...meta, amount: 0 });
			continue;
		}
		incomeKindsSum += amt;
		leftItems.push({ ...meta, amount: amt });
	}

	if (unreportedIncomeItems.length === incomeKinds.length) {
		return { ok: false, reason: "no_kinds" };
	}

	if (incomeKindsSum !== rootIncome) {
		return { ok: false, reason: "mismatch" };
	}

	const sortedLeftItems = sortIncomeKinds(leftItems);

	const children = sortChildrenByExpenses(index.childrenByParent.get(root.id) ?? [], col);
	const rightAreaItems: FlowAreaItem[] = [];
	const zeroAreaItems: FlowAreaItem[] = [];
	const unreportedAreaItems: FlowUnreportedAreaItem[] = [];
	let areasExpensesSum = 0;

	for (const child of children) {
		const childFig = getColumnFigure(child.figures, col);
		const exp = childFig?.expenses ?? null;
		if (exp === null) {
			unreportedAreaItems.push({ id: child.id, node: child });
			continue;
		}
		if (exp < 0) {
			return { ok: false, reason: "mismatch" };
		}
		const ownIncome = childFig?.income ?? null;
		const generalFunds = ownIncome !== null ? Math.max(0, exp - ownIncome) : null;
		const entry: FlowAreaItem = {
			id: child.id,
			node: child,
			amount: exp,
			ownIncome,
			generalFunds,
		};
		if (exp === 0) {
			zeroAreaItems.push(entry);
			continue;
		}
		areasExpensesSum += exp;
		rightAreaItems.push(entry);
	}

	if (areasExpensesSum !== rootExpenses) {
		return { ok: false, reason: "mismatch" };
	}

	const shortfall = rootExpenses > rootIncome ? rootExpenses - rootIncome : 0;
	const surplus = rootIncome > rootExpenses ? rootIncome - rootExpenses : 0;

	return {
		ok: true,
		data: {
			fiscalYear: col.fiscalYear,
			rootIncome,
			rootExpenses,
			rootResult: rootFig.result,
			sideTotal,
			shortfall,
			surplus,
			leftItems: sortedLeftItems,
			zeroIncomeItems,
			unreportedIncomeItems,
			rightAreaItems,
			zeroAreaItems,
			unreportedAreaItems,
		},
	};
}

export type FlowBandKind = "income" | "shortfall" | "expense" | "surplus";

export interface FlowBandView {
	id: string;
	key: string;
	kind: FlowBandKind;
	label: string;
	labelLang?: string;
	amount: number;
	amountShort: string;
	amountExact: string;
	share: number;
	shareLabel: string;
	title: string;
	detailText: string;
	fundingNote?: string;
	href?: string;
	colorSlot?: ChartSlot;
}

export interface FlowZeroRowView {
	label: string;
	labelLang?: string;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
}

export interface FlowUnreportedRowView {
	label: string;
	labelLang?: string;
	missingLabel: string;
	shareLabel: string;
}

export interface FlowMiddleView {
	id: "middle";
	label: string;
	amount: number;
	amountShort: string;
	amountExact: string;
	title: string;
	detailText: string;
}

export interface FlowFootnoteModel {
	beforeResult: string;
	resultShort: string | null;
	resultExact: string | null;
	afterResult: string;
	bridgeHref: string | null;
	bridgeLinkLabel: string;
}

export type PreparedFlowSection =
	| {
			available: false;
			sectionId: string;
			heading: string;
			heldBackShortAlt: string;
			heldBackDetail: string | null;
			unavailableSentence: string;
			tableSummary: string;
			statementTable: PreparedAccountsKinds | null;
	  }
	| {
			available: true;
			sectionId: string;
			heading: string;
			idPrefix: string;
			svgTitle: string;
			svgDesc: string;
			sideFromLabel: string;
			sideToLabel: string;
			legendIncome: string;
			legendExpenses: string;
			expensesAreTasks: boolean;
			legendShortfall: string | null;
			legendSurplus: string | null;
			heldBackShortAlt: string;
			heldBackDetail: string | null;
			accountsNote?: string | null;
			roundingNote?: string | null;
			sideTotal: number;
			sideTotalShort: string;
			sideTotalExact: string;
			totalShareLabel: string;
			middle: FlowMiddleView;
			leftBands: FlowBandView[];
			rightBands: FlowBandView[];
			zeroIncomeRows: FlowZeroRowView[];
			unreportedIncomeRows: FlowUnreportedRowView[];
			zeroAreaRows: FlowZeroRowView[];
			unreportedAreaRows: FlowUnreportedRowView[];
			zeroRowNote: string;
			tableFromCaption: string;
			tableToCaption: string;
			tableColItem: string;
			tableColArea: string;
			tableColAmount: string;
			tableColShare: string;
			tableTotalLabel: string;
			tableSummary: string;
			statementTable: PreparedAccountsKinds | null;
			footnote: FlowFootnoteModel;
	  };

function formatAreaFunding(
	expenses: number,
	ownIncome: number | null,
	generalFunds: number | null,
	locale: Locale,
): string {
	const fl = copy[locale].flow;
	if (ownIncome === null || generalFunds === null) {
		return fl.fundingUnreported;
	}
	const ownIncomeShort = formatEuroShort(ownIncome, locale);
	const generalFundsShort = formatEuroShort(generalFunds, locale);
	if (ownIncome <= 0) {
		return fill(fl.fundingNone, { ownIncomeShort, generalFundsShort });
	}
	if (ownIncome >= expenses) {
		return fill(fl.fundingCovered, { ownIncomeShort, generalFundsShort });
	}
	return fill(fl.fundingPartial, { ownIncomeShort, generalFundsShort });
}

function formatAreaDetail(
	label: string,
	expenses: number,
	ownIncome: number | null,
	generalFunds: number | null,
	shareLabel: string,
	locale: Locale,
): string {
	const fl = copy[locale].flow;
	const expensesShort = formatEuroShort(expenses, locale);
	if (ownIncome === null || generalFunds === null) {
		return fill(fl.detailAreaUnreportedIncome, { label, expensesShort, share: shareLabel });
	}
	const ownIncomeShort = formatEuroShort(ownIncome, locale);
	const generalFundsShort = formatEuroShort(generalFunds, locale);
	if (ownIncome === 0) {
		return fill(fl.detailAreaNone, {
			label,
			expensesShort,
			share: shareLabel,
			ownIncomeShort,
			generalFundsShort,
		});
	}
	if (ownIncome >= expenses) {
		return fill(fl.detailAreaCovered, {
			label,
			expensesShort,
			share: shareLabel,
			ownIncomeShort,
			generalFundsShort,
		});
	}
	return fill(fl.detailAreaPartial, {
		label,
		expensesShort,
		share: shareLabel,
		ownIncomeShort,
		generalFundsShort,
	});
}

function buildFootnote(
	result: number | null,
	locale: Locale,
	forAccounts = false,
	bridgeHref: string | null = `#${copy[locale].explain.bridge.sectionId}`,
): FlowFootnoteModel {
	const fl = copy[locale].flow;
	const withoutTpl = forAccounts ? fl.footnoteAccountsWithoutResult : fl.footnoteWithoutResult;
	if (result === null) {
		return {
			beforeResult: withoutTpl,
			resultShort: null,
			resultExact: null,
			afterResult: "",
			bridgeHref,
			bridgeLinkLabel: fl.bridgeLinkLabel,
		};
	}
	const withTpl =
		result > 0
			? forAccounts
				? fl.footnoteAccountsSurplus
				: fl.footnoteSurplus
			: result < 0
				? forAccounts
					? fl.footnoteAccountsDeficit
					: fl.footnoteDeficit
				: forAccounts
					? fl.footnoteAccountsBalanced
					: fl.footnoteBalanced;
	const tokens = tokenize(withTpl);
	let beforeResult = "";
	let afterResult = "";
	let seenResult = false;
	for (const part of tokens) {
		if (part.kind === "slot" && part.key === "result") {
			seenResult = true;
		} else if (part.kind === "text") {
			if (seenResult) {
				afterResult += part.value;
			} else {
				beforeResult += part.value;
			}
		}
	}
	const absAmount = Math.abs(result);
	return {
		beforeResult,
		resultShort: formatEuroShort(absAmount, locale),
		resultExact: formatEuroExact(absAmount, locale),
		afterResult,
		bridgeHref,
		bridgeLinkLabel: fl.bridgeLinkLabel,
	};
}

/**
 * Prepare all pre-formatted props for the year-root BudgetFlow component.
 * Imports catalogues and formatters here so BudgetFlow.svelte remains pure.
 */
export function prepareFlowModel(
	index: LensIndex,
	ctx: YearContext,
	sourcePlanYear: number,
	heldBackCount: number,
	locale: Locale,
	incomeBandHrefs?: ReadonlyMap<number, string>,
	sourceDoc?: Document | null,
	areasEn?: AreaEnglishNames | null,
): PreparedFlowSection {
	const t = copy[locale];
	const fl = t.flow;
	const ov = t.overview;
	const dataLang = locale === "de" ? undefined : "de";
	const heldBackDetail =
		heldBackCount > 0 ? formatHeldBackDetail(sourcePlanYear, heldBackCount, locale, sourceDoc) : null;

	const statementTable = preparePlanKindsModel(index.root, ctx.column, ctx.fiscalYear, locale);
	const extracted = extractFlowData(index, ctx.column);
	if (!extracted.ok) {
		const unavailableSentence =
			extracted.reason === "no_kinds"
				? fl.unavailableNoKinds
				: extracted.reason === "mismatch"
					? fl.unavailableMismatch
					: fl.unavailableNoFigures;
		return {
			available: false,
			sectionId: fl.sectionId,
			heading: fl.heading,
			heldBackShortAlt: ov.heldBackShortAlt,
			heldBackDetail,
			unavailableSentence,
			tableSummary: fl.tableSummary,
			statementTable,
		};
	}

	const d = extracted.data;
	const year = d.fiscalYear;
	const sideTotal = d.sideTotal;
	const zeroShort = formatEuroShort(0, locale);
	const zeroExact = formatEuroExact(0, locale);
	const zeroShare = formatShare(0, locale);
	const fullShare = formatShare(1, locale);

	let keySeq = 1;
	const nextKey = () => String(keySeq++);

	const leftBands: FlowBandView[] = d.leftItems.map((item) => {
		const amountShort = formatEuroShort(item.amount, locale);
		const amountExact = formatEuroExact(item.amount, locale);
		const share = item.amount / sideTotal;
		const shareLabel = formatShare(share, locale);
		return {
			id: `inc-${item.row}`,
			key: nextKey(),
			kind: "income",
			label: item.label,
			labelLang: dataLang,
			amount: item.amount,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${item.label}: ${amountExact} (${shareLabel})`,
			detailText: fill(fl.detailIncome, {
				label: item.label,
				amountShort,
				amountExact,
				share: shareLabel,
			}),
			href: incomeBandHrefs?.get(item.row),
		};
	});

	if (d.shortfall > 0) {
		const amountShort = formatEuroShort(d.shortfall, locale);
		const amountExact = formatEuroExact(d.shortfall, locale);
		const share = d.shortfall / sideTotal;
		const shareLabel = formatShare(share, locale);
		leftBands.push({
			id: "shortfall",
			key: nextKey(),
			kind: "shortfall",
			label: fl.shortfallLabel,
			amount: d.shortfall,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${fl.shortfallLabel}: ${amountExact} (${shareLabel})`,
			detailText: fill(fl.detailShortfall, {
				label: fl.shortfallLabel,
				amountShort,
				amountExact,
				share: shareLabel,
			}),
		});
	}

	const rightBands: FlowBandView[] = d.rightAreaItems.map((item) => {
		const disp = displayNodeLabel(item.node, locale, index, areasEn);
		const amountShort = formatEuroShort(item.amount, locale);
		const amountExact = formatEuroExact(item.amount, locale);
		const share = item.amount / sideTotal;
		const shareLabel = formatShare(share, locale);
		const fundingNote = formatAreaFunding(item.amount, item.ownIncome, item.generalFunds, locale);
		return {
			id: item.id,
			key: nextKey(),
			kind: "expense",
			label: disp.label,
			labelLang: disp.labelLang,
			amount: item.amount,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${disp.label}: ${amountExact} (${shareLabel}) – ${fundingNote}`,
			detailText: formatAreaDetail(disp.label, item.amount, item.ownIncome, item.generalFunds, shareLabel, locale),
			fundingNote,
			href: getChildTargetHref(item.node, index, locale, year, "task", ctx.subpageView ?? ctx.view),
			colorSlot: nodeColour(index, item.node.id).slot,
		};
	});

	if (d.surplus > 0) {
		const amountShort = formatEuroShort(d.surplus, locale);
		const amountExact = formatEuroExact(d.surplus, locale);
		const share = d.surplus / sideTotal;
		const shareLabel = formatShare(share, locale);
		rightBands.push({
			id: "surplus",
			key: nextKey(),
			kind: "surplus",
			label: fl.surplusLabel,
			amount: d.surplus,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${fl.surplusLabel}: ${amountExact} (${shareLabel})`,
			detailText: fill(fl.detailSurplus, {
				label: fl.surplusLabel,
				amountShort,
				amountExact,
				share: shareLabel,
			}),
		});
	}

	const middleLabel = fill(fl.middleLabel, { year });
	const middleShort = formatEuroShort(d.rootExpenses, locale);
	const middleExact = formatEuroExact(d.rootExpenses, locale);
	const middleShare = formatShare(d.rootExpenses / sideTotal, locale);

	const middle: FlowMiddleView = {
		id: "middle",
		label: middleLabel,
		amount: d.rootExpenses,
		amountShort: middleShort,
		amountExact: middleExact,
		title: `${middleLabel}: ${middleExact} (${middleShare})`,
		detailText: fill(fl.detailMiddle, {
			label: middleLabel,
			amountShort: middleShort,
			amountExact: middleExact,
		}),
	};

	const zeroIncomeRows: FlowZeroRowView[] = d.zeroIncomeItems.map((item) => ({
		label: item.label,
		labelLang: dataLang,
		amountShort: zeroShort,
		amountExact: zeroExact,
		shareLabel: zeroShare,
	}));

	const zeroAreaRows: FlowZeroRowView[] = d.zeroAreaItems.map((item) => {
		const disp = displayNodeLabel(item.node, locale, index, areasEn);
		return {
			label: disp.label,
			labelLang: disp.labelLang,
			amountShort: zeroShort,
			amountExact: zeroExact,
			shareLabel: zeroShare,
		};
	});

	const unreportedIncomeRows: FlowUnreportedRowView[] = d.unreportedIncomeItems.map((item) => ({
		label: item.label,
		labelLang: dataLang,
		missingLabel: t.lensView.notReported,
		shareLabel: "–",
	}));

	const unreportedAreaRows: FlowUnreportedRowView[] = d.unreportedAreaItems.map((item) => {
		const disp = displayNodeLabel(item.node, locale, index, areasEn);
		return {
			label: disp.label,
			labelLang: disp.labelLang,
			missingLabel: t.lensView.notReported,
			shareLabel: "–",
		};
	});

	return {
		available: true,
		sectionId: fl.sectionId,
		heading: fl.heading,
		idPrefix: `flow-${locale}-${year}-${ctx.view}`,
		svgTitle: fill(fl.svgTitle, { year }),
		svgDesc: fill(fl.svgDesc, {
			year,
			income: formatEuroShort(d.rootIncome, locale),
			expenses: middleShort,
		}),
		sideFromLabel: fl.sideFrom,
		sideToLabel: fl.sideTo,
		legendIncome: fl.legendIncome,
		legendExpenses: fl.legendExpensesTasks,
		expensesAreTasks: true,
		legendShortfall: d.shortfall > 0 ? fl.legendShortfall : null,
		legendSurplus: d.surplus > 0 ? fl.legendSurplus : null,
		heldBackShortAlt: ov.heldBackShortAlt,
		heldBackDetail,
		sideTotal,
		sideTotalShort: formatEuroShort(sideTotal, locale),
		sideTotalExact: formatEuroExact(sideTotal, locale),
		totalShareLabel: fullShare,
		middle,
		leftBands,
		rightBands,
		zeroIncomeRows,
		unreportedIncomeRows,
		zeroAreaRows,
		unreportedAreaRows,
		zeroRowNote: fl.zeroRowNote,
		tableFromCaption: fill(fl.tableFromCaption, { year }),
		tableToCaption: fill(fl.tableToCaption, { year }),
		tableColItem: fl.tableColItem,
		tableColArea: fl.tableColArea,
		tableColAmount: fl.tableColAmount,
		tableColShare: fl.tableColShare,
		tableTotalLabel: fl.tableTotalLabel,
		tableSummary: fl.tableSummary,
		statementTable,
		footnote: buildFootnote(d.rootResult, locale),
	};
}

export interface AccountsFlowExtractedData {
	fiscalYear: number;
	incomeSum: number;
	expensesSum: number;
	printedIncome: number;
	printedExpenses: number;
	rootResult: number | null;
	sideTotal: number;
	shortfall: number;
	surplus: number;
	leftItems: FlowIncomeKindItem[];
	zeroIncomeItems: FlowIncomeKindItem[];
	unreportedIncomeItems: FlowUnreportedKindItem[];
	rightExpenseItems: FlowIncomeKindItem[];
	zeroExpenseItems: FlowIncomeKindItem[];
	unreportedExpenseItems: FlowUnreportedKindItem[];
}

export type AccountsFlowExtractionResult =
	| { ok: true; data: AccountsFlowExtractedData }
	| { ok: false; reason: FlowUnavailableReason };

/**
 * Extract and reconcile ordinary income-by-kind (block "ordinary_income", sign 1)
 * and ordinary expenses-by-kind (block "ordinary_expenses", sign -1) from an
 * annual accounts document.
 * Rounded whole-euro cells may drift from exact-cent printed totals by at most
 * floor((nonNullCount + 1) / 2); larger discrepancies withhold the diagram.
 */
export function extractAccountsFlowData(
	accounts: AnnualAccounts,
	summary: AccountsSummary,
): AccountsFlowExtractionResult {
	const colIdx = accounts.columns.findIndex((c) => c.fiscal_year === accounts.fiscal_year && c.role === "actual");
	if (colIdx === -1) {
		return { ok: false, reason: "no_figures" };
	}
	const printedIncome = summary.totals.income;
	const printedExpenses = summary.totals.expenses;
	if (printedIncome === null || printedExpenses === null) {
		return { ok: false, reason: "no_figures" };
	}
	if (printedIncome < 0 || printedExpenses < 0 || Math.max(printedIncome, printedExpenses) <= 0) {
		return { ok: false, reason: "non_positive" };
	}
	if (accounts.result.length === 0) {
		return { ok: false, reason: "no_kinds" };
	}

	const incomeKinds = accounts.result
		.filter(
			(k) => requireRowBlock(k, `accounts ${accounts.fiscal_year} row ${k.row}`) === "ordinary_income" && k.sign === 1,
		)
		.sort((a, b) => a.row - b.row);
	const expenseKinds = accounts.result
		.filter(
			(k) =>
				requireRowBlock(k, `accounts ${accounts.fiscal_year} row ${k.row}`) === "ordinary_expenses" && k.sign === -1,
		)
		.sort((a, b) => a.row - b.row);
	if (incomeKinds.length === 0 || expenseKinds.length === 0) {
		return { ok: false, reason: "no_kinds" };
	}

	const leftItems: FlowIncomeKindItem[] = [];
	const zeroIncomeItems: FlowIncomeKindItem[] = [];
	const unreportedIncomeItems: FlowUnreportedKindItem[] = [];
	let incomeSum = 0;
	let incomeNonNullCount = 0;
	for (const kind of incomeKinds) {
		const meta = {
			row: kind.row,
			label: kind.label,
			block: kind.block,
			plain_de: kind.plain_de,
			plain_en: kind.plain_en,
			slug_de: kind.slug_de,
			slug_en: kind.slug_en,
		};
		const amt = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
		if (amt === null) {
			unreportedIncomeItems.push(meta);
			continue;
		}
		incomeNonNullCount += 1;
		if (amt < 0) return { ok: false, reason: "mismatch" };
		if (amt === 0) {
			zeroIncomeItems.push({ ...meta, amount: 0 });
			continue;
		}
		incomeSum += amt;
		leftItems.push({ ...meta, amount: amt });
	}
	if (unreportedIncomeItems.length === incomeKinds.length) {
		return { ok: false, reason: "no_kinds" };
	}

	const rightExpenseItems: FlowIncomeKindItem[] = [];
	const zeroExpenseItems: FlowIncomeKindItem[] = [];
	const unreportedExpenseItems: FlowUnreportedKindItem[] = [];
	let expensesSum = 0;
	let expenseNonNullCount = 0;
	for (const kind of expenseKinds) {
		const meta = {
			row: kind.row,
			label: kind.label,
			block: kind.block,
			plain_de: kind.plain_de,
			plain_en: kind.plain_en,
			slug_de: kind.slug_de,
			slug_en: kind.slug_en,
		};
		const amt = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
		if (amt === null) {
			unreportedExpenseItems.push(meta);
			continue;
		}
		expenseNonNullCount += 1;
		if (amt < 0) return { ok: false, reason: "mismatch" };
		if (amt === 0) {
			zeroExpenseItems.push({ ...meta, amount: 0 });
			continue;
		}
		expensesSum += amt;
		rightExpenseItems.push({ ...meta, amount: amt });
	}
	if (unreportedExpenseItems.length === expenseKinds.length) {
		return { ok: false, reason: "no_kinds" };
	}

	const incomeTol = Math.floor((incomeNonNullCount + 1) / 2);
	const expenseTol = Math.floor((expenseNonNullCount + 1) / 2);
	if (Math.abs(incomeSum - printedIncome) > incomeTol || Math.abs(expensesSum - printedExpenses) > expenseTol) {
		return { ok: false, reason: "mismatch" };
	}

	const sortedLeftItems = sortIncomeKinds(leftItems);
	rightExpenseItems.sort((a, b) => b.amount - a.amount || a.row - b.row);

	const sideTotal = Math.max(incomeSum, expensesSum);
	if (sideTotal <= 0) {
		return { ok: false, reason: "non_positive" };
	}
	const shortfall = expensesSum > incomeSum ? expensesSum - incomeSum : 0;
	const surplus = incomeSum > expensesSum ? incomeSum - expensesSum : 0;

	return {
		ok: true,
		data: {
			fiscalYear: accounts.fiscal_year,
			incomeSum,
			expensesSum,
			printedIncome,
			printedExpenses,
			rootResult: summary.totals.result,
			sideTotal,
			shortfall,
			surplus,
			leftItems: sortedLeftItems,
			zeroIncomeItems,
			unreportedIncomeItems,
			rightExpenseItems,
			zeroExpenseItems,
			unreportedExpenseItems,
		},
	};
}

/**
 * Prepare BudgetFlow props from an annual accounts document (Requirement 4):
 * ordinary income kinds on the left, ordinary expense kinds on the right
 * (because annual accounts hold no task breakdown), with one sentence saying so.
 */
export function prepareAccountsFlowModel(
	accounts: AnnualAccounts,
	summary: AccountsSummary,
	locale: Locale,
	incomeBandHrefs?: ReadonlyMap<number, string>,
	expenseBandHrefs?: ReadonlyMap<number, string>,
): PreparedFlowSection {
	const t = copy[locale];
	const fl = t.flow;
	const ov = t.overview;
	const dataLang = locale === "de" ? undefined : "de";

	const statementTable = prepareAccountsKindsModel(accounts, summary, locale);
	const extracted = extractAccountsFlowData(accounts, summary);
	if (!extracted.ok) {
		const unavailableSentence =
			extracted.reason === "no_kinds"
				? fl.unavailableNoKinds
				: extracted.reason === "mismatch"
					? fl.unavailableMismatch
					: fl.unavailableNoFigures;
		return {
			available: false,
			sectionId: fl.sectionId,
			heading: fl.heading,
			heldBackShortAlt: ov.heldBackShortAlt,
			heldBackDetail: null,
			unavailableSentence,
			tableSummary: fl.tableSummary,
			statementTable,
		};
	}

	const d = extracted.data;
	const year = d.fiscalYear;
	const sideTotal = d.sideTotal;
	const zeroShort = formatEuroShort(0, locale);
	const zeroExact = formatEuroExact(0, locale);
	const zeroShare = formatShare(0, locale);
	const fullShare = formatShare(1, locale);

	let keySeq = 1;
	const nextKey = () => String(keySeq++);

	const leftBands: FlowBandView[] = d.leftItems.map((item) => {
		const amountShort = formatEuroShort(item.amount, locale);
		const amountExact = formatEuroExact(item.amount, locale);
		const share = item.amount / sideTotal;
		const shareLabel = formatShare(share, locale);
		return {
			id: `inc-${item.row}`,
			key: nextKey(),
			kind: "income",
			label: item.label,
			labelLang: dataLang,
			amount: item.amount,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${item.label}: ${amountExact} (${shareLabel})`,
			detailText: fill(fl.detailIncome, {
				label: item.label,
				amountShort,
				amountExact,
				share: shareLabel,
			}),
			href: incomeBandHrefs?.get(item.row),
		};
	});

	if (d.shortfall > 0) {
		const amountShort = formatEuroShort(d.shortfall, locale);
		const amountExact = formatEuroExact(d.shortfall, locale);
		const share = d.shortfall / sideTotal;
		const shareLabel = formatShare(share, locale);
		leftBands.push({
			id: "shortfall",
			key: nextKey(),
			kind: "shortfall",
			label: fl.shortfallLabel,
			amount: d.shortfall,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${fl.shortfallLabel}: ${amountExact} (${shareLabel})`,
			detailText: fill(fl.detailShortfall, {
				label: fl.shortfallLabel,
				amountShort,
				amountExact,
				share: shareLabel,
			}),
		});
	}

	const rightBands: FlowBandView[] = d.rightExpenseItems.map((item) => {
		const amountShort = formatEuroShort(item.amount, locale);
		const amountExact = formatEuroExact(item.amount, locale);
		const share = item.amount / sideTotal;
		const shareLabel = formatShare(share, locale);
		return {
			id: `exp-${item.row}`,
			key: nextKey(),
			kind: "expense",
			label: item.label,
			labelLang: dataLang,
			amount: item.amount,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${item.label}: ${amountExact} (${shareLabel})`,
			detailText: fill(fl.detailExpenseKind, {
				label: item.label,
				amountShort,
				amountExact,
				share: shareLabel,
			}),
			href: expenseBandHrefs?.get(item.row),
			colorSlot: "neutral",
		};
	});

	if (d.surplus > 0) {
		const amountShort = formatEuroShort(d.surplus, locale);
		const amountExact = formatEuroExact(d.surplus, locale);
		const share = d.surplus / sideTotal;
		const shareLabel = formatShare(share, locale);
		rightBands.push({
			id: "surplus",
			key: nextKey(),
			kind: "surplus",
			label: fl.surplusLabel,
			amount: d.surplus,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${fl.surplusLabel}: ${amountExact} (${shareLabel})`,
			detailText: fill(fl.detailSurplus, {
				label: fl.surplusLabel,
				amountShort,
				amountExact,
				share: shareLabel,
			}),
		});
	}

	const middleLabel = fill(fl.middleLabel, { year });
	const middleShort = formatEuroShort(d.printedExpenses, locale);
	const middleExact = formatEuroExact(d.printedExpenses, locale);
	const middleShare = formatShare(d.expensesSum / sideTotal, locale);

	const middle: FlowMiddleView = {
		id: "middle",
		label: middleLabel,
		amount: d.expensesSum,
		amountShort: middleShort,
		amountExact: middleExact,
		title: `${middleLabel}: ${middleExact} (${middleShare})`,
		detailText: fill(fl.detailMiddle, {
			label: middleLabel,
			amountShort: middleShort,
			amountExact: middleExact,
		}),
	};

	const zeroIncomeRows: FlowZeroRowView[] = d.zeroIncomeItems.map((item) => ({
		label: item.label,
		labelLang: dataLang,
		amountShort: zeroShort,
		amountExact: zeroExact,
		shareLabel: zeroShare,
	}));

	const zeroAreaRows: FlowZeroRowView[] = d.zeroExpenseItems.map((item) => ({
		label: item.label,
		labelLang: dataLang,
		amountShort: zeroShort,
		amountExact: zeroExact,
		shareLabel: zeroShare,
	}));

	const unreportedIncomeRows: FlowUnreportedRowView[] = d.unreportedIncomeItems.map((item) => ({
		label: item.label,
		labelLang: dataLang,
		missingLabel: t.lensView.notReported,
		shareLabel: "–",
	}));

	const unreportedAreaRows: FlowUnreportedRowView[] = d.unreportedExpenseItems.map((item) => ({
		label: item.label,
		labelLang: dataLang,
		missingLabel: t.lensView.notReported,
		shareLabel: "–",
	}));

	const incomeDiff = d.printedIncome - d.incomeSum;
	const expensesDiff = d.printedExpenses - d.expensesSum;
	const hasRoundingDrift = incomeDiff !== 0 || expensesDiff !== 0;
	const diffParts: string[] = [];
	if (incomeDiff !== 0) diffParts.push(formatEuroExact(Math.abs(incomeDiff), locale));
	if (expensesDiff !== 0 && Math.abs(expensesDiff) !== Math.abs(incomeDiff)) {
		diffParts.push(formatEuroExact(Math.abs(expensesDiff), locale));
	}
	const roundingNote = hasRoundingDrift
		? fill(fl.roundingNote, {
				diff: diffParts.join(" / "),
				printed: `${formatEuroExact(d.printedIncome, locale)} / ${formatEuroExact(d.printedExpenses, locale)}`,
			})
		: null;

	return {
		available: true,
		sectionId: fl.sectionId,
		heading: fl.heading,
		idPrefix: `flow-${locale}-${year}-accounts`,
		svgTitle: fill(fl.svgTitle, { year }),
		svgDesc: fill(fl.svgDescAccounts, {
			year,
			income: formatEuroShort(d.printedIncome, locale),
			expenses: middleShort,
		}),
		sideFromLabel: fl.sideFrom,
		sideToLabel: fl.sideTo,
		legendIncome: fl.legendIncome,
		legendExpenses: fl.legendExpenses,
		expensesAreTasks: false,
		legendShortfall: d.shortfall > 0 ? fl.legendShortfall : null,
		legendSurplus: d.surplus > 0 ? fl.legendSurplus : null,
		heldBackShortAlt: ov.heldBackShortAlt,
		heldBackDetail: null,
		accountsNote: fill(fl.accountsRightNote, { year }),
		roundingNote,
		sideTotal,
		sideTotalShort: formatEuroShort(sideTotal, locale),
		sideTotalExact: formatEuroExact(sideTotal, locale),
		totalShareLabel: fullShare,
		middle,
		leftBands,
		rightBands,
		zeroIncomeRows,
		unreportedIncomeRows,
		zeroAreaRows,
		unreportedAreaRows,
		zeroRowNote: fl.zeroRowNote,
		tableFromCaption: fill(fl.tableFromCaption, { year }),
		tableToCaption: fill(fl.tableToCaptionAccounts, { year }),
		tableColItem: fl.tableColItem,
		tableColArea: fl.tableColExpenseKind,
		tableColAmount: fl.tableColAmount,
		tableColShare: fl.tableColShare,
		tableTotalLabel: fl.tableTotalLabel,
		tableSummary: fl.tableSummary,
		statementTable,
		footnote: buildFootnote(d.rootResult, locale, true),
	};
}
