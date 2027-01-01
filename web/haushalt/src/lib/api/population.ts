// Data client for the population read API's frozen answers (`bevoelkerung`).
// Delegates frozen JSON loading, ARS checks and manifest reading to web-shared/frozen.

import { createOptionalAreaClient } from "web-shared/frozen";
import type { ReleaseManifest } from "./client.ts";
import type { components, operations } from "./population-schema";

export type PopulationArea = components["schemas"]["Area"];
export type PopulationAreaList = operations["listPopulationAreas"]["responses"]["200"]["content"]["application/json"];
export type Population = operations["getPopulation"]["responses"]["200"]["content"]["application/json"];
export type PopulationCensus = components["schemas"]["CensusEntry"];
export type PopulationFigure = components["schemas"]["PopulationFigure"];
export type PopulationRelease = components["schemas"]["Release"];
export type PopulationSource = components["schemas"]["Source"];

export const POPULATION_REFREEZE_HINT =
	"Release and freeze again with `just population-release` and `just population-freeze` so census years are present.";

const POPULATION_RELEASE_FILE_ORDER = [
	"population.csv",
	"population.parquet",
	"datapackage.json",
	"manifest.json",
	"LICENSE.txt",
];

const populationClient = createOptionalAreaClient<PopulationAreaList, Population>({
	envVar: "BEVOELKERUNG_API_DIR",
	jsonLabel: "population",
	datasetTitle: "Population",
	listPath: "/v1/population",
	fileOrder: POPULATION_RELEASE_FILE_ORDER,
});

/** Resolve the optional frozen-API directory from BEVOELKERUNG_API_DIR, or null when unset. */
export function resolvePopulationApiDir(): string | null {
	return populationClient.resolveApiDir();
}

/** List every area in the population release, or null when BEVOELKERUNG_API_DIR is unset. */
export async function listPopulationAreas(): Promise<PopulationAreaList | null> {
	return populationClient.listAreas();
}

/**
 * Read one area's official population figures, oldest first.
 * Returns null when BEVOELKERUNG_API_DIR is unset; throws an error naming the
 * requested area when BEVOELKERUNG_API_DIR is set but lacks that area.
 */
export async function getPopulation(ars: string, areaName?: string): Promise<Population | null> {
	const data = await populationClient.getArea(ars, areaName);
	if (data === null) return null;
	if (!Array.isArray(data.censuses) || !Array.isArray(data.census_years)) {
		throw new Error(
			`Frozen population answer for ${ars} is missing censuses/census_years. ${POPULATION_REFREEZE_HINT}`,
		);
	}
	return data;
}

/**
 * Read `manifest.json` from the population release directory beside
 * BEVOELKERUNG_API_DIR when present, returning null when unset or absent.
 */
export async function readPopulationReleaseManifest(): Promise<ReleaseManifest | null> {
	return populationClient.readReleaseManifest();
}

/**
 * Return the ordered list of top-level files deployed for the population
 * release. Reads `manifest.json` beside BEVOELKERUNG_API_DIR and never invents
 * file names when unset or when no manifest is present.
 */
export async function getPopulationReleaseFileList(): Promise<string[]> {
	return populationClient.getReleaseFileList();
}
