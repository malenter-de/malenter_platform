// Presentation helpers shared by Astro views and CSV endpoints: prepare props
// for LevelExplorer, format page ranges, build column headers and breadcrumb
// trails. Pure transformation only; touches no filesystem or network.

import type { ExplorerRow, ExplorerSegment, OuterRingProps, PeriodColumn } from "../components/LevelExplorer.svelte";
import type { FigureMode } from "../copy/explain-de.ts";
import { copy } from "../copy/index.ts";

export interface TrailStep {
	label: string;
	labelLang?: string;
	href: string;
}

export interface TermNoteItem {
	id: string;
	term: string;
	definition: string;
	href: string;
}

import { type Locale, localeInfo } from "../i18n/locales.ts";
import {
	type GlossaryTermId,
	glossaryAnchor,
	lensRoute,
	unitRoute,
	type YearViewMode,
	yearRoute,
} from "../i18n/routes.ts";
import type { Column, LensId, Node, NodeRef, Role, Table } from "./api/index.ts";
import {
	type ColumnRef,
	type CsvHeaders,
	computeOuterRingContext,
	computeSparklineGeometry,
	getColumnExpenses,
	getColumnFigure,
	groupLevelChildren,
	hasChildren,
	type LensIndex,
	MAX_INDIVIDUAL_SEGMENTS,
} from "./budget.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatShare,
	formatShareRounded,
	formatSignedChange,
	formatSignedChangeExact,
	formatSignedShareRounded,
} from "./format.ts";
import { fill } from "./text.ts";

/** Map a budget column role to its corresponding glossary term id. */
export function roleToGlossaryId(role: Role): GlossaryTermId {
	switch (role) {
		case "actual":
			return "ist-ergebnis";
		case "previous_plan":
		case "plan":
			return "ansatz";
		case "planning":
			return "finanzplanung";
		case "commitment":
			return "verpflichtungsermaechtigung";
	}
}

/** Collect unique glossary term ids for a list of column roles, preserving first-seen order. */
export function collectRoleGlossaryIds(roles: readonly Role[]): GlossaryTermId[] {
	const seen = new Set<GlossaryTermId>();
	const ids: GlossaryTermId[] = [];
	for (const role of roles) {
		const id = roleToGlossaryId(role);
		if (!seen.has(id)) {
			seen.add(id);
			ids.push(id);
		}
	}
	return ids;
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

/** Format a list of PDF page numbers into a concise locale string. */
export function formatPages(pages: readonly number[], locale: Locale): string {
	const t = copy[locale];
	const unique = [...new Set(pages)].sort((a, b) => a - b);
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

/** Build breadcrumb TrailSteps for a lens node page (root to current node, all links). */
export function buildLensTrail(
	trailNodes: readonly Node[],
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	view: YearViewMode = "default",
): TrailStep[] {
	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";
	const steps: TrailStep[] = [
		{
			label: t.nav.home,
			href: yearRoute(locale, fiscalYear, view),
		},
	];
	for (const node of trailNodes) {
		if (node.kind === "root") {
			steps.push({
				label: fill(t.lenses[lens].rootTrail, { year: fiscalYear }),
				href: lensRoute(locale, fiscalYear, lens, undefined, view),
			});
		} else {
			steps.push({
				label: node.label,
				labelLang: dataLang,
				href: lensRoute(locale, fiscalYear, lens, node.id, view),
			});
		}
	}
	return steps;
}

/** Build breadcrumb TrailSteps for one lens trail on a unit detail page. */
export function buildUnitTrail(
	trailRefs: readonly NodeRef[],
	index: LensIndex,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	unitSlug: string,
	view: YearViewMode = "default",
): TrailStep[] {
	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";
	return trailRefs.map((step, idx) => {
		const isLast = idx === trailRefs.length - 1;
		if (step.kind === "root") {
			return {
				label: fill(t.lenses[lens].rootTrail, { year: fiscalYear }),
				href: lensRoute(locale, fiscalYear, lens, undefined, view),
			};
		}
		if (isLast) {
			return {
				label: step.label,
				labelLang: dataLang,
				href: unitRoute(locale, fiscalYear, unitSlug, view),
			};
		}
		const href = hasChildren(index, step.id)
			? lensRoute(locale, fiscalYear, lens, step.id, view)
			: lensRoute(locale, fiscalYear, lens, undefined, view);
		return {
			label: step.label,
			labelLang: dataLang,
			href,
		};
	});
}

export interface PreparedLevelExplorer {
	rows: ExplorerRow[];
	segments: ExplorerSegment[];
	outerRing: OuterRingProps | null;
	otherNote: string | undefined;
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	centreLabelLang: string | undefined;
	periodColumns: PeriodColumn[];
	defaultFromIdx: number;
	defaultToIdx: number;
	changeCaption: string;
	periodDataJson: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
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
): PreparedLevelExplorer {
	const t = copy[locale];
	const mode: FigureMode = isActual ? "actual" : "planned";
	const dataLang = locale === "de" ? undefined : "de";
	const children = index.childrenByParent.get(node.id) ?? [];
	const rootExpenses = getColumnExpenses(index.root, col);
	const nodeExpenses = getColumnExpenses(node, col);
	const isRoot = node.kind === "root";

	// Normalize row and segment shares to the sum of listed children so the
	// printed percentages always add up to 100% and match the ring arcs.
	const grouped = groupLevelChildren(children, index, locale, fiscalYear, lens, t.explorer.otherSegment, col, view);
	const otherCount = Math.max(0, grouped.rows.length - MAX_INDIVIDUAL_SEGMENTS);

	const rows: ExplorerRow[] = grouped.rows.map((item) => {
		const wholeShare = !isRoot && rootExpenses > 0 ? Math.max(0, item.expenses) / rootExpenses : null;
		const subParts: string[] = [];
		if (wholeShare !== null) {
			subParts.push(fill(t.explorer.shareOfWholeSub, { share: formatShare(wholeShare, locale) }));
		}
		if (item.colorSlot === "other") {
			subParts.push(t.explorer.otherRowTag);
		}
		// A unit without a figure in this column has no expenses to show: saying "0 €"
		// would put a number where the document prints none.
		const colFigure = getColumnFigure(item.node.figures, col);
		const reported = colFigure !== undefined && colFigure.expenses !== null;
		return {
			id: item.node.id,
			label: item.node.label,
			labelLang: dataLang,
			amountShort: reported ? formatEuroShort(item.expenses, locale) : t.lensView.notReported,
			amountExact: reported ? formatEuroExact(item.expenses, locale) : t.lensView.notReported,
			shareLabel: reported ? formatShare(item.share, locale) : "–",
			share: item.share,
			colorSlot: item.colorSlot,
			segmentKey: item.segmentKey,
			href: item.href,
			subLabel: subParts.length > 0 ? subParts.join(" · ") : undefined,
		};
	});

	// Determine the plan's fiscal-year columns in printed order and the default period:
	// - actual view: from the view's column to the newest column of the same plan;
	// - planned view: stays as previous_plan -> plan.
	const firstFigures =
		node.figures.length > 0 ? node.figures : (grouped.segments.find((s) => s.figures.length > 0)?.figures ?? []);
	const periodColumns: PeriodColumn[] = firstFigures.map((fig) => ({
		fiscalYear: fig.fiscal_year,
		role: fig.role,
		heading: `${t.columnRolePrefix[fig.role]} ${fig.fiscal_year}`,
		isActual: fig.role === "actual",
	}));

	let defaultFromIdx: number;
	let defaultToIdx: number;
	if (isActual) {
		const viewColIdx = periodColumns.findIndex((c) => c.fiscalYear === col.fiscalYear && c.role === col.role);
		defaultFromIdx = Math.max(viewColIdx, 0);
		defaultToIdx = Math.max(defaultFromIdx, periodColumns.length - 1);
	} else {
		const planColIdx = periodColumns.findIndex((c) => c.role === "plan");
		const prevColIdx = periodColumns.findIndex((c) => c.role === "previous_plan");
		defaultToIdx = planColIdx >= 0 ? planColIdx : Math.max(0, periodColumns.length - 1);
		defaultFromIdx = prevColIdx >= 0 && prevColIdx <= defaultToIdx ? prevColIdx : Math.max(0, defaultToIdx - 1);
	}

	const defaultPeriodCols = periodColumns.slice(defaultFromIdx, defaultToIdx + 1);
	const fromCol = periodColumns[defaultFromIdx];
	const toCol = periodColumns[defaultToIdx];

	const periodRowsPayload: { key: string; values: (number | null)[] }[] = [];

	const segments: ExplorerSegment[] = grouped.segments.map((seg) => {
		const yearValues = periodColumns.map((pCol) => {
			const match = seg.figures.find((fig) => fig.fiscal_year === pCol.fiscalYear && fig.role === pCol.role);
			return {
				fiscalYear: pCol.fiscalYear,
				role: pCol.role,
				value: match?.expenses ?? null,
			};
		});
		const allValues = yearValues.map((yv) => yv.value);
		const label = seg.isOther
			? fill(t.explorer.otherSegmentWithCount, { label: seg.label, count: otherCount })
			: seg.label;
		periodRowsPayload.push({ key: seg.key, values: allValues });

		const fromExpenses = allValues[defaultFromIdx] ?? null;
		const toExpenses = allValues[defaultToIdx] ?? null;
		const change = fromExpenses !== null && toExpenses !== null ? toExpenses - fromExpenses : null;
		let deltaLabel: string | undefined;
		if (change !== null && fromExpenses !== null && fromExpenses > 0) {
			deltaLabel = formatSignedShareRounded(change / fromExpenses, locale);
		}

		const periodSliceValues = allValues.slice(defaultFromIdx, defaultToIdx + 1);
		const spark = computeSparklineGeometry(periodSliceValues, defaultPeriodCols);
		const pointDescriptions = defaultPeriodCols.map((pCol, idx) => {
			const val = periodSliceValues[idx] ?? null;
			return val !== null
				? fill(t.explorer.sparkPoint, { col: pCol.heading, amount: formatEuroShort(val, locale) })
				: fill(t.explorer.sparkMissing, { col: pCol.heading, notReported: t.lensView.notReported });
		});
		const sparkAlt = fill(t.explorer.sparkRowAlt, { points: pointDescriptions.join(", ") });

		return {
			key: seg.key,
			label,
			labelLang: seg.isOther ? undefined : dataLang,
			isOther: seg.isOther,
			amountShort: formatEuroShort(seg.expenses, locale),
			amountExact: formatEuroExact(seg.expenses, locale),
			shareLabel: formatShare(seg.share, locale),
			shareDirectLabel: formatShareRounded(seg.share, locale),
			share: seg.share,
			value: seg.expenses,
			colorSlot: seg.colorSlot,
			href: seg.href,
			yearValues,
			deltaLabel,
			fromAmountShort: fromExpenses !== null ? formatEuroShort(fromExpenses, locale) : undefined,
			fromAmountExact: fromExpenses !== null ? formatEuroExact(fromExpenses, locale) : undefined,
			toAmountShort: toExpenses !== null ? formatEuroShort(toExpenses, locale) : undefined,
			toAmountExact: toExpenses !== null ? formatEuroExact(toExpenses, locale) : undefined,
			changeShort: change !== null ? formatSignedChange(change, locale) : undefined,
			changeExact: change !== null ? formatSignedChangeExact(change, locale) : undefined,
			change,
			sparkPaths: spark.paths,
			sparkPoints: spark.points,
			sparkAlt,
		};
	});

	const otherSeg = grouped.segments.find((s) => s.isOther);
	const otherNote =
		otherSeg && otherCount > 0
			? fill(t.explorer.otherRingNote, {
					label: t.explorer.otherSegment,
					count: otherCount,
					share: formatShare(otherSeg.share, locale),
				})
			: undefined;

	const outerCtx = computeOuterRingContext(index, node.id, col);
	const outerRing: OuterRingProps | null = outerCtx
		? {
				slices: outerCtx.slices,
				highlight: outerCtx.highlight,
				colorSlot: outerCtx.colorSlot,
				nodeName: node.label,
				nodeNameLang: dataLang,
				shareNoteAfter: fill(t.explorer.outerRingNote, {
					share: formatShare(outerCtx.shareOfWhole, locale),
				}),
			}
		: null;

	const changeCaption = fill(t.explorer.changeCaption, {
		from: fromCol?.heading ?? String(fiscalYear - 1),
		to: toCol?.heading ?? String(fiscalYear),
	});

	const periodDataJson = JSON.stringify({
		intlLocale: localeInfo[locale].intlLocale,
		units: t.format,
		fromIdx: defaultFromIdx,
		toIdx: defaultToIdx,
		columns: periodColumns,
		rows: periodRowsPayload,
		text: {
			captionTemplate: t.explorer.changeCaption,
			noFigure: t.explorer.changeNone,
			notReported: t.lensView.notReported,
			sparkTemplate: t.explorer.sparkRowAlt,
			sparkPointTemplate: t.explorer.sparkPoint,
			sparkMissingTemplate: t.explorer.sparkMissing,
		},
	});

	const levelTotal = grouped.totalExpenses;
	const exactAmount = formatEuroExact(levelTotal, locale);
	const shortAmount = formatEuroShort(levelTotal, locale);
	const diff = nodeExpenses - levelTotal;
	const sumSummaryDetail =
		nodeExpenses > 0 && diff !== 0
			? fill(diff > 0 ? t.explorer.sumDetailUndistributed : t.explorer.sumDetailMismatch, {
					rowsExact: exactAmount,
					nodeExact: formatEuroExact(nodeExpenses, locale),
					diffExact: formatEuroExact(Math.abs(diff), locale),
				})
			: fill(t.explorer.sumDetail, { exactAmount });

	return {
		rows,
		segments,
		outerRing,
		otherNote,
		centreAmountShort: shortAmount,
		centreAmountExact: exactAmount,
		centreLabel: isRoot ? fill(t.explorer.ringRootLabel[mode], { year: fiscalYear }) : node.label,
		centreLabelLang: isRoot ? undefined : dataLang,
		periodColumns,
		defaultFromIdx,
		defaultToIdx,
		changeCaption,
		periodDataJson,
		sumSummaryPrefix: t.explorer.sumPrefix,
		sumSummaryAmount: shortAmount,
		sumSummaryDetail,
	};
}
