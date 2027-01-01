// Data client for the read API's frozen answers.
// This is the only module in the package that knows where API answers come from:
// it reads JSON files under HAUSHALT_API_DIR at each operation's path + ".json".

import { readFile, stat } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import {
	assertArs,
	formatAvailableAreas,
	orderReleaseFileList,
	parseReleaseManifestFiles,
	type ReleaseManifestFile,
	readFrozenJsonAt,
	resolveRequiredApiDir,
} from "web-shared/frozen";
import {
	ACCOUNTS_COLUMN_CHECK_REFREEZE_HINT,
	CASH_CHECK_REFREEZE_HINT,
	CAVEATS_REFREEZE_HINT,
	COMPARISONS_REFREEZE_HINT,
	FLOW_REFREEZE_HINT,
	INCOME_REFREEZE_HINT,
	INVESTMENTS_REFREEZE_HINT,
	SCHEDULES_REFREEZE_HINT,
	SERIES_REFREEZE_HINT,
	SUPPLEMENTS_REFREEZE_HINT,
	TOPICS_REFREEZE_HINT,
	validateAccountsColumnChecks,
	validateCaveatsPayload,
	validateComparisonsPayload,
	validateDocumentCorrections,
	validateFlowPayload,
	validateIncomePayload,
	validateInvestmentsPayload,
	validateKindEntries,
	validateSchedulesPayload,
	validateSeriesPayload,
	validateSupplementsPayload,
	validateTableLines,
	validateTopicsPayload,
} from "../row-blocks.ts";
import type { components, operations } from "./schema";

export type { ReleaseManifestFile };

export type AccountCashEffect = components["schemas"]["AccountCashEffect"];
export type AccountsChecks = components["schemas"]["AccountsChecks"];
export type AccountsColumnCheck = components["schemas"]["AccountsColumnCheck"];
export type AccountsItem = components["schemas"]["AccountsItem"];
export type AccountsKindFigures = components["schemas"]["AccountsKindFigures"];
export type AccountsSummary = components["schemas"]["AccountsSummary"];
export type AnnualAccounts = operations["getAccounts"]["responses"]["200"]["content"]["application/json"];
export type Area = components["schemas"]["Area"];
export type Budget = operations["getBudget"]["responses"]["200"]["content"]["application/json"];
export type BudgetDistrictStateSummary = components["schemas"]["BudgetDistrictStateSummary"];
export type BudgetHistoryAmountPoint = components["schemas"]["BudgetHistoryAmountPoint"];
export type BudgetHistoryTail = components["schemas"]["BudgetHistoryTail"];
export type BudgetList = operations["listBudgets"]["responses"]["200"]["content"]["application/json"];
export type BudgetOverviewAccountsDiff = components["schemas"]["BudgetOverviewAccountsDiff"];
export type BudgetTaxLevyHistory = components["schemas"]["BudgetTaxLevyHistory"];
export type BudgetTaxLevyLine = components["schemas"]["BudgetTaxLevyLine"];
export type BudgetTaxesKindRef = components["schemas"]["BudgetTaxesKindRef"];
export type CashCheck = components["schemas"]["CashCheck"];
export type CashCheckBreak = components["schemas"]["CashCheckBreak"];
export type CashCheckColumn = components["schemas"]["CashCheckColumn"];
export type CashCheckColumnBasis = components["schemas"]["CashCheckColumnBasis"];
export type CashCheckStatus = CashCheck["status"];
export type CaveatAccounts = components["schemas"]["CaveatAccounts"];
export type CaveatAccountsNode = components["schemas"]["CaveatAccountsNode"];
export type CaveatAccountsUnit = components["schemas"]["CaveatAccountsUnit"];
export type CaveatCheckStatus = components["schemas"]["CaveatCheckStatus"];
export type CaveatCheckSummary = components["schemas"]["CaveatCheckSummary"];
export type CaveatColumn = components["schemas"]["CaveatColumn"];
export type CaveatDocument = components["schemas"]["CaveatDocument"];
export type CaveatMeasure = components["schemas"]["CaveatMeasure"];
export type CaveatNode = components["schemas"]["CaveatNode"];
export type CaveatNodeColumn = components["schemas"]["CaveatNodeColumn"];
export type CaveatNodeHeldBack = components["schemas"]["CaveatNodeHeldBack"];
export type CaveatPlan = components["schemas"]["CaveatPlan"];
export type CaveatSeriesNode = components["schemas"]["CaveatSeriesNode"];
export type CaveatSeriesPoint = components["schemas"]["CaveatSeriesPoint"];
export type CaveatSeriesYear = components["schemas"]["CaveatSeriesYear"];
export type Caveats = operations["getCaveats"]["responses"]["200"]["content"]["application/json"];
export type CaveatUnit = components["schemas"]["CaveatUnit"];
export type CaveatUnitColumn = components["schemas"]["CaveatUnitColumn"];
export type CaveatUnitTable = components["schemas"]["CaveatUnitTable"];
export type Check = components["schemas"]["Check"];
export type Column = components["schemas"]["Column"];
export type ComparisonMatch = components["schemas"]["ComparisonMatch"];
export type Correction = components["schemas"]["Correction"];
export type CorrectionGroupSummary = components["schemas"]["CorrectionGroupSummary"];
export type DebtPerResidentPoint = components["schemas"]["DebtPerResidentPoint"];
export type DebtPerResidentSection = components["schemas"]["DebtPerResidentSection"];
export type DebtPerResidentSeries = components["schemas"]["DebtPerResidentSeries"];
export type DistrictStateLevies = components["schemas"]["DistrictStateLevies"];
export type Document = components["schemas"]["Document"];
export type DocumentHeldBackSummary = components["schemas"]["DocumentHeldBackSummary"];
export type DocumentList = operations["listDocuments"]["responses"]["200"]["content"]["application/json"];
export type FigureKind = components["schemas"]["FigureKind"];
export type FinancialFigures = components["schemas"]["FinancialFigures"];
export type FiscalYear = components["schemas"]["FiscalYear"];
export type FlowAreaItem = components["schemas"]["FlowAreaItem"];
export type FlowCheck = components["schemas"]["FlowCheck"];
export type FlowCheckStatus = components["schemas"]["FlowCheckStatus"];
export type FlowKindItem = components["schemas"]["FlowKindItem"];
export type FlowUnreportedKindItem = components["schemas"]["FlowUnreportedKindItem"];
export type CashEffectDominance = components["schemas"]["CashEffectDominance"];
export type HeldBackTable = components["schemas"]["HeldBackTable"];
export type Income = operations["getIncome"]["responses"]["200"]["content"]["application/json"];
export type IncomeAccount = components["schemas"]["IncomeAccount"];
export type IncomeCourseAccount = components["schemas"]["IncomeCourseAccount"];
export type IncomeDroppedAccount = components["schemas"]["IncomeDroppedAccount"];
export type IncomeKind = components["schemas"]["IncomeKind"];
export type IncomeOtherUnit = components["schemas"]["IncomeOtherUnit"];
export type IncomeRowCheck = components["schemas"]["IncomeRowCheck"];
export type IncomeRowCheckStatus = components["schemas"]["IncomeRowCheckStatus"];
export type IncomeTaxOverviewSource = components["schemas"]["IncomeTaxOverviewSource"];
export type IncomeUnitSource = components["schemas"]["IncomeUnitSource"];
export type IncomeView = components["schemas"]["IncomeView"];
export type IncomparableReason = components["schemas"]["IncomparableReason"];
export type Investments = operations["getInvestments"]["responses"]["200"]["content"]["application/json"];
export type InvestmentsTrendYear = components["schemas"]["InvestmentsTrendYear"];
export type InvestmentsView = components["schemas"]["InvestmentsView"];
export type InvestmentUnitEntry = components["schemas"]["InvestmentUnitEntry"];
export type InvestmentUnitsCheck = components["schemas"]["InvestmentUnitsCheck"];
export type InvestmentUnitsCheckStatus = components["schemas"]["InvestmentUnitsCheckStatus"];
export type Kind = components["schemas"]["Kind"];
export type KindFigures = components["schemas"]["KindFigures"];
export type LensComparisons = components["schemas"]["LensComparisons"];
export type LensId = components["schemas"]["LensId"];
export type LensTree = operations["getLens"]["responses"]["200"]["content"]["application/json"];
export type LevyAccount = components["schemas"]["LevyAccount"];
export type LevyBlock = components["schemas"]["LevyBlock"];
export type Line = components["schemas"]["Line"];
export type MeasureCorrectionImpact = components["schemas"]["MeasureCorrectionImpact"];
export type MoneyFlow = operations["getFlow"]["responses"]["200"]["content"]["application/json"];
export type MoneyFlowView = components["schemas"]["MoneyFlowView"];
export type NettedIncomeAccount = components["schemas"]["NettedIncomeAccount"];
export type Node = components["schemas"]["Node"];
export type NodeComparison = components["schemas"]["NodeComparison"];
export type NodeKind = components["schemas"]["NodeKind"];
export type NodeNewestYearStatus = components["schemas"]["NodeNewestYearStatus"];
export type NodeRef = components["schemas"]["NodeRef"];
export type NodeSeries = components["schemas"]["NodeSeries"];
export type NodeSeriesBreak = components["schemas"]["NodeSeriesBreak"];
export type NodeSeriesPart = components["schemas"]["NodeSeriesPart"];
export type NodeSeriesYear = components["schemas"]["NodeSeriesYear"];
export type Plan = operations["getPlan"]["responses"]["200"]["content"]["application/json"];
export type PlanComparisonCheck = components["schemas"]["PlanComparisonCheck"];
export type PlanningTrajectoryPoint = components["schemas"]["PlanningTrajectoryPoint"];
export type PlanSummary = components["schemas"]["PlanSummary"];
export type PreviousYearCheck = components["schemas"]["PreviousYearCheck"];
export type QuestionCodeTarget = components["schemas"]["QuestionCodeTarget"];
export type QuestionCodeTargetYear = components["schemas"]["QuestionCodeTargetYear"];
export type Release = components["schemas"]["Release"];
export type ReplacedAmount = components["schemas"]["ReplacedAmount"];
export type ReplacedFinancialFigures = components["schemas"]["ReplacedFinancialFigures"];
export type ReplacedResultFigures = components["schemas"]["ReplacedResultFigures"];
export type ResultFigures = components["schemas"]["ResultFigures"];
export type Role = components["schemas"]["Role"];
export type RowBlock = components["schemas"]["RowBlock"];
export type ScheduleCheck = components["schemas"]["ScheduleCheck"];
export type ScheduleObservation = components["schemas"]["ScheduleObservation"];
export type ScheduleSeries = components["schemas"]["ScheduleSeries"];
export type ScheduleSeriesPoint = components["schemas"]["ScheduleSeriesPoint"];
export type ScheduleTableSummary = components["schemas"]["ScheduleTableSummary"];
export type ScheduleUnreadableEntry = components["schemas"]["ScheduleUnreadableEntry"];
export type SeriesBreak = components["schemas"]["SeriesBreak"];
export type SeriesLeadPoint = components["schemas"]["SeriesLeadPoint"];
export type SeriesLevelTarget = components["schemas"]["SeriesLevelTarget"];
export type SeriesList = operations["getSeries"]["responses"]["200"]["content"]["application/json"];
export type SeriesPartLead = components["schemas"]["SeriesPartLead"];
export type SeriesSparkPoint = components["schemas"]["SeriesSparkPoint"];
export type SeriesTrailNode = components["schemas"]["SeriesTrailNode"];
export type SeriesYearMeasure = components["schemas"]["SeriesYearMeasure"];
export type Statement = components["schemas"]["Statement"];
export type StatutorySchedule = components["schemas"]["StatutorySchedule"];
export type StatutorySchedules = operations["getSchedules"]["responses"]["200"]["content"]["application/json"];
export type SupplementChangedUnit = components["schemas"]["SupplementChangedUnit"];
export type SupplementChangeGroup = components["schemas"]["SupplementChangeGroup"];
export type SupplementCheckStatus = components["schemas"]["SupplementCheckStatus"];
export type SupplementCheckSummary = components["schemas"]["SupplementCheckSummary"];
export type SupplementColumnRef = components["schemas"]["SupplementColumnRef"];
export type SupplementCommitmentComparison = components["schemas"]["SupplementCommitmentComparison"];
export type SupplementComparisonRowApi = components["schemas"]["SupplementComparisonRow"];
export type SupplementDroppedAccount = components["schemas"]["SupplementDroppedAccount"];
export type SupplementIncomeKindYears = components["schemas"]["SupplementIncomeKindYears"];
export type SupplementMetricChange = components["schemas"]["SupplementMetricChange"];
export type SupplementMultiYearEntry = components["schemas"]["SupplementMultiYearEntry"];
export type SupplementNamedChange = components["schemas"]["SupplementNamedChange"];
export type SupplementNodeColumnChanges = components["schemas"]["SupplementNodeColumnChanges"];
export type SupplementPlanSummary = components["schemas"]["SupplementPlanSummary"];
export type SupplementRef = components["schemas"]["SupplementRef"];
export type Supplements = operations["getSupplements"]["responses"]["200"]["content"]["application/json"];
export type SupplementSectionCheckStatus = components["schemas"]["SupplementSectionCheckStatus"];
export type SupplementSectionComparison = components["schemas"]["SupplementSectionComparison"];
export type SupplementTableChanges = components["schemas"]["SupplementTableChanges"];
export type SupplementTableLineChange = components["schemas"]["SupplementTableLineChange"];
export type SupplementTrendNode = components["schemas"]["SupplementTrendNode"];
export type SupplementUnitChartChange = components["schemas"]["SupplementUnitChartChange"];
export type SupplementUnitChartChanges = components["schemas"]["SupplementUnitChartChanges"];
export type SupplementUnitDetail = components["schemas"]["SupplementUnitDetail"];
export type Table = components["schemas"]["Table"];
export type TaxOverview = operations["getTaxOverview"]["responses"]["200"]["content"]["application/json"];
export type TaxOverviewCorrection = components["schemas"]["TaxOverviewCorrection"];
export type TaxOverviewKnownAccount = components["schemas"]["TaxOverviewKnownAccount"];
export type TaxOverviewLine = components["schemas"]["TaxOverviewLine"];
export type TaxOverviewObservation = components["schemas"]["TaxOverviewObservation"];
export type TaxOverviewYearValue = components["schemas"]["TaxOverviewYearValue"];
export type Topic = components["schemas"]["Topic"];
export type TopicAccountEntry = components["schemas"]["TopicAccountEntry"];
export type TopicAccountSource = components["schemas"]["TopicAccountSource"];
export type TopicAccountsBreakdown = components["schemas"]["TopicAccountsBreakdown"];
export type TopicCoreSeries = components["schemas"]["TopicCoreSeries"];
export type TopicCoveredBlockSlug = components["schemas"]["TopicCoveredBlockSlug"];
export type TopicCutToZeroItem = components["schemas"]["TopicCutToZeroItem"];
export type TopicDroppedOriginalItem = components["schemas"]["TopicDroppedOriginalItem"];
export type TopicDroppedRowInfo = components["schemas"]["TopicDroppedRowInfo"];
export type TopicDroppedRowSummary = components["schemas"]["TopicDroppedRowSummary"];
export type TopicItemsCourse = components["schemas"]["TopicItemsCourse"];
export type TopicItemsCourseAmount = components["schemas"]["TopicItemsCourseAmount"];
export type TopicItemsCourseSeries = components["schemas"]["TopicItemsCourseSeries"];
export type TopicItemsCourseYear = components["schemas"]["TopicItemsCourseYear"];
export type TopicList = operations["getTopics"]["responses"]["200"]["content"]["application/json"];
export type TopicMeasure = components["schemas"]["TopicMeasure"];
export type TopicPart = components["schemas"]["TopicPart"];
export type TopicPartRef = components["schemas"]["TopicPartRef"];
export type TopicPartsSupplement = components["schemas"]["TopicPartsSupplement"];
export type TopicSupplementChange = components["schemas"]["TopicSupplementChange"];
export type TopicYear = components["schemas"]["TopicYear"];
export type TopicYearSupplement = components["schemas"]["TopicYearSupplement"];
export { ACCOUNTS_COLUMN_CHECK_REFREEZE_HINT, CASH_CHECK_REFREEZE_HINT, SCHEDULES_REFREEZE_HINT };

export type UnreadablePage = components["schemas"]["UnreadablePage"];
export type UnreadableSchedulePage = components["schemas"]["UnreadableSchedulePage"];
export type UnitDetail = operations["getUnit"]["responses"]["200"]["content"]["application/json"];
export type UnitLink = components["schemas"]["UnitLink"];
export type UnitMove = components["schemas"]["UnitMove"];
export type UnitRef = components["schemas"]["UnitRef"];
export type WholeBudgetFinancialDiff = components["schemas"]["WholeBudgetFinancialDiff"];
export type WholeBudgetInterestYear = components["schemas"]["WholeBudgetInterestYear"];
export type WholeBudgetResultDiff = components["schemas"]["WholeBudgetResultDiff"];
export type YearComparisons = operations["getComparisons"]["responses"]["200"]["content"]["application/json"];
export type YearComparisonView = components["schemas"]["YearComparisonView"];
export type YearSource = components["schemas"]["YearSource"];

export interface SelectedMunicipality {
	release: Release;
	area: Area;
	plan_years: number[];
}

const SLUG_PATTERN = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const ALLOWED_LENSES: ReadonlySet<string> = new Set<LensId>(["task", "department"]);

/** Return Astro's configured `site` URL during static route discovery when available. */
export function resolveConfiguredSite(): URL | undefined {
	const raw = typeof import.meta.env?.SITE === "string" ? import.meta.env.SITE : undefined;
	return raw ? new URL(raw) : undefined;
}

/** Resolve the active frozen-API directory from HAUSHALT_API_DIR. */
export function resolveApiDir(): string {
	return resolveRequiredApiDir("HAUSHALT_API_DIR");
}

function assertPlanYear(planYear: number): void {
	if (!Number.isInteger(planYear) || planYear < 1900 || planYear > 9999) {
		throw new Error(`Invalid plan_year "${String(planYear)}": expected an integer budget year.`);
	}
}

function assertLens(lens: LensId): void {
	if (!ALLOWED_LENSES.has(lens)) {
		throw new Error(`Invalid lens "${String(lens)}": allowed values are task, department.`);
	}
}

function assertSlug(slug: string): void {
	if (!SLUG_PATTERN.test(slug)) {
		throw new Error(`Invalid unit slug "${slug}": expected lowercase alphanumeric segments separated by hyphens.`);
	}
}

async function readFrozenJson<T>(operationPath: string): Promise<T> {
	return readFrozenJsonAt<T>(resolveApiDir(), operationPath, { envVar: "HAUSHALT_API_DIR" });
}

/** List every municipality with a released budget and its plan years. */
export async function listBudgets(): Promise<BudgetList> {
	return readFrozenJson<BudgetList>("/v1/budget");
}

function formatAvailableMunicipalities(budgetList: BudgetList): string {
	return formatAvailableAreas(budgetList.budgets.map((entry) => entry.area));
}

/**
 * Resolve the single municipality this build renders.
 * Reads optional HAUSHALT_ARS: when set, selects that municipality or fails
 * listing all available ones; when unset, succeeds only if the release holds
 * exactly one municipality and otherwise fails listing all available ones.
 */
export async function resolveMunicipality(): Promise<SelectedMunicipality> {
	const budgetList = await listBudgets();
	if (budgetList.budgets.length === 0) {
		throw new Error("Release contains no municipalities in /v1/budget.");
	}

	const rawArs = process.env.HAUSHALT_ARS?.trim();
	if (rawArs) {
		const match = budgetList.budgets.find((entry) => entry.area.ars === rawArs);
		if (!match) {
			throw new Error(
				`HAUSHALT_ARS="${rawArs}" is not in this release. Available municipalities: ${formatAvailableMunicipalities(budgetList)}.`,
			);
		}
		return {
			release: budgetList.release,
			area: match.area,
			plan_years: match.plan_years,
		};
	}

	if (budgetList.budgets.length > 1) {
		throw new Error(
			`Release holds ${budgetList.budgets.length} municipalities; set HAUSHALT_ARS to choose one. Available municipalities: ${formatAvailableMunicipalities(budgetList)}.`,
		);
	}

	const only = budgetList.budgets[0];
	return {
		release: budgetList.release,
		area: only.area,
		plan_years: only.plan_years,
	};
}

/** Read one municipality's released plans, newest first. */
export async function getBudget(ars: string): Promise<Budget> {
	assertArs(ars);
	const raw = await readFrozenJson<Budget>(`/v1/budget/${ars}`);
	for (const plan of raw.plans) {
		validateDocumentCorrections(plan.document.corrections, `/v1/budget/${ars} plan ${plan.plan_year}`);
	}
	return raw;
}

/** List the official documents for a municipality, newest plan first. */
export async function listDocuments(ars: string): Promise<DocumentList> {
	assertArs(ars);
	const raw = await readFrozenJson<DocumentList>(`/v1/budget/${ars}/documents`);
	for (const doc of raw.documents) {
		validateDocumentCorrections(doc.corrections, `/v1/budget/${ars}/documents (${doc.kind} ${doc.plan_year})`);
	}
	return raw;
}

/**
 * Read the municipality's preliminary-report tax overview (§ 6 Abs. 1 Nr. 1 GemHVO),
 * returning null when the release predates `tax-overview.json`.
 */
export async function getTaxOverview(ars: string): Promise<TaxOverview | null> {
	assertArs(ars);
	const apiDir = resolveApiDir();
	const filePath = path.join(apiDir, "v1", "budget", ars, "tax-overview.json");
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			return null;
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	try {
		return JSON.parse(content) as TaxOverview;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
}

/**
 * Read the municipality's curated everyday topics (`getTopics`), validated during
 * release and pre-aggregated across every released plan, supplement and accounts year.
 * Aborts loudly with an explicit release-and-freeze-again instruction when the
 * frozen release predates `topics.json`.
 */
export async function getTopics(ars: string): Promise<TopicList> {
	assertArs(ars);
	const apiDir = resolveApiDir();
	const opPath = `/v1/budget/${ars}/topics`;
	const filePath = path.join(apiDir, "v1", "budget", ars, "topics.json");
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen topics answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${TOPICS_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	let parsed: TopicList;
	try {
		parsed = JSON.parse(content) as TopicList;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
	validateTopicsPayload(parsed, opPath);
	return parsed;
}

/**
 * Read the municipality's multi-year node series, whole-budget investments trend,
 * and explicit unit links (`getSeries`). Aborts with a release-and-freeze-again
 * instruction when the frozen release predates `series.json`.
 */
export async function getSeries(ars: string): Promise<SeriesList> {
	assertArs(ars);
	const apiDir = resolveApiDir();
	const opPath = `/v1/budget/${ars}/series`;
	const filePath = path.join(apiDir, "v1", "budget", ars, "series.json");
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen series answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${SERIES_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	let parsed: SeriesList;
	try {
		parsed = JSON.parse(content) as SeriesList;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
	validateSeriesPayload(parsed, opPath);
	return parsed;
}

/**
 * Read same-year other-basis and previous-year node comparisons for one fiscal
 * year (`getComparisons`). Aborts with a release-and-freeze-again instruction
 * when the frozen release predates `comparisons/{fiscal_year}.json`.
 */
export async function getComparisons(ars: string, fiscalYear: number): Promise<YearComparisons> {
	assertArs(ars);
	assertPlanYear(fiscalYear);
	const apiDir = resolveApiDir();
	const opPath = `/v1/budget/${ars}/comparisons/${fiscalYear}`;
	const filePath = path.join(apiDir, "v1", "budget", ars, "comparisons", `${fiscalYear}.json`);
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen comparisons answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${COMPARISONS_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	let parsed: YearComparisons;
	try {
		parsed = JSON.parse(content) as YearComparisons;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
	validateComparisonsPayload(parsed, opPath);
	return parsed;
}

/**
 * Read whole-budget money-flow streams and the release-time euro check for one
 * fiscal year (`getFlow`). Aborts with a release-and-freeze-again instruction
 * when the frozen release predates `flow/{fiscal_year}.json` or lacks check data.
 */
export async function getFlow(ars: string, fiscalYear: number): Promise<MoneyFlow> {
	assertArs(ars);
	assertPlanYear(fiscalYear);
	const apiDir = resolveApiDir();
	const opPath = `/v1/budget/${ars}/flow/${fiscalYear}`;
	const filePath = path.join(apiDir, "v1", "budget", ars, "flow", `${fiscalYear}.json`);
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen flow answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${FLOW_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	let parsed: MoneyFlow;
	try {
		parsed = JSON.parse(content) as MoneyFlow;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
	validateFlowPayload(parsed, opPath);
	return parsed;
}

/**
 * Read whole-budget financial figures, leaf investment unit breakdown, and the
 * release-time units-vs-root check for one fiscal year (`getInvestments`).
 * Aborts with a release-and-freeze-again instruction when the frozen release
 * predates `investments/{fiscal_year}.json` or lacks check data.
 */
export async function getInvestments(ars: string, fiscalYear: number): Promise<Investments> {
	assertArs(ars);
	assertPlanYear(fiscalYear);
	const apiDir = resolveApiDir();
	const opPath = `/v1/budget/${ars}/investments/${fiscalYear}`;
	const filePath = path.join(apiDir, "v1", "budget", ars, "investments", `${fiscalYear}.json`);
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen investments answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${INVESTMENTS_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	let parsed: Investments;
	try {
		parsed = JSON.parse(content) as Investments;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
	validateInvestmentsPayload(parsed, opPath);
	return parsed;
}

interface CachedSupplementsEntry {
	mtimeMs: number;
	size: number;
	value: Supplements;
}

const supplementsCache = new Map<string, CachedSupplementsEntry>();

/**
 * Read all supplementary-budget before/after answers and release-time checks
 * for one municipality (`getSupplements`). Aborts with a release-and-freeze-again
 * instruction when the frozen release predates `supplements.json` or lacks check data.
 * Cached per resolved `(HAUSHALT_API_DIR, ars)` and `(mtimeMs, size)` so multi-page
 * static builds read and validate the payload once.
 */
export async function getSupplements(ars: string): Promise<Supplements> {
	assertArs(ars);
	const apiDir = resolveApiDir();
	const opPath = `/v1/budget/${ars}/supplements`;
	const filePath = path.join(apiDir, "v1", "budget", ars, "supplements.json");
	const cacheKey = `${path.resolve(apiDir)}\0${ars}`;
	let info: { mtimeMs: number; size: number };
	try {
		const st = await stat(filePath);
		info = { mtimeMs: st.mtimeMs, size: st.size };
	} catch (error) {
		supplementsCache.delete(cacheKey);
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen supplements answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${SUPPLEMENTS_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	const cached = supplementsCache.get(cacheKey);
	if (cached && cached.mtimeMs === info.mtimeMs && cached.size === info.size) {
		return cached.value;
	}
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		supplementsCache.delete(cacheKey);
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen supplements answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${SUPPLEMENTS_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	let parsed: Supplements;
	try {
		parsed = JSON.parse(content) as Supplements;
	} catch (error) {
		supplementsCache.delete(cacheKey);
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
	validateSupplementsPayload(parsed, opPath);
	supplementsCache.set(cacheKey, { mtimeMs: info.mtimeMs, size: info.size, value: parsed });
	return parsed;
}

interface CachedCaveatsEntry {
	mtimeMs: number;
	size: number;
	value: Caveats;
}

const caveatsCache = new Map<string, CachedCaveatsEntry>();

/**
 * Read all precomputed caveat answers (measure-level correction impacts,
 * correction groups, unused-row corrections, withheld tables, figure kinds,
 * and release-time caveat checks) for one municipality (`getCaveats`).
 * Aborts with a release-and-freeze-again instruction when the frozen release
 * predates `caveats.json` or lacks check data.
 */
export async function getCaveats(ars: string): Promise<Caveats> {
	assertArs(ars);
	const apiDir = resolveApiDir();
	const opPath = `/v1/budget/${ars}/caveats`;
	const filePath = path.join(apiDir, "v1", "budget", ars, "caveats.json");
	const cacheKey = `${path.resolve(apiDir)}\0${ars}`;
	let info: { mtimeMs: number; size: number };
	try {
		const st = await stat(filePath);
		info = { mtimeMs: st.mtimeMs, size: st.size };
	} catch (error) {
		caveatsCache.delete(cacheKey);
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen caveats answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${CAVEATS_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	const cached = caveatsCache.get(cacheKey);
	if (cached && cached.mtimeMs === info.mtimeMs && cached.size === info.size) {
		return cached.value;
	}
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		caveatsCache.delete(cacheKey);
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen caveats answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${CAVEATS_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	let parsed: Caveats;
	try {
		parsed = JSON.parse(content) as Caveats;
	} catch (error) {
		caveatsCache.delete(cacheKey);
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
	validateCaveatsPayload(parsed, opPath);
	caveatsCache.set(cacheKey, { mtimeMs: info.mtimeMs, size: info.size, value: parsed });
	return parsed;
}

/** Read one fiscal year's released annual accounts, its statements by kind and cross-document checks. */
export async function getAccounts(ars: string, fiscalYear: number): Promise<AnnualAccounts> {
	assertArs(ars);
	assertPlanYear(fiscalYear);
	const opPath = `/v1/budget/${ars}/accounts/${fiscalYear}`;
	const raw = await readFrozenJson<AnnualAccounts>(opPath);
	validateKindEntries(raw.result, `${opPath} result`);
	validateKindEntries(raw.financial, `${opPath} financial`);
	validateDocumentCorrections(raw.document.corrections, opPath);
	validateAccountsColumnChecks(raw.checks, opPath);
	// Older frozen releases omit `items` on AnnualAccounts rows; default missing arrays to []
	// so builds against older releases keep working without page changes.
	return {
		...raw,
		result: raw.result.map((row) => (Array.isArray(row.items) ? row : { ...row, items: [] })),
		financial: raw.financial.map((row) => (Array.isArray(row.items) ? row : { ...row, items: [] })),
	};
}

/**
 * Read one fiscal year's ordinary income by kind and account, release row-sum
 * checks, and payments passed on to district and state (`getIncome`).
 * Aborts loudly with an explicit release-and-freeze-again instruction when the
 * frozen release predates `income/{fiscal_year}.json` (Requirement 6).
 */
export async function getIncome(ars: string, fiscalYear: number): Promise<Income> {
	assertArs(ars);
	assertPlanYear(fiscalYear);
	const apiDir = resolveApiDir();
	const opPath = `/v1/budget/${ars}/income/${fiscalYear}`;
	const filePath = path.join(apiDir, "v1", "budget", ars, "income", `${fiscalYear}.json`);
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen income answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${INCOME_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	let raw: Income;
	try {
		raw = JSON.parse(content) as Income;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
	validateIncomePayload(raw, opPath);
	return raw;
}

/**
 * Read the municipality's released statutory schedules (`getSchedules`: debt,
 * maturities, reserves, provisions, cash-flow memo, checks and debt per resident).
 * Aborts loudly with an explicit release-and-freeze-again instruction when the
 * frozen release predates `schedules.json`.
 */
export async function getSchedules(ars: string): Promise<StatutorySchedules> {
	assertArs(ars);
	const apiDir = resolveApiDir();
	const opPath = `/v1/budget/${ars}/schedules`;
	const filePath = path.join(apiDir, "v1", "budget", ars, "schedules.json");
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		if ((error as { code?: unknown } | null)?.code === "ENOENT") {
			throw new Error(
				`Missing frozen schedules answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}"). ${SCHEDULES_REFREEZE_HINT}`,
				{ cause: error },
			);
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	let raw: StatutorySchedules;
	try {
		raw = JSON.parse(content) as StatutorySchedules;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
	validateSchedulesPayload(raw, opPath);
	return raw;
}

/** Read one budget plan with its columns, totals and lenses. */
export async function getPlan(ars: string, planYear: number): Promise<Plan> {
	assertArs(ars);
	assertPlanYear(planYear);
	const opPath = `/v1/budget/${ars}/plans/${planYear}`;
	const raw = await readFrozenJson<Plan>(opPath);
	validateDocumentCorrections(raw.document.corrections, opPath);
	return raw;
}

export const LENS_UNIT_REFREEZE_HINT =
	"Release and freeze again with `just budget-release` and `just budget-freeze` (published.haushalt_lens_unit_check).";

function validateLensTree(tree: LensTree, opPath: string): LensTree {
	const chk = tree.unit_agreement_check;
	if (
		chk?.status !== "ok" ||
		typeof chk.plan_year !== "number" ||
		typeof chk.shared_unit_count !== "number" ||
		typeof chk.financial_unit_count !== "number"
	) {
		throw new Error(
			`Frozen lens answer at ${opPath} is missing a verified unit_agreement_check. ${LENS_UNIT_REFREEZE_HINT}`,
		);
	}
	for (const node of tree.nodes) {
		validateKindEntries(node.kinds, `${opPath} node ${node.id} kinds`);
		validateKindEntries(node.financial_kinds, `${opPath} node ${node.id} financial_kinds`);
	}
	return tree;
}

/** Read a plan's node tree under one lens (`task` or `department`). */
export async function getLens(ars: string, planYear: number, lens: LensId): Promise<LensTree> {
	assertArs(ars);
	assertPlanYear(planYear);
	assertLens(lens);
	const opPath = `/v1/budget/${ars}/plans/${planYear}/lenses/${lens}`;
	return validateLensTree(await readFrozenJson<LensTree>(opPath), opPath);
}

/** Read one budget unit with its trails, children and line-by-line tables. */
export async function getUnit(ars: string, planYear: number, slug: string): Promise<UnitDetail> {
	assertArs(ars);
	assertPlanYear(planYear);
	assertSlug(slug);
	const opPath = `/v1/budget/${ars}/plans/${planYear}/units/${slug}`;
	const raw = await readFrozenJson<UnitDetail>(opPath);
	validateTableLines(raw.tables, opPath);
	validateDocumentCorrections(raw.document.corrections, opPath);
	return raw;
}

/** Return a mtime+size fingerprint for a plan's frozen JSON files, or null if any cannot be stat'd. */
export async function fingerprintPlanFiles(
	ars: string,
	planYear: number,
	lenses: readonly LensId[] = [],
): Promise<string | null> {
	assertArs(ars);
	assertPlanYear(planYear);
	const apiDir = resolveApiDir();
	const relPaths = [
		`v1/budget/${ars}/plans/${planYear}.json`,
		...lenses.map((lens) => `v1/budget/${ars}/plans/${planYear}/lenses/${lens}.json`),
	];
	const parts: string[] = [];
	for (const rel of relPaths) {
		try {
			const info = await stat(path.join(apiDir, rel));
			parts.push(`${info.mtimeMs}:${info.size}`);
		} catch {
			return null;
		}
	}
	return parts.join("|");
}

export interface ReleaseManifestAssigned {
	plan_year: number;
	unit: {
		slug: string;
		level: string;
		key: string | null;
		name: string;
	};
	code: string;
	reason: string;
}

export interface ReleaseManifest {
	files: ReleaseManifestFile[];
	assigned?: ReleaseManifestAssigned[];
}

let cachedManifestKey: string | null = null;
let cachedManifestValue: ReleaseManifest | null = null;

/**
 * Read `manifest.json` from the release directory beside HAUSHALT_API_DIR when
 * present, returning null for bare API-only fixtures that carry no manifest.
 */
export async function readReleaseManifest(): Promise<ReleaseManifest | null> {
	const apiDir = resolveApiDir();
	const manifestPath = path.join(path.dirname(apiDir), "manifest.json");
	let info: { mtimeMs: number; size: number };
	try {
		info = await stat(manifestPath);
	} catch {
		return null;
	}
	const cacheKey = `${manifestPath}|${info.mtimeMs}|${info.size}`;
	if (cachedManifestKey === cacheKey) {
		return cachedManifestValue;
	}
	let raw: string;
	try {
		raw = await readFile(manifestPath, "utf8");
	} catch {
		return null;
	}
	let parsed: unknown;
	try {
		parsed = JSON.parse(raw);
	} catch {
		return null;
	}
	const files = parseReleaseManifestFiles(parsed);
	if (!files) {
		return null;
	}
	const assigned: ReleaseManifestAssigned[] = [];
	const rawAssigned = (parsed as { assigned?: unknown }).assigned;
	if (Array.isArray(rawAssigned)) {
		for (const entry of rawAssigned) {
			if (typeof entry !== "object" || entry === null) continue;
			const item = entry as {
				plan_year?: unknown;
				unit?: unknown;
				code?: unknown;
				reason?: unknown;
			};
			if (
				typeof item.plan_year !== "number" ||
				typeof item.code !== "string" ||
				typeof item.reason !== "string" ||
				typeof item.unit !== "object" ||
				item.unit === null
			) {
				continue;
			}
			const unit = item.unit as { slug?: unknown; level?: unknown; key?: unknown; name?: unknown };
			if (typeof unit.slug !== "string" || typeof unit.level !== "string" || typeof unit.name !== "string") {
				continue;
			}
			assigned.push({
				plan_year: item.plan_year,
				unit: {
					slug: unit.slug,
					level: unit.level,
					key: typeof unit.key === "string" ? unit.key : null,
					name: unit.name,
				},
				code: item.code,
				reason: item.reason,
			});
		}
	}
	const result: ReleaseManifest = { files, assigned };
	cachedManifestKey = cacheKey;
	cachedManifestValue = result;
	return result;
}

/**
 * Return the reviewed product-framework assignment entry from `manifest.json`
 * when a unit's code was assigned by the release rather than printed in the
 * original plan, or null when the plan printed the code (or no assignment exists).
 */
export async function getAssignedCodeForUnit(planYear: number, slug: string): Promise<ReleaseManifestAssigned | null> {
	const manifest = await readReleaseManifest();
	if (!manifest?.assigned || manifest.assigned.length === 0) return null;
	return manifest.assigned.find((entry) => entry.plan_year === planYear && entry.unit.slug === slug) ?? null;
}

const RELEASE_FILE_ORDER = [
	"amounts.csv",
	"amounts.parquet",
	"units.csv",
	"documents.csv",
	"tax_overview.csv",
	"schedule_tables.csv",
	"schedules.csv",
	"schedule_checks.csv",
	"datapackage.json",
	"manifest.json",
	"LICENSE.txt",
];

/**
 * Return the ordered list of top-level files deployed for this release.
 * Reads `manifest.json` beside HAUSHALT_API_DIR and never invents file names
 * when no manifest is present.
 */
export async function getReleaseFileList(): Promise<string[]> {
	return orderReleaseFileList(await readReleaseManifest(), RELEASE_FILE_ORDER);
}

export type OpenApiDataset = "haushalt" | "bevoelkerung" | "finanzstatistik";

/** Read a single-source OpenAPI specification from `spec/api/<dataset>.openapi.yaml`. */
export async function readOpenApiSpec(dataset: OpenApiDataset = "haushalt"): Promise<string> {
	const relPath = `spec/api/${dataset}.openapi.yaml`;
	let dir = process.cwd();
	for (let depth = 0; depth < 6; depth++) {
		const candidate = path.join(dir, relPath);
		try {
			return await readFile(candidate, "utf8");
		} catch {
			const parent = path.dirname(dir);
			if (parent === dir) break;
			dir = parent;
		}
	}
	throw new Error(`Could not locate ${relPath} above current working directory.`);
}
