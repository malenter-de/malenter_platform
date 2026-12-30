// Static endpoint serving `spec/api/wahlen.openapi.yaml` at `/openapi.yaml`
// bound to the active release's dated and fixed `/daten/wahlen/aktuell/api`
// prefixes, offering only the frozen paths that actually answer on this site.

import type { APIRoute } from "astro";
import {
	getOptionalComingElections,
	getOptionalCouncil,
	getOptionalDirectVotes,
	getOptionalPlaces,
	resolveMunicipality,
} from "../lib/api/client.ts";
import { frozenApiPrefixRoute, LATEST_API_PREFIX } from "../lib/pages.ts";
import { loadWahlenPortalConfigSync } from "../lib/portal-config.ts";
import { bindWahlenOpenApiServer, readWahlenOpenApiSpec } from "../lib/release-files.ts";

export const GET: APIRoute = async ({ site }) => {
	const [selected, specYaml] = await Promise.all([resolveMunicipality(), readWahlenOpenApiSpec()]);
	const ars = selected.area.ars;
	const label = selected.release.label;
	const [placeList, council, coming, directVotes] = await Promise.all([
		getOptionalPlaces(ars, label),
		getOptionalCouncil(ars, label),
		getOptionalComingElections(ars, label),
		getOptionalDirectVotes(ars, label),
	]);
	const portal = loadWahlenPortalConfigSync();
	const origin = site ?? portal.site;
	const serverUrl = new URL(frozenApiPrefixRoute(label), origin).href;
	const latestServerUrl = new URL(LATEST_API_PREFIX, origin).href;
	const bound = bindWahlenOpenApiServer(specYaml, serverUrl, label, latestServerUrl, {
		hasPlaces: placeList !== null,
		hasCouncil: council !== null,
		hasComing: coming !== null,
		hasDirectVotes: directVotes !== null,
	});
	return new Response(bound, {
		headers: {
			"content-type": "application/yaml; charset=utf-8",
		},
	});
};
