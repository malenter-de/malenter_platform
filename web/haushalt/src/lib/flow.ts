// Presentation renderer for the year-root money flow picture
// ("Where does the money come from, and where does it go?"):
// Reads pre-reconciled streams and the release-time euro check directly from
// `getFlow` (`/v1/budget/{ars}/flow/{fiscal_year}`) and formats bands, tables,
// rounding notes and footnotes. Never sums kinds or areas on the client.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import type { YearViewMode } from "../i18n/routes.ts";
import { type PreparedAccountsKinds, prepareAccountsKindsModel, preparePlanKindsModel } from "./accounts-kinds.ts";
import type {
	AccountsSummary,
	AnnualAccounts,
	Document,
	DocumentHeldBackSummary,
	MoneyFlow,
	MoneyFlowView,
	RowBlock,
} from "./api/index.ts";
import { getChildTargetHref, type LensIndex, type YearContext } from "./budget.ts";
import { type ChartSlot, nodeColour } from "./colours.ts";
import { formatEuroExact, formatEuroShort, formatShare } from "./format.ts";
import type { AreaEnglishNames } from "./instance-config.ts";
import { KIND_SLUG_OTHER_INCOME, rowPlainName } from "./row-blocks.ts";
import { fill, tokenize } from "./text.ts";
import { displayNodeLabel, formatHeldBackDetail } from "./view-helpers.ts";

function flowKindDisplay(
	item: { label: string; plain_de?: string | null; plain_en?: string | null },
	locale: Locale,
	dataLang: string | undefined,
): { label: string; labelLang?: string } {
	const plain = rowPlainName(item, locale);
	if (plain) {
		return { label: plain, labelLang: undefined };
	}
	return { label: item.label, labelLang: dataLang };
}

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

/** Whether an income kind row is the catch-all other-ordinary-income kind declared by the API. */
export function isOtherIncomeKind(item: { block?: RowBlock | null; slug_en?: string | null }): boolean {
	return item.block === "ordinary_income" && item.slug_en === KIND_SLUG_OTHER_INCOME;
}

/** Pick the active view (`default` or `planned`) from a `getFlow` answer. */
export function selectFlowView(flow: MoneyFlow, view: YearViewMode): MoneyFlowView {
	if (view === "plan" && flow.planned) {
		return flow.planned;
	}
	return flow.default;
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
			roundingSummary?: string;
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

function unavailableSentenceFor(status: MoneyFlowView["check"]["status"], locale: Locale): string {
	const fl = copy[locale].flow;
	if (status === "no_kinds") return fl.unavailableNoKinds;
	if (status === "mismatch") return fl.unavailableMismatch;
	return fl.unavailableNoFigures;
}

/**
 * Render pre-formatted props for the year-root BudgetFlow component from a
 * backend `MoneyFlowView` (plan source: income kinds -> task areas).
 */
export function prepareFlowModel(
	flowView: MoneyFlowView,
	index: LensIndex,
	ctx: YearContext,
	sourcePlanYear: number,
	heldBackCount: number,
	locale: Locale,
	incomeBandHrefs?: ReadonlyMap<number, string>,
	sourceDoc?: Document | null,
	areasEn?: AreaEnglishNames | null,
	heldBackSummary?: DocumentHeldBackSummary | null,
): PreparedFlowSection {
	const t = copy[locale];
	const fl = t.flow;
	const ov = t.overview;
	const dataLang = locale === "de" ? undefined : "de";
	const heldBackDetail =
		heldBackCount > 0 ? formatHeldBackDetail(sourcePlanYear, heldBackCount, locale, sourceDoc, heldBackSummary) : null;

	const statementTable = preparePlanKindsModel(index.root, ctx.column, ctx.fiscalYear, locale);
	if (
		!flowView.available ||
		flowView.check.status !== "ok" ||
		flowView.side_total_eur === null ||
		flowView.side_total_eur <= 0 ||
		flowView.root_income_eur === null ||
		flowView.root_expenses_eur === null
	) {
		return {
			available: false,
			sectionId: fl.sectionId,
			heading: fl.heading,
			heldBackShortAlt: ov.heldBackShortAlt,
			heldBackDetail,
			unavailableSentence: unavailableSentenceFor(flowView.check.status, locale),
			tableSummary: fl.tableSummary,
			statementTable,
		};
	}

	const year = ctx.fiscalYear;
	const sideTotal = flowView.side_total_eur;
	const rootIncome = flowView.root_income_eur;
	const rootExpenses = flowView.root_expenses_eur;
	const shortfall = flowView.shortfall_eur ?? 0;
	const surplus = flowView.surplus_eur ?? 0;
	const zeroShort = formatEuroShort(0, locale);
	const zeroExact = formatEuroExact(0, locale);
	const zeroShare = formatShare(0, locale);
	const fullShare = formatShare(1, locale);

	let keySeq = 1;
	const nextKey = () => String(keySeq++);

	const leftBands: FlowBandView[] = flowView.left_items.map((item) => {
		const disp = flowKindDisplay(item, locale, dataLang);
		const amountShort = formatEuroShort(item.amount_eur, locale);
		const amountExact = formatEuroExact(item.amount_eur, locale);
		const share = item.amount_eur / sideTotal;
		const shareLabel = formatShare(share, locale);
		return {
			id: `inc-${item.row}`,
			key: nextKey(),
			kind: "income",
			label: disp.label,
			labelLang: disp.labelLang,
			amount: item.amount_eur,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${disp.label}: ${amountExact} (${shareLabel})`,
			detailText: fill(fl.detailIncome, {
				label: disp.label,
				amountShort,
				amountExact,
				share: shareLabel,
			}),
			href: incomeBandHrefs?.get(item.row),
		};
	});

	if (shortfall > 0) {
		const amountShort = formatEuroShort(shortfall, locale);
		const amountExact = formatEuroExact(shortfall, locale);
		const share = shortfall / sideTotal;
		const shareLabel = formatShare(share, locale);
		leftBands.push({
			id: "shortfall",
			key: nextKey(),
			kind: "shortfall",
			label: fl.shortfallLabel,
			amount: shortfall,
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

	const rightBands: FlowBandView[] = flowView.right_areas.map((item) => {
		const node = index.byId.get(item.id);
		const disp = node ? displayNodeLabel(node, locale, index, areasEn) : { label: item.id, labelLang: dataLang };
		const amountShort = formatEuroShort(item.amount_eur, locale);
		const amountExact = formatEuroExact(item.amount_eur, locale);
		const share = item.amount_eur / sideTotal;
		const shareLabel = formatShare(share, locale);
		const fundingNote = formatAreaFunding(item.amount_eur, item.own_income_eur, item.general_funds_eur, locale);
		return {
			id: item.id,
			key: nextKey(),
			kind: "expense",
			label: disp.label,
			labelLang: disp.labelLang,
			amount: item.amount_eur,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${disp.label}: ${amountExact} (${shareLabel}) – ${fundingNote}`,
			detailText: formatAreaDetail(
				disp.label,
				item.amount_eur,
				item.own_income_eur,
				item.general_funds_eur,
				shareLabel,
				locale,
			),
			fundingNote,
			href: node ? getChildTargetHref(node, index, locale, year, "task", ctx.subpageView ?? ctx.view) : undefined,
			colorSlot: node ? nodeColour(index, node.id).slot : "neutral",
		};
	});

	if (surplus > 0) {
		const amountShort = formatEuroShort(surplus, locale);
		const amountExact = formatEuroExact(surplus, locale);
		const share = surplus / sideTotal;
		const shareLabel = formatShare(share, locale);
		rightBands.push({
			id: "surplus",
			key: nextKey(),
			kind: "surplus",
			label: fl.surplusLabel,
			amount: surplus,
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
	const middleShort = formatEuroShort(rootExpenses, locale);
	const middleExact = formatEuroExact(rootExpenses, locale);
	const middleShare = formatShare(rootExpenses / sideTotal, locale);

	const middle: FlowMiddleView = {
		id: "middle",
		label: middleLabel,
		amount: rootExpenses,
		amountShort: middleShort,
		amountExact: middleExact,
		title: `${middleLabel}: ${middleExact} (${middleShare})`,
		detailText: fill(fl.detailMiddle, {
			label: middleLabel,
			amountShort: middleShort,
			amountExact: middleExact,
		}),
	};

	const zeroIncomeRows: FlowZeroRowView[] = flowView.zero_income_items.map((item) => {
		const disp = flowKindDisplay(item, locale, dataLang);
		return {
			label: disp.label,
			labelLang: disp.labelLang,
			amountShort: zeroShort,
			amountExact: zeroExact,
			shareLabel: zeroShare,
		};
	});

	const zeroAreaRows: FlowZeroRowView[] = flowView.zero_areas.map((item) => {
		const node = index.byId.get(item.id);
		const disp = node ? displayNodeLabel(node, locale, index, areasEn) : { label: item.id, labelLang: dataLang };
		return {
			label: disp.label,
			labelLang: disp.labelLang,
			amountShort: zeroShort,
			amountExact: zeroExact,
			shareLabel: zeroShare,
		};
	});

	const unreportedIncomeRows: FlowUnreportedRowView[] = flowView.unreported_income_items.map((item) => {
		const disp = flowKindDisplay(item, locale, dataLang);
		return {
			label: disp.label,
			labelLang: disp.labelLang,
			missingLabel: t.lensView.notReported,
			shareLabel: "–",
		};
	});

	const unreportedAreaRows: FlowUnreportedRowView[] = flowView.unreported_areas.map((id) => {
		const node = index.byId.get(id);
		const disp = node ? displayNodeLabel(node, locale, index, areasEn) : { label: id, labelLang: dataLang };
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
			income: formatEuroShort(rootIncome, locale),
			expenses: middleShort,
		}),
		sideFromLabel: fl.sideFrom,
		sideToLabel: fl.sideTo,
		legendIncome: fl.legendIncome,
		legendExpenses: fl.legendExpensesTasks,
		expensesAreTasks: true,
		legendShortfall: shortfall > 0 ? fl.legendShortfall : null,
		legendSurplus: surplus > 0 ? fl.legendSurplus : null,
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
		footnote: buildFootnote(flowView.root_result_eur, locale),
	};
}

/**
 * Render BudgetFlow props from a backend `MoneyFlowView` for an annual accounts
 * year (ordinary income kinds on the left, ordinary expense kinds on the right).
 */
export function prepareAccountsFlowModel(
	flowView: MoneyFlowView,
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
	if (
		!flowView.available ||
		flowView.check.status !== "ok" ||
		flowView.side_total_eur === null ||
		flowView.side_total_eur <= 0 ||
		flowView.root_income_eur === null ||
		flowView.root_expenses_eur === null ||
		flowView.expenses_sum_eur === null
	) {
		return {
			available: false,
			sectionId: fl.sectionId,
			heading: fl.heading,
			heldBackShortAlt: ov.heldBackShortAlt,
			heldBackDetail: null,
			unavailableSentence: unavailableSentenceFor(flowView.check.status, locale),
			tableSummary: fl.tableSummary,
			statementTable,
		};
	}

	const year = accounts.fiscal_year;
	const sideTotal = flowView.side_total_eur;
	const printedIncome = flowView.root_income_eur;
	const printedExpenses = flowView.root_expenses_eur;
	const expensesSum = flowView.expenses_sum_eur;
	const shortfall = flowView.shortfall_eur ?? 0;
	const surplus = flowView.surplus_eur ?? 0;
	const zeroShort = formatEuroShort(0, locale);
	const zeroExact = formatEuroExact(0, locale);
	const zeroShare = formatShare(0, locale);
	const fullShare = formatShare(1, locale);

	let keySeq = 1;
	const nextKey = () => String(keySeq++);

	const leftBands: FlowBandView[] = flowView.left_items.map((item) => {
		const disp = flowKindDisplay(item, locale, dataLang);
		const amountShort = formatEuroShort(item.amount_eur, locale);
		const amountExact = formatEuroExact(item.amount_eur, locale);
		const share = item.amount_eur / sideTotal;
		const shareLabel = formatShare(share, locale);
		return {
			id: `inc-${item.row}`,
			key: nextKey(),
			kind: "income",
			label: disp.label,
			labelLang: disp.labelLang,
			amount: item.amount_eur,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${disp.label}: ${amountExact} (${shareLabel})`,
			detailText: fill(fl.detailIncome, {
				label: disp.label,
				amountShort,
				amountExact,
				share: shareLabel,
			}),
			href: incomeBandHrefs?.get(item.row),
		};
	});

	if (shortfall > 0) {
		const amountShort = formatEuroShort(shortfall, locale);
		const amountExact = formatEuroExact(shortfall, locale);
		const share = shortfall / sideTotal;
		const shareLabel = formatShare(share, locale);
		leftBands.push({
			id: "shortfall",
			key: nextKey(),
			kind: "shortfall",
			label: fl.shortfallLabel,
			amount: shortfall,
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

	const rightBands: FlowBandView[] = flowView.right_expense_kinds.map((item) => {
		const disp = flowKindDisplay(item, locale, dataLang);
		const amountShort = formatEuroShort(item.amount_eur, locale);
		const amountExact = formatEuroExact(item.amount_eur, locale);
		const share = item.amount_eur / sideTotal;
		const shareLabel = formatShare(share, locale);
		return {
			id: `exp-${item.row}`,
			key: nextKey(),
			kind: "expense",
			label: disp.label,
			labelLang: disp.labelLang,
			amount: item.amount_eur,
			amountShort,
			amountExact,
			share,
			shareLabel,
			title: `${disp.label}: ${amountExact} (${shareLabel})`,
			detailText: fill(fl.detailExpenseKind, {
				label: disp.label,
				amountShort,
				amountExact,
				share: shareLabel,
			}),
			href: expenseBandHrefs?.get(item.row),
			colorSlot: "neutral",
		};
	});

	if (surplus > 0) {
		const amountShort = formatEuroShort(surplus, locale);
		const amountExact = formatEuroExact(surplus, locale);
		const share = surplus / sideTotal;
		const shareLabel = formatShare(share, locale);
		rightBands.push({
			id: "surplus",
			key: nextKey(),
			kind: "surplus",
			label: fl.surplusLabel,
			amount: surplus,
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
	const middleShort = formatEuroShort(printedExpenses, locale);
	const middleExact = formatEuroExact(printedExpenses, locale);
	const middleShare = formatShare(expensesSum / sideTotal, locale);

	const middle: FlowMiddleView = {
		id: "middle",
		label: middleLabel,
		amount: expensesSum,
		amountShort: middleShort,
		amountExact: middleExact,
		title: `${middleLabel}: ${middleExact} (${middleShare})`,
		detailText: fill(fl.detailMiddle, {
			label: middleLabel,
			amountShort: middleShort,
			amountExact: middleExact,
		}),
	};

	const zeroIncomeRows: FlowZeroRowView[] = flowView.zero_income_items.map((item) => {
		const disp = flowKindDisplay(item, locale, dataLang);
		return {
			label: disp.label,
			labelLang: disp.labelLang,
			amountShort: zeroShort,
			amountExact: zeroExact,
			shareLabel: zeroShare,
		};
	});

	const zeroAreaRows: FlowZeroRowView[] = flowView.zero_expense_kinds.map((item) => {
		const disp = flowKindDisplay(item, locale, dataLang);
		return {
			label: disp.label,
			labelLang: disp.labelLang,
			amountShort: zeroShort,
			amountExact: zeroExact,
			shareLabel: zeroShare,
		};
	});

	const unreportedIncomeRows: FlowUnreportedRowView[] = flowView.unreported_income_items.map((item) => {
		const disp = flowKindDisplay(item, locale, dataLang);
		return {
			label: disp.label,
			labelLang: disp.labelLang,
			missingLabel: t.lensView.notReported,
			shareLabel: "–",
		};
	});

	const unreportedAreaRows: FlowUnreportedRowView[] = flowView.unreported_expense_kinds.map((item) => {
		const disp = flowKindDisplay(item, locale, dataLang);
		return {
			label: disp.label,
			labelLang: disp.labelLang,
			missingLabel: t.lensView.notReported,
			shareLabel: "–",
		};
	});

	const incomeDiff = flowView.check.income_gap_eur ?? 0;
	const expensesDiff = flowView.check.expenses_gap_eur ?? 0;
	const hasRoundingDrift = incomeDiff !== 0 || expensesDiff !== 0;
	const diffParts: string[] = [];
	if (incomeDiff !== 0) diffParts.push(formatEuroExact(Math.abs(incomeDiff), locale));
	if (expensesDiff !== 0 && Math.abs(expensesDiff) !== Math.abs(incomeDiff)) {
		diffParts.push(formatEuroExact(Math.abs(expensesDiff), locale));
	}
	const roundingNote = hasRoundingDrift
		? fill(fl.roundingNote, {
				diff: diffParts.join(" / "),
				printed: `${formatEuroExact(printedIncome, locale)} / ${formatEuroExact(printedExpenses, locale)}`,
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
			income: formatEuroShort(printedIncome, locale),
			expenses: middleShort,
		}),
		sideFromLabel: fl.sideFrom,
		sideToLabel: fl.sideTo,
		legendIncome: fl.legendIncome,
		legendExpenses: fl.legendExpenses,
		expensesAreTasks: false,
		legendShortfall: shortfall > 0 ? fl.legendShortfall : null,
		legendSurplus: surplus > 0 ? fl.legendSurplus : null,
		heldBackShortAlt: ov.heldBackShortAlt,
		heldBackDetail: null,
		accountsNote: fill(fl.accountsRightNote, { year }),
		roundingSummary: copy[locale].accountsItems.roundingDiffSummary,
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
		footnote: buildFootnote(flowView.root_result_eur, locale, true),
	};
}
