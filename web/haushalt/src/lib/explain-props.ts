// Presentation helper that turns pure NodeExplanation data from src/lib/explain.ts
// into pre-formatted ExplainProps for Explain.svelte using the language catalogues
// and Intl formatters. Pure transformation only; touches no filesystem or network.

import type {
	ExplainAmount,
	ExplainBridgeRow,
	ExplainChildMover,
	ExplainChildShift,
	ExplainCompositionItem,
	ExplainCoverageItem,
	ExplainKindMover,
	ExplainProps,
	InlineSegment,
} from "../components/Explain.svelte";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { routes } from "../i18n/routes.ts";
import type { LensId, Node } from "./api/index.ts";
import { getChildTargetHref, type LensIndex } from "./budget.ts";
import { explainNode } from "./explain.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatShare,
	formatSignedChange,
	formatSignedChangeExact,
	formatSignedShareChange,
} from "./format.ts";
import { fill, tokenize } from "./text.ts";

const MINUS = "\u2212";

function typographicMinus(text: string): string {
	return text.replaceAll("-", MINUS);
}

function unsignedAmount(amount: number, locale: Locale): ExplainAmount {
	return {
		short: typographicMinus(formatEuroShort(amount, locale)),
		exact: typographicMinus(formatEuroExact(amount, locale)),
	};
}

function signedAmount(amount: number, locale: Locale): ExplainAmount {
	return {
		short: typographicMinus(formatSignedChange(amount, locale)),
		exact: typographicMinus(formatSignedChangeExact(amount, locale)),
	};
}

function formatPercent(fraction: number, locale: Locale): string {
	return typographicMinus(formatShare(fraction, locale));
}

function formatSignedPercent(fraction: number, locale: Locale): string {
	return typographicMinus(formatSignedShareChange(fraction, locale));
}

function renderSegments(template: string, slots: Record<string, string | number | ExplainAmount>): InlineSegment[] {
	const segments: InlineSegment[] = [];
	for (const token of tokenize(template)) {
		if (token.kind === "text") {
			segments.push({ kind: "text", value: token.value });
			continue;
		}
		const val = slots[token.key];
		if (val === undefined) {
			segments.push({ kind: "text", value: `{${token.key}}` });
		} else if (typeof val === "object") {
			segments.push({ kind: "amount", short: val.short, exact: val.exact });
		} else {
			segments.push({ kind: "text", value: String(val) });
		}
	}
	return segments;
}

function resolveKindDisplay(
	row: number,
	printedLabel: string,
	locale: Locale,
	includePrintedBeside: boolean,
): {
	everydayName: string;
	everydayLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
} {
	const dataLang = locale === "de" ? undefined : "de";
	const known = copy[locale].explain.kinds[String(row)];
	if (!known) {
		return {
			everydayName: printedLabel,
			everydayLang: dataLang,
		};
	}
	const showPrinted = includePrintedBeside && known !== printedLabel;
	return {
		everydayName: known,
		printedLabel: showPrinted ? printedLabel : undefined,
		printedLabelLang: showPrinted ? dataLang : undefined,
	};
}

/**
 * Build ExplainProps for a budget node and its children under the active lens.
 * Returns null when the node carries no kinds or has no plan-year figures.
 */
export function prepareExplainProps(
	node: Node | null,
	index: LensIndex | null,
	locale: Locale,
	planYear: number,
	lens: LensId,
	headingId = "explain-heading",
): ExplainProps | null {
	if (!node) return null;
	const children = index ? (index.childrenByParent.get(node.id) ?? []) : [];
	const data = explainNode(node, children);
	if (!data) return null;

	const t = copy[locale].explain;
	const dataLang = locale === "de" ? undefined : "de";
	const childById = new Map(children.map((child) => [child.id, child]));

	// Part 1: Composition of ordinary expenses.
	const shownExpenseRows = new Set<number>();
	const compositionItems: ExplainCompositionItem[] = data.composition.items.map((item) => {
		shownExpenseRows.add(item.row);
		const names = resolveKindDisplay(item.row, item.printedLabel, locale, true);
		return {
			...names,
			amount: unsignedAmount(item.amount, locale),
			shareLabel: item.share !== null ? formatPercent(item.share, locale) : undefined,
		};
	});

	const zeroOmittedNote =
		data.composition.omittedZeroCount === 0
			? null
			: data.composition.omittedZeroCount === 1
				? t.composition.zeroOmittedOne
				: fill(t.composition.zeroOmittedMany, { count: data.composition.omittedZeroCount });

	// Part 2: Coverage (what pays for it).
	let coverageSummarySegments: InlineSegment[];
	switch (data.coverage.status) {
		case "root_surplus":
			coverageSummarySegments = renderSegments(t.coverage.rootSurplus, {
				planYear,
				income: unsignedAmount(data.coverage.income, locale),
				expenses: unsignedAmount(data.coverage.expenses, locale),
				surplus: unsignedAmount(data.coverage.surplusAmount, locale),
			});
			break;
		case "root_deficit":
			coverageSummarySegments = renderSegments(t.coverage.rootDeficit, {
				planYear,
				income: unsignedAmount(data.coverage.income, locale),
				expenses: unsignedAmount(data.coverage.expenses, locale),
				deficit: unsignedAmount(data.coverage.deficitAmount, locale),
			});
			break;
		case "root_balanced":
			coverageSummarySegments = renderSegments(t.coverage.rootBalanced, {
				planYear,
				income: unsignedAmount(data.coverage.income, locale),
				expenses: unsignedAmount(data.coverage.expenses, locale),
			});
			break;
		case "surplus":
			coverageSummarySegments = renderSegments(t.coverage.surplus, {
				income: unsignedAmount(data.coverage.income, locale),
				expenses: unsignedAmount(data.coverage.expenses, locale),
				surplus: unsignedAmount(data.coverage.surplusAmount, locale),
			});
			break;
		case "balanced":
			coverageSummarySegments = renderSegments(t.coverage.balanced, {
				income: unsignedAmount(data.coverage.income, locale),
				expenses: unsignedAmount(data.coverage.expenses, locale),
			});
			break;
		case "empty":
			coverageSummarySegments = renderSegments(t.coverage.empty, { planYear });
			break;
		case "deficit":
			if (data.coverage.income <= 0 || data.coverage.coverageShare === null) {
				coverageSummarySegments = renderSegments(t.coverage.deficitNoIncome, {
					generalFunds: unsignedAmount(data.coverage.generalFundsNeeded, locale),
				});
			} else {
				coverageSummarySegments = renderSegments(t.coverage.deficit, {
					income: unsignedAmount(data.coverage.income, locale),
					share: formatPercent(data.coverage.coverageShare, locale),
					generalFunds: unsignedAmount(data.coverage.generalFundsNeeded, locale),
				});
			}
			break;
	}

	const coverageItems: ExplainCoverageItem[] = data.coverage.incomeItems.map((item) => ({
		...resolveKindDisplay(item.row, item.printedLabel, locale, true),
		amount: unsignedAmount(item.amount, locale),
		isGeneralFunds: false,
	}));
	if (data.coverage.status === "deficit" && data.coverage.generalFundsNeeded > 0) {
		coverageItems.push({
			everydayName: t.coverage.generalFundsLabel,
			amount: unsignedAmount(data.coverage.generalFundsNeeded, locale),
			isGeneralFunds: true,
		});
	}

	// Part 3: Change against previous_plan.
	let changeSection: ExplainProps["change"];
	if (!data.change.available) {
		changeSection = {
			heading: t.change.heading,
			available: false,
			unavailableNote: t.change.unavailable,
			summarySegments: [],
			kindsLead: t.change.kindsLead,
			kindMovers: [],
			childrenLead: t.change.childrenLead,
			childMovers: [],
			shiftsLead: t.change.shiftsLead,
			childShifts: [],
		};
	} else {
		const chg = data.change;
		const hasPct = chg.percentChange !== null;
		const pctText = chg.percentChange !== null ? formatSignedPercent(chg.percentChange, locale) : "";
		const absAmt = unsignedAmount(Math.abs(chg.delta), locale);
		const sgnAmt = signedAmount(chg.delta, locale);

		let summaryTemplate: string;
		if (chg.direction === "up") {
			summaryTemplate = hasPct ? t.change.upWithPercent : t.change.upWithoutPercent;
		} else if (chg.direction === "down") {
			summaryTemplate = hasPct ? t.change.downWithPercent : t.change.downWithoutPercent;
		} else {
			summaryTemplate = hasPct ? t.change.flatWithPercent : t.change.flatWithoutPercent;
		}

		const summarySegments = renderSegments(summaryTemplate, {
			prevYear: chg.previousYear,
			planYear: chg.planYear,
			absAmount: absAmt,
			signedAmount: sgnAmt,
			signedPercent: pctText,
		});

		const kindMovers: ExplainKindMover[] = chg.kindMovers.map((mover) => ({
			...resolveKindDisplay(mover.row, mover.printedLabel, locale, !shownExpenseRows.has(mover.row)),
			amount: signedAmount(mover.delta, locale),
			isOther: false,
		}));
		if (chg.otherKinds !== null) {
			kindMovers.push({
				everydayName: t.change.otherKindsLabel,
				amount: signedAmount(chg.otherKinds.amount, locale),
				isOther: true,
			});
		}

		const resolveHref = (childId: string): string | undefined => {
			if (!index) return undefined;
			const childNode = childById.get(childId);
			return childNode ? getChildTargetHref(childNode, index, locale, planYear, lens) : undefined;
		};

		const childMovers: ExplainChildMover[] = chg.childMovers.map((child) => ({
			label: child.label,
			labelLang: dataLang,
			href: resolveHref(child.id),
			amount: signedAmount(child.delta, locale),
		}));

		const childShifts: ExplainChildShift[] = [
			...chg.newChildren.map((child) => ({
				label: child.label,
				labelLang: dataLang,
				href: resolveHref(child.id),
				detailSegments: renderSegments(t.change.childNewDetail, {
					planAmount: unsignedAmount(child.planAmount, locale),
				}),
			})),
			...chg.endedChildren.map((child) => ({
				label: child.label,
				labelLang: dataLang,
				href: resolveHref(child.id),
				detailSegments: renderSegments(t.change.childEndedDetail, {
					prevAmount: unsignedAmount(child.previousAmount ?? 0, locale),
					planAmount: unsignedAmount(child.planAmount, locale),
				}),
			})),
		];

		changeSection = {
			heading: t.change.heading,
			available: true,
			unavailableNote: null,
			summarySegments,
			kindsLead: t.change.kindsLead,
			kindMovers,
			childrenLead: t.change.childrenLead,
			childMovers,
			shiftsLead: t.change.shiftsLead,
			childShifts,
		};
	}

	// Part 4: Bridge from income to result.
	const bridgeRows: ExplainBridgeRow[] = data.bridge.rows.map((row) => {
		let label: string;
		let noteSegments: InlineSegment[];
		switch (row.kind) {
			case "financial_result": {
				const meta = t.bridge.rows.financial_result;
				label = meta.label;
				const hasFinancial = data.bridge.interestReceived !== 0 || data.bridge.interestPaid !== 0;
				noteSegments = hasFinancial
					? renderSegments(meta.noteDetail, {
							received: unsignedAmount(data.bridge.interestReceived, locale),
							paid: unsignedAmount(data.bridge.interestPaid, locale),
						})
					: [{ kind: "text", value: meta.noteZero }];
				break;
			}
			case "internal_charges": {
				const meta = t.bridge.rows.internal_charges;
				label = meta.label;
				const hasInternal = data.bridge.internalReceived !== 0 || data.bridge.internalCharged !== 0;
				noteSegments = hasInternal
					? renderSegments(meta.noteDetail, {
							received: unsignedAmount(data.bridge.internalReceived, locale),
							charged: unsignedAmount(data.bridge.internalCharged, locale),
						})
					: [{ kind: "text", value: meta.noteZero }];
				break;
			}
			default: {
				const meta = t.bridge.rows[row.kind];
				label = meta.label;
				noteSegments = [{ kind: "text", value: meta.note }];
				break;
			}
		}

		return {
			kind: row.kind,
			label,
			noteSegments,
			amount: signedAmount(row.amount, locale),
			isSubtotal: row.isSubtotal,
			isTotal: row.isTotal,
		};
	});

	return {
		headingId,
		heading: t.heading,
		composition: {
			heading: fill(t.composition.heading, { planYear }),
			introSegments:
				compositionItems.length > 0
					? renderSegments(t.composition.intro, {
							planYear,
							total: unsignedAmount(data.composition.totalExpenses, locale),
						})
					: null,
			emptyNote: compositionItems.length === 0 ? fill(t.composition.empty, { planYear }) : null,
			items: compositionItems,
			zeroOmittedNote,
		},
		coverage: {
			heading: t.coverage.heading,
			summarySegments: coverageSummarySegments,
			items: coverageItems,
		},
		change: changeSection,
		bridge: {
			heading: fill(t.bridge.heading, { planYear }),
			regionLabel: fill(t.bridge.regionLabel, { planYear }),
			caption: fill(t.bridge.caption, { planYear }),
			colStep: t.bridge.colStep,
			colAmount: fill(t.bridge.colAmount, { planYear }),
			totalSrPrefix: t.bridge.totalSrPrefix,
			rows: bridgeRows,
		},
		footnoteText: t.footnoteText,
		footnoteLink: t.footnoteLink,
		methodHref: routes.method[locale],
	};
}
