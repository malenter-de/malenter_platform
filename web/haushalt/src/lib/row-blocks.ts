// Shared helpers for reading statutory row metadata (block, total, plain_de/en,
// slug_de/en) delivered by the read API on KindFigures, AccountsKindFigures,
// Table lines, and amend Corrections.
// The portal never knows model-form row numbers; missing block metadata aborts
// the build telling the operator to release and freeze again.

import type { Locale } from "web-shared/locales";
import { copy } from "../copy/index.ts";
import type {
	AccountsChecks,
	AccountsKindFigures,
	CashCheckStatus,
	CaveatCheckStatus,
	CaveatCheckSummary,
	Caveats,
	Correction,
	FigureKind,
	FlowCheckStatus,
	Income,
	IncomeView,
	Investments,
	InvestmentsView,
	InvestmentUnitsCheckStatus,
	KindFigures,
	MoneyFlow,
	MoneyFlowView,
	RowBlock,
	SeriesList,
	StatutorySchedules,
	SupplementCheckStatus,
	Supplements,
	Table,
	TopicList,
	YearComparisons,
	YearComparisonView,
} from "./api/index.ts";

export const VALID_ROW_BLOCKS: ReadonlySet<RowBlock> = new Set<RowBlock>([
	"ordinary_income",
	"ordinary_expenses",
	"ordinary_result",
	"financial",
	"result_before_internal",
	"internal",
	"result",
	"closing",
	"operating_in",
	"operating_out",
	"operating",
	"investing_in",
	"investing_out",
	"investing",
	"third_party_funds",
	"balance",
	"financing",
	"cash",
]);

/** Balance/result blocks whose total rows carry an explicit +/- sign when formatted. */
const SIGNED_TOTAL_BLOCKS: ReadonlySet<RowBlock> = new Set<RowBlock>([
	"ordinary_result",
	"financial",
	"result_before_internal",
	"result",
	"closing",
	"operating",
	"investing",
	"third_party_funds",
	"balance",
	"financing",
	"cash",
]);

/** Semantic English address parts delivered by the API for cross-cutting income/levy/flow roles. */
export const KIND_SLUG_TAXES = "taxes";
export const KIND_SLUG_STAFF = "staff";
export const KIND_SLUG_TRANSFERS = "transfers";
export const KIND_SLUG_OTHER_INCOME = "other-income";

/** Semantic English slugs delivered by the API for cash-balance block rows. */
export const CASH_SLUG_CHANGE = "change-in-cash";
export const CASH_SLUG_OPENING = "opening-cash";
export const CASH_SLUG_OTHER_OUT = "other-non-budgetary-outflows";
export const CASH_SLUG_OTHER_IN = "other-non-budgetary-inflows";
export const CASH_SLUG_CLOSING = "closing-cash";

const REFREEZE_HINT =
	"This data release was frozen without row block metadata. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const INCOME_REFREEZE_HINT =
	"This data release predates `getIncome` answers. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const TOPICS_REFREEZE_HINT =
	"This data release predates `getTopics` answers. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const TOPICS_QUESTIONS_STALE_HINT =
	"instance.toml [questions] changed since this release was frozen. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const SERIES_REFREEZE_HINT =
	"This data release predates `getSeries` answers. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const COMPARISONS_REFREEZE_HINT =
	"This data release predates `getComparisons` answers. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const FLOW_REFREEZE_HINT =
	"This data release predates `getFlow` answers or `published.haushalt_flow_check`. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const INVESTMENTS_REFREEZE_HINT =
	"This data release predates `getInvestments` answers or `published.haushalt_investment_check`. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const SUPPLEMENTS_REFREEZE_HINT =
	"This data release predates `getSupplements` answers or `published.haushalt_supplement_check`. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const CAVEATS_REFREEZE_HINT =
	"This data release predates `getCaveats` answers or `published.haushalt_caveat_check`. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const CASH_CHECK_REFREEZE_HINT =
	"This data release predates `published.haushalt_cash_check`. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const ACCOUNTS_COLUMN_CHECK_REFREEZE_HINT =
	"This data release predates `published.haushalt_accounts_column_check`. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const SCHEDULES_REFREEZE_HINT =
	"This data release predates `getSchedules` answers or `published.haushalt_schedule_check` (migration 0039). Run `just budget-load`, `just budget-release`, and `just budget-freeze` again before building the portal.";

const VALID_CASH_CHECK_STATUSES: ReadonlySet<CashCheckStatus> = new Set<CashCheckStatus>([
	"ok",
	"not_comparable",
	"partial_original_basis",
	"absent",
]);

const VALID_CAVEAT_CHECK_STATUSES: ReadonlySet<CaveatCheckStatus> = new Set<CaveatCheckStatus>(["none", "checked"]);

const VALID_FIGURE_KINDS: ReadonlySet<FigureKind> = new Set<FigureKind>([
	"planned",
	"preliminary_result",
	"annual_accounts",
	"financial_planning",
]);

const VALID_SUPPLEMENT_CHECK_STATUSES: ReadonlySet<SupplementCheckStatus> = new Set<SupplementCheckStatus>([
	"none",
	"verified",
	"derived",
]);

const VALID_FLOW_CHECK_STATUSES: ReadonlySet<FlowCheckStatus> = new Set<FlowCheckStatus>([
	"ok",
	"no_figures",
	"no_kinds",
	"non_positive",
	"mismatch",
]);

const VALID_INVESTMENT_CHECK_STATUSES: ReadonlySet<InvestmentUnitsCheckStatus> = new Set<InvestmentUnitsCheckStatus>([
	"exact",
	"undistributed",
	"exceeds_root",
	"accounts_diff",
	"unverified",
]);

export function assertValidRowBlock(block: unknown, context: string): asserts block is RowBlock {
	if (typeof block !== "string" || !VALID_ROW_BLOCKS.has(block as RowBlock)) {
		throw new Error(`Missing or invalid row block on ${context}. ${REFREEZE_HINT}`);
	}
}

export function requireRowBlock(entry: { block?: RowBlock | null; row?: number | null }, context: string): RowBlock {
	assertValidRowBlock(entry.block, context);
	return entry.block;
}

export function isSignedTotalBlock(block: RowBlock): boolean {
	return SIGNED_TOTAL_BLOCKS.has(block);
}

export interface RowMetaLike {
	row?: number;
	block?: RowBlock | null;
	plain_de?: string | null;
	plain_en?: string | null;
	slug_de?: string | null;
	slug_en?: string | null;
	label?: string | null;
}

/** Return the API's plain-language display name for a kind or table line in `locale`, or null if absent. */
export function rowPlainName(entry: RowMetaLike | null | undefined, locale: Locale): string | null {
	if (!entry) return null;
	const raw = locale === "de" ? entry.plain_de : entry.plain_en;
	return typeof raw === "string" && raw.trim().length > 0 ? raw.trim() : null;
}

/**
 * Return a kind's plain name with the portal's short explanation in brackets, for lists that
 * introduce the kinds to readers ("Abschreibungen (Wertverlust von Gebäuden und Anlagen)").
 */
export function everydayKindName(
	kind: { plainDe?: string | null; plainEn?: string | null; slugEn?: string | null },
	locale: Locale,
): string | null {
	const plain = rowPlainName({ plain_de: kind.plainDe, plain_en: kind.plainEn }, locale);
	const hint = kind.slugEn ? copy[locale].explain.kindHints[kind.slugEn] : undefined;
	return plain && hint ? `${plain} (${hint})` : plain;
}

/** Return the API's stable URL slug for a kind or table line in `locale`, or null if absent. */
export function rowSlug(entry: RowMetaLike | null | undefined, locale: Locale): string | null {
	if (!entry) return null;
	const raw = locale === "de" ? entry.slug_de : entry.slug_en;
	return typeof raw === "string" && raw.trim().length > 0 ? raw.trim() : null;
}

/** Find a kind entry by its canonical English address part (`slug_en`), optionally constrained by `block`. */
export function findKindBySlugEn<T extends { block?: RowBlock | null; slug_en?: string | null }>(
	kinds: readonly T[] | null | undefined,
	slugEn: string,
	block?: RowBlock,
): T | null {
	if (!kinds || kinds.length === 0) return null;
	return kinds.find((k) => k.slug_en === slugEn && (block === undefined || k.block === block)) ?? null;
}

function validateIncomeView(view: IncomeView | null | undefined, context: string): void {
	if (!view || !Array.isArray(view.kinds)) {
		throw new Error(`Invalid income view on ${context}. ${INCOME_REFREEZE_HINT}`);
	}
	for (const kind of view.kinds) {
		assertValidRowBlock(kind.block, `${context} kind row ${kind.row}`);
		if (!kind.check || typeof kind.check.status !== "string") {
			throw new Error(`Missing income row check on ${context} kind ${kind.slug_en}. ${INCOME_REFREEZE_HINT}`);
		}
		if (kind.positive_parts_sum_eur === undefined) {
			throw new Error(`Missing \`positive_parts_sum_eur\` on ${context} kind ${kind.slug_en}. ${INCOME_REFREEZE_HINT}`);
		}
	}
	if (view.levies) {
		assertValidRowBlock(view.levies.transfers.block, `${context} levies transfers`);
		assertValidRowBlock(view.levies.interest.block, `${context} levies interest`);
	}
}

/** Validate a frozen `getIncome` answer, failing loudly if it predates `getIncome` or lacks blocks/checks. */
export function validateIncomePayload(income: Income | null | undefined, context: string): void {
	if (!income || typeof income !== "object" || !income.default) {
		throw new Error(`Missing or invalid income answer on ${context}. ${INCOME_REFREEZE_HINT}`);
	}
	validateIncomeView(income.default, `${context} default`);
	if (income.planned !== null && income.planned !== undefined) {
		validateIncomeView(income.planned, `${context} planned`);
	}
	if (income.plan_actual !== null && income.plan_actual !== undefined) {
		validateIncomeView(income.plan_actual, `${context} plan_actual`);
	}
	if (income.original_plan !== null && income.original_plan !== undefined) {
		validateIncomeView(income.original_plan, `${context} original_plan`);
	}
}

/** Validate a frozen `getTopics` answer, failing loudly if it predates `getTopics` or lacks required fields. */
export function validateTopicsPayload(payload: TopicList | null | undefined, context: string): void {
	if (!payload || typeof payload !== "object" || !Array.isArray(payload.topics)) {
		throw new Error(`Missing or invalid topics answer on ${context}. ${TOPICS_REFREEZE_HINT}`);
	}
	if (!Array.isArray(payload.whole_budget_interest)) {
		throw new Error(`Missing \`whole_budget_interest\` on ${context}. ${TOPICS_REFREEZE_HINT}`);
	}
	if (!Array.isArray(payload.question_targets)) {
		throw new Error(`Missing \`question_targets\` on ${context}. ${TOPICS_REFREEZE_HINT}`);
	}
	for (const topic of payload.topics) {
		if (!topic || typeof topic.id !== "string" || !Array.isArray(topic.years)) {
			throw new Error(`Malformed topic entry on ${context}. ${TOPICS_REFREEZE_HINT}`);
		}
		for (const yr of topic.years) {
			if (
				!yr ||
				typeof yr !== "object" ||
				typeof yr.fiscal_year !== "number" ||
				!("amount_eur" in yr) ||
				(yr.amount_eur !== null && typeof yr.amount_eur !== "number")
			) {
				throw new Error(`Missing or invalid \`amount_eur\` on ${context} topic "${topic.id}". ${TOPICS_REFREEZE_HINT}`);
			}
		}
	}
}

/** Validate a frozen `getSeries` answer, failing loudly if it predates `getSeries` or lacks required fields. */
export function validateSeriesPayload(payload: SeriesList | null | undefined, context: string): void {
	if (
		!payload ||
		typeof payload !== "object" ||
		!Array.isArray(payload.nodes) ||
		!Array.isArray(payload.investments_years) ||
		!Array.isArray(payload.unit_links)
	) {
		throw new Error(`Missing or invalid series answer on ${context}. ${SERIES_REFREEZE_HINT}`);
	}
	if (!payload.nodes.some((n) => n && n.kind === "root")) {
		throw new Error(`Missing \`root\` node on ${context}. ${SERIES_REFREEZE_HINT}`);
	}
	if (!payload.tax_and_levy_history || !Array.isArray(payload.tax_and_levy_history.lines)) {
		throw new Error(`Missing \`tax_and_levy_history\` on ${context}. ${SERIES_REFREEZE_HINT}`);
	}
	for (const node of payload.nodes) {
		if (!node || typeof node.id !== "string" || !Array.isArray(node.years) || !Array.isArray(node.parts)) {
			throw new Error(`Malformed node series entry on ${context}. ${SERIES_REFREEZE_HINT}`);
		}
		for (const yr of node.years) {
			for (const basis of ["actual", "planned"] as const) {
				const bp = yr?.[basis];
				if (bp !== null && bp !== undefined && !Array.isArray(bp.expenses_corrections)) {
					throw new Error(
						`Missing \`expenses_corrections\` on ${context} node "${node.id}" ${yr.fiscal_year}/${basis}. ${SERIES_REFREEZE_HINT}`,
					);
				}
			}
		}
	}
}

function validateComparisonView(view: YearComparisonView | null | undefined, context: string): void {
	if (!view || typeof view !== "object" || !view.lenses || typeof view.lenses !== "object") {
		throw new Error(`Invalid comparisons view on ${context}. ${COMPARISONS_REFREEZE_HINT}`);
	}
	if (!Array.isArray(view.whole_budget_result_diffs)) {
		throw new Error(`Missing \`whole_budget_result_diffs\` on ${context}. ${COMPARISONS_REFREEZE_HINT}`);
	}
	for (const [lensName, lens] of Object.entries(view.lenses)) {
		if (!lens) continue;
		if (!Array.isArray(lens.nodes) || !lens.nodes.some((node) => node && node.id === "root")) {
			throw new Error(`Missing root node on ${context} ${lensName} lens. ${COMPARISONS_REFREEZE_HINT}`);
		}
		for (const node of lens.nodes) {
			if (
				!node ||
				typeof node !== "object" ||
				!Array.isArray(node.current_plan_all_result_corrections) ||
				!Array.isArray(node.current_plan_descendant_corrected_unit_slugs) ||
				!Array.isArray(node.current_accounts_all_result_corrections) ||
				!Array.isArray(node.current_accounts_descendant_corrected_unit_slugs) ||
				typeof node.current_income_corrected !== "boolean" ||
				typeof node.current_expenses_corrected !== "boolean" ||
				typeof node.current_result_corrected !== "boolean"
			) {
				throw new Error(
					`Missing correction fields on ${context} ${lensName} node "${node?.id ?? "unknown"}". ${COMPARISONS_REFREEZE_HINT}`,
				);
			}
		}
	}
}

/** Validate a frozen `getComparisons` answer, failing loudly if it predates `getComparisons`. */
export function validateComparisonsPayload(payload: YearComparisons | null | undefined, context: string): void {
	if (!payload || typeof payload !== "object" || !payload.default) {
		throw new Error(`Missing or invalid comparisons answer on ${context}. ${COMPARISONS_REFREEZE_HINT}`);
	}
	validateComparisonView(payload.default, `${context} default`);
	if (payload.planned !== null && payload.planned !== undefined) {
		validateComparisonView(payload.planned, `${context} planned`);
	}
}

function validateFlowView(view: MoneyFlowView | null | undefined, context: string): void {
	if (
		!view ||
		typeof view !== "object" ||
		typeof view.available !== "boolean" ||
		typeof view.held_back_count !== "number" ||
		!view.check ||
		typeof view.check.status !== "string" ||
		!VALID_FLOW_CHECK_STATUSES.has(view.check.status as FlowCheckStatus)
	) {
		throw new Error(`Missing or invalid money-flow check or held_back_count on ${context}. ${FLOW_REFREEZE_HINT}`);
	}
	for (const list of [
		view.left_items,
		view.zero_income_items,
		view.unreported_income_items,
		view.right_expense_kinds,
		view.zero_expense_kinds,
		view.unreported_expense_kinds,
	]) {
		if (!Array.isArray(list)) {
			throw new Error(`Malformed money-flow items on ${context}. ${FLOW_REFREEZE_HINT}`);
		}
		for (const item of list) {
			assertValidRowBlock(item.block, `${context} row ${item.row}`);
		}
	}
}

/** Validate a frozen `getFlow` answer, failing loudly if it predates `getFlow` or lacks stored checks. */
export function validateFlowPayload(payload: MoneyFlow | null | undefined, context: string): void {
	if (!payload || typeof payload !== "object" || !payload.default) {
		throw new Error(`Missing or invalid flow answer on ${context}. ${FLOW_REFREEZE_HINT}`);
	}
	validateFlowView(payload.default, `${context} default`);
	if (payload.planned !== null && payload.planned !== undefined) {
		validateFlowView(payload.planned, `${context} planned`);
	}
}

function validateInvestmentsView(view: InvestmentsView | null | undefined, context: string): void {
	if (
		!view ||
		typeof view !== "object" ||
		!Array.isArray(view.units) ||
		!Array.isArray(view.whole_budget_financial_diffs) ||
		!view.check ||
		typeof view.check.status !== "string" ||
		!VALID_INVESTMENT_CHECK_STATUSES.has(view.check.status as InvestmentUnitsCheckStatus)
	) {
		throw new Error(
			`Missing or invalid investment units check or whole_budget_financial_diffs on ${context}. ${INVESTMENTS_REFREEZE_HINT}`,
		);
	}
}

/** Validate a frozen `getInvestments` answer, failing loudly if it predates `getInvestments` or lacks stored checks. */
export function validateInvestmentsPayload(payload: Investments | null | undefined, context: string): void {
	if (!payload || typeof payload !== "object" || !payload.default) {
		throw new Error(`Missing or invalid investments answer on ${context}. ${INVESTMENTS_REFREEZE_HINT}`);
	}
	validateInvestmentsView(payload.default, `${context} default`);
	if (payload.planned !== null && payload.planned !== undefined) {
		validateInvestmentsView(payload.planned, `${context} planned`);
	}
}

const VALID_SUPPLEMENT_SECTION_CHECK_STATUSES = new Set(["none", "unchanged", "verified", "derived"]);

function isNonNegativeInt(value: unknown): value is number {
	return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

function validateSupplementCheckSummary(chk: Supplements["checks"][number] | null | undefined, context: string): void {
	if (
		!chk ||
		typeof chk !== "object" ||
		typeof chk.plan_year !== "number" ||
		!Number.isInteger(chk.plan_year) ||
		!isNonNegativeInt(chk.supplement_count) ||
		typeof chk.status !== "string" ||
		!VALID_SUPPLEMENT_CHECK_STATUSES.has(chk.status as SupplementCheckStatus) ||
		typeof chk.result_overall_status !== "string" ||
		!VALID_SUPPLEMENT_SECTION_CHECK_STATUSES.has(chk.result_overall_status) ||
		typeof chk.financial_overall_status !== "string" ||
		!VALID_SUPPLEMENT_SECTION_CHECK_STATUSES.has(chk.financial_overall_status) ||
		typeof chk.commitment_status !== "string" ||
		!VALID_SUPPLEMENT_SECTION_CHECK_STATUSES.has(chk.commitment_status) ||
		!isNonNegativeInt(chk.changed_units_count) ||
		!isNonNegativeInt(chk.derived_units_count) ||
		!isNonNegativeInt(chk.changed_tables_count) ||
		!isNonNegativeInt(chk.dropped_items_count) ||
		!isNonNegativeInt(chk.tax_overview_changed_count) ||
		!isNonNegativeInt(chk.tax_overview_unchanged_count)
	) {
		throw new Error(`Missing or invalid supplement check entry on ${context}. ${SUPPLEMENTS_REFREEZE_HINT}`);
	}
}

/** Validate a frozen `getSupplements` answer, failing loudly if it predates `getSupplements` or lacks stored checks. */
export function validateSupplementsPayload(payload: Supplements | null | undefined, context: string): void {
	if (
		!payload ||
		typeof payload !== "object" ||
		!Array.isArray(payload.checks) ||
		payload.checks.length === 0 ||
		!Array.isArray(payload.plans) ||
		!Array.isArray(payload.overview_years) ||
		!Array.isArray(payload.trend_nodes) ||
		!Array.isArray(payload.income_kind_years)
	) {
		throw new Error(`Missing or invalid supplements answer on ${context}. ${SUPPLEMENTS_REFREEZE_HINT}`);
	}
	for (const chk of payload.checks) {
		validateSupplementCheckSummary(chk, `${context} checks`);
	}
	for (const plan of payload.plans) {
		if (
			!plan ||
			typeof plan !== "object" ||
			typeof plan.plan_year !== "number" ||
			!Array.isArray(plan.supplements) ||
			plan.supplements.length === 0 ||
			!plan.latest_supplement ||
			typeof plan.latest_supplement !== "object" ||
			!plan.original_document ||
			typeof plan.original_document !== "object" ||
			typeof plan.result_changed !== "boolean" ||
			typeof plan.financial_changed !== "boolean" ||
			typeof plan.investments_changed !== "boolean" ||
			typeof plan.loans_changed !== "boolean" ||
			typeof plan.commitments_changed !== "boolean" ||
			!plan.result_totals ||
			typeof plan.result_totals !== "object" ||
			!Array.isArray(plan.result_totals.rows) ||
			!Array.isArray(plan.units) ||
			!Array.isArray(plan.changed_units) ||
			!Array.isArray(plan.node_changes)
		) {
			throw new Error(`Missing or invalid supplement plan entry on ${context}. ${SUPPLEMENTS_REFREEZE_HINT}`);
		}
		validateSupplementCheckSummary(plan.check, `${context} plan ${plan.plan_year} check`);
		for (const u of plan.units) {
			for (const tbl of u.tables) {
				for (const chg of tbl.changes) {
					assertValidRowBlock(chg.block, `${context} plan ${plan.plan_year} unit ${u.slug} change row ${chg.row}`);
				}
				for (const drp of tbl.dropped_accounts) {
					assertValidRowBlock(drp.block, `${context} plan ${plan.plan_year} unit ${u.slug} dropped row ${drp.row}`);
				}
			}
		}
	}
}

function validateCaveatCheckSummary(chk: CaveatCheckSummary | null | undefined, context: string): void {
	if (
		!chk ||
		typeof chk !== "object" ||
		typeof chk.sha256 !== "string" ||
		chk.sha256.length !== 64 ||
		(chk.doc_kind !== "budget_plan" && chk.doc_kind !== "supplementary_budget" && chk.doc_kind !== "annual_accounts") ||
		typeof chk.plan_year !== "number" ||
		!VALID_CAVEAT_CHECK_STATUSES.has(chk.status) ||
		typeof chk.total_corrections_count !== "number" ||
		typeof chk.group_count !== "number" ||
		typeof chk.root_result_affected_count !== "number" ||
		typeof chk.root_result_short_changed_count !== "number" ||
		typeof chk.root_financial_affected_count !== "number" ||
		typeof chk.root_financial_short_changed_count !== "number" ||
		typeof chk.unused_row_corrections_count !== "number" ||
		typeof chk.held_back_result_count !== "number" ||
		typeof chk.held_back_financial_count !== "number" ||
		!Array.isArray(chk.confirmed_complete_columns)
	) {
		throw new Error(`Missing or invalid caveat check summary on ${context}. ${CAVEATS_REFREEZE_HINT}`);
	}
}

/** Validate a frozen `getCaveats` answer, failing loudly if it predates `getCaveats` or lacks stored checks. */
export function validateCaveatsPayload(payload: Caveats | null | undefined, context: string): void {
	if (
		!payload ||
		typeof payload !== "object" ||
		!Array.isArray(payload.checks) ||
		payload.checks.length === 0 ||
		!Array.isArray(payload.documents) ||
		!Array.isArray(payload.plans) ||
		!Array.isArray(payload.accounts) ||
		!Array.isArray(payload.series)
	) {
		throw new Error(`Missing or invalid caveats answer on ${context}. ${CAVEATS_REFREEZE_HINT}`);
	}
	for (const chk of payload.checks) {
		validateCaveatCheckSummary(chk, `${context} checks`);
	}
	for (const doc of payload.documents) {
		if (
			!doc ||
			typeof doc !== "object" ||
			typeof doc.sha256 !== "string" ||
			!Array.isArray(doc.groups) ||
			!Array.isArray(doc.unused_row_corrections) ||
			!doc.held_back ||
			typeof doc.held_back !== "object" ||
			!Array.isArray(doc.held_back.tables)
		) {
			throw new Error(`Missing or invalid caveat document entry on ${context}. ${CAVEATS_REFREEZE_HINT}`);
		}
		validateCaveatCheckSummary(doc.check, `${context} document ${doc.sha256} check`);
		if (doc.check.doc_kind === "budget_plan" || doc.check.doc_kind === "annual_accounts") {
			const cc = doc.cash_check;
			if (
				!cc ||
				typeof cc !== "object" ||
				typeof cc.status !== "string" ||
				!VALID_CASH_CHECK_STATUSES.has(cc.status as CashCheckStatus) ||
				typeof cc.rolls_forward !== "boolean" ||
				typeof cc.opening_unpopulated !== "boolean" ||
				!Array.isArray(cc.columns) ||
				!Array.isArray(cc.breaks)
			) {
				throw new Error(
					`Missing or invalid cash_check on ${context} document ${doc.sha256}. ${CASH_CHECK_REFREEZE_HINT}`,
				);
			}
		}
		for (const grp of doc.groups) {
			validateDocumentCorrections(grp.corrections, `${context} document ${doc.sha256} group ${grp.id}`);
		}
	}
	for (const plan of payload.plans) {
		if (
			!plan ||
			typeof plan !== "object" ||
			typeof plan.plan_year !== "number" ||
			!Array.isArray(plan.columns) ||
			!plan.lenses ||
			typeof plan.lenses !== "object" ||
			(plan.lenses.task !== undefined && !Array.isArray(plan.lenses.task)) ||
			(plan.lenses.department !== undefined && !Array.isArray(plan.lenses.department)) ||
			!Array.isArray(plan.units)
		) {
			throw new Error(`Missing or invalid caveat plan entry on ${context}. ${CAVEATS_REFREEZE_HINT}`);
		}
		for (const col of plan.columns) {
			if (!VALID_FIGURE_KINDS.has(col.figure_kind)) {
				throw new Error(
					`Invalid figure_kind "${String(col.figure_kind)}" on ${context} plan ${plan.plan_year}. ${CAVEATS_REFREEZE_HINT}`,
				);
			}
		}
	}
	for (const acc of payload.accounts) {
		if (!acc || typeof acc !== "object" || !VALID_FIGURE_KINDS.has(acc.figure_kind)) {
			throw new Error(`Missing or invalid caveat accounts entry on ${context}. ${CAVEATS_REFREEZE_HINT}`);
		}
	}
}

/** Validate that a frozen `getSchedules` payload carries schedules, checks, unreadable, and debt_per_resident. */
export function validateSchedulesPayload(
	payload: StatutorySchedules | null | undefined,
	context: string,
): asserts payload is StatutorySchedules {
	if (
		!payload ||
		typeof payload !== "object" ||
		!Array.isArray(payload.schedules) ||
		!Array.isArray(payload.checks) ||
		!Array.isArray(payload.unreadable) ||
		!payload.debt_per_resident ||
		typeof payload.debt_per_resident !== "object" ||
		!Array.isArray(payload.debt_per_resident.series)
	) {
		throw new Error(`Missing or invalid schedules payload on ${context}. ${SCHEDULES_REFREEZE_HINT}`);
	}
	const hasReleaseSummary = payload.checks.some(
		(chk) => chk && typeof chk === "object" && chk.check_kind === "release_summary",
	);
	if (!hasReleaseSummary) {
		throw new Error(`Missing release-time schedule checks on ${context}. ${SCHEDULES_REFREEZE_HINT}`);
	}
}

/** Validate that every kind in a frozen API answer carries a valid `block`, `total`, plain names and slugs. */
export function validateKindEntries(
	entries: readonly (KindFigures | AccountsKindFigures)[] | undefined | null,
	context: string,
): void {
	if (!entries) return;
	for (const entry of entries) {
		assertValidRowBlock(entry.block, `${context} row ${entry.row}`);
		if (typeof entry.total !== "boolean") {
			throw new Error(`Missing \`total\` flag on ${context} row ${entry.row}. ${REFREEZE_HINT}`);
		}
		if (!rowPlainName(entry, "de") || !rowPlainName(entry, "en")) {
			throw new Error(`Missing plain names on ${context} row ${entry.row}. ${REFREEZE_HINT}`);
		}
		if (!rowSlug(entry, "de") || !rowSlug(entry, "en")) {
			throw new Error(`Missing address slugs on ${context} row ${entry.row}. ${REFREEZE_HINT}`);
		}
	}
}

/** Validate that every line in a unit table carries a valid `block`. */
export function validateTableLines(tables: readonly Table[] | undefined | null, context: string): void {
	if (!tables) return;
	for (const tbl of tables) {
		for (const line of tbl.lines) {
			assertValidRowBlock(line.block, `${context} ${tbl.statement} table row ${line.row}`);
		}
	}
}

/** Validate that annual accounts carry stored release-time column population checks. */
export function validateAccountsColumnChecks(checks: AccountsChecks | null | undefined, context: string): void {
	if (!checks || typeof checks !== "object" || !Array.isArray(checks.column_checks)) {
		throw new Error(`Missing \`checks.column_checks\` on ${context}. ${ACCOUNTS_COLUMN_CHECK_REFREEZE_HINT}`);
	}
	for (const entry of checks.column_checks) {
		if (
			!entry ||
			typeof entry !== "object" ||
			typeof entry.column !== "number" ||
			typeof entry.role !== "string" ||
			typeof entry.cell_count !== "number" ||
			typeof entry.nonzero_count !== "number" ||
			typeof entry.filled !== "boolean"
		) {
			throw new Error(`Invalid \`checks.column_checks\` entry on ${context}. ${ACCOUNTS_COLUMN_CHECK_REFREEZE_HINT}`);
		}
	}
}

/** Validate that every `amend` correction in a document carries a valid `block` and `total`. */
export function validateDocumentCorrections(
	corrections: readonly Correction[] | undefined | null,
	context: string,
): void {
	if (!corrections) return;
	for (const corr of corrections) {
		if (typeof corr.unit?.is_whole_budget !== "boolean") {
			throw new Error(
				`Missing required boolean field \`unit.is_whole_budget\` on ${context} correction for unit "${corr.unit?.slug ?? ""}". ${REFREEZE_HINT}`,
			);
		}
		if (corr.kind === "amend" && corr.row !== null) {
			assertValidRowBlock(corr.block, `${context} correction row ${corr.row}`);
			if (typeof corr.total !== "boolean") {
				throw new Error(`Missing \`total\` flag on ${context} correction row ${corr.row}. ${REFREEZE_HINT}`);
			}
		}
	}
}
