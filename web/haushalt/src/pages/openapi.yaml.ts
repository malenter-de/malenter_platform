// Serves the single-source OpenAPI specification at /openapi.yaml at build time
// without duplicating spec/api/haushalt.openapi.yaml in the repository.

import type { APIRoute } from "astro";
import { readOpenApiSpec } from "../lib/api/index.ts";

export const GET: APIRoute = async () => {
	const spec = await readOpenApiSpec();
	return new Response(spec, {
		headers: { "Content-Type": "application/yaml; charset=utf-8" },
	});
};
