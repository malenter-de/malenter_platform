// Serves the single-source OpenAPI specifications for optional standalone
// datasets beside `/openapi.yaml`:
// - `/bevoelkerung.openapi.yaml` when population answers are configured
// - `/finanzstatistik.openapi.yaml` when official finance-statistics answers are configured
// Each document's `servers` names the active release's frozen prefix so paths resolve.

import type { APIRoute, GetStaticPaths } from "astro";
import {
	financeStatsFrozenApiPrefixUrl,
	financeStatsLatestFrozenApiPrefixUrl,
	populationFrozenApiPrefixUrl,
	populationLatestFrozenApiPrefixUrl,
} from "../i18n/routes.ts";
import { getFinanceStats, getPopulation, readOpenApiSpec, resolveMunicipality } from "../lib/api/index.ts";
import { bindOpenApiFrozenServer } from "../lib/openapi.ts";

type SpecProps = {
	dataset: "bevoelkerung" | "finanzstatistik";
	releaseLabel: string;
};

export const getStaticPaths: GetStaticPaths = async () => {
	const selected = await resolveMunicipality();
	const [population, financeStats] = await Promise.all([
		getPopulation(selected.area.ars, selected.area.name),
		getFinanceStats(selected.area.ars, selected.area.name),
	]);
	const paths: { params: { spec: "bevoelkerung" | "finanzstatistik" }; props: SpecProps }[] = [];
	if (population) {
		paths.push({
			params: { spec: "bevoelkerung" },
			props: { dataset: "bevoelkerung", releaseLabel: population.release.label },
		});
	}
	if (financeStats) {
		paths.push({
			params: { spec: "finanzstatistik" },
			props: { dataset: "finanzstatistik", releaseLabel: financeStats.release.label },
		});
	}
	return paths;
};

export const GET: APIRoute = async ({ props, site }) => {
	const { dataset, releaseLabel } = props as SpecProps;
	const spec = await readOpenApiSpec(dataset);
	const serverUrl =
		dataset === "bevoelkerung"
			? populationFrozenApiPrefixUrl(site, releaseLabel)
			: financeStatsFrozenApiPrefixUrl(site, releaseLabel);
	const latestServerUrl =
		dataset === "bevoelkerung" ? populationLatestFrozenApiPrefixUrl(site) : financeStatsLatestFrozenApiPrefixUrl(site);
	const bound = bindOpenApiFrozenServer(spec, serverUrl, releaseLabel, latestServerUrl);
	return new Response(bound, {
		headers: { "Content-Type": "application/yaml; charset=utf-8" },
	});
};
