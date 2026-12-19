// Pure view-model builder for the per-year alphabetical A–Z directory
// (/{year}/verzeichnis/ and /en/{year}/index/): collects every node and unit
// of a fiscal year across both lenses (deduplicating units by slug), assigns
// each row its area colour swatch strictly through `nodeColour`, sorts
// alphabetically in German locale order, groups under A–Z jump marks, and
// guarantees unique accessible link names when printed labels collide.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { lensRoute, unitRoute } from "../i18n/routes.ts";
import type { Node } from "./api/index.ts";
import {
	type ColumnRef,
	getColumnExpensesOrNull,
	getSingleUnassignedChild,
	hasChildren,
	type LensIndex,
} from "./budget.ts";
import { type ChartSlot, nodeColour } from "./colours.ts";
import { formatEuroExact, formatEuroShort } from "./format.ts";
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

export interface DirectoryEntry {
	id: string;
	label: string;
	labelLang?: string;
	/** Optional parenthetical note in the page language (e.g. "im Plan ohne Zuordnung"). */
	note?: string;
	/** Disambiguated accessible name when another entry shares the exact same label. */
	ariaLabel?: string;
	kind: string;
	kindLang?: string;
	amount: number | null;
	amountShort: string | null;
	amountExact: string | null;
	notReportedLabel: string;
	href: string;
	colorSlot: ChartSlot;
	letter: string;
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
	colorSlot: ChartSlot;
}

export interface PreparedDirectory {
	totalCount: number;
	alphaLinks: DirectoryAlphaLink[];
	groups: DirectoryLetterGroup[];
	areaLegend: DirectoryAreaLegendItem[];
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

/**
 * Collect every node and unit of one fiscal year across the task and department
 * lenses, sort alphabetically, assign area colour swatches via `nodeColour`,
 * and group into A–Z jump-mark sections.
 */
export function prepareDirectory(params: {
	taskIndex: LensIndex | null;
	deptIndex: LensIndex | null;
	col: ColumnRef;
	fiscalYear: number;
	locale: Locale;
}): PreparedDirectory {
	const { taskIndex, deptIndex, col, fiscalYear, locale } = params;
	const t = copy[locale];
	const dirCopy = t.directory;
	const dataLang = locale === "de" ? undefined : "de";

	const rawEntries: Omit<DirectoryEntry, "letter" | "ariaLabel">[] = [];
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

			if (node.kind === "unit" && node.unit) {
				if (seenUnitSlugs.has(node.unit.slug)) continue;
				seenUnitSlugs.add(node.unit.slug);
				const kindInfo = resolveUnitPlainKind(node.unit.level, locale);
				const isSingleUnassignedChild = singleUnassignedNode?.id === node.id;
				rawEntries.push({
					id: `unit-${node.unit.slug}`,
					label: node.label,
					labelLang: dataLang,
					note: isSingleUnassignedChild ? t.lensView.unassignedSingleNote : undefined,
					kind: kindInfo.kind,
					kindLang: kindInfo.kindLang,
					...makeAmount(node),
					href: unitRoute(locale, fiscalYear, node.unit.slug, "default"),
					colorSlot,
				});
				continue;
			}

			if (!hasChildren(taskIndex, node.id)) continue;
			if (seenIds.has(`task-${node.id}`)) continue;
			seenIds.add(`task-${node.id}`);
			const disp = displayNodeLabel(node, locale, taskIndex);
			rawEntries.push({
				id: `task-${node.id}`,
				label: disp.baseLabel ?? disp.label,
				labelLang: disp.baseLabel ? disp.baseLabelLang : disp.labelLang,
				note: disp.note,
				kind: t.nodeKinds[node.kind],
				kindLang: undefined,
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
				const href = hasChildren(deptIndex, node.id)
					? lensRoute(locale, fiscalYear, "department", node.id, "default")
					: unitRoute(locale, fiscalYear, node.unit.slug, "default");
				rawEntries.push({
					id: `dept-unit-${node.unit.slug}`,
					label: node.label,
					labelLang: dataLang,
					kind: kindInfo.kind,
					kindLang: kindInfo.kindLang,
					...makeAmount(node),
					href,
					colorSlot,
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
				label: disp.baseLabel ?? disp.label,
				labelLang: disp.baseLabel ? disp.baseLabelLang : disp.labelLang,
				note: disp.note,
				kind: t.nodeKinds[node.kind],
				kindLang: undefined,
				...makeAmount(node),
				href: lensRoute(locale, fiscalYear, "department", node.id, "default"),
				colorSlot,
			});
		}
	}

	// 3. Disambiguate accessible link names whenever two distinct hrefs share the exact same visible label.
	const labelCounts = new Map<string, Set<string>>();
	for (const entry of rawEntries) {
		const hrefs = labelCounts.get(entry.label) ?? new Set<string>();
		hrefs.add(entry.href);
		labelCounts.set(entry.label, hrefs);
	}
	const disambiguatedCounts = new Map<string, number>();
	for (const entry of rawEntries) {
		if ((labelCounts.get(entry.label)?.size ?? 0) > 1) {
			const candidate = `${entry.label} (${entry.kind})`;
			disambiguatedCounts.set(candidate, (disambiguatedCounts.get(candidate) ?? 0) + 1);
		}
	}

	const entries: DirectoryEntry[] = rawEntries
		.map((entry) => {
			let ariaLabel: string | undefined;
			if ((labelCounts.get(entry.label)?.size ?? 0) > 1) {
				const candidate = `${entry.label} (${entry.kind})`;
				ariaLabel =
					(disambiguatedCounts.get(candidate) ?? 0) > 1 ? `${entry.label} (${entry.kind}, ${entry.id})` : candidate;
			}
			const letter = directoryLetterFor(entry.label, dirCopy.alphaGroupOther);
			return { ...entry, ariaLabel, letter };
		})
		.sort((a, b) => {
			const cmp = a.label.localeCompare(b.label, "de-DE", { sensitivity: "base" });
			if (cmp !== 0) return cmp;
			const kindCmp = a.kind.localeCompare(b.kind, locale === "de" ? "de-DE" : "en-GB");
			if (kindCmp !== 0) return kindCmp;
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
			areaLegend.push({
				id: area.id,
				label: area.label,
				labelLang: dataLang,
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
		alphaLinks,
		groups,
		areaLegend,
	};
}
