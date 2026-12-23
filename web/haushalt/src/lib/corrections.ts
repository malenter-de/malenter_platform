// Pure scoping and presentation helpers for Document.corrections (amend & refile).
// Mirrors held-back.ts: a correction marks only the unit, table, year/column and
// ancestors whose displayed figures it actually touches, and older frozen answers
// lacking `Document.corrections` yield empty lists and render unchanged.
// Touches no filesystem or network.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { dataDocumentRoute, type GlossaryTermId, unitRoute, urlHost, type YearViewMode } from "../i18n/routes.ts";
import { ACCOUNTS_FEEDS_EXPENSES, ACCOUNTS_FEEDS_INCOME } from "./accounts-kinds.ts";
import type { Correction, Document, HeldBackTable, KindFigures, LensId, Node, Role, Statement } from "./api/index.ts";
import { type ColumnRef, getChildTargetHref, getColumnFigure, getTrail, type LensIndex } from "./budget.ts";
import { FEEDS_ORDINARY_EXPENSES, FEEDS_ORDINARY_INCOME } from "./explain.ts";
import { formatEuroExact } from "./format.ts";
import { getColumnFinancial } from "./investments.ts";
import { fill } from "./text.ts";

function formatDocKindYear(kind: string, planYear: number, locale: Locale): string {
	const label = copy[locale].documentKinds[kind] ?? kind;
	return `${label} ${planYear}`;
}

/** Lowercase the leading letter of English document kind labels when used mid-sentence (L4). */
function formatDocKindYearInline(kind: string, planYear: number, locale: Locale): string {
	const full = formatDocKindYear(kind, planYear, locale);
	if (locale === "en" && full.length > 0) {
		return full[0].toLowerCase() + full.slice(1);
	}
	return full;
}

function resolveUnitDisplayLabel(node: Node, locale: Locale): { label: string; labelLang?: string } {
	if (node.kind === "unassigned" && locale !== "de") {
		return { label: copy[locale].nodeKinds.unassigned, labelLang: undefined };
	}
	return { label: node.label, labelLang: locale === "de" ? undefined : "de" };
}

export interface CorrectionNoticeLine {
	kind?: Correction["kind"];
	contextUnitName?: string;
	contextUnitLang?: string;
	contextStatement?: string;
	beforePage: string;
	pageLabel: string;
	pageHref: string;
	pageAriaLabel: string;
	afterPageBeforeQuote: string;
	quotedText?: string;
	quotedLang?: string;
	afterQuote: string;
	note: string;
	noteLang?: string;
}

export interface SummaryUnitLink {
	label: string;
	labelLang?: string;
	href: string;
	ariaLabel?: string;
}

export interface CorrectionDataLink {
	href: string;
	label: string;
	ariaLabel: string;
}

export interface CompactCorrectionChange {
	label?: string;
	labelLang?: string;
	text: string;
}

export interface CompactCorrectionNotice {
	year?: number;
	prefix: string;
	changes: readonly CompactCorrectionChange[];
	moreText?: string;
	unitLinks?: readonly SummaryUnitLink[];
	dataHref: string;
	dataLinkLabel: string;
	dataLinkAriaLabel: string;
}

export interface TrendCorrectionNoticeRow {
	year: number;
	prefix: string;
	links: readonly SummaryUnitLink[];
	changes?: readonly CompactCorrectionChange[];
	moreText?: string;
	dataHref?: string;
	dataLinkLabel?: string;
	dataLinkAriaLabel?: string;
}

export interface MovedRefileLine {
	beforePage: string;
	pageLabel: string;
	pageHref: string;
	pageAriaLabel: string;
	betweenPageAndUnit: string;
	unitLabel: string;
	unitLabelLang?: string;
	unitHref: string;
	afterUnit: string;
}

/** Safely read `doc.corrections`, returning an empty array for older answers lacking the field. */
export function getDocumentCorrections(doc: Document | undefined | null): readonly Correction[] {
	return doc?.corrections ?? [];
}

/**
 * Whether a correction sits on the overall budget table (`Gesamthaushalt`),
 * which has no unit node in the task or department lens trees.
 */
export function isOverallBudgetCorrection(correction: Correction): boolean {
	return correction.unit.level === "Gesamthaushalt" || correction.unit.slug === "gesamthaushalt";
}

/** Return overall-budget (`Gesamthaushalt`) `result` corrections in `doc` that touch `col`. */
export function overallResultCorrectionsForColumn(
	doc: Document | undefined | null,
	col: ColumnRef,
): readonly Correction[] {
	return getDocumentCorrections(doc).filter(
		(entry) => entry.statement === "result" && isOverallBudgetCorrection(entry) && correctionTouchesColumn(entry, col),
	);
}

/** Whether a correction's `column_kind` matches a displayed column `role`. */
export function columnKindMatchesRole(columnKind: Correction["column_kind"], role: Role): boolean {
	switch (columnKind) {
		case "result":
			return role === "actual";
		case "plan":
			return role === "previous_plan" || role === "plan" || role === "planning" || role === "updated_plan";
		case "commitment":
			return role === "commitment";
		case null:
			return false;
	}
}

/**
 * Whether `correction` touches the figures shown for `col`:
 * - a `refile` moves the whole table and therefore touches every column of its statement;
 * - an `amend` touches only the single column matching both `fiscal_year` and `column_kind`.
 */
export function correctionTouchesColumn(correction: Correction, col: ColumnRef): boolean {
	if (correction.kind === "refile") return true;
	return correction.fiscal_year === col.fiscalYear && columnKindMatchesRole(correction.column_kind, col.role);
}

/** Return all corrections in `doc` targeting one specific table `(unitSlug, statement, part)`. */
export function unitTableCorrections(
	doc: Document | undefined | null,
	unitSlug: string,
	statement: Statement,
	part: number,
): readonly Correction[] {
	return getDocumentCorrections(doc).filter(
		(entry) => entry.unit.slug === unitSlug && entry.statement === statement && entry.part === part,
	);
}

/**
 * Return all `result` corrections in `doc` directly belonging to `unitSlug` that touch `col`.
 * Used on a unit's own lens node page (which shows result figures for `col`).
 */
export function unitResultCorrectionsForColumn(
	doc: Document | undefined | null,
	unitSlug: string,
	col: ColumnRef,
): readonly Correction[] {
	return getDocumentCorrections(doc).filter(
		(entry) => entry.unit.slug === unitSlug && entry.statement === "result" && correctionTouchesColumn(entry, col),
	);
}

/**
 * Return refiles whose `printed_unit` heading matches `unit` ONLY when `unit`
 * lost its own figures for that statement (i.e. has no table of `c.statement`
 * in this release). A unit that kept its own table while another page merely
 * repeated its heading gets nothing.
 */
export function unitMovedAwayRefiles(
	doc: Document | undefined | null,
	unit: { slug: string; level: string; key: string | null; name: string },
	existingStatements: ReadonlySet<Statement>,
): readonly Correction[] {
	return getDocumentCorrections(doc).filter((entry) => {
		if (entry.kind !== "refile" || !entry.printed_unit) return false;
		if (entry.unit.slug === unit.slug) return false;
		if (existingStatements.has(entry.statement)) return false;
		const printed = entry.printed_unit;
		if (printed.level !== unit.level) return false;
		if (printed.key !== null && unit.key !== null) {
			return printed.key === unit.key;
		}
		return printed.name === unit.name;
	});
}

/**
 * Whether `unitNode`'s figures feed a summing ancestor node (`root`, `area`, `group`, `unassigned`).
 * In the department lens every unit (parents and leaves alike) keeps its own printed figures while
 * `root` carries the sum of the leaves only (`answers.py`), so non-leaf parent units do not feed
 * `root`. In the task lens every real-release unit is already a leaf.
 */
function feedsAncestorSum(index: LensIndex, unitNode: Node): boolean {
	if (index.lens === "department") {
		return (index.childrenByParent.get(unitNode.id)?.length ?? 0) === 0;
	}
	return true;
}

/**
 * Return all `result` corrections in `doc` that touch `col` and feed `nodeId`'s
 * displayed figures in `index`:
 * - for a `unit` node: its own printed corrections only (units never sum children);
 * - for a summing node (`root`, `area`, `group`, `unassigned`): descendant units
 *   that feed its sum (excluding non-leaf parent units in the department lens).
 */
export function nodeResultCorrections(
	doc: Document | undefined | null,
	index: LensIndex | null,
	nodeId: string,
	col: ColumnRef,
): readonly Correction[] {
	const matching = getDocumentCorrections(doc).filter(
		(entry) => entry.statement === "result" && correctionTouchesColumn(entry, col),
	);
	if (matching.length === 0) return [];
	if (!index) {
		return nodeId === "root" ? matching : [];
	}

	const currentNode = index.byId.get(nodeId);
	if (currentNode?.kind === "unit") {
		return matching.filter((entry) => index.unitNodeBySlug.get(entry.unit.slug)?.id === nodeId);
	}

	return matching.filter((entry) => {
		if (nodeId === "root" && isOverallBudgetCorrection(entry)) return true;
		const unitNode = index.unitNodeBySlug.get(entry.unit.slug);
		if (!unitNode || !feedsAncestorSum(index, unitNode)) return false;
		if (nodeId === "root") return true;
		return getTrail(index, unitNode.id).some((ancestor) => ancestor.id === nodeId);
	});
}

export type ResultTotalKind = "income" | "expenses" | "result";

/**
 * Whether a result-statement correction affects a specific total figure:
 * - `refile` moves the whole table, affecting income, expenses and result.
 * - `amend` with `row === null` conservatively affects all three.
 * - When `kinds` metadata (e.g. `Node.kinds` or `AnnualAccounts.result`) is supplied and
 *   holds the row, its `feeds` pointer against the shared subtotal constants determines
 *   whether the row feeds ordinary income, ordinary expenses, or result only.
 * - When `kinds` metadata is unavailable (e.g. summary-level `budget.json`), falls back
 *   to the shared subtotal row bounds from `explain.ts` / `accounts-kinds.ts`.
 */
export function correctionAffectsTotal(
	correction: Correction,
	total: ResultTotalKind,
	docKind?: string,
	kinds?: readonly KindFigures[] | null,
): boolean {
	if (correction.statement !== "result") return false;
	if (correction.kind === "refile" || correction.row === null) return true;
	const isAccounts = docKind === "annual_accounts";
	const incomeFeedRow = isAccounts ? ACCOUNTS_FEEDS_INCOME : FEEDS_ORDINARY_INCOME;
	const expensesFeedRow = isAccounts ? ACCOUNTS_FEEDS_EXPENSES : FEEDS_ORDINARY_EXPENSES;
	if (kinds && kinds.length > 0) {
		const matched = kinds.find((k) => k.row === correction.row);
		if (matched) {
			if (matched.feeds === incomeFeedRow) return total === "income" || total === "result";
			if (matched.feeds === expensesFeedRow) return total === "expenses" || total === "result";
			return total === "result";
		}
	}
	if (correction.row >= 1 && correction.row <= incomeFeedRow) {
		return total === "income" || total === "result";
	}
	if (correction.row > incomeFeedRow && correction.row <= expensesFeedRow) {
		return total === "expenses" || total === "result";
	}
	return total === "result";
}

/**
 * Return all `result` corrections in `doc` that touch `col`, feed `nodeId`'s
 * displayed figures in `index`, and affect `total` (e.g. `"expenses"`).
 */
export function nodeResultTotalCorrections(
	doc: Document | undefined | null,
	index: LensIndex | null,
	nodeId: string,
	col: ColumnRef,
	total: ResultTotalKind,
): readonly Correction[] {
	const kinds = index?.byId.get(nodeId)?.kinds ?? index?.root.kinds ?? null;
	return nodeResultCorrections(doc, index, nodeId, col).filter((entry) =>
		correctionAffectsTotal(entry, total, doc?.kind, kinds),
	);
}

/**
 * Return all `result` corrections in an annual-accounts `doc` that touch
 * `fiscalYear` (actual column), optionally narrowed to those affecting `total`.
 */
export function accountsResultCorrections(
	doc: Document | undefined | null,
	fiscalYear: number,
	total?: ResultTotalKind,
	kinds?: readonly KindFigures[] | null,
): readonly Correction[] {
	const col: ColumnRef = { fiscalYear, role: "actual" };
	return getDocumentCorrections(doc).filter(
		(entry) =>
			entry.statement === "result" &&
			correctionTouchesColumn(entry, col) &&
			(total === undefined || correctionAffectsTotal(entry, total, doc?.kind, kinds)),
	);
}

/**
 * Return the distinct unit nodes strictly below a summing ancestor node
 * (`root`, `area`, `group`, `unassigned`) in `index` whose `result` figures
 * for `col` carry a correction in `doc` and feed that ancestor's sum.
 * Returns `[]` for `unit` nodes (including department-lens parent units), which
 * display their own printed figures rather than summing descendants.
 */
export function descendantCorrectedUnits(
	doc: Document | undefined | null,
	index: LensIndex | null,
	nodeId: string,
	col: ColumnRef,
): readonly Node[] {
	if (!index) return [];
	const currentNode = index.byId.get(nodeId);
	if (!currentNode || currentNode.kind === "unit") return [];
	const matching = getDocumentCorrections(doc).filter(
		(entry) => entry.statement === "result" && correctionTouchesColumn(entry, col),
	);
	if (matching.length === 0) return [];

	const seenIds = new Set<string>();
	const units: Node[] = [];
	for (const entry of matching) {
		const unitNode = index.unitNodeBySlug.get(entry.unit.slug);
		if (!unitNode || unitNode.id === nodeId || seenIds.has(unitNode.id) || !feedsAncestorSum(index, unitNode)) {
			continue;
		}
		if (nodeId === "root" || getTrail(index, unitNode.id).some((ancestor) => ancestor.id === nodeId)) {
			seenIds.add(unitNode.id);
			units.push(unitNode);
		}
	}
	return units;
}

/** Format an integer euro amount in the portal's own convention with a true minus sign (`−`). */
export function formatCorrectionEuro(amount: number, locale: Locale): string {
	return formatEuroExact(amount, locale).replace(/^-/, "\u2212");
}

/** Build the publisher PDF URL pointing directly to `page` (`official_url#page=N`). */
export function correctionPageHref(doc: Document, page: number): string {
	return `${doc.official_url.split("#")[0]}#page=${page}`;
}

/**
 * Restore the dotted product-framework code from a stripped `Unit.key` when
 * `printed_unit` comes from a bare-title plan (`budget_pdf/plans.py:443-454`).
 */
function formatFrameworkKeyAsCode(level: string, key: string): string {
	if (level === "Produktbereich") {
		if (/^\d{2}$/.test(key)) return `${key[0]}.${key[1]}`;
		if (/^\d{2}-\d{2}$/.test(key)) return `${key[0]}.${key[1]}-${key[3]}.${key[4]}`;
	}
	if (level === "Produktgruppe" && /^\d{3}$/.test(key)) {
		return `${key[0]}.${key[1]}.${key[2]}`;
	}
	if (level === "Produkt" && /^\d{4,5}$/.test(key)) {
		return `${key[0]}.${key[1]}.${key[2]}.${key.slice(3)}`;
	}
	return key;
}

function resolvePrintedUnitPrefix(
	printedUnit: NonNullable<Correction["printed_unit"]>,
	unitNodes?: Iterable<Node>,
): string | null {
	if (unitNodes) {
		for (const node of unitNodes) {
			const u = node.unit;
			if (!u || u.level !== printedUnit.level) continue;
			const keyMatches =
				printedUnit.key !== null && u.key !== null ? u.key === printedUnit.key : u.name === printedUnit.name;
			if (!keyMatches) continue;
			const code = u.code ?? node.code;
			if (code && (printedUnit.key === null || code.replace(/\./g, "") === printedUnit.key)) {
				return code;
			}
		}
	}
	return printedUnit.key ? formatFrameworkKeyAsCode(printedUnit.level, printedUnit.key) : null;
}

/**
 * Format a refile's `printed_unit` heading using the code the page prints
 * (resolved from lens unit nodes when available, or restored from framework keys
 * such as Produktgruppe `111` -> `1.1.1`), avoiding duplicate prefixes.
 */
export function formatPrintedHeading(
	printedUnit: NonNullable<Correction["printed_unit"]>,
	unitNodes?: Iterable<Node>,
): string {
	const prefix = resolvePrintedUnitPrefix(printedUnit, unitNodes);
	if (prefix && !printedUnit.name.startsWith(prefix)) {
		return `${prefix} ${printedUnit.name}`;
	}
	return printedUnit.name;
}

/** Format a short detail phrase for trend source cells and tooltips. */
export function formatCorrectionDetail(doc: Document, count: number, locale: Locale): string {
	const c = copy[locale].corrections;
	const docLabel = formatDocKindYear(doc.kind, doc.plan_year, locale);
	return count === 1 ? fill(c.detailOne, { docLabel }) : fill(c.detailMany, { docLabel, count });
}

/** Build the deep-link to a document's full correction note on `/daten/` (or `/en/data/`). */
export function buildCorrectionDataLink(doc: Document, locale: Locale): CorrectionDataLink {
	const c = copy[locale].corrections;
	const docLabel = formatDocKindYear(doc.kind, doc.plan_year, locale);
	return {
		href: dataDocumentRoute(locale, doc.sha256),
		label: c.dataPageLink,
		ariaLabel: fill(c.dataPageLinkAria, { docLabel }),
	};
}

function correctionIdentityKey(entry: Correction): string {
	return [
		entry.kind,
		entry.unit.slug,
		entry.statement,
		entry.part,
		entry.page,
		entry.row ?? "",
		entry.item ?? "",
		entry.column ?? "",
		entry.fiscal_year ?? "",
		entry.printed_eur ?? "",
		entry.corrected_eur ?? "",
	].join("\0");
}

function isSummaryTotalRow(entry: Correction): boolean {
	if (entry.kind !== "amend" || entry.row === null) return false;
	return (
		entry.row === FEEDS_ORDINARY_INCOME ||
		entry.row === FEEDS_ORDINARY_EXPENSES ||
		entry.row === ACCOUNTS_FEEDS_INCOME ||
		entry.row === ACCOUNTS_FEEDS_EXPENSES ||
		entry.row === 17 ||
		entry.row === 22 ||
		entry.row === 26
	);
}

/**
 * Format one or more corrections from `doc` into a concise notice placed directly
 * above a table, chart, card, or comparison block — naming printed and shown
 * values and linking to the full note on `/daten/`.
 */
export function formatCompactCorrectionNotice(
	doc: Document,
	corrections: readonly Correction[],
	locale: Locale,
	options?: {
		year?: number;
		prefixOverride?: string;
		includeDocTotalCount?: boolean;
		unitLinks?: readonly SummaryUnitLink[];
		unitNodes?: Iterable<Node>;
		maxChanges?: number;
	},
): CompactCorrectionNotice | null {
	const unique: Correction[] = [];
	const seen = new Set<string>();
	for (const entry of corrections) {
		const key = correctionIdentityKey(entry);
		if (seen.has(key)) continue;
		seen.add(key);
		unique.push(entry);
	}
	if (unique.length === 0) return null;

	const c = copy[locale].corrections;
	const dataLang = locale === "de" ? undefined : "de";
	const docLabel = formatDocKindYear(doc.kind, doc.plan_year, locale);
	const docTotalCount = Math.max(unique.length, getDocumentCorrections(doc).length);
	const docCountLabel = options?.includeDocTotalCount ? formatCorrectionDetail(doc, docTotalCount, locale) : docLabel;
	const dataLink = buildCorrectionDataLink(doc, locale);
	const maxChanges = options?.maxChanges ?? 4;

	// If truncation is needed, prefer summary/total rows first so the headline figures appear directly.
	const ordered =
		unique.length > maxChanges
			? [...unique.filter(isSummaryTotalRow), ...unique.filter((e) => !isSummaryTotalRow(e))]
			: unique;

	const formatOne = (entry: Correction): CompactCorrectionChange => {
		if (entry.kind === "refile") {
			const heading = (
				entry.printed_unit ? formatPrintedHeading(entry.printed_unit, options?.unitNodes) : entry.unit.name
			).trim();
			return {
				label: entry.unit.name.trim(),
				labelLang: dataLang,
				text: fill(c.compactRefileText, { heading }),
			};
		}
		const printed = entry.printed_eur === null ? c.emptyPrinted : formatCorrectionEuro(entry.printed_eur, locale);
		const corrected = entry.corrected_eur === null ? c.emptyPrinted : formatCorrectionEuro(entry.corrected_eur, locale);
		const labelText = entry.label?.trim();
		const label = labelText ? labelText : entry.row !== null ? fill(c.amendRowPlain, { row: entry.row }) : undefined;
		return {
			label,
			labelLang: labelText ? dataLang : undefined,
			text: fill(c.compactAmendValues, { printed, corrected }),
		};
	};

	const visible = ordered.slice(0, maxChanges).map(formatOne);
	const remaining = ordered.length - visible.length;
	const prefix = options?.prefixOverride
		? options.includeDocTotalCount
			? `${docCountLabel} – ${options.prefixOverride}`
			: options.prefixOverride
		: options?.year !== undefined
			? fill(c.compactYearPrefix, { year: options.year, docLabel: docCountLabel })
			: fill(c.compactPrefix, { docLabel: docCountLabel });

	return {
		year: options?.year,
		prefix,
		changes: visible,
		moreText: remaining > 0 ? fill(c.compactMoreChanges, { count: remaining }) : undefined,
		unitLinks: options?.unitLinks && options.unitLinks.length > 0 ? options.unitLinks : undefined,
		dataHref: dataLink.href,
		dataLinkLabel: dataLink.label,
		dataLinkAriaLabel: dataLink.ariaLabel,
	};
}

/** Merge a list of `(doc, corrections, year?)` inputs by `(year, doc.sha256)` into compact notices. */
export function buildCompactCorrectionNotices(
	groups: readonly {
		doc: Document;
		corrections: readonly Correction[];
		year?: number;
		unitLinks?: readonly SummaryUnitLink[];
		unitNodes?: Iterable<Node>;
	}[],
	locale: Locale,
	options?: { maxChanges?: number; includeDocTotalCount?: boolean },
): CompactCorrectionNotice[] {
	const merged = new Map<
		string,
		{
			doc: Document;
			year?: number;
			corrections: Correction[];
			unitLinks: SummaryUnitLink[];
			seenLinkHrefs: Set<string>;
			unitNodes: Node[];
		}
	>();
	for (const group of groups) {
		if (group.corrections.length === 0) continue;
		const key = `${group.year ?? ""}\0${group.doc.sha256}`;
		let bucket = merged.get(key);
		if (!bucket) {
			bucket = {
				doc: group.doc,
				year: group.year,
				corrections: [],
				unitLinks: [],
				seenLinkHrefs: new Set<string>(),
				unitNodes: [],
			};
			merged.set(key, bucket);
		}
		bucket.corrections.push(...group.corrections);
		for (const link of group.unitLinks ?? []) {
			if (!bucket.seenLinkHrefs.has(link.href)) {
				bucket.seenLinkHrefs.add(link.href);
				bucket.unitLinks.push(link);
			}
		}
		if (group.unitNodes) {
			for (const n of group.unitNodes) bucket.unitNodes.push(n);
		}
	}

	const notices: CompactCorrectionNotice[] = [];
	for (const bucket of merged.values()) {
		const notice = formatCompactCorrectionNotice(bucket.doc, bucket.corrections, locale, {
			year: bucket.year,
			unitLinks: bucket.unitLinks,
			unitNodes: bucket.unitNodes.length > 0 ? bucket.unitNodes : undefined,
			maxChanges: options?.maxChanges,
			includeDocTotalCount: options?.includeDocTotalCount,
		});
		if (notice) notices.push(notice);
	}
	return notices;
}

function resolveCorrectionNote(correction: Correction, locale: Locale): { note: string; noteLang?: string } {
	if (locale === "en") {
		const enNote = correction.note_en?.trim();
		if (enNote) {
			return { note: enNote, noteLang: undefined };
		}
		return { note: correction.note.trim(), noteLang: "de" };
	}
	return { note: correction.note.trim(), noteLang: undefined };
}

/**
 * Format one `Correction` entry into structured, locale-aware parts for
 * `CorrectionNotice.astro`, using `note_en` on English pages when present and
 * falling back to German `note` with `lang="de"` when absent.
 */
export function formatCorrectionLine(
	correction: Correction,
	doc: Document,
	locale: Locale,
	options?: { includeUnitContext?: boolean; docUniqueLabel?: string; unitNodes?: Iterable<Node> },
): CorrectionNoticeLine {
	const t = copy[locale];
	const c = t.corrections;
	const dataLang = locale === "de" ? undefined : "de";
	const resolvedNote = resolveCorrectionNote(correction, locale);
	const docLabel = formatDocKindYearInline(doc.kind, doc.plan_year, locale);
	const docAriaLabel = options?.docUniqueLabel ?? formatDocKindYear(doc.kind, doc.plan_year, locale);
	const host = urlHost(doc.official_url);
	const pageHref = correctionPageHref(doc, correction.page);
	const pageLabel = fill(c.pageLinkText, { page: correction.page, host });
	const pageAriaLabel = fill(c.pageLinkAria, {
		page: correction.page,
		docLabel: docAriaLabel,
		host,
	});

	const unitContext = options?.includeUnitContext
		? {
				contextUnitName: correction.unit.name.trim(),
				contextUnitLang: dataLang,
				contextStatement: t.statements[correction.statement].trim(),
			}
		: {};

	if (correction.kind === "refile") {
		const heading = (
			correction.printed_unit ? formatPrintedHeading(correction.printed_unit, options?.unitNodes) : correction.unit.name
		).trim();
		return {
			kind: "refile",
			...unitContext,
			beforePage: fill(c.refileBeforePage, { docLabel }),
			pageLabel,
			pageHref,
			pageAriaLabel,
			afterPageBeforeQuote: c.refileAfterPageBeforeHeading,
			quotedText: heading,
			quotedLang: dataLang,
			afterQuote: c.refileAfterHeading,
			...resolvedNote,
		};
	}

	const rowSpec =
		correction.item !== null
			? fill(c.amendRowItem, { row: correction.row ?? "", item: correction.item })
			: fill(c.amendRowPlain, { row: correction.row ?? "" });
	const colSpec =
		correction.column_kind === "commitment"
			? c.colCommitment
			: correction.fiscal_year !== null
				? fill(c.colYear, { year: correction.fiscal_year })
				: fill(c.colNumber, { column: correction.column ?? "" });
	const printed =
		correction.printed_eur === null ? c.emptyPrinted : formatCorrectionEuro(correction.printed_eur, locale);
	const corrected =
		correction.corrected_eur === null ? c.emptyPrinted : formatCorrectionEuro(correction.corrected_eur, locale);

	const beforePage = fill(c.amendBeforePage, { docLabel });
	const afterPageCore = fill(c.amendAfterPage, { docLabel, printed, rowSpec });
	const afterLabelCore = fill(c.amendAfterLabel, { colSpec, printed, corrected });

	if (correction.label !== null && correction.label.trim() !== "") {
		return {
			kind: "amend",
			...unitContext,
			beforePage,
			pageLabel,
			pageHref,
			pageAriaLabel,
			afterPageBeforeQuote: `${afterPageCore}${c.amendOpenQuote}`,
			quotedText: correction.label.trim(),
			quotedLang: dataLang,
			afterQuote: `${c.amendCloseQuote}${afterLabelCore}`,
			...resolvedNote,
		};
	}

	return {
		kind: "amend",
		...unitContext,
		beforePage,
		pageLabel,
		pageHref,
		pageAriaLabel,
		afterPageBeforeQuote: afterPageCore,
		afterQuote: afterLabelCore,
		...resolvedNote,
	};
}

/** Format the one-line moved-away notice for a unit page that lost figures to a refile. */
export function formatMovedRefileLine(
	correction: Correction,
	doc: Document,
	locale: Locale,
	targetHref: string,
	docUniqueLabel?: string,
): MovedRefileLine {
	const c = copy[locale].corrections;
	const dataLang = locale === "de" ? undefined : "de";
	const docLabel = formatDocKindYearInline(doc.kind, doc.plan_year, locale);
	const docAriaLabel = docUniqueLabel ?? formatDocKindYear(doc.kind, doc.plan_year, locale);
	const host = urlHost(doc.official_url);
	return {
		beforePage: fill(c.refileMovedBeforePage, { docLabel }),
		pageLabel: fill(c.pageLinkText, { page: correction.page, host }),
		pageHref: correctionPageHref(doc, correction.page),
		pageAriaLabel: fill(c.pageLinkAria, {
			page: correction.page,
			docLabel: docAriaLabel,
			host,
		}),
		betweenPageAndUnit: c.refileMovedBetweenPageAndUnit,
		unitLabel: correction.unit.name,
		unitLabelLang: dataLang,
		unitHref: targetHref,
		afterUnit: c.refileMovedAfterUnit,
	};
}

const CORRECTION_GLOSSARY_PATTERNS: readonly [GlossaryTermId, RegExp][] = [
	["ergebnisplan", /\b(?:Teil)?ergebnisplan(?:s|es)?\b|\bGesamtergebnisplan\b/i],
	["finanzplan", /\b(?:Teil)?finanzplan(?:s|es)?\b/i],
	["ertraege", /\bErträge(?:n)?\b/i],
	["aufwendungen", /\bAufwendungen\b/i],
	["ergebnis", /(?<![\p{L}-])Ergebnis(?![\p{L}-])/u],
	["ansatz", /\b(?:Vorjahres)?ansatz\b|\bAnsätze(?:n)?\b/i],
	["ist-ergebnis", /\bIst-Ergebnis(?:se|sen)?\b/i],
	["finanzplanung", /\bFinanzplanung(?:sjahre)?\b/i],
	["teilplan", /\bTeilplan(?:s|es)?\b|\bTeilpläne(?:n)?\b/i],
	["produkt", /(?<![\p{L}-])Produkt(?:e|en|s)?(?![\p{L}-])/u],
	["produktbereich-produktgruppe", /\bProduktbereich(?:e|en|s)?\b|\bProduktgruppe(?:n)?\b/i],
	["interne-leistungsbeziehungen", /\binterne[n]?\s+Leistungsbeziehungen\b/i],
	["verpflichtungsermaechtigung", /\bVerpflichtungsermächtigung(?:en)?\b/i],
];

/** Collect glossary term ids referenced by shown corrections and held-back tables so every page links them. */
export function collectCorrectionGlossaryIds(
	corrections: readonly Correction[],
	heldBackTables: readonly HeldBackTable[] = [],
): GlossaryTermId[] {
	const ids: GlossaryTermId[] = [];
	const seen = new Set<GlossaryTermId>();
	const add = (id: GlossaryTermId) => {
		if (!seen.has(id)) {
			seen.add(id);
			ids.push(id);
		}
	};

	for (const held of heldBackTables) {
		add(held.statement === "result" ? "ergebnisplan" : "finanzplan");
	}
	for (const entry of corrections) {
		add(entry.statement === "result" ? "ergebnisplan" : "finanzplan");
		if (entry.column_kind === "commitment") {
			add("verpflichtungsermaechtigung");
		}
		const text = `${entry.label ?? ""} ${entry.note}`;
		for (const [id, pattern] of CORRECTION_GLOSSARY_PATTERNS) {
			if (pattern.test(text)) add(id);
		}
	}
	// Glossary definitions for internal charges and result themselves name income, expenses and result.
	if (seen.has("interne-leistungsbeziehungen") || seen.has("ergebnis")) {
		add("ertraege");
		add("aufwendungen");
		add("ergebnis");
		add("fehlbetrag-ueberschuss");
	}
	if (seen.has("interne-leistungsbeziehungen")) {
		add("ordentlicher-haushalt");
	}
	return ids;
}

/** Build unit links for the quiet ancestor summary line, keeping accessible names unique per href. */
export function buildAncestorSummaryLinks(
	units: readonly Node[],
	index: LensIndex,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	view: YearViewMode,
	options?: { includeYearInAria?: boolean },
): SummaryUnitLink[] {
	const labelCounts = new Map<string, number>();
	const resolved: { unitNode: Node; disp: { label: string; labelLang?: string }; href: string }[] = [];
	for (const unitNode of units) {
		const href =
			getChildTargetHref(unitNode, index, locale, fiscalYear, lens, view) ??
			(unitNode.unit ? unitRoute(locale, fiscalYear, unitNode.unit.slug, view) : undefined);
		if (!href) continue;
		const disp = resolveUnitDisplayLabel(unitNode, locale);
		labelCounts.set(disp.label, (labelCounts.get(disp.label) ?? 0) + 1);
		resolved.push({ unitNode, disp, href });
	}

	return resolved.map(({ unitNode, disp, href }) => {
		const needsKeyDisambig = (labelCounts.get(disp.label) ?? 0) > 1 && unitNode.unit?.key;
		const baseName = needsKeyDisambig ? `${disp.label} (${unitNode.unit?.key})` : disp.label;
		const ariaLabel = options?.includeYearInAria
			? `${baseName} (${fiscalYear})`
			: needsKeyDisambig
				? baseName
				: undefined;
		return {
			label: disp.label,
			labelLang: disp.labelLang,
			href,
			ariaLabel,
		};
	});
}

const ACTUAL_ROUNDING_TOLERANCE_EUR = 5;

/**
 * Walk the single-child whole-budget unit chain directly below `deptIndex.root`
 * (e.g. an overall plan unit, and any single whole-budget partial root nested
 * beneath it). Returns `[]` when no whole-budget unit wraps the departments.
 */
export function findPrintedWholeNodes(deptIndex: LensIndex | null): readonly Node[] {
	if (deptIndex?.lens !== "department") return [];
	const nodes: Node[] = [];
	let current: Node = deptIndex.root;
	for (;;) {
		const children = deptIndex.childrenByParent.get(current.id) ?? [];
		if (children.length !== 1 || children[0].kind !== "unit") break;
		nodes.push(children[0]);
		current = children[0];
	}
	return nodes;
}

function makePlainNoticeLine(note: string): CorrectionNoticeLine {
	return {
		beforePage: "",
		pageLabel: "",
		pageHref: "",
		pageAriaLabel: "",
		afterPageBeforeQuote: "",
		afterQuote: "",
		note,
	};
}

/**
 * When the whole-budget result figure shown to the reader is the sum of units
 * (`deptIndex.root.figures`) and differs from the printed overall result plan
 * beyond actual-result rounding, return one plain sentence naming the amounts.
 */
export function wholeBudgetResultDiffNotice(
	deptIndex: LensIndex | null,
	doc: Document,
	col: ColumnRef,
	locale: Locale,
	measure: ResultTotalKind = "expenses",
): CorrectionNoticeLine | null {
	if (!deptIndex) return null;
	const rootFig = getColumnFigure(deptIndex.root.figures, col);
	if (!rootFig) return null;
	const unitsVal = rootFig[measure];
	if (unitsVal === null) return null;
	const tolerance = col.role === "actual" ? ACTUAL_ROUNDING_TOLERANCE_EUR : 0;
	let printedVal: number | null = null;
	let diff = 0;
	for (const node of findPrintedWholeNodes(deptIndex)) {
		const candidate = getColumnFigure(node.figures, col)?.[measure] ?? null;
		if (candidate === null) continue;
		const delta = Math.abs(candidate - unitsVal);
		if (delta > tolerance) {
			printedVal = candidate;
			diff = delta;
			break;
		}
	}
	if (printedVal === null) return null;

	const c = copy[locale].corrections;
	const measureLabel =
		measure === "income"
			? c.printedWholeMeasureIncome
			: measure === "result"
				? c.printedWholeMeasureResult
				: c.printedWholeMeasureExpenses;
	const docLabel = formatDocKindYear(doc.kind, doc.plan_year, locale);
	const sentence = fill(c.printedWholeResultDiff, {
		docLabel,
		year: col.fiscalYear,
		measure: measureLabel,
		unitsTotal: formatCorrectionEuro(unitsVal, locale),
		printedTotal: formatCorrectionEuro(printedVal, locale),
		diff: formatCorrectionEuro(diff, locale),
	});
	return makePlainNoticeLine(sentence);
}

/**
 * When the whole-budget financial figures shown to the reader are the sum of
 * units (`deptIndex.root.financial`) and differ from the printed overall
 * financial plan (for instance when loans appear only in the overall plan),
 * return one plain sentence naming the amounts.
 */
export function wholeBudgetFinancialDiffNotice(
	deptIndex: LensIndex | null,
	doc: Document,
	col: ColumnRef,
	locale: Locale,
): CorrectionNoticeLine | null {
	if (!deptIndex) return null;
	const rootFin = getColumnFinancial(deptIndex.root.financial, col);
	const overallFins = findPrintedWholeNodes(deptIndex)
		.map((node) => getColumnFinancial(node.financial, col))
		.filter((fin): fin is NonNullable<typeof fin> => fin !== null);
	if (overallFins.length === 0) return null;

	const t = copy[locale];
	const c = t.corrections;
	const inv = t.investments;
	const tolerance = col.role === "actual" ? ACTUAL_ROUNDING_TOLERANCE_EUR : 0;

	const fields: readonly {
		key: "investing_in" | "investing_out" | "investing" | "borrowing" | "repayment";
		label: string;
	}[] = [
		{ key: "investing_in", label: inv.labelInvestingIn },
		{ key: "investing_out", label: inv.labelInvestingOut },
		{ key: "investing", label: inv.labelInvestingBalance },
		{ key: "borrowing", label: inv.labelBorrowing },
		{ key: "repayment", label: inv.labelRepayment },
	];

	type FinancialDiff = {
		key: "investing_in" | "investing_out" | "investing" | "borrowing" | "repayment";
		label: string;
		units: number | null;
		printed: number;
		diff: number;
	};

	let diffs: FinancialDiff[] = [];
	for (const overallFin of overallFins) {
		const candidateDiffs: FinancialDiff[] = [];
		for (const field of fields) {
			const printed = overallFin[field.key];
			const units = rootFin ? rootFin[field.key] : null;
			if (printed === null) continue;
			if (units === null) {
				if (printed !== 0) {
					candidateDiffs.push({ key: field.key, label: field.label, units: null, printed, diff: Math.abs(printed) });
				}
				continue;
			}
			const delta = Math.abs(printed - units);
			if (delta > tolerance) {
				candidateDiffs.push({ key: field.key, label: field.label, units, printed, diff: delta });
			}
		}
		if (candidateDiffs.length > 0) {
			diffs = candidateDiffs;
			break;
		}
	}

	// Keep the sentence concise: drop the derived investing balance when an investing flow already explains it.
	const hasInvestingFlowDiff = diffs.some((d) => d.key === "investing_in" || d.key === "investing_out");
	const visible = hasInvestingFlowDiff ? diffs.filter((d) => d.key !== "investing") : diffs;
	if (visible.length === 0) return null;

	const docLabel = formatDocKindYear(doc.kind, doc.plan_year, locale);
	const allMissing = visible.every((d) => d.units === null);
	if (allMissing) {
		const items = visible
			.map((d) =>
				fill(c.printedWholeFinancialItem, { label: d.label, printed: formatCorrectionEuro(d.printed, locale) }),
			)
			.join(", ");
		return makePlainNoticeLine(fill(c.printedWholeFinancialMissing, { docLabel, items }));
	}

	const items = visible
		.map((d) =>
			d.units === null
				? fill(c.printedWholeFinancialItem, { label: d.label, printed: formatCorrectionEuro(d.printed, locale) })
				: fill(c.printedWholeFinancialDiffItem, {
						label: d.label,
						printed: formatCorrectionEuro(d.printed, locale),
						units: formatCorrectionEuro(d.units, locale),
						diff: formatCorrectionEuro(d.diff, locale),
					}),
		)
		.join("; ");
	return makePlainNoticeLine(
		fill(c.printedWholeFinancialDiff, {
			docLabel,
			year: col.fiscalYear,
			items,
		}),
	);
}
