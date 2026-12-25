// Pure presentation helpers for applied supplementary budgets (Nachtragshaushalte):
// headline tags, inline notices directly above changed tables or figures, and the
// /{year}/nachtrag/ (/en/{year}/supplement/) view model rendered from `getSupplements`.
// All before/after diffing, dropped-account detection, and preliminary-report
// rounding checks live in Python (`haushalt.supplements_api`).
// Touches no filesystem or network.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	dataDocumentRoute,
	supplementRoute,
	supplementTotalsCsvFileName,
	supplementUnitsCsvFileName,
	tableCsvDataHref,
	unitRoute,
	urlHost,
} from "../i18n/routes.ts";
import { formatApiAccountLabel } from "./accounts-chart.ts";
import type {
	Document,
	LensId,
	SupplementChangeGroup,
	SupplementComparisonRowApi,
	SupplementMultiYearEntry,
	SupplementNodeColumnChanges,
	SupplementPlanSummary,
	SupplementRef,
	Supplements,
	SupplementTableChanges,
	SupplementUnitChartChanges,
	SupplementUnitDetail,
	TopicPartsSupplement,
} from "./api/index.ts";
import { type ColumnRef, escapeCsvCell, type LensIndex, PICTURE_ANCHOR } from "./budget.ts";
import { areaSlot, type ChartSlot } from "./colours.ts";
import {
	formatDate,
	formatEuroExact,
	formatEuroShort,
	formatOrdinal,
	formatSignedChangeExact,
	formatSignedShareRounded,
} from "./format.ts";
import { rowPlainName } from "./row-blocks.ts";
import { annotateTextWithTerms, createSectionTermTracker, type TermTextSegment } from "./terms.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
import { displayNodeLabel } from "./view-helpers.ts";

export const MAX_INLINE_SUPPLEMENT_CHANGES = 3;

export interface SupplementNoticeLink {
	href: string;
	label: string;
	compactLabel?: string;
	external: boolean;
	kind: "supplement-page" | "supplement-doc" | "original-doc";
}

export interface SupplementChangeItem {
	label: string;
	labelLang?: string;
	/** Locale-independent semantic identity derived from API fields (measure/row/node/item) for cross-section dedup. */
	dedupKey?: string;
	inForceText: string;
	originalText: string;
	diffText: string | null;
	isDropped?: boolean;
	isDerived?: boolean;
	isTaxOverviewRounded?: boolean;
	absDelta: number;
	formattedLine: string;
	compactLine?: string;
}

export interface SupplementFoldRow {
	label: string;
	labelLang?: string;
	originalText: string;
	inForceText: string;
	diffText: string;
	isDerived?: boolean;
	isDropped?: boolean;
	noteSuffix?: string;
}

export interface SupplementFoldGroup {
	heading: string;
	rows: SupplementFoldRow[];
}

export interface SupplementFoldSectionInput {
	heading: string;
	notice: SupplementNoticeData | null | undefined;
}

export interface SupplementNoticeData {
	planYear: number;
	supplementNumber: number;
	lead: string;
	leadSegments?: TermTextSegment[];
	entryLead?: string;
	entryFoldSummary?: string;
	foldSummary?: string;
	foldTableCaption?: string;
	foldTableHeaders?: {
		name: string;
		original: string;
		inForce: string;
		diff: string;
	};
	groups?: SupplementFoldGroup[];
	multiYearLabel?: string;
	compactLead?: string;
	compactText?: string;
	originallySummary?: string;
	derivedNote?: string;
	derivedNoteSegments?: TermTextSegment[];
	droppedItemsNote?: string;
	topChanges: SupplementChangeItem[];
	allChanges: SupplementChangeItem[];
	allChangesSummary?: string;
	compactAllChangesSummary?: string;
	links: SupplementNoticeLink[];
}

export interface DroppedOriginalItemRowView {
	id: string;
	itemCode: string;
	label: string;
	labelLang?: string;
	rowLabel?: string;
	rowLabelLang?: string;
	amountExact: string;
}

export interface DroppedOriginalItemsTableModel {
	heading: string;
	regionLabel: string;
	colItem: string;
	colNumber: string;
	colAmount: string;
	showNumberCol: boolean;
	rows: DroppedOriginalItemRowView[];
	totalLabel: string;
	totalExact: string | null;
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

// ---------------------------------------------------------------------------
// API lookup helpers (read-only accessors over `Supplements`)
// ---------------------------------------------------------------------------

/** Return the `SupplementPlanSummary` for `planYear`, or null when unsupplemented. */
export function findSupplementPlan(
	supplements: Supplements | null | undefined,
	planYear: number,
): SupplementPlanSummary | null {
	if (!supplements) return null;
	return supplements.plans.find((p) => p.plan_year === planYear) ?? null;
}

/** Return precomputed node-column supplement change groups, or null when unchanged. */
export function findNodeSupplementChanges(
	planSummary: SupplementPlanSummary | null | undefined,
	lens: LensId,
	nodeId: string,
	col: ColumnRef,
): SupplementNodeColumnChanges | null {
	if (!planSummary) return null;
	return (
		planSummary.node_changes.find(
			(nc) => nc.lens === lens && nc.node_id === nodeId && nc.fiscal_year === col.fiscalYear && nc.role === col.role,
		) ?? null
	);
}

/** Return precomputed per-unit supplement details (`chart_changes` + `tables`), or null. */
export function findUnitSupplementDetail(
	planSummary: SupplementPlanSummary | null | undefined,
	slug: string,
): SupplementUnitDetail | null {
	if (!planSummary) return null;
	return planSummary.units.find((u) => u.slug === slug) ?? null;
}

/** Return precomputed changes and dropped accounts for one unit table, or null. */
export function findTableSupplementChanges(
	unitDetail: SupplementUnitDetail | null | undefined,
	statement: "result" | "financial",
	part: number,
): SupplementTableChanges | null {
	if (!unitDetail) return null;
	return unitDetail.tables.find((t) => t.statement === statement && t.part === part) ?? null;
}

/** Return true when `planSummary` carries any result-plan supplement change in `col`. */
export function planHasResultSupplementChanges(
	planSummary: SupplementPlanSummary | null | undefined,
	col: ColumnRef,
): boolean {
	if (!planSummary) return false;
	return planSummary.result_changed_columns.some((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
}

// ---------------------------------------------------------------------------
// Labels, links & compact rounding rule
// ---------------------------------------------------------------------------

/** Return the highest-numbered applied supplement reference, or null when none apply. */
export function getLatestSupplement(supplements: readonly SupplementRef[] | undefined | null): SupplementRef | null {
	if (!supplements || supplements.length === 0) return null;
	return supplements.reduce((best, cur) => (cur.number > best.number ? cur : best), supplements[0]);
}

/** Find a SupplementRef by number or SHA-256, falling back to the latest supplement when available. */
export function findSupplementRef(
	supplements: readonly SupplementRef[] | undefined | null,
	number?: number | null,
	sha256?: string | null,
): SupplementRef | null {
	if (!supplements || supplements.length === 0) return null;
	if (sha256) {
		const bySha = supplements.find((s) => s.sha256 === sha256);
		if (bySha) return bySha;
	}
	if (number !== null && number !== undefined) {
		const byNum = supplements.find((s) => s.number === number);
		if (byNum) return byNum;
	}
	return getLatestSupplement(supplements);
}

/** Format short inline tag such as "inkl. 1. Nachtrag" / "incl. 1st supplement". */
export function formatSupplementShortTag(supplementNumber: number, locale: Locale): string {
	return fill(copy[locale].supplements.shortTag, { ordinal: formatOrdinal(supplementNumber, locale) });
}

/** Format document title with ordinal such as "1. Nachtragshaushalt 2026" / "1st supplementary budget 2026". */
export function formatSupplementDocLabel(supplementNumber: number, planYear: number, locale: Locale): string {
	return fill(copy[locale].supplements.docKindWithOrdinal, {
		ordinal: formatOrdinal(supplementNumber, locale),
		year: planYear,
	});
}

/** Format "ursprünglich −2.695.800 €" / "originally −€2,695,800". */
export function formatOriginalEuro(amount: number, locale: Locale, signed = false): string {
	const formatted = signed ? formatSignedChangeExact(amount, locale) : formatEuroExact(amount, locale);
	return fill(copy[locale].supplements.originally, { amount: formatted });
}

function measureLabelForKey(measureKey: string, locale: Locale): string {
	const p = copy[locale].supplements.page;
	switch (measureKey) {
		case "income":
			return p.measureIncome;
		case "expenses":
			return p.measureExpenses;
		case "result":
			return p.measureResult;
		case "operating_in":
			return p.measureOperatingIn;
		case "operating_out":
			return p.measureOperatingOut;
		case "operating":
			return p.measureOperating;
		case "investing_in":
			return p.measureInvestingIn;
		case "investing_out":
			return p.measureInvestingOut;
		case "investing":
			return p.measureInvesting;
		case "balance":
			return p.measureBalance;
		case "borrowing":
			return p.measureBorrowing;
		case "repayment":
			return p.measureRepayment;
		case "commitment":
			return p.measureCommitment;
		default:
			return measureKey;
	}
}

function pdfHref(officialUrl: string, page: number | null | undefined): string {
	const base = officialUrl.split("#")[0];
	return page != null && page > 0 ? `${base}#page=${page}` : base;
}

function buildLeadSentence(supp: SupplementRef, planYear: number, locale: Locale): string {
	const s = copy[locale].supplements;
	const ordinal = formatOrdinal(supp.number, locale);
	if (supp.source_date) {
		return fill(s.noticeLeadWithDate, {
			ordinal,
			year: planYear,
			date: formatDate(supp.source_date, locale),
		});
	}
	return fill(s.noticeLeadNoDate, { ordinal, year: planYear });
}

function buildCompactLead(supp: SupplementRef, planYear: number, locale: Locale): string {
	const s = copy[locale].supplements;
	const ordinal = formatOrdinal(supp.number, locale);
	if (supp.source_date) {
		return fill(s.noticeCompactLeadWithDate, {
			ordinal,
			year: planYear,
			date: formatDate(supp.source_date, locale),
		});
	}
	return fill(s.noticeCompactLeadNoDate, { ordinal, year: planYear });
}

function buildEntryLead(supp: SupplementRef, planYear: number, locale: Locale): string {
	const s = copy[locale].supplements;
	return fill(s.noticeEntryLead, { ordinal: formatOrdinal(supp.number, locale), year: planYear });
}

function normalizeNoticePages(page: number | readonly number[] | null): number[] {
	if (page === null) return [];
	if (typeof page === "number") return page > 0 ? [page] : [];
	return [...new Set(page.filter((p) => p > 0))].sort((a, b) => a - b);
}

function buildDocLink(
	docLabel: string,
	officialUrl: string,
	page: number | readonly number[] | null,
	locale: Locale,
	kind: "supplement-doc" | "original-doc",
): SupplementNoticeLink {
	const s = copy[locale].supplements;
	const host = urlHost(officialUrl);
	const compactBase = kind === "supplement-doc" ? s.noticeSupplementDocLinkCompact : s.noticeOriginalDocLinkCompact;
	const pages = normalizeNoticePages(page);
	if (pages.length === 1) {
		return {
			href: pdfHref(officialUrl, pages[0]),
			label: fill(s.noticePageLink, { docLabel, page: pages[0], host }),
			compactLabel: fill(s.noticeCompactDocPageLink, { label: compactBase, page: pages[0], host }),
			external: true,
			kind,
		};
	}
	if (pages.length > 1) {
		const pagesList = pages.join(", ");
		return {
			href: pdfHref(officialUrl, pages[0]),
			label: fill(s.noticePagesLink, { docLabel, pages: pagesList, host }),
			compactLabel: fill(s.noticeCompactDocPagesLink, { label: compactBase, pages: pagesList, host }),
			external: true,
			kind,
		};
	}
	return {
		href: pdfHref(officialUrl, null),
		label: fill(s.noticeDocLink, { docLabel, host }),
		compactLabel: `${compactBase} (${host})`,
		external: true,
		kind,
	};
}

function buildNoticeLinks(params: {
	planYear: number;
	supplement: SupplementRef;
	originalDoc: Document;
	supplementPage: number | readonly number[] | null;
	originalPage: number | readonly number[] | null;
	derived: boolean;
	locale: Locale;
}): SupplementNoticeLink[] {
	const { planYear, supplement, originalDoc, supplementPage, originalPage, derived, locale } = params;
	const s = copy[locale].supplements;
	const ordinal = formatOrdinal(supplement.number, locale);
	const suppDocLabel = formatSupplementDocLabel(supplement.number, planYear, locale);
	const origDocLabel = `${copy[locale].documentKinds[originalDoc.kind] ?? originalDoc.kind} ${originalDoc.plan_year}`;

	// Contract rule: for derived figures, name NO printed page for the figure in force.
	const effectiveSuppPage = derived ? null : supplementPage;

	return [
		{
			href: supplementRoute(locale, planYear),
			label: fill(s.noticeSupplementPageLink, { ordinal, year: planYear }),
			compactLabel: fill(s.noticeSupplementPageLinkCompact, { ordinal, year: planYear }),
			external: false,
			kind: "supplement-page",
		},
		buildDocLink(suppDocLabel, supplement.official_url, effectiveSuppPage, locale, "supplement-doc"),
		buildDocLink(origDocLabel, originalDoc.official_url, originalPage, locale, "original-doc"),
	];
}

function singlePageOrNull(pages: readonly (number | null | undefined)[]): number | null {
	const valid = new Set<number>();
	for (const p of pages) {
		if (p != null && p > 0) valid.add(p);
	}
	return valid.size === 1 ? [...valid][0] : null;
}

function boundedPagesOrNull(pages: readonly (number | null | undefined)[], maxPages = 3): number[] | null {
	const valid = [...new Set(pages.filter((p): p is number => p != null && p > 0))].sort((a, b) => a - b);
	return valid.length >= 1 && valid.length <= maxPages ? valid : null;
}

export interface FormattedCompactPair {
	inForceText: string;
	originalText: string;
	diffText: string | null;
	usedExact: boolean;
}

/**
 * Single formatting rule for compact before/after supplement notices:
 * uses short euro forms when they differ, and switches BOTH values to exact
 * whole euros with the signed exact difference whenever the short forms round
 * to the same string (never "6,9 Mio. € statt 6,9 Mio. €").
 */
export function formatSupplementCompactPair(params: {
	inForce: number | null;
	original: number | null;
	diff?: number | null;
	signed?: boolean;
	locale: Locale;
}): FormattedCompactPair {
	const { inForce, original, signed = false, locale } = params;
	const missing = copy[locale].lensView.notReported;
	const exactFmt = (v: number) => (signed ? formatSignedChangeExact(v, locale) : formatEuroExact(v, locale));
	const shortFmt = (v: number) => (signed ? formatSignedChangeExact(v, locale) : formatEuroShort(v, locale));

	const inForceShort = inForce !== null ? shortFmt(inForce) : missing;
	const origShort = original !== null ? shortFmt(original) : missing;
	const delta =
		params.diff !== undefined ? params.diff : inForce !== null && original !== null ? inForce - original : null;
	const diffText = delta !== null ? formatSignedChangeExact(delta, locale) : null;

	if (inForce !== null && original !== null && inForceShort === origShort) {
		return {
			inForceText: exactFmt(inForce),
			originalText: exactFmt(original),
			diffText,
			usedExact: true,
		};
	}

	return {
		inForceText: inForceShort,
		originalText: origShort,
		diffText,
		usedExact: false,
	};
}

/** Format one compact supplement before/after line using `formatSupplementCompactPair`. */
export function formatSupplementCompactLine(params: {
	label: string;
	inForce: number | null;
	original: number | null;
	diff?: number | null;
	signed?: boolean;
	locale: Locale;
}): string {
	const { label, inForce, original, diff, signed = false, locale } = params;
	const s = copy[locale].supplements;
	const pair = formatSupplementCompactPair({ inForce, original, diff, signed, locale });
	if (pair.usedExact && pair.diffText !== null) {
		return fill(s.noticeCompactItemExact, {
			label,
			inForce: pair.inForceText,
			original: pair.originalText,
			diff: pair.diffText,
		});
	}
	return fill(s.noticeCompactItemShort, {
		label,
		inForce: pair.inForceText,
		original: pair.originalText,
	});
}

function normalizeNoticeCompareText(text: string): string {
	return text.replaceAll("\u00a0", " ").replace(/\s+/g, " ").trim();
}

const COMPARE_CONJUNCTION_RE = /\b(?:statt(?:\s+ursprünglich)?|instead of(?:\s+originally)?)\b/gi;
const TRAILING_AMOUNT_RE =
	/([+−-]?€?\s*\d[\d.,]*(?:\s*(?:Mrd\.|Mio\.|Tsd\.|billion|million|thousand|B|M|k))?(?:\s*€)?)\s*$/;
const LEADING_AMOUNT_RE =
	/^\s*([+−-]?€?\s*\d[\d.,]*(?:\s*(?:Mrd\.|Mio\.|Tsd\.|billion|million|thousand|B|M|k))?(?:\s*€)?)/;

/**
 * Detect any equal before/after strings around "statt" / "instead of" inside a
 * supplement notice text. Returns all offending pairs (empty when valid).
 */
export function findEqualSupplementNoticePairs(text: string): { left: string; right: string; snippet: string }[] {
	const clean = normalizeNoticeCompareText(text);
	const violations: { left: string; right: string; snippet: string }[] = [];
	COMPARE_CONJUNCTION_RE.lastIndex = 0;
	for (const match of clean.matchAll(COMPARE_CONJUNCTION_RE)) {
		const idx = match.index ?? 0;
		const before = clean.slice(0, idx).trimEnd();
		const after = clean.slice(idx + match[0].length).trimStart();
		const leftAmt = before.match(TRAILING_AMOUNT_RE)?.[1];
		const rightAmt = after.match(LEADING_AMOUNT_RE)?.[1];
		if (leftAmt && rightAmt) {
			const normLeft = normalizeNoticeCompareText(leftAmt);
			const normRight = normalizeNoticeCompareText(rightAmt);
			if (normLeft === normRight) {
				violations.push({ left: normLeft, right: normRight, snippet: `${normLeft} ${match[0]} ${normRight}` });
			}
			continue;
		}
		const leftClause =
			before
				.split(/[:;,.]/)
				.pop()
				?.trim() ?? "";
		const rightClause = after.split(/[;(,.]/)[0]?.trim() ?? "";
		if (leftClause && rightClause && leftClause === rightClause) {
			violations.push({ left: leftClause, right: rightClause, snippet: `${leftClause} ${match[0]} ${rightClause}` });
		}
	}
	return violations;
}

/**
 * Build-time guard: fail immediately if any supplement notice prints two equal
 * strings around "statt" / "instead of" or carries identical before/after text.
 */
export function assertNoEqualSupplementNoticeStrings(notice: SupplementNoticeData, context?: string): void {
	const where = context ? ` (${context}, year ${notice.planYear})` : ` (year ${notice.planYear})`;
	const checkText = (field: string, value: string | undefined) => {
		if (!value) return;
		const bad = findEqualSupplementNoticePairs(value);
		if (bad.length > 0) {
			throw new Error(`Supplement notice${where} printed equal strings in ${field}: "${bad[0].snippet}" ("${value}")`);
		}
	};
	checkText("lead", notice.lead);
	checkText("compactText", notice.compactText);
	checkText("originallySummary", notice.originallySummary);
	const seenItems = new Set<SupplementChangeItem>([...notice.topChanges, ...notice.allChanges]);
	for (const item of seenItems) {
		if (
			!item.isDropped &&
			normalizeNoticeCompareText(item.inForceText) === normalizeNoticeCompareText(item.originalText)
		) {
			throw new Error(
				`Supplement notice${where} has identical before/after for "${item.label}": "${item.inForceText}"`,
			);
		}
		checkText(`item "${item.label}" formattedLine`, item.formattedLine);
		checkText(`item "${item.label}" compactLine`, item.compactLine);
	}
}

function totalBlockToMeasureKey(block: string | null | undefined): string | null {
	switch (block) {
		case "ordinary_income":
			return "income";
		case "ordinary_expenses":
			return "expenses";
		case "result":
			return "result";
		case "operating_in":
		case "operating_out":
		case "operating":
		case "investing_in":
		case "investing_out":
		case "investing":
		case "balance":
		case "borrowing":
		case "repayment":
		case "commitment":
			return block;
		default:
			return null;
	}
}

function makeChangeItem(params: {
	label: string;
	labelLang?: string;
	dedupKey?: string;
	inForce: number | null;
	original: number | null;
	diff?: number | null;
	absDelta?: number;
	signed?: boolean;
	isDerived?: boolean;
	isTaxOverviewRounded?: boolean;
	locale: Locale;
}): SupplementChangeItem {
	const {
		label,
		labelLang,
		dedupKey,
		inForce,
		original,
		signed = false,
		isDerived = false,
		isTaxOverviewRounded = false,
		locale,
	} = params;
	const s = copy[locale].supplements;
	const missing = copy[locale].lensView.notReported;
	const origText =
		original !== null
			? signed
				? formatSignedChangeExact(original, locale)
				: formatEuroExact(original, locale)
			: missing;
	if (inForce === null && original !== null) {
		return {
			label,
			labelLang,
			dedupKey,
			inForceText: s.droppedLabel,
			originalText: origText,
			diffText: null,
			isDropped: true,
			isDerived,
			absDelta: params.absDelta ?? Math.abs(original),
			formattedLine: fill(s.noticeItemDropped, { label, original: origText }),
		};
	}
	const inForceText =
		inForce !== null ? (signed ? formatSignedChangeExact(inForce, locale) : formatEuroExact(inForce, locale)) : missing;
	const delta =
		params.diff !== undefined ? params.diff : inForce !== null && original !== null ? inForce - original : null;
	const diffText = delta !== null ? formatSignedChangeExact(delta, locale) : null;
	const base = fill(s.noticeItemLine, {
		label,
		inForce: inForceText,
		original: origText,
		diff: diffText ?? "–",
	});
	const compactLine = formatSupplementCompactLine({ label, inForce, original, diff: delta, signed, locale });
	const suffixes: string[] = [];
	if (isDerived) suffixes.push(s.noticeItemDerivedSuffix);
	if (isTaxOverviewRounded) suffixes.push(s.noticeItemTaxOverviewSuffix);
	return {
		label,
		labelLang,
		dedupKey,
		inForceText,
		originalText: origText,
		diffText,
		isDropped: false,
		isDerived,
		isTaxOverviewRounded,
		absDelta: params.absDelta ?? (delta !== null ? Math.abs(delta) : Math.abs(inForce ?? original ?? 0)),
		formattedLine: suffixes.length > 0 ? `${base} (${suffixes.join("; ")})` : base,
		compactLine,
	};
}

function partitionChanges(
	changes: readonly SupplementChangeItem[],
	locale: Locale,
): { topChanges: SupplementChangeItem[]; allChanges: SupplementChangeItem[]; allChangesSummary?: string } {
	const sorted = [...changes].sort((a, b) => b.absDelta - a.absDelta || a.label.localeCompare(b.label, "de-DE"));
	if (sorted.length <= MAX_INLINE_SUPPLEMENT_CHANGES) {
		return { topChanges: sorted, allChanges: [] };
	}
	return {
		topChanges: sorted.slice(0, MAX_INLINE_SUPPLEMENT_CHANGES),
		allChanges: sorted,
		allChangesSummary: fill(copy[locale].supplements.noticeAllChangesSummary, { count: sorted.length }),
	};
}

// ---------------------------------------------------------------------------
// Inline notice renderers (from API `SupplementPlanSummary` / groups)
// ---------------------------------------------------------------------------

/** Render a backend `result_totals` or `financial_totals` `SupplementChangeGroup` into a notice. */
export function formatTotalsSupplementNotice(params: {
	planSummary: SupplementPlanSummary | null | undefined;
	group: SupplementChangeGroup | null | undefined;
	locale: Locale;
	partition?: boolean;
}): SupplementNoticeData | null {
	const { planSummary, group, locale, partition = false } = params;
	if (!planSummary || !group || group.changes.length === 0) return null;
	const supp = findSupplementRef(planSummary.supplements, group.supplement_number, group.supplement_document_sha256);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const changes: SupplementChangeItem[] = [];
	const origParts: string[] = [];
	for (const chg of group.changes) {
		const label = chg.measure_key ? measureLabelForKey(chg.measure_key, locale) : chg.label;
		const dedupKey = chg.measure_key
			? `measure:${planSummary.plan_year}:${chg.measure_key}`
			: `tot:${planSummary.plan_year}:${chg.key}`;
		changes.push(
			makeChangeItem({
				label,
				dedupKey,
				inForce: chg.in_force_eur,
				original: chg.original_eur,
				diff: chg.diff_eur,
				absDelta: chg.abs_delta_eur,
				signed: chg.signed,
				isDerived: chg.derived,
				locale,
			}),
		);
		if (chg.original_eur !== null) {
			origParts.push(
				`${label} ${chg.signed ? formatSignedChangeExact(chg.original_eur, locale) : formatEuroExact(chg.original_eur, locale)}`,
			);
		}
	}

	const partitioned = partition ? partitionChanges(changes, locale) : { topChanges: changes, allChanges: [] };
	return withAnnotatedLead(
		{
			planYear: planSummary.plan_year,
			supplementNumber: supp.number,
			lead: buildLeadSentence(supp, planSummary.plan_year, locale),
			entryLead: buildEntryLead(supp, planSummary.plan_year, locale),
			entryFoldSummary: s.noticeEntryFoldSummary,
			originallySummary: origParts.length > 0 ? `${s.noticeOriginallyPrefix} ${origParts.join(", ")}.` : undefined,
			derivedNote: group.all_derived ? s.noticeDerivedSingleNote : group.any_derived ? s.noticeDerivedNote : undefined,
			derivedNoteSegments:
				group.all_derived || group.any_derived
					? annotateSupplementOnly(
							group.all_derived ? s.noticeDerivedSingleNote : s.noticeDerivedNote,
							locale,
							`supp-derived-${planSummary.plan_year}`,
						)
					: undefined,
			topChanges: partitioned.topChanges,
			allChanges: partitioned.allChanges,
			allChangesSummary: partitioned.allChangesSummary,
			links: buildNoticeLinks({
				planYear: planSummary.plan_year,
				supplement: supp,
				originalDoc: planSummary.original_document,
				supplementPage: group.supplement_page,
				originalPage: group.original_page,
				derived: group.all_derived,
				locale,
			}),
		},
		locale,
		`supp-lead-tot-${planSummary.plan_year}`,
	);
}

/** Render a backend `children_expenses` `SupplementChangeGroup` directly above a LevelExplorer. */
export function formatChildrenSupplementNotice(params: {
	planSummary: SupplementPlanSummary | null | undefined;
	group: SupplementChangeGroup | null | undefined;
	locale: Locale;
	index?: LensIndex | null;
}): SupplementNoticeData | null {
	const { planSummary, group, locale, index } = params;
	if (!planSummary || !group || group.changes.length === 0) return null;
	const supp = findSupplementRef(planSummary.supplements, group.supplement_number, group.supplement_document_sha256);
	if (!supp) return null;

	const dataLang = locale === "de" ? undefined : "de";
	const s = copy[locale].supplements;
	const changes: SupplementChangeItem[] = group.changes.map((chg) => {
		const node = chg.node_id && index ? index.byId.get(chg.node_id) : undefined;
		const disp = node ? displayNodeLabel(node, locale, index) : { label: chg.label, labelLang: dataLang };
		const dedupKey = chg.node_id
			? `node:${planSummary.plan_year}:${chg.node_id}`
			: `child:${planSummary.plan_year}:${chg.key}`;
		return makeChangeItem({
			label: disp.label,
			labelLang: disp.labelLang,
			dedupKey,
			inForce: chg.in_force_eur,
			original: chg.original_eur,
			diff: chg.diff_eur,
			absDelta: chg.abs_delta_eur,
			signed: chg.signed,
			isDerived: chg.derived,
			locale,
		});
	});

	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	const firstCompact = topChanges[0].compactLine ?? topChanges[0].formattedLine;
	const moreCompact = changes.length > 1 ? ` ${fill(s.noticeCompactMore, { count: changes.length - 1 })}` : "";
	const compactText = group.any_derived
		? `${firstCompact}${moreCompact} (${s.noticeItemDerivedSuffix}).`
		: `${firstCompact}${moreCompact}.`;

	return withAnnotatedLead(
		{
			planYear: planSummary.plan_year,
			supplementNumber: supp.number,
			lead: buildLeadSentence(supp, planSummary.plan_year, locale),
			entryLead: buildEntryLead(supp, planSummary.plan_year, locale),
			entryFoldSummary: s.noticeEntryFoldSummary,
			compactLead: buildCompactLead(supp, planSummary.plan_year, locale),
			compactText,
			derivedNote: group.any_derived
				? group.all_derived
					? s.noticeDerivedSingleNote
					: s.noticeDerivedNote
				: undefined,
			derivedNoteSegments: group.any_derived
				? annotateSupplementOnly(
						group.all_derived ? s.noticeDerivedSingleNote : s.noticeDerivedNote,
						locale,
						`supp-derived-ch-${planSummary.plan_year}`,
					)
				: undefined,
			topChanges,
			allChanges,
			allChangesSummary,
			links: buildNoticeLinks({
				planYear: planSummary.plan_year,
				supplement: supp,
				originalDoc: planSummary.original_document,
				supplementPage: group.supplement_page,
				originalPage: group.original_page,
				derived: group.all_derived,
				locale,
			}),
		},
		locale,
		`supp-lead-ch-${planSummary.plan_year}`,
	);
}

/** Render a backend kinds or investment-units `SupplementChangeGroup` into a notice. */
export function formatChangeGroupSupplementNotice(params: {
	planSummary: SupplementPlanSummary | null | undefined;
	group: SupplementChangeGroup | null | undefined;
	locale: Locale;
}): SupplementNoticeData | null {
	const { planSummary, group, locale } = params;
	if (!planSummary || !group || group.changes.length === 0) return null;
	const supp = findSupplementRef(planSummary.supplements, group.supplement_number, group.supplement_document_sha256);
	if (!supp) return null;

	const dataLang = locale === "de" ? undefined : "de";
	const s = copy[locale].supplements;
	const changes: SupplementChangeItem[] = group.changes.map((chg) => {
		const dedupKey = chg.measure_key
			? `measure:${planSummary.plan_year}:${chg.measure_key}`
			: chg.node_id
				? `node:${planSummary.plan_year}:${chg.node_id}`
				: chg.row !== null && chg.row !== undefined
					? `row:${planSummary.plan_year}:plan:${chg.block ?? ""}:${chg.row}:`
					: `grp:${planSummary.plan_year}:${chg.key}`;
		return makeChangeItem({
			label: chg.measure_key ? measureLabelForKey(chg.measure_key, locale) : chg.label,
			labelLang: chg.measure_key ? undefined : dataLang,
			dedupKey,
			inForce: chg.in_force_eur,
			original: chg.original_eur,
			diff: chg.diff_eur,
			absDelta: chg.abs_delta_eur,
			signed: chg.signed,
			isDerived: chg.derived,
			locale,
		});
	});

	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	return withAnnotatedLead(
		{
			planYear: planSummary.plan_year,
			supplementNumber: supp.number,
			lead: buildLeadSentence(supp, planSummary.plan_year, locale),
			entryLead: buildEntryLead(supp, planSummary.plan_year, locale),
			entryFoldSummary: s.noticeEntryFoldSummary,
			derivedNote: group.any_derived
				? group.all_derived
					? s.noticeDerivedSingleNote
					: s.noticeDerivedNote
				: undefined,
			topChanges,
			allChanges,
			allChangesSummary,
			links: buildNoticeLinks({
				planYear: planSummary.plan_year,
				supplement: supp,
				originalDoc: planSummary.original_document,
				supplementPage: group.supplement_page,
				originalPage: group.original_page,
				derived: group.all_derived,
				locale,
			}),
		},
		locale,
		`supp-lead-grp-${planSummary.plan_year}`,
	);
}

/** Render precomputed per-table supplement changes from `getSupplements` into a notice. */
export function formatUnitTableSupplementNotice(params: {
	planSummary: SupplementPlanSummary | null | undefined;
	tableChanges: SupplementTableChanges | null | undefined;
	locale: Locale;
}): SupplementNoticeData | null {
	const { planSummary, tableChanges, locale } = params;
	if (!planSummary || !tableChanges || tableChanges.changes.length === 0) return null;
	const supp = findSupplementRef(
		planSummary.supplements,
		tableChanges.supplement_number,
		tableChanges.supplement_document_sha256,
	);
	if (!supp) return null;

	const dataLang = locale === "de" ? undefined : "de";
	const s = copy[locale].supplements;
	const changes: SupplementChangeItem[] = tableChanges.changes.map((chg) => {
		const colTag =
			chg.role === "commitment"
				? ` (${copy[locale].rolesShort.commitment})`
				: chg.fiscal_year != null && chg.fiscal_year !== planSummary.plan_year
					? ` (${chg.fiscal_year})`
					: "";
		const formattedLine =
			chg.item !== null || chg.label.trim().length > 0
				? formatApiAccountLabel(chg, locale)
				: { label: normalizePrintedLabel(chg.label), labelLang: dataLang };
		const effYear = chg.fiscal_year ?? planSummary.plan_year;
		const totalMeasureKey = chg.total && chg.item === null ? totalBlockToMeasureKey(chg.block) : null;
		const dedupKey =
			chg.role === "commitment"
				? `row:${effYear}:commitment:${chg.block ?? ""}:${chg.row}:${chg.item ?? ""}`
				: totalMeasureKey && (chg.role === "plan" || chg.role === "planning")
					? `measure:${effYear}:${totalMeasureKey}`
					: `row:${effYear}:${chg.role}:${chg.block ?? ""}:${chg.row}:${chg.item ?? ""}`;
		return makeChangeItem({
			label: `${formattedLine.label}${colTag}`,
			labelLang: formattedLine.labelLang,
			dedupKey,
			inForce: chg.in_force_eur,
			original: chg.original_eur,
			diff: chg.diff_eur,
			absDelta: chg.abs_delta_eur,
			signed: chg.signed,
			isDerived: chg.derived,
			isTaxOverviewRounded: chg.is_tax_overview_rounded,
			locale,
		});
	});

	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	return withAnnotatedLead(
		{
			planYear: planSummary.plan_year,
			supplementNumber: supp.number,
			lead: buildLeadSentence(supp, planSummary.plan_year, locale),
			entryLead: buildEntryLead(supp, planSummary.plan_year, locale),
			entryFoldSummary: s.noticeEntryFoldSummary,
			derivedNote: tableChanges.any_derived
				? tableChanges.all_derived
					? s.noticeDerivedSingleNote
					: s.noticeDerivedNote
				: undefined,
			topChanges,
			allChanges,
			allChangesSummary,
			links: buildNoticeLinks({
				planYear: planSummary.plan_year,
				supplement: supp,
				originalDoc: planSummary.original_document,
				supplementPage: tableChanges.supplement_page,
				originalPage: tableChanges.original_page,
				derived: tableChanges.all_derived,
				locale,
			}),
		},
		locale,
		`supp-lead-tbl-${planSummary.plan_year}`,
	);
}

/** Render precomputed unit chart column changes from `getSupplements` into a notice. */
export function formatUnitChartSupplementNotice(params: {
	planSummary: SupplementPlanSummary | null | undefined;
	chartChanges: SupplementUnitChartChanges | null | undefined;
	locale: Locale;
}): SupplementNoticeData | null {
	const { planSummary, chartChanges, locale } = params;
	if (!planSummary || !chartChanges || chartChanges.changes.length === 0) return null;
	const supp = findSupplementRef(
		planSummary.supplements,
		chartChanges.supplement_number,
		chartChanges.supplement_document_sha256,
	);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const changes: SupplementChangeItem[] = chartChanges.changes.map((chg) =>
		makeChangeItem({
			label: `${measureLabelForKey(chg.measure_key, locale)} ${chg.fiscal_year}`,
			dedupKey: `measure:${chg.fiscal_year}:${chg.measure_key}`,
			inForce: chg.in_force_eur,
			original: chg.original_eur,
			diff: chg.diff_eur,
			absDelta: chg.abs_delta_eur,
			isDerived: chg.derived,
			locale,
		}),
	);

	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	return withAnnotatedLead(
		{
			planYear: planSummary.plan_year,
			supplementNumber: supp.number,
			lead: buildLeadSentence(supp, planSummary.plan_year, locale),
			entryLead: buildEntryLead(supp, planSummary.plan_year, locale),
			entryFoldSummary: s.noticeEntryFoldSummary,
			derivedNote: chartChanges.any_derived
				? chartChanges.all_derived
					? s.noticeDerivedSingleNote
					: s.noticeDerivedNote
				: undefined,
			topChanges,
			allChanges,
			allChangesSummary,
			links: buildNoticeLinks({
				planYear: planSummary.plan_year,
				supplement: supp,
				originalDoc: planSummary.original_document,
				supplementPage: chartChanges.supplement_page,
				originalPage: chartChanges.original_page,
				derived: chartChanges.all_derived,
				locale,
			}),
		},
		locale,
		`supp-lead-chart-${planSummary.plan_year}`,
	);
}

export interface MultiYearSupplementEntry {
	fiscalYear: number;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[];
	supplementNumber: number;
	inForce: number | null;
	original: number | null;
	label?: string;
	dedupKey?: string;
	signed?: boolean;
	derived?: boolean;
	isTaxOverviewRounded?: boolean;
	supplementPage?: number | null;
	originalPage?: number | null;
}

/** Build a SupplementNotice directly above a multi-year chart or table (Home, TrendNode, IncomeKind, Topic). */
export function buildMultiYearSupplementNotice(
	entries: readonly MultiYearSupplementEntry[],
	locale: Locale,
): SupplementNoticeData | null {
	const seen = new Set<string>();
	const changed = entries.filter((e) => {
		if (e.inForce === e.original) return false;
		const key = [e.fiscalYear, e.planYear, e.supplementNumber, e.dedupKey ?? e.label ?? "", e.inForce, e.original].join(
			":",
		);
		if (seen.has(key)) return false;
		seen.add(key);
		return true;
	});
	if (changed.length === 0) return null;
	const latest = [...changed].sort((a, b) => b.fiscalYear - a.fiscalYear || b.supplementNumber - a.supplementNumber)[0];
	const supp = findSupplementRef(latest.supplements, latest.supplementNumber);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const changes: SupplementChangeItem[] = changed.map((e) => {
		const ordinal = formatOrdinal(e.supplementNumber, locale);
		const label = e.label ? `${e.label} (${e.fiscalYear})` : `${e.fiscalYear} (${ordinal})`;
		const item = makeChangeItem({
			label,
			dedupKey: e.dedupKey,
			inForce: e.inForce,
			original: e.original,
			signed: e.signed,
			isDerived: Boolean(e.derived),
			isTaxOverviewRounded: Boolean(e.isTaxOverviewRounded),
			locale,
		});
		if (!e.label && e.inForce !== null && e.original !== null) {
			const inForceStr = e.signed ? formatSignedChangeExact(e.inForce, locale) : formatEuroExact(e.inForce, locale);
			const origStr = e.signed ? formatSignedChangeExact(e.original, locale) : formatEuroExact(e.original, locale);
			const diffStr = formatSignedChangeExact(e.inForce - e.original, locale);
			item.formattedLine = fill(s.noticeTrendYearLine, {
				year: e.fiscalYear,
				ordinal,
				inForce: inForceStr,
				original: origStr,
				diff: diffStr,
			});
		}
		return item;
	});

	const anyDerived = changed.some((e) => e.derived);
	const allDerived = changed.every((e) => e.derived);
	const suppPage = boundedPagesOrNull(changed.map((e) => (e.derived ? null : e.supplementPage)));
	const origPage = boundedPagesOrNull(changed.map((e) => e.originalPage));
	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	let compactText: string;
	if (changed.length === 1 && !changed[0].label && changed[0].inForce !== null && changed[0].original !== null) {
		const body = formatSupplementCompactLine({
			label: String(changed[0].fiscalYear),
			inForce: changed[0].inForce,
			original: changed[0].original,
			signed: changed[0].signed,
			locale,
		});
		compactText = anyDerived ? `${body} (${s.noticeItemDerivedSuffix}).` : `${body}.`;
	} else {
		const compactItems = topChanges.map((item) => item.compactLine ?? item.formattedLine).join("; ");
		compactText = anyDerived ? `${compactItems} (${s.noticeItemDerivedSuffix}).` : `${compactItems}.`;
	}

	const distinctPlans = new Map<number, { planYear: number; supplementNumber: number; supp: SupplementRef }>();
	for (const entry of changed) {
		const entrySupp = findSupplementRef(entry.supplements, entry.supplementNumber);
		if (!entrySupp) continue;
		const prev = distinctPlans.get(entry.planYear);
		if (!prev || entry.supplementNumber > prev.supplementNumber) {
			distinctPlans.set(entry.planYear, {
				planYear: entry.planYear,
				supplementNumber: entry.supplementNumber,
				supp: entrySupp,
			});
		}
	}
	const orderedPlans = [...distinctPlans.values()].sort((a, b) => b.planYear - a.planYear);
	const isMultiYear = orderedPlans.length > 1;
	const yearsList =
		orderedPlans.length <= 2
			? orderedPlans.map((p) => String(p.planYear)).join(s.page.changedWhatJoinAnd)
			: `${orderedPlans
					.slice(0, -1)
					.map((p) => String(p.planYear))
					.join(", ")}${s.page.changedWhatJoinAnd}${orderedPlans[orderedPlans.length - 1].planYear}`;
	const links: SupplementNoticeLink[] = isMultiYear
		? orderedPlans.map((p) => {
				const ordinal = formatOrdinal(p.supplementNumber, locale);
				return {
					href: supplementRoute(locale, p.planYear),
					label: fill(s.noticeSupplementPageLink, { ordinal, year: p.planYear }),
					compactLabel: fill(s.noticeSupplementPageLinkCompact, { ordinal, year: p.planYear }),
					external: false,
					kind: "supplement-page",
				};
			})
		: buildNoticeLinks({
				planYear: latest.planYear,
				supplement: supp,
				originalDoc: latest.originalDoc,
				supplementPage: suppPage,
				originalPage: origPage,
				derived: allDerived,
				locale,
			});

	return withAnnotatedLead(
		{
			planYear: latest.planYear,
			supplementNumber: supp.number,
			lead: isMultiYear
				? fill(s.noticeMultiYearLead, { years: yearsList })
				: buildLeadSentence(supp, latest.planYear, locale),
			multiYearLabel: isMultiYear ? yearsList : undefined,
			compactLead: isMultiYear
				? fill(s.noticeMultiYearCompactLead, { years: yearsList })
				: buildCompactLead(supp, latest.planYear, locale),
			compactText,
			derivedNote: anyDerived ? (allDerived ? s.noticeDerivedSingleNote : s.noticeDerivedNote) : undefined,
			topChanges,
			allChanges,
			allChangesSummary,
			links,
		},
		locale,
		`supp-lead-multi-${latest.planYear}`,
	);
}

/** Render precomputed API `SupplementMultiYearEntry[]` (overview, trend, or income-kind) into a notice. */
export function formatMultiYearSupplementEntries(
	entries: readonly SupplementMultiYearEntry[] | null | undefined,
	supplements: Supplements | null | undefined,
	locale: Locale,
	options?: {
		defaultMeasureKey?: string;
		defaultLabel?: string;
		defaultDedupPrefix?: string;
	},
): SupplementNoticeData | null {
	if (!entries || entries.length === 0 || !supplements) return null;
	const plansByYear = new Map(supplements.plans.map((p) => [p.plan_year, p]));
	const viewEntries: MultiYearSupplementEntry[] = [];
	for (const e of entries) {
		const pSum = plansByYear.get(e.plan_year);
		if (!pSum) continue;
		const effectiveMeasureKey =
			e.measure_key ?? (e.item === null && e.label === null ? options?.defaultMeasureKey : null);
		let label: string | undefined;
		let dedupKey: string | undefined;
		if (effectiveMeasureKey) {
			label = measureLabelForKey(effectiveMeasureKey, locale);
			dedupKey = `measure:${e.fiscal_year}:${effectiveMeasureKey}`;
		} else if (e.item !== null || e.label !== null) {
			const rawLabel = e.label ?? "";
			const formatted = formatApiAccountLabel(
				{
					item: e.item,
					label: rawLabel,
					display_label: e.display_label ?? rawLabel,
					label_truncated: e.label_truncated,
				},
				locale,
			);
			label = e.item !== null ? formatted.label : formatted.isTruncatedInPlan ? formatted.label : rawLabel;
			dedupKey = e.item !== null ? `item:${e.fiscal_year}:${e.item}` : `multi:${e.fiscal_year}:${rawLabel}`;
		} else if (options?.defaultLabel) {
			label = options.defaultLabel;
			dedupKey = options.defaultDedupPrefix
				? `${options.defaultDedupPrefix}:${e.fiscal_year}`
				: `multi:${e.fiscal_year}:${options.defaultLabel}`;
		}
		viewEntries.push({
			fiscalYear: e.fiscal_year,
			planYear: e.plan_year,
			originalDoc: pSum.original_document,
			supplements: pSum.supplements,
			supplementNumber: e.supplement_number,
			inForce: e.in_force_eur,
			original: e.original_eur,
			label,
			dedupKey,
			signed: e.signed,
			derived: e.derived,
			isTaxOverviewRounded: e.is_tax_overview_rounded,
			supplementPage: e.supplement_page,
			originalPage: e.original_page,
		});
	}
	return buildMultiYearSupplementNotice(viewEntries, locale);
}

/**
 * Split a backend `result_kinds` `SupplementChangeGroup` into income, expense,
 * and other subsets strictly by each item's API `block` field so a page's
 * unified supplement fold groups rows under "Woher das Geld kommt" and
 * "Wofür das Geld ausgegeben wird".
 */
export function splitChangeGroupByBlock(group: SupplementChangeGroup | null | undefined): {
	income: SupplementChangeGroup | null;
	expenses: SupplementChangeGroup | null;
	other: SupplementChangeGroup | null;
} {
	if (!group || group.changes.length === 0) {
		return { income: null, expenses: null, other: null };
	}
	const incomeChanges = group.changes.filter((c) => c.block === "ordinary_income");
	const expenseChanges = group.changes.filter((c) => c.block === "ordinary_expenses");
	const otherChanges = group.changes.filter((c) => c.block !== "ordinary_income" && c.block !== "ordinary_expenses");
	const wrap = (changes: SupplementChangeGroup["changes"]): SupplementChangeGroup | null =>
		changes.length > 0
			? {
					...group,
					changes,
					any_derived: changes.some((c) => c.derived),
					all_derived: changes.every((c) => c.derived),
				}
			: null;
	return {
		income: wrap(incomeChanges),
		expenses: wrap(expenseChanges),
		other: wrap(otherChanges),
	};
}

function mergeSupplementLinks(notices: readonly SupplementNoticeData[]): SupplementNoticeLink[] {
	const pageLinks = new Map<string, SupplementNoticeLink>();
	const docLinksByKindAndBase = new Map<string, SupplementNoticeLink[]>();
	const baseUrlOf = (href: string) => href.split("#")[0];

	for (const notice of notices) {
		for (const link of notice.links) {
			if (link.kind === "supplement-page") {
				if (!pageLinks.has(link.href)) pageLinks.set(link.href, link);
				continue;
			}
			const bucketKey = `${link.kind}::${baseUrlOf(link.href)}`;
			const list = docLinksByKindAndBase.get(bucketKey) ?? [];
			if (!list.some((existing) => existing.href === link.href)) {
				list.push(link);
			}
			docLinksByKindAndBase.set(bucketKey, list);
		}
	}

	const mergedDocs: SupplementNoticeLink[] = [];
	for (const list of docLinksByKindAndBase.values()) {
		const withPage = list.filter((l) => l.href.includes("#page="));
		const chosen = withPage.length > 0 ? withPage : list.slice(0, 1);
		chosen.sort((a, b) => {
			const pa = Number(a.href.match(/#page=(\d+)/)?.[1] ?? 0);
			const pb = Number(b.href.match(/#page=(\d+)/)?.[1] ?? 0);
			return pa - pb;
		});
		mergedDocs.push(...chosen);
	}

	return [...pageLinks.values(), ...mergedDocs];
}

/**
 * Collect every supplement section of a page into ONE unified foldable
 * `SupplementNoticeData` (Review 4 H1 & L4):
 * - one short summary stating how many figures on this page changed (<= 2 lines at 375 px)
 * - one inner explanation sentence with date and glossary trigger
 * - one grouped 4-column table (Name, Before, Now, Change), omitting empty groups
 * - deduplicated derived/dropped notes and PDF page links across all sections.
 */
export function collectPageSupplements(params: {
	sections: readonly SupplementFoldSectionInput[];
	locale: Locale;
}): SupplementNoticeData | null {
	const { sections, locale } = params;
	const activeSections = sections.filter(
		(sec): sec is { heading: string; notice: SupplementNoticeData } => sec.notice != null,
	);
	if (activeSections.length === 0) return null;

	const s = copy[locale].supplements;
	const notices = activeSections.map((sec) => sec.notice);
	// Prefer a notice that already carries a specific date in its lead (or multi-year lead).
	const multiYearNotice = notices.find((n) => Boolean(n.multiYearLabel));
	const primary =
		multiYearNotice ??
		[...notices].sort((a, b) => b.planYear - a.planYear || b.supplementNumber - a.supplementNumber)[0];

	const distinctPlanYears = [...new Set(notices.map((n) => n.planYear))].sort((a, b) => b - a);
	const isMultiYear = Boolean(multiYearNotice) || distinctPlanYears.length > 1;
	const yearsList =
		multiYearNotice?.multiYearLabel ??
		(distinctPlanYears.length <= 2
			? distinctPlanYears.map(String).join(s.page.changedWhatJoinAnd)
			: `${distinctPlanYears.slice(0, -1).map(String).join(", ")}${s.page.changedWhatJoinAnd}${distinctPlanYears[distinctPlanYears.length - 1]}`);

	const seenRowKeys = new Set<string>();
	const groups: SupplementFoldGroup[] = [];
	const allItems: SupplementChangeItem[] = [];

	for (const sec of activeSections) {
		const items = sec.notice.allChanges.length > 0 ? sec.notice.allChanges : sec.notice.topChanges;
		const rows: SupplementFoldRow[] = [];
		for (const item of items) {
			const dedupKey = item.dedupKey ?? `${item.label.trim().toLowerCase()}|${item.originalText}|${item.inForceText}`;
			if (seenRowKeys.has(dedupKey)) continue;
			seenRowKeys.add(dedupKey);
			allItems.push(item);
			const suffixParts: string[] = [];
			if (item.isDerived) suffixParts.push(s.noticeItemDerivedSuffix);
			if (item.isTaxOverviewRounded) suffixParts.push(s.noticeItemTaxOverviewSuffix);
			rows.push({
				label: item.label,
				labelLang: item.labelLang,
				originalText: item.originalText,
				inForceText: item.inForceText,
				diffText: item.diffText ?? "–",
				isDerived: item.isDerived,
				isDropped: item.isDropped,
				noteSuffix: suffixParts.length > 0 ? suffixParts.join("; ") : undefined,
			});
		}
		if (rows.length > 0) {
			const existingGroup = groups.find((g) => g.heading === sec.heading);
			if (existingGroup) {
				existingGroup.rows.push(...rows);
			} else {
				groups.push({ heading: sec.heading, rows });
			}
		}
	}

	const totalCount = groups.reduce((sum, g) => sum + g.rows.length, 0);
	const ordinal = formatOrdinal(primary.supplementNumber, locale);
	const foldSummary = isMultiYear
		? totalCount === 1
			? fill(s.foldSummaryMultiYearOne, { years: yearsList })
			: totalCount > 1
				? fill(s.foldSummaryMultiYearMany, { years: yearsList, count: totalCount })
				: fill(s.foldSummaryNoRows, { ordinal, year: primary.planYear })
		: totalCount === 1
			? fill(s.foldSummaryOne, { ordinal, year: primary.planYear })
			: totalCount > 1
				? fill(s.foldSummaryMany, { ordinal, year: primary.planYear, count: totalCount })
				: fill(s.foldSummaryNoRows, { ordinal, year: primary.planYear });

	const anyDerived = allItems.some((i) => i.isDerived) || notices.some((n) => Boolean(n.derivedNote));
	const allDerived = allItems.length > 0 && allItems.every((i) => i.isDerived);
	const derivedNote = anyDerived ? (allDerived ? s.noticeDerivedSingleNote : s.noticeDerivedNote) : undefined;
	const derivedNoteSegments = derivedNote
		? annotateSupplementOnly(derivedNote, locale, `supp-derived-merged-${primary.planYear}`)
		: undefined;

	const droppedNotes = [...new Set(notices.map((n) => n.droppedItemsNote).filter((v): v is string => Boolean(v)))];
	const droppedItemsNote = droppedNotes.length > 0 ? droppedNotes.join(" ") : undefined;

	const leadText = isMultiYear && !multiYearNotice ? fill(s.noticeMultiYearLead, { years: yearsList }) : primary.lead;
	const leadSegments =
		isMultiYear && !multiYearNotice
			? annotateSupplementOnly(leadText, locale, `supp-lead-merged-${primary.planYear}`)
			: (primary.leadSegments ?? annotateSupplementOnly(leadText, locale, `supp-lead-merged-${primary.planYear}`));

	const partitioned = partitionChanges(allItems, locale);
	return {
		planYear: primary.planYear,
		supplementNumber: primary.supplementNumber,
		lead: leadText,
		leadSegments,
		entryLead: primary.entryLead,
		entryFoldSummary: primary.entryFoldSummary,
		foldSummary,
		foldTableCaption: fill(s.foldTableAriaLabel, { ordinal, year: primary.planYear }),
		foldTableHeaders: s.foldTableHeaders,
		groups,
		multiYearLabel: isMultiYear ? yearsList : undefined,
		derivedNote,
		derivedNoteSegments,
		droppedItemsNote,
		topChanges: partitioned.topChanges,
		allChanges: partitioned.allChanges,
		allChangesSummary: partitioned.allChangesSummary,
		links: mergeSupplementLinks(notices),
	};
}

/** Build a SupplementNotice for a year's A–Z directory from a `SupplementPlanSummary`. */
export function buildDirectorySupplementNotice(params: {
	planSummary: SupplementPlanSummary | null | undefined;
	locale: Locale;
}): SupplementNoticeData | null {
	const { planSummary, locale } = params;
	if (!planSummary) return null;
	const supp = planSummary.latest_supplement;
	const s = copy[locale].supplements;
	const ordinal = formatOrdinal(supp.number, locale);
	return withAnnotatedLead(
		{
			planYear: planSummary.plan_year,
			supplementNumber: supp.number,
			lead: fill(s.noticeDirectoryLead, {
				ordinal,
				year: planSummary.plan_year,
			}),
			foldSummary: fill(s.foldSummaryNoRows, { ordinal, year: planSummary.plan_year }),
			topChanges: [],
			allChanges: [],
			links: buildNoticeLinks({
				planYear: planSummary.plan_year,
				supplement: supp,
				originalDoc: planSummary.original_document,
				supplementPage: null,
				originalPage: null,
				derived: false,
				locale,
			}),
		},
		locale,
		`supp-lead-dir-${planSummary.plan_year}`,
	);
}

/**
 * The sentence about rows whose single items a supplement no longer prints.
 * Beside items it does print (its preliminary report rounds some of them) the
 * rows are named: "no longer item by item" would deny the figures above it.
 */
export function droppedRowsSentence(
	rowLabels: readonly string[],
	printsOtherItems: boolean,
	locale: Locale,
): string | undefined {
	if (rowLabels.length === 0) return undefined;
	const s = copy[locale].supplements;
	if (printsOtherItems) return fill(s.noticeDroppedItemsNamed, { rows: [...new Set(rowLabels)].join(", ") });
	return rowLabels.length === 1 ? s.noticeDroppedItemsOnceSingle : s.noticeDroppedItemsOnce;
}

/**
 * Build a calm SupplementNotice for an items-based topic whose single accounts
 * were dropped by a supplement while making up only part of a row.
 */
function buildPartialDroppedTopicNotice(params: {
	topicName: string;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	supplementNumber?: number | null;
	supplementPage?: number | null;
	originalPage?: number | null;
	locale: Locale;
}): SupplementNoticeData | null {
	const {
		topicName,
		planYear,
		originalDoc,
		supplements,
		supplementNumber,
		supplementPage = null,
		originalPage = null,
		locale,
	} = params;
	const supp = findSupplementRef(supplements, supplementNumber);
	if (!supp) return null;
	const ordinal = formatOrdinal(supp.number, locale);
	return withAnnotatedLead(
		{
			planYear,
			supplementNumber: supp.number,
			lead: fill(copy[locale].topics.partialDroppedLead, { ordinal, year: planYear, topicName }),
			topChanges: [],
			allChanges: [],
			links: buildNoticeLinks({
				planYear,
				supplement: supp,
				originalDoc,
				supplementPage,
				originalPage,
				derived: false,
				locale,
			}),
		},
		locale,
		`supp-lead-partial-${planYear}`,
	);
}

/** Format a backend-computed `TopicPartsSupplement` into a `SupplementNoticeData` banner. */
export function formatTopicPartsSupplementNotice(params: {
	partsSupplement: TopicPartsSupplement | null | undefined;
	topicName: string;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
}): SupplementNoticeData | null {
	const { partsSupplement, topicName, planYear, originalDoc, supplements, locale } = params;
	if (!partsSupplement || !supplements || supplements.length === 0) return null;

	if (partsSupplement.kind === "partial_dropped") {
		return buildPartialDroppedTopicNotice({
			topicName,
			planYear,
			originalDoc,
			supplements,
			supplementNumber: partsSupplement.supplement_number,
			locale,
		});
	}

	const supp = findSupplementRef(
		supplements,
		partsSupplement.supplement_number,
		partsSupplement.supplement_document_sha256,
	);
	if (!supp) return null;

	const dataLang = locale === "de" ? undefined : "de";
	const s = copy[locale].supplements;
	const changes: SupplementChangeItem[] = partsSupplement.changes.map((chg) => {
		let label: string;
		let labelLang: string | undefined;
		if (chg.is_interest_fallback_label) {
			label = copy[locale].topics.interestPaidLabel;
			labelLang = undefined;
		} else if (partsSupplement.kind === "account_lines" && (chg.item !== null || chg.label.trim().length > 0)) {
			const formatted = formatApiAccountLabel(
				{
					item: chg.item,
					label: chg.label,
					display_label: chg.display_label,
					label_truncated: chg.label_truncated,
				},
				locale,
			);
			label = formatted.label;
			labelLang = formatted.labelLang;
		} else {
			label = normalizePrintedLabel(chg.label);
			labelLang = dataLang;
		}
		const dedupKey = chg.item
			? `topic-item:${planYear}:${chg.item}`
			: `topic-part:${planYear}:${chg.label}:${chg.original_eur ?? ""}:${chg.in_force_eur ?? ""}`;
		return makeChangeItem({
			label,
			labelLang,
			dedupKey,
			inForce: chg.in_force_eur,
			original: chg.original_eur,
			isDerived: chg.derived,
			isTaxOverviewRounded: chg.is_tax_overview_rounded,
			locale,
		});
	});

	const droppedRowLabels = partsSupplement.dropped_rows.map(
		(r) => rowPlainName(r, locale) ?? normalizePrintedLabel(r.label),
	);
	if (changes.length === 0 && droppedRowLabels.length === 0) return null;

	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	const droppedItemsNote = droppedRowsSentence(droppedRowLabels, partsSupplement.has_tax_overview_filled_rows, locale);
	const hasMissingSuppPage = partsSupplement.supplement_pages.some((p) => p === null || p <= 0);
	const hasMissingOrigPage = partsSupplement.original_pages.some((p) => p === null || p <= 0);
	const useSinglePage = partsSupplement.kind === "children" || partsSupplement.kind === "interest";
	const supplementPage = hasMissingSuppPage
		? null
		: useSinglePage
			? singlePageOrNull(partsSupplement.supplement_pages)
			: boundedPagesOrNull(partsSupplement.supplement_pages);
	const originalPage = hasMissingOrigPage
		? null
		: useSinglePage
			? singlePageOrNull(partsSupplement.original_pages)
			: boundedPagesOrNull(partsSupplement.original_pages);

	return withAnnotatedLead(
		{
			planYear,
			supplementNumber: supp.number,
			lead: buildLeadSentence(supp, planYear, locale),
			entryLead: buildEntryLead(supp, planYear, locale),
			entryFoldSummary: s.noticeEntryFoldSummary,
			derivedNote: partsSupplement.any_derived
				? partsSupplement.all_derived
					? s.noticeDerivedSingleNote
					: s.noticeDerivedNote
				: undefined,
			droppedItemsNote,
			topChanges,
			allChanges,
			allChangesSummary,
			links: buildNoticeLinks({
				planYear,
				supplement: supp,
				originalDoc,
				supplementPage,
				originalPage,
				derived: partsSupplement.all_derived,
				locale,
			}),
		},
		locale,
		`supp-lead-topic-${planYear}`,
	);
}

// ---------------------------------------------------------------------------
// Supplement comparison page model: /{year}/nachtrag/ (/en/{year}/supplement/)
// ---------------------------------------------------------------------------

export interface SupplementDocView {
	number: number;
	ordinal: string;
	label: string;
	title: string;
	titleLang?: string;
	dateFormatted: string | null;
	pages: number;
	officialUrl: string;
	host: string;
	linkLabel: string;
	dataAnchorHref: string;
}

export interface SupplementComparisonRow {
	key: string;
	label: string;
	original: number | null;
	inForce: number | null;
	diff: number | null;
	originalExact: string;
	inForceExact: string;
	diffExact: string;
	diffPct: string | null;
	changed: boolean;
	isDerived: boolean;
	sourceNote: string | null;
}

export interface SupplementUnitMetricChange {
	measure: string;
	original: number | null;
	inForce: number | null;
	diff: number | null;
	originalExact: string;
	inForceExact: string;
	diffExact: string;
	isDerived: boolean;
}

export interface SupplementChangedUnitRow {
	slug: string;
	name: string;
	nameLang?: string;
	href: string;
	colorSlot: ChartSlot;
	changes: SupplementUnitMetricChange[];
	maxAbsDelta: number;
	isDerived: boolean;
	supplementPage: number | null;
	originalPage: number | null;
	supplementPageLink: SupplementNoticeLink | null;
	originalPageLink: SupplementNoticeLink | null;
}

export interface SupplementPageModel {
	planYear: number;
	supplements: SupplementDocView[];
	latestSupplement: SupplementDocView;
	originalDocTitle: string;
	originalDocTitleLang?: string;
	originalDocPages: number;
	originalDocUrl: string;
	originalDocHost: string;
	originalDocLinkLabel: string;
	originalDocDataHref: string;
	resultChanged: boolean;
	financialChanged: boolean;
	checkStatus: SupplementPlanSummary["check"]["status"];
	checkNotice: string | null;
	plainSummary: string | null;
	unchangedResultNote: string | null;
	resultRows: SupplementComparisonRow[];
	resultSourceLinks: SupplementNoticeLink[];
	financialRows: SupplementComparisonRow[];
	financialSourceLinks: SupplementNoticeLink[];
	commitmentRow: SupplementComparisonRow | null;
	commitmentSourceLinks: SupplementNoticeLink[];
	changedUnits: SupplementChangedUnitRow[];
	totalsCsvHref: string;
	totalsCsvFileName: string;
	unitsCsvHref: string;
	unitsCsvFileName: string;
}

function formatComparisonRow(row: SupplementComparisonRowApi, locale: Locale): SupplementComparisonRow {
	const missing = copy[locale].lensView.notReported;
	const fmt = (v: number | null) =>
		v === null ? missing : row.signed ? formatSignedChangeExact(v, locale) : formatEuroExact(v, locale);
	return {
		key: row.key,
		label: measureLabelForKey(row.key, locale),
		original: row.original_eur,
		inForce: row.in_force_eur,
		diff: row.diff_eur,
		originalExact: fmt(row.original_eur),
		inForceExact: fmt(row.in_force_eur),
		diffExact: row.diff_eur === null ? "–" : formatSignedChangeExact(row.diff_eur, locale),
		diffPct: row.diff_share !== null ? formatSignedShareRounded(row.diff_share, locale) : null,
		changed: row.changed,
		isDerived: row.derived,
		sourceNote: row.derived ? copy[locale].supplements.derivedLabel : null,
	};
}

/** Render a backend `SupplementPlanSummary` into the /{year}/nachtrag/ (/en/{year}/supplement/) view model. */
export function formatSupplementPageModel(planSummary: SupplementPlanSummary, locale: Locale): SupplementPageModel {
	const t = copy[locale];
	const s = t.supplements;
	const p = s.page;
	const dataLang = locale === "de" ? undefined : "de";
	const planYear = planSummary.plan_year;
	const rawSupplements = planSummary.supplements;
	if (rawSupplements.length === 0) {
		throw new Error(`Plan ${planYear} has no applied supplements.`);
	}

	const supplements: SupplementDocView[] = rawSupplements.map((ref) => {
		const ordinal = formatOrdinal(ref.number, locale);
		const label = formatSupplementDocLabel(ref.number, planYear, locale);
		const host = urlHost(ref.official_url);
		return {
			number: ref.number,
			ordinal,
			label,
			title: ref.title,
			titleLang: dataLang,
			dateFormatted: ref.source_date ? formatDate(ref.source_date, locale) : null,
			pages: ref.pages,
			officialUrl: ref.official_url,
			host,
			linkLabel: fill(s.noticeDocLink, { docLabel: label, host }),
			dataAnchorHref: dataDocumentRoute(locale, ref.sha256),
		};
	});
	const latestSuppRef = planSummary.latest_supplement;
	const latestSupplement =
		supplements.find((d) => d.number === latestSuppRef.number) ?? supplements[supplements.length - 1];

	const origDoc = planSummary.original_document;
	const origDocLabel = `${t.documentKinds[origDoc.kind] ?? origDoc.kind} ${origDoc.plan_year}`;

	const resultRows = planSummary.result_totals.rows.map((r) => formatComparisonRow(r, locale));
	const financialRows = planSummary.financial_totals
		? planSummary.financial_totals.rows.map((r) => formatComparisonRow(r, locale))
		: [];
	const commitmentRow = planSummary.commitment ? formatComparisonRow(planSummary.commitment.row, locale) : null;

	const joinHumanList = (parts: readonly string[]): string => {
		if (parts.length <= 1) return parts[0] ?? "";
		if (parts.length === 2) return `${parts[0]}${p.changedWhatJoinAnd}${parts[1]}`;
		return `${parts.slice(0, -1).join(", ")}${p.changedWhatJoinAnd}${parts[parts.length - 1]}`;
	};

	let plainSummary: string | null = null;
	let unchangedResultNote: string | null = null;
	if (!planSummary.result_changed) {
		const changedParts: string[] = [];
		if (planSummary.investments_changed) changedParts.push(p.changedWhatInvestments);
		if (planSummary.loans_changed) changedParts.push(p.changedWhatLoans);
		if (planSummary.commitments_changed) changedParts.push(p.changedWhatCommitments);
		plainSummary =
			changedParts.length > 0
				? fill(p.resultUnchangedSummary, { what: joinHumanList(changedParts) })
				: p.resultUnchangedNone;
		const incRow = resultRows.find((r) => r.key === "income");
		const expRow = resultRows.find((r) => r.key === "expenses");
		const resRow = resultRows.find((r) => r.key === "result");
		if (incRow && expRow && resRow) {
			unchangedResultNote = fill(p.resultUnchangedTotalsNote, {
				income: incRow.inForceExact,
				expenses: expRow.inForceExact,
				result: resRow.inForceExact,
				year: planYear,
			});
		}
	}

	const buildSectionLinks = (sec: {
		derived: boolean;
		supplement_number: number;
		supplement_document_sha256: string | null;
		supplement_page: number | null;
		original_page: number | null;
	}): SupplementNoticeLink[] => {
		const suppRef =
			findSupplementRef(rawSupplements, sec.supplement_number, sec.supplement_document_sha256) ?? latestSuppRef;
		const suppDocLabel = formatSupplementDocLabel(suppRef.number, planYear, locale);
		return [
			buildDocLink(
				suppDocLabel,
				suppRef.official_url,
				sec.derived ? null : sec.supplement_page,
				locale,
				"supplement-doc",
			),
			buildDocLink(origDocLabel, origDoc.official_url, sec.original_page, locale, "original-doc"),
		];
	};

	const resultSourceLinks = buildSectionLinks(planSummary.result_totals);
	const financialSourceLinks =
		planSummary.financial_totals && financialRows.length > 0 ? buildSectionLinks(planSummary.financial_totals) : [];
	const commitmentSourceLinks = planSummary.commitment ? buildSectionLinks(planSummary.commitment) : [];

	const missing = t.lensView.notReported;
	const changedUnits: SupplementChangedUnitRow[] = planSummary.changed_units
		.map((u) => {
			const colorSlot: ChartSlot = u.in_task_lens ? areaSlot({ code: u.task_area_code }) : "neutral";
			const suppRef =
				findSupplementRef(rawSupplements, u.supplement_number, u.supplement_document_sha256) ?? latestSuppRef;
			const suppDocLabel = formatSupplementDocLabel(suppRef.number, planYear, locale);
			const changes: SupplementUnitMetricChange[] = u.changes.map((c) => {
				const fmt = (v: number | null) =>
					v === null ? missing : c.signed ? formatSignedChangeExact(v, locale) : formatEuroExact(v, locale);
				return {
					measure: measureLabelForKey(c.measure_key, locale),
					original: c.original_eur,
					inForce: c.in_force_eur,
					diff: c.diff_eur,
					originalExact: fmt(c.original_eur),
					inForceExact: fmt(c.in_force_eur),
					diffExact: c.diff_eur === null ? "–" : formatSignedChangeExact(c.diff_eur, locale),
					isDerived: c.derived,
				};
			});
			return {
				slug: u.slug,
				name: u.name,
				nameLang: dataLang,
				href: `${unitRoute(locale, planYear, u.slug, "default")}#${PICTURE_ANCHOR}`,
				colorSlot,
				changes,
				maxAbsDelta: u.max_abs_delta_eur,
				isDerived: u.derived,
				supplementPage: u.supplement_page,
				originalPage: u.original_page,
				supplementPageLink: u.derived
					? null
					: buildDocLink(suppDocLabel, suppRef.official_url, u.supplement_page, locale, "supplement-doc"),
				originalPageLink:
					u.original_page !== null
						? buildDocLink(origDocLabel, origDoc.official_url, u.original_page, locale, "original-doc")
						: null,
			};
		})
		.sort((a, b) => b.maxAbsDelta - a.maxAbsDelta || a.name.localeCompare(b.name, "de-DE"));

	const csvTotalRows = [
		...(planSummary.result_changed || (!planSummary.financial_changed && !commitmentRow) ? resultRows : []),
		...(planSummary.financial_changed || !commitmentRow ? financialRows : []),
		...(commitmentRow ? [commitmentRow] : []),
	];
	const totalsCsvLines = [
		[p.colItem, p.colOriginal, p.colInForce, p.colDiff].map(escapeCsvCell).join(","),
		...csvTotalRows.map((r) =>
			[
				r.label,
				r.original !== null ? String(r.original) : "",
				r.inForce !== null ? String(r.inForce) : "",
				r.diff !== null ? String(r.diff) : "",
			]
				.map(escapeCsvCell)
				.join(","),
		),
	];
	const totalsCsv = `\uFEFF${totalsCsvLines.join("\n")}\n`;

	const unitsCsvLines = [
		[p.colUnit, p.colMeasure, p.colOriginal, p.colInForce, p.colDiff].map(escapeCsvCell).join(","),
		...changedUnits.flatMap((u) =>
			u.changes.map((c) =>
				[
					u.name,
					c.measure,
					c.original !== null ? String(c.original) : "",
					c.inForce !== null ? String(c.inForce) : "",
					c.diff !== null ? String(c.diff) : "",
				]
					.map(escapeCsvCell)
					.join(","),
			),
		),
	];
	const unitsCsv = `\uFEFF${unitsCsvLines.join("\n")}\n`;

	const origHost = urlHost(origDoc.official_url);
	const chk = planSummary.check;
	let checkNotice: string | null = null;
	if (chk.status === "derived") {
		const derivedParts: string[] = [];
		if (chk.result_overall_status === "derived") derivedParts.push(p.checkDerivedPartResult);
		if (chk.financial_overall_status === "derived") derivedParts.push(p.checkDerivedPartFinancial);
		if (chk.commitment_status === "derived") derivedParts.push(p.checkDerivedPartCommitments);
		if (chk.derived_units_count > 0) {
			derivedParts.push(
				fill(p.checkDerivedPartUnits, {
					derived: chk.derived_units_count,
					total: chk.changed_units_count,
				}),
			);
		}
		if (derivedParts.length === 0) {
			checkNotice = p.checkDerivedFallbackNote;
		} else {
			const partsText =
				derivedParts.length === 1
					? derivedParts[0]
					: `${derivedParts.slice(0, -1).join(", ")} ${p.checkDerivedListAnd} ${derivedParts[derivedParts.length - 1]}`;
			checkNotice = fill(p.checkDerivedNote, { parts: partsText });
		}
	}
	return {
		planYear,
		supplements,
		latestSupplement,
		originalDocTitle: origDoc.title,
		originalDocTitleLang: dataLang,
		originalDocPages: origDoc.pages,
		originalDocUrl: origDoc.official_url,
		originalDocHost: origHost,
		originalDocLinkLabel: fill(s.noticeDocLink, { docLabel: origDocLabel, host: origHost }),
		originalDocDataHref: dataDocumentRoute(locale, origDoc.sha256),
		resultChanged: planSummary.result_changed,
		financialChanged: planSummary.financial_changed,
		checkStatus: chk.status,
		checkNotice,
		plainSummary,
		unchangedResultNote,
		resultRows,
		resultSourceLinks,
		financialRows,
		financialSourceLinks,
		commitmentRow,
		commitmentSourceLinks,
		changedUnits,
		totalsCsvHref: tableCsvDataHref(totalsCsv),
		totalsCsvFileName: supplementTotalsCsvFileName(locale, planYear),
		unitsCsvHref: tableCsvDataHref(unitsCsv),
		unitsCsvFileName: supplementUnitsCsvFileName(locale, planYear),
	};
}

/** Format a document's kind and year, including the supplement ordinal for supplementary budgets. */
export function formatSupplementAwareDocLabel(
	kind: string,
	planYear: number,
	locale: Locale,
	supplement?: number | null,
): string {
	if ((kind === "supplementary_budget" || kind === "supplement") && supplement != null && supplement >= 1) {
		return formatSupplementDocLabel(supplement, planYear, locale);
	}
	const label = copy[locale].documentKinds[kind] ?? kind;
	return `${label} ${planYear}`;
}

/** Format the short display label for a table's pages, returning "berechnet aus den Produkten" when no page exists. */
export function formatPagesOrDerived(
	pages: readonly (number | null | undefined)[],
	locale: Locale,
	formatPagesFn: (nums: readonly number[], loc: Locale) => string,
	isDerived = false,
): string {
	const valid = pages.filter((p): p is number => typeof p === "number" && p > 0);
	if (valid.length === 0) {
		const hasNullPage = pages.some((p) => p === null);
		return isDerived || hasNullPage ? copy[locale].supplements.derivedFromProducts : "";
	}
	return formatPagesFn(valid, locale);
}

/** Short label for a supplemented plan's year in comparison/source copy. */
export function formatPlanWithSupplementLabel(
	planYear: number,
	supplementNumber: number | null | undefined,
	locale: Locale,
): string {
	if (supplementNumber != null && supplementNumber >= 1) {
		return fill(copy[locale].supplements.compareWithSupplement, {
			year: planYear,
			ordinal: formatOrdinal(supplementNumber, locale),
		});
	}
	return `${copy[locale].documentKinds.budget_plan} ${planYear}`;
}

export interface SourceSupplementItem {
	label: string;
	labelSegments?: TermTextSegment[];
	shortTag: string;
	shortTagSegments?: TermTextSegment[];
	officialUrl: string;
	linkLabel: string;
	pageHref: string;
	pageLinkLabel: string;
}

function annotateSupplementOnly(text: string, locale: Locale, scopeId: string): TermTextSegment[] {
	const tracker = createSectionTermTracker(locale, scopeId);
	return annotateTextWithTerms(text, tracker).map((seg) =>
		seg.kind === "term" && seg.term.termId !== "nachtragshaushalt" ? { kind: "text", value: seg.term.label } : seg,
	);
}

function withAnnotatedLead(data: SupplementNoticeData, locale: Locale, scopeId: string): SupplementNoticeData {
	return {
		...data,
		leadSegments: annotateSupplementOnly(data.lead, locale, scopeId),
	};
}

/** Build SourceNotice supplement entries for a plan's applied supplementary budgets. */
export function buildSourceSupplementItems(
	supplements: readonly SupplementRef[] | undefined | null,
	planYear: number,
	locale: Locale,
): SourceSupplementItem[] {
	if (!supplements || supplements.length === 0) return [];
	const s = copy[locale].supplements;
	const tracker = createSectionTermTracker(locale, `src-supp-${planYear}`);
	return [...supplements]
		.sort((a, b) => a.number - b.number)
		.map((ref) => {
			const ordinal = formatOrdinal(ref.number, locale);
			const docLabel = formatSupplementDocLabel(ref.number, planYear, locale);
			const host = urlHost(ref.official_url);
			const label = fill(s.sourceIncludedNote, { ordinal, year: planYear });
			const shortTag = formatSupplementShortTag(ref.number, locale);
			return {
				label,
				labelSegments: annotateTextWithTerms(label, tracker),
				shortTag,
				shortTagSegments: annotateSupplementOnly(shortTag, locale, `src-supp-tag-${planYear}-${ref.number}`),
				officialUrl: ref.official_url,
				linkLabel: fill(s.noticeDocLink, { docLabel, host }),
				pageHref: supplementRoute(locale, planYear),
				pageLinkLabel: fill(s.noticeSupplementPageLink, { ordinal, year: planYear }),
			};
		});
}
