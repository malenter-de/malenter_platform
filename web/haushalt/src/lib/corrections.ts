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
	/** The unit the link leads to, so that a cause names only the units it touches. */
	unit?: { slug: string; level: string; key: string | null };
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
export function correctionPageHref(doc: Document, page: number | null): string {
	const base = doc.official_url.split("#")[0];
	return page == null ? base : `${base}#page=${page}`;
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

function correctionFallbackGroupId(doc: Document, entry: Correction): string {
	const keyParts = [
		doc.sha256.slice(0, 8),
		entry.kind,
		entry.unit.slug,
		entry.statement,
		String(entry.part),
		String(entry.page),
		String(entry.row ?? ""),
		String(entry.item ?? ""),
		String(entry.column ?? ""),
		String(entry.fiscal_year ?? ""),
	];
	return `single-${keyParts.join("-")}`;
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

function formatZeroTablePrintedSummary(entry: Correction, year: number, locale: Locale): string {
	const c = copy[locale].corrections;
	const totals = entry.printed_totals;
	if (!totals || totals.length === 0) return c.zeroTablePrintedWhole;
	// Only the totals of the year the page shows: those of another year would mislead.
	const ofYear = totals.filter((t) => t.fiscal_year === year && t.kind !== "commitment");
	const planTotal = ofYear.find((t) => t.kind === "plan") ?? ofYear[0];
	if (!planTotal) return c.zeroTablePrintedWhole;
	const parts: string[] = [];
	if (entry.statement === "result") {
		if (typeof planTotal.income_eur === "number") {
			parts.push(`${c.printedWholeMeasureIncome} ${formatCorrectionEuro(planTotal.income_eur, locale)}`);
		}
		if (typeof planTotal.expenses_eur === "number") {
			parts.push(`${c.printedWholeMeasureExpenses} ${formatCorrectionEuro(planTotal.expenses_eur, locale)}`);
		}
	} else {
		if (typeof planTotal.operating_in_eur === "number") {
			parts.push(formatCorrectionEuro(planTotal.operating_in_eur, locale));
		}
		if (typeof planTotal.operating_out_eur === "number") {
			parts.push(formatCorrectionEuro(planTotal.operating_out_eur, locale));
		}
	}
	if (parts.length === 0) return c.zeroTablePrintedWhole;
	return fill(c.zeroTablePrintedSummary, { summary: parts.join(" / ") });
}

function formatCorrectionEvidenceLabels(
	c: (typeof copy)[Locale]["corrections"],
	correction: Pick<Correction, "page" | "source_line">,
	docAriaLabel: string,
	host: string,
): { pageLabel: string; pageAriaLabel: string } {
	if (correction.page == null && correction.source_line != null) {
		return {
			pageLabel: fill(c.lineLinkText, { line: correction.source_line, host }),
			pageAriaLabel: fill(c.lineLinkAria, {
				line: correction.source_line,
				docLabel: docAriaLabel,
				host,
			}),
		};
	}
	const page = correction.page ?? "";
	return {
		pageLabel: fill(c.pageLinkText, { page, host }),
		pageAriaLabel: fill(c.pageLinkAria, { page, docLabel: docAriaLabel, host }),
	};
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
	const { pageLabel, pageAriaLabel } = formatCorrectionEvidenceLabels(c, correction, docAriaLabel, host);

	const unitContext = options?.includeUnitContext
		? {
				contextUnitName: correction.unit.name.trim(),
				contextUnitLang: dataLang,
				contextStatement: t.statements[correction.statement].trim(),
			}
		: {};

	if (correction.kind === "zero_table") {
		return {
			kind: "zero_table",
			...unitContext,
			beforePage: fill(c.zeroTableBeforePage, { docLabel }),
			pageLabel,
			pageHref,
			pageAriaLabel,
			afterPageBeforeQuote: "",
			afterQuote: c.zeroTableAfterPage,
			...resolvedNote,
		};
	}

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
	const { pageLabel, pageAriaLabel } = formatCorrectionEvidenceLabels(c, correction, docAriaLabel, host);
	return {
		beforePage: fill(c.refileMovedBeforePage, { docLabel }),
		pageLabel,
		pageHref: correctionPageHref(doc, correction.page),
		pageAriaLabel,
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
			unit: unitNode.unit
				? { slug: unitNode.unit.slug, level: unitNode.unit.level, key: unitNode.unit.key }
				: undefined,
		};
	});
}

/** Whether a cause touches the linked unit: as the unit shown, or as the heading a table was printed under. */
function linkBelongsToCause(link: SummaryUnitLink, causes: readonly Correction[]): boolean {
	const unit = link.unit;
	if (!unit) return true;
	return causes.some(
		(corr) =>
			corr.unit.slug === unit.slug || (corr.printed_unit?.level === unit.level && corr.printed_unit.key === unit.key),
	);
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
	domKey?: string;
	year?: number;
	years?: readonly number[];
	docPlanYear?: number;
	docLabel: string;
	title?: string;
	titleLang?: string;
	explanation: string;
	explanationLang?: string;
	impactSuffix?: string;
	unitLinks?: readonly SummaryUnitLink[];
	rows: readonly CorrectionTableRow[];
}

export interface FoldableCorrectionDisclosure {
	summary: string;
	placement: "above" | "below";
	isWholeDiff?: boolean;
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

export interface PageCorrectionSource {
	doc: Document;
	corrections: readonly Correction[];
	year?: number;
	tag?: string;
	unitLinks?: readonly SummaryUnitLink[];
	unitNodes?: Iterable<Node>;
	measures?: readonly MeasureCorrectionImpact[];
	anyShortFormChanged?: boolean;
}

export interface PageCorrectionDisclosures {
	above: FoldableCorrectionDisclosure | null;
	below: FoldableCorrectionDisclosure | null;
	aboveTags: ReadonlySet<string>;
	belowTags: ReadonlySet<string>;
	/** Causes belonging exclusively to one tagged section (e.g. a single unit table) when `exclusiveBelowTagPrefix` is set. */
	belowByTag: ReadonlyMap<string, FoldableCorrectionDisclosure>;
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
	tell: { year: boolean; unit: boolean } = { year: false, unit: false },
	pageYear: number = doc.plan_year,
): CorrectionTableRow {
	const t = copy[locale];
	const c = t.corrections;
	const dataLang = locale === "de" ? undefined : "de";
	const docAriaLabel = formatDocKindYear(doc.kind, doc.plan_year, locale);
	const host = urlHost(doc.official_url);
	const pageHref = correctionPageHref(doc, entry.page);
	const { pageLabel, pageAriaLabel } = formatCorrectionEvidenceLabels(c, entry, docAriaLabel, host);

	if (entry.kind === "zero_table") {
		const statementLabel = t.statements[entry.statement].trim();
		let rowLabel = fill(c.zeroTableTableRow, { statement: statementLabel });
		let rowLabelLang: string | undefined;
		if (tell.unit) {
			rowLabel += ` · ${normalizePrintedLabel(entry.unit.name.trim())}`;
			rowLabelLang = dataLang;
		}
		return {
			kind: "zero_table",
			rowLabel,
			rowLabelLang,
			printedText: formatZeroTablePrintedSummary(entry, pageYear, locale),
			shownText: formatCorrectionEuro(0, locale),
			pageLabel,
			pageHref,
			pageAriaLabel,
		};
	}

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
	if (tell.unit) {
		rowLabel += ` · ${normalizePrintedLabel(entry.unit.name.trim())}`;
		rowLabelLang = dataLang;
	}
	if (tell.year && entry.fiscal_year !== null) rowLabel += ` · ${entry.fiscal_year}`;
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

function uniformAbsoluteDelta(groupId?: string, measures?: readonly MeasureCorrectionImpact[]): number | null {
	if (!measures || measures.length === 0 || !groupId) return null;
	const relevant = measures.filter((m) => m.group_ids.includes(groupId) && m.diff_eur !== 0);
	if (relevant.length === 0) return null;
	const apiDeltas = new Set(relevant.map((m) => Math.abs(m.diff_eur)));
	return apiDeltas.size === 1 ? ([...apiDeltas][0] ?? null) : null;
}

function buildCaveatGroupIdLookup(
	caveats: Caveats | null | undefined,
	extraEntries?: readonly { doc: Document; corrections: readonly Correction[] }[],
): Map<string, string> {
	const map = new Map<string, string>();
	if (caveats) {
		for (const docEntry of caveats.documents) {
			for (const corr of docEntry.corrections ?? []) {
				const gid = corr.group_id?.trim();
				if (gid) map.set(`${docEntry.sha256}\0${correctionIdentityKey(corr)}`, gid);
			}
			for (const group of docEntry.groups ?? []) {
				const gid = group.id?.trim();
				if (!gid) continue;
				for (const corr of group.corrections ?? []) {
					const k = `${docEntry.sha256}\0${correctionIdentityKey(corr)}`;
					if (!map.has(k)) map.set(k, gid);
				}
			}
		}
	}
	if (extraEntries) {
		for (const src of extraEntries) {
			for (const corr of src.corrections) {
				const gid = corr.group_id?.trim();
				if (!gid) continue;
				const k = `${src.doc.sha256}\0${correctionIdentityKey(corr)}`;
				if (!map.has(k)) map.set(k, gid);
			}
		}
	}
	return map;
}

function resolveCanonicalGroupId(doc: Document, entry: Correction, groupIdLookup: ReadonlyMap<string, string>): string {
	const explicit = entry.group_id?.trim();
	if (explicit) return explicit;
	const fromLookup = groupIdLookup.get(`${doc.sha256}\0${correctionIdentityKey(entry)}`);
	if (fromLookup) return fromLookup;
	return correctionFallbackGroupId(doc, entry);
}

function countSentences(text: string, locale: Locale): number {
	return [...new Intl.Segmenter(locale, { granularity: "sentence" }).segment(text.trim())].length;
}

function buildImpactSuffix(
	groupId: string,
	measures: readonly MeasureCorrectionImpact[] | undefined,
	anyShortFormChanged: boolean,
	hasCaveats: boolean,
	locale: Locale,
): string | null {
	const c = copy[locale].corrections;
	if (!measures || measures.length === 0) {
		if (anyShortFormChanged) return c.foldHeadlineChanged;
		return hasCaveats ? c.foldShortFormUnchanged : null;
	}
	// Placement (`anyShortFormChanged`) says nothing about the sentence: a notice below the
	// content, for another year, can still be about a figure whose rounded value changed.
	const relevant = (selectResultHeadlineMeasures(measures) ?? []).filter((m) => m.group_ids.includes(groupId));
	if (relevant.length === 0) {
		return !anyShortFormChanged && hasCaveats ? c.foldShortFormUnchanged : null;
	}
	if (relevant.some((m) => m.changes_short_form)) {
		return c.foldHeadlineChanged;
	}
	return c.foldShortFormUnchanged;
}

const RESULT_HEADLINE_MEASURES: ReadonlySet<CaveatMeasure> = new Set(["income", "expenses", "result"]);

/**
 * Filter a caveat column's measure impacts to the three result-statement headline
 * figures (`income`, `expenses`, `result`), so financial-only short-form changes
 * never promote a result-page disclosure or mark the headline figure as changed.
 */
export function selectResultHeadlineMeasures(
	measures: readonly MeasureCorrectionImpact[] | undefined,
): MeasureCorrectionImpact[] | undefined {
	if (!measures) return undefined;
	return measures.filter((m) => RESULT_HEADLINE_MEASURES.has(m.measure));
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
 * Group corrections by their API-assigned cause (`(doc.sha256, group_id)`)
 * into a single foldable disclosure line carrying "berichtigt" / "corrected".
 * Placed `"above"` only when `anyShortFormChanged` is true, otherwise `"below"`.
 * Pure non-correction `plainNotes` (whole-budget printed-total differences) are
 * marked `isWholeDiff: true` so the component renders them under
 * `data-whole-diff-disclosure` instead of `data-correction-disclosure`.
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

	interface MergedGroupBucket {
		doc: Document;
		gid: string;
		corrections: Correction[];
		seenCorrKeys: Set<string>;
		years: Set<number>;
		unitLinks: SummaryUnitLink[];
		seenLinkHrefs: Set<string>;
		unitNodes: Node[];
	}

	const groupIdLookup = buildCaveatGroupIdLookup(caveats, entries);
	const buckets = new Map<string, MergedGroupBucket>();
	const dataLinks: CorrectionDataLink[] = [];
	const seenDataHrefs = new Set<string>();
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

		for (const entry of item.corrections) {
			const gid = resolveCanonicalGroupId(doc, entry, groupIdLookup);
			const bucketKey = `${doc.sha256}\0${gid}`;
			let bucket = buckets.get(bucketKey);
			if (!bucket) {
				bucket = {
					doc,
					gid,
					corrections: [],
					seenCorrKeys: new Set<string>(),
					years: new Set<number>(),
					unitLinks: [],
					seenLinkHrefs: new Set<string>(),
					unitNodes: [],
				};
				buckets.set(bucketKey, bucket);
			}
			const cKey = correctionIdentityKey(entry);
			if (!bucket.seenCorrKeys.has(cKey)) {
				bucket.seenCorrKeys.add(cKey);
				bucket.corrections.push(entry);
			}
			if (item.year !== undefined) bucket.years.add(item.year);
			for (const link of item.unitLinks ?? []) {
				if (!bucket.seenLinkHrefs.has(link.href)) {
					bucket.seenLinkHrefs.add(link.href);
					bucket.unitLinks.push(link);
				}
			}
			if (item.unitNodes) {
				for (const node of item.unitNodes) bucket.unitNodes.push(node);
			}
		}
	}

	const gidDocCounts = new Map<string, number>();
	for (const bucket of buckets.values()) {
		gidDocCounts.set(bucket.gid, (gidDocCounts.get(bucket.gid) ?? 0) + 1);
	}

	const groupsOut: FoldableCorrectionGroupEntry[] = [];
	for (const bucket of buckets.values()) {
		const { doc, gid, corrections: groupCorrs } = bucket;
		const docCaveat = findCaveatDocument(caveats, doc.sha256);
		const apiGroup = docCaveat?.groups.find((g) => g.id === gid);
		const docLabel = formatDocKindYear(doc.kind, doc.plan_year, locale);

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

		explanation = normalizePrintedLabel(explanation);
		if (title) title = normalizePrintedLabel(title);

		const rawImpactSuffix = buildImpactSuffix(gid, measures, anyShortFormChanged, Boolean(caveats), locale);
		// Three sentences at most: a reason that already fills them keeps the last word,
		// unless the headline does change.
		const hasRoom =
			rawImpactSuffix === copy[locale].corrections.foldHeadlineChanged || countSentences(explanation, locale) < 3;
		const impactSuffix =
			rawImpactSuffix && hasRoom && !explanation.includes(rawImpactSuffix) ? rawImpactSuffix : undefined;

		const unitNodesArg = bucket.unitNodes.length > 0 ? bucket.unitNodes : undefined;
		// The same row of several years or units would stand there several times without a difference.
		const amends = groupCorrs.filter((corr) => corr.kind === "amend");
		const tell = {
			year: new Set(amends.map((corr) => corr.fiscal_year)).size > 1,
			unit: new Set(amends.map((corr) => corr.unit.slug)).size > 1,
		};
		const pageYear = bucket.years.size === 1 ? [...bucket.years][0] : undefined;
		const rows = groupCorrs.map((corr) => formatCorrectionTableRow(corr, doc, locale, unitNodesArg, tell, pageYear));
		const unitLinks = bucket.unitLinks.filter((link) => linkBelongsToCause(link, groupCorrs));
		const sortedYears = [...bucket.years].sort((a, b) => a - b);
		const domKey = (gidDocCounts.get(gid) ?? 1) > 1 ? `${doc.sha256.slice(0, 8)}:${gid}` : gid;

		groupsOut.push({
			id: gid,
			domKey,
			year: sortedYears.length === 1 ? sortedYears[0] : undefined,
			years: sortedYears.length > 0 ? sortedYears : undefined,
			docPlanYear: doc.plan_year,
			docLabel,
			title,
			titleLang,
			explanation,
			explanationLang,
			impactSuffix,
			unitLinks: unitLinks.length > 0 ? unitLinks : undefined,
			rows,
		});
	}

	if (groupsOut.length === 0 && plainNotes.length === 0) return null;

	const isWholeDiff = groupsOut.length === 0 && plainNotes.length > 0;
	let summary: string;
	if (summaryOverride) {
		summary = summaryOverride;
	} else if (isWholeDiff) {
		summary = c.foldWholeDiffSummary;
	} else if (yearsSeen.size > 1) {
		const sortedYears = [...yearsSeen].sort((a, b) => a - b);
		summary = fill(c.foldYearsSummary, { years: sortedYears.join(", ") });
	} else {
		const primaryDoc = docsSeen[0];
		const docShort = primaryDoc ? docShortWord(primaryDoc.kind, locale) : c.docShortPlan;
		const count = groupsOut.reduce((sum, group) => sum + group.rows.length, 0);
		if (groupsOut.length === 1) {
			const soleCorrs = [...buckets.values()][0]?.corrections ?? [];
			const allRefile = soleCorrs.length > 0 && soleCorrs.every((corr) => corr.kind === "refile");
			const allZeroTable = soleCorrs.length > 0 && soleCorrs.every((corr) => corr.kind === "zero_table");
			const delta = uniformAbsoluteDelta(groupsOut[0].id, measures);
			if (allRefile) {
				summary = fill(soleCorrs.length === 1 ? c.foldRefileOne : c.foldRefileMany, { docShort });
			} else if (allZeroTable) {
				summary = fill(soleCorrs.length === 1 ? c.foldZeroTableOne : c.foldZeroTableMany, {
					count: soleCorrs.length,
					docShort,
				});
			} else if (delta !== null) {
				summary = fill(count === 1 ? c.foldAmendOneWithDelta : c.foldManyWithDelta, {
					count,
					docShort,
					delta: formatCorrectionEuro(delta, locale),
				});
			} else {
				summary = fill(count === 1 ? c.foldAmendOne : c.foldMany, { count, docShort });
			}
		} else {
			summary = fill(c.foldMany, { count, docShort });
		}
	}

	return {
		summary,
		placement: anyShortFormChanged ? "above" : "below",
		isWholeDiff: isWholeDiff || undefined,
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

/**
 * Collect every correction on a page once by `(doc.sha256, group_id)` and split
 * into at most one `"above"` disclosure (for causes whose headline short form
 * changed) and at most one `"below"` disclosure (for all remaining causes).
 * Every cause appears at most once across the entire page and always carries
 * its full 4-column table with PDF `#page=` links.
 */
export function collectPageCorrections(params: {
	sources: readonly PageCorrectionSource[];
	caveats?: Caveats | null;
	exclusiveBelowTagPrefix?: string;
	locale: Locale;
}): PageCorrectionDisclosures {
	const { sources, caveats, exclusiveBelowTagPrefix, locale } = params;

	interface PageCauseBucket {
		doc: Document;
		gid: string;
		corrections: Correction[];
		seenCorrKeys: Set<string>;
		years: Set<number>;
		tags: Set<string>;
		unitLinks: SummaryUnitLink[];
		seenLinkHrefs: Set<string>;
		unitNodes: Node[];
		measures: MeasureCorrectionImpact[];
		seenMeasureKeys: Set<string>;
		promoteAbove: boolean;
	}

	const groupIdLookup = buildCaveatGroupIdLookup(caveats, sources);
	const buckets = new Map<string, PageCauseBucket>();

	for (const source of sources) {
		if (source.corrections.length === 0) continue;
		const srcMeasures = source.measures ?? [];
		for (const corr of source.corrections) {
			const gid = resolveCanonicalGroupId(source.doc, corr, groupIdLookup);
			const key = `${source.doc.sha256}\0${gid}`;
			let bucket = buckets.get(key);
			if (!bucket) {
				bucket = {
					doc: source.doc,
					gid,
					corrections: [],
					seenCorrKeys: new Set<string>(),
					years: new Set<number>(),
					tags: new Set<string>(),
					unitLinks: [],
					seenLinkHrefs: new Set<string>(),
					unitNodes: [],
					measures: [],
					seenMeasureKeys: new Set<string>(),
					promoteAbove: false,
				};
				buckets.set(key, bucket);
			}
			const cKey = correctionIdentityKey(corr);
			if (!bucket.seenCorrKeys.has(cKey)) {
				bucket.seenCorrKeys.add(cKey);
				bucket.corrections.push(corr);
			}
			if (source.year !== undefined) bucket.years.add(source.year);
			if (source.tag) bucket.tags.add(source.tag);
			for (const link of source.unitLinks ?? []) {
				if (!bucket.seenLinkHrefs.has(link.href)) {
					bucket.seenLinkHrefs.add(link.href);
					bucket.unitLinks.push(link);
				}
			}
			if (source.unitNodes) {
				for (const node of source.unitNodes) bucket.unitNodes.push(node);
			}

			const relevantMeasures = srcMeasures.filter((m) => m.group_ids.includes(gid));
			for (const m of relevantMeasures) {
				const mKey = `${m.measure}\0${m.printed_eur}\0${m.shown_eur}\0${m.diff_eur}\0${m.changes_short_form}\0${m.group_ids.join(",")}`;
				if (!bucket.seenMeasureKeys.has(mKey)) {
					bucket.seenMeasureKeys.add(mKey);
					bucket.measures.push(m);
				}
			}

			if (source.anyShortFormChanged) {
				if (relevantMeasures.length > 0) {
					if (relevantMeasures.some((m) => m.changes_short_form)) {
						bucket.promoteAbove = true;
					}
				} else if (srcMeasures.length === 0) {
					bucket.promoteAbove = true;
				}
			}
		}
	}

	const aboveBuckets: PageCauseBucket[] = [];
	const belowBucketsRaw: PageCauseBucket[] = [];
	const aboveCorrKeys = new Set<string>();
	for (const bucket of buckets.values()) {
		if (bucket.promoteAbove) {
			aboveBuckets.push(bucket);
			for (const cKey of bucket.seenCorrKeys) {
				aboveCorrKeys.add(`${bucket.doc.sha256}\0${cKey}`);
			}
		} else {
			belowBucketsRaw.push(bucket);
		}
	}

	// Second defense: never repeat a correction row in `below` that already appears in `above`.
	const belowBuckets: PageCauseBucket[] = [];
	for (const bucket of belowBucketsRaw) {
		const remaining = bucket.corrections.filter(
			(corr) => !aboveCorrKeys.has(`${bucket.doc.sha256}\0${correctionIdentityKey(corr)}`),
		);
		if (remaining.length > 0) {
			belowBuckets.push({ ...bucket, corrections: remaining });
		}
	}

	const aboveTags = new Set<string>();
	for (const b of aboveBuckets) {
		for (const tag of b.tags) aboveTags.add(tag);
	}

	const pageBelowBuckets: PageCauseBucket[] = [];
	const exclusiveBucketsByTag = new Map<string, PageCauseBucket[]>();
	for (const b of belowBuckets) {
		if (exclusiveBelowTagPrefix && b.tags.size === 1) {
			const soleTag = [...b.tags][0];
			if (soleTag.startsWith(exclusiveBelowTagPrefix)) {
				const list = exclusiveBucketsByTag.get(soleTag) ?? [];
				list.push(b);
				exclusiveBucketsByTag.set(soleTag, list);
				continue;
			}
		}
		pageBelowBuckets.push(b);
	}

	const belowTags = new Set<string>();
	for (const b of pageBelowBuckets) {
		for (const tag of b.tags) belowTags.add(tag);
	}

	const buildHalf = (half: PageCauseBucket[], isAbove: boolean): FoldableCorrectionDisclosure | null => {
		if (half.length === 0) return null;
		const entries: {
			doc: Document;
			corrections: readonly Correction[];
			year?: number;
			unitLinks?: readonly SummaryUnitLink[];
			unitNodes?: Iterable<Node>;
		}[] = [];
		const measures: MeasureCorrectionImpact[] = [];
		for (const bucket of half) {
			measures.push(...bucket.measures);
			const sortedYears = [...bucket.years].sort((a, b) => a - b);
			if (sortedYears.length <= 1) {
				entries.push({
					doc: bucket.doc,
					corrections: bucket.corrections,
					year: sortedYears[0],
					unitLinks: bucket.unitLinks,
					unitNodes: bucket.unitNodes,
				});
			} else {
				for (const y of sortedYears) {
					entries.push({
						doc: bucket.doc,
						corrections: bucket.corrections,
						year: y,
						unitLinks: bucket.unitLinks,
						unitNodes: bucket.unitNodes,
					});
				}
			}
		}
		return buildFoldableCorrectionDisclosure({
			entries,
			caveats,
			measures: measures.length > 0 ? measures : undefined,
			anyShortFormChanged: isAbove,
			locale,
		});
	};

	const above = buildHalf(aboveBuckets, true);
	const below = buildHalf(pageBelowBuckets, false);
	const belowByTag = new Map<string, FoldableCorrectionDisclosure>();
	for (const [tag, tagBuckets] of exclusiveBucketsByTag) {
		const disc = buildHalf(tagBuckets, false);
		if (disc) belowByTag.set(tag, disc);
	}

	// Ensure domKeys across above, below, and belowByTag never collide when distinct documents share a group id.
	const seenDomKeys = new Set<string>();
	const registerDomKeys = (disc: FoldableCorrectionDisclosure | null, prefix: string) => {
		if (!disc) return;
		for (const g of disc.groups) {
			const k = g.domKey ?? g.id;
			if (seenDomKeys.has(k)) {
				const unique = `${prefix}:${k}`;
				(g as { domKey?: string }).domKey = unique;
				seenDomKeys.add(unique);
			} else {
				seenDomKeys.add(k);
			}
		}
	};
	registerDomKeys(above, "above");
	registerDomKeys(below, "below");
	for (const [tag, disc] of belowByTag) {
		registerDomKeys(disc, tag);
	}

	return { above, below, aboveTags, belowTags, belowByTag };
}
