// Static discovery manifest at fixed address `/aktuell.json`: names the active
// release, its dated API and dataset prefixes, all elections, `/openapi.yaml`,
// `llms.txt`, and all plain-text brief files in German and English.

import type { APIRoute } from "astro";
import { buildAktuellManifest } from "../lib/aktuell.ts";
import { getElections, resolveMunicipality } from "../lib/api/client.ts";
import { loadAndRenderCompactBriefsPair } from "../lib/compact-brief.ts";
import { loadWahlenPortalConfigSync } from "../lib/portal-config.ts";

export const GET: APIRoute = async ({ site }) => {
	const portal = loadWahlenPortalConfigSync();
	const origin = site ?? new URL(portal.site);
	const selected = await resolveMunicipality();
	const [catalogue, briefs] = await Promise.all([
		getElections(selected.area.ars, selected.release.label),
		loadAndRenderCompactBriefsPair(origin),
	]);
	const manifest = buildAktuellManifest({
		site: origin,
		catalogue,
		briefsDe: briefs.de,
		briefsEn: briefs.en,
	});
	return new Response(`${JSON.stringify(manifest, null, 2)}\n`, {
		headers: {
			"content-type": "application/json; charset=utf-8",
		},
	});
};
