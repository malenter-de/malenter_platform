// Pure builders for the machine-readable JSON endpoints published at build time:
// - `/glossar.json`: bilingual glossary catalogue (German & English)
// - `/themen.json`: curated everyday topics with framework codes, synonyms, and
//   matched portal pages per fiscal year.
// Touches no filesystem or environment.

import { copy } from "../copy/index.ts";
import { type GlossaryTermId, glossaryAnchor, glossaryTermIds, routes, topicRoute } from "../i18n/routes.ts";
import type { Area, Budget, NodeKind, Release, TopicConfig } from "./api/index.ts";
import { getNavigableYears, type LensIndex } from "./budget.ts";
import { resolveTopicParts } from "./topics.ts";

export interface GlossaryJsonTerm {
	id: GlossaryTermId;
	de: {
		term: string;
		short: string;
		definition: string;
		url: string;
	};
	en: {
		term: string;
		german_term: string | null;
		short: string;
		definition: string;
		url: string;
	};
}

export interface GlossaryJsonDocument {
	release: Release;
	pages: {
		de: string;
		en: string;
	};
	terms: GlossaryJsonTerm[];
}

export interface TopicMatchedPartJson {
	id: string;
	kind: NodeKind;
	code: string | null;
	label: string;
	unit_slug: string | null;
}

export interface TopicPageJson {
	fiscal_year: number;
	de: string;
	en: string;
	supplement?: number;
	matched_parts: TopicMatchedPartJson[];
}

export interface TopicJsonEntry {
	id: string;
	measure: TopicConfig["measure"];
	de: {
		name: string;
		description: string;
		synonyms: string[];
	};
	en: {
		name: string;
		description: string;
		synonyms: string[];
	};
	codes: string[];
	unit_names: string[];
	items?: string[];
	items_group_rest?: boolean;
	pages: TopicPageJson[];
}

export interface TopicsJsonDocument {
	release: Release;
	area: Area;
	topics: TopicJsonEntry[];
}

function absUrl(site: URL | undefined, pathname: string): string {
	return site ? new URL(pathname, site).href : pathname;
}

/** Build the bilingual machine-readable glossary payload for `/glossar.json`. */
export function buildGlossaryJson(release: Release, site: URL | undefined): GlossaryJsonDocument {
	const deById = new Map(copy.de.pages.glossary.terms.map((entry) => [entry.id, entry]));
	const enById = new Map(copy.en.pages.glossary.terms.map((entry) => [entry.id, entry]));

	const terms: GlossaryJsonTerm[] = [];
	for (const id of glossaryTermIds) {
		const deEntry = deById.get(id);
		const enEntry = enById.get(id);
		if (!deEntry || !enEntry) {
			throw new Error(`Glossary term "${id}" must exist in both German and English catalogues.`);
		}
		terms.push({
			id,
			de: {
				term: deEntry.term,
				short: deEntry.short,
				definition: deEntry.definition,
				url: absUrl(site, glossaryAnchor("de", id)),
			},
			en: {
				term: enEntry.term,
				german_term: enEntry.germanTerm ?? null,
				short: enEntry.short,
				definition: enEntry.definition,
				url: absUrl(site, glossaryAnchor("en", id)),
			},
		});
	}

	return {
		release: {
			label: release.label,
			released_at: release.released_at,
			licence: release.licence,
		},
		pages: {
			de: absUrl(site, routes.glossary.de),
			en: absUrl(site, routes.glossary.en),
		},
		terms,
	};
}

/**
 * Build the machine-readable topics payload for `/themen.json` using the same
 * navigable-year and `resolveTopicParts()` rule as `getTopicPaths()` so every
 * listed page URL exists in the built site.
 */
export function buildTopicsJson(
	release: Release,
	area: Area,
	topics: readonly TopicConfig[],
	budget: Budget,
	taskIndexByPlanYear: ReadonlyMap<number, LensIndex>,
	site: URL | undefined,
): TopicsJsonDocument {
	const navigable = getNavigableYears(budget);

	const entries: TopicJsonEntry[] = topics.map((topic) => {
		const pages: TopicPageJson[] = [];
		for (const fy of navigable) {
			const taskIndex = taskIndexByPlanYear.get(fy.best.plan_year);
			if (!taskIndex) continue;
			const resolved = resolveTopicParts(topic, taskIndex, {
				fiscalYear: fy.fiscal_year,
				role: fy.best.role,
			});
			if (resolved.parts.length === 0) continue;
			pages.push({
				fiscal_year: fy.fiscal_year,
				de: absUrl(site, topicRoute("de", fy.fiscal_year, topic.id)),
				en: absUrl(site, topicRoute("en", fy.fiscal_year, topic.id)),
				...(fy.best.supplement != null ? { supplement: fy.best.supplement } : {}),
				matched_parts: resolved.parts.map((part) => ({
					id: part.node.id,
					kind: part.node.kind,
					code: part.code,
					label: part.node.label,
					unit_slug: part.node.unit?.slug ?? null,
				})),
			});
		}

		return {
			id: topic.id,
			measure: topic.measure,
			de: {
				name: topic.nameDe,
				description: topic.descriptionDe,
				synonyms: [...topic.synonymsDe],
			},
			en: {
				name: topic.nameEn,
				description: topic.descriptionEn,
				synonyms: [...topic.synonymsEn],
			},
			codes: [...topic.codes],
			unit_names: [...topic.unitNames],
			...(topic.items && topic.items.length > 0 ? { items: [...topic.items] } : {}),
			...(topic.itemsGroupRest ? { items_group_rest: true } : {}),
			pages,
		};
	});

	return {
		release: {
			label: release.label,
			released_at: release.released_at,
			licence: release.licence,
		},
		area: {
			ars: area.ars,
			name: area.name,
		},
		topics: entries,
	};
}
