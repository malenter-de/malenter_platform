// Serves every build-generated German plain-text brief file at
// `/haushalt-<part>.txt` (each <= 9,000 characters).

import type { APIRoute, GetStaticPaths } from "astro";
import { resolveConfiguredSite } from "../lib/api/index.ts";
import { loadAndRenderCompactBriefs } from "../lib/compact-brief.ts";

export const getStaticPaths: GetStaticPaths = async () => {
	const configuredSite = resolveConfiguredSite();
	const files = await loadAndRenderCompactBriefs("de", configuredSite);
	return files.map((file) => ({
		params: { part: file.part },
		props: { text: file.text, siteOrigin: configuredSite?.origin ?? "" },
	}));
};

export const GET: APIRoute = async ({ props, params, site }) => {
	const text =
		typeof props?.text === "string" && (!site || site.origin === props.siteOrigin)
			? props.text
			: (await loadAndRenderCompactBriefs("de", site)).find((f) => f.part === params.part)?.text;
	if (!text) return new Response("Not found", { status: 404 });
	return new Response(text, {
		headers: { "Content-Type": "text/plain; charset=utf-8" },
	});
};
