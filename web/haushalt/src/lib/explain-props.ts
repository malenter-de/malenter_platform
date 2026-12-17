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
import { explainNode, type PercentDisplay } from "./explain.ts";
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

function formatPercentDisplay(display: PercentDisplay, locale: Locale, signed: boolean): string {
	if (display.kind === "below_min") {
		return copy[locale].explain.percentBelowMin;
	}
	return signed
		? typographicMinus(formatSignedShareChange(display.fraction, locale))
		: formatPercent(display.fraction, locale);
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

	// Part 1: Composition of ordinary expenses (using largest-remainder rounded shares).
	const shownExpenseRows = new Set<number>();
	const compositionItems: ExplainCompositionItem[] = data.composition.items.map((item) => {
		shownExpenseRows.add(item.row);
		const names = resolveKindDisplay(item.row, item.printedLabel, locale, true);
		return {
			...names,
			amount: unsignedAmount(item.amount, locale),
			shareLabel: item.shareRounded !== null ? formatPercent(item.shareRounded, locale) : undefined,
		};
	});

	const hasShownItems = compositionItems.length > 0;
	const zeroOmittedNote =
		data.composition.omittedZeroCount === 0
			? null
			: data.composition.omittedZeroCount === 1
				? hasShownItems
					? t.composition.zeroOmittedOne
					: t.composition.zeroOnlyOne
				: fill(hasShownItems ? t.composition.zeroOmittedMany : t.composition.zeroOnlyMany, {
						count: data.composition.omittedZeroCount,
					});

	// Part 2: Coverage (what pays for it) — ordinary income vs expenses first, then overall result.
	const cov = data.coverage;
	const incomeAmt = unsignedAmount(cov.income, locale);
	const expensesAmt = unsignedAmount(cov.expenses, locale);
	const nonOrdAmt = signedAmount(cov.nonOrdinaryResult, locale);
	const adjusted = cov.nonOrdinaryResult !== 0;

	let coverageSummarySegments: InlineSegment[];
	if (cov.isRoot) {
		const ordinaryTpl =
			cov.ordinaryStatus === "surplus"
				? t.coverage.rootOrdinarySurplus
				: cov.ordinaryStatus === "deficit"
					? t.coverage.rootOrdinaryDeficit
					: t.coverage.rootOrdinaryBalanced;
		const ordinarySegs = renderSegments(ordinaryTpl, {
			planYear,
			income: incomeAmt,
			expenses: expensesAmt,
		});

		let resultTpl: string;
		if (cov.resultStatus === "surplus") {
			resultTpl = adjusted ? t.coverage.rootResultSurplusAdjusted : t.coverage.rootResultSurplus;
		} else if (cov.resultStatus === "deficit") {
			resultTpl = adjusted ? t.coverage.rootResultDeficitAdjusted : t.coverage.rootResultDeficit;
		} else {
			resultTpl = adjusted ? t.coverage.rootResultBalancedAdjusted : t.coverage.rootResultBalanced;
		}
		const resultSegs = renderSegments(resultTpl, {
			nonOrdinary: nonOrdAmt,
			surplus: unsignedAmount(cov.surplusAmount, locale),
			deficit: unsignedAmount(cov.deficitAmount, locale),
		});
		coverageSummarySegments = [...ordinarySegs, { kind: "text", value: " " }, ...resultSegs];
	} else if (cov.ordinaryStatus === "empty") {
		coverageSummarySegments = renderSegments(t.coverage.unitEmpty, { planYear });
	} else {
		let ordinarySegs: InlineSegment[];
		if (cov.ordinaryStatus === "surplus") {
			ordinarySegs = renderSegments(t.coverage.unitOrdinarySurplus, {
				income: incomeAmt,
				expenses: expensesAmt,
			});
		} else if (cov.ordinaryStatus === "balanced") {
			ordinarySegs = renderSegments(t.coverage.unitOrdinaryBalanced, {
				income: incomeAmt,
				expenses: expensesAmt,
			});
		} else if (cov.income === 0) {
			ordinarySegs = renderSegments(t.coverage.unitOrdinaryNoIncome, {
				expenses: expensesAmt,
			});
		} else if (cov.income < 0 || cov.coverageShareDisplay === null) {
			ordinarySegs = renderSegments(t.coverage.unitOrdinaryNegativeIncome, {
				income: incomeAmt,
				expenses: expensesAmt,
			});
		} else {
			ordinarySegs = renderSegments(t.coverage.unitOrdinaryDeficit, {
				income: incomeAmt,
				share: formatPercentDisplay(cov.coverageShareDisplay, locale, false),
				expenses: expensesAmt,
			});
		}

		let resultTpl: string;
		if (cov.resultStatus === "surplus") {
			resultTpl = adjusted ? t.coverage.unitResultSurplusAdjusted : t.coverage.unitResultSurplus;
		} else if (cov.resultStatus === "deficit") {
			resultTpl = adjusted ? t.coverage.unitResultDeficitAdjusted : t.coverage.unitResultDeficit;
		} else {
			resultTpl = adjusted ? t.coverage.unitResultBalancedAdjusted : t.coverage.unitResultBalanced;
		}
		const resultSegs = renderSegments(resultTpl, {
			nonOrdinary: nonOrdAmt,
			surplus: unsignedAmount(cov.surplusAmount, locale),
			generalFunds: unsignedAmount(cov.generalFundsNeeded, locale),
		});
		coverageSummarySegments = [...ordinarySegs, { kind: "text", value: " " }, ...resultSegs];
	}

	const coverageItems: ExplainCoverageItem[] = cov.entries.map((entry) => {
		if (entry.kind === "income" && entry.row !== null && entry.printedLabel !== null) {
			return {
				...resolveKindDisplay(entry.row, entry.printedLabel, locale, true),
				amount: unsignedAmount(entry.amount, locale),
				isGeneralFunds: false,
			};
		}
		if (entry.kind === "financial") {
			return {
				everydayName: t.coverage.financialLabel,
				amount: signedAmount(entry.amount, locale),
				isGeneralFunds: false,
			};
		}
		if (entry.kind === "internal") {
			return {
				everydayName: t.coverage.internalLabel,
				amount: signedAmount(entry.amount, locale),
				isGeneralFunds: false,
			};
		}
		return {
			everydayName: t.coverage.generalFundsLabel,
			amount: unsignedAmount(entry.amount, locale),
			isGeneralFunds: true,
		};
	});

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
		const hasPct = chg.percentDisplay !== null;
		const pctText = chg.percentDisplay !== null ? formatPercentDisplay(chg.percentDisplay, locale, true) : "";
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
