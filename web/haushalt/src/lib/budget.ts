// Pure domain helpers for navigating budget trees, grouping ranked levels into
// chart segments (max 7 individual segments + "other"), computing outer-ring
// whole-budget context arcs, resolving lens-switch targets, and serializing
// unit tables to UTF-8 CSV. Imports no catalogue and touches no filesystem.

import type { Locale } from "../i18n/locales.ts";
import { lensRoute, planRoute, unitRoute } from "../i18n/routes.ts";
import type { LensId, LensTree, Node, ResultFigures, Role, Table } from "./api/index.ts";

export const CHART_SLOTS = ["1", "2", "3", "4", "5", "6", "7", "8"] as const;
export type ChartSlot = (typeof CHART_SLOTS)[number] | "other";

export const MAX_INDIVIDUAL_SEGMENTS = 7;

export interface LensIndex {
	lens: LensId;
	root: Node;
	byId: Map<string, Node>;
	childrenByParent: Map<string, Node[]>;
	unitNodeBySlug: Map<string, Node>;
}

/** Index a flat LensTree for O(1) lookups by node id, parent id, and unit slug. */
export function indexLensTree(tree: LensTree): LensIndex {
	const byId = new Map<string, Node>();
	const childrenByParent = new Map<string, Node[]>();
	const unitNodeBySlug = new Map<string, Node>();
	let root: Node | undefined;

	for (const node of tree.nodes) {
		byId.set(node.id, node);
		if (node.kind === "root" && node.parent === null) {
			root = node;
		}
		if (node.parent !== null) {
			const list = childrenByParent.get(node.parent) ?? [];
			list.push(node);
			childrenByParent.set(node.parent, list);
		}
		if (node.kind === "unit" && node.unit) {
			unitNodeBySlug.set(node.unit.slug, node);
		}
	}

	if (!root) {
		throw new Error(`Lens "${tree.lens}" for ${tree.area.ars}/${tree.plan_year} has no root node.`);
	}

	return {
		lens: tree.lens,
		root,
		byId,
		childrenByParent,
		unitNodeBySlug,
	};
}

/** Return the result figures for the plan's own budget year (role === "plan"). */
export function getPlanFigure(figures: readonly ResultFigures[]): ResultFigures | undefined {
	return figures.find((entry) => entry.role === "plan");
}

/** Return a node's planned expenses in whole euros (0 if absent). */
export function getPlannedExpenses(node: Node): number {
	return getPlanFigure(node.figures)?.expenses ?? 0;
}

/** Sort sibling nodes by planned expenses descending, then German label order. */
export function sortChildrenByExpenses(children: readonly Node[]): Node[] {
	return [...children].sort(
		(a, b) => getPlannedExpenses(b) - getPlannedExpenses(a) || a.label.localeCompare(b.label, "de-DE"),
	);
}

/** Whether a node has at least one child in the given lens tree. */
export function hasChildren(index: LensIndex, nodeId: string): boolean {
	return (index.childrenByParent.get(nodeId)?.length ?? 0) > 0;
}

/** All nodes in the lens tree that have children (root first). */
export function getBranchNodes(index: LensIndex): Node[] {
	const result: Node[] = [];
	for (const node of index.byId.values()) {
		if (hasChildren(index, node.id)) {
			result.push(node);
		}
	}
	return result;
}

/** Ancestor chain from root down to nodeId inclusive. */
export function getTrail(index: LensIndex, nodeId: string): Node[] {
	const chain: Node[] = [];
	let current = index.byId.get(nodeId);
	while (current) {
		chain.unshift(current);
		current = current.parent !== null ? index.byId.get(current.parent) : undefined;
	}
	return chain;
}

/** Target address for a child row in the current lens (branch -> lens page, leaf unit -> unit page). */
export function getChildTargetHref(
	child: Node,
	index: LensIndex,
	locale: Locale,
	planYear: number,
	lens: LensId,
): string | undefined {
	if (hasChildren(index, child.id)) {
		return lensRoute(locale, planYear, lens, child.id);
	}
	if (child.kind === "unit" && child.unit) {
		return unitRoute(locale, planYear, child.unit.slug);
	}
	return undefined;
}

/**
 * Target address when switching from `currentNode` to `targetLens`:
 * if `currentNode` is a unit, keep the reader on that same unit (its branch page
 * in `targetLens` when it has children there, otherwise its unit detail page);
 * otherwise go to `targetLens`'s root.
 */
export function resolveLensSwitchHref(
	currentNode: Node,
	targetLens: LensId,
	targetIndex: LensIndex,
	locale: Locale,
	planYear: number,
): string {
	if (currentNode.kind === "unit" && currentNode.unit) {
		const match = targetIndex.unitNodeBySlug.get(currentNode.unit.slug);
		if (match) {
			if (hasChildren(targetIndex, match.id)) {
				return lensRoute(locale, planYear, targetLens, match.id);
			}
			return unitRoute(locale, planYear, currentNode.unit.slug);
		}
	}
	return lensRoute(locale, planYear, targetLens);
}

/**
 * Target address when switching from a way-down node to another budget year
 * under the same lens: keep the same node id when the target year has a branch
 * page with that id under the same lens, otherwise fall back to that year's
 * root of the lens.
 */
export function resolveLensYearSwitchHref(
	currentNode: Node,
	lens: LensId,
	targetIndex: LensIndex | null,
	locale: Locale,
	targetYear: number,
): string {
	if (!targetIndex) {
		return planRoute(locale, targetYear);
	}
	if (currentNode.kind === "root") {
		return lensRoute(locale, targetYear, lens);
	}
	if (targetIndex.byId.has(currentNode.id) && hasChildren(targetIndex, currentNode.id)) {
		return lensRoute(locale, targetYear, lens, currentNode.id);
	}
	return lensRoute(locale, targetYear, lens);
}

/**
 * Target address when switching from a unit page to another budget year:
 * keep the same unit slug where the target year has it, otherwise fall back
 * to that year's root of the task lens.
 */
export function resolveUnitYearSwitchHref(
	slug: string,
	targetHasUnit: boolean,
	locale: Locale,
	targetYear: number,
): string {
	if (targetHasUnit) {
		return unitRoute(locale, targetYear, slug);
	}
	return lensRoute(locale, targetYear, "task");
}

export interface RankedChildItem {
	node: Node;
	expenses: number;
	share: number;
	colorSlot: ChartSlot;
	segmentKey: string;
	href: string | undefined;
}

export interface ChartSegmentData {
	key: string;
	label: string;
	isOther: boolean;
	expenses: number;
	share: number;
	colorSlot: ChartSlot;
	href: string | undefined;
	figures: ResultFigures[];
}

export interface GroupedLevel {
	rows: RankedChildItem[];
	segments: ChartSegmentData[];
	totalExpenses: number;
}

function sumNodeFigures(nodes: readonly Node[]): ResultFigures[] {
	const template = nodes.find((n) => n.figures.length > 0)?.figures;
	if (!template) return [];
	return template.map((col, idx) => {
		let income = 0;
		let expenses = 0;
		let result = 0;
		let hasIncome = false;
		let hasExpenses = false;
		let hasResult = false;
		for (const node of nodes) {
			const fig = node.figures[idx];
			if (!fig) continue;
			if (fig.income !== null) {
				income += fig.income;
				hasIncome = true;
			}
			if (fig.expenses !== null) {
				expenses += fig.expenses;
				hasExpenses = true;
			}
			if (fig.result !== null) {
				result += fig.result;
				hasResult = true;
			}
		}
		return {
			fiscal_year: col.fiscal_year,
			role: col.role,
			income: hasIncome ? income : null,
			expenses: hasExpenses ? expenses : null,
			result: hasResult ? result : null,
		};
	});
}

/**
 * Rank children by planned expenses descending, assign chart colour slots
 * (--arbo-chart-1..7, and --arbo-chart-other for rows past 7), and combine any
 * children past the 7th into a single "other" segment while keeping every row.
 */
export function groupLevelChildren(
	children: readonly Node[],
	index: LensIndex,
	locale: Locale,
	planYear: number,
	lens: LensId,
	otherLabel: string,
	levelTotalExpenses?: number,
): GroupedLevel {
	const sorted = sortChildrenByExpenses(children);
	const childrenSum = sorted.reduce((sum, node) => sum + Math.max(0, getPlannedExpenses(node)), 0);
	const totalExpenses = levelTotalExpenses ?? childrenSum;
	const overflow = sorted.length > MAX_INDIVIDUAL_SEGMENTS;

	const rows: RankedChildItem[] = sorted.map((node, i) => {
		const expenses = getPlannedExpenses(node);
		const share = totalExpenses > 0 ? Math.max(0, expenses) / totalExpenses : 0;
		const inOther = overflow && i >= MAX_INDIVIDUAL_SEGMENTS;
		const colorSlot: ChartSlot = inOther ? "other" : CHART_SLOTS[i];
		const segmentKey = inOther ? "other" : String(i);
		return {
			node,
			expenses,
			share,
			colorSlot,
			segmentKey,
			href: getChildTargetHref(node, index, locale, planYear, lens),
		};
	});

	const segments: ChartSegmentData[] = [];
	const headCount = overflow ? MAX_INDIVIDUAL_SEGMENTS : sorted.length;
	for (let i = 0; i < headCount; i++) {
		const row = rows[i];
		segments.push({
			key: String(i),
			label: row.node.label,
			isOther: false,
			expenses: row.expenses,
			share: row.share,
			colorSlot: row.colorSlot,
			href: row.href,
			figures: row.node.figures,
		});
	}

	if (overflow) {
		const tailNodes = sorted.slice(MAX_INDIVIDUAL_SEGMENTS);
		const tailExpenses = tailNodes.reduce((sum, node) => sum + Math.max(0, getPlannedExpenses(node)), 0);
		segments.push({
			key: "other",
			label: otherLabel,
			isOther: true,
			expenses: tailExpenses,
			share: totalExpenses > 0 ? tailExpenses / totalExpenses : 0,
			colorSlot: "other",
			href: undefined,
			figures: sumNodeFigures(tailNodes),
		});
	}

	return { rows, segments, totalExpenses };
}

export interface OuterRingArc {
	startAngle: number;
	endAngle: number;
}

export interface OuterRingContext {
	/** Top-level slices of the whole budget (muted outer ring). */
	slices: OuterRingArc[];
	/** Highlighted arc representing the current node's share inside the whole budget. */
	highlight: OuterRingArc;
	/** Colour slot inherited from the node's top-level ancestor (or "other"). */
	colorSlot: ChartSlot;
	/** Share of the whole budget in [0, 1]. */
	shareOfWhole: number;
}

const TAU = Math.PI * 2;

/**
 * Compute the outer context ring for a non-root node: the muted ring shows the
 * whole budget's top-level slices, and the highlighted arc marks where this node
 * sits within its ancestor chain. Returns null for the root node or when the
 * root has zero planned expenses.
 */
export function computeOuterRingContext(index: LensIndex, nodeId: string): OuterRingContext | null {
	if (nodeId === index.root.id) return null;
	const rootExpenses = getPlannedExpenses(index.root);
	if (rootExpenses <= 0) return null;

	const trail = getTrail(index, nodeId);
	if (trail.length < 2) return null;

	const topChildren = sortChildrenByExpenses(index.childrenByParent.get(index.root.id) ?? []);
	const overflow = topChildren.length > MAX_INDIVIDUAL_SEGMENTS;

	const slices: OuterRingArc[] = [];
	const sliceBounds = new Map<string, { start: number; end: number; slot: ChartSlot }>();
	let cursor = 0;

	const headCount = overflow ? MAX_INDIVIDUAL_SEGMENTS : topChildren.length;
	for (let i = 0; i < headCount; i++) {
		const child = topChildren[i];
		const exp = Math.max(0, getPlannedExpenses(child));
		const span = (exp / rootExpenses) * TAU;
		const start = cursor;
		const end = cursor + span;
		slices.push({ startAngle: start, endAngle: end });
		sliceBounds.set(child.id, { start, end, slot: CHART_SLOTS[i] });
		cursor = end;
	}

	if (overflow) {
		const tailStart = cursor;
		let tailCursor = tailStart;
		for (let i = MAX_INDIVIDUAL_SEGMENTS; i < topChildren.length; i++) {
			const child = topChildren[i];
			const exp = Math.max(0, getPlannedExpenses(child));
			const span = (exp / rootExpenses) * TAU;
			sliceBounds.set(child.id, { start: tailCursor, end: tailCursor + span, slot: "other" });
			tailCursor += span;
		}
		slices.push({ startAngle: tailStart, endAngle: Math.min(TAU, tailCursor) });
	}

	const topAncestor = trail[1];
	const topInfo = sliceBounds.get(topAncestor.id);
	if (!topInfo) return null;

	// Narrow the angular interval step-by-step down the trail so deeper nodes sit inside their parent's slice.
	let hlStart = topInfo.start;
	let hlEnd = topInfo.end;

	for (let depth = 2; depth < trail.length; depth++) {
		const parent = trail[depth - 1];
		const target = trail[depth];
		const parentExp = Math.max(0, getPlannedExpenses(parent));
		if (parentExp <= 0) break;
		const siblings = sortChildrenByExpenses(index.childrenByParent.get(parent.id) ?? []);
		const parentSpan = hlEnd - hlStart;
		let subCursor = hlStart;
		for (const sib of siblings) {
			const sibSpan = (Math.max(0, getPlannedExpenses(sib)) / parentExp) * parentSpan;
			if (sib.id === target.id) {
				hlStart = subCursor;
				hlEnd = subCursor + sibSpan;
				break;
			}
			subCursor += sibSpan;
		}
	}

	const current = trail[trail.length - 1];
	const shareOfWhole = Math.max(0, getPlannedExpenses(current)) / rootExpenses;

	return {
		slices,
		highlight: { startAngle: hlStart, endAngle: hlEnd },
		colorSlot: topInfo.slot,
		shareOfWhole,
	};
}

export interface CsvHeaders {
	row: string;
	item: string;
	groups: string;
	label: string;
	page: string;
	columns: readonly string[];
}

function escapeCsvCell(value: string): string {
	if (/[",\r\n]/.test(value)) {
		return `"${value.replaceAll('"', '""')}"`;
	}
	return value;
}

/**
 * Serialize one budget table to RFC 4180 UTF-8 CSV:
 * one header line plus one line per table line, exact integer amounts, blank for null.
 */
export function serializeTableCsv(table: Table, headers: CsvHeaders): string {
	const headerRow = [headers.row, headers.item, headers.groups, headers.label, headers.page, ...headers.columns]
		.map(escapeCsvCell)
		.join(",");

	const dataRows = table.lines.map((line) => {
		const cells = [
			String(line.row),
			line.item ?? "",
			line.groups.join(" "),
			line.label,
			String(line.page),
			...line.amounts.map((amount) => (amount === null ? "" : String(amount))),
		];
		return cells.map(escapeCsvCell).join(",");
	});

	return `${[headerRow, ...dataRows].join("\n")}\n`;
}

export const SPARK_W = 96;
export const SPARK_H = 28;
const SPARK_PAD_X = 8;
const SPARK_PAD_Y = 6;

export interface SparklinePointGeometry {
	fiscalYear: number;
	role: Role;
	isActual: boolean;
	x: number;
	y: number;
}

export interface SparklineGeometry {
	paths: string[];
	points: SparklinePointGeometry[];
}

/**
 * Compute build-time SVG path segments and point coordinates for a period sparkline.
 * Null values break the line and omit a point; actual results are marked filled (isActual: true).
 */
export function computeSparklineGeometry(
	values: readonly (number | null)[],
	columns: readonly { fiscalYear: number; role: Role }[],
): SparklineGeometry {
	const nonNull = values.filter((v): v is number => v !== null);
	if (nonNull.length === 0 || columns.length === 0) {
		return { paths: [], points: [] };
	}
	const min = Math.min(...nonNull);
	const max = Math.max(...nonNull);
	const count = columns.length;
	const round1 = (n: number) => Math.round(n * 10) / 10;

	const points: SparklinePointGeometry[] = [];
	const paths: string[] = [];
	let currentSeg: { x: number; y: number }[] = [];

	const flush = () => {
		if (currentSeg.length >= 2) {
			const cmds = currentSeg.map((pt, idx) => `${idx === 0 ? "M" : "L"}${pt.x} ${pt.y}`);
			paths.push(cmds.join(" "));
		}
		currentSeg = [];
	};

	for (let i = 0; i < count; i++) {
		const val = values[i] ?? null;
		const col = columns[i];
		if (val === null) {
			flush();
			continue;
		}
		const x = round1(count === 1 ? SPARK_W / 2 : SPARK_PAD_X + (i / (count - 1)) * (SPARK_W - 2 * SPARK_PAD_X));
		const y = round1(
			max === min ? SPARK_H / 2 : SPARK_PAD_Y + (1 - (val - min) / (max - min)) * (SPARK_H - 2 * SPARK_PAD_Y),
		);
		points.push({
			fiscalYear: col.fiscalYear,
			role: col.role,
			isActual: col.role === "actual",
			x,
			y,
		});
		currentSeg.push({ x, y });
	}
	flush();

	return { paths, points };
}
