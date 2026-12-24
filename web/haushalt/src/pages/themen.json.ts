// Serves the machine-readable curated everyday topics list at `/themen.json`,
// built directly from the frozen `GET /v1/budget/{ars}/topics` answer.

import type { APIRoute } from "astro";
import { getTopics, resolveMunicipality } from "../lib/api/index.ts";
import { buildTopicsJson } from "../lib/machine-data.ts";

export const GET: APIRoute = async ({ site }) => {
	const selected = await resolveMunicipality();
	const topicsList = await getTopics(selected.area.ars);
	const payload = buildTopicsJson(topicsList, site);
	return new Response(`${JSON.stringify(payload, null, 2)}\n`, {
		headers: { "Content-Type": "application/json; charset=utf-8" },
	});
};
