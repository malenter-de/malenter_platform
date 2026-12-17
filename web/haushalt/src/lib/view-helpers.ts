// Presentation helpers shared by Astro views and CSV endpoints: prepare props
// for LevelExplorer, format page ranges, build column headers, and resolve the
// newest plan year. Pure transformation only; touches no filesystem or network.

import type { ExplorerRow, ExplorerSegment, OuterRingProps } from "../components/LevelExplorer.svelte";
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

import type { Locale } from "../i18n/locales.ts";
import { type GlossaryTermId, glossaryAnchor, lensRoute, planRoute, unitRoute } from "../i18n/routes.ts";
import type { Budget, Column, LensId, Node, NodeRef, PlanSummary, Role, Table } from "./api/index.ts";
import {
	type CsvHeaders,
	computeOuterRingContext,
	getPlanFigure,
	getPlannedExpenses,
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

/** Return the newest plan from a municipality's Budget response. */
export function selectNewestPlan(budget: Budget): PlanSummary {
	if (budget.plans.length === 0) {
		throw new Error(`No released budget plans found for ARS ${budget.area.ars}.`);
	}
	return budget.plans.reduce((latest, candidate) => (candidate.plan_year > latest.plan_year ? candidate : latest));
}

/** Return the newest plan year from a list of years. */
export function selectNewestPlanYear(planYears: readonly number[]): number {
	if (planYears.length === 0) {
		throw new Error("No released plan years available.");
	}
	return Math.max(...planYears);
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
	planYear: number,
	lens: LensId,
): TrailStep[] {
	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";
	const steps: TrailStep[] = [
		{
			label: t.nav.home,
			href: planRoute(locale, planYear),
		},
	];
	for (const node of trailNodes) {
		if (node.kind === "root") {
			steps.push({
				label: fill(t.lenses[lens].rootTrail, { planYear }),
				href: lensRoute(locale, planYear, lens),
			});
		} else {
			steps.push({
				label: node.label,
				labelLang: dataLang,
				href: lensRoute(locale, planYear, lens, node.id),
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
	planYear: number,
	lens: LensId,
	unitSlug: string,
): TrailStep[] {
	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";
	return trailRefs.map((step, idx) => {
		const isLast = idx === trailRefs.length - 1;
		if (step.kind === "root") {
			return {
				label: fill(t.lenses[lens].rootTrail, { planYear }),
				href: lensRoute(locale, planYear, lens),
			};
		}
		if (isLast) {
			return {
				label: step.label,
				labelLang: dataLang,
				href: unitRoute(locale, planYear, unitSlug),
			};
		}
		const href = hasChildren(index, step.id)
			? lensRoute(locale, planYear, lens, step.id)
			: lensRoute(locale, planYear, lens);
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
	yearsLegend: string;
	changeHeadPrev: string;
	changeHeadPlan: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
}

/** Build all pre-formatted props for LevelExplorer from a lens node and its children. */
export function prepareLevelExplorer(
	index: LensIndex,
	node: Node,
	locale: Locale,
	planYear: number,
	lens: LensId,
): PreparedLevelExplorer {
	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";
	const children = index.childrenByParent.get(node.id) ?? [];
	const rootExpenses = getPlannedExpenses(index.root);
	const nodeExpenses = getPlannedExpenses(node);
	const isRoot = node.kind === "root";

	// Normalize row and segment shares to the sum of listed children so the
	// printed percentages always add up to 100% and match the ring arcs.
	const grouped = groupLevelChildren(children, index, locale, planYear, lens, t.explorer.otherSegment);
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
		// A unit without a result plan has no expenses to show: saying "0 €"
		// would put a number where the document prints none.
		const planFigure = getPlanFigure(item.node.figures);
		const reported = planFigure !== undefined && planFigure.expenses !== null;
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

	let maxColumnValue = 0;
	const segments: ExplorerSegment[] = grouped.segments.map((seg) => {
		const yearValues = seg.figures.map((fig) => {
			if (fig.expenses !== null && fig.expenses > maxColumnValue) {
				maxColumnValue = fig.expenses;
			}
			return {
				fiscalYear: fig.fiscal_year,
				role: fig.role,
				value: fig.expenses,
			};
		});

		const prevFig = seg.figures.find((f) => f.role === "previous_plan");
		const planFig = seg.figures.find((f) => f.role === "plan");
		let deltaLabel: string | undefined;
		if (prevFig?.expenses && prevFig.expenses > 0 && planFig?.expenses !== null && planFig?.expenses !== undefined) {
			const delta = (planFig.expenses - prevFig.expenses) / prevFig.expenses;
			deltaLabel = formatSignedShareRounded(delta, locale);
		}
		// The change picture: what was planned for the year before, what is
		// planned now, and the difference in euros. An entry the year before
		// does not print has no change to show.
		const prevExpenses = prevFig?.expenses ?? null;
		const planExpenses = planFig?.expenses ?? null;
		const change = prevExpenses !== null && planExpenses !== null ? planExpenses - prevExpenses : null;

		const label = seg.isOther
			? fill(t.explorer.otherSegmentWithCount, { label: seg.label, count: otherCount })
			: seg.label;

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
			prevAmountShort: prevExpenses !== null ? formatEuroShort(prevExpenses, locale) : undefined,
			planAmountShort: formatEuroShort(planExpenses ?? seg.expenses, locale),
			changeShort: change !== null ? formatSignedChange(change, locale) : undefined,
			changeExact: change !== null ? formatSignedChangeExact(change, locale) : undefined,
			change,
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

	const outerCtx = computeOuterRingContext(index, node.id);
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

	const firstFigures = node.figures.length > 0 ? node.figures : (grouped.segments[0]?.figures ?? []);
	const prevYear = firstFigures.find((fig) => fig.role === "previous_plan")?.fiscal_year ?? planYear - 1;
	const yearsLegend = fill(t.explorer.yearsLegend, { planYear, prevYear });
	const changeHeadPrev = fill(t.explorer.changeHeadYear, { year: prevYear });
	const changeHeadPlan = fill(t.explorer.changeHeadYear, { year: planYear });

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
		centreLabel: isRoot ? fill(t.explorer.ringRootLabel, { planYear }) : node.label,
		centreLabelLang: isRoot ? undefined : dataLang,
		yearsLegend,
		changeHeadPrev,
		changeHeadPlan,
		sumSummaryPrefix: t.explorer.sumPrefix,
		sumSummaryAmount: shortAmount,
		sumSummaryDetail,
	};
}
