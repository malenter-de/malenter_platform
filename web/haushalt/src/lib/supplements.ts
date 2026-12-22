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
import type {
	Document,
	FinancialFigures,
	KindFigures,
	LensTree,
	Node,
	Plan,
	ReplacedAmount,
	ReplacedFinancialFigures,
	ReplacedResultFigures,
	ResultFigures,
	SupplementRef,
	Table,
	UnitDetail,
} from "./api/index.ts";
import {
	type ColumnRef,
	escapeCsvCell,
	getColumnFigure,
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

function buildDocLink(
	docLabel: string,
	officialUrl: string,
	page: number | null,
	locale: Locale,
	kind: "supplement-doc" | "original-doc",
): SupplementNoticeLink {
	const s = copy[locale].supplements;
	const host = urlHost(officialUrl);
	const compactBase = kind === "supplement-doc" ? s.noticeSupplementDocLinkCompact : s.noticeOriginalDocLinkCompact;
	if (page !== null && page > 0) {
		return {
			href: pdfHref(officialUrl, page),
			label: fill(s.noticePageLink, { docLabel, page, host }),
			compactLabel: fill(s.noticeCompactDocPageLink, { label: compactBase, page, host }),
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
	supplementPage: number | null;
	originalPage: number | null;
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

function makeChangeItem(params: {
	label: string;
	labelLang?: string;
	inForce: number | null;
	original: number | null;
	signed?: boolean;
	isDerived?: boolean;
	locale: Locale;
}): SupplementChangeItem {
	const { label, labelLang, inForce, original, signed = false, isDerived = false, locale } = params;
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
	const inForceShort =
		inForce !== null ? (signed ? formatSignedChangeExact(inForce, locale) : formatEuroShort(inForce, locale)) : missing;
	const origShort =
		original !== null
			? signed
				? formatSignedChangeExact(original, locale)
				: formatEuroShort(original, locale)
			: missing;
	const compactLine = fill(s.noticeCompactItemShort, { label, inForce: inForceShort, original: origShort });
	return {
		label,
		labelLang,
		inForceText,
		originalText: origText,
		diffText,
		isDropped: false,
		isDerived,
		absDelta: delta !== null ? Math.abs(delta) : Math.abs(inForce ?? original ?? 0),
		formattedLine: isDerived ? `${base} (${s.noticeItemDerivedSuffix})` : base,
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

/** Build a SupplementNotice directly above a LevelExplorer showing child nodes whose expenses changed. */
export function buildChildrenSupplementNotice(params: {
	children: readonly Node[];
	col: ColumnRef;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
	index?: LensIndex | null;
}): SupplementNoticeData | null {
	const { children, col, planYear, originalDoc, supplements, locale, index } = params;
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
		if (fig.expenses === rep.expenses && fig.income === rep.income && fig.result === rep.result) continue;
		if (!topRep || rep.supplement > topRep.supplement) topRep = rep;
		const isDerived = Boolean(rep.derived);
		if (isDerived) anyDerived = true;
		else allDerived = false;
		if (!isDerived) suppPages.push(rep.supplement_page);
		origPages.push(rep.page);
		const disp = displayNodeLabel(child, locale, index);
		if (fig.expenses !== rep.expenses) {
			changes.push(
				makeChangeItem({
					label: disp.label,
					labelLang: disp.labelLang,
					inForce: fig.expenses,
					original: rep.expenses,
					isDerived,
					locale,
				}),
			);
		} else if (fig.income !== rep.income) {
			changes.push(
				makeChangeItem({
					label: `${disp.label} (${copy[locale].supplements.page.measureIncome})`,
					labelLang: disp.labelLang,
					inForce: fig.income,
					original: rep.income,
					isDerived,
					locale,
				}),
			);
		} else {
			changes.push(
				makeChangeItem({
					label: `${disp.label} (${copy[locale].supplements.page.measureResult})`,
					labelLang: disp.labelLang,
					inForce: fig.result,
					original: rep.result,
					signed: true,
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
	feedsFilter?: ReadonlySet<number>;
}): SupplementNoticeData | null {
	const { kinds, colIdx, planYear, originalDoc, supplements, locale, feedsFilter } = params;
	if (!kinds || kinds.length === 0 || colIdx < 0) return null;
	const dataLang = locale === "de" ? undefined : "de";
	const changes: SupplementChangeItem[] = [];
	const suppPages: (number | null)[] = [];
	const origPages: (number | null)[] = [];
	let anyDerived = false;
	let allDerived = true;
	let topRep: ReplacedAmount | null = null;

	for (const kind of kinds) {
		if (feedsFilter && !feedsFilter.has(kind.feeds)) continue;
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
}): SupplementNoticeData | null {
	const { table, planYear, originalDoc, supplements, locale } = params;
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
			const inForce = colIdx < line.amounts.length ? (line.amounts[colIdx] ?? null) : null;
			if (inForce === rep.amount_eur) continue;
			if (!topRep || rep.supplement > topRep.supplement) topRep = rep;
			const isDerived = Boolean(rep.derived);
			if (isDerived) anyDerived = true;
			else allDerived = false;
			if (!isDerived) suppPages.push(rep.supplement_page);
			origPages.push(rep.page);
			const col = table.columns[colIdx];
			const colTag =
				col?.role === "commitment"
					? ` (${copy[locale].rolesShort.commitment})`
					: col?.fiscal_year != null && col.fiscal_year !== planYear
						? ` (${col.fiscal_year})`
						: "";
			const baseLabel = normalizePrintedLabel(line.label);
			const label = `${baseLabel}${colTag}`;
			changes.push(
				makeChangeItem({
					label,
					labelLang: dataLang,
					inForce,
					original: rep.amount_eur,
					signed: line.total && line.row >= 22,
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
	supplementPage?: number | null;
	originalPage?: number | null;
}

/** Build a SupplementNotice directly above a multi-year chart or table (Home year chart, TrendNode, Topic years). */
export function buildMultiYearSupplementNotice(
	entries: readonly MultiYearSupplementEntry[],
	locale: Locale,
): SupplementNoticeData | null {
	const changed = entries.filter((e) => e.inForce !== e.original);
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
	const suppPage = singlePageOrNull(changed.map((e) => (e.derived ? null : e.supplementPage)));
	const origPage = singlePageOrNull(changed.map((e) => e.originalPage));
	const { topChanges, allChanges, allChangesSummary } = partitionChanges(changes, locale);
	let compactText: string;
	if (changed.length === 1 && !changed[0].label && changed[0].inForce !== null && changed[0].original !== null) {
		const inForceShort = changed[0].signed
			? formatSignedChangeExact(changed[0].inForce, locale)
			: formatEuroShort(changed[0].inForce, locale);
		const origShort = changed[0].signed
			? formatSignedChangeExact(changed[0].original, locale)
			: formatEuroShort(changed[0].original, locale);
		const body = fill(s.noticeCompactItemShort, {
			label: String(changed[0].fiscalYear),
			inForce: inForceShort,
			original: origShort,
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

/** Build a SupplementNotice for printed account lines (IncomeKind, DistrictStateLevies, Topic items). */
export function buildAccountLinesSupplementNotice(params: {
	details: ReadonlyMap<string, UnitDetail>;
	unitSlugs: readonly string[];
	rowFilter?: ReadonlySet<number>;
	col: ColumnRef;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
}): SupplementNoticeData | null {
	const { details, unitSlugs, rowFilter, col, planYear, originalDoc, supplements, locale } = params;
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
	const droppedRows = new Set<string>();

	const recordRep = (rep: ReplacedAmount) => {
		if (!repState.topRep || rep.supplement > repState.topRep.supplement) repState.topRep = rep;
		const isDerived = Boolean(rep.derived);
		if (isDerived) repState.anyDerived = true;
		else repState.allDerived = false;
		if (!isDerived) suppPages.push(rep.supplement_page);
		origPages.push(rep.page);
	};

	// First pass: detect rows where a supplement dropped every single account item
	// (all item lines null in `col`, at least one with `replaced`) across each unit's tables.
	const droppedUnitRows = new Set<string>();
	for (const slug of unitSlugs) {
		const detail = details.get(slug);
		if (!detail) continue;
		const itemsByRow = new Map<number, { hasReported: boolean; droppedReps: ReplacedAmount[] }>();
		for (const table of detail.tables) {
			if (table.statement !== "result") continue;
			const colIdx = table.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
			if (colIdx < 0) continue;
			for (const line of table.lines) {
				if (line.item === null || line.breakdown === false) continue;
				if (rowFilter && !rowFilter.has(line.row)) continue;
				let info = itemsByRow.get(line.row);
				if (!info) {
					info = { hasReported: false, droppedReps: [] };
					itemsByRow.set(line.row, info);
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
			if (!info.hasReported && info.droppedReps.length > 0) {
				const unitRowKey = `${slug}:${rowNo}`;
				droppedUnitRows.add(unitRowKey);
				droppedRows.add(unitRowKey);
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
				if (rowFilter && !rowFilter.has(line.row)) continue;
				// When the supplement dropped all items of this row, report the row-level total change
				// and state once that single items are no longer printed, instead of repeating per item.
				if (line.item !== null && droppedUnitRows.has(`${slug}:${line.row}`)) continue;
				const rep = line.replaced && colIdx < line.replaced.length ? (line.replaced[colIdx] ?? null) : null;
				if (!rep) continue;
				const inForce = colIdx < line.amounts.length ? (line.amounts[colIdx] ?? null) : null;
				if (inForce === rep.amount_eur) continue;
				const key = `${slug}:${table.part}:${line.row}:${line.item ?? ""}`;
				if (seenKey.has(key)) continue;
				seenKey.add(key);
				recordRep(rep);
				changes.push(
					makeChangeItem({
						label: normalizePrintedLabel(line.label),
						labelLang: dataLang,
						inForce,
						original: rep.amount_eur,
						isDerived: Boolean(rep.derived),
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
	const droppedItemsNote =
		droppedRows.size > 0
			? droppedRows.size === 1
				? s.noticeDroppedItemsOnceSingle
				: s.noticeDroppedItemsOnce
			: undefined;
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
			supplementPage: singlePageOrNull(suppPages),
			originalPage: singlePageOrNull(origPages),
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
