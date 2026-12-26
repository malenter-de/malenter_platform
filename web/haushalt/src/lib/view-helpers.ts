// Presentation helpers shared by Astro views and CSV endpoints: prepare props
// for LevelExplorer, format page ranges, build column headers and breadcrumb
// trails. Pure transformation only; touches no filesystem or network.

import type { CompareCell, CompareRow } from "../components/CompareTable.svelte";
import type {
	ExplorerOtherSliceGroup,
	ExplorerRow,
	ExplorerSegment,
	OuterRingProps,
	RingCentreSecondary,
} from "../components/LevelExplorer.svelte";
import type { FigureMode } from "../copy/explain-de.ts";
import { copy } from "../copy/index.ts";

import type { AreaEnglishNames, LevelPlainNames } from "./instance-config.ts";
import { resolveAreaEnglishName } from "./instance-config.ts";
import type { TermTextSegment } from "./terms.ts";
import { annotateTextWithTerms, createSectionTermTracker, type SectionTermTracker } from "./terms.ts";

export interface ResultBridgeLine {
	amount: number;
	shortText: string;
	exactText: string;
}

export interface TotalsStripItem {
	kind: "income" | "expenses" | "result";
	label: string;
	labelSegments?: TermTextSegment[];
	amountShort: string | null;
	amountExact: string | null;
	missingLabel: string;
	/** Word naming the sign of the result ("Überschuss" / "Fehlbetrag" / "ausgeglichen"). */
	resultWord?: string | null;
	resultWordSegments?: TermTextSegment[];
	/** Short supplement label when an applied supplementary budget sets this figure (e.g. "inkl. 1. Nachtrag"). */
	supplementTag?: string | null;
	supplementTagSegments?: TermTextSegment[];
	/** Original first-decided amount before the supplementary budget (e.g. "ursprünglich −2.695.800 €"). */
	originalLabel?: string | null;
	/** Exact tooltip text for the original amount. */
	originalExact?: string | null;
	/** Per-resident figure shown below the main amount when >= 1 EUR per resident. */
	perCapita?: {
		roundedLabel: string;
		exactLabel: string;
	} | null;
	/** Quiet bridging line below the result when income minus expenses differs from result (M4). */
	bridge?: ResultBridgeLine | null;
	/** Marks the headline expenses figure for automated checks. */
	isHeadline?: boolean;
}

export interface TrailStep {
	label: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	ariaLabel?: string;
	href: string;
}

export interface TermNoteItem {
	id: string;
	term: string;
	definition: string;
	href: string;
}

import type { Locale } from "../i18n/locales.ts";
import {
	dataDocumentRoute,
	type GlossaryTermId,
	glossaryAnchor,
	lensRoute,
	overviewYearsCsvFileName,
	routes,
	tableCsvDataHref,
	unitRoute,
	type YearViewMode,
	yearRoute,
} from "../i18n/routes.ts";
import type {
	Budget,
	Caveats,
	Column,
	Document,
	DocumentHeldBackSummary,
	KindFigures,
	LensId,
	Node,
	NodeKind,
	NodeRef,
	NodeSeries,
	NodeSeriesYear,
	Population,
	ReplacedResultFigures,
	Role,
	Table,
} from "./api/index.ts";
import {
	type ChartSlot,
	type ColumnRef,
	type CsvHeaders,
	computeOuterRingContext,
	countIndividualByAmounts,
	type DeptRedirectContext,
	getChildTargetHref,
	getColumnExpenses,
	getNavigableYears,
	getSingleUnassignedChild,
	groupLevelChildren,
	hasAccountsResult,
	hasChildren,
	type LensIndex,
	type OverviewYearCsvRow,
	PICTURE_ANCHOR,
	resolveDepartmentUnitRedirectSlug,
	serializeOverviewYearsCsv,
} from "./budget.ts";
import { MAX_SHADED_SEGMENTS, nodeColour, type ShadeStep, shadeForRank } from "./colours.ts";
import {
	findCaveatAccounts,
	findCaveatSeriesNode,
	findCaveatSeriesPoint,
	type PageCorrectionSource,
} from "./corrections.ts";
import { explainNode } from "./explain.ts";
import {
	formatDate,
	formatEuroExact,
	formatEuroShort,
	formatInteger,
	formatOrdinal,
	formatPartShare,
	formatSignedChange,
	formatSignedChangeExact,
	formatSignedShareRounded,
} from "./format.ts";
import { findDocumentHeldBack, heldBackBreakdownFromSummary } from "./held-back.ts";
import { formatNodeIdentifier } from "./page-meta.ts";
import {
	buildPerCapitaMultiYearNote,
	computePerCapitaAmount,
	computePerCapitaCsvEur,
	formatPerCapitaBelowThreshold,
	type PerCapitaAmount,
	type PerCapitaNoteProps,
	type ResolvedDenominator,
	resolvePopulationDenominator,
} from "./population.ts";
import { buildRingAnswerSentence, type RingAnswerSentence } from "./ring-answer.ts";
import { everydayKindName, requireRowBlock } from "./row-blocks.ts";
import { sumSentence } from "./sum-sentence.ts";
import { fill, INLINE_SEP, normalizePrintedLabel } from "./text.ts";

export interface TotalsStripModel {
	ariaLabel: string;
	items: TotalsStripItem[];
}

/**
 * Build the quiet bridging line below the result total on area, group and unit
 * pages whenever `income - expenses` differs from the printed `result` (M4).
 * Names only the non-ordinary parts (internal charges, interest) that the plan
 * actually prints as non-zero. Returns null when the result matches
 * `income - expenses` (or differs only by tiny rounding with zero printed
 * non-ordinary rows).
 */
export function buildResultBridgeLine(params: {
	income: number | null;
	expenses: number | null;
	result: number | null;
	kinds?: readonly KindFigures[] | null;
	colIdx: number;
	locale: Locale;
}): ResultBridgeLine | null {
	const { income, expenses, result, kinds, colIdx, locale } = params;
	if (income === null || expenses === null || result === null) return null;
	const diff = result - (income - expenses);
	if (diff === 0) return null;

	const ts = copy[locale].totalsStrip;
	let internalSum = 0;
	let financialSum = 0;

	if (kinds && kinds.length > 0 && colIdx >= 0) {
		for (const kind of kinds) {
			const val = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
			if (val === null) continue;
			const block = requireRowBlock(kind, `kind row ${kind.row}`);
			if (block === "internal") {
				internalSum += kind.sign * val;
			} else if (block === "financial") {
				financialSum += kind.sign * val;
			}
		}
	}

	// Rounding dust (<= 4 €) with no printed non-zero internal or financial rows: no bridging line.
	if (internalSum === 0 && financialSum === 0 && Math.abs(diff) <= 4) {
		return null;
	}

	let tpl: string;
	if (internalSum !== 0 && financialSum !== 0) {
		tpl = ts.bridgeBoth;
	} else if (internalSum !== 0) {
		tpl = ts.bridgeInternal;
	} else if (financialSum !== 0) {
		tpl = ts.bridgeInterest;
	} else {
		tpl = ts.bridgeOther;
	}

	return {
		amount: diff,
		shortText: fill(tpl, { amount: formatSignedChange(diff, locale) }),
		exactText: fill(tpl, { amount: formatSignedChangeExact(diff, locale) }),
	};
}

/** Build the three totals-strip items (income, expenses, result with year, basis, word and optional per-resident line). */
export function buildTotalsStripItems(params: {
	income: number | null;
	expenses: number | null;
	result: number | null;
	fiscalYear: number;
	isActual: boolean;
	/** True when the actual figures come from a budget plan's preliminary result column rather than annual accounts. */
	isProvisional?: boolean;
	locale: Locale;
	incomePerCapita?: PerCapitaAmount | null;
	expensesPerCapita?: PerCapitaAmount | null;
	resultPerCapita?: PerCapitaAmount | null;
	resultBridge?: ResultBridgeLine | null;
	termTracker?: SectionTermTracker;
	/** Applied supplement number when the active plan carries a supplementary budget (for "inkl. 1. Nachtrag"). */
	supplementNumber?: number | null;
	/** Replaced original totals when a supplementary budget changed this strip's figures. */
	replaced?: ReplacedResultFigures | null;
}): TotalsStripModel {
	const {
		income,
		expenses,
		result,
		fiscalYear,
		isActual,
		isProvisional = false,
		locale,
		incomePerCapita,
		expensesPerCapita,
		resultPerCapita,
		resultBridge,
		termTracker,
		supplementNumber,
		replaced,
	} = params;
	const t = copy[locale];
	const ts = t.totalsStrip;
	const missing = t.lensView.notReported;
	const basis = !isActual ? ts.basisPlanned : isProvisional ? ts.basisProvisional : ts.basisActual;
	const slots = { year: fiscalYear, basis };
	const resultWord =
		result === null ? null : result > 0 ? ts.resultSurplus : result < 0 ? ts.resultDeficit : ts.resultBalanced;

	const origFor = (cur: number | null, old: number | null | undefined, signed: boolean) => {
		if (!replaced || old === undefined || old === null || old === cur) return null;
		const exactAmt = signed ? formatSignedChangeExact(old, locale) : formatEuroExact(old, locale);
		const text = fill(t.supplements.originally, { amount: exactAmt });
		return { label: text, exact: text };
	};
	const incOrig = !isActual ? origFor(income, replaced?.income, false) : null;
	const expOrig = !isActual ? origFor(expenses, replaced?.expenses, false) : null;
	const resOrig = !isActual ? origFor(result, replaced?.result, true) : null;
	const effectiveSuppNum = !isActual && replaced ? (replaced.supplement ?? supplementNumber ?? null) : null;
	const suppTag =
		effectiveSuppNum !== null && effectiveSuppNum >= 1
			? fill(t.supplements.shortTag, { ordinal: formatOrdinal(effectiveSuppNum, locale) })
			: null;

	const incomeLabel = fill(ts.incomeLabel, slots);
	const expensesLabel = fill(ts.expensesLabel, slots);
	const resultLabel = fill(ts.resultLabel, slots);

	const annotateSupp = (tag: string | null) =>
		tag && termTracker ? annotateTextWithTerms(tag, termTracker) : undefined;

	return {
		ariaLabel: fill(ts.ariaLabel, slots),
		items: [
			{
				kind: "income",
				label: incomeLabel,
				labelSegments: termTracker ? annotateTextWithTerms(incomeLabel, termTracker) : undefined,
				amountShort: income !== null ? formatEuroShort(income, locale) : null,
				amountExact: income !== null ? formatEuroExact(income, locale) : null,
				missingLabel: missing,
				supplementTag: incOrig ? suppTag : null,
				supplementTagSegments: annotateSupp(incOrig ? suppTag : null),
				originalLabel: incOrig?.label ?? null,
				originalExact: incOrig?.exact ?? null,
				perCapita: incomePerCapita
					? { roundedLabel: incomePerCapita.roundedLabel, exactLabel: incomePerCapita.exactLabel }
					: null,
			},
			{
				kind: "expenses",
				label: expensesLabel,
				labelSegments: termTracker ? annotateTextWithTerms(expensesLabel, termTracker) : undefined,
				amountShort: expenses !== null ? formatEuroShort(expenses, locale) : null,
				amountExact: expenses !== null ? formatEuroExact(expenses, locale) : null,
				missingLabel: missing,
				supplementTag: expOrig ? suppTag : null,
				supplementTagSegments: annotateSupp(expOrig ? suppTag : null),
				originalLabel: expOrig?.label ?? null,
				originalExact: expOrig?.exact ?? null,
				perCapita: expensesPerCapita
					? { roundedLabel: expensesPerCapita.roundedLabel, exactLabel: expensesPerCapita.exactLabel }
					: null,
				isHeadline: expenses !== null,
			},
			{
				kind: "result",
				label: resultLabel,
				labelSegments: termTracker ? annotateTextWithTerms(resultLabel, termTracker) : undefined,
				amountShort: result !== null ? formatSignedChange(result, locale) : null,
				amountExact: result !== null ? formatSignedChangeExact(result, locale) : null,
				missingLabel: missing,
				resultWord,
				resultWordSegments: termTracker && resultWord ? annotateTextWithTerms(resultWord, termTracker) : undefined,
				supplementTag: resOrig ? suppTag : null,
				supplementTagSegments: annotateSupp(resOrig ? suppTag : null),
				originalLabel: resOrig?.label ?? null,
				originalExact: resOrig?.exact ?? null,
				perCapita: resultPerCapita
					? { roundedLabel: resultPerCapita.roundedLabel, exactLabel: resultPerCapita.exactLabel }
					: null,
				bridge: resultBridge ?? null,
			},
		],
	};
}

export interface UnitEyebrowParts {
	kind: string;
	kindLang?: string;
	inAreaBefore?: string;
	area?: string;
	areaLang?: string;
	areaPrinted?: string;
	areaPrintedLang?: string;
	inAreaAfter?: string;
}

/**
 * Format a unit's eyebrow in plain words only ("Produkt im Bereich Schule und Kultur"),
 * without technical key or framework code (those move to SourceNotice).
 */
export function buildUnitEyebrow(
	unitLevel: string,
	taskTrail: readonly NodeRef[],
	locale: Locale,
	index?: LensIndex | null,
	areasEn?: AreaEnglishNames | null,
	levelNames?: LevelPlainNames | null,
): UnitEyebrowParts {
	const t = copy[locale].unitView;
	const mappedKind = levelNames?.[unitLevel];
	const kind = mappedKind ?? unitLevel;
	const kindLang = mappedKind || locale === "de" ? undefined : "de";
	const areaRef = taskTrail.find((step) => step.kind === "area");
	if (!areaRef) {
		return { kind, kindLang };
	}
	const areaDisp = displayNodeLabel(areaRef, locale, index, areasEn);
	const [beforeKind, afterKind = ""] = t.eyebrowInArea.split("{kind}");
	const [inAreaBeforeRaw, inAreaAfter = ""] = afterKind.split("{area}");
	const inAreaBefore = `${beforeKind}${inAreaBeforeRaw}`;
	return {
		kind,
		kindLang,
		inAreaBefore,
		area: areaDisp.baseLabel ?? areaDisp.label,
		areaLang: areaDisp.baseLabel ? areaDisp.baseLabelLang : areaDisp.labelLang,
		areaPrinted: areaDisp.note,
		areaPrintedLang: areaDisp.noteLang,
		inAreaAfter,
	};
}

export type UnitShareSentenceKind = "nested" | "top" | "none";

/**
 * Decide which share sentence a unit page should print (M8):
 * - Omit tautological "100 %" of the whole budget (`"none"`).
 * - Omit the parent-share clause only when there is no parent or the unit
 *   accounts for ~100.0 % of its parent (`"top"` instead of `"nested"`).
 *   A unit sharing its parent's name while representing < 100 % of that
 *   parent still reports its real share of the parent (`"nested"`).
 */
export function resolveUnitShareSentenceKind(params: {
	unitName: string;
	parentLabel: string | null;
	shareOfParent: number;
	shareOfWhole: number;
}): UnitShareSentenceKind {
	const { parentLabel, shareOfParent, shareOfWhole } = params;
	if (shareOfWhole >= 0.9995) {
		return "none";
	}
	if (parentLabel !== null && shareOfParent < 0.9995) {
		return "nested";
	}
	return "top";
}

export interface DisplayedNodeLabel {
	/** Full display label (e.g. "Schools and culture (Schule und Kultur)" or "Allgemeine Finanzwirtschaft (im Plan ohne Zuordnung)"). */
	label: string;
	/** Language tag when rendered as a single string ("de" for printed German names on English pages). */
	labelLang?: string;
	/** Leading label before a parenthetical note (e.g. English area name or sole unassigned child name). */
	baseLabel?: string;
	/** Language tag for `baseLabel` (undefined for English area name; "de" for German child name on EN pages). */
	baseLabelLang?: string;
	/** Parenthetical text without brackets (e.g. German area name on EN pages, or "im Plan ohne Zuordnung"). */
	note?: string;
	/** Language tag for `note` ("de" when `note` holds the German original on English pages). */
	noteLang?: string;
}

/**
 * Resolve the display label and optional `lang` tag for a node.
 * On English pages, top-level product areas configured in `[framework.areas_en]`
 * show `"English name (German original)"`; every other official printed name
 * stays German (`lang="de"` on English pages), whereas the synthetic `unassigned`
 * bucket translates into the page language (Req 8).
 * When `index` is provided and an `unassigned` bucket holds strictly one child,
 * show the child's name with "(im Plan ohne Zuordnung)" / "(unassigned in plan)".
 */
export function displayNodeLabel(
	node: { id?: string; kind: NodeKind; code?: string | null; label: string },
	locale: Locale,
	index?: LensIndex | null,
	areasEn?: AreaEnglishNames | null,
): DisplayedNodeLabel {
	if (node.kind === "unassigned" && index && node.id) {
		const soleChild = getSingleUnassignedChild(index, { id: node.id, kind: node.kind });
		if (soleChild) {
			const note = copy[locale].lensView.unassignedSingleNote;
			const baseLabelLang = locale === "de" ? undefined : "de";
			const childLabel = normalizePrintedLabel(soleChild.label);
			return {
				label: `${childLabel} (${note})`,
				labelLang: baseLabelLang,
				baseLabel: childLabel,
				baseLabelLang,
				note,
			};
		}
	}
	if (node.kind === "unassigned" && locale !== "de") {
		return { label: copy[locale].nodeKinds.unassigned, labelLang: undefined };
	}
	const printed = normalizePrintedLabel(node.label);
	if (locale === "en" && node.kind === "area") {
		const englishName = resolveAreaEnglishName(node, areasEn);
		if (englishName) {
			return {
				label: `${englishName} (${printed})`,
				labelLang: undefined,
				baseLabel: englishName,
				baseLabelLang: undefined,
				note: printed,
				noteLang: "de",
			};
		}
	}
	return { label: printed, labelLang: locale === "de" ? undefined : "de" };
}

/** Map a budget column role to its corresponding glossary term id, or null if none applies. */
export function roleToGlossaryId(role: Role): GlossaryTermId | null {
	switch (role) {
		case "actual":
			return "ist-ergebnis";
		case "previous_plan":
		case "plan":
		case "updated_plan":
			return "ansatz";
		case "planning":
			return "finanzplanung";
		case "commitment":
			return "verpflichtungsermaechtigung";
		case "carryover":
			return null;
	}
}

/** Collect unique glossary term ids for a list of column roles, preserving first-seen order. */
export function collectRoleGlossaryIds(roles: readonly Role[]): GlossaryTermId[] {
	const seen = new Set<GlossaryTermId>();
	const ids: GlossaryTermId[] = [];
	for (const role of roles) {
		const id = roleToGlossaryId(role);
		if (id !== null && !seen.has(id)) {
			seen.add(id);
			ids.push(id);
		}
	}
	return ids;
}

function documentKindSortRank(kind: string): number {
	if (kind === "budget_plan") return 0;
	if (kind === "supplementary_budget" || kind === "supplement") return 1;
	if (kind === "annual_accounts") return 2;
	return 3;
}

/**
 * Sort official source documents for /daten/ (/en/data/):
 * year descending, and within a year budget plan (and supplement in order) before annual accounts.
 */
export function sortDocumentsForDisplay<
	T extends { kind: string; plan_year: number; title: string; sha256: string; supplement?: number | null },
>(documents: readonly T[]): T[] {
	return [...documents].sort(
		(a, b) =>
			b.plan_year - a.plan_year ||
			documentKindSortRank(a.kind) - documentKindSortRank(b.kind) ||
			(a.supplement ?? 0) - (b.supplement ?? 0) ||
			a.title.localeCompare(b.title, "de-DE") ||
			a.sha256.localeCompare(b.sha256),
	);
}

/** Resolve glossary term ids into pre-formatted TermNoteItems (one sentence + glossary anchor link). */
export function buildTermNotes(ids: readonly GlossaryTermId[], locale: Locale): TermNoteItem[] {
	const entries = new Map(copy[locale].pages.glossary.terms.map((entry) => [entry.id, entry]));
	const seen = new Set<GlossaryTermId>();
	const items: TermNoteItem[] = [];
	for (const id of ids) {
		if (seen.has(id)) continue;
		seen.add(id);
		const entry = entries.get(id);
		if (!entry) continue;
		items.push({
			id: entry.id,
			term: entry.term,
			definition: entry.definition,
			href: glossaryAnchor(locale, entry.id),
		});
	}
	return items;
}

/** Format a list of PDF page numbers into a concise locale string, ignoring null/non-positive entries. */
export function formatPages(pages: readonly (number | null | undefined)[], locale: Locale): string {
	const t = copy[locale];
	const unique = [...new Set(pages.filter((p): p is number => typeof p === "number" && p > 0))].sort((a, b) => a - b);
	if (unique.length === 0) return "";
	if (unique.length === 1) {
		return fill(t.source.pagesSingle, { page: unique[0] });
	}
	const isContiguous = unique.every((page, idx) => idx === 0 || page === unique[idx - 1] + 1);
	if (isContiguous) {
		return fill(t.source.pagesRange, { from: unique[0], to: unique[unique.length - 1] });
	}
	return fill(t.source.pagesList, { pages: unique.join(", ") });
}

/** Format a table column header string for CSV export. */
export function formatColumnHeading(col: Column, locale: Locale): string {
	const roleLabel = copy[locale].roles[col.role];
	return col.fiscal_year === null ? roleLabel : `${roleLabel} ${col.fiscal_year}`;
}

/** Build localized CSV headers for a budget table. */
export function buildCsvHeaders(table: Table, locale: Locale): CsvHeaders {
	const t = copy[locale];
	return {
		row: t.unitView.tableRowHeader,
		item: t.unitView.tableItemHeader,
		groups: t.unitView.tableGroupsHeader,
		label: t.unitView.tableLabelHeader,
		page: t.unitView.tablePageHeader,
		columns: table.columns.map((col) => formatColumnHeading(col, locale)),
	};
}

/** Build breadcrumb TrailSteps for a lens node page: Start (/) -> Year (/{year}/) -> [By department ->] nodes. */
export function buildLensTrail(
	trailNodes: readonly Node[],
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	view: YearViewMode = "default",
	index?: LensIndex | null,
	areasEn?: AreaEnglishNames | null,
	deptRedirect?: DeptRedirectContext,
): TrailStep[] {
	const t = copy[locale];
	const steps: TrailStep[] = [
		{
			label: t.nav.home,
			href: routes.home[locale],
		},
		{
			label: String(fiscalYear),
			href: yearRoute(locale, fiscalYear, view),
		},
	];
	if (lens === "department") {
		steps.push({
			label: t.lenses.department.name,
			href: lensRoute(locale, fiscalYear, "department", undefined, view),
		});
	}
	for (const node of trailNodes) {
		if (node.kind === "root") continue;
		const disp = displayNodeLabel(node, locale, index, areasEn);
		const redirectSlug =
			lens === "department" && index
				? resolveDepartmentUnitRedirectSlug(node, index, deptRedirect?.taskIndex, deptRedirect?.col)
				: null;
		steps.push({
			label: disp.baseLabel ?? disp.label,
			labelLang: disp.baseLabel ? disp.baseLabelLang : disp.labelLang,
			printedLabel: disp.note,
			printedLabelLang: disp.noteLang,
			href: redirectSlug
				? unitRoute(locale, fiscalYear, redirectSlug, view)
				: lensRoute(locale, fiscalYear, lens, node.id, view),
		});
	}
	return steps;
}

/** Build breadcrumb TrailSteps for one lens trail on a unit detail page: Start (/) -> Year -> [By department ->] path -> unit. */
export function buildUnitTrail(
	trailRefs: readonly NodeRef[],
	index: LensIndex,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	unitSlug: string,
	view: YearViewMode = "default",
	areasEn?: AreaEnglishNames | null,
	deptRedirect?: DeptRedirectContext,
): TrailStep[] {
	const t = copy[locale];
	const steps: TrailStep[] = [
		{
			label: t.nav.home,
			href: routes.home[locale],
		},
		{
			label: String(fiscalYear),
			href: yearRoute(locale, fiscalYear, view),
		},
	];
	if (lens === "department") {
		steps.push({
			label: t.lenses.department.name,
			href: lensRoute(locale, fiscalYear, "department", undefined, view),
		});
	}
	for (let idx = 0; idx < trailRefs.length; idx++) {
		const step = trailRefs[idx];
		if (step.kind === "root") continue;
		const isLast = idx === trailRefs.length - 1;
		// When an unassigned bucket holds strictly one child and that child is the next step,
		// skip the redundant bucket so the breadcrumb and mobile parent link go straight to the
		// real parent level instead of bouncing back to a bucket whose H1 is the unit's own name.
		if (!isLast && getSingleUnassignedChild(index, step)?.id === trailRefs[idx + 1]?.id) {
			continue;
		}
		const disp = displayNodeLabel(step, locale, index, areasEn);
		if (isLast) {
			steps.push({
				label: disp.baseLabel ?? disp.label,
				labelLang: disp.baseLabel ? disp.baseLabelLang : disp.labelLang,
				printedLabel: disp.note,
				printedLabelLang: disp.noteLang,
				href: unitRoute(locale, fiscalYear, unitSlug, view),
			});
		} else {
			const stepNode = index.byId.get(step.id);
			const redirectSlug =
				lens === "department" && stepNode
					? resolveDepartmentUnitRedirectSlug(stepNode, index, deptRedirect?.taskIndex, deptRedirect?.col)
					: null;
			const href = redirectSlug
				? unitRoute(locale, fiscalYear, redirectSlug, view)
				: hasChildren(index, step.id)
					? lensRoute(locale, fiscalYear, lens, step.id, view)
					: lensRoute(locale, fiscalYear, lens, undefined, view);
			steps.push({
				label: disp.baseLabel ?? disp.label,
				labelLang: disp.baseLabel ? disp.baseLabelLang : disp.labelLang,
				printedLabel: disp.note,
				printedLabelLang: disp.noteLang,
				ariaLabel: `${disp.label} (${t.lenses[lens].name})`,
				href,
			});
		}
	}
	return steps;
}

export const RING_SHORT_LABEL_MAX_CHARS = 52;
const TYPO_MINUS = "\u2212";
const TRAILING_STOP_WORDS = new Set([
	"und",
	"and",
	"oder",
	"or",
	"&",
	"im",
	"in",
	"für",
	"for",
	"von",
	"of",
	"der",
	"die",
	"das",
]);

function stripTrailingParen(label: string): string {
	const trimmed = label.trim();
	return trimmed.replace(/\s*\([^)]*\)\s*$/, "").trim() || trimmed;
}

function trimTrailingStopTokens(words: string[]): string[] {
	const out = [...words];
	while (out.length > 1) {
		const last = out[out.length - 1];
		const plain = last.replace(/[,;:–—]+$/, "");
		if (plain.endsWith("-") || TRAILING_STOP_WORDS.has(plain.toLowerCase())) {
			out.pop();
		} else {
			break;
		}
	}
	if (out.length > 0) {
		out[out.length - 1] = out[out.length - 1].replace(/[,;:–—]+$/, "");
	}
	return out;
}

/**
 * Derive a short label for a ring segment direct label (M7, Brief 4):
 * drops trailing parenthetical explanations, keeps labels up to 52 characters
 * (two desktop lines beside the ring) intact, and truncates longer names
 * strictly at a word boundary with " …" so no word is ever cut mid-word.
 */
export function shortenRingLabel(label: string, maxChars = RING_SHORT_LABEL_MAX_CHARS): string {
	const base = stripTrailingParen(label);
	if (base.length <= maxChars) return base;

	const words = base.split(/\s+/).filter(Boolean);
	const budget = Math.max(1, maxChars - 2); // reserve space for " …"
	const kept: string[] = [];
	for (const word of words) {
		const candidate = kept.length === 0 ? word : `${kept.join(" ")} ${word}`;
		if (candidate.length <= budget || kept.length === 0) {
			kept.push(word);
		} else {
			break;
		}
	}
	const cleaned = trimTrailingStopTokens(kept);
	const head = cleaned.join(" ");
	return head.length < base.length ? `${head} …` : base;
}

function splitTrailingParen(label: string): { base: string; paren: string } {
	const trimmed = label.trim();
	const match = /^(.*?)\s*\(([^()]+)\)\s*$/.exec(trimmed);
	if (!match) return { base: trimmed, paren: "" };
	return { base: match[1].trim(), paren: match[2].trim() };
}

function shortenWords(text: string, maxChars: number): string {
	const clean = text.trim();
	if (clean.length <= maxChars) return clean;
	const words = clean.split(/\s+/).filter(Boolean);
	const budget = Math.max(1, maxChars - 2);
	const kept: string[] = [];
	for (const word of words) {
		const candidate = kept.length === 0 ? word : `${kept.join(" ")} ${word}`;
		if (candidate.length <= budget || kept.length === 0) {
			kept.push(word);
		} else {
			break;
		}
	}
	const head = trimTrailingStopTokens(kept).join(" ");
	return head.length < clean.length ? `${head} …` : clean;
}

function isWordPrefixOf(prefixWords: readonly string[], fullWords: readonly string[]): boolean {
	if (prefixWords.length === 0 || prefixWords.length > fullWords.length) return false;
	for (let i = 0; i < prefixWords.length; i += 1) {
		if (prefixWords[i].toLowerCase() !== fullWords[i].toLowerCase()) return false;
	}
	return true;
}

/**
 * Derive pairwise-distinct whole-word short labels for all segments of one ring.
 * Groups pairs whose shortened texts are equal OR where one label was cut with "…"
 * before the first word that distinguishes it from another label in the same ring,
 * then keeps the telling words (or parenthetical qualifiers) without cutting inside words.
 */
export function assignRingShortLabels(labels: readonly string[], maxChars = RING_SHORT_LABEL_MAX_CHARS): string[] {
	const result = labels.map((label) => shortenRingLabel(label, maxChars));
	const baseWords = labels.map((label) => splitTrailingParen(label).base.split(/\s+/).filter(Boolean));
	const cutPrefixWords = result.map((short) =>
		short.endsWith(" …") ? short.slice(0, -2).trim().split(/\s+/).filter(Boolean) : null,
	);

	// Build connected components of colliding indices (exact duplicate OR cut before first differing word).
	const parent = labels.map((_, i) => i);
	const find = (x: number): number => {
		let cur = x;
		while (parent[cur] !== cur) {
			parent[cur] = parent[parent[cur]];
			cur = parent[cur];
		}
		return cur;
	};
	const union = (a: number, b: number) => {
		const ra = find(a);
		const rb = find(b);
		if (ra !== rb) parent[rb] = ra;
	};

	for (let i = 0; i < labels.length; i += 1) {
		for (let j = i + 1; j < labels.length; j += 1) {
			if (result[i].toLowerCase() === result[j].toLowerCase()) {
				union(i, j);
				continue;
			}
			const cutI = cutPrefixWords[i];
			const cutJ = cutPrefixWords[j];
			if ((cutI && isWordPrefixOf(cutI, baseWords[j])) || (cutJ && isWordPrefixOf(cutJ, baseWords[i]))) {
				union(i, j);
			}
		}
	}

	const groups = new Map<number, number[]>();
	for (let i = 0; i < result.length; i++) {
		const root = find(i);
		const list = groups.get(root) ?? [];
		list.push(i);
		groups.set(root, list);
	}

	for (const indices of groups.values()) {
		if (indices.length < 2) continue;
		const split = indices.map((idx) => splitTrailingParen(labels[idx]));
		const bases = split.map((s) => s.base);
		const parens = split.map((s) => s.paren);

		// Equal base names distinguished only by parenthetical qualifiers
		// (e.g. "Strandbad am Dieksee (Gebäude)" vs "Strandbad am Dieksee (Gesundheit und Sport)").
		if (new Set(bases).size < 2 && new Set(parens).size >= 2) {
			const parenWordLists = parens.map((p) => p.split(/\s+/).filter(Boolean));
			let sharedParenPrefix = 0;
			const minParenLen = Math.min(...parenWordLists.map((w) => w.length));
			while (
				sharedParenPrefix < minParenLen &&
				parenWordLists.every(
					(w) => w[sharedParenPrefix].toLowerCase() === parenWordLists[0][sharedParenPrefix].toLowerCase(),
				)
			) {
				sharedParenPrefix += 1;
			}
			for (let k = 0; k < indices.length; k++) {
				const idx = indices[k];
				const full = labels[idx].trim();
				if (full.length <= maxChars) {
					result[idx] = full;
					continue;
				}
				const paren = parens[k];
				if (!paren) {
					result[idx] = shortenWords(bases[k], maxChars);
					continue;
				}
				const tailWords = parenWordLists[k].slice(sharedParenPrefix);
				const distinguishing = tailWords.length > 0 ? tailWords.join(" ") : paren;
				const shortQualifier = shortenWords(distinguishing, Math.max(10, Math.floor(maxChars / 2)));
				const baseBudget = Math.max(8, maxChars - shortQualifier.length - 3);
				const shortBase = shortenWords(bases[k], baseBudget);
				result[idx] = `${shortBase} (${shortQualifier})`;
			}
			const seenParen = new Set<string>();
			let parenStillCollides = false;
			for (const idx of indices) {
				if (seenParen.has(result[idx])) {
					parenStillCollides = true;
					break;
				}
				seenParen.add(result[idx]);
			}
			if (parenStillCollides) {
				for (const idx of indices) {
					result[idx] = labels[idx].trim();
				}
			}
			continue;
		}

		// If every item in the collision group genuinely has the exact same source text, leave as-is.
		if (new Set(bases).size < 2) continue;

		const disambiguated = disambiguateWordCollisionGroup(bases, maxChars);
		for (let k = 0; k < indices.length; k++) {
			result[indices[k]] = disambiguated[k];
		}

		// Final fallback if shortened forms still collide (e.g. only parentheticals differed).
		const seen = new Set<string>();
		let stillCollides = false;
		for (const idx of indices) {
			if (seen.has(result[idx])) {
				stillCollides = true;
				break;
			}
			seen.add(result[idx]);
		}
		if (stillCollides) {
			for (const idx of indices) {
				result[idx] = labels[idx].trim();
			}
		}
	}
	return result;
}

/**
 * Disambiguate a group of distinct labels that shortened to the same string by
 * stripping both their longest shared word prefix and longest shared word suffix,
 * keeping the telling differing words (recursing on any sub-group that still collides).
 */
export function disambiguateWordCollisionGroup(bases: readonly string[], maxChars: number): string[] {
	const wordLists = bases.map((b) => b.split(/\s+/).filter(Boolean));
	const minLen = Math.min(...wordLists.map((w) => w.length));
	let sharedPrefix = 0;
	while (
		sharedPrefix < minLen &&
		wordLists.every((w) => w[sharedPrefix].toLowerCase() === wordLists[0][sharedPrefix].toLowerCase())
	) {
		sharedPrefix += 1;
	}
	let sharedSuffix = 0;
	while (
		sharedPrefix + sharedSuffix < minLen &&
		wordLists.every(
			(w) =>
				w[w.length - 1 - sharedSuffix].toLowerCase() ===
				wordLists[0][wordLists[0].length - 1 - sharedSuffix].toLowerCase(),
		)
	) {
		sharedSuffix += 1;
	}

	const out = bases.map((base, k) => {
		const words = wordLists[k];
		const diffEnd = words.length - sharedSuffix;
		const diffWords = words.slice(sharedPrefix, diffEnd);
		const coreSource = diffWords.length > 0 ? diffWords : words.slice(sharedPrefix);
		if (coreSource.length === 0) return base;
		const rawCore = coreSource.join(" ");
		const core =
			rawCore.length <= maxChars ? rawCore : shortenWords(rawCore, Math.max(10, maxChars - (sharedPrefix > 0 ? 2 : 0)));

		let candidate = sharedPrefix > 0 ? `… ${core}` : core;
		if (candidate.length > maxChars && sharedPrefix > 0) {
			candidate = `… ${shortenWords(rawCore, Math.max(8, maxChars - 2))}`;
		}
		for (let keep = Math.min(2, sharedPrefix); keep >= 1; keep -= 1) {
			const prefix = trimTrailingStopTokens(words.slice(0, keep)).join(" ");
			if (!prefix) continue;
			const attempt = `${prefix} … ${core}`;
			if (attempt.length <= maxChars) {
				candidate = attempt;
				break;
			}
		}
		return candidate.length <= base.length ? candidate : base;
	});

	// Refine any smaller sub-group that still collided (e.g. 3+ items where 2 diverge further in).
	const subBuckets = new Map<string, number[]>();
	for (let k = 0; k < out.length; k += 1) {
		const key = out[k].toLowerCase();
		const list = subBuckets.get(key) ?? [];
		list.push(k);
		subBuckets.set(key, list);
	}
	for (const subIndices of subBuckets.values()) {
		if (subIndices.length < 2 || subIndices.length === bases.length) continue;
		const subBases = subIndices.map((i) => bases[i]);
		if (new Set(subBases.map((b) => b.toLowerCase())).size < 2) continue;
		const refined = disambiguateWordCollisionGroup(subBases, maxChars);
		for (let j = 0; j < subIndices.length; j += 1) {
			out[subIndices[j]] = refined[j];
		}
	}

	return out;
}

/**
 * Assign ellipsis-free ring labels for detail-page rings:
 * keeps any complete label that wraps cleanly into at most 2 lines of <= 20 chars
 * (total <= 34 chars, no word exceeding 20 chars) so the SVG viewBox stays compact
 * and the ring centre never squeezes; longer labels fall back to `null` (ranked
 * number key synced to the adjacent BarRow list) rather than chopping words with "…".
 * Also guarantees all non-null returned labels are pairwise distinct.
 */
export function assignEllipsisFreeRingLabels(labels: readonly string[]): (string | null)[] {
	const MAX_LINE_CHARS = 24;
	const MAX_LINES = 2;
	const MAX_TOTAL_CHARS = 48;
	const fitsWithoutEllipsis = (text: string): boolean => {
		if (text.length > MAX_TOTAL_CHARS || text.includes("…")) return false;
		const words = text.split(/\s+/).filter(Boolean);
		if (words.length === 0) return false;
		let lines = 1;
		let currentLen = 0;
		for (const word of words) {
			if (word.length > MAX_LINE_CHARS) return false;
			if (currentLen === 0) {
				currentLen = word.length;
			} else if (currentLen + 1 + word.length <= MAX_LINE_CHARS) {
				currentLen += 1 + word.length;
			} else {
				lines += 1;
				if (lines > MAX_LINES) return false;
				currentLen = word.length;
			}
		}
		return true;
	};

	const candidates = labels.map((label) => {
		const base = stripTrailingParen(label);
		return fitsWithoutEllipsis(base) ? base : null;
	});

	const counts = new Map<string, number>();
	for (const c of candidates) {
		if (c !== null) counts.set(c, (counts.get(c) ?? 0) + 1);
	}
	return candidates.map((c) => (c !== null && (counts.get(c) ?? 0) === 1 ? c : null));
}

export interface PreparedLevelExplorer {
	rows: ExplorerRow[];
	segments: ExplorerSegment[];
	otherSliceGroup?: ExplorerOtherSliceGroup | null;
	outerRing: OuterRingProps | null;
	otherNote: string | undefined;
	ringNote?: string;
	expensesBasisNote?: string;
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	centreLabelLang: string | undefined;
	maxSvgWidth?: number;
	centreSecondary?: RingCentreSecondary | null;
	parentHref: string | undefined;
	parentLabel: string | undefined;
	parentLabelLang: string | undefined;
	pictureSwitchLegend: string;
	pictureRingLabel: string;
	pictureBarsLabel: string;
	answerSentence: RingAnswerSentence;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
	expensesBasisSummary: string;
}

function formatCompareCellDeltaSuffix(
	cell: Extract<CompareCell, { comparable: true }>,
	diffSame: string,
	heldBackShortAlt: string,
): string {
	if (cell.diffPct) return ` (${cell.diffPct})`;
	if (cell.diffShort === diffSame) return ` (${diffSame})`;
	if (cell.diffHeldBack) return ` (${heldBackShortAlt})`;
	if (cell.diffShort) return ` (${cell.diffShort})`;
	return "";
}

function formatRowCompareSubParts(cmpRow: CompareRow, fiscalYear: number, isActual: boolean, locale: Locale): string[] {
	const t = copy[locale];
	const parts: string[] = [];
	if (cmpRow.otherBasis?.comparable) {
		const otherTemplate = isActual
			? t.explorer.subComparePlanned
			: cmpRow.otherBasis.isProvisional
				? t.explorer.subCompareProvisional
				: t.explorer.subCompareActual;
		const base = fill(otherTemplate, {
			amount: cmpRow.otherBasis.amountShort,
		});
		const suffix = formatCompareCellDeltaSuffix(cmpRow.otherBasis, t.compare.diffSame, t.overview.heldBackShortAlt);
		parts.push(`${base}${suffix}`);
	}
	if (cmpRow.prevYear.comparable) {
		const prevYear = fiscalYear - 1;
		if (cmpRow.prevYear.basisWord) {
			parts.push(
				fill(t.explorer.subCompareYearWithBasis, {
					year: prevYear,
					basis: cmpRow.prevYear.basisWord,
					amount: cmpRow.prevYear.amountShort,
				}),
			);
		} else {
			const base = fill(t.explorer.subCompareYear, {
				year: prevYear,
				amount: cmpRow.prevYear.amountShort,
			});
			const suffix = formatCompareCellDeltaSuffix(cmpRow.prevYear, t.compare.diffSame, t.overview.heldBackShortAlt);
			parts.push(`${base}${suffix}`);
		}
	}
	return parts;
}

function buildOuterRingAndParent(
	index: LensIndex,
	node: Node,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	col: ColumnRef,
	subpageView: YearViewMode,
	rootView: YearViewMode,
	areasEn?: AreaEnglishNames | null,
	deptRedirect?: DeptRedirectContext,
): {
	outerRing: OuterRingProps | null;
	parentHref: string | undefined;
	parentLabel: string | undefined;
	parentLabelLang: string | undefined;
} {
	const t = copy[locale];
	const nodeDisp = displayNodeLabel(node, locale, index, areasEn);
	const outerCtx = computeOuterRingContext(index, node.id, col);
	const rootTargetView = lens === "task" ? rootView : subpageView;
	const rootPictureHref = `${lensRoute(locale, fiscalYear, lens, undefined, rootTargetView)}#${PICTURE_ANCHOR}`;
	const redirectCtx: DeptRedirectContext = { taskIndex: deptRedirect?.taskIndex, col };

	const formatOuterArc = (arc: NonNullable<typeof outerCtx>["highlight"], includeHref: boolean) => {
		const disp = arc.node ? displayNodeLabel(arc.node, locale, index, areasEn) : null;
		const label = arc.isOther
			? fill(t.explorer.otherSegmentWithCount, { label: t.explorer.otherSegment, count: arc.otherCount ?? 0 })
			: (disp?.label ?? nodeDisp.label);
		const titleLang = arc.isOther ? undefined : disp ? disp.labelLang : nodeDisp.labelLang;
		let href: string | undefined;
		if (includeHref) {
			if (arc.node) {
				href =
					arc.node.id === node.id
						? undefined
						: getChildTargetHref(arc.node, index, locale, fiscalYear, lens, subpageView, redirectCtx);
			} else if (arc.isOther) {
				href = rootPictureHref;
			}
		}
		return {
			startAngle: arc.startAngle,
			endAngle: arc.endAngle,
			title: `${label}: ${formatEuroExact(arc.expenses, locale)} (${formatPartShare(arc.share, locale)})`,
			titleLang,
			href,
		};
	};

	const outerRing: OuterRingProps | null = outerCtx
		? {
				slices: outerCtx.slices.map((s) => formatOuterArc(s, true)),
				highlight: formatOuterArc(outerCtx.highlight, false),
				colorSlot: outerCtx.colorSlot,
				nodeName: nodeDisp.label,
				nodeNameLang: nodeDisp.labelLang,
				shareNoteAfter: fill(t.explorer.outerRingNote, {
					share: formatPartShare(outerCtx.shareOfWhole, locale),
				}),
			}
		: null;

	let parentHref: string | undefined;
	let parentLabel: string | undefined;
	let parentLabelLang: string | undefined;
	let parentNode = node.parent !== null ? index.byId.get(node.parent) : undefined;
	if (parentNode && getSingleUnassignedChild(index, parentNode)?.id === node.id) {
		parentNode = parentNode.parent !== null ? index.byId.get(parentNode.parent) : undefined;
	}
	if (parentNode) {
		if (parentNode.kind === "root") {
			parentLabel = t.lenses[lens].rootParentLabel;
			parentLabelLang = undefined;
			parentHref = rootPictureHref;
		} else {
			const parentDisp = displayNodeLabel(parentNode, locale, index, areasEn);
			parentLabel = parentDisp.baseLabel ?? parentDisp.label;
			parentLabelLang = parentDisp.baseLabel ? parentDisp.baseLabelLang : parentDisp.labelLang;
			const parentRedirectSlug =
				lens === "department" ? resolveDepartmentUnitRedirectSlug(parentNode, index, redirectCtx.taskIndex, col) : null;
			parentHref = parentRedirectSlug
				? `${unitRoute(locale, fiscalYear, parentRedirectSlug, subpageView)}#${PICTURE_ANCHOR}`
				: `${lensRoute(locale, fiscalYear, lens, parentNode.id, subpageView)}#${PICTURE_ANCHOR}`;
		}
	}

	return { outerRing, parentHref, parentLabel, parentLabelLang };
}

/** Build all pre-formatted props for LevelExplorer from a lens node, its children, and the active view column. */
export function prepareLevelExplorer(
	index: LensIndex,
	node: Node,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	col: ColumnRef,
	view: YearViewMode = "default",
	isActual = false,
	compareRows?: readonly CompareRow[] | null,
	rootView: YearViewMode = view,
	splitActualTotal?: number | null,
	areasEn?: AreaEnglishNames | null,
	taskIndex?: LensIndex | null,
	isProvisional = isActual,
	annotateProvisionalInAnswer = true,
): PreparedLevelExplorer {
	const t = copy[locale];
	const mode: FigureMode = isActual ? "actual" : "planned";
	const dataLang = locale === "de" ? undefined : "de";
	const children = index.childrenByParent.get(node.id) ?? [];
	const rootExpenses = getColumnExpenses(index.root, col);
	const nodeExpenses = getColumnExpenses(node, col);
	const isRoot = node.kind === "root";
	const compareById = compareRows ? new Map(compareRows.map((row) => [row.id, row])) : null;
	const deptRedirect: DeptRedirectContext = { taskIndex, col };

	// Normalize row and segment shares to the sum of listed children so the
	// printed percentages always add up to 100% and match the ring arcs.
	const grouped = groupLevelChildren(
		children,
		index,
		locale,
		fiscalYear,
		lens,
		t.explorer.otherSegment,
		col,
		view,
		undefined,
		taskIndex,
	);
	const reportedRowCount = grouped.rows.filter((r) => r.reported).length;
	const otherCount = grouped.otherCount;
	const maxShare = grouped.rows.reduce((max, item) => (item.reported ? Math.max(max, item.share) : max), 0);

	const subLabelProvTracker = createSectionTermTracker(locale, `explorer-sub-prov-${fiscalYear}-${node.id}`);
	const rows: ExplorerRow[] = grouped.rows.map((item) => {
		// A unit without a figure in this column has no expenses to show: saying "0 €",
		// "0,0 %", or drawing a bar would put a number where the document prints none.
		const reported = item.reported;
		const subParts: string[] = [];
		let ringSubLabel: string | undefined;
		if (reported) {
			const wholeShare = !isRoot && rootExpenses > 0 ? Math.max(0, item.expenses) / rootExpenses : null;
			if (wholeShare !== null) {
				subParts.push(fill(t.explorer.shareOfWholeSub, { share: formatPartShare(wholeShare, locale) }));
			}
			const cmpRow = compareById?.get(item.node.id);
			if (cmpRow) {
				subParts.push(...formatRowCompareSubParts(cmpRow, fiscalYear, isActual, locale));
			}
			if (item.segmentKey === "other") {
				ringSubLabel = t.explorer.otherRowTag;
			}
		}
		const subLabel = subParts.length > 0 ? subParts.join(" · ") : undefined;
		// Review 4 L1: explain the first visible "vorläufig" / "provisional" in list comparison sub-lines.
		let subLabelSegments: ReturnType<typeof annotateTextWithTerms> | undefined;
		if (subLabel && !subLabelProvTracker.seen.has("vorlaeufiges-ergebnis")) {
			const rawSegs = annotateTextWithTerms(subLabel, subLabelProvTracker, new Set(["vorlaeufiges-ergebnis"]));
			if (rawSegs.some((seg) => seg.kind === "term")) {
				subLabelSegments = rawSegs;
			}
		}
		const disp = displayNodeLabel(item.node, locale, index, areasEn);
		return {
			id: item.node.id,
			label: disp.baseLabel ?? disp.label,
			labelLang: disp.baseLabel ? disp.baseLabelLang : disp.labelLang,
			printedLabel: disp.note,
			printedLabelLang: disp.noteLang,
			amountShort: reported ? formatEuroShort(item.expenses, locale) : t.lensView.notReported,
			amountExact: reported ? formatEuroExact(item.expenses, locale) : t.lensView.notReported,
			shareLabel: reported ? formatPartShare(item.share, locale) : "–",
			share: item.share,
			maxShare,
			colorSlot: item.colorSlot,
			colorShade: item.colorShade,
			segmentKey: item.segmentKey,
			href: item.href,
			subLabel,
			subLabelSegments,
			ringSubLabel,
			reported,
		};
	});

	// Session S1: when two or more sibling entries carry the same full name, show the
	// printed product number from the answers in the list's second line, beside the name
	// in the ring's label, and in the link's accessible name (WCAG 2.4.4 & 2.5.3).
	// Entries with unique names stay untouched.
	const labelCounts = new Map<string, number>();
	for (const row of rows) {
		const key = row.label.trim().toLowerCase();
		labelCounts.set(key, (labelCounts.get(key) ?? 0) + 1);
	}
	const resolvePrintedNumber = (itemNode: Node | undefined): string | null => {
		if (!itemNode) return null;
		if (itemNode.kind === "unit" && itemNode.unit) {
			const unitKey = itemNode.unit.key?.trim();
			const level = itemNode.unit.level?.trim() ?? "";
			if (unitKey && unitKey.toLowerCase() !== level.toLowerCase()) return unitKey;
		}
		const code = itemNode.code?.trim();
		return code || null;
	};
	const duplicateNumberBySegKey = new Map<string, string>();
	for (let i = 0; i < rows.length; i++) {
		const row = rows[i];
		const key = row.label.trim().toLowerCase();
		if ((labelCounts.get(key) ?? 0) <= 1) continue;
		const itemNode = grouped.rows[i]?.node;
		const printedNum = resolvePrintedNumber(itemNode);
		const disambig = itemNode ? (formatNodeIdentifier(itemNode, locale) ?? printedNum ?? itemNode.id) : row.id;
		if (printedNum) {
			duplicateNumberBySegKey.set(row.segmentKey, printedNum);
		}
		if (disambig && (!row.subLabel || !row.subLabel.includes(disambig))) {
			row.subLabel = row.subLabel ? `${disambig}${INLINE_SEP}${row.subLabel}` : disambig;
			if (row.subLabelSegments) {
				row.subLabelSegments = [{ kind: "text", value: `${disambig}${INLINE_SEP}` }, ...row.subLabelSegments];
			}
		}
		if (row.href) {
			row.ariaLabel = `${row.label} (${disambig})`;
		}
	}

	// Review 2 L1: pass uncut ring label sources to LevelExplorer so free width is
	// measured first (up to 3 lines) before any name is shortened.
	const segmentShortSources = grouped.segments.map((seg) => {
		const segNode = seg.isOther ? null : (grouped.rows.find((r) => r.segmentKey === seg.key)?.node ?? null);
		const disp = segNode ? displayNodeLabel(segNode, locale, index, areasEn) : null;
		const base = seg.isOther ? t.explorer.otherSegment : (disp?.baseLabel ?? disp?.label ?? seg.label);
		const dupNum = seg.isOther ? undefined : duplicateNumberBySegKey.get(seg.key);
		return dupNum && !base.includes(dupNum) ? `${base} (${dupNum})` : base;
	});
	const segmentShortLabels = assignRingShortLabels(segmentShortSources, Number.POSITIVE_INFINITY);

	const segments: ExplorerSegment[] = grouped.segments.map((seg, segIdx) => {
		const segNode = seg.isOther ? null : (grouped.rows.find((r) => r.segmentKey === seg.key)?.node ?? null);
		const disp = segNode ? displayNodeLabel(segNode, locale, index, areasEn) : null;
		const label = seg.isOther
			? fill(t.explorer.otherSegmentWithCount, { label: seg.label, count: otherCount })
			: (disp?.label ?? seg.label);
		const shortLabel =
			!seg.isOther && disp?.noteLang === "de" && disp.baseLabel && disp.note
				? `${segmentShortLabels[segIdx]}\n(${disp.note})`
				: segmentShortLabels[segIdx];
		const segShareLabel = formatPartShare(seg.share, locale);
		return {
			key: seg.key,
			label,
			shortLabel,
			labelLang: seg.isOther ? undefined : disp ? disp.labelLang : dataLang,
			isOther: seg.isOther,
			amountShort: formatEuroShort(seg.expenses, locale),
			amountExact: formatEuroExact(seg.expenses, locale),
			shareLabel: segShareLabel,
			shareDirectLabel: segShareLabel,
			share: seg.share,
			value: seg.expenses,
			colorSlot: seg.colorSlot,
			colorShade: seg.colorShade,
			href: seg.isOther ? "#rest" : seg.href,
		};
	});

	const otherSeg = grouped.segments.find((s) => s.isOther);
	const otherNote =
		otherSeg && otherCount > 0
			? fill(t.explorer.otherRingNote, {
					label: t.explorer.otherSegment,
					count: otherCount,
					share: formatPartShare(otherSeg.share, locale),
				})
			: undefined;

	const nodeDisp = displayNodeLabel(node, locale, index, areasEn);
	const { outerRing, parentHref, parentLabel, parentLabelLang } = buildOuterRingAndParent(
		index,
		node,
		locale,
		fiscalYear,
		lens,
		col,
		view,
		rootView,
		areasEn,
		deptRedirect,
	);

	const allUnreported = grouped.rows.length > 0 && reportedRowCount === 0;
	const levelTotal = grouped.totalExpenses;
	const exactAmount = allUnreported ? t.lensView.notReported : formatEuroExact(levelTotal, locale);
	const shortAmount = allUnreported ? t.lensView.notReported : formatEuroShort(levelTotal, locale);
	const sumSummaryDetail = allUnreported
		? ""
		: sumSentence([levelTotal], levelTotal, locale, { parentNodeTotal: nodeExpenses });

	const hasBasisSplit =
		(isRoot || Boolean(node.unit?.is_whole_budget)) &&
		!isActual &&
		splitActualTotal !== null &&
		splitActualTotal !== undefined;
	const centreSecondary: RingCentreSecondary | null = hasBasisSplit
		? {
				label: t.explorer.ringSplitSecondaryLabel,
				amountShort: formatEuroShort(splitActualTotal, locale),
				amountExact: formatEuroExact(splitActualTotal, locale),
			}
		: null;

	const answerSentence = buildRingAnswerSentence({
		locale,
		fiscalYear,
		isActual,
		isProvisional,
		measure: "expenses",
		total: allUnreported ? null : levelTotal,
		termSectionPrefix: annotateProvisionalInAnswer ? `ring-answer-${lens}-${node.id}-${fiscalYear}` : undefined,
		parts: grouped.rows.map((item, idx) => ({
			label: rows[idx].label,
			labelLang: rows[idx].labelLang,
			amount: item.reported ? item.expenses : null,
			shareLabel: rows[idx].shareLabel,
			share: item.share,
			reported: item.reported,
		})),
	});

	return {
		rows,
		segments,
		outerRing,
		otherNote,
		centreAmountShort: shortAmount,
		centreAmountExact: exactAmount,
		centreLabel: hasBasisSplit
			? t.explorer.ringSplitPrimaryLabel
			: isRoot
				? isActual && isProvisional
					? fill(t.explorer.ringRootLabelProvisional, { year: fiscalYear })
					: fill(t.explorer.ringRootLabel[mode], { year: fiscalYear })
				: isActual && isProvisional
					? `${nodeDisp.label} (${t.explorer.ringCentreProvisional})`
					: nodeDisp.label,
		centreLabelLang: isRoot ? undefined : nodeDisp.labelLang,
		centreSecondary,
		parentHref,
		parentLabel,
		parentLabelLang,
		pictureSwitchLegend: t.explorer.pictureSwitchAria,
		pictureRingLabel: t.explorer.pictureRing,
		pictureBarsLabel: t.explorer.pictureBars,
		answerSentence,
		sumSummaryPrefix: t.explorer.sumPrefix,
		sumSummaryAmount: shortAmount,
		sumSummaryDetail,
		expensesBasisSummary: t.explorer.ringBasisSummary,
	};
}

/**
 * Build LevelExplorer props for a unit page broken down by kind of ordinary
 * expense (Requirement 9: Explain's composition moves here). Segments carry no
 * href; the ring centre links up to the parent level and the outer ring shows
 * the unit's place in the whole budget. Returns null when the unit has no
 * non-zero expense kinds in the active column.
 */
export function prepareUnitKindExplorer(
	unitNode: Node | null,
	primaryIndex: LensIndex | null,
	unitName: string,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	col: ColumnRef,
	subpageView: YearViewMode = "default",
	rootView: YearViewMode = subpageView,
	areasEn?: AreaEnglishNames | null,
	isActual = false,
	taskIndex?: LensIndex | null,
	restHref = "#rest",
): PreparedLevelExplorer | null {
	if (!unitNode) return null;
	const explained = explainNode(unitNode, [], col);
	if (!explained || explained.composition.items.length === 0) return null;

	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";
	const items = explained.composition.items;
	const totalExpenses = explained.composition.totalExpenses;
	const positiveItems = items.filter((item) => item.amount > 0);
	const positiveTotal = positiveItems.reduce((sum, item) => sum + item.amount, 0);
	const headCount = countIndividualByAmounts(
		positiveItems.map((item) => item.amount),
		positiveTotal,
		MAX_SHADED_SEGMENTS,
	);
	const otherCount = positiveItems.length - headCount;
	const overflow = otherCount > 0;

	const formatAmtShort = (val: number) => formatEuroShort(val, locale).replaceAll("-", TYPO_MINUS);
	const formatAmtExact = (val: number) => formatEuroExact(val, locale).replaceAll("-", TYPO_MINUS);
	const formatPct = (fraction: number) => formatPartShare(fraction, locale).replaceAll("-", TYPO_MINUS);

	let positiveIdx = 0;
	const rawRows = items.map((item) => {
		const known = everydayKindName(item, locale);
		const everydayName = known ?? item.printedLabel;
		const everydayLang = known ? undefined : dataLang;

		const isPositive = item.amount > 0;
		const barShare = isPositive && positiveTotal > 0 ? item.amount / positiveTotal : 0;
		const rowBarShare = isPositive ? (item.shareRounded !== null ? Math.max(0, item.shareRounded) : barShare) : 0;
		let colorSlot: ChartSlot | undefined;
		let colorShade: ShadeStep | undefined;
		let segmentKey = "negative";
		if (isPositive) {
			const idx = positiveIdx;
			positiveIdx += 1;
			const inOther = overflow && idx >= headCount;
			if (inOther) {
				colorSlot = "other";
				colorShade = undefined;
			} else if (primaryIndex) {
				const c = nodeColour(primaryIndex, unitNode.id, idx);
				colorSlot = c.slot;
				colorShade = c.shade ?? shadeForRank(idx);
			} else {
				colorSlot = "neutral";
				colorShade = shadeForRank(idx);
			}
			segmentKey = inOther ? "other" : String(idx);
		}
		const ringSubLabel = segmentKey === "other" ? t.explorer.otherRowTag : undefined;
		return {
			item,
			id: `kind-${item.row}`,
			label: everydayName,
			labelLang: everydayLang,
			printedLabel: undefined,
			printedLabelLang: undefined,
			amountShort: formatAmtShort(item.amount),
			amountExact: formatAmtExact(item.amount),
			shareLabel: item.share !== null ? formatPct(item.share) : "–",
			share: rowBarShare,
			colorSlot,
			colorShade,
			segmentKey,
			subLabel: undefined,
			ringSubLabel,
		};
	});

	const maxShare = rawRows.reduce((max, r) => Math.max(max, r.share), 0);
	const rows: ExplorerRow[] = rawRows.map((r) => ({
		id: r.id,
		label: r.label,
		labelLang: r.labelLang,
		printedLabel: r.printedLabel,
		printedLabelLang: r.printedLabelLang,
		amountShort: r.amountShort,
		amountExact: r.amountExact,
		shareLabel: r.shareLabel,
		share: r.share,
		maxShare,
		colorSlot: r.colorSlot,
		colorShade: r.colorShade,
		segmentKey: r.segmentKey,
		href: undefined,
		subLabel: r.subLabel,
		ringSubLabel: r.ringSubLabel,
		reported: true,
	}));

	const positiveRows = rawRows.filter((r) => r.item.amount > 0);
	const hasNegativeKind = items.some((item) => item.amount < 0);
	const unitShortSources = positiveRows.slice(0, headCount).map((r) => r.label);
	if (overflow) unitShortSources.push(t.explorer.otherSegment);
	const unitShortLabels = assignRingShortLabels(unitShortSources, Number.POSITIVE_INFINITY);

	const segments: ExplorerSegment[] = [];
	for (let i = 0; i < headCount; i++) {
		const r = positiveRows[i];
		const displayShare = r.item.share ?? r.share;
		const segShare = formatPct(displayShare);
		segments.push({
			key: String(i),
			label: r.label,
			shortLabel: unitShortLabels[i],
			labelLang: r.labelLang,
			isOther: false,
			amountShort: r.amountShort,
			amountExact: r.amountExact,
			shareLabel: r.shareLabel,
			shareDirectLabel: segShare,
			share: r.share,
			value: r.item.amount,
			colorSlot: r.colorSlot ?? "other",
			colorShade: r.colorShade,
			href: undefined,
		});
	}

	if (overflow) {
		const tailRows = positiveRows.slice(headCount);
		const tailExpenses = tailRows.reduce((sum, r) => sum + r.item.amount, 0);
		const tailShare = positiveTotal > 0 ? tailExpenses / positiveTotal : 0;
		const tailDisplayShare = totalExpenses > 0 ? tailExpenses / totalExpenses : tailShare;
		const tailShareText = formatPct(tailDisplayShare);
		segments.push({
			key: "other",
			label: fill(t.explorer.otherSegmentWithCount, { label: t.explorer.otherSegment, count: otherCount }),
			shortLabel: unitShortLabels[headCount],
			labelLang: undefined,
			isOther: true,
			amountShort: formatAmtShort(tailExpenses),
			amountExact: formatAmtExact(tailExpenses),
			shareLabel: tailShareText,
			shareDirectLabel: tailShareText,
			share: tailShare,
			value: tailExpenses,
			colorSlot: "other",
			href: restHref,
		});
	}

	const otherSeg = segments.find((s) => s.isOther);
	const otherNote =
		otherSeg && otherCount > 0
			? fill(t.explorer.otherRingNote, {
					label: t.explorer.otherSegment,
					count: otherCount,
					share: otherSeg.shareLabel,
				})
			: undefined;

	const { outerRing, parentHref, parentLabel, parentLabelLang } = primaryIndex
		? buildOuterRingAndParent(primaryIndex, unitNode, locale, fiscalYear, lens, col, subpageView, rootView, areasEn, {
				taskIndex,
				col,
			})
		: { outerRing: null, parentHref: undefined, parentLabel: undefined, parentLabelLang: undefined };

	const exactAmount = formatAmtExact(totalExpenses);
	const shortAmount = formatAmtShort(totalExpenses);

	const answerSentence = buildRingAnswerSentence({
		locale,
		fiscalYear,
		isActual,
		isProvisional: isActual,
		measure: "expenses",
		total: totalExpenses,
		termSectionPrefix: `ring-answer-unit-kind-${unitNode.id}-${fiscalYear}`,
		parts: rawRows.map((r) => ({
			label: r.label,
			labelLang: r.labelLang,
			amount: r.item.amount,
			shareLabel: r.shareLabel,
			share: r.share,
			reported: true,
		})),
	});

	return {
		rows,
		segments,
		outerRing,
		otherNote,
		ringNote: hasNegativeKind ? t.explorer.negativeKindRingNote : undefined,
		centreAmountShort: shortAmount,
		centreAmountExact: exactAmount,
		centreLabel: isActual ? `${unitName} (${t.explorer.ringCentreProvisional})` : unitName,
		centreLabelLang: dataLang,
		parentHref,
		parentLabel,
		parentLabelLang,
		pictureSwitchLegend: t.explorer.pictureSwitchAria,
		pictureRingLabel: t.explorer.pictureRing,
		pictureBarsLabel: t.explorer.pictureBars,
		answerSentence,
		sumSummaryPrefix: t.explorer.sumPrefix,
		sumSummaryAmount: shortAmount,
		sumSummaryDetail: sumSentence(
			items.map((item) => item.amount),
			totalExpenses,
			locale,
		),
		expensesBasisSummary: t.explorer.ringBasisSummary,
	};
}

/** Threshold above which overview table rows after the newest four collapse into closed decade <details>. */
export const OVERVIEW_TABLE_FOLD_THRESHOLD = 8;
export const OVERVIEW_TABLE_OPEN_COUNT = 4;
/** Minimum number of navigable years required to render the overview chart <figure>. */
export const OVERVIEW_CHART_MIN_YEARS = 3;

export interface OverviewChartSlot {
	year: number;
	present: boolean;
	href?: string;
	actualExpenses: number | null;
	actualShort: string | null;
	actualIsProvisional?: boolean;
	plannedExpenses: number | null;
	plannedShort: string | null;
	planningExpenses?: number | null;
	planningShort?: string | null;
	hasHeldBack: boolean;
	heldBackText: string | null;
	hasCorrected?: boolean;
	correctedText?: string | null;
	markAlt: string;
	perCapitaShort?: string | null;
	perCapitaTitle?: string | null;
	perCapitaIsPlanned?: boolean;
	perCapitaIsPlanning?: boolean;
	perCapitaPlanningAlt?: string | null;
	perCapitaFallbackDate?: string | null;
	perCapitaAbsentLabel?: string | null;
}

export interface OverviewSourceEntry {
	planYear: number;
	label: string;
	href?: string;
	heldBackCount: number;
	heldBackDetail: string | null;
	correctedCount?: number;
	correctedDetail?: string | null;
}

export interface OverviewYearTableRow {
	year: number;
	href: string;
	status: "actual" | "plan";
	actualShort: string | null;
	actualExact: string | null;
	actualIsProvisional?: boolean;
	actualAbsentLabel: string;
	actualHeldBack: boolean;
	actualCorrected?: boolean;
	plannedShort: string | null;
	plannedExact: string | null;
	plannedAbsentLabel: string;
	plannedHeldBack: boolean;
	plannedCorrected?: boolean;
	diffShort: string | null;
	diffExact: string | null;
	diffPct: string | null;
	diffAbsentLabel: string;
	diffHeldBack: boolean;
	diffCorrected?: boolean;
	hasHeldBack: boolean;
	hasCorrected?: boolean;
	sources: OverviewSourceEntry[];
	fallbackDateNote?: string | null;
}

export interface OverviewDecadeGroup {
	decade: number;
	summary: string;
	caption: string;
	rows: OverviewYearTableRow[];
}

export interface PreparedOverviewYears {
	showChart: boolean;
	hasAnyPlanning: boolean;
	hasAnyHeldBack: boolean;
	hasAnyCorrected: boolean;
	hasAnyProvisionalActual: boolean;
	actualLegendLabel: string;
	actualColHeader: string;
	correctionSources: PageCorrectionSource[];
	slots: OverviewChartSlot[];
	chartAltSentence: string;
	allRows: OverviewYearTableRow[];
	openRows: OverviewYearTableRow[];
	decadeGroups: OverviewDecadeGroup[];
	hasPerCapita: boolean;
	perCapitaNote: PerCapitaNoteProps | null;
	planningPopLegend: string | null;
	csvHref: string;
	csvFileName: string;
	sourcePlanNames: string[];
	heldBackByPlanYear: Map<number, number>;
}

/** Format the localized word for a document kind ("Haushaltsplan", "Jahresabschluss", ...). */
export function formatDocumentKindLabel(kind: string, locale: Locale): string {
	return copy[locale].documentKinds[kind] ?? kind;
}

/** Format a document's kind together with its year ("Jahresabschluss 2025", "1. Nachtragshaushalt 2026"). */
export function formatDocumentKindYear(
	kind: string,
	planYear: number,
	locale: Locale,
	supplement?: number | null,
): string {
	if ((kind === "supplementary_budget" || kind === "supplement") && supplement != null && supplement >= 1) {
		return fill(copy[locale].supplements.docKindWithOrdinal, {
			ordinal: formatOrdinal(supplement, locale),
			year: planYear,
		});
	}
	return `${formatDocumentKindLabel(kind, locale)} ${planYear}`;
}

/**
 * Format the held-back table count of one document identically everywhere
 * (e.g. "4 Tabellen: 2 Teilergebnispläne, 2 Teilfinanzpläne"), reading the
 * precomputed `DocumentHeldBackSummary` from `getCaveats`. Falls back to
 * `fallbackCount` when no caveat summary is passed.
 */
export function formatHeldBackCount(
	summary: DocumentHeldBackSummary | null | undefined,
	fallbackCount: number,
	locale: Locale,
): string {
	const ov = copy[locale].overview;
	const { total, result, financial, hasBreakdown } = heldBackBreakdownFromSummary(summary, fallbackCount);
	const totalText = total === 1 ? ov.heldBackTableOne : fill(ov.heldBackTableMany, { count: total });
	if (!hasBreakdown || total === 0) {
		return totalText;
	}
	const parts: string[] = [];
	if (result > 0) {
		parts.push(result === 1 ? ov.heldBackResultOne : fill(ov.heldBackResultMany, { count: result }));
	}
	if (financial > 0) {
		parts.push(financial === 1 ? ov.heldBackFinancialOne : fill(ov.heldBackFinancialMany, { count: financial }));
	}
	if (parts.length === 0) return totalText;
	return fill(ov.heldBackCountWithParts, { total: totalText, parts: parts.join(", ") });
}

export interface HeldBackUnitDisplay {
	name: string;
	statements: string[];
	reason: string | null;
	reasonLang?: string;
}

/**
 * Group a document's held-back tables (from `getCaveats`) by normalized unit
 * name and resolved reason so `/daten/` and `/methode/` both display every
 * held-back table's reason in the active locale (`note_en` on EN pages, falling
 * back to `reason` tagged with `lang="de"` when `note_en` is absent).
 */
export function formatHeldBackUnits(
	summary: DocumentHeldBackSummary | null | undefined,
	locale: Locale,
): HeldBackUnitDisplay[] {
	const t = copy[locale];
	const units: HeldBackUnitDisplay[] = [];
	for (const held of summary?.tables ?? []) {
		const heldUnitName = normalizePrintedLabel(held.unit.name);
		const enNote = held.note_en?.trim() ?? "";
		const deReason = held.reason?.trim() ?? "";
		let reason: string | null = null;
		let reasonLang: string | undefined;
		if (locale === "en") {
			if (enNote) {
				reason = enNote;
			} else if (deReason) {
				reason = deReason;
				reasonLang = "de";
			}
		} else if (deReason) {
			reason = deReason;
		}
		const existing = units.find((u) => u.name === heldUnitName && u.reason === reason);
		const word = t.statements[held.statement];
		if (existing) {
			if (!existing.statements.includes(word)) existing.statements.push(word);
		} else {
			units.push({ name: heldUnitName, statements: [word], reason, reasonLang });
		}
	}
	return units;
}

/** Format the held-back count description for one plan document using precomputed caveat data. */
export function formatHeldBackDetail(
	planYear: number,
	count: number,
	locale: Locale,
	doc?: Document | null,
	heldBackSummary?: DocumentHeldBackSummary | null,
): string {
	const t = copy[locale].overview;
	if (doc && heldBackSummary && heldBackSummary.tables.length > 0) {
		const docLabel = formatDocumentKindYear(doc.kind, doc.plan_year, locale);
		return fill(t.heldBackDetailDoc, {
			docLabel,
			detail: formatHeldBackCount(heldBackSummary, heldBackSummary.total_count, locale),
		});
	}
	return count === 1 ? fill(t.heldBackDetailOne, { planYear }) : fill(t.heldBackDetailMany, { planYear, count });
}

/** Format the held-back notice line inside SourceNotice using the same count wording as /daten/ and /methode/. */
export function formatSourceHeldBackNote(
	doc: Document | null | undefined,
	heldBackCount: number,
	locale: Locale,
	heldBackSummary?: DocumentHeldBackSummary | null,
): string | undefined {
	if (heldBackCount <= 0) return undefined;
	const src = copy[locale].source;
	if (doc && heldBackSummary && heldBackSummary.tables.length > 0) {
		const detail = formatHeldBackCount(heldBackSummary, heldBackSummary.total_count, locale);
		return fill(heldBackSummary.total_count === 1 ? src.heldBackDocOne : src.heldBackDocMany, { detail });
	}
	return fill(heldBackCount === 1 ? src.heldBackOne : src.heldBackMany, { count: heldBackCount });
}

/**
 * Prepare all pre-formatted view models for the `/` overview page's years
 * chart, years table (with decade folding above 8 years), held-back flags,
 * source plan list, and RFC 4180 CSV download, rendering pre-computed series
 * values, diffs, held-back counts and expenses corrections from `getSeries`
 * and `getCaveats`.
 */
export function prepareOverviewYears(
	budget: Budget,
	rootSeries: NodeSeries,
	locale: Locale,
	population: Population | null = null,
	taskIndicesByPlanYear?: ReadonlyMap<number, LensIndex | null>,
	accountsDocsByYear?: ReadonlyMap<number, Document>,
	caveats?: Caveats | null,
): PreparedOverviewYears {
	const t = copy[locale];
	const ov = t.overview;
	const pc = t.perCapita;
	const navigable = getNavigableYears(budget);
	const navSeriesDesc = [...rootSeries.years]
		.filter((yr) => !yr.is_planning)
		.sort((a, b) => b.fiscal_year - a.fiscal_year);
	const planningSeriesAsc = [...rootSeries.years]
		.filter((yr) => yr.is_planning)
		.sort((a, b) => a.fiscal_year - b.fiscal_year);
	const hasAnyPlanning = rootSeries.has_any_planning;
	const planDocByYear = new Map(budget.plans.map((plan) => [plan.plan_year, plan.document]));
	const heldBackByPlanYear = new Map<number, number>(
		budget.plans.map((plan) => [
			plan.plan_year,
			findDocumentHeldBack(caveats, plan.document.sha256)?.result_count ?? plan.document.held_back,
		]),
	);

	const rootSeriesCaveat = findCaveatSeriesNode(caveats, "root");
	const noticeGroups: PageCorrectionSource[] = [];

	const usedDenominators: ResolvedDenominator[] = [];

	const buildRowAndSlotData = (yr: NodeSeriesYear) => {
		const act = yr.actual;
		const pln = yr.planned;
		const accountsActual = act?.source_kind === "accounts";
		const isActual = act !== null;
		const actualIsProvisional = isActual && !accountsActual && act?.figure_kind !== "annual_accounts";
		const actualVal = act?.expenses_eur ?? null;
		const plannedVal = pln?.expenses_eur ?? null;
		const actualPlanYear = act && !accountsActual ? act.source_plan_year : null;
		const plannedPlanYear = pln ? pln.source_plan_year : null;

		const actualHeldBackCount = act?.held_back_count ?? 0;
		const plannedHeldBackCount = pln?.held_back_count ?? 0;
		const actualHeldBack = actualHeldBackCount > 0;
		const plannedHeldBack = plannedHeldBackCount > 0;
		const hasHeldBack = yr.has_held_back;

		const actualAccountsDoc = accountsActual ? accountsDocsByYear?.get(yr.fiscal_year) : undefined;
		const actSeriesPoint = findCaveatSeriesPoint(rootSeriesCaveat, yr.fiscal_year, "actual");
		const plnSeriesPoint = findCaveatSeriesPoint(rootSeriesCaveat, yr.fiscal_year, "planned");
		const accDirectResultAmends =
			accountsActual && caveats
				? (findCaveatAccounts(caveats, yr.fiscal_year)?.direct_corrections ?? []).filter(
						(c) => c.statement === "result" && c.kind === "amend",
					)
				: [];
		const actualCorr = caveats
			? [...(actSeriesPoint?.total_changing_corrections ?? []), ...accDirectResultAmends]
			: act
				? (act.expenses_corrections ?? act.corrections)
				: [];
		const plannedCorr = caveats
			? (plnSeriesPoint?.total_changing_corrections ?? [])
			: pln
				? (pln.expenses_corrections ?? pln.corrections)
				: [];
		const actualCorrectedCount = actualCorr.length;
		const plannedCorrectedCount = plannedCorr.length;
		const actualCorrected = actualCorrectedCount > 0;
		const plannedCorrected = plannedCorrectedCount > 0;
		const hasCorrected = actualCorrected || plannedCorrected;
		if (actualCorrected) {
			const doc = accountsActual
				? actualAccountsDoc
				: actualPlanYear !== null
					? planDocByYear.get(actualPlanYear)
					: undefined;
			const idx = actualPlanYear !== null ? taskIndicesByPlanYear?.get(actualPlanYear) : undefined;
			if (doc) {
				noticeGroups.push({
					doc,
					corrections: actualCorr,
					year: yr.fiscal_year,
					unitNodes: idx?.unitNodeBySlug.values(),
					measures: actSeriesPoint?.measures,
					anyShortFormChanged: false,
				});
			}
		}
		if (plannedCorrected && plannedPlanYear !== null) {
			const doc = planDocByYear.get(plannedPlanYear);
			const idx = taskIndicesByPlanYear?.get(plannedPlanYear);
			if (doc) {
				noticeGroups.push({
					doc,
					corrections: plannedCorr,
					year: yr.fiscal_year,
					unitNodes: idx?.unitNodeBySlug.values(),
					measures: plnSeriesPoint?.measures,
					anyShortFormChanged: false,
				});
			}
		}

		const diffVal = yr.diff_eur;
		const diffHeldBack = diffVal !== null && hasHeldBack;
		const diffCorrected = diffVal !== null && hasCorrected;
		// Req 5: a difference with a held-back side carries the mark and NO per cent.
		const diffPct =
			diffVal !== null && !diffHeldBack && plannedVal !== null && plannedVal > 0
				? formatSignedShareRounded(diffVal / plannedVal, locale)
				: null;

		const sources: OverviewSourceEntry[] = [];
		const seenPlanYears = new Set<number>();
		if (accountsActual && act?.source_sha256) {
			const baseLabel = fill(ov.sourceAccounts, { year: yr.fiscal_year });
			sources.push({
				planYear: yr.fiscal_year,
				label: actualCorrected ? fill(t.corrections.sourceCorrectedSuffix, { source: baseLabel }) : baseLabel,
				href: dataDocumentRoute(locale, act.source_sha256),
				heldBackCount: 0,
				heldBackDetail: null,
				correctedCount: actualCorrectedCount,
				correctedDetail: null,
			});
		} else if (actualPlanYear !== null) {
			seenPlanYears.add(actualPlanYear);
			const actualDoc = planDocByYear.get(actualPlanYear);
			const actualDocHb = actualDoc ? findDocumentHeldBack(caveats, actualDoc.sha256) : null;
			const baseLabel = fill(ov.sourcePlanActual, { planYear: actualPlanYear });
			sources.push({
				planYear: actualPlanYear,
				label: actualCorrected ? fill(t.corrections.sourceCorrectedSuffix, { source: baseLabel }) : baseLabel,
				heldBackCount: actualHeldBackCount,
				heldBackDetail:
					actualHeldBackCount > 0
						? formatHeldBackDetail(actualPlanYear, actualHeldBackCount, locale, actualDoc, actualDocHb)
						: null,
				correctedCount: actualCorrectedCount,
				correctedDetail: null,
			});
		}
		if (plannedPlanYear !== null && !seenPlanYears.has(plannedPlanYear)) {
			seenPlanYears.add(plannedPlanYear);
			const plannedDoc = planDocByYear.get(plannedPlanYear);
			const plannedDocHb = plannedDoc ? findDocumentHeldBack(caveats, plannedDoc.sha256) : null;
			const baseLabel = fill(ov.sourcePlanPlanned, { planYear: plannedPlanYear });
			sources.push({
				planYear: plannedPlanYear,
				label: plannedCorrected ? fill(t.corrections.sourceCorrectedSuffix, { source: baseLabel }) : baseLabel,
				heldBackCount: plannedHeldBackCount,
				heldBackDetail:
					plannedHeldBackCount > 0
						? formatHeldBackDetail(plannedPlanYear, plannedHeldBackCount, locale, plannedDoc, plannedDocHb)
						: null,
				correctedCount: plannedCorrectedCount,
				correctedDetail: null,
			});
		}

		const heldBackDetails = sources.map((s) => s.heldBackDetail).filter((d): d is string => d !== null);
		const heldBackText = heldBackDetails.length > 0 ? heldBackDetails.join("; ") : null;
		const correctedDetails = sources.map((s) => s.correctedDetail ?? null).filter((d): d is string => d !== null);
		const correctedText = correctedDetails.length > 0 ? correctedDetails.join("; ") : null;

		const row: OverviewYearTableRow = {
			year: yr.fiscal_year,
			href: yearRoute(locale, yr.fiscal_year, "default"),
			status: isActual ? "actual" : "plan",
			actualShort: actualVal !== null ? formatEuroShort(actualVal, locale) : null,
			actualExact: actualVal !== null ? formatEuroExact(actualVal, locale) : null,
			actualIsProvisional,
			actualAbsentLabel: isActual ? t.lensView.notReported : ov.planYearNoResultYet,
			actualHeldBack,
			actualCorrected,
			plannedShort: plannedVal !== null ? formatEuroShort(plannedVal, locale) : null,
			plannedExact: plannedVal !== null ? formatEuroExact(plannedVal, locale) : null,
			plannedAbsentLabel: t.lensView.notReported,
			plannedHeldBack,
			plannedCorrected,
			diffShort: diffVal !== null ? (diffVal === 0 ? t.compare.diffSame : formatSignedChange(diffVal, locale)) : null,
			diffExact: diffVal !== null ? formatSignedChangeExact(diffVal, locale) : null,
			diffPct,
			diffAbsentLabel: isActual ? t.lensView.notReported : ov.planYearNoDiffYet,
			diffHeldBack,
			diffCorrected,
			hasHeldBack,
			hasCorrected,
			sources,
		};

		const denom = resolvePopulationDenominator(population, yr.fiscal_year, yr.status);
		const bestForPerCapita = actualVal !== null ? actualVal : plannedVal;
		const pcBest = computePerCapitaAmount(bestForPerCapita, denom, locale, false);
		if (denom && bestForPerCapita !== null) usedDenominators.push(denom);
		const pcBestIsPlanned = actualVal === null && plannedVal !== null;
		const pcDateFormatted = denom ? formatDate(denom.referenceDate, locale) : null;
		const pcBasisWord = pcBestIsPlanned ? t.ui.yearStatusPlanned : t.ui.yearStatusActual;
		const fallbackDateNote =
			pcBest && denom?.isFallbackDate && pcDateFormatted ? fill(pc.fallbackDateTag, { date: pcDateFormatted }) : null;

		const diffPctCsv =
			diffVal !== null && !diffHeldBack && plannedVal !== null && plannedVal > 0
				? String(Math.round((diffVal / plannedVal) * 1000) / 10)
				: null;

		const csvRow: OverviewYearCsvRow = {
			year: yr.fiscal_year,
			actual: actualVal,
			planned: plannedVal,
			diffEur: diffVal,
			diffPct: diffPctCsv,
			sources: sources
				.map((s) => {
					const notes = [s.heldBackDetail, s.correctedDetail].filter((d): d is string => Boolean(d));
					return notes.length > 0 ? `${s.label} (${notes.join("; ")})` : s.label;
				})
				.join(" · "),
			extraValues: [
				...(hasAnyPlanning ? [null] : []),
				...(population
					? [
							computePerCapitaCsvEur(actualVal, denom),
							computePerCapitaCsvEur(plannedVal, denom),
							denom ? denom.residents : null,
							denom ? denom.referenceDate : null,
						]
					: []),
			],
		};

		const markParts: string[] = [];
		if (actualVal !== null) {
			markParts.push(
				fill(actualIsProvisional ? ov.chartPointProvisional : ov.chartPointActual, {
					amount: formatEuroShort(actualVal, locale),
				}),
			);
		}
		if (plannedVal !== null) {
			markParts.push(fill(ov.chartPointPlanned, { amount: formatEuroShort(plannedVal, locale) }));
		}
		if (heldBackText) {
			markParts.push(`${ov.heldBackShortAlt} (${heldBackText})`);
		}
		if (correctedText) {
			markParts.push(`${t.corrections.markAlt} (${correctedText})`);
		}

		const slot: OverviewChartSlot = {
			year: yr.fiscal_year,
			present: true,
			href: yearRoute(locale, yr.fiscal_year, "default"),
			actualExpenses: actualVal,
			actualShort: actualVal !== null ? formatEuroShort(actualVal, locale) : null,
			actualIsProvisional,
			plannedExpenses: plannedVal,
			plannedShort: plannedVal !== null ? formatEuroShort(plannedVal, locale) : null,
			hasHeldBack,
			heldBackText,
			hasCorrected,
			correctedText,
			markAlt: `${yr.fiscal_year}: ${markParts.join(", ")}`,
			perCapitaShort: pcBest ? pcBest.roundedFormatted : null,
			perCapitaTitle:
				pcBest && pcDateFormatted
					? fill(pc.trendCellTitle, {
							exact: pcBest.exactLabel,
							basis: pcBasisWord,
							date: pcDateFormatted,
						})
					: null,
			perCapitaIsPlanned: pcBest !== null && pcBestIsPlanned,
			perCapitaIsPlanning: false,
			perCapitaPlanningAlt: null,
			perCapitaFallbackDate: fallbackDateNote,
			perCapitaAbsentLabel: !population
				? null
				: !denom
					? pc.noPopulationForYear
					: bestForPerCapita !== null && !pcBest
						? formatPerCapitaBelowThreshold(locale)
						: null,
		};

		return { row, csvRow, slot };
	};

	const built = navSeriesDesc.map(buildRowAndSlotData);
	const allRows = built.map((b) => b.row);
	const csvRows = built.map((b) => b.csvRow);
	const slotByYear = new Map(built.map((b) => [b.slot.year, b.slot]));

	let planningHasAnyHeldBack = false;
	let planningHasAnyCorrected = false;
	let newestPlanningPopDenom: ResolvedDenominator | null = null;
	for (const yr of planningSeriesAsc) {
		const planning = yr.planning;
		if (!planning) continue;
		const planningVal = planning.expenses_eur;
		const planYear = planning.source_plan_year;
		const heldBackCount = planning.held_back_count;
		const hasHeldBack = heldBackCount > 0;
		const doc = planDocByYear.get(planYear);
		const planningPoint = findCaveatSeriesPoint(rootSeriesCaveat, yr.fiscal_year, "planning");
		const planningCorr = caveats
			? (planningPoint?.total_changing_corrections ?? [])
			: (planning.expenses_corrections ?? planning.corrections);
		const correctedCount = planningCorr.length;
		const hasCorrected = correctedCount > 0;
		if (hasHeldBack) planningHasAnyHeldBack = true;
		if (hasCorrected) planningHasAnyCorrected = true;
		const docHb = doc ? findDocumentHeldBack(caveats, doc.sha256) : null;
		if (hasCorrected && doc) {
			noticeGroups.push({
				doc,
				corrections: planningCorr,
				year: yr.fiscal_year,
				unitNodes: taskIndicesByPlanYear?.get(planYear)?.unitNodeBySlug.values(),
				measures: planningPoint?.measures,
				anyShortFormChanged: false,
			});
		}

		const heldBackText = hasHeldBack ? formatHeldBackDetail(planYear, heldBackCount, locale, doc, docHb) : null;
		const correctedText = null;
		const baseSourceLabel = fill(ov.sourcePlanPlanning, { planYear });
		const sourceLabel = hasCorrected
			? fill(t.corrections.sourceCorrectedSuffix, { source: baseSourceLabel })
			: baseSourceLabel;

		const markParts: string[] = [];
		if (planningVal !== null) {
			markParts.push(fill(ov.chartPointPlanning, { amount: formatEuroShort(planningVal, locale) }));
		} else {
			markParts.push(t.lensView.notReported);
		}
		if (heldBackText) markParts.push(`${ov.heldBackShortAlt} (${heldBackText})`);
		if (correctedText) markParts.push(`${t.corrections.markAlt} (${correctedText})`);

		const denom = resolvePopulationDenominator(population, yr.fiscal_year, "planning");
		const pcPlanning = computePerCapitaAmount(planningVal, denom, locale, false);
		if (denom && planningVal !== null) {
			usedDenominators.push(denom);
			if (pcPlanning !== null) newestPlanningPopDenom = denom;
		}
		const pcDateFormatted = denom ? formatDate(denom.referenceDate, locale) : null;

		slotByYear.set(yr.fiscal_year, {
			year: yr.fiscal_year,
			present: planningVal !== null,
			href: undefined,
			actualExpenses: null,
			actualShort: null,
			plannedExpenses: null,
			plannedShort: null,
			planningExpenses: planningVal,
			planningShort: planningVal !== null ? formatEuroShort(planningVal, locale) : null,
			hasHeldBack: planningVal !== null && hasHeldBack,
			heldBackText: planningVal !== null ? heldBackText : null,
			hasCorrected: planningVal !== null && hasCorrected,
			correctedText: planningVal !== null ? correctedText : null,
			markAlt: `${yr.fiscal_year}: ${markParts.join(", ")}`,
			perCapitaShort: pcPlanning ? pcPlanning.roundedFormatted : null,
			perCapitaTitle:
				pcPlanning && pcDateFormatted
					? fill(pc.trendCellTitle, {
							exact: pcPlanning.exactLabel,
							basis: t.trend.planningRowTag,
							date: pcDateFormatted,
						})
					: null,
			perCapitaIsPlanned: false,
			perCapitaIsPlanning: pcPlanning !== null,
			perCapitaPlanningAlt: pcPlanning && pcDateFormatted ? fill(pc.planningMarkAlt, { date: pcDateFormatted }) : null,
			perCapitaFallbackDate: null,
			perCapitaAbsentLabel: !population
				? null
				: !denom
					? pc.noPopulationForYear
					: planningVal !== null && !pcPlanning
						? formatPerCapitaBelowThreshold(locale)
						: null,
		});

		const sourceNotes = [heldBackText, correctedText].filter((d): d is string => Boolean(d));
		csvRows.push({
			year: yr.fiscal_year,
			actual: null,
			planned: null,
			diffEur: null,
			diffPct: null,
			sources: sourceNotes.length > 0 ? `${sourceLabel} (${sourceNotes.join("; ")})` : sourceLabel,
			extraValues: [
				planningVal,
				...(population ? [null, null, denom ? denom.residents : null, denom ? denom.referenceDate : null] : []),
			],
		});
	}

	const showChart = navigable.length >= OVERVIEW_CHART_MIN_YEARS;
	const slots: OverviewChartSlot[] = [];
	const allChartYears = [...navSeriesDesc.map((y) => y.fiscal_year), ...planningSeriesAsc.map((y) => y.fiscal_year)];
	if (allChartYears.length > 0) {
		const minYear = Math.min(...allChartYears);
		const maxYear = Math.max(...allChartYears);
		for (let year = minYear; year <= maxYear; year++) {
			const existing = slotByYear.get(year);
			slots.push(
				existing ?? {
					year,
					present: false,
					actualExpenses: null,
					actualShort: null,
					plannedExpenses: null,
					plannedShort: null,
					planningExpenses: null,
					planningShort: null,
					hasHeldBack: false,
					heldBackText: null,
					markAlt: String(year),
				},
			);
		}
	}

	const chartAltSentence = `${ov.chartAltPrefix} ${slots
		.filter((s) => s.present)
		.map((s) => s.markAlt)
		.join("; ")}.`;

	const buildDecades = (rowsList: OverviewYearTableRow[], captionTemplate: string): OverviewDecadeGroup[] => {
		const groups: OverviewDecadeGroup[] = [];
		const byDecade = new Map<number, OverviewYearTableRow[]>();
		for (const row of rowsList.slice(OVERVIEW_TABLE_OPEN_COUNT)) {
			const decade = Math.floor(row.year / 10) * 10;
			const list = byDecade.get(decade) ?? [];
			list.push(row);
			byDecade.set(decade, list);
		}
		for (const [decade, rows] of byDecade) {
			groups.push({
				decade,
				summary: fill(ov.tableDecadeSummary, { decade, count: rows.length }),
				caption: fill(captionTemplate, { decade }),
				rows,
			});
		}
		return groups;
	};

	const foldTable = allRows.length > OVERVIEW_TABLE_FOLD_THRESHOLD;
	const openRows = foldTable ? allRows.slice(0, OVERVIEW_TABLE_OPEN_COUNT) : allRows;
	const decadeGroups = foldTable ? buildDecades(allRows, ov.tableDecadeCaption) : [];

	const perCapitaNote = population ? buildPerCapitaMultiYearNote(population, usedDenominators, locale) : null;
	const hasPerCapita = population !== null && perCapitaNote !== null;
	const planningPopLegend =
		hasPerCapita && newestPlanningPopDenom
			? fill(pc.planningMarkLegend, {
					date: formatDate(newestPlanningPopDenom.referenceDate, locale),
					residents: formatInteger(newestPlanningPopDenom.residents, locale),
				})
			: null;

	const actualSlotsWithVal = allRows.filter((r) => r.actualShort !== null);
	const hasAnyProvisionalActual = actualSlotsWithVal.some((r) => r.actualIsProvisional);
	const hasAnyConfirmedActual = actualSlotsWithVal.some((r) => !r.actualIsProvisional);
	const actualLegendLabel =
		hasAnyProvisionalActual && hasAnyConfirmedActual
			? t.chartTextures.actualMixed
			: hasAnyProvisionalActual
				? t.chartTextures.provisional
				: t.chartTextures.actual;
	const actualColHeader =
		hasAnyProvisionalActual && hasAnyConfirmedActual
			? ov.tableColActualMixed
			: hasAnyProvisionalActual
				? ov.tableColProvisional
				: ov.tableColActual;
	const csvActualCol =
		hasAnyProvisionalActual && hasAnyConfirmedActual
			? ov.csvColActualMixed
			: hasAnyProvisionalActual
				? ov.csvColProvisional
				: ov.csvColActual;
	const csvActualPerCapitaCol =
		hasAnyProvisionalActual && hasAnyConfirmedActual
			? pc.csvColActualMixedPerCapita
			: hasAnyProvisionalActual
				? pc.csvColProvisionalPerCapita
				: pc.csvColActualPerCapita;

	const extraCsvColumns: string[] = [
		...(hasAnyPlanning ? [t.trend.csvColPlanning] : []),
		...(population
			? [csvActualPerCapitaCol, pc.csvColPlannedPerCapita, pc.csvColResidents, pc.csvColReferenceDate]
			: []),
	];
	const csvText = serializeOverviewYearsCsv(csvRows, {
		year: ov.csvColYear,
		actual: csvActualCol,
		planned: ov.csvColPlanned,
		diffEur: ov.csvColDiffEur,
		diffPct: ov.csvColDiffPct,
		sources: ov.csvColSources,
		extraColumns: extraCsvColumns.length > 0 ? extraCsvColumns : undefined,
	});

	const sourceAccountsNames = navigable
		.filter((fy) => hasAccountsResult(fy))
		.sort((a, b) => a.fiscal_year - b.fiscal_year)
		.map((fy) => fill(ov.sourceLineAccounts, { year: fy.fiscal_year }));
	const sourcePlanNames = [
		...[...budget.plans]
			.sort((a, b) => a.plan_year - b.plan_year)
			.map((plan) => {
				const basePlan = fill(ov.sourceLinePlan, { planYear: plan.plan_year });
				const supps = plan.supplements ?? [];
				if (supps.length > 0) {
					const latest = supps.reduce((best, cur) => (cur.number > best.number ? cur : best), supps[0]);
					const suppTag = fill(t.supplements.shortTag, { ordinal: formatOrdinal(latest.number, locale) });
					return `${basePlan} (${suppTag})`;
				}
				return basePlan;
			}),
		...sourceAccountsNames,
	];

	noticeGroups.sort((a, b) => (a.year ?? 0) - (b.year ?? 0));

	return {
		showChart,
		hasAnyPlanning,
		hasAnyHeldBack: allRows.some((r) => r.hasHeldBack) || planningHasAnyHeldBack,
		hasAnyCorrected: allRows.some((r) => Boolean(r.hasCorrected)) || planningHasAnyCorrected,
		hasAnyProvisionalActual,
		actualLegendLabel,
		actualColHeader,
		correctionSources: noticeGroups,
		slots,
		chartAltSentence,
		allRows,
		openRows,
		decadeGroups,
		hasPerCapita,
		perCapitaNote,
		planningPopLegend,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: overviewYearsCsvFileName(locale),
		sourcePlanNames,
		heldBackByPlanYear,
	};
}
