// Serves the build-generated English plain-text compact budget brief at
// `/en/budget-brief.txt` (at most 60,000 bytes UTF-8).

import type { APIRoute } from "astro";
import { loadAndRenderCompactBrief } from "../../lib/compact-brief.ts";

export const GET: APIRoute = async ({ site }) => {
	const brief = await loadAndRenderCompactBrief("en", site);
	return new Response(brief.text, {
		headers: { "Content-Type": "text/plain; charset=utf-8" },
	});
};
