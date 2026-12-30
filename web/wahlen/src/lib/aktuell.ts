// Pure builder for `/aktuell.json`: the small discovery manifest at a fixed
// address naming the current release, its dated prefix, the OpenAPI spec, the
// plain-text brief files (first so truncated readers always see them), and the
// compact election list. Dated URLs resolve directly to built files; the
// `/daten/wahlen/aktuell/` URLs resolve through the `.htaccess` internal rewrite.

import type { Catalogue, ElectionKind } from "./api/client.ts";
import type { BriefFile } from "./brief-format.ts";
import {
	askAiPath,
	type BriefTopicId,
	datasetPrefixRoute,
	frozenApiPrefixRoute,
	frozenApiUrl,
	LATEST_API_PREFIX,
	LATEST_DATASET_PREFIX,
	latestFrozenApiUrl,
	llmsPath,
	OPENAPI_PATH,
} from "./routes.ts";

export interface AktuellBriefEntry {
	readonly topic: BriefTopicId;
	readonly path: string;
	readonly url: string;
	readonly chars: number;
}

export interface AktuellElectionEntry {
	readonly slug: string;
	readonly kind: ElectionKind;
	readonly date: string;
	readonly api_url: string;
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
	readonly dataset_prefix: string;
	readonly latest_api_prefix: string;
	readonly latest_dataset_prefix: string;
	readonly elections_url: string;
	readonly latest_elections_url: string;
	readonly openapi: string;
	readonly llms: {
		readonly de: string;
		readonly en: string;
	};
	readonly ask_ai: {
		readonly de: string;
		readonly en: string;
	};
	readonly briefs: {
		readonly de: readonly AktuellBriefEntry[];
		readonly en: readonly AktuellBriefEntry[];
	};
	readonly elections: readonly AktuellElectionEntry[];
}

function absUrl(site: URL | string, pathname: string): string {
	return new URL(pathname, site).href;
}

function mapBriefEntries(files: readonly BriefFile[], site: URL | string): readonly AktuellBriefEntry[] {
	return files
		.filter((f) => !f.isIndex)
		.map((f) => ({
			topic: f.topic,
			path: f.path,
			url: absUrl(site, f.path),
			chars: f.chars,
		}));
}

/** Build the compact stable `/aktuell.json` manifest from the active release catalogue and briefs. */
export function buildAktuellManifest(params: {
	readonly site: URL | string;
	readonly catalogue: Catalogue;
	readonly briefsDe: readonly BriefFile[];
	readonly briefsEn: readonly BriefFile[];
}): AktuellManifest {
	const { site, catalogue, briefsDe, briefsEn } = params;
	const { area, release } = catalogue;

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
		api_prefix: frozenApiPrefixRoute(release.label),
		dataset_prefix: datasetPrefixRoute(release.label),
		latest_api_prefix: LATEST_API_PREFIX,
		latest_dataset_prefix: LATEST_DATASET_PREFIX,
		elections_url: frozenApiUrl(site, release.label, `/v1/elections/${area.ars}`),
		latest_elections_url: latestFrozenApiUrl(site, `/v1/elections/${area.ars}`),
		openapi: absUrl(site, OPENAPI_PATH),
		llms: {
			de: absUrl(site, llmsPath("de")),
			en: absUrl(site, llmsPath("en")),
		},
		ask_ai: {
			de: absUrl(site, askAiPath("de")),
			en: absUrl(site, askAiPath("en")),
		},
		briefs: {
			de: mapBriefEntries(briefsDe, site),
			en: mapBriefEntries(briefsEn, site),
		},
		elections: catalogue.elections.map((ref) => ({
			slug: ref.slug,
			kind: ref.kind,
			date: ref.date,
			api_url: frozenApiUrl(site, release.label, `/v1/elections/${area.ars}/elections/${ref.slug}`),
		})),
	};
}
