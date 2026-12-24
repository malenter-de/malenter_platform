// Serves the single-source budget OpenAPI specification at `/openapi.yaml`
// at build time with `servers` bound to the active release's frozen API prefix
// so every `x-frozen: true` path resolves directly.

import type { APIRoute } from "astro";
import { frozenApiPrefixUrl, latestFrozenApiPrefixUrl } from "../i18n/routes.ts";
import { readOpenApiSpec, resolveMunicipality } from "../lib/api/index.ts";
import { bindOpenApiFrozenServer } from "../lib/openapi.ts";

export const GET: APIRoute = async ({ site }) => {
	const [selected, spec] = await Promise.all([resolveMunicipality(), readOpenApiSpec("haushalt")]);
	const serverUrl = frozenApiPrefixUrl(site, selected.release.label);
	const latestServerUrl = latestFrozenApiPrefixUrl(site);
	const bound = bindOpenApiFrozenServer(spec, serverUrl, selected.release.label, latestServerUrl);
	return new Response(bound, {
		headers: { "Content-Type": "application/yaml; charset=utf-8" },
	});
};
