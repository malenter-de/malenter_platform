// Pure domain resolver and view-model builder for curated everyday topics
// (/{year}/themen/{topic}/ and /en/{year}/topics/{topic}/).
// Gathers matching framework codes and unit names from the task lens with
// ancestor-dominance deduplication (zero double-counting), computes exact
// totals equal to the sum of parts, builds LevelExplorer ring/list props, and
// builds a multi-year course whenever the topic's codes/units appear in >= 2 years.

import type { ExplorerRow, ExplorerSegment } from "../components/LevelExplorer.svelte";
import type { OverviewChartSlotInput } from "../components/YearsOverviewChart.svelte";
import type { FigureMode } from "../copy/explain-de.ts";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { tableCsvDataHref, topicRoute, topicYearsCsvFileName } from "../i18n/routes.ts";
import type { Budget, Node } from "./api/index.ts";
import {
	type ColumnRef,
	getChildTargetHref,
	getColumnExpensesOrNull,
	getColumnFigure,
	getNavigableYears,
	getPlanningYears,
	getTrail,
	hasPlanActualColumn,
	type LensIndex,
	MIN_SEGMENT_SHARE,
} from "./budget.ts";
import { type ChartSlot, INCOME_SLOT, MAX_SHADED_SEGMENTS, nodeColour, shadeForRank } from "./colours.ts";
import type { PlanSnapshot } from "./compare.ts";
import { formatEuroExact, formatEuroShort, formatShare, formatShareRounded } from "./format.ts";
import { buildSearchHaystack, normalizeSearchText } from "./search.ts";
import { fill } from "./text.ts";
import type { TopicConfig } from "./topics-toml.ts";
import { displayNodeLabel } from "./view-helpers.ts";

const MOVED_UNIT_PATTERN = /\bab\s+(\d{4})\s*:\s*([A-Za-z0-9./-]+)\b/i;

/** Parse a forwarding reference such as "Strandbad am Dieksee ab 2026: 440104" from a unit label. */
export function parseMovedUnitReference(label: string): { year: number; targetKey: string } | null {
	const match = label.match(MOVED_UNIT_PATTERN);
	if (!match) return null;
	return {
		year: Number.parseInt(match[1], 10),
		targetKey: match[2].trim(),
	};
}

/** True when a unit label points to another key and carries zero/unreported expenses in the active column. */
export function isMovedZeroUnit(node: Node, expenses: number | null): boolean {
	if (node.kind !== "unit") return false;
	if (expenses !== null && expenses !== 0) return false;
	return parseMovedUnitReference(node.label) !== null;
}

/** Return true when `nodeCode` matches a configured framework code pattern (exact, prefix, or trailing `.x` / `.*`). */
export function codeMatchesPattern(nodeCode: string | null | undefined, pattern: string): boolean {
	if (!nodeCode) return false;
	const cleanNode = nodeCode.trim().replace(/\.+$/, "");
	const cleanPat = pattern
		.trim()
		.replace(/\.(?:x|\*)$/i, "")
		.replace(/\.+$/, "");
	if (!cleanNode || !cleanPat) return false;
	return cleanNode === cleanPat || cleanNode.startsWith(`${cleanPat}.`);
}

/** Shared regex identifying building/property management labels across directory and topic views. */
const BUILDING_LABEL_RE = /geb[äa]ude|liegenschaft|grundst[üu]ck|hochbau|immobili/i;

/** Return true when `code` sits under the state framework's central management group 1.1.1. */
export function isCentralPropertyCode(code: string | null | undefined): boolean {
	if (!code) return false;
	return /^1\.1\.1(?:\.|$)/.test(code.trim());
}

export interface BuildingTwinCandidate {
	nodeKind: Node["kind"];
	code?: string | null;
	label?: string | null;
	groupLabel?: string | null;
	deptTrailLabels?: readonly string[];
	hasNonCentralTwin?: boolean;
}

/**
 * Single shared heuristic deciding whether a colliding unit twin should carry
 * the "Gebäude" / "Building" disambiguator.
 * - Matches explicit building/property labels in department ancestors, group, or unit name.
 * - When department hierarchy labels exist and none indicate building/property management
 *   (e.g. Hauptamt, Kämmerei, IT), never falsely tags a non-building 1.1.1 twin as a building.
 * - Only falls back to `1.1.1` + non-central twin when no department lens is available.
 */
export function isBuildingUnitTwin(candidate: BuildingTwinCandidate): boolean {
	if (candidate.nodeKind !== "unit") return false;
	const deptLabels = candidate.deptTrailLabels ?? [];
	if (deptLabels.some((lbl) => BUILDING_LABEL_RE.test(lbl))) return true;
	if (candidate.groupLabel && BUILDING_LABEL_RE.test(candidate.groupLabel)) return true;
	if (candidate.label && BUILDING_LABEL_RE.test(candidate.label)) return true;
	if (deptLabels.length > 0) return false;
	return Boolean(isCentralPropertyCode(candidate.code) && candidate.hasNonCentralTwin);
}

/** Collect ancestor department labels (excluding root and the leaf unit itself) by unit slug. */
export function buildDeptTrailBySlug(deptIndex: LensIndex | null | undefined): Map<string, string[]> {
	const map = new Map<string, string[]>();
	if (!deptIndex) return map;
	for (const node of deptIndex.byId.values()) {
		if (node.kind !== "unit" || !node.unit) continue;
		const trail = getTrail(deptIndex, node.id);
		const labels = trail
			.filter((step) => step.kind !== "root" && step.id !== node.id)
			.map((step) => step.label)
			.filter(Boolean);
		if (labels.length > 0) {
			map.set(node.unit.slug, labels);
		}
	}
	return map;
}

function escapeRegExp(str: string): string {
	return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function matchesWholePhrase(normalizedText: string, normalizedPattern: string): boolean {
	// Require a word boundary before the phrase and allow only short German
	// inflectional endings (e.g. Feuerwehr -> Feuerwehren, KiTa -> KiTas)
	// before a trailing boundary, blocking accidental mid-word/compound hits.
	const re = new RegExp(`(?:^|[^a-z0-9])${escapeRegExp(normalizedPattern)}(?:en|er|e|n|s)?(?:$|[^a-z0-9])`);
	return re.test(normalizedText);
}

/**
 * Return true when `node` matches a configured unit-name pattern on word/phrase
 * boundaries (case- and accent-insensitive), preventing accidental mid-word
 * substring matches such as "KiTa" inside "Mikita" or "Tourismus" inside
 * "Tourismusstatistik".
 */
export function unitNameMatchesPattern(node: Node, pattern: string): boolean {
	if (node.kind !== "unit") return false;
	const normPat = normalizeSearchText(pattern);
	if (!normPat) return false;
	const normLabel = normalizeSearchText(node.label);
	if (matchesWholePhrase(normLabel, normPat)) return true;
	if (node.unit?.name && matchesWholePhrase(normalizeSearchText(node.unit.name), normPat)) return true;
	return false;
}

export interface ResolvedTopicPart {
	node: Node;
	code: string | null;
	areaLabel: string | null;
	areaSlot: ChartSlot;
	income: number | null;
	expenses: number | null;
	result: number | null;
}

export interface ResolvedTopic {
	topic: TopicConfig;
	parts: ResolvedTopicPart[];
	totalIncome: number | null;
	totalExpenses: number | null;
	totalResult: number | null;
	/** Shared task-area colour slot when all parts belong to one area, else "neutral". */
	colorSlot: ChartSlot;
	/** Every matched node id and its descendant unit ids (used to attach topic synonyms in directory search). */
	coveredNodeIds: Set<string>;
}

/**
 * Build-time guard (review_3 M2): verify that every configured `codes` pattern
 * and every `unit_names` pattern in `topics` matches at least one non-root node
 * in at least one plan year's task lens. Throws an Error naming every dead entry.
 */
export function validateTopicsAgainstTrees(
	topics: readonly TopicConfig[],
	treesByPlanYear: ReadonlyMap<number, LensIndex>,
): void {
	if (topics.length === 0 || treesByPlanYear.size === 0) return;
	const allNodes: Node[] = [];
	for (const tree of treesByPlanYear.values()) {
		for (const node of tree.byId.values()) {
			if (node.kind !== "root") allNodes.push(node);
		}
	}
	const dead: string[] = [];
	for (const topic of topics) {
		for (const codePattern of topic.codes) {
			const matched = allNodes.some((node) => codeMatchesPattern(node.code ?? node.unit?.code, codePattern));
			if (!matched) {
				dead.push(`topic "${topic.id}": code "${codePattern}" matched no node in any plan year`);
			}
		}
		for (const namePattern of topic.unitNames) {
			const matched = allNodes.some((node) => unitNameMatchesPattern(node, namePattern));
			if (!matched) {
				dead.push(`topic "${topic.id}": unit_name "${namePattern}" matched no unit in any plan year`);
			}
		}
	}
	if (dead.length > 0) {
		throw new Error(`Dead entries in topics.toml:\n- ${dead.join("\n- ")}`);
	}
}

/** Return the primary numeric amount for a resolved topic part according to the topic's declared measure. */
export function topicPartMeasure(part: ResolvedTopicPart, measure: TopicConfig["measure"]): number | null {
	return measure === "income" ? part.income : part.expenses;
}

/** Return the primary numeric total for a resolved topic according to the topic's declared measure. */
export function resolvedTopicTotal(resolved: ResolvedTopic): number | null {
	return resolved.topic.measure === "income" ? resolved.totalIncome : resolved.totalExpenses;
}

/**
 * Resolve one curated topic against a plan's task lens for a specific column.
 * Applies ancestor-dominance deduplication so matching both a group and its
 * child units never double-counts, and skips moved 0 € forwarding shells.
 */
export function resolveTopicParts(topic: TopicConfig, taskIndex: LensIndex | null, col: ColumnRef): ResolvedTopic {
	const empty: ResolvedTopic = {
		topic,
		parts: [],
		totalIncome: null,
		totalExpenses: null,
		totalResult: null,
		colorSlot: "neutral",
		coveredNodeIds: new Set(),
	};
	if (!taskIndex) return empty;

	const matchedIds = new Set<string>();
	for (const node of taskIndex.byId.values()) {
		if (node.kind === "root") continue;
		const nodeExpenses = getColumnExpensesOrNull(node, col);
		if (isMovedZeroUnit(node, nodeExpenses)) continue;

		const nodeCode = node.code ?? node.unit?.code ?? null;
		const byCode = topic.codes.some((pat) => codeMatchesPattern(nodeCode, pat));
		const byName = !byCode && topic.unitNames.some((pat) => unitNameMatchesPattern(node, pat));
		if (byCode || byName) {
			matchedIds.add(node.id);
		}
	}

	if (matchedIds.size === 0) return empty;

	// Ancestor-dominance: drop any matched node whose ancestor is also matched.
	const keptNodes: Node[] = [];
	for (const id of matchedIds) {
		const node = taskIndex.byId.get(id);
		if (!node) continue;
		let ancestorId = node.parent;
		let shadowed = false;
		while (ancestorId !== null) {
			if (matchedIds.has(ancestorId)) {
				shadowed = true;
				break;
			}
			ancestorId = taskIndex.byId.get(ancestorId)?.parent ?? null;
		}
		if (!shadowed) {
			keptNodes.push(node);
		}
	}

	// Collect all covered node ids (kept nodes + their descendants) for directory synonym tagging.
	const coveredNodeIds = new Set<string>();
	const walkDescendants = (nodeId: string) => {
		coveredNodeIds.add(nodeId);
		for (const child of taskIndex.childrenByParent.get(nodeId) ?? []) {
			walkDescendants(child.id);
		}
	};
	for (const node of keptNodes) {
		walkDescendants(node.id);
	}

	const measure = topic.measure ?? "expenses";
	const parts: ResolvedTopicPart[] = keptNodes
		.map((node) => {
			const fig = getColumnFigure(node.figures, col);
			const trail = getTrail(taskIndex, node.id);
			const areaNode = trail.find((step) => step.kind === "area");
			return {
				node,
				code: node.code ?? node.unit?.code ?? null,
				areaLabel: areaNode?.label ?? null,
				areaSlot: measure === "income" ? INCOME_SLOT : nodeColour(taskIndex, node.id).slot,
				income: fig?.income ?? null,
				expenses: fig?.expenses ?? null,
				result: fig?.result ?? null,
			};
		})
		.sort((a, b) => {
			const av = topicPartMeasure(a, measure);
			const bv = topicPartMeasure(b, measure);
			if (av === null && bv !== null) return 1;
			if (av !== null && bv === null) return -1;
			if (av !== null && bv !== null && bv !== av) return bv - av;
			return a.node.label.localeCompare(b.node.label, "de-DE");
		});

	const sumNullable = (getter: (p: ResolvedTopicPart) => number | null): number | null => {
		let total = 0;
		let hasAny = false;
		for (const part of parts) {
			const val = getter(part);
			if (val !== null) {
				total += val;
				hasAny = true;
			}
		}
		return hasAny ? total : null;
	};

	const uniqueSlots = new Set(parts.map((p) => p.areaSlot));
	const colorSlot: ChartSlot =
		measure === "income" ? INCOME_SLOT : uniqueSlots.size === 1 ? ([...uniqueSlots][0] ?? "neutral") : "neutral";

	return {
		topic,
		parts,
		totalIncome: sumNullable((p) => p.income),
		totalExpenses: sumNullable((p) => p.expenses),
		totalResult: sumNullable((p) => p.result),
		colorSlot,
		coveredNodeIds,
	};
}

/** Return the localized display name of a topic. */
export function topicDisplayName(topic: TopicConfig, locale: Locale): string {
	return locale === "de" ? topic.nameDe : topic.nameEn;
}

/** Return the localized optional description of a topic. */
export function topicDisplayDescription(topic: TopicConfig, locale: Locale): string | undefined {
	return locale === "de" ? topic.descriptionDe : topic.descriptionEn;
}

/** Build the normalized search text for a topic (both languages' names, synonyms, and matched parts). */
export function buildTopicSearchText(resolved: ResolvedTopic): string {
	const { topic, parts } = resolved;
	const tokens: (string | null | undefined)[] = [
		topic.id,
		topic.nameDe,
		topic.nameEn,
		topic.descriptionDe,
		topic.descriptionEn,
		...topic.synonymsDe,
		...topic.synonymsEn,
		...topic.codes,
		...topic.unitNames,
	];
	for (const part of parts) {
		tokens.push(part.node.label, part.code, part.code?.replaceAll(".", ""), part.node.unit?.key);
	}
	return buildSearchHaystack(tokens);
}

export interface HomeTopicLink {
	id: string;
	name: string;
	href: string;
	partCount: number;
}

/** Prepare the compact "Häufig gesucht" / "Frequently searched" topic links for the start page. */
export function prepareHomeTopics(
	topics: readonly TopicConfig[],
	taskIndex: LensIndex | null,
	col: ColumnRef,
	fiscalYear: number,
	locale: Locale,
): HomeTopicLink[] {
	if (!taskIndex || topics.length === 0) return [];
	const links: HomeTopicLink[] = [];
	for (const topic of topics) {
		const resolved = resolveTopicParts(topic, taskIndex, col);
		if (resolved.parts.length === 0) continue;
		links.push({
			id: topic.id,
			name: topicDisplayName(topic, locale),
			href: topicRoute(locale, fiscalYear, topic.id),
			partCount: resolved.parts.length,
		});
	}
	return links;
}

export interface TopicExplorerModel {
	pictureSwitchLegend: string;
	pictureRingLabel: string;
	pictureBarsLabel: string;
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
	rows: ExplorerRow[];
	segments: ExplorerSegment[];
	otherNote?: string;
	expensesBasisSummary: string;
	expensesBasisNote: string;
}

/** Prepare LevelExplorer ring/bars + ranked list props for a topic's parts. */
export function prepareTopicExplorer(
	resolved: ResolvedTopic,
	taskIndex: LensIndex,
	fiscalYear: number,
	locale: Locale,
	isActual: boolean,
	deptIndex: LensIndex | null = null,
): TopicExplorerModel {
	const t = copy[locale];
	const exp = t.explorer;
	const mode: FigureMode = isActual ? "actual" : "planned";
	const measure = resolved.topic.measure ?? "expenses";
	const isIncome = measure === "income";
	const primaryTotal = resolvedTopicTotal(resolved) ?? 0;
	const positiveTotal = resolved.parts.reduce((sum, p) => {
		const v = topicPartMeasure(p, measure);
		return sum + (v && v > 0 ? v : 0);
	}, 0);
	const shareDenom = primaryTotal > 0 ? primaryTotal : positiveTotal;

	// Detect equal-name parts inside the same topic (e.g. "Strandbad am Dieksee" building vs operating).
	const partsByLabel = new Map<string, ResolvedTopicPart[]>();
	for (const part of resolved.parts) {
		const list = partsByLabel.get(part.node.label) ?? [];
		list.push(part);
		partsByLabel.set(part.node.label, list);
	}
	const deptTrailBySlug = buildDeptTrailBySlug(deptIndex);

	// Count individual segments: max 5 shaded segments (or 6 if only 1 extra would remain) with share >= 2%.
	const positiveParts = resolved.parts.filter((p) => {
		const v = topicPartMeasure(p, measure);
		return v !== null && v > 0;
	});
	let individualCount = 0;
	if (positiveParts.length <= MAX_SHADED_SEGMENTS) {
		individualCount = positiveParts.length;
	} else {
		for (let i = 0; i < Math.min(MAX_SHADED_SEGMENTS, positiveParts.length); i++) {
			const share = positiveTotal > 0 ? (topicPartMeasure(positiveParts[i], measure) ?? 0) / positiveTotal : 0;
			if (share >= MIN_SEGMENT_SHARE) {
				individualCount += 1;
			}
		}
		if (positiveParts.length - individualCount === 1) {
			individualCount = positiveParts.length;
		}
	}

	const individualIds = new Set(positiveParts.slice(0, individualCount).map((p) => p.node.id));
	const rankBySlot = new Map<ChartSlot, number>();
	const rows: ExplorerRow[] = [];
	const segments: ExplorerSegment[] = [];
	let otherValue = 0;
	let otherCount = 0;

	for (const part of resolved.parts) {
		const disp = displayNodeLabel(part.node, locale, taskIndex);
		const href = getChildTargetHref(part.node, taskIndex, locale, fiscalYear, "task", "default");
		const partAmount = topicPartMeasure(part, measure);
		const reported = partAmount !== null;
		const val = partAmount ?? 0;
		const share = reported && shareDenom > 0 ? val / shareDenom : 0;
		const inRing = individualIds.has(part.node.id);
		const slotRank = rankBySlot.get(part.areaSlot) ?? 0;
		rankBySlot.set(part.areaSlot, slotRank + 1);
		const shade = shadeForRank(slotRank);

		// Build a helpful disambiguator when two parts share the exact same name (e.g. building vs operating unit),
		// keeping both the visible link text and ring label unique (WCAG 2.4.4).
		const siblings = partsByLabel.get(part.node.label) ?? [];
		const collides = siblings.length > 1;
		let rowLabel = disp.label;
		let subLabel: string | undefined;
		let subLabelLang: string | undefined;
		if (collides) {
			const hasNonCentralTwin = siblings.some((s) => !isCentralPropertyCode(s.code));
			const trail = getTrail(taskIndex, part.node.id);
			const groupNode = trail.find((step) => step.kind === "group");
			const deptTrailLabels = part.node.unit?.slug ? deptTrailBySlug.get(part.node.unit.slug) : undefined;
			const isBuilding = isBuildingUnitTwin({
				nodeKind: part.node.kind,
				code: part.code,
				label: part.node.label,
				groupLabel: groupNode?.label,
				deptTrailLabels,
				hasNonCentralTwin,
			});
			if (isBuilding) {
				rowLabel = `${disp.label} (${t.directory.buildingTag})`;
				subLabel = part.areaLabel ? `${t.directory.buildingTag} · ${part.areaLabel}` : t.directory.buildingTag;
			} else if (part.areaLabel) {
				rowLabel = `${disp.label} (${part.areaLabel})`;
				subLabel = part.areaLabel;
				subLabelLang = locale === "de" ? undefined : "de";
			} else if (part.code) {
				rowLabel = `${disp.label} (${part.code})`;
				subLabel = fill(t.topics.partCodePrefix, { code: part.code });
			}
		} else if (part.areaLabel) {
			subLabel = part.areaLabel;
			subLabelLang = locale === "de" ? undefined : "de";
		}

		const segmentKey = inRing ? part.node.id : reported && val > 0 ? "other" : part.node.id;
		rows.push({
			id: part.node.id,
			label: rowLabel,
			labelLang: disp.labelLang,
			amountShort: reported ? formatEuroShort(val, locale) : t.lensView.notReported,
			amountExact: reported ? formatEuroExact(val, locale) : t.lensView.notReported,
			shareLabel: reported && shareDenom > 0 ? formatShare(share, locale) : "—",
			share: reported && val > 0 ? share : 0,
			colorSlot: part.areaSlot,
			colorShade: shade,
			segmentKey,
			href,
			subLabel,
			ringSubLabel: !inRing && reported && val > 0 ? exp.otherRowTag : undefined,
			subLabelLang,
			reported,
		});

		if (inRing) {
			segments.push({
				key: part.node.id,
				label: rowLabel,
				shortLabel: rowLabel.length > 26 ? `${rowLabel.slice(0, 24).trimEnd()}…` : rowLabel,
				labelLang: disp.labelLang,
				isOther: false,
				amountShort: formatEuroShort(val, locale),
				amountExact: formatEuroExact(val, locale),
				shareLabel: formatShare(share, locale),
				shareDirectLabel: formatShareRounded(share, locale),
				share,
				value: val,
				colorSlot: part.areaSlot,
				colorShade: shade,
				href,
			});
		} else if (reported && val > 0) {
			otherValue += val;
			otherCount += 1;
		}
	}

	let otherNote: string | undefined;
	if (otherCount >= 2 && otherValue > 0 && positiveTotal > 0) {
		const otherShare = otherValue / positiveTotal;
		const otherLabel = fill(exp.otherSegmentWithCount, { label: exp.otherSegment, count: otherCount });
		segments.push({
			key: "other",
			label: otherLabel,
			shortLabel: otherLabel,
			isOther: true,
			amountShort: formatEuroShort(otherValue, locale),
			amountExact: formatEuroExact(otherValue, locale),
			shareLabel: formatShare(otherShare, locale),
			shareDirectLabel: formatShareRounded(otherShare, locale),
			share: otherShare,
			value: otherValue,
			colorSlot: "other",
			href: "#rest",
		});
		otherNote = fill(exp.otherRingNote, {
			label: exp.otherSegment,
			count: otherCount,
			share: formatShare(otherShare, locale),
		});
	}

	const exactTotal = formatEuroExact(primaryTotal, locale);
	const shortTotal = formatEuroShort(primaryTotal, locale);

	return {
		pictureSwitchLegend: exp.pictureSwitchLegend,
		pictureRingLabel: exp.pictureRing,
		pictureBarsLabel: exp.pictureBars,
		centreAmountShort: shortTotal,
		centreAmountExact: exactTotal,
		centreLabel: fill(isIncome ? t.topics.ringCentreIncomeLabel[mode] : t.topics.ringCentreLabel[mode], {
			year: fiscalYear,
		}),
		sumSummaryPrefix: exp.sumPrefix,
		sumSummaryAmount: shortTotal,
		sumSummaryDetail: fill(exp.sumDetail, { exactAmount: exactTotal }),
		rows,
		segments,
		otherNote,
		expensesBasisSummary: exp.ringBasisSummary,
		expensesBasisNote: isIncome ? t.topics.explainerIncome : t.topics.explainer,
	};
}

export interface TopicYearRow {
	year: number;
	isPlanning: boolean;
	href?: string;
	actualExpenses: number | null;
	actualShort: string | null;
	actualExact: string | null;
	plannedExpenses: number | null;
	plannedShort: string | null;
	plannedExact: string | null;
	planningExpenses: number | null;
	planningShort: string | null;
	planningExact: string | null;
	partCount: number;
}

export interface TopicYearsModel {
	show: boolean;
	colorSlot: ChartSlot;
	slots: OverviewChartSlotInput[];
	rows: TopicYearRow[];
	hasAnyPlanning: boolean;
	hasPartCountVariation: boolean;
	chartAltSentence: string;
	csvHref: string;
	csvFileName: string;
}

function csvCell(value: string | number | null | undefined): string {
	if (value === null || value === undefined) return "";
	const str = String(value);
	if (/[",\r\n]/.test(str)) {
		return `"${str.replaceAll('"', '""')}"`;
	}
	return str;
}

/**
 * Compute a topic's course across all released fiscal years (actual, planned,
 * and planning where available). Shown when the topic matches in >= 2 years.
 */
export function prepareTopicYears(
	topic: TopicConfig,
	budget: Budget,
	snapshots: ReadonlyMap<number, PlanSnapshot>,
	locale: Locale,
	colorSlot: ChartSlot,
): TopicYearsModel {
	const t = copy[locale];
	const ov = t.overview;
	const topicName = topicDisplayName(topic, locale);
	const navigable = getNavigableYears(budget);
	const planningYears = getPlanningYears(budget);

	const rowsByYear = new Map<number, TopicYearRow>();

	const isIncome = (topic.measure ?? "expenses") === "income";
	for (const fy of navigable) {
		let actualExpenses: number | null = null;
		let plannedExpenses: number | null = null;
		let bestPartCount = 0;

		if (hasPlanActualColumn(fy)) {
			const bestSnap = snapshots.get(fy.best.plan_year);
			if (bestSnap?.taskIndex) {
				const res = resolveTopicParts(topic, bestSnap.taskIndex, {
					fiscalYear: fy.fiscal_year,
					role: fy.best.role,
				});
				if (res.parts.length > 0) {
					actualExpenses = resolvedTopicTotal(res);
					bestPartCount = res.parts.length;
				}
			}
		}

		if (fy.planned) {
			const planSnap = snapshots.get(fy.planned.plan_year);
			if (planSnap?.taskIndex) {
				const res = resolveTopicParts(topic, planSnap.taskIndex, {
					fiscalYear: fy.fiscal_year,
					role: fy.planned.role,
				});
				if (res.parts.length > 0) {
					plannedExpenses = resolvedTopicTotal(res);
					if (bestPartCount === 0) bestPartCount = res.parts.length;
				}
			}
		}

		if (actualExpenses === null && plannedExpenses === null) continue;
		rowsByYear.set(fy.fiscal_year, {
			year: fy.fiscal_year,
			isPlanning: false,
			href: topicRoute(locale, fy.fiscal_year, topic.id),
			actualExpenses,
			actualShort: actualExpenses !== null ? formatEuroShort(actualExpenses, locale) : null,
			actualExact: actualExpenses !== null ? formatEuroExact(actualExpenses, locale) : null,
			plannedExpenses,
			plannedShort: plannedExpenses !== null ? formatEuroShort(plannedExpenses, locale) : null,
			plannedExact: plannedExpenses !== null ? formatEuroExact(plannedExpenses, locale) : null,
			planningExpenses: null,
			planningShort: null,
			planningExact: null,
			partCount: bestPartCount,
		});
	}

	for (const fy of planningYears) {
		const snap = snapshots.get(fy.best.plan_year);
		if (!snap?.taskIndex) continue;
		const res = resolveTopicParts(topic, snap.taskIndex, {
			fiscalYear: fy.fiscal_year,
			role: fy.best.role,
		});
		const planningTotal = resolvedTopicTotal(res);
		if (res.parts.length === 0 || planningTotal === null) continue;
		rowsByYear.set(fy.fiscal_year, {
			year: fy.fiscal_year,
			isPlanning: true,
			actualExpenses: null,
			actualShort: null,
			actualExact: null,
			plannedExpenses: null,
			plannedShort: null,
			plannedExact: null,
			planningExpenses: planningTotal,
			planningShort: formatEuroShort(planningTotal, locale),
			planningExact: formatEuroExact(planningTotal, locale),
			partCount: res.parts.length,
		});
	}

	const rows = [...rowsByYear.values()].sort((a, b) => a.year - b.year);
	const nonPlanningCount = rows.filter((r) => !r.isPlanning).length;
	const show = rows.length >= 2 && nonPlanningCount >= 1;
	const hasAnyPlanning = rows.some((r) => r.isPlanning);
	const distinctPartCounts = new Set(rows.map((r) => r.partCount));
	const hasPartCountVariation = distinctPartCounts.size > 1;

	const slots: OverviewChartSlotInput[] = [];
	const altPoints: string[] = [];
	if (rows.length > 0) {
		const minY = rows[0].year;
		const maxY = rows[rows.length - 1].year;
		for (let y = minY; y <= maxY; y++) {
			const row = rowsByYear.get(y);
			if (!row) {
				slots.push({
					year: y,
					present: false,
					actualExpenses: null,
					actualShort: null,
					plannedExpenses: null,
					plannedShort: null,
					hasHeldBack: false,
					heldBackText: null,
					markAlt: `${y}: ${t.lensView.notReported}`,
				});
				continue;
			}
			const parts: string[] = [];
			if (row.actualShort) parts.push(fill(ov.chartPointActual, { amount: row.actualShort }));
			if (row.plannedShort) parts.push(fill(ov.chartPointPlanned, { amount: row.plannedShort }));
			if (row.planningShort) parts.push(fill(ov.chartPointPlanning, { amount: row.planningShort }));
			const markAlt = `${y}: ${parts.join(", ")}`;
			altPoints.push(markAlt);
			slots.push({
				year: y,
				present: true,
				href: row.href,
				actualExpenses: row.actualExpenses,
				actualShort: row.actualShort,
				plannedExpenses: row.plannedExpenses,
				plannedShort: row.plannedShort,
				planningExpenses: row.planningExpenses,
				planningShort: row.planningShort,
				hasHeldBack: false,
				heldBackText: null,
				markAlt,
			});
		}
	}

	const csvHeader = [
		ov.csvColYear,
		isIncome ? t.topics.yearsCsvColIncomeActual : ov.csvColActual,
		isIncome ? t.topics.yearsCsvColIncomePlanned : ov.csvColPlanned,
		...(hasAnyPlanning ? [isIncome ? t.topics.yearsCsvColIncomePlanning : t.trend.csvColPlanning] : []),
		t.topics.yearsCsvColParts,
	];
	const csvLines = [
		csvHeader.map(csvCell).join(","),
		...rows.map((row) =>
			[
				row.year,
				row.actualExpenses,
				row.plannedExpenses,
				...(hasAnyPlanning ? [row.planningExpenses] : []),
				row.partCount,
			]
				.map(csvCell)
				.join(","),
		),
	];
	const csv = `\uFEFF${csvLines.join("\r\n")}\r\n`;

	return {
		show,
		colorSlot,
		slots,
		rows,
		hasAnyPlanning,
		hasPartCountVariation,
		chartAltSentence: `${fill(isIncome ? t.topics.yearsChartAltPrefixIncome : t.topics.yearsChartAltPrefix, { topicName })} ${altPoints.join("; ")}.`,
		csvHref: tableCsvDataHref(csv),
		csvFileName: topicYearsCsvFileName(locale, topic.id),
	};
}
