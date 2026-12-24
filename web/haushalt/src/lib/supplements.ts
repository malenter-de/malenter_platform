// Pure domain and presentation helpers for applied supplementary budgets
// (Nachtragshaushalte): headline tags, inline notices directly above changed
// tables or figures, and the /{year}/nachtrag/ (/en/{year}/supplement/) view
// model comparing the plan as first decided with figures in force.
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
	FinancialFigures,
	IncomeTaxOverviewSource,
	IncomeView,
	KindFigures,
	LensTree,
	Node,
	Plan,
	ReplacedAmount,
	ReplacedFinancialFigures,
	ReplacedResultFigures,
	ResultFigures,
	RowBlock,
	SupplementRef,
	Table,
	TopicPartsSupplement,
	UnitDetail,
} from "./api/index.ts";
import {
	type ColumnRef,
	escapeCsvCell,
	getColumnFigure,
	getColumnFigureIndex,
	indexLensTree,
	type LensIndex,
	PICTURE_ANCHOR,
} from "./budget.ts";
import { type ChartSlot, nodeColour } from "./colours.ts";
import {
	formatDate,
	formatEuroExact,
	formatEuroShort,
	formatOrdinal,
	formatSignedChangeExact,
	formatSignedShareRounded,
} from "./format.ts";
import { getColumnFinancial } from "./investments.ts";
import { isSignedTotalBlock, requireRowBlock, rowPlainName } from "./row-blocks.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
import { displayNodeLabel } from "./view-helpers.ts";

export interface KnownTaxOverviewAccount {
	amountEur: number;
	precisionEur: number;
}

/** True when a rounded preliminary-report figure agrees with the exact original within its rounding precision. */
export function isWithinTaxOverviewPrecision(inForceEur: number, originalEur: number, precisionEur: number): boolean {
	return precisionEur > 1 && Math.abs(inForceEur - originalEur) <= precisionEur;
}

/**
 * Index backend-accepted preliminary-report tax-overview accounts from an
 * `IncomeView` by result row number (`row -> itemCode -> { amountEur, precisionEur }`).
 * Zero client-side fallback rules: every entry was accepted by Python `haushalt.income`.
 */
export function indexKnownTaxOverviewAccountsByRow(
	view: IncomeView | null | undefined,
): Map<number, Map<string, KnownTaxOverviewAccount>> {
	const byRow = new Map<number, Map<string, KnownTaxOverviewAccount>>();
	if (!view) return byRow;
	const ingest = (rowNo: number, src: IncomeTaxOverviewSource | null | undefined) => {
		if (!src?.known_accounts || src.known_accounts.length === 0) return;
		const map = byRow.get(rowNo) ?? new Map<string, KnownTaxOverviewAccount>();
		for (const acc of src.known_accounts) {
			map.set(acc.item.trim(), { amountEur: acc.amount_eur, precisionEur: src.precision_eur });
		}
		byRow.set(rowNo, map);
	};
	for (const kind of view.kinds) {
		ingest(kind.row, kind.tax_overview_source);
	}
	if (view.levies?.transfers && view.levies.transfers.row !== null) {
		ingest(view.levies.transfers.row, view.levies.transfers.tax_overview_source);
	}
	return byRow;
}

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
	inForceText: string;
	originalText: string;
	diffText: string | null;
	isDropped?: boolean;
	isDerived?: boolean;
	absDelta: number;
	formattedLine: string;
	compactLine?: string;
}

export interface SupplementNoticeData {
	planYear: number;
	supplementNumber: number;
	lead: string;
	entryLead?: string;
	entryFoldSummary?: string;
	compactLead?: string;
	compactText?: string;
	originallySummary?: string;
	derivedNote?: string;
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
	signed?: boolean;
	locale: Locale;
}): FormattedCompactPair {
	const { inForce, original, signed = false, locale } = params;
	const missing = copy[locale].lensView.notReported;
	const exactFmt = (v: number) => (signed ? formatSignedChangeExact(v, locale) : formatEuroExact(v, locale));
	const shortFmt = (v: number) => (signed ? formatSignedChangeExact(v, locale) : formatEuroShort(v, locale));

	const inForceShort = inForce !== null ? shortFmt(inForce) : missing;
	const origShort = original !== null ? shortFmt(original) : missing;
	const delta = inForce !== null && original !== null ? inForce - original : null;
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
	signed?: boolean;
	locale: Locale;
}): string {
	const { label, inForce, original, signed = false, locale } = params;
	const s = copy[locale].supplements;
	const pair = formatSupplementCompactPair({ inForce, original, signed, locale });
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

function makeChangeItem(params: {
	label: string;
	labelLang?: string;
	inForce: number | null;
	original: number | null;
	signed?: boolean;
	isDerived?: boolean;
	isTaxOverviewRounded?: boolean;
	locale: Locale;
}): SupplementChangeItem {
	const {
		label,
		labelLang,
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
			inForceText: s.droppedLabel,
			originalText: origText,
			diffText: null,
			isDropped: true,
			isDerived,
			absDelta: Math.abs(original),
			formattedLine: fill(s.noticeItemDropped, { label, original: origText }),
		};
	}
	const inForceText =
		inForce !== null ? (signed ? formatSignedChangeExact(inForce, locale) : formatEuroExact(inForce, locale)) : missing;
	const delta = inForce !== null && original !== null ? inForce - original : null;
	const diffText = delta !== null ? formatSignedChangeExact(delta, locale) : null;
	const base = fill(s.noticeItemLine, {
		label,
		inForce: inForceText,
		original: origText,
		diff: diffText ?? "–",
	});
	const compactLine = formatSupplementCompactLine({ label, inForce, original, signed, locale });
	const suffixes: string[] = [];
	if (isDerived) suffixes.push(s.noticeItemDerivedSuffix);
	if (isTaxOverviewRounded) suffixes.push(s.noticeItemTaxOverviewSuffix);
	return {
		label,
		labelLang,
		inForceText,
		originalText: origText,
		diffText,
		isDropped: false,
		isDerived,
		absDelta: delta !== null ? Math.abs(delta) : Math.abs(inForce ?? original ?? 0),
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

/** Build a SupplementNotice directly above a ResultFigures totals block (TotalsStrip). */
export function buildResultTotalsSupplementNotice(params: {
	figures: ResultFigures | null | undefined;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
}): SupplementNoticeData | null {
	const { figures, planYear, originalDoc, supplements, locale } = params;
	const rep = figures?.replaced;
	if (!figures || !rep) return null;
	const supp = findSupplementRef(supplements, rep.supplement, rep.supplement_document_sha256);
	if (!supp) return null;

	const t = copy[locale];
	const s = t.supplements;
	const p = s.page;
	const changes: SupplementChangeItem[] = [];
	if (figures.income !== rep.income) {
		changes.push(
			makeChangeItem({
				label: p.measureIncome,
				inForce: figures.income,
				original: rep.income,
				isDerived: Boolean(rep.derived),
				locale,
			}),
		);
	}
	if (figures.expenses !== rep.expenses) {
		changes.push(
			makeChangeItem({
				label: p.measureExpenses,
				inForce: figures.expenses,
				original: rep.expenses,
				isDerived: Boolean(rep.derived),
				locale,
			}),
		);
	}
	if (figures.result !== rep.result) {
		changes.push(
			makeChangeItem({
				label: p.measureResult,
				inForce: figures.result,
				original: rep.result,
				signed: true,
				isDerived: Boolean(rep.derived),
				locale,
			}),
		);
	}
	if (changes.length === 0) return null;

	const origParts: string[] = [];
	if (rep.income !== null && figures.income !== rep.income) {
		origParts.push(`${p.measureIncome} ${formatEuroExact(rep.income, locale)}`);
	}
	if (rep.expenses !== null && figures.expenses !== rep.expenses) {
		origParts.push(`${p.measureExpenses} ${formatEuroExact(rep.expenses, locale)}`);
	}
	if (rep.result !== null && figures.result !== rep.result) {
		origParts.push(`${p.measureResult} ${formatSignedChangeExact(rep.result, locale)}`);
	}

	const isDerived = Boolean(rep.derived);
	return {
		planYear,
		supplementNumber: supp.number,
		lead: buildLeadSentence(supp, planYear, locale),
		entryLead: buildEntryLead(supp, planYear, locale),
		entryFoldSummary: s.noticeEntryFoldSummary,
		originallySummary: origParts.length > 0 ? `${s.noticeOriginallyPrefix} ${origParts.join(", ")}.` : undefined,
		derivedNote: isDerived ? s.noticeDerivedSingleNote : undefined,
		topChanges: changes,
		allChanges: [],
		links: buildNoticeLinks({
			planYear,
			supplement: supp,
			originalDoc,
			supplementPage: rep.supplement_page,
			originalPage: rep.page,
			derived: isDerived,
			locale,
		}),
	};
}

/** Build a SupplementNotice directly above an InvestmentsSummary / financial totals block. */
export function buildFinancialTotalsSupplementNotice(params: {
	figures: FinancialFigures | null | undefined;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
}): SupplementNoticeData | null {
	const { figures, planYear, originalDoc, supplements, locale } = params;
	const rep = figures?.replaced;
	if (!figures || !rep) return null;
	const supp = findSupplementRef(supplements, rep.supplement, rep.supplement_document_sha256);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const p = s.page;
	const fields: { key: keyof ReplacedFinancialFigures & keyof FinancialFigures; label: string; signed?: boolean }[] = [
		{ key: "investing_in", label: p.measureInvestingIn },
		{ key: "investing_out", label: p.measureInvestingOut },
		{ key: "investing", label: p.measureInvesting, signed: true },
		{ key: "borrowing", label: p.measureBorrowing },
		{ key: "repayment", label: p.measureRepayment },
	];

	const changes: SupplementChangeItem[] = [];
	const origParts: string[] = [];
	for (const f of fields) {
		const curVal = figures[f.key] as number | null;
		const oldVal = rep[f.key] as number | null;
		if (curVal === oldVal) continue;
		changes.push(
			makeChangeItem({
				label: f.label,
				inForce: curVal,
				original: oldVal,
				signed: f.signed,
				isDerived: Boolean(rep.derived),
				locale,
			}),
		);
		if (oldVal !== null) {
			origParts.push(
				`${f.label} ${f.signed ? formatSignedChangeExact(oldVal, locale) : formatEuroExact(oldVal, locale)}`,
			);
		}
	}
	if (changes.length === 0) return null;

	const isDerived = Boolean(rep.derived);
	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	return {
		planYear,
		supplementNumber: supp.number,
		lead: buildLeadSentence(supp, planYear, locale),
		entryLead: buildEntryLead(supp, planYear, locale),
		entryFoldSummary: s.noticeEntryFoldSummary,
		originallySummary: origParts.length > 0 ? `${s.noticeOriginallyPrefix} ${origParts.join(", ")}.` : undefined,
		derivedNote: isDerived ? s.noticeDerivedSingleNote : undefined,
		topChanges,
		allChanges,
		allChangesSummary,
		links: buildNoticeLinks({
			planYear,
			supplement: supp,
			originalDoc,
			supplementPage: rep.supplement_page,
			originalPage: rep.page,
			derived: isDerived,
			locale,
		}),
	};
}

/**
 * Build a SupplementNotice directly above a LevelExplorer showing child nodes
 * whose displayed measure (`"expenses"` by default, or `"income"`) changed.
 * Units whose displayed measure did not change are never listed.
 */
export function buildChildrenSupplementNotice(params: {
	children: readonly Node[];
	col: ColumnRef;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
	index?: LensIndex | null;
	measure?: "expenses" | "income";
}): SupplementNoticeData | null {
	const { children, col, planYear, originalDoc, supplements, locale, index, measure = "expenses" } = params;
	const changes: SupplementChangeItem[] = [];
	const suppPages: (number | null)[] = [];
	const origPages: (number | null)[] = [];
	let anyDerived = false;
	let allDerived = true;
	let topRep: ReplacedResultFigures | null = null;

	for (const child of children) {
		const fig = getColumnFigure(child.figures, col);
		const rep = fig?.replaced;
		if (!fig || !rep) continue;
		const inForce = measure === "income" ? fig.income : fig.expenses;
		const original = measure === "income" ? rep.income : rep.expenses;
		if (inForce === original) continue;
		if (!topRep || rep.supplement > topRep.supplement) topRep = rep;
		const isDerived = Boolean(rep.derived);
		if (isDerived) anyDerived = true;
		else allDerived = false;
		if (!isDerived) suppPages.push(rep.supplement_page);
		origPages.push(rep.page);
		const disp = displayNodeLabel(child, locale, index);
		changes.push(
			makeChangeItem({
				label: disp.label,
				labelLang: disp.labelLang,
				inForce,
				original,
				isDerived,
				locale,
			}),
		);
	}

	if (changes.length === 0 || !topRep) return null;
	const supp = findSupplementRef(supplements, topRep.supplement, topRep.supplement_document_sha256);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	const firstCompact = topChanges[0].compactLine ?? topChanges[0].formattedLine;
	const moreCompact = changes.length > 1 ? ` ${fill(s.noticeCompactMore, { count: changes.length - 1 })}` : "";
	const compactText = anyDerived
		? `${firstCompact}${moreCompact} (${s.noticeItemDerivedSuffix}).`
		: `${firstCompact}${moreCompact}.`;
	return {
		planYear,
		supplementNumber: supp.number,
		lead: buildLeadSentence(supp, planYear, locale),
		entryLead: buildEntryLead(supp, planYear, locale),
		entryFoldSummary: s.noticeEntryFoldSummary,
		compactLead: buildCompactLead(supp, planYear, locale),
		compactText,
		derivedNote: anyDerived ? (allDerived ? s.noticeDerivedSingleNote : s.noticeDerivedNote) : undefined,
		topChanges,
		allChanges,
		allChangesSummary,
		links: buildNoticeLinks({
			planYear,
			supplement: supp,
			originalDoc,
			supplementPage: singlePageOrNull(suppPages),
			originalPage: singlePageOrNull(origPages),
			derived: allDerived,
			locale,
		}),
	};
}

export interface NodeInterestPaidSupplement {
	inForce: number | null;
	original: number | null;
	changed: boolean;
	supplementNumber: number | null;
	supplementSha256: string | null;
	supplementPage: number | null;
	originalPage: number | null;
	derived: boolean;
}

/**
 * Extract gross interest paid (`block === "financial"`, `sign === -1`) in force and before
 * any applied supplement for one node (root or unit) in `col`.
 */
export function extractNodeInterestPaidSupplement(
	node: Node | null | undefined,
	col: ColumnRef,
): NodeInterestPaidSupplement | null {
	if (!node?.kinds || node.kinds.length === 0) return null;
	const colIdx = getColumnFigureIndex(node.figures, col);
	if (colIdx === -1) return null;

	let inForceSum = 0;
	let hasInForce = false;
	let origSum = 0;
	let hasOrig = false;
	let anyReplacedDiff = false;
	let topRep: ReplacedAmount | null = null;
	let anyDerived = false;
	let allDerived = true;
	const suppPages: (number | null)[] = [];
	const origPages: (number | null)[] = [];

	for (const kind of node.kinds) {
		if (requireRowBlock(kind, `node kind row ${kind.row}`) !== "financial" || kind.sign !== -1) continue;
		const inForce = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
		const rep = kind.replaced && colIdx < kind.replaced.length ? (kind.replaced[colIdx] ?? null) : null;
		const original = rep ? rep.amount_eur : inForce;
		if (inForce !== null) {
			inForceSum += inForce;
			hasInForce = true;
		}
		if (original !== null) {
			origSum += original;
			hasOrig = true;
		}
		if (rep && inForce !== rep.amount_eur) {
			anyReplacedDiff = true;
			if (!topRep || rep.supplement > topRep.supplement) topRep = rep;
			const isDerived = Boolean(rep.derived);
			if (isDerived) anyDerived = true;
			else allDerived = false;
			if (!isDerived) suppPages.push(rep.supplement_page);
			origPages.push(rep.page);
		}
	}

	if (!hasInForce && !hasOrig) return null;
	const inForce = hasInForce ? inForceSum : null;
	const original = hasOrig ? origSum : null;
	return {
		inForce,
		original,
		changed: anyReplacedDiff && inForce !== original,
		supplementNumber: topRep?.supplement ?? null,
		supplementSha256: topRep?.supplement_document_sha256 ?? null,
		supplementPage: singlePageOrNull(suppPages),
		originalPage: singlePageOrNull(origPages),
		derived: anyDerived && allDerived,
	};
}

/**
 * Build a SupplementNotice directly above the paying-units ring of an interest
 * topic (`measure === "interest"`): reads gross interest paid (`block === "financial"`,
 * `sign === -1`) per leaf unit and lists ONLY units whose interest paid changed.
 * Falls back to `taskIndex.root` interest paid only when no individual unit
 * carries `replaced` while root interest changed.
 */
export function buildInterestTopicSupplementNotice(params: {
	taskIndex: LensIndex;
	col: ColumnRef;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
}): SupplementNoticeData | null {
	const { taskIndex, col, planYear, originalDoc, supplements, locale } = params;
	const changes: SupplementChangeItem[] = [];
	const suppPages: (number | null)[] = [];
	const origPages: (number | null)[] = [];
	let anyDerived = false;
	let allDerived = true;
	let topSuppNum: number | null = null;
	let topSuppSha: string | null = null;

	const record = (label: string, labelLang: string | undefined, info: NodeInterestPaidSupplement) => {
		if (info.supplementNumber !== null && (topSuppNum === null || info.supplementNumber > topSuppNum)) {
			topSuppNum = info.supplementNumber;
			topSuppSha = info.supplementSha256;
		}
		if (info.derived) anyDerived = true;
		else allDerived = false;
		if (!info.derived) suppPages.push(info.supplementPage);
		origPages.push(info.originalPage);
		changes.push(
			makeChangeItem({
				label,
				labelLang,
				inForce: info.inForce,
				original: info.original,
				isDerived: info.derived,
				locale,
			}),
		);
	};

	for (const node of taskIndex.byId.values()) {
		if (node.kind !== "unit") continue;
		if ((taskIndex.childrenByParent.get(node.id)?.length ?? 0) > 0) continue;
		const info = extractNodeInterestPaidSupplement(node, col);
		if (!info?.changed) continue;
		const disp = displayNodeLabel(node, locale, taskIndex);
		record(disp.label, disp.labelLang, info);
	}

	if (changes.length === 0) {
		const rootInfo = extractNodeInterestPaidSupplement(taskIndex.root, col);
		if (rootInfo?.changed) {
			const rootInterestKind = taskIndex.root.kinds?.find(
				(k) => requireRowBlock(k, `root kind row ${k.row}`) === "financial" && k.sign === -1,
			);
			const dataLang = locale === "de" ? undefined : "de";
			record(
				rootInterestKind ? normalizePrintedLabel(rootInterestKind.label) : copy[locale].topics.interestPaidLabel,
				rootInterestKind ? dataLang : undefined,
				rootInfo,
			);
		}
	}

	if (changes.length === 0 || topSuppNum === null) return null;
	const supp = findSupplementRef(supplements, topSuppNum, topSuppSha);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	const firstCompact = topChanges[0].compactLine ?? topChanges[0].formattedLine;
	const moreCompact = changes.length > 1 ? ` ${fill(s.noticeCompactMore, { count: changes.length - 1 })}` : "";
	const compactText = anyDerived
		? `${firstCompact}${moreCompact} (${s.noticeItemDerivedSuffix}).`
		: `${firstCompact}${moreCompact}.`;
	return {
		planYear,
		supplementNumber: supp.number,
		lead: buildLeadSentence(supp, planYear, locale),
		entryLead: buildEntryLead(supp, planYear, locale),
		entryFoldSummary: s.noticeEntryFoldSummary,
		compactLead: buildCompactLead(supp, planYear, locale),
		compactText,
		derivedNote: anyDerived ? (allDerived ? s.noticeDerivedSingleNote : s.noticeDerivedNote) : undefined,
		topChanges,
		allChanges,
		allChangesSummary,
		links: buildNoticeLinks({
			planYear,
			supplement: supp,
			originalDoc,
			supplementPage: singlePageOrNull(suppPages),
			originalPage: singlePageOrNull(origPages),
			derived: allDerived,
			locale,
		}),
	};
}

/** Build a SupplementNotice directly above a kind-based figure or table (flow, explain, unit kinds, income, financial kinds). */
export function buildKindsSupplementNotice(params: {
	kinds: readonly KindFigures[] | undefined | null;
	colIdx: number;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
	blocksFilter?: ReadonlySet<RowBlock>;
}): SupplementNoticeData | null {
	const { kinds, colIdx, planYear, originalDoc, supplements, locale, blocksFilter } = params;
	if (!kinds || kinds.length === 0 || colIdx < 0) return null;
	const dataLang = locale === "de" ? undefined : "de";
	const changes: SupplementChangeItem[] = [];
	const suppPages: (number | null)[] = [];
	const origPages: (number | null)[] = [];
	let anyDerived = false;
	let allDerived = true;
	let topRep: ReplacedAmount | null = null;

	for (const kind of kinds) {
		if (blocksFilter && !blocksFilter.has(requireRowBlock(kind, `kind row ${kind.row}`))) continue;
		const rep = kind.replaced && colIdx < kind.replaced.length ? (kind.replaced[colIdx] ?? null) : null;
		if (!rep) continue;
		const inForce = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
		if (inForce === rep.amount_eur) continue;
		if (!topRep || rep.supplement > topRep.supplement) topRep = rep;
		const isDerived = Boolean(rep.derived);
		if (isDerived) anyDerived = true;
		else allDerived = false;
		if (!isDerived) suppPages.push(rep.supplement_page);
		origPages.push(rep.page);
		changes.push(
			makeChangeItem({
				label: normalizePrintedLabel(kind.label),
				labelLang: dataLang,
				inForce,
				original: rep.amount_eur,
				isDerived,
				locale,
			}),
		);
	}

	if (changes.length === 0 || !topRep) return null;
	const supp = findSupplementRef(supplements, topRep.supplement, topRep.supplement_document_sha256);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	return {
		planYear,
		supplementNumber: supp.number,
		lead: buildLeadSentence(supp, planYear, locale),
		entryLead: buildEntryLead(supp, planYear, locale),
		entryFoldSummary: s.noticeEntryFoldSummary,
		derivedNote: anyDerived ? (allDerived ? s.noticeDerivedSingleNote : s.noticeDerivedNote) : undefined,
		topChanges,
		allChanges,
		allChangesSummary,
		links: buildNoticeLinks({
			planYear,
			supplement: supp,
			originalDoc,
			supplementPage: singlePageOrNull(suppPages),
			originalPage: singlePageOrNull(origPages),
			derived: allDerived,
			locale,
		}),
	};
}

/** Build a SupplementNotice directly above one unit BudgetTable whenever any line in that table has `replaced`. */
export function buildUnitTableSupplementNotice(params: {
	table: Table;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
	knownTaxOverviewByRow?: ReadonlyMap<number, ReadonlyMap<string, KnownTaxOverviewAccount>> | null;
}): SupplementNoticeData | null {
	const { table, planYear, originalDoc, supplements, locale, knownTaxOverviewByRow } = params;
	const dataLang = locale === "de" ? undefined : "de";
	const changes: SupplementChangeItem[] = [];
	const suppPages: (number | null)[] = [];
	const origPages: (number | null)[] = [];
	let anyDerived = false;
	let allDerived = true;
	let topRep: ReplacedAmount | null = null;

	for (const line of table.lines) {
		if (!line.replaced || line.replaced.length === 0) continue;
		for (let colIdx = 0; colIdx < line.replaced.length; colIdx++) {
			const rep = line.replaced[colIdx];
			if (!rep) continue;
			const col = table.columns[colIdx];
			let inForce = colIdx < line.amounts.length ? (line.amounts[colIdx] ?? null) : null;
			let isTaxOverviewRounded = false;
			let taxOverviewPrecisionEur = 1;
			if (
				inForce === null &&
				line.item !== null &&
				table.statement === "result" &&
				knownTaxOverviewByRow &&
				col?.role === "plan" &&
				col.fiscal_year === planYear
			) {
				const match = knownTaxOverviewByRow.get(line.row)?.get(line.item.trim());
				if (match) {
					inForce = match.amountEur;
					isTaxOverviewRounded = true;
					taxOverviewPrecisionEur = match.precisionEur;
				}
			}
			if (inForce === rep.amount_eur) continue;
			if (inForce === null && rep.amount_eur === 0) continue;
			if (
				isTaxOverviewRounded &&
				inForce !== null &&
				rep.amount_eur !== null &&
				isWithinTaxOverviewPrecision(inForce, rep.amount_eur, taxOverviewPrecisionEur)
			) {
				continue;
			}
			if (!topRep || rep.supplement > topRep.supplement) topRep = rep;
			const isDerived = Boolean(rep.derived);
			if (isDerived) anyDerived = true;
			else allDerived = false;
			if (!isDerived) suppPages.push(rep.supplement_page);
			origPages.push(rep.page);
			const colTag =
				col?.role === "commitment"
					? ` (${copy[locale].rolesShort.commitment})`
					: col?.fiscal_year != null && col.fiscal_year !== planYear
						? ` (${col.fiscal_year})`
						: "";
			const formattedLine =
				line.item !== null || line.label.trim().length > 0
					? formatApiAccountLabel(line, locale)
					: { label: normalizePrintedLabel(line.label), labelLang: dataLang };
			const baseLabel = formattedLine.label;
			const label = `${baseLabel}${colTag}`;
			changes.push(
				makeChangeItem({
					label,
					labelLang: formattedLine.labelLang,
					inForce,
					original: rep.amount_eur,
					signed: line.total && isSignedTotalBlock(requireRowBlock(line, `unit table line row ${line.row}`)),
					isDerived,
					isTaxOverviewRounded,
					locale,
				}),
			);
		}
	}

	if (changes.length === 0 || !topRep) return null;
	const supp = findSupplementRef(supplements, topRep.supplement, topRep.supplement_document_sha256);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	return {
		planYear,
		supplementNumber: supp.number,
		lead: buildLeadSentence(supp, planYear, locale),
		entryLead: buildEntryLead(supp, planYear, locale),
		entryFoldSummary: s.noticeEntryFoldSummary,
		derivedNote: anyDerived ? (allDerived ? s.noticeDerivedSingleNote : s.noticeDerivedNote) : undefined,
		topChanges,
		allChanges,
		allChangesSummary,
		links: buildNoticeLinks({
			planYear,
			supplement: supp,
			originalDoc,
			supplementPage: singlePageOrNull(suppPages),
			originalPage: singlePageOrNull(origPages),
			derived: allDerived,
			locale,
		}),
	};
}

/** Build a SupplementNotice directly above a UnitColumnsChart when any column in nodeFigures was supplemented. */
export function buildUnitChartSupplementNotice(params: {
	figures: readonly ResultFigures[];
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
}): SupplementNoticeData | null {
	const { figures, planYear, originalDoc, supplements, locale } = params;
	const p = copy[locale].supplements.page;
	const changes: SupplementChangeItem[] = [];
	const suppPages: (number | null)[] = [];
	const origPages: (number | null)[] = [];
	let anyDerived = false;
	let allDerived = true;
	let topRep: ReplacedResultFigures | null = null;

	for (const fig of figures) {
		const rep = fig.replaced;
		if (!rep) continue;
		if (!topRep || rep.supplement > topRep.supplement) topRep = rep;
		const isDerived = Boolean(rep.derived);
		if (isDerived) anyDerived = true;
		else allDerived = false;
		if (!isDerived) suppPages.push(rep.supplement_page);
		origPages.push(rep.page);
		if (fig.income !== rep.income) {
			changes.push(
				makeChangeItem({
					label: `${p.measureIncome} ${fig.fiscal_year}`,
					inForce: fig.income,
					original: rep.income,
					isDerived,
					locale,
				}),
			);
		}
		if (fig.expenses !== rep.expenses) {
			changes.push(
				makeChangeItem({
					label: `${p.measureExpenses} ${fig.fiscal_year}`,
					inForce: fig.expenses,
					original: rep.expenses,
					isDerived,
					locale,
				}),
			);
		}
	}

	if (changes.length === 0 || !topRep) return null;
	const supp = findSupplementRef(supplements, topRep.supplement, topRep.supplement_document_sha256);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	return {
		planYear,
		supplementNumber: supp.number,
		lead: buildLeadSentence(supp, planYear, locale),
		entryLead: buildEntryLead(supp, planYear, locale),
		entryFoldSummary: s.noticeEntryFoldSummary,
		derivedNote: anyDerived ? (allDerived ? s.noticeDerivedSingleNote : s.noticeDerivedNote) : undefined,
		topChanges,
		allChanges,
		allChangesSummary,
		links: buildNoticeLinks({
			planYear,
			supplement: supp,
			originalDoc,
			supplementPage: singlePageOrNull(suppPages),
			originalPage: singlePageOrNull(origPages),
			derived: allDerived,
			locale,
		}),
	};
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
	signed?: boolean;
	derived?: boolean;
	isTaxOverviewRounded?: boolean;
	supplementPage?: number | null;
	originalPage?: number | null;
}

/** Build a SupplementNotice directly above a multi-year chart or table (Home year chart, TrendNode, Topic years). */
export function buildMultiYearSupplementNotice(
	entries: readonly MultiYearSupplementEntry[],
	locale: Locale,
): SupplementNoticeData | null {
	// A row printed on two pages of the plan (overview and account table) is one change.
	const seen = new Set<string>();
	const changed = entries.filter((e) => {
		if (e.inForce === e.original) return false;
		const key = [e.fiscalYear, e.planYear, e.supplementNumber, e.label ?? "", e.inForce, e.original].join(":");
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

	return {
		planYear: latest.planYear,
		supplementNumber: supp.number,
		lead: isMultiYear
			? fill(s.noticeMultiYearLead, { years: yearsList })
			: buildLeadSentence(supp, latest.planYear, locale),
		compactLead: isMultiYear
			? fill(s.noticeMultiYearCompactLead, { years: yearsList })
			: buildCompactLead(supp, latest.planYear, locale),
		compactText,
		derivedNote: anyDerived ? (allDerived ? s.noticeDerivedSingleNote : s.noticeDerivedNote) : undefined,
		topChanges,
		allChanges,
		allChangesSummary,
		links,
	};
}

/** Return true when any node in `index` carries a changed result figure in `col`. */
export function hasResultSupplementChanges(index: LensIndex | null, col: ColumnRef): boolean {
	if (!index) return false;
	for (const node of index.byId.values()) {
		const fig = getColumnFigure(node.figures, col);
		const rep = fig?.replaced;
		if (!fig || !rep) continue;
		if (fig.income !== rep.income || fig.expenses !== rep.expenses || fig.result !== rep.result) {
			return true;
		}
	}
	return false;
}

/** Build a SupplementNotice for a year's A–Z directory when the plan carries applied supplements. */
export function buildDirectorySupplementNotice(params: {
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
}): SupplementNoticeData | null {
	const { planYear, originalDoc, supplements, locale } = params;
	const supp = getLatestSupplement(supplements);
	if (!supp) return null;
	const s = copy[locale].supplements;
	return {
		planYear,
		supplementNumber: supp.number,
		lead: fill(s.noticeDirectoryLead, { ordinal: formatOrdinal(supp.number, locale), year: planYear }),
		topChanges: [],
		allChanges: [],
		links: buildNoticeLinks({
			planYear,
			supplement: supp,
			originalDoc,
			supplementPage: null,
			originalPage: null,
			derived: false,
			locale,
		}),
	};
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

/** Build a SupplementNotice for printed account lines (IncomeKind, DistrictStateLevies, Topic items). */
export function buildAccountLinesSupplementNotice(params: {
	details: ReadonlyMap<string, UnitDetail>;
	unitSlugs: readonly string[];
	rowFilter?: ReadonlySet<number>;
	/** Per-unit statutory `(block, slug_en)` filter safe across mixed 26-row and 27-row partial forms. */
	blockSlugFilter?: readonly { block: RowBlock; slugEn: string }[];
	/** Optional item matcher for `items` topics: when items are reported (not dropped), skips row headers and unmatched items. */
	itemFilter?: (line: { row: number; item: string | null; label: string }) => boolean;
	col: ColumnRef;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
	knownTaxOverviewByRow?: ReadonlyMap<number, ReadonlyMap<string, KnownTaxOverviewAccount>> | null;
}): SupplementNoticeData | null {
	const {
		details,
		unitSlugs,
		rowFilter,
		blockSlugFilter,
		itemFilter,
		col,
		planYear,
		originalDoc,
		supplements,
		locale,
		knownTaxOverviewByRow,
	} = params;
	const blockSlugSet = blockSlugFilter ? new Set(blockSlugFilter.map((f) => `${f.block}:${f.slugEn}`)) : null;
	const lineMatchesFilter = (line: { row: number; block?: RowBlock | null; slug_en?: string | null }): boolean => {
		if (blockSlugSet) {
			return Boolean(line.block && line.slug_en && blockSlugSet.has(`${line.block}:${line.slug_en}`));
		}
		if (rowFilter && !rowFilter.has(line.row)) return false;
		return true;
	};
	const dataLang = locale === "de" ? undefined : "de";
	const changes: SupplementChangeItem[] = [];
	const suppPages: (number | null)[] = [];
	const origPages: (number | null)[] = [];
	const repState: { topRep: ReplacedAmount | null; anyDerived: boolean; allDerived: boolean } = {
		topRep: null,
		anyDerived: false,
		allDerived: true,
	};
	const seenKey = new Set<string>();
	const droppedRows = new Map<string, string>();

	const recordRep = (rep: ReplacedAmount) => {
		if (!repState.topRep || rep.supplement > repState.topRep.supplement) repState.topRep = rep;
		const isDerived = Boolean(rep.derived);
		if (isDerived) repState.anyDerived = true;
		else repState.allDerived = false;
		if (!isDerived) suppPages.push(rep.supplement_page);
		origPages.push(rep.page);
	};

	const getAcceptedRowAccounts = (rowNo: number): ReadonlyMap<string, KnownTaxOverviewAccount> =>
		knownTaxOverviewByRow?.get(rowNo) ?? new Map();

	// First pass: detect rows where a supplement dropped every single account item
	// (all item lines null in `col`, at least one with `replaced`) across each unit's tables.
	// Rows covered by the supplement's preliminary-report tax overview stay itemized below
	// instead of being reported as dropped-only row totals; track them so full-row topics
	// still keep the supplement's exact printed row-total change alongside rounded items.
	const droppedUnitRows = new Set<string>();
	const taxOverviewFilledUnitRows = new Set<string>();
	const rowAllItemsMatchFilter = new Map<string, boolean>();
	for (const slug of unitSlugs) {
		const detail = details.get(slug);
		if (!detail) continue;
		const itemsByRow = new Map<
			number,
			{ hasReported: boolean; droppedReps: ReplacedAmount[]; allMatchFilter: boolean; hasAnyItem: boolean }
		>();
		for (const table of detail.tables) {
			if (table.statement !== "result") continue;
			const colIdx = table.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
			if (colIdx < 0) continue;
			for (const line of table.lines) {
				if (line.item === null || line.breakdown === false) continue;
				if (!lineMatchesFilter(line)) continue;
				let info = itemsByRow.get(line.row);
				if (!info) {
					info = { hasReported: false, droppedReps: [], allMatchFilter: true, hasAnyItem: false };
					itemsByRow.set(line.row, info);
				}
				info.hasAnyItem = true;
				if (itemFilter && !itemFilter(line)) {
					info.allMatchFilter = false;
				}
				const inForce = colIdx < line.amounts.length ? (line.amounts[colIdx] ?? null) : null;
				if (inForce !== null) {
					info.hasReported = true;
				} else {
					const rep = line.replaced && colIdx < line.replaced.length ? (line.replaced[colIdx] ?? null) : null;
					if (rep) info.droppedReps.push(rep);
				}
			}
		}
		for (const [rowNo, info] of itemsByRow.entries()) {
			const unitRowKey = `${slug}:${rowNo}`;
			rowAllItemsMatchFilter.set(unitRowKey, info.hasAnyItem && info.allMatchFilter);
			if (!info.hasReported && info.droppedReps.length > 0) {
				if (knownTaxOverviewByRow && col.role === "plan" && getAcceptedRowAccounts(rowNo).size > 0) {
					taxOverviewFilledUnitRows.add(unitRowKey);
					continue;
				}
				droppedUnitRows.add(unitRowKey);
				const headerLine = detail.tables
					.filter((table) => table.statement === "result")
					.flatMap((table) => table.lines)
					.find((line) => line.row === rowNo && line.item === null);
				droppedRows.set(unitRowKey, rowPlainName(headerLine, locale) ?? normalizePrintedLabel(headerLine?.label ?? ""));
				for (const rep of info.droppedReps) {
					recordRep(rep);
				}
			}
		}
	}

	for (const slug of unitSlugs) {
		const detail = details.get(slug);
		if (!detail) continue;
		for (const table of detail.tables) {
			if (table.statement !== "result") continue;
			const colIdx = table.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
			if (colIdx < 0) continue;
			for (const line of table.lines) {
				if (!lineMatchesFilter(line)) continue;
				const unitRowKey = `${slug}:${line.row}`;
				const rowDropped = droppedUnitRows.has(unitRowKey);
				const includeOverviewRowHeader =
					line.item === null &&
					taxOverviewFilledUnitRows.has(unitRowKey) &&
					(rowAllItemsMatchFilter.get(unitRowKey) ?? false);
				// When the supplement dropped all items of this row, report the row-level total change
				// and state once that single items are no longer printed, instead of repeating per item.
				if (line.item !== null && rowDropped) continue;
				// When scoped to specific topic items and items are reported, inspect ONLY matching item lines
				// (never unrelated items in the same row), except keep the exact printed row-level total change
				// when a dropped row is filled only by rounded preliminary-report items and the topic covers the whole row.
				if (!rowDropped && itemFilter && !includeOverviewRowHeader) {
					if (line.item === null || line.breakdown === false || !itemFilter(line)) continue;
				}
				const rep = line.replaced && colIdx < line.replaced.length ? (line.replaced[colIdx] ?? null) : null;
				if (!rep) continue;
				let inForce = colIdx < line.amounts.length ? (line.amounts[colIdx] ?? null) : null;
				let isTaxOverviewRounded = false;
				let taxOverviewPrecisionEur = 1;
				if (inForce === null && line.item !== null && knownTaxOverviewByRow && col.role === "plan") {
					const match = getAcceptedRowAccounts(line.row).get(line.item.trim());
					if (match) {
						inForce = match.amountEur;
						isTaxOverviewRounded = true;
						taxOverviewPrecisionEur = match.precisionEur;
					}
				}
				if (inForce === rep.amount_eur) continue;
				if (inForce === null && rep.amount_eur === 0) continue;
				if (
					isTaxOverviewRounded &&
					inForce !== null &&
					rep.amount_eur !== null &&
					isWithinTaxOverviewPrecision(inForce, rep.amount_eur, taxOverviewPrecisionEur)
				) {
					continue;
				}
				// A unit prints a row in its overview and again in its account table: one change, told once.
				const key = [slug, line.row, line.item ?? "", line.label, rep.amount_eur, inForce ?? ""].join(":");
				if (seenKey.has(key)) continue;
				seenKey.add(key);
				// L3: keep the unit partial-plan page (`rep.supplement_page`) on the notice's
				// supplement link instead of mixing it with the preliminary-report page.
				recordRep(rep);
				const formattedLine =
					line.item !== null || line.label.trim().length > 0
						? formatApiAccountLabel(line, locale)
						: { label: normalizePrintedLabel(line.label), labelLang: dataLang };
				changes.push(
					makeChangeItem({
						label: formattedLine.label,
						labelLang: formattedLine.labelLang,
						inForce,
						original: rep.amount_eur,
						isDerived: Boolean(rep.derived),
						isTaxOverviewRounded,
						locale,
					}),
				);
			}
		}
	}

	if ((changes.length === 0 && droppedRows.size === 0) || !repState.topRep) return null;
	const supp = findSupplementRef(supplements, repState.topRep.supplement, repState.topRep.supplement_document_sha256);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	const droppedItemsNote = droppedRowsSentence([...droppedRows.values()], taxOverviewFilledUnitRows.size > 0, locale);
	return {
		planYear,
		supplementNumber: supp.number,
		lead: buildLeadSentence(supp, planYear, locale),
		entryLead: buildEntryLead(supp, planYear, locale),
		entryFoldSummary: s.noticeEntryFoldSummary,
		derivedNote: repState.anyDerived
			? repState.allDerived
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
			supplementPage: boundedPagesOrNull(suppPages),
			originalPage: boundedPagesOrNull(origPages),
			derived: repState.allDerived,
			locale,
		}),
	};
}

/**
 * Build a calm SupplementNotice for an items-based topic whose single accounts
 * were dropped by a supplement while making up only part of a row (so no current
 * headline figure can be stated for the year).
 */
export function buildPartialDroppedTopicNotice(params: {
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
	return {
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
	};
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
		return makeChangeItem({
			label,
			labelLang,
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
	return {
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
			supplementPage: boundedPagesOrNull(partsSupplement.supplement_pages),
			originalPage: boundedPagesOrNull(partsSupplement.original_pages),
			derived: partsSupplement.all_derived,
			locale,
		}),
	};
}

/** Build a SupplementNotice for InvestmentUnitsList when any listed unit's investing_out changed. */
export function buildInvestmentUnitsSupplementNotice(params: {
	index: LensIndex;
	col: ColumnRef;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
}): SupplementNoticeData | null {
	const { index, col, planYear, originalDoc, supplements, locale } = params;
	const dataLang = locale === "de" ? undefined : "de";
	const changes: SupplementChangeItem[] = [];
	const suppPages: (number | null)[] = [];
	const origPages: (number | null)[] = [];
	let anyDerived = false;
	let allDerived = true;
	let topRep: ReplacedFinancialFigures | null = null;

	for (const node of index.unitNodeBySlug.values()) {
		const fin = getColumnFinancial(node.financial, col);
		const rep = fin?.replaced;
		if (!fin || !rep) continue;
		if (fin.investing_out === rep.investing_out) continue;
		if (!topRep || rep.supplement > topRep.supplement) topRep = rep;
		const isDerived = Boolean(rep.derived);
		if (isDerived) anyDerived = true;
		else allDerived = false;
		if (!isDerived) suppPages.push(rep.supplement_page);
		origPages.push(rep.page);
		changes.push(
			makeChangeItem({
				label: normalizePrintedLabel(node.label),
				labelLang: dataLang,
				inForce: fin.investing_out,
				original: rep.investing_out,
				isDerived,
				locale,
			}),
		);
	}

	if (changes.length === 0 || !topRep) return null;
	const supp = findSupplementRef(supplements, topRep.supplement, topRep.supplement_document_sha256);
	if (!supp) return null;

	const s = copy[locale].supplements;
	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	return {
		planYear,
		supplementNumber: supp.number,
		lead: buildLeadSentence(supp, planYear, locale),
		entryLead: buildEntryLead(supp, planYear, locale),
		entryFoldSummary: s.noticeEntryFoldSummary,
		derivedNote: anyDerived ? (allDerived ? s.noticeDerivedSingleNote : s.noticeDerivedNote) : undefined,
		topChanges,
		allChanges,
		allChangesSummary,
		links: buildNoticeLinks({
			planYear,
			supplement: supp,
			originalDoc,
			supplementPage: singlePageOrNull(suppPages),
			originalPage: singlePageOrNull(origPages),
			derived: allDerived,
			locale,
		}),
	};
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

function buildComparisonRow(params: {
	key: string;
	label: string;
	original: number | null;
	inForce: number | null;
	signed?: boolean;
	isDerived?: boolean;
	locale: Locale;
}): SupplementComparisonRow {
	const { key, label, original, inForce, signed = false, isDerived = false, locale } = params;
	const missing = copy[locale].lensView.notReported;
	const diff = original !== null && inForce !== null ? inForce - original : null;
	const diffPct =
		diff !== null && original !== null && original !== 0 && !signed
			? formatSignedShareRounded(diff / Math.abs(original), locale)
			: null;
	const fmt = (v: number | null) =>
		v === null ? missing : signed ? formatSignedChangeExact(v, locale) : formatEuroExact(v, locale);
	return {
		key,
		label,
		original,
		inForce,
		diff,
		originalExact: fmt(original),
		inForceExact: fmt(inForce),
		diffExact: diff === null ? "–" : formatSignedChangeExact(diff, locale),
		diffPct,
		changed: original !== inForce,
		isDerived,
		sourceNote: isDerived ? copy[locale].supplements.derivedLabel : null,
	};
}

/** Build the complete view model for /{year}/nachtrag/ (/en/{year}/supplement/). */
export function prepareSupplementPageModel(params: {
	plan: Plan;
	originalPlan: Plan | null;
	taskTree: LensTree | null;
	originalTaskTree: LensTree | null;
	deptTree: LensTree | null;
	originalDeptTree: LensTree | null;
	locale: Locale;
}): SupplementPageModel {
	const { plan, originalPlan, taskTree, originalTaskTree, deptTree, originalDeptTree, locale } = params;
	const t = copy[locale];
	const s = t.supplements;
	const p = s.page;
	const dataLang = locale === "de" ? undefined : "de";
	const planYear = plan.plan_year;
	const col: ColumnRef = { fiscalYear: planYear, role: "plan" };
	const rawSupplements = [...(plan.supplements ?? [])].sort((a, b) => a.number - b.number);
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
	const latestSuppRef = rawSupplements[rawSupplements.length - 1];
	const latestSupplement = supplements[supplements.length - 1];

	// Overall result plan before and after.
	const inForceTotal = getColumnFigure(plan.totals, col);
	const origTotal = originalPlan ? getColumnFigure(originalPlan.totals, col) : undefined;
	const repTotal = inForceTotal?.replaced ?? null;
	const resDerived = Boolean(repTotal?.derived);

	const origIncome = origTotal ? origTotal.income : (repTotal?.income ?? null);
	const origExpenses = origTotal ? origTotal.expenses : (repTotal?.expenses ?? null);
	const origResult = origTotal ? origTotal.result : (repTotal?.result ?? null);

	const resultRows: SupplementComparisonRow[] = [
		buildComparisonRow({
			key: "income",
			label: p.measureIncome,
			original: origIncome,
			inForce: inForceTotal?.income ?? null,
			isDerived: resDerived,
			locale,
		}),
		buildComparisonRow({
			key: "expenses",
			label: p.measureExpenses,
			original: origExpenses,
			inForce: inForceTotal?.expenses ?? null,
			isDerived: resDerived,
			locale,
		}),
		buildComparisonRow({
			key: "result",
			label: p.measureResult,
			original: origResult,
			inForce: inForceTotal?.result ?? null,
			signed: true,
			isDerived: resDerived,
			locale,
		}),
	];

	// Overall financial plan before and after (from root node of taskTree / deptTree).
	const taskIndex = taskTree ? indexLensTree(taskTree) : null;
	const origTaskIndex = originalTaskTree ? indexLensTree(originalTaskTree) : null;
	const deptIndex = deptTree ? indexLensTree(deptTree) : null;
	const origDeptIndex = originalDeptTree ? indexLensTree(originalDeptTree) : null;

	const rootNode = taskIndex?.root ?? deptIndex?.root ?? null;
	const origRootNode = origTaskIndex?.root ?? origDeptIndex?.root ?? null;
	const inForceFin = getColumnFinancial(rootNode?.financial, col);
	const origFin = getColumnFinancial(origRootNode?.financial, col);
	const repFin = inForceFin?.replaced ?? null;
	const finDerived = Boolean(repFin?.derived);

	const financialSpecs: {
		key: keyof ReplacedFinancialFigures & keyof FinancialFigures;
		label: string;
		signed?: boolean;
	}[] = [
		{ key: "operating_in", label: p.measureOperatingIn },
		{ key: "operating_out", label: p.measureOperatingOut },
		{ key: "operating", label: p.measureOperating, signed: true },
		{ key: "investing_in", label: p.measureInvestingIn },
		{ key: "investing_out", label: p.measureInvestingOut },
		{ key: "investing", label: p.measureInvesting, signed: true },
		{ key: "balance", label: p.measureBalance, signed: true },
		{ key: "borrowing", label: p.measureBorrowing },
		{ key: "repayment", label: p.measureRepayment },
	];

	const financialRows: SupplementComparisonRow[] = [];
	if (inForceFin || origFin) {
		for (const spec of financialSpecs) {
			const cur = (inForceFin?.[spec.key] ?? null) as number | null;
			const orig = (origFin ? (origFin[spec.key] ?? null) : (repFin?.[spec.key] ?? null)) as number | null;
			if (cur === null && orig === null) continue;
			financialRows.push(
				buildComparisonRow({
					key: spec.key,
					label: spec.label,
					original: orig,
					inForce: cur,
					signed: spec.signed,
					isDerived: finDerived,
					locale,
				}),
			);
		}
	}

	// Commitment authorisations (Verpflichtungsermächtigungen, fiscal_year: null, role: "commitment"),
	// kept strictly separate from cash payments of planYear.
	const findCommitment = (list: readonly FinancialFigures[] | undefined | null): FinancialFigures | null =>
		list?.find((f) => f.fiscal_year === null && f.role === "commitment") ?? null;
	const inForceComm = findCommitment(rootNode?.financial);
	const origComm = findCommitment(origRootNode?.financial);
	const repComm = inForceComm?.replaced ?? null;
	const commCurVal = inForceComm?.investing_out ?? null;
	const commOrigVal = origComm ? (origComm.investing_out ?? null) : (repComm?.investing_out ?? null);
	const commDerived = Boolean(repComm?.derived);
	const commitmentRow: SupplementComparisonRow | null =
		commCurVal !== null && commOrigVal !== commCurVal
			? buildComparisonRow({
					key: "commitment",
					label: p.measureCommitment,
					original: commOrigVal,
					inForce: commCurVal,
					signed: false,
					isDerived: commDerived,
					locale,
				})
			: null;

	const resultChanged = resultRows.some((r) => r.changed);
	const financialChanged = financialRows.some((r) => r.changed);
	const investmentsChanged = financialRows.some(
		(r) => r.changed && (r.key === "investing_in" || r.key === "investing_out" || r.key === "investing"),
	);
	const loansChanged = financialRows.some((r) => r.changed && (r.key === "borrowing" || r.key === "repayment"));
	const commitmentsChanged = Boolean(commitmentRow?.changed);

	const joinHumanList = (parts: readonly string[]): string => {
		if (parts.length <= 1) return parts[0] ?? "";
		if (parts.length === 2) return `${parts[0]}${p.changedWhatJoinAnd}${parts[1]}`;
		return `${parts.slice(0, -1).join(", ")}${p.changedWhatJoinAnd}${parts[parts.length - 1]}`;
	};

	let plainSummary: string | null = null;
	let unchangedResultNote: string | null = null;
	if (!resultChanged) {
		const changedParts: string[] = [];
		if (investmentsChanged) changedParts.push(p.changedWhatInvestments);
		if (loansChanged) changedParts.push(p.changedWhatLoans);
		if (commitmentsChanged) changedParts.push(p.changedWhatCommitments);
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

	// Collect every unit across task and department lenses (deduplicated by slug) and find all changed units.
	const unitsBySlug = new Map<string, { node: Node; origNode: Node | null; colorSlot: ChartSlot }>();
	const registerIndex = (idx: LensIndex | null, origIdx: LensIndex | null, isTask: boolean) => {
		if (!idx) return;
		for (const [slug, node] of idx.unitNodeBySlug.entries()) {
			if (unitsBySlug.has(slug)) continue;
			const origNode = origIdx?.unitNodeBySlug.get(slug) ?? null;
			const colorSlot: ChartSlot = isTask ? nodeColour(idx, node.id).slot : "neutral";
			unitsBySlug.set(slug, { node, origNode, colorSlot });
		}
	};
	registerIndex(taskIndex, origTaskIndex, true);
	registerIndex(deptIndex, origDeptIndex, false);

	const origDocLabel = `${t.documentKinds[plan.document.kind] ?? plan.document.kind} ${plan.document.plan_year}`;
	const resultSuppRef =
		findSupplementRef(rawSupplements, repTotal?.supplement, repTotal?.supplement_document_sha256) ?? latestSuppRef;
	const resultSuppDocLabel = formatSupplementDocLabel(resultSuppRef.number, planYear, locale);
	const resultSourceLinks: SupplementNoticeLink[] = [
		buildDocLink(
			resultSuppDocLabel,
			resultSuppRef.official_url,
			resDerived ? null : (repTotal?.supplement_page ?? null),
			locale,
			"supplement-doc",
		),
		buildDocLink(origDocLabel, plan.document.official_url, repTotal?.page ?? null, locale, "original-doc"),
	];

	const finSuppRef =
		findSupplementRef(rawSupplements, repFin?.supplement, repFin?.supplement_document_sha256) ?? latestSuppRef;
	const finSuppDocLabel = formatSupplementDocLabel(finSuppRef.number, planYear, locale);
	const financialSourceLinks: SupplementNoticeLink[] =
		financialRows.length > 0
			? [
					buildDocLink(
						finSuppDocLabel,
						finSuppRef.official_url,
						finDerived ? null : (repFin?.supplement_page ?? null),
						locale,
						"supplement-doc",
					),
					buildDocLink(origDocLabel, plan.document.official_url, repFin?.page ?? null, locale, "original-doc"),
				]
			: [];

	const commSuppRef =
		findSupplementRef(rawSupplements, repComm?.supplement, repComm?.supplement_document_sha256) ?? latestSuppRef;
	const commSuppDocLabel = formatSupplementDocLabel(commSuppRef.number, planYear, locale);
	const commitmentSourceLinks: SupplementNoticeLink[] = commitmentRow
		? [
				buildDocLink(
					commSuppDocLabel,
					commSuppRef.official_url,
					commDerived ? null : (repComm?.supplement_page ?? null),
					locale,
					"supplement-doc",
				),
				buildDocLink(origDocLabel, plan.document.official_url, repComm?.page ?? null, locale, "original-doc"),
			]
		: [];

	const changedUnits: SupplementChangedUnitRow[] = [];

	for (const [slug, { node, origNode, colorSlot }] of unitsBySlug.entries()) {
		const resFig = getColumnFigure(node.figures, col);
		const origResFig = origNode ? getColumnFigure(origNode.figures, col) : undefined;
		const resRep = resFig?.replaced ?? null;

		const finFig = getColumnFinancial(node.financial, col);
		const origFinFig = origNode ? getColumnFinancial(origNode.financial, col) : null;
		const finRep = finFig?.replaced ?? null;

		const commFig = findCommitment(node.financial);
		const origCommFig = findCommitment(origNode?.financial);
		const commRep = commFig?.replaced ?? null;

		const changes: SupplementUnitMetricChange[] = [];
		const addMetric = (
			measure: string,
			origVal: number | null,
			curVal: number | null,
			signed: boolean,
			isDerived: boolean,
		) => {
			if (origVal === curVal) return;
			const diff = origVal !== null && curVal !== null ? curVal - origVal : null;
			const missing = t.lensView.notReported;
			const fmt = (v: number | null) =>
				v === null ? missing : signed ? formatSignedChangeExact(v, locale) : formatEuroExact(v, locale);
			changes.push({
				measure,
				original: origVal,
				inForce: curVal,
				diff,
				originalExact: fmt(origVal),
				inForceExact: fmt(curVal),
				diffExact: diff === null ? "–" : formatSignedChangeExact(diff, locale),
				isDerived,
			});
		};

		if (resFig && (origResFig || resRep)) {
			const oInc = origResFig ? origResFig.income : (resRep?.income ?? null);
			const oExp = origResFig ? origResFig.expenses : (resRep?.expenses ?? null);
			const oRes = origResFig ? origResFig.result : (resRep?.result ?? null);
			const d = Boolean(resRep?.derived);
			addMetric(p.measureExpenses, oExp, resFig.expenses, false, d);
			addMetric(p.measureIncome, oInc, resFig.income, false, d);
			addMetric(p.measureResult, oRes, resFig.result, true, d);
		}

		if (finFig && (origFinFig || finRep)) {
			const d = Boolean(finRep?.derived);
			const finMetrics: {
				key: keyof ReplacedFinancialFigures & keyof FinancialFigures;
				label: string;
				signed?: boolean;
			}[] = [
				{ key: "investing_out", label: p.measureInvestingOut },
				{ key: "investing_in", label: p.measureInvestingIn },
				{ key: "borrowing", label: p.measureBorrowing },
				{ key: "repayment", label: p.measureRepayment },
			];
			for (const m of finMetrics) {
				const cur = (finFig[m.key] ?? null) as number | null;
				const orig = (origFinFig ? (origFinFig[m.key] ?? null) : (finRep?.[m.key] ?? null)) as number | null;
				addMetric(m.label, orig, cur, Boolean(m.signed), d);
			}
		}

		if (commFig && (origCommFig || commRep)) {
			const curComm = commFig.investing_out ?? null;
			const origComm = origCommFig ? (origCommFig.investing_out ?? null) : (commRep?.investing_out ?? null);
			addMetric(p.measureCommitment, origComm, curComm, false, Boolean(commRep?.derived));
		}

		if (changes.length === 0) continue;

		const maxAbsDelta = Math.max(...changes.map((c) => (c.diff !== null ? Math.abs(c.diff) : 0)));
		const isDerived = changes.every((c) => c.isDerived);
		const suppPage = isDerived
			? null
			: singlePageOrNull([resRep?.supplement_page, finRep?.supplement_page, commRep?.supplement_page]);
		const origPage = singlePageOrNull([resRep?.page, finRep?.page, commRep?.page]);
		const suppRefForUnit =
			findSupplementRef(
				rawSupplements,
				resRep?.supplement ?? finRep?.supplement ?? commRep?.supplement,
				resRep?.supplement_document_sha256 ?? finRep?.supplement_document_sha256 ?? commRep?.supplement_document_sha256,
			) ?? latestSuppRef;
		const suppDocLabelForUnit = formatSupplementDocLabel(suppRefForUnit.number, planYear, locale);

		changedUnits.push({
			slug,
			name: normalizePrintedLabel(node.unit?.name ?? node.label),
			nameLang: dataLang,
			href: `${unitRoute(locale, planYear, slug, "default")}#${PICTURE_ANCHOR}`,
			colorSlot,
			changes,
			maxAbsDelta,
			isDerived,
			supplementPage: suppPage,
			originalPage: origPage,
			supplementPageLink: isDerived
				? null
				: buildDocLink(suppDocLabelForUnit, suppRefForUnit.official_url, suppPage, locale, "supplement-doc"),
			originalPageLink:
				origPage !== null
					? buildDocLink(origDocLabel, plan.document.official_url, origPage, locale, "original-doc")
					: null,
		});
	}

	changedUnits.sort((a, b) => b.maxAbsDelta - a.maxAbsDelta || a.name.localeCompare(b.name, "de-DE"));

	// Build CSV downloads for overall totals and changed units.
	const csvTotalRows = [
		...(resultChanged || (!financialChanged && !commitmentRow) ? resultRows : []),
		...(financialChanged || !commitmentRow ? financialRows : []),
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

	const origHost = urlHost(plan.document.official_url);
	return {
		planYear,
		supplements,
		latestSupplement,
		originalDocTitle: plan.document.title,
		originalDocTitleLang: dataLang,
		originalDocPages: plan.document.pages,
		originalDocUrl: plan.document.official_url,
		originalDocHost: origHost,
		originalDocLinkLabel: fill(s.noticeDocLink, { docLabel: origDocLabel, host: origHost }),
		originalDocDataHref: dataDocumentRoute(locale, plan.document.sha256),
		resultChanged,
		financialChanged,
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

/** Check whether a ResultFigures or FinancialFigures record carries a `replaced` entry. */
export function hasReplacedFigures(fig: { replaced?: unknown } | null | undefined): boolean {
	return fig?.replaced != null;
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
	officialUrl: string;
	linkLabel: string;
	pageHref: string;
	pageLinkLabel: string;
}

/** Build SourceNotice supplement entries for a plan's applied supplementary budgets. */
export function buildSourceSupplementItems(
	supplements: readonly SupplementRef[] | undefined | null,
	planYear: number,
	locale: Locale,
): SourceSupplementItem[] {
	if (!supplements || supplements.length === 0) return [];
	const s = copy[locale].supplements;
	return [...supplements]
		.sort((a, b) => a.number - b.number)
		.map((ref) => {
			const ordinal = formatOrdinal(ref.number, locale);
			const docLabel = formatSupplementDocLabel(ref.number, planYear, locale);
			const host = urlHost(ref.official_url);
			return {
				label: fill(s.sourceIncludedNote, { ordinal, year: planYear }),
				officialUrl: ref.official_url,
				linkLabel: fill(s.noticeDocLink, { docLabel, host }),
				pageHref: supplementRoute(locale, planYear),
				pageLinkLabel: fill(s.noticeSupplementPageLink, { ordinal, year: planYear }),
			};
		});
}

/** Convenience formatter for short euro amount with exact tooltip text on supplement headlines. */
export function formatSupplementOriginalPair(
	original: number | null,
	locale: Locale,
	signed = false,
): { label: string; exact: string } | null {
	if (original === null) return null;
	const exactAmt = signed ? formatSignedChangeExact(original, locale) : formatEuroExact(original, locale);
	const shortAmt = signed ? formatEuroShort(original, locale) : formatEuroShort(original, locale);
	return {
		label: fill(copy[locale].supplements.originally, { amount: exactAmt }),
		exact: fill(copy[locale].supplements.originally, { amount: exactAmt || shortAmt }),
	};
}
