// Static endpoint emitting /termine/wahlen.ics and /en/dates/elections.ics.
// Emits nothing when the active instance has no coming.json answer.

import type { APIRoute, GetStaticPaths } from "astro";
import { type ComingList, getOptionalComingElections, resolveMunicipality } from "../lib/api/client.ts";
import { buildComingIcs } from "../lib/ics.ts";
import { datesPath, icsRouteParam } from "../lib/pages.ts";
import { loadWahlenPortalConfigSync } from "../lib/portal-config.ts";
import { type Locale, locales } from "../shared/locales.ts";

interface Props {
	locale: Locale;
	coming: ComingList;
}

export const getStaticPaths: GetStaticPaths = async () => {
	const selected = await resolveMunicipality();
	const coming = await getOptionalComingElections(selected.area.ars, selected.release.label);
	if (!coming) return [];

	return locales.map((locale) => ({
		params: { calendar: icsRouteParam(locale) },
		props: { locale, coming },
	}));
};

export const GET: APIRoute = ({ props }) => {
	const { locale, coming } = props as Props;
	const portal = loadWahlenPortalConfigSync();
	const body = buildComingIcs({
		coming,
		locale,
		siteOrigin: portal.site,
		datesPagePath: datesPath(locale),
	});
	return new Response(body, {
		headers: {
			"content-type": "text/calendar; charset=utf-8",
		},
	});
};
