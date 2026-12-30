// Static endpoint emitting `/llms.txt` (German) and `/en/llms.txt` (English)
// built from the exact same DataGuideModel as `/daten/` and `/en/data/`.

import type { APIRoute, GetStaticPaths } from "astro";
import {
	type Catalogue,
	type ComingList,
	type Council,
	type DirectVotes,
	getElections,
	getOptionalComingElections,
	getOptionalCouncil,
	getOptionalDirectVotes,
	getOptionalPlaces,
	type PlaceList,
	resolveMunicipality,
} from "../lib/api/client.ts";
import { type BriefFile, loadAndRenderCompactBriefsPair } from "../lib/compact-brief.ts";
import { buildDataGuideModel, renderLlmsTxt } from "../lib/data-models.ts";
import { llmsRouteParam } from "../lib/pages.ts";
import { loadWahlenPortalConfigSync } from "../lib/portal-config.ts";
import { listReleaseDataFiles, type ReleaseDataFile } from "../lib/release-files.ts";
import { type Locale, locales } from "../shared/locales.ts";

interface Props {
	locale: Locale;
	catalogue: Catalogue;
	placeList: PlaceList | null;
	council: Council | null;
	coming: ComingList | null;
	directVotes: DirectVotes | null;
	releaseFiles: readonly ReleaseDataFile[];
	briefs: readonly BriefFile[];
}

export const getStaticPaths: GetStaticPaths = async () => {
	const portal = loadWahlenPortalConfigSync();
	const configuredSite = new URL(portal.site);
	const selected = await resolveMunicipality();
	const ars = selected.area.ars;
	const releaseLabel = selected.release.label;
	const [catalogue, placeList, council, coming, directVotes, releaseFiles, briefsPair] = await Promise.all([
		getElections(ars, releaseLabel),
		getOptionalPlaces(ars, releaseLabel),
		getOptionalCouncil(ars, releaseLabel),
		getOptionalComingElections(ars, releaseLabel),
		getOptionalDirectVotes(ars, releaseLabel),
		listReleaseDataFiles(),
		loadAndRenderCompactBriefsPair(configuredSite),
	]);

	return locales.map((locale) => ({
		params: { llms: llmsRouteParam(locale) },
		props: { locale, catalogue, placeList, council, coming, directVotes, releaseFiles, briefs: briefsPair[locale] },
	}));
};

export const GET: APIRoute = ({ props, site }) => {
	const { locale, catalogue, placeList, council, coming, directVotes, releaseFiles, briefs } = props as Props;
	const portal = loadWahlenPortalConfigSync();
	const origin = site ?? portal.site;
	const model = buildDataGuideModel({
		locale,
		site: origin,
		portal,
		catalogue,
		placeList,
		council,
		coming,
		directVotes,
		releaseFiles,
		briefs,
	});
	return new Response(renderLlmsTxt(model, locale, origin), {
		headers: {
			"content-type": "text/plain; charset=utf-8",
		},
	});
};
