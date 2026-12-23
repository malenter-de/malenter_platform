// Pure domain resolver and view-model builder for curated everyday topics
// (/{year}/themen/{topic}/ and /en/{year}/topics/{topic}/).
// Gathers matching framework codes and unit names from the task lens with
// ancestor-dominance deduplication (zero double-counting), supports account-line
// item topics (e.g. levies, individual taxes/grants) and whole-budget interest
// topics, computes own income and municipal subsidy for expense topics, builds
// LevelExplorer ring/list props, detects composition changes across years, and
// derives a comparable core series plus multi-year per-item courses.

import type { ExplorerRow, ExplorerSegment } from "../components/LevelExplorer.svelte";
import type { OverviewChartSlotInput, OverviewChartYTick } from "../components/YearsOverviewChart.svelte";
import type { FigureMode } from "../copy/explain-de.ts";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	tableCsvDataHref,
	topicItemsCsvFileName,
	topicOriginalItemsCsvFileName,
	topicRoute,
	topicYearsCsvFileName,
} from "../i18n/routes.ts";
import { formatChartAccountLabel } from "./accounts-chart.ts";
import { ACCOUNTS_FEEDS_FINANCIAL } from "./accounts-kinds.ts";
import type {
	AnnualAccounts,
	Budget,
	Document,
	Node,
	SupplementRef,
	Table,
	TaxOverview,
	UnitDetail,
} from "./api/index.ts";
import {
	type ColumnRef,
	getChildTargetHref,
	getColumnExpensesOrNull,
	getColumnFigure,
	getColumnFigureIndex,
	getNavigableYears,
	getPlanningYears,
	getTrail,
	hasAccountsResult,
	hasPlanActualColumn,
	type LensIndex,
	MIN_SEGMENT_SHARE,
	sumAmounts,
} from "./budget.ts";
import { type ChartSlot, INCOME_SLOT, incomeColour, MAX_SHADED_SEGMENTS, nodeColour, shadeForRank } from "./colours.ts";
import type { PlanSnapshot } from "./compare.ts";
import { FEEDS_FINANCIAL, FEEDS_ORDINARY_EXPENSES, FEEDS_ORDINARY_INCOME } from "./explain.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatOrdinal,
	formatShare,
	formatShareRounded,
	formatSignedChangeExact,
} from "./format.ts";
import type { AccountUnitSource, TaxOverviewFallbackMeta } from "./income.ts";
import {
	type ItemCourseBasis,
	type PreparedItemsCourse,
	prepareItemsCourseModel,
	type RawItemCourseSeries,
	type RawItemCourseYear,
} from "./items-course.ts";
import { buildSearchHaystack, normalizeSearchText } from "./search.ts";
import { sumSentence } from "./sum-sentence.ts";
import {
	buildAccountLinesSupplementNotice,
	buildChildrenSupplementNotice,
	buildInterestTopicSupplementNotice,
	buildPartialDroppedTopicNotice,
	type DroppedOriginalItemRowView,
	type DroppedOriginalItemsTableModel,
	extractNodeInterestPaidSupplement,
	getLatestSupplement,
	type MultiYearSupplementEntry,
	type SupplementNoticeData,
} from "./supplements.ts";
import {
	resolveAcceptedTaxOverviewRow,
	resolveTaxOverviewPartialRow,
	resolveUnitAccountLabel,
} from "./tax-overview.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
import type { TopicConfig } from "./topics-toml.ts";
import { displayNodeLabel } from "./view-helpers.ts";

/** Maximum number of curated topic links shown in the start-page "Häufig gesucht" row. */
export const MAX_HOME_TOPICS = 8;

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
	const re = new RegExp(`(?:^|[^a-z0-9])${escapeRegExp(normalizedPattern)}(?:en|er|e|n|s)?(?:$|[^a-z0-9])`);
	return re.test(normalizedText);
}

/**
 * Return true when `node` matches a configured unit-name pattern on word/phrase
 * boundaries (case- and accent-insensitive).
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

/** Return true when an account line matches a configured `items` selector (account number or label pattern). */
export function itemMatchesPattern(line: { item: string | null; label: string }, pattern: string): boolean {
	const cleanPat = pattern.trim();
	if (!cleanPat) return false;
	if (/^\d+$/.test(cleanPat)) {
		const itemCode = line.item?.trim() ?? "";
		return itemCode.length > 0 && (itemCode === cleanPat || itemCode.startsWith(cleanPat));
	}
	const normPat = normalizeSearchText(cleanPat);
	if (!normPat) return false;
	return normalizeSearchText(line.label).includes(normPat);
}

/** True when a topic breaks down matched units into individual printed account lines. */
export function isTopicItemsMode(topic: TopicConfig): boolean {
	return Boolean(topic.items && topic.items.length > 0);
}

/** Extract gross interest paid (sign -1) and interest income (sign +1) from a node's `feeds === 22` rows in `col`. */
export function extractNodeFinancialInterest(
	node: Node | null | undefined,
	col: ColumnRef,
): { paid: number | null; received: number | null } {
	if (!node?.kinds || node.kinds.length === 0) return { paid: null, received: null };
	const colIdx = getColumnFigureIndex(node.figures, col);
	if (colIdx === -1) return { paid: null, received: null };
	// Single source of truth for gross interest paid (`feeds === 22`, `sign === -1`),
	// shared with supplement notices so page figures and notices can never drift apart.
	const paid = extractNodeInterestPaidSupplement(node, col)?.inForce ?? null;
	let receivedSum = 0;
	let hasReceived = false;
	for (const kind of node.kinds) {
		if (kind.feeds !== FEEDS_FINANCIAL || kind.sign !== 1) continue;
		const amt = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
		if (amt === null) continue;
		receivedSum += amt;
		hasReceived = true;
	}
	return {
		paid,
		received: hasReceived ? receivedSum : null,
	};
}

/** Extract gross interest paid and interest income from released annual accounts (`feeds === 21`). */
export function extractAccountsInterest(accounts: AnnualAccounts | null | undefined): {
	paid: number | null;
	received: number | null;
} {
	if (!accounts || accounts.result.length === 0) return { paid: null, received: null };
	const colIdx = accounts.columns.findIndex((c) => c.fiscal_year === accounts.fiscal_year && c.role === "actual");
	if (colIdx === -1) return { paid: null, received: null };
	let paidSum = 0;
	let hasPaid = false;
	let receivedSum = 0;
	let hasReceived = false;
	for (const kind of accounts.result) {
		if (kind.feeds !== ACCOUNTS_FEEDS_FINANCIAL) continue;
		const amt = colIdx < kind.amounts.length ? (kind.amounts[colIdx] ?? null) : null;
		if (amt === null) continue;
		if (kind.sign === -1) {
			paidSum += amt;
			hasPaid = true;
		} else if (kind.sign === 1) {
			receivedSum += amt;
			hasReceived = true;
		}
	}
	return {
		paid: hasPaid ? paidSum : null,
		received: hasReceived ? receivedSum : null,
	};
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
	/** For expense topics: expenses minus own income (subsidy funded from general revenue). */
	totalSubsidy: number | null;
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

/**
 * Build-time guard (review_1 F1): verify that every configured `items` selector
 * in `topics.toml` matches at least one non-zero printed account line across
 * all released plan years that carry detailed unit breakdowns.
 */
export function validateTopicItemsAgainstDetails(
	topics: readonly TopicConfig[],
	treesByPlanYear: ReadonlyMap<number, LensIndex>,
	detailsByPlanYear: ReadonlyMap<number, ReadonlyMap<string, UnitDetail>>,
): void {
	if (topics.length === 0 || treesByPlanYear.size === 0 || detailsByPlanYear.size === 0) return;
	const dead: string[] = [];

	for (const topic of topics) {
		const patterns = topic.items ?? [];
		if (patterns.length === 0) continue;

		const lines: { item: string | null; label: string; hasNonZero: boolean }[] = [];
		for (const [planYear, tree] of treesByPlanYear.entries()) {
			const details = detailsByPlanYear.get(planYear);
			if (!details || details.size === 0) continue;

			const leafUnits = new Map<string, Node>();
			for (const col of tree.root.figures) {
				const res = resolveTopicParts(topic, tree, { fiscalYear: col.fiscal_year, role: col.role });
				for (const leaf of collectTopicLeafUnits(res, tree)) {
					if (leaf.unit?.slug && !leafUnits.has(leaf.unit.slug)) {
						leafUnits.set(leaf.unit.slug, leaf);
					}
				}
			}

			for (const [slug, unitNode] of leafUnits.entries()) {
				const detail = details.get(slug);
				if (!detail) continue;
				const tablesByRow = pickDetailedTablesByRow(detail, topic.measure, unitNode);
				for (const [rowNo, table] of tablesByRow.entries()) {
					for (const line of table.lines) {
						if (line.row !== rowNo || line.item === null || line.breakdown === false) continue;
						const hasNonZero =
							line.amounts.some((a) => a !== null && a !== 0) ||
							(line.replaced ?? []).some((r) => r?.amount_eur != null && r.amount_eur !== 0);
						lines.push({ item: line.item, label: line.label, hasNonZero });
					}
				}
			}
		}

		// Simplified fixtures without detailed breakdown tables have no lines to check.
		if (lines.length === 0) continue;

		for (const pat of patterns) {
			const matched = lines.some((line) => line.hasNonZero && itemMatchesPattern(line, pat));
			if (!matched) {
				dead.push(`topic "${topic.id}": item "${pat}" matched no non-zero account line in any detailed plan year`);
			}
		}
	}

	if (dead.length > 0) {
		throw new Error(`Dead items entries in topics.toml:\n- ${dead.join("\n- ")}`);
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

export interface TopicMatchedNodes {
	/** Deduplicated nodes matching `topic` in `col` (including units cut to 0 € by a supplement). */
	keptNodes: Node[];
	/** Every matched node id and its descendant unit ids (used for directory synonym tagging). */
	coveredNodeIds: Set<string>;
}

/**
 * Single shared selector deciding which nodes of `taskIndex` belong to `topic`
 * in `col`, used by both the topic ring (`resolveTopicParts`) and its
 * supplement notice (hh-supp-notices review L2).
 *
 * Applies `isMovedZeroUnit` filtering and ancestor-dominance deduplication so
 * matching both a group and its child units never double-counts. Does NOT drop
 * units whose expenses were cut to 0 € (callers that build the ring filter 0 €
 * placeholders afterwards while supplement notices still see the cut unit).
 */
export function collectTopicMatchedNodes(
	topic: TopicConfig,
	taskIndex: LensIndex | null,
	col: ColumnRef,
): TopicMatchedNodes {
	if (!taskIndex) return { keptNodes: [], coveredNodeIds: new Set() };
	const measure = topic.measure ?? "expenses";

	if (measure === "interest") {
		const keptNodes: Node[] = [];
		const coveredNodeIds = new Set<string>();
		for (const node of taskIndex.byId.values()) {
			if (node.kind === "root") continue;
			const nodeCode = node.code ?? node.unit?.code ?? null;
			if (topic.codes.some((pat) => codeMatchesPattern(nodeCode, pat))) {
				coveredNodeIds.add(node.id);
			}
			if (node.kind !== "unit") continue;
			if ((taskIndex.childrenByParent.get(node.id)?.length ?? 0) > 0) continue;
			const unitInt = extractNodeFinancialInterest(node, col);
			if (unitInt.paid === null || unitInt.paid <= 0) continue;
			coveredNodeIds.add(node.id);
			keptNodes.push(node);
		}
		return { keptNodes, coveredNodeIds };
	}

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

	if (matchedIds.size === 0) return { keptNodes: [], coveredNodeIds: new Set() };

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

	return { keptNodes, coveredNodeIds };
}

/**
 * Resolve one curated topic against a plan's task lens for a specific column.
 * - For `measure === "interest"`: reads whole-budget gross interest paid and
 *   interest income from `root.kinds` (`feeds === 22`) and lists every leaf
 *   unit that pays interest > 0 (never showing a 0 € unit). Missing interest
 *   income yields `result: null` both at the root and on every unit row (L4).
 * - For `"expenses"` / `"income"`: delegates unit selection to
 *   `collectTopicMatchedNodes` (L2) and drops 0 € placeholder units.
 */
export function resolveTopicParts(topic: TopicConfig, taskIndex: LensIndex | null, col: ColumnRef): ResolvedTopic {
	const empty: ResolvedTopic = {
		topic,
		parts: [],
		totalIncome: null,
		totalExpenses: null,
		totalResult: null,
		totalSubsidy: null,
		colorSlot: "neutral",
		coveredNodeIds: new Set(),
	};
	if (!taskIndex) return empty;

	const measure = topic.measure ?? "expenses";
	const { keptNodes, coveredNodeIds } = collectTopicMatchedNodes(topic, taskIndex, col);

	if (measure === "interest") {
		const rootInterest = extractNodeFinancialInterest(taskIndex.root, col);
		const payingParts: ResolvedTopicPart[] = keptNodes.map((node) => {
			const nodeCode = node.code ?? node.unit?.code ?? null;
			const unitInt = extractNodeFinancialInterest(node, col);
			const trail = getTrail(taskIndex, node.id);
			const areaNode = trail.find((step) => step.kind === "area");
			const paid = unitInt.paid ?? 0;
			return {
				node,
				code: nodeCode,
				areaLabel: areaNode ? normalizePrintedLabel(areaNode.label) : null,
				areaSlot: nodeColour(taskIndex, node.id).slot,
				income: unitInt.received,
				expenses: unitInt.paid,
				// L4: absent interest income is treated the same in unit rows and root headline (null, never 0).
				result: unitInt.received !== null ? unitInt.received - paid : null,
			};
		});

		payingParts.sort((a, b) => {
			const av = a.expenses ?? 0;
			const bv = b.expenses ?? 0;
			if (bv !== av) return bv - av;
			return a.node.label.localeCompare(b.node.label, "de-DE");
		});

		const sumPaying = sumAmounts(payingParts.map((p) => p.expenses).filter((v): v is number => v !== null));
		const totalPaid = rootInterest.paid !== null && rootInterest.paid > 0 ? rootInterest.paid : sumPaying;
		if (totalPaid === null || totalPaid <= 0) {
			return empty;
		}
		const totalReceived = rootInterest.received;
		const totalNet = totalReceived !== null ? totalReceived - totalPaid : null;

		return {
			topic,
			parts: payingParts,
			totalIncome: totalReceived,
			totalExpenses: totalPaid,
			totalResult: totalNet,
			totalSubsidy: null,
			colorSlot: "neutral",
			coveredNodeIds,
		};
	}

	if (keptNodes.length === 0) return empty;

	const parts: ResolvedTopicPart[] = keptNodes
		.map((node) => {
			const fig = getColumnFigure(node.figures, col);
			const trail = getTrail(taskIndex, node.id);
			const areaNode = trail.find((step) => step.kind === "area");
			return {
				node,
				code: node.code ?? node.unit?.code ?? null,
				areaLabel: areaNode ? normalizePrintedLabel(areaNode.label) : null,
				areaSlot: measure === "income" ? INCOME_SLOT : nodeColour(taskIndex, node.id).slot,
				income: fig?.income ?? null,
				expenses: fig?.expenses ?? null,
				result: fig?.result ?? null,
			};
		})
		// Omit 0 € placeholder units that carry no figures in the active column (review_2 F1),
		// while preserving unreported (null) parts and expense units that still carry own income.
		.filter((part) => {
			if (measure === "income") return part.income !== 0;
			return !(part.expenses === 0 && (part.income === null || part.income === 0));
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

	const totalIncome = sumNullable((p) => p.income);
	const totalExpenses = sumNullable((p) => p.expenses);
	const totalResult = sumNullable((p) => p.result);
	const totalSubsidy =
		measure === "expenses" && !isTopicItemsMode(topic) && totalExpenses !== null && totalIncome !== null
			? totalExpenses - totalIncome
			: null;

	const uniqueSlots = new Set(parts.map((p) => p.areaSlot));
	const colorSlot: ChartSlot =
		measure === "income" ? INCOME_SLOT : uniqueSlots.size === 1 ? ([...uniqueSlots][0] ?? "neutral") : "neutral";

	return {
		topic,
		parts,
		totalIncome,
		totalExpenses,
		totalResult,
		totalSubsidy,
		colorSlot,
		coveredNodeIds,
	};
}

/**
 * Build the supplement notice directly above a topic page's ring/parts section.
 * Takes before and after strictly from the topic's displayed measure (interest
 * paid, matched accounts / covered rows, or whole-unit expenses/income); units
 * whose displayed measure did not change are never listed.
 */
export function buildTopicPartsSupplementNotice(params: {
	topic: TopicConfig;
	topicName: string;
	taskIndex: LensIndex;
	accountParts: ResolvedTopicAccounts | null;
	currentUnitDetails: ReadonlyMap<string, UnitDetail>;
	col: ColumnRef;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	latestSupplementNumber: number | null;
	locale: Locale;
	taxOverview?: TaxOverview | null;
}): SupplementNoticeData | null {
	const {
		topic,
		topicName,
		taskIndex,
		accountParts,
		currentUnitDetails,
		col,
		planYear,
		originalDoc,
		supplements,
		latestSupplementNumber,
		locale,
		taxOverview,
	} = params;
	if (!supplements || supplements.length === 0) return null;

	const measure = topic.measure ?? "expenses";
	if (measure === "interest") {
		return buildInterestTopicSupplementNotice({
			taskIndex,
			col,
			planYear,
			originalDoc,
			supplements,
			locale,
		});
	}

	if (isTopicItemsMode(topic)) {
		if (accountParts?.mode === "partial-dropped") {
			return buildPartialDroppedTopicNotice({
				topicName,
				planYear,
				originalDoc,
				supplements,
				supplementNumber: accountParts.droppedSupplementNumber ?? latestSupplementNumber,
				locale,
			});
		}
		if (accountParts?.mode === "unreported") return null;
		const patterns = topic.items ?? [];
		const rowFilter =
			accountParts && accountParts.coveredRows.length > 0 ? new Set(accountParts.coveredRows) : undefined;
		const itemFilter = topic.itemsGroupRest
			? () => true
			: (line: { row: number; item: string | null; label: string }) =>
					patterns.some((pat) => itemMatchesPattern(line, pat));
		return buildAccountLinesSupplementNotice({
			details: currentUnitDetails,
			unitSlugs: [...currentUnitDetails.keys()],
			rowFilter,
			itemFilter,
			col,
			planYear,
			originalDoc,
			supplements,
			locale,
			taxOverview,
		});
	}

	return buildChildrenSupplementNotice({
		children: collectTopicMatchedNodes(topic, taskIndex, col).keptNodes,
		col,
		planYear,
		originalDoc,
		supplements,
		locale,
		index: taskIndex,
		measure: measure === "income" ? "income" : "expenses",
	});
}

/**
 * Collect multi-year supplement notice entries for a topic's course chart.
 * Reads before/after strictly from the same measure plotted in the course
 * (interest paid for `interest`, matched accounts/covered rows for `items`,
 * or whole-unit expenses/income otherwise).
 */
export function buildTopicYearsSupplementEntries(params: {
	topic: TopicConfig;
	budget: Budget;
	snapshots: ReadonlyMap<number, PlanSnapshot>;
	detailsByPlanYear: ReadonlyMap<number, ReadonlyMap<string, UnitDetail>>;
	locale: Locale;
	taxOverview?: TaxOverview | null;
}): MultiYearSupplementEntry[] {
	const { topic, budget, snapshots, detailsByPlanYear, locale, taxOverview } = params;
	const measure = topic.measure ?? "expenses";
	const isInterest = measure === "interest";
	const isIncome = measure === "income";
	const isItems = isTopicItemsMode(topic);
	const entries: MultiYearSupplementEntry[] = [];

	for (const fy of getNavigableYears(budget)) {
		if (fy.best.role === "actual") continue;
		const snap = snapshots.get(fy.best.plan_year);
		if (!snap?.supplements?.length || !snap.document || !snap.taskIndex) continue;
		const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: fy.best.role };

		if (isInterest) {
			const rootInfo = extractNodeInterestPaidSupplement(snap.taskIndex.root, col);
			if (rootInfo) {
				if (rootInfo.changed && rootInfo.inForce !== rootInfo.original) {
					entries.push({
						fiscalYear: fy.fiscal_year,
						planYear: fy.best.plan_year,
						originalDoc: snap.document,
						supplements: snap.supplements,
						supplementNumber: rootInfo.supplementNumber ?? snap.supplements[0].number,
						inForce: rootInfo.inForce,
						original: rootInfo.original,
						derived: rootInfo.derived,
						supplementPage: rootInfo.supplementPage,
						originalPage: rootInfo.originalPage,
					});
				}
				continue;
			}

			// Fallback when root has no row-21 kind: aggregate leaf units' interest paid.
			let inForceSum = 0;
			let origSum = 0;
			let anyChanged = false;
			let suppNum = 0;
			let anyDerived = false;
			for (const node of snap.taskIndex.byId.values()) {
				if (node.kind !== "unit") continue;
				if ((snap.taskIndex.childrenByParent.get(node.id)?.length ?? 0) > 0) continue;
				const info = extractNodeInterestPaidSupplement(node, col);
				if (!info) continue;
				if (info.inForce !== null) inForceSum += info.inForce;
				if (info.original !== null) origSum += info.original;
				if (info.changed) {
					anyChanged = true;
					if (info.supplementNumber !== null && info.supplementNumber > suppNum) suppNum = info.supplementNumber;
					if (info.derived) anyDerived = true;
				}
			}
			if (anyChanged && inForceSum !== origSum) {
				entries.push({
					fiscalYear: fy.fiscal_year,
					planYear: fy.best.plan_year,
					originalDoc: snap.document,
					supplements: snap.supplements,
					supplementNumber: suppNum || getLatestSupplement(snap.supplements)?.number || snap.supplements[0].number,
					inForce: inForceSum,
					original: origSum,
					derived: anyDerived,
				});
			}
			continue;
		}

		if (isItems) {
			const res = resolveTopicParts(topic, snap.taskIndex, col);
			const yearDetails = detailsByPlanYear.get(fy.best.plan_year);
			if (yearDetails && res.parts.length > 0) {
				const ap = extractTopicAccountParts({
					topic,
					resolved: res,
					taskIndex: snap.taskIndex,
					detailsBySlug: yearDetails,
					col,
					locale,
					taxOverview,
				});
				if (ap) {
					if (
						ap.mode !== "partial-dropped" &&
						ap.mode !== "unreported" &&
						ap.totalAmount !== null &&
						ap.originalTotalAmount !== null &&
						ap.totalAmount !== ap.originalTotalAmount
					) {
						entries.push({
							fiscalYear: fy.fiscal_year,
							planYear: fy.best.plan_year,
							originalDoc: snap.document,
							supplements: snap.supplements,
							supplementNumber:
								ap.changedSupplementNumber ??
								ap.droppedSupplementNumber ??
								getLatestSupplement(snap.supplements)?.number ??
								snap.supplements[0].number,
							inForce: ap.totalAmount,
							original: ap.originalTotalAmount,
						});
					}
					continue;
				}
			}
		}

		let changed = false;
		let inForceSum = 0;
		let origSum = 0;
		let suppNum = 0;
		let anyDerived = false;
		for (const node of collectTopicMatchedNodes(topic, snap.taskIndex, col).keptNodes) {
			const fig = node.figures.find((f) => f.fiscal_year === col.fiscalYear && f.role === col.role);
			if (!fig) continue;
			const curVal = isIncome ? fig.income : fig.expenses;
			const repVal = fig.replaced ? (isIncome ? fig.replaced.income : fig.replaced.expenses) : curVal;
			if (curVal !== null) inForceSum += curVal;
			if (repVal !== null) origSum += repVal;
			if (fig.replaced && curVal !== repVal) {
				changed = true;
				if (fig.replaced.supplement > suppNum) suppNum = fig.replaced.supplement;
				if (fig.replaced.derived) anyDerived = true;
			}
		}
		if (changed && inForceSum !== origSum) {
			entries.push({
				fiscalYear: fy.fiscal_year,
				planYear: fy.best.plan_year,
				originalDoc: snap.document,
				supplements: snap.supplements,
				supplementNumber: suppNum || getLatestSupplement(snap.supplements)?.number || snap.supplements[0].number,
				inForce: inForceSum,
				original: origSum,
				derived: anyDerived,
			});
		}
	}

	return entries;
}

/** Collect all leaf unit nodes covered by a resolved topic (walking down from matched groups/areas). */
export function collectTopicLeafUnits(resolved: ResolvedTopic, taskIndex: LensIndex): Node[] {
	const units: Node[] = [];
	const seen = new Set<string>();
	const walk = (node: Node) => {
		const children = taskIndex.childrenByParent.get(node.id) ?? [];
		if (node.kind === "unit" && node.unit && children.length === 0) {
			if (!seen.has(node.unit.slug)) {
				seen.add(node.unit.slug);
				units.push(node);
			}
			return;
		}
		for (const child of children) {
			walk(child);
		}
	};
	for (const part of resolved.parts) {
		walk(part.node);
	}
	return units;
}

export interface TopicDroppedOriginalItem {
	id: string;
	itemCode: string;
	label: string;
	labelLang?: string;
	row: number;
	rowLabel: string | null;
	originalAmount: number;
	unitSlug: string;
	unitCode: string | null;
	unitName: string;
	page: number | null;
	matched: boolean;
}

export interface TopicAccountItemEntry {
	id: string;
	key: string;
	itemCode: string;
	label: string;
	labelLang?: string;
	amount: number;
	row: number | null;
	unitSlug: string | null;
	unitCode: string | null;
	unitName: string | null;
	pages: number[];
	isOtherGroup: boolean;
	groupedCount: number;
	/** True when a supplement dropped the row's single accounts and the row's in-force amount stands for them. */
	isRowFallback?: boolean;
	/** Original row total from the plan as first decided (when `isRowFallback` is true). */
	originalRowAmount?: number | null;
	supplementNumber?: number | null;
	supplementPage?: number | null;
	originalPage?: number | null;
}

export type TopicAccountResolutionMode = "items" | "rows-fallback" | "partial-dropped" | "unreported";

export interface TopicCutToZeroItem {
	key: string;
	itemCode: string;
	label: string;
	labelLang?: string;
	isOtherGroup: boolean;
}

export interface ResolvedTopicAccounts {
	mode: TopicAccountResolutionMode;
	entries: TopicAccountItemEntry[];
	/** Exact sum of `entries` (or `0` when all matched items were explicitly cut to `0` by a supplement), else `null`. */
	totalAmount: number | null;
	/** Exact sum of original amounts before the supplement when changed/dropped, else `null`. */
	originalTotalAmount: number | null;
	/** True when a supplement explicitly cut every matched item of the topic from a non-zero original amount to `0`. */
	cutToZeroBySupplement?: boolean;
	/** Matched items explicitly cut from a non-zero original amount to `0` by a supplement. */
	cutToZeroItems?: TopicCutToZeroItem[];
	/** Non-zero original single accounts dropped by a supplement, sorted by row then amount descending. */
	droppedOriginalItems: TopicDroppedOriginalItem[];
	/** Highest supplement number that dropped items, if any. */
	droppedSupplementNumber: number | null;
	/** Highest supplement number that changed (or dropped) a matched item or fallback row (L3). */
	changedSupplementNumber: number | null;
	/** Distinct row numbers covered by this topic (used to scope SupplementNotice). */
	coveredRows: number[];
	sources: AccountUnitSource[];
	unreportedCount: number;
	/** Set when dropped single accounts come from a supplementary budget's preliminary-report tax overview. */
	taxOverviewSource?: TaxOverviewFallbackMeta;
	/** Exact sum of `entries` when `totalAmount` uses exact printed partial-plan row totals beside rounded overview parts. */
	listedEntriesSum?: number | null;
	/** True when `totalAmount` comes from exact printed partial-plan row totals rather than summing 1,000-EUR rounded items. */
	totalIsExactPrinted?: boolean;
	/** True when an unitemised partial-overview remainder is folded into the "Other" bucket. */
	hasCalculatedRemainder?: boolean;
}

function isRowForTopicMeasure(row: number, measure: TopicConfig["measure"], node?: Node): boolean {
	if (node?.kinds && node.kinds.length > 0) {
		const targetFeeds = measure === "income" ? FEEDS_ORDINARY_INCOME : FEEDS_ORDINARY_EXPENSES;
		const matchingKind = node.kinds.find((k) => k.row === row);
		if (matchingKind) return matchingKind.feeds === targetFeeds;
	}
	return measure === "income" ? row >= 1 && row <= 9 : row >= 11 && row <= 17;
}

function pickDetailedTablesByRow(detail: UnitDetail, measure: TopicConfig["measure"], node?: Node): Map<number, Table> {
	const resultTables = detail.tables.filter((tbl) => tbl.statement === "result");
	const byRow = new Map<number, Table>();
	for (const tbl of resultTables) {
		for (const line of tbl.lines) {
			if (line.item === null || line.breakdown === false) continue;
			if (!isRowForTopicMeasure(line.row, measure, node)) continue;
			const existing = byRow.get(line.row);
			if (!existing || (tbl.detailed && !existing.detailed)) {
				byRow.set(line.row, tbl);
			}
		}
	}
	return byRow;
}

/** Locate the row-level summary line (`item === null`) for `rowNo` in `col`, preferring tables with a non-null amount. */
function findRowHeaderForCol(
	detail: UnitDetail,
	preferredTable: Table,
	rowNo: number,
	col: ColumnRef,
): { line: Table["lines"][number]; table: Table; colIdx: number } | null {
	const resultTables = [
		preferredTable,
		...detail.tables.filter((t) => t !== preferredTable && t.statement === "result"),
	];
	let fallback: { line: Table["lines"][number]; table: Table; colIdx: number } | null = null;
	for (const tbl of resultTables) {
		const colIdx = tbl.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
		if (colIdx === -1) continue;
		const line = tbl.lines.find((l) => l.row === rowNo && l.item === null);
		if (!line) continue;
		if (colIdx < line.amounts.length && line.amounts[colIdx] != null) {
			return { line, table: tbl, colIdx };
		}
		if (!fallback) fallback = { line, table: tbl, colIdx };
	}
	return fallback;
}

/**
 * Collect the set of result-statement form rows belonging to `measure` across the
 * leaf units of a resolved topic (derived from `node.kinds` feeds, never hard-coded).
 */
export function collectTopicMeasureRows(
	detailsBySlug: ReadonlyMap<string, UnitDetail>,
	resolved: ResolvedTopic,
	taskIndex: LensIndex,
	measure: TopicConfig["measure"],
): Set<number> {
	const rows = new Set<number>();
	for (const unitNode of collectTopicLeafUnits(resolved, taskIndex)) {
		const slug = unitNode.unit?.slug;
		if (!slug) continue;
		const detail = detailsBySlug.get(slug);
		if (!detail) continue;
		for (const tbl of detail.tables) {
			if (tbl.statement !== "result") continue;
			for (const line of tbl.lines) {
				if (isRowForTopicMeasure(line.row, measure, unitNode)) {
					rows.add(line.row);
				}
			}
		}
	}
	return rows;
}

/**
 * Extract printed account lines matching `topic.items` from the matched units'
 * `UnitDetail` tables for `col`.
 *
 * Supplement-dropped items rule:
 * - Where a supplement dropped all single accounts of a row (`amounts[col]` all
 *   `null` with `replaced` entries) and in the original plan the topic's items
 *   made up that row in full (difference 0 after zero items), the row's amount
 *   in force stands for them (`mode: "rows-fallback"`) and the original single
 *   accounts are preserved in `droppedOriginalItems`.
 * - Where the topic's items made up only part of a dropped row, the topic has
 *   no figure for the year (`mode: "partial-dropped"`, `totalAmount: null`) and
 *   `droppedOriginalItems` preserves the original matched accounts.
 * - Never returns `totalAmount: 0` over an empty set of amounts: when no items
 *   are reported and none were dropped by a supplement, returns `null` so
 *   callers fall back cleanly instead of printing 0 EUR.
 */
export function extractTopicAccountParts(params: {
	topic: TopicConfig;
	resolved: ResolvedTopic;
	taskIndex: LensIndex;
	detailsBySlug: ReadonlyMap<string, UnitDetail>;
	col: ColumnRef;
	locale: Locale;
	taxOverview?: TaxOverview | null;
}): ResolvedTopicAccounts | null {
	const { topic, resolved, taskIndex, detailsBySlug, col, locale, taxOverview } = params;
	const patterns = topic.items ?? [];
	if (patterns.length === 0) return null;

	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";
	const leafUnits = collectTopicLeafUnits(resolved, taskIndex);
	if (leafUnits.length === 0) return null;

	const matchedByKey = new Map<string, TopicAccountItemEntry>();
	const unmatchedLines: { amount: number; originalAmount: number; unitSlug: string; page: number }[] = [];
	const rowFallbackByKey = new Map<string, TopicAccountItemEntry>();
	const cutToZeroByKey = new Map<string, TopicCutToZeroItem>();
	const droppedOriginalItems: TopicDroppedOriginalItem[] = [];
	const coveredRowsSet = new Set<number>();
	const sourcesBySlug = new Map<
		string,
		{ code: string | null; name: string; pages: Set<number>; hasNullPage: boolean }
	>();
	let hasAnyDetailedLine = false;
	let hasPartialDroppedRow = false;
	let droppedSupplementNumber: number | null = null;
	let changedSupplementNumber: number | null = null;
	let unreportedCount = 0;
	let itemsOriginalSum = 0;
	let itemsHadReplaced = false;
	const acceptedTaxOverviewRows = new Set<number>();
	const exactPrintedRowDiffs = new Map<number, number>();
	let allOverviewRowsHaveExactPrintedTotal = true;
	let hasCalculatedRemainder = false;
	let taxOverviewSource: TaxOverviewFallbackMeta | undefined;
	const leafDetails: UnitDetail[] = [];
	for (const unitNode of leafUnits) {
		const slug = unitNode.unit?.slug;
		if (!slug) continue;
		const detail = detailsBySlug.get(slug);
		if (detail) leafDetails.push(detail);
	}
	const targetSection = topic.measure === "income" ? "revenue" : "levy";

	const touchSource = (detail: UnitDetail, unitNode: Node, page: number | null) => {
		let entry = sourcesBySlug.get(detail.unit.slug);
		if (!entry) {
			entry = {
				code: detail.unit.code ?? unitNode.code ?? null,
				name: detail.unit.name,
				pages: new Set(),
				hasNullPage: false,
			};
			sourcesBySlug.set(detail.unit.slug, entry);
		}
		if (page === null) entry.hasNullPage = true;
		else if (page > 0) entry.pages.add(page);
	};

	const recordAccountLine = (args: {
		itemCode: string;
		label: string;
		amount: number;
		originalAmount: number;
		rowNo: number;
		detail: UnitDetail;
		unitNode: Node;
		page: number | null;
	}) => {
		const { itemCode, label, amount, originalAmount, rowNo, detail, unitNode, page } = args;
		const matched = patterns.some((pat) => itemMatchesPattern({ item: itemCode || null, label }, pat));
		if (matched) {
			coveredRowsSet.add(rowNo);
			const formatted =
				label.trim().length > 0
					? formatChartAccountLabel(itemCode, label, locale)
					: { label: normalizePrintedLabel(label), labelLang: dataLang };
			const cleanLabel = formatted.label;
			const key = itemCode ? `item:${itemCode}` : `lbl:${normalizeSearchText(cleanLabel)}`;
			const linePage = page ?? 0;
			touchSource(detail, unitNode, page);
			const prev = matchedByKey.get(key);
			if (prev) {
				prev.amount += amount;
				if (linePage > 0 && !prev.pages.includes(linePage)) {
					prev.pages.push(linePage);
				}
			} else {
				matchedByKey.set(key, {
					id: key.replace(/[^a-z0-9_-]+/gi, "-"),
					key,
					itemCode,
					label: cleanLabel,
					labelLang: formatted.labelLang,
					amount,
					row: rowNo,
					unitSlug: detail.unit.slug,
					unitCode: detail.unit.code ?? unitNode.code ?? null,
					unitName: detail.unit.name,
					pages: linePage > 0 ? [linePage] : [],
					isOtherGroup: false,
					groupedCount: 1,
				});
			}
		} else if (topic.itemsGroupRest) {
			coveredRowsSet.add(rowNo);
			const linePage = page ?? 0;
			touchSource(detail, unitNode, page);
			unmatchedLines.push({ amount, originalAmount, unitSlug: detail.unit.slug, page: linePage });
		}
	};

	for (const unitNode of leafUnits) {
		const slug = unitNode.unit?.slug;
		if (!slug) continue;
		const detail = detailsBySlug.get(slug);
		if (!detail) continue;

		const tablesByRow = pickDetailedTablesByRow(detail, topic.measure, unitNode);
		for (const [rowNo, table] of tablesByRow.entries()) {
			const colIdx = table.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
			if (colIdx === -1) continue;
			const itemLines = table.lines.filter((l) => l.row === rowNo && l.item !== null && l.breakdown !== false);
			if (itemLines.length === 0) continue;
			hasAnyDetailedLine = true;

			const hasAnyReportedItem = itemLines.some(
				(l) => (colIdx < l.amounts.length ? (l.amounts[colIdx] ?? null) : null) !== null,
			);

			if (!hasAnyReportedItem) {
				const accepted =
					taxOverview && col.role === "plan"
						? resolveAcceptedTaxOverviewRow(taxOverview, rowNo, col, leafDetails, { section: targetSection })
						: null;
				if (accepted) {
					// Track original amounts from dropped lines so before/after totals stay accurate.
					let rowSuppNum: number | null = accepted.meta.supplement;
					for (const line of itemLines) {
						const rep = line.replaced && colIdx < line.replaced.length ? (line.replaced[colIdx] ?? null) : null;
						if (rep && (rowSuppNum === null || rep.supplement > rowSuppNum)) {
							rowSuppNum = rep.supplement;
						}
						const origAmt = rep?.amount_eur ?? null;
						const matched = patterns.some((pat) => itemMatchesPattern(line, pat));
						if (origAmt !== null && origAmt !== 0 && (matched || topic.itemsGroupRest)) {
							itemsHadReplaced = true;
							itemsOriginalSum += origAmt;
						}
					}
					if (rowSuppNum !== null && (droppedSupplementNumber === null || rowSuppNum > droppedSupplementNumber)) {
						droppedSupplementNumber = rowSuppNum;
					}
					if (!acceptedTaxOverviewRows.has(rowNo)) {
						acceptedTaxOverviewRows.add(rowNo);
						if (!taxOverviewSource) {
							taxOverviewSource = accepted.meta;
						}
						// L3: cite the unit's own partial-plan page on the unit source entry, never page 12.
						const unitPage = accepted.unitRowPages[0] ?? 0;
						const allRowLinesIncluded =
							Boolean(topic.itemsGroupRest) ||
							accepted.lines.every(({ line }) => {
								const lbl = resolveUnitAccountLabel(leafDetails, rowNo, line.account, line.label_de);
								return patterns.some((pat) => itemMatchesPattern({ item: line.account || null, label: lbl }, pat));
							});
						if (allRowLinesIncluded) {
							exactPrintedRowDiffs.set(rowNo, accepted.printedUnitsRowSum - accepted.accountsSum);
						} else {
							allOverviewRowsHaveExactPrintedTotal = false;
						}
						for (const { line, obs } of accepted.lines) {
							recordAccountLine({
								itemCode: line.account ?? "",
								label: resolveUnitAccountLabel(leafDetails, rowNo, line.account, line.label_de),
								amount: obs.amount_eur,
								originalAmount: obs.amount_eur,
								rowNo,
								detail,
								unitNode,
								page: unitPage > 0 ? unitPage : null,
							});
						}
					}
					continue;
				}

				const partial =
					taxOverview && col.role === "plan"
						? resolveTaxOverviewPartialRow(taxOverview, rowNo, col, leafDetails, { section: targetSection })
						: null;
				if (partial) {
					const matchedOverviewLines = partial.lines.filter(({ line }) => {
						const lbl = resolveUnitAccountLabel(leafDetails, rowNo, line.account, line.label_de);
						return (
							topic.itemsGroupRest ||
							patterns.some((pat) => itemMatchesPattern({ item: line.account || null, label: lbl }, pat))
						);
					});
					if (matchedOverviewLines.length > 0) {
						let rowSuppNum: number | null = partial.meta.supplement;
						for (const line of itemLines) {
							const rep = line.replaced && colIdx < line.replaced.length ? (line.replaced[colIdx] ?? null) : null;
							if (rep && (rowSuppNum === null || rep.supplement > rowSuppNum)) {
								rowSuppNum = rep.supplement;
							}
							const origAmt = rep?.amount_eur ?? null;
							const matched = patterns.some((pat) => itemMatchesPattern(line, pat));
							if (origAmt !== null && origAmt !== 0 && (matched || topic.itemsGroupRest)) {
								itemsHadReplaced = true;
								itemsOriginalSum += origAmt;
							}
						}
						if (rowSuppNum !== null && (droppedSupplementNumber === null || rowSuppNum > droppedSupplementNumber)) {
							droppedSupplementNumber = rowSuppNum;
						}
						if (!acceptedTaxOverviewRows.has(rowNo)) {
							acceptedTaxOverviewRows.add(rowNo);
							if (!taxOverviewSource) {
								taxOverviewSource = partial.meta;
							}
							const unitPage = partial.unitRowPages[0] ?? 0;
							if (topic.itemsGroupRest) {
								exactPrintedRowDiffs.set(rowNo, 0);
							} else {
								allOverviewRowsHaveExactPrintedTotal = false;
							}
							for (const { line, obs } of partial.lines) {
								recordAccountLine({
									itemCode: line.account ?? "",
									label: resolveUnitAccountLabel(leafDetails, rowNo, line.account, line.label_de),
									amount: obs.amount_eur,
									originalAmount: obs.amount_eur,
									rowNo,
									detail,
									unitNode,
									page: unitPage > 0 ? unitPage : null,
								});
							}
							if (partial.remainderAmount > 0 && topic.itemsGroupRest) {
								hasCalculatedRemainder = true;
								coveredRowsSet.add(rowNo);
								touchSource(detail, unitNode, unitPage > 0 ? unitPage : null);
								unmatchedLines.push({
									amount: partial.remainderAmount,
									originalAmount: partial.remainderAmount,
									unitSlug: detail.unit.slug,
									page: unitPage,
								});
							}
						}
						continue;
					}
				}

				const droppedLines = itemLines.filter(
					(l) => (l.replaced && colIdx < l.replaced.length ? (l.replaced[colIdx] ?? null) : null) !== null,
				);
				if (droppedLines.length === 0) {
					unreportedCount += itemLines.length;
					continue;
				}

				// Supplement dropped all single accounts of this row.
				const rowHeader = findRowHeaderForCol(detail, table, rowNo, col);
				const rowInForce =
					rowHeader && rowHeader.colIdx < rowHeader.line.amounts.length
						? (rowHeader.line.amounts[rowHeader.colIdx] ?? null)
						: null;
				const rowRep =
					rowHeader?.line.replaced && rowHeader.colIdx < rowHeader.line.replaced.length
						? (rowHeader.line.replaced[rowHeader.colIdx] ?? null)
						: null;
				const rowOriginal = rowRep ? rowRep.amount_eur : rowInForce;
				const rowLabel = rowHeader ? normalizePrintedLabel(rowHeader.line.label) : null;

				let topicOrigSum = 0;
				let topicNonZeroOrigCount = 0;
				let unmatchedNonZeroOrigCount = 0;
				let rowSuppNum: number | null = rowRep?.supplement ?? null;
				const rowDroppedTopicItems: TopicDroppedOriginalItem[] = [];

				for (const line of itemLines) {
					const rep = line.replaced && colIdx < line.replaced.length ? (line.replaced[colIdx] ?? null) : null;
					if (rep && (rowSuppNum === null || rep.supplement > rowSuppNum)) {
						rowSuppNum = rep.supplement;
					}
					const origAmt = rep?.amount_eur ?? null;
					const matched = patterns.some((pat) => itemMatchesPattern(line, pat));
					const inTopic = matched || Boolean(topic.itemsGroupRest);
					if (origAmt !== null && origAmt !== 0) {
						if (inTopic) {
							topicOrigSum += origAmt;
							topicNonZeroOrigCount += 1;
							const itemCode = line.item?.trim() ?? "";
							const formatted =
								line.label.trim().length > 0
									? formatChartAccountLabel(itemCode, line.label, locale)
									: { label: normalizePrintedLabel(line.label), labelLang: dataLang };
							const cleanLabel = formatted.label;
							rowDroppedTopicItems.push({
								id: `orig-${detail.unit.slug}-${rowNo}-${itemCode || normalizeSearchText(cleanLabel)}`,
								itemCode,
								label: cleanLabel,
								labelLang: formatted.labelLang,
								row: rowNo,
								rowLabel,
								originalAmount: origAmt,
								unitSlug: detail.unit.slug,
								unitCode: detail.unit.code ?? unitNode.code ?? null,
								unitName: detail.unit.name,
								page: rep?.page ?? line.page ?? null,
								matched,
							});
						} else {
							unmatchedNonZeroOrigCount += 1;
						}
					}
				}

				if (topicNonZeroOrigCount === 0) continue;

				coveredRowsSet.add(rowNo);
				if (rowSuppNum !== null && (droppedSupplementNumber === null || rowSuppNum > droppedSupplementNumber)) {
					droppedSupplementNumber = rowSuppNum;
				}
				if (rowSuppNum !== null && (changedSupplementNumber === null || rowSuppNum > changedSupplementNumber)) {
					changedSupplementNumber = rowSuppNum;
				}
				droppedOriginalItems.push(...rowDroppedTopicItems);
				touchSource(detail, unitNode, rowHeader?.line.page ?? null);

				const coversRowInFull =
					rowOriginal !== null &&
					topicOrigSum === rowOriginal &&
					unmatchedNonZeroOrigCount === 0 &&
					rowInForce !== null;

				if (coversRowInFull && rowHeader) {
					const rowKey = `row:${rowNo}`;
					const rowPage = rowHeader.line.page ?? 0;
					const prev = rowFallbackByKey.get(rowKey);
					if (prev) {
						prev.amount += rowInForce;
						if (prev.originalRowAmount != null && rowOriginal !== null) {
							prev.originalRowAmount += rowOriginal;
						}
						if (rowPage > 0 && !prev.pages.includes(rowPage)) {
							prev.pages.push(rowPage);
						}
					} else {
						rowFallbackByKey.set(rowKey, {
							id: `row-${rowNo}`,
							key: rowKey,
							itemCode: "",
							label: rowLabel ?? `${rowNo}`,
							labelLang: dataLang,
							amount: rowInForce,
							row: rowNo,
							unitSlug: detail.unit.slug,
							unitCode: detail.unit.code ?? unitNode.code ?? null,
							unitName: detail.unit.name,
							pages: rowPage > 0 ? [rowPage] : [],
							isOtherGroup: false,
							groupedCount: rowDroppedTopicItems.length,
							isRowFallback: true,
							originalRowAmount: rowOriginal,
							supplementNumber: rowSuppNum,
							supplementPage: rowRep?.supplement_page ?? null,
							originalPage: rowRep?.page ?? rowHeader.line.page ?? null,
						});
					}
				} else {
					hasPartialDroppedRow = true;
				}
				continue;
			}

			for (const line of itemLines) {
				const amt = colIdx < line.amounts.length ? (line.amounts[colIdx] ?? null) : null;
				if (amt === null) {
					unreportedCount += 1;
					continue;
				}
				if (amt === 0) {
					const rep = line.replaced && colIdx < line.replaced.length ? (line.replaced[colIdx] ?? null) : null;
					if (rep && rep.amount_eur !== null && rep.amount_eur !== 0) {
						const matchedZero = patterns.some((pat) => itemMatchesPattern(line, pat));
						if (matchedZero || topic.itemsGroupRest) {
							coveredRowsSet.add(rowNo);
							itemsHadReplaced = true;
							itemsOriginalSum += rep.amount_eur;
							if (
								droppedSupplementNumber === null ||
								(rep.supplement !== null && rep.supplement > droppedSupplementNumber)
							) {
								droppedSupplementNumber = rep.supplement;
							}
							if (
								changedSupplementNumber === null ||
								(rep.supplement !== null && rep.supplement > changedSupplementNumber)
							) {
								changedSupplementNumber = rep.supplement;
							}
							touchSource(detail, unitNode, line.page);
							if (matchedZero) {
								const itemCode = line.item?.trim() ?? "";
								const formatted =
									line.label.trim().length > 0
										? formatChartAccountLabel(itemCode, line.label, locale)
										: { label: normalizePrintedLabel(line.label), labelLang: dataLang };
								const cleanLabel = formatted.label;
								const key = itemCode ? `item:${itemCode}` : `lbl:${normalizeSearchText(cleanLabel)}`;
								if (!cutToZeroByKey.has(key)) {
									cutToZeroByKey.set(key, {
										key,
										itemCode,
										label: cleanLabel,
										labelLang: formatted.labelLang,
										isOtherGroup: false,
									});
								}
							} else if (!cutToZeroByKey.has("__other_items__")) {
								cutToZeroByKey.set("__other_items__", {
									key: "__other_items__",
									itemCode: "",
									label: t.topics.otherItemsLabel,
									labelLang: undefined,
									isOtherGroup: true,
								});
							}
						}
					}
					continue;
				}
				const rep = line.replaced && colIdx < line.replaced.length ? (line.replaced[colIdx] ?? null) : null;
				const origAmt = rep?.amount_eur ?? amt;
				const matched = patterns.some((pat) => itemMatchesPattern(line, pat));
				if (matched || topic.itemsGroupRest) {
					if (rep) {
						itemsHadReplaced = true;
						if (
							rep.amount_eur !== amt &&
							(changedSupplementNumber === null || rep.supplement > changedSupplementNumber)
						) {
							changedSupplementNumber = rep.supplement;
						}
					}
					itemsOriginalSum += origAmt;
					recordAccountLine({
						itemCode: line.item?.trim() ?? "",
						label: line.label,
						amount: amt,
						originalAmount: origAmt,
						rowNo,
						detail,
						unitNode,
						page: line.page,
					});
				}
			}
		}
	}

	if (!hasAnyDetailedLine) return null;

	droppedOriginalItems.sort((a, b) => {
		if (a.row !== b.row) return a.row - b.row;
		if (b.originalAmount !== a.originalAmount) return b.originalAmount - a.originalAmount;
		return a.label.localeCompare(b.label, "de-DE");
	});

	const sources: AccountUnitSource[] = [...sourcesBySlug.entries()].map(([slug, info]) => ({
		slug,
		code: info.code,
		name: info.name,
		pages: [...info.pages].sort((a, b) => a - b),
		...(info.hasNullPage ? { hasNullPage: true } : {}),
	}));
	const coveredRows = [...coveredRowsSet].sort((a, b) => a - b);

	if (hasPartialDroppedRow) {
		return {
			mode: "partial-dropped",
			entries: [],
			totalAmount: null,
			originalTotalAmount: sumAmounts(droppedOriginalItems.map((item) => item.originalAmount)),
			droppedOriginalItems,
			droppedSupplementNumber,
			changedSupplementNumber,
			coveredRows,
			sources,
			unreportedCount,
		};
	}

	const entries: TopicAccountItemEntry[] = [...matchedByKey.values(), ...rowFallbackByKey.values()].sort((a, b) => {
		if (b.amount !== a.amount) return b.amount - a.amount;
		return a.label.localeCompare(b.label, "de-DE");
	});

	if (topic.itemsGroupRest && unmatchedLines.length > 0) {
		const otherSum = sumAmounts(unmatchedLines.map((l) => l.amount));
		if (otherSum !== null && otherSum !== 0) {
			entries.push({
				id: "other-items",
				key: "__other_items__",
				itemCode: "",
				label: t.topics.otherItemsLabel,
				labelLang: undefined,
				amount: otherSum,
				row: null,
				unitSlug: null,
				unitCode: null,
				unitName: null,
				pages: [...new Set(unmatchedLines.map((l) => l.page).filter((p) => p > 0))].sort((a, b) => a - b),
				isOtherGroup: true,
				groupedCount: unmatchedLines.length,
			});
		}
	}

	const listedEntriesSum = sumAmounts(entries.map((e) => e.amount));
	const totalIsExactPrinted =
		taxOverviewSource !== undefined && exactPrintedRowDiffs.size > 0 && allOverviewRowsHaveExactPrintedTotal;
	const printedRowRoundingDelta = totalIsExactPrinted
		? [...exactPrintedRowDiffs.values()].reduce((acc, d) => acc + d, 0)
		: 0;
	const totalAmount = listedEntriesSum !== null ? listedEntriesSum + printedRowRoundingDelta : null;
	const cutToZeroItems = [...cutToZeroByKey.values()];
	if (totalAmount === null) {
		if (cutToZeroItems.length > 0 && itemsHadReplaced) {
			return {
				mode: "items",
				entries: [],
				totalAmount: 0,
				originalTotalAmount: itemsOriginalSum,
				cutToZeroBySupplement: true,
				cutToZeroItems,
				droppedOriginalItems,
				droppedSupplementNumber,
				changedSupplementNumber,
				coveredRows,
				sources,
				unreportedCount,
			};
		}
		return {
			mode: "unreported",
			entries: [],
			totalAmount: null,
			originalTotalAmount: null,
			droppedOriginalItems,
			droppedSupplementNumber,
			changedSupplementNumber,
			coveredRows,
			sources,
			unreportedCount,
		};
	}

	const hasRowFallback = rowFallbackByKey.size > 0;
	const hasItemEntries = matchedByKey.size > 0 || unmatchedLines.length > 0;
	const rowOrigAmounts = [...rowFallbackByKey.values()]
		.map((e) => e.originalRowAmount)
		.filter((v): v is number => v !== null && v !== undefined);
	const originalTotalAmount = hasRowFallback
		? sumAmounts([...rowOrigAmounts, ...(hasItemEntries ? [itemsOriginalSum] : [])])
		: itemsHadReplaced
			? itemsOriginalSum
			: null;

	return {
		mode: hasRowFallback && !hasItemEntries ? "rows-fallback" : "items",
		entries,
		totalAmount,
		originalTotalAmount,
		...(cutToZeroItems.length > 0 ? { cutToZeroItems } : {}),
		droppedOriginalItems,
		droppedSupplementNumber,
		changedSupplementNumber,
		coveredRows,
		sources,
		unreportedCount,
		...(taxOverviewSource
			? {
					taxOverviewSource,
					listedEntriesSum,
					totalIsExactPrinted,
					...(hasCalculatedRemainder ? { hasCalculatedRemainder: true } : {}),
				}
			: {}),
	};
}

/**
 * Build-time guard: fail the build if a topic page would print 0 EUR as its
 * headline while the underlying unit/parts total is non-zero (unless a
 * supplement explicitly cut the topic's matched account(s) from non-zero to 0).
 */
export function assertTopicHeadlineNotZeroWhenUnitNonZero(params: {
	topicId: string;
	fiscalYear: number;
	locale: Locale;
	headlineAmount: number | null;
	headlineText?: string | null;
	unitTotal: number | null;
	allowCutToZeroBySupplement?: boolean;
}): void {
	const {
		topicId,
		fiscalYear,
		locale,
		headlineAmount,
		headlineText,
		unitTotal,
		allowCutToZeroBySupplement = false,
	} = params;
	if (allowCutToZeroBySupplement) return;
	if (unitTotal === null || unitTotal === 0) return;
	const normalizedText = headlineText?.replace(/\u00a0/g, " ").trim() ?? "";
	const printsZeroText = /^(?:0\s*€|€\s*0)$/.test(normalizedText);
	if (headlineAmount === 0 || printsZeroText) {
		throw new Error(
			`Topic "${topicId}" (${fiscalYear}, ${locale}) would print 0 EUR as its headline while the unit's own total is ${unitTotal} EUR.`,
		);
	}
}

/** Build the pure presentation model for the original single accounts table below a row-fallback or partial-dropped topic. */
export function prepareTopicDroppedOriginalTable(params: {
	topic: TopicConfig;
	accounts: ResolvedTopicAccounts;
	fiscalYear: number;
	locale: Locale;
}): DroppedOriginalItemsTableModel | null {
	const { topic, accounts, fiscalYear, locale } = params;
	if (accounts.droppedOriginalItems.length === 0) return null;
	const t = copy[locale];
	const tp = t.topics;
	const topicName = topicDisplayName(topic, locale);
	const dataLang = locale === "de" ? undefined : "de";
	const distinctRows = new Set(accounts.droppedOriginalItems.map((i) => i.row));
	const showRowSub = distinctRows.size > 1;
	const showNumberCol = accounts.droppedOriginalItems.some((i) => i.itemCode.length > 0);

	const rows: DroppedOriginalItemRowView[] = accounts.droppedOriginalItems.map((item) => ({
		id: item.id,
		itemCode: item.itemCode,
		label: item.label,
		labelLang: dataLang,
		rowLabel: showRowSub && item.rowLabel ? item.rowLabel : undefined,
		rowLabelLang: showRowSub && item.rowLabel ? dataLang : undefined,
		amountExact: formatEuroExact(item.originalAmount, locale),
	}));

	const origSum = sumAmounts(accounts.droppedOriginalItems.map((i) => i.originalAmount));
	const csvHeader = [
		tp.droppedOriginalColItem,
		...(showNumberCol ? [tp.droppedOriginalColNumber] : []),
		fill(tp.droppedOriginalCsvColAmount, { year: fiscalYear }),
	];
	const csvLines = [
		csvHeader.map(csvCell).join(","),
		...accounts.droppedOriginalItems.map((item) =>
			[item.label, ...(showNumberCol ? [item.itemCode] : []), item.originalAmount].map(csvCell).join(","),
		),
	];
	const csvText = `\uFEFF${csvLines.join("\r\n")}\r\n`;

	return {
		heading: accounts.mode === "partial-dropped" ? tp.droppedOriginalPartialHeading : tp.droppedOriginalHeading,
		regionLabel: fill(tp.droppedOriginalRegionLabel, { topicName, year: fiscalYear }),
		colItem: tp.droppedOriginalColItem,
		colNumber: tp.droppedOriginalColNumber,
		colAmount: fill(tp.droppedOriginalColAmount, { year: fiscalYear }),
		showNumberCol,
		rows,
		totalLabel: tp.droppedOriginalTotalLabel,
		totalExact: origSum !== null ? formatEuroExact(origSum, locale) : null,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: topicOriginalItemsCsvFileName(locale, fiscalYear, topic.id),
		csvLabel: tp.droppedOriginalCsvLabel,
		csvMeta: t.compare.csvMeta,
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
export function buildTopicSearchText(resolved: ResolvedTopic, accountParts?: ResolvedTopicAccounts | null): string {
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
		...(topic.items ?? []),
	];
	for (const part of parts) {
		tokens.push(part.node.label, part.code, part.code?.replaceAll(".", ""), part.node.unit?.key);
	}
	if (accountParts) {
		for (const entry of accountParts.entries) {
			if (!entry.isOtherGroup) {
				tokens.push(entry.label, entry.itemCode);
			}
		}
		for (const dropped of accountParts.droppedOriginalItems) {
			tokens.push(dropped.label, dropped.itemCode);
		}
	}
	return buildSearchHaystack(tokens);
}

export interface HomeTopicLink {
	id: string;
	name: string;
	href: string;
	partCount: number;
}

/** Prepare the compact "Häufig gesucht" / "Frequently searched" topic links for the start page (max 8 entries). */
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
		if (topic.featured === false) continue;
		const resolved = resolveTopicParts(topic, taskIndex, col);
		if (resolved.parts.length === 0) continue;
		links.push({
			id: topic.id,
			name: topicDisplayName(topic, locale),
			href: topicRoute(locale, fiscalYear, topic.id),
			partCount: resolved.parts.length,
		});
		if (links.length >= MAX_HOME_TOPICS) break;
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

/** Prepare LevelExplorer ring/bars + ranked list props for a topic's node parts (expenses, income, or interest). */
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
	const isInterest = measure === "interest";
	const primaryTotal = resolvedTopicTotal(resolved);
	// Never render 0 € / 0,0 % rows in a topic's LevelExplorer (review_2 F1),
	// while keeping unreported (null) parts visible as "nicht ausgewiesen" / "not reported".
	const explorerParts = resolved.parts.filter((p) => topicPartMeasure(p, measure) !== 0);
	const positiveAmounts = explorerParts
		.map((p) => topicPartMeasure(p, measure))
		.filter((v): v is number => v !== null && v > 0);
	const positiveTotal = sumAmounts(positiveAmounts);
	const shareDenom = primaryTotal !== null && primaryTotal > 0 ? primaryTotal : positiveTotal;

	// Detect equal-name parts inside the same topic (e.g. "Strandbad am Dieksee" building vs operating).
	const partsByLabel = new Map<string, ResolvedTopicPart[]>();
	for (const part of explorerParts) {
		const list = partsByLabel.get(part.node.label) ?? [];
		list.push(part);
		partsByLabel.set(part.node.label, list);
	}
	const deptTrailBySlug = buildDeptTrailBySlug(deptIndex);

	// Count individual segments: max 5 shaded segments (or 6 if only 1 extra would remain) with share >= 2%.
	const positiveParts = explorerParts.filter((p) => {
		const v = topicPartMeasure(p, measure);
		return v !== null && v > 0;
	});
	let individualCount = 0;
	if (positiveParts.length <= MAX_SHADED_SEGMENTS) {
		individualCount = positiveParts.length;
	} else {
		for (let i = 0; i < Math.min(MAX_SHADED_SEGMENTS, positiveParts.length); i++) {
			const share =
				positiveTotal !== null && positiveTotal > 0
					? (topicPartMeasure(positiveParts[i], measure) ?? 0) / positiveTotal
					: 0;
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

	for (const part of explorerParts) {
		const disp = displayNodeLabel(part.node, locale, taskIndex);
		const href = getChildTargetHref(part.node, taskIndex, locale, fiscalYear, "task", "default");
		const partAmount = topicPartMeasure(part, measure);
		const reported = partAmount !== null;
		const val = partAmount ?? 0;
		const share = reported && shareDenom !== null && shareDenom > 0 ? val / shareDenom : 0;
		const inRing = individualIds.has(part.node.id);
		const slotRank = rankBySlot.get(part.areaSlot) ?? 0;
		rankBySlot.set(part.areaSlot, slotRank + 1);
		const shade = shadeForRank(slotRank);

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
			shareLabel: reported && shareDenom !== null && shareDenom > 0 ? formatShare(share, locale) : "—",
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
	if (otherCount >= 2 && otherValue > 0 && positiveTotal !== null && positiveTotal > 0) {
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

	const exactTotal = primaryTotal !== null ? formatEuroExact(primaryTotal, locale) : t.lensView.notReported;
	const shortTotal = primaryTotal !== null ? formatEuroShort(primaryTotal, locale) : t.lensView.notReported;
	const centreTpl = isInterest
		? t.topics.ringCentreInterestLabel[mode]
		: isIncome
			? t.topics.ringCentreIncomeLabel[mode]
			: t.topics.ringCentreLabel[mode];
	const explainerNote = isInterest
		? t.topics.explainerInterest
		: isIncome
			? t.topics.explainerIncome
			: t.topics.explainer;

	return {
		pictureSwitchLegend: exp.pictureSwitchLegend,
		pictureRingLabel: exp.pictureRing,
		pictureBarsLabel: exp.pictureBars,
		centreAmountShort: shortTotal,
		centreAmountExact: exactTotal,
		centreLabel: fill(centreTpl, { year: fiscalYear }),
		sumSummaryPrefix: exp.sumPrefix,
		sumSummaryAmount: shortTotal,
		sumSummaryDetail: sumSentence(
			explorerParts.map((part) => topicPartMeasure(part, measure) ?? 0),
			primaryTotal,
			locale,
		),
		rows,
		segments,
		otherNote,
		expensesBasisSummary: exp.ringBasisSummary,
		expensesBasisNote: explainerNote,
	};
}

/** Prepare LevelExplorer ring/bars + ranked list props for an account-line topic (`kreisumlage`, `steuern`). */
export function prepareTopicAccountExplorer(params: {
	topic: TopicConfig;
	accounts: ResolvedTopicAccounts;
	baseColorSlot: ChartSlot;
	fiscalYear: number;
	locale: Locale;
	isActual: boolean;
}): TopicExplorerModel {
	const { topic, accounts, baseColorSlot, fiscalYear, locale, isActual } = params;
	const t = copy[locale];
	const exp = t.explorer;
	const mode: FigureMode = isActual ? "actual" : "planned";
	const isIncome = topic.measure === "income";

	const positiveEntries = accounts.entries.filter((e) => e.amount > 0);
	const positiveTotal = sumAmounts(positiveEntries.map((e) => e.amount));
	const shareDenom = accounts.totalAmount !== null && accounts.totalAmount > 0 ? accounts.totalAmount : positiveTotal;

	// Cap named shaded ring segments at MAX_SHADED_SEGMENTS (5) so no two named segments share a shade (rule 16.2).
	let individualCount = 0;
	if (positiveEntries.length <= MAX_SHADED_SEGMENTS) {
		individualCount = positiveEntries.length;
	} else {
		for (let i = 0; i < Math.min(MAX_SHADED_SEGMENTS, positiveEntries.length); i++) {
			const share = positiveTotal !== null && positiveTotal > 0 ? positiveEntries[i].amount / positiveTotal : 0;
			if (share >= MIN_SEGMENT_SHARE) {
				individualCount += 1;
			}
		}
		if (positiveEntries.length - individualCount === 1) {
			individualCount = positiveEntries.length;
		}
	}

	const individualIds = new Set(positiveEntries.slice(0, individualCount).map((e) => e.id));
	const rows: ExplorerRow[] = [];
	const segments: ExplorerSegment[] = [];
	let otherValue = 0;
	let otherCount = 0;
	let shadedRank = 0;

	for (const entry of accounts.entries) {
		const isPositive = entry.amount > 0;
		const share = shareDenom !== null && shareDenom > 0 ? entry.amount / shareDenom : 0;
		const inRing = isPositive && individualIds.has(entry.id);

		let colorSlot: ChartSlot | undefined;
		let colorShade: ReturnType<typeof shadeForRank> | undefined;
		if (inRing) {
			if (isIncome) {
				const c = incomeColour(shadedRank);
				colorSlot = c.slot;
				colorShade = c.shade;
			} else {
				colorSlot = baseColorSlot;
				colorShade = shadeForRank(shadedRank);
			}
			shadedRank += 1;
		} else if (isPositive) {
			colorSlot = "other";
			colorShade = undefined;
		}

		const subLabel = entry.isOtherGroup
			? accounts.hasCalculatedRemainder
				? entry.groupedCount === 1
					? t.topics.otherItemsSubLabelOneWithRemainder
					: fill(t.topics.otherItemsSubLabelManyWithRemainder, { count: entry.groupedCount })
				: entry.groupedCount === 1
					? t.topics.otherItemsSubLabelOne
					: fill(t.topics.otherItemsSubLabelMany, { count: entry.groupedCount })
			: entry.isRowFallback
				? t.topics.rowFallbackSubLabel
				: entry.itemCode
					? fill(t.income.accountSubLabel, { item: entry.itemCode })
					: undefined;

		const segmentKey = inRing ? entry.id : isPositive ? "other" : entry.id;
		rows.push({
			id: entry.id,
			label: entry.label,
			labelLang: entry.labelLang,
			amountShort: formatEuroShort(entry.amount, locale),
			amountExact: formatEuroExact(entry.amount, locale),
			shareLabel: shareDenom !== null && shareDenom > 0 ? formatShare(share, locale) : "—",
			share: isPositive ? share : 0,
			colorSlot,
			colorShade,
			segmentKey,
			href: undefined,
			subLabel,
			ringSubLabel: !inRing && isPositive ? exp.otherRowTag : undefined,
			reported: true,
		});

		if (inRing && colorSlot) {
			segments.push({
				key: entry.id,
				label: entry.label,
				shortLabel: entry.label.length > 26 ? `${entry.label.slice(0, 24).trimEnd()}…` : entry.label,
				labelLang: entry.labelLang,
				isOther: false,
				amountShort: formatEuroShort(entry.amount, locale),
				amountExact: formatEuroExact(entry.amount, locale),
				shareLabel: formatShare(share, locale),
				shareDirectLabel: formatShareRounded(share, locale),
				share,
				value: entry.amount,
				colorSlot,
				colorShade,
				href: undefined,
			});
		} else if (isPositive) {
			otherValue += entry.amount;
			otherCount += 1;
		}
	}

	let otherNote: string | undefined;
	if (otherCount >= 2 && otherValue > 0 && positiveTotal !== null && positiveTotal > 0) {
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

	const exactTotal =
		accounts.totalAmount !== null ? formatEuroExact(accounts.totalAmount, locale) : t.lensView.notReported;
	const shortTotal =
		accounts.totalAmount !== null ? formatEuroShort(accounts.totalAmount, locale) : t.lensView.notReported;
	const explainerNote =
		accounts.mode === "rows-fallback"
			? isIncome
				? t.topics.explainerRowFallbackIncome
				: t.topics.explainerRowFallbackExpenses
			: isIncome
				? t.topics.explainerItemsIncome
				: t.topics.explainerItemsExpenses;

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
		sumSummaryDetail: sumSentence(
			accounts.entries.map((entry) => entry.amount),
			accounts.totalAmount,
			locale,
			accounts.taxOverviewSource
				? {
						roundedParts: {
							totalIsExactPrinted: Boolean(accounts.totalIsExactPrinted),
							hasCalculatedRemainder: Boolean(accounts.hasCalculatedRemainder),
						},
					}
				: undefined,
		),
		rows,
		segments,
		otherNote,
		expensesBasisSummary: exp.ringBasisSummary,
		expensesBasisNote: explainerNote,
	};
}

/** Build the multi-year per-item course for an `items` topic (`steuern`, `kreisumlage`). */
export function prepareTopicItemsCourse(params: {
	topic: TopicConfig;
	fiscalYear: number;
	budget: Budget;
	snapshots: ReadonlyMap<number, PlanSnapshot>;
	detailsByPlanYear: ReadonlyMap<number, ReadonlyMap<string, UnitDetail>>;
	baseColorSlot: ChartSlot;
	locale: Locale;
	taxOverview?: TaxOverview | null;
}): PreparedItemsCourse {
	const { topic, fiscalYear, budget, snapshots, detailsByPlanYear, baseColorSlot, locale, taxOverview } = params;
	const t = copy[locale];
	const tp = t.topics;
	const topicName = topicDisplayName(topic, locale);
	const isIncome = topic.measure === "income";

	const navigable = getNavigableYears(budget);
	const planning = getPlanningYears(budget);
	const allFy = [...navigable, ...planning].sort((a, b) => a.fiscal_year - b.fiscal_year);

	const rawYears: RawItemCourseYear[] = [];
	const itemMeta = new Map<
		string,
		{
			itemCode: string | null;
			label: string;
			labelLang?: string;
			isOtherGroup: boolean;
			latestAmount: number;
			latestYear: number;
		}
	>();
	const amountsByKey = new Map<string, Map<number, number | null>>();
	const planYearsDesc = [...snapshots.keys()].sort((a, b) => b - a);

	type ExtractedCourseHit =
		| { kind: "in-force"; extracted: ResolvedTopicAccounts }
		| { kind: "dropped-original"; extracted: ResolvedTopicAccounts };

	const tryExtractForPlan = (planYear: number, col: ColumnRef): ExtractedCourseHit | null => {
		const snap = snapshots.get(planYear);
		const details = detailsByPlanYear.get(planYear);
		if (!snap?.taskIndex || !details) return null;
		const resolved = resolveTopicParts(topic, snap.taskIndex, col);
		if (resolved.parts.length === 0) return null;
		const extracted = extractTopicAccountParts({
			topic,
			resolved,
			taskIndex: snap.taskIndex,
			detailsBySlug: details,
			col,
			locale,
			taxOverview,
		});
		if (!extracted) return null;
		if (
			extracted.mode === "items" &&
			extracted.totalAmount !== null &&
			(extracted.entries.length > 0 || extracted.cutToZeroBySupplement)
		) {
			return { kind: "in-force", extracted };
		}
		if (
			(extracted.mode === "rows-fallback" || extracted.mode === "partial-dropped") &&
			extracted.droppedOriginalItems.length > 0
		) {
			return { kind: "dropped-original", extracted };
		}
		return null;
	};

	const resolveDetailedForFiscalYear = (
		fy: (typeof allFy)[number],
	): { extracted: ResolvedTopicAccounts; basis: ItemCourseBasis; droppedSupplementNumber?: number | null } | null => {
		if (fy.status === "planning") {
			const direct = tryExtractForPlan(fy.best.plan_year, { fiscalYear: fy.fiscal_year, role: fy.best.role });
			if (direct?.kind === "in-force") return { extracted: direct.extracted, basis: "planning" };
			if (direct?.kind === "dropped-original") {
				return {
					extracted: direct.extracted,
					basis: "original",
					droppedSupplementNumber: direct.extracted.droppedSupplementNumber,
				};
			}
			for (const py of planYearsDesc) {
				if (py === fy.best.plan_year) continue;
				const alt = tryExtractForPlan(py, { fiscalYear: fy.fiscal_year, role: "planning" });
				if (alt?.kind === "in-force") return { extracted: alt.extracted, basis: "planning" };
			}
			return null;
		}

		// Priority 1: actual column from primary plan or any other detailed plan carrying an actual column for this year.
		if (hasPlanActualColumn(fy)) {
			const directActual = tryExtractForPlan(fy.best.plan_year, { fiscalYear: fy.fiscal_year, role: "actual" });
			if (directActual?.kind === "in-force") return { extracted: directActual.extracted, basis: "actual" };
		}
		for (const py of planYearsDesc) {
			if (hasPlanActualColumn(fy) && py === fy.best.plan_year) continue;
			const altActual = tryExtractForPlan(py, { fiscalYear: fy.fiscal_year, role: "actual" });
			if (altActual?.kind === "in-force") return { extracted: altActual.extracted, basis: "actual" };
		}

		// Priority 2: planned column from fy.planned (including supplement-dropped years marked as original)
		// or any detailed plan carrying plan / previous_plan for this year.
		if (fy.planned) {
			const directPlan = tryExtractForPlan(fy.planned.plan_year, {
				fiscalYear: fy.fiscal_year,
				role: fy.planned.role,
			});
			if (directPlan?.kind === "in-force") return { extracted: directPlan.extracted, basis: "plan" };
			if (directPlan?.kind === "dropped-original") {
				return {
					extracted: directPlan.extracted,
					basis: "original",
					droppedSupplementNumber: directPlan.extracted.droppedSupplementNumber,
				};
			}
		}
		for (const role of ["plan", "previous_plan"] as const) {
			for (const py of planYearsDesc) {
				const altPlan = tryExtractForPlan(py, { fiscalYear: fy.fiscal_year, role });
				if (altPlan?.kind === "in-force") return { extracted: altPlan.extracted, basis: "plan" };
			}
		}
		return null;
	};

	const recordItemAmount = (
		key: string,
		year: number,
		amount: number,
		meta: { itemCode: string | null; label: string; labelLang?: string; isOtherGroup: boolean },
	) => {
		let yearMap = amountsByKey.get(key);
		if (!yearMap) {
			yearMap = new Map();
			amountsByKey.set(key, yearMap);
		}
		const prev = yearMap.get(year);
		yearMap.set(year, prev === undefined || prev === null ? amount : prev + amount);

		const existing = itemMeta.get(key);
		const incomingNonEmpty = meta.label.trim().length > 0;
		if (!existing) {
			itemMeta.set(key, {
				itemCode: meta.itemCode || null,
				label: meta.label,
				labelLang: meta.labelLang,
				isOtherGroup: meta.isOtherGroup,
				latestAmount: yearMap.get(year) ?? amount,
				latestYear: year,
			});
		} else if (year >= existing.latestYear) {
			const keepExistingLabel = !incomingNonEmpty && existing.label.trim().length > 0;
			itemMeta.set(key, {
				itemCode: meta.itemCode || existing.itemCode || null,
				label: keepExistingLabel ? existing.label : meta.label,
				labelLang: keepExistingLabel ? existing.labelLang : meta.labelLang,
				isOtherGroup: meta.isOtherGroup,
				latestAmount: yearMap.get(year) ?? amount,
				latestYear: year,
			});
		}
	};

	for (const fy of allFy) {
		const hit = resolveDetailedForFiscalYear(fy);
		if (!hit) continue;
		const { extracted, basis, droppedSupplementNumber } = hit;

		rawYears.push({
			year: fy.fiscal_year,
			basis,
			isCurrentYear: fy.fiscal_year === fiscalYear,
			...(basis === "original" ? { droppedSupplementNumber } : {}),
			...(extracted.taxOverviewSource ? { precisionEur: extracted.taxOverviewSource.precisionEur } : {}),
		});

		if (basis === "original") {
			for (const dropped of extracted.droppedOriginalItems) {
				if (dropped.matched) {
					const key = dropped.itemCode ? `item:${dropped.itemCode}` : `lbl:${normalizeSearchText(dropped.label)}`;
					recordItemAmount(key, fy.fiscal_year, dropped.originalAmount, {
						itemCode: dropped.itemCode || null,
						label: dropped.label,
						labelLang: dropped.labelLang,
						isOtherGroup: false,
					});
				} else if (topic.itemsGroupRest) {
					recordItemAmount("__other_items__", fy.fiscal_year, dropped.originalAmount, {
						itemCode: null,
						label: tp.otherItemsLabel,
						labelLang: undefined,
						isOtherGroup: true,
					});
				}
			}
			continue;
		}

		for (const entry of extracted.entries) {
			recordItemAmount(entry.key, fy.fiscal_year, entry.amount, {
				itemCode: entry.itemCode || null,
				label: entry.label,
				labelLang: entry.labelLang,
				isOtherGroup: entry.isOtherGroup,
			});
		}
		for (const zeroItem of extracted.cutToZeroItems ?? []) {
			if (!extracted.entries.some((e) => e.key === zeroItem.key)) {
				recordItemAmount(zeroItem.key, fy.fiscal_year, 0, {
					itemCode: zeroItem.itemCode || null,
					label: zeroItem.label,
					labelLang: zeroItem.labelLang,
					isOtherGroup: zeroItem.isOtherGroup,
				});
			}
		}
	}

	// Keep named items descending by active-year amount (fallback latest), and "Sonstige" last.
	const sortedEntries = [...itemMeta.entries()].sort(([aKey, aMeta], [bKey, bMeta]) => {
		if (aMeta.isOtherGroup !== bMeta.isOtherGroup) return aMeta.isOtherGroup ? 1 : -1;
		const aCur = amountsByKey.get(aKey)?.get(fiscalYear) ?? aMeta.latestAmount;
		const bCur = amountsByKey.get(bKey)?.get(fiscalYear) ?? bMeta.latestAmount;
		if (bCur !== aCur) return bCur - aCur;
		return aMeta.label.localeCompare(bMeta.label, "de-DE");
	});

	let shadeIdx = 0;
	const series: RawItemCourseSeries[] = sortedEntries.map(([key, meta]) => {
		let colorSlot: ChartSlot;
		let colorShade: ReturnType<typeof shadeForRank> | undefined;
		if (meta.isOtherGroup) {
			colorSlot = "other";
		} else if (isIncome) {
			const c = incomeColour(shadeIdx);
			colorSlot = c.slot;
			colorShade = c.shade;
			shadeIdx += 1;
		} else {
			colorSlot = baseColorSlot;
			colorShade = shadeForRank(shadeIdx);
			shadeIdx += 1;
		}
		const resolvedLabel =
			!meta.label.trim() && meta.itemCode
				? formatChartAccountLabel(meta.itemCode, "", locale)
				: { label: meta.label, labelLang: meta.labelLang };
		return {
			id: key.replace(/[^a-z0-9_-]+/gi, "-"),
			itemCode: meta.itemCode,
			label: resolvedLabel.label,
			labelLang: resolvedLabel.labelLang,
			isOtherGroup: meta.isOtherGroup,
			colorSlot,
			colorShade,
			amountsByYear: amountsByKey.get(key) ?? new Map(),
		};
	});

	return prepareItemsCourseModel({
		locale,
		heading: tp.itemsCourseHeading,
		lead: tp.itemsCourseLead,
		tableSummary: tp.itemsCourseTableSummary,
		tableCaption: fill(tp.itemsCourseTableCaption, { topicName }),
		tableRegionLabel: fill(tp.itemsCourseTableRegionLabel, { topicName }),
		csvLabel: tp.itemsCourseCsvLabel,
		csvFileName: topicItemsCsvFileName(locale, topic.id),
		years: rawYears,
		series,
	});
}

/** Stable cross-plan identity key for a resolved topic part (used to detect reorganisations across years). */
export function canonicalTopicPartKey(part: ResolvedTopicPart): string {
	if (part.node.kind === "area" || part.node.kind === "group") {
		return part.code ? `code:${part.code.trim()}` : `node:${part.node.id}`;
	}
	return `unit:${(part.code ?? "").trim()}:${normalizeSearchText(part.node.label)}`;
}

export interface TopicYearRow {
	year: number;
	isPlanning: boolean;
	isMissing: boolean;
	missingReason?: string;
	sourceNote?: string;
	href?: string;
	actualAmount: number | null;
	actualShort: string | null;
	actualExact: string | null;
	plannedAmount: number | null;
	plannedShort: string | null;
	plannedExact: string | null;
	planningAmount: number | null;
	planningShort: string | null;
	planningExact: string | null;
	/** Expense topics: own income & municipal subsidy (= expenses − income). Interest topics: interest income & net. */
	actualIncome: number | null;
	actualSubsidy: number | null;
	plannedIncome: number | null;
	plannedSubsidy: number | null;
	planningIncome: number | null;
	planningSubsidy: number | null;
	bestIncomeExact: string | null;
	bestSubsidyExact: string | null;
	/** Basis followed by best-basis columns (Eigene Einnahmen, Zuschuss, Zinserträge, Zinsen netto, Kernreihe). */
	bestBasis: ItemCourseBasis | null;
	bestBasisLabel: string | null;
	partCount: number;
	partLabels: string[];
	compositionChanged: boolean;
	addedParts: string[];
	removedParts: string[];
	compositionDiffText: string | null;
	coreActualAmount: number | null;
	corePlannedAmount: number | null;
	corePlanningAmount: number | null;
	coreBestExact: string | null;
}

export interface TopicCoreSeries {
	partLabels: string[];
	partCount: number;
	slots: OverviewChartSlotInput[];
	yTicks: readonly OverviewChartYTick[];
	chartAltSentence: string;
}

export interface TopicYearsModel {
	show: boolean;
	measure: TopicConfig["measure"];
	showOwnIncomeAndSubsidy: boolean;
	hasNegativeSubsidy: boolean;
	showInterestBreakdown: boolean;
	colorSlot: ChartSlot;
	slots: OverviewChartSlotInput[];
	yTicks: readonly OverviewChartYTick[];
	rows: TopicYearRow[];
	hasAnyPlanning: boolean;
	hasPartCountVariation: boolean;
	hasCompositionChange: boolean;
	compositionChanges: { year: number; diffText: string }[];
	missingYearNotes: { year: number; reason: string }[];
	coreSeries: TopicCoreSeries | null;
	coreUnavailableNote: string | null;
	chartAltSentence: string;
	csvHref: string;
	csvFileName: string;
}

export interface PrepareTopicYearsOptions {
	accountsByYear?: ReadonlyMap<number, AnnualAccounts>;
	detailsByPlanYear?: ReadonlyMap<number, ReadonlyMap<string, UnitDetail>>;
	taxOverview?: TaxOverview | null;
}

function niceEuroCeil(value: number): number {
	if (!Number.isFinite(value) || value <= 0) return 0;
	const exp = Math.floor(Math.log10(value));
	const unit = 10 ** exp;
	for (const mult of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) {
		const cand = mult * unit;
		if (cand >= value) return Math.round(cand);
	}
	return Math.round(10 * unit);
}

/** Build readable y-axis euro ticks (0, mid, top) for a topic course bar chart. */
export function buildEuroBarYTicks(slots: readonly OverviewChartSlotInput[], locale: Locale): OverviewChartYTick[] {
	const values: number[] = [];
	for (const s of slots) {
		if (s.actualExpenses !== null) values.push(s.actualExpenses);
		if (s.plannedExpenses !== null) values.push(s.plannedExpenses);
		if (s.planningExpenses != null) values.push(s.planningExpenses);
	}
	if (values.length === 0) return [];
	const maxPos = Math.max(0, ...values);
	const minNeg = Math.min(0, ...values);
	const top = niceEuroCeil(maxPos);
	const ticks: number[] = [];
	if (minNeg < 0) {
		ticks.push(-niceEuroCeil(Math.abs(minNeg)));
	}
	ticks.push(0);
	if (top > 0) {
		ticks.push(Math.round(top / 2), top);
	}
	return ticks.map((value) => ({
		value,
		label: formatEuroShort(value, locale),
	}));
}

function csvCell(value: string | number | null | undefined): string {
	if (value === null || value === undefined) return "";
	const str = String(value);
	if (/[",\r\n]/.test(str)) {
		return `"${str.replaceAll('"', '""')}"`;
	}
	return str;
}

interface InternalYearData {
	year: number;
	isPlanning: boolean;
	href?: string;
	sourceNote?: string;
	actualAmount: number | null;
	plannedAmount: number | null;
	planningAmount: number | null;
	actualIncome: number | null;
	actualSubsidy: number | null;
	plannedIncome: number | null;
	plannedSubsidy: number | null;
	planningIncome: number | null;
	planningSubsidy: number | null;
	partCount: number;
	partResolution: "items" | "rows" | "units";
	partMap: Map<string, string>;
	actualPartAmounts: Map<string, number | null>;
	plannedPartAmounts: Map<string, number | null>;
	planningPartAmounts: Map<string, number | null>;
}

/**
 * Compute a topic's course across all released fiscal years (actual, planned,
 * and planning where available). Handles:
 * - Own income & municipal subsidy (= expenses − income) for expense topics
 * - Whole-budget gross interest paid, interest income & net for `interest` topics
 * - Restated `previous_plan` fill or explicit missing-year reason in table + chart
 * - Composition change markers & named added/missing parts between consecutive years
 * - Comparable core series (parts present in every year with figures)
 */
export function prepareTopicYears(
	topic: TopicConfig,
	budget: Budget,
	snapshots: ReadonlyMap<number, PlanSnapshot>,
	locale: Locale,
	colorSlot: ChartSlot,
	options: PrepareTopicYearsOptions = {},
): TopicYearsModel {
	const t = copy[locale];
	const tp = t.topics;
	const ov = t.overview;
	const topicName = topicDisplayName(topic, locale);
	const navigable = getNavigableYears(budget);
	const planningYears = getPlanningYears(budget);
	const measure = topic.measure ?? "expenses";
	const isIncome = measure === "income";
	const isInterest = measure === "interest";
	const isItems = isTopicItemsMode(topic);
	const showOwnIncomeAndSubsidy = measure === "expenses" && !isItems;
	const showInterestBreakdown = isInterest;

	const dataByYear = new Map<number, InternalYearData>();
	const planYearsAsc = [...snapshots.keys()].sort((a, b) => a - b);
	const planYearsDesc = [...planYearsAsc].reverse();

	const formatPartLabel = (
		part: ResolvedTopicPart,
		siblings: readonly ResolvedTopicPart[],
		taskIndex: LensIndex | null,
	): string => {
		const base = normalizePrintedLabel(part.node.label);
		if (siblings.length <= 1) return base;
		const hasNonCentralTwin = siblings.some((s) => !isCentralPropertyCode(s.code));
		const groupNode = taskIndex ? getTrail(taskIndex, part.node.id).find((step) => step.kind === "group") : undefined;
		const isBuilding = isBuildingUnitTwin({
			nodeKind: part.node.kind,
			code: part.code,
			label: part.node.label,
			groupLabel: groupNode?.label,
			hasNonCentralTwin,
		});
		if (isBuilding) return `${base} (${t.directory.buildingTag})`;
		if (part.areaLabel) return `${base} (${part.areaLabel})`;
		if (part.code) return `${base} (${part.code})`;
		return base;
	};

	const collectPartMap = (
		res: ResolvedTopic,
		taskIndex: LensIndex | null,
	): { map: Map<string, string>; amounts: Map<string, number | null> } => {
		const map = new Map<string, string>();
		const amounts = new Map<string, number | null>();
		// Only count parts with actual non-zero figures in this year (review_1 F2):
		// a 0 € placeholder unit for a future reorganisation is not "present with figures".
		const activeParts = res.parts.filter((p) => {
			const val = topicPartMeasure(p, measure);
			return val !== null && val !== 0;
		});
		const byLabel = new Map<string, ResolvedTopicPart[]>();
		for (const p of res.parts) {
			const lbl = normalizePrintedLabel(p.node.label);
			const list = byLabel.get(lbl) ?? [];
			list.push(p);
			byLabel.set(lbl, list);
		}
		for (const p of activeParts) {
			const key = canonicalTopicPartKey(p);
			const siblings = byLabel.get(normalizePrintedLabel(p.node.label)) ?? [p];
			map.set(key, formatPartLabel(p, siblings, taskIndex));
			amounts.set(key, topicPartMeasure(p, measure));
		}
		return { map, amounts };
	};

	type ItemsColResolution =
		| {
				status: "resolved";
				total: number;
				partResolution: "items" | "rows";
				partMap: Map<string, string>;
				amounts: Map<string, number | null>;
		  }
		| { status: "partial-dropped"; supplementNumber: number | null; planYear: number }
		| { status: "unreported"; planYear: number }
		| { status: "no-detail" };

	const partialDroppedYears = new Map<number, { planYear: number; supplementNumber: number | null }>();
	const unreportedItemsYears = new Map<number, number>();

	const resolveItemsTotalForCol = (planYear: number, col: ColumnRef): ItemsColResolution => {
		if (!isItems) return { status: "no-detail" };
		const snap = snapshots.get(planYear);
		const details = options.detailsByPlanYear?.get(planYear);
		if (!snap?.taskIndex || !details) return { status: "no-detail" };
		const res = resolveTopicParts(topic, snap.taskIndex, col);
		if (res.parts.length === 0) return { status: "no-detail" };
		const extracted = extractTopicAccountParts({
			topic,
			resolved: res,
			taskIndex: snap.taskIndex,
			detailsBySlug: details,
			col,
			locale,
			taxOverview: options.taxOverview,
		});
		if (!extracted) return { status: "no-detail" };
		if (extracted.mode === "partial-dropped") {
			return { status: "partial-dropped", supplementNumber: extracted.droppedSupplementNumber, planYear };
		}
		if (extracted.mode === "unreported") {
			return { status: "unreported", planYear };
		}
		if (extracted.totalAmount === null || (extracted.entries.length === 0 && !extracted.cutToZeroBySupplement)) {
			return { status: "no-detail" };
		}
		const partMap = new Map<string, string>();
		const amounts = new Map<string, number | null>();
		for (const e of extracted.entries) {
			partMap.set(e.key, e.label);
			amounts.set(e.key, e.amount);
		}
		for (const z of extracted.cutToZeroItems ?? []) {
			if (!partMap.has(z.key)) {
				partMap.set(z.key, z.label);
				amounts.set(z.key, 0);
			}
		}
		return {
			status: "resolved",
			total: extracted.totalAmount,
			partResolution: extracted.mode === "rows-fallback" ? "rows" : "items",
			partMap,
			amounts,
		};
	};

	const resolveItemsFallbackForYear = (
		fiscalYear: number,
		roles: readonly ColumnRef["role"][],
		skipPlanYear?: number,
	): Extract<ItemsColResolution, { status: "resolved" }> | null => {
		if (!isItems) return null;
		for (const role of roles) {
			for (const py of planYearsDesc) {
				if (py === skipPlanYear) continue;
				const hit = resolveItemsTotalForCol(py, { fiscalYear, role });
				if (hit.status === "resolved") return hit;
			}
		}
		return null;
	};

	for (const fy of navigable) {
		let actualAmount: number | null = null;
		let plannedAmount: number | null = null;
		let actualIncome: number | null = null;
		let actualSubsidy: number | null = null;
		let plannedIncome: number | null = null;
		let plannedSubsidy: number | null = null;
		let bestPartMap = new Map<string, string>();
		let actualPartAmounts = new Map<string, number | null>();
		let plannedPartAmounts = new Map<string, number | null>();
		let bestPartCount = 0;
		let partResolution: "items" | "rows" | "units" = "units";
		let hasTopicPage = false;
		let sourceNote: string | undefined;

		if (isInterest) {
			// Check annual accounts first for actual interest (e.g. 2025 accounts).
			if (hasAccountsResult(fy)) {
				const acc = options.accountsByYear?.get(fy.fiscal_year);
				const accInt = extractAccountsInterest(acc);
				if (accInt.paid !== null && accInt.paid > 0) {
					actualAmount = accInt.paid;
					actualIncome = accInt.received;
					actualSubsidy = actualIncome !== null ? actualIncome - actualAmount : null;
				}
			}
			if (actualAmount === null && hasPlanActualColumn(fy)) {
				const bestSnap = snapshots.get(fy.best.plan_year);
				if (bestSnap?.taskIndex) {
					const res = resolveTopicParts(topic, bestSnap.taskIndex, {
						fiscalYear: fy.fiscal_year,
						role: fy.best.role,
					});
					if (res.totalExpenses !== null) {
						actualAmount = res.totalExpenses;
						actualIncome = res.totalIncome;
						actualSubsidy = res.totalResult;
						bestPartCount = res.parts.length;
						hasTopicPage = res.parts.length > 0;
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
					if (res.totalExpenses !== null) {
						plannedAmount = res.totalExpenses;
						plannedIncome = res.totalIncome;
						plannedSubsidy = res.totalResult;
						if (bestPartCount === 0) bestPartCount = res.parts.length;
						if (res.parts.length > 0) hasTopicPage = true;
					}
				}
			}
		} else {
			if (hasPlanActualColumn(fy)) {
				const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: fy.best.role };
				const direct = resolveItemsTotalForCol(fy.best.plan_year, col);
				if (direct.status === "partial-dropped") {
					partialDroppedYears.set(fy.fiscal_year, {
						planYear: direct.planYear,
						supplementNumber: direct.supplementNumber,
					});
				} else {
					const itemOverride =
						direct.status === "resolved"
							? direct
							: resolveItemsFallbackForYear(fy.fiscal_year, ["actual"], fy.best.plan_year);
					if (itemOverride) {
						actualAmount = itemOverride.total;
						bestPartMap = itemOverride.partMap;
						actualPartAmounts = itemOverride.amounts;
						bestPartCount = itemOverride.partMap.size;
						partResolution = itemOverride.partResolution;
						hasTopicPage = true;
					} else if (direct.status === "unreported") {
						unreportedItemsYears.set(fy.fiscal_year, direct.planYear);
					} else {
						const bestSnap = snapshots.get(fy.best.plan_year);
						if (bestSnap?.taskIndex) {
							const res = resolveTopicParts(topic, bestSnap.taskIndex, col);
							const tot = resolvedTopicTotal(res);
							if (res.parts.length > 0 && tot !== null) {
								actualAmount = tot;
								actualIncome = res.totalIncome;
								actualSubsidy = res.totalSubsidy;
								const collected = collectPartMap(res, bestSnap.taskIndex);
								bestPartMap = collected.map;
								actualPartAmounts = collected.amounts;
								bestPartCount = collected.map.size;
								partResolution = "units";
								hasTopicPage = true;
							}
						}
					}
				}
			}

			if (fy.planned) {
				const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: fy.planned.role };
				const direct = resolveItemsTotalForCol(fy.planned.plan_year, col);
				if (direct.status === "partial-dropped") {
					partialDroppedYears.set(fy.fiscal_year, {
						planYear: direct.planYear,
						supplementNumber: direct.supplementNumber,
					});
				} else {
					const itemOverride =
						direct.status === "resolved"
							? direct
							: resolveItemsFallbackForYear(fy.fiscal_year, ["plan", "previous_plan"], fy.planned.plan_year);
					if (itemOverride) {
						plannedAmount = itemOverride.total;
						plannedPartAmounts = itemOverride.amounts;
						if (bestPartCount === 0 || (isItems && partResolution === "units")) {
							bestPartMap = itemOverride.partMap;
							bestPartCount = itemOverride.partMap.size;
							partResolution = itemOverride.partResolution;
						}
						if (!hasPlanActualColumn(fy)) hasTopicPage = true;
					} else if (direct.status === "unreported") {
						unreportedItemsYears.set(fy.fiscal_year, direct.planYear);
					} else {
						const planSnap = snapshots.get(fy.planned.plan_year);
						if (planSnap?.taskIndex) {
							const res = resolveTopicParts(topic, planSnap.taskIndex, col);
							const tot = resolvedTopicTotal(res);
							if (res.parts.length > 0 && tot !== null) {
								plannedAmount = tot;
								plannedIncome = res.totalIncome;
								plannedSubsidy = res.totalSubsidy;
								const collected = collectPartMap(res, planSnap.taskIndex);
								plannedPartAmounts = collected.amounts;
								if (bestPartCount === 0) {
									bestPartMap = collected.map;
									bestPartCount = collected.map.size;
									partResolution = "units";
								}
								if (!hasPlanActualColumn(fy)) hasTopicPage = true;
							}
						}
					}
				}
			} else if (isItems && partResolution === "units") {
				// Early year without fy.planned whose actual table lacked account detail (e.g. 2019 in plan 2021):
				// resolve itemized planned breakdown from a detailed plan's previous_plan/plan column so part identity stays consistent.
				const itemPlanFallback = resolveItemsFallbackForYear(fy.fiscal_year, ["plan", "previous_plan"]);
				if (itemPlanFallback) {
					plannedAmount = itemPlanFallback.total;
					plannedPartAmounts = itemPlanFallback.amounts;
					bestPartMap = itemPlanFallback.partMap;
					bestPartCount = itemPlanFallback.partMap.size;
					partResolution = itemPlanFallback.partResolution;
				}
			}

			// Fallback for a navigable year whose own plan did not break out this topic's units
			// (e.g. "Baden und Schwimmen" in 2025 restated in plan 2026's previous_plan column):
			// fill from the nearest newer plan's `previous_plan` column when it carries a positive total.
			if (
				actualAmount === null &&
				plannedAmount === null &&
				!partialDroppedYears.has(fy.fiscal_year) &&
				!unreportedItemsYears.has(fy.fiscal_year)
			) {
				for (const newerPlanYear of planYearsAsc) {
					if (newerPlanYear <= fy.fiscal_year) continue;
					const snap = snapshots.get(newerPlanYear);
					if (!snap?.taskIndex) continue;
					const prevCol: ColumnRef = { fiscalYear: fy.fiscal_year, role: "previous_plan" };
					const res = resolveTopicParts(topic, snap.taskIndex, prevCol);
					const tot = resolvedTopicTotal(res);
					if (res.parts.length > 0 && tot !== null && tot > 0) {
						plannedAmount = tot;
						plannedIncome = res.totalIncome;
						plannedSubsidy = res.totalSubsidy;
						const collected = collectPartMap(res, snap.taskIndex);
						bestPartMap = collected.map;
						plannedPartAmounts = collected.amounts;
						bestPartCount = collected.map.size;
						partResolution = "units";
						sourceNote = fill(tp.restatedFromPlanNote, { planYear: newerPlanYear });
						break;
					}
				}
			}
		}

		if (actualAmount === null && plannedAmount === null) continue;
		dataByYear.set(fy.fiscal_year, {
			year: fy.fiscal_year,
			isPlanning: false,
			href: hasTopicPage ? topicRoute(locale, fy.fiscal_year, topic.id) : undefined,
			sourceNote,
			actualAmount,
			plannedAmount,
			planningAmount: null,
			actualIncome,
			actualSubsidy,
			plannedIncome,
			plannedSubsidy,
			planningIncome: null,
			planningSubsidy: null,
			partCount: bestPartCount,
			partResolution,
			partMap: bestPartMap,
			actualPartAmounts,
			plannedPartAmounts,
			planningPartAmounts: new Map(),
		});
	}

	for (const fy of planningYears) {
		const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: fy.best.role };
		const direct = resolveItemsTotalForCol(fy.best.plan_year, col);
		if (direct.status === "partial-dropped") {
			partialDroppedYears.set(fy.fiscal_year, {
				planYear: direct.planYear,
				supplementNumber: direct.supplementNumber,
			});
			continue;
		}
		const itemOverride =
			direct.status === "resolved"
				? direct
				: resolveItemsFallbackForYear(fy.fiscal_year, ["planning"], fy.best.plan_year);
		if (itemOverride) {
			dataByYear.set(fy.fiscal_year, {
				year: fy.fiscal_year,
				isPlanning: true,
				actualAmount: null,
				plannedAmount: null,
				planningAmount: itemOverride.total,
				actualIncome: null,
				actualSubsidy: null,
				plannedIncome: null,
				plannedSubsidy: null,
				planningIncome: null,
				planningSubsidy: null,
				partCount: itemOverride.partMap.size,
				partResolution: itemOverride.partResolution,
				partMap: itemOverride.partMap,
				actualPartAmounts: new Map(),
				plannedPartAmounts: new Map(),
				planningPartAmounts: itemOverride.amounts,
			});
			continue;
		}
		const snap = snapshots.get(fy.best.plan_year);
		if (!snap?.taskIndex) continue;
		const res = resolveTopicParts(topic, snap.taskIndex, col);
		const planningTotal = resolvedTopicTotal(res);
		if (planningTotal === null || (!isInterest && res.parts.length === 0)) continue;
		const collected = collectPartMap(res, snap.taskIndex);
		dataByYear.set(fy.fiscal_year, {
			year: fy.fiscal_year,
			isPlanning: true,
			actualAmount: null,
			plannedAmount: null,
			planningAmount: planningTotal,
			actualIncome: null,
			actualSubsidy: null,
			plannedIncome: null,
			plannedSubsidy: null,
			planningIncome: res.totalIncome,
			planningSubsidy: isInterest ? res.totalResult : res.totalSubsidy,
			partCount: isInterest ? res.parts.length : collected.map.size,
			partResolution: "units",
			partMap: collected.map,
			actualPartAmounts: new Map(),
			plannedPartAmounts: new Map(),
			planningPartAmounts: collected.amounts,
		});
	}

	const presentData = [...dataByYear.values()].sort((a, b) => a.year - b.year);
	const nonPlanningCount = presentData.filter((r) => !r.isPlanning).length;
	const show = presentData.length >= 2 && nonPlanningCount >= 1;
	const hasAnyPlanning = presentData.some((r) => r.isPlanning);
	const distinctPartCounts = new Set(presentData.map((r) => r.partCount));
	const hasPartCountVariation = !isInterest && distinctPartCounts.size > 1;

	// Detect composition changes between consecutive present years (Neu-M4).
	const compositionByYear = new Map<
		number,
		{ changed: boolean; added: string[]; removed: string[]; diffText: string | null }
	>();
	const compositionChanges: { year: number; diffText: string }[] = [];
	if (!isInterest) {
		for (let i = 0; i < presentData.length; i++) {
			const cur = presentData[i];
			if (i === 0) {
				compositionByYear.set(cur.year, { changed: false, added: [], removed: [], diffText: null });
				continue;
			}
			const prev = presentData[i - 1];
			// Never compare lump unit keys against detailed account keys on an items topic (review_1 F4):
			// gaining account detail changes resolution, not composition.
			if (isItems && prev.partResolution !== cur.partResolution) {
				compositionByYear.set(cur.year, { changed: false, added: [], removed: [], diffText: null });
				continue;
			}
			const added: string[] = [];
			const removed: string[] = [];
			for (const [k, label] of cur.partMap.entries()) {
				if (!prev.partMap.has(k)) added.push(label);
			}
			for (const [k, label] of prev.partMap.entries()) {
				if (!cur.partMap.has(k)) removed.push(label);
			}
			added.sort((a, b) => a.localeCompare(b, "de-DE"));
			removed.sort((a, b) => a.localeCompare(b, "de-DE"));
			const changed = added.length > 0 || removed.length > 0;
			let diffText: string | null = null;
			if (changed) {
				const segs: string[] = [];
				if (added.length > 0) segs.push(`${tp.compositionAddedPrefix} ${added.join(", ")}`);
				if (removed.length > 0) segs.push(`${tp.compositionRemovedPrefix} ${removed.join(", ")}`);
				diffText = segs.join("; ");
				compositionChanges.push({ year: cur.year, diffText });
			}
			compositionByYear.set(cur.year, { changed, added, removed, diffText });
		}
	}
	const hasCompositionChange = compositionChanges.length > 0;

	const rowPrimaryPartAmount = (row: InternalYearData, key: string): number | null => {
		if (row.actualAmount !== null && row.actualPartAmounts.size > 0) {
			return row.actualPartAmounts.get(key) ?? null;
		}
		if (row.plannedAmount !== null && row.plannedPartAmounts.size > 0) {
			return row.plannedPartAmounts.get(key) ?? null;
		}
		if (row.planningAmount !== null && row.planningPartAmounts.size > 0) {
			return row.planningPartAmounts.get(key) ?? null;
		}
		return null;
	};

	// Compute comparable core series (parts present with non-zero figures in EVERY present year; review_1 F2).
	const coreKeys = new Set<string>();
	let corePartLabels: string[] = [];
	if (hasCompositionChange && presentData.length >= 2) {
		for (const key of presentData[0].partMap.keys()) {
			const presentWithNonZeroInEveryYear = presentData.every((row) => {
				if (!row.partMap.has(key)) return false;
				const val = rowPrimaryPartAmount(row, key);
				return val !== null && val !== 0;
			});
			if (presentWithNonZeroInEveryYear) {
				coreKeys.add(key);
			}
		}
		const newestRow = presentData[presentData.length - 1];
		const rawLabels = [...coreKeys].map((k) => ({
			key: k,
			label: newestRow.partMap.get(k) ?? presentData[0].partMap.get(k) ?? k,
		}));
		const labelCounts = new Map<string, number>();
		for (const item of rawLabels) {
			labelCounts.set(item.label, (labelCounts.get(item.label) ?? 0) + 1);
		}
		corePartLabels = rawLabels
			.map((item) => {
				if ((labelCounts.get(item.label) ?? 0) <= 1) return item.label;
				const codeMatch = item.key.match(/^(?:unit|code):([^:]+)/);
				return codeMatch?.[1] ? `${item.label} (${codeMatch[1]})` : item.label;
			})
			.sort((a, b) => a.localeCompare(b, "de-DE"));
	}

	const sumCore = (partAmounts: ReadonlyMap<string, number | null>): number | null => {
		if (coreKeys.size === 0 || partAmounts.size === 0) return null;
		let sum = 0;
		for (const k of coreKeys) {
			const val = partAmounts.get(k);
			if (val === null || val === undefined || val === 0) return null;
			sum += val;
		}
		return sum;
	};

	const fyByYear = new Map((budget.years ?? []).map((fy) => [fy.fiscal_year, fy]));
	const planDocByYear = new Map(budget.plans.map((p) => [p.plan_year, p.document]));

	const diagnoseMissingYear = (year: number): string => {
		const partialDropped = partialDroppedYears.get(year);
		if (partialDropped) {
			return fill(tp.missingYearSupplementDropped, {
				ordinal: formatOrdinal(partialDropped.supplementNumber ?? 1, locale),
				planYear: partialDropped.planYear,
			});
		}
		if (unreportedItemsYears.has(year)) {
			return fill(tp.missingYearItemsUnreported, { year });
		}
		const fy = fyByYear.get(year);
		if (!fy) return fill(tp.missingYearNoPlan, { year });
		const sourcePlanYear = fy.planned?.plan_year ?? fy.best.plan_year;
		const doc = planDocByYear.get(sourcePlanYear);
		if (doc?.held_back_tables && doc.held_back_tables.length > 0) {
			const matchedHeldBack = doc.held_back_tables.some(
				(hb) =>
					hb.statement === "result" &&
					(topic.unitNames.some((pat) => normalizeSearchText(hb.unit.name).includes(normalizeSearchText(pat))) ||
						topic.synonymsDe.some((syn) => normalizeSearchText(hb.unit.name).includes(normalizeSearchText(syn)))),
			);
			if (matchedHeldBack) {
				return fill(tp.missingYearHeldBack, { year, planYear: sourcePlanYear });
			}
		}
		const snap = snapshots.get(sourcePlanYear);
		if (snap?.taskIndex) {
			const col: ColumnRef = fy.planned
				? { fiscalYear: year, role: fy.planned.role }
				: { fiscalYear: year, role: fy.best.role };
			const res = resolveTopicParts(topic, snap.taskIndex, col);
			if (res.parts.length > 0 && resolvedTopicTotal(res) === null) {
				return fill(tp.missingYearUnreported, { year, planYear: sourcePlanYear });
			}
		}
		return fill(tp.missingYearNotInPlan, { year, planYear: sourcePlanYear });
	};

	const rows: TopicYearRow[] = [];
	const slots: OverviewChartSlotInput[] = [];
	const coreSlots: OverviewChartSlotInput[] = [];
	const altPoints: string[] = [];
	const coreAltPoints: string[] = [];
	const missingYearNotes: { year: number; reason: string }[] = [];

	const fmtSubsidyOrNetExact = (val: number | null): string | null => {
		if (val === null) return null;
		if (isInterest) return formatSignedChangeExact(val, locale);
		if (val < 0) return `${formatEuroExact(val, locale)} (${tp.subsidyWordSurplus})`;
		return formatEuroExact(val, locale);
	};
	let hasNegativeSubsidy = false;

	if (presentData.length > 0) {
		const allRelevantYears = [...presentData.map((d) => d.year), ...partialDroppedYears.keys()];
		const minY = Math.min(...allRelevantYears);
		const maxY = Math.max(...allRelevantYears);
		for (let y = minY; y <= maxY; y++) {
			const entry = dataByYear.get(y);
			if (!entry) {
				const reason = diagnoseMissingYear(y);
				missingYearNotes.push({ year: y, reason });
				rows.push({
					year: y,
					isPlanning: false,
					isMissing: true,
					missingReason: reason,
					actualAmount: null,
					actualShort: null,
					actualExact: null,
					plannedAmount: null,
					plannedShort: null,
					plannedExact: null,
					planningAmount: null,
					planningShort: null,
					planningExact: null,
					actualIncome: null,
					actualSubsidy: null,
					plannedIncome: null,
					plannedSubsidy: null,
					planningIncome: null,
					planningSubsidy: null,
					bestIncomeExact: null,
					bestSubsidyExact: null,
					bestBasis: null,
					bestBasisLabel: null,
					partCount: 0,
					partLabels: [],
					compositionChanged: false,
					addedParts: [],
					removedParts: [],
					compositionDiffText: null,
					coreActualAmount: null,
					corePlannedAmount: null,
					corePlanningAmount: null,
					coreBestExact: null,
				});
				const missingSlot: OverviewChartSlotInput = {
					year: y,
					present: false,
					actualExpenses: null,
					actualShort: null,
					plannedExpenses: null,
					plannedShort: null,
					hasHeldBack: false,
					heldBackText: null,
					missingNote: reason,
					markAlt: `${y}: ${reason}`,
				};
				slots.push(missingSlot);
				coreSlots.push(missingSlot);
				altPoints.push(`${y}: ${reason}`);
				coreAltPoints.push(`${y}: ${reason}`);
				continue;
			}

			const comp = compositionByYear.get(y) ?? { changed: false, added: [], removed: [], diffText: null };
			const coreActualAmount = sumCore(entry.actualPartAmounts);
			const corePlannedAmount = sumCore(entry.plannedPartAmounts);
			const corePlanningAmount = sumCore(entry.planningPartAmounts);
			const coreBest = coreActualAmount ?? corePlannedAmount ?? corePlanningAmount;

			const bestIncome =
				entry.actualAmount !== null
					? entry.actualIncome
					: entry.plannedAmount !== null
						? entry.plannedIncome
						: entry.planningIncome;
			const bestSubsidy =
				entry.actualAmount !== null
					? entry.actualSubsidy
					: entry.plannedAmount !== null
						? entry.plannedSubsidy
						: entry.planningSubsidy;
			if (showOwnIncomeAndSubsidy && bestSubsidy !== null && bestSubsidy < 0) {
				hasNegativeSubsidy = true;
			}

			const bestBasis: ItemCourseBasis | null =
				entry.actualAmount !== null
					? "actual"
					: entry.plannedAmount !== null
						? "plan"
						: entry.planningAmount !== null
							? "planning"
							: null;
			const bestBasisLabel =
				bestBasis === "actual"
					? tp.itemsBasisActual
					: bestBasis === "plan"
						? tp.itemsBasisPlan
						: bestBasis === "planning"
							? tp.itemsBasisPlanning
							: null;

			const row: TopicYearRow = {
				year: y,
				isPlanning: entry.isPlanning,
				isMissing: false,
				sourceNote: entry.sourceNote,
				href: entry.href,
				actualAmount: entry.actualAmount,
				actualShort: entry.actualAmount !== null ? formatEuroShort(entry.actualAmount, locale) : null,
				actualExact: entry.actualAmount !== null ? formatEuroExact(entry.actualAmount, locale) : null,
				plannedAmount: entry.plannedAmount,
				plannedShort: entry.plannedAmount !== null ? formatEuroShort(entry.plannedAmount, locale) : null,
				plannedExact: entry.plannedAmount !== null ? formatEuroExact(entry.plannedAmount, locale) : null,
				planningAmount: entry.planningAmount,
				planningShort: entry.planningAmount !== null ? formatEuroShort(entry.planningAmount, locale) : null,
				planningExact: entry.planningAmount !== null ? formatEuroExact(entry.planningAmount, locale) : null,
				actualIncome: entry.actualIncome,
				actualSubsidy: entry.actualSubsidy,
				plannedIncome: entry.plannedIncome,
				plannedSubsidy: entry.plannedSubsidy,
				planningIncome: entry.planningIncome,
				planningSubsidy: entry.planningSubsidy,
				bestIncomeExact: bestIncome !== null ? formatEuroExact(bestIncome, locale) : null,
				bestSubsidyExact: fmtSubsidyOrNetExact(bestSubsidy),
				bestBasis,
				bestBasisLabel,
				partCount: entry.partCount,
				partLabels: [...entry.partMap.values()].sort((a, b) => a.localeCompare(b, "de-DE")),
				compositionChanged: comp.changed,
				addedParts: comp.added,
				removedParts: comp.removed,
				compositionDiffText: comp.diffText,
				coreActualAmount,
				corePlannedAmount,
				corePlanningAmount,
				coreBestExact: coreBest !== null ? formatEuroExact(coreBest, locale) : null,
			};
			rows.push(row);

			const partsText: string[] = [];
			if (row.actualShort) partsText.push(fill(ov.chartPointActual, { amount: row.actualShort }));
			if (row.plannedShort) partsText.push(fill(ov.chartPointPlanned, { amount: row.plannedShort }));
			if (row.planningShort) partsText.push(fill(ov.chartPointPlanning, { amount: row.planningShort }));
			const compositionText = comp.changed && comp.diffText ? `${tp.compositionChangedTag} (${comp.diffText})` : null;
			if (compositionText) partsText.push(compositionText);
			const markAlt = `${y}: ${partsText.join(", ")}`;
			altPoints.push(markAlt);

			slots.push({
				year: y,
				present: true,
				href: row.href,
				actualExpenses: row.actualAmount,
				actualShort: row.actualShort,
				plannedExpenses: row.plannedAmount,
				plannedShort: row.plannedShort,
				planningExpenses: row.planningAmount,
				planningShort: row.planningShort,
				hasHeldBack: false,
				heldBackText: null,
				compositionChanged: comp.changed,
				compositionText,
				markAlt,
			});

			if (coreKeys.size > 0) {
				const coreActualShort = coreActualAmount !== null ? formatEuroShort(coreActualAmount, locale) : null;
				const corePlannedShort = corePlannedAmount !== null ? formatEuroShort(corePlannedAmount, locale) : null;
				const corePlanningShort = corePlanningAmount !== null ? formatEuroShort(corePlanningAmount, locale) : null;
				const corePartsText: string[] = [];
				if (coreActualShort) corePartsText.push(fill(ov.chartPointActual, { amount: coreActualShort }));
				if (corePlannedShort) corePartsText.push(fill(ov.chartPointPlanned, { amount: corePlannedShort }));
				if (corePlanningShort) corePartsText.push(fill(ov.chartPointPlanning, { amount: corePlanningShort }));
				const coreAlt = `${y}: ${corePartsText.join(", ")}`;
				coreAltPoints.push(coreAlt);
				coreSlots.push({
					year: y,
					present: coreBest !== null,
					href: row.href,
					actualExpenses: coreActualAmount,
					actualShort: coreActualShort,
					plannedExpenses: corePlannedAmount,
					plannedShort: corePlannedShort,
					planningExpenses: corePlanningAmount,
					planningShort: corePlanningShort,
					hasHeldBack: false,
					heldBackText: null,
					markAlt: coreAlt,
				});
			}
		}
	}

	const yTicks = buildEuroBarYTicks(slots, locale);
	const coreSeries: TopicCoreSeries | null =
		hasCompositionChange && coreKeys.size > 0
			? {
					partLabels: corePartLabels,
					partCount: coreKeys.size,
					slots: coreSlots,
					yTicks: buildEuroBarYTicks(coreSlots, locale),
					chartAltSentence: `${fill(tp.coreChartAltPrefix, { topicName, parts: corePartLabels.join(", ") })} ${coreAltPoints.join("; ")}.`,
				}
			: null;
	const coreUnavailableNote = hasCompositionChange && coreKeys.size === 0 ? tp.coreUnavailableNote : null;

	const csvHeader = [
		ov.csvColYear,
		isInterest ? tp.yearsCsvColInterestPaidActual : isIncome ? tp.yearsCsvColIncomeActual : ov.csvColActual,
		...(showOwnIncomeAndSubsidy ? [tp.yearsCsvColOwnIncomeActual, tp.yearsCsvColSubsidyActual] : []),
		...(showInterestBreakdown ? [tp.yearsCsvColInterestIncomeActual, tp.yearsCsvColInterestNetActual] : []),
		isInterest ? tp.yearsCsvColInterestPaidPlanned : isIncome ? tp.yearsCsvColIncomePlanned : ov.csvColPlanned,
		...(showOwnIncomeAndSubsidy ? [tp.yearsCsvColOwnIncomePlanned, tp.yearsCsvColSubsidyPlanned] : []),
		...(showInterestBreakdown ? [tp.yearsCsvColInterestIncomePlanned, tp.yearsCsvColInterestNetPlanned] : []),
		...(hasAnyPlanning
			? [
					isInterest
						? tp.yearsCsvColInterestPaidPlanning
						: isIncome
							? tp.yearsCsvColIncomePlanning
							: t.trend.csvColPlanning,
					...(showOwnIncomeAndSubsidy ? [tp.yearsCsvColOwnIncomePlanning, tp.yearsCsvColSubsidyPlanning] : []),
					...(showInterestBreakdown ? [tp.yearsCsvColInterestIncomePlanning, tp.yearsCsvColInterestNetPlanning] : []),
				]
			: []),
		...(coreSeries
			? [tp.yearsCsvColCoreActual, tp.yearsCsvColCorePlanned, ...(hasAnyPlanning ? [tp.yearsCsvColCorePlanning] : [])]
			: []),
		...(!isInterest ? [tp.yearsCsvColParts] : []),
		...(hasCompositionChange || missingYearNotes.length > 0 ? [tp.yearsCsvColComposition] : []),
	];
	const csvLines = [
		csvHeader.map(csvCell).join(","),
		...rows.map((row) =>
			[
				row.year,
				row.actualAmount,
				...(showOwnIncomeAndSubsidy || showInterestBreakdown ? [row.actualIncome, row.actualSubsidy] : []),
				row.plannedAmount,
				...(showOwnIncomeAndSubsidy || showInterestBreakdown ? [row.plannedIncome, row.plannedSubsidy] : []),
				...(hasAnyPlanning
					? [
							row.planningAmount,
							...(showOwnIncomeAndSubsidy || showInterestBreakdown ? [row.planningIncome, row.planningSubsidy] : []),
						]
					: []),
				...(coreSeries
					? [row.coreActualAmount, row.corePlannedAmount, ...(hasAnyPlanning ? [row.corePlanningAmount] : [])]
					: []),
				...(!isInterest ? [row.isMissing ? "" : row.partCount] : []),
				...(hasCompositionChange || missingYearNotes.length > 0
					? [row.isMissing ? (row.missingReason ?? "") : (row.compositionDiffText ?? row.sourceNote ?? "")]
					: []),
			]
				.map(csvCell)
				.join(","),
		),
	];
	const csv = `\uFEFF${csvLines.join("\r\n")}\r\n`;

	const altPrefix = isInterest
		? tp.yearsChartAltPrefixInterest
		: isIncome
			? tp.yearsChartAltPrefixIncome
			: tp.yearsChartAltPrefix;

	return {
		show,
		measure,
		showOwnIncomeAndSubsidy,
		hasNegativeSubsidy,
		showInterestBreakdown,
		colorSlot,
		slots,
		yTicks,
		rows,
		hasAnyPlanning,
		hasPartCountVariation,
		hasCompositionChange,
		compositionChanges,
		missingYearNotes,
		coreSeries,
		coreUnavailableNote,
		chartAltSentence: `${fill(altPrefix, { topicName })} ${altPoints.join("; ")}.`,
		csvHref: tableCsvDataHref(csv),
		csvFileName: topicYearsCsvFileName(locale, topic.id),
	};
}
