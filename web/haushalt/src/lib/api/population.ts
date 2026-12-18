// Data client for the population read API's frozen answers (`bevoelkerung`).
// Reads JSON files under BEVOELKERUNG_API_DIR at each operation's path + ".json".
// Returns null when BEVOELKERUNG_API_DIR is unset; fails naming the requested
// area when BEVOELKERUNG_API_DIR is set to a folder that lacks the area.

import { readFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import type { ReleaseManifest, ReleaseManifestFile } from "./client.ts";
import type { components, operations } from "./population-schema";

export type PopulationArea = components["schemas"]["Area"];
export type PopulationAreaList = operations["listPopulationAreas"]["responses"]["200"]["content"]["application/json"];
export type Population = operations["getPopulation"]["responses"]["200"]["content"]["application/json"];
export type PopulationFigure = components["schemas"]["PopulationFigure"];
export type PopulationRelease = components["schemas"]["Release"];
export type PopulationSource = components["schemas"]["Source"];

const ARS_PATTERN = /^[0-9]{12}$/;

const POPULATION_RELEASE_FILE_ORDER = [
	"population.csv",
	"population.parquet",
	"datapackage.json",
	"manifest.json",
	"LICENSE.txt",
];

function assertArs(ars: string): void {
	if (!ARS_PATTERN.test(ars)) {
		throw new Error(`Invalid ARS "${ars}": expected a 12-digit regional key.`);
	}
}

/** Resolve the optional frozen-API directory from BEVOELKERUNG_API_DIR, or null when unset. */
export function resolvePopulationApiDir(): string | null {
	const raw = process.env.BEVOELKERUNG_API_DIR;
	if (!raw || raw.trim() === "") {
		return null;
	}
	return path.resolve(raw.trim());
}

async function readPopulationFrozenJson<T>(apiDir: string, operationPath: string): Promise<T> {
	const relativeFile = `${operationPath.replace(/^\/+/, "")}.json`;
	const filePath = path.join(apiDir, relativeFile);
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		throw new Error(
			`Failed to read frozen population API answer at "${filePath}" (BEVOELKERUNG_API_DIR="${apiDir}").`,
			{
				cause: error,
			},
		);
	}
	try {
		return JSON.parse(content) as T;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen population API answer at "${filePath}".`, { cause: error });
	}
}

/** List every area in the population release, or null when BEVOELKERUNG_API_DIR is unset. */
export async function listPopulationAreas(): Promise<PopulationAreaList | null> {
	const apiDir = resolvePopulationApiDir();
	if (!apiDir) return null;
	return readPopulationFrozenJson<PopulationAreaList>(apiDir, "/v1/population");
}

function formatAreaLabel(ars: string, areaName?: string): string {
	return areaName ? `${ars} (${areaName})` : ars;
}

function formatAvailablePopulationAreas(list: PopulationAreaList): string {
	if (list.areas.length === 0) return "(none)";
	return list.areas.map((entry) => `${entry.ars} (${entry.name})`).join(", ");
}

/**
 * Read one area's official population figures, oldest first.
 * Returns null when BEVOELKERUNG_API_DIR is unset; throws an error naming the
 * requested area when BEVOELKERUNG_API_DIR is set but lacks that area.
 */
export async function getPopulation(ars: string, areaName?: string): Promise<Population | null> {
	assertArs(ars);
	const apiDir = resolvePopulationApiDir();
	if (!apiDir) return null;

	const areaList = await readPopulationFrozenJson<PopulationAreaList>(apiDir, "/v1/population");
	const listed = areaList.areas.find((entry) => entry.ars === ars);
	if (!listed) {
		throw new Error(
			`Population release at "${apiDir}" does not contain area ${formatAreaLabel(ars, areaName)}. Available areas: ${formatAvailablePopulationAreas(areaList)}.`,
		);
	}

	try {
		return await readPopulationFrozenJson<Population>(apiDir, `/v1/population/${ars}`);
	} catch (error) {
		throw new Error(
			`Population release at "${apiDir}" is missing /v1/population/${ars}.json for area ${formatAreaLabel(ars, areaName ?? listed.name)}.`,
			{ cause: error },
		);
	}
}

/**
 * Read `manifest.json` from the population release directory beside
 * BEVOELKERUNG_API_DIR when present, returning null when unset or absent.
 */
export async function readPopulationReleaseManifest(): Promise<ReleaseManifest | null> {
	const apiDir = resolvePopulationApiDir();
	if (!apiDir) return null;
	const manifestPath = path.join(path.dirname(apiDir), "manifest.json");
	let raw: string;
	try {
		raw = await readFile(manifestPath, "utf8");
	} catch {
		return null;
	}
	let parsed: unknown;
	try {
		parsed = JSON.parse(raw);
	} catch {
		return null;
	}
	if (typeof parsed !== "object" || parsed === null || !Array.isArray((parsed as { files?: unknown }).files)) {
		return null;
	}
	const files: ReleaseManifestFile[] = [];
	for (const entry of (parsed as { files: unknown[] }).files) {
		if (typeof entry === "object" && entry !== null && typeof (entry as { path?: unknown }).path === "string") {
			const item = entry as { path: string; bytes?: unknown; sha256?: unknown };
			files.push({
				path: item.path,
				bytes: typeof item.bytes === "number" ? item.bytes : undefined,
				sha256: typeof item.sha256 === "string" ? item.sha256 : undefined,
			});
		}
	}
	return { files };
}

/**
 * Return the ordered list of top-level files deployed for the population
 * release. Reads `manifest.json` beside BEVOELKERUNG_API_DIR and never invents
 * file names when unset or when no manifest is present.
 */
export async function getPopulationReleaseFileList(): Promise<string[]> {
	const manifest = await readPopulationReleaseManifest();
	if (!manifest) return [];
	return [...new Set([...manifest.files.map((f) => f.path).filter((p) => !p.includes("/")), "manifest.json"])].sort(
		(a, b) => {
			const ia = POPULATION_RELEASE_FILE_ORDER.indexOf(a);
			const ib = POPULATION_RELEASE_FILE_ORDER.indexOf(b);
			if (ia !== -1 && ib !== -1) return ia - ib;
			if (ia !== -1) return -1;
			if (ib !== -1) return 1;
			return a.localeCompare(b);
		},
	);
}
