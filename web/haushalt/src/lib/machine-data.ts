// Pure builders for the machine-readable JSON endpoints published at build time:
// - `/glossar.json`: bilingual glossary catalogue (German & English)
// - `/themen.json`: curated everyday topics with framework codes, synonyms, and
//   matched portal pages per fiscal year.
// Touches no filesystem or environment.

import { copy } from "../copy/index.ts";
import { type GlossaryTermId, glossaryAnchor, glossaryTermIds, routes, topicRoute } from "../i18n/routes.ts";
import type { Area, NodeKind, Release, TopicList, TopicMeasure } from "./api/index.ts";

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
	measure: TopicMeasure;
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
 * Build the machine-readable topics payload for `/themen.json` directly from
 * the backend's frozen `GET /v1/budget/{ars}/topics` answer so every listed
 * page URL matches `getTopicPaths()` with zero client-side aggregation.
 */
export function buildTopicsJson(topicsList: TopicList, site: URL | undefined): TopicsJsonDocument {
	const entries: TopicJsonEntry[] = topicsList.topics.map((topic) => {
		const pages: TopicPageJson[] = topic.years
			.filter((y) => y.has_page && y.parts.length > 0)
			.sort((a, b) => b.fiscal_year - a.fiscal_year)
			.map((y) => ({
				fiscal_year: y.fiscal_year,
				de: absUrl(site, topicRoute("de", y.fiscal_year, topic.id)),
				en: absUrl(site, topicRoute("en", y.fiscal_year, topic.id)),
				...(y.supplement !== null ? { supplement: y.supplement } : {}),
				matched_parts: y.parts.map((part) => ({
					id: part.id,
					kind: part.kind,
					code: part.code,
					label: part.label,
					unit_slug: part.unit_slug,
				})),
			}));

		return {
			id: topic.id,
			measure: topic.measure,
			de: {
				name: topic.name_de,
				description: topic.description_de,
				synonyms: [...topic.synonyms_de],
			},
			en: {
				name: topic.name_en,
				description: topic.description_en,
				synonyms: [...topic.synonyms_en],
			},
			codes: [...topic.codes],
			unit_names: [...topic.unit_names],
			...(topic.items.length > 0 ? { items: [...topic.items] } : {}),
			...(topic.items_group_rest ? { items_group_rest: true } : {}),
			pages,
		};
	});

	return {
		release: {
			label: topicsList.release.label,
			released_at: topicsList.release.released_at,
			licence: topicsList.release.licence,
		},
		area: {
			ars: topicsList.area.ars,
			name: topicsList.area.name,
		},
		topics: entries,
	};
}
