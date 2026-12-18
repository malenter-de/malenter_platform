// Machine-readable site guide generated at build time from the frozen release
// answers and release manifest (Requirement 13). Names no municipality or
// release label statically; reads all prose from `src/copy/en.ts`.

import type { APIRoute } from "astro";
import { copy } from "../copy/index.ts";
import { datasetFileRoute, frozenApiUrl, populationDatasetFileRoute, populationFrozenApiUrl } from "../i18n/routes.ts";
import {
	getBudget,
	getPopulation,
	getPopulationReleaseFileList,
	getReleaseFileList,
	resolveMunicipality,
} from "../lib/api/index.ts";
import { fill } from "../lib/text.ts";

export const GET: APIRoute = async ({ site }) => {
	const selected = await resolveMunicipality();
	const [budget, releaseFiles, population, populationFiles] = await Promise.all([
		getBudget(selected.area.ars),
		getReleaseFileList(),
		getPopulation(selected.area.ars, selected.area.name),
		getPopulationReleaseFileList(),
	]);
	const t = copy.en.llms;

	const abs = (pathname: string) => (site ? new URL(pathname, site).href : pathname);
	const release = selected.release;
	const planYears = [...selected.plan_years].sort((a, b) => b - a);
	const apiRootUrl = frozenApiUrl(site, release.label, "/v1/budget");
	const apiBudgetUrl = frozenApiUrl(site, release.label, `/v1/budget/${selected.area.ars}`);
	const openApiUrl = abs("/openapi.yaml");

	const fileLines = releaseFiles.map((fileName) => `- ${fileName}: ${abs(datasetFileRoute(release.label, fileName))}`);

	const populationSection: string[] = [];
	if (population) {
		const popLabel = population.release.label;
		const firstDate = population.figures[0]?.reference_date ?? "";
		const lastDate = population.figures[population.figures.length - 1]?.reference_date ?? "";
		const popFileLines = populationFiles.map(
			(fileName) => `- ${fileName}: ${abs(populationDatasetFileRoute(popLabel, fileName))}`,
		);
		const popApiAreasUrl = populationFrozenApiUrl(site, popLabel, "/v1/population");
		const popApiAreaUrl = populationFrozenApiUrl(site, popLabel, `/v1/population/${selected.area.ars}`);
		populationSection.push(
			`## ${t.populationHeading}`,
			"",
			t.populationSummary,
			"",
			`- ${t.releaseLabel}: ${popLabel}`,
			`- ${t.releasedAtLabel}: ${population.release.released_at}`,
			`- ${t.licenceLabel}: ${population.release.licence}`,
			`- ${t.populationPublisherLabel}: ${population.source.publisher}`,
			`- ${t.populationSourceUrlLabel}: ${population.source.address}`,
			...(firstDate && lastDate
				? [`- ${t.populationDatesLabel}: ${fill(t.populationDateRange, { first: firstDate, last: lastDate })}`]
				: []),
			`- ${t.populationApiAreasLabel}: ${popApiAreasUrl}`,
			`- ${t.populationApiAreaLabel}: ${popApiAreaUrl}`,
			...(popFileLines.length > 0 ? ["", `### ${t.populationFilesHeading}`, "", ...popFileLines] : []),
			"",
		);
	}

	const fiscalYearsSummary = (budget.years ?? []).map((y) => `${y.fiscal_year} (${y.status})`).join(", ");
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
		`- ${t.fiscalYearsLabel}: ${fiscalYearsSummary}`,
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
		...populationSection,
	];

	return new Response(lines.join("\n"), {
		headers: { "Content-Type": "text/plain; charset=utf-8" },
	});
};
