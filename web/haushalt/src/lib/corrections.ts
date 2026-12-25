// Pure lookup and presentation helpers for precomputed caveat answers (`getCaveats`).
// All scoping, refile cancellation, unused-row separation, short-form impact checks,
// and correction grouping happen in the backend (`packages/haushalt/src/haushalt/caveats.py`).
// Touches no filesystem or network.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { dataDocumentRoute, type GlossaryTermId, unitRoute, urlHost, type YearViewMode } from "../i18n/routes.ts";
import type {
	CaveatAccounts,
	CaveatDocument,
	CaveatMeasure,
	CaveatNode,
	CaveatNodeColumn,
	CaveatPlan,
	CaveatSeriesNode,
	CaveatSeriesPoint,
	Caveats,
	CaveatUnit,
	CaveatUnitColumn,
	CaveatUnitTable,
	Correction,
	CorrectionGroupSummary,
	Document,
	HeldBackTable,
	LensId,
	MeasureCorrectionImpact,
	Node,
	Statement,
	WholeBudgetFinancialDiff,
	WholeBudgetResultDiff,
} from "./api/index.ts";
import { type ColumnRef, type DeptRedirectContext, getChildTargetHref, type LensIndex } from "./budget.ts";
import { formatEuroExact } from "./format.ts";
import { fill, normalizePrintedLabel } from "./text.ts";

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

/** Look up one document's precomputed caveat entry in `getCaveats` by SHA-256. */
export function findCaveatDocument(caveats: Caveats | null | undefined, sha256: string): CaveatDocument | null {
	if (!caveats) return null;
	return caveats.documents.find((entry) => entry.sha256 === sha256) ?? null;
}

/** Return all corrections of one document from `getCaveats` in exact document order. */
export function documentCorrectionsFromCaveats(
	caveats: Caveats | null | undefined,
	sha256: string,
): readonly Correction[] {
	const docCaveat = findCaveatDocument(caveats, sha256);
	if (!docCaveat) return [];
	return docCaveat.corrections ?? docCaveat.groups.flatMap((group) => group.corrections);
}

/** Look up one budget plan's precomputed caveat entry in `getCaveats`. */
export function findCaveatPlan(caveats: Caveats | null | undefined, planYear: number): CaveatPlan | null {
	if (!caveats) return null;
	return caveats.plans.find((plan) => plan.plan_year === planYear) ?? null;
}

/** Look up one annual accounts document's precomputed caveat entry in `getCaveats`. */
export function findCaveatAccounts(caveats: Caveats | null | undefined, fiscalYear: number): CaveatAccounts | null {
	if (!caveats) return null;
	return caveats.accounts.find((acc) => acc.fiscal_year === fiscalYear) ?? null;
}

/** Look up one lens node's precomputed caveats for `(planYear, lens, nodeId)`. */
export function findCaveatNode(
	caveats: Caveats | null | undefined,
	planYear: number,
	lens: LensId,
	nodeId: string,
): CaveatNode | null {
	const plan = findCaveatPlan(caveats, planYear);
	if (!plan) return null;
	return plan.lenses[lens]?.find((node) => node.id === nodeId) ?? null;
}

/** Look up one column's precomputed caveats on a `CaveatNode`. */
export function findCaveatNodeColumn(node: CaveatNode | null | undefined, col: ColumnRef): CaveatNodeColumn | null {
	if (!node) return null;
	return node.columns.find((entry) => entry.fiscal_year === col.fiscalYear && entry.role === col.role) ?? null;
}

/** Look up one unit's precomputed caveats for `(planYear, unitSlug)`. */
export function findCaveatUnit(
	caveats: Caveats | null | undefined,
	planYear: number,
	unitSlug: string,
): CaveatUnit | null {
	const plan = findCaveatPlan(caveats, planYear);
	if (!plan) return null;
	return plan.units.find((unit) => unit.slug === unitSlug) ?? null;
}

/** Look up one table's precomputed corrections on a `CaveatUnit`. */
export function findCaveatUnitTable(
	unit: CaveatUnit | null | undefined,
	statement: Statement,
	part: number,
): CaveatUnitTable | null {
	if (!unit) return null;
	return unit.tables.find((table) => table.statement === statement && table.part === part) ?? null;
}

/** Look up one column's precomputed caveats on a `CaveatUnit`. */
export function findCaveatUnitColumn(unit: CaveatUnit | null | undefined, col: ColumnRef): CaveatUnitColumn | null {
	if (!unit) return null;
	return unit.columns.find((entry) => entry.fiscal_year === col.fiscalYear && entry.role === col.role) ?? null;
}

/** Look up one trackable series node's precomputed multi-year caveats. */
export function findCaveatSeriesNode(caveats: Caveats | null | undefined, nodeId: string): CaveatSeriesNode | null {
	if (!caveats) return null;
	return caveats.series.find((node) => node.id === nodeId) ?? null;
}

/** Look up one fiscal year + basis point on a `CaveatSeriesNode`. */
export function findCaveatSeriesPoint(
	seriesNode: CaveatSeriesNode | null | undefined,
	fiscalYear: number,
	basis: "actual" | "planned" | "planning",
): CaveatSeriesPoint | null {
	if (!seriesNode) return null;
	const yearEntry = seriesNode.years.find((y) => y.fiscal_year === fiscalYear);
	if (!yearEntry) return null;
	return yearEntry[basis] ?? null;
}

export type ResultTotalKind = "income" | "expenses" | "result";

/** Format an integer euro amount in the portal's own convention with a true minus sign (`−`). */
export function formatCorrectionEuro(amount: number, locale: Locale): string {
	return formatEuroExact(amount, locale).replace(/^-/, "\u2212");
}

/** Build the publisher PDF URL pointing directly to `page` (`official_url#page=N`). */
export function correctionPageHref(doc: Document, page: number): string {
	return `${doc.official_url.split("#")[0]}#page=${page}`;
}

function resolvePrintedUnitPrefix(
	printedUnit: NonNullable<Correction["printed_unit"]>,
	unitNodes?: Iterable<Node>,
): string | null {
	if (printedUnit.code) {
		return printedUnit.code;
	}
	if (printedUnit.code === undefined && unitNodes) {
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
	return printedUnit.key ?? null;
}

/**
 * Format a refile's `printed_unit` heading using the dotted code supplied by
 * the API (or the unit's printed key when it has no code), avoiding duplicate
 * prefixes.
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
	return entry.kind === "amend" && entry.total === true;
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
		docTotalCount?: number;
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
	const docTotalCount = Math.max(unique.length, options?.docTotalCount ?? 0);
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
		docTotalCount?: number;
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
			docTotalCount?: number;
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
				docTotalCount: group.docTotalCount,
				corrections: [],
				unitLinks: [],
				seenLinkHrefs: new Set<string>(),
				unitNodes: [],
			};
			merged.set(key, bucket);
		} else if (group.docTotalCount !== undefined) {
			bucket.docTotalCount = Math.max(bucket.docTotalCount ?? 0, group.docTotalCount);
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
			docTotalCount: bucket.docTotalCount,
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
	options?: { includeYearInAria?: boolean; deptRedirect?: DeptRedirectContext },
): SummaryUnitLink[] {
	const labelCounts = new Map<string, number>();
	const resolved: { unitNode: Node; disp: { label: string; labelLang?: string }; href: string }[] = [];
	for (const unitNode of units) {
		const href =
			getChildTargetHref(unitNode, index, locale, fiscalYear, lens, view, options?.deptRedirect) ??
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
 * Format a pre-computed `WholeBudgetResultDiff` entry from `getComparisons`
 * into one plain sentence naming the unit-sum and printed-overall amounts.
 */
export function formatWholeBudgetResultDiffNotice(
	diffs: readonly WholeBudgetResultDiff[] | undefined,
	measure: ResultTotalKind,
	doc: Document,
	fiscalYear: number,
	locale: Locale,
): CorrectionNoticeLine | null {
	const entry = diffs?.find((d) => d.measure === measure);
	if (!entry) return null;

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
		year: fiscalYear,
		measure: measureLabel,
		unitsTotal: formatCorrectionEuro(entry.units_eur, locale),
		printedTotal: formatCorrectionEuro(entry.printed_eur, locale),
		diff: formatCorrectionEuro(entry.diff_eur, locale),
	});
	return makePlainNoticeLine(sentence);
}

/**
 * Format pre-computed `WholeBudgetFinancialDiff` entries from `getInvestments`
 * into one plain sentence naming the printed-overall and unit-sum amounts.
 */
export function formatWholeBudgetFinancialDiffNotice(
	diffs: readonly WholeBudgetFinancialDiff[] | undefined,
	doc: Document,
	fiscalYear: number,
	locale: Locale,
): CorrectionNoticeLine | null {
	if (!diffs || diffs.length === 0) return null;

	const t = copy[locale];
	const c = t.corrections;
	const inv = t.investments;
	const labelByField: Record<WholeBudgetFinancialDiff["field"], string> = {
		investing_in: inv.labelInvestingIn,
		investing_out: inv.labelInvestingOut,
		investing: inv.labelInvestingBalance,
		borrowing: inv.labelBorrowing,
		repayment: inv.labelRepayment,
	};

	const docLabel = formatDocKindYear(doc.kind, doc.plan_year, locale);
	const allMissing = diffs.every((d) => d.units_eur === null);
	if (allMissing) {
		const items = diffs
			.map((d) =>
				fill(c.printedWholeFinancialItem, {
					label: labelByField[d.field],
					printed: formatCorrectionEuro(d.printed_eur, locale),
				}),
			)
			.join(", ");
		return makePlainNoticeLine(fill(c.printedWholeFinancialMissing, { docLabel, items }));
	}

	const items = diffs
		.map((d) =>
			d.units_eur === null
				? fill(c.printedWholeFinancialItem, {
						label: labelByField[d.field],
						printed: formatCorrectionEuro(d.printed_eur, locale),
					})
				: fill(c.printedWholeFinancialDiffItem, {
						label: labelByField[d.field],
						printed: formatCorrectionEuro(d.printed_eur, locale),
						units: formatCorrectionEuro(d.units_eur, locale),
						diff: formatCorrectionEuro(d.diff_eur, locale),
					}),
		)
		.join("; ");
	return makePlainNoticeLine(
		fill(c.printedWholeFinancialDiff, {
			docLabel,
			year: fiscalYear,
			items,
		}),
	);
}

export interface CorrectionTableRow {
	kind: Correction["kind"];
	rowLabel: string;
	rowLabelLang?: string;
	printedText: string;
	printedLang?: string;
	shownText: string;
	shownLang?: string;
	pageLabel: string;
	pageHref: string;
	pageAriaLabel: string;
}

export interface FoldableCorrectionGroupEntry {
	id: string;
	year?: number;
	docLabel: string;
	title?: string;
	titleLang?: string;
	explanation: string;
	explanationLang?: string;
	unitLinks?: readonly SummaryUnitLink[];
	rows: readonly CorrectionTableRow[];
}

export interface FoldableCorrectionDisclosure {
	summary: string;
	placement: "above" | "below";
	groups: readonly FoldableCorrectionGroupEntry[];
	plainNotes: readonly string[];
	dataLinks: readonly CorrectionDataLink[];
	tableHeaders: {
		row: string;
		printed: string;
		shown: string;
		page: string;
	};
	tableAriaLabel: string;
	affectedUnitsPrefix: string;
}

function docShortWord(kind: string, locale: Locale): string {
	const c = copy[locale].corrections;
	if (kind === "annual_accounts") return c.docShortAccounts;
	if (kind === "supplementary_budget" || kind === "supplement") return c.docShortSupplement;
	return c.docShortPlan;
}

function formatCorrectionTableRow(
	entry: Correction,
	doc: Document,
	locale: Locale,
	unitNodes?: Iterable<Node>,
): CorrectionTableRow {
	const t = copy[locale];
	const c = t.corrections;
	const dataLang = locale === "de" ? undefined : "de";
	const docAriaLabel = formatDocKindYear(doc.kind, doc.plan_year, locale);
	const host = urlHost(doc.official_url);
	const pageHref = correctionPageHref(doc, entry.page);
	const pageLabel = fill(c.pageLinkText, { page: entry.page, host });
	const pageAriaLabel = fill(c.pageLinkAria, { page: entry.page, docLabel: docAriaLabel, host });

	if (entry.kind === "refile") {
		const heading = normalizePrintedLabel(
			(entry.printed_unit ? formatPrintedHeading(entry.printed_unit, unitNodes) : entry.unit.name).trim(),
		);
		const target = normalizePrintedLabel(entry.unit.name.trim());
		return {
			kind: "refile",
			rowLabel: fill(c.refileTableRow, { statement: t.statements[entry.statement].trim(), unitName: target }),
			rowLabelLang: dataLang,
			printedText: heading,
			printedLang: dataLang,
			shownText: target,
			shownLang: dataLang,
			pageLabel,
			pageHref,
			pageAriaLabel,
		};
	}

	const label = normalizePrintedLabel(entry.label?.trim() ?? "");
	const rowNum = entry.row ?? "";
	const colTag = entry.column_kind === "commitment" ? ` (${c.colCommitment})` : "";
	let rowLabel: string;
	let rowLabelLang: string | undefined;
	if (entry.item !== null) {
		rowLabel = label
			? fill(c.amendTableRowItem, { row: rowNum, item: entry.item, label: `${label}${colTag}` })
			: fill(c.amendTableRowItemPlain, { row: rowNum, item: entry.item }) + colTag;
		rowLabelLang = label ? dataLang : undefined;
	} else {
		rowLabel = label
			? fill(c.amendTableRowWithLabel, { row: rowNum, label: `${label}${colTag}` })
			: fill(c.amendTableRowPlain, { row: rowNum }) + colTag;
		rowLabelLang = label ? dataLang : undefined;
	}
	const printedText = entry.printed_eur === null ? c.emptyPrinted : formatCorrectionEuro(entry.printed_eur, locale);
	const shownText = entry.corrected_eur === null ? c.emptyPrinted : formatCorrectionEuro(entry.corrected_eur, locale);

	return {
		kind: "amend",
		rowLabel,
		rowLabelLang,
		printedText,
		shownText,
		pageLabel,
		pageHref,
		pageAriaLabel,
	};
}

function uniformAbsoluteDelta(
	corrections: readonly Correction[],
	groupId?: string,
	measures?: readonly MeasureCorrectionImpact[],
): number | null {
	if (measures && measures.length > 0 && groupId) {
		const relevant = measures.filter((m) => m.group_ids.includes(groupId) && m.diff_eur !== 0);
		if (relevant.length > 0) {
			const apiDeltas = new Set(relevant.map((m) => Math.abs(m.diff_eur)));
			if (apiDeltas.size === 1) return [...apiDeltas][0] ?? null;
			return null;
		}
	}
	const deltas = new Set<number>();
	for (const entry of corrections) {
		if (entry.kind !== "amend") return null;
		if (entry.printed_eur === null || entry.corrected_eur === null) return null;
		const diff = Math.abs(entry.corrected_eur - entry.printed_eur);
		if (diff === 0) return null;
		deltas.add(diff);
	}
	return deltas.size === 1 ? ([...deltas][0] ?? null) : null;
}

function buildImpactSuffix(
	groupId: string,
	measures: readonly MeasureCorrectionImpact[] | undefined,
	anyShortFormChanged: boolean,
	locale: Locale,
): string | null {
	const c = copy[locale].corrections;
	if (!measures || measures.length === 0) {
		return anyShortFormChanged ? c.foldHeadlineChanged : null;
	}
	const relevant = measures.filter((m) => m.group_ids.includes(groupId));
	if (relevant.length === 0) return null;
	const hasIncome = relevant.some((m) => m.measure === "income");
	const hasExpenses = relevant.some((m) => m.measure === "expenses");
	const hasResult = relevant.some((m) => m.measure === "result");
	if (hasIncome && hasExpenses && !hasResult) {
		return c.foldResultUnchanged;
	}
	if (relevant.some((m) => m.changes_short_form)) {
		return c.foldHeadlineChanged;
	}
	return null;
}

/**
 * Select only corrections from a node column that actually affect `measure`
 * (e.g. `"expenses"` for the start-page expenses ring), so corrections touching
 * only income or investments never leak into an expenses-only picture.
 */
export function selectMeasureCorrections(
	col: CaveatNodeColumn | null | undefined,
	measure: CaveatMeasure,
): { corrections: Correction[]; unitSlugs: string[] } {
	if (!col) return { corrections: [], unitSlugs: [] };
	const matchingMeasures = col.measures.filter((m) => m.measure === measure);
	if (matchingMeasures.length === 0) return { corrections: [], unitSlugs: [] };
	const groupIds = new Set(matchingMeasures.flatMap((m) => m.group_ids));
	const allCorrs = [...col.direct_corrections, ...col.descendant_corrections];
	const corrections =
		groupIds.size > 0 ? allCorrs.filter((corr) => Boolean(corr.group_id && groupIds.has(corr.group_id))) : allCorrs;
	if (corrections.length === 0) return { corrections: [], unitSlugs: [] };
	const matchedSlugs = new Set(corrections.map((corr) => corr.unit.slug));
	const unitSlugs = col.descendant_unit_slugs.filter((slug) => matchedSlugs.size === 0 || matchedSlugs.has(slug));
	return { corrections, unitSlugs };
}

/**
 * Group corrections by their API-assigned cause (`group_id` / `CaveatDocument.groups`)
 * into a single foldable disclosure line carrying "berichtigt" / "corrected".
 * Placed `"above"` only when `anyShortFormChanged` is true, otherwise `"below"`.
 */
export function buildFoldableCorrectionDisclosure(params: {
	entries: readonly {
		doc: Document;
		corrections: readonly Correction[];
		year?: number;
		unitLinks?: readonly SummaryUnitLink[];
		unitNodes?: Iterable<Node>;
	}[];
	caveats?: Caveats | null;
	measures?: readonly MeasureCorrectionImpact[];
	anyShortFormChanged?: boolean;
	locale: Locale;
	plainNotes?: readonly string[];
	summaryOverride?: string;
}): FoldableCorrectionDisclosure | null {
	const { entries, caveats, measures, anyShortFormChanged = false, locale, plainNotes = [], summaryOverride } = params;
	const c = copy[locale].corrections;

	const groupsOut: FoldableCorrectionGroupEntry[] = [];
	const dataLinks: CorrectionDataLink[] = [];
	const seenDataHrefs = new Set<string>();
	const seenGroupKeys = new Set<string>();
	const yearsSeen = new Set<number>();
	const docsSeen: Document[] = [];
	const seenDocShas = new Set<string>();

	for (const item of entries) {
		if (item.corrections.length === 0) continue;
		const doc = item.doc;
		if (!seenDocShas.has(doc.sha256)) {
			seenDocShas.add(doc.sha256);
			docsSeen.push(doc);
		}
		const dl = buildCorrectionDataLink(doc, locale);
		if (!seenDataHrefs.has(dl.href)) {
			seenDataHrefs.add(dl.href);
			dataLinks.push(dl);
		}
		if (item.year !== undefined) yearsSeen.add(item.year);

		const docCaveat = findCaveatDocument(caveats, doc.sha256);
		const apiGroupById = new Map<string, CorrectionGroupSummary>();
		for (const g of docCaveat?.groups ?? []) {
			apiGroupById.set(g.id, g);
		}

		// Deduplicate and partition corrections by group_id.
		const byGroupId = new Map<string, Correction[]>();
		const seenCorr = new Set<string>();
		let syntheticCounter = 0;
		for (const entry of item.corrections) {
			const cKey = correctionIdentityKey(entry);
			if (seenCorr.has(cKey)) continue;
			seenCorr.add(cKey);
			const gid = entry.group_id?.trim() || `single-${doc.sha256.slice(0, 8)}-${++syntheticCounter}`;
			const list = byGroupId.get(gid) ?? [];
			list.push(entry);
			byGroupId.set(gid, list);
		}

		const docLabel = formatDocKindYear(doc.kind, doc.plan_year, locale);
		for (const [gid, groupCorrs] of byGroupId) {
			const dedupKey = `${item.year ?? ""}\0${doc.sha256}\0${gid}`;
			if (seenGroupKeys.has(dedupKey)) continue;
			seenGroupKeys.add(dedupKey);

			const apiGroup = apiGroupById.get(gid);
			let explanation: string;
			let explanationLang: string | undefined;
			let title: string | undefined;
			let titleLang: string | undefined;

			if (apiGroup) {
				if (locale === "en") {
					const corrEnNotes = [
						...new Set(groupCorrs.map((corr) => corr.note_en?.trim()).filter((v): v is string => Boolean(v))),
					];
					if (apiGroup.reason_en?.trim()) {
						explanation = apiGroup.reason_en.trim();
					} else if (corrEnNotes.length > 0) {
						explanation = corrEnNotes.join(" ");
					} else {
						explanation = apiGroup.reason_de.trim();
						explanationLang = "de";
					}
					if (apiGroup.title_en?.trim()) {
						title = apiGroup.title_en.trim();
					} else if (apiGroup.title_de?.trim()) {
						title = apiGroup.title_de.trim();
						titleLang = "de";
					}
				} else {
					explanation = apiGroup.reason_de.trim();
					title = apiGroup.title_de?.trim() || undefined;
				}
			} else {
				const resolved = resolveCorrectionNote(groupCorrs[0], locale);
				explanation = resolved.note;
				explanationLang = resolved.noteLang;
			}

			const impactSuffix = buildImpactSuffix(gid, measures, anyShortFormChanged, locale);
			if (impactSuffix && !explanation.includes(impactSuffix)) {
				const sep = /[.!?]$/.test(explanation) ? " " : ". ";
				explanation = `${explanation}${sep}${impactSuffix}`;
			}
			explanation = normalizePrintedLabel(explanation);
			if (title) title = normalizePrintedLabel(title);

			const rows = groupCorrs.map((corr) => formatCorrectionTableRow(corr, doc, locale, item.unitNodes));
			groupsOut.push({
				id: gid,
				year: item.year,
				docLabel,
				title,
				titleLang,
				explanation,
				explanationLang,
				unitLinks: item.unitLinks && item.unitLinks.length > 0 ? item.unitLinks : undefined,
				rows,
			});
		}
	}

	if (groupsOut.length === 0 && plainNotes.length === 0) return null;

	let summary: string;
	if (summaryOverride) {
		summary = summaryOverride;
	} else if (groupsOut.length === 0) {
		summary = c.foldWholeDiffSummary;
	} else if (yearsSeen.size > 1) {
		const sortedYears = [...yearsSeen].sort((a, b) => a - b);
		summary = fill(c.foldYearsSummary, { years: sortedYears.join(", ") });
	} else {
		const primaryDoc = docsSeen[0];
		const docShort = primaryDoc ? docShortWord(primaryDoc.kind, locale) : c.docShortPlan;
		if (groupsOut.length === 1) {
			const soleCorrs = entries.flatMap((e) => e.corrections);
			const allRefile = soleCorrs.length > 0 && soleCorrs.every((corr) => corr.kind === "refile");
			const delta = uniformAbsoluteDelta(soleCorrs, groupsOut[0].id, measures);
			if (allRefile) {
				summary = fill(soleCorrs.length === 1 ? c.foldRefileOne : c.foldRefileMany, { docShort });
			} else if (delta !== null) {
				summary = fill(c.foldAmendOneWithDelta, {
					docShort,
					delta: formatCorrectionEuro(delta, locale),
				});
			} else {
				summary = fill(c.foldAmendOne, { docShort });
			}
		} else {
			summary = fill(c.foldMany, { count: groupsOut.length, docShort });
		}
	}

	return {
		summary,
		placement: anyShortFormChanged ? "above" : "below",
		groups: groupsOut,
		plainNotes,
		dataLinks,
		tableHeaders: {
			row: c.tableColRow,
			printed: c.tableColPrinted,
			shown: c.tableColShown,
			page: c.tableColPage,
		},
		tableAriaLabel: c.tableAriaLabel,
		affectedUnitsPrefix: c.affectedUnitsPrefix,
	};
}
