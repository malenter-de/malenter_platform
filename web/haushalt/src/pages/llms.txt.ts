// Machine-readable site guide generated at build time from the frozen release
// answers and release manifest (Requirement 13). Names no municipality or
// release label statically.

import type { APIRoute } from "astro";
import { datasetFileRoute, frozenApiUrl } from "../i18n/routes.ts";
import { getBudget, getReleaseFileList, resolveMunicipality } from "../lib/api/index.ts";

export const GET: APIRoute = async ({ site }) => {
	const selected = await resolveMunicipality();
	const [budget, releaseFiles] = await Promise.all([getBudget(selected.area.ars), getReleaseFileList()]);

	const abs = (pathname: string) => (site ? new URL(pathname, site).href : pathname);
	const release = selected.release;
	const planYears = [...selected.plan_years].sort((a, b) => b - a);
	const apiRootUrl = frozenApiUrl(site, release.label, "/v1/budget");
	const apiBudgetUrl = frozenApiUrl(site, release.label, `/v1/budget/${selected.area.ars}`);
	const openApiUrl = abs("/openapi.yaml");

	const fileLines = releaseFiles.map((fileName) => `- ${fileName}: ${abs(datasetFileRoute(release.label, fileName))}`);

	const lines = [
		`# Municipal Budget Portal — ${selected.area.name}`,
		"",
		`> Open, machine-verified municipal budget data for ${selected.area.name} (ARS ${selected.area.ars}), extracted from official budget plan PDFs with recomputed totals, partial plans, and source PDF page references.`,
		"",
		"## Release",
		"",
		`- Municipality: ${selected.area.name}`,
		`- Municipality key (ARS): ${selected.area.ars}`,
		`- Release: ${release.label}`,
		`- Released at: ${release.released_at}`,
		`- Licence: ${release.licence}`,
		`- Plan years: ${planYears.join(", ")}`,
		`- Fiscal years in dataset: ${(budget.years ?? []).map((y) => `${y.fiscal_year} (${y.status})`).join(", ")}`,
		"",
		"## Dataset files",
		"",
		...fileLines,
		"",
		"Each row of amounts.csv carries one printed whole-euro amount together with the municipality, unit, statement, line label, column role/kind, PDF page number, and the SHA-256 checksum of the source document.",
		"",
		"## Frozen read API",
		"",
		"These JSON files are frozen per release; no live query server runs yet.",
		"",
		`- Frozen API entry point: ${apiRootUrl}`,
		`- Municipality budget summary: ${apiBudgetUrl}`,
		`- OpenAPI specification: ${openApiUrl}`,
		"",
	];

	return new Response(lines.join("\n"), {
		headers: { "Content-Type": "text/plain; charset=utf-8" },
	});
};
