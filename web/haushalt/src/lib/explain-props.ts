// Presentation helper that turns pure NodeExplanation data from src/lib/explain.ts
// into pre-formatted ExplainProps for Explain.svelte using the language catalogues
// and Intl formatters. Pure transformation only; touches no filesystem or network.

import type {
	ExplainAmount,
	ExplainBridgeChart,
	ExplainBridgeChartStep,
	ExplainBridgeRow,
	ExplainChange,
	ExplainChildMover,
	ExplainChildShift,
	ExplainCompositionItem,
	ExplainCoverageItem,
	ExplainKindMover,
	ExplainProps,
	InlineSegment,
} from "../components/Explain.svelte";
import type { FigureMode } from "../copy/explain-de.ts";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { glossaryAnchor, routes, type YearViewMode } from "../i18n/routes.ts";
import { ACCOUNTS_FEEDS_EXPENSES, ACCOUNTS_FEEDS_FINANCIAL, ACCOUNTS_FEEDS_INCOME } from "./accounts-kinds.ts";
import type { AccountsSummary, AnnualAccounts, KindFigures, LensId, Node, ResultFigures } from "./api/index.ts";
import { type ColumnRef, getChildTargetHref, type LensIndex } from "./budget.ts";
import { type ChartSlot, nodeColour } from "./colours.ts";
import {
	explainNode,
	extractInternalCharges,
	FEEDS_FINANCIAL,
	FEEDS_ORDINARY_EXPENSES,
	FEEDS_ORDINARY_INCOME,
	type PercentDisplay,
} from "./explain.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatShare,
	formatSignedChange,
	formatSignedChangeExact,
	formatSignedShareChange,
} from "./format.ts";
import type { AreaEnglishNames } from "./instance-config.ts";
import { annotateTextWithTerms, createSectionTermTracker, type SectionTermTracker } from "./terms.ts";
import { fill, normalizePrintedLabel, tokenize } from "./text.ts";
import { displayNodeLabel } from "./view-helpers.ts";

function unsignedAmount(amount: number, locale: Locale): ExplainAmount {
	return {
		short: formatEuroShort(amount, locale),
		exact: formatEuroExact(amount, locale),
	};
}

function signedAmount(amount: number, locale: Locale): ExplainAmount {
	return {
		short: formatSignedChange(amount, locale),
		exact: formatSignedChangeExact(amount, locale),
	};
}

function formatPercent(fraction: number, locale: Locale): string {
	return formatShare(fraction, locale);
}

function formatPercentDisplay(display: PercentDisplay, locale: Locale, signed: boolean): string {
	if (display.kind === "below_min") {
		return copy[locale].explain.percentBelowMin;
	}
	return signed ? formatSignedShareChange(display.fraction, locale) : formatPercent(display.fraction, locale);
}

function annotateInlineSegments(segments: readonly InlineSegment[], tracker: SectionTermTracker): InlineSegment[] {
	const out: InlineSegment[] = [];
	for (const seg of segments) {
		if (seg.kind !== "text") {
			out.push(seg);
			continue;
		}
		for (const part of annotateTextWithTerms(seg.value, tracker)) {
			out.push(part);
		}
	}
	return out;
}

function renderSegments(
	template: string,
	slots: Record<string, string | number | ExplainAmount | InlineSegment[]>,
): InlineSegment[] {
	const segments: InlineSegment[] = [];
	for (const token of tokenize(template)) {
		if (token.kind === "text") {
			segments.push({ kind: "text", value: token.value });
			continue;
		}
		const val = slots[token.key];
		if (val === undefined) {
			segments.push({ kind: "text", value: `{${token.key}}` });
		} else if (Array.isArray(val)) {
			segments.push(...val);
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
 * Build ExplainProps for a budget node and its children under the active lens
 * and column. Returns null when the node carries no kinds or has no figures in
 * the view's column. Omits the change section when the source plan holds no
 * earlier column before the view's column.
 */
export function prepareExplainProps(
	node: Node | null,
	index: LensIndex | null,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	headingId = "explain-heading",
	col?: ColumnRef,
	view: YearViewMode = "default",
	isActual?: boolean,
	investmentsHref?: string,
	areasEn?: AreaEnglishNames | null,
): ExplainProps | null {
	if (!node) return null;
	const children = index ? (index.childrenByParent.get(node.id) ?? []) : [];
	const data = explainNode(node, children, col);
	if (!data) return null;

	const actual = isActual ?? col?.role === "actual";
	const mode: FigureMode = actual ? "actual" : "planned";
	const t = copy[locale].explain;
	const compMode = t.composition.modes[mode];
	const covMode = t.coverage.modes[mode];
	const chgMode = t.change.modes[mode];
	const bridgeMode = t.bridge.modes[mode];
	const isTaskRoot = node.kind === "root" && lens === "task";
	const isUnit = node.kind === "unit";
	const childById = new Map(children.map((child) => [child.id, child]));

	// Part 1: Composition of ordinary expenses (omitted on a year's task root, where the flow picture
	// and statement table show kinds; kept on department root which has no flow picture).
	const shownExpenseRows = new Set<number>();
	const compositionItems: ExplainCompositionItem[] = isTaskRoot
		? []
		: data.composition.items.map((item) => {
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
					? compMode.zeroOmittedOne
					: compMode.zeroOnlyOne
				: fill(hasShownItems ? compMode.zeroOmittedMany : compMode.zeroOnlyMany, {
						count: data.composition.omittedZeroCount,
					});

	// Part 2: Coverage (what pays for it) — ordinary income vs expenses first, then overall result.
	// Explain L5: express the sign of nonOrdinaryResult in words ("plus"/"minus") + unsigned amount.
	const cov = data.coverage;
	const incomeAmt = unsignedAmount(cov.income, locale);
	const expensesAmt = unsignedAmount(cov.expenses, locale);
	const nonOrdSegs = renderSegments(
		cov.nonOrdinaryResult < 0 ? t.coverage.nonOrdinaryMinus : t.coverage.nonOrdinaryPlus,
		{ amount: unsignedAmount(Math.abs(cov.nonOrdinaryResult), locale) },
	);
	const adjusted = cov.nonOrdinaryResult !== 0;

	let coverageSummarySegments: InlineSegment[];
	if (cov.isRoot) {
		const ordinaryTpl =
			cov.ordinaryStatus === "surplus"
				? covMode.rootOrdinarySurplus
				: cov.ordinaryStatus === "deficit"
					? covMode.rootOrdinaryDeficit
					: covMode.rootOrdinaryBalanced;
		const ordinarySegs = renderSegments(ordinaryTpl, {
			year: fiscalYear,
			income: incomeAmt,
			expenses: expensesAmt,
		});

		let resultTpl: string;
		if (cov.resultStatus === "surplus") {
			resultTpl = adjusted ? covMode.rootResultSurplusAdjusted : covMode.rootResultSurplus;
		} else if (cov.resultStatus === "deficit") {
			resultTpl = adjusted ? covMode.rootResultDeficitAdjusted : covMode.rootResultDeficit;
		} else {
			resultTpl = adjusted ? covMode.rootResultBalancedAdjusted : covMode.rootResultBalanced;
		}
		const resultSegs = renderSegments(resultTpl, {
			nonOrdinary: nonOrdSegs,
			surplus: unsignedAmount(cov.surplusAmount, locale),
			deficit: unsignedAmount(cov.deficitAmount, locale),
		});
		coverageSummarySegments = [...ordinarySegs, { kind: "text", value: " " }, ...resultSegs];
	} else if (cov.ordinaryStatus === "empty") {
		coverageSummarySegments = renderSegments(covMode.unitEmpty, { year: fiscalYear });
	} else {
		let ordinarySegs: InlineSegment[];
		if (cov.ordinaryStatus === "surplus") {
			ordinarySegs = renderSegments(covMode.unitOrdinarySurplus, {
				income: incomeAmt,
				expenses: expensesAmt,
			});
		} else if (cov.ordinaryStatus === "balanced") {
			ordinarySegs = renderSegments(covMode.unitOrdinaryBalanced, {
				income: incomeAmt,
				expenses: expensesAmt,
			});
		} else if (cov.income === 0) {
			ordinarySegs = renderSegments(isUnit ? covMode.unitOrdinaryNoIncomeUnit : covMode.unitOrdinaryNoIncome, {
				expenses: expensesAmt,
			});
		} else if (cov.income < 0 || cov.coverageShareDisplay === null) {
			ordinarySegs = renderSegments(covMode.unitOrdinaryNegativeIncome, {
				income: incomeAmt,
				expenses: expensesAmt,
			});
		} else {
			ordinarySegs = renderSegments(covMode.unitOrdinaryDeficit, {
				income: incomeAmt,
				share: formatPercentDisplay(cov.coverageShareDisplay, locale, false),
				expenses: expensesAmt,
			});
		}

		let resultTpl: string;
		if (cov.resultStatus === "surplus") {
			resultTpl = adjusted
				? isUnit
					? covMode.unitResultSurplusAdjustedUnit
					: covMode.unitResultSurplusAdjusted
				: isUnit
					? covMode.unitResultSurplusUnit
					: covMode.unitResultSurplus;
		} else if (cov.resultStatus === "deficit") {
			resultTpl = adjusted ? covMode.unitResultDeficitAdjusted : covMode.unitResultDeficit;
		} else {
			resultTpl = adjusted
				? isUnit
					? covMode.unitResultBalancedAdjustedUnit
					: covMode.unitResultBalancedAdjusted
				: covMode.unitResultBalanced;
		}
		const resultSegs = renderSegments(resultTpl, {
			nonOrdinary: nonOrdSegs,
			surplus: unsignedAmount(cov.surplusAmount, locale),
			generalFunds: unsignedAmount(cov.generalFundsNeeded, locale),
		});
		coverageSummarySegments = [...ordinarySegs, { kind: "text", value: " " }, ...resultSegs];
	}

	// One section tracker for the entire "Was steckt dahinter?" / "What is behind this figure?"
	// section so each glossary term triggers at most once in Explain (review_1 F5).
	const explainTracker = createSectionTermTracker(locale, `exp-${fiscalYear}-${node.id}`);
	const annotatedCoverageSummary = annotateInlineSegments(coverageSummarySegments, explainTracker);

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
				everydaySegments: annotateTextWithTerms(t.coverage.internalLabel, explainTracker),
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

	// Part 3: Change against the immediately earlier same-basis column in the same plan.
	// When no same-basis earlier column exists (no_column or different_basis), leave
	// the change section out rather than comparing actual against planned (actual L1).
	const childrenLead = isUnit ? t.change.childrenLeadUnit : t.change.childrenLead;
	let changeSection: ExplainChange | null;
	if (!data.change.available) {
		if (data.change.reason === "no_column" || data.change.reason === "different_basis") {
			changeSection = null;
		} else {
			const unavailableNote =
				data.change.reason === "missing_target"
					? fill(t.change.unavailableTarget, { year: data.change.planYear })
					: fill(t.change.unavailable, { prevYear: data.change.previousYear ?? data.change.planYear - 1 });
			changeSection = {
				heading: chgMode.heading,
				available: false,
				unavailableNote,
				unavailableSegments: annotateTextWithTerms(unavailableNote, explainTracker),
				summarySegments: [],
				kindsLead: t.change.kindsLead,
				kindMovers: [],
				childrenLead,
				childMovers: [],
				shiftsLead: chgMode.shiftsLead,
				childShifts: [],
			};
		}
	} else {
		const chg = data.change;
		const hasPct = chg.percentDisplay !== null;
		const pctText = chg.percentDisplay !== null ? formatPercentDisplay(chg.percentDisplay, locale, true) : "";
		const absAmt = unsignedAmount(Math.abs(chg.delta), locale);
		const sgnAmt = signedAmount(chg.delta, locale);

		let summaryTemplate: string;
		if (chg.delta === 0) {
			summaryTemplate = chgMode.unchanged;
		} else if (chg.direction === "up") {
			summaryTemplate = hasPct ? chgMode.upWithPercent : chgMode.upWithoutPercent;
		} else if (chg.direction === "down") {
			summaryTemplate = hasPct ? chgMode.downWithPercent : chgMode.downWithoutPercent;
		} else {
			summaryTemplate = hasPct ? chgMode.flatWithPercent : chgMode.flatWithoutPercent;
		}

		const summarySegments = renderSegments(summaryTemplate, {
			prevYear: chg.previousYear,
			year: chg.planYear,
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
			return childNode ? getChildTargetHref(childNode, index, locale, fiscalYear, lens, view) : undefined;
		};
		const resolveChildDisp = (child: { id: string; label: string }) => {
			const childNode = childById.get(child.id);
			return childNode
				? displayNodeLabel(childNode, locale, index, areasEn)
				: { label: normalizePrintedLabel(child.label), labelLang: locale === "de" ? undefined : "de" };
		};

		const childMovers: ExplainChildMover[] = chg.childMovers.map((child) => {
			const disp = resolveChildDisp(child);
			return {
				label: disp.label,
				labelLang: disp.labelLang,
				href: resolveHref(child.id),
				amount: signedAmount(child.delta, locale),
			};
		});

		const childShifts: ExplainChildShift[] = [
			...chg.newChildren.map((child) => {
				const disp = resolveChildDisp(child);
				return {
					label: disp.label,
					labelLang: disp.labelLang,
					href: resolveHref(child.id),
					detailSegments: renderSegments(chgMode.childNewDetail, {
						planAmount: unsignedAmount(child.planAmount, locale),
					}),
				};
			}),
			...chg.endedChildren.map((child) => {
				const disp = resolveChildDisp(child);
				return {
					label: disp.label,
					labelLang: disp.labelLang,
					href: resolveHref(child.id),
					detailSegments: renderSegments(chgMode.childEndedDetail, {
						prevAmount: unsignedAmount(child.previousAmount ?? 0, locale),
						planAmount: unsignedAmount(child.planAmount, locale),
					}),
				};
			}),
		];

		changeSection = {
			heading: chgMode.heading,
			available: true,
			unavailableNote: null,
			summarySegments,
			kindsLead: t.change.kindsLead,
			kindMovers,
			childrenLead,
			childMovers,
			shiftsLead: chgMode.shiftsLead,
			childShifts,
		};
	}

	// Part 4: Bridge from income to result (step chart + closed exact table).
	// Annotate visible bridge notes and footnote BEFORE the closed <details> table rows
	// so any term's first occurrence lands in visible prose rather than inside a closed fold.
	const hasInternalCharges = extractInternalCharges(node, col) !== null;
	const internalNoteSegments = hasInternalCharges
		? annotateTextWithTerms(t.bridge.internalNote, explainTracker)
		: undefined;
	const investmentsNoteSegments = investmentsHref
		? annotateTextWithTerms(copy[locale].investments.bridgeNote, explainTracker)
		: undefined;
	const footnoteSegments = annotateTextWithTerms(t.footnoteText, explainTracker);

	const bridgeRows: ExplainBridgeRow[] = data.bridge.rows.map((row) => {
		let label: string;
		let noteSegments: InlineSegment[];
		let subRows: ExplainBridgeRow["subRows"];
		switch (row.kind) {
			case "financial_result": {
				const meta = bridgeMode.rows.financial_result;
				label = meta.label;
				const hasFinancial = data.bridge.interestReceived !== 0 || data.bridge.interestPaid !== 0;
				noteSegments = hasFinancial
					? renderSegments(meta.noteDetail, {
							received: unsignedAmount(data.bridge.interestReceived, locale),
							paid: unsignedAmount(data.bridge.interestPaid, locale),
						})
					: [{ kind: "text", value: meta.noteZero }];
				if (hasFinancial) {
					subRows = [
						{
							kind: "interest_received",
							label: t.bridge.interestReceivedRowLabel,
							amount: signedAmount(data.bridge.interestReceived, locale),
						},
						{
							kind: "interest_paid",
							label: t.bridge.interestPaidRowLabel,
							amount: signedAmount(-data.bridge.interestPaid, locale),
						},
					];
				}
				break;
			}
			case "internal_charges": {
				const meta = bridgeMode.rows.internal_charges;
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
				const meta = bridgeMode.rows[row.kind];
				label = meta.label;
				noteSegments = [{ kind: "text", value: fill(meta.note, { year: fiscalYear }) }];
				break;
			}
		}

		return {
			kind: row.kind,
			label,
			labelSegments: annotateTextWithTerms(label, explainTracker),
			noteSegments: annotateInlineSegments(noteSegments, explainTracker),
			amount: signedAmount(row.amount, locale),
			isSubtotal: row.isSubtotal,
			isTotal: row.isTotal,
			subRows,
		};
	});

	const bridgeExpensesColorSlot: ChartSlot =
		lens === "task" && index && node.kind !== "root" ? nodeColour(index, node.id).slot : "neutral";
	const stepIncome = data.bridge.rows.find((r) => r.kind === "ordinary_income")?.amount ?? 0;
	const stepExpenses = data.bridge.rows.find((r) => r.kind === "ordinary_expenses")?.amount ?? 0;
	const stepFinancial = data.bridge.rows.find((r) => r.kind === "financial_result")?.amount ?? 0;
	const stepInternal = data.bridge.rows.find((r) => r.kind === "internal_charges")?.amount ?? 0;
	const stepResult = data.bridge.rows.find((r) => r.kind === "result")?.amount ?? 0;

	const afterIncome = stepIncome;
	const afterExpenses = afterIncome + stepExpenses;
	const afterFinancial = afterExpenses + stepFinancial;
	const afterInternal = afterFinancial + stepInternal;
	const stepLabels = t.bridge.chartStepLabels;
	const stepData: ExplainBridgeChartStep[] = [
		{
			kind: "ordinary_income",
			label: stepLabels.ordinary_income,
			amount: stepIncome,
			amountShort: signedAmount(stepIncome, locale).short,
			amountExact: signedAmount(stepIncome, locale).exact,
			start: 0,
			end: afterIncome,
			isTotal: false,
		},
		{
			kind: "ordinary_expenses",
			label: stepLabels.ordinary_expenses,
			amount: stepExpenses,
			amountShort: signedAmount(stepExpenses, locale).short,
			amountExact: signedAmount(stepExpenses, locale).exact,
			start: afterIncome,
			end: afterExpenses,
			isTotal: false,
		},
		{
			kind: "financial_result",
			label: stepLabels.financial_result,
			amount: stepFinancial,
			amountShort: signedAmount(stepFinancial, locale).short,
			amountExact: signedAmount(stepFinancial, locale).exact,
			start: afterExpenses,
			end: afterFinancial,
			isTotal: false,
		},
		{
			kind: "internal_charges",
			label: stepLabels.internal_charges,
			amount: stepInternal,
			amountShort: signedAmount(stepInternal, locale).short,
			amountExact: signedAmount(stepInternal, locale).exact,
			start: afterFinancial,
			end: afterInternal,
			isTotal: false,
		},
		{
			kind: "result",
			label: stepLabels.result,
			amount: stepResult,
			amountShort: signedAmount(stepResult, locale).short,
			amountExact: signedAmount(stepResult, locale).exact,
			start: 0,
			end: stepResult,
			isTotal: true,
		},
	];
	const bridgeChart: ExplainBridgeChart = {
		idPrefix: `bridge-chart-${locale}-${fiscalYear}-${node.id}`,
		caption: fill(t.bridge.chartCaption, { year: fiscalYear }),
		altSentence: `${fill(t.bridge.chartAltPrefix, { year: fiscalYear })} ${stepData
			.map((s) => `${s.label} ${s.amountShort}`)
			.join(", ")}.`,
		legendPositive: t.bridge.chartLegendPositive,
		legendNegative: t.bridge.chartLegendNegative,
		textureClass: actual ? "is-actual" : "is-plan",
		textureLegend: actual ? copy[locale].chartTextures.actual : copy[locale].chartTextures.plan,
		expensesColorSlot: bridgeExpensesColorSlot,
		steps: stepData,
	};

	const compositionRoundingNote = data.composition.isRoundingDiff
		? fill(t.composition.roundingDiffNote, {
				kindsTotal: formatEuroExact(data.composition.totalExpenses, locale),
				nodeTotal: formatEuroExact(data.composition.nodeExpenses, locale),
				diff: formatSignedChangeExact(data.composition.roundingDiff, locale),
			})
		: null;

	const bridgeRoundingNote = data.bridge.isRoundingDiff
		? fill(t.bridge.roundingDiffNote, {
				computed: formatSignedChangeExact(data.bridge.computedResult, locale),
				result: formatSignedChangeExact(data.bridge.result, locale),
				diff: formatSignedChangeExact(data.bridge.roundingDiff, locale),
			})
		: null;

	return {
		headingId,
		heading: t.heading,
		composition: isTaskRoot
			? null
			: {
					heading: fill(compMode.heading, { year: fiscalYear }),
					introSegments:
						compositionItems.length > 0
							? renderSegments(compMode.intro, {
									year: fiscalYear,
									total: unsignedAmount(data.composition.totalExpenses, locale),
								})
							: null,
					emptyNote: compositionItems.length === 0 ? fill(compMode.empty, { year: fiscalYear }) : null,
					items: compositionItems,
					zeroOmittedNote,
					roundingDiffNote: compositionRoundingNote,
				},
		coverage: isTaskRoot
			? null
			: {
					heading: covMode.heading,
					summarySegments: annotatedCoverageSummary,
					items: coverageItems,
				},
		change: changeSection,
		bridge: {
			sectionId: t.bridge.sectionId,
			heading: fill(bridgeMode.heading, { year: fiscalYear }),
			regionLabel: fill(t.bridge.regionLabel, { year: fiscalYear }),
			caption: fill(bridgeMode.caption, { year: fiscalYear }),
			tableSummary: t.bridge.tableSummary,
			colStep: t.bridge.colStep,
			colAmount: fill(bridgeMode.colAmount, { year: fiscalYear }),
			totalSrPrefix: t.bridge.totalSrPrefix,
			chart: bridgeChart,
			rows: bridgeRows,
			roundingDiffNote: bridgeRoundingNote,
			internalNote: hasInternalCharges ? t.bridge.internalNote : undefined,
			internalNoteSegments,
			internalGlossaryHref: hasInternalCharges ? glossaryAnchor(locale, "interne-leistungsbeziehungen") : undefined,
			internalGlossaryLabel: hasInternalCharges ? t.bridge.internalGlossaryLink : undefined,
			investmentsNote: investmentsHref ? copy[locale].investments.bridgeNote : undefined,
			investmentsNoteSegments,
			investmentsHref,
			investmentsLinkLabel: investmentsHref
				? fill(copy[locale].investments.bridgeLinkLabel, { year: fiscalYear })
				: undefined,
		},
		footnoteText: t.footnoteText,
		footnoteSegments,
		footnoteLink: t.footnoteLink,
		methodHref: routes.method[locale],
	};
}

/**
 * Build ExplainProps for a year's root page from released annual accounts
 * (`getAccounts.result` + `AccountsSummary.totals`), mapping the overall
 * accounts form rows (feeds 10 / 17 / 21, financial rows 19–20) to the shared
 * result-plan explanation model.
 */
export function prepareAccountsExplainProps(
	accounts: AnnualAccounts,
	summary: AccountsSummary,
	locale: Locale,
	headingId = "explain-heading",
	investmentsHref?: string,
): ExplainProps | null {
	if (accounts.result.length === 0) return null;
	const closingIdx = accounts.columns.findIndex(
		(col) => col.fiscal_year === accounts.fiscal_year && col.role === "actual",
	);
	if (closingIdx === -1) return null;

	const prevIdx = accounts.columns.findIndex(
		(col) => col.fiscal_year === accounts.fiscal_year - 1 && col.role === "actual",
	);

	const figures: ResultFigures[] = [];
	const colIndices: number[] = [];

	if (prevIdx !== -1) {
		let prevIncome = 0;
		let prevExpenses = 0;
		let prevFin = 0;
		let hasPrevIncome = false;
		let hasPrevExpenses = false;
		for (const kind of accounts.result) {
			const amt = prevIdx < kind.amounts.length ? (kind.amounts[prevIdx] ?? null) : null;
			if (amt === null) continue;
			if (kind.feeds === ACCOUNTS_FEEDS_INCOME) {
				prevIncome += amt;
				hasPrevIncome = true;
			} else if (kind.feeds === ACCOUNTS_FEEDS_EXPENSES) {
				prevExpenses += amt;
				hasPrevExpenses = true;
			} else if (kind.feeds === ACCOUNTS_FEEDS_FINANCIAL) {
				prevFin += kind.sign * amt;
			}
		}
		if (hasPrevIncome && hasPrevExpenses) {
			figures.push({
				fiscal_year: accounts.fiscal_year - 1,
				role: "actual",
				income: prevIncome,
				expenses: prevExpenses,
				result: prevIncome - prevExpenses + prevFin,
			});
			colIndices.push(prevIdx);
		}
	}

	figures.push({
		fiscal_year: accounts.fiscal_year,
		role: "actual",
		income: summary.totals.income,
		expenses: summary.totals.expenses,
		result: summary.totals.result,
	});
	colIndices.push(closingIdx);

	const mappedKinds: KindFigures[] = accounts.result.map((kind) => {
		let mappedFeeds = kind.feeds;
		let mappedRow = kind.row;
		if (kind.feeds === ACCOUNTS_FEEDS_INCOME) {
			mappedFeeds = FEEDS_ORDINARY_INCOME;
		} else if (kind.feeds === ACCOUNTS_FEEDS_EXPENSES) {
			mappedFeeds = FEEDS_ORDINARY_EXPENSES;
		} else if (kind.feeds === ACCOUNTS_FEEDS_FINANCIAL) {
			mappedFeeds = FEEDS_FINANCIAL;
			if (kind.row === 19) mappedRow = 20;
			else if (kind.row === 20) mappedRow = 21;
		}
		return {
			row: mappedRow,
			label: kind.label,
			sign: kind.sign,
			feeds: mappedFeeds,
			amounts: colIndices.map((idx) => (idx < kind.amounts.length ? (kind.amounts[idx] ?? null) : null)),
		};
	});

	const syntheticRoot: Node = {
		id: "root",
		parent: null,
		kind: "root",
		label: accounts.area.name,
		code: null,
		unit: null,
		figures,
		kinds: mappedKinds,
	};

	const props = prepareExplainProps(
		syntheticRoot,
		null,
		locale,
		accounts.fiscal_year,
		"task",
		headingId,
		{ fiscalYear: accounts.fiscal_year, role: "actual" },
		"default",
		true,
		investmentsHref,
	);
	if (!props) return null;

	const t = copy[locale].explain;
	const accountsFootTracker = createSectionTermTracker(locale, `exp-acc-foot-${accounts.fiscal_year}`);
	return {
		...props,
		footnoteText: t.accountsFootnoteText,
		footnoteSegments: annotateTextWithTerms(t.accountsFootnoteText, accountsFootTracker),
		bridge: {
			...props.bridge,
			colStep: t.bridge.accountsColStep,
			caption: fill(t.bridge.accountsCaption, { year: accounts.fiscal_year }),
		},
	};
}
