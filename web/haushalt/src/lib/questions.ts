// Pure build-time model builder for `/fragen/` and `/en/questions/` ("Häufige
// Fragen" / "Common questions"). Every figure comes strictly from the active
// release by calling the exact same domain functions as the target pages; no
// figure, year, municipality name, or municipality-specific unit code stands
// in code or copy. Any question whose data the active instance lacks is
// omitted rather than answered empty.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	developmentRoute,
	directoryRoute,
	externalLinks,
	incomeRoute,
	investmentsRoute,
	lensRoute,
	type QuestionId,
	questionAnchor,
	routes,
	statisticsRoute,
	supplementRoute,
	topicRoute,
	urlHost,
	yearRoute,
} from "../i18n/routes.ts";
import type {
	AnnualAccounts,
	Budget,
	Document,
	FinanceStats,
	FiscalYear,
	Node,
	Plan,
	TaxOverview,
	TopicConfig,
	UnitDetail,
} from "./api/index.ts";
import {
	type ColumnRef,
	canonicalYearView,
	getColumnExpensesOrNull,
	getColumnFigure,
	getPlanningYears,
	hasAccountsResult,
	hasPlanActualColumn,
	isAccountsOnlyActual,
	type LensIndex,
	PICTURE_ANCHOR,
	selectOverviewHighlights,
} from "./budget.ts";
import { buildDataGaps, type DataGapItem, findDataGap } from "./data-gaps.ts";
import { prepareDirectory } from "./directory.ts";
import { buildCombinedTaxRates, selectNewestDebtPerResident } from "./finance-stats.ts";
import { extractAccountsFlowData, extractFlowData } from "./flow.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatOrdinal,
	formatShare,
	formatSignedChange,
	formatSignedChangeExact,
} from "./format.ts";
import {
	extractDistrictStateLevies,
	extractIncomeKindsFromAccounts,
	extractIncomeKindsFromNode,
	extractWholeBudgetInterest,
	findDistrictLevyAccount,
	findGeneralFinanceUnits,
	getRootKindAmount,
	TAXES_INCOME_ROW,
} from "./income.ts";
import type { AreaEnglishNames } from "./instance-config.ts";
import { prepareInvestmentUnits, resolveRootFinancial } from "./investments.ts";
import { buildSearchHaystack } from "./search.ts";
import { getLatestSupplement } from "./supplements.ts";
import { fill } from "./text.ts";
import {
	codeMatchesPattern,
	extractNodeFinancialInterest,
	resolvedTopicTotal,
	resolveTopicParts,
	topicDisplayName,
} from "./topics.ts";
import { displayNodeLabel, prepareLevelExplorer } from "./view-helpers.ts";

/** One prepared question-and-answer entry for `/fragen/` or `/en/questions/`. */
export interface QuestionAnswerItem {
	id: QuestionId;
	question: string;
	/** Primary headline figure (with year and status) or honest-no status line. */
	figure: string;
	/** Exact euro tooltip text when `figure` uses compact short amounts. */
	figureTitle?: string;
	/** One or two plain sentences (no filler, under 20 words each). */
	body: string;
	/** Single destination link for this answer. */
	link: {
		href: string;
		label: string;
		external?: boolean;
	};
}

/** Complete build-time model for `/fragen/` and `/en/questions/`. */
export interface QuestionsPageModel {
	municipality: string;
	introSentences: readonly string[];
	items: readonly QuestionAnswerItem[];
	dataGaps: readonly DataGapItem[];
}

/** One searchable question shortcut shown in `/verzeichnis/` when searching non-unit words. */
export interface DirectoryQuestionShortcut {
	id: QuestionId;
	question: string;
	figure: string;
	href: string;
	searchText: string;
}

export interface PrepareQuestionsInput {
	locale: Locale;
	budget: Budget;
	documents: readonly Document[];
	featuredPlan: Plan;
	featuredTaskIndex: LensIndex | null;
	featuredDeptIndex?: LensIndex | null;
	featuredAccounts: AnnualAccounts | null;
	generalFinanceDetails: ReadonlyMap<string, UnitDetail>;
	financeStats: FinanceStats | null;
	topics: readonly TopicConfig[];
	taxOverview: TaxOverview | null;
	areasEn?: AreaEnglishNames | null;
	/** Optional newest supplemented plan summary + its plan & lens if different from `featuredYear`. */
	supplementedYear?: {
		fiscalYear: FiscalYear;
		plan: Plan;
		taskIndex: LensIndex | null;
	} | null;
}

// Standard state product-framework area/group prefixes (precedent: TAX_TRANSFER_CODE_PREFIX in income.ts).
// Contains no municipal 4-segment unit codes.
const ADMIN_AREA_CODE = "1";
const CHILDCARE_PREFIXES = ["3.6.5"] as const;
const SCHOOLS_PREFIXES = ["2.1", "2.2", "2.4"] as const;
const FIRE_PREFIXES = ["1.2.6"] as const;
const ROADS_PREFIXES = ["5.4.1"] as const;
const SPORT_PREFIXES = ["4.2.1"] as const;
const CULTURE_PREFIXES = ["2.6", "2.7", "2.8"] as const;

function resolveStatusText(
	fy: FiscalYear,
	planSummary: Budget["plans"][number] | undefined,
	locale: Locale,
	forcePlanBasis = false,
): string {
	const q = copy[locale].questions;
	if (!forcePlanBasis && (hasAccountsResult(fy) || hasPlanActualColumn(fy))) {
		return q.statusActual;
	}
	const suppNum =
		fy.best.supplement ??
		fy.best.totals.replaced?.supplement ??
		getLatestSupplement(planSummary?.supplements)?.number ??
		null;
	if (suppNum !== null && suppNum >= 1 && fy.status === "plan") {
		return fill(q.statusPlanWithSupplement, { ordinal: formatOrdinal(suppNum, locale) });
	}
	return q.statusPlanned;
}

function findTopicMatchingCodes(topics: readonly TopicConfig[], prefixes: readonly string[]): TopicConfig | null {
	for (const topic of topics) {
		if (topic.measure !== "expenses") continue;
		if (prefixes.some((prefix) => topic.codes.some((c) => codeMatchesPattern(c, prefix)))) {
			return topic;
		}
	}
	return null;
}

function sumTaskNodesByPrefixes(
	index: LensIndex | null,
	col: ColumnRef,
	prefixes: readonly string[],
): { expenses: number; income: number; primaryNode: Node | null } | null {
	if (!index) return null;
	// Match top-most nodes matching any prefix without double-counting descendants.
	const matched: Node[] = [];
	const visit = (node: Node): void => {
		const code = node.code ?? node.unit?.code ?? null;
		if (node.kind !== "root" && code && prefixes.some((p) => codeMatchesPattern(code, p))) {
			matched.push(node);
			return;
		}
		for (const child of index.childrenByParent.get(node.id) ?? []) {
			visit(child);
		}
	};
	visit(index.root);
	if (matched.length === 0) return null;
	let expenses = 0;
	let income = 0;
	let hasAny = false;
	let primaryNode: Node | null = null;
	let primaryExp = -1;
	for (const node of matched) {
		const fig = getColumnFigure(node.figures, col);
		if (!fig || (fig.expenses === null && fig.income === null)) continue;
		const e = fig.expenses ?? 0;
		const i = fig.income ?? 0;
		expenses += e;
		income += i;
		hasAny = true;
		if (e > primaryExp) {
			primaryExp = e;
			primaryNode = node;
		}
	}
	return hasAny ? { expenses, income, primaryNode } : null;
}

/**
 * Build the ordered list of up to 14 citizen questions and answers from the
 * active release. Every figure is computed through the same helpers as the
 * destination pages; questions without backing data in the instance are
 * omitted cleanly.
 */
export function prepareQuestionsPageModel(input: PrepareQuestionsInput): QuestionsPageModel {
	const {
		locale,
		budget,
		documents,
		featuredPlan,
		featuredTaskIndex,
		featuredDeptIndex,
		featuredAccounts,
		generalFinanceDetails,
		financeStats,
		topics,
		taxOverview,
		areasEn,
		supplementedYear,
	} = input;

	const t = copy[locale];
	const q = t.questions;
	const ts = t.totalsStrip;
	const municipality = budget.area.name;

	const dataGaps = buildDataGaps({ documents, financeStats, locale });
	const reservesGap = findDataGap(dataGaps, "reserves");
	const staffGap = findDataGap(dataGaps, "staff-plan");
	const worksGap = findDataGap(dataGaps, "municipal-works");
	const comparisonGap = findDataGap(dataGaps, "municipality-comparison");
	const reasonsGap = findDataGap(dataGaps, "reasons-for-changes");

	const highlights = selectOverviewHighlights(budget);
	const featured = highlights.featuredYear;
	const planByYear = new Map(budget.plans.map((p) => [p.plan_year, p]));
	const featuredPlanSummary = planByYear.get(featured.best.plan_year);
	const featuredUseAccounts = hasAccountsResult(featured);
	const featuredPartsActual = hasPlanActualColumn(featured);
	const featuredCol: ColumnRef = { fiscalYear: featured.fiscal_year, role: featured.best.role };
	const featuredHeroTotals = featuredUseAccounts ? (featured.accounts?.totals ?? null) : featured.best.totals;
	const featuredHeroStatus = resolveStatusText(featured, featuredPlanSummary, locale, false);
	const featuredPartsStatus = resolveStatusText(featured, featuredPlanSummary, locale, !featuredPartsActual);

	const items: QuestionAnswerItem[] = [];

	// --- Q1: What is a municipal budget – and what does "deficit" mean? ---
	if (featuredHeroTotals && featuredHeroTotals.result !== null) {
		const res = featuredHeroTotals.result;
		const word = res < 0 ? ts.resultDeficit : res > 0 ? ts.resultSurplus : ts.resultBalanced;
		const body = res < 0 ? q.q1.bodyDeficit : res > 0 ? q.q1.bodySurplus : q.q1.bodyBalanced;
		items.push({
			id: "haushalt-fehlbetrag",
			question: q.q1.question,
			figure: fill(q.q1.figure, {
				year: featured.fiscal_year,
				status: featuredHeroStatus,
				result: formatSignedChange(res, locale),
				word,
			}),
			figureTitle: fill(q.q1.figure, {
				year: featured.fiscal_year,
				status: featuredHeroStatus,
				result: formatSignedChangeExact(res, locale),
				word,
			}),
			body,
			link: {
				href: yearRoute(locale, featured.fiscal_year, "default"),
				label: fill(q.q1.linkLabel, { year: featured.fiscal_year }),
			},
		});
	}

	// --- Q2: How high is debt – and is new debt being added? ---
	const newestDebt = selectNewestDebtPerResident(financeStats, locale);
	const featuredFinancial = resolveRootFinancial(featured, "default", featuredTaskIndex?.root ?? null, featuredCol);
	const borrowing = featuredFinancial.figures?.borrowing ?? null;
	const repayment = featuredFinancial.figures?.repayment ?? null;
	if (newestDebt || borrowing !== null || repayment !== null) {
		let figure: string;
		let figureTitle: string | undefined;
		let body: string;
		if (newestDebt) {
			figure = newestDebt.totalFormatted
				? fill(q.q2.figureWithTotal, {
						debtYear: newestDebt.fiscalYear,
						statsStatus: q.statusStatsActual,
						total: newestDebt.totalFormatted,
						perResident: newestDebt.formattedWithUnit,
					})
				: fill(q.q2.figurePerResidentOnly, {
						debtYear: newestDebt.fiscalYear,
						statsStatus: q.statusStatsActual,
						perResident: newestDebt.formattedWithUnit,
					});
			figureTitle = newestDebt.totalExact
				? fill(q.q2.figureWithTotal, {
						debtYear: newestDebt.fiscalYear,
						statsStatus: q.statusStatsActual,
						total: newestDebt.totalExact,
						perResident: newestDebt.exactWithUnit,
					})
				: newestDebt.exactWithUnit;
			body =
				borrowing !== null && repayment !== null
					? fill(q.q2.bodyWithLoans, {
							planYear: featured.fiscal_year,
							municipality,
							borrowing: formatEuroShort(borrowing, locale),
							repayment: formatEuroShort(repayment, locale),
						})
					: q.q2.bodyDebtOnly;
		} else {
			figure = fill(q.q2.figureLoansOnly, {
				planYear: featured.fiscal_year,
				planStatus: featuredHeroStatus,
				borrowing: formatEuroShort(borrowing ?? 0, locale),
			});
			figureTitle = fill(q.q2.figureLoansOnly, {
				planYear: featured.fiscal_year,
				planStatus: featuredHeroStatus,
				borrowing: formatEuroExact(borrowing ?? 0, locale),
			});
			body = q.q2.bodyLoansOnly;
		}
		items.push({
			id: "schulden",
			question: fill(q.q2.question, { municipality }),
			figure,
			figureTitle,
			body,
			link: financeStats
				? {
						href: `${developmentRoute(locale)}#schulden`,
						label: q.q2.linkDevelopment,
					}
				: {
						href: investmentsRoute(locale, featured.fiscal_year, "default"),
						label: fill(q.q2.linkInvestments, { year: featured.fiscal_year }),
					},
		});
	}

	// --- Q3: Where does my tax euro go? ---
	// Compute taxes amount and share through the exact flow helper rendered at `/{year}/#geldfluss`
	// so both amount and share match the linked target verbatim (falling back to `/{year}/einnahmen/`).
	const flowResult =
		featuredUseAccounts && featuredAccounts && featured.accounts
			? extractAccountsFlowData(featuredAccounts, featured.accounts)
			: featuredTaskIndex
				? extractFlowData(featuredTaskIndex, featuredCol)
				: null;
	const flowTaxesItem = flowResult?.ok
		? (flowResult.data.leftItems.find((item) => item.row === TAXES_INCOME_ROW) ?? null)
		: null;
	if (flowResult?.ok && flowTaxesItem && flowTaxesItem.amount > 0 && flowResult.data.sideTotal > 0) {
		const share = formatShare(flowTaxesItem.amount / flowResult.data.sideTotal, locale);
		items.push({
			id: "steuer-euro",
			question: q.q3.question,
			figure: fill(q.q3.figureFlow, {
				year: featured.fiscal_year,
				status: featuredHeroStatus,
				amount: formatEuroShort(flowTaxesItem.amount, locale),
				share,
			}),
			figureTitle: fill(q.q3.figureFlow, {
				year: featured.fiscal_year,
				status: featuredHeroStatus,
				amount: formatEuroExact(flowTaxesItem.amount, locale),
				share,
			}),
			body: q.q3.body,
			link: {
				href: `${yearRoute(locale, featured.fiscal_year, "default")}#${t.flow.sectionId}`,
				label: fill(q.q3.linkFlow, { year: featured.fiscal_year }),
			},
		});
	} else {
		const incomeKinds =
			featuredUseAccounts && featuredAccounts && featured.accounts
				? extractIncomeKindsFromAccounts(featuredAccounts, featured.accounts.totals.income)
				: featuredTaskIndex
					? extractIncomeKindsFromNode(featuredTaskIndex.root, featuredCol)
					: null;
		const taxesKind = incomeKinds?.items.find((item) => item.row === TAXES_INCOME_ROW) ?? null;
		const totalIncome = incomeKinds ? (incomeKinds.printedTotal ?? incomeKinds.totalReported) : null;
		if (taxesKind && taxesKind.amount !== null && taxesKind.amount > 0 && totalIncome !== null && totalIncome > 0) {
			const share = formatShare(taxesKind.amount / totalIncome, locale);
			const rootIncomeView = canonicalYearView(featured, "default", "root");
			items.push({
				id: "steuer-euro",
				question: q.q3.question,
				figure: fill(q.q3.figureIncome, {
					year: featured.fiscal_year,
					status: featuredHeroStatus,
					amount: formatEuroShort(taxesKind.amount, locale),
					share,
				}),
				figureTitle: fill(q.q3.figureIncome, {
					year: featured.fiscal_year,
					status: featuredHeroStatus,
					amount: formatEuroExact(taxesKind.amount, locale),
					share,
				}),
				body: q.q3.body,
				link: {
					href: incomeRoute(locale, featured.fiscal_year, rootIncomeView),
					label: fill(q.q3.linkIncome, { year: featured.fiscal_year }),
				},
			});
		}
	}

	// --- Q4: Why is there a supplementary budget – and what changed? (Omitted if none) ---
	const suppTarget =
		supplementedYear ??
		((featuredPlan.supplements?.length ?? 0) > 0
			? { fiscalYear: featured, plan: featuredPlan, taskIndex: featuredTaskIndex }
			: null);
	if (suppTarget && (suppTarget.plan.supplements?.length ?? 0) > 0) {
		const latestSupp = getLatestSupplement(suppTarget.plan.supplements);
		const ordinal = formatOrdinal(latestSupp?.number ?? 1, locale);
		const suppTotals = suppTarget.fiscalYear.best.totals;
		const suppCol: ColumnRef = {
			fiscalYear: suppTarget.fiscalYear.fiscal_year,
			role: suppTarget.fiscalYear.best.role,
		};
		const suppFin = resolveRootFinancial(
			suppTarget.fiscalYear,
			"default",
			suppTarget.taskIndex?.root ?? null,
			suppCol,
		).figures;
		const resAfter = suppTotals.result;
		const resBefore = suppTotals.replaced?.result ?? null;
		const resChanged = resAfter !== null && resBefore !== null && resAfter !== resBefore;
		const invAfter = suppFin?.investing_out ?? null;
		const invBefore = suppFin?.replaced?.investing_out ?? null;
		const invChanged = invAfter !== null && invBefore !== null && invAfter !== invBefore;

		if (resChanged || invChanged) {
			// Match `buildComparisonRow` on `/{year}/nachtrag/`, which prints exact whole euros.
			const figure = resChanged
				? fill(q.q4.figureResult, {
						ordinal,
						year: suppTarget.fiscalYear.fiscal_year,
						after: formatSignedChangeExact(resAfter, locale),
						before: formatSignedChangeExact(resBefore, locale),
					})
				: fill(q.q4.figureInvestments, {
						ordinal,
						year: suppTarget.fiscalYear.fiscal_year,
						after: formatEuroExact(invAfter as number, locale),
						before: formatEuroExact(invBefore as number, locale),
					});
			const body =
				resChanged && invChanged
					? fill(q.q4.bodyWithInvestments, {
							beforeInv: formatEuroExact(invBefore as number, locale),
							afterInv: formatEuroExact(invAfter as number, locale),
							reasonsGap: reasonsGap.sentence,
						})
					: fill(q.q4.bodyResultOnly, { reasonsGap: reasonsGap.sentence });
			items.push({
				id: "nachtrag",
				question: q.q4.question,
				figure,
				body,
				link: {
					href: supplementRoute(locale, suppTarget.fiscalYear.fiscal_year),
					label: fill(q.q4.linkLabel, { ordinal, year: suppTarget.fiscalYear.fiscal_year }),
				},
			});
		}
	}

	// --- Q5: What does the municipality spend the most money on? ---
	if (featuredTaskIndex) {
		const explorer = prepareLevelExplorer(
			featuredTaskIndex,
			featuredTaskIndex.root,
			locale,
			featured.fiscal_year,
			"task",
			featuredCol,
			"default",
			featuredPartsActual,
			undefined,
			"default",
			null,
			areasEn,
		);
		const topRows = explorer.rows.filter((r) => r.share > 0).slice(0, 3);
		const rootExp = getColumnExpensesOrNull(featuredTaskIndex.root, featuredCol);
		if (topRows.length > 0 && rootExp !== null && rootExp > 0) {
			const topSum = topRows.reduce((acc, r) => {
				const child = featuredTaskIndex.byId.get(r.id);
				const val = child ? (getColumnExpensesOrNull(child, featuredCol) ?? 0) : 0;
				return acc + val;
			}, 0);
			const topList = topRows.map((r) => `${r.label} (${r.amountShort})`).join(", ");
			const topListExact = topRows.map((r) => `${r.label} (${r.amountExact})`).join(", ");
			items.push({
				id: "groesste-ausgaben",
				question: fill(q.q5.question, { municipality }),
				figure: fill(q.q5.figure, {
					year: featured.fiscal_year,
					status: featuredPartsStatus,
					topList,
				}),
				figureTitle: fill(q.q5.figure, {
					year: featured.fiscal_year,
					status: featuredPartsStatus,
					topList: topListExact,
				}),
				body: fill(q.q5.body, {
					share: formatShare(topSum / rootExp, locale),
					total: formatEuroShort(rootExp, locale),
				}),
				link: {
					href: yearRoute(locale, featured.fiscal_year, "default"),
					label: fill(q.q5.linkLabel, { year: featured.fiscal_year }),
				},
			});
		}
	}

	// --- Q6: Childcare and schools – costs and municipal subsidy ---
	if (featuredTaskIndex) {
		const resolveTaskAreaSummary = (
			prefixes: readonly string[],
		): {
			name: string;
			expenses: number;
			income: number;
			subsidy: number;
			href: string;
			isTopic: boolean;
		} | null => {
			const topic = findTopicMatchingCodes(topics, prefixes);
			if (topic) {
				const resolved = resolveTopicParts(topic, featuredTaskIndex, featuredCol);
				const exp = resolvedTopicTotal(resolved);
				if (exp !== null && exp > 0 && resolved.totalIncome !== null && resolved.totalSubsidy !== null) {
					return {
						name: topicDisplayName(topic, locale),
						expenses: exp,
						income: resolved.totalIncome,
						subsidy: resolved.totalSubsidy,
						href: topicRoute(locale, featured.fiscal_year, topic.id),
						isTopic: true,
					};
				}
			}
			const fallback = sumTaskNodesByPrefixes(featuredTaskIndex, featuredCol, prefixes);
			if (fallback && fallback.expenses > 0 && fallback.primaryNode) {
				const disp = displayNodeLabel(fallback.primaryNode, locale, featuredTaskIndex, areasEn);
				return {
					name: disp.baseLabel ?? disp.label,
					expenses: fallback.expenses,
					income: fallback.income,
					subsidy: fallback.expenses - fallback.income,
					href: `${lensRoute(locale, featured.fiscal_year, "task", fallback.primaryNode.id, "default")}#${PICTURE_ANCHOR}`,
					isTopic: false,
				};
			}
			return null;
		};

		const childcare = resolveTaskAreaSummary(CHILDCARE_PREFIXES);
		const schools = resolveTaskAreaSummary(SCHOOLS_PREFIXES);
		const primary = childcare ?? schools;
		const secondary = childcare && schools ? schools : null;
		if (primary) {
			const figure = primary.isTopic
				? fill(q.q6.figureTopic, {
						year: featured.fiscal_year,
						status: featuredPartsStatus,
						name: primary.name,
						exp: formatEuroShort(primary.expenses, locale),
						sub: formatEuroShort(primary.subsidy, locale),
					})
				: fill(q.q6.figureTask, {
						year: featured.fiscal_year,
						status: featuredPartsStatus,
						name: primary.name,
						exp: formatEuroShort(primary.expenses, locale),
					});
			const figureTitle = primary.isTopic
				? fill(q.q6.figureTopic, {
						year: featured.fiscal_year,
						status: featuredPartsStatus,
						name: primary.name,
						exp: formatEuroExact(primary.expenses, locale),
						sub: formatEuroExact(primary.subsidy, locale),
					})
				: fill(q.q6.figureTask, {
						year: featured.fiscal_year,
						status: featuredPartsStatus,
						name: primary.name,
						exp: formatEuroExact(primary.expenses, locale),
					});
			const body = secondary
				? fill(q.q6.bodyWithOther, {
						inc: formatEuroShort(primary.income, locale),
						municipality,
						otherName: secondary.name,
					})
				: fill(q.q6.bodySingle, {
						inc: formatEuroShort(primary.income, locale),
						municipality,
					});
			items.push({
				id: "kitas-schulen",
				question: fill(q.q6.question, { municipality }),
				figure,
				figureTitle,
				body,
				link: {
					href: primary.href,
					label: fill(primary.isTopic ? q.q6.linkTopic : q.q6.linkTask, {
						name: primary.name,
						year: featured.fiscal_year,
					}),
				},
			});
		}
	}

	// --- Q7: Planned building projects and investments ---
	const investingOut = featuredFinancial.figures?.investing_out ?? null;
	if (investingOut !== null) {
		const invUnits = featuredTaskIndex
			? prepareInvestmentUnits({
					index: featuredTaskIndex,
					col: featuredCol,
					fiscalYear: featured.fiscal_year,
					sourcePlanYear: featured.best.plan_year,
					unitView: "default",
					pageTotal: investingOut,
					isAccountsFallback: false,
					isProvisionalPlan: featuredPartsActual,
					locale,
					areasEn: areasEn ?? undefined,
				})
			: null;
		const projectCount = invUnits ? invUnits.major.length + invUnits.minor.length : 0;
		const planningYears = getPlanningYears(budget);
		const nextPlanning = planningYears[0] ?? null;
		const nextPlanningFin = nextPlanning
			? (featuredTaskIndex?.root.financial?.find(
					(f) => f.fiscal_year === nextPlanning.fiscal_year && f.role === nextPlanning.best.role,
				) ?? null)
			: null;
		const nextPlanningInv = nextPlanningFin?.investing_out ?? null;

		items.push({
			id: "investitionen",
			question: q.q7.question,
			figure:
				projectCount > 0
					? fill(q.q7.figureWithCount, {
							year: featured.fiscal_year,
							status: featuredHeroStatus,
							amount: formatEuroShort(investingOut, locale),
							count: projectCount,
						})
					: fill(q.q7.figureNoCount, {
							year: featured.fiscal_year,
							status: featuredHeroStatus,
							amount: formatEuroShort(investingOut, locale),
						}),
			figureTitle:
				projectCount > 0
					? fill(q.q7.figureWithCount, {
							year: featured.fiscal_year,
							status: featuredHeroStatus,
							amount: formatEuroExact(investingOut, locale),
							count: projectCount,
						})
					: fill(q.q7.figureNoCount, {
							year: featured.fiscal_year,
							status: featuredHeroStatus,
							amount: formatEuroExact(investingOut, locale),
						}),
			body:
				nextPlanning && nextPlanningInv !== null && nextPlanningInv > 0
					? fill(q.q7.bodyWithNextPlanning, {
							nextYear: nextPlanning.fiscal_year,
							nextAmount: formatEuroShort(nextPlanningInv, locale),
						})
					: q.q7.bodySimple,
			link: {
				href: investmentsRoute(locale, featured.fiscal_year, "default"),
				label: fill(q.q7.linkLabel, { year: featured.fiscal_year }),
			},
		});
	}

	// --- Q8: Property tax and current tax assessment rates (Omitted if no tax rates) ---
	const taxRates = financeStats ? buildCombinedTaxRates(financeStats, locale) : null;
	if (taxRates && taxRates.tableRows.length > 0) {
		const latestRow = taxRates.tableRows[taxRates.tableRows.length - 1];
		const propBIdx = taxRates.series.findIndex((s) => /property_tax_b|grundsteuer_b/i.test(s.code));
		const tradeIdx = taxRates.series.findIndex((s) => /trade_tax|gewerbesteuer/i.test(s.code));
		const propBVal = propBIdx >= 0 ? latestRow.values[propBIdx] : null;
		const tradeVal = tradeIdx >= 0 ? latestRow.values[tradeIdx] : null;
		const sourceWord = latestRow.sourceKind === "bylaw" ? q.statusTaxRatesBylaw : q.statusTaxRatesStats;

		const firstSeries = propBVal ? { label: taxRates.series[propBIdx].label, val: propBVal } : null;
		const secondSeries = tradeVal ? { label: taxRates.series[tradeIdx].label, val: tradeVal } : null;
		const chosenFirst = firstSeries ?? secondSeries;
		const chosenSecond = firstSeries && secondSeries ? secondSeries : null;

		if (chosenFirst) {
			items.push({
				id: "grundsteuer-hebesaetze",
				question: q.q8.question,
				figure: chosenSecond
					? fill(q.q8.figureTwo, {
							year: latestRow.year,
							source: sourceWord,
							labelA: chosenFirst.label,
							rateA: chosenFirst.val.display,
							labelB: chosenSecond.label,
							rateB: chosenSecond.val.display,
						})
					: fill(q.q8.figureOne, {
							year: latestRow.year,
							source: sourceWord,
							labelA: chosenFirst.label,
							rateA: chosenFirst.val.display,
						}),
				body: q.q8.body,
				link: {
					href: `${developmentRoute(locale)}#steuersaetze`,
					label: q.q8.linkLabel,
				},
			});
		}
	}

	// --- Q9: Money flowing to district, state and banks (levies & interest) ---
	if (featuredTaskIndex) {
		const gfUnits = findGeneralFinanceUnits(featuredTaskIndex);
		const yearTaxes = getRootKindAmount(featuredTaskIndex.root, TAXES_INCOME_ROW, featuredCol);
		const wholeInterest = extractWholeBudgetInterest(featuredTaskIndex, gfUnits.financeUnits, featuredCol);
		const levies =
			gfUnits.allUnits.length > 0
				? extractDistrictStateLevies(
						gfUnits.taxTransferUnits,
						gfUnits.financeUnits,
						generalFinanceDetails,
						featuredCol,
						yearTaxes,
						wholeInterest,
						taxOverview,
					)
				: null;
		const districtLevy = findDistrictLevyAccount(levies);
		const levyAmount =
			districtLevy?.amount ?? levies?.transfers.accountsSum ?? levies?.transfers.printedUnitsRowSum ?? null;
		const levyLabel = districtLevy ? q.q9.levyLabelDistrict : q.q9.levyLabelAll;
		const rootInterest = extractNodeFinancialInterest(featuredTaskIndex.root, featuredCol);
		const interestPaid = levies?.interest.accountsSum ?? rootInterest.paid;
		const hasLevy = levyAmount !== null && levyAmount > 0;
		const hasInterest = interestPaid !== null && interestPaid > 0;
		const rootIncomeView = canonicalYearView(featured, "default", "root");
		const hasIncomeLeviesSection = levies !== null && !isAccountsOnlyActual(featured);

		if (hasIncomeLeviesSection && (hasLevy || hasInterest)) {
			const figure =
				hasLevy && hasInterest
					? fill(q.q9.figureBoth, {
							year: featured.fiscal_year,
							status: featuredPartsStatus,
							levyLabel,
							levy: formatEuroShort(levyAmount, locale),
							interest: formatEuroShort(interestPaid, locale),
						})
					: hasLevy
						? fill(q.q9.figureLevyOnly, {
								year: featured.fiscal_year,
								status: featuredPartsStatus,
								levyLabel,
								levy: formatEuroShort(levyAmount, locale),
							})
						: fill(q.q9.figureInterestOnly, {
								year: featured.fiscal_year,
								status: featuredPartsStatus,
								interest: formatEuroShort(interestPaid as number, locale),
							});
			const figureTitle =
				hasLevy && hasInterest
					? fill(q.q9.figureBoth, {
							year: featured.fiscal_year,
							status: featuredPartsStatus,
							levyLabel,
							levy: formatEuroExact(levyAmount, locale),
							interest: formatEuroExact(interestPaid, locale),
						})
					: hasLevy
						? fill(q.q9.figureLevyOnly, {
								year: featured.fiscal_year,
								status: featuredPartsStatus,
								levyLabel,
								levy: formatEuroExact(levyAmount, locale),
							})
						: fill(q.q9.figureInterestOnly, {
								year: featured.fiscal_year,
								status: featuredPartsStatus,
								interest: formatEuroExact(interestPaid as number, locale),
							});
			items.push({
				id: "kreis-land-zinsen",
				question: q.q9.question,
				figure,
				figureTitle,
				body: q.q9.bodyIncome,
				link: {
					href: `${incomeRoute(locale, featured.fiscal_year, rootIncomeView)}#${t.income.levies.sectionId}`,
					label: fill(q.q9.linkIncome, { year: featured.fiscal_year }),
				},
			});
		} else if (hasLevy && financeStats) {
			items.push({
				id: "kreis-land-zinsen",
				question: q.q9.question,
				figure: fill(q.q9.figureLevyOnly, {
					year: featured.fiscal_year,
					status: featuredPartsStatus,
					levyLabel,
					levy: formatEuroShort(levyAmount, locale),
				}),
				figureTitle: fill(q.q9.figureLevyOnly, {
					year: featured.fiscal_year,
					status: featuredPartsStatus,
					levyLabel,
					levy: formatEuroExact(levyAmount, locale),
				}),
				body: q.q9.bodyDevelopment,
				link: {
					href: `${developmentRoute(locale)}#kreis-und-land`,
					label: q.q9.linkDevelopment,
				},
			});
		}
	}

	// --- Q10: Administration, staff and local council ---
	// Uses area 1's own printed expenses and whole-budget share (rendered verbatim on `/{year}/aufgabe/area-1/#bild`),
	// avoiding ad-hoc root-kind sums and hard-coded municipal unit codes.
	if (featuredTaskIndex) {
		const rootExp = getColumnExpensesOrNull(featuredTaskIndex.root, featuredCol);
		const adminArea =
			(featuredTaskIndex.childrenByParent.get(featuredTaskIndex.root.id) ?? []).find(
				(n) => n.kind === "area" && n.code?.trim() === ADMIN_AREA_CODE,
			) ?? null;
		const adminExp = adminArea ? getColumnExpensesOrNull(adminArea, featuredCol) : null;
		const adminDisp = adminArea ? displayNodeLabel(adminArea, locale, featuredTaskIndex, areasEn) : null;

		if (adminArea && adminExp !== null && adminExp > 0) {
			const adminLabel = adminDisp?.baseLabel ?? adminDisp?.label ?? "";
			const hasShare = rootExp !== null && rootExp > 0;
			const figure = hasShare
				? fill(q.q10.figureArea, {
						year: featured.fiscal_year,
						status: featuredPartsStatus,
						adminLabel,
						admin: formatEuroShort(adminExp, locale),
						share: formatShare(adminExp / rootExp, locale),
					})
				: fill(q.q10.figureAreaNoShare, {
						year: featured.fiscal_year,
						status: featuredPartsStatus,
						adminLabel,
						admin: formatEuroShort(adminExp, locale),
					});
			const figureTitle = hasShare
				? fill(q.q10.figureArea, {
						year: featured.fiscal_year,
						status: featuredPartsStatus,
						adminLabel,
						admin: formatEuroExact(adminExp, locale),
						share: formatShare(adminExp / rootExp, locale),
					})
				: fill(q.q10.figureAreaNoShare, {
						year: featured.fiscal_year,
						status: featuredPartsStatus,
						adminLabel,
						admin: formatEuroExact(adminExp, locale),
					});
			items.push({
				id: "verwaltung-personal",
				question: q.q10.question,
				figure,
				figureTitle,
				body: fill(q.q10.bodyArea, { staffGap: staffGap.sentence }),
				link: {
					href: `${lensRoute(locale, featured.fiscal_year, "task", adminArea.id, "default")}#${PICTURE_ANCHOR}`,
					label: fill(q.q10.linkArea, {
						areaName: adminLabel,
						year: featured.fiscal_year,
					}),
				},
			});
		}
	}

	// --- Q11: Fire brigade, roads, sport and culture ---
	// Pulls each figure strictly from rows rendered by `prepareDirectory` on `/{year}/verzeichnis/`
	// (either a curated topic row or a single directory entry — never an ad-hoc sum absent from the target page).
	if (featuredTaskIndex) {
		const directory = prepareDirectory({
			taskIndex: featuredTaskIndex,
			deptIndex: featuredDeptIndex ?? null,
			col: featuredCol,
			fiscalYear: featured.fiscal_year,
			locale,
			topics,
			areasEn,
			taxOverview,
		});
		const allDirEntries = directory.groups.flatMap((g) => g.entries);
		const usedIds = new Set<string>();

		const resolveDirectoryRow = (
			prefixes: readonly string[],
		): { label: string; short: string; exact: string } | null => {
			// Prefer a matching curated expense topic rendered in the directory's topics block.
			const matchedTopicCfg = findTopicMatchingCodes(topics, prefixes);
			if (matchedTopicCfg) {
				const dirTopic = directory.topics.find(
					(dt) => dt.id === matchedTopicCfg.id && dt.amount !== null && dt.amount > 0 && dt.amountShort,
				);
				if (dirTopic?.amountShort && !usedIds.has(`topic:${dirTopic.id}`)) {
					usedIds.add(`topic:${dirTopic.id}`);
					return {
						label: dirTopic.name,
						short: dirTopic.amountShort,
						exact: dirTopic.amountExact ?? dirTopic.amountShort,
					};
				}
			}
			// Otherwise pick the largest single matching directory entry (never sum across rows).
			let best: (typeof allDirEntries)[number] | null = null;
			for (const entry of allDirEntries) {
				if (usedIds.has(entry.id) || entry.moved) continue;
				if (!entry.code || entry.amount === null || entry.amount <= 0 || !entry.amountShort) continue;
				if (!prefixes.some((p) => codeMatchesPattern(entry.code as string, p))) continue;
				if (!best || entry.amount > (best.amount ?? -1)) {
					best = entry;
				}
			}
			if (best?.amountShort) {
				usedIds.add(best.id);
				return {
					label: best.label,
					short: best.amountShort,
					exact: best.amountExact ?? best.amountShort,
				};
			}
			return null;
		};

		const picked = [FIRE_PREFIXES, ROADS_PREFIXES, SPORT_PREFIXES, CULTURE_PREFIXES]
			.map((prefixes) => resolveDirectoryRow(prefixes))
			.filter((item): item is NonNullable<typeof item> => item !== null);

		if (picked.length > 0) {
			const shortParts = picked.map((p) => fill(q.q11.partItem, { label: p.label, amount: p.short }));
			const exactParts = picked.map((p) => fill(q.q11.partItem, { label: p.label, amount: p.exact }));
			items.push({
				id: "feuerwehr-strassen-sport-kultur",
				question: fill(q.q11.question, { municipality }),
				figure: fill(q.q11.figure, {
					year: featured.fiscal_year,
					status: featuredPartsStatus,
					parts: shortParts.join(", "),
				}),
				figureTitle: fill(q.q11.figure, {
					year: featured.fiscal_year,
					status: featuredPartsStatus,
					parts: exactParts.join(", "),
				}),
				body: q.q11.body,
				link: {
					href: directoryRoute(locale, featured.fiscal_year),
					label: q.q11.linkLabel,
				},
			});
		}
	}

	// --- Q12: Reserves and municipal works (Honest no, shared source) ---
	items.push({
		id: "ruecklagen-gemeindewerke",
		question: fill(q.q12.question, { municipality }),
		figure: q.notInPortalLabel,
		body: fill(q.q12.body, {
			reservesGap: reservesGap.sentence,
			worksGap: worksGap.sentence,
		}),
		link: reservesGap.link ?? {
			href: routes.data[locale],
			label: t.dataGaps.documentsLinkLabel,
		},
	});

	// --- Q13: Comparison with other municipalities (Honest no, shared source) ---
	items.push({
		id: "gemeindevergleich",
		question: fill(q.q13.question, { municipality }),
		figure: q.notInPortalLabel,
		body: financeStats
			? fill(q.q13.bodyWithStats, { comparisonGap: comparisonGap.sentence, municipality })
			: fill(q.q13.bodyNoStats, { comparisonGap: comparisonGap.sentence }),
		link:
			comparisonGap.link ??
			(financeStats
				? { href: statisticsRoute(locale), label: q.q13.linkStats }
				: { href: routes.method[locale], label: q.q13.linkMethod }),
	});

	// --- Q14: Report mistakes or have a say ---
	const feedbackUrl = externalLinks.feedback[locale];
	items.push({
		id: "fehler-mitreden",
		question: q.q14.question,
		figure: q.independentLabel,
		body: fill(q.q14.body, { municipality }),
		link: {
			href: feedbackUrl,
			label: fill(t.prototype.feedback, { host: urlHost(feedbackUrl) }),
			external: true,
		},
	});

	return {
		municipality,
		introSentences: q.introSentences,
		items,
		dataGaps,
	};
}

/**
 * Build searchable directory question shortcuts for everyday words that have
 * no budget unit of their own (Schulden, Rücklage, Hebesatz, Gemeindewerke,
 * Eigenbetrieb, Stellenplan, Gemeindevergleich). Only emits shortcuts for
 * questions actually present on `/fragen/` for this instance.
 */
export function buildDirectoryQuestionShortcuts(
	model: QuestionsPageModel,
	locale: Locale,
): DirectoryQuestionShortcut[] {
	const sc = copy[locale].questions.searchShortcuts;
	const byId = new Map(model.items.map((item) => [item.id, item]));

	const mappings: readonly { id: QuestionId; terms: readonly string[] }[] = [
		{ id: "schulden", terms: sc.debt },
		{ id: "ruecklagen-gemeindewerke", terms: sc.reserves },
		{ id: "grundsteuer-hebesaetze", terms: sc.taxRates },
		{ id: "verwaltung-personal", terms: sc.staffPlan },
		{ id: "gemeindevergleich", terms: sc.comparison },
	];

	const out: DirectoryQuestionShortcut[] = [];
	for (const entry of mappings) {
		const item = byId.get(entry.id);
		if (!item) continue;
		out.push({
			id: item.id,
			question: item.question,
			figure: item.figure,
			href: questionAnchor(locale, item.id),
			searchText: buildSearchHaystack([item.question, ...entry.terms]),
		});
	}
	return out;
}
