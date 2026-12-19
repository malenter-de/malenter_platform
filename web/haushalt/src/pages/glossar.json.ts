// Serves the machine-readable bilingual glossary at `/glossar.json`,
// generated at build time from `src/copy/de.ts` and `src/copy/en.ts`.

import type { APIRoute } from "astro";
import { resolveMunicipality } from "../lib/api/index.ts";
import { buildGlossaryJson } from "../lib/machine-data.ts";

export const GET: APIRoute = async ({ site }) => {
	const selected = await resolveMunicipality();
	const payload = buildGlossaryJson(selected.release, site);
	return new Response(`${JSON.stringify(payload, null, 2)}\n`, {
		headers: { "Content-Type": "application/json; charset=utf-8" },
	});
};
