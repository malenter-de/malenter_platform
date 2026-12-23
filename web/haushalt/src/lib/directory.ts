// Pure view-model builder for the per-year alphabetical A–Z directory
// (/{year}/verzeichnis/ and /en/{year}/index/): collects every node and unit
// of a fiscal year across both lenses (deduplicating units by slug), assigns
// each row its area colour swatch strictly through `nodeColour`, disambiguates
// equal-name entries visibly (area / "Gebäude"), marks 0 € forwarding units
// ("… ab YYYY: <key>") as "umgezogen" linking to the new unit, gathers any
// curated topics for the year (listed first in search), attaches normalized
// search text (name, code, key, synonyms), sorts alphabetically in German
// locale order, and groups under A–Z jump marks.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { lensRoute, topicRoute, unitRoute } from "../i18n/routes.ts";
import type { Node, TaxOverview, UnitDetail } from "./api/index.ts";
import {
	type ColumnRef,
	getColumnExpensesOrNull,
	getSingleUnassignedChild,
	getTrail,
	hasChildren,
	type LensIndex,
} from "./budget.ts";
import { type ChartSlot, nodeColour } from "./colours.ts";
import { formatEuroExact, formatEuroShort } from "./format.ts";
import type { AreaEnglishNames, UnitSynonymConfig } from "./instance-config.ts";
import type { DirectoryQuestionShortcut } from "./questions.ts";
import { buildSearchHaystack } from "./search.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
import {
	buildDeptTrailBySlug,
	buildTopicSearchText,
	codeMatchesPattern,
	extractTopicAccountParts,
	isBuildingUnitTwin,
	isCentralPropertyCode,
	isTopicItemsMode,
	parseMovedUnitReference,
	resolvedTopicTotal,
	resolveTopicParts,
	topicDisplayDescription,
	topicDisplayName,
} from "./topics.ts";
import type { TopicConfig } from "./topics-toml.ts";
import { displayNodeLabel } from "./view-helpers.ts";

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
	/** Present when a 0 € unit only points elsewhere ("… ab 2026: 440104"). */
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

export interface PreparedDirectory {
	totalCount: number;
	topics: DirectoryTopicEntry[];
	questions: DirectoryQuestionShortcut[];
	alphaLinks: DirectoryAlphaLink[];
	groups: DirectoryLetterGroup[];
	areaLegend: DirectoryAreaLegendItem[];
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

function resolveUnitPlainKind(level: string, locale: Locale): { kind: string; kindLang?: string } {
	const mapped = copy[locale].unitView.levelPlainNames[level];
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
	areaLabel?: string;
	areaLabelLang?: string;
	groupLabel?: string;
	deptLabel?: string;
	deptTrailLabels?: string[];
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
	topics?: readonly TopicConfig[];
	unitSynonyms?: readonly UnitSynonymConfig[];
	questionShortcuts?: readonly DirectoryQuestionShortcut[];
	unitDetailsBySlug?: ReadonlyMap<string, UnitDetail>;
	areasEn?: AreaEnglishNames | null;
	taxOverview?: TaxOverview | null;
}): PreparedDirectory {
	const {
		taskIndex,
		deptIndex,
		col,
		fiscalYear,
		locale,
		topics = [],
		unitSynonyms = [],
		questionShortcuts = [],
		unitDetailsBySlug,
		areasEn,
		taxOverview,
	} = params;
	const t = copy[locale];
	const dirCopy = t.directory;
	const dataLang = locale === "de" ? undefined : "de";

	// 0. Resolve curated topics and map covered node ids -> topic synonyms for directory search.
	const topicEntries: DirectoryTopicEntry[] = [];
	const synonymsByNodeId = new Map<string, Set<string>>();
	for (const topic of topics) {
		const resolved = resolveTopicParts(topic, taskIndex, col);
		if (resolved.parts.length === 0) continue;
		const accountParts =
			taskIndex && unitDetailsBySlug && isTopicItemsMode(topic)
				? extractTopicAccountParts({
						topic,
						resolved,
						taskIndex,
						detailsBySlug: unitDetailsBySlug,
						col,
						locale,
						taxOverview,
					})
				: null;
		const name = topicDisplayName(topic, locale);
		const description = topicDisplayDescription(topic, locale);
		const primaryTotal = accountParts ? accountParts.totalAmount : resolvedTopicTotal(resolved);
		const count = accountParts ? accountParts.entries.length : resolved.parts.length;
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
			colorSlot: resolved.colorSlot,
			searchText: buildTopicSearchText(resolved, accountParts),
		});
		// Attach only the topic's canonical names (not part-specific synonyms such as
		// "Sporthalle" or "Zinsen") to covered A–Z rows so sibling entries do not pick up
		// false synonym hits; all topic synonyms remain indexed on the curated topic row itself.
		const topicTerms = [topic.nameDe, topic.nameEn];
		for (const coveredId of resolved.coveredNodeIds) {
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
					unitByKey.set(node.unit.key, {
						slug: node.unit.slug,
						label: normalizePrintedLabel(node.label),
						href: hasChildren(deptIndex, node.id)
							? lensRoute(locale, fiscalYear, "department", node.id, "default")
							: unitRoute(locale, fiscalYear, node.unit.slug, "default"),
					});
				}
			}
		}
	}
	if (taskIndex) {
		for (const node of taskIndex.byId.values()) {
			if (node.kind === "unit" && node.unit?.key) {
				const exp = getColumnExpensesOrNull(node, col);
				const isMoved = (exp === null || exp === 0) && parseMovedUnitReference(node.label) !== null;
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
		if (node.kind !== "unit" || (amount !== null && amount !== 0)) {
			return { href: ownHref };
		}
		const ref = parseMovedUnitReference(node.label);
		if (!ref) return { href: ownHref };
		const target = unitByKey.get(ref.targetKey);
		if (target && target.href !== ownHref) {
			return {
				href: target.href,
				moved: {
					badge: dirCopy.movedBadge,
					targetKey: ref.targetKey,
					targetLabel: target.label,
					targetLabelLang: dataLang,
					text: fill(dirCopy.movedToNamed, { target: target.label, key: ref.targetKey }),
					linksToTarget: true,
				},
			};
		}
		return {
			href: ownHref,
			moved: {
				badge: dirCopy.movedBadge,
				targetKey: ref.targetKey,
				text: fill(dirCopy.movedToKey, { key: ref.targetKey }),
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
				const kindInfo = resolveUnitPlainKind(node.unit.level, locale);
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
					areaLabel: areaDisp?.label,
					areaLabelLang: areaDisp?.labelLang,
					groupLabel: groupNode ? normalizePrintedLabel(groupNode.label) : undefined,
					deptLabel: deptLabelBySlug.get(node.unit.slug)
						? normalizePrintedLabel(deptLabelBySlug.get(node.unit.slug) ?? "")
						: undefined,
					deptTrailLabels: deptTrailBySlug.get(node.unit.slug),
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
				const kindInfo = resolveUnitPlainKind(node.unit.level, locale);
				const ownHref = hasChildren(deptIndex, node.id)
					? lensRoute(locale, fiscalYear, "department", node.id, "default")
					: unitRoute(locale, fiscalYear, node.unit.slug, "default");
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
					deptLabel: deptLabelBySlug.get(node.unit.slug)
						? normalizePrintedLabel(deptLabelBySlug.get(node.unit.slug) ?? "")
						: undefined,
					deptTrailLabels: deptTrailBySlug.get(node.unit.slug),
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

		const hasNonCentralTwin = group.some((e) => !isCentralPropertyCode(e.code));
		const distinctAreas = new Set(group.map((e) => e.areaLabel).filter(Boolean));
		const distinctGroups = new Set(group.map((e) => e.groupLabel).filter(Boolean));
		const distinctDepts = new Set(group.map((e) => e.deptLabel).filter(Boolean));

		for (const entry of group) {
			const isBuildingTwin = isBuildingUnitTwin({
				nodeKind: entry.nodeKind,
				code: entry.code,
				label: entry.label,
				groupLabel: entry.groupLabel,
				deptTrailLabels: entry.deptTrailLabels,
				hasNonCentralTwin,
			});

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

	return {
		totalCount: entries.length,
		topics: topicEntries,
		questions: [...questionShortcuts],
		alphaLinks,
		groups,
		areaLegend,
	};
}
