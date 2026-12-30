// Pure builder for `/aktuell.json`: the small discovery manifest at a fixed
// address naming the current release, its dated prefix, the election list,
// the OpenAPI specification, and every plain-text brief file. Zero arithmetic.

import type { Catalogue, ElectionKind, ElectionRef } from "./api/client.ts";
import type { BriefFile } from "./brief-format.ts";
import {
	askAiPath,
	type BriefTopicId,
	datasetPrefixRoute,
	electionPath,
	frozenApiPrefixRoute,
	frozenApiUrl,
	llmsPath,
	OPENAPI_PATH,
} from "./routes.ts";

export interface AktuellBriefEntry {
	readonly topic: BriefTopicId;
	readonly part: string;
	readonly title: string;
	readonly path: string;
	readonly url: string;
	readonly chars: number;
}

export interface AktuellElectionEntry {
	readonly slug: string;
	readonly kind: ElectionKind;
	readonly date: string;
	readonly round: ElectionRef["round"];
	readonly title: ElectionRef["title"];
	readonly result_status: ElectionRef["result_status"];
	readonly coverage: ElectionRef["coverage"];
	readonly api_url: string;
	readonly page: {
		readonly de: string;
		readonly en: string;
	};
}

export interface AktuellManifest {
	readonly municipality: {
		readonly ars: string;
		readonly name: string;
	};
	readonly release: {
		readonly label: string;
		readonly released_at: string;
		readonly licence: string;
	};
	readonly api_prefix: string;
	readonly api_prefix_url: string;
	readonly dataset_prefix: string;
	readonly dataset_prefix_url: string;
	readonly elections_url: string;
	readonly openapi: string;
	readonly llms: {
		readonly de: string;
		readonly en: string;
	};
	readonly ask_ai: {
		readonly de: string;
		readonly en: string;
	};
	readonly elections: readonly AktuellElectionEntry[];
	readonly briefs: {
		readonly de: readonly AktuellBriefEntry[];
		readonly en: readonly AktuellBriefEntry[];
	};
}

function absUrl(site: URL | string, pathname: string): string {
	return new URL(pathname, site).href;
}

function mapBriefEntries(files: readonly BriefFile[], site: URL | string): readonly AktuellBriefEntry[] {
	return files
		.filter((f) => !f.isIndex)
		.map((f) => ({
			topic: f.topic,
			part: f.part,
			title: f.title,
			path: f.path,
			url: absUrl(site, f.path),
			chars: f.chars,
		}));
}

/** Build the stable `/aktuell.json` manifest from the active release catalogue and briefs. */
export function buildAktuellManifest(params: {
	readonly site: URL | string;
	readonly catalogue: Catalogue;
	readonly briefsDe: readonly BriefFile[];
	readonly briefsEn: readonly BriefFile[];
}): AktuellManifest {
	const { site, catalogue, briefsDe, briefsEn } = params;
	const { area, release } = catalogue;
	const apiPrefix = frozenApiPrefixRoute(release.label);
	const datasetPrefix = datasetPrefixRoute(release.label);

	return {
		municipality: {
			ars: area.ars,
			name: area.name,
		},
		release: {
			label: release.label,
			released_at: release.released_at,
			licence: release.licence,
		},
		api_prefix: apiPrefix,
		api_prefix_url: absUrl(site, apiPrefix),
		dataset_prefix: datasetPrefix,
		dataset_prefix_url: absUrl(site, datasetPrefix),
		elections_url: frozenApiUrl(site, release.label, `/v1/elections/${area.ars}`),
		openapi: absUrl(site, OPENAPI_PATH),
		llms: {
			de: absUrl(site, llmsPath("de")),
			en: absUrl(site, llmsPath("en")),
		},
		ask_ai: {
			de: absUrl(site, askAiPath("de")),
			en: absUrl(site, askAiPath("en")),
		},
		elections: catalogue.elections.map((ref) => ({
			slug: ref.slug,
			kind: ref.kind,
			date: ref.date,
			round: ref.round,
			title: ref.title,
			result_status: ref.result_status,
			coverage: ref.coverage,
			api_url: frozenApiUrl(site, release.label, `/v1/elections/${area.ars}/elections/${ref.slug}`),
			page: {
				de: absUrl(site, electionPath("de", ref.slug)),
				en: absUrl(site, electionPath("en", ref.slug)),
			},
		})),
		briefs: {
			de: mapBriefEntries(briefsDe, site),
			en: mapBriefEntries(briefsEn, site),
		},
	};
}
