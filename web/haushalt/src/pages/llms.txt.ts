// Machine-readable site guide generated at build time from the frozen release
// answers and release manifest (Requirement 13). Names no municipality or
// release label statically; reads all prose from `src/copy/en.ts`.

import type { APIRoute } from "astro";
import { copy } from "../copy/index.ts";
import { datasetFileRoute, frozenApiUrl } from "../i18n/routes.ts";
import { getBudget, getReleaseFileList, resolveMunicipality } from "../lib/api/index.ts";
import { fill } from "../lib/text.ts";

export const GET: APIRoute = async ({ site }) => {
	const selected = await resolveMunicipality();
	const [budget, releaseFiles] = await Promise.all([getBudget(selected.area.ars), getReleaseFileList()]);
	const t = copy.en.llms;

	const abs = (pathname: string) => (site ? new URL(pathname, site).href : pathname);
	const release = selected.release;
	const planYears = [...selected.plan_years].sort((a, b) => b - a);
	const apiRootUrl = frozenApiUrl(site, release.label, "/v1/budget");
	const apiBudgetUrl = frozenApiUrl(site, release.label, `/v1/budget/${selected.area.ars}`);
	const openApiUrl = abs("/openapi.yaml");

	const fileLines = releaseFiles.map((fileName) => `- ${fileName}: ${abs(datasetFileRoute(release.label, fileName))}`);

	const lines = [
		`# ${fill(t.title, { municipality: selected.area.name })}`,
		"",
		`> ${fill(t.summary, { municipality: selected.area.name, ars: selected.area.ars })}`,
		"",
		`${copy.en.prototype.label}: ${copy.en.prototype.text}`,
		"",
		`## ${t.releaseHeading}`,
		"",
		`- ${t.municipalityLabel}: ${selected.area.name}`,
		`- ${t.arsLabel}: ${selected.area.ars}`,
		`- ${t.releaseLabel}: ${release.label}`,
		`- ${t.releasedAtLabel}: ${release.released_at}`,
		`- ${t.licenceLabel}: ${release.licence}`,
		`- ${t.planYearsLabel}: ${planYears.join(", ")}`,
		`- ${t.fiscalYearsLabel}: ${(budget.years ?? []).map((y) => `${y.fiscal_year} (${y.status})`).join(", ")}`,
		"",
		`## ${t.filesHeading}`,
		"",
		...fileLines,
		"",
		t.amountsRowNote,
		"",
		`## ${t.apiHeading}`,
		"",
		t.apiFrozenNote,
		"",
		`- ${t.apiEntryLabel}: ${apiRootUrl}`,
		`- ${t.apiBudgetLabel}: ${apiBudgetUrl}`,
		`- ${t.openApiLabel}: ${openApiUrl}`,
		"",
	];

	return new Response(lines.join("\n"), {
		headers: { "Content-Type": "text/plain; charset=utf-8" },
	});
};
