// Shared helpers for reading statutory row metadata (block, total, plain_de/en,
// slug_de/en) delivered by the read API on KindFigures, AccountsKindFigures,
// Table lines, and amend Corrections.
// The portal never knows model-form row numbers; missing block metadata aborts
// the build telling the operator to release and freeze again.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import type {
	AccountsKindFigures,
	Correction,
	Income,
	IncomeView,
	KindFigures,
	RowBlock,
	Table,
	TopicList,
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

const REFREEZE_HINT =
	"This data release was frozen without row block metadata. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const INCOME_REFREEZE_HINT =
	"This data release predates `getIncome` answers. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const TOPICS_REFREEZE_HINT =
	"This data release predates `getTopics` answers. Run `haushalt release` and `haushalt freeze` again before building the portal.";

export const TOPICS_QUESTIONS_STALE_HINT =
	"instance.toml [questions] changed since this release was frozen. Run `haushalt release` and `haushalt freeze` again before building the portal.";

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

/** Validate that every `amend` correction in a document carries a valid `block` and `total`. */
export function validateDocumentCorrections(
	corrections: readonly Correction[] | undefined | null,
	context: string,
): void {
	if (!corrections) return;
	for (const corr of corrections) {
		if (corr.kind === "amend" && corr.row !== null) {
			assertValidRowBlock(corr.block, `${context} correction row ${corr.row}`);
			if (typeof corr.total !== "boolean") {
				throw new Error(`Missing \`total\` flag on ${context} correction row ${corr.row}. ${REFREEZE_HINT}`);
			}
		}
	}
}
