// Pure view-model builder for the per-year alphabetical A–Z directory
// (/{year}/verzeichnis/ and /en/{year}/index/): collects every node and unit
// of a fiscal year across both lenses (deduplicating units by slug), assigns
// each row its area colour swatch strictly through `nodeColour`, disambiguates
// equal-name entries visibly (area / "Gebäude" via `UnitRef.building_for`),
// marks 0 € forwarding units (`UnitRef.moved_to`) as "umgezogen" linking to
// the new unit, gathers any curated topics for the year (listed first in search), attaches normalized
// search text (name, code, key, synonyms), sorts alphabetically in German
// locale order, and groups under A–Z jump marks.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import {
	incomeKindRoute,
	incomeRoute,
	investmentsRoute,
	lensRoute,
	supplementRoute,
	topicRoute,
	trendRoute,
	unitRoute,
	yearRoute,
} from "../i18n/routes.ts";
import type { FiscalYear, Income, Investments, Node, Plan, PlanSummary, Topic } from "./api/index.ts";
import {
	type ColumnRef,
	canonicalIncomeKindView,
	canonicalInvestmentsView,
	canonicalYearView,
	getColumnExpensesOrNull,
	getSingleUnassignedChild,
	getTrail,
	hasChildren,
	isPreliminaryFigureKind,
	type LensIndex,
	PICTURE_ANCHOR,
	resolveDepartmentUnitRedirectSlug,
} from "./budget.ts";
import { type ChartSlot, nodeColour } from "./colours.ts";
import { formatEuroExact, formatEuroShort } from "./format.ts";
import { findIncomeKindBySlug, hasReportedIncomeKinds, selectIncomeView } from "./income.ts";
import {
	type AreaEnglishNames,
	codeMatchesPattern,
	type LevelPlainNames,
	type SearchHintConfig,
	type UnitSynonymConfig,
} from "./instance-config.ts";
import { selectInvestmentsView } from "./investments.ts";
import type { DirectoryQuestionShortcut } from "./questions.ts";
import { KIND_SLUG_TAXES } from "./row-blocks.ts";
import { buildSearchHaystack } from "./search.ts";
import { normalizePrintedLabel } from "./text.ts";
import {
	buildTopicSearchText,
	findTopicYear,
	topicDisplayDescription,
	topicDisplayName,
	topicYearColorSlot,
} from "./topics.ts";
import { displayNodeLabel } from "./view-helpers.ts";

export function isMovedZeroUnit(node: Node, expenses: number | null): boolean {
	return node.kind === "unit" && Boolean(node.unit?.moved_to) && (expenses === null || expenses === 0);
}

function buildDeptTrailBySlug(deptIndex: LensIndex | null | undefined): Map<string, string[]> {
	const map = new Map<string, string[]>();
	if (!deptIndex) return map;
	for (const node of deptIndex.byId.values()) {
		if (node.kind !== "unit" || !node.unit?.slug) continue;
		const trail = getTrail(deptIndex, node.id);
		const labels = trail
			.filter((step) => step.kind !== "root" && step.id !== node.id)
			.map((step) => normalizePrintedLabel(step.label));
		if (labels.length > 0 && !map.has(node.unit.slug)) {
			map.set(node.unit.slug, labels);
		}
	}
	return map;
}

export const ALPHABET = [
	"A",
	"B",
	"C",
	"D",
	"E",
	"F",
	"G",
	"H",
	"I",
	"J",
	"K",
	"L",
	"M",
	"N",
	"O",
	"P",
	"Q",
	"R",
	"S",
	"T",
	"U",
	"V",
	"W",
	"X",
	"Y",
	"Z",
] as const;

export interface DirectoryDisambiguator {
	/** Localized qualifier such as "Gebäude" / "Building" when a central-property twin collides with an operating unit. */
	badge?: string;
	/** Distinguishing area, group, department or key label. */
	context?: string;
	contextLang?: string;
	/** Plain text rendering used for aria-label and search indexing. */
	text: string;
}

export interface DirectoryMovedInfo {
	badge: string;
	targetKey: string;
	targetLabel?: string;
	targetLabelLang?: string;
	/** Plain text summary (e.g. "umgezogen → Strandbad am Dieksee (440104)"). */
	text: string;
	/** True when the new unit exists in this year's plan and `entry.href` points directly to it. */
	linksToTarget: boolean;
}

export interface DirectoryEntry {
	id: string;
	label: string;
	labelLang?: string;
	/** Optional parenthetical note in the page language (e.g. "im Plan ohne Zuordnung") or printed German area name on English pages. */
	note?: string;
	noteLang?: string;
	/** Visible disambiguation when two entries share the exact same label (area, "Gebäude", etc.). */
	disambiguator?: DirectoryDisambiguator;
	/** Present when a 0 € unit carries `UnitRef.moved_to` pointing to its new key. */
	moved?: DirectoryMovedInfo;
	/** Disambiguated accessible name when another entry shares the exact same label or moved. */
	ariaLabel?: string;
	kind: string;
	kindLang?: string;
	code?: string;
	unitKey?: string;
	amount: number | null;
	amountShort: string | null;
	amountExact: string | null;
	notReportedLabel: string;
	href: string;
	colorSlot: ChartSlot;
	letter: string;
	/** Normalized searchable string (name, code, unit key, disambiguator, moved target, topic synonyms). */
	searchText: string;
}

export interface DirectoryTopicEntry {
	id: string;
	name: string;
	description?: string;
	partCount: number;
	partsLabel: string;
	amount: number | null;
	amountShort: string | null;
	amountExact: string | null;
	notReportedLabel: string;
	href: string;
	colorSlot: ChartSlot;
	searchText: string;
}

export interface DirectoryLetterGroup {
	letter: string;
	anchorId: string;
	entries: DirectoryEntry[];
}

export interface DirectoryAlphaLink {
	letter: string;
	anchorId: string;
	hasEntries: boolean;
}

export interface DirectoryAreaLegendItem {
	id: string;
	label: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	colorSlot: ChartSlot;
}

export interface DirectorySearchHint {
	id: string;
	title: string;
	description: string;
	kindLabel: string;
	href?: string;
	searchText: string;
	isPlainNote: boolean;
}

export interface PreparedDirectory {
	totalCount: number;
	topics: DirectoryTopicEntry[];
	questions: DirectoryQuestionShortcut[];
	hints: DirectorySearchHint[];
	alphaLinks: DirectoryAlphaLink[];
	groups: DirectoryLetterGroup[];
	areaLegend: DirectoryAreaLegendItem[];
}

/**
 * Validate every `[[search_hints]]` entry with a `target_code` in `instance.toml`
 * against the released plan lens trees so no configured pointer silently targets
 * a missing framework code.
 */
export function validateSearchHintsAgainstTrees(
	searchHints: readonly SearchHintConfig[],
	treesByYear: ReadonlyMap<number, LensIndex>,
): void {
	if (searchHints.length === 0 || treesByYear.size === 0) return;
	const allNodes: Node[] = [];
	for (const index of treesByYear.values()) {
		for (const node of index.byId.values()) {
			if (node.kind !== "root") allNodes.push(node);
		}
	}
	for (let idx = 0; idx < searchHints.length; idx++) {
		const hint = searchHints[idx];
		const targetCode = hint.targetCode;
		if (!targetCode) continue;
		const hit = allNodes.some((n) => codeMatchesPattern(n.code ?? n.unit?.code, targetCode));
		if (!hit) {
			throw new Error(
				`search_hints[${idx}] ("${hint.id}") in instance.toml references target_code "${targetCode}" which matched no node in any released plan.`,
			);
		}
	}
}

/**
 * Validate every `[[unit_synonyms]]` selector in `instance.toml` against the
 * released plan lens trees so no synonym silently points at a missing code or
 * unit name. Throws naming the unmatched selector on failure.
 */
export function validateUnitSynonymsAgainstTrees(
	unitSynonyms: readonly UnitSynonymConfig[],
	treesByYear: ReadonlyMap<number, LensIndex>,
): void {
	if (unitSynonyms.length === 0 || treesByYear.size === 0) return;
	const allNodes: Node[] = [];
	for (const index of treesByYear.values()) {
		for (const node of index.byId.values()) {
			if (node.kind !== "root") allNodes.push(node);
		}
	}
	for (let idx = 0; idx < unitSynonyms.length; idx++) {
		const entry = unitSynonyms[idx];
		for (const code of entry.codes) {
			const hit = allNodes.some((n) => codeMatchesPattern(n.code ?? n.unit?.code, code));
			if (!hit) {
				throw new Error(
					`unit_synonyms[${idx}] in instance.toml references code "${code}" which matched no node in any released plan.`,
				);
			}
		}
		for (const pattern of entry.unitNames) {
			const needle = pattern.toLowerCase();
			const hit = allNodes.some((n) => n.kind === "unit" && n.label.toLowerCase().includes(needle));
			if (!hit) {
				throw new Error(
					`unit_synonyms[${idx}] in instance.toml references unit_name "${pattern}" which matched no unit in any released plan.`,
				);
			}
		}
	}
}

function collectUnitSynonymTerms(
	entry: { nodeKind: Node["kind"]; code?: string; label: string },
	unitSynonyms: readonly UnitSynonymConfig[],
): string[] {
	if (unitSynonyms.length === 0) return [];
	const terms: string[] = [];
	const lowLabel = entry.label.toLowerCase();
	for (const rule of unitSynonyms) {
		const codeHit = Boolean(entry.code) && rule.codes.some((pattern) => codeMatchesPattern(entry.code, pattern));
		const nameHit =
			entry.nodeKind === "unit" && rule.unitNames.some((pattern) => lowLabel.includes(pattern.toLowerCase()));
		if (codeHit || nameHit) {
			terms.push(...rule.termsDe, ...rule.termsEn);
		}
	}
	return terms;
}

/** Map a display label to its A–Z index bucket (folding German umlauts Ä→A, Ö→O, Ü→U; non-letters → "0–9"). */
export function directoryLetterFor(label: string, otherBucket: string): string {
	const trimmed = label.trim();
	if (!trimmed) return otherBucket;
	const folded = trimmed
		.normalize("NFD")
		.replace(/\p{Diacritic}/gu, "")
		.toUpperCase();
	const first = folded.charAt(0);
	if (first >= "A" && first <= "Z") {
		return first;
	}
	return otherBucket;
}

/** Stable HTML anchor id for a directory letter group (never collides with page landmarks). */
export function directoryLetterAnchorId(letter: string): string {
	const safe = /^[A-Z]$/.test(letter) ? letter.toLowerCase() : "0-9";
	return `dir-${safe}`;
}

function resolveUnitPlainKind(
	level: string,
	locale: Locale,
	levelNames?: LevelPlainNames | null,
): { kind: string; kindLang?: string } {
	const mapped = levelNames?.[level];
	if (mapped) {
		return { kind: mapped, kindLang: undefined };
	}
	return { kind: level, kindLang: locale === "de" ? undefined : "de" };
}

interface RawEntry {
	id: string;
	nodeId: string;
	nodeKind: Node["kind"];
	label: string;
	labelLang?: string;
	note?: string;
	noteLang?: string;
	kind: string;
	kindLang?: string;
	code?: string;
	unitKey?: string;
	buildingFor?: string;
	areaLabel?: string;
	areaLabelLang?: string;
	groupLabel?: string;
	deptLabel?: string;
	amount: number | null;
	amountShort: string | null;
	amountExact: string | null;
	notReportedLabel: string;
	href: string;
	colorSlot: ChartSlot;
	moved?: DirectoryMovedInfo;
}

/**
 * Collect every node and unit of one fiscal year across the task and department
 * lenses, resolve any curated topics, disambiguate equal-name entries, mark
 * moved 0 € units linking to their new unit, sort alphabetically, assign area
 * colour swatches via `nodeColour`, and group into A–Z jump-mark sections.
 */
export function prepareDirectory(params: {
	taskIndex: LensIndex | null;
	deptIndex: LensIndex | null;
	col: ColumnRef;
	fiscalYear: number;
	locale: Locale;
	topics?: readonly Topic[];
	unitSynonyms?: readonly UnitSynonymConfig[];
	searchHints?: readonly SearchHintConfig[];
	questionShortcuts?: readonly DirectoryQuestionShortcut[];
	yearEntry?: FiscalYear | null;
	plan?: Plan | null;
	plans?: readonly PlanSummary[] | null;
	income?: Income | null;
	investments?: Investments | null;
	areasEn?: AreaEnglishNames | null;
	levelNames?: LevelPlainNames | null;
	hasAnyAccounts?: boolean;
	hasAnyProvisional?: boolean;
}): PreparedDirectory {
	const {
		taskIndex,
		deptIndex,
		col,
		fiscalYear,
		locale,
		topics = [],
		unitSynonyms = [],
		searchHints = [],
		questionShortcuts = [],
		yearEntry = null,
		plan = null,
		plans = null,
		income = null,
		investments = null,
		areasEn,
		levelNames,
		hasAnyAccounts,
		hasAnyProvisional,
	} = params;
	const t = copy[locale];
	const dirCopy = t.directory;
	const dataLang = locale === "de" ? undefined : "de";

	// 0. Format precomputed curated topics and map covered node ids -> topic names for directory search.
	const topicEntries: DirectoryTopicEntry[] = [];
	const synonymsByNodeId = new Map<string, Set<string>>();
	for (const topic of topics) {
		const yearData = findTopicYear(topic, fiscalYear);
		if (!yearData || !yearData.has_page || yearData.parts.length === 0) continue;
		const accountParts = yearData.accounts;
		const name = topicDisplayName(topic, locale);
		const description = topicDisplayDescription(topic, locale);
		const primaryTotal = yearData.amount_eur;
		const count = accountParts ? accountParts.entries.length : yearData.parts.length;
		const partsLabel = accountParts
			? accountParts.mode === "partial-dropped"
				? t.topics.dirPartialDropped
				: accountParts.mode === "unreported"
					? t.topics.dirUnreported
					: accountParts.mode === "rows-fallback"
						? count === 1
							? t.topics.dirRowsOne
							: fill(t.topics.dirRowsMany, { count })
						: count === 1
							? t.topics.dirItemsOne
							: fill(t.topics.dirItemsMany, { count })
			: count === 1
				? dirCopy.topicsPartsOne
				: fill(dirCopy.topicsPartsMany, { count });
		topicEntries.push({
			id: topic.id,
			name,
			description,
			partCount: count,
			partsLabel,
			amount: primaryTotal,
			amountShort: primaryTotal !== null ? formatEuroShort(primaryTotal, locale) : null,
			amountExact: primaryTotal !== null ? formatEuroExact(primaryTotal, locale) : null,
			notReportedLabel: t.lensView.notReported,
			href: topicRoute(locale, fiscalYear, topic.id),
			colorSlot: topicYearColorSlot(topic, yearData, taskIndex),
			searchText: buildTopicSearchText(topic, yearData),
		});
		// Attach only the topic's canonical names (not part-specific synonyms such as
		// "Sporthalle" or "Zinsen") to covered A–Z rows so sibling entries do not pick up
		// false synonym hits; all topic synonyms remain indexed on the curated topic row itself.
		const topicTerms = [topic.name_de, topic.name_en];
		for (const coveredId of yearData.covered_node_ids) {
			let set = synonymsByNodeId.get(coveredId);
			if (!set) {
				set = new Set<string>();
				synonymsByNodeId.set(coveredId, set);
			}
			for (const term of topicTerms) set.add(term);
		}
	}

	// Build lookup maps for moved-unit targets (by unit.key) and department ancestor labels (by unit.slug).
	const unitByKey = new Map<string, { slug: string; label: string; href: string }>();
	const deptTrailBySlug = buildDeptTrailBySlug(deptIndex);
	const deptLabelBySlug = new Map<string, string>();
	for (const [slug, labels] of deptTrailBySlug) {
		if (labels[0]) deptLabelBySlug.set(slug, labels[0]);
	}
	if (deptIndex) {
		for (const node of deptIndex.byId.values()) {
			if (node.kind === "unit" && node.unit) {
				if (node.unit.key && !unitByKey.has(node.unit.key)) {
					const redirectSlug = hasChildren(deptIndex, node.id)
						? resolveDepartmentUnitRedirectSlug(node, deptIndex, taskIndex, col)
						: null;
					unitByKey.set(node.unit.key, {
						slug: node.unit.slug,
						label: normalizePrintedLabel(node.label),
						href:
							hasChildren(deptIndex, node.id) && !redirectSlug
								? lensRoute(locale, fiscalYear, "department", node.id, "default")
								: unitRoute(locale, fiscalYear, redirectSlug ?? node.unit.slug, "default"),
					});
				}
			}
		}
	}
	if (taskIndex) {
		for (const node of taskIndex.byId.values()) {
			if (node.kind === "unit" && node.unit?.key) {
				const exp = getColumnExpensesOrNull(node, col);
				const isMoved = isMovedZeroUnit(node, exp);
				if (!isMoved || !unitByKey.has(node.unit.key)) {
					unitByKey.set(node.unit.key, {
						slug: node.unit.slug,
						label: normalizePrintedLabel(node.label),
						href: unitRoute(locale, fiscalYear, node.unit.slug, "default"),
					});
				}
			}
		}
	}

	const rawEntries: RawEntry[] = [];
	const seenUnitSlugs = new Set<string>();
	const seenIds = new Set<string>();

	let hasUnassignedEntry = false;
	let hasDepartmentOnlyEntry = false;

	const makeAmount = (node: Node) => {
		const amount = getColumnExpensesOrNull(node, col);
		return {
			amount,
			amountShort: amount !== null ? formatEuroShort(amount, locale) : null,
			amountExact: amount !== null ? formatEuroExact(amount, locale) : null,
			notReportedLabel: t.lensView.notReported,
		};
	};

	const buildMovedInfo = (
		node: Node,
		amount: number | null,
		ownHref: string,
	): { href: string; moved?: DirectoryMovedInfo } => {
		if (!isMovedZeroUnit(node, amount)) {
			return { href: ownHref };
		}
		const ref = node.unit?.moved_to;
		if (!ref) return { href: ownHref };
		const target = unitByKey.get(ref.key);
		if (target && target.href !== ownHref) {
			return {
				href: target.href,
				moved: {
					badge: dirCopy.movedBadge,
					targetKey: ref.key,
					targetLabel: target.label,
					targetLabelLang: dataLang,
					text: fill(dirCopy.movedToNamed, { target: target.label, key: ref.key }),
					linksToTarget: true,
				},
			};
		}
		return {
			href: ownHref,
			moved: {
				badge: dirCopy.movedBadge,
				targetKey: ref.key,
				text: fill(dirCopy.movedToKey, { key: ref.key }),
				linksToTarget: false,
			},
		};
	};

	// 1. Walk the task lens first so every area, group and leaf unit keeps its task-area colour.
	if (taskIndex) {
		const unassignedNode = taskIndex.byId.get("unassigned");
		const singleUnassignedNode = unassignedNode ? getSingleUnassignedChild(taskIndex, unassignedNode) : null;

		for (const node of taskIndex.byId.values()) {
			if (node.kind === "root") continue;
			// When "unassigned" has strictly one child, its sole child unit is listed directly below
			// with "(im Plan ohne Zuordnung)" instead of duplicating a synthetic bucket row.
			if (node.kind === "unassigned" && singleUnassignedNode !== null) continue;

			const colorSlot = nodeColour(taskIndex, node.id).slot;
			if (colorSlot === "unassigned") hasUnassignedEntry = true;

			const trail = getTrail(taskIndex, node.id);
			const areaNode = trail.find((step) => step.kind === "area");
			const groupNode = trail.find((step) => step.kind === "group");
			const code = node.code ?? node.unit?.code ?? undefined;

			const areaDisp = areaNode ? displayNodeLabel(areaNode, locale, taskIndex, areasEn) : null;

			if (node.kind === "unit" && node.unit) {
				if (seenUnitSlugs.has(node.unit.slug)) continue;
				seenUnitSlugs.add(node.unit.slug);
				const kindInfo = resolveUnitPlainKind(node.unit.level, locale, levelNames);
				const isSingleUnassignedChild = singleUnassignedNode?.id === node.id;
				const amt = makeAmount(node);
				const ownHref = unitRoute(locale, fiscalYear, node.unit.slug, "default");
				const { href, moved } = buildMovedInfo(node, amt.amount, ownHref);
				rawEntries.push({
					id: `unit-${node.unit.slug}`,
					nodeId: node.id,
					nodeKind: node.kind,
					label: normalizePrintedLabel(node.label),
					labelLang: dataLang,
					note: isSingleUnassignedChild ? t.lensView.unassignedSingleNote : undefined,
					kind: kindInfo.kind,
					kindLang: kindInfo.kindLang,
					code,
					unitKey: node.unit.key ?? undefined,
					buildingFor: node.unit.building_for ?? undefined,
					areaLabel: areaDisp?.label,
					areaLabelLang: areaDisp?.labelLang,
					groupLabel: groupNode ? normalizePrintedLabel(groupNode.label) : undefined,
					deptLabel: deptLabelBySlug.get(node.unit.slug)
						? normalizePrintedLabel(deptLabelBySlug.get(node.unit.slug) ?? "")
						: undefined,
					...amt,
					href,
					colorSlot,
					moved,
				});
				continue;
			}

			if (!hasChildren(taskIndex, node.id)) continue;
			if (seenIds.has(`task-${node.id}`)) continue;
			seenIds.add(`task-${node.id}`);
			const disp = displayNodeLabel(node, locale, taskIndex, areasEn);
			rawEntries.push({
				id: `task-${node.id}`,
				nodeId: node.id,
				nodeKind: node.kind,
				label: disp.baseLabel ?? disp.label,
				labelLang: disp.baseLabel ? disp.baseLabelLang : disp.labelLang,
				note: disp.note,
				noteLang: disp.noteLang,
				kind: t.nodeKinds[node.kind],
				kindLang: undefined,
				code,
				areaLabel: areaNode && areaNode.id !== node.id ? areaDisp?.label : undefined,
				areaLabelLang: areaNode && areaNode.id !== node.id ? areaDisp?.labelLang : undefined,
				groupLabel: groupNode && groupNode.id !== node.id ? normalizePrintedLabel(groupNode.label) : undefined,
				...makeAmount(node),
				href: lensRoute(locale, fiscalYear, "task", node.id, "default"),
				colorSlot,
			});
		}
	}

	// 2. Walk the department lens to include department/budget-group nodes not present in the task lens.
	if (deptIndex) {
		for (const node of deptIndex.byId.values()) {
			if (node.kind === "root") continue;

			if (node.kind === "unit" && node.unit) {
				if (seenUnitSlugs.has(node.unit.slug)) continue;
				seenUnitSlugs.add(node.unit.slug);
				const colorSlot = nodeColour(deptIndex, node.id).slot;
				hasDepartmentOnlyEntry = true;
				const kindInfo = resolveUnitPlainKind(node.unit.level, locale, levelNames);
				const redirectSlug = hasChildren(deptIndex, node.id)
					? resolveDepartmentUnitRedirectSlug(node, deptIndex, taskIndex, col)
					: null;
				const ownHref =
					hasChildren(deptIndex, node.id) && !redirectSlug
						? lensRoute(locale, fiscalYear, "department", node.id, "default")
						: unitRoute(locale, fiscalYear, redirectSlug ?? node.unit.slug, "default");
				const amt = makeAmount(node);
				const { href, moved } = buildMovedInfo(node, amt.amount, ownHref);
				rawEntries.push({
					id: `dept-unit-${node.unit.slug}`,
					nodeId: node.id,
					nodeKind: node.kind,
					label: normalizePrintedLabel(node.label),
					labelLang: dataLang,
					kind: kindInfo.kind,
					kindLang: kindInfo.kindLang,
					code: node.code ?? node.unit.code ?? undefined,
					unitKey: node.unit.key ?? undefined,
					buildingFor: node.unit.building_for ?? undefined,
					deptLabel: deptLabelBySlug.get(node.unit.slug)
						? normalizePrintedLabel(deptLabelBySlug.get(node.unit.slug) ?? "")
						: undefined,
					...amt,
					href,
					colorSlot,
					moved,
				});
				continue;
			}

			if (!hasChildren(deptIndex, node.id)) continue;
			if (seenIds.has(`dept-${node.id}`)) continue;
			seenIds.add(`dept-${node.id}`);
			const colorSlot = nodeColour(deptIndex, node.id).slot;
			hasDepartmentOnlyEntry = true;
			const disp = displayNodeLabel(node, locale, deptIndex);
			rawEntries.push({
				id: `dept-${node.id}`,
				nodeId: node.id,
				nodeKind: node.kind,
				label: disp.baseLabel ?? disp.label,
				labelLang: disp.baseLabel ? disp.baseLabelLang : disp.labelLang,
				note: disp.note,
				kind: t.nodeKinds[node.kind],
				kindLang: undefined,
				code: node.code ?? undefined,
				...makeAmount(node),
				href: lensRoute(locale, fiscalYear, "department", node.id, "default"),
				colorSlot,
			});
		}
	}

	// 3. Disambiguate equal-name entries visibly (area, "Gebäude", group/department/key)
	//    and guarantee unique accessible link names whenever distinct hrefs collide.
	const byLabel = new Map<string, RawEntry[]>();
	for (const entry of rawEntries) {
		const list = byLabel.get(entry.label) ?? [];
		list.push(entry);
		byLabel.set(entry.label, list);
	}

	const disambiguatorById = new Map<string, DirectoryDisambiguator>();
	for (const group of byLabel.values()) {
		const distinctHrefs = new Set(group.map((e) => e.href));
		if (distinctHrefs.size <= 1) continue;

		const distinctAreas = new Set(group.map((e) => e.areaLabel).filter(Boolean));
		const distinctGroups = new Set(group.map((e) => e.groupLabel).filter(Boolean));
		const distinctDepts = new Set(group.map((e) => e.deptLabel).filter(Boolean));

		for (const entry of group) {
			const isBuildingTwin = entry.nodeKind === "unit" && Boolean(entry.buildingFor);

			let badge: string | undefined;
			let context: string | undefined;
			let contextLang: string | undefined;

			if (isBuildingTwin) {
				badge = dirCopy.buildingTag;
				if (entry.areaLabel) {
					context = entry.areaLabel;
					contextLang = entry.areaLabelLang;
				}
			} else if (distinctAreas.size > 1 && entry.areaLabel) {
				context = entry.areaLabel;
				contextLang = entry.areaLabelLang;
			} else if (distinctGroups.size > 1 && entry.groupLabel) {
				context = entry.groupLabel;
				contextLang = dataLang;
			} else if (distinctDepts.size > 1 && entry.deptLabel) {
				context = entry.deptLabel;
				contextLang = dataLang;
			} else if (entry.areaLabel && entry.nodeKind === "unit") {
				context = entry.areaLabel;
				contextLang = entry.areaLabelLang;
			} else if (entry.unitKey) {
				context = entry.unitKey;
			} else if (entry.code) {
				context = entry.code;
			}

			const parts = [badge, context].filter((p): p is string => Boolean(p));
			if (parts.length > 0) {
				disambiguatorById.set(entry.id, {
					badge,
					context,
					contextLang,
					text: parts.join(" · "),
				});
			}
		}
	}

	const candidateAriaCounts = new Map<string, number>();
	const buildCandidateAria = (entry: RawEntry, disamb?: DirectoryDisambiguator): string | undefined => {
		if (entry.moved) {
			return `${entry.label} (${entry.moved.text})`;
		}
		const sameLabel = byLabel.get(entry.label) ?? [];
		const distinctHrefs = new Set(sameLabel.map((e) => e.href));
		if (distinctHrefs.size <= 1) return undefined;
		if (disamb) {
			return `${entry.label} (${disamb.text}, ${entry.kind})`;
		}
		return `${entry.label} (${entry.kind})`;
	};

	for (const entry of rawEntries) {
		const cand = buildCandidateAria(entry, disambiguatorById.get(entry.id));
		if (cand) {
			candidateAriaCounts.set(cand, (candidateAriaCounts.get(cand) ?? 0) + 1);
		}
	}

	const entries: DirectoryEntry[] = rawEntries
		.map((entry) => {
			const disambiguator = disambiguatorById.get(entry.id);
			let ariaLabel = buildCandidateAria(entry, disambiguator);
			if (ariaLabel && (candidateAriaCounts.get(ariaLabel) ?? 0) > 1) {
				ariaLabel = `${entry.label} (${disambiguator ? `${disambiguator.text}, ` : ""}${entry.kind}, ${entry.unitKey ?? entry.id})`;
			}
			const letter = directoryLetterFor(entry.label, dirCopy.alphaGroupOther);
			const topicSynonyms = [...(synonymsByNodeId.get(entry.nodeId) ?? [])];
			const instanceSynonyms = collectUnitSynonymTerms(entry, unitSynonyms);
			const searchText = buildSearchHaystack([
				entry.label,
				entry.note,
				entry.code,
				entry.code?.replaceAll(".", ""),
				entry.unitKey,
				entry.areaLabel,
				entry.groupLabel,
				entry.deptLabel,
				disambiguator?.text,
				entry.moved?.badge,
				entry.moved?.targetKey,
				entry.moved?.targetLabel,
				...topicSynonyms,
				...instanceSynonyms,
			]);
			return {
				id: entry.id,
				label: entry.label,
				labelLang: entry.labelLang,
				note: entry.note,
				noteLang: entry.noteLang,
				disambiguator,
				moved: entry.moved,
				ariaLabel,
				kind: entry.kind,
				kindLang: entry.kindLang,
				code: entry.code,
				unitKey: entry.unitKey,
				amount: entry.amount,
				amountShort: entry.amountShort,
				amountExact: entry.amountExact,
				notReportedLabel: entry.notReportedLabel,
				href: entry.href,
				colorSlot: entry.colorSlot,
				letter,
				searchText,
			};
		})
		.sort((a, b) => {
			const cmp = a.label.localeCompare(b.label, "de-DE", { sensitivity: "base" });
			if (cmp !== 0) return cmp;
			const kindCmp = a.kind.localeCompare(b.kind, locale === "de" ? "de-DE" : "en-GB");
			if (kindCmp !== 0) return kindCmp;
			const disambCmp = (a.disambiguator?.text ?? "").localeCompare(b.disambiguator?.text ?? "", "de-DE");
			if (disambCmp !== 0) return disambCmp;
			return a.id.localeCompare(b.id);
		});

	// 4. Bucket entries by letter, keeping non-letter bucket (if non-empty) before A..Z.
	const byLetter = new Map<string, DirectoryEntry[]>();
	for (const entry of entries) {
		const list = byLetter.get(entry.letter) ?? [];
		list.push(entry);
		byLetter.set(entry.letter, list);
	}

	const orderedLetters: string[] = [];
	if (byLetter.has(dirCopy.alphaGroupOther)) {
		orderedLetters.push(dirCopy.alphaGroupOther);
	}
	for (const letter of ALPHABET) {
		orderedLetters.push(letter);
	}

	const alphaLinks: DirectoryAlphaLink[] = orderedLetters.map((letter) => ({
		letter,
		anchorId: directoryLetterAnchorId(letter),
		hasEntries: (byLetter.get(letter)?.length ?? 0) > 0,
	}));

	const groups: DirectoryLetterGroup[] = orderedLetters
		.filter((letter) => (byLetter.get(letter)?.length ?? 0) > 0)
		.map((letter) => ({
			letter,
			anchorId: directoryLetterAnchorId(letter),
			entries: byLetter.get(letter) ?? [],
		}));

	// 5. Build a compact area colour legend from top-level task areas (sorted by framework code).
	const areaLegend: DirectoryAreaLegendItem[] = [];
	if (taskIndex) {
		const areas = (taskIndex.childrenByParent.get(taskIndex.root.id) ?? [])
			.filter((n) => n.kind === "area")
			.sort((a, b) => (a.code ?? "").localeCompare(b.code ?? "", "de-DE", { numeric: true }));
		for (const area of areas) {
			const areaDisp = displayNodeLabel(area, locale, taskIndex, areasEn);
			areaLegend.push({
				id: area.id,
				label: areaDisp.baseLabel ?? areaDisp.label,
				labelLang: areaDisp.baseLabel ? areaDisp.baseLabelLang : areaDisp.labelLang,
				printedLabel: areaDisp.note,
				printedLabelLang: areaDisp.noteLang,
				colorSlot: nodeColour(taskIndex, area.id).slot,
			});
		}
	}
	if (hasUnassignedEntry) {
		areaLegend.push({
			id: "unassigned",
			label: dirCopy.areaLegendUnassigned,
			labelLang: undefined,
			colorSlot: "unassigned",
		});
	}
	if (hasDepartmentOnlyEntry) {
		areaLegend.push({
			id: "department",
			label: dirCopy.areaLegendDepartment,
			labelLang: undefined,
			colorSlot: "neutral",
		});
	}

	// 6. Build generic budget shortcuts and municipality-configured search hints
	//    (honest answers for words like taxes, investments, supplement, surplus,
	//    plan-vs-actual deviation, and instance-specific non-itemised topics).
	//    Shortcuts link to the answering page with explicit basis (planned/actual)
	//    and never print bare unremarked euro amounts out of context.
	const hints: DirectorySearchHint[] = [];
	const shortcuts = dirCopy.shortcuts;
	const basisWord = (isActual: boolean, isProvisional = false) =>
		!isActual
			? t.explorer.answer.basisPlanned
			: isProvisional
				? t.explorer.answer.basisProvisional
				: t.explorer.answer.basisActual;
	const rootView = yearEntry ? canonicalYearView(yearEntry, "default", "root") : "default";

	if (income) {
		const activeIncomeView = selectIncomeView(income, rootView);
		if (hasReportedIncomeKinds(activeIncomeView)) {
			const taxView = yearEntry ? canonicalIncomeKindView(yearEntry, "default") : "default";
			const taxIncomeView = selectIncomeView(income, taxView);
			const taxesKind = findIncomeKindBySlug(taxIncomeView, KIND_SLUG_TAXES);
			const taxesHref = taxesKind?.has_drilldown
				? incomeKindRoute(locale, fiscalYear, taxesKind, taxView)
				: incomeRoute(locale, fiscalYear, rootView);
			const taxesIsActual = taxIncomeView.source_basis === "accounts" || taxIncomeView.column_role === "actual";
			const taxesIsProvisional =
				taxesIsActual &&
				(taxIncomeView.figure_kind !== undefined
					? isPreliminaryFigureKind(taxIncomeView.figure_kind)
					: taxIncomeView.source_basis !== "accounts");
			const taxesTitle = fill(shortcuts.taxesTitle, { year: fiscalYear });
			hints.push({
				id: "shortcut-taxes",
				title: taxesTitle,
				description: fill(shortcuts.taxesDesc, {
					year: fiscalYear,
					basis: basisWord(taxesIsActual, taxesIsProvisional),
				}),
				kindLabel: dirCopy.pageKind,
				href: taxesHref,
				searchText: buildSearchHaystack([taxesTitle, ...shortcuts.taxesTerms]),
				isPlainNote: false,
			});
		}
	}

	if (investments) {
		const invView = yearEntry ? canonicalInvestmentsView(yearEntry, "default") : "default";
		const invData = selectInvestmentsView(investments, invView);
		const invIsActual = Boolean(invData?.is_actual);
		const invIsProvisional =
			invIsActual &&
			(invData?.figure_kind !== undefined
				? isPreliminaryFigureKind(invData.figure_kind)
				: invData?.source_kind === "plan");
		const invTitle = fill(shortcuts.investmentsTitle, { year: fiscalYear });
		hints.push({
			id: "shortcut-investments",
			title: invTitle,
			description: fill(shortcuts.investmentsDesc, {
				year: fiscalYear,
				basis: basisWord(invIsActual, invIsProvisional),
			}),
			kindLabel: dirCopy.pageKind,
			href: investmentsRoute(locale, fiscalYear, invView),
			searchText: buildSearchHaystack([invTitle, ...shortcuts.investmentsTerms]),
			isPlainNote: false,
		});
	}

	// Derive supplementary-budget presence from the fiscal year's own plan summary
	// in budget.plans, not from `plan` (which may be a later plan supplying actuals).
	const fiscalYearPlan =
		plans?.find((p) => p.plan_year === fiscalYear) ?? (plan?.plan_year === fiscalYear ? plan : undefined);
	const hasYearSupplement = (fiscalYearPlan?.supplements?.length ?? 0) > 0;
	const suppTitle = fill(shortcuts.supplementTitle, { year: fiscalYear });
	hints.push({
		id: "shortcut-supplement",
		title: suppTitle,
		description: fill(hasYearSupplement ? shortcuts.supplementDescActive : shortcuts.supplementDescNone, {
			year: fiscalYear,
		}),
		kindLabel: hasYearSupplement ? dirCopy.pageKind : dirCopy.hintsKind,
		href: hasYearSupplement ? supplementRoute(locale, fiscalYear) : undefined,
		searchText: buildSearchHaystack([suppTitle, ...shortcuts.supplementTerms]),
		isPlainNote: !hasYearSupplement,
	});

	const resultIsActual = Boolean(yearEntry?.accounts) || col.role === "actual";
	const resultIsProvisional =
		resultIsActual &&
		(yearEntry?.figure_kind !== undefined ? isPreliminaryFigureKind(yearEntry.figure_kind) : !yearEntry?.accounts);
	const resTitle = fill(shortcuts.resultTitle, { year: fiscalYear });
	hints.push({
		id: "shortcut-result",
		title: resTitle,
		description: fill(shortcuts.resultDesc, {
			year: fiscalYear,
			basis: basisWord(resultIsActual, resultIsProvisional),
		}),
		kindLabel: dirCopy.pageKind,
		href: yearRoute(locale, fiscalYear, rootView),
		searchText: buildSearchHaystack([resTitle, ...shortcuts.resultTerms]),
		isPlainNote: false,
	});

	const anyAccounts = hasAnyAccounts ?? Boolean(yearEntry?.accounts);
	const anyProvisional = hasAnyProvisional ?? !anyAccounts;
	const deviationDesc = !anyAccounts
		? shortcuts.deviationDescProvisional
		: anyProvisional
			? shortcuts.deviationDescMixed
			: shortcuts.deviationDesc;
	hints.push({
		id: "shortcut-deviation",
		title: shortcuts.deviationTitle,
		description: deviationDesc,
		kindLabel: dirCopy.pageKind,
		href: trendRoute(locale),
		searchText: buildSearchHaystack([shortcuts.deviationTitle, ...shortcuts.deviationTerms]),
		isPlainNote: false,
	});

	const resolveTargetCodeHref = (targetCode: string): string | undefined => {
		if (!taskIndex) return undefined;
		const matches: Node[] = [];
		for (const node of taskIndex.byId.values()) {
			if (node.kind === "root") continue;
			if (codeMatchesPattern(node.code ?? node.unit?.code, targetCode)) {
				matches.push(node);
			}
		}
		if (matches.length === 0) return undefined;
		const exact =
			matches.find((n) => (n.code ?? n.unit?.code) === targetCode && hasChildren(taskIndex, n.id)) ??
			matches.find((n) => (n.code ?? n.unit?.code) === targetCode) ??
			matches[0];
		if (exact.kind === "unit" && exact.unit) {
			return `${unitRoute(locale, fiscalYear, exact.unit.slug, "default")}#${PICTURE_ANCHOR}`;
		}
		if (hasChildren(taskIndex, exact.id)) {
			return `${lensRoute(locale, fiscalYear, "task", exact.id, "default")}#${PICTURE_ANCHOR}`;
		}
		return undefined;
	};

	for (const hint of searchHints) {
		const href = hint.targetCode ? resolveTargetCodeHref(hint.targetCode) : undefined;
		const title = locale === "de" ? hint.titleDe : hint.titleEn;
		const description = locale === "de" ? hint.noteDe : hint.noteEn;
		const terms = locale === "de" ? hint.termsDe : hint.termsEn;
		hints.push({
			id: `hint-${hint.id}`,
			title,
			description,
			kindLabel: dirCopy.hintsKind,
			href,
			searchText: buildSearchHaystack([title, ...terms, hint.targetCode]),
			isPlainNote: !href,
		});
	}

	return {
		totalCount: entries.length,
		topics: topicEntries,
		questions: [...questionShortcuts],
		hints,
		alphaLinks,
		groups,
		areaLegend,
	};
}
