// Pure scoping and presentation helpers for Document.corrections (amend & refile).
// Mirrors held-back.ts: a correction marks only the unit, table, year/column and
// ancestors whose displayed figures it actually touches, and older frozen answers
// lacking `Document.corrections` yield empty lists and render unchanged.
// Touches no filesystem or network.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { type GlossaryTermId, unitRoute, urlHost, type YearViewMode } from "../i18n/routes.ts";
import { ACCOUNTS_FEEDS_EXPENSES, ACCOUNTS_FEEDS_INCOME } from "./accounts-kinds.ts";
import type { Correction, Document, HeldBackTable, KindFigures, LensId, Node, Role, Statement } from "./api/index.ts";
import { type ColumnRef, getChildTargetHref, getTrail, type LensIndex } from "./budget.ts";
import { FEEDS_ORDINARY_EXPENSES, FEEDS_ORDINARY_INCOME } from "./explain.ts";
import { formatEuroExact } from "./format.ts";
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
	kind: Correction["kind"];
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

export interface TrendCorrectionNoticeRow {
	year: number;
	prefix: string;
	links: readonly SummaryUnitLink[];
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
