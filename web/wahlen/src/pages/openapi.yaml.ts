// Static endpoint serving `spec/api/wahlen.openapi.yaml` at `/openapi.yaml`
// with its `servers:` block bound to the active release's frozen API prefix.

import type { APIRoute } from "astro";
import { resolveMunicipality } from "../lib/api/client.ts";
import { frozenApiPrefixRoute } from "../lib/pages.ts";
import { loadWahlenPortalConfigSync } from "../lib/portal-config.ts";
import { bindWahlenOpenApiServer, readWahlenOpenApiSpec } from "../lib/release-files.ts";

export const GET: APIRoute = async ({ site }) => {
	const [selected, specYaml] = await Promise.all([resolveMunicipality(), readWahlenOpenApiSpec()]);
	const portal = loadWahlenPortalConfigSync();
	const serverUrl = new URL(frozenApiPrefixRoute(selected.release.label), site ?? portal.site).href;
	const bound = bindWahlenOpenApiServer(specYaml, serverUrl, selected.release.label);
	return new Response(bound, {
		headers: {
			"content-type": "application/yaml; charset=utf-8",
		},
	});
};
