// Pure build-time model builder for `/fragen/` and `/en/questions/` ("Häufige
// Fragen" / "Common questions"). Every figure comes strictly from the active
// release by calling the exact same domain functions as the target pages; no
// figure, year, municipality name, product-framework code, or search word
// stands in package code or copy. Which topic or framework codes answer each
// slot lives in the validated `[questions]` table of `instance.toml`. Any
// question or sub-part lacking backing data in the active instance is omitted
// rather than answered empty or half-answered.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import {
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
	trendReservesRoute,
	trendRoute,
	unitRoute,
	urlHost,
	yearRoute,
} from "../i18n/routes.ts";
import type {
	AnnualAccounts,
	Budget,
	Document,
	FinanceStats,
	FiscalYear,
	Income,
	Investments,
	MoneyFlow,
	Node,
	Plan,
	QuestionCodeTarget,
	StatutorySchedules,
	TaxOverview,
	Topic,
	WholeBudgetInterestYear,
} from "./api/index.ts";
import {
	type ColumnRef,
	canonicalYearView,
	getColumnExpensesOrNull,
	getColumnFigureIndex,
	hasAccountsResult,
	hasPlanActualColumn,
	isAccountsOnlyActual,
	type LensIndex,
	PICTURE_ANCHOR,
	selectOverviewHighlights,
} from "./budget.ts";
import { buildDataGaps, type DataGapItem, findDataGap } from "./data-gaps.ts";
import { formatStatValue, parseExactDecimal, selectNewestDebtPerResident } from "./finance-stats.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatOrdinal,
	formatShare,
	formatSignedChange,
	formatSignedChangeExact,
} from "./format.ts";
import { findIncomeKindBySlug } from "./income.ts";
import {
	type AreaEnglishNames,
	codeMatchesPattern,
	type QuestionsConfig,
	type QuestionTarget,
	type QuestionTargetKey,
	resolveAreaEnglishName,
	type UnitSynonymConfig,
} from "./instance-config.ts";
import { prepareInvestmentsSummaryModel, prepareInvestmentUnits } from "./investments.ts";
import {
	findKindBySlugEn,
	KIND_SLUG_STAFF,
	KIND_SLUG_TAXES,
	TOPICS_QUESTIONS_STALE_HINT,
	TOPICS_REFREEZE_HINT,
} from "./row-blocks.ts";
import { buildCoreDebtSummary, prepareReservesSectionModel } from "./schedules.ts";
import { buildSearchHaystack } from "./search.ts";
import type { CashHistoryModel } from "./statement.ts";
import { getLatestSupplement } from "./supplements.ts";
import { normalizePrintedLabel } from "./text.ts";
import { findTopicYear, topicDisplayName } from "./topics.ts";
import { displayNodeLabel, prepareLevelExplorer } from "./view-helpers.ts";

/** Inline run for rendering German API unit/group labels with `lang="de"` on English pages. */
export interface LocalizedTextRun {
	text: string;
	lang?: "de";
}

/** One destination link attached to a question-and-answer card. */
export interface QuestionLink {
	href: string;
	label: string;
	/** Optional structured runs when `label` embeds German API names on English pages. */
	labelRuns?: readonly LocalizedTextRun[];
	external?: boolean;
}

/** One prepared question-and-answer entry for `/fragen/` or `/en/questions/`. */
export interface QuestionAnswerItem {
	id: QuestionId;
	question: string;
	/** Primary headline figure (with year and status) or honest-no status line (at most 4 figures). */
	figure: string;
	/** Optional structured runs when `figure` embeds German API names on English pages. */
	figureRuns?: readonly LocalizedTextRun[];
	/** Exact euro tooltip text when `figure` uses compact short amounts. */
	figureTitle?: string;
	/** One or two plain sentences (no filler, under 20 words each). */
	body: string;
	/** One or more direct destination links (e.g. one per topic on Kitas/Schulen). */
	links: readonly QuestionLink[];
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
	figureRuns?: readonly LocalizedTextRun[];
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
	featuredIncome?: Income | null;
	featuredFlow?: MoneyFlow | null;
	featuredInvestments?: Investments | null;
	financeStats: FinanceStats | null;
	topics: readonly Topic[];
	wholeBudgetInterest?: readonly WholeBudgetInterestYear[];
	questionTargets?: readonly QuestionCodeTarget[];
	questionsConfig?: QuestionsConfig;
	unitSynonyms?: readonly UnitSynonymConfig[];
	taxOverview: TaxOverview | null;
	areasEn?: AreaEnglishNames | null;
	cashModel?: CashHistoryModel | null;
	hasAnyCarryover?: boolean;
	/** Optional released statutory schedules (`getSchedules`) for shared Req 2/8 debt answer. */
	schedules?: StatutorySchedules | null;
	/** Optional newest supplemented plan summary + its plan & lens if different from `featuredYear`. */
	supplementedYear?: {
		fiscalYear: FiscalYear;
		plan: Plan;
		taskIndex: LensIndex | null;
		investments?: Investments | null;
	} | null;
}

function normalizeCodeSet(codes: readonly string[]): string[] {
	return [...new Set(codes.map((c) => c.trim()))].sort();
}

function validateQuestionTargetsForConfig(
	config: QuestionsConfig,
	questionTargets: readonly QuestionCodeTarget[] | null | undefined,
	requireArrayWhenNoCodes: boolean,
): void {
	const entries = Object.entries(config) as [QuestionTargetKey, QuestionTarget | undefined][];
	const codeEntries = entries.filter((entry): entry is [QuestionTargetKey, { codes: string[] }] =>
		Boolean(entry[1] && "codes" in entry[1]),
	);
	if (!Array.isArray(questionTargets)) {
		if (requireArrayWhenNoCodes || codeEntries.length > 0) {
			throw new Error(`Missing \`question_targets\` in released topics answer. ${TOPICS_REFREEZE_HINT}`);
		}
		return;
	}
	const targetsBySlot = new Map(questionTargets.map((qt) => [qt.slot, qt]));
	const stale: string[] = [];
	for (const [slot, target] of codeEntries) {
		const qt = targetsBySlot.get(slot);
		if (!qt) {
			stale.push(
				`[questions].${slot}: codes [${target.codes.join(", ")}] have no entry in released \`question_targets\``,
			);
			continue;
		}
		const want = normalizeCodeSet(target.codes);
		const have = normalizeCodeSet(qt.codes);
		if (want.length !== have.length || want.some((c, i) => c !== have[i])) {
			stale.push(
				`[questions].${slot}: instance.toml codes [${target.codes.join(", ")}] differ from released \`question_targets\` [${qt.codes.join(", ")}]`,
			);
		}
	}
	if (stale.length > 0) {
		throw new Error(
			`Stale or missing \`question_targets\` for instance.toml [questions]:\n- ${stale.join("\n- ")}\n${TOPICS_QUESTIONS_STALE_HINT}`,
		);
	}
}

/**
 * Validate every configured `[questions]` entry in `instance.toml` against
 * the released topics (`getTopics`), all released plan task trees, and the
 * released `question_targets`. Any dead topic/code throws naming `[questions].<slot>`,
 * and any missing or stale `question_targets` ends the build with the
 * release-and-freeze-again instruction.
 */
export function validateQuestionsConfig(
	config: QuestionsConfig,
	topics: readonly Topic[],
	treesByYear: ReadonlyMap<number, LensIndex>,
	questionTargets?: readonly QuestionCodeTarget[] | null,
	featuredContext?: { fiscalYear: number; planYear: number },
): void {
	if (!Array.isArray(questionTargets)) {
		throw new Error(`Missing \`question_targets\` in released topics answer. ${TOPICS_REFREEZE_HINT}`);
	}
	const entries = Object.entries(config) as [QuestionTargetKey, QuestionTarget | undefined][];
	if (entries.length === 0) return;

	const topicsById = new Map(topics.map((tp) => [tp.id, tp]));
	const allNodes: Node[] = [];
	for (const tree of treesByYear.values()) {
		for (const node of tree.byId.values()) {
			if (node.kind !== "root") allNodes.push(node);
		}
	}
	const featuredTree = featuredContext ? (treesByYear.get(featuredContext.planYear) ?? null) : null;
	const featuredNodes: Node[] = [];
	if (featuredTree) {
		for (const node of featuredTree.byId.values()) {
			if (node.kind !== "root") featuredNodes.push(node);
		}
	}

	const dead: string[] = [];
	// A new year may lack what a question asks for: that answer is left out and the build says so.
	const omitted: string[] = [];
	for (const [slot, target] of entries) {
		if (!target) continue;
		if ("topic" in target) {
			const topic = topicsById.get(target.topic);
			if (!topic) {
				dead.push(`[questions].${slot}: topic "${target.topic}" does not exist in released topics`);
				continue;
			}
			if (treesByYear.size > 0 && topic.measure !== "interest" && !topic.years.some((y) => y.has_page)) {
				dead.push(`[questions].${slot}: topic "${target.topic}" matched no node in any released plan`);
			} else if (
				featuredContext &&
				topic.measure !== "interest" &&
				!topic.years.some((y) => y.fiscal_year === featuredContext.fiscalYear && y.has_page)
			) {
				omitted.push(
					`[questions].${slot}: topic "${target.topic}" has no page in featured year ${featuredContext.fiscalYear}`,
				);
			}
		} else {
			if (treesByYear.size === 0) continue;
			for (const code of target.codes) {
				const hit = allNodes.some((node) => codeMatchesPattern(node.code ?? node.unit?.code, code));
				if (!hit) {
					dead.push(`[questions].${slot}: code "${code}" matched no node in any released plan`);
				}
			}
			if (
				featuredContext &&
				featuredTree &&
				!target.codes.some((code) =>
					featuredNodes.some((node) => codeMatchesPattern(node.code ?? node.unit?.code, code)),
				)
			) {
				omitted.push(
					`[questions].${slot}: codes ${JSON.stringify(target.codes)} matched no node in featured plan ${featuredContext.planYear}`,
				);
			}
		}
	}

	if (dead.length > 0) {
		throw new Error(`Dead entries in instance.toml [questions]:\n- ${dead.join("\n- ")}`);
	}
	if (omitted.length > 0) {
		console.warn(`Questions left out, the featured year lacks their data:\n- ${omitted.join("\n- ")}`);
	}
	validateQuestionTargetsForConfig(config, questionTargets, true);
}

/** Split a template filled with values into plain and `lang="de"` text runs. */
function buildLocalizedRuns(
	template: string,
	values: Record<string, string | number>,
	langByKey: Readonly<Record<string, "de" | undefined>>,
): LocalizedTextRun[] {
	const runs: LocalizedTextRun[] = [];
	const pushRun = (text: string, lang?: "de") => {
		if (!text) return;
		const prev = runs[runs.length - 1];
		if (prev && prev.lang === lang) {
			prev.text += text;
		} else {
			runs.push(lang ? { text, lang } : { text });
		}
	};
	let lastIdx = 0;
	for (const match of template.matchAll(/\{(\w+)\}/g)) {
		const idx = match.index ?? 0;
		if (idx > lastIdx) {
			pushRun(template.slice(lastIdx, idx));
		}
		const key = match[1];
		const val = key in values ? String(values[key]) : "";
		pushRun(val, langByKey[key]);
		lastIdx = idx + match[0].length;
	}
	if (lastIdx < template.length) {
		pushRun(template.slice(lastIdx));
	}
	return runs;
}

/** Format a list of 1–4 nouns as "A", "A und B", or "A, B und C". */
function formatNaturalList(items: readonly string[], conjunction: string): string {
	if (items.length === 0) return "";
	if (items.length === 1) return items[0];
	if (items.length === 2) return `${items[0]}${conjunction}${items[1]}`;
	return `${items.slice(0, -1).join(", ")}${conjunction}${items[items.length - 1]}`;
}

/** Collect `rootId` and all descendant node ids in the task lens tree. */
function collectSubtreeIds(index: LensIndex, rootId: string): Set<string> {
	const ids = new Set<string>();
	const stack = [rootId];
	while (stack.length > 0) {
		const cur = stack.pop();
		if (!cur || ids.has(cur)) continue;
		ids.add(cur);
		for (const child of index.childrenByParent.get(cur) ?? []) {
			stack.push(child.id);
		}
	}
	return ids;
}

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

/** Extract whole-budget staff costs (Personalaufwendungen) from accounts or plan root kinds. */
function extractWholeBudgetStaffCosts(
	featuredUseAccounts: boolean,
	featuredAccounts: AnnualAccounts | null,
	featuredTaskIndex: LensIndex | null,
	featuredCol: ColumnRef,
): number | null {
	if (featuredUseAccounts && featuredAccounts) {
		const colIdx = featuredAccounts.columns.findIndex(
			(c) => c.fiscal_year === featuredAccounts.fiscal_year && c.role === "actual",
		);
		if (colIdx !== -1) {
			const row = findKindBySlugEn(featuredAccounts.result, KIND_SLUG_STAFF, "ordinary_expenses");
			const amt = row && colIdx < row.amounts.length ? (row.amounts[colIdx] ?? null) : null;
			if (amt !== null && amt > 0) return amt;
		}
	}
	if (featuredTaskIndex) {
		const colIdx = getColumnFigureIndex(featuredTaskIndex.root.figures, featuredCol);
		const staffKind = findKindBySlugEn(featuredTaskIndex.root.kinds, KIND_SLUG_STAFF, "ordinary_expenses");
		const amt =
			colIdx !== -1 && staffKind && colIdx < staffKind.amounts.length ? (staffKind.amounts[colIdx] ?? null) : null;
		if (amt !== null && amt > 0) return amt;
	}
	return null;
}

/** Resolve plain label + optional `lang="de"` tag for a task-tree node on DE or EN pages. */
function resolveNodePlainLabel(
	node: Node,
	locale: Locale,
	index: LensIndex,
	areasEn?: AreaEnglishNames | null,
): { text: string; lang?: "de" } {
	if (node.kind === "area") {
		const enName = locale === "en" ? resolveAreaEnglishName(node, areasEn) : null;
		if (enName) return { text: enName };
		const disp = displayNodeLabel(node, locale, index, areasEn);
		return { text: disp.baseLabel ?? disp.label, lang: locale === "en" ? "de" : undefined };
	}
	return {
		text: normalizePrintedLabel(node.label),
		lang: locale === "en" ? "de" : undefined,
	};
}

/** Build a QuestionLink whose embedded node label carries `lang="de"` on English pages when German. */
function buildNodeQuestionLink(
	href: string,
	template: string,
	labelKey: string,
	nodeLabel: { text: string; lang?: "de" },
	extraVars: Record<string, string | number>,
): QuestionLink {
	const vars = { [labelKey]: nodeLabel.text, ...extraVars };
	return {
		href,
		label: fill(template, vars),
		...(nodeLabel.lang ? { labelRuns: buildLocalizedRuns(template, vars, { [labelKey]: nodeLabel.lang }) } : {}),
	};
}

/**
 * Build the ordered list of up to 14 citizen questions and answers from the
 * active release. Every figure is computed through the same helpers as the
 * destination pages; questions or sub-parts without backing data in the
 * instance are omitted cleanly.
 */
export function prepareQuestionsPageModel(input: PrepareQuestionsInput): QuestionsPageModel {
	const {
		locale,
		budget,
		documents,
		featuredPlan,
		featuredTaskIndex,
		featuredAccounts,
		featuredIncome = null,
		featuredFlow = null,
		featuredInvestments = null,
		financeStats,
		topics,
		questionsConfig = {},
		areasEn,
		cashModel = null,
		hasAnyCarryover = false,
		supplementedYear,
	} = input;

	validateQuestionTargetsForConfig(questionsConfig, input.questionTargets, false);

	const topicsById = new Map(topics.map((tp) => [tp.id, tp]));
	const questionTargetBySlot = new Map((input.questionTargets ?? []).map((qt) => [qt.slot, qt]));
	const findQuestionTargetYear = (slot: QuestionTargetKey, fiscalYear: number) =>
		questionTargetBySlot.get(slot)?.years.find((y) => y.fiscal_year === fiscalYear) ?? null;

	const t = copy[locale];
	const q = t.questions;
	const ts = t.totalsStrip;
	const municipality = budget.area.name;

	const reservesModel = prepareReservesSectionModel(input.schedules, documents, locale);
	const dataGaps = buildDataGaps({ documents, financeStats, locale, hasReserves: reservesModel !== null });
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

	// Shared investments & loans model via `getInvestments` (same view as `/{year}/investitionen/`).
	const featuredInvView = featuredInvestments?.default ?? null;
	const featuredInvestmentsSummary = prepareInvestmentsSummaryModel({
		figures: featuredInvView?.figures ?? null,
		fiscalYear: featured.fiscal_year,
		isActual: featuredInvView?.is_actual ?? false,
		locale,
	});
	const borrowingRow = featuredInvestmentsSummary.rows.find((r) => r.key === "borrowing") ?? null;
	const repaymentRow = featuredInvestmentsSummary.rows.find((r) => r.key === "repayment") ?? null;
	const investingOutRow = featuredInvestmentsSummary.rows.find((r) => r.key === "investing_out") ?? null;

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
			links: [
				{
					href: yearRoute(locale, featured.fiscal_year, "default"),
					label: fill(q.q1.linkLabel, { year: featured.fiscal_year }),
				},
			],
		});
	}

	// --- Q2: How high is debt – and is new debt being added? ---
	const scheduleDebtSummary = buildCoreDebtSummary(input.schedules, locale, municipality);
	const newestDebt = selectNewestDebtPerResident(financeStats, locale);
	const borrowing = borrowingRow?.amount ?? null;
	const borrowingShort = borrowingRow?.amountShort ?? null;
	const borrowingExact = borrowingRow?.amountExact ?? null;
	const repayment = repaymentRow?.amount ?? null;
	const repaymentShort = repaymentRow?.amountShort ?? null;
	const repaymentExact = repaymentRow?.amountExact ?? null;
	const hasLoans = borrowing !== null || repayment !== null;

	if (scheduleDebtSummary || newestDebt || hasLoans) {
		let figure: string;
		let figureTitle: string | undefined;
		let body: string;

		if (scheduleDebtSummary) {
			figure = scheduleDebtSummary.questionFigure;
			figureTitle = scheduleDebtSummary.questionFigureTitle;
			body = scheduleDebtSummary.questionBody;
		} else if (newestDebt) {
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

			const isActualLoans = featuredInvView?.is_actual ?? false;
			if (borrowing !== null && repayment !== null && borrowingShort && repaymentShort) {
				const vars = {
					planYear: featured.fiscal_year,
					borrowing: borrowingShort,
					repayment: repaymentShort,
				};
				if (isActualLoans) {
					body =
						borrowing > repayment
							? fill(q.q2.bodyDebtActualMoreBorrowing, vars)
							: borrowing < repayment
								? fill(q.q2.bodyDebtActualMoreRepayment, vars)
								: fill(q.q2.bodyDebtActualEqualLoans, vars);
				} else {
					body =
						borrowing > repayment
							? fill(q.q2.bodyDebtMoreBorrowing, vars)
							: borrowing < repayment
								? fill(q.q2.bodyDebtMoreRepayment, vars)
								: fill(q.q2.bodyDebtEqualLoans, vars);
				}
			} else if (borrowing !== null && borrowingShort) {
				body = fill(isActualLoans ? q.q2.bodyDebtActualBorrowingOnly : q.q2.bodyDebtBorrowingOnly, {
					planYear: featured.fiscal_year,
					borrowing: borrowingShort,
				});
			} else if (repayment !== null && repaymentShort) {
				body = fill(isActualLoans ? q.q2.bodyDebtActualRepaymentOnly : q.q2.bodyDebtRepaymentOnly, {
					planYear: featured.fiscal_year,
					repayment: repaymentShort,
				});
			} else {
				body = q.q2.bodyDebtOnly;
			}
		} else if (borrowing !== null && repayment !== null && borrowingShort && repaymentShort) {
			figure = fill(q.q2.figureLoansBoth, {
				planYear: featured.fiscal_year,
				planStatus: featuredHeroStatus,
				borrowing: borrowingShort,
				repayment: repaymentShort,
			});
			figureTitle = fill(q.q2.figureLoansBoth, {
				planYear: featured.fiscal_year,
				planStatus: featuredHeroStatus,
				borrowing: borrowingExact ?? borrowingShort,
				repayment: repaymentExact ?? repaymentShort,
			});
			body =
				borrowing > repayment
					? q.q2.bodyLoansMoreBorrowing
					: borrowing < repayment
						? q.q2.bodyLoansMoreRepayment
						: q.q2.bodyLoansEqual;
		} else if (borrowing !== null && borrowingShort) {
			figure = fill(q.q2.figureLoansBorrowingOnly, {
				planYear: featured.fiscal_year,
				planStatus: featuredHeroStatus,
				borrowing: borrowingShort,
			});
			figureTitle = fill(q.q2.figureLoansBorrowingOnly, {
				planYear: featured.fiscal_year,
				planStatus: featuredHeroStatus,
				borrowing: borrowingExact ?? borrowingShort,
			});
			body = q.q2.bodyLoansFallback;
		} else {
			figure = fill(q.q2.figureLoansRepaymentOnly, {
				planYear: featured.fiscal_year,
				planStatus: featuredHeroStatus,
				repayment: repaymentShort ?? "",
			});
			figureTitle = fill(q.q2.figureLoansRepaymentOnly, {
				planYear: featured.fiscal_year,
				planStatus: featuredHeroStatus,
				repayment: repaymentExact ?? repaymentShort ?? "",
			});
			body = q.q2.bodyLoansFallback;
		}

		// Every figure of the answer can be followed: the debt to its long series, the loans to their page.
		const loansLink: QuestionLink = {
			href: investmentsRoute(locale, featured.fiscal_year, "default"),
			label: fill(q.q2.linkInvestments, { year: featured.fiscal_year }),
		};
		const q2Links: QuestionLink[] =
			scheduleDebtSummary || (financeStats && newestDebt)
				? [
						{ href: `${trendRoute(locale)}#schulden`, label: q.q2.linkDevelopment },
						...(borrowing !== null || repayment !== null ? [loansLink] : []),
					]
				: [loansLink];

		const q2Question = scheduleDebtSummary
			? fill(scheduleDebtSummary.plannedYear !== null ? q.q2.questionScheduled : q.q2.questionAuditedOnly, {
					municipality,
				})
			: fill(q.q2.question, { municipality });

		items.push({
			id: "schulden",
			question: q2Question,
			figure,
			figureTitle,
			body,
			links: q2Links,
		});
	}

	// --- Q2b: Cash balance at year-end (same source as /verlauf/#kasse) ---
	const primaryCashPoint = cashModel?.latestAccountsPoint ?? cashModel?.latestPlanPoint ?? null;
	if (cashModel && primaryCashPoint) {
		items.push({
			id: "kassenbestand",
			question: q.qCash.question,
			figure: fill(q.qCash.figure, {
				year: primaryCashPoint.year,
				status: primaryCashPoint.statusLabel,
				amount: primaryCashPoint.displayShort,
			}),
			figureTitle: fill(q.qCash.figure, {
				year: primaryCashPoint.year,
				status: primaryCashPoint.statusLabel,
				amount: primaryCashPoint.displayExact,
			}),
			body: cashModel.hasNegativePlannedBalance ? q.qCash.bodyNegativePlan : q.qCash.body,
			links: [
				{
					href: `${trendRoute(locale)}#kasse`,
					label: q.qCash.linkLabel,
				},
			],
		});
	}

	// --- Q3: Where does my tax euro go? ---
	const flowView = featuredFlow?.default ?? null;
	const flowTaxesItem =
		flowView?.available && flowView.check.status === "ok"
			? findKindBySlugEn(flowView.left_items, KIND_SLUG_TAXES, "ordinary_income")
			: null;
	if (
		flowView?.available &&
		flowView.check.status === "ok" &&
		flowTaxesItem &&
		flowTaxesItem.amount_eur > 0 &&
		flowView.side_total_eur !== null &&
		flowView.side_total_eur > 0
	) {
		const share = formatShare(flowTaxesItem.amount_eur / flowView.side_total_eur, locale);
		items.push({
			id: "steuer-euro",
			question: q.q3.question,
			figure: fill(q.q3.figureFlow, {
				year: featured.fiscal_year,
				status: featuredHeroStatus,
				amount: formatEuroShort(flowTaxesItem.amount_eur, locale),
				share,
			}),
			figureTitle: fill(q.q3.figureFlow, {
				year: featured.fiscal_year,
				status: featuredHeroStatus,
				amount: formatEuroExact(flowTaxesItem.amount_eur, locale),
				share,
			}),
			body: q.q3.body,
			links: [
				{
					href: `${yearRoute(locale, featured.fiscal_year, "default")}#${t.flow.sectionId}`,
					label: fill(q.q3.linkFlow, { year: featured.fiscal_year }),
				},
			],
		});
	} else {
		const incomeView = featuredIncome?.default ?? null;
		const taxesKind = incomeView ? findIncomeKindBySlug(incomeView, KIND_SLUG_TAXES) : undefined;
		const totalIncome = incomeView ? (incomeView.printed_total_eur ?? incomeView.total_reported_eur) : null;
		if (
			taxesKind &&
			taxesKind.amount_eur !== null &&
			taxesKind.amount_eur > 0 &&
			totalIncome !== null &&
			totalIncome > 0
		) {
			const share = formatShare(taxesKind.amount_eur / totalIncome, locale);
			const rootIncomeView = canonicalYearView(featured, "default", "root");
			items.push({
				id: "steuer-euro",
				question: q.q3.question,
				figure: fill(q.q3.figureIncome, {
					year: featured.fiscal_year,
					status: featuredHeroStatus,
					amount: formatEuroShort(taxesKind.amount_eur, locale),
					share,
				}),
				figureTitle: fill(q.q3.figureIncome, {
					year: featured.fiscal_year,
					status: featuredHeroStatus,
					amount: formatEuroExact(taxesKind.amount_eur, locale),
					share,
				}),
				body: q.q3.body,
				links: [
					{
						href: incomeRoute(locale, featured.fiscal_year, rootIncomeView),
						label: fill(q.q3.linkIncome, { year: featured.fiscal_year }),
					},
				],
			});
		}
	}

	// --- Q4: Why is there a supplementary budget – and what changed? (Omitted if none) ---
	const suppTarget =
		supplementedYear ??
		((featuredPlan.supplements?.length ?? 0) > 0
			? {
					fiscalYear: featured,
					plan: featuredPlan,
					taskIndex: featuredTaskIndex,
					investments: featuredInvestments,
				}
			: null);
	if (suppTarget && (suppTarget.plan.supplements?.length ?? 0) > 0) {
		const latestSupp = getLatestSupplement(suppTarget.plan.supplements);
		const ordinal = formatOrdinal(latestSupp?.number ?? 1, locale);
		const suppTotals = suppTarget.fiscalYear.best.totals;
		const suppInvView =
			suppTarget.investments?.default ??
			(suppTarget.fiscalYear.fiscal_year === featured.fiscal_year ? featuredInvView : null);
		const suppFin = suppInvView?.figures ?? null;
		const resAfter = suppTotals.result;
		const resBefore = suppTotals.replaced?.result ?? null;
		const resChanged = resAfter !== null && resBefore !== null && resAfter !== resBefore;
		const invAfter = suppFin?.investing_out ?? null;
		const invBefore = suppFin?.replaced?.investing_out ?? null;
		const invChanged = invAfter !== null && invBefore !== null && invAfter !== invBefore;

		if (resChanged || invChanged) {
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
				links: [
					{
						href: supplementRoute(locale, suppTarget.fiscalYear.fiscal_year),
						label: fill(q.q4.linkLabel, { ordinal, year: suppTarget.fiscalYear.fiscal_year }),
					},
				],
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
					total: formatEuroShort(rootExp, locale),
				}),
				links: [
					{
						href: yearRoute(locale, featured.fiscal_year, "default"),
						label: fill(q.q5.linkLabel, { year: featured.fiscal_year }),
					},
				],
			});
		}
	}

	// --- Q6: Childcare and schools – both figures with subsidies and one link per topic ---
	if (featuredTaskIndex) {
		interface Q6Part {
			slot: "childcare" | "schools";
			name: string;
			nameLang?: "de";
			expenses: number;
			subsidy: number | null;
			link: QuestionLink;
		}

		const resolveQ6Part = (slot: "childcare" | "schools"): Q6Part | null => {
			const target = questionsConfig[slot];
			if (!target) return null;
			if ("topic" in target) {
				const topic = topicsById.get(target.topic);
				if (!topic) return null;
				const yearData = findTopicYear(topic, featured.fiscal_year);
				const exp = yearData?.has_page ? yearData.amount_eur : null;
				if (exp === null || exp <= 0) return null;
				const name = topicDisplayName(topic, locale);
				return {
					slot,
					name,
					expenses: exp,
					subsidy: yearData?.subsidy_eur ?? null,
					link: {
						href: topicRoute(locale, featured.fiscal_year, topic.id),
						label: fill(q.q6.linkTopic, { name, year: featured.fiscal_year }),
					},
				};
			}
			const qtYear = findQuestionTargetYear(slot, featured.fiscal_year);
			const exp = qtYear?.expenses_eur ?? null;
			if (exp === null || exp <= 0) return null;
			const singlePart = qtYear && qtYear.parts.length === 1 ? qtYear.parts[0] : null;
			const singleNode = singlePart ? (featuredTaskIndex.byId.get(singlePart.id) ?? null) : null;
			if (singleNode) {
				const nodeLabel = resolveNodePlainLabel(singleNode, locale, featuredTaskIndex, areasEn);
				const href =
					singleNode.kind === "unit" && singleNode.unit?.slug
						? `${unitRoute(locale, featured.fiscal_year, singleNode.unit.slug, "default")}#${PICTURE_ANCHOR}`
						: `${lensRoute(locale, featured.fiscal_year, "task", singleNode.id, "default")}#${PICTURE_ANCHOR}`;
				return {
					slot,
					name: nodeLabel.text,
					nameLang: nodeLabel.lang,
					expenses: exp,
					subsidy: qtYear?.subsidy_eur ?? null,
					link: buildNodeQuestionLink(href, q.q6.linkTask, "name", nodeLabel, {
						year: featured.fiscal_year,
					}),
				};
			}
			const fallbackName = q.q6.fallbackNames[slot];
			return {
				slot,
				name: fallbackName,
				expenses: exp,
				subsidy: qtYear?.subsidy_eur ?? null,
				link: {
					href: directoryRoute(locale, featured.fiscal_year),
					label: q.q11.linkLabel,
				},
			};
		};

		const q6Parts = [resolveQ6Part("childcare"), resolveQ6Part("schools")].filter((p): p is Q6Part => p !== null);
		if (q6Parts.length > 0) {
			const hasChildcare = q6Parts.some((p) => p.slot === "childcare");
			const hasSchools = q6Parts.some((p) => p.slot === "schools");
			const question =
				hasChildcare && hasSchools
					? fill(q.q6.questionBoth, { municipality })
					: hasChildcare
						? fill(q.q6.questionChildcareOnly, { municipality })
						: fill(q.q6.questionSchoolsOnly, { municipality });

			const hasPositiveSubsidy = (sub: number | null): sub is number => sub !== null && sub > 0;
			const fmtPart = (p: Q6Part, exact: boolean): string => {
				const expStr = exact ? formatEuroExact(p.expenses, locale) : formatEuroShort(p.expenses, locale);
				if (hasPositiveSubsidy(p.subsidy)) {
					const subStr = exact ? formatEuroExact(p.subsidy, locale) : formatEuroShort(p.subsidy, locale);
					return fill(q.q6.partWithSubsidy, { name: p.name, exp: expStr, sub: subStr });
				}
				return fill(q.q6.partNoSubsidy, { name: p.name, exp: expStr });
			};

			const figure = fill(q.q6.figure, {
				year: featured.fiscal_year,
				status: featuredPartsStatus,
				parts: q6Parts.map((p) => fmtPart(p, false)).join(", "),
			});
			const figureTitle = fill(q.q6.figure, {
				year: featured.fiscal_year,
				status: featuredPartsStatus,
				parts: q6Parts.map((p) => fmtPart(p, true)).join(", "),
			});

			let figureRuns: LocalizedTextRun[] | undefined;
			if (q6Parts.some((p) => p.nameLang === "de")) {
				const prefixText = fill(q.q6.figure, {
					year: featured.fiscal_year,
					status: featuredPartsStatus,
					parts: "",
				});
				const runs: LocalizedTextRun[] = [{ text: prefixText }];
				q6Parts.forEach((p, idx) => {
					if (idx > 0) runs.push({ text: ", " });
					const expStr = formatEuroShort(p.expenses, locale);
					const showSub = hasPositiveSubsidy(p.subsidy);
					const tpl = showSub ? q.q6.partWithSubsidy : q.q6.partNoSubsidy;
					const vars: Record<string, string | number> = showSub
						? { name: p.name, exp: expStr, sub: formatEuroShort(p.subsidy as number, locale) }
						: { name: p.name, exp: expStr };
					runs.push(...buildLocalizedRuns(tpl, vars, { name: p.nameLang }));
				});
				figureRuns = runs;
			}

			// Deduplicate identical hrefs if both fell back to the directory.
			const seenHref = new Set<string>();
			const links: QuestionLink[] = [];
			for (const p of q6Parts) {
				if (seenHref.has(p.link.href)) continue;
				seenHref.add(p.link.href);
				links.push(p.link);
			}

			const anyPositiveSubsidy = q6Parts.some((p) => hasPositiveSubsidy(p.subsidy));
			const anyCoveredSubsidy = q6Parts.some((p) => p.subsidy !== null && p.subsidy <= 0);
			const q6Body = anyPositiveSubsidy
				? fill(q.q6.bodyWithSubsidy, { municipality })
				: anyCoveredSubsidy
					? q.q6.bodyFullyCovered
					: q.q6.bodyIncomeUnreported;

			items.push({
				id: "kitas-schulen",
				question,
				figure,
				figureRuns,
				figureTitle,
				body: q6Body,
				links,
			});
		}
	}

	// --- Q7: Planned building projects and investments ---
	const investingOut = investingOutRow?.amount ?? null;
	if (investingOut !== null && investingOutRow?.amountShort) {
		const invUnits =
			featuredInvView && featuredInvView.has_units_breakdown
				? prepareInvestmentUnits({
						view: featuredInvView,
						index: featuredTaskIndex,
						fiscalYear: featured.fiscal_year,
						unitView: "default",
						locale,
						areasEn: areasEn ?? undefined,
					})
				: null;
		const projectCount = invUnits ? invUnits.major.length + invUnits.minor.length : 0;

		items.push({
			id: "investitionen",
			question: q.q7.question,
			figure:
				projectCount > 0
					? fill(q.q7.figureWithCount, {
							year: featured.fiscal_year,
							status: featuredHeroStatus,
							amount: investingOutRow.amountShort,
							count: projectCount,
						})
					: fill(q.q7.figureNoCount, {
							year: featured.fiscal_year,
							status: featuredHeroStatus,
							amount: investingOutRow.amountShort,
						}),
			figureTitle:
				projectCount > 0
					? fill(q.q7.figureWithCount, {
							year: featured.fiscal_year,
							status: featuredHeroStatus,
							amount: investingOutRow.amountExact ?? investingOutRow.amountShort,
							count: projectCount,
						})
					: fill(q.q7.figureNoCount, {
							year: featured.fiscal_year,
							status: featuredHeroStatus,
							amount: investingOutRow.amountExact ?? investingOutRow.amountShort,
						}),
			body: hasAnyCarryover ? q.q7.bodyWithCarryover : q.q7.bodySimple,
			links: [
				{
					href: investmentsRoute(locale, featured.fiscal_year, "default"),
					label: fill(q.q7.linkLabel, { year: featured.fiscal_year }),
				},
			],
		});
	}

	// --- Q8: Property tax and current tax assessment rates (Omitted if no tax rates) ---
	const taxRatesHistory = financeStats?.history?.tax_rates ?? null;
	if (taxRatesHistory && taxRatesHistory.latest && taxRatesHistory.series.length > 0) {
		const latest = taxRatesHistory.latest;
		const seriesBySubject = new Map(taxRatesHistory.series.map((s) => [s.subject, s]));
		const latestBySubject = new Map(latest.rates.map((r) => [r.subject, r]));
		const formatRate = (subject: "property_tax_b_rate" | "property_tax_a_rate" | "trade_tax_rate") => {
			const s = seriesBySubject.get(subject);
			const l = latestBySubject.get(subject);
			if (!s || !l) return null;
			return {
				label: locale === "de" ? l.label_de : l.label_en,
				val: formatStatValue(parseExactDecimal(l.value_exact), s.unit, locale),
			};
		};
		const propPrimarySeries = latest.primary_property_tax_subject
			? (seriesBySubject.get(latest.primary_property_tax_subject) ?? null)
			: null;
		const propB = formatRate("property_tax_b_rate");
		const propA = formatRate("property_tax_a_rate");
		const trade = formatRate("trade_tax_rate");
		const sourceWord = latest.source_kind === "bylaw" ? q.statusTaxRatesBylaw : q.statusTaxRatesStats;

		const firstSeries = propB ?? propA;
		const secondSeries = trade;
		const chosenFirst = firstSeries ?? secondSeries;
		const chosenSecond = firstSeries && secondSeries ? secondSeries : null;

		if (chosenFirst) {
			let question: string;
			let body: string;

			if (firstSeries && propPrimarySeries) {
				const tail = propPrimarySeries.summary.unbroken_tail;
				const lastChange = tail.last_step_change;

				if (lastChange) {
					question = lastChange.direction === "up" ? q.q8.questionRise : q.q8.questionCut;
					const vars = {
						changeYear: lastChange.change_year,
						fromRate: formatStatValue(parseExactDecimal(lastChange.from_value_exact), propPrimarySeries.unit, locale)
							.display,
						toRate: formatStatValue(parseExactDecimal(lastChange.to_value_exact), propPrimarySeries.unit, locale)
							.display,
					};
					body = lastChange.direction === "up" ? fill(q.q8.bodyRise, vars) : fill(q.q8.bodyCut, vars);
				} else if (tail.break_year !== null) {
					question = q.q8.questionUnchanged;
					// The data's own sentence about the break says more than any wording of the portal.
					const breakNotesForYear = [
						...new Set(
							propPrimarySeries.breaks
								.filter((b) => b.fiscal_year === tail.break_year)
								.map((b) => (locale === "de" ? b.text_de : b.text_en).trim())
								.filter((txt) => txt.length > 0),
						),
					];
					body =
						breakNotesForYear.length === 1
							? breakNotesForYear[0]
							: fill(q.q8.bodyBreakSince, {
									sinceYear: tail.break_year,
									rate: formatStatValue(parseExactDecimal(tail.to.value_exact), propPrimarySeries.unit, locale).display,
								});
				} else {
					question = q.q8.questionUnchanged;
					const sinceYear = tail.from.fiscal_year ?? propPrimarySeries.summary.first.fiscal_year;
					body = sinceYear !== null ? fill(q.q8.bodyUnchanged, { sinceYear }) : q.q8.bodyFallback;
				}
			} else {
				question = q.q8.questionUnchanged;
				body = q.q8.bodyFallback;
			}

			items.push({
				id: "grundsteuer-hebesaetze",
				question,
				figure: chosenSecond
					? fill(q.q8.figureTwo, {
							year: latest.fiscal_year,
							source: sourceWord,
							labelA: chosenFirst.label,
							rateA: chosenFirst.val.display,
							labelB: chosenSecond.label,
							rateB: chosenSecond.val.display,
						})
					: fill(q.q8.figureOne, {
							year: latest.fiscal_year,
							source: sourceWord,
							labelA: chosenFirst.label,
							rateA: chosenFirst.val.display,
						}),
				body,
				links: [
					{
						href: `${trendRoute(locale)}#steuersaetze`,
						label: q.q8.linkLabel,
					},
				],
			});
		}
	}

	// --- Q9: Money flowing to district, state and banks (levies & interest) ---
	if (featuredIncome) {
		const levies = featuredIncome.default.levies;
		const districtLevy = levies?.district_levy ?? null;
		const levyAmount =
			districtLevy?.amount_eur ?? levies?.transfers.total_eur ?? levies?.transfers.check.printed_row_eur ?? null;
		const levyLabel = districtLevy ? q.q9.levyLabelDistrict : q.q9.levyLabelAll;
		const interestPaid =
			levies?.interest.total_eur ??
			levies?.interest.check.printed_row_eur ??
			input.wholeBudgetInterest?.find((w) => w.fiscal_year === featured.fiscal_year)?.paid_eur ??
			null;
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
				links: [
					{
						href: `${incomeRoute(locale, featured.fiscal_year, rootIncomeView)}#${t.income.levies.sectionId}`,
						label: fill(q.q9.linkIncome, { year: featured.fiscal_year }),
					},
				],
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
				links: [
					{
						href: `${trendRoute(locale)}#kreis-und-land`,
						label: q.q9.linkDevelopment,
					},
				],
			});
		}
	}

	// --- Q10: Administration, whole-budget staff costs, and local council ---
	{
		interface ResolvedQ10Target {
			label: { text: string; lang?: "de" };
			exp: number;
			link: QuestionLink;
			coveredNodeIds: ReadonlySet<string>;
			node: Node | null;
		}

		const resolveQ10Target = (
			target: QuestionTarget | undefined,
			qtTarget: QuestionCodeTarget | undefined,
			preferUnit: boolean,
		): ResolvedQ10Target | null => {
			if (!featuredTaskIndex || !target) return null;
			if ("topic" in target) {
				const topic = topicsById.get(target.topic);
				if (!topic) return null;
				const yearData = findTopicYear(topic, featured.fiscal_year);
				const exp = yearData?.has_page ? yearData.amount_eur : null;
				if (exp === null || exp <= 0) return null;
				const name = topicDisplayName(topic, locale);
				return {
					label: { text: name },
					exp,
					link: {
						href: topicRoute(locale, featured.fiscal_year, topic.id),
						label: fill(q.q6.linkTopic, { name, year: featured.fiscal_year }),
					},
					coveredNodeIds: new Set(yearData?.covered_node_ids ?? []),
					node: null,
				};
			}
			const qtYear = qtTarget?.years.find((y) => y.fiscal_year === featured.fiscal_year) ?? null;
			const pickedId = (preferUnit ? qtYear?.top_unit_id : null) ?? qtYear?.top_node_id ?? null;
			const node = pickedId ? (featuredTaskIndex.byId.get(pickedId) ?? null) : null;
			if (!node || node.kind === "root") return null;
			const exp = getColumnExpensesOrNull(node, featuredCol);
			if (exp === null || exp <= 0) return null;
			const label = resolveNodePlainLabel(node, locale, featuredTaskIndex, areasEn);
			const href =
				node.kind === "unit" && node.unit?.slug
					? `${unitRoute(locale, featured.fiscal_year, node.unit.slug, "default")}#${PICTURE_ANCHOR}`
					: `${lensRoute(locale, featured.fiscal_year, "task", node.id, "default")}#${PICTURE_ANCHOR}`;
			return {
				label,
				exp,
				link: buildNodeQuestionLink(href, q.q10.linkGroup, "groupLabel", label, {
					year: featured.fiscal_year,
				}),
				coveredNodeIds: collectSubtreeIds(featuredTaskIndex, node.id),
				node,
			};
		};

		const staffAmount = extractWholeBudgetStaffCosts(
			featuredUseAccounts,
			featuredAccounts,
			featuredTaskIndex,
			featuredCol,
		);
		const qtRecord: Partial<Record<QuestionTargetKey, QuestionCodeTarget>> = {};
		for (const qt of input.questionTargets ?? []) {
			qtRecord[qt.slot] = qt;
		}
		const councilResolved = resolveQ10Target(questionsConfig.council, qtRecord.council, true);
		let adminResolved = resolveQ10Target(questionsConfig.administration, qtRecord.administration, false);
		if (!questionsConfig.administration && !adminResolved && featuredTaskIndex && councilResolved?.node?.parent) {
			const parentNode = featuredTaskIndex.byId.get(councilResolved.node.parent) ?? null;
			const parentExp =
				parentNode && parentNode.kind !== "root" ? getColumnExpensesOrNull(parentNode, featuredCol) : null;
			if (parentNode && parentNode.kind !== "root" && parentExp !== null && parentExp > 0) {
				const label = resolveNodePlainLabel(parentNode, locale, featuredTaskIndex, areasEn);
				const href =
					parentNode.kind === "unit" && parentNode.unit?.slug
						? `${unitRoute(locale, featured.fiscal_year, parentNode.unit.slug, "default")}#${PICTURE_ANCHOR}`
						: `${lensRoute(locale, featured.fiscal_year, "task", parentNode.id, "default")}#${PICTURE_ANCHOR}`;
				adminResolved = {
					label,
					exp: parentExp,
					link: buildNodeQuestionLink(href, q.q10.linkGroup, "groupLabel", label, {
						year: featured.fiscal_year,
					}),
					coveredNodeIds: collectSubtreeIds(featuredTaskIndex, parentNode.id),
					node: parentNode,
				};
			}
		}

		const hasAdmin = adminResolved !== null;
		const hasCouncil = councilResolved !== null;
		const hasStaff = staffAmount !== null && staffAmount > 0;

		if (hasAdmin || hasCouncil || hasStaff) {
			const adminCovered = adminResolved?.coveredNodeIds ?? null;
			const councilInsideAdmin =
				adminCovered !== null &&
				councilResolved !== null &&
				councilResolved.coveredNodeIds.size > 0 &&
				[...councilResolved.coveredNodeIds].every((id) => adminCovered.has(id));

			let tpl: string;
			if (hasAdmin && hasCouncil) {
				if (hasStaff) {
					tpl = councilInsideAdmin ? q.q10.figureAdminCouncilStaff : q.q10.figureAdminCouncilSeparateStaff;
				} else {
					tpl = councilInsideAdmin ? q.q10.figureGroupWithCouncil : q.q10.figureAdminCouncilSeparate;
				}
			} else if (hasAdmin) {
				tpl = hasStaff ? q.q10.figureAdminStaff : q.q10.figureAdminOnly;
			} else if (hasCouncil) {
				tpl = hasStaff ? q.q10.figureCouncilStaff : q.q10.figureCouncilUnit;
			} else {
				tpl = q.q10.figureStaffOnly;
			}

			const varsShort: Record<string, string | number> = {
				year: featured.fiscal_year,
				status: hasAdmin || hasCouncil ? featuredPartsStatus : featuredHeroStatus,
				...(adminResolved
					? { groupLabel: adminResolved.label.text, groupAmount: formatEuroShort(adminResolved.exp, locale) }
					: {}),
				...(councilResolved
					? { councilLabel: councilResolved.label.text, councilAmount: formatEuroShort(councilResolved.exp, locale) }
					: {}),
				...(hasStaff ? { staffAmount: formatEuroShort(staffAmount, locale) } : {}),
			};
			const varsExact: Record<string, string | number> = {
				...varsShort,
				...(adminResolved ? { groupAmount: formatEuroExact(adminResolved.exp, locale) } : {}),
				...(councilResolved ? { councilAmount: formatEuroExact(councilResolved.exp, locale) } : {}),
				...(hasStaff ? { staffAmount: formatEuroExact(staffAmount, locale) } : {}),
			};

			const langByKey: Record<string, "de" | undefined> = {
				groupLabel: adminResolved?.label.lang,
				councilLabel: councilResolved?.label.lang,
			};
			const needsRuns = Boolean(adminResolved?.label.lang || councilResolved?.label.lang);

			const body = hasStaff
				? hasAdmin || hasCouncil
					? fill(q.q10.bodyWithStaff, { staffGap: staffGap.sentence })
					: fill(q.q10.bodyStaffOnly, { staffGap: staffGap.sentence })
				: fill(q.q10.bodyNoStaff, { staffGap: staffGap.sentence });

			const unitLink = (adminResolved ?? councilResolved)?.link ?? null;
			const yearLink: QuestionLink = {
				href: yearRoute(locale, featured.fiscal_year, "default"),
				label: fill(q.q10.linkYear, { year: featured.fiscal_year }),
			};
			const q10Links = unitLink ? (hasStaff ? [unitLink, yearLink] : [unitLink]) : [yearLink];

			const q10Parts: string[] = [];
			if (hasAdmin) q10Parts.push(q.q10.questionNames.admin);
			if (hasStaff) q10Parts.push(q.q10.questionNames.staff);
			if (hasCouncil) q10Parts.push(q.q10.questionNames.council);
			const q10Question =
				q10Parts.length === 3
					? q.q10.question
					: q10Parts.length === 1
						? hasAdmin
							? q.q10.questionAdminOnly
							: hasStaff
								? q.q10.questionStaffOnly
								: q.q10.questionCouncilOnly
						: fill(q.q10.questionMany, { list: formatNaturalList(q10Parts, q.q11.listConjunction) });

			items.push({
				id: "verwaltung-personal",
				question: q10Question,
				figure: fill(tpl, varsShort),
				figureRuns: needsRuns ? buildLocalizedRuns(tpl, varsShort, langByKey) : undefined,
				figureTitle: fill(tpl, varsExact),
				body,
				links: q10Links,
			});
		}
	}

	// --- Q11: Fire brigade, roads, sport and culture (question and answer follow present parts) ---
	if (featuredTaskIndex) {
		const q11Slots = ["fire", "roads", "sport", "culture"] as const;
		interface PickedQ11Part {
			questionName: string;
			label: string;
			short: string;
			exact: string;
		}
		const picked: PickedQ11Part[] = [];
		for (const slot of q11Slots) {
			const target = questionsConfig[slot];
			if (!target) continue;
			if ("topic" in target) {
				const topic = topicsById.get(target.topic);
				if (!topic) continue;
				const yearData = findTopicYear(topic, featured.fiscal_year);
				const exp = yearData?.has_page ? yearData.amount_eur : null;
				if (exp !== null && exp > 0) {
					picked.push({
						questionName: q.q11.questionNames[slot],
						label: topicDisplayName(topic, locale),
						short: formatEuroShort(exp, locale),
						exact: formatEuroExact(exp, locale),
					});
				}
			} else {
				const qtYear = findQuestionTargetYear(slot, featured.fiscal_year);
				const exp = qtYear?.expenses_eur ?? null;
				if (exp !== null && exp > 0) {
					picked.push({
						questionName: q.q11.questionNames[slot],
						label: q.q11.headlineNames[slot],
						short: formatEuroShort(exp, locale),
						exact: formatEuroExact(exp, locale),
					});
				}
			}
		}

		if (picked.length > 0) {
			const shortParts = picked.map((p) => fill(q.q11.partItem, { label: p.label, amount: p.short }));
			const exactParts = picked.map((p) => fill(q.q11.partItem, { label: p.label, amount: p.exact }));
			const questionList = formatNaturalList(
				picked.map((p) => p.questionName),
				q.q11.listConjunction,
			);
			items.push({
				id: "feuerwehr-strassen-sport-kultur",
				question: fill(q.q11.question, { municipality, list: questionList }),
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
				links: [
					{
						href: directoryRoute(locale, featured.fiscal_year),
						label: q.q11.linkLabel,
					},
				],
			});
		}
	}

	// --- Q12: Reserves and municipal works (answered from #ruecklagen when schedules carry equity, else honest no) ---
	if (reservesModel) {
		items.push({
			id: "ruecklagen-gemeindewerke",
			question: fill(q.q12.question, { municipality }),
			figure: reservesModel.answerSentence,
			body: `${reservesModel.explainerSentence} ${worksGap.sentence}`,
			links: [
				{
					href: trendReservesRoute(locale),
					label: q.q12.reservesLinkLabel,
				},
				worksGap.link ?? {
					href: routes.data[locale],
					label: t.dataGaps.documentsLinkLabel,
				},
			],
		});
	} else {
		items.push({
			id: "ruecklagen-gemeindewerke",
			question: fill(q.q12.question, { municipality }),
			figure: q.notInPortalLabel,
			body: fill(q.q12.body, {
				reservesGap: reservesGap.sentence,
				worksGap: worksGap.sentence,
			}),
			links: [
				reservesGap.link ?? {
					href: routes.data[locale],
					label: t.dataGaps.documentsLinkLabel,
				},
			],
		});
	}

	// --- Q13: Comparison with other municipalities (Honest no, shared source) ---
	items.push({
		id: "gemeindevergleich",
		question: fill(q.q13.question, { municipality }),
		figure: q.notInPortalLabel,
		body: financeStats
			? fill(q.q13.bodyWithStats, { comparisonGap: comparisonGap.sentence, municipality })
			: fill(q.q13.bodyNoStats, { comparisonGap: comparisonGap.sentence }),
		links: [
			comparisonGap.link ??
				(financeStats
					? { href: statisticsRoute(locale), label: q.q13.linkStats }
					: { href: routes.method[locale], label: q.q13.linkMethod }),
		],
	});

	// --- Q14: Report mistakes or have a say ---
	const feedbackUrl = externalLinks.feedback[locale];
	items.push({
		id: "fehler-mitreden",
		question: q.q14.question,
		figure: q.independentLabel,
		body: q.q14.body,
		links: [
			{
				href: feedbackUrl,
				label: fill(t.prototype.feedback, { host: urlHost(feedbackUrl) }),
				external: true,
			},
		],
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
		{ id: "kassenbestand", terms: sc.cash },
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
			figureRuns: item.figureRuns,
			href: questionAnchor(locale, item.id),
			searchText: buildSearchHaystack([item.question, ...entry.terms]),
		});
	}
	return out;
}
