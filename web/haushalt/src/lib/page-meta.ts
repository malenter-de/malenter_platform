// Pure helpers for distinct per-page <title> and <meta name="description">
// values and a build-time uniqueness guard that fails the build naming both
// routes if any two indexable pages of the same language collide.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type { LensId, Node, NodeKind, UnitRef } from "./api/index.ts";

const TRAILING_STOPWORDS = new Set([
	"und",
	"oder",
	"für",
	"der",
	"die",
	"das",
	"den",
	"dem",
	"des",
	"im",
	"in",
	"am",
	"an",
	"zu",
	"zum",
	"zur",
	"von",
	"mit",
	"auf",
	"aus",
	"bei",
	"and",
	"or",
	"for",
	"of",
	"the",
	"to",
	"in",
	"on",
	"at",
	"by",
	"with",
]);

/**
 * Trim `text` so it stays within `maxLength` characters without ever cutting
 * mid-word. Drops dangling trailing conjunctions/prepositions when trimming
 * and appends "…". If the very first word alone exceeds `maxLength`, keeps
 * that first word intact rather than splitting it.
 */
export function trimAtWordBoundary(text: string, maxLength: number): string {
	const cleaned = text.trim().replace(/\s+/g, " ");
	if (cleaned.length <= maxLength) return cleaned;
	const words = cleaned.split(" ");
	if (words.length <= 1) return cleaned;

	const kept: string[] = [];
	let currentLen = 0;
	for (const word of words) {
		const nextLen = kept.length === 0 ? word.length : currentLen + 1 + word.length;
		if (nextLen + 1 <= maxLength) {
			kept.push(word);
			currentLen = nextLen;
		} else {
			break;
		}
	}
	if (kept.length === 0) {
		return `${words[0]}…`;
	}
	while (kept.length > 1) {
		const last = kept[kept.length - 1].replace(/[,;:\-–—]+$/u, "").toLowerCase();
		if (TRAILING_STOPWORDS.has(last)) {
			kept.pop();
		} else {
			break;
		}
	}
	const joined = kept
		.join(" ")
		.replace(/[,;:\-–—]+$/u, "")
		.trimEnd();
	return `${joined}…`;
}

/**
 * Build the core title ("what matters": name first, distinguishing qualifier
 * next) aiming at ~65 characters. Never trims the distinguishing qualifier so
 * uniqueness across views, kinds, unit keys and years is always preserved, and
 * keeps names up to `minNameLength` (default 48) intact so normal municipal
 * names are not truncated to a single word just to make room for a qualifier.
 */
export function buildDistinctTitle(name: string, qualifier: string, targetCoreLength = 65, minNameLength = 48): string {
	const cleanName = name.trim().replace(/\s+/g, " ");
	const cleanQual = qualifier.replace(/\s+/g, " ").trimEnd();
	if (!cleanQual) return trimAtWordBoundary(cleanName, targetCoreLength);
	const full = `${cleanName}${cleanQual}`;
	if (full.length <= targetCoreLength) return full;
	const maxNameLen = Math.max(minNameLength, targetCoreLength - cleanQual.length);
	if (cleanName.length <= maxNameLen) return full;
	return `${trimAtWordBoundary(cleanName, maxNameLen)}${cleanQual}`;
}

/** Concise basis word for titles and descriptions ("Ergebnis"/"Plan" or "Result"/"Plan"). */
export function shortBasisWord(isActual: boolean, locale: Locale): string {
	return isActual ? copy[locale].meta.basisActual : copy[locale].meta.basisPlanned;
}

/** Concise view phrase telling task and department lens pages apart ("nach Aufgaben" / "nach Ämtern"). */
export function lensTitleViewPhrase(lens: LensId, locale: Locale): string {
	return copy[locale].meta.lensView[lens];
}

/**
 * Plain-language kind + number for a budget unit (e.g. "Budgetgruppe 4301").
 * A plan may print the same number under two parents; the slug then starts
 * with the parents' numbers ("3-produktbereich-57"), and so does the
 * identifier here: "Produktbereich 57 (unter 3)". A number printed twice
 * under one parent ends in a counter ("…-311-2"): "Produktgruppe 311
 * (unter 3-31, 2. Eintrag)".
 */
export function formatUnitIdentifier(unit: Pick<UnitRef, "level" | "key" | "slug">, locale: Locale): string {
	const level = unit.level?.trim() || copy[locale].nodeKinds.unit;
	const key = unit.key?.trim() || unit.slug;
	// The whole-budget unit has no number: its key repeats its level.
	if (key.toLowerCase() === level.toLowerCase()) return level;
	const keySlug = key.toLowerCase().replace(/[^a-z0-9]+/g, "-");
	const parent = unit.slug.match(/^(\d+(?:-\d+)*)-[a-z]/)?.[1];
	const entry = unit.slug.match(new RegExp(`-${keySlug}-(\\d+)$`))?.[1];
	const notes = [
		parent && fill(copy[locale].meta.underParent, { parent }),
		entry && fill(copy[locale].meta.repeatedEntry, { entry }),
	].filter(Boolean);
	return notes.length > 0 ? `${level} ${key} (${notes.join(", ")})` : `${level} ${key}`;
}

/** Plain-language kind + number for a lens or trend node (null for root). */
export function formatNodeIdentifier(
	node: Pick<Node, "id" | "kind" | "code"> & { unit?: Pick<UnitRef, "level" | "key" | "slug"> | null },
	locale: Locale,
): string | null {
	if (node.kind === "root") return null;
	if (node.kind === "unit" && node.unit) {
		return formatUnitIdentifier(node.unit, locale);
	}
	if (node.kind === "area" || node.kind === "group") {
		const kindLabel = copy[locale].nodeKinds[node.kind as NodeKind];
		const code = node.code?.trim() || node.id;
		return `${kindLabel} ${code}`;
	}
	if (node.kind === "unassigned") {
		return copy[locale].meta.unassignedTag;
	}
	return node.id;
}

export type PageMetaCheckFn = (locale: Locale, route: string, title: string, description: string) => void;

/**
 * Create a stateful uniqueness checker enforcing that no two distinct
 * indexable routes of one language share a `<title>` or `<meta name="description">`.
 * Re-registering the exact same `(locale, route)` updates its entry without
 * false collisions during dev reloads.
 */
export function createPageMetaChecker(): PageMetaCheckFn {
	const byLocale = new Map<
		Locale,
		{
			titles: Map<string, string>;
			descriptions: Map<string, string>;
			byRoute: Map<string, { title: string; description: string }>;
		}
	>();

	return (locale: Locale, route: string, title: string, description: string) => {
		const normTitle = title.trim();
		const normDesc = description.trim();
		let bucket = byLocale.get(locale);
		if (!bucket) {
			bucket = { titles: new Map(), descriptions: new Map(), byRoute: new Map() };
			byLocale.set(locale, bucket);
		}

		// Clear previous values if the same route is re-rendered (dev mode).
		const prev = bucket.byRoute.get(route);
		if (prev) {
			if (bucket.titles.get(prev.title) === route) bucket.titles.delete(prev.title);
			if (bucket.descriptions.get(prev.description) === route) bucket.descriptions.delete(prev.description);
		}

		const existingTitleRoute = bucket.titles.get(normTitle);
		if (existingTitleRoute !== undefined && existingTitleRoute !== route) {
			throw new Error(
				`Duplicate <title> in locale "${locale}": "${normTitle}" is shared by "${existingTitleRoute}" and "${route}".`,
			);
		}

		const existingDescRoute = bucket.descriptions.get(normDesc);
		if (existingDescRoute !== undefined && existingDescRoute !== route) {
			throw new Error(
				`Duplicate <meta name="description"> in locale "${locale}": "${normDesc}" is shared by "${existingDescRoute}" and "${route}".`,
			);
		}

		bucket.titles.set(normTitle, route);
		bucket.descriptions.set(normDesc, route);
		bucket.byRoute.set(route, { title: normTitle, description: normDesc });
	};
}

const REGISTRY_SYMBOL = Symbol.for("haushalt.indexablePageMetaChecker");

/**
 * Process-wide build check called from Layout.astro for every indexable page.
 * Fails `astro build` immediately naming both pages if any two indexable pages
 * of the same language share a title or a description.
 */
export function registerIndexablePageMeta(locale: Locale, route: string, title: string, description: string): void {
	const holder = globalThis as Record<symbol, PageMetaCheckFn | undefined>;
	let checker = holder[REGISTRY_SYMBOL];
	if (!checker) {
		checker = createPageMetaChecker();
		holder[REGISTRY_SYMBOL] = checker;
	}
	checker(locale, route, title, description);
}
